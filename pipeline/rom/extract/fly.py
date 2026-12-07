"""Extract step `fly`: where the Fly map can take the player -> fly.json.

Engine facts (pokeemerald-expansion 1.9.3 src/region_map.c, the same as vanilla pokeemerald):
- The Fly map's cursor moves over a grid of map-section squares, one square per d-pad move, and stops at the grid's
  edges (ProcessRegionMapInput_Full: MAPCURSOR_X_MIN..X_MAX, Y_MIN..Y_MAX). A section's squares are
  gRegionMapEntries[mapsec] {u8 x, y, width, height; name*} (profile rom_tables.region_map_names), counted from the
  grid's top-left square.
- A on a town flies to sMapHealLocations[mapsec] = {map group, map num, heal location}: u8[3] per mapsec from mapsec
  0 (the towns, then the routes with heal location 0). Found by content: the run of entries whose map has that
  mapsec (maps.json), kept only when found once.
- GetMapsecType: a town can be flown to once its FLAG_VISITED_<town> is set; those flags run in mapsec order. Found
  by content: the one base F where flag F + i is set only on town i's map (a map script or coord event,
  flag_setters.json) for every town.
"""
from __future__ import annotations

import collections
import re
import struct

from pipeline.world.rom_image import ROM_BASE

HEAL_ENTRY = 3
MIN_TOWNS = 8      # a run this long of (map with mapsec i) entries is the table, not chance


def find_heal_table(data: bytes, maps: list[dict]) -> dict:
    """sMapHealLocations by content: {"addr", "count", "entries": [(group, num, heal)]} or {"not_found": why}."""
    by_sec: dict[int, set] = {}
    for m in maps:
        by_sec.setdefault(m["mapsec"], set()).add((m["group"], m["num"]))
    hits = set()
    for g, n in by_sec.get(0, ()):
        needle, i = bytes((g, n)), data.find(bytes((g, n)))
        while i >= 0:
            k = 0
            while i + HEAL_ENTRY * (k + 1) <= len(data) and \
                    (data[i + HEAL_ENTRY * k], data[i + HEAL_ENTRY * k + 1]) in by_sec.get(k, ()):
                k += 1
            if k >= MIN_TOWNS:
                hits.add((i, k))
            i = data.find(needle, i + 1)
    if not hits:
        return _vote(data, by_sec)
    if len(hits) != 1:
        return {"not_found": f"{len(hits)} runs of >= {MIN_TOWNS} {{group, num, heal}} entries whose map has mapsec "
                             f"0, 1, 2...: {sorted(hex(ROM_BASE + o) for o, _ in hits)[:5]}"}
    (o, k), = hits
    return {"addr": ROM_BASE + o, "count": k,
            "entries": [tuple(data[o + HEAL_ENTRY * i:o + HEAL_ENTRY * (i + 1)]) for i in range(k)]}


def _vote(data: bytes, by_sec: dict) -> dict:
    """A sparse table (designated initializers, towns at scattered mapsecs: zeros between): each {group, num, heal != 0}
    occurrence of a map with mapsec s votes for base = offset - 3 s; the one base with >= MIN_TOWNS votes and at least
    twice the runner-up's. Entries are kept only where the map has that mapsec (others None)."""
    votes: collections.Counter = collections.Counter()
    for sec, keys in by_sec.items():
        for g, n in keys:
            i = data.find(bytes((g, n)))
            while i >= 0:
                if i + 2 < len(data) and data[i + 2] and i >= HEAL_ENTRY * sec:
                    votes[i - HEAL_ENTRY * sec] += 1
                i = data.find(bytes((g, n)), i + 1)
    (best, nb), *rest = votes.most_common(2) or [(0, 0)]
    if nb < MIN_TOWNS or (rest and rest[0][1] * 2 > nb):
        return {"not_found": f"no {{group, num, heal}} run from mapsec 0, and no mapsec-indexed base with >= "
                             f"{MIN_TOWNS} towns and twice the runner-up's votes: {votes.most_common(2)}"}
    count = max(by_sec) + 1
    entries = [tuple(data[best + HEAL_ENTRY * s:best + HEAL_ENTRY * (s + 1)]) for s in range(count)]
    entries = [e if (e[0], e[1]) in by_sec.get(s, ()) else None for s, e in enumerate(entries)]
    return {"addr": ROM_BASE + best, "count": count, "entries": entries, "sparse": nb}


def find_visited_flags(town_maps: list[str], setters: dict) -> int | None:
    """The base F where flag F + i is set only on town_maps[i] (by a map script or coord event), for every town; None
    unless exactly one base fits."""
    def only_on(flag: int, key: str) -> bool:
        ss = setters.get(str(flag)) or []
        return bool(ss) and all(s["map"] == key and s["source"] in ("map_script", "coord") for s in ss)
    bases = [int(f) for f in setters if only_on(int(f), town_maps[0])]
    fits = [b for b in bases if all(only_on(b + i, k) for i, k in enumerate(town_maps))]
    return fits[0] if len(fits) == 1 else None


# FlyLocation {enum RegionMapType regionMapType (4 bytes); u16 flag; u16 mapsec}: a nonzero flag and mapsec
FLY_LOCATION = rb"[\x00-\x07]\x00\x00\x00(?!\x00\x00).[\x00-\x0f][\x01-\xff]\x00"


def find_fly_locations(data: bytes, towns: set[int]) -> dict:
    """1.15.2 on: sFlyLocations by content: the one run of {type, flag, mapsec} entries naming >= MIN_TOWNS of the
    towns; {"addr", "count", "flags": {mapsec: flag (its first entry)}} or {"not_found": why}."""
    runs = []
    for m in re.finditer(rb"(?:" + FLY_LOCATION + rb"){4,}", data, re.S):
        ents = [struct.unpack_from("<IHH", data, o) for o in range(m.start(), m.end(), 8)]
        if len({sec for _t, _f, sec in ents if sec in towns}) >= MIN_TOWNS:
            runs.append((m.start(), ents))
    if len(runs) != 1:
        return {"not_found": f"{len(runs)} runs of {{regionMapType, flag, mapsec}} entries naming >= {MIN_TOWNS} "
                             "towns (sFlyLocations)"}
    (o, ents), = runs
    flags: dict[int, int] = {}
    for _t, f, sec in ents:
        flags.setdefault(sec, f)
    return {"addr": ROM_BASE + o, "count": len(ents), "flags": flags}


def find_fly(rom, profile, maps: list[dict], setters: dict) -> dict:
    """fly.json: {destinations: [{name, mapsec, map, heal_location, visited_flag, square, size}], evidence} or
    {not_found: why}."""
    from pipeline.rom.tables import _addr

    heal = find_heal_table(rom.bytes_at(ROM_BASE, len(rom)), maps)
    if "not_found" in heal:
        return heal
    rn = profile.rom_tables.get("region_map_names")
    if not rn:
        return {"not_found": "no region_map_names table in the profile (the Fly map's squares)"}
    base, stride = _addr(rn["addr"]), int(rn["stride"])
    names = {m["mapsec"]: m["mapsec_name"] for m in maps}
    towns = [(sec, *e) for sec, e in enumerate(heal["entries"]) if e and e[2]]
    flag0 = find_visited_flags([f"{g}.{n}" for _, g, n, _ in towns], setters)
    if flag0 is None:
        locs = find_fly_locations(rom.bytes_at(ROM_BASE, len(rom)), {sec for sec, *_ in towns})
        if "not_found" in locs:
            return {"not_found": f"sMapHealLocations found at {heal['addr']:#010x} ({len(towns)} towns), but no "
                                 "single run of visited flags (one per town, set only on that town's map, in mapsec "
                                 f"order) in flag_setters.json, and {locs['not_found']}"}
        flags = locs["flags"]
        dropped = [sec for sec, *_ in towns if sec not in flags]
        towns = [t for t in towns if t[0] in flags]
        flag_ev = (f"visited flags from sFlyLocations at {locs['addr']:#010x} ({locs['count']} {{regionMapType, "
                   "flag, mapsec} entries, the first entry per mapsec; expansion 1.15.2 src/region_map.c "
                   "FlyLocation)" + (f"; heal entries with no fly location (not destinations): mapsec "
                                     f"{', '.join(map(str, dropped))}" if dropped else ""))
    else:
        flags = {sec: flag0 + i for i, (sec, *_r) in enumerate(towns)}
        flag_ev = (f"visited flags {flag0:#x}..{flag0 + len(towns) - 1:#x}: flag {flag0:#x} + i is set only on town "
                   "i's map (flag_setters.json, map script or coord event)")
    dests = []
    for sec, g, n, hl in towns:
        x, y, w, h = rom.bytes_at(base + sec * stride, 4)
        dests.append({"name": names.get(sec, f"mapsec {sec}"), "mapsec": sec, "map": f"{g}.{n}", "heal_location": hl,
                      "visited_flag": flags[sec], "square": [x, y], "size": [w, h]})
    return {"destinations": dests, "evidence": [
        f"sMapHealLocations at {heal['addr']:#010x}: {heal['count']} u8[3] {{group, num, heal location}} entries, "
        f"entry i's map has mapsec i (maps.json); the {len(towns)} with a heal location are the towns",
        flag_ev,
        f"square/size: gRegionMapEntries at {rn['addr']} {{x, y, width, height}}, from the Fly map grid's top-left "
        "square (expansion 1.9.3 region_map.c GetMapSecIdAt)"]}


def step_fly(ctx) -> None:
    from pipeline.rom.extract.output import write_json

    maps = [{"group": m.group, "num": m.num, "mapsec": m.mapsec, "mapsec_name": m.mapsec_name} for m in ctx.data["maps"]]
    out = find_fly(ctx.rom, ctx.profile, maps, (ctx.data.get("flag_setters") or {}).get("setters") or {})
    ctx.report.check("fly destinations found", "not_found" not in out, out.get("not_found", ""))
    if "not_found" in out:
        return
    write_json(ctx.rom_id, "fly", out)
    ctx.report.table("fly", {"destinations": len(out["destinations"]), "evidence": out["evidence"]})
