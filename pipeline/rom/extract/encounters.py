"""Wild encounter tables: the header array (map -> encounter infos) and its slot tables.

Layout priors from pokeemerald-expansion expansion/1.9.3 (WildPokemonHeader, WildPokemonInfo,
WildPokemon), adjusted by what Seaglass's data proves: the header is 24 bytes
{u8 group; u8 num; u16 pad; info* x5} and the fifth pointer is the 10-slot fishing table, the
fourth a 3-slot table with rate 0 (written as method "hidden"). Addresses are found by decoded
values (valid map ids, valid infos, 0xFF terminator), never hard-coded.
"""
from __future__ import annotations

import struct

from pipeline.rom.extract.maps import MapInfo
from pipeline.world.rom_image import ROM_BASE, RomImage

# pointer fields after the 4-byte (group, num, pad) head, in header order
FIELDS = ("land", "water", "rock_smash", "hidden", "fishing")
STRIDES = (24, 20, 28)               # candidates; the one whose run reaches a terminator wins
SLOT_COUNT = {"land": 12, "water": 5, "rock_smash": 5, "hidden": 3, "fishing": 10}
LAND_CHANCES = [20, 20, 10, 10, 10, 10, 5, 5, 4, 4, 1, 1]
WATER_CHANCES = [60, 30, 5, 4, 1]
OLD_ROD = (0, 2, [70, 30])
GOOD_ROD = (2, 5, [60, 20, 20])
SUPER_ROD = (5, 10, [40, 40, 15, 4, 1])
TERMINATOR = 0xFF
HIDDEN_NOTE = "hidden (DexNav) encounters; slot odds not in the table"
MAX_SPECIES_FIELD = 2048


def _ptr_ok(rom: RomImage, p: int, size: int = 0) -> bool:
    return p == 0 or rom.contains(p, max(size, 1))


def _valid_info(rom: RomImage, ptr: int, slots: int) -> bool:
    if not rom.contains(ptr, 8):
        return False
    arr = rom.u32(ptr + 4)
    if not rom.contains(arr, max(4 * slots, 1)):
        return False
    for i in range(slots):
        lo, hi, sp = struct.unpack("<BBH", rom.bytes_at(arr + 4 * i, 4))
        if not (0 < lo <= hi <= 100 and 0 < sp < MAX_SPECIES_FIELD):
            return False
    return True


def _entry_ok(rom: RomImage, addr: int, stride: int, valid: set[tuple[int, int]], nptr: int = len(FIELDS)) -> bool:
    if addr < ROM_BASE or addr + stride > ROM_BASE + len(rom):
        return False
    g, n, pad = struct.unpack("<BBH", rom.bytes_at(addr, 4))
    ps = struct.unpack(f"<{nptr}I", rom.bytes_at(addr + 4, 4 * nptr))
    return (g, n) in valid and pad == 0 and all(_ptr_ok(rom, p) for p in ps)


def find_wild_headers(rom: RomImage, maps: list[MapInfo], fields=FIELDS, strides=STRIDES, anchor: str = "Route 101",
                      times: int = 1) -> dict | None:
    """Locate the wild-encounter header array. Anchor: an entry for the first map named
    "Route 101" (or `anchor`, any case) whose land pointer is a valid 12-slot info, extended in both directions by
    entries naming valid maps, ending at a 0xFF-group terminator. With `times` time-of-day sets of the
    `fields` pointers in a row (1.15.2 on), the land pointer of any set anchors."""
    valid = {(m.group, m.num) for m in maps}
    anchors = [(m.group, m.num) for m in maps if m.mapsec_name.lower() == anchor.lower()]
    nptr = len(fields) * times
    if not anchors:
        return None
    data = rom.bytes_at(ROM_BASE, len(rom))
    best = None
    for g, n in anchors:
        needle = bytes([g, n, 0, 0])
        i = data.find(needle)
        while i >= 0:
            addr = ROM_BASE + i
            if i % 4 == 0:
                lands = [struct.unpack_from("<I", data, i + 4 + 4 * len(fields) * k)[0] for k in range(times)]
                if any(land and _valid_info(rom, land, SLOT_COUNT["land"]) for land in lands):
                    for stride in strides:
                        if not _entry_ok(rom, addr, stride, valid, nptr):
                            continue
                        start = addr
                        while _entry_ok(rom, start - stride, stride, valid, nptr):
                            start -= stride
                        count = (addr - start) // stride
                        a = addr
                        while _entry_ok(rom, a, stride, valid, nptr):
                            a += stride
                            count += 1
                        if a + 4 > ROM_BASE + len(rom) or rom.u8(a) != TERMINATOR:
                            continue
                        cand = (count, start, stride)
                        if best is None or cand > best:
                            best = cand
            i = data.find(needle, i + 1)
    if best is None:
        return None
    count, start, stride = best
    return {"addr": start, "stride": stride, "count": count, "fields": list(fields),
            "evidence": [f"{count} entries of {stride} bytes {{u8 group, u8 num, u16 0, info* x"
                         f"{nptr}}} from {start:#010x}, each naming a valid map, ending at "
                         f"a group-0xFF terminator; anchor: {anchor} land pointer is a valid "
                         f"12-slot info; pointer order {', '.join(fields)} proven by slot counts "
                         f"({', '.join(f'{SLOT_COUNT[f]} {f}'.replace('_', ' ') for f in fields[1:])})"]}


def find_wild_headers_vanilla(rom: RomImage, layout, maps: list[MapInfo]) -> dict | None:
    """pokeemerald gWildMonHeaders (20 bytes: group, num, pad, land/water/rock smash/fishing info pointers) by its pret
    symbol, checked: every entry names a valid map, the run ends at a group-0xFF terminator and holds Route 101 with a
    valid 12-slot land info; else the anchor search above with that layout. No hidden-grass field in vanilla."""
    from pipeline.rom.symbols import rom_symbols
    W = layout.structs["wild_header"]
    fields = sorted(("land", "water", "rock_smash", "fishing"), key=W.get)
    assert [W[f] for f in fields] == [4, 8, 12, 16], "decode_encounters reads the info pointers from +4 in a row"
    valid = {(m.group, m.num) for m in maps}
    r101 = {(m.group, m.num) for m in maps if m.mapsec_name == "Route 101"}
    sha1, syms = rom_symbols(rom)
    start, ev = syms.get("gWildMonHeaders"), []
    if start is not None:
        a, seen = start, False
        while _entry_ok(rom, a, W["size"], valid, len(fields)):
            seen |= tuple(rom.bytes_at(a, 2)) in r101 and _valid_info(rom, rom.u32(a + W["land"]), SLOT_COUNT["land"])
            a += W["size"]
        if seen and rom.contains(a) and rom.u8(a) == TERMINATOR:
            count = (a - start) // W["size"]
            return {"addr": start, "stride": W["size"], "count": count, "fields": fields, "evidence": [
                f"pret symbols {sha1}: gWildMonHeaders; {count} entries of {W['size']} bytes naming valid maps up to "
                f"the group-0xFF terminator, Route 101 land a valid 12-slot info; fields {', '.join(fields)} "
                "(pokeemerald include/wild_encounter.h:19)"]}
        ev.append(f"pret symbol gWildMonHeaders 0x{start:08X} failed its anchor check")
    found = find_wild_headers(rom, maps, tuple(fields), (W["size"],))
    return found and found | {"evidence": ev + found["evidence"]}


def find_wild_headers_layout(rom: RomImage, profile, maps: list[MapInfo], anchor: str) -> dict | str | None:
    """1.15.2 on: WildPokemonHeader {group, num, encounterTypes[TIMES_OF_DAY_COUNT]} with the layout's size and field
    order, anchored on `anchor` (anchors.json's wild map); `times` names each set by enum TimeOfDay. A str: why the
    layout is refused (not found: None)."""
    from pipeline.rom.layout import load_layout
    lay = load_layout(profile)
    W = lay.structs["wild_header"]
    fields = sorted(("land", "water", "rock_smash", "fishing", "hidden"), key=W.get)
    if [W[f] for f in fields] != [4, 8, 12, 16, 20] or W["time_stride"] != 4 * len(fields):
        return (f"layout wild_header fields {', '.join(f'{f} +{W[f]}' for f in fields)}, time_stride "
                f"{W['time_stride']}: decode_encounters reads the info pointers from +4 in a row, one set per time")
    found = find_wild_headers(rom, maps, tuple(fields), (W["size"],), anchor, W["times"])
    if found is None:
        return None
    times = [n.removeprefix("TIME_").lower() for n, _v in sorted(W["time_names"].items(), key=lambda kv: kv[1])]
    fb = next(n for n, v in W["time_names"].items() if v == lay.mechanics.get("time_of_day_fallback"))
    return found | {"times": times[:W["times"]], "evidence": found["evidence"] + [
        f"layout WildPokemonHeader {W['size']} bytes: {W['times']} sets ({', '.join(times)}) of "
        f"{', '.join(fields)}; a null pointer in a time's set falls back to {fb} "
        "(OW_TIME_OF_DAY_FALLBACK, GetTimeOfDayForEncounters): not copied into the other times"]}


def _slot_chances(method: str) -> list[int | None]:
    if method == "land":
        return LAND_CHANCES
    if method in ("water", "rock_smash"):
        return WATER_CHANCES
    return [None] * SLOT_COUNT[method]       # hidden: chances not established


def _read_slots(ctx, info: int, method: str, where: str) -> tuple[int, list[dict]]:
    rom = ctx.rom
    rate = rom.u8(info)
    arr = rom.u32(info + 4)
    n = SLOT_COUNT[method]
    if not rom.contains(arr, max(4 * n, 1)):
        ctx.report.undecoded("wild_slots", info, f"{where} {method}: slot array {arr:#010x} outside the ROM")
        return rate, []
    chances = _slot_chances(method)
    slots = []
    for i in range(n):
        lo, hi, sp = struct.unpack("<BBH", rom.bytes_at(arr + 4 * i, 4))
        try:
            name = ctx.tables.species(sp).name
        except Exception:
            name = None
            ctx.report.undecoded("wild_species", arr + 4 * i,
                                 f"{where} {method} slot {i}: species id {sp} not in the species table")
        slots.append({"species": sp, "species_name": name, "min": lo, "max": hi,
                      "chance": chances[i]})
    return rate, slots


def real_tables(doc):
    """encounters.json's or areas.json's document as every reader of the tables sees it, changed in place: a slot of
    species 0 (SPECIES_NONE) is no encounter, and a table with only such slots is absent. The files keep the ROM's
    slots: build_areas places an area by their levels.
    shortcut: a timed table with only such slots at one time then reads as null there (the fallback time's table); mark
    the time when a ROM has one."""
    doc = doc or {}
    rows = doc["areas"] or [] if "areas" in doc else doc.values()
    for row in rows:
        for tabs in (row.get("encounters"), row.get("methods"), *(row.get("by_map") or {}).values(),
                     *(v.get("methods") for v in row.get("variants") or [])):
            for m, t in list(tabs.items()) if isinstance(tabs, dict) else ():
                if slots := t.get("slots"):
                    t["slots"] = [s for s in slots if s.get("species") != 0]
                    if not t["slots"]:
                        del tabs[m]
    return doc


def _split_fishing(slots: list[dict]) -> dict[str, list[dict]]:
    out = {}
    for name, (a, b, ch) in (("old_rod", OLD_ROD), ("good_rod", GOOD_ROD), ("super_rod", SUPER_ROD)):
        part = [dict(s) for s in slots[a:b]]
        for s, c in zip(part, ch):
            s["chance"] = c
        out[name] = part
    return out


def decode_encounters(ctx) -> dict:
    """Decode every header into {"<group>.<num>": {map_name, mapsec, methods}}."""
    rom = ctx.rom
    t = ctx.profile.rom_tables["wild_headers"]
    base = int(t["addr"], 0) if isinstance(t["addr"], str) else int(t["addr"])
    stride = int(t["stride"])
    fields = t.get("fields", list(FIELDS))
    times = t.get("times")      # 1.15.2 on: one set of the fields per time of day, every slot tagged with its time
    nptr = len(fields) * len(times or [None])
    maps = {(m.group, m.num): m for m in ctx.data.get("maps", [])}
    out: dict = {}
    addr = base
    while addr + stride <= ROM_BASE + len(rom):
        g, n, _ = struct.unpack("<BBH", rom.bytes_at(addr, 4))
        if g == TERMINATOR:
            break
        ptrs = struct.unpack(f"<{nptr}I", rom.bytes_at(addr + 4, 4 * nptr))
        bad = [p for p in ptrs if not _ptr_ok(rom, p, 8)]
        if bad:
            ctx.report.undecoded("wild_header", addr,
                                 f"header {g}.{n} has pointer {bad[0]:#010x} outside the ROM; table ends here")
            break
        key = f"{g}.{n}"
        m = maps.get((g, n))
        methods: dict = {}
        for k, p in enumerate(ptrs):
            field = fields[k % len(fields)]
            if not p:       # a null time slot is not copied: the game falls back (mechanics.time_of_day_fallback)
                continue
            rate, slots = _read_slots(ctx, p, field, key)
            parts = _split_fishing(slots) if field == "fishing" else {field: slots}
            for name, part in parts.items():
                if times:
                    when = times[k // len(fields)]
                    got = methods.setdefault(name, {"rates": {}, "slots": []})
                    got["rates"][when] = rate
                    got["slots"] += [s | {"time": when} for s in part]
                else:
                    methods[name] = {"rate": rate, "slots": part}
                if field == "hidden":
                    methods[name]["note"] = HIDDEN_NOTE
        if key in out:      # several headers for one map (chosen by a story var): variants
            out[key].setdefault("variants", [{"index": 0, "methods": out[key]["methods"]}]).append(
                {"index": len(out[key]["variants"]) if "variants" in out[key] else 1,
                 "methods": methods})
        else:
            out[key] = {"map_name": m.mapsec_name if m else "",
                        "mapsec": m.mapsec if m else None, "methods": methods}
        addr += stride
    return out


def step_encounters(ctx) -> None:
    from pipeline.rom.extract.output import write_json
    from pipeline.rom.profile import load_anchors, save_profile
    from pipeline.rom.tables import _display, from_layout

    wild = load_anchors(ctx.rom_id).get("wild") or {"map": "Route 101", "land": ["Zigzagoon", "Wurmple"]}
    if "wild_headers" not in ctx.profile.rom_tables:
        if ctx.profile.layout == "vanilla":
            from pipeline.rom.layout import load_layout
            found = find_wild_headers_vanilla(ctx.rom, load_layout(ctx.profile), ctx.data["maps"])
        elif from_layout(ctx.profile):
            found = find_wild_headers_layout(ctx.rom, ctx.profile, ctx.data["maps"], wild["map"])
        else:
            found = find_wild_headers(ctx.rom, ctx.data["maps"])
        if not isinstance(found, dict):
            ctx.report.check("table wild_headers found", False, found or "not found in ROM")
            return
        found = dict(found)
        found["addr"] = f"0x{found['addr']:08X}"
        ctx.profile.rom_tables["wild_headers"] = found
        save_profile(ctx.profile)
    t = ctx.profile.rom_tables["wild_headers"]
    data = decode_encounters(ctx)
    ctx.data["encounters"] = data
    write_json(ctx.rom_id, "encounters", data)
    ctx.report.table("wild_headers", {k: v for k, v in t.items() if k != "fields"}
                     | {"decoded": len(data)})
    for key, v in data.items():
        if "variants" in v:
            ctx.report.note(f"wild variants {key}: map {key} ({v['map_name']}) has {len(v['variants'])} "
                            "encounter headers; all kept under 'variants', index 0 = default")
    where, want = _display(wild["map"]), [_display(x) for x in wild["land"]]
    r101 = next((v for v in data.values() if v["map_name"] == where), None)
    land = [s["species_name"] for s in (r101 or {}).get("methods", {}).get("land", {}).get("slots", [])]
    titled = {str(x).title() for x in land}     # vanilla names are stored upper case
    ctx.report.check(f"{where} land has {' and '.join(want)}",
                     all(x in titled for x in want), ", ".join(sorted(set(map(str, land)))))
    if r101:
        by_time: dict = {}
        for s in r101["methods"]["land"]["slots"]:
            by_time[s.get("time")] = by_time.get(s.get("time"), 0) + s["chance"]
        ctx.report.check(f"{where} land chances sum to 100", set(by_time.values()) == {100},
                         ", ".join(f"{k}: {v}" if k else str(v) for k, v in by_time.items()))
