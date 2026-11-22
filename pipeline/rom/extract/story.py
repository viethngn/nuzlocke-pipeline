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

from pipeline.rom.extract.output import write_json
from pipeline.world.rom_image import ROM_BASE, RomImage

TEAM_BOSS_NAMES = {"Archie", "Maxie", "Matt", "Shelly", "Tabitha", "Courtney"}
RIVAL_NAMES = {"May", "Brendan"}
TEAM_LEADER_CLASSES = {"Aqua Leader", "Magma Leader"}
TEAM_ADMIN_CLASSES = {"Aqua Admin", "Magma Admin"}
WALK_METHODS = ("land", "cave")   # walking methods; only these set the order when an area has no trainers
# HM move -> the badge that lets you use it in the field. This is the Gen 3 rule, a prior, NOT read
# from the ROM (D-085); the report says so. Seaglass lets HMs be used from the bag with the badge.
HM_BADGE = {"Cut": 1, "Flash": 2, "Rock Smash": 3, "Strength": 4, "Surf": 5, "Fly": 6, "Dive": 7, "Waterfall": 8}
METHOD_HM = {"water": "Surf", "rock_smash": "Rock Smash"}
METHOD_ROD = {"old_rod": "Old Rod", "good_rod": "Good Rod", "super_rod": "Super Rod"}
ITEM_EVENTS = ("item_ball", "hidden_item", "gift_item")


def slug(text: str) -> str:
    """File/id slug; accents fold to ASCII ("Flabébé" -> "flabebe") so every exporter names a thing alike."""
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


def build_areas(maps, encounters: dict, events: list[dict], confirmed_order: list[str] | None = None,
                trainers: list[dict] | None = None, segments: list[dict] | None = None,
                report=None, boss_maps: set[str] | None = None) -> dict:
    """Group maps by map section. Returns {"order_confirmed", "areas"}.

    Each area gets `first_segment` (D-085): the first segment whose cap reaches the highest trainer
    level on the area's maps (not counting gym interiors and boss rooms: maps with a badge event or a
    boss trainer, `boss_maps`), else the highest walking (land/cave) slot level (the band the area is
    tuned to), else the last segment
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
                if k in skip:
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
                    for s in info["slots"]:
                        levels += [s["min"], s["max"]]
                        method_min[method] = min(method_min.get(method, 100), s["min"])
                        method_max[method] = max(method_max.get(method, 0), s["max"])
                        cur = bucket.get(s["species"])
                        if cur is None:
                            bucket[s["species"]] = {"species": s["species"], "species_name": s["species_name"],
                                                    "min": s["min"], "max": s["max"]}
                        else:
                            cur["min"] = min(cur["min"], s["min"])
                            cur["max"] = max(cur["max"], s["max"])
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

    _add_requirements(areas, events, segments, report)

    areas.sort(key=lambda a: (a["first_segment"], a["first_segment_basis"] == "none",
                              a["first_segment_level"] or 0, a["mapsec"]))
    confirmed = bool(confirmed_order)
    if confirmed:
        pos = {i: n for n, i in enumerate(confirmed_order)}
        areas.sort(key=lambda a: pos.get(a["id"], len(pos)))  # stable: unknown ids keep heuristic order
    for n, a in enumerate(areas):
        a["order"] = n
    return {"order_confirmed": confirmed, "areas": areas}


def _add_requirements(areas: list[dict], events: list[dict], segments: list[dict], report) -> None:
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
            names.setdefault(nm, (iid, nm))
            if e.get("tm_move_name"):
                hm_item.setdefault(e["tm_move_name"], (iid, nm))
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
            iid, nm = hm_item.get(move, (None, None))
            r = {"item": iid, "item_name": nm, "move": move} if iid is not None else \
                {"item_name": move, "move": move}
            reqs.append(r)
            need_item = (iid, move)
            reqs.append({"badge": HM_BADGE[move]})
            segs.append(min(HM_BADGE[move], last))   # badge n usable from segment n
        elif method in METHOD_ROD:
            nm = METHOD_ROD[method]
            iid = names.get(nm, (None, None))[0]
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
            report.note("HM badge requirements are the Gen 3 rule, not verified in the ROM")


def _max_level(t: dict) -> int:
    return max((p["level"] for p in t["party"]), default=0)


def _kind(t: dict) -> str | None:
    c, n = t["class_name"], t["name"]
    if c == "Leader":
        return "gym"
    if c == "Elite Four":
        return "elite_four"
    if c == "Champion":
        return "champion"
    if c == "Pkmn Trainer" and n in RIVAL_NAMES:
        return "rival"
    if c in TEAM_LEADER_CLASSES and n in TEAM_BOSS_NAMES:
        return "team_leader"
    if c in TEAM_ADMIN_CLASSES and n in TEAM_BOSS_NAMES:
        return "team_admin"
    return None


def build_bosses(trainers: list[dict], events: list[dict], report=None) -> dict:
    """Segment k's cap is leader k's highest level: before badge k, the next gym leader is leader k
    (the design's "highest level on the next gym leader's team"); after badge 8, the next E4 member
    / Champion."""
    cands = [(t, _kind(t)) for t in trainers]
    cands = [(t, k) for t, k in cands if k and t["party"]]
    placed = {(t["name"], t["class_name"]) for t, _ in cands if t["maps"]}

    def boss(t, kind):
        b = {"id": f"{slug(t['name'])}-{t['id']}", "kind": kind, "trainer": t["id"], "name": t["name"],
             "class_name": t["class_name"], "maps": t["maps"], "segment": None, "cap": None}
        if t.get("variant"):
            b["variant"] = t["variant"]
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

    # gym order from badge events: badge n -> the leader whose map is the badge's map
    badge_map = {}
    for e in events:
        if e["type"] == "badge":
            badge_map.setdefault(e["badge"], e)
    gyms = [t for t, k in cands if k == "gym" and t["maps"]]
    complete = True
    for n in sorted(badge_map):
        m = badge_map[n]["map"]
        leader = next((t for t in gyms if m in t["maps"]), None)
        if leader is None:
            complete = False
            if report:
                report.needs_confirmation(f"badge {n} fires on map {m} but no gym leader fights there; "
                                          "gym order needs confirming")
            continue
        add_segment(f"badge-{n}", "badge", leader, badge=n, flag=badge_map[n].get("flag"))
    if len(badge_map) < 8 or not complete:
        complete = False
        if report:
            report.needs_confirmation("gym order is incomplete (fewer than 8 decoded badge events); confirm it")
    placed_leaders = {s["boss"] for s in segments}
    for t in gyms:
        if by_trainer[t["id"]]["id"] not in placed_leaders and report:
            report.needs_confirmation(f"gym leader {t['name']} (trainer {t['id']}) has no matching badge event")
    e4 = sorted((t for t, k in cands if k == "elite_four" and t["maps"]),
                key=lambda t: ([tuple(map(int, m.split("."))) for m in t["maps"]], t["id"]))     # "16.9" before "16.10"
    for i, t in enumerate(e4, 1):
        add_segment(f"elite-four-{i}", "elite_four", t)
    for t, k in cands:
        if k == "champion" and t["maps"]:
            add_segment("champion", "champion", t)
            break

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
    out = build_bosses(ctx.data["trainers"], ev, ctx.report)
    areas = build_areas(ctx.data["maps"], ctx.data["encounters"], ev,
                        prev.get("order") if confirmed else None,
                        trainers=ctx.data["trainers"], segments=out["segments"], report=ctx.report,
                        boss_maps={k for b in out["bosses"] for k in b["maps"]})
    write_json(ctx.rom_id, "areas", areas)
    ctx.data["areas"] = areas
    if not confirmed:
        prof.area_order = {"order": [a["id"] for a in areas["areas"]], "confirmed": False}
        ctx.report.needs_confirmation(
            "area order is a heuristic (first segment reached: highest trainer level on the area's maps (not gym/boss maps), else highest "
            "land/cave level; then that level, then map-section id); confirm or reorder profile.json -> area_order")
    flags = [e["flag"] for e in sorted((e for e in ev if e["type"] == "badge"), key=lambda e: e["badge"])]
    table = find_level_cap_table(ctx.rom, flags)
    if table is None:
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
