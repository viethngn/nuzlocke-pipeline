"""D-261: walk_to onto a goal warp that leads into its own map is reached once the player stands on the landing tile."""
from pipeline.world import behaviors as B
from pipeline.world.mapdata import Warp
from pipeline.world.world import warp_landing
from tests.test_executor import Sim, make, make_world

LANDING = (6, 4)


def _sim(goal_warp, fires=True):
    # the second warp event is only the first one's landing point: a plain tile, so it is no warp the engine takes
    world = make_world(warps=[goal_warp, Warp(*LANDING, 0, 0, 0, 0)], behaviours={LANDING: 0})
    sim = Sim(world)

    def hook(sim, key):
        sim.step(key)
        if fires and (sim.s.x, sim.s.y) == (2, 0):
            sim.s.map_group, sim.s.map_num, sim.s.x, sim.s.y = *dest(goal_warp), *LANDING
        return True

    dest = lambda w: (w.dest_group, w.dest_num)
    sim.hook = hook
    return sim


def test_goal_warp_into_its_own_map_is_reached_and_does_not_walk_back():
    sim = _sim(Warp(2, 0, 0, 1, 0, 0))              # warp id 1 = the warp event at LANDING, on map 0.0
    r = make(sim).walk_to(2, 0)
    assert (r["status"], r["reason"]) == ("done", "reached")
    assert r["hint"] == "warped within map 0.0 to (6,4)"
    assert sim.presses == ["Right", "Right"] and (sim.s.x, sim.s.y) == LANDING


def test_same_map_goal_warp_that_does_not_fire_is_still_warp_did_not_trigger():
    sim = _sim(Warp(2, 0, 0, 1, 0, 0), fires=False)
    r = make(sim).walk_to(2, 0)
    assert (r["status"], r["reason"], r["hint"]) == ("done", "reached", "warp did not trigger")
    assert (sim.s.x, sim.s.y) == (2, 0)


def test_goal_warp_to_another_map_still_reports_the_entered_map():
    sim = _sim(Warp(2, 0, 0, 1, 1, 5))
    r = make(sim).walk_to(2, 0)
    assert (r["status"], r["reason"]) == ("done", "reached") and r["hint"] == "entered map 1.5 at (6,4)"


def test_warp_landing_is_none_for_an_out_of_range_or_none_warp_id():
    world = make_world(warps=[Warp(2, 0, 0, 1, 0, 0), Warp(*LANDING, 0, 0, 0, 0)])
    assert warp_landing(world, world.map.warps[0]) == LANDING
    assert warp_landing(world, Warp(2, 0, 0, 2, 0, 0)) is None          # one past the last warp
    assert warp_landing(world, Warp(2, 0, 0, 0xFF, 0, 0)) is None      # WARP_ID_NONE


def test_blocked_press_from_the_landing_tile_is_not_a_warp():
    # standing on the landing tile next to the goal, a press that does not move the player warped nowhere
    world = make_world(warps=[Warp(7, 4, 0, 1, 0, 0), Warp(*LANDING, 0, 0, 0, 0)], behaviours={LANDING: 0})
    sim = Sim(world, pos=LANDING, walls=[(7, 4)])
    r = make(sim).walk_to(7, 4)
    assert r["hint"] != "warped within map 0.0 to (6,4)"


def _arrow_world():
    return make_world(behaviours={(2, 0): B.MB_EAST_ARROW_WARP, LANDING: 0},
                      warps=[Warp(2, 0, 0, 1, 0, 0), Warp(*LANDING, 0, 0, 0, 0)])


def test_arrow_goal_warp_into_its_own_map_is_reached_after_the_fade():
    # the arrow press locks the field (fade) past the press's lock wait; the player then stands on the landing tile
    sim = Sim(_arrow_world(), pos=(1, 0), facing="right")
    fired = []

    def hook(sim, key):
        if key == "Right" and (sim.s.x, sim.s.y) == (2, 0):
            sim.s.mode, (sim.s.x, sim.s.y) = "unknown", LANDING
            fired.append(sim.advances)
            return True
        return False

    def after_advance(sim):
        if fired and sim.advances - fired[0] >= 150:
            sim.s.mode = "overworld"
    sim.hook, sim.after_advance = hook, after_advance
    r = make(sim).walk_to(2, 0)
    assert (r["status"], r["reason"]) == ("done", "reached")
    assert r["hint"] == "warped within map 0.0 to (6,4)"
    assert (sim.s.x, sim.s.y) == LANDING


def test_arrow_goal_warp_that_does_not_fire_still_says_so():
    sim = Sim(_arrow_world(), pos=(1, 0), facing="right", walls=[(3, 0)])
    r = make(sim).walk_to(2, 0)
    assert (r["status"], r["reason"], r["hint"]) == ("done", "reached", "arrow warp press did not change map")


def test_arrow_goal_warp_into_its_own_map_is_reached_when_stepped_out_of_the_door():
    # Petalburg Gym 8.1: the game moves the player one tile out of the arrival doorway
    sim = Sim(_arrow_world(), pos=(1, 0), facing="right")

    def hook(sim, key):
        if key == "Right" and (sim.s.x, sim.s.y) == (2, 0):
            sim.s.x, sim.s.y = LANDING[0], LANDING[1] + 1
            return True
        return False
    sim.hook = hook
    r = make(sim).walk_to(2, 0)
    assert (r["status"], r["reason"]) == ("done", "reached")
    assert r["hint"] == "warped within map 0.0 to (6,5)"
