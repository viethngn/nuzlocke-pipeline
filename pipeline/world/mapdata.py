"""Decode map headers, layouts, tileset metatile attributes, warps and connections
from a ROM image.

Struct layouts from pokeemerald-expansion expansion/1.9.3 include/global.fieldmap.h.
"""
from __future__ import annotations

import functools
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import NamedTuple

from pipeline.world.rom_image import RomImage, RomError

LAYOUT_SOURCE = "pokeemerald-expansion expansion/1.9.3"

MAP_HEADER_SIZE = 0x1C
NUM_METATILES_IN_PRIMARY = 512
NUM_METATILES_TOTAL = 1024
BEHAVIOR_MASK = 0x00FF
CONNECTION_DIRECTIONS = {1: "south", 2: "north", 3: "west", 4: "east", 5: "dive", 6: "emerge"}
MAP_TYPE_UNDERWATER = 5       # include/constants/map_types.h


@dataclass
class Warp:
    x: int
    y: int
    elevation: int
    warp_id: int
    dest_group: int
    dest_num: int


@dataclass
class Connection:
    direction: str
    offset: int
    group: int
    num: int


@dataclass
class ObjectEvent:
    """ObjectEventTemplate (events struct: count u8 @0, pointer @4; 24 bytes each)."""
    local_id: int
    graphics_id: int
    x: int
    y: int
    elevation: int
    script: int
    flag_id: int
    movement_type: int = 0        # +9
    trainer_type: int = 0         # +12: 0 none, 1 normal (sees its facing), 2 see all directions, 3 buried
    trainer_range: int = 0        # +14 trainerRange_berryTreeId: sight in tiles for a trainer
    range_x: int = 0              # +10 movementRangeX:4 (bits 0-3): how far a walking type strays from x
    range_y: int = 0              # +10 movementRangeY:4 (bits 4-7)


OBJECT_EVENT_SIZE = 24


@dataclass
class MapData:
    layout_ptr: int
    width: int
    height: int
    primary_attrs: bytes
    secondary_attrs: bytes
    warps: list[Warp] = field(default_factory=list)
    connections: list[Connection] = field(default_factory=list)
    map_layout_id: int = 0
    objects: list[ObjectEvent] = field(default_factory=list)
    map_ptr: int = 0              # layout +0x0C: u16 grid (metatile | collision<<10 | elevation<<12)
    map_type: int = 0             # header +0x17 (MAP_TYPE_*)
    remap: dict = field(default_factory=dict)   # behaviors.behavior_map(profile): the engine's behaviours 1.9.3 lacks
    num_primary: int = NUM_METATILES_IN_PRIMARY     # metatiles in the primary tileset (GetNumMetatilesInPrimary)

    def behavior(self, metatile_id: int) -> int:
        if metatile_id < 0:
            return 0
        if metatile_id < self.num_primary:
            table, idx = self.primary_attrs, metatile_id
        else:
            table, idx = self.secondary_attrs, metatile_id - self.num_primary
        if idx * 2 + 2 > len(table):
            return 0
        mb = (table[idx * 2] | (table[idx * 2 + 1] << 8)) & BEHAVIOR_MASK
        return self.remap.get(mb, mb)


def _u32(b: bytes, off: int) -> int:
    return int.from_bytes(b[off:off + 4], "little")


class MapFormat(NamedTuple):
    """How a profile's engine lays out maps: `remap` (behaviors.behavior_map) and `layout`, the engine layout's
    structs.map_layout (the version byte's offset and the primary metatiles per version), None: 1.9.3 and vanilla, whose
    MapLayout ends at 0x18 and whose primary tileset always holds 512 metatiles."""
    remap: dict
    layout: dict | None


def map_format(profile) -> MapFormat:
    return _map_format(getattr(profile, "rom_id", None), getattr(profile, "layout", None),
                       (getattr(profile, "mechanics", None) or {}).get("engine"))


# shortcut: cached per (ROM, layout, engine) for the process, as behavior_map; a re-extract needs a restart
@functools.cache
def _map_format(rom_id, layout, engine) -> MapFormat:
    from pipeline.rom.layout import load_layout
    from pipeline.rom.tables import from_layout
    from pipeline.world.behaviors import behavior_map

    p = SimpleNamespace(rom_id=rom_id, layout=layout, mechanics={"engine": engine} if engine else {})
    return MapFormat(behavior_map(p), load_layout(p).structs.get("map_layout") if from_layout(p) else None)


def num_primary(rom: RomImage, layout_ptr: int, fmt: MapFormat | None) -> int:
    """Metatiles in the layout's primary tileset: GetNumMetatilesInPrimary on the layout's version byte where the engine
    has one (exp1152 / hns src/fieldmap.c), else 512. An FRLG-format layout (u32 attributes, 9-bit behaviours,
    ExtractMetatileAttribute) raises: not read."""
    lay = fmt.layout if fmt else None
    if not lay or "version" not in lay:
        return NUM_METATILES_IN_PRIMARY
    ver = rom.u8(layout_ptr + lay["version"])
    if ver == lay.get("u32_attributes_version"):
        # shortcut: FRLG-format layouts are refused (none on H&S); read the u32 attributes when a ROM has one
        raise RomError(f"layout at 0x{layout_ptr:08X} has version {ver}: FRLG metatile attributes (u32, 9-bit "
                       "behaviours) are not read")
    return lay["primary_metatiles"].get(str(ver), lay["primary_metatiles_default"])


def decode_map_header(rom: RomImage, header: bytes, fmt: MapFormat | None = None) -> MapData:
    if len(header) < MAP_HEADER_SIZE:
        raise RomError("map header too short")
    layout_ptr = _u32(header, 0x00)
    events_ptr = _u32(header, 0x04)
    conns_ptr = _u32(header, 0x0C)
    map_layout_id = int.from_bytes(header[0x12:0x14], "little")

    width = rom.s32(layout_ptr)
    height = rom.s32(layout_ptr + 4)
    primary = rom.u32(layout_ptr + 0x10)
    secondary = rom.u32(layout_ptr + 0x14)
    n = num_primary(rom, layout_ptr, fmt)
    primary_attrs = rom.bytes_at(rom.u32(primary + 0x10), n * 2)
    secondary_attrs = rom.bytes_at(rom.u32(secondary + 0x10), (NUM_METATILES_TOTAL - n) * 2)

    warps: list[Warp] = []
    if events_ptr:
        warp_count = rom.u8(events_ptr + 1)
        warps_ptr = rom.u32(events_ptr + 8)
        for i in range(warp_count if warps_ptr else 0):
            a = warps_ptr + 8 * i
            warps.append(Warp(x=rom.s16(a), y=rom.s16(a + 2), elevation=rom.u8(a + 4),
                              warp_id=rom.u8(a + 5), dest_num=rom.u8(a + 6),
                              dest_group=rom.u8(a + 7)))

    objects: list[ObjectEvent] = []
    if events_ptr:
        obj_count = rom.u8(events_ptr)
        objs_ptr = rom.u32(events_ptr + 4)
        for i in range(obj_count if objs_ptr else 0):
            a = objs_ptr + OBJECT_EVENT_SIZE * i
            objects.append(ObjectEvent(local_id=rom.u8(a), graphics_id=rom.u8(a + 1),
                                       x=rom.s16(a + 4), y=rom.s16(a + 6), elevation=rom.u8(a + 8),
                                       script=rom.u32(a + 16), flag_id=rom.u16(a + 20),
                                       movement_type=rom.u8(a + 9), trainer_type=rom.u16(a + 12),
                                       trainer_range=rom.u16(a + 14), range_x=rom.u8(a + 10) & 0xF,
                                       range_y=rom.u8(a + 10) >> 4 & 0xF))

    connections: list[Connection] = []
    if conns_ptr:
        count = rom.s32(conns_ptr)
        arr = rom.u32(conns_ptr + 4)
        for i in range(count if arr else 0):
            a = arr + 12 * i
            d = rom.u8(a)
            connections.append(Connection(direction=CONNECTION_DIRECTIONS.get(d, f"unknown{d}"),
                                          offset=rom.s32(a + 4), group=rom.u8(a + 8),
                                          num=rom.u8(a + 9)))

    return MapData(layout_ptr=layout_ptr, width=width, height=height,
                   primary_attrs=primary_attrs, secondary_attrs=secondary_attrs,
                   warps=warps, connections=connections, map_layout_id=map_layout_id,
                   objects=objects, map_ptr=rom.u32(layout_ptr + 0x0C), map_type=header[0x17],
                   remap=fmt.remap if fmt else {}, num_primary=n)


def read_grid(rom: RomImage, md: MapData) -> list[int]:
    """The layout's own block data (ROM), row-major width*height u16 values."""
    return [rom.u16(md.map_ptr + 2 * i) for i in range(md.width * md.height)]
