"""A phone call that rings during a walk is read to its end and the goal goes on (Executor._through_lock, _read_call).
`Phone` is a field where stepping onto a tile starts a script of screens; every key press on a screen that does not wait
for A is counted as `blind`, every A on the free field as `stray` (it could talk to an NPC or take an item)."""
import json
import re
from types import SimpleNamespace as NS

import pytest

from pipeline import guide, mcp_server
from pipeline.exec.dialogue import MATCH_CALL_PRESSES
from pipeline.state.reader import CALL_UNREAD, Obj
from pipeline.world import behaviors as B
from pipeline.world.mapdata import Warp
from tests import test_field, test_pc, test_travel
from tests.test_executor import H, W, Sim, _trig, _with_triggers, make, make_world
from tests.test_run_recorder import events
from tests.test_run_recorder import make as make_rec
from tests.test_run_recorder import st as rec_state

CALL = "match_call"
HANG_UP = [(CALL, "", False), (None, "", False), (None, "", False)]


def ring(*pages):
    """One call: it rings, its "……" page, then each page printing before it waits for A, then the hang-up."""
    out = [(CALL, "", False), (CALL, "", True)]
    for p in pages:
        out += [(CALL, p, False), (CALL, p, True)]
    return out + HANG_UP


def box(text):
    return (None, text, "box")           # an ordinary message: only an A closes it


class Phone(Sim):
    """`rings`: {tile: a list of scripts, one per arrival}. A script is a list of (screen, text, waits) or of callables
    run on the way (a script that moves the player, a battle)."""

    def __init__(self, *a, rings=None, **kw):
        super().__init__(*a, **kw)
        self.rings = {t: list(v) for t, v in (rings or {}).items()}
        self.q, self.blind, self.stray, self.lost, self.a, self.reads = [], 0, 0, 0, 0, 0

    def settle(self):
        while self.q and callable(self.q[0]):
            self.q.pop(0)(self)

    def start(self, script):
        self.q = list(script)
        self.settle()

    def press(self, seq):
        key = seq[0].keys[0]
        if key not in ("Up", "Down", "Left", "Right"):
            self.presses.append(key)
            self.a += key == "A"
            if not self.q:
                self.stray += self.s.mode == "overworld"
            elif self.q[0][2] is True and key == "A":
                self.q.pop(0)
                self.settle()
            else:
                self.blind += 1
            return
        if self.q or self.s.mode != "overworld":
            self.presses.append(key)
            self.lost += 1
            return
        was = (self.s.x, self.s.y)
        super().press(seq)
        at = (self.s.x, self.s.y)
        if at != was and self.rings.get(at):
            self.start(self.rings[at].pop(0))

    def advance(self, n):
        super().advance(n)
        if self.q and self.q[0][2] is False:
            self.q.pop(0)
            self.settle()

    def read(self, c, p):
        self.reads += 1
        s = super().read(c, p)
        if self.q:
            s.mode, (s.screen, s.text, waits) = "dialogue", self.q[0][:3]
            s.call_waits, s.prompt_open = waits is True, waits == "prompt"
            s.call_unread = waits == "unread"
            s.box_sig = hash((self.a, s.text))
        return s

    def clean(self):
        return not (self.blind or self.stray)


def corridor(rings, **kw):
    cells = {(x, 1): (1, 0) for x in range(W)}
    return Phone(make_world(cells=cells), walls=set(cells), facing="right", rings=rings, **kw)


def texts(ex):
    return [(c["map"], c["at"], c["text"]) for c in ex.calls]


def dirs(sim):
    return [k for k in sim.presses if k != "A"]


# -- the goal goes on ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("at", [1, 2, 4])           # the first step, mid-walk, the last step
def test_a_call_on_the_way_is_read_and_the_walk_reaches_its_goal(at):
    sim = corridor({(at, 0): [ring("Hi!", "Bye.")]})
    ex = make(sim)
    r = ex.walk_to(4, 0)
    assert (r["status"], r["reason"], r["steps"]) == ("done", "reached", 4), r
    assert dirs(sim) == ["Right"] * 4 and sim.a == 3 and sim.clean() and sim.lost == 0
    assert texts(ex) == [("0.0", [at, 0], "Hi!\nBye.")]


def test_two_calls_in_one_walk():
    sim = corridor({(1, 0): [ring("One")], (3, 0): [ring("Two")]})
    ex = make(sim)
    r = ex.walk_to(4, 0)
    assert r["reason"] == "reached" and sim.clean()
    assert texts(ex) == [("0.0", [1, 0], "One"), ("0.0", [3, 0], "Two")]


def test_a_call_right_after_a_call_is_read_too():
    sim = corridor({(2, 0): [ring("One") + ring("Two")]})
    ex = make(sim)
    r = ex.walk_to(4, 0)
    assert r["reason"] == "reached" and sim.clean() and "One" in ex.calls[0]["text"] and "Two" in ex.calls[-1]["text"]


def test_calls_on_the_same_tile_in_successive_walks_are_never_a_repeated_stop():
    sim = corridor({(2, 0): [ring("One"), ring("Two"), ring("Three")]})
    ex = make(sim)
    for goal in (4, 0, 4):
        r = ex.walk_to(goal, 0)
        assert r["reason"] == "reached" and "repeated_stop" not in r, r
    assert [c["text"] for c in ex.calls] == ["One", "Two", "Three"] and sim.clean()


def test_a_call_that_stops_the_walk_twice_on_one_tile_is_no_repeated_stop():
    """The budget runs out both times: the stop is a call's, not a scripted one of this tile."""
    endless = [(CALL, f"p{i}", True) for i in range(300)]
    sim = corridor({(2, 0): [endless, endless]})
    ex = make(sim)
    for _ in range(2):
        r = ex.walk_to(4, 0)
        assert r["reason"] == "dialogue" and "repeated_stop" not in r and "scripted stop" not in r["hint"]
        sim.q, sim.s.x = [], 0


def test_max_steps_counts_the_steps_and_never_a_calls_presses():
    sim = corridor({(1, 0): [ring(*"abcdef")]})
    r = make(sim).walk_to(4, 0, max_steps=3)
    assert (r["reason"], r["steps"], sim.s.x) == ("step_budget", 3, 3)
    sim = corridor({(1, 0): [ring(*"abcdef")]})
    assert make(sim).walk_to(4, 0, max_steps=4)["reason"] == "reached"


@pytest.mark.parametrize("count, at", [(1, 1), (3, 1), (3, 3)])
def test_step_reads_a_call_and_takes_its_count(count, at):
    sim = corridor({(at, 0): [ring("Hi!")]})
    ex = make(sim)
    r = ex.step("right", count)
    assert (r["status"], r["reason"], r["steps"], sim.s.x) == ("done", "stepped", count, count), r
    assert texts(ex) == [("0.0", [at, 0], "Hi!")] and sim.clean() and sim.lost == 0


def test_a_call_as_the_last_step_lands_on_grass_is_read_in_the_settle():
    """The lock comes after the walk's own read: _settle_step meets it on an encounter tile."""
    sim = Phone(make_world({(2, 0): B.MB_TALL_GRASS}), facing="right")
    seen = {"n": 0}

    def late(sim):
        if sim.s.x == 2 and not sim.q:
            seen["n"] += 1
            if seen["n"] == 2:               # not in the press's own landing wait: one poll later
                sim.start(ring("Hi!"))
    sim.after_advance = late
    ex = make(sim)
    r = ex.walk_to(2, 0, confirm=True)
    assert (r["status"], r["reason"]) == ("done", "reached") and texts(ex) == [("0.0", [2, 0], "Hi!")] and sim.clean()


# -- it stops as before ---------------------------------------------------------------------------------------------------

def battle(sim):
    sim.s.mode = "battle"


def test_a_battle_on_the_step_after_a_call_and_right_behind_one_stops_the_walk():
    sim = corridor({(1, 0): [ring("Hi!")], (2, 0): [[battle]]})
    ex = make(sim)
    r = ex.walk_to(4, 0)
    assert (r["status"], r["reason"], r["steps"]) == ("interrupted", "battle", 2) and len(ex.calls) == 1 and sim.clean()
    sim = corridor({(2, 0): [ring("Hi!") + [battle]]})
    ex = make(sim)
    r = ex.walk_to(4, 0)
    assert (r["reason"], r["steps"]) == ("battle", 2) and len(ex.calls) == 1 and sim.clean()


@pytest.mark.parametrize("walk", [lambda ex: ex.walk_to(4, 0), lambda ex: ex.step("right", 4)])
@pytest.mark.parametrize("script, said", [
    (ring("Come over?") + [(None, "Come over?", "prompt")], "Come over?"),               # a question after it
    ([(CALL, "Trade?", False), (CALL, "Trade?", "prompt")], "Trade?"),                    # one over its own window
    (ring("Hi!") + [box("You got a Potion!")], "You got a Potion!"),                      # another message box
    (ring("Hi!") + [(None, "", "prompt")], None),                                         # a list with no text
])
def test_a_question_or_a_message_after_a_call_stops_unpressed(walk, script, said):
    sim = corridor({(2, 0): [script]})
    ex = make(sim)
    r = walk(ex)
    assert r["status"] == "interrupted" and r["reason"] in ("dialogue", "choice_prompt"), r
    assert sim.clean() and sim.q and sim.s.x == 2 and dirs(sim) == ["Right"] * 2       # still open, nothing answered
    assert said is None or said in r["hint"]
    assert len(ex.calls) == 1


def test_an_ordinary_message_is_not_pressed_and_logs_no_call():
    sim = corridor({(2, 0): [[box("Wait! Come see the Gym first.")]]})
    ex = make(sim)
    r = ex.walk_to(4, 0)
    assert r["reason"] == "dialogue" and "Wait!" in r["hint"] and sim.a == 0 and not getattr(ex, "calls", None)
    sim = corridor({(2, 0): [[(None, "", "hold")]]})              # a silent lock
    ex = make(sim)
    assert ex.walk_to(4, 0)["status"] == "interrupted" and sim.a == 0 and not getattr(ex, "calls", None)


@pytest.mark.parametrize("script", [
    [(CALL, f"page {i}", True) for i in range(500)],                     # always a new page
    [(CALL, "same", True)] * 500,                                        # A moves nothing on
    [(CALL, "stuck printing", "hold")],                                  # never waits for A
    ring("Hi!")[:-2] + [(None, "", "hold")],                             # the lock never ends after it
])
def test_a_call_that_never_ends_is_bounded(script):
    sim = corridor({(2, 0): [script]})
    r = make(sim).walk_to(4, 0)
    assert r["status"] == "interrupted" and r["reason"] in ("dialogue", "script_lock"), r
    assert sim.a <= MATCH_CALL_PRESSES and sim.reads < 400 and sim.clean() and sim.s.x == 2


def _to(x, y, num=0):
    def go(sim):
        sim.s.x, sim.s.y, sim.s.map_num = x, y, num
    return go


@pytest.mark.parametrize("where", [(6, 0), (2, 0, 9)])
@pytest.mark.parametrize("walk", [lambda ex: ex.walk_to(4, 0), lambda ex: ex.step("right", 4)])
def test_a_script_that_moves_the_player_after_a_call_stops_the_goal(walk, where):
    sim = corridor({(2, 0): [ring("Hi!") + [_to(*where)]]})
    ex = make(sim)
    r = walk(ex)
    assert (r["status"], r["reason"]) == ("interrupted", "moved") and "phone call" in r["hint"], r
    assert dirs(sim) == ["Right"] * 2 and sim.clean() and ex.calls[0]["at"] == [2, 0]


def test_a_call_whose_text_the_profile_cannot_read_keeps_the_old_stop():
    """No text-printer record: the reader names no match_call screen, only call_unread."""
    sim = corridor({(2, 0): [[(None, "", "unread")]]})
    ex = make(sim)
    r = ex.walk_to(4, 0)
    assert r["status"] == "interrupted" and r["reason"] == "dialogue" and "repeated_stop" not in r
    assert sim.a == 0 and not getattr(ex, "calls", None)


def test_a_calls_script_that_arms_a_trigger_is_seen_by_the_rest_of_the_walk():
    sim = corridor({(1, 0): [ring("Hi!")]})
    ex = _with_triggers(sim, _trig((6, 0)))
    n, real = [], ex._step_triggers
    ex._step_triggers = lambda s: n.append(1) or real(s)
    assert ex.walk_to(4, 0)["reason"] == "reached" and len(n) == 2      # at the start, and after the call


# -- no cost on ordinary steps -----------------------------------------------------------------------------------------------

def test_ordinary_steps_cost_no_read_press_or_frame_more(monkeypatch):
    def run(ex, sim):
        return ex.walk_to(5, 0)["steps"], ex.step("left", 2)["steps"], sim.reads, sim.presses, sim.advances
    sim = corridor({})
    now = run(make(sim), sim)
    from pipeline.exec.executor import Executor
    monkeypatch.setattr(Executor, "_through_lock",               # the code before: only a silent lock was waited out
                        lambda self, st, frames=120: (self._await_battle(st, frames) if self._locked(st) else st, None), raising=False)
    sim = corridor({})
    assert run(make(sim), sim) == now and now[3] == ["Right"] * 5 + ["Left"] * 2


# -- a press the call swallowed ------------------------------------------------------------------------------------------------

def _late(sim, tile, script):
    """The call locks the field only when the next direction is pressed: that press is lost in it."""
    real = sim.press

    def press(seq):
        if (sim.s.x, sim.s.y) == tile and not sim.q and seq[0].keys[0] != "A" and script:
            sim.start(script.pop(0))
        real(seq)
    sim.press = press
    return sim


def test_a_walk_goes_on_after_a_call_swallowed_one_press():
    sim = _late(corridor({}), (2, 0), [ring("Hi!")])
    ex = make(sim)
    r = ex.walk_to(4, 0)
    assert r["reason"] == "reached" and sim.lost == 1 and sim.clean() and len(ex.calls) == 1


def test_step_goes_on_after_a_call_swallowed_its_press():
    """Not "blocked: a wall or something not in the map data": nothing refused the step."""
    sim = _late(corridor({}), (1, 0), [ring("Hi!")])
    ex = make(sim)
    r = ex.step("right", 3)
    assert r["reason"] != "blocked", r


def test_a_press_a_call_swallowed_is_no_bump_after_a_turn():
    """A corner: the lost press and the tap that only turns him are no refused step; the only way stays open."""
    cells = {(x, y): (1, 0) for x in range(W) for y in range(1, H) if x != 2}
    sim = _late(Phone(make_world(cells=cells), walls=set(cells), facing="right"), (2, 0), [ring("Hi!")])
    real = sim.step

    def step(key, tiles=1):
        if sim.s.facing != key.lower():
            sim.s.facing = key.lower()              # a tap another way only turns him
        else:
            real(key, tiles)
    sim.step = step
    r = make(sim).walk_to(2, 3)
    assert (r["status"], r["reason"]) == ("done", "reached"), r


# -- goals built on the walk ------------------------------------------------------------------------------------------------------

def test_heal_at_center_reaches_the_nurse_through_a_call():
    sim = Phone(test_field.make_world(test_field.CENTER_WORLD), pos=(0, 4), facing="right", party=(3,),
                rings={(2, 4): [ring("Hi!")]})
    sim.s.map_num = 5
    sim.s.objects = [Obj(1, 3, 2, 0, 0, False)]
    ex = make(sim)
    ex._nav = lambda: NS(places=test_field.PLACES, triggers={}, map_names={})
    ex.save_game = lambda: {"status": "done", "reason": "saved", "saved": True}
    said = []

    def interact(direction=None):
        sim.start([(None, "Would you like to rest your Pokemon?", "prompt")])
        said.append((sim.s.x, sim.s.y))
        return {"status": "interrupted", "reason": "choice_prompt", "steps": 2,
                "hint": "Would you like to rest your Pokemon?"}

    def choose(option):
        sim.q, sim.s.party[0].hp = [], 20
        return {"status": "done", "reason": "closed", "steps": 2, "hint": "We hope to see you again!"}
    ex.interact, ex.choose = interact, choose
    r = ex.heal_at_center()
    assert (r["status"], r["reason"]) == ("done", "healed"), r
    assert said == [(3, 4)] and len(ex.calls) == 1 and sim.clean()


class _Travel(test_travel.Sim):
    """test_travel's scripted trip with the real walk_to under it."""

    def __init__(self, phone):
        super().__init__()
        self.phone, self.s, self.ex = phone, phone.s, make(phone)

    def _state(self):
        return self.phone.read(None, None)

    def walk_to(self, x, y, **kw):
        self.walks.append((x, y))
        return self.ex.walk_to(x, y, **kw)


def test_travel_to_goes_through_its_warp_after_a_call():
    phone = Phone(make_world(warps=[Warp(3, 3, 0, 0, 0, 1)]), rings={(2, 0): [ring("Hi!")], (0, 2): [ring("Hi!")]})

    def hook(sim, key):
        sim.step(key)
        if (sim.s.x, sim.s.y, sim.s.map_num) == (3, 3, 0):
            sim.s.map_num, sim.s.x, sim.s.y = 1, 1, 1
        return True
    phone.hook = hook
    phone.s.badges = [1]
    sim = _Travel(phone)
    r = sim.travel_to([0, 1])
    assert (r["status"], r["reason"]) == ("done", "reached") and len(sim.walks) == 1, r
    assert len(sim.ex.calls) == 1 and phone.clean()


def test_pc_deposit_reaches_the_pc_through_a_call():
    g = test_pc.PcGame(test_pc.party3())
    ex, _ = test_pc.held_pc_exec(g, 2, leaves_after=0)
    del ex.walk_to
    world = ex.world_cache.get()
    phone = Phone(world, pos=(10, 4), facing="up", rings={(10, 3): [ring("Hi!")]})
    at_pc = {"on": False}
    base = g.state

    def read(c, p):
        s = base()
        if at_pc["on"]:
            return s
        t = phone.read(c, p)
        for k in ("mode", "text", "x", "y", "prompt_open"):
            setattr(s, k, getattr(t, k))
        s.screen, s.call_waits, s.box_sig, s.objects = t.screen, t.call_waits, t.box_sig, []
        return s
    g.state = lambda: read(None, None)
    g_press, g.advance = g.press, phone.advance
    g.press = lambda seq: g_press(seq) if at_pc["on"] else phone.press(seq)
    opened = ex.interact
    ex.interact = lambda face: at_pc.update(on=True) or opened(face)
    r = ex.pc_deposit(2, 1)
    assert (r["status"], r["reason"]) == ("done", "deposited"), r
    assert (phone.s.x, phone.s.y) == (10, 2) and len(ex.calls) == 1 and phone.clean() and g.bad == []


# -- the result and the log --------------------------------------------------------------------------------------------------------

def _logged(tmp_path, monkeypatch, ex, fn, tool="walk_to"):
    """(result, dialogue events) of `fn` through the MCP layer's own wrapping and the recorder."""
    rec, d = make_rec(tmp_path, [rec_state(map_=(0, 0), xy=(0, 0)), rec_state(map_=(0, 0), xy=(4, 0))])
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: None)
    monkeypatch.setattr(mcp_server, "_recorder", lambda: rec)
    monkeypatch.setitem(mcp_server._ctx, "executor", ex)
    out = mcp_server._play(tool, {}, fn)
    return out, [e for e in events(d) if e["type"] == "dialogue"]


def test_the_result_lists_each_call_once_and_the_log_has_its_lines_and_tile(tmp_path, monkeypatch):
    ex = make(corridor({(1, 0): [ring("Hi!", "Bye.")], (3, 0): [ring("Again")]}))
    out, ev = _logged(tmp_path, monkeypatch, ex, lambda: ex.walk_to(4, 0))
    assert out["phone_calls"] == [{"map": "0.0", "at": [1, 0], "text": "Hi!\nBye."},
                                  {"map": "0.0", "at": [3, 0], "text": "Again"}]
    json.dumps(out["phone_calls"])
    assert [e["data"]["lines"] for e in ev] == [["Hi!", "Bye."], ["Again"]]
    assert all(e["data"]["phone_call"] for e in ev) and [e["xy"] for e in ev] == [[1, 0], [3, 0]]
    assert ex.calls == []                                                # not told again by the next tool


def test_a_walk_with_no_call_says_nothing_of_calls(tmp_path, monkeypatch):
    ex = make(corridor({}))
    out, ev = _logged(tmp_path, monkeypatch, ex, lambda: ex.walk_to(4, 0))
    assert "phone_calls" not in out and ev == []


def test_a_message_after_a_call_is_logged_apart_from_it(tmp_path, monkeypatch):
    ex = make(corridor({(2, 0): [ring("Hi!") + [box("You got a Potion!")]]}))
    _, ev = _logged(tmp_path, monkeypatch, ex, lambda: ex.walk_to(4, 0))
    assert [(e["data"]["lines"], e["data"].get("phone_call")) for e in ev] == [(["Hi!"], True), (["You got a Potion!"], None)]


@pytest.mark.parametrize("script", [
    [(CALL, "Trade?", False), (CALL, "Trade?", "prompt")],
    [(CALL, "stuck printing", "hold")],
])
def test_a_call_still_on_screen_when_the_walk_stops_is_logged_once(tmp_path, monkeypatch, script):
    ex = make(corridor({(2, 0): [script]}))
    out, ev = _logged(tmp_path, monkeypatch, ex, lambda: ex.walk_to(4, 0))
    assert out["phone_calls"] and sum(e["data"]["lines"] == [script[0][1]] for e in ev) == 1, ev


def test_the_guide_tells_of_phone_calls():
    text = re.sub(r"\s+", " ", str(guide.help_info("walking")))
    assert "phone_calls" in text and "read to its end" in text and "interrupted/moved" in text
    assert CALL_UNREAD
