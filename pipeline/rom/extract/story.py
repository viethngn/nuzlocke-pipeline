"""Story structure: areas (map sections) in story order, bosses with per-badge segments and caps.

Areas group maps by their map-section id. Segments are one per badge (the gym on whose map the
badge script fires), then one per Elite Four member and the Champion; a segment's cap is the
highest level on its leader's team (computed from the decoded trainer party). Rival and team
bosses take the first segment whose cap reaches their own highest level. The ROM's own cap table
(pairs of badge flag, level) is found by anchoring on the flags the badge events set and is only
compared against the computed caps, never used to overwrite them.
"""
from __future__ import annotations

import re
import unicodedata

from pipeline.names import norm_words
from pipeline.rom.extract.output import write_json
from pipeline.rom.extract.script import FLOW_STOP, cmds_for, tb_trainers, walk
from pipeline.rom.extract.triggers import SPECIAL_VARS, script_paths
from pipeline.rom.field_moves import field_move_badges
from pipeline.world.rom_image import ROM_BASE, RomImage

SPECIAL_GAME_CLEAR = 275      # `special GameClear`: its index in 1.9.3 data/specials.inc (gSpecials order)
VAR_STARTER_MON = 0x4023      # 1.9.3 include/constants/vars.h:53: the starter table index the player chose
WALK_METHODS = ("land", "cave")   # walking methods; only these set the order when an area has no trainers
METHOD_HM = {"water": "Surf", "rock_smash": "Rock Smash"}
METHOD_ROD = {"old_rod": "Old Rod", "good_rod": "Good Rod", "super_rod": "Super Rod"}
ITEM_EVENTS = ("item_ball", "hidden_item", "gift_item", "obstacle_item")


def slug(text: str) -> str:
    """File/id slug, the name's words joined by "-": accents fold ("Flabébé" -> "flabebe") and the gender signs stay
    ("Nidoran♂" -> "nidoran-m", "Nidoran♀" -> "nidoran-f"), so every exporter names a thing alike."""
    return "-".join(norm_words(text).split())


def old_slug(text: str) -> str:
    """The slug before the gender signs stayed ("Nidoran♂" -> "nidoran"): ids in old data and logs, read through
    `lookups.Extracted.old_ids`."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _map_key(m) -> str:
    return f"{m.group}.{m.num}"


def _iter_method_sets(entry: dict):
    yield entry.get("methods", {})
    for v in entry.get("variants", []):
        yield v.get("methods", {})


def _first_segment(level: int | None, segments: list[dict]) -> int:
    """Index of the first segment whose cap is at least `level`; the last one if none (or no level).
    Segment indexing: 0-based in bosses.json order. Segment k is the stretch before badge k+1 is
    earned, so badge n (1-based) is earned at the end of segment n-1 and its field move is usable
    "from the segment that starts after badge n is earned", i.e. from segment n."""
    if not segments:
        return 0
    if level is None:
        return len(segments) - 1
    return next((s["index"] for s in segments if s["cap"] >= level), segments[-1]["index"])


def time_of_day(prof) -> dict | None:
    """`Extracted.time_of_day` for a profile (None: untimed). A broken profile or layout raises: never summed chances."""
    from pipeline.rom.layout import load_layout
    from pipeline.rom.tables import from_layout
    if prof is None or not from_layout(prof):
        return None
    L = load_layout(prof)
    mech, ids = L.mechanics, L.structs["wild_header"]["time_names"]
    names = {v: k.removeprefix("TIME_").lower() for k, v in ids.items()}
    times = [names[v] for v in sorted(names)]
    if not mech.get("time_of_day_encounters"):
        return None
    return {"times": times, "fallback": names.get(mech.get("time_of_day_fallback")),
            "hours": {t: [mech.get(f"{t}_hour_begin"), mech.get(f"{t}_hour_end")] for t in times}}


def _time_tables(slots: list, tod: dict | None) -> dict[str, list] | None:
    """{time: the slots the game uses then} for a timed table: the time's own slots, else the fallback time's, else
    none (hns src/wild_encounter.c GetTimeOfDayForEncounters: a NULL table falls back to OW_TIME_OF_DAY_FALLBACK, and
    an empty fallback has no encounter). None for untimed slots."""
    if not tod or not any("time" in x for x in slots):
        return None
    own: dict[str, list] = {}
    for x in slots:
        own.setdefault(x.get("time"), []).append(x)
    return {t: own.get(t) or own.get(tod["fallback"]) or [] for t in tod["times"]}


def build_areas(maps, encounters: dict, events: list[dict], confirmed_order: list[str] | None = None,
                trainers: list[dict] | None = None, segments: list[dict] | None = None,
                report=None, boss_maps: set[str] | None = None, hm_badges: dict[str, int] | None = None,
                tod: dict | None = None) -> dict:
    """Group maps by map section. Returns {"order_confirmed", "areas"}.

    Each area gets `first_segment` (D-085): the first segment whose cap reaches the highest trainer
    level on the area's maps (not counting gym interiors and boss rooms: maps with a badge event or a
    boss trainer, `boss_maps`), else the highest walking (land/cave) slot level (the band the area is
    tuned to), else the last segment
    An HM method needs the badge `hm_badges` names for its move (field_move_badges; default the base reference's).
    (`first_segment_basis` "trainers"|"land"|"gym"|"none"; "gym" = only gym/boss-room trainers exist). Areas sort by first_segment, then that level,
    then map-section id (or by the confirmed order). Each method gets `requires` and
    `available_from_segment` (null when a required item can't be located in the scripts)."""
    segments = segments or []
    trainers = trainers or []
    events = [e for e in events if not e.get("forbidden")]
    by_sec: dict[int, list] = {}
    for m in maps:
        by_sec.setdefault(m.mapsec, []).append(m)
    ev_by_map: dict[str, list[dict]] = {}
    for e in events:
        ev_by_map.setdefault(e["map"], []).append(e)
    skip = set(boss_maps or ()) | {e["map"] for e in events if e["type"] == "badge"}
    tr_level: dict[str, int] = {}
    skip_level: dict[str, int] = {}   # trainers on gym/boss maps: used only when nothing else places the area
    for t in trainers:
        if t.get("party"):
            for k in t.get("maps") or []:
                if k in skip or t.get("start_boosts"):      # a set-piece battle, not the area's level
                    skip_level[k] = max(skip_level.get(k, 0), _max_level(t))
                    continue   # gym interiors / boss rooms still belong to the area but don't set first_segment
                tr_level[k] = max(tr_level.get(k, 0), _max_level(t))

    ids: dict[int, str] = {}
    used: set[str] = set()
    for sec in sorted(by_sec):
        name = by_sec[sec][0].mapsec_name or f"mapsec {sec}"
        s = slug(name) or f"mapsec-{sec}"
        if s in used:
            s = f"{s}-{sec}"
        used.add(s)
        ids[sec] = s

    areas = []
    for sec, ms in by_sec.items():
        keys = [_map_key(m) for m in ms]
        merged: dict[str, dict] = {}
        by_map: dict[str, dict] = {}
        levels: list[int] = []
        method_min: dict[str, int] = {}
        method_max: dict[str, int] = {}
        for k in keys:
            entry = encounters.get(k)
            if not entry:
                continue
            by_map[k] = {}
            for methods in _iter_method_sets(entry):
                for method, info in methods.items():
                    by_map[k].setdefault(method, {"slots": info["slots"]})   # a later variant's table counts too
                    bucket = merged.setdefault(method, {})
                    # 1.15.2: each time a species appears at, its own table's or the fallback's (_time_tables)
                    when: dict[int, list] = {}
                    for t, sl in (_time_tables(info["slots"], tod) or {}).items():
                        for x in sl:
                            if t not in when.setdefault(x["species"], []):
                                when[x["species"]].append(t)
                    for s in info["slots"]:
                        levels += [s["min"], s["max"]]
                        method_min[method] = min(method_min.get(method, 100), s["min"])
                        method_max[method] = max(method_max.get(method, 0), s["max"])
                        cur = bucket.get(s["species"])
                        if cur is None:
                            cur = bucket[s["species"]] = {"species": s["species"], "species_name": s["species_name"],
                                                          "min": s["min"], "max": s["max"]}
                        else:
                            cur["min"] = min(cur["min"], s["min"])
                            cur["max"] = max(cur["max"], s["max"])
                        if s["species"] in when:
                            cur["times"] = sorted({*cur.get("times", ()), *when[s["species"]]}, key=tod["times"].index)
        evs = [e for k in keys for e in ev_by_map.get(k, [])]
        gifts = [e for e in evs if e["type"] == "gift_mon"]
        statics = [e for e in evs if e["type"] == "static_mon"]
        items = [e for e in evs if e["type"] in ITEM_EVENTS]
        t_lv = max((tr_level[k] for k in keys if k in tr_level), default=None)
        walk = [method_max[m] for m in WALK_METHODS if m in method_max]
        if t_lv is not None:
            basis, lvl = "trainers", t_lv
        elif walk:
            basis, lvl = "land", max(walk)
        elif any(k in skip_level for k in keys):
            basis, lvl = "gym", max(skip_level[k] for k in keys if k in skip_level)
        else:
            basis, lvl = "none", None
        areas.append({
            "id": ids[sec], "name": ms[0].mapsec_name, "mapsec": sec, "order": 0, "maps": keys,
            "has_encounters": bool(merged), "has_gifts": bool(gifts or statics),
            "first_segment": _first_segment(lvl, segments), "first_segment_basis": basis,
            "first_segment_level": lvl,
            "encounters": {m: {"slots": list(b.values())} for m, b in merged.items()},
            "by_map": by_map,
            "gifts": gifts, "statics": statics, "items": items,
            "min_wild_level": min(levels) if levels else None,
        })

    _add_requirements(areas, events, segments, report, hm_badges or field_move_badges(None))

    areas.sort(key=lambda a: (a["first_segment"], a["first_segment_basis"] == "none",
                              a["first_segment_level"] or 0, a["mapsec"]))
    confirmed = bool(confirmed_order)
    if confirmed:
        pos = {i: n for n, i in enumerate(confirmed_order)}
        areas.sort(key=lambda a: pos.get(a["id"], len(pos)))  # stable: unknown ids keep heuristic order
    for n, a in enumerate(areas):
        a["order"] = n
    return {"order_confirmed": confirmed, "areas": areas}


def _add_requirements(areas: list[dict], events: list[dict], segments: list[dict], report,
                      hm_badges: dict[str, int]) -> None:
    """Fill `requires` and `available_from_segment` on every method (merged and by_map)."""
    map_seg = {k: a["first_segment"] for a in areas for k in a["maps"]}
    names: dict[str, tuple[int, str]] = {}      # item name -> (id, name), from any item/shop event
    hm_item: dict[str, tuple[int, str]] = {}    # HM move name -> (item id, item name)
    item_seg: dict[int, int] = {}               # item id -> earliest first_segment that gives it
    for e in events:
        if e["type"] in ("gift_item", "item_ball"):
            got = [(e.get("item"), e.get("item_name"))]
        elif e["type"] == "shop":
            got = [(i["item"], i.get("item_name")) for i in e.get("items", [])]
        else:
            continue
        for iid, nm in got:
            if iid is None:
                continue
            names.setdefault(str(nm).casefold(), (iid, nm))     # case-blind: vanilla names are upper case
            if e.get("tm_move_name"):
                hm_item.setdefault(e["tm_move_name"].casefold(), (iid, nm))
            if e["map"] in map_seg:
                item_seg[iid] = min(item_seg.get(iid, 99), map_seg[e["map"]])
    last = segments[-1]["index"] if segments else 0
    unlocated: set[str] = set()
    used_hm = False

    def req(method: str, area_seg: int):
        nonlocal used_hm
        reqs: list[dict] = []
        segs = [area_seg]
        need_item = None
        if method in METHOD_HM:
            move = METHOD_HM[method]
            used_hm = True
            iid, nm = hm_item.get(move.casefold(), (None, None))
            r = {"item": iid, "item_name": nm, "move": move} if iid is not None else \
                {"item_name": move, "move": move}
            reqs.append(r)
            need_item = (iid, move)
            reqs.append({"badge": hm_badges[move]})
            segs.append(min(hm_badges[move], last))   # badge n usable from segment n
        elif method in METHOD_ROD:
            nm = METHOD_ROD[method]
            iid = names.get(nm.casefold(), (None, None))[0]
            reqs.append({"item": iid, "item_name": nm} if iid is not None else {"item_name": nm})
            need_item = (iid, nm)
        if need_item is not None:
            iid, label = need_item
            if iid is None or iid not in item_seg:
                unlocated.add(label)
                return reqs, None
            segs.append(item_seg[iid])
        return reqs, max(segs)

    for a in areas:
        for container in [a["encounters"], *a["by_map"].values()]:
            for method, info in container.items():
                info["requires"], info["available_from_segment"] = req(method, a["first_segment"])
    if report:
        for label in sorted(unlocated):
            report.note(f"{label}: no gift/item ball/shop gives it in the scripts, so methods that need it "
                        "have available_from_segment null")
        if used_hm:
            report.note("HM badge requirements: " + ", ".join(f"{m} {b}" for m, b in hm_badges.items())
                        + " (profile mechanics.field_moves, which the world_graph step writes after this step: a first "
                        "extraction uses the base reference's; its evidence says per move what was read)")


def _max_level(t: dict) -> int:
    return max((p["level"] for p in t["party"]), default=0)


def team_picks(rom: RomImage, entry: int, w: list, cmds: dict, std: int | None) -> dict[int, list | None]:
    """{trainer: when} of a script that fights one of several teams: `when` = the paths to that team's battle
    (graph._var_when's shape), without the checks every team's path passes; None when what picks the team cannot be
    read. A battle that another one precedes is no alternative and is left out."""
    from pipeline.world.graph import _var_when

    battles = [c for c in w if c.name == "trainerbattle"]
    found, over = script_paths(rom, entry, cmds, std, stop=frozenset(c.addr for c in battles))
    if over:
        return dict.fromkeys(t for c in battles for t in tb_trainers(c))
    paths: dict[int, list] = {}
    for when, trail, _why in found:
        for tid in tb_trainers(trail[-1]) if trail and trail[-1].name == "trainerbattle" else ():
            paths.setdefault(tid, []).append((when, trail))
    # a check on a special variable or an unread command picks no team when each team's paths meet it alike (a yes/no
    # question, which way the player faces); otherwise it decides something here and nothing is stated
    def odd(c) -> bool:
        return "check" in c or c.get("var", 0) >= SPECIAL_VARS

    met: dict[tuple, set] = {}
    plain: dict[int, list] = {}
    for tid, ps in paths.items():
        for when, trail in ps:
            keep = [c for c in when if not odd(c)]
            met.setdefault((tid, repr(keep)), set()).add(repr([c for c in when if odd(c)]))
            plain.setdefault(tid, []).append((keep, [c for c in trail if not (
                c.name == "compare_var_to_value" and c.args[0] >= SPECIAL_VARS)]))
    whens = {tid: _var_when(ps) for tid, ps in plain.items()}
    if len({frozenset(v) for v in met.values()}) > 1 or None in whens.values():
        return dict.fromkeys(paths)
    every = [p for ps in whens.values() for p in ps]
    same = [c for c in every[0] if all(c in p for p in every)] if every else []
    return {tid: [[c for c in p if c not in same] for p in ps] for tid, ps in whens.items()}


def boss_facts(rom: RomImage, profile, maps, events: list[dict], tables, story_facts: dict | None = None) -> dict:
    """What the ROM's scripts say about the league and the rival, for `build_bosses`:
    the Hall of Fame map is the map whose script calls `special GameClear` (of several, the one a battle script warps
    to, else anchors.json story.league_map, else none); the Champion is a trainer whose battle script warps there; an
    Elite Four member is a trainer in the Champion's map group whose battle script sets a flag the Hall of Fame
    script clears, or a var it sets (a league progress var). A rival fight's starter is the `compare_var_to_value` on the starter variable (or a copy of it) whose
    `goto_if ==` reaches its trainerbattle. `families` is each starter's evolution line, in starter table order.
    `picks`: {script: team_picks} of each script that fights more than one trainer; `flag_setters`: flags.py's
    setters, to tell when a flag that picks a team can be set."""
    from pipeline.rom.extract.flags import flag_setters
    from pipeline.world.graph import WARP_CMDS, event_scripts   # graph imports the extract package

    cmds = cmds_for(profile)
    std = int(str(profile.rom_tables["std_scripts"]["addr"]), 0) if "std_scripts" in profile.rom_tables else None
    walked: dict[str, list] = {}       # map key -> the walks of its scripts
    by_script: dict[int, list] = {}
    for e in event_scripts(rom, profile, maps):
        try:
            wr = walk(rom, e["script"], cmds, std).cmds if rom.contains(e["script"]) else None
        except Exception:
            continue
        if wr is not None:
            walked.setdefault(e["map"], []).append(wr)
            by_script[e["script"]] = wr
    game_clear = {m for m, ws in walked.items() for w in ws for c in w
                  if c.name == "special" and c.args[0] == SPECIAL_GAME_CLEAR}
    battles = [(e["trainer"], by_script.get(int(e["script"], 16)) or [] if e.get("script") else [], e["map"])
               for e in events if e["type"] == "trainer_battle" and e.get("trainer") is not None]
    # the league's Hall of Fame: the GameClear map a trainer's battle script warps to (the Champion's); several such
    # maps need the per-ROM fact anchors.json story.league_map
    warped = {f"{c.args[0]}.{c.args[1]}" for _t, w, _m in battles for c in w if c.name in WARP_CMDS} & game_clear
    fact = (story_facts or {}).get("league_map")
    hof = {fact} if fact else warped if len(warped) == 1 else game_clear if len(game_clear) == 1 else set()
    cleared = {c.args[0] for m in hof for w in walked.get(m, []) for c in w if c.name == "clearflag"}
    # a league kept as a progress var (the Hall of Fame resets it): VAR_TEMP_* (0x4000-0x400F) and specials are no such var
    league_vars = {c.args[0] for m in hof for w in walked.get(m, []) for c in w
                   if c.name == "setvar" and 0x4010 <= c.args[0] < 0x8000}
    champion, elite_four, rival_starter = [], [], {}
    e4_maps: dict[int, str] = {}
    for tid, w, m in battles:
        if any(c.name in WARP_CMDS and f"{c.args[0]}.{c.args[1]}" in hof for c in w) and tid not in champion:
            champion.append(tid)
        elif any(c.name == "setflag" and c.args[0] in cleared or c.name == "setvar" and c.args[0] in league_vars
                 for c in w) and tid not in elite_four:
            elite_four.append(tid)
            e4_maps[tid] = m
        v = _starter_compare(w, tid)
        if v is not None:
            rival_starter.setdefault(tid, v)
    # the league is one building: Elite Four rooms share the Champion's map group
    league_groups = {m.split(".")[0] for tid, _w, m in battles if tid in champion}
    elite_four = [t for t in elite_four if not league_groups or e4_maps[t].split(".")[0] in league_groups]
    starters = list(dict.fromkeys(e["species"] for e in events if e.get("starter")))
    fought: dict[str, set] = {}
    for e in events:
        if e["type"] == "trainer_battle" and e.get("trainer") is not None and e.get("script"):
            fought.setdefault(e["script"], set()).add(e["trainer"])
    picks = {sc: team_picks(rom, int(sc, 16), by_script[int(sc, 16)], cmds, std) for sc, ids in fought.items()
             if len(ids) > 1 and int(sc, 16) in by_script}
    return {"picks": picks, "flag_setters": flag_setters(rom, profile, maps)[0]["setters"], "champion": champion, "elite_four": elite_four, "rival_starter": rival_starter,
            "starters": [_name_of(events, sp) for sp in starters],
            "families": [_line(tables, sp) for sp in starters],
            "game_clear_maps": sorted(game_clear), "league_map": sorted(hof)[0] if hof else None,
            "league_basis": "anchors.json story.league_map" if fact else
            "the one GameClear map a battle script warps to" if len(warped) == 1 else
            "the one GameClear map" if hof else
            f"{len(warped)} GameClear maps a battle script warps to: {sorted(warped)}"}


def _name_of(events, sp):
    return next(e.get("species_name") for e in events if e.get("starter") and e["species"] == sp)


def _line(tables, sp: int) -> list[int]:
    out = [sp]
    for s in out:
        out += [e["target"] for e in tables.evolutions(s) if e["target"] not in out]
    return out


def _starter_compare(w: list, tid: int) -> int | None:
    """The value v of `compare_var_to_value <starter var>, v` right before a `goto_if ==` (or `call_if ==`, a battle
    in a subroutine) whose branch reaches `trainerbattle tid` (following gotos, falling through the other branches);
    None when no such compare."""
    at = {c.addr: c for c in w}
    starter_vars = {VAR_STARTER_MON} | {c.args[0] for c in w if c.name == "copyvar" and c.args[1] == VAR_STARTER_MON}
    for c in w:
        if c.name not in ("goto_if", "call_if") or c.args[0] != 1:      # 1: `==` (sScriptConditionTable)
            continue
        prev = next((p for p in w if p.addr + p.length == c.addr), None)
        if not (prev and prev.name == "compare_var_to_value" and prev.args[0] in starter_vars):
            continue
        pc, seen = c.args[1], set()
        while pc in at and pc not in seen:
            seen.add(pc)
            x = at[pc]
            if x.name == "trainerbattle":
                if tid in tb_trainers(x):
                    return prev.args[1]
                break
            if x.name in FLOW_STOP:
                break
            pc = x.args[0] if x.name == "goto" else pc + x.length
    return None


def _kinds(trainers: list[dict], events: list[dict], facts: dict | None, boss_classes: dict | None) -> dict[int, str]:
    """Trainer id -> boss kind. Gym leader: its battle script gives a badge (and every trainer of its class and name,
    the rematches). Elite Four / Champion: `boss_facts`. Rival: a class and name whose parties each hold one starter
    line, with a fight for every starter. Team leader / admin: profile.mechanics["boss_classes"] class ids (no
    script marks them)."""
    facts = facts or {}
    badge_scripts = {e.get("script") for e in events if e["type"] == "badge" and e.get("script")}
    leaders = {e["trainer"] for e in events if e["type"] == "trainer_battle" and e.get("script") in badge_scripts}
    leaders |= {int(t) for t in (facts.get("badge_boss") or {}).values()}     # anchors.json story.badge_boss
    by_id = {t["id"]: t for t in trainers}
    gym_names = {(by_id[i]["class_name"], by_id[i]["name"]) for i in leaders if i in by_id}
    kinds: dict[int, str] = {}
    for kind, ids in (("champion", facts.get("champion") or []), ("elite_four", facts.get("elite_four") or [])):
        kinds.update(dict.fromkeys(ids, kind))
    lines = [set(f) for f in facts.get("families") or []]
    line_of: dict[int, int] = {}
    groups: dict[tuple, set] = {}
    for t in trainers:
        held = {k for m in t["party"] for k, f in enumerate(lines) if m["species"] in f}
        if len(held) == 1:
            line_of[t["id"]] = held.pop()
            groups.setdefault((t["class_name"], t["name"]), set()).add(line_of[t["id"]])
    team = {c: kind for kind in ("team_leader", "team_admin") for c in (boss_classes or {}).get(kind) or []}
    for t in trainers:
        key = (t["class_name"], t["name"])
        if key in gym_names:
            kinds[t["id"]] = "gym"
        elif t["id"] in kinds:
            continue
        elif t["id"] in line_of and len(groups[key]) == len(lines):
            kinds[t["id"]] = "rival"
        elif t.get("class") in team:
            kinds[t["id"]] = team[t["class"]]
    return kinds


def _rival_variant(t: dict, facts: dict) -> dict:
    """The player's starter (the rival script's compare on the starter variable) and gender (the opposite of the
    rival's own gender bit); null when not read."""
    v = (facts.get("rival_starter") or {}).get(t["id"])
    starters = facts.get("starters") or []
    gender = {"female": "male", "male": "female"}.get(t.get("gender"))
    return {"starter": starters[v] if v is not None and v < len(starters) else None, "player_gender": gender}


def _place_teams(segments: list[dict], by_trainer: dict, scripts: list[str | None], fought: dict, facts: dict,
                 report=None) -> None:
    """The teams the script of a segment's boss picks between. One that can come up before that segment is beaten is
    of the segment's fight: it takes the segment, with its own highest level as `cap`, and the segment lists them all in
    `teams`; one that only something after the segment brings is a `rematch`; one that cannot be told has `rematch`
    null and is in the segment's `maybe_teams` (then the segment has its boss's `when` too): only a live read that says
    it is the one picked moves the cap (rules.live_segments). `scripts`: each segment's battle script."""
    picks, setters, hof = (facts.get(k) or {} for k in ("picks", "flag_setters", "league_map"))
    league = [i for i, s in enumerate(segments) if s["kind"] != "badge"]

    def part(i) -> int:        # the badges before the league, the league, the badges after it: free order within one
        return 0 if not league or i < league[0] else 1 if i <= league[-1] else 2

    def after(row, i) -> bool | None:
        """Whether a flag's setter runs only once segment i is beaten; None when not known."""
        if hof and row["map"] == hof:
            return part(i) < 2
        at = next((k for k, sc in enumerate(scripts) if sc and sc == row["script"]), None)
        return None if at is None else at == i or part(at) > part(i)

    def later(c, i) -> bool | None:
        if not c or "flag" not in c:
            return None
        rows = [after(r, i) for r in setters.get(str(c["flag"])) or []]
        if not c["set"]:       # clear from the start; a flag no script sets may be set when the game begins
            return False if rows else None
        return None if not rows or None in rows and False not in rows else all(rows)

    for i, s in enumerate(segments):
        when = picks.get(scripts[i]) or {}
        boss = next(b for b in by_trainer.values() if b["id"] == s["boss"])
        rest = [b for t in dict.fromkeys(fought.get(scripts[i]) or []) if t in when and (b := by_trainer.get(t))
                and b["segment"] is None and b["kind"] != "rival"]
        if boss["trainer"] not in when or not rest:
            continue
        teams, maybe = [boss], []
        boss["when"] = when[boss["trainer"]]
        for b in rest:
            b["when"] = when[b["trainer"]]
            paths = [[later(c, i) for c in p] for p in b["when"] or [[None]]]
            if any(all(x is False for x in p) for p in paths):
                b["segment"], b["cap"] = s["id"], _max_level({"party": b["team"]})
                teams.append(b)
            elif all(True in p for p in paths):
                b["rematch"] = True
            else:
                b["rematch"] = None
                maybe.append({"boss": b["id"], "cap": _max_level({"party": b["team"]}), "when": b["when"]})
                if report:
                    report.needs_confirmation(f"{b['id']} is fought by the script of {s['id']}'s boss; whether it can come "
                                              "up before that segment is beaten is not known (without a live read the cap leaves it out)")
        if len(teams) > 1:
            s["teams"] = [{"boss": b["id"], "cap": b["cap"], "when": b["when"]} for b in teams]
        if maybe:
            s["when"], s["maybe_teams"] = boss["when"], maybe


def build_bosses(trainers: list[dict], events: list[dict], report=None, facts: dict | None = None,
                 boss_classes: dict | None = None) -> dict:
    """Segment k's cap is leader k's highest level: before badge k, the next gym leader is leader k
    (the design's "highest level on the next gym leader's team"); after badge 8, the next E4 member
    / Champion. Who is a boss: `_kinds` (`facts` from `boss_facts`, `boss_classes` from the profile). A leader with
    several teams: the segment's boss and cap are its lowest team's, `teams` has them all (`_place_teams`)."""
    kinds = _kinds(trainers, events, facts, boss_classes)
    cands = [(t, kinds[t["id"]]) for t in trainers if t["id"] in kinds and t["party"]]

    def boss(t, kind):
        b = {"id": f"{slug(t['name'])}-{t['id']}", "kind": kind, "trainer": t["id"], "name": t["name"],
             "class_name": t["class_name"], "maps": t["maps"], "segment": None, "cap": None}
        if kind == "rival":
            b["variant"] = _rival_variant(t, facts or {})
        b["team"] = t["party"]
        return b

    bosses = [boss(t, k) for t, k in cands]
    by_trainer = {b["trainer"]: b for b in bosses}
    tr = {t["id"]: t for t, _ in cands}

    segments: list[dict] = []

    def add_segment(sid, kind, t, **extra):
        b = by_trainer[t["id"]]
        segments.append({"id": sid, "index": len(segments), "kind": kind, **extra,
                         "cap": _max_level(t), "cap_source": "computed", "boss": b["id"]})
        b["segment"], b["cap"] = sid, _max_level(t)

    # gym order from badge events: badge n -> the trainer fought in the script that gives badge n
    badge_map = {}
    for e in events:
        if e["type"] == "badge":
            badge_map.setdefault(e["badge"], e)
    gyms = [t for t, k in cands if k == "gym" and t["maps"]]
    fought = {}
    for e in events:
        if e["type"] == "trainer_battle" and e.get("script"):
            fought.setdefault(e["script"], []).append(e["trainer"])
    complete = True
    for n in sorted(badge_map):
        ids = fought.get(badge_map[n].get("script"), [])
        fact = ((facts or {}).get("badge_boss") or {}).get(str(n))
        if not ids and fact is not None:      # no battle sets this badge: anchors.json story.badge_boss names its boss
            ids = [int(fact)]
            if report:
                report.note(f"badge {n}'s script ({badge_map[n].get('script')}) fights no trainer; its boss is "
                            f"trainer {fact} (anchors.json story.badge_boss)")
        teams = [t for t in gyms if t["id"] in ids]
        leader = min(teams, key=_max_level, default=None)
        # several teams of one leader are one gym (_place_teams)
        if leader is None or len(teams) < len(set(ids)) or len({(t["class_name"], t["name"]) for t in teams}) > 1:
            complete = False
            if report:
                report.needs_confirmation(f"badge {n}'s script ({badge_map[n].get('script')}) fights "
                                          f"{sorted(set(ids)) or 'no trainer'}; gym order needs confirming")
            if leader is None:
                continue
        add_segment(f"badge-{n}", "badge", leader, badge=n, flag=badge_map[n].get("flag"))
    if len(badge_map) < 8 or not complete:
        complete = False
        if report:
            report.needs_confirmation("gym order is incomplete (fewer than 8 decoded badge events); confirm it")
    # a room's rematches share its map: the room's segment is its first fight (the lowest highest level)
    rooms: dict[str, dict] = {}
    for t, k in cands:
        if k == "elite_four" and t["maps"]:
            r = t["maps"][0]
            if r not in rooms or (_max_level(t), t["id"]) < (_max_level(rooms[r]), rooms[r]["id"]):
                rooms[r] = t
    e4 = sorted(rooms.values(),
                key=lambda t: ([tuple(map(int, m.split("."))) for m in t["maps"]], t["id"]))     # "16.9" before "16.10"
    after = (facts or {}).get("league_after_badge")       # anchors.json story.league_after_badge
    later = [s for s in segments if after is not None and s.get("badge", 0) > int(after)]
    segments[:] = [s for s in segments if s not in later]
    for i, t in enumerate(e4, 1):
        add_segment(f"elite-four-{i}", "elite_four", t)
    for t, k in cands:
        if k == "champion" and t["maps"]:
            add_segment("champion", "champion", t)
            break
    for s in later:                        # badges after the league keep their order
        segments.append(dict(s, index=len(segments)))

    def battle_script(s) -> str | None:
        tid = next(b["trainer"] for b in bosses if b["id"] == s["boss"])
        sc = badge_map[s["badge"]].get("script") if s["kind"] == "badge" else None
        return sc if tid in fought.get(sc, ()) else next((k for k, ids in fought.items() if tid in ids), None)
    _place_teams(segments, by_trainer, [battle_script(s) for s in segments], fought, facts or {}, report)
    for t in gyms:
        if by_trainer[t["id"]]["segment"] is None and report:
            report.needs_confirmation(f"gym leader {t['name']} (trainer {t['id']}) has no matching badge event")

    caps = [s["cap"] for s in segments]
    unplaced: list[tuple[dict, dict]] = []
    for b in bosses:
        if b["segment"] is not None:
            continue
        t = tr[b["trainer"]]
        if not t["maps"]:
            b["placed"] = False
            same = [x for x, _ in cands if x["maps"] and (x["name"], x["class_name"]) ==
                    (t["name"], t["class_name"])]
            if same and _max_level(t) > max(_max_level(x) for x in same):
                b["rematch"] = True
            unplaced.append((b, t))
            continue
        first = [x for x in bosses if x["segment"] and (x["name"], x["class_name"]) == (t["name"], t["class_name"])]
        if b["kind"] in ("gym", "elite_four", "champion") and "rematch" not in b and first:
            # fought by another script than the segment's: above every team of that fight it is a rematch, else unknown
            b["rematch"] = _max_level(t) > max(_max_level(tr[x["trainer"]]) for x in first) or None
        if b["kind"] in ("rival", "team_leader", "team_admin") and segments:
            lvl = _max_level(t)
            seg = next((s for s in segments if s["cap"] >= lvl), segments[-1])
            b["segment"], b["cap"] = seg["id"], seg["cap"]
    if report:
        groups: dict[tuple, list[dict]] = {}
        for b, t in unplaced:
            if b.get("rematch"):
                groups.setdefault((t["name"], t["class_name"]), []).append(t)
            else:
                report.note(f"unplaced: {t['name']} ({t['class_name']}) {t['id']} L{_max_level(t)}, no map")
        for (name, cls), ts in groups.items():
            report.note(f"unplaced (rematch): {name} ({cls}) "
                        + ", ".join(f"{t['id']} L{_max_level(t)}" for t in sorted(ts, key=lambda t: t["id"])))
    if report and any(a >= b for a, b in zip(caps, caps[1:])):
        report.needs_confirmation("segment caps do not strictly increase: " + ", ".join(map(str, caps)))
    return {"segments": segments, "bosses": bosses, "gym_order_complete": complete}


def _level_cap_type(profile) -> int | None:
    """B_LEVEL_CAP_TYPE from the engine data (1.15.2 on; 0 = LEVEL_CAP_NONE), None when not known."""
    from pipeline.rom.layout import load_layout
    from pipeline.rom.tables import from_layout
    return load_layout(profile).mechanics.get("level_cap_type") if from_layout(profile) else None


def find_level_cap_table(rom: RomImage, badge_flags: list[int]) -> dict | None:
    """Find the ROM's (flag, level) table by anchoring on consecutive badge flags (in badge order).
    Tried as u32 pairs (1.9.3 sLevelCapFlagMap) then u16 pairs."""
    if len(badge_flags) < 2:
        return None
    data = rom.bytes_at(ROM_BASE, len(rom))
    for width in (4, 2):
        pat = b"".join(re.escape(f.to_bytes(width, "little")) + b"[\x01-\x64]" + b"\x00" * (width - 1)
                       for f in badge_flags)
        m = re.search(pat, data, re.S)
        if not m:
            continue
        entries = []
        pos = m.start()
        while pos + 2 * width <= len(data):
            flag = int.from_bytes(data[pos:pos + width], "little")
            level = int.from_bytes(data[pos + width:pos + 2 * width], "little")
            if not (0 < level <= 100) or flag == 0:
                break
            if len(entries) >= len(badge_flags) and not (0x100 <= flag < 0x2000):
                break
            entries.append({"flag": flag, "level": level})
            pos += 2 * width
        return {"addr": ROM_BASE + m.start(), "width": width, "entries": entries,
                "evidence": [f"{len(badge_flags)} consecutive (u{width * 8} flag, level) pairs starting at "
                             f"the badge flags the badge events set ({badge_flags[0]}..{badge_flags[-1]})"]}
    return None


def check_caps(segments: list[dict], table: dict) -> list[str]:
    """Differences between computed badge caps and the ROM table, as text."""
    rom_level = {e["flag"]: e["level"] for e in table["entries"]}
    diffs = []
    for s in segments:
        if s["kind"] != "badge":
            continue
        rl = rom_level.get(s.get("flag"))
        s["rom_cap"] = rl
        if rl is None:
            diffs.append(f"{s['id']}: not in ROM table")
        elif rl != s["cap"]:
            diffs.append(f"{s['id']}: computed {s['cap']}, ROM {rl}")
    return diffs


def step_story(ctx) -> None:
    from pipeline.rom.profile import save_profile

    ev = [e for e in ctx.data["script_events"] if not e.get("forbidden")]   # cheat-code gifts are not areas' gifts
    prof = ctx.profile
    prev = prof.area_order or {}
    confirmed = bool(prev.get("confirmed"))
    from pipeline.rom.profile import load_anchors
    story_facts = load_anchors(ctx.rom_id).get("story") or {}
    facts = boss_facts(ctx.rom, prof, ctx.data["maps"], ev, ctx.tables, story_facts) | {
        k: story_facts[k] for k in ("badge_boss", "league_after_badge") if k in story_facts}
    classes = (prof.mechanics or {}).get("boss_classes")
    if not classes and prof.layout == "vanilla":       # pret's own class ids: the vanilla reference's (an engine seed)
        from pipeline.rom.profile import load_reference
        classes = load_reference("BPEE_vanilla").mechanics.get("boss_classes")
        ctx.report.note("team leaders and admins: boss_classes of the vanilla reference (pret trainers.h class ids, "
                        "not read from this ROM): " + "; ".join(classes.get("evidence", [])))
    out = build_bosses(ctx.data["trainers"], ev, ctx.report, facts, classes)
    rivals = [b for b in out["bosses"] if b["kind"] == "rival"]
    ctx.report.check("league from scripts", bool(facts["league_map"] and facts["champion"] and facts["elite_four"]),
                     f"Champion {facts['champion']}, Elite Four {facts['elite_four']} (Hall of Fame map: the one "
                     "whose script calls special GameClear)" if len(facts["game_clear_maps"]) < 2 else
                     f"Champion {facts['champion']}, Elite Four {facts['elite_four']}; Hall of Fame map "
                     f"{facts['league_map']} ({facts['league_basis']}; GameClear maps {facts['game_clear_maps']})")
    ctx.report.check("rival starter variants tagged", bool(rivals) and all(b["variant"]["starter"] for b in rivals),
                     f"{sum(1 for b in rivals if b['variant']['starter'])} of {len(rivals)} rival fights name the "
                     "player's starter")
    if not classes:
        ctx.report.needs_confirmation("no team leaders or admins: profile.json mechanics.boss_classes "
                                      "({team_leader: [class ids], team_admin: [class ids]}) is not set")
    areas = build_areas(ctx.data["maps"], ctx.data["encounters"], ev,
                        prev.get("order") if confirmed else None,
                        trainers=ctx.data["trainers"], segments=out["segments"], report=ctx.report,
                        boss_maps={k for b in out["bosses"] for k in b["maps"]}, hm_badges=field_move_badges(prof),
                        tod=time_of_day(prof))
    write_json(ctx.rom_id, "areas", areas)
    ctx.data["areas"] = areas
    if not confirmed:
        prof.area_order = {"order": [a["id"] for a in areas["areas"]], "confirmed": False}
        ctx.report.needs_confirmation(
            "area order is a heuristic (first segment reached: highest trainer level on the area's maps (not gym/boss maps), else highest "
            "land/cave level; then that level, then map-section id); confirm or reorder profile.json -> area_order")
    flags = [e["flag"] for e in sorted((e for e in ev if e["type"] == "badge"), key=lambda e: e["badge"])]
    table = None if prof.layout == "vanilla" else find_level_cap_table(ctx.rom, flags)
    if prof.layout == "vanilla":       # pokeemerald has no level-cap table: each cap is the boss's highest level
        lv = {t["id"]: _max_level(t) for t in ctx.data["trainers"]}
        trainer_of = {b["id"]: b["trainer"] for b in out["bosses"]}
        diffs = [f"{s['id']}: computed {s['cap']}, trainers.json {lv.get(trainer_of.get(s['boss']))}"
                 for s in out["segments"] if lv.get(trainer_of.get(s["boss"])) != s["cap"]]
        ctx.report.check("caps vs ROM trainer data (no level-cap table in vanilla)", bool(out["segments"]) and not diffs,
                         "; ".join(diffs) or ", ".join(f"{s['id']} {s['cap']}" for s in out["segments"])
                         + ": each segment's cap equals its boss's highest level in trainers.json")
    elif table is None and _level_cap_type(prof) == 0:
        ctx.report.not_applicable(
            "caps vs ROM", "the run's rules (rules.level_cap over the segments below, D-534)",
            "the engine has no level cap: B_LEVEL_CAP_TYPE is LEVEL_CAP_NONE (engine data mechanics.level_cap_type 0), "
            "so sLevelCapFlagMap is compiled out; a hack's own caps (e.g. a New Game challenge option's tables) are "
            "not extracted")
    elif table is None:
        ctx.report.check("caps vs ROM", False, "cap table not found")
    else:
        t = dict(table)
        t["addr"] = f"0x{t['addr']:08X}"
        prof.rom_tables["level_caps"] = t
        diffs = check_caps(out["segments"], table)
        ctx.report.table("level_caps", {k: v for k, v in t.items() if k != "entries"}
                         | {"entries": len(t["entries"])})
        ctx.report.check("caps vs ROM", not diffs, "; ".join(diffs) or "all badge caps equal the ROM table")
    write_json(ctx.rom_id, "bosses", out)
    ctx.data["bosses"] = out
    ctx.report.table("story", {"areas": len(areas["areas"]), "segments": len(out["segments"]),
                               "bosses": len(out["bosses"])})
    save_profile(prof)
