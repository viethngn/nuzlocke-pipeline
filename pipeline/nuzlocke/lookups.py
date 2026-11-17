"""Read-only reference lookups for the playing agent (spec "Lookup tools"; D-086).

Every function is pure: `f(ex, ledger, state, rules, **args) -> dict`. `ex` is an `Extracted` (the ROM's
extracted/ json, loaded lazily); `ledger` (RunLedger), `state` (game state) and `rules` are optional, and
without them the run-state fields are left out. Nothing here raises to the agent: unknown names return
`{error, did_you_mean}`.
"""
from __future__ import annotations

import difflib
import json
from pathlib import Path

from pipeline.nuzlocke.families import families as build_families
from pipeline.nuzlocke.rules import Rules
from pipeline.rom.extract.story import HM_BADGE, METHOD_HM, METHOD_ROD

METHODS = ("land", "water", "hidden", "old_rod", "good_rod", "super_rod", "rock_smash")


class Extracted:
    """The ROM's extracted/ json files, loaded on first use."""

    def __init__(self, extracted_dir):
        self.dir = Path(extracted_dir)
        self._c: dict = {}
        self._fam: dict = {}

    def _load(self, name):
        if name not in self._c:
            try:
                self._c[name] = json.loads((self.dir / f"{name}.json").read_text())
            except (OSError, ValueError):
                self._c[name] = None
        return self._c[name]

    @property
    def species(self) -> dict[int, dict]:
        if "species#" not in self._c:
            self._c["species#"] = {int(k): v for k, v in (self._load("species") or {}).items()}
        return self._c["species#"]

    @property
    def items(self) -> dict[int, dict]:
        if "items#" not in self._c:
            self._c["items#"] = {int(k): v for k, v in (self._load("items") or {}).items()}
        return self._c["items#"]

    @property
    def areas(self) -> dict[str, dict]:
        if "areas#" not in self._c:
            self._c["areas#"] = {a["id"]: a for a in (self._load("areas") or {}).get("areas") or []}
        return self._c["areas#"]

    @property
    def map_area(self) -> dict[str, str]:
        return {m: a["id"] for a in self.areas.values() for m in a.get("maps") or []}

    @property
    def bosses(self) -> list[dict]:
        return (self._load("bosses") or {}).get("bosses") or []

    @property
    def segments(self) -> list[dict]:
        return (self._load("bosses") or {}).get("segments") or []

    @property
    def learnsets(self) -> dict:
        return self._load("learnsets") or {}

    def families(self, rules: Rules | None) -> dict[int, int]:
        sep = bool(rules and rules.shedinja_separate)
        if sep not in self._fam:
            if sep and self.species:
                self._fam[sep] = build_families({s: v.get("evolutions") or [] for s, v in self.species.items()},
                                                shedinja_separate=True,
                                                names={s: v.get("name", "") for s, v in self.species.items()})
            else:
                self._fam[sep] = {s: v.get("family", s) for s, v in self.species.items()}
        return self._fam[sep]

    def sname(self, sid) -> str:
        return (self.species.get(sid) or {}).get("name") or str(sid)


# -- shared helpers -------------------------------------------------------------------------------
def _norm(s) -> str:
    return "".join(ch for ch in str(s).lower().replace("é", "e") if ch.isalnum())


def _find(query, names: dict) -> tuple[object | None, list[str]]:
    """names: key -> display name. Exact (normalised) match, else a unique prefix/substring, else suggestions."""
    q = _norm(query)
    by = {}
    for k, n in names.items():
        by.setdefault(_norm(n), []).append(k)
    if q in by and len(by[q]) == 1:
        return by[q][0], []
    if q in by:
        return None, [names[k] for k in by[q]]
    close = [n for n in by if q and (n.startswith(q) or q in n)]
    if len(close) == 1 and len(by[close[0]]) == 1:
        return by[close[0]][0], []
    pool = close or difflib.get_close_matches(q, list(by), n=5, cutoff=0.6)
    seen, out = set(), []
    for n in pool:
        for k in by[n]:
            if names[k] not in seen:
                seen.add(names[k])
                out.append(names[k])
    return None, out[:5]


def _unknown(kind, query, suggestions) -> dict:
    return {"error": f"unknown {kind}: {query!r}", "did_you_mean": suggestions}


def badge_count(state, ledger) -> int | None:
    b = getattr(state, "badges", None)
    if b is not None:
        return b if isinstance(b, int) else len(b)
    return ledger.badges if ledger is not None else None


def level_cap(ex: Extracted, rules: Rules | None, badges: int | None) -> int | None:
    if (rules is not None and not rules.level_cap_enabled) or not ex.segments:
        return None
    i = min(max(badges or 0, 0), len(ex.segments) - 1)
    return ex.segments[i].get("cap")


def _map_key(state) -> str | None:
    g, n = getattr(state, "map_group", None), getattr(state, "map_num", None)
    return None if g is None or n is None else f"{g}.{n}"


def _map_names(ex: Extracted) -> dict[str, str]:
    out = {}
    for m in ex._load("maps") or []:
        out[f"{m['group']}.{m['num']}"] = m.get("mapsec_name")
    return out


def _requirement_text(reqs) -> str:
    parts = []
    for r in reqs or []:
        if "badge" in r:
            parts.append(f"badge {r['badge']}")
        elif r.get("move"):
            parts.append(f"{r['move']} ({r.get('item_name')})" if r.get("item_name") else r["move"])
        else:
            parts.append(r.get("item_name") or "?")
    return " + ".join(parts)


# -- area_info ------------------------------------------------------------------------------------
def _method_open(method, reqs, badges) -> bool | None:
    """True/False when the run state can tell; None when it cannot (a rod needs a bag read of key items).
    Badges unknown (no run) -> None."""
    if method in METHOD_HM:
        need = HM_BADGE[METHOD_HM[method]]
        return None if badges is None else badges >= need
    if method in METHOD_ROD:
        return None
    return True


def _map_tables(area: dict) -> dict[str, dict[str, list]]:
    """map key -> method -> slots with chances (each map's own table; maps of one area can differ)."""
    return {mk: {m: t.get("slots") or [] for m, t in tabs.items() if m in METHODS and t.get("slots")}
            for mk, tabs in (area.get("by_map") or {}).items()}


def _method_families(ex, slots, fam, caught):
    """Group a method's slots by family: total chance, species, level range, new flag."""
    groups: dict[int, dict] = {}
    for s in slots:
        sid = s["species"]
        f = fam.get(sid, sid)
        g = groups.setdefault(f, {"family": f, "family_name": ex.sname(f), "species": [], "chance": 0.0,
                                  "min": s["min"], "max": s["max"]})
        nm = s.get("species_name") or ex.sname(sid)
        if nm not in g["species"]:
            g["species"].append(nm)
        g["min"], g["max"] = min(g["min"], s["min"]), max(g["max"], s["max"])
        g["chance"] += s.get("chance") or 0.0
    out = []
    for g in groups.values():
        g["chance"] = round(g["chance"], 2)
        g["levels"] = [g.pop("min"), g.pop("max")]
        if caught is not None:
            g["new"] = g["family"] not in caught
        out.append(g)
    return sorted(out, key=lambda g: -g["chance"])


def area_info(ex: Extracted, ledger=None, state=None, rules: Rules | None = None, area: str = "here") -> dict:
    areas = ex.areas
    if _norm(area) == "here":
        key = _map_key(state)
        if key is None:
            return {"error": "no current map (no game state); pass an area id or name",
                    "did_you_mean": []}
        aid = ex.map_area.get(key)
        if aid is None:
            return {"error": f"map {key} belongs to no area in areas.json", "did_you_mean": []}
    else:
        aid, sugg = (area, []) if area in areas else _find(area, {i: a["name"] for i, a in areas.items()})
        if aid is None:
            return _unknown("area", area, sugg)
    a = areas[aid]
    rules_ = rules or Rules()
    run = ledger is not None
    badges = badge_count(state, ledger)
    fam = ex.families(rules)
    caught = ledger.families_caught if run else None
    out: dict = {"id": aid, "name": a["name"], "maps": a.get("maps"), "first_segment": a.get("first_segment")}
    if run:
        used = [k for k in ledger.areas_used if k == aid or k.startswith(aid + ":")]
        out["encounter_used"] = bool(used)
        out["used_by"] = [ledger.areas_used[k] for k in used]
    cur = _map_key(state)
    mn = _map_names(ex)
    tables = _map_tables(a)
    if not tables:      # no per-map data: the area-level slots (no chances)
        tables = {"": {m: e["slots"] for m, e in (a.get("encounters") or {}).items() if m in METHODS and e.get("slots")}}

    def build(tab) -> dict:
        methods: dict = {}
        for m in METHODS:
            slots = tab.get(m)
            if not slots:
                continue
            reqs = ((a.get("encounters") or {}).get(m) or {}).get("requires") or []
            info: dict = {"requires": _requirement_text(reqs) or None,
                          "available_from_segment": ((a.get("encounters") or {}).get(m) or {}).get("available_from_segment")}
            is_open = _method_open(m, reqs, badges) if run or state is not None else None
            if run or state is not None:
                info["open"] = is_open
            if is_open is not True and reqs:
                info["opens"] = _requirement_text(reqs)
            info["families"] = _method_families(ex, slots, fam, caught)
            info["levels"] = [min(x["min"] for x in slots), max(x["max"] for x in slots)]
            if run:
                new = [g for g in info["families"] if g["new"]]
                pool = new if rules_.dupes_clause else info["families"]
                tot = sum(g["chance"] for g in pool)
                info["odds_new"] = {g["family_name"]: round(100 * g["chance"] / tot, 1) for g in pool} if tot else {}
                info["all_caught"] = not new
            methods[m] = info
        return methods

    groups: list[dict] = []     # maps with an identical table share one entry
    for mk, tab in tables.items():
        for g in groups:
            if g["_tab"] == tab:
                g["maps"].append(mk)
                break
        else:
            groups.append({"_tab": tab, "maps": [mk]})
    by_map = []
    for g in groups:
        entry = {"maps": g["maps"], "map_names": [mn.get(k) or k for k in g["maps"]],
                 "methods": build(g["_tab"])}
        if cur is not None and cur in g["maps"]:
            entry["current"] = True
        by_map.append(entry)
    by_map.sort(key=lambda e: not e.get("current"))
    out["by_map"] = by_map
    out["gifts"] = [{k: g.get(k) for k in ("species", "species_name", "level", "map")} for g in a.get("gifts") or []]
    out["statics"] = [{k: g.get(k) for k in ("species", "species_name", "level", "map")} for g in a.get("statics") or []]
    return out


# -- species_info ---------------------------------------------------------------------------------
def _find_species(ex, name):
    if isinstance(name, int) or str(name).isdigit():
        sid = int(name)
        if sid in ex.species:
            return sid, []
    return _find(name, {s: v.get("name", "") for s, v in ex.species.items()})


def _locations(ex, sid) -> list[dict]:
    out = []
    for aid, a in ex.areas.items():
        for mk, tab in _map_tables(a).items():
            for m, slots in tab.items():
                hit = [x for x in slots if x["species"] == sid]
                if hit:
                    out.append({"area": aid, "area_name": a["name"], "map": mk, "method": m,
                                "chance": round(sum(x.get("chance") or 0.0 for x in hit), 2),
                                "levels": [min(x["min"] for x in hit), max(x["max"] for x in hit)]})
    return out


def species_info(ex: Extracted, ledger=None, state=None, rules: Rules | None = None, name=None) -> dict:
    sid, sugg = _find_species(ex, name)
    if sid is None:
        return _unknown("species", name, sugg)
    sp = ex.species[sid]
    fam = ex.families(rules)
    root = fam.get(sid, sid)
    members = sorted(s for s, f in fam.items() if f == root)
    out: dict = {"id": sid, "name": sp["name"], "types": sp.get("types"), "base": sp.get("base"),
                 "abilities": sp.get("abilities"), "catch_rate": sp.get("catch_rate"),
                 "family": {"id": root, "name": ex.sname(root),
                            "members": [{"id": s, "name": ex.sname(s), "evolutions": [
                                {"method": e.get("method_name"), "param": e.get("param"),
                                 "target": e.get("target_name") or ex.sname(e.get("target"))}
                                for e in ex.species[s].get("evolutions") or []]} for s in members]}}
    badges = badge_count(state, ledger)
    cap = level_cap(ex, rules, badges) if (ledger is not None or state is not None) else None
    ls = ex.learnsets.get(str(sid)) or {}
    out["level_up"] = [{"level": lv, "move": mv} for lv, _id, mv in ls.get("level_up") or []
                       if cap is None or lv <= cap]
    if cap is not None:
        out["level_cap"] = cap
    out["teachable"] = ls.get("teachable_names") or []
    out["locations"] = _locations(ex, sid)
    out["gifts"], out["statics"] = [], []
    for aid, a in ex.areas.items():
        for key, dst in (("gifts", out["gifts"]), ("statics", out["statics"])):
            for g in a.get(key) or []:
                if g.get("species") in members:
                    dst.append({"area": aid, "area_name": a["name"], "species": g.get("species_name"),
                                "level": g.get("level")})
    if ledger is not None:
        dead = [p for p in ledger.dead if (ledger.party_mons.get(p) or {}).get("family") == root]
        out["run"] = {"family_caught": root in ledger.families_caught, "family_dead": bool(dead)}
    return out


# -- bosses ---------------------------------------------------------------------------------------
def _boss_view(ex, b, cap_only=False) -> dict:
    mn = _map_names(ex)
    out = {"id": b["id"], "name": b["name"], "class": b.get("class_name"), "kind": b.get("kind"),
           "segment": b.get("segment"), "cap": b.get("cap"),
           "maps": [mn.get(m) or m for m in b.get("maps") or []],
           "team": [{"species": t["species_name"], "level": t["level"], "moves": t.get("move_names"),
                     "item": t.get("item_name"), "ability": t.get("ability_name")} for t in b.get("team") or []]}
    return out


def boss_info(ex: Extracted, ledger=None, state=None, rules: Rules | None = None, name_or_id=None) -> dict:
    bosses = ex.bosses
    by_id = {b["id"]: b for b in bosses}
    if name_or_id in by_id:
        return _boss_view(ex, by_id[name_or_id])
    q = _norm(name_or_id)
    hits = [b for b in bosses if _norm(b["name"]) == q or _norm(b["id"]) == q]
    if len(hits) == 1:
        return _boss_view(ex, hits[0])
    main = [b for b in hits if b.get("segment")]
    if len(hits) > 1 and len(main) == 1:
        return {**_boss_view(ex, main[0]), "other_ids": [b["id"] for b in hits if b is not main[0]]}
    if len(hits) > 1:
        return {"error": f"{name_or_id!r} matches several bosses; pass an id",
                "did_you_mean": [b["id"] for b in hits][:12]}
    ids = {b["id"]: b["name"] for b in bosses}
    pool = list(ids) + [b["name"] for b in bosses]
    return _unknown("boss", name_or_id, difflib.get_close_matches(str(name_or_id).lower(), pool, n=5, cutoff=0.5))


def next_boss(ex: Extracted, ledger=None, state=None, rules: Rules | None = None) -> dict:
    badges = badge_count(state, ledger)
    assumed = badges is None
    n = badges or 0
    segs = ex.segments
    if n >= len(segs) or not segs:
        return {"error": "no further boss (all gyms beaten)", "badges": n, "did_you_mean": []}
    seg = segs[n]
    by_id = {b["id"]: b for b in ex.bosses}
    boss = by_id.get(seg.get("boss"))
    out = {"badges": n, "segment": seg.get("id"), "cap": seg.get("cap")}
    if assumed:
        out["assumed_badges"] = 0
    if boss is None:
        return {**out, "error": f"segment {seg.get('id')} has no boss", "did_you_mean": []}
    out["boss"] = _boss_view(ex, boss)
    return out


# -- items ----------------------------------------------------------------------------------------
def _find_item(ex, name):
    if isinstance(name, int) or str(name).isdigit():
        iid = int(name)
        if iid in ex.items:
            return iid, []
    return _find(name, {i: v.get("name", "") for i, v in ex.items.items()})


def find_item(ex: Extracted, ledger=None, state=None, rules: Rules | None = None, name=None, flag_set=None) -> dict:
    iid, sugg = _find_item(ex, name)
    if iid is None:
        return _unknown("item", name, sugg)
    it = ex.items[iid]
    out: dict = {"id": iid, "name": it["name"], "price": it.get("price"), "shops": [], "item_balls": [],
                 "hidden": [], "gifts": []}
    dst = {"shop": "shops", "item_ball": "item_balls", "hidden_item": "hidden", "gift_item": "gifts"}
    for s in it.get("sources") or []:
        row = {k: s.get(k) for k in ("area_id", "map_name", "x", "y", "segment", "flag", "condition", "badge")
               if s.get(k) is not None}
        if "area_id" in row:
            row["area_name"] = (ex.areas.get(row["area_id"]) or {}).get("name")
        if flag_set is not None and s.get("flag") is not None:
            try:
                row["taken"] = bool(flag_set(s["flag"]))
            except Exception:  # noqa: BLE001 - flags unreadable: leave it out
                pass
        out[dst.get(s.get("type"), "gifts")].append(row)
    if not any(out[k] for k in ("shops", "item_balls", "hidden", "gifts")):
        out["note"] = "no known source in the ROM data"
    return out


def _ball_rule(it, gen: int) -> dict | None:
    if it.get("pocket") not in ("Poké Balls", "Poké Balls") and "ball" not in it["name"].lower():
        return None
    from pipeline.battle.catching import CatchContext, ball_modifier
    triggers = {
        "Net Ball": ("target is Bug or Water type", CatchContext(target_types=["Bug"])),
        "Dusk Ball": ("night or in a cave", CatchContext(is_night=True)),
        "Quick Ball": ("first turn of the battle", CatchContext(turn=1)),
        "Repeat Ball": ("family already caught", CatchContext(family_caught=True)),
        "Dive Ball": ("surfing or fishing", CatchContext(surfing_or_fishing=True)),
        "Lure Ball": ("fishing", CatchContext(surfing_or_fishing=True)),
        "Nest Ball": ("low-level target (level 10: bonus)", CatchContext(target_level=10)),
        "Level Ball": ("your lead is 2x/4x/8x the target's level", CatchContext(player_level=100, target_level=10)),
        "Timer Ball": ("later turns (turn 10)", CatchContext(turn=10)),
        "Moon Ball": ("target in a Moon Stone line", CatchContext(moon_stone_line=True)),
        "Fast Ball": ("target base Speed 100 or more", CatchContext(target_base_speed=100)),
        "Love Ball": ("opposite gender, same species", CatchContext(opposite_gender_same_species=True)),
        "Dream Ball": ("target asleep", CatchContext(target_asleep=True)),
        "Beast Ball": ("Ultra Beast target (otherwise 0.1)", CatchContext(ultra_beast=True)),
    }
    base = ball_modifier(it["name"], CatchContext(), gen)
    out = {"modifier": base, "gen": gen}
    t = triggers.get(it["name"])
    if t:
        out["when"] = t[0]
        out["modifier_when"] = ball_modifier(it["name"], t[1], gen)
    if it["name"] == "Heavy Ball":
        out["when"] = "changes the species' catch rate by weight, not the modifier"
    return out


def item_info(ex: Extracted, ledger=None, state=None, rules: Rules | None = None, name=None,
              bag: dict | None = None, gen: int | None = None) -> dict:
    iid, sugg = _find_item(ex, name)
    if iid is None:
        return _unknown("item", name, sugg)
    it = dict(ex.items[iid])
    it["id"] = iid
    it.pop("sources", None)
    rule = _ball_rule(it, gen if gen is not None else 9)
    if rule:
        if gen is None:
            rule["gen_assumed"] = True
        it["ball"] = rule
    if bag is not None:
        for k, v in bag.items():
            if _norm(k) == _norm(it["name"]):
                it["in_bag"] = v
                break
        else:
            if it.get("pocket") in ("Poké Balls", "Poké Balls"):
                it["in_bag"] = 0
    return it
