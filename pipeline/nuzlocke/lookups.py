"""Read-only reference lookups for the playing agent (spec "Lookup tools"; D-086).

Every function is pure: `f(ex, ledger, state, rules, **args) -> dict`. `ex` is an `Extracted` (the ROM's
extracted/ json, loaded lazily); `ledger` (RunLedger), `state` (game state) and `rules` are optional, and
without them the run-state fields are left out. Nothing here raises to the agent: unknown names return
`{error, did_you_mean}`.
"""
from __future__ import annotations

import difflib
import json
import re
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from pipeline.battle.seats import partner_slots
from pipeline.battle.state import decode_status
from pipeline.exec.navigator import beaten_unknown
from pipeline.names import norm_words
from pipeline.nuzlocke.families import families as build_families
from pipeline.nuzlocke.ledger import EXEMPT_CATCH, RUN_OVER, UNUSABLE_GIFT
from pipeline.nuzlocke import rules as _rules
from pipeline.nuzlocke.rules import LIFTED, NO_TRAINER_ITEMS, Rules, _beat, cap_lifted, league_victory
from pipeline.nuzlocke.rules import cap_segment, live_segments, segment_index, team_applies, trusted
from pipeline.nuzlocke.rules import unbeaten_low, unsure_cap
from pipeline.rom.extract.encounters import real_tables
from pipeline.rom.extract.story import METHOD_HM, METHOD_ROD, _time_tables, old_slug, slug, time_of_day
from pipeline.rom.field_moves import field_move_badges
from pipeline.run.ask import TEST_TAG
from pipeline.run.context import active_run
from pipeline.state.bag import bag_counts, pick_id  # noqa: F401 - bag_counts: the MCP layer takes it from here
from pipeline.state.slots import is_number

EVENT_ONLY = "event-only: not reachable in normal play"
METHODS = ("land", "water", "hidden", "old_rod", "good_rod", "super_rod", "rock_smash")
WIKI_CHARS = 4000   # the newest whole wiki lines a lookup returns while their texts add up to this (as recap does)
# a tool-written key (run.ask): `<date> <run>/e<n>`, then `: ` (an answer) or ` [topic]: `, maybe tagged by a test run
WIKI_KEY = re.compile(r"\d{4}-\d{2}-\d{2} (?P<run>\S+)/e\d+(?P<topic> \[[^\]]+\])?"
                      r"(?P<test> " + re.escape(TEST_TAG) + r")?: (?P<text>.*)")


class Extracted:
    """The ROM's extracted/ json files, loaded on first use."""

    def __init__(self, extracted_dir):
        self.dir = Path(extracted_dir)
        self._c: dict = {}
        self._fam: dict = {}

    def _load(self, name):
        if name not in self._c:
            try:
                doc = json.loads((self.dir / f"{name}.json").read_text())
                self._c[name] = real_tables(doc) if name in ("areas", "encounters") else doc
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
    def mechanics(self) -> dict:
        """The ROM profile's mechanics (profile.json beside extracted/); {} without one."""
        if "mechanics#" not in self._c:
            try:
                self._c["mechanics#"] = json.loads((self.dir.parent / "profile.json").read_text()).get("mechanics") or {}
            except (OSError, ValueError):
                self._c["mechanics#"] = {}
        return self._c["mechanics#"]

    @property
    def vanilla(self) -> bool:
        """Whether the ROM is on the vanilla engine (profile.json beside extracted/); False without one."""
        if "vanilla#" not in self._c:
            try:
                self._c["vanilla#"] = json.loads((self.dir.parent / "profile.json").read_text()).get("layout") == "vanilla"
            except (OSError, ValueError):
                self._c["vanilla#"] = False
        return self._c["vanilla#"]

    @property
    def time_of_day(self) -> dict | None:
        """Timed wild encounters (1.15.2 on, OW_TIME_OF_DAY_ENCOUNTERS): {times: names in enum TimeOfDay order,
        fallback: the time an empty table falls back to (GetTimeOfDayForEncounters), hours: {time: [begin, end)}
        (include/constants/rtc.h by OW_TIMES_OF_DAY)}, from the profile's engine layout; None otherwise."""
        if "tod#" not in self._c:
            from pipeline.rom.profile import from_dict
            path = self.dir.parent / "profile.json"
            prof = from_dict(json.loads(path.read_text())) if path.exists() else None   # no profile: untimed
            self._c["tod#"] = time_of_day(prof)
        return self._c["tod#"]

    @property
    def method_notes(self) -> dict[str, str]:
        """Per-ROM notes on an encounter method (anchors.json beside extracted/, `method_notes`: method -> text, e.g.
        a table another field action shares); {} without them."""
        if "method_notes#" not in self._c:
            try:
                self._c["method_notes#"] = json.loads((self.dir.parent / "anchors.json").read_text()).get(
                    "method_notes") or {}
            except (OSError, ValueError):
                self._c["method_notes#"] = {}
        return self._c["method_notes#"]

    @property
    def hm_badges(self) -> dict[str, int]:
        """field_move_badges of the ROM's profile (profile.json beside extracted/); the base reference's without one."""
        if "hm_badges#" not in self._c:
            self._c["hm_badges#"] = field_move_badges(SimpleNamespace(mechanics=self.mechanics))
        return self._c["hm_badges#"]

    @property
    def map_area(self) -> dict[str, str]:
        return {m: a["id"] for a in self.areas.values() for m in a.get("maps") or []}

    @property
    def old_ids(self) -> dict[str, str]:
        """{an id written before slugs kept the gender signs: today's id} for the area, boss and trainer ids that
        changed, so old logs and wiki pages still find theirs. Areas replay story.py's id rule (mapsec order, a taken
        slug gets "-<mapsec>"); an old id that is also a current id stays the current one's."""
        if "old#" not in self._c:
            out, used = {}, set()
            for a in sorted(self.areas.values(), key=lambda a: a.get("mapsec") or 0):
                s = old_slug(a["name"]) or f"mapsec-{a.get('mapsec')}"
                s = f"{s}-{a.get('mapsec')}" if s in used else s
                used.add(s)
                out[s] = a["id"]
            for t in [*self.bosses, *(self._load("trainers") or [])]:     # boss and trainer ids: f"{slug}-{trainer}"
                n, num = t.get("name") or "", t.get("trainer", t.get("id"))
                out[f"{old_slug(n)}-{num}"] = f"{slug(n)}-{num}"
            self._c["old#"] = {o: i for o, i in out.items() if o != i}
        return self._c["old#"]

    def ids_of(self, id_: str) -> list[str]:
        """`id_` and the old ids that name it now."""
        return [id_, *(o for o, i in self.old_ids.items() if i == id_ and o not in self.areas)]

    @property
    def bosses(self) -> list[dict]:
        """bosses.json's; a rival whose name the ROM leaves blank (the player types it) or "???" is named "Rival",
        with the ROM's as `rom_name`."""
        if "bosses#" not in self._c:
            self._c["bosses#"] = [{**b, "name": "Rival", "rom_name": b.get("name") or ""} if b.get("kind") == "rival" and not re.search(r"\w", b.get("name") or "")
                                  else b for b in (self._load("bosses") or {}).get("bosses") or []]
        return self._c["bosses#"]

    @property
    def battle_triggers(self) -> dict[tuple, list]:
        """{(map, trainer id): [[x, y], ...]}: the tiles whose step trigger starts that trainer's battle (triggers.json)."""
        if "battle_triggers#" not in self._c:
            out = self._c["battle_triggers#"] = {}
            for m, recs in (self._load("triggers") or {}).items():
                for r in recs:
                    for t in {t for g in (r.get("battle") or {}).get("trainers") or [] for t in g}:
                        if r["at"] not in out.setdefault((m, t), []):
                            out[m, t].append(r["at"])
        return self._c["battle_triggers#"]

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
def _access_note(a: dict) -> str | None:
    """The note for an area reached only by a ticket ferry (`access`) or only through an event (`event: true`)."""
    acc = a.get("access")
    if acc:
        f = acc.get("from") or {}
        where = f"{f.get('map_name')} ({f.get('map')}), {f.get('giver')}, segment {f.get('segment')}"
        if acc.get("needs"):
            return f"needs the {acc['needs']} (from {where})"
        return (f"needs a ticket from {where} (which ticket: unknown; one of "
                f"{', '.join(acc.get('candidates') or [])})")
    return EVENT_ONLY if a.get("event") else None


def _label(ex, rows: list[dict], key: str) -> list[dict]:
    """Rows in a ticket or event-only area get the note (an event-only one also loses its segment, a ticket one gets
    the area's reach segment); they sort after the others."""
    for r in rows:
        a = ex.areas.get(r.get(key)) or {}
        note = _access_note(a)
        if note is None:
            continue
        if a.get("event"):
            r.pop("segment", None)
        elif "segment" in r:
            r["segment"] = a.get("first_segment_reach")
        r["note"] = note
    return sorted(rows, key=lambda r: "note" in r)


def _norm(s) -> str:
    return norm_words(s).replace(" ", "")


class _Ambiguous(list):
    """Suggestions for a query that names several keys exactly (two species called Vulpix): not unknown."""


def _find(query, names: dict, label=None) -> tuple[object | None, list[str]]:
    """names: key -> display name. Exact (normalised) match, else a unique prefix/substring, else suggestions.
    A name shared by several keys is never guessed: its suggestions read "name (label(key))" (default the key)
    so the caller can pass the key, and a hit on only that name returns them as `_Ambiguous`."""
    q = _norm(query)
    by = {}
    for k, n in names.items():
        by.setdefault(_norm(n), []).append(k)

    def say(k):
        return f"{names[k]} ({label(k) if label else k})" if len(by[_norm(names[k])]) > 1 else names[k]

    close = [q] if q in by else [n for n in by if q and (n.startswith(q) or q in n)]
    if len(close) == 1:
        ks = by[close[0]]
        return (ks[0], []) if len(ks) == 1 else (None, _Ambiguous(say(k) for k in ks))
    pool = close or difflib.get_close_matches(q, list(by), n=5, cutoff=0.6)
    out = list(dict.fromkeys(say(k) for n in pool for k in by[n]))
    return None, out[:5]


def _unknown(kind, query, suggestions) -> dict:
    if isinstance(suggestions, _Ambiguous):
        return {"error": f"{query!r} names more than one {kind}; pass an id", "did_you_mean": suggestions}
    return {"error": f"unknown {kind}: {query!r}", "did_you_mean": suggestions}


def badge_count(state, ledger=None) -> int | None:
    """rules.badge_count for the look tools: None, not 0, while the game reads badges and the log holds none yet (a
    run started from a save, before an action records them). The read itself is still not trusted (D-133)."""
    if ledger is not None and ledger.badges == 0 and getattr(state, "badges", None):
        return None
    return _rules.badge_count(state, ledger)


def _put_cap(out: dict, cap, rules, state, ex, ledger=None) -> None:
    """`level_cap` into a lookup answer; null + unknown when caps are on but the cap cannot be told (badges
    unreadable, or which league boss is next); null + level_cap_lifted in the league run (D-339)."""
    if cap is not None:
        out["level_cap"] = cap
        if unsure := _unsure(ex, rules, badge_count(state, ledger), ledger, state):
            out["level_cap_unsure"] = unsure
    elif lifted(ex, rules, badge_count(state, ledger), ledger):
        out["level_cap"], out["level_cap_lifted"] = None, LIFTED
    elif state is not None and ex.segments and (rules is None or rules.level_cap_enabled):
        out["level_cap"] = None
        out.setdefault("unknown", []).append("level_cap")


def _cap_segment(ex, rules, badges, ledger, state) -> dict | None:
    return cap_segment(live_segments(getattr(ex, "segments", None), state, badges), rules, badges,
                       getattr(ex, "bosses", None), getattr(ledger, "trainer_battles", None), getattr(ledger, "trainer_begun", None),
                       getattr(state, "badges", None))


def level_cap(ex: Extracted, rules: Rules | None, badges: int | None, ledger=None, state=None) -> int | None:
    return (_cap_segment(ex, rules, badges, ledger, state) or {}).get("cap")


def _unsure(ex, rules, badges, ledger, state) -> dict | None:
    return unsure_cap(_cap_segment(ex, rules, badges, ledger, state))


def lifted(ex: Extracted, rules: Rules | None, badges: int | None, ledger=None) -> bool:
    return cap_lifted(ex.segments, rules, badges, ex.bosses, getattr(ledger, "trainer_begun", None))


def _map_key(state) -> str | None:
    g, n = getattr(state, "map_group", None), getattr(state, "map_num", None)
    return None if g is None or n is None else f"{g}.{n}"


def _map_names(ex: Extracted) -> dict[str, str]:
    """Map -> the name travel_to takes: an indoor map's derived name ("Rustboro City: Gym"), else its section name."""
    from pipeline.world.place_names import load

    return {k: v["name"] for k, v in load(ex.dir).items()}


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
HM_POCKET, ROD_POCKET = "TM/HM", "Key Items"


def _pocket_has(bag, pocket, req) -> bool | None:
    """True/False when the pocket was read and is known; None when `bag` is None, the pocket is
    not_discovered, or the requirement names no item."""
    rows = (bag or {}).get(pocket)
    if not isinstance(rows, list) or not req or not (req.get("item") is not None or req.get("item_name")):
        return None
    if req.get("item") is not None:
        return any(r["id"] == req["item"] for r in rows)
    return any(r["name"] == req.get("item_name") for r in rows)


def _method_open(method, reqs, badges, bag=None, bag_flags=None) -> tuple[bool | None, str, list[str]]:
    """(open, item_check, missing): open is True/False when the run state can tell, None when it cannot.

    HM methods need the badge (`badges`, None = no run) and the HM item in the TM/HM pocket; rods need the
    rod in Key Items. `bag` is read_bag's {pocket: rows | "not_discovered"}; without it (None) the item is not
    checked and HM methods go by the badge alone (`item_check` says so). `missing` is what the state lacks."""
    if method not in METHOD_HM and method not in METHOD_ROD:
        return True, "", []
    pocket = HM_POCKET if method in METHOD_HM else ROD_POCKET
    item_req = next((r for r in reqs if "badge" not in r), {})
    have = _pocket_has(bag, pocket, item_req)
    if bag is None:
        check = "bag not read: the item is not checked"
    elif not isinstance(bag.get(pocket), list):
        check = f"{pocket} pocket {bag.get(pocket, 'not_discovered')}: the item cannot be checked"
    elif (bag_flags or {}).get(pocket):
        check = f"{pocket} pocket is named from the table's enum order (unverified)"
    else:
        check = ""
    ok_badge = None
    missing: list[str] = []
    if method in METHOD_HM:
        need = next((r["badge"] for r in reqs if "badge" in r), None)     # areas.json: the profile's field-move badge
        ok_badge = None if badges is None or need is None else badges >= need
        if ok_badge is False:
            missing.append(f"badge {need}")
    if have is False:
        label = (f"{item_req['item_name']} ({item_req['move']})" if item_req.get("move") and item_req.get("item_name")
                 else item_req.get("item_name") or item_req.get("move") or "?")
        missing.insert(0, f"{label} in the {pocket} pocket")
    if ok_badge is False or have is False:
        return False, check, missing
    if method in METHOD_ROD:
        return have, check, missing                 # None = cannot tell
    if ok_badge is None:
        return None, check, missing
    if bag is None:
        return True, check, missing                 # badge alone (no bag read)
    return have, check, missing                     # None when the pocket is not_discovered


def _map_tables(area: dict) -> dict[str, dict[str, list]]:
    """map key -> method -> slots with chances (each map's own table; maps of one area can differ)."""
    return {mk: {m: t.get("slots") or [] for m, t in tabs.items() if m in METHODS and t.get("slots")}
            for mk, tabs in (area.get("by_map") or {}).items()}


TIME_UNREAD = ("the game clock is not read (it lives in RAM, not discovered yet): which time applies now is unknown; "
               "every time's table is listed in by_time")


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


def _reachable_now(ex: Extracted, a: dict, state, ledger) -> str | None:
    """The ways behind a game variable (`var_gated`) whose condition reads holding now, when opening them reaches the
    area by the current segment and reach without them does not: "<way>, offered now (<check> reads <value>)", or
    "may be offered" with travel_to's doubt (ride_doubt: the flags its script checks first, not known set). The static
    segment stays (the late, safe value); an unread condition stays closed."""
    from pipeline.exec.navigator import map_var
    from pipeline.exec.travel import ride_doubt, ride_when
    from pipeline.rom.extract.reach import start_nodes
    from pipeline.world.graph import Graph
    from pipeline.world.reach import compute_reach

    seg = segment_index(ex.segments, badge_count(state, ledger), ex.bosses, getattr(ledger, "trainer_battles", None))
    if seg is None or not ex._load("world_graph"):
        return None
    g = Graph.from_json(ex._load("world_graph"))
    ways = [e for e in g.edges if ride_when(e, state, None)]
    if not ways:
        return None
    args = (g, [e for e in ex._load("script_events") or [] if not e.get("forbidden")], ex.segments,
            start_nodes(list(ex.areas.values()), g)[0], ex.hm_badges)

    def by_now(**kw) -> bool:
        r = compute_reach(*args, flag_setters=ex._load("flag_setters"), **kw)
        return any(r.map_seg.get(k, seg + 1) <= seg for k in a.get("maps") or ())
    if by_now() or not by_now(open_edges={(e["from"], e["to"]) for e in ways}):
        return None
    mn, var = _map_names(ex), map_var(state)

    def read(c) -> str:
        return (f"flag {c['flag']} reads {'set' if state.flag(c['flag']) else 'clear'}" if "flag" in c
                else f"variable {c['var']:#x} reads {var(c['var'])}")
    def say(e) -> str:
        doubt = ride_doubt(e, state)
        return (f"{e.get('via') or 'the way from ' + (mn.get(e['map']) or e['map'])}, "
                + ("may be offered" if doubt else "offered now") + " ("
                + " and ".join(map(read, next(p for p in e["var_when"] if ride_when({**e, "var_when": [p]}, state, None))))
                + ")" + (f": {doubt}" if doubt else ""))
    # shortcut: every way that holds is named, not only the ones on this area's path; upgrade if several hold at once
    return "; ".join(map(say, ways))


def _closed_gates(ex: Extracted, a: dict, state, bag: dict | None) -> list[str]:
    """Why each story-flag or carried-item gate on the area's maps is closed now (travel's gate text), one per gate.
    An unread flag is left out; an item gate with an unread bag says the bag is unread."""
    from pipeline.exec.travel import GateView

    maps = set(a.get("maps") or ())
    flags = state.flags or b""
    lists = [rows for rows in (bag or {}).values() if isinstance(rows, list)]
    view = GateView(flag=lambda n: state.flag(n) if len(flags) > n // 8 else None,
                    setters=ex._load("flag_setters") or {},
                    key_items={r["id"] for rows in lists for r in rows} if lists else None,
                    item_names={i: it["name"] for i, it in ex.items.items() if it.get("name")})
    out: dict[str, str] = {}
    for e in (ex._load("world_graph") or {}).get("edges", ()):
        g = e.get("gate") or ""
        if e.get("kind") == "gate" and e.get("map") in maps and g.startswith(("flag_clear:", "item:")) and g not in out:
            if g.startswith("flag_clear:") and view.flag(int(g.split(":")[1])) is None:
                continue
            ok, why = view.check({**e, "also": ()})
            if not ok:      # travel's setter text numbers the items: named here
                out[g] = f"{g}: " + re.sub(r"\bitem (\d+) in the bag", lambda m: f"{view._item(int(m[1]))} in the bag", why)
    return list(out.values())


def area_info(ex: Extracted, ledger=None, state=None, rules: Rules | None = None, area: str = "here",
              bag: dict | None = None, bag_flags: dict | None = None) -> dict:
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
        area = area if area in areas else ex.old_ids.get(area, area)
        aid, sugg = (area, []) if area in areas else _find(area, {i: a["name"] for i, a in areas.items()})
        if aid is None:
            return _unknown("area", area, sugg)
    a = areas[aid]
    rules_ = rules or Rules()
    run = ledger is not None
    badges = badge_count(state, ledger)
    fam = ex.families(rules)
    caught = ledger.families_caught if run else None
    by_reach = a.get("segment_basis") in ("reach", "reach+levels", "ticket")
    out: dict = {"id": aid, "name": a["name"], "maps": a.get("maps"),
                 "first_segment": a["first_segment_reach"] if by_reach else a.get("first_segment"),
                 "segment_basis": a.get("segment_basis") if by_reach else "levels"}
    note = _access_note(a)
    if a.get("event"):
        out.update(first_segment=None, segment_basis="event", note=EVENT_ONLY)
    elif note:
        out["note"] = note
    if a.get("segment_conflict"):
        out["segment_conflict"] = a["segment_conflict"]
    used = [k for k in ledger.areas_used if k.split(":")[0] in ex.ids_of(aid)] if run else []
    if run:
        out["encounter_used"] = bool(used)
        out["used_by"] = [ledger.areas_used[k] for k in used]
    # an event-only area or a used encounter: when it is reached no longer matters to the player
    if not a.get("event") and not used and getattr(state, "flags", b"") \
            and (now := _reachable_now(ex, a, state, ledger)):
        out["reachable_now"] = now
    if getattr(state, "flags", b"") and (gates := _closed_gates(ex, a, state, bag)):
        out["gates"] = gates
    cur = _map_key(state)
    mn = _map_names(ex)
    tables = _map_tables(a)
    if not tables:      # no per-map data: the area-level slots (no chances)
        tables = {"": {m: e["slots"] for m, e in (a.get("encounters") or {}).items() if m in METHODS and e.get("slots")}}

    tod = ex.time_of_day

    def pool(slots) -> dict:
        """Families with chance %, levels and (with a run) odds_new and all_caught for one table."""
        out = {"families": _method_families(ex, slots, fam, caught),
               "levels": [min(x["min"] for x in slots), max(x["max"] for x in slots)]}
        if run:
            new = [g for g in out["families"] if g["new"]]
            choice = new if rules_.dupes_clause else out["families"]
            tot = sum(g["chance"] for g in choice)
            out["odds_new"] = {g["family_name"]: round(100 * g["chance"] / tot, 1) for g in choice} if tot else {}
            if choice and not tot:      # slots with no chance (`hidden`): new families remain, their odds unknown
                out["odds_new"] = None
                out["unknown"] = ["odds_new"]
            out["all_caught"] = not new
        return out

    def build(tab) -> dict:
        methods: dict = {}
        for m in METHODS:
            slots = tab.get(m)
            if not slots:
                continue
            enc = (a.get("encounters") or {}).get(m) or {}
            reqs = enc.get("requires") or []
            reach_seg = enc.get("opens_segment_reach")
            info: dict = {"requires": _requirement_text(reqs) or None,
                          "available_from_segment": reach_seg if reach_seg is not None else enc.get("available_from_segment"),
                          "segment_basis": (enc.get("opens_basis") or "reach") if reach_seg is not None else "levels"}
            if a.get("event") or enc.get("opens_basis") == "event":
                info.update(available_from_segment=None, segment_basis="event", note=EVENT_ONLY)
            elif note:
                info["note"] = note
            if enc.get("segment_conflict"):
                info["segment_conflict"] = enc["segment_conflict"]
            if m in ex.method_notes:
                info["rom_note"] = ex.method_notes[m]
            live = run or state is not None
            is_open, check, missing = _method_open(m, reqs, badges, bag, bag_flags) if live else (None, "", [])
            if live:
                info["open"] = is_open
                if check and reqs:
                    info["item_check"] = check
            if is_open is not True and reqs:
                info["opens"] = " + ".join(missing) if live and bag is not None and missing else _requirement_text(reqs)
            by_time = _time_tables(slots, tod)
            if by_time is None:
                info.update(pool(slots))
            else:       # chances are per time: one area is still one encounter whatever the time (D-520)
                info["levels"] = [min(x["min"] for x in slots), max(x["max"] for x in slots)]
                info["time_now"] = None
                info["unknown"] = ["time_now"]
                info["time_note"] = TIME_UNREAD
                rows: list[dict] = []
                for t, ts in by_time.items():
                    row = next((r for r in rows if r["_slots"] == ts), None)
                    if row is None:
                        rows.append(row := {"_slots": ts, "times": [], "hours": {}})
                    row["times"].append(t)
                    row["hours"][t] = tod["hours"].get(t)
                info["by_time"] = []
                for r in rows:
                    ts = r.pop("_slots")
                    info["by_time"].append({**r, **(pool(ts) if ts else {"families": [], "note": "no encounter then"})})
                if run:
                    info["all_caught"] = all(r.get("all_caught", True) for r in info["by_time"])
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
    flags = state is not None and bool(getattr(state, "flags", b""))
    def hide_note(g: dict, row: dict) -> dict:
        if "flag" in g:     # an object's hide flag: set = the Pokemon is not there (not yet shown, or already taken)
            row["flag"] = g["flag"]
            row["note"] = "given by a map object that is there only while its hide flag is clear (the story shows it)"
            if flags:
                row["shown"] = not state.flag(g["flag"])
        return row

    out["gifts"] = [hide_note(g, {k: g[k] for k in ("species", "species_name", "level", "map", "choice", "starter")
                                  if k in g}) for g in a.get("gifts") or []]
    out["statics"] = [hide_note(g, {**{k: g.get(k) for k in ("species", "species_name", "level", "map")},
                                    **({"starting_boosts": _static_boosts(g["start_boosts"])} if "start_boosts" in g else {})})
                      for g in a.get("statics") or []]
    out["trainers"] = _area_trainers(ex, a, state, mn)
    steps: dict = {}        # once per tile, not on each of a rival's variants there
    for name, rows in out["trainers"].items():
        for r in rows:
            for xy in r.pop("step_triggers", ()):
                if xy not in steps.setdefault(name, []):
                    steps[name].append(xy)
    if steps:
        out["step_triggers"] = steps
    run = getattr(active_run(), "run_id", None)
    _put_notes(out, [_wiki_text(ln, run) for i in ex.ids_of(aid) for ln in wiki_lines(ex, i)])
    return out


def wiki_lines(ex, area_id: str) -> list[str]:
    """The `- ` lines of the ROM wiki's page for the area (run.ask writes them), without the `- `; [] when absent."""
    try:
        body = (ex.dir.parent / "wiki" / "wiki" / "areas" / f"{area_id}.md").read_text(encoding="utf-8")
    except OSError:
        return []
    return [ln[2:] for ln in body.splitlines() if ln.startswith("- ")]


def _wiki_text(line: str, run_id: str | None) -> str:
    """A wiki line for the player: `<date> <run>/<eid>` dropped, a test run's tag moved to the end, and a line of
    another run than `run_id` (every keyed line when None) ends with "(from run <run>)": the wiki is the ROM's."""
    m = WIKI_KEY.fullmatch(line)
    if m is None:
        return line                     # not the tools' format (hand-written): whole, unmarked
    text = f"{m['topic'][1:]}: {m['text']}" if m["topic"] else m["text"]
    text = f"{text} {TEST_TAG}" if m["test"] else text
    return text if m["run"] == run_id else f"{text} (from run {m['run']})"


def _put_notes(out: dict, lines: list[str]) -> None:
    notes, total = [], 0
    for ln in reversed(lines):          # newest first; never cut a line, always keep the newest
        total += len(ln)
        if notes and total > WIKI_CHARS:
            break
        notes.append(ln)
    if notes:
        out["notes"] = notes[::-1]
    if len(notes) < len(lines):
        out["notes_left_out"] = len(lines) - len(notes)


# English words that are also boss names ("May"): a line names such a boss only as a name, never as "you may"
FUNCTION_WORDS = ("may", "will", "can", "might", "must", "shall")


def _names_boss(b, text: str) -> bool:
    """Whether a wiki line names the boss: its name in any case on word boundaries, or its id with or without the
    trailing number in the line's [topic] ("[tate-liza-plan]"). A name that is an English function word matches
    only in capitals ("MAY"), capitalised past a sentence's start ("then May used", not "May I suggest"), or at a
    sentence's start as a possessive or alone ("Q: May's Mudkip?", "A: May")."""
    def pat(s):     # "Tate&Liza" also matches "Tate and Liza" and "tate-liza"
        return r"\b" + r"\W+(?:and\W+)?".join(map(re.escape, re.findall(r"[^\W_]+", s))) + r"\b"
    name = b["name"]
    if name.casefold() not in FUNCTION_WORDS:
        if re.search(pat(name), text, re.I):
            return True
    elif re.search(pat(name.upper()), text) or any(
            not re.search(r"(?:^|[.!?:])\W*$", text[:m.start()]) or re.match(r"['’]s\b|\W*?(?:[.!?]|$)", text[m.end():])
            for m in re.finditer(pat(name.capitalize()), text)):
        return True     # a sentence starts at the line's start or after . ! ? or a "Q:" / "[topic]:" colon; there
        # the name counts only as a possessive ("May's") or alone to the sentence's end ("A: May")
    topic = re.match(r"\[([^\]]+)\]", text)
    ids = (b["id"], re.sub(r"-\d+$", "", b["id"]))
    return bool(topic) and any(re.search(pat(i), topic[1], re.I) for i in ids)


def _static_boosts(rows: list | None) -> str:
    """A scripted wild battle's starting stat stages in words."""
    return "unknown" if rows is None else "; ".join(
        {1: "", 3: "a second wild Pokémon in the battle: "}.get(r["battler"], "a Pokémon of yours: ")
        + _boost_words(r["boosts"]) for r in rows)


def _area_trainers(ex, a, state, mn) -> dict[str, list[dict]]:
    """The trainer_battle events on the area's maps (script_events.json) joined with trainers.json, by map name
    ("Name (group.num)" when several maps share that name). `beaten` is the game's trainer flag
    (absent with no state, null when the flags are not read); a beaten trainer's team is left out to keep a busy
    route short. Every rival variant (bosses.json: each starter's and player gender's fight) is listed, none picked:
    each carries its raw tags, for_starter and player_gender (when read), never compared with the run's."""
    ev = ex._load("script_events") or []
    ev = ev if isinstance(ev, list) else ev.get("events", [])
    maps = set(a.get("maps") or [])
    seen: dict = {}     # (trainer, map) -> its tiles: twins are two objects of one trainer
    for e in ev:
        if e.get("type") == "trainer_battle" and e.get("map") in maps:
            tid = e.get("trainer")      # no id: each tile is its own trainer
            key = (tid, e["map"]) if tid is not None else (None, e["map"], e.get("x"), e.get("y"), e.get("script"))
            tiles = seen.setdefault(key, (e, []))[1]
            if e.get("x") is not None and e.get("y") is not None and [e["x"], e["y"]] not in tiles:
                tiles.append([e["x"], e["y"]])
    trs = {t.get("id"): t for t in ex._load("trainers") or []}
    tags = {b.get("trainer"): b["variant"] for b in ex.bosses if b.get("variant")}
    boss_names = {b.get("trainer"): b["name"] for b in ex.bosses}
    name_of = {m: mn.get(m) or e.get("map_name") or m for (_, m, *_), (e, _) in seen.items()}
    shared = {n for n in name_of.values() if sum(v == n for v in name_of.values()) > 1}
    out: dict = {}
    for (tid, m, *_), (e, tiles) in sorted(seen.items(), key=lambda kv: (kv[0][1], (kv[1][1] or [[0, 0]])[0][::-1])):
        t = trs.get(tid)
        row: dict = {"name": " ".join(n for n in (t.get("class_name"), boss_names.get(tid, t.get("name"))) if n) if t
                     else e.get("trainer_name") or f"trainer {tid}", "at": tiles}
        if steps := ex.battle_triggers.get((m, tid)) or (tiles if e.get("source") == "coord" else []):
            row["step_triggers"] = steps        # area_info lists them once per map
        if not tiles:       # a map script starts the battle: no tile in the data
            row["at_unknown"] = True
        if t and t.get("double"):
            row["double"] = True
        row.update(_variant_tags(tags.get(tid)))    # a rival fight: the starter and player gender it is tagged for
        beaten: dict = {}
        if state is not None:
            known = getattr(state, "trainer_beaten", None)          # a bare state (no flags read) has none
            beaten["beaten"] = known(tid) if known and tid is not None else None
            if beaten["beaten"] is None:
                beaten["beaten_unknown"] = beaten_unknown(state, tid)
        if beaten.get("beaten") is not True:
            row["team"] = boost_lines([f"{p['species_name']} Lv{p['level']}" for p in t.get("party") or []], t) \
                if t else "unknown"
        row.update(beaten)
        # one name, several maps: the key names the "group.num" travel_to takes
        out.setdefault(f"{name_of[m]} ({m})" if name_of[m] in shared else name_of[m], []).append(row)
    return out


# -- species_info ---------------------------------------------------------------------------------
def _find_species(ex, name):
    if isinstance(name, int) or str(name).isdigit():
        sid = int(name)
        if sid in ex.species:
            return sid, []
    return _find(name, {s: v.get("name", "") for s, v in ex.species.items()},
                 lambda s: ", ".join(filter(None, [str(s), "/".join(dict.fromkeys(ex.species[s].get("types") or []))])))


def _locations(ex, sid) -> list[dict]:
    out = []
    for aid, a in ex.areas.items():
        for mk, tab in _map_tables(a).items():
            for m, slots in tab.items():
                hit = [x for x in slots if x["species"] == sid]
                if hit:
                    row = {"area": aid, "area_name": a["name"], "map": mk, "method": m,
                           "chance": round(sum(x.get("chance") or 0.0 for x in hit), 2),
                           "levels": [min(x["min"] for x in hit), max(x["max"] for x in hit)]}
                    if (by_time := _time_tables(slots, ex.time_of_day)) is not None:    # chances are per time
                        del row["chance"]
                        row["chance_by_time"] = {
                            t: round(sum(x.get("chance") or 0.0 for x in ts if x["species"] == sid), 2)
                            for t, ts in by_time.items()}
                    out.append(row)
    return out


def species_info(ex: Extracted, ledger=None, state=None, rules: Rules | None = None, name=None) -> dict:
    sid, sugg = _find_species(ex, name)
    if sid is None:
        return _unknown("species", name, sugg)
    sp = ex.species[sid]
    own = (getattr(state, "ability_overrides", None) or {}).get(sid)     # a game setting replaces the first ability
    fam = ex.families(rules)
    root = fam.get(sid, sid)
    members = sorted(s for s, f in fam.items() if f == root)
    out: dict = {"id": sid, "name": sp["name"], "types": sp.get("types"), "base": sp.get("base"),
                 "abilities": [own, *(sp.get("abilities") or [])[1:]] if own else sp.get("abilities"), "catch_rate": sp.get("catch_rate"),
                 "family": {"id": root, "name": ex.sname(root),
                            "members": [{"id": s, "name": ex.sname(s), "evolutions": [
                                {"method": e.get("method_name"), "param": e.get("param"),
                                 "target": e.get("target_name") or ex.sname(e.get("target")),
                                 **({"conditions": e["conditions"]} if e.get("conditions") else {})}
                                for e in ex.species[s].get("evolutions") or []]} for s in members]}}
    badges = badge_count(state, ledger)
    cap = level_cap(ex, rules, badges, ledger, state) \
        if (ledger is not None or state is not None) else None
    ls = ex.learnsets.get(str(sid)) or {}
    out["level_up"] = [{"level": lv, "move": mv} for lv, _id, mv in ls.get("level_up") or []
                       if cap is None or lv <= cap]
    _put_cap(out, cap, rules, state, ex, ledger)
    out["teachable"] = ls.get("teachable_names") or []
    out["locations"] = _label(ex, _locations(ex, sid), "area")
    out["gifts"], out["statics"] = [], []
    for aid, a in ex.areas.items():
        for key, dst in (("gifts", out["gifts"]), ("statics", out["statics"])):
            for g in a.get(key) or []:
                if g.get("species") in members:
                    dst.append({"area": aid, "area_name": a["name"], "species": g.get("species_name"),
                                "level": g.get("level")})
    out["gifts"], out["statics"] = _label(ex, out["gifts"], "area"), _label(ex, out["statics"], "area")
    if ledger is not None:
        dead = [p for p in ledger.dead if (ledger.party_mons.get(p) or {}).get("family") == root]
        out["run"] = {"family_caught": root in ledger.families_caught, "family_dead": bool(dead)}
    return out


# -- bosses ---------------------------------------------------------------------------------------
def _variant_tags(tag: dict | None) -> dict:
    """A rival fight's raw variant tags (story.py: the player's starter the script compares, the player gender), as
    `for_starter` / `player_gender`, each only when read; never compared with the run's own starter or gender."""
    tag = tag or {}
    return {k: tag[t] for k, t in (("for_starter", "starter"), ("player_gender", "player_gender")) if tag.get(t)}


def ability_one_of(ex, species_id, own=None) -> dict:
    """What a trainer mon with no set ability may have: slot 0 or 1, never the hidden slot (species.json).
    A species.json written before `hidden_ability` existed cannot tell the hidden slot: the list is flagged.
    `own`: what a game setting puts in slot 0."""
    sp = ex.species.get(species_id) or {}
    names = [a for a in [own or next(iter(sp.get("abilities") or []), None), *(sp.get("abilities") or [])[1:]] if a]
    if "hidden_ability" not in sp:
        return {"ability_one_of": names, "may_include_hidden": True}
    return {"ability_one_of": [a for a in names if a != sp["hidden_ability"]]}


def _boss_at(ex, trainer, mn) -> list[dict]:
    """Where the boss's battle starts: its trainer_battle event(s) in script_events.json (a rival may stand in several
    places), `step_trigger` on a tile that starts it when stepped on (triggers.json's too); empty when the data has none."""
    ev = ex._load("script_events") or []
    ev = ev if isinstance(ev, list) else ev.get("events", [])
    seen: dict = {}
    for e in ev:
        if e.get("type") == "trainer_battle" and trainer is not None and e.get("trainer") == trainer:
            seen.setdefault((e.get("map"), e.get("x"), e.get("y")), e)
    for (m, t), tiles in ex.battle_triggers.items():
        for x, y in tiles if t == trainer else ():
            seen.setdefault((m, x, y), {"source": "coord"})
    return [{"map": m, "map_name": mn.get(m) or e.get("map_name") or m, "x": x, "y": y,
             **({"step_trigger": True} if e.get("source") == "coord" else {})}
            for (m, x, y), e in seen.items()]


TEAM_NOTE = ("`team` is the trainer's party list (its team sheet), not the order it sends them out; in a double "
             "battle the first two are not necessarily the two leads")


def _boost_words(boosts: dict) -> str:
    return ", ".join(f"{STAT_NAMES[k]} +{v}" for k, v in boosts.items())


def starting_boosts(tr: dict | None, vanilla: bool = False) -> tuple[list[dict | None], str]:
    """(the stat stages each of a trainer's Pokémon starts the battle with, in party order (None: not sure of them);
    the same in words), from trainers.json's start_boosts. `vanilla`: an engine without such a command."""
    party = (tr or {}).get("party") or []
    rows = (tr or {}).get("start_boosts", ...)
    if rows is ... and vanilla:
        rows = []
    if rows is ...:
        return [None] * len(party), "not extracted for this ROM: a foe may start with raised stats"
    if rows is None:
        return [None] * len(party), "unknown: a foe may start with raised stats"
    if not rows:
        return [{} for _ in party], "none"
    # battlers: 0 and 2 the player's side, 1 and 3 the foe's
    said = "; ".join((f"the {'first' if r['battler'] == 1 else 'second'} foe sent out" if r["battler"] % 2 else
                      f"your {'first' if r['battler'] == 0 else 'second'} Pokémon")
                     + f" starts with {_boost_words(r['boosts'])}" for r in rows)
    if not any(r["battler"] % 2 for r in rows):
        return [{} for _ in party], said
    if len(party) == 1:
        return [next((r["boosts"] for r in rows if r["battler"] == 1), {})], said
    return [None] * len(party), said + " (which Pokémon that is, is not in the data)"


def boost_lines(lines: list[str], tr: dict | None) -> list[str]:
    """A team's lines with what each Pokémon starts the battle with; a trainer without any keeps them as they are."""
    if not (tr or {}).get("start_boosts"):
        return lines + (["starting stat boosts unknown"] if tr and tr.get("start_boosts", ()) is None else [])
    each, said = starting_boosts(tr)
    if None in each or not any(each):
        return lines + [said]
    return [ln + (f" (starts with {_boost_words(b)})" if b else "")
            for ln, b in zip(lines, each)]


def _trainer_row(ex, tid) -> dict | None:
    return next((t for t in ex._load("trainers") or [] if t.get("id") == tid), None)


def _team_lines(team: list[dict] | None, tr: dict | None = None) -> list[str]:
    """A team in one line per Pokémon: "Dewgong Lv65 @ Leftovers: Surf, Ice Beam", with `tr`'s starting boosts."""
    return boost_lines([f"{t['species_name']} Lv{t['level']}" + (f" @ {t['item_name']}" if t.get("item_name") else "")
                        + (": " + ", ".join(m for m in t["move_names"] if m) if any(t.get("move_names") or ()) else "")
                        for t in team or []], tr)


def _pick(b, state) -> dict:
    """When the boss's script picks this team, and whether that holds now (null: not read)."""
    return {"when": b["when"], "applies": team_applies(b, state)} if "when" in b else {}


def _flag_notes(ex, sheets) -> dict:
    """{flag: whose script sets it} for the flags that pick between these teams."""
    scripts: dict = {}
    for e in ex._load("script_events") or [] if any(b.get("when") for b in sheets) else ():
        if e.get("type") == "trainer_battle":
            scripts.setdefault(e.get("script"), set()).add(e.get("trainer"))
    name = {b.get("trainer"): b["name"] for b in ex.bosses}
    setters = (ex._load("flag_setters") or {}).get("setters") or {} if scripts else {}
    out = {}
    for f in dict.fromkeys(c["flag"] for b in sheets for p in b.get("when") or [] for c in p if "flag" in c):
        who = sorted({name[t] for r in setters.get(str(f)) or [] for t in scripts.get(r.get("script"), ()) if t in name})
        if who:
            out[str(f)] = f"set in the script of the battle with {' / '.join(who)}"
    return {"flags": out} if out else {}


def _sheet_ability(ex, t, state) -> dict:
    """A trainer mon's ability: the game reads it by slot, as for any Pokémon, so a setting that replaces slot 0 holds."""
    own = (getattr(state, "ability_overrides", None) or {}).get(t.get("species"))
    if not t.get("ability_name"):
        return ability_one_of(ex, t.get("species"), own)
    first = next(iter((ex.species.get(t.get("species")) or {}).get("abilities") or []), None)
    return {"ability": own if own and t["ability_name"] == first else t["ability_name"]}


def _boss_view(ex, b, rules=None, state=None) -> dict:
    mn = _map_names(ex)
    tr = _trainer_row(ex, b.get("trainer"))
    each, starts = starting_boosts(tr, ex.vanilla)
    each += [None] * (len(b.get("team") or []) - len(each))
    no_items = rules is not None and not rules.trainer_items
    out = {"id": b["id"], "name": b["name"], "class": b.get("class_name"), "kind": b.get("kind"),
           "segment": b.get("segment"), "cap": b.get("cap"),
           **({"rematch": b["rematch"]} if "rematch" in b else {}), **_pick(b, state),
           "maps": [mn.get(m) or m for m in b.get("maps") or []],
           "at": (at := _boss_at(ex, b.get("trainer"), mn)), **({} if at else {"at_unknown": True}),
           **({"items": [], "items_note": NO_TRAINER_ITEMS} if no_items else
              {"items": [i["item_name"] for i in tr.get("items") or [] if i.get("item_name")] if tr else "unknown"}),
           "team": [{"species": t["species_name"], "species_id": t.get("species"), "level": t["level"], "moves": t.get("move_names"),
                     "item": t.get("item_name"),
                     **_sheet_ability(ex, t, state),
                     **{k: t[k] for k in ("ability_basis", "nature") if t.get(k)},
                     **({"starting_boosts": up} if up else {}),
                     "ivs": t.get("ivs")} for t, up in zip(b.get("team") or [], each)],
           "starting_boosts": starts, "team_note": TEAM_NOTE,
           **_variant_tags(b.get("variant"))}
    areas = dict.fromkeys(a for m in b.get("maps") or [] if (a := ex.map_area.get(m)))
    run = getattr(active_run(), "run_id", None)
    _put_notes(out, [_wiki_text(ln, run) for a in areas for i in ex.ids_of(a) for ln in wiki_lines(ex, i)
                     if _names_boss(b, _wiki_text(ln, m["run"] if (m := WIKI_KEY.fullmatch(ln)) else None))])
    return out


def _fight_key(b) -> tuple:
    """A fight (D-289): same normalised name, same segment and same maps (empty maps: name and segment alone)."""
    return _norm(b["name"]), b.get("segment"), tuple(sorted(b.get("maps") or []))


def _others(ex, rest, said=None, state=None) -> dict:
    """The name's other teams, each in full (compact lines) with what it is. `said`: {id: what} of the fights whose
    place in the run is known (`_fights`)."""
    mn = _map_names(ex)

    def what(b) -> str:
        if b.get("rematch"):        # without `when` no script condition says so (story.py goes by the level then)
            return "rematch: " + ("only after this boss's first fight" if "when" in b else
                                  "judged by its level, above every team of this boss's first fight")
        if "rematch" in b:
            return "not known whether it can come up in this boss's first fight"
        if not b.get("segment"):
            return "not known when it is fought"
        return (said or {}).get(b["id"], "another fight")
    return {"other_teams": [{"id": b["id"], "segment": b.get("segment"), "what": what(b),
                             **(_pick(b, state) if not b.get("rematch") else {}),
                             "maps": [mn.get(m) or m for m in b.get("maps") or []],
                             **_variant_tags(b.get("variant")), "team": _team_lines(b.get("team"), _trainer_row(ex, b.get("trainer")))}
                            for b in rest]} if rest else {}


def _same_fight(ex, boss) -> list[dict]:
    """Every team of a boss's fight: its key's (D-289) and those its segment's script picks between."""
    ids = next(({t["boss"] for t in s.get("teams") or []} for s in ex.segments if s.get("id") == boss.get("segment")), set())
    ids = ids if boss["id"] in ids else set()
    return [b for b in ex.bosses if b["id"] == boss["id"] or b["id"] in ids or
            boss.get("segment") and _fight_key(b) == _fight_key(boss)]


def _fight_view(ex, sheets, rest=(), rules=None, state=None, said=None) -> dict:
    """One fight (D-289): a single sheet flat as boss_info always gave it, several in `sheets`; `rest` (the name's
    other entries) as compact `other_teams`. No sheet is left out, by the run's starter or by `applies`."""
    other = _others(ex, rest, said, state)
    if len(sheets) == 1:
        return {**_boss_view(ex, sheets[0], rules, state), **_flag_notes(ex, sheets), **other}
    views = [_boss_view(ex, b, rules, state) for b in sheets]
    shared = {}                 # what every sheet says alike is said once
    for k in ("team_note", "notes", "notes_left_out"):
        if all(k in v and v[k] == views[0][k] for v in views):
            shared[k] = views[0][k]
            for v in views:
                del v[k]
    note = ("several teams for this one fight: the game picks one by `when` at the moment you talk to the boss; `applies` "
            "is that read now (null: not read) and changes as the flags do. Plan against every team here"
            if any("when" in b for b in sheets) else
            "several team sheets for this one fight (variants, e.g. by the player's starter): which one "
            "you face is the player's call")
    return {"name": sheets[0]["name"], "segment": sheets[0].get("segment"), "sheets": views, "note": note,
            **_flag_notes(ex, sheets), **shared, **other}


def _fights(ex, ledger, state, hits) -> tuple[list[dict] | None, dict]:
    """(a name's upcoming fight (D-289), None when all are behind the run; {id: what} of every fight).
    The name's fights go in segment order, then bosses.json order within a segment (the order the story reaches them).
    A fight is beaten when the game's trainer flag of one of its teams says so; flags unread: when the run's log has its
    trainer id won, then by the count of won battles that name the boss without an id (a rival renamed "Rival": by the
    text his ROM name gives; a battle that may have been his leaves the rest not known). No log either: a fight of an
    earlier segment is passed over, not known beaten. Upcoming: the first unbeaten one after the last beaten."""
    segs = ex.segments
    order = {s.get("id"): i for i, s in enumerate(segs)}
    fights: dict = {}
    for b in hits:
        if b.get("segment"):
            fights.setdefault(_fight_key(b), []).append(b)
    keys = sorted(fights, key=lambda k: order.get(k[1], len(segs)))      # stable: keeps the json order
    badges = badge_count(state, ledger)
    flag = getattr(trusted(state, badges), "trainer_beaten", None) or (lambda tid: None)
    battles = getattr(ledger, "trainer_battles", None)
    ids = [b for b in getattr(ledger, "trainer_begun", None) or [] if b.get("outcome") == "won" and b.get("trainer_id") is not None]
    won = {b["trainer_id"] for b in ids}
    anon = Counter(t for _, t, o, *_ in battles or () if o == "won" and t) - Counter(b.get("trainer") for b in ids)

    def text(b) -> str:         # the battle text the ROM's class and name give
        return " ".join(f"{b.get('class_name') or ''} {b.get('rom_name', b.get('name')) or ''}".casefold().split())
    blank = [b for b in hits if "rom_name" in b]
    others = {text(x) for x in ex._load("trainers") or [] if x.get("party") and x.get("id") not in {b.get("trainer") for b in blank}} if blank else set()
    # a text another trainer shares, or his class with a name no trainer has (the one the player typed?)
    unsure = any((s := " ".join(t.casefold().split())) == text(b) and s in others or s != text(b) and s not in others
                 and s not in map(text, blank) and s.startswith(f"{b.get('class_name') or ''} ".casefold())
                 for t in anon for b in blank)
    wins = {n: sum(c for t, c in anon.items() if any(
        (" ".join(t.casefold().split()) == text(b) and text(b) not in others) if "rom_name" in b else _beat(b, t)
        for b in hits if b.get("rom_name", b["name"]) == n)) for n in {b.get("rom_name", b["name"]) for b in hits}}
    cur = segment_index(segs, badges, ex.bosses) if badges is not None else 0
    cur = min(badges, len(segs)) if cur is None else cur
    said, left, last = {}, [], -1
    for i, key in enumerate(keys):
        read = [flag(b["trainer"]) if b.get("trainer") is not None else None for b in fights[key]]
        beaten = True in read or None in read and any(b.get("trainer") in won for b in fights[key])
        name = fights[key][0].get("rom_name", fights[key][0]["name"])
        if not beaten and None in read and wins[name] > 0:
            beaten, wins[name] = True, wins[name] - 1
        if beaten:
            said[key], last = "beaten", i
        elif battles is None and None in read and order.get(key[1], len(segs)) < cur:
            said[key] = "in an earlier segment (not known whether it was beaten)"
        else:
            left.append((i, key))
            if unsure and None in read:
                said[key] = "not known whether it was beaten"
    now = next((key for i, key in left if i > last), left[0][1] if left else None)
    for i, key in left:
        said.setdefault(key, "upcoming fight" if key == now else "later fight" if i > last else "not beaten, though a later one is")
    return _same_fight(ex, fights[now][0]) if left else None, {b["id"]: said[key] for key, bs in fights.items() for b in bs}


def _upcoming_fight(ex, ledger, state, hits, rules=None) -> dict:
    """A name's upcoming fight in full and its other teams."""
    sheets, said = _fights(ex, ledger, state, hits)
    now = trusted(state, badge_count(state, ledger))
    if sheets:
        what = said.get(sheets[0]["id"], "")
        return {**_fight_view(ex, sheets, [b for b in hits if b not in sheets], rules, now, said),
                **({"beaten_unknown": f"{what}: a won battle in the run's log may have been this rival's"}
                   if what.startswith("not known") else {})}
    return {"name": hits[0]["name"], "note": f"every fight of {hits[0]['name']} is behind the run (beaten or an "
                                             "earlier segment)", **_others(ex, hits, said, now)}


def boss_info(ex: Extracted, ledger=None, state=None, rules: Rules | None = None, name_or_id=None) -> dict:
    """A boss by exact id (that sheet, the name's other teams beside it) or by name: every sheet of the name's
    upcoming fight (D-289). `cap` is the boss's own segment cap, `level_cap` the one in force."""
    out = _boss_info(ex, ledger, state, rules, name_or_id)
    if "error" not in out:
        _put_cap(out, _cap(ex, ledger, state, rules), rules, state, ex, ledger)
    return out


def _boss_info(ex, ledger, state, rules, name_or_id) -> dict:
    bosses = ex.bosses

    def _one(b) -> dict:        # the one sheet asked for in full, and every other team of the name
        same = _same_fight(ex, b)
        rest = [x for x in bosses if x is not b and (x in same or x["name"] == b["name"])]
        n = badge_count(state, ledger)      # nothing read: no fight is called earlier or later
        said = {} if n is None and ledger is None else _fights(ex, ledger, state, [b, *rest])[1]
        said, now = said | {x["id"]: "same fight" for x in same}, trusted(state, n)
        return {**_boss_view(ex, b, rules, now), **_flag_notes(ex, same), **_others(ex, rest, said, now)}
    by_id = {b["id"]: b for b in bosses}
    name_or_id = name_or_id if name_or_id in by_id else ex.old_ids.get(name_or_id, name_or_id)
    if name_or_id in by_id:
        return _one(by_id[name_or_id])
    q = _norm(name_or_id)
    same_id = [b for b in bosses if _norm(b["id"]) == q]     # "MAY-529", "may 529": an id in another spelling
    if len(same_id) == 1:
        return _one(same_id[0])
    hits = [b for b in bosses if _norm(b["name"]) == q or _norm(b["id"]) == q]
    # every fight of that name stays (no starter or gender picks one): which one applies is the player's call
    if any(b.get("segment") for b in hits):
        return _upcoming_fight(ex, ledger, state, hits, rules)
    if len(hits) == 1:
        return _one(hits[0])
    if len(hits) > 1:
        mn = _map_names(ex)
        return {"error": f"{name_or_id!r} matches several bosses; pass an id",
                "did_you_mean": [b["id"] for b in hits],       # every match: a rival's late fights come last
                "matches": [{"id": b["id"], "name": b["name"], "class": b.get("class_name"),
                             "segment": b.get("segment"), "kind": b.get("kind"),
                             "maps": [mn.get(m) or m for m in b.get("maps") or []],
                             "team": _team_lines(b.get("team"), _trainer_row(ex, b.get("trainer"))),
                             **_variant_tags(b.get("variant"))}
                            for b in hits], "team_note": TEAM_NOTE}
    trs = {f"{slug(t['name'])}-{t['id']}": t for t in ex._load("trainers") or [] if t.get("party") and t.get("name")}
    picks = [k for k, t in trs.items() if k == name_or_id or _norm(t["name"]) == q]    # no boss: any trainer
    if len(picks) == 1:
        t = trs[picks[0]]
        return {**_boss_view(ex, {"id": picks[0], "kind": "trainer", "trainer": t["id"], "name": t["name"],
                                  "class_name": t.get("class_name"), "maps": t.get("maps") or [], "segment": None,
                                  "cap": None, "team": t["party"]}, rules, state), "boss": False}
    if picks:
        mn = _map_names(ex)
        return {"error": f"{name_or_id!r} matches several trainers; pass an id", "did_you_mean": picks,
                "matches": [{"id": k, "segment": None, "kind": "trainer", "boss": False,
                             "class": trs[k].get("class_name"),
                             "maps": [mn.get(m) or m for m in trs[k].get("maps") or []],
                             "team": _team_lines(trs[k]["party"], trs[k])} for k in picks], "team_note": TEAM_NOTE}
    ids = {b["id"]: b["name"] for b in bosses}
    pool = list(ids) + [b["name"] for b in bosses]
    return _unknown("boss", name_or_id, difflib.get_close_matches(str(name_or_id).lower(), pool, n=5, cutoff=0.5))


def next_boss(ex: Extracted, ledger=None, state=None, rules: Rules | None = None) -> dict:
    won = getattr(ledger, "run_status", None) == "won"
    if won or (not getattr(ledger, "run_over", False) and league_victory(
            ex.segments, ex.bosses, getattr(ledger, "trainer_begun", None))):
        return {"status": "won", "completed": True, "badges": badge_count(None, ledger), "segment": None, "cap": None}
    badges = badge_count(state, ledger)
    if badges is None and state is not None:      # no count to go by: no guess at the boss
        why = ("the game reads badges the run's log has not recorded yet (an action records them)"
               if getattr(state, "badges", None) else "the badges cannot be read")
        error = f"{why}, so the next boss is unknown; use boss_info by name"
        if lifted(ex, rules, None, ledger):
            return {"badges": None, "segment": None, "cap": None, "cap_lifted": LIFTED, "unknown": ["badges", "segment"],
                    "error": error}
        return {"badges": None, "segment": None, "cap": None, "unknown": ["badges", "segment", "cap"], "error": error}
    assumed = badges is None
    n = badges or 0
    segs = live_segments(ex.segments, state, n)
    if n >= len(segs) or not segs:
        return {"error": "no further boss (all gyms beaten)", "badges": n, "did_you_mean": []}
    battles = getattr(ledger, "trainer_battles", None)
    owned = getattr(state, "badges", None)
    i = unbeaten_low(segs, segment_index(segs, n, ex.bosses, battles), n, owned)
    cap = level_cap(ex, rules, n, ledger, state)     # known past the last badge with level_cap.league "champion"
    up = {"cap_lifted": LIFTED} if lifted(ex, rules, n, ledger) else {}
    if cap is not None and (unsure := _unsure(ex, rules, n, ledger, state)):
        up["cap_unsure"] = unsure
    if i is None:       # past the last badge without proof of which league boss was beaten
        return {"badges": n, "segment": None, "cap": cap, **up,
                "unknown": ["segment"] + (["cap"] if cap is None and "cap_lifted" not in up else []),
                "error": "past the last badge the run's log cannot tell which league boss is next; use boss_info "
                         "by name", "did_you_mean": [s.get("boss") for s in segs[n:] if s.get("boss")]}
    seg = segs[i]
    by_id = {b["id"]: b for b in ex.bosses}
    boss = by_id.get(seg.get("boss"))
    out = {"badges": n, "segment": seg.get("id"), "cap": cap, **up}
    if assumed:
        out["assumed_badges"] = 0
    if boss is None:
        return {**out, "error": f"segment {seg.get('id')} has no boss", "did_you_mean": []}
    sheets = _same_fight(ex, boss)
    rest = [b for b in ex.bosses if _norm(b["name"]) == _norm(boss["name"]) and b not in sheets]
    out["boss"] = _fight_view(ex, sheets, rest, rules, trusted(state, n))
    return out


# -- items ----------------------------------------------------------------------------------------
def _find_item(ex, name, bag=None):
    """(id, []) or (None, suggestions). A name two items share means the one `bag` (bag_counts) holds; with neither in
    it, or the bag unread, no guess: the suggestions carry the ids."""
    if isinstance(name, int) or str(name).isdigit():
        iid = int(name)
        if iid in ex.items:
            return iid, []
    iid, sugg = _find(name, {i: v.get("name", "") for i, v in ex.items.items()})
    if iid is None and isinstance(sugg, _Ambiguous):
        held = [i for i, v in ex.items.items() if (bag or {}).get(i) and f"{v.get('name', '')} ({i})" in sugg]
        if held:
            return pick_id(held, bag), []
    return iid, sugg


def _namesakes(ex, iid) -> dict:
    """`same_name`: the ids of the other items that have this one's name; {} when none has."""
    name = ex.items[iid].get("name")
    ids = [i for i, v in ex.items.items() if name and i != iid and v.get("name") == name]
    return {"same_name": ids} if ids else {}


def find_item(ex: Extracted, ledger=None, state=None, rules: Rules | None = None, name=None, flag_set=None,
              bag: dict | None = None, gen=None) -> dict:
    iid, sugg = _find_item(ex, name, bag)
    if iid is None:
        return _unknown("item", name, sugg)
    it = ex.items[iid]
    out: dict = {"id": iid, "name": it["name"], "price": it.get("price"), **_namesakes(ex, iid), "shops": [], "item_balls": [],
                 "hidden": [], "gifts": []}
    dst = {"shop": "shops", "item_ball": "item_balls", "hidden_item": "hidden", "gift_item": "gifts",
           "obstacle_item": "obstacles"}
    mn = _map_names(ex)
    for s in it.get("sources") or []:
        row = {k: s.get(k) for k in ("area_id", "map_name", "x", "y", "segment", "flag", "condition", "badge", "badges_needed",
                                 "quantity", "obstacle", "one_of_several")
               if s.get(k) is not None}
        if mn.get(s.get("map")):        # the name travel_to takes ("Rustboro City: Mart"), not only the town's
            row["map_name"] = mn[s["map"]]
        if "area_id" in row:
            row["area_name"] = (ex.areas.get(row["area_id"]) or {}).get("name")
        if flag_set is not None and s.get("flag") is not None:
            try:
                row["taken"] = bool(flag_set(s["flag"]))
            except Exception:  # noqa: BLE001 - flags unreadable: leave it out
                pass
        out.setdefault(dst.get(s.get("type"), "gifts"), []).append(row)
    kinds = [k for k in dst.values() if k in out]
    for k in kinds:
        out[k] = _label(ex, out[k], "area_id")
    if not any(out[k] for k in kinds):
        out["note"] = "no known source in the ROM data"
    if bag is not None:
        out["in_bag"] = bag.get(iid, 0)
    return out


def _ball_rule(it, gen: int, ball_gens: dict | None = None) -> dict | None:
    if it.get("pocket") != "Poké Balls":          # by the item data: Smoke/Light/Iron Ball and Snowball are not balls
        return None
    from pipeline.battle.catching import CatchContext, _n, ball_modifier
    gen = (ball_gens or {}).get(_n(it["name"]), gen)        # the ball's own configured gen, as catch_options
    triggers = {
        "Net Ball": ("target is Bug or Water type", CatchContext(target_types=["Bug"])),
        "Dusk Ball": ("night or in a cave", CatchContext(is_night=True)),
        "Quick Ball": ("first turn of the battle", CatchContext(turn=1)),
        "Repeat Ball": ("this species already caught", CatchContext(family_caught=True)),
        "Dive Ball": ("surfing or fishing", CatchContext(surfing_or_fishing=True)),
        "Lure Ball": ("fishing", CatchContext(fishing=True)),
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


def holdable_info(rec: dict) -> tuple[bool | str, str]:
    """(holdable, basis): the game's own give check is ItemInfo ``importance == 0``. Mail opens the mail-writing
    screen (not supported yet); Key Items with importance 0 (Exp. Share, Dynamax Band) are "unverified"."""
    name, imp = rec.get("name") or "", rec.get("importance")
    if imp is None:
        return "unverified", "no importance in items.json"
    if name.endswith(" Mail") or rec.get("pocket") == "Mail":
        return False, "mail: giving opens the mail-writing screen; mail needs 5c-3b"
    if imp:
        return False, f"importance {imp}: the game refuses to give it ({rec.get('pocket')})"
    if rec.get("pocket") == "Key Items":
        return "unverified", "Key Item with importance 0: the game's response decides"
    return True, "importance 0 (the game's give check)"


def item_info(ex: Extracted, ledger=None, state=None, rules: Rules | None = None, name=None,
              bag: dict | None = None, gen: int | None = None, ball_gens: dict | None = None) -> dict:
    """`ball_gens`: {ball: gen} for balls whose rule this ROM sets apart from `gen` (mechanics.rules_for)."""
    iid, sugg = _find_item(ex, name, bag)
    if iid is None:
        return _unknown("item", name, sugg)
    it = dict(ex.items[iid])
    it["id"] = iid
    it.update(_namesakes(ex, iid))
    it.pop("sources", None)
    rule = _ball_rule(it, gen if gen is not None else 9, ball_gens)
    if rule:
        if gen is None:
            rule["gen_assumed"] = True
        it["ball"] = rule
    it["holdable"], it["holdable_basis"] = holdable_info(it)
    if bag is not None:
        it["in_bag"] = bag.get(iid, 0)
    return it


# -- bag, team, pc (live reads handed in by the caller; spec "Lookup tools") ---------------------------
STAT_NAMES = {"hp": "HP", "atk": "Attack", "def": "Defense", "spa": "Sp. Atk", "spd": "Sp. Def", "spe": "Speed",
              "acc": "accuracy", "eva": "evasion", "crit": "critical-hit rate"}
ALL_STATUS = {"poison", "burn", "freeze", "sleep", "paralysis", "confusion"}
NO_EMULATOR = {"error": "no emulator"}


def status_name(status: int) -> str | None:
    """STATUS1 in words, decoded by the battle reader's one bit table (frostbite included)."""
    return _STATUS_WORDS.get(decode_status(status)["name"])


_STATUS_WORDS = {"slp": "sleep", "tox": "bad poison", "psn": "poison", "brn": "burn", "frz": "freeze",
                 "par": "paralysis", "frb": "frostbite"}


def _stages(d: dict) -> str:
    vals = set(d.values())
    if len(d) >= 5 and len(vals) == 1:
        return f"+{vals.pop()} all stats in battle"
    return ", ".join(f"+{v} {STAT_NAMES.get(k, k)} in battle" for k, v in d.items())


def _owned_badge(state, ledger, need: int) -> bool | None:
    b = getattr(state, "badges", None)
    if isinstance(b, (list, tuple, set)):
        return need in b
    n = badge_count(state, ledger)
    return None if n is None else n >= need


def effect_line(it: dict, state=None, ledger=None, hm_badges: dict[str, int] | None = None) -> str:
    """One line on what an item does, from items.json `effect`, `tm_move_name` and `hold_effect_name`."""
    e = it.get("effect") or {}
    parts = []
    if e.get("heal_full"):
        parts.append("fully restores HP")
    if "heal_hp" in e:
        parts.append(f"heals {e['heal_hp']} HP")
    if "heal_percent" in e:
        parts.append(f"heals {e['heal_percent']}% of max HP")
    cure = e.get("cure")
    if cure:
        parts.append("cures all status conditions" if ALL_STATUS <= set(cure) else "cures " + ", ".join(cure))
    if "revive" in e:
        parts.append(f"revives a fainted Pokémon to {'full' if e['revive'] == 'full' else 'half'} HP")
    if isinstance(e.get("pp"), dict):
        amt = e["pp"].get("amount")
        parts.append(f"restores {'all' if amt == 'full' else amt} PP of "
                     f"{'every move' if e['pp'].get('all_moves') else 'one move'}")
    if e.get("level_up"):
        parts.append("raises a Pokémon by one level")
    if e.get("ev"):
        parts.append(", ".join(f"+{v} {STAT_NAMES.get(k, k)} EV" for k, v in e["ev"].items()))
    if e.get("stat_stage"):
        parts.append(_stages(e["stat_stage"]))
    if e.get("evolution"):
        parts.append("evolves certain Pokémon")
    move = it.get("tm_move_name")
    if move:
        line = f"teaches {move}"
        need = (hm_badges or field_move_badges(None)).get(move) if str(it.get("name", "")).lower().startswith("hm") \
            else None
        if need is not None:
            own = _owned_badge(state, ledger, need)
            if own is not None:
                line += f"; field use needs badge {need} ({'owned' if own else 'not owned'})"
        parts.append(line)
    if not parts and it.get("hold_effect_name") not in (None, "", "NONE"):
        parts.append(f"held: {it['hold_effect_name']}")
    if not parts:
        parts.append(" ".join(str(it.get("description") or "").split()))
    return "; ".join(p for p in parts if p)


def bag(ex: Extracted, ledger=None, state=None, rules: Rules | None = None, pocket=None,
        contents=None, flags=None) -> dict:
    """Pockets by name with items (name, qty, effect). `contents` is `read_bag`'s result, `flags` is
    `pocket_flags(profile)` ({pocket: unverified})."""
    if contents is None:
        return dict(NO_EMULATOR)
    names = list(contents)
    if pocket is not None:
        key, sugg = _find(pocket, {n: n for n in names})
        if key is None:
            return _unknown("pocket", pocket, sugg)
        names = [key]
    out: dict = {"pockets": {}, "not_discovered": []}
    for n in names:
        rows = contents[n]
        if not isinstance(rows, list):
            out["not_discovered"].append(n)
            continue
        items = []
        for r in rows:
            it = ex.items.get(r["id"]) or {"name": r["name"]}
            hold, basis = holdable_info(it)
            items.append({"name": r["name"], "qty": r["qty"], "effect": effect_line(it, state, ledger, ex.hm_badges),
                          "holdable": hold, "holdable_basis": basis})
        out["pockets"][n] = {"unverified": bool((flags or {}).get(n, False)), "items": items}
    return out


def _types(rec: dict) -> list[str]:
    seen = []
    for t in rec.get("types") or []:
        if t not in seen:
            seen.append(t)
    return seen


def _ability(rec: dict, slot: int) -> str | None:
    ab = [a for a in (rec.get("abilities") or [])]
    if not ab:
        return None
    pick = ab[slot] if 0 <= slot < len(ab) else None
    if not pick or pick in ("None", "-------", "-"):
        pick = ab[0]
    return pick


def _move_row(tables, mid: int, pp: int | None, bonus: int = 0) -> dict:
    row: dict = {"id": mid, "pp": pp}
    if tables is None:
        return row
    try:
        from pipeline.rom.tables import CATEGORIES, type_name
        m = tables.move(mid)
        row.update(name=m.name, type=type_name(tables, m.type, str(m.type)), category=CATEGORIES.get(m.category),
                   power=m.power, accuracy=m.accuracy, max_pp=m.pp * (5 + bonus) // 5)   # +20% of base per PP Up
    except Exception:  # noqa: BLE001 - an unknown move id stays a bare row
        pass
    return row


def _mon_view(ex, mon, ledger, rules, cap, state, tables, detail: bool = True) -> dict:
    from pipeline.battle.state import NATURES
    from pipeline.state.storage import exp_to_next

    if isinstance(mon, dict):
        return {"bad_checksum": True}
    rec = ex.species.get(mon.species) or {}
    out: dict = {"nickname": mon.nickname, "species": rec.get("name") or f"species {mon.species}",
                 "species_id": mon.species, "types": _types(rec), "level": mon.level or None}
    if mon.is_egg:
        out["egg"] = True
        if isinstance(getattr(mon, "friendship", None), int):     # an Egg's friendship byte is its egg cycles left
            # shortcut: 255 steps a cycle (daycare.c, Gen 3 and expansion 1.9.3), not read from the ROM; Flame Body halves it
            out["hatch"] = f"egg, about {(mon.friendship + 1) * 255} steps to hatch"
    out.update(hp=mon.hp, max_hp=mon.max_hp, status=status_name(mon.status))
    out["nature"] = NATURES[mon.nature % 25]
    out["ability"] = (mon.ability_slot == 0 and (getattr(state, "ability_overrides", None) or {}).get(mon.species)) \
        or _ability(rec, mon.ability_slot)
    held = ex.items.get(mon.held_item) if mon.held_item else None
    out["held_item"] = ({"id": mon.held_item, "name": held["name"], "effect": effect_line(held, state, ledger, ex.hm_badges)}
                        if held else ({"id": mon.held_item, "name": f"item {mon.held_item}"} if mon.held_item else None))
    out["moves"] = [_move_row(tables, mv, pp, b) for mv, pp, b in zip(mon.moves, mon.pp, mon.pp_bonuses) if mv]
    if detail:
        nxt = None
        if mon.level and mon.level < 100 and rec.get("growth_rate"):
            nxt = exp_to_next(mon.level, mon.exp, rec["growth_rate"])
        out.update(exp=mon.exp, exp_to_next=nxt, stats=mon.stats or None, ivs=mon.ivs, evs=mon.evs, shiny=mon.shiny)
    standing: dict = {}
    if ledger is not None:
        standing["dead"] = ledger.key(mon) in ledger.dead
        # as engine._is_dead: 0 HP counts as dead, unread HP (None) and an Egg do not
        if not standing["dead"] and mon.hp is not None and mon.hp <= 0 and not mon.is_egg:
            standing.update(dead=True, dead_note="at 0 HP, so it counts as dead; the run's log holds no death for it")
        got = ledger.party_mons.get(ledger.key(mon))
        if got:
            area = got.get("area_key")
            standing["obtained"] = {"via": got.get("via"),
                                    "area": (ex.areas.get(area) or {}).get("name", area) if area else None}
            if "via" not in got and ledger.battle_open:
                standing["obtained"]["note"] = "just caught: the log takes the catch when its battle ends"
    if cap is not None and mon.level and not mon.is_egg:
        standing["over_cap"] = mon.level > cap
        standing["level_cap"] = cap
    if standing:
        out["standing"] = standing
    return out


def _cap(ex, ledger, state, rules):
    if ledger is None and state is None:
        return None
    return level_cap(ex, rules, badge_count(state, ledger), ledger, state)


def _partner(state, ledger) -> set[int]:
    return partner_slots(getattr(state, "battle_format", None), state.party, ledger, getattr(state, "party_order", "team"))


def team(ex: Extracted, ledger=None, state=None, rules: Rules | None = None, tables=None) -> dict:
    """The party in full. `tables` (RomTables-like, `.move(id)`) names and describes the moves."""
    if state is None or getattr(state, "party", None) is None:
        return dict(NO_EMULATOR)
    cap = _cap(ex, ledger, state, rules)
    partner = _partner(state, ledger)       # not ours: no standing (cap, dead, obtained)
    party = [{"slot": i, "partner": True, **_mon_view(ex, m, None, rules, None, state, tables)} if i in partner else
             dict(slot=i, **_mon_view(ex, m, ledger, rules, cap, state, tables)) for i, m in enumerate(state.party)]
    out: dict = {"party": party}
    from pipeline.state.reader import party_note
    if note := party_note(state):
        out["party_note"] = note
    if warnings := unusable_warnings(ex, ledger, state, rules):
        out["warnings"] = warnings
    if getattr(ledger, "run_over", False):
        out["run_over"] = getattr(ledger, "run_over_message", None) or RUN_OVER
    _put_cap(out, cap, rules, state, ex, ledger)
    return out


def unusable_warnings(names, ledger, state, rules: Rules | None) -> list[str]:
    """One line per unusable gift (D-177) in the party: box it, or a forced send-out ends the run (D-206).
    `names`: anything with a `species` table (Extracted, the rules engine). With the rules' static_and_gift_count off
    no gift is unusable (as the engine's `_unusable`); an exempt catch (D-330) is, whatever that rule."""
    if not getattr(ledger, "unusable", None):
        return []
    gifts = rules is None or rules.static_and_gift_count
    exempt = getattr(ledger, "exempt", set())
    return [(EXEMPT_CATCH if ledger.key(m) in exempt else UNUSABLE_GIFT).format(
                m.nickname or (names.species.get(m.species) or {}).get("name") or m.species)
            for m in getattr(state, "party", None) or [] if hasattr(m, "personality") and ledger.key(m) in ledger.unusable
            and (gifts or ledger.key(m) in exempt)]


def graveyard_index(rules: Rules | None, names: list[str]) -> int | None:
    """0-based index of the graveyard box: rules.yaml `pc.graveyard_box` ("last", 1-based number or name)."""
    if not names:
        return None
    want = getattr(rules, "graveyard_box", "last") if rules is not None else "last"
    if isinstance(want, int) or is_number(want):
        i = int(want) - 1
        return i if 0 <= i < len(names) else len(names) - 1
    if isinstance(want, str) and _norm(want) != "last":
        for i, n in enumerate(names):
            if _norm(n) == _norm(want):
                return i
    return len(names) - 1


def pc(ex: Extracted, ledger=None, state=None, rules: Rules | None = None, box=None, storage=None,
       tables=None) -> dict:
    """PC boxes, every box and slot number counted from 0 (the index the PC tools take). `storage` is `read_storage`'s
    result. `box` (a number counted from 0, or a name) gives that box in full."""
    if storage is None:
        return dict(NO_EMULATOR)
    boxes = storage.get("boxes")
    if not isinstance(boxes, list):
        return {"error": "PC storage not discovered", "not_discovered": True}
    names = [b["name"] for b in boxes]
    grave = graveyard_index(rules, names)
    cap = _cap(ex, ledger, state, rules)
    cur = storage.get("current_box")
    heals = (ex.mechanics.get("pc_heals_on_withdraw") or {}).get("heals") is True
    pick = None
    if box is not None:
        if isinstance(box, int) or is_number(box):
            pick = int(box)
            if not 0 <= pick < len(boxes):
                return _unknown("box", box, [f"0..{len(boxes) - 1} (counted from 0)"])
        else:
            key, sugg = _find(box, {i: n for i, n in enumerate(names)})
            if key is None:
                return _unknown("box", box, sugg)
            pick = key
    out_boxes = []
    for i, b in enumerate(boxes):
        if pick is not None and i != pick:
            continue
        mons = [dict(slot=m["slot"], **_mon_view(ex, m["mon"], ledger, rules, cap, state, tables,
                                                      detail=pick is not None)) for m in b["mons"]]
        for v in mons if heals else ():     # the game heals on withdrawal: show that, keep what the box stores
            # a boxed Pokemon at 0 HP stays as stored: it counts as dead (engine._is_dead reads the stored HP)
            if v.get("hp") and v.get("max_hp") and (v["hp"] < v["max_hp"] or v.get("status")):
                v.update(stored_hp=v["hp"], stored_status=v["status"], hp=v["max_hp"], status=None)
        out_boxes.append({"box": i, "name": b["name"], "count": len(mons), "graveyard": i == grave,
                          "mons": mons})
    return {"current_box": cur,
            "graveyard_box": None if grave is None else {"box": grave, "name": names[grave]},
            "counts": {"total": sum(len(b["mons"]) for b in boxes), "boxes": len(boxes)},
            "boxes": out_boxes}


# -- compact blocks for state.json -----------------------------------------------------------------
def bag_block(contents) -> dict | None:
    """pocket -> [[name, qty]] for state.json; None when nothing was discovered."""
    if not isinstance(contents, dict):
        return None
    out = {n: [[r["name"], r["qty"]] for r in rows] for n, rows in contents.items() if isinstance(rows, list)}
    return out or None


def team_block(ex: Extracted, state, ledger=None) -> list | None:
    if state is None or getattr(state, "party", None) is None:
        return None
    out, partner = [], _partner(state, ledger)
    for i, m in enumerate(state.party):
        if isinstance(m, dict):
            out.append({"bad_checksum": True})
            continue
        out.append({"nickname": m.nickname, "species": (ex.species.get(m.species) or {}).get("name"),
                    "level": m.level, "hp": m.hp, "max_hp": m.max_hp, "status": status_name(m.status),
                    **({"partner": True} if i in partner else {
                        "dead": bool(ledger is not None and ledger.key(m) in ledger.dead),
                        "unusable": bool(ledger is not None and ledger.key(m) in ledger.unusable)})})
    return out


def pc_block(storage, rules: Rules | None = None) -> dict | None:
    if not isinstance(storage, dict) or not isinstance(storage.get("boxes"), list):
        return None
    boxes = storage["boxes"]
    names = [b["name"] for b in boxes]
    g = graveyard_index(rules, names)
    cur = storage.get("current_box")
    return {"current_box": cur + 1 if isinstance(cur, int) else cur,
            "counts": {b["name"]: len(b["mons"]) for b in boxes},
            "graveyard": None if g is None else {"box": g + 1, "name": names[g], "count": len(boxes[g]["mons"])}}
