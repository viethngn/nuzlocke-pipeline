"""Map index: gMapGroups (group -> map headers) and the region-map section names.

Struct layouts: pokeemerald-expansion expansion/1.9.3 (MapHeader, RegionMapLocation);
addresses are found by decoded values, never hard-coded.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

from pipeline.rom.charmap import decode_text
from pipeline.rom.profile import Profile
from pipeline.rom.tables import _addr, _display, _string_offsets, _valid_name
from pipeline.world.mapdata import MAP_HEADER_SIZE
from pipeline.world.rom_image import ROM_BASE, RomImage

HEADER_EVENTS_OFF = 0x04
HEADER_SCRIPTS_OFF = 0x08
HEADER_MAPSEC_OFF = 0x14
REGION_ENTRY_SIZE = 8
NAME_MAX = 40
REGION_MAP_W, REGION_MAP_H = 28, 15     # exp1152 src/region_map.c:42-43 MAP_WIDTH / MAP_HEIGHT


def _valid_header(rom: RomImage, ptr: int) -> bool:
    if not rom.contains(ptr, MAP_HEADER_SIZE) or ptr % 4:
        return False
    h = rom.bytes_at(ptr, MAP_HEADER_SIZE)
    layout, events = struct.unpack_from("<II", h, 0)
    if not rom.contains(layout, 8):
        return False
    w, hh = struct.unpack("<ii", rom.bytes_at(layout, 8))
    if not (1 <= w <= 1024 and 1 <= hh <= 1024):
        return False
    return events == 0 or rom.contains(events)


def _group_len(rom: RomImage, ptr: int, limit: int) -> int:
    """Number of valid header pointers in the array at `ptr`, reading at most up to `limit`."""
    n = 0
    while ptr + 4 * n + 4 <= limit and rom.contains(ptr + 4 * n) \
            and _valid_header(rom, rom.u32(ptr + 4 * n)):
        n += 1
    return n


def find_map_groups(rom: RomImage) -> dict | None:
    """Locate gMapGroups: the longest run of pointers to arrays of valid map-header pointers."""
    data = rom.bytes_at(ROM_BASE, len(rom))
    nwords = len(data) // 4
    words = struct.unpack_from(f"<{nwords}I", data)
    end = ROM_BASE + len(data)
    memo: dict[int, bool] = {}

    def is_group(p: int) -> bool:
        if p not in memo:
            memo[p] = (p % 4 == 0 and ROM_BASE <= p < end - 4
                       and _valid_header(rom, rom.u32(p)))
        return memo[p]

    best = None
    i = 0
    while i < nwords:
        if not (ROM_BASE <= words[i] < end and is_group(words[i])):
            i += 1
            continue
        j = i
        while j < nwords and ROM_BASE <= words[j] < end and is_group(words[j]):
            j += 1
        if j - i >= 2:
            ptrs = list(words[i:j])
            counts = []
            for p in ptrs:
                above = [q for q in ptrs if q > p]
                limit = min(above) if above else end
                counts.append(_group_len(rom, p, limit))
            cand = (len(ptrs), sum(counts), i, counts)
            if best is None or cand[:2] > best[:2]:
                best = cand
        i = j
    if best is None:
        return None
    n_groups, n_maps, i, counts = best
    addr = ROM_BASE + 4 * i
    return {"addr": addr, "groups": counts,
            "evidence": [f"{n_groups} consecutive pointers at {addr:#010x}, each to an array of "
                         f"map-header pointers; {n_maps} headers all with a layout pointer "
                         "(width/height 1..1024) and an events pointer in ROM or 0"]}


def find_region_map_names(rom: RomImage, names: list[str] | None = None, index: int | None = None) -> dict | None:
    """gRegionMapEntries: {u8 x, y, width, height; u8 *name}. Anchored on the entry named
    Littleroot Town followed by Oldale Town (either case), or the two `names` (anchors.json);
    the table starts at the first valid entry before it, or `index` entries before it (anchors.json: the first
    name's mapsec id, for a table whose early ids are unnamed). Of several tables holding the pair, the longest.
    With `index`: entries 0..index-1 must be {x,y,w,h} on the region map with a NULL or valid name, and a map header
    must have mapsec `index`; else {"not_found": why}."""
    data = rom.bytes_at(ROM_BASE, len(rom))

    def name_at(ptr: int, allow_empty: bool = False) -> str | None:
        if not rom.contains(ptr):
            return None
        b = rom.bytes_at(ptr, min(NAME_MAX, ROM_BASE + len(rom) - ptr))
        if allow_empty and b[:1] == b"\xff":
            return ""                    # MAPSEC_NONE-style entry with an empty name
        return decode_text(b[:b.find(0xFF) + 1]) if _valid_name(b) else None

    def entry_name(addr: int, allow_empty: bool = False) -> str | None:
        off = addr - ROM_BASE
        if off < 0 or off + REGION_ENTRY_SIZE > len(data):
            return None
        return name_at(struct.unpack_from("<I", data, off + 4)[0], allow_empty)

    def bad_entry(addr: int) -> str | None:
        off = addr - ROM_BASE
        if off < 0 or off + REGION_ENTRY_SIZE > len(data):
            return "outside the ROM"
        x, y, w, h, p = struct.unpack_from("<4BI", data, off)
        if x + w > REGION_MAP_W or y + h > REGION_MAP_H:
            return f"({x},{y}) {w}x{h} is off the {REGION_MAP_W}x{REGION_MAP_H} region map"
        if p and name_at(p, True) is None:
            return f"name pointer {p:#010x} is neither NULL nor a name"
        return None

    best, refused = None, None
    pairs = [tuple(names)] if names else [("LITTLEROOT TOWN", "OLDALE TOWN"), ("Littleroot Town", "Oldale Town")]
    for first, second in pairs:
        for soff in _string_offsets(data, first):
            ptr = ROM_BASE + soff
            for slot in _pointer_slots(data, ptr):
                entry = ROM_BASE + slot - 4
                if (entry_name(entry) or "").lower() != first.lower():
                    continue
                if (entry_name(entry + REGION_ENTRY_SIZE) or "").lower() != second.lower():
                    continue
                start = entry
                while index is None and entry_name(start - REGION_ENTRY_SIZE) is not None:
                    start -= REGION_ENTRY_SIZE
                count = 0
                last_named = 0
                while entry_name(start + REGION_ENTRY_SIZE * count, True) is not None:
                    count += 1
                    if entry_name(start + REGION_ENTRY_SIZE * (count - 1)):
                        last_named = count
                count = last_named      # trailing empty-name entries are not part of the table
                if index is not None:
                    start, count = entry - index * REGION_ENTRY_SIZE, index + count
                    bad = next((f"entry {k} at {start + k * REGION_ENTRY_SIZE:#010x}: {why}" for k in range(index)
                                if (why := bad_entry(start + k * REGION_ENTRY_SIZE))), None)
                    if bad:
                        refused = f"{first!r} at {entry:#010x} as index {index}: {bad}"
                        continue
                if best is None or count > best["count"]:
                    best = {"addr": start, "stride": REGION_ENTRY_SIZE, "count": count,
                            "evidence": [f"entry {first!r} at {entry:#010x} followed by {second!r}; "
                                         f"table = {count} valid {{x,y,w,h,name*}} entries from "
                                         f"{start:#010x}; {repr(first) if names else 'Littleroot'} is index "
                                         f"{(entry - start) // REGION_ENTRY_SIZE}"]}
        if best:
            if index is not None and index not in _header_mapsecs(rom):
                return {"not_found": f"no map header has mapsec {index}, the index anchors.json gives {first!r}"}
            return best
    return {"not_found": f"region-map anchor refused: {refused}"} if refused else None


def _header_mapsecs(rom: RomImage) -> set[int]:
    mg = find_map_groups(rom)
    if mg is None:
        return set()
    out = set()
    for g, count in enumerate(mg["groups"]):
        gp = rom.u32(mg["addr"] + 4 * g)
        out |= {rom.u8(rom.u32(gp + 4 * n) + HEADER_MAPSEC_OFF) for n in range(count)}
    return out


def _pointer_slots(data: bytes, ptr: int) -> list[int]:
    needle = struct.pack("<I", ptr)
    out, i = [], data.find(needle)
    while i >= 0:
        if i % 4 == 0:
            out.append(i)
        i = data.find(needle, i + 1)
    return out


@dataclass
class MapInfo:
    group: int
    num: int
    header_addr: int
    mapsec: int
    mapsec_name: str
    events_ptr: int
    scripts_ptr: int


def list_maps(rom: RomImage, profile: Profile) -> list[MapInfo]:
    mg = profile.rom_tables["map_groups"]
    rn = profile.rom_tables.get("region_map_names")
    names: list[str] = []
    if rn:
        base, stride = _addr(rn["addr"]), int(rn["stride"])
        for i in range(int(rn["count"])):
            ptr = rom.u32(base + i * stride + 4)
            if not rom.contains(ptr):       # a NULL name (an id the table leaves out): no name
                names.append("")
                continue
            b = rom.bytes_at(ptr, min(NAME_MAX, ROM_BASE + len(rom) - ptr))
            names.append(_display(decode_text(b[:b.find(0xFF) + 1])))
    out: list[MapInfo] = []
    for g, count in enumerate(mg["groups"]):
        group_ptr = rom.u32(_addr(mg["addr"]) + 4 * g)
        for n in range(count):
            h = rom.u32(group_ptr + 4 * n)
            mapsec = rom.u8(h + HEADER_MAPSEC_OFF)
            out.append(MapInfo(g, n, h, mapsec, names[mapsec] if mapsec < len(names) else "",
                               rom.u32(h + HEADER_EVENTS_OFF), rom.u32(h + HEADER_SCRIPTS_OFF)))
    return out
