"""D-344: rocks, boulders and trees have their own grid marks; a refused target on or next to an item names where to
stand and which way to face."""
import json
from dataclasses import replace
from types import SimpleNamespace as NS

from pipeline.world.graph import _make_world, map_regions, map_source
from pipeline.world.grid import LEGEND, text_grid
from pipeline.world.mapdata import ObjectEvent
from tests.test_executor import _room
from tests.test_grid import _fixture
from tests.test_travel import Sim
from tests.test_world_graph import SEAGLASS, make_map, needs_rom, rom_graph  # noqa: F401  (rom_graph is a fixture)

BALL, ROCK, BOULDER = 0x99, 0x0832DD7D, 0x0832DFC9


def test_rocks_boulders_and_trees_get_their_own_marks():
    objects = [{"at": [0, 1], "kind": "rock", "live": True}, {"at": [1, 1], "kind": "boulder", "live": True},
               {"at": [2, 1], "kind": "tree", "live": False}, {"at": [0, 3], "kind": "npc", "live": True}]
    rows = text_grid(_fixture(), (2, 2), objects, set(), half_w=2, half_h=2)
    assert rows[1][:3] == "RSc" and rows[3][0] == "O"


def test_room_objects_names_an_obstacle_by_its_script_and_the_legend_names_only_marks_drawn():
    sim, ex = _room(bytes(400))
    ex._travel_nav = NS(obstacles={0x08000000: "strength"})     # every template here runs this script
    rows = ex.room_objects(sim.read(None, None))
    assert next(r for r in rows if r["id"] == 4)["kind"] == "boulder"
    assert next(r for r in rows if r["id"] == 1)["kind"] == "trainer"          # a trainer stays a trainer
    sim.s.x, sim.s.y = 5, 2
    r = ex.room_grid(sim.read(None, None))
    assert r["legend"] == LEGEND + ", S boulder (Strength)" and "R rock" not in r["legend"]
    ex._travel_nav = NS(obstacles={})
    assert ex.room_grid(sim.read(None, None))["legend"] == LEGEND


def test_a_boulder_with_a_trainer_type_and_no_sight_is_a_boulder_and_a_trainer_stays_one():
    """H&S 24.26: its boulders carry trainer types 759-762."""
    sim, ex = _room(bytes(400))
    t = sim.world.map.objects
    t[3] = replace(t[3], trainer_type=759)
    kinds = lambda: {r["id"]: r["kind"] for r in ex.room_objects(sim.read(None, None))}  # noqa: E731
    ex._travel_nav = NS(obstacles={0x08000000: "strength"})
    assert kinds()[4] == "boulder" and kinds()[1] == "trainer"
    ex._travel_nav = NS(obstacles={})
    assert kinds()[4] == "trainer"


class _Ball(Sim):
    """Sim on a small made map 0.1 with an item ball and a boulder (map_regions gates the ball as travel does)."""

    def __init__(self, rows, objects, pos):
        super().__init__(pos=pos, key="0.1")
        self.s.elevation = 3
        self.src = make_map("0.1", rows, objects=objects)
        self._script_events = [{"type": "item_ball", "map": "0.1", "x": o.x, "y": o.y, "item_name": "Elixir",
                                "source": "object", "object_id": o.local_id} for o in objects if o.script == BALL]
        self._travel_nav.obstacles = {BOULDER: "strength"}

    def _regions(self, key):
        return map_regions(self.src, self._travel_nav.obstacles, {BALL})

    def _map_world(self, key):
        return _make_world(self.src)


def _o(lid, x, y, script):
    return ObjectEvent(local_id=lid, graphics_id=0, x=x, y=y, elevation=3, script=script, flag_id=lid + 10,
                       movement_type=8)


def test_a_ball_on_land_by_water_names_the_land_tile_and_the_facing_not_the_water():
    sim = _Ball(["#####", "~~...", "#####"], [_o(1, 2, 1, BALL)], (4, 1))
    r = sim.travel_to([0, 1, 2, 1])
    assert (r["status"], r["reason"]) == ("failed", "bad_target") and sim.walks == []
    assert "the Elixir item ball is on (2, 1): stand on (3, 1) and interact('left')" in r["hint"]
    assert r["nearest"] == [3, 1] and r["face"] == "left"


def test_a_wall_next_to_a_ball_names_the_ball_and_where_to_pick_it_up():
    sim = _Ball(["#####", "##.##", "##.##", "....."], [_o(1, 2, 1, BALL)], (0, 3))
    r = sim.travel_to([0, 1, 3, 1])
    assert "next to it, the Elixir item ball is on (2, 1): stand on (2, 2) and interact('up')" in r["hint"]
    assert r["nearest"] == [2, 2] and r["face"] == "up"


def test_a_boulder_target_names_its_kind():
    sim = _Ball(["#####", "....#", "#####"], [_o(2, 2, 1, BOULDER)], (0, 1))
    r = sim.travel_to([0, 1, 2, 1])
    assert "a boulder (Strength, object local id 2) is on (2, 1)" in r["hint"]
    assert r["face"] in ("left", "right")


@needs_rom
def test_route_119_elixir_ball_is_picked_up_from_the_land_tile_facing_left(rom_graph):
    rom, _p, maps, g = rom_graph
    from pipeline.paths import rom_dir
    events = json.loads((rom_dir(SEAGLASS) / "extracted" / "script_events.json").read_text())
    events = events if isinstance(events, list) else events["events"]
    info = next(m for m in maps if f"{m.group}.{m.num}" == "0.34")
    src = map_source(rom, info)
    obstacles = {int(s["script"], 16): s["gate"] for s in g.notes["obstacle scripts"]}
    balls = {int(e["script"], 16) for e in events if e.get("type") == "item_ball" and e.get("script")}
    sim = Sim(pos=(25, 45), key="0.34")
    sim._script_events = events
    sim._travel_nav = NS(obstacles=obstacles)
    sim._regions = lambda key: map_regions(src, obstacles, balls, g.notes["objects moved by scripts"],
                                           g.notes["step trigger gates"])
    sim._map_world = lambda key: _make_world(src)
    words, (stand, face) = sim._pickup_hint("0.34", (24, 42))
    assert words.startswith("the Elixir item ball is on (24, 42)") and (stand, face) == ((25, 42), "left"), words
    assert "(23, 42)" not in words                      # the water tile interacting from did nothing


@needs_rom
def test_victory_road_b1f_rocks_and_boulders_are_told_apart(rom_graph):
    rom, _p, maps, g = rom_graph
    obstacles = {int(s["script"], 16): s["gate"] for s in g.notes["obstacle scripts"]}
    assert obstacles[ROCK] == "rock_smash" and obstacles[BOULDER] == "strength"
    info = next(m for m in maps if f"{m.group}.{m.num}" == "24.44")
    at = {(o.x, o.y): o.script for o in map_source(rom, info).md.objects}
    assert {at[(20, 25)], at[(21, 26)]} == {ROCK} and {at[(21, 25)], at[(20, 26)]} == {BOULDER}
    objects = [{"at": list(t), "kind": {"rock_smash": "rock", "strength": "boulder"}[obstacles[sc]], "live": True}
               for t, sc in at.items() if t in ((20, 25), (21, 26), (21, 25), (20, 26))]
    rows = text_grid(_make_world(map_source(rom, info)), (20, 24), objects, set(), half_w=2, half_h=2)
    assert rows[3][2:4] == "RS" and rows[4][2:4] == "SR"


def test_walk_to_an_item_ball_says_where_to_pick_it_up():
    from pipeline.state.reader import Obj
    from tests.test_executor import Sim as ExSim, make, make_world
    world = make_world(cells={(x, y): (0, 3) for x in range(6) for y in range(3)})
    world.map.objects = [_o(1, 3, 0, BALL)]
    sim = ExSim(world)
    sim.s.objects = [Obj(1, 3, 0, 0, 7, False)]
    ex = make(sim)
    ex._script_events = [{"type": "item_ball", "map": "0.0", "x": 3, "y": 0, "item_name": "Elixir"}]
    ex._regions = lambda key: ({(x, y): 0 for x in range(6) for y in range(3) if (x, y) != (3, 0)}, None)
    ex._map_world = lambda key: world
    ex._travel_nav = NS(obstacles={})
    r = ex.walk_to(3, 0)
    assert r["reason"] == "occupied" and sim.presses == []
    assert "the Elixir item ball is on (3, 0): stand on (2, 0) and interact('right')" in r["hint"], r["hint"]


def test_a_taken_ball_is_said_taken_and_a_wall_next_to_it_names_nothing():
    sim = _Ball(["#####", "##.##", "##.##", "....."], [_o(1, 2, 1, BALL)], (0, 3))
    sim._script_events[0]["flag"] = 11
    taken = lambda f: f == 11      # noqa: E731
    assert sim._pickup_hint("0.1", (2, 1), None, taken) == ("the Elixir item ball once here is already taken", None)
    assert sim._pickup_hint("0.1", (3, 1), None, taken) is None
    assert sim._pickup_hint("0.1", (3, 1), None, lambda f: False)[1] == ((2, 2), "up")


def test_a_plain_stand_tile_comes_before_one_with_a_one_way_edge():
    from pipeline.world import behaviors as B
    sim = _Ball(["##.##", "##.##", "##.##"], [_o(1, 2, 1, BALL)], (0, 0))
    sim.src.grid[2] = B.MB_IMPASSABLE_NORTH | (3 << 12)          # (2,0): by tile order it would come first
    assert sim._pickup_hint("0.1", (2, 1))[1] == ((2, 2), "up")
    sim.src.grid[5 * 2 + 2] = B.MB_IMPASSABLE_NORTH | (3 << 12)   # both one-way: still named
    assert sim._pickup_hint("0.1", (2, 1))[1] == ((2, 0), "down")


def test_an_item_with_no_name_is_said_unknown_never_none():
    sim = _Ball(["#####", "##.##", "##.##", "....."], [_o(1, 2, 1, BALL)], (0, 3))
    ev = sim._script_events[0]
    for kind, want in (("item_ball", "the item (which one is not known) item ball"),
                       ("hidden_item", "the hidden item (which one is not known)")):
        ev.update(type=kind, item_name=None)
        words = sim._pickup_hint("0.1", (2, 1))[0]
        assert words.startswith(want) and "None" not in words, words
        del ev["item_name"]
        assert sim._pickup_hint("0.1", (2, 1))[0] == words
