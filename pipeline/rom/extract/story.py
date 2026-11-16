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

from pipeline.rom.extract.output import write_json
from pipeline.world.rom_image import ROM_BASE, RomImage

TEAM_BOSS_NAMES = {"Archie", "Maxie", "Matt", "Shelly", "Tabitha", "Courtney"}
RIVAL_NAMES = {"May", "Brendan"}
TEAM_LEADER_CLASSES = {"Aqua Leader", "Magma Leader"}
TEAM_ADMIN_CLASSES = {"Aqua Admin", "Magma Admin"}
ORDER_METHODS = ("land", "rock_smash", "water", "super_rod")  # old_rod/good_rod/hidden never set the order
ITEM_EVENTS = ("item_ball", "hidden_item", "gift_item")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _map_key(m) -> str:
    return f"{m.group}.{m.num}"


def _iter_method_sets(entry: dict):
    yield entry.get("methods", {})
    for v in entry.get("variants", []):
        yield v.get("methods", {})


def build_areas(maps, encounters: dict, events: list[dict], confirmed_order: list[str] | None = None) -> dict:
    """Group maps by map section. Returns {"order_confirmed", "areas"} (order per the heuristic or
    the confirmed order)."""
    by_sec: dict[int, list] = {}
    for m in maps:
        by_sec.setdefault(m.mapsec, []).append(m)
    ev_by_map: dict[str, list[dict]] = {}
    for e in events:
        ev_by_map.setdefault(e["map"], []).append(e)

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
        for k in keys:
            entry = encounters.get(k)
            if not entry:
                continue
            by_map[k] = {mt: info["slots"] for mt, info in entry.get("methods", {}).items()}
            for methods in _iter_method_sets(entry):
                for method, info in methods.items():
                    bucket = merged.setdefault(method, {})
                    for s in info["slots"]:
                        levels += [s["min"], s["max"]]
                        method_min[method] = min(method_min.get(method, 100), s["min"])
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
        order_method = next((m for m in ORDER_METHODS if m in method_min), None)
        areas.append({
            "id": ids[sec], "name": ms[0].mapsec_name, "mapsec": sec, "order": 0, "maps": keys,
            "has_encounters": bool(merged), "has_gifts": bool(gifts or statics),
            "encounters": {m: list(b.values()) for m, b in merged.items()},
            "by_map": by_map,
            "gifts": gifts, "statics": statics, "items": items,
            "min_wild_level": min(levels) if levels else None,
            "order_level": method_min[order_method] if order_method else None,
            "order_method": order_method,
        })
    areas.sort(key=lambda a: (a["order_level"] is None, a["order_level"] or 0, a["mapsec"]))
    confirmed = bool(confirmed_order)
    if confirmed:
        pos = {i: n for n, i in enumerate(confirmed_order)}
        areas.sort(key=lambda a: pos.get(a["id"], len(pos)))  # stable: unknown ids keep heuristic order
    for n, a in enumerate(areas):
        a["order"] = n
    return {"order_confirmed": confirmed, "areas": areas}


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
    e4 = sorted((t for t, k in cands if k == "elite_four" and t["maps"]), key=lambda t: (t["maps"], t["id"]))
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
    areas = build_areas(ctx.data["maps"], ctx.data["encounters"], ev,
                        prev.get("order") if confirmed else None)
    write_json(ctx.rom_id, "areas", areas)
    if not confirmed:
        prof.area_order = {"order": [a["id"] for a in areas["areas"]], "confirmed": False}
        ctx.report.needs_confirmation(
            "area order is a heuristic (lowest slot level of the first of land, rock smash, water, super rod; then map-section id); confirm or reorder "
            "profile.json -> area_order")
    out = build_bosses(ctx.data["trainers"], ev, ctx.report)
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
    ctx.report.table("story", {"areas": len(areas["areas"]), "segments": len(out["segments"]),
                               "bosses": len(out["bosses"])})
    save_profile(prof)
