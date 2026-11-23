import struct
from pathlib import Path

import pytest

from pipeline.rom.extract.tiles import find_tile_attributes
from pipeline.world import behaviors as B
from pipeline.world.rom_image import ROM_BASE, RomImage

SEAGLASS = "seaglass-3.0-b9f4d332"
ROMS = sorted((Path(__file__).resolve().parents[1] / "roms" / SEAGLASS / "rom").glob("*.gba"))
ASH, SAND = 0x24, 0x25


def table() -> bytes:
    """240 entries as the expansion lays them out: bit 2 on MB_NORMAL (so it is not 0), grass, ash and sand with the
    encounter bit, water surfable (some with encounters too)."""
    t = bytearray([4] * 240)
    for mb in (B.MB_TALL_GRASS, B.MB_LONG_GRASS, B.MB_CAVE, ASH, SAND):
        t[mb] = 5
    for mb in B._SURFABLE:
        t[mb] = 6
    for mb in (B.MB_POND_WATER, B.MB_OCEAN_WATER):
        t[mb] = 7
    return bytes(t) + b"\x53"


def rom(tables=(), literals=()):
    data = bytearray(b"\xff" * 0x4000)
    for off in tables:
        data[off:off + 241] = table()
    for at, off in literals:
        data[at:at + 4] = struct.pack("<I", ROM_BASE + off)
    return RomImage.from_bytes(bytes(data))


def test_the_one_table_a_literal_points_at_is_found():
    t = find_tile_attributes(rom([0x1000], [(0x2000, 0x1000)]))
    assert t["addr"] == 0x08001000 and t["count"] == 240
    assert {ASH, SAND, B.MB_TALL_GRASS, B.MB_POND_WATER} <= set(t["encounter"]) and B.MB_NORMAL not in t["encounter"]
    assert B.MB_POND_WATER in t["surfable"] and ASH not in t["surfable"] and t["basis"]


def test_a_copy_nothing_points_at_does_not_count():
    assert find_tile_attributes(rom([0x1000, 0x3000], [(0x2000, 0x1000)]))["addr"] == 0x08001000


def test_two_pointed_tables_or_none_give_no_table_and_say_which():
    two = find_tile_attributes(rom([0x1000, 0x3000], [(0x2000, 0x1000), (0x2004, 0x3000)]))
    assert two == {"not_found": "2 pointed-at candidate tables (one is needed): 0x08001000, 0x08003000"}
    assert find_tile_attributes(rom([0x1000])) == {"not_found": "0 pointed-at candidate tables (one is needed)"}
    assert "addr" not in find_tile_attributes(rom([0x1000], [(0x2002, 0x1000)]))  # an unaligned word is no literal


def test_encounter_kind_by_the_table_and_by_the_hand_list():
    attrs = {"encounter": [B.MB_TALL_GRASS, B.MB_POND_WATER, ASH], "surfable": [B.MB_POND_WATER, B.MB_EASTWARD_CURRENT]}
    assert [B.encounter_kind(attrs, mb) for mb in (ASH, B.MB_POND_WATER, B.MB_EASTWARD_CURRENT, B.MB_CAVE)] == \
        ["land", "water", None, None]
    assert [B.encounter_kind(None, mb) for mb in (ASH, B.MB_CAVE, B.MB_EASTWARD_CURRENT, B.MB_WATERFALL)] == \
        [None, "land", "water", None]
    assert B.is_grass(attrs, ASH) and not B.is_grass(None, B.MB_CAVE)


@pytest.mark.skipif(not ROMS, reason="Seaglass ROM not present")
def test_seaglass_table():
    t = find_tile_attributes(RomImage(ROMS[0]))
    assert t["addr"] == 0x086994FC and t["count"] == 240 and {0x06, ASH, SAND} <= set(t["encounter"])
