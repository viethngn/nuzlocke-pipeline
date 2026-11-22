"""A text grid of the room around the player (audit r6 #11, item 296)."""
import json

from pipeline.state.reader import Obj
from pipeline.world import behaviors as B
from pipeline.world.grid import LEGEND, text_grid
from pipeline.world.mapdata import ObjectEvent, Warp
from tests.test_executor import Sim, make, make_world

WALL = {(3, y): (1, 0) for y in range(4)}


def _fixture():
    return make_world(behaviours={(0, 0): B.MB_TALL_GRASS, (1, 0): B.MB_TALL_GRASS, (1, 3): B.MB_JUMP_SOUTH,
                                  (0, 2): B.MB_ICE},
                      warps=[Warp(4, 4, 0, 0, 1, 5)], cells=WALL)


def test_a_5x5_room_with_a_wall_column_a_ledge_grass_a_trainer_and_its_sight():
    objects = [{"at": [4, 0], "kind": "trainer", "beaten": False}, {"at": [0, 4], "kind": "item"},
               {"at": [2, 4], "kind": "trainer", "beaten": True}, {"at": [1, 1], "kind": "npc"}]
    rows = text_grid(_fixture(), (2, 2), objects, {(4, 1), (4, 2), (4, 3)}, half_w=2, half_h=2)
    assert rows == ['"".#T',
                    '.o.#!',
                    '?.@#!',
                    '.v.#!',
                    'i.t.D']


def test_off_the_map_is_blank_and_unknown_beaten_is_unbeaten():
    rows = text_grid(_fixture(), (0, 0), [{"at": [1, 0], "kind": "trainer", "beaten": None}], set(),
                     half_w=2, half_h=1)
    assert rows == ['     ', '  @T.', '  ...']


def test_room_grid_on_a_full_15x11_window_stays_under_700_characters():
    grass = {(x, y): B.MB_TALL_GRASS for x in range(8) for y in range(6)}   # every cell escaped in JSON
    world = make_world(behaviours=grass)
    world.map.objects = [ObjectEvent(local_id=1, graphics_id=7, x=5, y=1, elevation=0, script=0x08000000, flag_id=0,
                                     movement_type=8, trainer_type=1, trainer_range=3)]
    sim = Sim(world, pos=(3, 2))
    sim.s.objects = [Obj(1, 5, 1, 0, 7, False)]
    ex = make(sim)
    ex._script_events = []
    r = ex.room_grid(sim.read(None, None))
    assert r["origin"] == [-4, -3] and len(r["rows"]) == 11 and all(len(row) == 15 for row in r["rows"])
    assert r["rows"][5][7] == "@" and r["rows"][4][9] == "T" and r["rows"][5][9] == "!"
    assert len(json.dumps(r)) <= 700
    worst = {"origin": [-1000, -1000], "rows": ['"' * 15] * 11, "legend": LEGEND}   # all grass: each cell escaped
    assert len(json.dumps(worst)) <= 700
