"""Trips over ice (travel.Slides: the legs a plan takes are the slides walk_to can make, never the regions' plain floor)
and the objects too far off to be loaded (TravelMixin._known_objects), on made-up maps with test_ice's own ice."""
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from pipeline.exec.navigator import plan_path
from pipeline.exec.travel import Nav, Slides, _template_objs
from pipeline.state.reader import MAP_OFFSET, Obj
from pipeline.world import behaviors as B
from pipeline.world.graph import Graph, MapSource, build_graph_from_sources
from pipeline.world.mapdata import ObjectEvent, Warp
from pipeline.world.world import warps
from tests.test_executor import mon
from tests.test_ice import D, DOOR, HNS, LEADER, STILL, Rink, board, make, ok, walk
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


# -- whirlpools and waterfalls, and refusals that name what may open the way, on the ROM ------------------------------------------------

SURF_HM, WATERFALL_HM, WHIRLPOOL_HM, CAN, CANNOT = 684, 688, 689, 7, 25     # Squirtle learns all three, Pikachu Surf alone


class Pools(Tower):
    """Tower with every object on the map, surfing as the game has it (on by Surf's prompt, off only onto elevation 3 it
    does not match), a waterfall (its prompt facing north, or it carries him down), and the whirlpool script (0x08350A88):
    with badge 7 an A press at a pool carries him 3 tiles the way he faces; `locked`: the field reads locked meanwhile."""

    def __init__(self, key, pos, items=(SURF_HM, WHIRLPOOL_HM), species=CAN, badges=(4, 7), locked=False, surf=None, flags=()):
        self.carry, self.rides, self.locked, self.clock, self.climbs = [], 0, locked, 0, 0
        super().__init__(key, pos, flags)
        self.surf = self.water(*pos) if surf is None else surf
        self.s.badges, self.s.party = list(badges), [replace(mon(20), species=species)]
        self.ex._is_surfing = lambda s: self.surf
        self.items = items

    def water(self, x, y):
        return B.is_water(self.world.behavior(x, y))

    def falls(self, x, y):
        return self.world.on_map(x, y) and self.world.behavior(x, y) == B.MB_WATERFALL

    def load(self, key, pos, retile=True):
        super().load(key, pos, retile)
        self.s.objects = _template_objs(self.s, self.world)

    def step(self, key, tiles=1):
        dx, dy = D[key.lower()]
        to = (self.s.x + dx, self.s.y + dy)
        if any((o.x, o.y) == to for o in self.s.objects):
            return
        if self.world.on_map(*to):
            el = self.world.tile(*to)[2]
            clash = el not in (0, 15) and self.s.elevation not in (0, el)
            if clash and not (self.surf and el == 3) or not self.surf and self.water(*to):
                return
        was, on = self.maps[-1], self.s.elevation
        super().step(key, tiles)
        if (self.s.x, self.s.y) != to or self.maps[-1] != was:
            self.surf = self.surf and self.maps[-1] == was
            return
        self.surf = self.surf and not clash
        while self.surf and self.falls(self.s.x, self.s.y):
            self.s.y += 1
        el = self.world.tile(self.s.x, self.s.y)[2]
        self.s.elevation = on if el == 15 else el

    def press(self, seq):
        k = seq[0]
        if k.keys[0] != "A":
            return super().press(seq)
        dx, dy = D[self.s.facing]
        ahead = (self.s.x + dx, self.s.y + dy)
        if self.s.prompt_open:
            self.s.mode, self.s.text, self.s.prompt_open = "overworld", "", False
            while self.falls(*ahead):
                ahead = (ahead[0], ahead[1] - 1)
            self.climbs += self.surf
            (self.s.x, self.s.y), self.s.elevation, self.surf = ahead, self.world.tile(*ahead)[2], True
        elif not self.carry and 7 in self.s.badges and any(
                self.ex._nav().obstacles.get(t.script) == "whirlpool" and (t.x, t.y) == ahead for t in self.world.map.objects):
            self.carry, self.rides = [(dx, dy)] * 3, self.rides + 1
            self.s.mode = "dialogue" if self.locked else "overworld"
        elif self.surf and self.s.facing == "up" and self.falls(*ahead) and 8 in self.s.badges:
            self.s.mode, self.s.text, self.s.prompt_open = "dialogue", "It's a large waterfall. Would you like to use WATERFALL?", True
        elif self.water(*ahead) and not self.surf and self.s.elevation == 3:
            self.s.mode, self.s.text, self.s.prompt_open = "dialogue", "Would you like to use SURF on it?", True
        self.advance(k.hold + k.release)

    def advance(self, n):
        for _ in range(n if self.carry else 0):
            self.clock += 1
            if self.clock % 8 == 0 and self.carry:
                dx, dy = self.carry.pop()
                self.s.x, self.s.y = self.s.x + dx, self.s.y + dy
                self.s.mode = "dialogue" if self.locked and self.carry else "overworld"
        super().advance(n)

    def go(self, *goal):
        return self.ex.travel_to(list(goal), fight_trainers=True, confirm=True)


@pytest.fixture
def pools(monkeypatch):
    import pipeline.state.bag as bag

    def make_(*a, **kw):
        sim = Pools(*a, **kw)
        monkeypatch.setattr(bag, "read_bag", lambda c, p, i: {"TM/HM": [{"id": n} for n in sim.items]})
        monkeypatch.setattr(bag, "pocket_flags", lambda p: {})
        return sim
    return make_


@needs_rom
@pytest.mark.parametrize("locked", [False, True])
def test_the_dragons_den_whirlpool_is_crossed_there_and_back(pools, locked):
    sim = pools("24.31", (15, 36), locked=locked)
    for n, goal in enumerate(((16, 42), (15, 36)), 1):
        r = sim.go(24, 31, *goal)
        assert (r["status"], sim.s.x, sim.s.y, sim.rides) == ("done", *goal, n), r
        assert [x.get("gate") for x in r["legs"]] == ["whirlpool", None]


@needs_rom
@pytest.mark.parametrize("sea, water", [((29, 65), (26, 65)), ((58, 74), (58, 77)), ((6, 40), (9, 40)), ((41, 45), (44, 45))])
def test_each_whirl_islands_cave_is_reached_and_left_over_its_own_pool(pools, sea, water):
    sim = pools("0.23", sea)
    nav = sim.ex._nav()
    (island,) = {e["to"] for e in nav.graph.edges if e["gate"] == "whirlpool" and e["at"] == list(sea)}
    ashore = [e["to"] for e in nav.out[island] if e["gate"] is None]
    door = next(e for n in ashore for e in nav.out[n] if e["kind"] == "warp")
    r = sim.go(0, 23, *water)
    assert (r["status"], sim.s.x, sim.s.y, sim.rides) == ("done", *water, 1), r
    r = sim.go(0, 23, *door["at"])                              # onto the cave's door
    assert r["status"] == "done" and sim.maps == ["0.23", door["to"].split(":")[0]] and sim.rides == 1, r
    r = sim.go(0, 23, *sea)
    assert (r["status"], sim.s.x, sim.s.y, sim.rides) == ("done", *sea, 2), r


@needs_rom
@pytest.mark.parametrize("kw, why", [
    ({"badges": (4,)}, "Whirlpool needs badge 7")])
def test_a_whirlpool_short_of_one_thing_is_closed_naming_it_with_nothing_pressed(pools, kw, why):
    sim = pools("24.31", (15, 36), **kw)
    r = sim.go(24, 31, 16, 42)
    assert (r["status"], r["reason"], sim.presses, sim.rides) == ("failed", "no_path", [], 0), r
    (c,) = r["closed"]
    assert c["gate"] == "whirlpool" and why in c["why"]


@needs_rom
def test_every_whirlpool_lands_three_tiles_on_as_its_script_moves_him():
    edges = [e for e in Tower("24.31", (15, 36)).ex._nav().graph.edges if e["gate"] == "whirlpool"]
    assert len(edges) == 10 and {(e["from"], e["to"]) for e in edges} == {(e["to"], e["from"]) for e in edges}
    assert all(abs(e["land"][0] - e["at"][0]) + abs(e["land"][1] - e["at"][1]) == 3 for e in edges)


def refusal(key, pos, goal, var=None):
    sim = Tower(key, pos)
    sim.s.objects = _template_objs(sim.s, sim.world)
    if var is not None:                                         # 0x4057: which of the gym's bridges are out
        sim.s.vars = bytes(2 * 0x57) + bytes([var, 0]) + bytes(0x100)
    r = sim.ex.walk_to(*goal, fight_trainers=True)
    assert r["status"] == "failed" and sim.presses == [], r
    return sim, r["hint"]


@needs_rom
@pytest.mark.parametrize("pos, var, goal, tile", [((20, 57), 0, (18, 41), (20, 55)), ((20, 46), 1, (25, 38), (19, 41)),
                                                  ((28, 34), 2, (20, 18), (25, 28)), ((13, 25), 3, (20, 10), (19, 16))])
def test_the_dragon_gyms_refusal_names_the_tile_that_puts_the_next_bridge_and_a_walk_gets_there(pos, var, goal, tile):
    sim, hint = refusal("10.2", pos, goal, var)
    assert f"a step trigger at {tile}".replace(" ", "") in hint.replace(" ", "") and f"walk_to{tile} gets there" in hint, hint
    r = sim.ex.walk_to(*tile, fight_trainers=True, onto_trigger=True)
    assert (sim.s.x, sim.s.y) == tile, r


@needs_rom
@pytest.mark.parametrize("pos, var", [((20, 57), 1), ((20, 57), None), ((20, 46), 0)])
def test_a_bridge_trigger_that_is_spent_unread_or_out_of_reach_is_not_named(pos, var):
    assert "step trigger" not in refusal("10.2", pos, (25, 38), var)[1]


@needs_rom
def test_walls_not_ice_are_named_for_a_closed_in_tile_and_ice_where_only_slides_fail():
    hint = refusal("24.28", (12, 20), (24, 13))[1]
    assert "walls close the floor around (24, 13)" in hint and "on ice you slide" not in hint
    sim = Rink(["#####", "#.ii#", "#####"], (1, 1), "right")
    hint = make(sim).walk_to(2, 1)["hint"]
    assert "on ice you slide on" in hint and "walls close" not in hint


@needs_rom
def test_what_stands_on_a_walled_in_tile_is_not_said_to_be_reached_from_there():
    assert "stand on" not in refusal("24.28", (12, 20), (24, 12))[1]


ALL_HMS = {"items": (SURF_HM, WATERFALL_HM, WHIRLPOOL_HM), "badges": range(1, 9)}
WALLED_UP = pytest.mark.xfail(strict=True, reason="the foam below 24.34's falls is at elevation 3, graphed as land: no way back up")


@needs_rom
@pytest.mark.parametrize("key, top, foot", [
    ("0.29", (50, 30), (50, 34)), ("0.29", (76, 30), (76, 35)), ("24.19", (33, 17), (33, 28)), ("24.38", (24, 17), (24, 28)),
    ("24.38", (39, 33), (39, 48)), ("24.51", (58, 11), (58, 17)), ("24.51", (29, 11), (29, 18)), ("24.73", (11, 14), (11, 17)),
    ("24.73", (19, 37), (19, 40)), ("30.45", (34, 63), (34, 67)),
    pytest.param("24.34", (20, 1), (20, 3), marks=WALLED_UP), pytest.param("24.34", (63, 1), (63, 3), marks=WALLED_UP)])
def test_each_waterfall_is_ridden_down_and_climbed_still_surfing(pools, key, top, foot):
    sim = pools(key, top, surf=True, **ALL_HMS)
    if sim.s.elevation == 15:
        sim.s.elevation = 1                                     # a surfer under a bridge
    for goal, climbs in ((foot, 0), (top, 1)):
        r = sim.go(*map(int, key.split(".")), *goal)
        assert (r["status"], sim.s.x, sim.s.y, sim.surf, sim.climbs) == ("done", *goal, True, climbs), r


@needs_rom
@pytest.mark.parametrize("kw, why", [
    ({"badges": range(1, 8)}, "Waterfall needs badge 8"), ({"items": (SURF_HM,)}, "Waterfall needs its HM in the bag"),
    ({"species": CANNOT}, "Waterfall needs a party member that can learn it")])
def test_a_waterfall_short_of_one_thing_is_closed_up_and_open_down(pools, kw, why):
    sim = pools("24.51", (58, 17), surf=True, **{**ALL_HMS, **kw})
    r = sim.go(24, 51, 58, 11)
    assert (r["reason"], sim.presses) == ("no_path", []) and any(why in c["why"] for c in r["closed"]), r
    sim = pools("24.51", (58, 11), surf=True, **{**ALL_HMS, **kw})
    assert sim.go(24, 51, 58, 17)["status"] == "done" and sim.climbs == 0


@needs_rom
def test_from_the_foam_he_walks_ashore_beside_it_and_a_walker_does_not_step_onto_it(pools):
    sim = pools("24.38", (24, 28), surf=True, **ALL_HMS)
    r = sim.go(24, 38, 22, 28)
    assert (r["status"], sim.s.x, sim.s.y, sim.surf) == ("done", 22, 28, False), r
    assert sim.ex.walk_to(24, 28)["status"] == "failed" and not sim.surf


class Road(Pools):
    """Pools over map edges (the grid's border holds the next map's tiles, as in memory) and ledges."""

    def load(self, key, pos, retile=True):
        super().load(key, pos, retile)
        w = self.world
        w.connection_sides = {c.direction for c in w.map.connections}
        for c in w.map.connections:
            d = self.ex._map_world(f"{c.group}.{c.num}")
            for i in range(-MAP_OFFSET, max(w.width, w.height) + MAP_OFFSET):
                for k in range(MAP_OFFSET):
                    j = i - c.offset
                    (x, y), at = {"north": ((i, -1 - k), (j, d.height - 1 - k)), "south": ((i, w.height + k), (j, k)),
                                  "west": ((-1 - k, i), (d.width - 1 - k, j)), "east": ((w.width + k, i), (k, j))}[c.direction]
                    if w.in_bounds(x, y) and d.on_map(*at):
                        w.grid[(y + MAP_OFFSET) * w.grid_width + x + MAP_OFFSET] = \
                            d.grid[(at[1] + MAP_OFFSET) * d.grid_width + at[0] + MAP_OFFSET]

    def step(self, key, tiles=1):
        side = {"Up": "north", "Down": "south", "Left": "west", "Right": "east"}[key]
        dx, dy = D[key.lower()]
        x, y = self.s.x + dx, self.s.y + dy
        if self.world.on_map(x, y):
            if B.jump_dir(self.world.behavior(x, y)) != side:
                return super().step(key, tiles)
            self.s.x, self.s.y = x + dx, y + dy
            return None
        for c in self.world.map.connections:
            to = f"{c.group}.{c.num}"
            d = self.ex._map_world(to)
            at = {"north": (x - c.offset, d.height - 1), "south": (x - c.offset, 0),
                  "west": (d.width - 1, y - c.offset), "east": (0, y - c.offset)}[side]
            if c.direction == side and d.on_map(*at) and not d.tile(*at)[1]:
                on = self.s.elevation
                self.maps.append(to)
                self.load(to, at)
                self.s.elevation = on if d.tile(*at)[2] == 15 else d.tile(*at)[2]
                return None


@pytest.fixture
def road(pools, monkeypatch):
    def make_(*a, var=(), **kw):
        monkeypatch.setitem(globals(), "Pools", Road)
        sim = pools(*a, flags=range(0x500, 0x860), **{**ALL_HMS, **kw})            # every trainer beaten
        sim.s.vars = b"".join(dict(var).get(0x4000 + i, 0).to_bytes(2, "little") for i in range(256))
        return sim
    return make_


PASSED = {0x4062: 8, 0x4081: 1, 0x4082: 2}                      # the legend settled, the warden's call heard, the guard passed


@needs_rom
@pytest.mark.parametrize("key, pos", [("0.0", (8, 14)), ("0.10", (20, 30))])
def test_the_road_to_victory_road_goes_over_the_map_edges_and_up_tohjo_falls(road, key, pos):
    sim = road(key, pos, var=PASSED)
    r = sim.go(24, 53)
    assert r["status"] == "done" and sim.climbs == 1, r
    assert sim.maps[-8:] == ["0.0", "0.69", "24.51", "0.69", "0.67", "0.68", "22.22", "24.53"]


def shove(sim, frm, to):
    o = next(o for o in sim.s.objects if (o.x, o.y) == frm)
    o.x, o.y = to


@needs_rom
def test_victory_road_is_walked_once_its_two_boulders_are_pushed(road):
    sim = road("24.53", (28, 43), var=PASSED)
    r = sim.go(24, 54)
    assert r["reason"] == "no_path" and [(c["map"], c["at"]) for c in r["closed"]] == [("24.53", [28, 43])], r
    shove(sim, (28, 42), (28, 41))
    assert sim.go(24, 54)["status"] == "done"
    sim = road("24.54", (48, 11), var=PASSED)
    shove(sim, (48, 12), (47, 12))
    r = sim.go(0, 63)
    assert (r["status"], sim.maps) == ("done", ["24.54", "24.55", "24.54", "24.55", "0.63"]), r


@needs_rom
def test_the_boulder_named_on_the_way_to_indigo_is_the_one_that_opens_it(road):
    r = road("24.54", (7, 15), var=PASSED).go(0, 63)
    assert [c["at"] for c in r["closed"]] == [[49, 12]]


@needs_rom
def test_the_guard_of_victory_road_is_named_with_what_he_asks(road):
    r = road("22.22", (11, 18), var={0x4062: 3, 0x4082: 1}).go(24, 53)
    (t,) = [t for leg in r["legs"] for t in leg.get("triggers_on_path", ())]
    assert t["at"] == [11, 14] and "0x4062 is below 8 or while flag 2183 is not set" in t["what"]


@needs_rom
def test_the_wardens_call_on_route_27_is_no_trainer_battle(road):
    r = road("0.69", (45, 21), var={0x4082: 1}).ex.travel_to([0, 67])
    assert r["reason"] != "trainer_ahead", r["hint"]
