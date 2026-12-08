"""Metatile behaviours by engine (D-535 Part 2): 1.15.2 and fork ids read from the engine data, on real H&S map tiles;
Seaglass and vanilla keep the 1.9.3 ids. The ROM tests skip without the ROMs."""
from pathlib import Path

import pytest

from pipeline.rom.extract.maps import list_maps
from pipeline.rom.profile import load_profile
from pipeline.world import behaviors as B
from pipeline.world.graph import map_source
from pipeline.world.mapdata import map_format
from pipeline.world.rom_image import RomImage

ROOT = Path(__file__).resolve().parent.parent
HNS, SEAGLASS, EMERALD = "pokemon-hns-79ee6df0", "seaglass-3.0-b9f4d332", "emerald-us-f3ae0881"


def _rom(rom_id):
    roms = sorted((ROOT / "roms" / rom_id / "rom").glob("*.gba"))
    if len(roms) != 1:
        pytest.skip(f"{rom_id} ROM not present")
    return RomImage(roms[0])


def _census(rom_id, raws):
    """{raw id: (count of map tiles, first (map key, x, y), behaviour as read)} over every map, read as the game does."""
    prof = load_profile(rom_id)
    rom, fmt = _rom(rom_id), map_format(prof)
    out = {}
    for m in list_maps(rom, prof):
        src = map_source(rom, m, fmt=fmt)
        md = src.md
        for i, v in enumerate(src.grid):
            md.remap = {}
            raw = md.behavior(v & 0x3FF)        # the ROM's own id
            md.remap = fmt.remap
            if raw in raws:
                n, at, mb = out.get(raw, (0, (src.key, i % md.width, i // md.width), md.behavior(v & 0x3FF)))
                out[raw] = (n + 1, at, mb)
    return prof, out


# read with the layout's own primary metatile count (D-536): which new classes H&S maps hold, and how many tiles
HNS_PRESENT = {0x49: 53, 0x4A: 44, 0x4B: 68, 0x4C: 46, 0x4D: 68, 0x4E: 43, 0x4F: 1053, 0x58: 2, 0xC8: 1361, 0xD7: 74,
               0xD8: 458, 0xF1: 18}
HNS_ABSENT = {0x2C, 0x2D, 0x54, 0x55, 0x56, 0x57, 0xC9, 0xEB, 0xEC, 0xED, 0xEE, 0xEF, 0xF2}
DIRS = ("north", "south", "east", "west")


@pytest.fixture(scope="module")
def hns_census():
    return _census(HNS, set(HNS_PRESENT) | HNS_ABSENT)


def test_hns_maps_hold_these_new_classes_and_no_others(hns_census):
    _prof, t = hns_census
    assert {r: v[0] for r, v in t.items()} == HNS_PRESENT
    assert all(v[2] == B.EXT | r for r, v in t.items())     # read through the engine data, not as 1.9.3's unused ids


def test_hns_tiles_read_as_the_source_says(hns_census):
    prof, t = hns_census
    mb = {raw: v[2] for raw, v in t.items()}
    attrs = prof.rom_tables["tile_attributes"]
    assert B.is_water(mb[0xF1]) and B.arrow_warp_dir(mb[0xF1]) == "north" and B.fires_warp(mb[0xF1])
    # north-impassable grass and cave (the fork's IsNorthBlocked): no step north off them, none south onto them
    for r in (0xD7, 0xD8):
        assert B.directionally_blocked(mb[r], B.MB_NORMAL, "north")
        assert B.directionally_blocked(B.MB_NORMAL, mb[r], "south")
        assert not B.directionally_blocked(mb[r], B.MB_NORMAL, "south")
        assert B.encounter_kind(attrs, mb[r]) == "land"
    assert B.is_grass(attrs, mb[0xD7]) and not B.is_grass(attrs, mb[0xD8])     # a cave floor is never walked around
    assert all(B.directionally_blocked(B.MB_NORMAL, mb[0xC8], d) for d in DIRS)  # the cycling-road pull: unmodelled
    for r in (0x4F, 0x58):              # rock stairs only slow the walk, a stop-spinning tile only ends a spin
        assert not any(B.directionally_blocked(B.MB_NORMAL, mb[r], d) for d in DIRS)


def test_absent_classes_on_synthetic_tiles():
    """The classes no H&S map holds, through MapData.behavior with the 1.15.2 + H&S remap, on made-up tiles."""
    from pipeline.world.mapdata import MapData

    fmt = map_format(load_profile(HNS))
    raws = sorted(HNS_ABSENT)
    attrs = bytes(b for r in raws for b in (r, 0))
    md = MapData(layout_ptr=0, width=1, height=1, primary_attrs=attrs + bytes(1280 - len(attrs)),
                 secondary_attrs=bytes(768), remap=fmt.remap, num_primary=640)
    mb = {r: md.behavior(i) for i, r in enumerate(raws)}
    assert mb == {r: B.EXT | r for r in raws}
    # surfable: FAST_WATER, CYCLING_ROAD_WATER (exp1152 metatile_behavior.c:138-139)
    assert B.is_water(mb[0x2C]) and B.is_water(mb[0x2D])
    # stair warps: pressed east (up/down right) or west (up/down left) on the tile
    assert [B.arrow_warp_dir(mb[r]) for r in (0xEB, 0xEC, 0xED, 0xEE)] == ["east", "west", "east", "west"]
    assert all(B.fires_warp(mb[r]) for r in (0xEB, 0xEC, 0xED, 0xEE))
    # unmodelled movement (spin 0x54-0x57, pull-down grass, Rock Climb, bridge over ice): never planned onto
    for r in (0x54, 0x55, 0x56, 0x57, 0xC9, 0xEF, 0xF2):
        assert all(B.directionally_blocked(B.MB_NORMAL, mb[r], d) for d in DIRS), hex(r)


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
    prof, t = _census(SEAGLASS, {0x2C})
    assert t[0x2C][2] == 0x2C and not B.is_water(0x2C)
    assert map_format(prof).layout is None and map_format(load_profile(EMERALD)).layout is None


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


# -- fix round 1 (D-536): primary metatiles per layout version, sideways stairs, water_under, badges unread -------------

def _hns_source(key):
    prof = load_profile(HNS)
    rom = _rom(HNS)
    info = next(m for m in list_maps(rom, prof) if f"{m.group}.{m.num}" == key)
    return prof, rom, info


def test_hns_layouts_read_640_primary_metatiles():
    """hns src/fieldmap.c GetNumMetatilesInPrimary: LAYOUT_VERSION_HNS layouts hold 640 primary metatiles."""
    prof, rom, info = _hns_source("0.0")                                  # New Bark Town
    src = map_source(rom, info, fmt=map_format(prof))
    w = src.md.width
    assert src.md.num_primary == 640
    door = src.grid[9 * w + 10] & 0x3FF
    assert door == 715 and src.md.behavior(door) == B.MB_ANIMATED_DOOR    # 0x7D (a bridge) when read with 512
    assert (10, 9) in {(x.x, x.y) for x in src.md.warps} and B.fires_warp(src.md.behavior(door))
    prof, rom, info = _hns_source("0.14")                                 # Route 32: tall grass, no encounter with 512
    src = map_source(rom, info, fmt=map_format(prof))
    mb = src.md.behavior(src.grid[26 * src.md.width + 16] & 0x3FF)
    assert mb == B.MB_TALL_GRASS and B.encounter_kind(prof.rom_tables["tile_attributes"], mb) == "land"


def test_layout_version_picks_the_primary_count_and_refuses_frlg():
    from pipeline.world.mapdata import MapFormat, num_primary
    from pipeline.world.rom_image import RomError

    lay = map_format(load_profile(HNS)).layout
    rom = type("R", (), {"u8": lambda self, a: a & 0xFF})()           # the version byte read is the address's low byte
    assert num_primary(rom, 0x100 - 24 + 2, MapFormat({}, lay)) == 640        # LAYOUT_VERSION_HNS
    assert num_primary(rom, 0x100 - 24 + 0, MapFormat({}, lay)) == 512        # LAYOUT_VERSION_EMERALD
    with pytest.raises(RomError, match="FRLG"):
        num_primary(rom, 0x100 - 24 + 1, MapFormat({}, lay))                # LAYOUT_VERSION_FRLG: u32 attributes
    assert num_primary(rom, 0x100 - 24 + 2, None) == 512 == num_primary(rom, 0, MapFormat({}, None))


def test_places_and_dev_decode_with_the_map_format(monkeypatch):
    import pipeline.world.mapdata as MD
    from pipeline.rom.extract.places import find_places

    prof, rom, info = _hns_source("0.0")
    seen = []
    real = MD.decode_map_header
    monkeypatch.setattr(MD, "decode_map_header", lambda r, h, fmt=None: seen.append(fmt) or real(r, h, fmt))
    find_places(rom, prof, [info], [])
    assert seen and all(f is map_format(prof) for f in seen)


def test_sideways_stairs_rules_and_diagonals():
    L, LT, LB = B.MB_SIDEWAYS_STAIRS_LEFT_SIDE, B.MB_SIDEWAYS_STAIRS_LEFT_SIDE_TOP, B.MB_SIDEWAYS_STAIRS_LEFT_SIDE_BOTTOM
    R, RT, RB = B.MB_SIDEWAYS_STAIRS_RIGHT_SIDE, B.MB_SIDEWAYS_STAIRS_RIGHT_SIDE_TOP, B.MB_SIDEWAYS_STAIRS_RIGHT_SIDE_BOTTOM
    N = B.MB_NORMAL
    # the seven impassable rules (hns event_object_movement.c:6900-6916)
    assert B.directionally_blocked(N, LT, "east") and B.directionally_blocked(N, RT, "west")
    assert B.directionally_blocked(N, RB, "east") and B.directionally_blocked(N, RB, "south")
    assert B.directionally_blocked(N, LB, "west") and B.directionally_blocked(N, LB, "south")
    assert B.directionally_blocked(LT, N, "north") and B.directionally_blocked(RT, N, "north")
    assert B.directionally_blocked(N, LT, "south") and not B.directionally_blocked(LT, RT, "south")
    assert B.directionally_blocked(N, LB, "north") and not B.directionally_blocked(RB, LB, "north")
    # diagonals: onto left stairs east goes NE, west SW (from the same stair); right stairs east SE, west NW
    assert B.stairs_diagonal(N, L, "east") == (1, -1) and B.stairs_diagonal(L, L, "west") == (-1, 1)
    assert B.stairs_diagonal(N, L, "west") is None                            # onto the top part going left: straight
    assert B.stairs_diagonal(N, R, "west") == (-1, -1) and B.stairs_diagonal(R, R, "east") == (1, 1)
    assert B.stairs_diagonal(N, R, "east") is None
    assert B.stairs_diagonal(LT, N, "west") == (-1, 1) and B.stairs_diagonal(LT, N, "east") is None    # off them
    assert B.stairs_diagonal(RT, N, "east") == (1, 1) and B.stairs_diagonal(RT, N, "west") is None
    assert B.stairs_diagonal(N, L, "north") is None and B.stairs_diagonal(L, 0x15, "west") is None     # not into water
    assert B.stairs_diagonal(N, LT, "east") is None                           # refused by a rule, not diagonal


def test_route_31_stairs_join_the_road_and_the_walk_lands_diagonally():
    """Route 31's left-side staircase (x 25-26, y 10-13): the graph joins both ends, the plan presses right and the
    walk expects the diagonal landings."""
    from pipeline.exec.executor import _path_positions
    from pipeline.exec.navigator import plan_path
    from pipeline.world.graph import _make_world, _Regions

    prof, rom, info = _hns_source("0.13")
    src = map_source(rom, info, fmt=map_format(prof))
    r = _Regions(src, {}, set())
    assert r.label.get((23, 12)) == r.label.get((28, 10)) is not None
    w = _make_world(src)
    path = plan_path(w, (23, 12), 3, (28, 11), [])
    assert path == ["right"] * 5 + ["down"]
    assert _path_positions(w, (23, 12), path) == [(23, 12), (24, 12), (25, 11), (26, 10), (27, 10), (28, 10), (28, 11)]


def test_hns_world_graph_reaches_every_gym_and_the_league_from_new_bark():
    """The committed world graph (all gates open but the Acro and Mach Bike ones): every H&S gym, the Elite Four, the
    Champion and the Hall of Fame from New Bark Town's main region (hns data/maps/map_groups.json for the names)."""
    import json
    from collections import defaultdict

    g = json.loads((ROOT / "roms" / HNS / "extracted" / "world_graph.json").read_text())
    adj = defaultdict(set)
    for e in g["edges"]:
        if e.get("gate") not in ("acro", "mach"):
            adj[e["from"]].add(e["to"])
    start = max((n for n in g["nodes"] if n["map"] == "0.0" and n["kind"] == "land"), key=lambda n: n["tiles_count"])
    seen, todo = {start["id"]}, [start["id"]]
    while todo:
        for b in adj[todo.pop()] - seen:
            seen.add(b)
            todo.append(b)
    maps = {n["map"] for n in g["nodes"] if n["id"] in seen}
    gyms = {"3.5", "4.4", "5.6", "6.8", "7.1", "8.5", "9.1", "10.2", "12.4", "13.4", "14.5", "15.4", "17.17", "18.5",
            "19.4", "24.68"}
    league = {"21.1", "21.2", "21.3", "21.4", "21.5", "21.6"}
    assert gyms | league <= maps and len(maps) >= 480


def test_water_under_reads_the_rom_table_by_the_rom_id():
    from types import SimpleNamespace as NS

    from pipeline.exec.field import water_under

    world = NS(in_bounds=lambda x, y: True, behavior=lambda x, y: B.MB_WATER_NORTH_ARROW_WARP,
               tile_attrs={"surfable": [0xF1], "encounter": []})
    assert water_under(world, 0, 0) is True


def test_the_catch_preview_says_unread_when_the_badge_flags_are_unread(monkeypatch):
    from dataclasses import dataclass
    from types import SimpleNamespace as NS

    from pipeline.battle import actor as A

    @dataclass
    class St:
        player: object

    seen = []

    class Seen(Exception):
        pass

    def preview(*a, **k):
        seen.append(k["ledger"])
        raise Seen                      # the ledger handed to the preview is all this test reads
    monkeypatch.setattr(A, "battle_preview", preview)
    act = NS(_party_facts=lambda bm: (bm, None), run_ledger=lambda: NS(badges=0), tables=None, calc=None, profile=None,
             _bench=lambda k: [], _balls=lambda st: [], _run_tries=0, catch_refusal=None)
    for readable in (False, True):
        monkeypatch.setattr(A, "badges_readable", lambda p, r=readable: r)
        with pytest.raises(Seen):
            A.BattleActor._preview_of(act, St(NS(personality=1, species_id=1)))
    assert [lg.badges for lg in seen] == [None, 0]      # the ledger's 0 only once the badge flags are read


@pytest.mark.parametrize("key, here, key_pressed, landing, kind", [
    ("28.2", (67, 31), "Right", (68, 32), "land"),       # Route 49: right stairs' foot, pressed east, lands south-east
    ("28.3", (50, 8), "Left", (49, 9), "land"),          # Route 50: left stairs' foot, pressed west, lands south-west
])
def test_step_judges_and_expects_the_stairs_landing(key, here, key_pressed, landing, kind):
    """step's pre-press checks run on the diagonal landing, not the tile pressed towards (an ordinary tile here), and the
    landing is the position it expects after the press."""
    from pipeline.world.graph import _make_world
    from tests.test_executor import Sim, make

    prof, rom, info = _hns_source(key)
    w = _make_world(map_source(rom, info, fmt=map_format(prof)))
    dx = 1 if key_pressed == "Right" else -1
    assert w.encounter_kind(here[0] + dx, here[1]) is None and w.encounter_kind(*landing) == kind
    sim = Sim(w, pos=here, facing=key_pressed.lower())
    sim.s.elevation = w.tile(*here)[2]
    sim.hook = lambda sim, k: (setattr(sim.s, "x", landing[0]), setattr(sim.s, "y", landing[1]), True)[2]
    ex = make(sim)
    ex._is_surfing, ex._surf_bit_confirmed = (lambda st: False), (lambda: True)   # a known walker: water still judged
    ex.encounter_check = lambda st, confirm, method="land": None if confirm else f"encounter_at_risk: {method} unused"
    r = ex.step(key_pressed.lower())
    assert r["reason"] == "encounter_at_risk" and r["hint"] == f"{kind} unused" and sim.presses == []
    r = ex.step(key_pressed.lower(), confirm=True)
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == landing and sim.presses == [key_pressed]
    assert r["steps"] == 1                               # a diagonal is one tile moved


def test_a_stairs_landing_on_water_is_refused_on_route_42():
    """Route 42's right stairs' foot (58, 7) pressed east lands on ocean (59, 8): a walker would stand on a
    water-encounter tile (hns src/wild_encounter.c:878 needs no surf flag). stairs_landing refuses it, as the world
    graph keeps land landings only, so plan_path never presses it and step is blocked with nothing pressed."""
    from pipeline.exec.navigator import plan_path, stairs_landing
    from pipeline.world.graph import _make_world
    from tests.test_executor import Sim, make

    prof, rom, info = _hns_source("0.24")
    w = _make_world(map_source(rom, info, fmt=map_format(prof)))
    el = w.tile(58, 7)[2]
    assert B.stairs_diagonal(w.behavior(58, 7), w.behavior(59, 7), "east") and w.encounter_kind(59, 8) == "water"
    assert stairs_landing(w, 58, 7, 1, 0, "east", el) is False
    path = plan_path(w, (58, 7), el, (59, 7), [])
    assert path is None or path[:1] != ["right"]
    sim = Sim(w, pos=(58, 7), facing="right")
    sim.s.elevation = el
    r = make(sim).step("right", confirm=True)
    assert r["status"] == "failed" and r["reason"] == "blocked" and sim.presses == []
