"""Trips over ice (travel.Slides: the legs a plan takes are the slides walk_to can make, never the regions' plain floor)
and the objects too far off to be loaded (TravelMixin._known_objects), on made-up maps with test_ice's own ice."""
from types import SimpleNamespace as NS

import pytest

from pipeline.exec.navigator import plan_path
from pipeline.exec.travel import Nav, Slides, _template_objs
from pipeline.state.reader import MAP_OFFSET, Obj
from pipeline.world import behaviors as B
from pipeline.world.graph import Graph, MapSource, build_graph_from_sources
from pipeline.world.mapdata import ObjectEvent, Warp
from pipeline.world.world import warps
from tests.test_ice import DOOR, HNS, LEADER, STILL, Rink, board, make, ok, walk
from tests.test_retiled_ways import Tower, needs_rom
from tests.test_travel import _door_sim, flat_world

FLAG, BOULDER, PERSON = 0x71, 0xB0, 0xAA


def obj(i, x, y, flag=0, script=PERSON, gfx=1):
    return ObjectEvent(i, gfx, x, y, 0, script, flag, STILL)


class Trip(Rink):
    """test_ice's Rink over several maps joined by their doors, with the graph the extractor builds from them. `maps`:
    {key: (rows, {door tile: (key, warp index)}, objects)}; a warp's index is its place in that dict."""

    def __init__(self, maps, key, pos, facing="down", flags=()):
        super().__init__(maps[key][0], pos, facing)
        self.src, self.maps = {}, [key]
        for k, (rows, doors, objs) in maps.items():
            w = board(*rows)
            w.map.warps = [Warp(x, y, 0, n, *map(int, to.split("."))) for (x, y), (to, n) in doors.items()]
            w.map.objects = list(objs)
            self.src[k] = (rows, MapSource(k, w.map, [w.grid[(y + MAP_OFFSET) * w.grid_width + x + MAP_OFFSET]
                                                      for y in range(w.height) for x in range(w.width)]))
        obstacles = {BOULDER: "strength"}
        self.s.flags = bytes(sum(1 << f % 8 for f in flags if f // 8 == i) for i in range(0x130))
        self.ex = ex = make(self)
        ex._travel_nav = Nav(build_graph_from_sources([s for _, s in self.src.values()], obstacles), obstacles)
        ex._source_for = lambda k: self.src[k][1]
        ex.world_cache = NS(get=lambda *a: self.world)
        self.load(key, pos)
        self.on_tile = lambda sim: sim.enter()

    def load(self, key, pos):
        self.rows, self.world = self.src[key][0], self.ex._map_world(key)
        self.s.map_group, self.s.map_num = map(int, key.split("."))
        self.s.x, self.s.y = pos
        self.s.objects = [Obj(t.local_id, t.x, t.y, 0, t.graphics_id, False) for t in self.world.map.objects
                          if not (t.flag_id and self.s.flag(t.flag_id))]

    def enter(self):
        w = next((w for w in warps(self.world) if (w.x, w.y) == (self.s.x, self.s.y)), None)
        if w is not None:
            key = f"{w.dest_group}.{w.dest_num}"
            d = self.src[key][1].md.warps[w.warp_id]
            self.maps.append(key)
            self.load(key, (d.x, d.y))
            self.busy = 0

    def node(self, x, y):
        label, node_id = self.ex._regions(self.maps[-1])
        return node_id(label[x, y])

    def plan(self, goal, *tile):
        nav, gates = self.ex._nav(), self.ex._gate_view(self.s)
        gates.slides.goal = (goal, tile) if tile else None
        return nav.plan(self.ex._locate(self.s, self.world), set(nav.by_map[goal]), gates)


# From (1,1) a slide goes right to (5,1); only one coming down from the door (3,0) stops on (3,2), over the target's door.
HALL = ("###D###",
        "#.iii.#",
        "###.#D#",
        "###D###")
DOORS = {(3, 0): ("1.1", 1), (5, 2): ("1.1", 0), (3, 3): ("1.2", 0)}
SIDE = (("D.D", "..."), {(0, 0): ("1.0", 1), (2, 0): ("1.0", 0)}, ())
END = (("D..", "..."), {(0, 0): ("1.0", 2)}, ())


def hall(objs=(), side=SIDE, pos=(1, 1), rows=HALL, **kw):
    return Trip({"1.0": (rows, DOORS, objs), "1.1": side, "1.2": END}, "1.0", pos, "right", **kw)


DEAD_END = (("D.#D", "..#."), {(0, 0): ("1.0", 1), (3, 0): ("1.0", 0)}, ())     # its other door is walled off


def test_a_goal_no_slide_stops_at_is_reached_out_through_another_map_and_back():
    sim = hall()
    assert sim.node(1, 1) == sim.node(3, 2)                         # one region: the graph alone says "walk there"
    p = sim.plan("1.2")
    assert [(e["map"], e["at"]) for e in p["edges"]] == [("1.0", [5, 2]), ("1.1", [2, 0]), ("1.0", [3, 3])]
    r = sim.ex.travel_to([1, 2])
    assert (r["status"], r["reason"]) == ("done", "reached") and sim.maps == ["1.0", "1.1", "1.0", "1.2"], r


def test_a_tile_of_his_own_map_is_reached_the_same_way():
    sim = hall()
    r = sim.ex.travel_to([1, 0, 3, 2])
    assert (r["status"], sim.s.x, sim.s.y) == ("done", 3, 2) and sim.maps == ["1.0", "1.1", "1.0"], r


def test_two_arrival_tiles_in_one_region_have_their_own_plans():
    for pos, legs in (((3, 0), 1), ((5, 2), 3)):
        assert len(hall(pos=pos).plan("1.2")["edges"]) == legs


def test_with_no_way_back_in_the_ice_is_named_and_nothing_pressed():
    sim = hall(side=DEAD_END)
    r = sim.ex.travel_to([1, 2])
    assert (r["status"], r["reason"]) == ("failed", "no_path") and sim.presses == [], r
    (c,) = r["closed"]
    assert (c["gate"], c["map"], c["at"]) == ("ice", "1.0", [3, 3]) and "on ice you slide on" in c["why"]


TALL = (*HALL[:3], "###.###", HALL[3])                          # the tile before the object on (3,3) is floor
TALL_DOORS = {(3, 0): ("1.1", 1), (5, 2): ("1.1", 0), (3, 4): ("1.2", 0)}


@pytest.mark.parametrize("o, flags, gate", [
    (obj(1, 3, 3, FLAG), (), f"flag_clear:{FLAG}"), (obj(1, 3, 3, FLAG), (FLAG,), None),
    (obj(1, 3, 3, script=BOULDER), (), "strength")], ids=["flag clear", "flag set", "boulder"])
def test_a_gate_in_an_ice_room_is_open_once_its_object_is_gone_and_named_until_then(o, flags, gate):
    sim = Trip({"1.0": (TALL, TALL_DOORS, [o]), "1.1": SIDE, "1.2": END}, "1.0", (1, 1), "right", flags)
    p = sim.plan("1.2")
    assert [c["gate"] for c in p.get("closed", ())] == ([gate] if gate else []), p
    if not gate:
        assert sim.ex.travel_to([1, 2])["reason"] == "reached" and sim.maps == ["1.0", "1.1", "1.0", "1.2"]


def test_a_tile_only_a_warp_leads_to_is_named_warp():
    """The door (2,0) fills the only way from (0,0) to (4,0): it takes him off before he is past it."""
    maps = {"1.0": (("..D.i",), {(2, 0): ("1.2", 0)}, ()), "1.2": (END[0], {(0, 0): ("1.0", 0)}, ())}
    sim = Trip(maps, "1.0", (0, 0), "right")
    gates = sim.ex._gate_view(sim.s)
    sl, e = gates.slides, {"from": sim.node(0, 0), "to": sim.node(0, 0), "kind": "tile", "gate": None, "map": "1.0", "at": [4, 0]}
    assert sl.leg(sl.here, e)[0] is False
    c = sl.why(sl.here, e, gates)
    assert (c["gate"], c["at"]) == ("warp", [2, 0]) and "over the warp at (2, 0)" in c["why"], c


@pytest.mark.xfail(strict=True, reason="a gate edge is walked to its own tile first (_do_edge, Slides._end): on ice no slide "
                                       "stops there once the object is gone. No such gate on the three ROMs")
def test_a_gate_whose_own_tile_is_ice_is_slid_through_once_its_object_is_gone():
    assert len(hall([obj(1, 3, 2, FLAG)], pos=(3, 0), flags=(FLAG,)).plan("1.2").get("edges", ())) > 0


@pytest.mark.parametrize("script, flag, gate", [(PERSON, FLAG, f"flag_clear:{FLAG}"), (BOULDER, 0, "strength")])
def test_an_object_that_stops_a_slide_but_splits_no_region_is_named_too(script, flag, gate):
    """The regions go round (3,1) by row 2, whose slides stop only at its two ends."""
    rows = ("########", "#.iiiD##", "##iiiii#", "########")
    maps = {"1.0": (rows, {(5, 1): ("1.2", 0)}, [obj(1, 3, 1, flag, script)]), "1.2": (END[0], {(0, 0): ("1.0", 0)}, ())}
    sim = Trip(maps, "1.0", (1, 1), "right")
    way = plan_path(sim.world, (1, 1), 3, (5, 1), sim.s.objects)
    p = sim.plan("1.2")
    assert sim.node(1, 1) == sim.node(5, 1) and way is None, way
    assert [c["gate"] for c in p["closed"]] == [gate] and "it stands on the way from (1, 1)" in p["closed"][0]["why"], p


def test_a_hidden_object_a_slide_needs_is_named_with_the_boulders_it_looks_like():
    stop = obj(6, 4, 1, FLAG, gfx=9)                                # on (4,1) it would stop him on (3,1)
    side = (("D.#D", "..#."), DEAD_END[1], [obj(2, 1, 1, script=BOULDER, gfx=9)])
    assert len(hall([stop], side).plan("1.2")["edges"]) == 1        # it is there
    p = hall([stop], side, flags=(FLAG,)).plan("1.2")
    (c,) = p["closed"]
    assert c["gate"] == "ice" and "no slide stops there without object local id 6 at (4,1)" in c["why"]
    assert f"story flag {FLAG} is set" in c["why"] and "Strength boulders of map 1.1" in c["why"]


def test_two_ice_maps_that_only_lead_into_each_other_end():
    rows = ("D.iii.D", "###.###", "###D###")
    maps = {"1.0": (rows, {(0, 0): ("1.1", 1), (6, 0): ("1.1", 0), (3, 2): ("1.2", 0)}, ()),
            "1.1": (rows, {(0, 0): ("1.0", 1), (6, 0): ("1.0", 0), (3, 2): ("1.3", 0)}, ()),
            "1.2": (END[0], {(0, 0): ("1.0", 2)}, ()), "1.3": (END[0], {(0, 0): ("1.1", 2)}, ())}
    sim = Trip(maps, "1.0", (1, 0), "right")
    r = sim.ex.travel_to([1, 2])
    assert (r["status"], r["reason"]) == ("failed", "no_path") and sim.presses == [], r
    assert [c["gate"] for c in r["closed"]] == ["ice"]


def slope_room():
    """An ice map whose door (2,0) lies up a muddy slope."""
    maps = {"1.0": (("##D##", "##.##", "#...i"), {(2, 0): ("1.2", 0)}, ()), "1.2": (END[0], {(0, 0): ("1.0", 0)}, ())}
    sim = Trip(maps, "1.0", (1, 2), "right")
    plain = sim.world.behavior
    sim.world.behavior = lambda x, y: B.MB_MUDDY_SLOPE if (x, y) == (2, 1) else plain(x, y)
    return sim


def test_a_leg_only_a_bike_climbs_is_named_bike():
    sim = slope_room()
    gates = sim.ex._gate_view(sim.s)
    (e,) = [e for e in sim.ex._nav().graph.edges if e["map"] == "1.0" and e["kind"] == "warp"]
    assert gates.slides.leg(gates.slides.here, e)[0] is False
    assert gates.slides.why(gates.slides.here, e, gates)["gate"] == "bike"


def test_a_gate_whose_far_side_no_walk_reaches_is_not_called_a_bike_way():
    """Heart & Soul 24.25 (28,15) and 28.0 (24,67): the flag is set, the far side lies at another elevation, no bike."""
    maps = {"1.0": (("i..4D",), {(4, 0): ("1.2", 0)}, [obj(1, 2, 0, FLAG)]), "1.2": (END[0], {(0, 0): ("1.0", 0)}, ())}
    sim = Trip(maps, "1.0", (1, 0), "right", flags=(FLAG,))
    gates = sim.ex._gate_view(sim.s)
    e = {"from": sim.node(1, 0), "to": sim.node(3, 0), "kind": "gate", "gate": f"flag_clear:{FLAG}", "map": "1.0", "at": [1, 0]}
    assert gates.slides.leg(gates.slides.here, e)[0] is False
    assert gates.slides.why(gates.slides.here, e, gates)["gate"] != "bike"


# -- heal_at_center ----------------------------------------------------------------------------------------------------

def center(key, town):
    return {"kind": "pokemon_center", "map": key, "town": town, "object": {"x": 1, "y": 0, "local_id": 1}}


@pytest.mark.parametrize("side, town, maps", [(SIDE, "Far", ["1.0", "1.1", "1.0", "1.2"]), (DEAD_END, None, ["1.0"])])
def test_heal_at_center_takes_the_way_the_slides_allow_or_presses_nothing(side, town, maps):
    sim = hall(side=side)
    sim.ex._nav().places = [center("1.2", "Far")]
    r = sim.ex.heal_at_center()
    assert (r.get("center") or {}).get("town") == town and sim.maps[:len(maps)] == maps, r
    if town is None:
        assert (r["status"], r["reason"], sim.presses) == ("failed", "no_path", [])


def test_heal_at_center_picks_the_center_a_slide_gets_to():
    """1.2 is one door away by the regions and no slide gets to it; 1.1 behind the door (5,2) is walked to."""
    sim = hall(side=DEAD_END)
    sim.ex._nav().places = [center("1.2", "Shut"), center("1.1", "Open")]
    r = sim.ex.heal_at_center()
    assert r["center"]["town"] == "Open" and sim.maps[:2] == ["1.0", "1.1"] and "1.2" not in sim.maps, r


# -- an object too far off to be loaded --------------------------------------------------------------------------------

TID, BASE = 7, 0x500


def far_walk(rows, goal, *, beaten=None, there=True, trainer=True, moved=(), notes=True, x=13, on_tile=None):
    """walk_to(goal) from (0,0) past an object on (x,0) seen only from near. `beaten` None: the flags are not read;
    `there` False: it stands elsewhere; `moved`: the ids the map's scripts move."""
    sim = Rink(rows, (0, 0), "right", [(1, x, 0, STILL)], window=True, on_tile=on_tile)
    t = sim.world.map.objects[0]
    t.script, t.trainer_type, t.trainer_range = TID, int(trainer), 3 * trainer
    sim.s.flags = b"" if beaten is None else bytes((BASE + TID) // 8) + bytes([beaten << (BASE + TID) % 8]) + bytes(8)
    if not there:
        sim.s.objects = [Obj(1, x, 1, 0, 0, False)]                 # walked up to him once, one tile off his place
    ex = make(sim)
    ex._trainer_id = lambda script: script if trainer else None
    ex._watchers = lambda s, world, objects=None: []                # his sight is test_trainer_sight's
    if notes:
        ex._travel_nav = Nav(Graph(notes={"objects moved by scripts": {"0.0": list(moved)}}))
    return sim, ex.walk_to(*goal)


WAY = {"floor": ("." * 16, "#" * 13 + "." + "##"), "ice": ("." + "i" * 14 + ".", "#" * 13 + "." + "##")}
UNSURE = {"beaten": {"beaten": True}, "flags unread": {}, "a script moves it": {"beaten": False, "trainer": False, "moved": (1,)},
          "no graph": {"beaten": False, "notes": False}}


@pytest.mark.parametrize("ground", WAY)
@pytest.mark.parametrize("kw", UNSURE.values(), ids=UNSURE)
def test_one_who_may_have_moved_does_not_shut_the_only_way(ground, kw):
    sim, r = far_walk(WAY[ground], (15, 0), there=False, **kw)
    assert ok(r, sim, 15, 0), r
    # the slide planned to end at him went on past his place, over tiles not checked before the press
    assert ("not checked before" in (r.get("hint") or "")) == (ground == "ice"), r


def test_a_slide_past_his_place_that_ends_off_the_goal_stays_overshot():
    sim, r = far_walk((WAY["ice"][0], "#" * 12 + "..##"), (12, 1), beaten=True, there=False)
    assert (r["status"], r["reason"], sim.s.x, sim.s.y) == ("interrupted", "overshot", 15, 0), r


@pytest.mark.parametrize("mode, text, reason", [("battle", None, "battle"), ("dialogue", "Hey, you!", "dialogue")])
def test_what_starts_on_the_goal_of_such_a_slide_still_stops_the_walk(mode, text, reason):
    def on_tile(sim):
        if (sim.s.x, sim.s.y) == (15, 0):
            sim.s.mode, sim.s.text = mode, text
    sim, r = far_walk(WAY["ice"], (15, 0), beaten=True, there=False, on_tile=on_tile)
    assert (r["status"], r["reason"], sim.s.x) == ("interrupted", reason, 15), r


@pytest.mark.parametrize("ground", WAY)
@pytest.mark.parametrize("kw", UNSURE.values(), ids=UNSURE)
def test_one_who_stands_there_after_all_ends_the_walk_named(ground, kw):
    sim, r = far_walk(WAY[ground], (15, 0), **kw)
    assert r["status"] == "failed" and sim.presses and sim.s.x <= 12, r
    assert "object local id 1 at (13,0)" in r["hint"], r


@pytest.mark.parametrize("ground", WAY)
@pytest.mark.parametrize("kw", [{"beaten": False}, {"beaten": True, "trainer": False}], ids=["unbeaten", "no trainer"])
def test_one_who_can_not_have_moved_refuses_before_a_press_and_says_it_is_the_roms_place(ground, kw):
    sim, r = far_walk(WAY[ground], (15, 0), **kw)
    assert (r["status"], r["reason"], sim.presses) == ("failed", "unreachable", []), r
    assert "object local id 1 at (13,0) is in the way (its place in the ROM" in r["hint"]


@pytest.mark.parametrize("beaten", [True, False, None])
def test_with_another_way_he_is_walked_round_whatever_is_known(beaten):
    rows = ("." * 16, "#" * 3 + "." + "#" * 11 + ".", "#" * 3 + "." * 13)
    sim, r = far_walk(rows, (15, 0), beaten=beaten)
    assert ok(r, sim, 15, 0) and (4, 0) not in sim.visited, r


def test_a_near_object_keeps_the_far_ones_place_out_of_the_hint():
    sim, r = far_walk(("....",), (3, 0), beaten=False, x=2)
    assert "object local id 1 at (2,0) is in the way" in r["hint"] and "too far off" not in r["hint"]


@pytest.mark.parametrize("beaten, reason", [(False, "no_door_front"), (True, "prompt_door")])
def test_a_prompt_door_behind_a_far_object_is_judged_by_the_same_rule(beaten, reason):
    sim = _door_sim("Go in?", True)
    sim.world = flat_world(30, 2)
    for x in range(30):                                             # row 1 is the only way to the front (1,1)
        if x != 1:
            sim.world.grid[MAP_OFFSET * sim.world.grid_width + x + MAP_OFFSET] = 1 << 10
    sim.world.map.objects = [ObjectEvent(1, 0, 10, 1, 0, TID, 0, STILL, 1, 3)]
    labels = {(x, 1): 0 for x in range(30)} | {(5, 5): 1}
    sim._regions = lambda key: (labels, lambda i: f"{key}:{i}")
    sim._travel_nav.graph.notes["objects moved by scripts"] = {}
    sim._trainer_id = lambda script: script
    sim.s.x, sim.s.y = 25, 1
    sim.s.flags, sim.s.trainer_flags_start = bytes([beaten << TID]), 0
    real = sim._state
    sim._state = lambda: _with_base(real())
    (e,) = sim._travel_nav.graph.edges
    s = sim._state()
    r = sim._prompt_door(e, s, sim.world, True, {"needed_legs": []}, {"leg": 1})
    assert r["reason"] == reason and bool(sim.interacts) == beaten, r


def _with_base(s):
    s.trainer_flags_start = 0
    return s


# -- the ROM's ice -----------------------------------------------------------------------------------------------------

def ice_path(pos, flags):
    sim = Tower("24.25", pos, flags)
    sim.s.objects = [o for o in _template_objs(sim.s, sim.world)]
    return sim, sim.ex._nav()


@needs_rom
@pytest.mark.parametrize("pos, goal", [((50, 10), "0.10"), ((49, 32), "0.26")], ids=["south", "north"])
def test_the_ice_path_is_shut_by_the_one_flag_163_hides_and_every_leg_past_him_is_walked(pos, goal):
    sim, nav = ice_path(pos, set())
    p = nav.plan(sim.ex._locate(sim.s, sim.world), set(nav.by_map[goal]), sim.ex._gate_view(sim.s))
    assert [(c["gate"], c["map"], c["at"]) for c in p["closed"]] == [("flag_clear:163", "24.25", [49, 25])], p
    sim, nav = ice_path(pos, {163})
    ex = sim.ex
    p = nav.plan(ex._locate(sim.s, sim.world), set(nav.by_map[goal]), ex._gate_view(sim.s))
    at, seen = ("24.25", pos), set()
    for e in p["edges"]:
        w = ex._map_world(at[0])
        assert e["map"] == at[0]
        assert plan_path(w, at[1], w.tile(*at[1])[2], tuple(e["at"]), _template_objs(sim.s, w)) is not None, (at, e)
        seen.add(at[0])
        key, _, tile = ex._arrival(w, e, tuple(e["at"]))
        at = (key, tile)
    assert at[0] == goal and {"24.25", "24.26", "24.27", "24.28"} <= seen


@needs_rom
def test_the_ice_gyms_legs_are_the_walks_plan_path_finds():
    sim = Tower("9.1", DOOR)
    w, objs = sim.world, _template_objs(sim.s, sim.world)
    sl = Slides(sim.ex, sim.s, w)
    at = ("9.1", DOOR, 3, False)
    agree = [((x, y), plan_path(w, DOOR, 3, (x, y), objs) is not None, sl.walk(at, (x, y), False) is not None)
             for x in range(w.width) for y in range(w.height) if not w.tile(x, y)[1] and (x, y) != DOOR]
    doors = {(d.x, d.y) for d in warps(w)}
    assert all(a == b for t, a, b in agree if t not in doors) and {a for _, a, _ in agree} == {True, False}
    assert sl.walk(at, LEADER, False)[:2] == ("9.1", LEADER) and HNS.name in str(sim.ex.profile.rom_id)
