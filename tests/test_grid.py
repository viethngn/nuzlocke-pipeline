"""A text grid of the room around the player (audit r6 #11, item 296)."""
import json

from pipeline.state.reader import Obj
from pipeline.world import behaviors as B
from pipeline.world.grid import LEGEND, SIGHT_LIST_MAX, sight_unmarked, text_grid
from pipeline.world.mapdata import ObjectEvent, Warp
from tests.test_executor import Sim, make, make_world

WALL = {(3, y): (1, 0) for y in range(4)}


def _fixture():
    return make_world(behaviours={(0, 0): B.MB_TALL_GRASS, (1, 0): B.MB_TALL_GRASS, (1, 3): B.MB_JUMP_SOUTH,
                                  (0, 2): B.MB_ICE},
                      warps=[Warp(4, 4, 0, 0, 1, 5)], cells=WALL)


def test_a_5x5_room_with_a_wall_column_a_ledge_grass_a_trainer_and_its_sight():
    objects = [{"at": [4, 0], "kind": "trainer", "beaten": False, "live": True},
               {"at": [0, 4], "kind": "item", "live": True},
               {"at": [2, 4], "kind": "trainer", "beaten": True, "live": True},
               {"at": [1, 1], "kind": "npc", "live": True}]
    rows = text_grid(_fixture(), (2, 2), objects, {(4, 1), (4, 2), (4, 3)}, half_w=2, half_h=2)
    assert rows == ['"".#T',
                    '.O.#!',
                    '?.@#!',
                    '.v.#!',
                    'I.B.D']


def test_sight_is_drawn_only_over_plain_floor():
    sight = {(0, 0), (1, 3), (0, 2), (2, 1), (4, 4), (3, 0)}            # grass, ledge, ice, floor, warp, wall
    rows = text_grid(_fixture(), (2, 2), [], sight, half_w=2, half_h=2)
    assert rows == ['"".#.', '..!#.', '?.@#.', '.v.#.', '....D']


def test_not_live_objects_are_lower_case_unknown_has_its_own_mark_and_taken_ones_are_gone_unless_they_stand():
    objects = [{"at": [0, 1], "kind": "trainer", "beaten": None, "live": False},   # unknown beaten counts unbeaten
               {"at": [1, 1], "kind": "trainer", "beaten": True, "live": False},
               {"at": [2, 1], "kind": "item", "live": False},
               {"at": [0, 3], "kind": "gift", "live": False},
               {"at": [2, 3], "kind": "unknown", "live": True},
               {"at": [4, 1], "kind": "item", "live": False, "taken": True},
               {"at": [4, 3], "kind": "gift", "live": True, "taken": True}]
    rows = text_grid(_fixture(), (2, 2), objects, set(), half_w=2, half_h=2)
    assert rows[1] == 'tbi#.' and rows[3] == 'ovU#O'          # the gift-giver still stands: walk_to bumps him


def test_a_current_is_one_way_so_it_is_drawn_as_an_undrawn_effect():
    world = make_world(behaviours={(1, 0): B.MB_EASTWARD_CURRENT, (2, 0): B.MB_DEEP_WATER})
    assert text_grid(world, (0, 0), [], set(), half_w=2, half_h=0) == ['  @?~']


def test_a_map_smaller_than_the_window_has_a_blank_border():
    rows = text_grid(_fixture(), (2, 2), [], set())                      # 15 x 11 around an 8 x 6 map
    assert rows[:3] == [' ' * 15] * 3 and rows[9:] == [' ' * 15] * 2
    assert all(r[:5] == ' ' * 5 and r[13:] == '  ' for r in rows)
    assert rows[5] == '     ?.@#....  '


def test_the_legend_says_what_the_grid_does_not_draw():
    for words in ("Heights not drawn", "cave etc. unmarked", "way not shown", "current", "ROM spot, may be gone",
                  "sight_unmarked"):
        assert words in LEGEND


def _room_grid(rng, grass=True):
    world = make_world(behaviours={(x, y): B.MB_TALL_GRASS for x in range(8) for y in range(6)} if grass else None)
    world.map.objects = [ObjectEvent(local_id=1, graphics_id=7, x=5, y=1, elevation=0, script=0x08000000, flag_id=0,
                                     movement_type=8, trainer_type=1, trainer_range=rng)]
    sim = Sim(world, pos=(3, 2))
    sim.s.objects = [Obj(1, 5, 1, 0, 7, False)]
    ex = make(sim)
    ex._script_events = []
    return ex.room_grid(sim.read(None, None))


def test_room_grid_on_a_full_15x11_window_stays_under_880_characters():
    r = _room_grid(3)
    assert r["origin"] == [-4, -3] and len(r["rows"]) == 11 and all(len(row) == 15 for row in r["rows"])
    assert r["rows"][5][7] == "@" and r["rows"][4][9] == "T" and r["rows"][5][9] == '"'   # sight never hides grass
    assert len(json.dumps(r)) <= 880
    for x0, y0 in ([-7, -5], [999, 999]):                                 # all grass: each cell escaped in JSON
        seen = [[x0 + 14, y0 + k] for k in range(SIGHT_LIST_MAX)]
        worst = {"origin": [x0, y0], "rows": ['"' * 15] * 11, "legend": LEGEND, "sight_unmarked": seen,
                 "sight_unmarked_more": 162}                              # at most 165 cells, 3 listed
        assert len(json.dumps(worst)) <= 880


def test_room_grid_lists_sight_over_grass_and_counts_what_it_cut():
    r = _room_grid(3)
    assert r["sight_unmarked"] == [[5, 2], [5, 3], [5, 4]] and "sight_unmarked_more" not in r
    r = _room_grid(5)                                                     # (5, 2) .. (5, 6): 5 tiles, 3 listed
    assert r["sight_unmarked"] == [[5, 2], [5, 3], [5, 4]] and r["sight_unmarked_more"] == 2
    r = _room_grid(3, grass=False)                                        # sight over floor is drawn as `!`
    assert "sight_unmarked" not in r and "sight_unmarked_more" not in r and r["rows"][5][9] == "!"


def test_sight_over_grass_or_a_ledge_is_listed_and_floor_sight_is_not():
    sight = {(0, 0), (1, 3), (2, 1), (2, 2)}                             # grass, ledge, floor, the player
    rows = text_grid(_fixture(), (2, 2), [], sight, half_w=2, half_h=2)
    assert sight_unmarked(rows, (0, 0), sight) == [[2, 2], [1, 3], [0, 0]]
    assert sight_unmarked(rows, (0, 0), {(2, 1)}) == []
    assert sight_unmarked(rows, (0, 0), {(9, 9)}) == []                  # outside the window


def test_a_live_object_wins_a_shared_tile_then_a_trainer():
    stale = {"at": [1, 1], "kind": "item", "live": False}
    live_trainer = {"at": [1, 1], "kind": "trainer", "beaten": False, "live": True}
    npc, trainer = {"at": [2, 1], "kind": "npc", "live": True}, {"at": [2, 1], "kind": "trainer", "live": True}
    for objects in ([live_trainer, stale, trainer, npc], [stale, live_trainer, npc, trainer]):
        assert text_grid(_fixture(), (2, 2), objects, set(), half_w=2, half_h=2)[1] == '.TT#.'


def test_ash_and_sand_with_the_encounter_bit_are_drawn_as_grass():
    world = make_world(behaviours={(1, 0): 0x24, (2, 0): 0x25, (3, 0): B.MB_CAVE})
    world.tile_attrs = {"encounter": [0x24, 0x25, B.MB_CAVE], "surfable": []}
    assert text_grid(world, (0, 0), [], set(), half_w=3, half_h=0) == ['   @"".']    # a cave floor stays unmarked


def test_gate_arms_are_drawn_on_the_floor_tiles_whose_edges_they_lie_on():
    """A made-up T1 gate at (2,2), orientation 0: N on the left edge of (2,1), E on the top edge of (2,2), S on its left
    edge (`+`: both edges); an arm on a wall tile's edge leaves the wall drawn."""
    from tests.test_gates import T1, room
    arms = room((2, 2, T1, 0)).arm_tiles((0,))
    rows = text_grid(make_world(), (0, 0), [], set(), half_w=3, half_h=3, arms=arms)       # origin (-3, -3)
    assert rows[4][5] == "|" and rows[5][5] == "+" and rows[5][4] == "." and rows[6][5] == "."
    rows = text_grid(make_world(cells={(2, 1): (1, 0)}), (0, 0), [{"at": [2, 2], "kind": "npc", "live": True}], set(),
                     half_w=3, half_h=3, arms=arms)
    assert rows[4][5] == "#" and rows[5][5] == "O"                  # a wall and an object stay drawn


def test_room_grid_in_a_gate_room_draws_the_live_arms_and_names_them():
    from tests.test_executor import _gate_sim
    from pipeline.world.grid import GATE_LEGEND
    sim, ex = _gate_sim(orient_var=1)                    # L1 at 90: arms E and S, both edges of (4,3)
    sim.s.x, sim.s.y = 3, 2
    ex._script_events = []
    r = ex.room_grid(sim.read(None, None))
    assert r["rows"][6][8] == "+" and r["legend"] == LEGEND + GATE_LEGEND and len(json.dumps(r)) <= 880
    sim, ex = _gate_sim(orient_var=None)
    ex._script_events = []
    r = ex.room_grid(sim.read(None, None))
    assert r["legend"] == LEGEND and "can not be read" in r["gates_unread"]
