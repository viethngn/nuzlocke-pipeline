"""Ways a map's on-load script opens with setmetatile (a shutter a story flag keeps open): graph.retiled_ways, travel's
Nav / GateView / _live_exit / _routes / _do_edge over them, and a prompt door with a warp tile behind its front."""
import copy
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from pipeline.exec.executor import Executor
from pipeline.exec.travel import GateView, Nav
from pipeline.paths import rom_dir
from pipeline.state.reader import MAP_OFFSET
from pipeline.world import behaviors as B
from pipeline.world.graph import Graph, build_graph
from pipeline.world.rom_image import RomImage
from pipeline.world.world import warps
from tests.test_extract_scan import B as Rom, a, ctx_for
from tests.test_running import GameSim
from tests.test_travel import _door_sim, edge, flat_world, node, warp_to
from tests.test_travel import Sim as TravelSim
from tests.test_world_graph import ATTRS, _cmp, _if, _u16

NOTE = "ways a map script opens on load"
FLAG = 0x71
SET, CLEAR = {"flag": FLAG, "set": True}, {"flag": FLAG, "set": False}
END, SPLIT = b"\x02", ("..#..", "..#..")


# -- the extractor, on made-up ROMs --------------------------------------------------------------------------------

def tile(x, y, metatile=B.MB_NORMAL, wall=0):
    return b"\xa2" + _u16(x) + _u16(y) + _u16(metatile) + _u16(wall)


def unless(flag, off=0x3F00):
    """checkflag; goto_if unset -> `end`."""
    return b"\x2b" + _u16(flag) + _if(0, off)


def graph_of(*maps, wall_elev=3, kind=1):
    """The graph of maps 0.0, 0.1...: (rows, its map script of type `kind` or None); '#' is a wall at `wall_elev`."""
    from pipeline.rom.extract.maps import MapInfo

    b = Rom()
    b.put(0x3F00, END)
    b.put(0x4010, a(0x4100).to_bytes(4, "little"))
    b.put(0x4100, ATTRS)
    b.put(0x4030, a(0x4600).to_bytes(4, "little"))
    infos = []
    for n, (rows, script) in enumerate(maps):
        lay, grid, hdr, ev, ms, sc = 0x5000 + 0x20 * n, 0x5100 + 0x80 * n, 0x6000 + 0x40 * n, 0x6100 + 0x40 * n, 0x2000 + 0x10 * n, 0x3000 + 0x200 * n
        b.put(lay, len(rows[0]).to_bytes(4, "little") + len(rows).to_bytes(4, "little") + bytes(4)
              + b"".join(a(v).to_bytes(4, "little") for v in (grid, 0x4000, 0x4020)))
        b.put(grid, b"".join(_u16(1 << 10 | wall_elev << 12 if c == "#" else 3 << 12) for r in rows for c in r))
        b.put(hdr, a(lay).to_bytes(4, "little") + a(ev).to_bytes(4, "little")
              + (a(ms) if script else 0).to_bytes(4, "little") + bytes(6) + _u16(n + 1))
        if script:
            b.put(ms, bytes([kind]) + a(sc).to_bytes(4, "little") + b"\0")
            b.put(sc, script)
        infos.append(MapInfo(0, n, a(hdr), n + 1, "Room", a(ev), a(ms) if script else 0))
    ctx = ctx_for(b, infos)
    return build_graph(ctx.rom, ctx.profile, infos)


def ways(*maps, **kw):
    return graph_of(*maps, **kw).notes[NOTE]


def test_a_shutter_a_flag_opens_is_a_noted_way_and_no_edge():
    g = graph_of((SPLIT, unless(FLAG) + tile(2, 1) + END))
    assert g.notes[NOTE] == [{"map": "0.0", "needs": [SET], "tiles": [[2, 1, 3 << 12]],
                              "ways": [["0.0:0", "0.0:1", [1, 1]], ["0.0:1", "0.0:0", [3, 1]]]}]
    plain = graph_of((SPLIT, None))
    assert plain.notes[NOTE] == [] and (g.nodes, g.edges) == (plain.nodes, plain.edges)


@pytest.mark.parametrize("script, kw", [
    (tile(2, 1, wall=1), {}),                                       # still a wall
    (tile(0, 0), {}),                                               # the tile it already is
    (tile(1, 1, wall=1), {}),                                       # closes, joins nothing
    (tile(2, 9) + tile(9, 0), {}),                                  # off the map
    (tile(2, 1) + tile(2, 1, wall=1), {}),                          # opened and shut again: the last one stays
    (tile(2, 1), {"wall_elev": 4}),                                 # the elevation is kept: open, but on another level
    (tile(0x4001, 1), {}), (tile(2, 0x8004), {}), (tile(2, 1, 0x4001), {}),      # a variable as an argument
    (b"\x25" + _u16(0xEA) + _cmp(0x800D, 0) + _if(1, 0x3F00) + tile(2, 1), {}),  # a special's result: not stated
    (b"\x17" + _u16(0x4050) + _u16(1) + _cmp(0x4050, 3) + _if(5, 0x3F00) + tile(2, 1), {}),   # a variable it changed first
    (tile(2, 1), {"kind": 3}),                                      # on transition: before the layout is loaded
])
def test_what_opens_no_way_or_can_not_be_stated_is_left_out(script, kw):
    assert ways((SPLIT, unless(FLAG) + script + END), **kw) == []


def test_each_path_of_a_script_has_its_own_checks_and_each_map_its_own_script():
    rooms = (".#.#.",)
    second = unless(FLAG + 1) + tile(3, 0) + END
    b = b"\x2b" + _u16(FLAG) + _if(0, 0x3000 + 9 + 9)               # flag clear: over the first setmetatile
    other = {"flag": FLAG + 1, "set": True}
    got = ways((rooms, b + tile(1, 0) + second), (SPLIT, unless(FLAG) + tile(2, 0) + END))
    by = {(r["map"], tuple((n["flag"], n["set"]) for n in r["needs"])): {(f[-1], t[-1]) for f, t, _ in r["ways"]} for r in got}
    pair = lambda *n: {(x, y) for x in n for y in n if x != y}     # noqa: E731
    assert by == {("0.0", ((FLAG, True), (FLAG + 1, True))): pair("0", "1", "2"),
                  ("0.0", ((FLAG, True), (FLAG + 1, False))): pair("0", "1"),
                  ("0.0", ((FLAG, False), (FLAG + 1, True))): pair("1", "2"),
                  ("0.1", ((FLAG, True),)): pair("0", "1")}
    assert other in got[0]["needs"] or other in got[1]["needs"]


def doored(w, h, *at):
    """flat_world whose warp events stand on door tiles: a step onto one takes it."""
    world = flat_world(w, h, warps=at)
    world.map.primary_attrs = ATTRS
    for x, y, *_ in at:
        world.grid[(y + MAP_OFFSET) * world.grid_width + x + MAP_OFFSET] = B.MB_NON_ANIMATED_DOOR
    return world


# -- the planner and the trip, on made-up graphs --------------------------------------------------------------------

def room(needs=(SET,), exits=(), note=True):
    """Map 0.6 (5x5): regions 0 (rows 0, 1) and 1 (rows 3, 4), row 2 the shutter; the way out is (2,4) to 0.1."""
    way = {"map": "0.6", "needs": list(needs), "tiles": [[2, 2, 0]], "ways": [["0.6:0", "0.6:1", [2, 1]], ["0.6:1", "0.6:0", [2, 3]]]}
    return Nav(Graph(nodes=[node("0.6", 0), node("0.6", 1), node("0.1", 0), node("0.7", 0)],
                     edges=[edge("0.6:1", "0.1:0", "warp", at=(2, 4)), *exits], notes={NOTE: [way]} if note else {}))


LABEL = {(x, y): int(y > 2) for x in range(5) for y in (0, 1, 3, 4)}


def room_sim(open_, flags=(FLAG,), pos=(2, 0), **kw):
    """The trip's sim in room(): walk_to as walk_to plans, on a live grid whose shutter is open or not."""
    from pipeline.exec.navigator import plan_path

    sim = TravelSim(pos=pos, key="0.6", flags=flags)
    sim._travel_nav = room(**kw)
    sim._regions = lambda key: (LABEL if key == "0.6" else {(1, 1): 0}, lambda i: f"{key}:{i}")
    sim.world = flat_world(5, 5, warps=[(2, 4, 0, 0, 1), (4, 0, 0, 0, 7)])
    for x in range(5):
        sim.world.grid[(2 + MAP_OFFSET) * sim.world.grid_width + x + MAP_OFFSET] = 0 if open_ and x == 2 else 1 << 10

    def on_walk(sim, x, y):
        if plan_path(sim.world, (sim.s.x, sim.s.y), 0, (x, y), []) is None:
            return {"status": "failed", "reason": "unreachable", "steps": 0, "hint": f"no way to ({x},{y})"}
        if (sim.s.map_num, x, y) == (6, 2, 4):
            return warp_to(sim, "0.1", (1, 1))
        if (sim.s.map_num, x, y) == (6, 4, 0):
            return warp_to(sim, "0.6", (0, 0))              # 0.7's only other door, back into this room
    sim.on_walk = on_walk
    return sim


@pytest.mark.parametrize("needs, flags, var, ok", [
    ([SET], {FLAG}, None, True), ([SET], set(), None, False), ([CLEAR], set(), None, True), ([CLEAR], {FLAG}, None, False),
    ([SET, {"var": 0x4050, "op": ">=", "value": 2}], {FLAG}, 2, True),
    ([SET, {"var": 0x4050, "op": ">=", "value": 2}], {FLAG}, 1, False),
    ([{"var": 0x4050, "op": ">=", "value": 2}], set(), None, False)])           # an unread variable opens nothing
def test_the_gate_is_open_only_while_every_check_reads_so_and_says_which(needs, flags, var, ok):
    nav, gates = room(needs), GateView(flag=lambda n: n in flags, var=lambda n: var)
    p = nav.plan("0.6:0", {"0.1:0"}, gates)
    assert bool(p.get("no_path")) is not ok
    if not ok:
        (c,) = p["closed"]
        assert (c["gate"], c["map"], c["at"]) == ("retiled", "0.6", [2, 1])
        assert all(gates.need_text(n) in c["why"] for n in needs)


def test_a_set_flag_that_can_not_be_read_opens_no_way():
    assert room().plan("0.6:0", {"0.1:0"}, GateView(flag=lambda n: None)).get("no_path")


def test_the_on_foot_regions_go_through_the_way_only_while_it_is_open():
    from pipeline.exec.field import FieldMixin

    for flags, seen in (((FLAG,), {0, 1}), ((), {0})):
        sim = room_sim(True, flags=flags)
        assert FieldMixin._foot_regions(sim, sim.s)[1] == seen


def test_the_trip_walks_through_the_opened_way_and_a_shut_one_is_no_path_naming_the_flag():
    sim = room_sim(True)
    r = sim.travel_to([0, 1])
    assert (r["status"], r["reason"]) == ("done", "reached") and [x["gate"] for x in r["legs"]] == ["retiled", None]
    assert sim.walks[0][:2] == (2, 3)                       # straight across: the edge's own tile is not walked first
    sim = room_sim(False, flags=())
    r = sim.travel_to([0, 1])
    assert (r["status"], r["reason"]) == ("failed", "no_path") and sim.walks == []
    assert f"flag {FLAG} is set" in r["hint"] and r["closed"][0]["gate"] == "retiled"


def test_the_flag_set_with_the_live_grid_still_shut_fails_and_ends():
    """The flag was set in this room: the shutter opens only when the map is loaded again."""
    sim = room_sim(False)
    r = sim.travel_to([0, 1])
    assert r["status"] == "failed" and r["reason"] == "unreachable" and len(r["legs"]) == 1, r
    assert (sim.s.x, sim.s.y) == (2, 0) and sim.interacts == []
    assert "when the map is loaded again" in r["hint"] and "resume" not in r
    sim = room_sim(True)                                    # open in memory: the walk's own reason, no word of a reload
    sim.on_walk = lambda sim, x, y: {"status": "failed", "reason": "unreachable", "steps": 0, "hint": "walled off"}
    assert sim.travel_to([0, 1])["hint"] == "walled off"


def test_a_graph_without_the_note_still_leaves_an_opened_room_by_the_live_grid():
    r = room_sim(True, note=False).travel_to([0, 1])
    assert (r["status"], r["reason"]) == ("done", "reached") and r["legs"][0]["kind"] == "live_grid"
    r = room_sim(False, note=False).travel_to([0, 1])
    assert (r["status"], r["reason"]) == ("failed", "no_path")


BACK = [edge("0.6:0", "0.7:0", "warp", at=(4, 0)), edge("0.7:0", "0.6:1", "warp", at=(1, 1))]


def test_an_exit_that_comes_back_into_the_players_own_live_region_ranks_last():
    """5.17: the stairs near him go up a floor and down again into the room he stands in."""
    sim = room_sim(True, pos=(4, 1), exits=BACK, note=False)
    s = sim._state()
    pick = lambda: sim._live_exit(sim._nav(), s, sim.world, {"0.1:0"}, sim._gate_view(s))[0]    # noqa: E731
    assert pick()["at"] == [2, 4]
    sim._travel_nav.out["0.6:1"] = []                       # no way out but the one that comes back: still offered
    sim._travel_nav.out["0.7:0"].append(edge("0.7:0", "0.6:1", "warp", at=(1, 1)))
    sim._travel_nav.out["0.6:1"].append(edge("0.6:1", "0.1:0", "gate", "cut", at=(3, 3)))
    assert pick()["at"] == [4, 0]


def test_a_warp_within_the_players_own_live_region_ranks_behind_the_real_exit():
    pad = edge("0.6:0", "0.6:1", "warp", at=(0, 0))         # a step away, and it lands in the room he stands in
    sim = room_sim(True, pos=(0, 1), exits=[pad], note=False)
    s = sim._state()
    assert sim._live_exit(sim._nav(), s, sim.world, {"0.1:0"}, sim._gate_view(s))[0]["at"] == [2, 4]


def test_a_trip_whose_only_way_out_comes_back_ends():
    sim = room_sim(True, pos=(4, 1), exits=BACK, note=False)
    sim._travel_nav.out["0.6:1"] = [edge("0.6:1", "0.1:0", "warp", at=(9, 9))]       # planned, never reached
    r = sim.travel_to([0, 1])
    assert r["status"] == "failed" and len(r["legs"]) <= 4, r


def test_routes_count_an_opened_room_ahead_with_its_script_run_and_start_from_the_live_region_with_no_plan():
    sim = room_sim(True)
    sim._watchers = lambda s, w, objects=None: []
    shut = doored(5, 5, (2, 4, 0, 0, 1), (2, 0, 0, 0, 5))
    for x in range(5):
        shut.grid[(2 + MAP_OFFSET) * shut.grid_width + x + MAP_OFFSET] = 1 << 10
    maps = {"0.6": shut, "0.1": doored(3, 3, (1, 1, 0, 0, 6))}
    sim._map_world = lambda key: copy.deepcopy(maps[key])
    assert [(r["map"], r["steps"]) for r in sim._routes(["0.1"], sim.s)] == [("0.1", 4)]
    sim._travel_nav = room(note=False)                      # his own node has no plan: the live region's do
    assert [(r["map"], r["steps"]) for r in sim._routes(["0.1"], sim.s)] == [("0.1", 4)]
    nav = room(exits=[edge("0.5:0", "0.6:0", "warp", at=(1, 1))])
    nav.nodes["0.5:0"] = node("0.5", 0)
    sim._travel_nav, sim.world = nav, doored(3, 3, (1, 1, 1, 0, 6))
    past = {"trainer": "Grunt", "at": [0, 3]}               # sees the tile past the shutter: the way is walked, not guessed
    sim._watchers = lambda s, w, objects=None: [{"tiles": {(2, 3)}, **past}] if w.width == 5 else []
    sim.s.map_num, sim.s.x, sim.s.y = 5, 0, 1
    assert sim._routes(["0.1"], sim.s) == [{"map": "0.1", "steps": 1 + 4, "trainers_on_path": [{**past, "map": "0.6"}]}]
    assert shut.tile(2, 2)[1] == 1                          # the ROM's own layout is not written to


def test_a_prompt_door_with_a_warp_behind_its_front_is_faced_from_the_front_alone():
    sim = _door_sim("Go back to the entrance?", True)
    assert sim.travel_to([8, 1, 5, 5], try_doors=True)["reason"] == "prompt_door"
    assert [w[:2] for w in sim.walks] == [(1, 2), (1, 1)]
    sim = _door_sim("Go back to the entrance?", True)
    sim.world = doored(8, 8, (1, 2, 0, 5, 4))
    r = sim.travel_to([8, 1, 5, 5], try_doors=True)
    assert r["reason"] == "prompt_door" and [w[:2] for w in sim.walks] == [(1, 1)] and sim.interacts == ["up"]


def test_a_walk_to_a_prompt_door_that_changes_map_presses_nothing_and_plans_on():
    sim = _door_sim("Go back to the entrance?", True)
    sim._regions = lambda key: ({(1, 1): 0, (1, 2): 0, (3, 3): 0, (5, 5): 1} if key == "8.1" else {(2, 2): 0}, lambda i: f"{key}:{i}")
    sim._travel_nav = Nav(Graph(nodes=[node("8.1", 0), node("8.1", 1), node("8.2", 0)], edges=sim._travel_nav.graph.edges))
    sim.on_walk = lambda sim, x, y: warp_to(sim, "8.2", (2, 2)) if (x, y) == (1, 2) else None
    r = sim.travel_to([8, 1, 5, 5], try_doors=True)
    assert [w[:2] for w in sim.walks] == [(1, 2)] and sim.interacts == [] and r["status"] == "failed"


# -- the three places it was seen, on the ROM ------------------------------------------------------------------------

HNS = "pokemon-hns-79ee6df0"
ROMS = sorted((rom_dir(HNS) / "rom").glob("*.gba"))
needs_rom = pytest.mark.skipif(not ROMS, reason="Heart & Soul ROM not present")
GOLDENROD = "5.0"


class Tower(GameSim):
    """The real Executor over the ROM's maps: a step onto a warp takes it, a map entered with its flag set is re-tiled."""

    def __init__(self, key, pos, flags=(), facing="down", stale_grid=False):
        from pipeline.rom.profile import load_profile

        super().__init__(None, pos=pos, facing=facing)
        self.s.flags = bytes(sum(1 << f % 8 for f in set(flags) if f // 8 == i) for i in range(0x130))
        self.ex = ex = Executor(self, replace(load_profile(HNS), symbols={}), RomImage(ROMS[0]), reader=self.read)
        ex.world_cache = NS(get=lambda c, p, r, s: self.world)
        self.ways = ex._nav().graph.notes.get(NOTE, ())
        self.maps = [key]
        self.load(key, pos, retile=not stale_grid)

    def load(self, key, pos, retile=True):
        self.s.map_group, self.s.map_num = map(int, key.split("."))
        self.world = self.ex._map_world(key)
        for t in TILES.get(key, ()) if retile and self.s.flag(OPENED_BY.get(key, 0)) else ():
            self.world.grid[(t[1] + MAP_OFFSET) * self.world.grid_width + t[0] + MAP_OFFSET] = t[2]
        self.s.x, self.s.y = pos
        self.s.elevation = self.world.tile(*pos)[2]
        doors = {(w.x, w.y) for w in warps(self.world)}                  # a door's tile is solid and still entered
        self.walls = {(x, y) for x in range(self.world.width) for y in range(self.world.height)
                      if self.world.tile(x, y)[1] and (x, y) not in doors}

    def step(self, key, tiles=1):
        before = (self.s.x, self.s.y)
        super().step(key, tiles)
        at = (self.s.x, self.s.y)
        w = next((w for w in warps(self.world) if (w.x, w.y) == at), None) if at != before else None
        if w is not None:
            to = f"{w.dest_group}.{w.dest_num}"
            d = self.ex._map_world(to).map.warps[w.warp_id]
            self.maps.append(to)
            self.load(to, (d.x, d.y))


# 5.17's shutter as its script (flag 113) sets it, kept here so that the sim does not lean on the note under test
TILES = {"5.17": [(x, y, 13109 if x == 25 else 13108) for x in range(25, 32) for y in (8, 9)]}
OPENED_BY = {"5.17": 113}


@needs_rom
def test_the_rom_notes_the_radio_towers_shutter_under_flag_113():
    sim = Tower("5.17", (25, 9), {113})
    (r,) = [r for r in sim.ways if r["map"] == "5.17"]
    assert r["needs"] == [{"flag": 113, "set": True}] and {tuple(t) for t in r["tiles"]} == set(TILES["5.17"])


@needs_rom
def test_from_the_opened_shutter_the_center_is_reached_with_no_floor_up_and_back():
    sim = Tower("5.17", (25, 9), {113, 108})                # 108 hides the tower's trainers
    r = sim.ex.travel_to([5, 0])
    assert (r["status"], r["reason"]) == ("done", "reached"), r
    assert "5.18" not in sim.maps and len(sim.maps) == len(set(sim.maps))


@needs_rom
def test_an_unbeaten_trainer_on_the_way_down_is_named_before_a_step():
    sim = Tower("5.17", (25, 9), {113})
    (route,) = sim.ex._routes([GOLDENROD], sim.s)
    assert route["trainers_on_path"] and not any(t["map"] == "5.18" for t in route["trainers_on_path"]), route
    r = sim.ex.heal_at_center()
    assert (r["status"], r["reason"]) == ("interrupted", "trainer_ahead"), r
    assert route["trainers_on_path"][0]["trainer"] in r["hint"] and sim.maps == ["5.17"]
    r = sim.ex.travel_to([5, 0])
    assert r["reason"] == "trainer_ahead" and "5.18" not in sim.maps, r


@needs_rom
def test_a_trainer_the_walk_does_not_pass_is_not_named_on_the_route():
    """Every trainer but the Grunt at (25,5) is beaten: he sees (25,8), the walk from (25,9) goes straight down."""
    sim = Tower("5.17", (25, 9), {113})
    beaten = {0x500 + t for m in ("5.16", "5.17") for o in sim.ex._map_world(m).map.objects
              if (t := sim.ex._trainer_id(o.script)) and (m, o.x, o.y) != ("5.17", 25, 5)}
    sim = Tower("5.17", (25, 9), {113} | beaten)
    (route,) = sim.ex._routes([GOLDENROD], sim.s)
    r = sim.ex.travel_to([5, 0])
    assert (r["status"], r["trainers"]["on_path"]) == ("done", [])
    assert route["trainers_on_path"] == []


@needs_rom
def test_the_entrance_sign_is_faced_without_a_step_on_the_stairs_and_the_trip_stops_at_its_question():
    sim = Tower("5.3", (28, 14), {108})
    asked = []

    def interact(direction=None, button="A"):
        asked.append((sim.s.x, sim.s.y, direction))
        sim.s.mode, sim.s.text, sim.s.prompt_open = "dialogue", "Go back to the entrance?", True
        return {"status": "interrupted", "reason": "choice_prompt", "steps": 0, "hint": sim.s.text}
    sim.ex.interact = interact
    r = sim.ex.travel_to([5, 0])
    assert (r["status"], r["reason"]) == ("interrupted", "prompt_door") and "entrance" in r["hint"], r
    assert sim.maps == ["5.3"] and (30, 11) not in sim.visited and asked == [(30, 10, "up")]


@needs_rom
def test_from_5f_the_center_is_planned_with_flag_113_set_and_named_as_shut_with_it_clear():
    top = Tower("5.18", (28, 6), {113, 108})
    assert [r["map"] for r in top.ex._routes([GOLDENROD], top.s)] == [GOLDENROD]
    r = top.ex.travel_to([5, 0])
    assert (r["status"], r["reason"]) == ("done", "reached"), r
    shut = Tower("5.18", (28, 6), {108})
    r = shut.ex.travel_to([5, 0])
    assert (r["status"], r["reason"]) == ("failed", "no_path") and shut.presses == [], r
    assert "flag 113 is set" in r["hint"] and [c["gate"] for c in r["closed"]] == ["retiled"]


@needs_rom
@pytest.mark.parametrize("tool, args", [("travel_to", ([5, 0],)), ("heal_at_center", ())])
def test_the_towers_shutter_still_shut_in_memory_fails_saying_it_opens_on_the_next_load(tool, args):
    sim = Tower("5.17", (29, 7), {113, 108}, stale_grid=True)
    r = getattr(sim.ex, tool)(*args)
    assert (r["status"], r["reason"], len(r["legs"])) == ("failed", "unreachable", 1) and "resume" not in r, r
    assert "when the map is loaded again" in r["hint"] and sim.presses == []
