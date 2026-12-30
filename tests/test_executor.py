import copy

import pytest

from pipeline.exec.executor import LAND_WAIT, TILE_FRAMES, Executor
from pipeline.exec.result import goal_result
from pipeline.rom.profile import Profile
from pipeline.state.pokemon import Mon
from pipeline.state.reader import GameState, Obj
from pipeline.world import behaviors as B
from pipeline.world.mapdata import MapData, ObjectEvent, Warp
from pipeline.world.world import World

W, H = 8, 6
NO_SYMBOLS = Profile("t", "", "emerald", "")  # no gPlayerAvatar: surfing unknown, walk_to keeps its swim argument
DELTA = {"Up": (0, -1), "Down": (0, 1), "Left": (-1, 0), "Right": (1, 0)}


def make_world(behaviours=None, warps=(), cells=None, w=W, h=H):
    gw = w + 15
    grid = [0] * (gw * (h + 14))
    behs = {0: 0}
    # a warp event's tile is a door unless the test names it: the engine takes a warp only on a warp behaviour
    behaviours = {**{(w.x, w.y): B.MB_NON_ANIMATED_DOOR for w in warps}, **(behaviours or {})}
    for (x, y), v in behaviours.items():
        grid[(y + 7) * gw + x + 7] = behs.setdefault(v, len(behs))
    for (x, y), (coll, elev) in (cells or {}).items():
        i = (y + 7) * gw + x + 7
        grid[i] = (grid[i] & 0x3FF) | (coll << 10) | (elev << 12)
    table = bytearray(1024)
    for v, mt in behs.items():
        table[mt * 2] = v
    md = MapData(0, w, h, bytes(table), bytes(1024), warps=list(warps))
    return World(0, 0, w, h, grid, md, set())


def mon(hp):
    return Mon(0, 0, "A", 1, 0, 0, [], [], {}, {}, 0, False, 5, hp, 20, {}, 0, False, 0)


class FakeCache:
    def __init__(self, world):
        self.world = world

    def get(self, c, p, rom, state):
        return self.world


class Sim:
    """Scripted game: one tile per press unless a rule says otherwise."""

    def __init__(self, world, pos=(0, 0), facing="down", walls=(), party=(10,)):
        self.world = world
        self.s = GameState(frame=0, mode="overworld", map_group=0, map_num=0, x=pos[0], y=pos[1],
                           party=[mon(h) for h in party], facing=facing, objects=[])
        self.s.trainer_flags_start = 0x500       # the profile's trainer flag base (vanilla's)
        self.walls = set(walls)
        self.presses: list[str] = []
        self.advances = 0
        self.hook = None  # hook(sim, key) -> True if it handled the press
        self.after_advance = None

    # client API
    def press(self, seq):
        key = seq[0].keys[0]
        assert (seq[0].hold, seq[0].release) in ((6, 3), (3, 6))   # under one run step, or one surf step: at most one step
        self.presses.append(key)
        if self.hook and self.hook(self, key):
            return
        self.step(key)

    def advance(self, n):
        self.advances += n
        if self.after_advance:
            self.after_advance(self)

    def step(self, key, tiles=1):
        d = DELTA[key]
        self.s.facing = key.lower()
        for _ in range(tiles):
            nx, ny = self.s.x + d[0], self.s.y + d[1]
            if (nx, ny) in self.walls or not self.world.on_map(nx, ny):
                break
            self.s.x, self.s.y = nx, ny

    def read(self, c, p):
        return copy.deepcopy(self.s)


def make(sim, **kw):
    ex = Executor(sim, NO_SYMBOLS, None, reader=sim.read)
    ex.world_cache = FakeCache(sim.world)
    return ex


def test_the_battle_actor_gets_the_runs_rules(monkeypatch):
    from types import SimpleNamespace as NS
    monkeypatch.setattr("pipeline.rom.tables.RomTables", lambda *a: None)
    monkeypatch.setattr("pipeline.battle.actor.BattleActor", lambda *a, **kw: NS())
    ex = make(Sim(make_world()))
    ex.run_rules = lambda: "rules"
    assert ex.battle.run_rules is ex.run_rules


def test_straight_walk_done():
    sim = Sim(make_world())
    r = make(sim).walk_to(3, 0)
    assert r["status"] == "done" and r["steps"] == 3
    assert sim.presses == ["Right"] * 3
    assert r["state_summary"]["pos"] == [3, 0]
    assert r["goal"] == {"type": "walk_to", "x": 3, "y": 0}


def test_replans_when_npc_blocks():
    sim = Sim(make_world(), walls={(2, 0)})  # invisible blocker the planner doesn't know
    r = make(sim).walk_to(4, 0)
    assert r["status"] == "done"
    assert (sim.s.x, sim.s.y) == (4, 0)


def test_battle_interrupt_stops_pressing():
    sim = Sim(make_world())

    def hook(sim, key):
        sim.step(key)
        if sim.s.x == 2:
            sim.s.mode = "battle"
        return True

    sim.hook = hook
    r = make(sim).walk_to(5, 0)
    assert r["status"] == "interrupted" and r["reason"] == "battle"
    assert len(sim.presses) == 2 and r["steps"] == 2


def test_unreachable_presses_nothing():
    cells = {(1, y): (1, 0) for y in range(H)}
    sim = Sim(make_world(cells=cells))
    r = make(sim).walk_to(3, 0)
    assert r["status"] == "failed" and r["reason"] == "unreachable"
    assert sim.presses == [] and r["steps"] == 0


def test_a_goal_on_an_object_that_never_moves_is_occupied_before_any_press():
    w = make_world()
    w.map.objects = [ObjectEvent(local_id=4, graphics_id=0, x=3, y=0, elevation=0, script=0, flag_id=0,
                                 movement_type=8)]       # MOVEMENT_TYPE_FACE_DOWN
    sim = Sim(w)
    sim.s.objects = [Obj(4, 3, 0, 0, 0, False)]
    r = make(sim).walk_to(3, 0)
    assert (r["status"], r["reason"]) == ("failed", "occupied") and sim.presses == []
    assert r["hint"] == "object local id 4 stands on (3,0)" and r["occupied"] == {"local_id": 4, "at": [3, 0]}


def _corridor():
    # row 0 is the only way east: row 1 is solid
    cells = {(x, 1): (1, 0) for x in range(W)}
    return Sim(make_world(cells=cells), walls=set(cells))


def test_a_failed_replan_after_moving_is_blocked_not_unreachable():
    sim = _corridor()

    def hook(sim, key):
        sim.step(key)
        if sim.s.x == 2:
            sim.walls.add((3, 0))                 # the way closes behind a step already taken
        return True
    sim.hook = hook
    r = make(sim).walk_to(5, 0)
    assert r["status"] == "failed" and r["reason"] == "blocked"
    assert r["moved"] == {"from": [0, 0], "steps": 2} and r["blocked"] == [[2, 0, "right"]]
    assert r["hint"] == ("what stopped the walk: the step from (2,0) right into (3,0) did not move you: something not "
                         "in the map data is there")


def test_a_blocked_hint_names_only_what_the_bumps_found():
    # rows 0-1 open, row 2 solid; unseen barriers at (5,0) and (5,1); an object at (6,0) the walk never reaches
    cells = {(x, 2): (1, 0) for x in range(W)}
    sim = Sim(make_world(cells=cells), walls=set(cells) | {(5, 0), (5, 1), (6, 0)})
    sim.s.objects = [Obj(7, 6, 0, 0, 0, False)]
    r = make(sim).walk_to(7, 0)
    assert r["reason"] == "blocked" and r["blocked"] == [[4, 1, "right"], [4, 0, "right"]]
    assert "object local id" not in r["hint"]
    # in the order they happened; the last one is what stopped the walk, the earlier one was gone around
    assert r["hint"].startswith("what stopped the walk: the step from (4,0) right into (5,0)")
    assert r["hint"].index("earlier steps that did not move") < r["hint"].index("(4,1) right into (5,1)")


def test_an_npc_on_a_bump_tile_is_named_after_it_walked_away():
    # rows 0-1 open, row 2 solid; unseen barriers at (5,0), (5,1). An NPC steps onto (3,0) after the path was planned,
    # refuses (2,0) right, and walks off once the walk has gone around it
    cells = {(x, 2): (1, 0) for x in range(W)}
    sim = Sim(make_world(cells=cells), walls=set(cells) | {(5, 0), (5, 1)})

    def hook(sim, key):
        sim.step(key)
        if (sim.s.x, sim.s.y) == (1, 0):
            sim.s.objects = [Obj(4, 3, 0, 0, 0, False)]
            sim.walls.add((3, 0))
        if (sim.s.x, sim.s.y) == (2, 1):
            sim.s.objects = []
            sim.walls.discard((3, 0))
        return True
    sim.hook = hook
    r = make(sim).walk_to(7, 0)
    assert r["reason"] == "blocked" and r["blocked"][0] == [2, 0, "right"]
    assert "object local id 4 at (3,0) was in the way" in r["hint"]
    assert r["hint"].startswith("what stopped the walk: the step from")


def test_a_walk_that_moved_and_lost_its_way_without_a_bump():
    # a pocket at (6,4) walled in on all four sides; a script moves the player there on the second step
    cells = {(5, 4): (1, 0), (7, 4): (1, 0), (6, 3): (1, 0), (6, 5): (1, 0)}
    sim = Sim(make_world(cells=cells), walls=set(cells))

    def hook(sim, key):
        sim.step(key)
        if len(sim.presses) == 2:
            sim.s.x, sim.s.y = 6, 4
        return True
    sim.hook = hook
    r = make(sim).walk_to(5, 0)
    assert r["reason"] == "blocked" and r["blocked"] == []
    assert r["hint"].startswith("no step was refused; the way closed after the walk started: ")


def test_an_object_on_the_only_way_is_named():
    sim = _corridor()
    sim.s.objects = [Obj(4, 3, 0, 0, 0, False)]
    sim.walls.add((3, 0))                          # the object does not move
    r = make(sim).walk_to(5, 0)
    assert r["status"] == "failed" and r["reason"] == "blocked"
    assert "object local id 4 at (3,0) was in the way" in r["hint"]


def test_why_unreachable_names_an_object_and_the_nearest_tile():
    from pipeline.exec.executor import _why_unreachable
    world = make_world(cells={(x, 1): (1, 0) for x in range(W)})
    obj = [Obj(4, 3, 0, 0, 0, False)]
    assert "object local id 4 at (3,0)" in _why_unreachable(world, (5, 0), False, False, start=(0, 0), start_elev=0,
                                                            objects=obj)
    # a solid column at x=4 cuts the goal (5,3) off: the nearest tile reachable is (3,3)
    world = make_world(cells={(4, y): (1, 0) for y in range(H)})
    hint = _why_unreachable(world, (5, 3), False, False, start=(0, 0), start_elev=0, objects=[])
    assert "the nearest tile you can reach is (3,3)" in hint
    # an edge a bump closed earlier in the walk is not part of the way the map-based reason suggests
    world = make_world(cells={(x, 1): (1, 0) for x in range(W)})
    hint = _why_unreachable(world, (5, 0), False, False, start=(0, 0), start_elev=0, objects=[],
                            blocked_edges={((2, 0), "right")})
    assert "the nearest tile you can reach is (2,0)" in hint


def test_grass_is_walked_when_it_is_the_only_way():
    # row 1 is a wall except a tall-grass gap at (2, 1): avoid_grass is best effort (user ruling 2026-11-19)
    cells = {(x, 1): (1, 0) for x in range(W) if x != 2}
    sim = Sim(make_world(behaviours={(2, 1): B.MB_TALL_GRASS}, cells=cells), walls=set(cells))
    r = make(sim).walk_to(2, 3)
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (2, 3)
    assert r["grass"] == {"avoided": False, "needed": True} and "grass" in r["hint"]


def _grass_gap():
    # row 1 is a wall except a tall-grass gap at (2, 1): the only way from (0, 0) to (2, 3) crosses it
    cells = {(x, 1): (1, 0) for x in range(W) if x != 2}
    return Sim(make_world(behaviours={(2, 1): B.MB_TALL_GRASS}, cells=cells), walls=set(cells))


def test_grass_on_an_unused_area_at_risk_stops_before_it_unless_confirmed():
    """tides-04 e000320: the walk took Route 101's one encounter with the lead at 10/26 HP and said nothing."""
    calls = []

    def check(state, confirm, method="land"):
        calls.append(((state.x, state.y), confirm))
        return None if confirm else "encounter_at_risk: this is Route 101's one encounter. At risk: the lead is hurt"

    sim = _grass_gap()
    ex = make(sim)
    ex.encounter_check = check
    r = ex.walk_to(2, 3, confirm=False)
    assert r["status"] == "interrupted" and r["reason"] == "encounter_at_risk"
    assert r["hint"].startswith("this is Route 101's one encounter") and r["grass"]["needed"]
    assert (sim.s.x, sim.s.y) == (2, 0) and sim.presses == ["Right", "Right"]     # stopped on the tile before the grass
    r = ex.walk_to(2, 3, confirm=True)
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (2, 3) and calls[-1] == ((2, 0), True)


def test_grass_note_when_nothing_is_at_risk_and_silent_when_not_counted():
    sim = _grass_gap()
    ex = make(sim)
    ex.encounter_check = lambda state, confirm, method="land": "Route 101's encounter is still unused: a wild battle will count"
    r = ex.walk_to(2, 3, confirm=False)
    assert r["status"] == "done" and r["grass"]["note"].startswith("Route 101's encounter is still unused")
    sim = _grass_gap()
    ex = make(sim)
    ex.encounter_check = lambda state, confirm, method="land": None  # used area, before balls, or no run
    r = ex.walk_to(2, 3, confirm=False)
    assert r["status"] == "done" and r["grass"] == {"avoided": False, "needed": True}


def _risk_check(calls):
    def check(state, confirm, method="land"):
        calls.append((confirm, method))
        if confirm:
            return "Granite Cave's encounter is still unused: a wild battle on this way will count as its one chance"
        return "encounter_at_risk: this is Granite Cave's one encounter. At risk: no Poké Balls in the bag"
    return check


def _cave():
    return Sim(make_world(behaviours={(x, y): B.MB_CAVE for x in range(W) for y in range(H)}))


def test_cave_floor_of_an_unused_area_stops_once_then_goes_on_confirm():
    """Audit A4: a cave's floor is all encounter tiles (find_encounter's LAND_ENCOUNTER), so there is no way around."""
    calls = []
    sim = _cave()
    ex = make(sim)
    ex.encounter_check = _risk_check(calls)
    r = ex.walk_to(3, 0, confirm=False)
    assert r["status"] == "interrupted" and r["reason"] == "encounter_at_risk" and "no Poké Balls" in r["hint"]
    assert sim.presses == [] and calls == [(False, "land")]
    calls.clear()
    r = ex.walk_to(3, 0, confirm=True)
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (3, 0) and sim.presses == ["Right"] * 3
    assert list(r["grass"]) == ["note"] and r["grass"]["note"].startswith("Granite Cave's encounter is still unused")
    assert calls == [(True, "land")] and not r.get("hint")      # one check, no tall-grass hint


def test_avoid_grass_false_still_stops_before_unused_grass():
    calls = []
    sim = _grass_gap()
    ex = make(sim)
    ex.encounter_check = _risk_check(calls)
    r = ex.walk_to(2, 3, avoid_grass=False, confirm=False)
    assert r["status"] == "interrupted" and r["reason"] == "encounter_at_risk" and (sim.s.x, sim.s.y) == (2, 0)
    assert "grass" not in r                     # avoid_grass is only the planner's cost: no avoided/needed report


def test_used_cave_gives_no_stop_and_no_note():
    sim = _cave()
    ex = make(sim)
    ex.encounter_check = lambda state, confirm, method="land": None
    r = ex.walk_to(3, 0, confirm=False)
    assert r["status"] == "done" and "grass" not in r


def test_surfed_water_is_judged_as_the_water_encounter():
    calls = []
    sim = Sim(make_world(behaviours={(x, y): B.MB_DEEP_WATER for x in range(W) for y in range(H)}))
    ex = make(sim)
    ex.encounter_check = _risk_check(calls)
    r = ex.walk_to(3, 0, swim=True, confirm=False)
    assert r["reason"] == "encounter_at_risk" and sim.presses == [] and calls == [(False, "water")]


def _shore():
    # row 0: water at x 0-2, then tall grass; the rest is wall: a surfer's way to (5, 0) gets off onto the grass
    cells = {(x, y): (1, 0) for x in range(W) for y in range(1, H)}
    behs = {(x, 0): B.MB_DEEP_WATER if x < 3 else B.MB_TALL_GRASS for x in range(W)}
    return Sim(make_world(behaviours=behs, cells=cells), walls=set(cells))


def test_a_surfers_way_onto_unused_grass_is_judged_as_land():
    calls = []

    def check(state, confirm, method="land"):
        calls.append((confirm, method))
        return "encounter_at_risk: the lead is hurt" if method == "land" and not confirm else None

    sim = _shore()
    ex = make(sim)
    ex.encounter_check = check
    r = ex.walk_to(5, 0, swim=True)
    assert r["reason"] == "encounter_at_risk" and r["hint"] == "the lead is hurt" and (sim.s.x, sim.s.y) == (2, 0)
    assert sorted(calls) == [(False, "land"), (False, "water")]
    assert ex.walk_to(5, 0, swim=True, confirm=True)["status"] == "done" and sim.s.x == 5


def test_an_unreadable_encounter_check_stops_unless_confirmed():
    def check(state, confirm, method="land"):
        raise RuntimeError("no area table")

    sim = _cave()
    ex = make(sim)
    ex.encounter_check = check
    r = ex.walk_to(3, 0)
    assert r["reason"] == "encounter_at_risk" and sim.presses == []
    assert r["hint"] == "the encounter rules could not be checked: no area table"
    r = ex.step("right")
    assert r["reason"] == "encounter_at_risk" and "could not be checked" in r["hint"] and sim.presses == []
    assert ex.walk_to(3, 0, confirm=True)["status"] == "done" and ex.step("right", confirm=True)["status"] == "done"


def test_a_surfers_step_onto_unused_grass_is_judged_as_land():
    sim = _shore()
    sim.s.x = 2
    ex = make(sim)
    ex._is_surfing = lambda s: True
    ex.encounter_check = lambda st, confirm, method="land": (
        "encounter_at_risk: no balls" if method == "land" and not confirm else None)
    r = ex.step("right")
    assert r["reason"] == "encounter_at_risk" and r["hint"] == "no balls" and sim.presses == []


def test_a_step_onto_water_checks_water_encounters_when_the_surf_state_is_unread():
    for surfing, stops in ((None, True), (True, True), (False, False)):
        sim = _shore()
        ex = make(sim)
        ex._is_surfing = lambda s, v=surfing: v
        ex.encounter_check = lambda st, confirm, method="land": "encounter_at_risk: no balls" if method == "water" else None
        r = ex.step("right")
        assert (r["reason"] == "encounter_at_risk" and sim.presses == []) is stops, surfing


def test_a_step_onto_water_checks_water_when_the_surf_bit_reads_clear_but_is_unconfirmed():
    from types import SimpleNamespace as NS
    sim = _shore()
    ex = make(sim)
    ex.profile = NS(layouts={"PlayerAvatar": {"surf_bit_confirmed": False}}, symbols={})
    ex._is_surfing = lambda s: False
    ex.encounter_check = lambda st, confirm, method="land": "encounter_at_risk: no balls" if method == "water" else None
    r = ex.step("right")
    assert r["reason"] == "encounter_at_risk" and sim.presses == []


def test_walk_to_water_while_walking_names_travel_to():
    water = {(x, 2): B.MB_OCEAN_WATER for x in range(1, 5)}
    sim = Sim(make_world(water), pos=(0, 2))
    ex = make(sim)
    ex._is_surfing = lambda s: False
    r = ex.walk_to(4, 2)
    assert r["reason"] == "unreachable" and "travel_to([0, 0, 4, 2]) surfs there" in r["hint"]


@pytest.mark.parametrize("bridge", [B.MB_BRIDGE_OVER_OCEAN, B.MB_BRIDGE_OVER_POND_HIGH_EDGE_1])
def test_a_surfer_under_a_bridge_meets_water_encounters_and_a_walker_on_it_does_not(bridge):
    """Review of 0455389: the engine starts a water battle for a surfer on a bridge-over-water tile."""
    for surfing, stops in ((True, True), (False, False)):
        cells = {(x, y): (1, 0) for x in range(W) for y in range(1, H)}
        sim = Sim(make_world(behaviours={(1, 0): bridge}, cells=cells), walls=set(cells))
        ex = make(sim)
        ex._is_surfing = lambda s, v=surfing: v
        ex.encounter_check = lambda st, confirm, method="land": "encounter_at_risk: no balls" if method == "water" else None
        r = ex.step("right")
        assert (r["reason"] == "encounter_at_risk" and sim.presses == []) is stops, surfing
        sim = Sim(make_world(behaviours={(1, 0): bridge}, cells=cells), walls=set(cells))
        ex = make(sim)
        ex._is_surfing = lambda s, v=surfing: v
        ex.encounter_check = lambda st, confirm, method="land": "encounter_at_risk: no balls" if method == "water" else None
        r = ex.walk_to(2, 0, swim=surfing)
        assert (r["reason"] == "encounter_at_risk" and sim.presses == []) is stops, surfing


@pytest.mark.parametrize("surf,confirmed,stops", [(None, True, True), (False, False, True), (True, True, True),
                                                   (False, True, False)])
def test_walk_to_checks_water_when_the_surf_state_is_unread_or_unconfirmed(surf, confirmed, stops):
    """Review of a8d0437/38be368: walk_to judges water as step does (an unknown surf state is never safe)."""
    from types import SimpleNamespace as NS
    beh = {(x, 0): B.MB_OCEAN_WATER for x in range(W)}
    beh[(1, 0)] = B.MB_BRIDGE_OVER_OCEAN
    cells = {(x, y): (1, 0) for x in range(W) for y in range(1, H)}
    sim = Sim(make_world(behaviours=beh, cells=cells), walls=set(cells))
    ex = make(sim)
    ex.profile = NS(layouts={"PlayerAvatar": {"surf_bit_confirmed": confirmed}}, symbols={})
    ex._is_surfing = lambda s: surf
    ex.encounter_check = lambda st, confirm, method="land": "encounter_at_risk: no balls" if method == "water" else None
    r = ex.walk_to(1, 0)
    assert (r["reason"] == "encounter_at_risk" and sim.presses == []) is stops


def test_find_encounter_pacing_in_a_cave_only_gets_the_note():
    calls = []
    sim = _cave()

    def hook(sim, key):
        sim.step(key)
        if len(sim.presses) == 3:
            sim.s.mode = "battle"
        return True
    sim.hook = hook
    ex = make(sim)
    ex.encounter_check = _risk_check(calls)
    ex._foot_regions = lambda s: None           # no world graph in this sim
    r = ex.find_encounter("land")
    assert r["status"] == "done" and r["reason"] == "battle"
    assert calls and all(c == (True, "land") for c in calls)


def test_grass_free_path_says_nothing_about_grass():
    sim = Sim(make_world(behaviours={(2, 1): B.MB_TALL_GRASS}))
    r = make(sim).walk_to(4, 0)
    assert r["status"] == "done" and "grass" not in r


def test_unreachable_says_the_target_tile_is_blocked():
    sim = Sim(make_world(cells={(3, 3): (1, 0)}))
    r = make(sim).walk_to(3, 3)
    assert r["reason"] == "unreachable" and "not walkable" in r["hint"] and sim.presses == []


def test_walk_onto_warp_reports_new_map():
    world = make_world(warps=[Warp(2, 0, 0, 0, 1, 5)])
    sim = Sim(world)

    def hook(sim, key):
        sim.step(key)
        if (sim.s.x, sim.s.y) == (2, 0):
            sim.s.map_group, sim.s.map_num, sim.s.x, sim.s.y = 1, 5, 4, 4
            sim.s.mode = "unknown"
            sim.after_advance = lambda s: setattr(s.s, "mode", "overworld")
        return True

    sim.hook = hook
    r = make(sim).walk_to(2, 0)
    assert r["status"] == "done" and "1.5" in r["hint"]
    assert r["state_summary"]["map"] == [1, 5]
    assert sim.advances >= 10


def _goal_warp_lands_on_1_6(dest):
    sim = Sim(make_world(warps=[Warp(2, 0, 0, 0, *dest)]))

    def hook(sim, key):
        sim.step(key)
        if (sim.s.x, sim.s.y) == (2, 0):
            sim.s.map_group, sim.s.map_num, sim.s.x, sim.s.y = 1, 6, 4, 4
        return True

    sim.hook = hook
    return make(sim).walk_to(2, 0)


def test_goal_warp_landing_on_another_map_is_a_wrong_warp():
    r = _goal_warp_lands_on_1_6((1, 5))
    assert r["status"] == "interrupted" and r["reason"] == "wrong_warp"
    assert r["from_tile"] == [1, 0] and "1.6" in r["hint"]


def test_goal_warp_with_a_dynamic_destination_is_reached_on_any_map():
    r = _goal_warp_lands_on_1_6((0x7F, 0x7F))
    assert r["status"] == "done" and r["reason"] == "reached"


def test_goal_warp_with_warp_id_0xff_is_reached_on_any_map():
    sim = Sim(make_world(warps=[Warp(2, 0, 0, 0xFF, 1, 5)]))   # warp id 0xFF: ruled a script-set destination

    def hook(sim, key):
        sim.step(key)
        if (sim.s.x, sim.s.y) == (2, 0):
            sim.s.map_group, sim.s.map_num, sim.s.x, sim.s.y = 1, 6, 4, 4
        return True
    sim.hook = hook
    r = make(sim).walk_to(2, 0)
    assert r["status"] == "done" and r["reason"] == "reached"


def test_unexpected_map_change_is_interrupted():
    sim = Sim(make_world())

    def hook(sim, key):
        sim.step(key)
        if sim.s.x == 1:
            sim.s.map_num = 9
        return True

    sim.hook = hook
    r = make(sim).walk_to(4, 0)
    assert r["status"] == "interrupted" and r["reason"] == "map_changed"


def test_refuses_outside_overworld():
    sim = Sim(make_world())
    sim.s.mode = "unknown"
    r = make(sim).walk_to(3, 0)
    assert r["status"] == "failed" and r["reason"] == "not_in_overworld"
    assert sim.presses == []
    assert "title screen" in r["hint"] and 'help("new_game")' in r["hint"]      # after start.sh: never a blind press


def test_script_lock_after_wait():
    sim = Sim(make_world())

    def hook(sim, key):
        sim.step(key)
        sim.s.mode = "unknown"
        return True

    sim.hook = hook
    r = make(sim).walk_to(3, 0)
    assert r["status"] == "interrupted" and r["reason"] == "script_lock"
    assert sim.advances == LAND_WAIT + 60 + 120       # the press's landing, the lock wait, then a battle intro's
    assert sim.presses == ["Right"]


def test_dialogue_stop_carries_the_text_the_tiles_and_a_repeat_note():
    sim = Sim(make_world())

    def hook(sim, key):
        sim.step(key)
        if sim.s.x == 2:
            sim.s.mode, sim.s.text = "dialogue", "Wait! Come see the Gym first."
        return True

    sim.hook = hook
    ex = make(sim)
    r = ex.walk_to(4, 0)
    assert r["status"] == "interrupted" and r["reason"] == "dialogue"
    assert '"Wait! Come see the Gym first."' in r["hint"] and "(2, 0)" in r["hint"] and "(4, 0)" in r["hint"]
    assert "moved" not in r["hint"] and "scripted stop" not in r["hint"] and not r.get("repeated_stop")
    sim.s.mode, sim.s.text, sim.s.x = "overworld", "", 0
    r = ex.walk_to(4, 0)
    assert r["reason"] == "dialogue" and r["repeated_stop"]
    assert "scripted stop" in r["hint"] and "repeat" in r["hint"]


def test_dialogue_that_moved_the_player_off_the_path_says_so():
    sim = Sim(make_world())

    def hook(sim, key):
        sim.step(key)
        sim.s.mode, sim.s.x, sim.s.y = "dialogue", 3, 4   # a script walked him away
        return True

    sim.hook = hook
    r = make(sim).walk_to(4, 0)
    assert r["reason"] == "dialogue"
    assert "no text on screen" in r["hint"] and "moved you off the planned path" in r["hint"]
    assert "(0, 0)" in r["hint"] and "(3, 4)" in r["hint"]


def _intro_then_battle(sim, key, at_x=2, frames=100):
    """A wild battle starts on (at_x, *): the screen is script-locked ("unknown") for `frames`, then it reads battle."""
    sim.step(key)
    if sim.s.x == at_x:
        sim.s.mode = "unknown"
        start = sim.advances

        def later(s):
            if s.advances - start >= frames:
                s.s.mode = "battle"
        sim.after_advance = later
    return True


def test_battle_intro_longer_than_the_lock_wait_is_a_battle():
    sim = Sim(make_world())
    sim.hook = _intro_then_battle
    r = make(sim).walk_to(5, 0)
    assert r["status"] == "interrupted" and r["reason"] == "battle"
    assert r["state_summary"]["mode"] == "battle" and sim.presses == ["Right"] * 2


def test_heal_walk_meeting_a_wild_battle_is_interrupted_battle():
    from types import SimpleNamespace as NS
    sim = Sim(make_world(), pos=(0, 3))
    sim.hook = _intro_then_battle
    ex = make(sim)
    ex._nav = lambda: NS(places=[{"kind": "pokemon_center", "map": "0.0", "town": "T",
                                  "object": {"x": 5, "y": 0, "local_id": 1}}])
    r = ex.heal_at_center()
    assert r["status"] == "interrupted" and r["reason"] == "battle"
    assert r["state_summary"]["mode"] == "battle" and r["healed"] is False


def _landing_battle(at, lock_after=10, battle_after=110):
    """tides-04 e000848: the step onto `at` reads overworld when the press returns; the encounter locks the field
    `lock_after` frames later (a textless "dialogue"), and the battle shows `battle_after` frames after the step."""
    def hook(sim, key):
        sim.step(key)
        if (sim.s.x, sim.s.y) == at:
            start = sim.advances

            def later(s):
                if s.advances - start >= battle_after:
                    s.s.mode = "battle"
                elif s.advances - start >= lock_after:
                    s.s.mode = "dialogue"
            sim.after_advance = later
        return True
    return hook


def test_reached_on_grass_waits_for_a_battle_the_last_step_started():
    sim = Sim(make_world(behaviours={(3, 0): B.MB_TALL_GRASS}))
    sim.hook = _landing_battle((3, 0))
    r = make(sim).walk_to(3, 0, avoid_grass=False)
    assert r["status"] == "interrupted" and r["reason"] == "battle"
    assert r["state_summary"]["mode"] == "battle" and "done/reached" in r["hint"]
    assert sim.presses == ["Right"] * 3


def test_reached_on_grass_without_a_battle_waits_only_the_step_settle():
    sim = Sim(make_world(behaviours={(3, 0): B.MB_TALL_GRASS}))
    r = make(sim).walk_to(3, 0, avoid_grass=False)
    assert r["status"] == "done" and r["reason"] == "reached" and sim.advances == 3 * LAND_WAIT + 20


def test_a_stop_off_encounter_tiles_adds_no_wait():
    sim = Sim(make_world())
    r = make(sim).walk_to(3, 0)
    assert r["status"] == "done" and sim.advances == 3 * LAND_WAIT     # only each press's landing wait


def test_called_while_a_battle_starts_is_interrupted_battle():
    """tides-04 e000853: travel_to 120 frames after the stop found mode unknown and said failed/not_in_overworld."""
    sim = Sim(make_world())
    sim.s.mode = "unknown"
    sim.after_advance = lambda s: setattr(s.s, "mode", "battle") if s.advances >= 30 else None
    r = make(sim).walk_to(3, 0)
    assert r["status"] == "interrupted" and r["reason"] == "battle" and r["steps"] == 0
    assert r["state_summary"]["mode"] == "battle" and sim.presses == []


def test_called_in_a_dialogue_is_not_in_overworld_naming_it():
    sim = Sim(make_world())
    sim.s.mode, sim.s.text = "dialogue", "Hello there!"
    r = make(sim).walk_to(3, 0)
    assert r["status"] == "failed" and r["reason"] == "not_in_overworld" and "Hello there!" in r["hint"]
    assert sim.advances == 0 and sim.presses == []


def test_turn_retry_counts_once():
    sim = Sim(make_world(), facing="down")
    seen = []

    def hook(sim, key):
        if not seen:  # first press only turns
            seen.append(1)
            sim.s.facing = key.lower()
            return True
        return False

    sim.hook = hook
    r = make(sim).walk_to(2, 0)
    assert r["status"] == "done" and r["steps"] == 3  # 1 wasted turn + 2 moves
    assert sim.presses == ["Right"] * 3


def test_stuck_after_three_replans():
    sim = Sim(make_world(), pos=(3, 3))
    sim.hook = lambda sim, key: True  # never moves, never turns
    r = make(sim).walk_to(4, 4)
    assert r["status"] == "failed" and r["reason"] == "stuck"
    assert r["steps"] == 6            # each way is pressed twice (once more for a lost press) before it counts blocked


def test_a_press_that_moves_two_tiles_stops_the_walk_as_overshot():
    """Replaces D-028's acceptance of two tiles per press: the second tile was never checked for sight or encounters."""
    sim = Sim(make_world())
    sim.hook = lambda sim, key: (sim.step(key, 2), True)[1]
    r = make(sim).walk_to(4, 0)
    assert r["status"] == "interrupted" and r["reason"] == "overshot" and r["steps"] == 1
    assert (sim.s.x, sim.s.y) == (2, 0) and "(1, 0)" in r["hint"]


def test_overshoot_off_path_replans():
    sim = Sim(make_world(), pos=(0, 2))
    sent = []

    def hook(sim, key):
        if not sent:  # first press slides one tile sideways off the path
            sent.append(1)
            sim.s.facing = "right"
            sim.s.x, sim.s.y = 0, 3
            return True
        return False

    sim.hook = hook
    r = make(sim).walk_to(3, 2)
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (3, 2)


def test_current_pushing_off_the_path_stops_instead_of_replanning_forever():
    """Each step onto the current throws the surfer back east, off the path: three such re-plans end the walk with a
    clear reason, not 200 presses and step_budget."""
    sim = Sim(make_world({(x, 2): B.MB_WESTWARD_CURRENT for x in (3, 4, 5)}), pos=(6, 2))

    def hook(sim, key):
        sim.step(key)
        if B.current_dir(sim.world.behavior(sim.s.x, sim.s.y)):
            sim.s.x = 7
        return True

    sim.hook = hook
    r = make(sim).walk_to(0, 2, swim=True)
    assert r["status"] == "failed" and r["reason"] == "current_drift" and "current" in r["hint"]
    assert r["steps"] <= 6


def _carrying(sim, carry):
    """`carry(sim)` after each tile-long wait (TILE_FRAMES): the current moves the surfer on once the presses are done."""
    plain = sim.advance

    def advance(n):
        plain(n)
        if n == TILE_FRAMES:
            carry(sim)
    sim.advance = advance
    return sim


def _carry_west(sim):
    if B.current_dir(sim.world.behavior(sim.s.x, sim.s.y)):
        sim.s.x -= 1


def test_a_walk_that_ends_on_a_current_waits_for_the_ride_before_judging_the_goal():
    """Follow-up item 3 (live B fault C): reached at (79,7) on a current while the current still carried the player."""
    sim = Sim(make_world({(x, 2): B.MB_WESTWARD_CURRENT for x in (1, 2, 3, 4)}), pos=(6, 2))
    _carrying(sim, _carry_west)
    r = make(sim).walk_to(4, 2, swim=True)
    assert (sim.s.x, sim.s.y) == (0, 2) and r["status"] == "interrupted" and r["reason"] == "carried", r
    assert "(4, 2)" in r["hint"] and "(0, 2)" in r["hint"]
    sim = Sim(make_world({(x, 2): B.MB_WESTWARD_CURRENT for x in (1, 2, 3, 4)}), pos=(6, 2))
    _carrying(sim, _carry_west)
    r = make(sim).walk_to(0, 2, swim=True)           # carried onto the goal itself: reached, at the settled tile
    assert (r["status"], r["reason"]) == ("done", "reached") and (sim.s.x, sim.s.y) == (0, 2), r


def test_a_current_that_never_lets_go_is_an_honest_still_moving():
    sim = Sim(make_world({(x, 2): B.MB_WESTWARD_CURRENT for x in range(0, 6)}), pos=(7, 2))
    r = make(sim).walk_to(5, 2, swim=True)
    assert (r["status"], r["reason"]) == ("done", "reached"), r       # stable on the current (a blocked push): judged

    def endless(sim):
        if B.current_dir(sim.world.behavior(sim.s.x, sim.s.y)):
            sim.s.x = 5 if sim.s.x == 0 else sim.s.x - 1      # a loop the bound must end
    sim = Sim(make_world({(x, 2): B.MB_WESTWARD_CURRENT for x in range(0, 6)}), pos=(7, 2))
    _carrying(sim, endless)
    r = make(sim).walk_to(5, 2, swim=True)
    assert (r["status"], r["reason"]) == ("interrupted", "still_moving") and "current" in r["hint"], r


def _crossing(locks, then, lock_mode="dialogue"):
    """Carries west; leaving (1, 2) crosses the map edge to map 0.1 at (6, 4), a calm tile. The field reads locked
    (`lock_mode`, no text) for `locks` tile-long reads, then `then(sim)` (item 317)."""
    left = [locks]

    def carry(sim):
        if sim.s.mode != "overworld":
            left[0] -= 1
            if left[0] <= 0:
                then(sim)
        elif B.current_dir(sim.world.behavior(sim.s.x, sim.s.y)):
            if sim.s.x == 1:
                sim.s.map_num, sim.s.x, sim.s.y, sim.s.mode = 1, 6, 4, lock_mode
            else:
                sim.s.x -= 1
    carry.left = left
    return carry


def _cross_walk(carry):
    sim = Sim(make_world({(x, 2): B.MB_WESTWARD_CURRENT for x in (1, 2, 3, 4)}), pos=(6, 2))
    _carrying(sim, carry)
    return sim, make(sim).walk_to(4, 2, swim=True)


def test_a_current_that_crosses_a_map_edge_is_still_the_ride():
    """Item 317: the field reads locked with no message while the carry loads the next map; that is the ride, not a
    script lock: the walk is judged on the settled tile of the new map."""
    sim, r = _cross_walk(_crossing(2, lambda sim: setattr(sim.s, "mode", "overworld")))
    assert (sim.s.map_num, sim.s.x, sim.s.y) == (1, 6, 4)
    assert (r["status"], r["reason"]) == ("interrupted", "carried") and "map 0.1" in r["hint"], r


def test_a_silent_lock_that_never_clears_after_a_carry_is_still_moving():
    from pipeline.exec.executor import CARRY_READS
    carry = _crossing(10 ** 6, lambda sim: None)
    sim, r = _cross_walk(carry)
    assert (r["status"], r["reason"]) == ("interrupted", "still_moving") and "current" in r["hint"] \
        and "a script" in r["hint"], r
    assert 0 < 10 ** 6 - carry.left[0] <= CARRY_READS                    # the locked reads stay within the bound


def test_a_lock_after_a_carry_that_ends_in_text_is_dialogue():
    sim, r = _cross_walk(_crossing(2, lambda sim: setattr(sim.s, "text", "Ahoy!")))
    assert (r["status"], r["reason"], r["hint"]) == ("interrupted", "dialogue", "Ahoy!"), r


def test_a_crossing_that_ends_in_a_battle_is_battle():
    sim, r = _cross_walk(_crossing(1, lambda sim: setattr(sim.s, "mode", "battle")))
    assert (r["status"], r["reason"]) == ("interrupted", "battle"), r


def test_a_script_lock_after_a_carry_names_the_tile_and_the_current():
    """A battle transition's read (mode unknown) ends the ride as before; one that never becomes a battle is a
    script_lock, whose hint is never None."""
    sim, r = _cross_walk(_crossing(10 ** 6, lambda sim: None, lock_mode="unknown"))
    assert (r["status"], r["reason"]) == ("interrupted", "script_lock"), r
    assert r["hint"] and "(6, 4)" in r["hint"] and "current" in r["hint"], r


def test_fainted_interrupts():
    sim = Sim(make_world(), party=(5, 8))

    def hook(sim, key):
        sim.step(key)
        sim.s.party[0].hp = 0
        return True

    sim.hook = hook
    r = make(sim).walk_to(4, 0)
    assert r["status"] == "interrupted" and r["reason"] == "fainted" and r["steps"] == 1


def test_step_budget():
    sim = Sim(make_world())
    r = make(sim).walk_to(7, 0, max_steps=3)
    assert r["status"] == "interrupted" and r["reason"] == "step_budget" and r["steps"] == 3


def test_arrow_warp_presses_direction():
    world = make_world({(2, 0): B.MB_NORTH_ARROW_WARP}, cells={(2, 0): (0, 0)})
    sim = Sim(world, pos=(2, 2))

    def hook(sim, key):
        sim.step(key)
        if (sim.s.x, sim.s.y) == (2, 0) and len(sim.presses) == 3:
            sim.s.map_num = 7
        return True

    sim.hook = hook
    r = make(sim).walk_to(2, 0)
    assert sim.presses == ["Up", "Up", "Up"]
    assert r["status"] == "done" and "0.7" in r["hint"]


def _doormat_sim(pos, facing):
    """(3,5) is a warp event and MB_SOUTH_ARROW_WARP: Down on it leaves the map; the first press only turns."""
    world = make_world({(3, 5): B.MB_SOUTH_ARROW_WARP}, warps=[Warp(3, 5, 0, 0, 1, 5)])
    sim = Sim(world, pos=pos, facing=facing)

    def hook(sim, key):
        if len(sim.presses) == 1:
            sim.s.facing = key.lower()
        elif key == "Down" and (sim.s.x, sim.s.y) == (3, 5):
            sim.s.map_group, sim.s.map_num = 1, 5
        else:
            sim.step(key)
        return True

    sim.hook = hook
    return sim


def test_first_press_from_a_doormat_that_only_turns_never_presses_the_arrow():
    sim = _doormat_sim((3, 5), "up")
    r = make(sim).walk_to(1, 5)
    assert "Down" not in sim.presses and r["status"] == "done" and (sim.s.map_group, sim.s.map_num) == (0, 0)


def test_goal_doormat_with_a_warp_event_still_gets_its_arrow():
    sim = _doormat_sim((1, 5), "right")
    r = make(sim).walk_to(3, 5)
    assert sim.presses[-1] == "Down" and r["status"] == "done"


def test_goal_result_shape():
    s = GameState(frame=1, mode="overworld", map_group=0, map_num=0, x=1, y=2)
    r = goal_result("done", {"type": "walk_to"}, "reached", 4, s, hint="h")
    assert r["state_summary"] == s.summary() and r["steps"] == 4 and r["hint"] == "h"
    assert "hint" not in goal_result("done", {}, "r", 0, s)


def _delayed_warp_sim(delay_reads, goal_warp=True):
    warps = [Warp(2, 0, 0, 0, 1, 5)]
    sim = Sim(make_world(warps=warps))
    state = {"reads": None}

    def hook(sim, key):
        sim.step(key)
        if (sim.s.x, sim.s.y) == (2, 0):
            state["reads"] = 0
        return True

    base_read = sim.read

    def read(c, p):
        if state["reads"] is not None:
            state["reads"] += 1
            if state["reads"] == delay_reads:
                sim.s.map_group, sim.s.map_num, sim.s.x, sim.s.y = 1, 5, 8, 3
        return base_read(c, p)

    sim.hook = hook
    sim.read = read
    return sim


def test_warp_tile_waits_for_delayed_map_change():
    sim = _delayed_warp_sim(6)
    ex = Executor(sim, NO_SYMBOLS, None, reader=sim.read)
    ex.world_cache = FakeCache(sim.world)
    r = ex.walk_to(2, 0)
    assert r["status"] == "done" and "1.5" in r["hint"]
    assert r["state_summary"]["map"] == [1, 5]


def test_non_goal_warp_tile_is_walked_around():
    sim = _delayed_warp_sim(4)
    ex = Executor(sim, NO_SYMBOLS, None, reader=sim.read)
    ex.world_cache = FakeCache(sim.world)
    r = ex.walk_to(5, 0)
    assert r["status"] == "done" and r["state_summary"]["map"] == [0, 0]
    assert "Down" in sim.presses and (sim.s.x, sim.s.y) == (5, 0)


def test_battle_goals_delegate_to_the_battle_actor():
    class FakeActor:
        def battle_turn(self, a): return {"turn": a}
        def catch(self, b): return {"catch": b}

    ex = Executor(object(), object(), object(), battle=FakeActor())
    assert ex.battle_turn({"move": 1}) == {"turn": {"move": 1}}
    assert ex.catch("Poké Ball") == {"catch": "Poké Ball"}


def test_walk_to_swims_when_the_player_is_surfing():
    """A surfer calling walk_to without swim must still plan over water; a walker stays blocked by it (#16)."""
    water = {(x, 2): B.MB_OCEAN_WATER for x in range(1, 5)}
    sim = Sim(make_world(water), pos=(1, 2))
    ex = make(sim)
    ex._is_surfing = lambda s: True
    r = ex.walk_to(4, 2)
    assert r["status"] == "done" and sim.presses == ["Right"] * 3

    for surfing in (False, None):  # walking, or the flag cannot be read: water stays blocked as before
        sim = Sim(make_world(water), pos=(0, 2))
        ex = make(sim)
        ex._is_surfing = lambda s, v=surfing: v
        r = ex.walk_to(4, 2)
        assert r["status"] == "failed" and r["reason"] == "unreachable" and sim.presses == []



def _underwater(pos=(0, 2)):
    """An underwater map (MAP_TYPE_UNDERWATER) with a row of seaweed: one floor, as the graph builds it."""
    world = make_world({(x, 2): B.MB_SEAWEED for x in range(1, 5)})
    world.map.map_type = 5
    return Sim(world, pos=pos)


def test_walk_to_underwater_walks_over_seaweed_by_the_map_type_and_says_the_bit_is_unverified():
    sim = _underwater()
    ex = make(sim)
    ex._is_surfing = lambda s: False        # the surf bit reads clear underwater
    r = ex.walk_to(4, 2)
    assert r["status"] == "done" and sim.presses == ["Right"] * 4, r
    assert "map type" in r["underwater_bit_unverified"]


def test_unused_seaweed_on_an_underwater_walk_stops_with_encounter_at_risk():
    sim = _underwater()
    ex = make(sim)
    ex._is_surfing = lambda s: False
    ex.encounter_check = lambda st, confirm, method="land": (
        "encounter_at_risk: no balls" if method == "water" and not confirm else None)
    r = ex.walk_to(4, 2)
    assert r["reason"] == "encounter_at_risk" and r["hint"] == "no balls" and sim.presses == []
    assert ex.walk_to(4, 2, confirm=True)["status"] == "done"
    sim = _underwater()
    ex = make(sim)
    ex._is_surfing = lambda s: False
    ex.encounter_check = lambda st, confirm, method="land": "encounter_at_risk: no balls" if method == "water" else None
    r = ex.step("right")
    assert r["reason"] == "encounter_at_risk" and sim.presses == []


def test_the_underwater_bit_is_read_when_the_profile_names_it_else_the_map_type_unverified():
    from types import SimpleNamespace as NS

    from pipeline.exec.field import FieldMixin
    world = make_world()
    sym = {"gPlayerAvatar": NS(addr=0x100)}

    def ex(layout, flags):
        return NS(profile=NS(symbols=sym, layouts={"PlayerAvatar": layout}), client=NS(read=lambda a, n: bytes([flags])))
    assert FieldMixin._is_underwater(ex({"flags_off": 0, "underwater_bit": 0x10}, 0x30), None, world) == (True, False)
    assert FieldMixin._is_underwater(ex({"flags_off": 0, "underwater_bit": 0x10}, 0x21), None, world) == (False, False)
    assert FieldMixin._is_underwater(ex({"flags_off": 0}, 0x30), None, world) == (False, True)
    world.map.map_type = 5
    assert FieldMixin._is_underwater(ex({"flags_off": 0}, 0x21), None, world) == (True, True)


def test_the_mach_bike_state_is_read_only_when_the_profile_names_its_bit_and_speed_field():
    """D-207: gPlayerAvatar +0 flags (1.9.3 PLAYER_AVATAR_FLAG_MACH_BIKE 0x02) and +0x0A bikeFrameCounter are a prior
    until measured on the ROM: unmeasured, the state is None (never guessed)."""
    from types import SimpleNamespace as NS

    from pipeline.exec.field import FieldMixin
    mem = {0x100: 0x23, 0x10A: 2}

    def ex(layout):
        return NS(profile=NS(symbols={"gPlayerAvatar": NS(addr=0x100)}, layouts={"PlayerAvatar": layout}),
                  client=NS(read=lambda a, n: bytes([mem[a]])))
    lay = {"flags_off": 0, "mach_bike_bit": 0x02, "bike_frame_counter_off": 0x0A}
    assert FieldMixin._bike_state(ex(lay)) == {"mach": True, "frame_counter": 2}
    mem[0x100] = 0x21
    assert FieldMixin._bike_state(ex(lay)) == {"mach": False, "frame_counter": 2}
    assert FieldMixin._bike_state(ex({"flags_off": 0, "mach_bike_bit": 0x02})) is None
    assert FieldMixin._bike_state(ex({"flags_off": 0, "surf_bit": 8})) is None


def test_a_walk_battle_is_on_water_when_surfing_or_underwater():
    """Review of c22382d0: a seaweed battle met walking underwater is a water encounter (the surf bit reads clear)."""
    for surfing, map_type, want in ((True, 0, True), (False, 5, True), (False, 0, False), (None, 5, True),
                                    (None, 0, None)):
        world = make_world()
        world.map.map_type = map_type
        ex = make(Sim(world))
        ex._is_surfing = lambda s, v=surfing: v
        assert ex._on_water() is want, (surfing, map_type)


def _turning(sim, key):
    """A press facing another way only turns (the live game's first tap of a new direction)."""
    if sim.s.facing != key.lower():
        sim.s.facing = key.lower()
        return True
    return False


def test_step_counts_tiles_not_presses():
    """Items 195, 224, 298: a turn is not a step."""
    sim = Sim(make_world(), facing="left")
    sim.hook = _turning
    r = make(sim).step("right", 3)
    assert r["status"] == "done" and r["reason"] == "stepped"
    assert r["steps"] == 3 and r["presses"] == 4 and (sim.s.x, sim.s.y) == (3, 0)


def test_step_into_a_wall_is_blocked_after_the_tiles_it_moved():
    sim = Sim(make_world(), facing="right", walls={(2, 0)})
    r = make(sim).step("right", 3)
    assert r["status"] == "failed" and r["reason"] == "blocked" and r["steps"] == 1
    assert r["blocked"] == [1, 0, "right"] and (sim.s.x, sim.s.y) == (1, 0)


def test_step_stops_on_a_wild_battle():
    sim = Sim(make_world(), facing="right")

    def hook(sim, key):
        sim.step(key)
        if sim.s.x == 2:
            sim.s.mode = "battle"
        return True

    sim.hook = hook
    r = make(sim).step("right", 4)
    assert r["status"] == "interrupted" and r["reason"] == "battle" and r["steps"] == 2 and r["presses"] == 2


def test_step_refuses_a_bad_count_or_direction_pressing_nothing():
    for args in (("right", 0), ("right", 21), ("north", 1)):
        sim = Sim(make_world())
        r = make(sim).step(*args)
        assert r["status"] == "failed" and r["reason"] in ("bad_count", "bad_direction") and sim.presses == []


def test_step_stops_before_a_warp_it_was_not_asked_to_take():
    sim = Sim(make_world(warps=[Warp(2, 0, 0, 0, 1, 5)]), facing="right")
    r = make(sim).step("right", 3)
    assert r["status"] == "interrupted" and r["reason"] == "warp_ahead" and r["steps"] == 1
    assert (sim.s.x, sim.s.y) == (1, 0) and "walk_to(2, 0)" in r["hint"]


def test_step_over_a_ledge_says_it_moved_two_tiles():
    sim = Sim(make_world(behaviours={(1, 0): B.MB_JUMP_EAST}), facing="right")
    sim.hook = lambda sim, key: (sim.step(key, 2), True)[1]
    r = make(sim).step("right")
    assert r["status"] == "interrupted" and r["reason"] == "overshot" and r["steps"] == 2
    assert r["moved"] == {"from": [0, 0], "to": [2, 0]}


def test_step_stops_before_unused_grass_at_risk_and_before_a_trainers_sight():
    sim = Sim(make_world(behaviours={(1, 0): B.MB_TALL_GRASS}), facing="right")
    ex = make(sim)
    ex.encounter_check = lambda st, confirm, method="land": None if confirm else "encounter_at_risk: the lead is hurt"
    r = ex.step("right", confirm=False)
    assert r["reason"] == "encounter_at_risk" and r["hint"] == "the lead is hurt" and sim.presses == []
    assert ex.step("right", confirm=True)["status"] == "done"
    ex._watchers = lambda s, w: [{"tiles": {(2, 0)}, "at": [4, 0], "trainer": "Hiker Ed", "team": ["Geodude Lv9"],
                                  "items": ["Potion"]}]
    r = ex.step("right")
    assert r["reason"] == "trainer_ahead" and "Hiker Ed" in r["hint"] and sim.presses == ["Right"]
    assert r["trainers"]["on_path"][0]["items"] == ["Potion"]
    assert ex.step("right", fight_trainers=True)["status"] == "done" and sim.s.x == 2



# -- Task 21 review: every tile a press can carry the player to, and a slide's end
HIKER = [{"tiles": {(2, 0)}, "at": [4, 0], "trainer": "Hiker Ed", "team": ["Geodude Lv9"]}]


def test_step_stops_before_a_ledge_whose_landing_a_trainer_sees():
    sim = Sim(make_world(behaviours={(1, 0): B.MB_JUMP_EAST}), facing="right")
    ex = make(sim)
    ex._watchers = lambda s, w: HIKER
    r = ex.step("right")
    assert r["reason"] == "trainer_ahead" and sim.presses == [] and "(2, 0)" in r["hint"]


def test_step_stops_before_a_ledge_landing_in_unused_grass_at_risk():
    sim = Sim(make_world(behaviours={(1, 0): B.MB_JUMP_EAST, (2, 0): B.MB_TALL_GRASS}), facing="right")
    ex = make(sim)
    ex.encounter_check = lambda st, confirm, method="land": "encounter_at_risk: no balls"
    r = ex.step("right")
    assert r["reason"] == "encounter_at_risk" and sim.presses == []


def test_step_never_takes_a_warp_at_the_end_of_a_ledge_or_an_ice_slide():
    for behaviours in ({(1, 0): B.MB_JUMP_EAST}, {(1, 0): B.MB_ICE}):
        sim = Sim(make_world(behaviours=behaviours, warps=[Warp(2, 0, 0, 0, 1, 5)]), facing="right")
        r = make(sim).step("right")
        assert r["reason"] == "warp_ahead" and sim.presses == [] and "walk_to(2, 0)" in r["hint"]


def test_step_stops_on_an_arrow_warp_it_would_take():
    sim = Sim(make_world(behaviours={(0, 0): B.MB_EAST_ARROW_WARP}, warps=[Warp(0, 0, 0, 0, 1, 5)]), facing="right")
    r = make(sim).step("right")
    assert r["reason"] == "warp_ahead" and "this press" in r["hint"] and sim.presses == []


def test_step_waits_for_an_ice_slide_to_end():
    sim = Sim(make_world(behaviours={(1, 0): B.MB_ICE, (2, 0): B.MB_ICE}), facing="right")

    def slide(sim):
        if 0 < sim.s.x < 3:
            sim.s.x += 1
    sim.after_advance = slide            # the first read lands mid-slide on (1, 0)
    r = make(sim).step("right")
    assert r["reason"] == "overshot" and r["moved"]["to"] == [3, 0] and r["steps"] == 3


def test_step_reports_a_map_change_and_a_dialogue_it_started():
    sim = Sim(make_world(), facing="right")

    def enter(sim, key):
        sim.s.map_num, sim.s.x, sim.s.y = 4, 5, 5
        return True
    sim.hook = enter
    r = make(sim).step("right", 2)
    assert r["reason"] == "map_changed" and "4" in r["hint"] and sim.presses == ["Right"]
    sim = Sim(make_world(), facing="right")

    def talk(sim, key):
        sim.step(key)
        sim.s.mode, sim.s.text = "dialogue", "Wait up!"
        return True
    sim.hook = talk
    r = make(sim).step("right", 3)
    assert r["reason"] == "dialogue" and "Wait up!" in r["hint"] and r["steps"] == 1


def test_step_says_still_moving_when_a_slide_never_settles():
    sim = Sim(make_world(behaviours={(x, 0): B.MB_ICE for x in range(1, 7)}), facing="right")

    def creep(sim):
        sim.s.x += 1                     # each read finds the player a tile further on
    sim.after_advance = creep
    r = make(sim).step("right")
    assert r["status"] == "interrupted" and r["reason"] == "still_moving" and r["moved"]["to"] == [sim.s.x, 0]


def test_step_slide_chain_stops_before_the_wall_that_ends_it():
    sim = Sim(make_world(behaviours={(1, 0): B.MB_ICE}, cells={(2, 0): (1, 0)}, warps=[Warp(2, 0, 0, 0, 1, 5)]),
              facing="right")
    ex = make(sim)
    ex._watchers = lambda s, w: HIKER                                    # sees only the wall tile (2, 0)
    r = ex.step("right")
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (1, 0)


def test_step_looks_again_for_trainers_before_its_second_press():
    sim = Sim(make_world(), facing="left")
    sim.hook = _turning
    ex = make(sim)
    turned = [{**HIKER[0], "tiles": {(1, 0)}}]
    ex._watchers = lambda s, w: turned if sim.presses else []  # the hiker turned while the first press only turned
    r = ex.step("right")
    assert r["reason"] == "trainer_ahead" and sim.presses == ["Right"] and (sim.s.x, sim.s.y) == (0, 0)


# -- room_objects: the map's templates joined with the live objects (audit r6 #11, r1 #20; items 161, 165, 190, 226)
def _room(flags=b"", live=None):
    from pipeline.world.mapdata import ObjectEvent
    from pipeline.world.rom_image import RomImage
    world = make_world()

    def t(lid, x, y, flag=0, ttype=0, rng=0, mt=0):
        return ObjectEvent(local_id=lid, graphics_id=7, x=x, y=y, elevation=0, script=0x08000000, flag_id=flag,
                           movement_type=mt, trainer_type=ttype, trainer_range=rng)
    # shipyard 1F as seen live: four templates, one of them (the sailor at 5,5) live
    world.map.objects = [t(1, 5, 5, ttype=1, rng=3, mt=8), t(2, 1, 1, flag=40), t(3, 2, 4), t(4, 6, 2)]
    sim = Sim(world)
    sim.s.flags = flags
    sim.s.objects = [Obj(1, 5, 4, 0, 7, False), Obj(0xFE, 0, 1, 0, 9, True)] if live is None else live
    ex = make(sim)
    ex.rom = RomImage.from_bytes(bytes([0x5C, 0x00, 0x3E, 0x01]) + bytes(60))   # trainerbattle 0, trainer 318
    ex._trainers = {318: {"id": 318, "class_name": "Sailor", "name": "Dock", "party": []}}
    ex._script_events = [
        {"type": "item_ball", "map": "0.0", "object_id": 2, "source": "object", "item_name": "Potion"},
        {"type": "gift_item", "map": "0.0", "object_id": 3, "source": "object", "item_name": "Ether"},
        {"type": "gift_mon", "map": "0.0", "object_id": 3, "source": "object", "species_name": "Lotad", "flag": 41},
        {"type": "item_ball", "map": "9.9", "object_id": 4, "source": "object", "item_name": "Elixir"}]
    return sim, ex


def test_room_objects_lists_every_template_with_its_kind():
    import json
    sim, ex = _room(bytes(400))
    rows = ex.room_objects(sim.read(None, None))
    assert rows == [
        {"id": 1, "at": [5, 4], "live": True, "kind": "trainer", "trainer": "Sailor Dock", "beaten": False,
         "sight": 3, "can_face": ["down"]},
        {"id": 2, "at": [1, 1], "live": False, "spawned": False, "kind": "item", "item": "Potion", "taken": None},   # event has no flag
        {"id": 3, "at": [2, 4], "live": False, "spawned": False, "kind": "gift", "species": "Lotad", "taken": False},
        {"id": 4, "at": [6, 2], "live": False, "spawned": False, "kind": "npc"}]      # another map's item ball is not this one
    assert all(len(json.dumps(r)) <= 160 for r in rows)


def test_room_objects_item_giving_npc_is_gift_item_not_gift():
    sim, ex = _room(bytes(400))
    ex._script_events = [{"type": "gift_item", "map": "0.0", "object_id": 3, "source": "object",
                          "item_name": "TM Surf", "flag": 41}]            # an NPC giving a TM: no Pokemon in the event
    row = next(r for r in ex.room_objects(sim.read(None, None)) if r["id"] == 3)
    assert row["kind"] == "gift_item" and row["item"] == "TM Surf" and row["taken"] is False and "species" not in row
    flags = bytearray(400)
    flags[41 // 8] |= 1 << (41 % 8)
    sim, ex = _room(bytes(flags))                                          # the TM was received: taken
    ex._script_events = [{"type": "gift_item", "map": "0.0", "object_id": 3, "source": "object",
                          "item_name": "TM Surf", "flag": 41}]
    assert next(r for r in ex.room_objects(sim.read(None, None)) if r["id"] == 3)["taken"] is True


def test_room_objects_beaten_trainer_hidden_template_and_untemplated_live_object():
    flags = bytearray(400)
    for n in (0x500 + 318, 40, 41):
        flags[n // 8] |= 1 << (n % 8)
    sim, ex = _room(bytes(flags), live=[Obj(9, 3, 3, 0, 7, False)])
    rows = ex.room_objects(sim.read(None, None))
    assert rows[0]["beaten"] is True and rows[0]["live"] is False
    assert 2 not in [r["id"] for r in rows]                              # the taken item ball's flag hides it
    assert rows[1]["taken"] is True                    # the gift was received: its NPC stays, its event flag is set
    assert rows[-1] == {"id": 9, "at": [3, 3], "live": True, "kind": "unknown"}


def test_room_objects_beaten_unknown_without_flags():
    sim, ex = _room()                                                    # flags unread: beaten is not guessed
    rows = ex.room_objects(sim.read(None, None))
    assert rows[0]["beaten"] is None and rows[0]["beaten_unknown"] == "no flags"
    assert rows[1]["taken"] is None


def _branching_room(tids, flags_len=400, set_flags=()):
    """Object 1's script does not start with trainerbattle (it branches on the starter): its events name `tids`."""
    from pipeline.world.rom_image import RomImage
    sim, ex = _room()
    ex.rom = RomImage.from_bytes(bytes(64))
    ex._trainers = {i: {"id": i, "class_name": "Pkmn Trainer", "name": n, "party": []}
                    for i, n in ((10, "Brendan"), (11, "May"), (12, "Brendan"), (318, "Zed"))}
    ex._script_events = [{"type": "trainer_battle", "map": "0.0", "object_id": 1, "source": "object", "trainer": t}
                         for t in tids]
    flags = bytearray(flags_len)
    for n in set_flags:
        flags[(0x500 + n) // 8] |= 1 << ((0x500 + n) % 8)
    sim.s.flags = bytes(flags)
    return ex.room_objects(sim.read(None, None))[0]


def test_room_objects_branching_script_names_every_trainer_it_can_fight():
    row = _branching_room([10, 11])
    assert row["kind"] == "trainer" and row["trainer"] == "Pkmn Trainer Brendan / Pkmn Trainer May"
    assert row["beaten"] is False and "beaten_unknown" not in row
    # the same trainer twice (two events) and the same name for two ids list once
    assert _branching_room([10, 10, 12])["trainer"] == "Pkmn Trainer Brendan"
    assert _branching_room([10])["trainer"] == "Pkmn Trainer Brendan"


def test_room_objects_branching_script_beaten_rules():
    assert _branching_room([10, 11], set_flags=[11])["beaten"] is True       # any one beaten
    assert _branching_room([10, 11], set_flags=[10, 11])["beaten"] is True
    # flags read to 164 bytes: trainer 10's flag is readable, trainer 318's lies past them (unknown)
    row = _branching_room([10, 318], flags_len=164)
    assert row["beaten"] is None and row["beaten_unknown"] and row["trainer"] == "Pkmn Trainer Brendan / Pkmn Trainer Zed"
    row = _branching_room([10, 318], flags_len=164, set_flags=[10])
    assert row["beaten"] is True and "beaten_unknown" not in row           # one beaten wins over one unreadable
    row = _branching_room([10, 11], flags_len=0)                           # nothing read: unknown, never false
    assert row["beaten"] is None and row["beaten_unknown"] == "no flags"


def test_room_objects_without_events_data_is_unknown_not_npc():
    sim, ex = _room(bytes(400))
    ex._script_events = []
    rows = ex.room_objects(sim.read(None, None))
    assert [r["kind"] for r in rows] == ["trainer", "unknown", "unknown", "unknown"]


def test_room_objects_spawned_false_only_on_unspawned_templates_at_their_map_tile():
    sim, ex = _room(bytes(400), live=[])                                 # nothing spawned: the sailor too
    row = ex.room_objects(sim.read(None, None))[0]
    assert row["at"] == [5, 5] and row["live"] is False and row["spawned"] is False
    sim, ex = _room(bytes(400))                                          # the sailor in RAM one tile up
    row = ex.room_objects(sim.read(None, None))[0]
    assert row["live"] is True and row["at"] == [5, 4] and "spawned" not in row


def test_room_objects_wanders_only_on_ranged_movement_types():
    import dataclasses
    for live in (None, []):                                              # spawned and not spawned
        sim, ex = _room(bytes(400), live=live)
        objs = sim.world.map.objects
        objs[0] = dataclasses.replace(objs[0], movement_type=1)          # a trainer that looks around: turns only
        objs[1] = dataclasses.replace(objs[1], movement_type=0x2)        # MOVEMENT_TYPE_WANDER_AROUND
        objs[2] = dataclasses.replace(objs[2], movement_type=0x19)       # MOVEMENT_TYPE_WALK_UP_AND_DOWN
        rows = {r["id"]: r for r in ex.room_objects(sim.read(None, None))}
        assert rows[2]["wanders"] is True and rows[3]["wanders"] is True
        assert "wanders" not in rows[1] and "wanders" not in rows[4]     # turning trainer, still npc
    sim, ex = _room(bytes(400), live=[Obj(9, 3, 3, 0, 7, False)])       # a RAM object with no template
    row = ex.room_objects(sim.read(None, None))[-1]
    assert row["id"] == 9 and "wanders" not in row and "spawned" not in row


def test_the_walking_help_explains_spawned_and_wanders():
    from pipeline import guide
    text = str(guide.help_info("walking"))
    assert "spawned" in text and "wanders" in text


def test_the_walking_methods_stop_for_the_encounter_unless_a_caller_confirms():
    import inspect
    for f in (Executor.walk_to, Executor.travel_to, Executor.heal_at_center):
        assert inspect.signature(f).parameters["confirm"].default is False


# -- step triggers (Task 18)
from pipeline.exec.travel import GateView, Nav  # noqa: E402
from pipeline.world.graph import Graph  # noqa: E402

GOGGLES = 734


def _trig(at, kind="push_back", item=None, elevation=0, moves=True, message=True):
    return {"at": list(at), "elevation": elevation, "var": 0x4003, "value": 0, "script": "0x082898BD", "kind": kind,
            "kinds": [kind], "item": item,
            "branches": [{"when": [{"item": item, "held": False}] if item else [], "classes": [kind],
                          "moves_player": moves, "message": message}]}


def _with_triggers(sim, *recs, keys=None):
    ex = make(sim)
    nav = Nav(Graph(nodes=[], edges=[]))
    for r in recs:
        nav.triggers.setdefault("0.0", {}).setdefault(tuple(r["at"]), []).append(r)
    ex._travel_nav = nav
    ex._gate_view = lambda s: GateView(key_items=keys)
    ex._items_cache = {GOGGLES: {"id": GOGGLES, "name": "Go-Goggles"}}
    return ex


def _fence():
    """A wall down x=3 open at y=0 and y=5 only: round by y=5 is 10 steps longer than through (3,0)."""
    cells = {(3, y): (1, 0) for y in range(1, 5)}
    return Sim(make_world(cells=cells), facing="right", walls=set(cells))


def test_walk_without_triggers_json_says_nothing_of_triggers():
    sim = _fence()
    ex = make(sim)
    ex._nav = lambda: (_ for _ in ()).throw(FileNotFoundError("world_graph.json"))
    r = ex.walk_to(6, 0)
    assert r["status"] == "done" and r["steps"] == 6 and "triggers_on_path" not in r and "trigger" not in r


def test_walk_goes_round_a_push_back_without_its_item_and_through_it_with_it():
    sim = _fence()
    r = _with_triggers(sim, _trig((3, 0), item=GOGGLES), keys=set()).walk_to(6, 0)
    assert r["status"] == "done" and r["steps"] == 16 and "triggers_on_path" not in r
    sim = _fence()
    r = _with_triggers(sim, _trig((3, 0), item=GOGGLES), keys={GOGGLES}).walk_to(6, 0)
    assert r["status"] == "done" and r["steps"] == 6
    assert r["triggers_on_path"] == [{"at": [3, 0], "kind": "push_back", "item": "Go-Goggles", "what":
                                      "a step trigger at (3,0) pushes you back unless item Go-Goggles is in the bag; "
                                      "it runs only while variable 0x4003 is 0"}]


def test_walk_crosses_a_trigger_when_there_is_no_way_round_and_names_it():
    cells = {(3, y): (1, 0) for y in range(1, H)}
    sim = Sim(make_world(cells=cells), facing="right", walls=set(cells))
    r = _with_triggers(sim, _trig((3, 0), kind="map_change", moves=False)).walk_to(6, 0)
    assert r["status"] == "done" and r["steps"] == 6
    assert [t["at"] for t in r["triggers_on_path"]] == [[3, 0]]
    assert "changes the room's tiles" in r["triggers_on_path"][0]["what"]


def test_a_trigger_on_another_elevation_is_not_a_crossing():
    sim = Sim(make_world(), facing="right")
    r = _with_triggers(sim, _trig((2, 0), elevation=4)).walk_to(4, 0)
    assert r["status"] == "done" and r["steps"] == 4 and "triggers_on_path" not in r


def test_a_walk_stopped_by_dialogue_on_a_trigger_names_it():
    cells = {(3, y): (1, 0) for y in range(1, H)}
    sim = Sim(make_world(cells=cells), facing="right", walls=set(cells))

    def hook(sim, key):
        sim.step(key)
        if (sim.s.x, sim.s.y) == (3, 0):
            sim.s.mode, sim.s.text = "dialogue", "The sandstorm is vicious."
        return True
    sim.hook = hook
    r = _with_triggers(sim, _trig((3, 0), item=GOGGLES), keys=set()).walk_to(6, 0)
    assert (r["status"], r["reason"]) == ("interrupted", "dialogue")
    assert r["trigger"]["kind"] == "push_back" and r["trigger"]["at"] == [3, 0]
    assert "a step trigger at (3,0) pushes you back unless item Go-Goggles is in the bag" in r["hint"]


def test_a_walk_pushed_back_by_a_trigger_stops_and_does_not_try_again():
    cells = {(3, y): (1, 0) for y in range(1, H)}
    sim = Sim(make_world(cells=cells), facing="right", walls=set(cells))

    def hook(sim, key):
        sim.step(key)
        if (sim.s.x, sim.s.y) == (3, 0):
            sim.s.x = 1                 # the script walks the player back, with no message
        return True
    sim.hook = hook
    r = _with_triggers(sim, _trig((3, 0), message=False)).walk_to(6, 0)
    assert (r["status"], r["reason"]) == ("interrupted", "step_trigger")
    assert sim.presses == ["Right"] * 3 and r["trigger"]["at"] == [3, 0]
    assert "left you at (1, 0)" in r["hint"] and "pushes you back" in r["hint"]


def test_a_walk_pushed_back_to_where_it_pressed_stops_too():
    cells = {(3, y): (1, 0) for y in range(1, H)}
    sim = Sim(make_world(cells=cells), facing="right", walls=set(cells))

    def hook(sim, key):
        sim.step(key)
        if (sim.s.x, sim.s.y) == (3, 0):
            sim.s.x = 2
        return True
    sim.hook = hook
    r = _with_triggers(sim, _trig((3, 0), message=False)).walk_to(6, 0)
    assert r["reason"] == "step_trigger" and sim.presses == ["Right"] * 3


def test_step_pushed_back_by_a_trigger_is_not_blocked_and_presses_once():
    sim = Sim(make_world(), facing="right")

    def hook(sim, key):
        sim.step(key)
        if (sim.s.x, sim.s.y) == (1, 0):
            sim.s.x = 0
        return True
    sim.hook = hook
    r = _with_triggers(sim, _trig((1, 0), message=False)).step("right", 2)
    assert (r["status"], r["reason"]) == ("interrupted", "step_trigger") and r["presses"] == 1
    assert r["trigger"]["at"] == [1, 0] and r["triggers_on_path"][0]["at"] == [1, 0]


def test_step_into_a_wall_stays_blocked_with_triggers_elsewhere():
    sim = Sim(make_world(), facing="right", walls={(2, 0)})
    r = _with_triggers(sim, _trig((5, 5))).step("right", 3)
    assert r["status"] == "failed" and r["reason"] == "blocked" and r["blocked"] == [1, 0, "right"]


def test_a_bump_next_to_a_push_back_whose_item_is_held_stays_a_bump():
    sim = Sim(make_world(), facing="right", walls={(3, 0)})
    r = _with_triggers(sim, _trig((2, 0), item=GOGGLES), keys={GOGGLES}).step("right", 3)
    assert r["status"] == "failed" and r["reason"] == "blocked" and r["blocked"] == [2, 0, "right"]


def test_a_trainer_stop_says_a_way_around_crosses_a_step_trigger_and_presses_nothing():
    """Two gaps in a fence: (3,0) has a push-back, (3,5) is seen by a trainer. The way past the sight is the shorter, so
    with the two costs equal the plan crosses the sight; the stop says the way around exists, past the trigger."""
    cells = {(3, y): (1, 0) for y in range(1, 5)}
    sim = Sim(make_world(cells=cells), pos=(0, 3), facing="right", walls=set(cells))
    ex = _with_triggers(sim, _trig((3, 0), message=False))
    ex._watchers = lambda s, w: [{"tiles": {(3, 5)}, "at": [3, 7], "trainer": "Hiker Ed", "team": []}]
    r = ex.walk_to(6, 3)
    assert (r["status"], r["reason"], r["steps"]) == ("interrupted", "trainer_ahead", 0) and sim.presses == []
    assert r["detour"] and "no way around" not in r["hint"] and "a step trigger at (3,0) pushes you back" in r["hint"]
    assert r["trainers"]["detour_steps"] == 2 and r["trainers"]["short_way"] == ["Hiker Ed"]
    assert [t["at"] for t in r["detour_triggers"]] == [[3, 0]]


def test_a_step_onto_a_trigger_that_did_not_land_says_what_was_seen():
    cells = {(3, y): (1, 0) for y in range(1, H)}
    sim = Sim(make_world(cells=cells), facing="right", walls=set(cells))

    def hook(sim, key):
        if (sim.s.x, sim.s.y) != (2, 0):
            sim.step(key)
        return True                      # the step onto (3, 0) never lands
    sim.hook = hook
    r = _with_triggers(sim, _trig((3, 0), message=False)).walk_to(6, 0)
    assert r["reason"] == "step_trigger" and "did not land (an object there or a lost press" in r["hint"]
    assert "left you at" not in r["hint"]


def test_a_trigger_detour_stop_after_a_replan_mid_walk_says_how_far_the_walk_went():
    """Review of 6af6f25: an unseen object refuses the first way; the re-plan's stop is not "Nothing was pressed"."""
    cells = {(3, y): (1, 0) for y in (1, 2, 4)}
    sim = Sim(make_world(cells=cells), pos=(0, 3), facing="right", walls=set(cells) | {(3, 3)})
    ex = _with_triggers(sim, _trig((3, 0), message=False))
    ex._watchers = lambda s, w: [{"tiles": {(3, 5)}, "at": [3, 7], "trainer": "Hiker Ed", "team": []}]
    r = ex.walk_to(6, 3)
    assert r["reason"] == "trainer_ahead" and r["steps"] > 0
    assert "Nothing was pressed" not in r["hint"]
    assert f"{r['steps']} steps were taken" in r["hint"] and f"({sim.s.x},{sim.s.y})" in r["hint"]


# -- Task 22: encounter tiles from the ROM's tile table
SAND = 0x25


def _sand_gap(attrs):
    cells = {(x, 1): (1, 0) for x in range(W) if x != 2}
    world = make_world(behaviours={(2, 1): SAND}, cells=cells)
    world.tile_attrs = attrs
    return Sim(world, walls=set(cells))


def test_desert_sand_of_an_unused_area_at_risk_stops_the_walk_and_the_step():
    """Round 1 fault 15: the walk crossed sand that starts wild battles with no at-risk stop."""
    attrs = {"encounter": [B.MB_TALL_GRASS, SAND], "surfable": []}
    calls = []
    sim = _sand_gap(attrs)
    ex = make(sim)
    ex.encounter_check = _risk_check(calls)
    r = ex.walk_to(2, 3, confirm=False)
    assert r["reason"] == "encounter_at_risk" and (sim.s.x, sim.s.y) == (2, 0) and r["grass"]["needed"]
    assert calls == [(False, "land")] and "tiles_basis" not in r
    r = ex.step("down", confirm=False)
    assert r["reason"] == "encounter_at_risk" and (sim.s.x, sim.s.y) == (2, 0)


def test_without_the_table_the_hand_list_judges_and_the_result_says_so():
    calls = []
    sim = _sand_gap(None)
    ex = make(sim)
    ex.encounter_check = _risk_check(calls)
    r = ex.walk_to(2, 3, confirm=False)                     # sand is not on the hand list: no stop, as before
    assert r["status"] == "done" and calls == []
    sim = _grass_gap()
    ex = make(sim)
    ex.encounter_check = _risk_check(calls)
    r = ex.walk_to(2, 3, confirm=False)
    assert r["reason"] == "encounter_at_risk" and r["tiles_basis"] == "hand list"
    r = ex.step("down", confirm=False)                       # from (2, 0), where the walk stopped
    assert r["reason"] == "encounter_at_risk" and r["tiles_basis"] == "hand list"


# -- a step trigger that starts a battle (live fault: a rival's scene walked into with no warning) -----------------------
def _battle_trig(at, trainers=((520,),), wild=None):
    r = _trig(at, kind="scene", moves=False)
    r["battle"] = {**({"trainers": [list(g) for g in trainers]} if trainers else {}), **({"wild": wild} if wild else {})}
    return r


def _flags(*ids):
    b = bytearray(0x300)
    for i in ids:
        b[i // 8] |= 1 << (i % 8)
    return bytes(b)


def test_a_trainer_battle_trigger_is_stopped_before_like_a_trainers_sight_and_crossed_with_fight_trainers():
    cells = {(3, y): (1, 0) for y in range(1, H)}          # (3, 0) is the only way through
    sim = Sim(make_world(cells=cells), facing="right", walls=set(cells))
    sim.s.flags = _flags()
    ex = _with_triggers(sim, _battle_trig((3, 0)))
    ex._trainers = {520: {"class_name": "Pkmn Trainer", "name": "May", "party": [{"species_name": "Treecko", "level": 5}]}}
    r = ex.walk_to(6, 0)
    assert (r["status"], r["reason"]) == ("interrupted", "trainer_ahead") and sim.presses == ["Right", "Right"]
    assert "the step trigger at (3, 0) may start a battle with Pkmn Trainer May (Treecko Lv5)" in r["hint"]
    assert r["trigger"]["at"] == [3, 0] and r["trainers"]["on_path"][0]["trainer"] == "Pkmn Trainer May"
    r = ex.walk_to(6, 0, fight_trainers=True)
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (6, 0)


def test_a_battle_trigger_is_walked_around_when_a_way_exists_and_costs_nothing_once_fought():
    sim = _fence()                                          # round by y=5 is 10 steps longer
    sim.s.flags = _flags()
    r = _with_triggers(sim, _battle_trig((3, 0))).walk_to(6, 0, detour_limit=None)
    assert r["status"] == "done" and r["steps"] == 16
    sim = _fence()
    sim.s.flags = _flags(0x500 + 523)                       # one variant (this starter's) beaten: the scene was played
    r = _with_triggers(sim, _battle_trig((3, 0), trainers=((520,), (523,)))).walk_to(6, 0)
    assert r["status"] == "done" and r["steps"] == 6


def test_a_battle_trigger_whose_trainers_can_not_be_read_stops_too_and_says_so():
    cells = {(3, y): (1, 0) for y in range(1, H)}
    sim = Sim(make_world(cells=cells), facing="right", walls=set(cells))      # flags b"": unread
    r = _with_triggers(sim, _battle_trig((3, 0), trainers=((520,), (523,)))).step("right", 3)
    assert (r["status"], r["reason"]) == ("interrupted", "trainer_ahead") and sim.presses == ["Right", "Right"]
    assert "one of 2 teams" in r["hint"] and "unknown, counted as not fought" in r["hint"]


def test_a_wild_battle_trigger_stops_before_its_tile_unless_confirmed():
    cells = {(3, y): (1, 0) for y in range(1, H)}
    sim = Sim(make_world(cells=cells), facing="right", walls=set(cells))
    ex = _with_triggers(sim, _battle_trig((3, 0), trainers=None, wild=[382]))
    ex._species_cache = {"382": {"name": "Kyogre"}}
    r = ex.walk_to(6, 0)
    assert (r["status"], r["reason"]) == ("interrupted", "encounter_at_risk") and (sim.s.x, sim.s.y) == (2, 0)
    assert "starts a wild battle with Kyogre" in r["hint"] and "confirm=True" in r["hint"]
    assert "whether it still runs is not read" in r["hint"]                     # its variable unread
    sim.s.vars = _vars({0x4003: 0})
    r = ex.walk_to(6, 0)                     # fix wave round 5, item 3 (live fault 4): read, it is quoted
    assert "it runs while variable 0x4003 is 0 (it reads 0)" in r["hint"] and "not read" not in r["hint"]
    r = ex.step("right")
    assert r["reason"] == "encounter_at_risk" and (sim.s.x, sim.s.y) == (2, 0)
    assert ex.walk_to(6, 0, confirm=True)["status"] == "done"


def test_a_goal_above_a_muddy_slope_is_unreachable_on_foot_with_the_reason_and_nothing_pressed():
    """Live fault (Route 111 (17,37)): the walk pressed up a muddy slope, slid back, wandered 100 steps and blamed
    'something not in the map data'."""
    cells = {(x, 2): (1, 0) for x in range(W) if x != 3}
    sim = Sim(make_world(behaviours={(3, 2): B.MB_MUDDY_SLOPE}, cells=cells), pos=(3, 4))
    r = make(sim).walk_to(3, 0)
    assert (r["status"], r["reason"]) == ("failed", "unreachable") and sim.presses == []
    assert "muddy slope" in r["hint"] and "Mach Bike" in r["hint"] and "travel_to rides it" in r["hint"]
    r = make(sim).step("up", 2)
    assert r["reason"] == "blocked" and sim.presses == ["Up"] and "muddy slope" in r["hint"]     # one tile, then refused
    sim = Sim(make_world(behaviours={(3, 2): B.MB_MUDDY_SLOPE}, cells=cells), pos=(3, 0))
    assert make(sim).walk_to(3, 4)["status"] == "done"                                       # downhill is fine



def test_a_walk_never_steps_on_a_cracked_floor_and_says_why_with_nothing_pressed():
    cells = {(x, 2): (1, 0) for x in range(W) if x != 3}
    sim = Sim(make_world(behaviours={(3, 2): B.MB_CRACKED_FLOOR}, cells=cells), pos=(3, 4))
    for goal in ((3, 0), (3, 2)):           # across the cracked tile, and onto it
        r = make(sim).walk_to(*goal)
        assert (r["status"], r["reason"]) == ("failed", "unreachable") and sim.presses == []
        assert B.CRACKED_FLOOR_HINT in r["hint"]
    r = make(sim).step("up", 2)
    assert r["reason"] == "blocked" and sim.presses == ["Up"] and B.CRACKED_FLOOR_HINT in r["hint"]

def test_a_walk_re_reads_the_room_when_a_press_is_refused_and_plans_on_the_barriers_it_now_shows():
    """Live fault (Mauville Gym after a switch): the walk planned through barriers the live grid already drew as walls,
    bumped three of them and failed/blocked; a second call was right."""
    barrier = {(2, y): (1, 0) for y in range(5)}            # open only at (2, 5)
    sim = Sim(make_world(), facing="right", walls=set(barrier))
    ex = make(sim)

    class Cache:            # the first read is the room before the script drew the barrier, every later one after
        reads = 0

        def get(self, c, p, r, s):
            self.reads += 1
            return sim.world if self.reads == 1 else make_world(cells=barrier)
    ex.world_cache = Cache()
    r = ex.walk_to(4, 0)
    assert (r["status"], r["reason"]) == ("done", "reached") and (sim.s.x, sim.s.y) == (4, 0)
    # one refused press (and its retry), then the plan on the room as it is now: no bump into the barrier's other tiles
    assert sim.presses[:8] == ["Right"] * 3 + ["Down"] * 5


def test_a_step_onto_a_switch_trigger_re_reads_the_room_before_the_next_press():
    fence = {(0, 1): (1, 0), (1, 1): (1, 0)}                 # (1, 0) is the only way on
    barrier = {**fence, **{(3, y): (1, 0) for y in range(5)}}
    sim = Sim(make_world(cells=fence), facing="right", walls=set(fence))
    ex = _with_triggers(sim, _trig((1, 0), kind="unknown_effect", moves=False))

    def hook(sim, key):         # the switch at (1, 0) draws the barrier
        sim.step(key)
        if (sim.s.x, sim.s.y) == (1, 0):
            sim.walls |= set(barrier)
        return True
    sim.hook = hook

    class Cache:
        def get(self, c, p, r, s):
            return make_world(cells=barrier) if (3, 0) in sim.walls else sim.world
    ex.world_cache = Cache()
    r = ex.walk_to(4, 0)
    assert r["status"] == "done" and sim.presses[:3] == ["Right", "Right", "Down"]      # no press into the barrier


def test_a_dialogue_stop_on_an_elevation_0_trigger_tile_names_the_trigger_and_its_item():
    """Live fault (Route 111 (13,63), a 0-elevation tile): the sandstorm's stop had no `trigger`; the reader's elevation
    there is 0, while the trigger compares the player's previous elevation (3)."""
    cells = {(3, y): (1, 0) for y in range(1, H)}
    sim = Sim(make_world(cells=cells), facing="right", walls=set(cells))

    def hook(sim, key):
        sim.step(key)
        if (sim.s.x, sim.s.y) == (3, 0):
            sim.s.mode, sim.s.text = "dialogue", "The sandstorm is vicious."
            sim.s.elevation, sim.s.last_elevation = 0, 3
        return True
    sim.hook = hook
    sim.s.elevation = 3
    r = _with_triggers(sim, _trig((3, 0), item=GOGGLES, elevation=3), keys=set()).walk_to(6, 0, detour_limit=None)
    assert (r["status"], r["reason"]) == ("interrupted", "dialogue")
    assert r["trigger"]["at"] == [3, 0] and r["trigger"]["item"] == "Go-Goggles" and "Go-Goggles" in r["hint"]


def test_a_battle_trigger_behind_a_variable_may_start_one_and_walk_to_its_tile_is_its_narrow_way_through():
    """Review finding 2: Rustboro's rival trigger runs only while a variable holds a value (not read), on the town's only
    way south. The stop says it MAY start a battle; walk_to onto exactly that tile steps on it, and a trainer's sight on
    the same walk still stops it (fight_trainers=True would lift both)."""
    cells = {(3, y): (1, 0) for y in range(1, H)}
    sim = Sim(make_world(cells=cells), facing="right", walls=set(cells))
    sim.s.flags = _flags()
    ex = _with_triggers(sim, _battle_trig((3, 0)))
    r = ex.walk_to(6, 0)
    assert r["reason"] == "trainer_ahead" and "may start a battle" in r["hint"]
    assert "variable 0x4003 is 0, which is not read" in r["hint"] and "walk_to(3, 0) to exactly that tile" in r["hint"]
    real = ex._watchers
    ex._watchers = lambda s, w, objects=None: real(s, w, objects) + [
        {"tiles": {(1, 0)}, "at": [1, 3], "trainer": "Hiker Ed", "team": []}]
    sim.s.x = 0
    r = ex.walk_to(3, 0)
    assert r["reason"] == "trainer_ahead" and "Hiker Ed" in r["hint"]          # the sight still stops this walk
    ex._watchers = real
    r = ex.walk_to(3, 0)                                                        # an internal walk: still stops
    assert r["reason"] == "trainer_ahead" and (sim.s.x, sim.s.y) == (2, 0)
    r = ex.walk_to(3, 0, onto_trigger=True)                                     # the player's own walk_to call
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (3, 0)


def test_a_battle_trigger_with_no_variable_starts_a_battle():
    cells = {(3, y): (1, 0) for y in range(1, H)}
    sim = Sim(make_world(cells=cells), facing="right", walls=set(cells))
    sim.s.flags = _flags()
    rec = _battle_trig((3, 0))
    rec["var"] = 0
    r = _with_triggers(sim, rec).walk_to(6, 0)
    assert "the step trigger at (3, 0) starts a battle" in r["hint"] and "not read" not in r["hint"]


def test_a_wild_battle_trigger_whose_arming_flag_reads_spent_does_not_stop():
    cells = {(3, y): (1, 0) for y in range(1, H)}
    sim = Sim(make_world(cells=cells), facing="right", walls=set(cells))
    rec = _battle_trig((3, 0), trainers=None, wild=[382])
    rec["armed_while"] = [{"flag": 446, "set": False}]
    sim.s.flags = _flags(446)                                  # the battle set it: the map script arms it no more
    assert _with_triggers(sim, rec).walk_to(6, 0)["status"] == "done"
    sim = Sim(make_world(cells=cells), facing="right", walls=set(cells))
    sim.s.flags = _flags()
    assert _with_triggers(sim, rec).walk_to(6, 0)["reason"] == "encounter_at_risk"



# -- Task 15 (round 5): the walk tools read the game's variables
def _vars(by):
    import struct
    b = bytearray(0x200)
    for n, v in by.items():
        struct.pack_into("<H", b, 2 * (n - 0x4000), v)
    return bytes(b)


def test_a_push_back_another_trigger_on_the_way_can_arm_is_not_judged_off():
    """The 29.11 shape: a scene at (1,0) runs at 0x4001 == 1 and sets it to 0; the push-back at (3,0) runs at 0. Read at
    1 before the first press, (3,0) still costs: the walk goes round rather than step onto it once the scene armed it."""
    sim = _fence()
    sim.s.vars = _vars({0x4001: 1})
    scene = {**_trig((1, 0), kind="scene", moves=False, message=False), "var": 0x4001, "value": 1,
             "sets": {"flags": [], "vars": [[0x4001, 0]]}}
    push = {**_trig((3, 0)), "var": 0x4001, "value": 0, "sets": {"flags": [], "vars": [[0x4001, 1]]}}

    def hook(sim, key):
        sim.step(key)
        if (sim.s.x, sim.s.y) == (1, 0) and sim.s.var(0x4001) == 1:
            sim.s.vars = _vars({0x4001: 0})          # the scene's setvar, no message
        assert (sim.s.x, sim.s.y) != (3, 0), "stepped onto the push-back the scene armed"
        return True
    sim.hook = hook
    r = _with_triggers(sim, scene, push).walk_to(6, 0)
    assert r["status"] == "done" and r["steps"] == 16


def test_the_rival_trigger_is_judged_by_its_variable_when_it_can_be_read():
    """Rustboro's rival trigger (var 0x405A, value 7) on the only way through: off -> no stop; on -> it starts a battle;
    unread (an old profile, no sb1.vars) -> today's "may start" stop."""
    cells = {(3, y): (1, 0) for y in range(1, H)}
    rec = {**_battle_trig((3, 0)), "var": 0x405A, "value": 7}
    sim = Sim(make_world(cells=cells), facing="right", walls=set(cells))
    sim.s.flags, sim.s.vars = _flags(), _vars({0x405A: 3})
    r = _with_triggers(sim, rec).walk_to(6, 0)
    assert r["status"] == "done" and "trainers" not in r and (sim.s.x, sim.s.y) == (6, 0)
    sim = Sim(make_world(cells=cells), facing="right", walls=set(cells))
    sim.s.flags, sim.s.vars = _flags(), _vars({0x405A: 7})
    r = _with_triggers(sim, rec).walk_to(6, 0)
    assert r["reason"] == "trainer_ahead" and "the step trigger at (3, 0) starts a battle" in r["hint"]
    assert "not read" not in r["hint"] and "unread_var" not in r["trainers"]["on_path"][0]
    sim = Sim(make_world(cells=cells), facing="right", walls=set(cells))
    sim.s.flags = _flags()
    r = _with_triggers(sim, rec).walk_to(6, 0)
    assert r["reason"] == "trainer_ahead" and "may start a battle" in r["hint"]
    assert "variable 0x405a is 7, which is not read" in r["hint"]


def test_a_push_back_whose_variable_reads_off_costs_nothing_and_is_not_named():
    sim = _fence()
    sim.s.vars = _vars({0x4003: 1})                          # the trigger runs only while 0x4003 is 0
    r = _with_triggers(sim, _trig((3, 0), message=False)).walk_to(6, 0)
    assert r["status"] == "done" and r["steps"] == 6 and "triggers_on_path" not in r
    sim = _fence()
    sim.s.vars = _vars({0x4003: 0})
    assert _with_triggers(sim, _trig((3, 0), message=False)).walk_to(6, 0)["steps"] == 16


def test_a_wild_battle_trigger_whose_variable_reads_off_does_not_stop():
    cells = {(3, y): (1, 0) for y in range(1, H)}
    sim = Sim(make_world(cells=cells), facing="right", walls=set(cells))
    sim.s.vars = _vars({0x4003: 2})
    ex = _with_triggers(sim, _battle_trig((3, 0), trainers=None, wild=[382]))
    ex._species_cache = {"382": {"name": "Kyogre"}}
    r = ex.walk_to(6, 0)
    assert r["status"] == "done" and r["reason"] != "encounter_at_risk"


def test_a_temporary_variable_of_a_map_ahead_is_never_judged_from_this_map():
    """The engine clears VAR_TEMP_0..F whenever a map loads: one read on this map says nothing of the next one."""
    cells = {(3, y): (1, 0) for y in range(1, H)}
    sim = Sim(make_world(cells=cells), facing="right", walls=set(cells))
    sim.s.flags, sim.s.vars = _flags(), _vars({0x4003: 5})
    ex = _with_triggers(sim, _battle_trig((3, 0)))           # the trigger runs while 0x4003 is 0
    assert ex._battle_triggers(sim.s, sim.world) == []        # this map: read off
    ahead = make_world(cells=cells)
    ahead.map_group, ahead.map_num = 0, 1
    ex._travel_nav.triggers["0.1"] = ex._travel_nav.triggers["0.0"]
    (w,) = ex._battle_triggers(sim.s, ahead)                  # the next map: not read, as today
    assert "which is not read" in w["unread_var"]

def test_a_battle_trigger_on_another_elevation_or_beside_an_arrival_stops_nothing():
    """Review finding 9: the trigger's elevation was ignored, and one next to an arrival tile gave a false
    trainer_ahead (it fires only when stepped on)."""
    cells = {(3, y): (1, 0) for y in range(1, H)} | {(3, 0): (0, 4)}
    sim = Sim(make_world(cells=cells), facing="right", walls={(3, y) for y in range(1, H)})
    sim.s.flags = _flags()
    rec = _battle_trig((3, 0))
    rec["elevation"] = 3                                     # the tile reads 4: never fires there
    assert _with_triggers(sim, rec).walk_to(6, 0)["status"] == "done"
    ex = _with_triggers(Sim(make_world()), _battle_trig((5, 5)))
    s = ex._state()
    s.flags = _flags()
    ex._map_world = lambda key: make_world()
    ex._leaves_to = lambda world, p: ("0.0", ex._map_world("0.0"), (4, 5)) if p == (1, 0) else None
    assert ex._arrival_stop(s, ex._map_world("0.0"), [(1, 0)], None, False) is None      # beside (4,5), not on it
    ex._leaves_to = lambda world, p: ("0.0", ex._map_world("0.0"), (5, 5)) if p == (1, 0) else None
    assert ex._arrival_stop(s, ex._map_world("0.0"), [(1, 0)], None, False)[0] == "trainer_ahead"


def test_a_walk_blocked_by_an_object_lists_it_in_blocked_by():
    from pipeline.state.reader import Obj
    cells = {(2, y): (1, 0) for y in range(1, H)}
    sim = Sim(make_world(cells=cells), facing="right", walls=set(cells) | {(2, 0)})
    sim.s.objects = [Obj(24, 2, 0, 0, 1, False)]          # a wanderer: costed, then bumped
    r = make(sim).walk_to(4, 0)
    assert r["reason"] == "blocked" and r["blocked_by"] == [{"local_id": 24, "at": [2, 0]}]


# -- Task 17 (round 5): rotating gates, walked over the orientations read live
def _gate_sim(orient_var=0, follow=True):
    """The navigator's corridor (tests/test_navigator.py _gate_corridor): one made-up L1 gate pivoting at (4,3)'s
    top-left corner, its N arm across the only way east. With `follow`, the sim turns the gate as the game does (byte
    0 of variable 0x4000) when the player steps into (4,2) from the west."""
    from tests.test_gates import L1, TABLES, puzzle
    from pipeline.exec.travel import Nav
    from pipeline.world.graph import Graph
    walls = {(4, y) for y in range(H) if y not in (2, 3)} | {(3, 3)}
    sim = Sim(make_world(cells={t: (1, 0) for t in walls}), pos=(0, 2), facing="right", walls=walls)
    sim.s.vars = _vars({0x4000: orient_var}) if orient_var is not None else b""

    def hook(sim, key):
        sim.step(key)
        if follow and key == "Right" and (sim.s.x, sim.s.y) == (4, 2):
            sim.s.vars = _vars({0x4000: (sim.s.var(0x4000) + 1) % 4})
        return True
    sim.hook = hook
    ex = make(sim)
    nav = Nav(Graph(nodes=[], edges=[]))
    nav.gates = {"tables": TABLES, "puzzles": {"0.0": puzzle((4, 3, L1, 0))}, "unread_loaders": []}
    ex._travel_nav = nav
    return sim, ex


def test_walk_to_through_a_gate_turns_it_and_names_the_turn():
    sim, ex = _gate_sim()
    r = ex.walk_to(7, 2)
    assert r["status"] == "done" and sim.presses == ["Right"] * 7
    assert r["gates_turned"] == [{"gate": 0, "at": [4, 3], "from": 0, "to": 1}]


def test_walk_to_in_a_gate_room_with_the_variables_unread_presses_nothing():
    sim, ex = _gate_sim(orient_var=None)
    r = ex.walk_to(7, 2)
    assert (r["status"], r["reason"]) == ("failed", "gates_unread") and sim.presses == []
    assert r["hint"] == ("this room has rotating gates and their positions (game variables) can not be read: nothing "
                         "pressed")
    sim, ex = _gate_sim(orient_var=4)                    # out of range: never planned with
    assert ex.walk_to(7, 2)["reason"] == "gates_unread" and sim.presses == []


def test_walk_to_on_a_map_whose_puzzle_was_refused_presses_nothing():
    sim, ex = _gate_sim()
    ex._travel_nav.gates["puzzles"]["0.0"] = {"refused": "loaders disagree"}
    r = ex.walk_to(7, 2)
    assert r["reason"] == "gates_unread" and "loaders disagree" in r["hint"] and sim.presses == []


def test_a_gate_that_does_not_turn_as_planned_stops_the_walk():
    sim, ex = _gate_sim(follow=False)
    r = ex.walk_to(7, 2)
    assert (r["status"], r["reason"]) == ("interrupted", "gate_mismatch") and sim.presses == ["Right"] * 4
    assert "read [0] where the plan expected [1]" in r["hint"]


def test_a_gate_room_with_no_way_is_unreachable_before_any_press():
    sim, ex = _gate_sim()
    sim.world = make_world(cells={t: (1, 0) for t in {(4, y) for y in range(H) if y != 2} | {(3, 3)}})
    ex.world_cache = FakeCache(sim.world)                # (4,3) walled: the arm can not swing
    r = ex.walk_to(7, 2)
    assert (r["status"], r["reason"]) == ("failed", "unreachable") and sim.presses == []
    assert "rotating gates" in r["hint"]


def test_step_into_an_arm_that_can_not_turn_is_refused_before_the_press():
    sim, ex = _gate_sim()
    sim.world = make_world(cells={t: (1, 0) for t in {(4, y) for y in range(H) if y != 2} | {(3, 3)}})
    ex.world_cache = FakeCache(sim.world)
    sim.s.x = 3
    r = ex.step("right")
    assert (r["status"], r["reason"]) == ("failed", "blocked") and sim.presses == []
    assert "a rotating gate's arm at (4, 2) can not turn that way" in r["hint"]


def test_step_through_a_gate_names_the_turn():
    sim, ex = _gate_sim()
    sim.s.x = 3
    r = ex.step("right")
    assert r["status"] == "done" and r["gates_turned"] == [{"gate": 0, "at": [4, 3], "from": 0, "to": 1}]


def test_a_turn_in_place_on_a_path_that_revisits_a_tile_is_retried_not_overshot(monkeypatch):
    """Fix wave round 5, item 1: a gate plan can visit a tile twice; a press that only turns the player there was
    stopped as `overshot` ("one press moved you from (0, 2) to (0, 2)")."""
    import pipeline.exec.executor as executor
    sim = Sim(make_world(), pos=(0, 2), facing="right")
    sim.hook = _turning
    monkeypatch.setattr(executor, "plan_path", lambda *a, **k: ["right", "left", "right", "right"])
    r = make(sim).walk_to(2, 2)
    assert (r["status"], r["reason"]) == ("done", "reached") and (sim.s.x, sim.s.y) == (2, 2)
    assert sim.presses == ["Right", "Left", "Left", "Right", "Right", "Right"]


def test_a_walk_on_the_mach_bike_gets_off_first_and_a_refused_get_off_stops_it():
    """bike.c GetBikeCollisionAt: no-running and long-grass tiles are walls to a bike; walk_to plans on foot."""
    sim = Sim(make_world())
    ex = make(sim)
    riding, uses = [True], []

    def use_bike(on):
        uses.append(on)
        riding[0] = on
        return {"status": "done", "reason": "got_off", "steps": 1}
    ex._bike_state, ex._use_bike = lambda: {"mach": riding[0], "frame_counter": 0}, use_bike
    r = ex.walk_to(3, 0)
    assert r["status"] == "done" and uses == [False] and sim.presses == ["Right"] * 3
    assert ex.walk_to(3, 0)["status"] == "done" and uses == [False]           # on foot (and at the goal): nothing used
    riding[0] = True
    ex._use_bike = lambda on: {"status": "failed", "reason": "bike_refused", "steps": 0, "hint": "not now"}
    r = ex.walk_to(5, 0)
    assert (r["status"], r["reason"], r["hint"]) == ("failed", "bike_refused", "not now") and sim.presses == ["Right"] * 3


# notes 347, 337: a walk refused after a battle names the prompt still open and the call that answers it
class _FakeBattle:
    def __init__(self, pending=None, evo=None, scene=False):
        self._pending_learn, self._evo, self._scene = pending, evo, scene

    def in_evolution_scene(self):
        return self._scene


def _refused(mode, text="", battle=None):
    """walk_to, travel_to and step each called on that screen: the results and the presses. In battle `text` is the
    battle screen's (read_screen at a prompt), never GameState.text (read only in dialogue)."""
    from types import SimpleNamespace
    from unittest import mock

    scr = SimpleNamespace(phase="prompt", all_text=text, script_kind=None)
    out = []
    for call in (lambda ex: ex.walk_to(3, 0), lambda ex: ex.travel_to("x"), lambda ex: ex.step("right")):
        sim = Sim(make_world())
        sim.s.mode = mode
        ex = make(sim)
        ex._battle = battle
        with mock.patch("pipeline.battle.screen.read_screen", lambda *a: scr):
            out.append((call(ex), sim.presses))
    return out


def test_a_pending_learn_move_names_the_mon_the_move_and_learn_move():
    for r, presses in _refused("battle", "Delete a move to make room for Bite?",
                               _FakeBattle({"mon": "Zubby", "move": "Bite"})):
        assert r["status"] == "interrupted" and r["reason"] == "choice_prompt" and presses == []
        assert "learn-move prompt" in r["hint"] and "Zubby learning Bite" in r["hint"] and "learn_move" in r["hint"]


def test_a_stale_pending_learn_does_not_name_a_new_battle():
    # answered by press_buttons, _pending_learn lingers; the screen shows an ordinary battle
    for r, presses in _refused("battle", "What will Zubby do?", _FakeBattle({"mon": "Zubby", "move": "Bite"})):
        assert r["status"] == "interrupted" and r["reason"] == "battle" and presses == []
        assert r["hint"] == "a battle is open: battle_turn plays it on; nothing walked"


@pytest.mark.parametrize("text", ["Delete a move to make room for Bite?", "Stop learning Bite?"])
def test_learn_move_text_on_screen_names_the_prompt_without_who(text):
    for r, presses in _refused("battle", text, _FakeBattle()):
        assert r["status"] == "interrupted" and r["reason"] == "choice_prompt" and presses == []
        assert "a learn-move prompt is open after the battle: answer it with learn_move" in r["hint"]


def test_an_ordinary_battle_says_battle_turn_plays_it_on():
    for r, presses in _refused("battle", "What will Zubby do?", _FakeBattle()):
        assert r["status"] == "interrupted" and r["reason"] == "battle" and presses == []
        assert r["hint"] == "a battle is open: battle_turn plays it on; nothing walked"


def test_an_evolution_scene_on_screen_is_interrupted_battle_naming_its_calls():
    for r, presses in _refused("unknown", battle=_FakeBattle(evo={"mon": "Zubby"}, scene=True)):
        assert r["status"] == "interrupted" and r["reason"] == "battle" and presses == []
        assert "evolution scene" in r["hint"] and 'battle_turn({"evolution":' in r["hint"] and "learn_move" in r["hint"]


@pytest.mark.parametrize("battle", [_FakeBattle(evo=None, scene=True), _FakeBattle(evo={"mon": "Zubby"}, scene=False)])
def test_no_evolution_scene_is_still_not_in_overworld(battle):
    for r, presses in _refused("unknown", battle=battle):
        assert r["status"] == "failed" and r["reason"] == "not_in_overworld" and presses == []


def test_an_executor_without_a_battle_attribute_does_not_raise():
    sim = Sim(make_world())
    sim.s.mode = "battle"
    ex = make(sim)
    del ex._battle
    r = ex.walk_to(3, 0)
    assert r["status"] == "interrupted" and r["hint"] == "a battle is open: battle_turn plays it on; nothing walked"
    sim.s.mode = "unknown"
    assert ex.walk_to(3, 0)["reason"] == "not_in_overworld"


def test_walking_help_says_fight_trainers_seeks_none():
    from pipeline import guide, mcp_server
    walking = str(guide.help_info("walking"))
    assert "never goes looking for trainers" in walking and "walk_to a tile it sees" in walking
    assert "seeks none" in mcp_server.walk_to.__doc__


def _alarms(beaten, *recs, variables=None, flags=None):
    """The battle watchers of triggers `recs` with `beaten` trainer flags set."""
    sim = Sim(make_world())
    sim.s.flags = _flags(*(0x500 + t for t in beaten)) if flags is None else flags
    sim.s.vars = _vars(variables or {})
    return _with_triggers(sim, *recs)._battle_triggers(sim.s, sim.world)


def test_one_trainer_behind_triggers_of_one_variable_is_fought_once_its_flag_reads_so():
    recs = (_battle_trig((3, 0)), _battle_trig((3, 1)))                     # both on variable 0x4003
    assert len(_alarms((), *recs)) == 2 and _alarms((520,), *recs) == []


def test_one_trainer_behind_triggers_of_several_variables_is_never_taken_as_fought():
    """One flag, several alarms: it cannot say which is spent, so the variables do."""
    one, two = _battle_trig((3, 0)), {**_battle_trig((3, 1)), "var": 0x4004}
    assert [w["at"] for w in _alarms((520,), one, two)] == [[3, 0], [3, 1]]
    assert [w["at"] for w in _alarms((520,), one, two, variables={0x4003: 1})] == [[3, 1]]    # spent: its own var
    assert [w["at"] for w in _alarms((520,), one, two, variables={0x4004: 1})] == [[3, 0]]


def test_a_rival_trigger_with_variants_is_fought_by_the_one_variant_beaten():
    rival = _battle_trig((3, 0), trainers=((520,), (521,), (522,)))
    assert _alarms((521,), rival) == []
    (w,) = _alarms((), rival)
    assert len(w["variants"]) == 3
    again = {**_battle_trig((3, 1), trainers=((530,), (531,))), "var": 0x4004}     # other ids: another alarm's own
    assert _alarms((521, 531), rival, again) == []
    again = {**_battle_trig((3, 1), trainers=((520,), (521,), (522,))), "var": 0x4004}
    assert len(_alarms((521,), rival, again)) == 2


def test_a_battle_trigger_with_unread_flags_is_not_fought():
    (w,) = _alarms((), _battle_trig((3, 0)), flags=b"")
    assert w["beaten_unknown"] == "no flags"


# -- step pushes boulders (Strength) ------------------------------------------------------------------------------------

BOULDER = 0x0832DFC9


def _push(count, boulders, walls=(), holes=(), strength=True, npc=None):
    """`step` right from (0,2) on a room where a press against a boulder moves it one tile and the player none: not onto a
    wall or an object; onto a hole it is gone."""
    from types import SimpleNamespace as NS
    world = make_world(cells={t: (1, 0) for t in walls})
    world.map.objects = [ObjectEvent(local_id=i, graphics_id=7, x=x, y=y, elevation=0, script=BOULDER, flag_id=0,
                                     movement_type=0, trainer_type=759) for i, (x, y) in enumerate(boulders, 1)]
    sim = Sim(world, pos=(0, 2), facing="right", walls=walls)
    sim.s.objects = [Obj(i, x, y, 0, 7, False) for i, (x, y) in enumerate(boulders, 1)]
    sim.s.objects += [Obj(9, *npc, 0, 5, False)] if npc else []

    def hook(sim, key):
        at = lambda t: next((o for o in sim.s.objects if (o.x, o.y) == t), None)  # noqa: E731
        dx, dy = DELTA[key]
        o, to = at((sim.s.x + dx, sim.s.y + dy)), (sim.s.x + 2 * dx, sim.s.y + 2 * dy)
        if o and o.local_id != 9 and strength and to not in walls and at(to) is None and sim.world.on_map(*to):
            o.x, o.y = to
            if to in holes:
                sim.s.objects.remove(o)
        return o is not None
    sim.hook = hook
    ex = make(sim)
    ex._travel_nav = NS(obstacles={BOULDER: "strength"})
    return sim, ex.step("right", count)


def test_a_step_pushes_the_boulder_and_walks_on_saying_from_where_to_where():
    sim, r = _push(3, [(2, 2)])
    assert (r["status"], r["steps"], sim.s.x) == ("done", 3, 3)
    assert r["boulders_moved"] == [{"local_id": 1, "from": [2, 2], "to": [3, 2]}, {"local_id": 1, "from": [3, 2], "to": [4, 2]}]
    assert "the boulder moved from (2, 2) to (3, 2)" in r["hint"]
    assert "boulders_moved" not in _push(1, [(2, 2)])[1]                        # not touched yet


def test_a_boulder_that_falls_down_a_hole_is_said_to_be_gone_and_the_walk_goes_on():
    sim, r = _push(3, [(2, 2)], holes={(3, 2)})
    assert (r["status"], sim.s.x) == ("done", 3)
    assert r["boulders_moved"] == [{"local_id": 1, "from": [2, 2], "to": None}] and "no longer on the map" in r["hint"]


@pytest.mark.parametrize("boulders, kw, why", [
    ([(1, 2)], {"walls": {(2, 2)}}, "(2, 2) behind it is a wall"),
    ([(1, 2), (2, 2)], {}, "object local id 2 is behind it at (2, 2)"),
    ([(1, 2)], {"npc": (2, 2)}, "object local id 9 is behind it at (2, 2)"),
    ([(1, 2)], {"strength": False}, "Strength may not be on")])
def test_a_boulder_that_does_not_move_blocks_the_step_naming_the_cause(boulders, kw, why):
    sim, r = _push(2, boulders, **kw)
    assert (r["status"], r["reason"], r["steps"], sim.s.x) == ("failed", "blocked", 0, 0) and len(sim.presses) == 2
    assert why in r["hint"] and r["blocked_by"] == [{"local_id": 1, "at": [1, 2]}] and "boulders_moved" not in r


def test_a_boulder_pushed_until_it_meets_a_wall_says_both():
    sim, r = _push(5, [(1, 2)], walls={(4, 2)})
    assert (r["reason"], r["steps"], sim.s.x) == ("blocked", 2, 2)
    assert [p["to"] for p in r["boulders_moved"]] == [[2, 2], [3, 2]] and "(4, 2) behind it is a wall" in r["hint"]


# -- a walk stopped on a repel question ---------------------------------------------------------------------------------
@pytest.mark.parametrize("tool", ["walk_to", "heal_at_center"])
@pytest.mark.parametrize("text, options, says", [
    ("REPEL wore off! Use another?", ["YES", "NO"], "a question with 2 options: YES, NO"),
    ("REPEL wore off! Use another?", None, "a question with 2 options;"),
    ("", None, "a list is open with no text"),
])
def test_a_walk_stopped_on_a_question_says_so_and_answers_nothing(tool, text, options, says):
    from types import SimpleNamespace as NS

    from tests import test_field
    sim = Sim(test_field.make_world(test_field.CENTER_WORLD), pos=(0, 4), facing="right", party=(3,))
    sim.s.map_num, sim.s.objects = 5, [Obj(1, 3, 2, 0, 0, False)]

    def hook(sim, key):
        sim.step(key)
        if sim.s.x == 2:
            sim.s.mode, sim.s.text, sim.s.prompt_open, sim.s.choices, sim.s.options = "dialogue", text, True, 2, options
        return True

    sim.hook = hook
    ex = make(sim)
    ex._nav = lambda: NS(places=test_field.PLACES, triggers={}, map_names={})
    r = ex.walk_to(3, 4) if tool == "walk_to" else ex.heal_at_center()
    assert (r["status"], r["reason"]) == ("interrupted", "dialogue"), r
    assert says in r["hint"] and "nothing was answered: choose(option)" in r["hint"] and "call" in r["hint"], r
    assert "A" not in sim.presses and "B" not in sim.presses and sim.s.prompt_open
