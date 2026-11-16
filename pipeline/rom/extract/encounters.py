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


def _in_rom(rom: RomImage, p: int) -> bool:
    return ROM_BASE <= p < ROM_BASE + len(rom)


def _ptr_ok(rom: RomImage, p: int, size: int = 0) -> bool:
    return p == 0 or (_in_rom(rom, p) and p + size <= ROM_BASE + len(rom))


def _valid_info(rom: RomImage, ptr: int, slots: int) -> bool:
    if not _in_rom(rom, ptr) or ptr + 8 > ROM_BASE + len(rom):
        return False
    arr = rom.u32(ptr + 4)
    if not _in_rom(rom, arr) or arr + 4 * slots > ROM_BASE + len(rom):
        return False
    for i in range(slots):
        lo, hi, sp = struct.unpack("<BBH", rom.bytes_at(arr + 4 * i, 4))
        if not (0 < lo <= hi <= 100 and 0 < sp < MAX_SPECIES_FIELD):
            return False
    return True


def _entry_ok(rom: RomImage, addr: int, stride: int, valid: set[tuple[int, int]]) -> bool:
    if addr < ROM_BASE or addr + stride > ROM_BASE + len(rom):
        return False
    g, n, pad = struct.unpack("<BBH", rom.bytes_at(addr, 4))
    ps = struct.unpack("<5I", rom.bytes_at(addr + 4, 20))
    return (g, n) in valid and pad == 0 and all(_ptr_ok(rom, p) for p in ps)


def find_wild_headers(rom: RomImage, maps: list[MapInfo]) -> dict | None:
    """Locate the wild-encounter header array. Anchor: an entry for the first map named
    "Route 101" whose land pointer is a valid 12-slot info, extended in both directions by
    entries naming valid maps, ending at a 0xFF-group terminator."""
    valid = {(m.group, m.num) for m in maps}
    anchors = [(m.group, m.num) for m in maps if m.mapsec_name == "Route 101"]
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
                land = struct.unpack_from("<I", data, i + 4)[0]
                if land and _valid_info(rom, land, SLOT_COUNT["land"]):
                    for stride in STRIDES:
                        if not _entry_ok(rom, addr, stride, valid):
                            continue
                        start = addr
                        while _entry_ok(rom, start - stride, stride, valid):
                            start -= stride
                        count = (addr - start) // stride
                        a = addr
                        while _entry_ok(rom, a, stride, valid):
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
    return {"addr": start, "stride": stride, "count": count, "fields": list(FIELDS),
            "evidence": [f"{count} entries of {stride} bytes {{u8 group, u8 num, u16 0, info* x"
                         f"{len(FIELDS)}}} from {start:#010x}, each naming a valid map, ending at "
                         f"a group-0xFF terminator; anchor: Route 101 land pointer is a valid "
                         f"12-slot info; pointer order {', '.join(FIELDS)} proven by slot counts "
                         "(5 water, 5 rock smash, 3 hidden, 10 fishing)"]}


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
    if not _in_rom(rom, arr) or arr + 4 * n > ROM_BASE + len(rom):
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
    maps = {(m.group, m.num): m for m in ctx.data.get("maps", [])}
    out: dict = {}
    addr = base
    while addr + stride <= ROM_BASE + len(rom):
        g, n, _ = struct.unpack("<BBH", rom.bytes_at(addr, 4))
        if g == TERMINATOR:
            break
        ptrs = struct.unpack(f"<{len(fields)}I", rom.bytes_at(addr + 4, 4 * len(fields)))
        bad = [p for p in ptrs if not _ptr_ok(rom, p, 8)]
        if bad:
            ctx.report.undecoded("wild_header", addr,
                                 f"header {g}.{n} has pointer {bad[0]:#010x} outside the ROM; table ends here")
            break
        key = f"{g}.{n}"
        m = maps.get((g, n))
        methods: dict = {}
        for field, p in zip(fields, ptrs):
            if not p:
                continue
            rate, slots = _read_slots(ctx, p, field, key)
            if field == "fishing":
                for rod, part in _split_fishing(slots).items():
                    methods[rod] = {"rate": rate, "slots": part}
            else:
                methods[field] = {"rate": rate, "slots": slots}
                if field == "hidden":
                    methods[field]["note"] = HIDDEN_NOTE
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
    from pipeline.rom.profile import save_profile

    if "wild_headers" not in ctx.profile.rom_tables:
        found = find_wild_headers(ctx.rom, ctx.data["maps"])
        if found is None:
            ctx.report.check("table wild_headers found", False, "not found in ROM")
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
            ctx.report.table(f"wild variants {key}", {
                "note": f"map {key} ({v['map_name']}) has {len(v['variants'])} encounter headers; "
                        "all kept under 'variants', index 0 = default"})
    r101 = next((v for v in data.values() if v["map_name"] == "Route 101"), None)
    land = [s["species_name"] for s in (r101 or {}).get("methods", {}).get("land", {}).get("slots", [])]
    ctx.report.check("Route 101 land has Zigzagoon and Wurmple",
                     "Zigzagoon" in land and "Wurmple" in land, ", ".join(sorted(set(map(str, land)))))
    if r101:
        total = sum(s["chance"] for s in r101["methods"]["land"]["slots"])
        ctx.report.check("Route 101 land chances sum to 100", total == 100, str(total))
