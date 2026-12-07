"""Metatile behaviours by engine (D-535 Part 2): 1.15.2 and fork ids read from the engine data, on real H&S map tiles;
Seaglass and vanilla keep the 1.9.3 ids. The ROM tests skip without the ROMs."""
from pathlib import Path

import pytest

from pipeline.rom.extract.maps import list_maps
from pipeline.rom.profile import load_profile
from pipeline.world import behaviors as B
from pipeline.world.graph import map_source
from pipeline.world.rom_image import RomImage

ROOT = Path(__file__).resolve().parent.parent
HNS, SEAGLASS, EMERALD = "pokemon-hns-79ee6df0", "seaglass-3.0-b9f4d332", "emerald-us-f3ae0881"


def _rom(rom_id):
    roms = sorted((ROOT / "roms" / rom_id / "rom").glob("*.gba"))
    if len(roms) != 1:
        pytest.skip(f"{rom_id} ROM not present")
    return RomImage(roms[0])


def _first_tiles(rom_id, raws):
    """{raw id: (map key, x, y, behaviour as read)} for the first map tile of each raw behaviour id in `raws`."""
    prof = load_profile(rom_id)
    rom, remap = _rom(rom_id), B.behavior_map(prof)
    out = {}
    for m in list_maps(rom, prof):
        src = map_source(rom, m, remap=remap)
        md = src.md
        for i, v in enumerate(src.grid):
            md.remap = {}
            raw = md.behavior(v & 0x3FF)        # the ROM's own id
            md.remap = remap
            if raw in raws and raw not in out:
                out[raw] = (src.key, i % md.width, i // md.width, md.behavior(v & 0x3FF))
        if len(out) == len(raws):
            break
    return prof, out


HNS_RAWS = {0x2C, 0x2D, 0x49, 0x4A, 0x4B, 0x4C, 0x4D, 0x4E, 0x4F, 0x55, 0x56, 0x57, 0x58, 0xC8, 0xC9, 0xD7, 0xD8, 0xEB,
            0xEC, 0xED, 0xEE, 0xEF, 0xF1, 0xF2}


@pytest.fixture(scope="module")
def hns_tiles():
    return _first_tiles(HNS, HNS_RAWS)


def test_hns_tiles_read_as_the_source_says(hns_tiles):
    prof, t = hns_tiles
    assert set(t) == HNS_RAWS                               # every class is on some H&S map
    mb = {raw: v[3] for raw, v in t.items()}
    assert all(m == B.EXT | raw for raw, m in mb.items())   # read through the engine data, not as 1.9.3's unused ids
    attrs = prof.rom_tables["tile_attributes"]
    # surfable: FAST_WATER, CYCLING_ROAD_WATER (exp1152 metatile_behavior.c:138-139), WATER_NORTH_ARROW_WARP (fork)
    assert all(B.is_water(mb[r]) for r in (0x2C, 0x2D, 0xF1))
    assert B.arrow_warp_dir(mb[0xF1]) == "north" and B.fires_warp(mb[0xF1])
    # stair warps: pressed east (up/down right) or west (up/down left) on the tile
    assert [B.arrow_warp_dir(mb[r]) for r in (0xEB, 0xEC, 0xED, 0xEE)] == ["east", "west", "east", "west"]
    assert all(B.fires_warp(mb[r]) for r in (0xEB, 0xEC, 0xED, 0xEE))
    # north-impassable grass and cave (the fork's IsNorthBlocked): no step north off them, none south onto them
    for r in (0xD7, 0xD8):
        assert B.directionally_blocked(mb[r], B.MB_NORMAL, "north")
        assert B.directionally_blocked(B.MB_NORMAL, mb[r], "south")
        assert not B.directionally_blocked(mb[r], B.MB_NORMAL, "south")
        assert B.encounter_kind(attrs, mb[r]) == "land"
    assert B.is_grass(attrs, mb[0xD7]) and not B.is_grass(attrs, mb[0xD8])     # a cave floor is never walked around
    # unmodelled movement: never planned onto from any side
    for r in (0x49, 0x4A, 0x4B, 0x4C, 0x4D, 0x4E, 0x55, 0x56, 0x57, 0xC8, 0xC9, 0xEF, 0xF2):
        assert all(B.directionally_blocked(B.MB_NORMAL, mb[r], d) for d in ("north", "south", "east", "west")), hex(r)
    assert B.directionally_blocked(mb[0x49], B.MB_NORMAL, "east")      # a horizontal step off sideways stairs
    assert not B.directionally_blocked(mb[0x49], B.MB_NORMAL, "south")
    # rock stairs only slow the walk, a stop-spinning tile only ends a spin: walkable
    for r in (0x4F, 0x58):
        assert not any(B.directionally_blocked(B.MB_NORMAL, mb[r], d) for d in ("north", "south", "east", "west"))


def _shore(attrs: bytes, remap: dict) -> list:
    """Surf gates of a 3x1 map: land (elevation 3) | metatile 1 | metatile 2, both at elevation 1."""
    from pipeline.world.graph import MapSource, build_graph_from_sources
    from pipeline.world.mapdata import MapData

    md = MapData(layout_ptr=0, width=3, height=1, primary_attrs=attrs + bytes(1024 - len(attrs)),
                 secondary_attrs=bytes(1024), remap=remap)
    g = build_graph_from_sources([MapSource("0.0", md, [0 | 3 << 12, 1 | 1 << 12, 2 | 1 << 12])])
    return [e for e in g.edges if e.get("gate") == "surf"]


def test_fast_water_offers_no_surf_from_land():
    # "the current is too fast": no Surf onto fast water from the shore; ocean water there offers it
    assert not _shore(bytes([0x00, 0, 0x2C, 0, 0x15, 0]), {0x2C: B.MB_FAST_WATER})
    assert _shore(bytes([0x00, 0, 0x15, 0, 0x15, 0]), {})


@pytest.mark.parametrize("rom_id", [SEAGLASS, EMERALD])
def test_seaglass_and_vanilla_keep_the_1_9_3_ids(rom_id):
    prof = load_profile(rom_id)
    assert B.behavior_map(prof) == {}
    # every check on a byte id is the 1.9.3 one: none of the new ids or rules reach below EXT
    old_surf = {0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x19, 0x22, 0x2A, 0x50, 0x51, 0x52, 0x53, 0x6C, 0x6D, 0x6F}
    assert {m for m in range(256) if B.is_water(m)} == old_surf
    assert {m for m in range(256) if B.arrow_warp_dir(m)} == {0x62, 0x63, 0x64, 0x65, 0x6D, 0x1B, 0x1C}
    blocked = {d: {m for m in range(256) if B.directionally_blocked(m, 0, d)} for d in ("north", "south", "east", "west")}
    assert blocked == {"north": {0x32, 0x34, 0x35, 0xC0}, "south": {0x33, 0x36, 0x37, 0xC0},
                       "east": {0x30, 0x34, 0x36, 0xC1, 0xBE}, "west": {0x31, 0x35, 0x37, 0xC1, 0xBE}}
    assert not any(B.directionally_blocked(0, m, "north") and m not in blocked["south"] for m in range(256))


def test_seaglass_reads_its_own_0x2c_tiles_as_before():
    prof, t = _first_tiles(SEAGLASS, {0x2C})
    if not t:
        pytest.skip("no 0x2C tile on Seaglass maps")
    assert t[0x2C][3] == 0x2C and not B.is_water(0x2C)


def test_an_engine_that_moves_a_known_id_is_refused(monkeypatch):
    import pipeline.rom.engine as E
    from types import SimpleNamespace as NS

    monkeypatch.setattr(E, "load_engine_data", lambda name, p: {"ids": {"MB_FAST_WATER": 0x30}})
    B._behavior_map.cache_clear()
    try:
        with pytest.raises(ValueError, match="MB_FAST_WATER"):
            B.behavior_map(NS(rom_id="x", layout="expansion", mechanics={"engine": "pokeemerald-expansion 9.9.9"}))
    finally:
        B._behavior_map.cache_clear()
