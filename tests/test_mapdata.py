import struct
from pathlib import Path

import pytest

from pipeline.paths import REPO
from pipeline.world import behaviors as mb
from pipeline.world.mapdata import MAP_HEADER_SIZE, MapData, decode_map_header
from pipeline.world.rom_image import RomError, RomImage

BASE = 0x08000000


def map_header_from_groups(rom, groups_addr: int, group: int, num: int) -> bytes:
    """gMapGroups is an array of pointers to arrays of MapHeader pointers."""
    return rom.bytes_at(rom.u32(rom.u32(groups_addr + 4 * group) + 4 * num), MAP_HEADER_SIZE)


def build_rom():
    rom = bytearray(0x4000)

    def a(off):
        return BASE + off

    def put(off, fmt, *v):
        struct.pack_into("<" + fmt, rom, off, *v)

    # gMapGroups @0x100 -> group array @0x110 -> header ptr @0x1000? header @0x200
    put(0x100, "I", a(0x110))
    put(0x110, "II", a(0x300), a(0x200))   # num 0 -> 0x300, num 1 -> 0x200
    # header for (0,1) at 0x200
    put(0x200, "I", a(0x400))              # layout
    put(0x204, "I", a(0x500))              # events
    put(0x20C, "I", a(0x600))              # connections
    put(0x212, "H", 77)
    # layout 10x8
    put(0x400, "ii", 10, 8)
    put(0x410, "II", a(0x700), a(0x800))
    # tilesets: metatileAttributes @0x10
    put(0x700 + 0x10, "I", a(0x1000))
    put(0x800 + 0x10, "I", a(0x1800))
    for i in range(512):
        put(0x1000 + 2 * i, "H", (0xF000 | i) if i < 256 else 0)
        put(0x1800 + 2 * i, "H", 0x1000 | ((i * 3) & 0xFF))
    # events: counts, warps ptr @8
    rom[0x500:0x504] = bytes([0, 2, 0, 0])
    put(0x508, "I", a(0x900))
    put(0x900, "hhBBBB", 3, 4, 0, 1, 9, 1)
    put(0x908, "hhBBBB", -1, 7, 2, 0, 5, 3)
    # connections
    put(0x600, "iI", 1, a(0xA00))
    put(0xA00, "BxxxiBBxx", 2, -5, 3, 4)
    return RomImage.from_bytes(bytes(rom))


def test_decode_synthetic_header():
    rom = build_rom()
    header = map_header_from_groups(rom, BASE + 0x100, 0, 1)
    assert len(header) == 0x1C
    m = decode_map_header(rom, header)
    assert (m.layout_ptr, m.width, m.height) == (BASE + 0x400, 10, 8)
    assert m.map_layout_id == 77
    assert len(m.primary_attrs) == 1024 and len(m.secondary_attrs) == 1024
    assert [(w.x, w.y, w.elevation, w.warp_id, w.dest_group, w.dest_num) for w in m.warps] == [
        (3, 4, 0, 1, 1, 9), (-1, 7, 2, 0, 3, 5)]
    assert [(c.direction, c.offset, c.group, c.num) for c in m.connections] == [("north", -5, 3, 4)]


def test_null_connections_and_events():
    rom = build_rom()
    h = bytearray(map_header_from_groups(rom, BASE + 0x100, 0, 1))
    h[0x04:0x08] = bytes(4)
    h[0x0C:0x10] = bytes(4)
    m = decode_map_header(rom, bytes(h))
    assert m.warps == [] and m.connections == []


def test_behavior_primary_secondary_split():
    rom = build_rom()
    m = decode_map_header(rom, map_header_from_groups(rom, BASE + 0x100, 0, 1))
    assert m.behavior(3) == 3
    assert m.behavior(515) == (3 * 3) & 0xFF
    assert m.behavior(5000) == 0
    assert m.behavior(300) == 0  # primary entry with zero attrs


def test_rom_bounds():
    rom = RomImage.from_bytes(b"\x01\x02\x03\x04")
    assert rom.u32(BASE) == 0x04030201
    with pytest.raises(RomError):
        rom.u8(BASE + 4)
    with pytest.raises(RomError):
        rom.u8(0x02000000)


def test_directional_block_examples():
    assert mb.directionally_blocked(mb.MB_NORMAL, mb.MB_IMPASSABLE_WEST, "east")
    assert mb.directionally_blocked(mb.MB_IMPASSABLE_NORTH, mb.MB_NORMAL, "north")
    for d in ("north", "south", "east", "west"):
        assert not mb.directionally_blocked(mb.MB_NORMAL, mb.MB_NORMAL, d)
    # Per 1.9.3 tables: leaving via D tests Is<D>Blocked(cur); entering tests Is<opp D>Blocked(target)
    assert not mb.directionally_blocked(mb.MB_IMPASSABLE_NORTH, mb.MB_NORMAL, "south")
    assert not mb.directionally_blocked(mb.MB_NORMAL, mb.MB_IMPASSABLE_WEST, "west")
    assert mb.directionally_blocked(mb.MB_NORMAL, mb.MB_IMPASSABLE_NORTH, "south")
    assert mb.directionally_blocked(mb.MB_IMPASSABLE_SOUTH, mb.MB_NORMAL, "south")
    assert mb.directionally_blocked(mb.MB_IMPASSABLE_WEST_AND_EAST, mb.MB_NORMAL, "west")
    assert mb.directionally_blocked(mb.MB_NORMAL, mb.MB_IMPASSABLE_SOUTH_AND_NORTH, "north")
    assert mb.directionally_blocked(mb.MB_NORMAL, mb.MB_IMPASSABLE_NORTHEAST, "south")
    assert mb.directionally_blocked(mb.MB_NORMAL, mb.MB_IMPASSABLE_NORTHEAST, "west")
    assert not mb.directionally_blocked(mb.MB_NORMAL, mb.MB_IMPASSABLE_NORTHEAST, "east")


def test_predicates():
    assert mb.is_water(mb.MB_OCEAN_WATER) and mb.is_water(mb.MB_EASTWARD_CURRENT)
    assert not mb.is_water(mb.MB_NORMAL) and not mb.is_water(mb.MB_SHALLOW_WATER)
    assert mb.is_tall_grass(mb.MB_LONG_GRASS) and not mb.is_tall_grass(mb.MB_SHORT_GRASS)
    assert mb.is_door(mb.MB_LADDER) and not mb.is_door(mb.MB_NORMAL)
    assert mb.arrow_warp_dir(mb.MB_SOUTH_ARROW_WARP) == "south"
    assert mb.arrow_warp_dir(mb.MB_NORMAL) is None
    assert mb.jump_dir(mb.MB_JUMP_WEST) == "west" and mb.jump_dir(mb.MB_JUMP_NORTHEAST) is None


def test_vanilla_littleroot():
    roms = sorted((REPO / "roms" / "emerald-us-f3ae0881" / "rom").glob("*.gba"))
    if not roms:
        pytest.skip("vanilla Emerald ROM not present")
    rom = RomImage(roms[0])
    m = decode_map_header(rom, map_header_from_groups(rom, 0x08486578, 0, 9))
    assert m.width > 0 and m.height > 0
    assert len(m.warps) >= 3
    assert all(w.dest_group == 1 for w in m.warps)
    assert isinstance(m, MapData)
