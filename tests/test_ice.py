"""Slides on ice (navigator.ice_run, Way.slides, the walker and step). The engine rule (field_player_avatar.c
ForcedMovement_Slip): standing on MB_ICE he moves the way he faces every frame, no input, until he is off it or refused.
`Rink` is that rule written on its own, frame by frame; `slide` is it for one press, for a brute-force search."""
import random
from pathlib import Path

import pytest

from pipeline.exec.navigator import Way, ice_run, plan_path
from pipeline.state.reader import Obj
from pipeline.world import behaviors as B
from pipeline.world.mapdata import ObjectEvent, Warp
from tests.test_executor import _trig, _with_triggers, make_world
from tests.test_running import AVATAR, GameSim, make, profile, sees

D = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
LEDGE = {"^": "up", "v": "down", "<": "left", ">": "right"}
# char: (behaviour, collision, elevation)
TILES = {".": (0, 0, 3), "#": (0, 1, 0), "i": (B.MB_ICE, 0, 3), "4": (0, 0, 4), "j": (B.MB_ICE, 0, 4), "0": (0, 0, 0),
         "o": (B.MB_ICE, 0, 0), "b": (B.MB_ICE, 0, 15), "g": (B.MB_TALL_GRASS, 0, 3), "w": (B.MB_OCEAN_WATER, 0, 1),
         "h": (B.MB_CRACKED_FLOOR_HOLE, 0, 3), "D": (B.MB_NON_ANIMATED_DOOR, 0, 3),
         "^": (B.MB_JUMP_NORTH, 1, 0), "v": (B.MB_JUMP_SOUTH, 1, 0), "<": (B.MB_JUMP_WEST, 1, 0), ">": (B.MB_JUMP_EAST, 1, 0)}
STILL, WANDER, ROTATE = 8, 2, 0x17


def board(*rows, objs=()):
    """The World of an ASCII map; `objs`: (local id, x, y, movement type) templates."""
    at = {(x, y): TILES[c] for y, r in enumerate(rows) for x, c in enumerate(r)}
    warps = [Warp(x, y, 0, 0, 0, 1) for y, r in enumerate(rows) for x, c in enumerate(r) if c == "D"]
    w = make_world({p: t[0] for p, t in at.items()}, warps, {p: t[1:] for p, t in at.items()}, len(rows[0]), len(rows))
    w.map.objects = [ObjectEvent(i, 0, x, y, 0, 0, 0, m) for i, x, y, m in objs]
    return w


def live(objs):
    return [Obj(i, x, y, 0, 0, False) for i, x, y, _ in objs]


def move(rows, at, d, stops=()):
    """One tile of movement `d` from (x, y, elevation): the new one, or None when refused (a ledge: over it)."""
    (x, y, el), (dx, dy) = at, D[d]
    for hop in (1, 2):
        x, y = x + dx, y + dy
        if not (0 <= y < len(rows) and 0 <= x < len(rows[0])):
            return None
        c = rows[y][x]
        if hop == 1 and LEDGE.get(c) == d:
            continue
        _, coll, elev = TILES[c]
        if coll or (x, y) in stops or c in LEDGE or (el and elev not in (0, 15) and elev != el):
            return None
        return x, y, el if elev == 15 else elev


def on_ice(rows, at):
    return rows[at[1]][at[0]] in "ijob"


def slide(rows, at, d, stops=()):
    """Every tile one press enters, [] when it does not move him."""
    run = []
    while (to := move(rows, at, d, stops)) is not None:
        run.append(to)
        at = to
        if not on_ice(rows, at):
            break
    return run


def reach(rows, start, stops=()):
    """Every tile some order of presses stops on."""
    seen, todo = {start}, [start]
    while todo:
        at = todo.pop()
        for d in D:
            if (run := slide(rows, at, d, stops)) and run[-1] not in seen:
                seen.add(run[-1])
                todo.append(run[-1])
    return {p[:2] for p in seen}


class Rink(GameSim):
    """One frame at a time: a tap another way only turns him, a step takes 16 frames (8 on ice or running), input is lost
    in a step, and on ice he moves the way he faces with none. `on_tile(sim)` runs as a tile is entered."""

    def __init__(self, rows, pos, facing="down", objs=(), on_tile=None, run=False, window=False):
        super().__init__(board(*rows, objs=objs), pos=pos, facing=facing)
        self.rows, self.on_tile, self.run, self.window = rows, on_tile, run, window
        self.s.objects = live(objs)
        self.s.elevation = TILES[rows[pos[1]][pos[0]]][2]
        self.busy = 0

    def go(self, d, frames):
        at = (self.s.x, self.s.y, self.s.elevation)
        to = move(self.rows, at, d, {(o.x, o.y) for o in self.s.objects})
        if to is None:
            return False
        self.s.x, self.s.y, self.s.elevation = to
        self.visited.append(to[:2])
        self.busy = frames - 1
        if self.on_tile:
            self.on_tile(self)
        return True

    def frame(self, key=None):
        if self.s.mode != "overworld":
            return
        if self.busy:
            self.busy -= 1
        elif on_ice(self.rows, (self.s.x, self.s.y)) and self.go(self.s.facing, 8):
            pass
        elif key and key != self.s.facing:
            self.s.facing, self.busy = key, 7
        elif key:
            self.go(key, 8 if self.run else 16)

    def press(self, seq):
        k = seq[0]
        self.presses.append(k.keys[0].lower())
        self.seqs.append(k.hold)
        for _ in range(k.hold):
            self.frame(k.keys[0].lower())
        self.advance(k.release)

    def advance(self, n):
        for _ in range(n):
            self.frame()

    def read(self, a, b=None):
        if a == AVATAR:
            return bytes([0x21])
        if a == AVATAR + 3:
            return bytes([1 if self.busy else 0])
        s = super().read(a, b)
        if self.window and not isinstance(a, int):      # TrySpawnObjectEvents: only objects near him are loaded
            s.objects = [o for o in s.objects if -9 <= o.x - s.x <= 10 and -7 <= o.y - s.y <= 9]
        return s


def walk(sim, *goal, ex=None, **kw):
    ex = ex or make(sim)
    if ex.profile.symbols == {} and sim.run:
        ex = make(sim, profile(timing=True))
    return ex.walk_to(*goal, **kw)


def ok(r, sim, *goal):
    return (r["status"], r["reason"], sim.s.x, sim.s.y) == ("done", "reached", *goal)


# -- the planner -------------------------------------------------------------------------------------------------------

PUZZLE = ("#######",
          "#iiii.#",
          "#iii#i#",
          "#iiiii#",
          "#i#iii#",
          "#.iiii#",
          "#######")


def test_a_puzzle_of_several_slides_is_planned_and_walked():
    p = plan_path(board(*PUZZLE), (1, 5), 3, (5, 1), [])
    at = (1, 5, 3)
    for i, d in enumerate(p):
        run = [t[:2] for t in slide(PUZZLE, at, d)]
        assert p.slides.get(i, run) == run
        at = slide(PUZZLE, at, d)[-1]
    assert at[:2] == (5, 1) and len(p) > 1 and p.slides
    sim = Rink(PUZZLE, (1, 5))
    assert ok(walk(sim, 5, 1), sim, 5, 1)


def test_ice_that_never_stops_him_on_the_goal_is_unreachable_and_says_why():
    rows = (".iii.", "#####")
    sim = Rink(rows, (0, 0))
    r = walk(sim, 2, 0)
    assert (r["status"], r["reason"]) == ("failed", "unreachable") and sim.presses == []
    assert "on ice you slide on until something stops you" in r["hint"]
    assert "ice" not in walk(Rink(("..#.",), (0, 0)), 3, 0)["hint"]


def test_ice_run_ends():
    run = lambda *rows, at=(1, 0, 3), d="right", stops=(), closed=frozenset(): ice_run(  # noqa: E731
        board(*rows), *at, d, stops, closed)
    assert run(".ii.") == [(2, 0, 3), (3, 0, 3)]                            # off the ice
    assert run("....") == run(".i#.") == [] and run(".ii#") == [(2, 0, 3)]    # not on it; a wall
    assert run(".iii") == [(2, 0, 3), (3, 0, 3)]                            # the map border
    assert run(".iii.", stops={(3, 0)}) == [(2, 0, 3)]                      # an object
    assert run(".iii.", closed={((2, 0), "right")}) == [(2, 0, 3)]          # an edge found refused
    assert run(".iij4") == [(2, 0, 3)]                                      # another elevation
    assert run(".iobj4") == [(2, 0, 0), (3, 0, 0), (4, 0, 4), (5, 0, 4)]    # a 0 tile resets it, a 15 one keeps it
    assert run(".i>.") == [(3, 0, 3)] and run(".i>ii.") == [(3, 0, 3), (4, 0, 3), (5, 0, 3)]     # over a ledge
    assert run(".i<.") == []                                                # a ledge's wrong side is a wall
    assert run(".i>#") is None                                              # over a ledge onto what is no landing


def test_a_ledge_at_the_end_of_a_slide_is_walked():
    rows = (".ii>.", "#####")
    assert plan_path(board(*rows), (0, 0), 3, (4, 0), []) == ["right"]
    sim = Rink(rows, (0, 0), "right")
    assert ok(walk(sim, 4, 0), sim, 4, 0)
    assert plan_path(board(*rows), (4, 0), 3, (0, 0), []) is None


@pytest.mark.parametrize("wall", [False, True])
def test_sideways_stairs_at_the_end_of_a_slide(wall):
    """The stairs turn the last press diagonal; a landing in a wall is refused, never planned as a stop."""
    w = board("..." + ("#" if wall else ".") + ".", ".ii..")
    plain = w.behavior
    w.behavior = lambda x, y: B.MB_SIDEWAYS_STAIRS_LEFT_SIDE if (x, y) == (3, 1) else plain(x, y)
    assert ice_run(w, 1, 1, 3, "right", ()) == (None if wall else [(2, 1, 3), (3, 0, 3)])


def test_a_rotating_trainer_is_a_wall_and_ends_a_slide():
    objs = [(1, 3, 0, ROTATE)]
    rows = (".iii.", "##.##")
    assert plan_path(board(*rows, objs=objs), (0, 0), 3, (2, 1), live(objs)) == ["right", "down"]
    assert plan_path(board("....", "####", objs=objs[:1]), (0, 0), 3, (2, 0), live(objs)) == ["right"] * 2
    assert plan_path(board(".....", "#####", objs=objs), (0, 0), 3, (4, 0), live(objs)) is None


@pytest.mark.parametrize("kw", [
    {"sight": {(2, 0)}}, {"walls": {(2, 0)}}, {"triggers": {(2, 0): {3}}}, {"triggers": {(2, 0): {0}}}],
    ids=["sight", "double battle", "trigger", "trigger at any elevation"])
def test_a_tile_a_slide_only_crosses_costs_as_one_stepped_on(kw):
    rows = (".iiii.", ".####.", "......")
    assert plan_path(board(*rows), (0, 0), 3, (5, 0), []) == ["right"]
    seen: list = []
    p = plan_path(board(*rows), (0, 0), 3, (5, 0), [], crossed=seen, **kw)
    assert p == ["down"] * 2 + ["right"] * 5 + ["up"] * 2 and (2, 0) not in {t[:2] for t in seen}
    only = plan_path(board(rows[0]), (0, 0), 3, (5, 0), [], crossed=seen, **kw)      # no other way: crossed, and told
    assert only == ["right"] and seen == [(x, 0, 3) for x in range(1, 6)]


def test_a_trigger_at_another_elevation_costs_a_slide_nothing():
    assert plan_path(board(".iiii.", ".####.", "......"), (0, 0), 3, (5, 0), [], triggers={(2, 0): {4}}) == ["right"]


@pytest.mark.parametrize("end", ["h", "w0", "D"])
def test_a_slide_never_ends_on_a_hole_water_or_a_warp_on_the_way(end):
    """The slide right would end there; the goal below is reached round it (a hole and water: only round it)."""
    if end == "w0":
        w = board("oi" + ".", "...")
        w.behavior = lambda x, y, real=w.behavior: B.MB_OCEAN_WATER if (x, y) == (2, 0) else real(x, y)
    else:
        w = board(".i" + end, "...")
    assert plan_path(w, (0, 0), 3, (2, 1), []) == ["down", "right", "right"]
    p = plan_path(w, (0, 0), 3, (2, 0), [])
    assert p is None if end == "w0" else p[-1] in ("right", "up")               # named as the goal, a hole or warp is taken


def test_a_slide_over_a_ledge_onto_an_object_is_no_stop_before_it():
    objs = [(1, 4, 0, STILL)]
    assert plan_path(board(".ii>.", "##.##", objs=objs), (0, 0), 3, (2, 1), live(objs)) is None


def test_a_blocked_edge_ends_a_slide_and_opens_what_it_stops_beside():
    rows = (".iiii", "##.##")
    assert plan_path(board(*rows), (0, 0), 3, (2, 1), []) is None
    assert plan_path(board(*rows), (0, 0), 3, (2, 1), [], blocked_edges={((2, 0), "right")}) == ["right", "down"]


def test_way_is_the_list_of_its_presses():
    p = plan_path(board("...."), (0, 0), 3, (2, 0), [])
    assert isinstance(p, Way) and p == ["right"] * 2 and p.slides == {}


def _random_rink(rng, chars):
    w, h = rng.randint(3, 8), rng.randint(3, 7)
    rows = tuple("".join(rng.choice(chars) for _ in range(w)) for _ in range(h))
    open_ = [(x, y) for y in range(h) for x in range(w) if rows[y][x] in ".i"]
    objs = [(n + 1, x, y, rng.choice((STILL, ROTATE)))
            for n, (x, y) in enumerate(rng.sample(open_, min(len(open_), rng.randint(0, 3))))]
    taken = {(x, y) for _, x, y, _ in objs}
    # an object on a ledge's landing is its own case below
    if any(0 <= y + dy < h and 0 <= x + dx < w and LEDGE.get(rows[y - dy][x - dx] if 0 <= y - dy < h and 0 <= x - dx < w
                                                             else "") for x, y in taken for dx, dy in D.values()):
        return None
    starts = [p for p in open_ if p not in taken]
    return (rows, objs, taken, rng.choice(starts)) if starts else None


@pytest.mark.parametrize("chars", ["#iiii.", "#iiiiiii.", "#iiiijo0b4.", "#iiii.v<>^"], ids=["mixed", "icy", "elevations", "ledges"])
def test_the_planner_reaches_what_a_brute_force_search_reaches(chars):
    rng = random.Random(chars)
    n = goals = 0
    while n < 120:
        if (r := _random_rink(rng, chars)) is None:
            continue
        rows, objs, taken, start = r
        n += 1
        w, at0 = board(*rows, objs=objs), (*start, 3)
        want = _reach_safe(rows, at0, taken)
        for y in range(len(rows)):
            for x in range(len(rows[0])):
                if (x, y) in taken or (x, y) == start:
                    continue
                p = plan_path(w, start, 3, (x, y), live(objs))
                assert (p is not None) == ((x, y) in want), (rows, objs, start, (x, y), p)
                if p is None:
                    continue
                goals += 1
                at = at0
                for i, d in enumerate(p):                # and it is what the game does with those presses
                    run = slide(rows, at, d, taken)
                    assert run, (rows, objs, start, (x, y), p, i)
                    assert p.slides.get(i, [run[-1][:2]]) == [t[:2] for t in run], (rows, objs, start, (x, y), p, i)
                    at = run[-1]
                assert at[:2] == (x, y), (rows, objs, start, (x, y), p)
    assert goals > 200


def _reach_safe(rows, start, stops):
    """`reach` without the presses that carry him over a ledge onto no landing: the game jumps there, no plan does."""
    def bad(at, d):
        while True:
            x, y = at[0] + D[d][0], at[1] + D[d][1]
            if 0 <= y < len(rows) and 0 <= x < len(rows[0]) and LEDGE.get(rows[y][x]) == d and move(rows, at, d, stops) is None:
                return True
            to = move(rows, at, d, stops)
            if to is None or not on_ice(rows, to):
                return False
            at = to
    seen, todo = {start}, [start]
    while todo:
        at = todo.pop()
        for d in D:
            if not bad(at, d) and (run := slide(rows, at, d, stops)) and run[-1] not in seen:
                seen.add(run[-1])
                todo.append(run[-1])
    return {p[:2] for p in seen}


# -- the walker --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("run", [False, True], ids=["tapped", "held"])
def test_random_rinks_are_walked_where_the_plan_says(run):
    rng, n = random.Random(7), 0
    while n < 60:
        r = _random_rink(rng, "#iiiiii..")
        if r is None:
            continue
        rows, objs, taken, start = r
        ends = sorted(reach(rows, (*start, 3), taken) - {start})
        if not ends:
            continue
        n += 1
        goal = rng.choice(ends)
        sim = Rink(rows, start, rng.choice(list(D)), objs, run=run)
        if rows[start[1]][start[0]] == "i":
            sim.s.facing = next((d for d in D if move(rows, (*start, 3), d, taken) is None), None)   # he stands: held by something
            if sim.s.facing is None:
                continue
        res = walk(sim, *goal, max_steps=400)
        assert ok(res, sim, *goal), (rows, objs, start, goal, res)


def test_on_ice_the_press_that_turns_him_starts_the_slide():
    rows = ("#i#", "#i#", "#i.")
    sim = Rink(rows, (1, 2), "down")
    r = walk(sim, 1, 0)
    assert ok(r, sim, 1, 0) and sim.presses == ["up"] and r["steps"] == 1
    sim = Rink(rows, (1, 0), "up")                 # and off it sideways: a slide, then a turn that is a step
    assert ok(walk(sim, 2, 2), sim, 2, 2) and sim.visited == [(1, 1), (1, 2), (2, 2)]


def test_running_holds_the_button_up_to_the_ice_and_after_it():
    rows = ("......iiii......", "#" * 16)
    sim = Rink(rows, (0, 0), "right", run=True)
    r = walk(sim, 15, 0)
    assert ok(r, sim, 15, 0) and sim.visited == [(x, 0) for x in range(1, 16)]
    assert len(sim.presses) == 3 and sim.seqs[1] == 6                   # held, one tap onto the ice, held


@pytest.mark.parametrize("fight", [False, True])
def test_a_slide_across_a_trainer_s_sight_stops_before_the_press(fight):
    sim = Rink((".iiii.",), (0, 0), "right")
    ex = make(sim)
    sees(ex, (3, 0))
    r = walk(sim, 5, 0, ex=ex, fight_trainers=fight)
    if fight:
        assert ok(r, sim, 5, 0) and r["trainers"]["on_path"]
    else:
        assert r["reason"] == "trainer_ahead" and "(3, 0)" in r["hint"] and sim.presses == []


def test_a_slide_onto_grass_stops_for_the_encounter_check():
    sim = Rink((".iig.",), (0, 0), "right")
    ex = make(sim)
    ex.encounter_check = lambda s, confirm, method="land": None if confirm else "encounter_at_risk: no balls"
    assert walk(sim, 4, 0, ex=ex)["reason"] == "encounter_at_risk" and sim.presses == []
    assert ok(walk(sim, 4, 0, ex=ex, confirm=True), sim, 4, 0)


def test_a_trigger_a_slide_only_crosses_is_told():
    sim = Rink((".iiii.",), (0, 0), "right")
    r = _with_triggers(sim, _trig((3, 0))).walk_to(5, 0)
    assert [t["at"] for t in r["triggers_on_path"]] == [[3, 0]]


def _npc_on(tile, when, off=None):
    """A wandering NPC steps onto `tile` when he enters `when` (and off when he presses again, `off`)."""
    def on_tile(sim):
        if (sim.s.x, sim.s.y) == when:
            sim.s.objects = [Obj(4, *tile, 0, 0, False)]
    return on_tile


def test_a_slide_an_npc_cut_short_goes_on_when_it_walked_off():
    rows = (".iiiiii.", "########")
    objs = [(4, 0, 1, WANDER)]
    sim = Rink(rows, (0, 0), "right", objs, on_tile=_npc_on((5, 0), (2, 0)))
    presses = sim.press

    def press(seq):
        if sim.presses:
            sim.s.objects = [Obj(4, 0, 1, 0, 0, False)]
        presses(seq)
    sim.press = press
    assert ok(walk(sim, 7, 0), sim, 7, 0) and len(sim.presses) == 2


def test_a_slide_an_npc_keeps_short_is_planned_from_there():
    rows = (".iiiiii.",
            "###.###.",
            "###.....")
    objs = [(4, 0, 1, WANDER)]
    sim = Rink(rows, (0, 0), "right", objs, on_tile=_npc_on((4, 0), (2, 0)))
    r = walk(sim, 7, 2)
    assert ok(r, sim, 7, 2) and sim.visited[:4] == [(1, 0), (2, 0), (3, 0), (3, 1)]


def test_a_slide_cut_short_on_a_later_tile_of_the_plan_is_no_overshot():
    """The plan crosses the goal, then comes back to stop on it; an NPC stops him there the first time."""
    objs = [(1, 0, 2, STILL), (2, 0, 1, STILL), (4, 2, 2, WANDER)]
    rows = (".ii", "iii", "ii#")
    assert plan_path(board(*rows, objs=objs), (0, 0), 3, (1, 0), live(objs)) == ["right", "down", "left", "up"]
    sim = Rink(rows, (0, 0), "right", objs)
    sim.on_tile = lambda sim: setattr(sim.s, "objects", [*live(objs[:2]), Obj(4, 2, 0, 0, 0, False)])
    assert ok(walk(sim, 1, 0), sim, 1, 0)


def test_an_npc_that_stays_in_the_only_way_ends_the_walk_named():
    objs = [(4, 0, 1, WANDER)]
    sim = Rink((".iiiiii.", "########"), (0, 0), "right", objs, on_tile=_npc_on((5, 0), (2, 0)))
    r = walk(sim, 7, 0)
    assert (r["status"], r["reason"]) == ("failed", "blocked") and (sim.s.x, sim.s.y) == (4, 0)
    assert r["blocked_by"] == [{"local_id": 4, "at": [5, 0]}] and len(sim.presses) < 8


def test_a_slide_that_goes_past_the_planned_end_is_overshot():
    """A still object that was read there is gone: nothing past it was checked."""
    objs = [(1, 3, 0, STILL)]
    sim = Rink((".iiiiii.", "##.#####"), (0, 0), "right", objs)
    sim.on_tile = lambda s: setattr(s.s, "objects", [])
    r = walk(sim, 2, 1)
    assert (r["status"], r["reason"]) == ("interrupted", "overshot") and (sim.s.x, sim.s.y) == (7, 0)


FAR = ("." + "i" * 14 + ".", "#" * 12 + "." + "#" * 3)       # the object at (13, 0) stops him over (12, 1)


@pytest.mark.parametrize("window", [False, True])
def test_a_slide_ended_by_an_object_not_loaded_yet_is_planned(window):
    sim = Rink(FAR, (0, 0), "right", [(1, 13, 0, STILL)], window=window)
    assert ok(walk(sim, 12, 1), sim, 12, 1)


def test_an_object_not_loaded_yet_that_cuts_a_slide_short_is_planned_round():
    rows = ("." + "i" * 14 + ".", "#" * 12 + ".##.", "#" * 12 + "....")
    sim = Rink(rows, (0, 0), "right", [(1, 13, 0, STILL)], window=True)
    assert ok(walk(sim, 15, 2), sim, 15, 2)


@pytest.mark.parametrize("mode,text,reason", [("battle", None, "battle"), ("dialogue", "Hey, you!", "dialogue")])
def test_what_starts_on_a_slide_stops_the_walk(mode, text, reason):
    def on_tile(sim):
        if (sim.s.x, sim.s.y) == (3, 0):
            sim.s.mode, sim.s.text = mode, text
    sim = Rink((".iiiiii.",), (0, 0), "right", on_tile=on_tile)
    r = walk(sim, 7, 0)
    assert (r["status"], r["reason"]) == ("interrupted", reason) and len(sim.presses) == 1 and r["steps"] == 1


# -- step --------------------------------------------------------------------------------------------------------------

def test_step_onto_ice_reports_the_whole_slide():
    for facing in ("right", "up"):
        sim = Rink((".iiii.",), (0, 0), facing)
        r = make(sim).step("right", 1)
        assert r["reason"] == "overshot" and r["moved"] == {"from": [0, 0], "to": [5, 0]} and r["steps"] == 5
    sim = Rink((".i#",), (0, 0), "right")
    assert make(sim).step("right", 1)["reason"] == "stepped" and sim.s.x == 1


def test_step_on_ice_moves_once_whether_it_turned_him_or_not():
    sim = Rink(("#i#", "#i#", "#i#", "#.#"), (1, 0), "up")
    r = make(sim).step("down", 1)
    assert sim.presses == ["down"] and (sim.s.x, sim.s.y) == (1, 3) and r["steps"] == 3


def test_step_judges_every_tile_of_the_slide_before_the_press():
    for at in ((3, 0), (5, 0)):
        sim = Rink((".iiii.",), (0, 0), "right")
        ex = make(sim)
        sees(ex, at)
        assert ex.step("right")["reason"] == "trainer_ahead" and sim.presses == []
    for end in "Dh":
        sim = Rink((".ii" + end,), (0, 0), "right")
        assert make(sim).step("right")["reason"] == "warp_ahead" and sim.presses == [], end


def test_step_s_slide_ends_at_an_object_that_stands():
    objs = [(1, 3, 0, ROTATE)]
    sim = Rink((".iiii.",), (0, 0), "right", objs)
    ex = make(sim)
    sees(ex, (4, 0))                               # past the object: never entered
    assert ex.step("right")["reason"] == "overshot" and sim.s.x == 2


# -- the water's edge ----------------------------------------------------------------------------------------------------

def test_a_surfer_who_gets_off_onto_ice_slides():
    w = board("wwii.", "wwwww")
    p = plan_path(w, (0, 0), 1, (4, 0), [], swim=True)
    assert p == ["right", "right"] and p.slides == {1: [(2, 0), (3, 0), (4, 0)]}
    assert plan_path(w, (4, 0), 3, (0, 0), []) is None                       # and none slides back onto the water
    assert ice_run(w, 3, 0, 3, "left", ()) == [(2, 0, 3)]


# -- a real map ----------------------------------------------------------------------------------------------------------

HNS = Path(__file__).resolve().parent.parent / "roms" / "pokemon-hns-79ee6df0"
DOOR, LEADER = (12, 28), (12, 5)


def _ascii(w):
    def char(x, y):
        _, coll, elev = w.tile(x, y)
        return "#" if coll else ({3: "i"} if w.behavior(x, y) == B.MB_ICE else {3: ".", 4: "4"})[elev]
    return tuple("".join(char(x, y) for x in range(w.width)) for y in range(w.height))


def _gym():
    from pipeline.exec.travel import _template_objs
    from pipeline.rom.extract.maps import list_maps
    from pipeline.rom.profile import load_profile
    from pipeline.world.graph import _make_world, map_source
    from pipeline.world.mapdata import map_format
    from pipeline.world.rom_image import RomImage

    roms = sorted((HNS / "rom").glob("*.gba"))
    if len(roms) != 1:
        pytest.skip("ROM not present")
    prof, rom = load_profile(HNS.name), RomImage(roms[0])
    m = next(m for m in list_maps(rom, prof) if (m.group, m.num) == (9, 1))
    w = _make_world(map_source(rom, m, fmt=map_format(prof)))
    return w, _template_objs(None, w)


def test_the_ice_gym_is_planned_from_the_door_to_the_leader_and_back():
    w, objs = _gym()
    for a, b in ((DOOR, LEADER), (LEADER, DOOR)):
        p = plan_path(w, a, 3, b, objs)
        assert p and len(p.slides) > 3


@pytest.mark.parametrize("a,b", [(DOOR, LEADER), (LEADER, DOOR)], ids=["in", "out"])
def test_the_ice_gym_is_walked_with_only_near_trainers_loaded(a, b):
    w, objs = _gym()
    sim = Rink(_ascii(w), a, "up", window=True)
    sim.world, sim.s.objects = w, objs
    ex = make(sim)
    ex._watchers = lambda s, world, objects=None: []          # every trainer beaten
    r = ex.walk_to(*b)
    assert ok(r, sim, *b), r
