"""Running is the player's choice (owner ruling, running spec 2026-11-20): the walker is exact whatever the run state,
and running() / set_running() track it like exp_share() / set_exp_share()."""
import pytest

from pipeline.emu.client import KeyPress
from pipeline.exec.executor import Executor
from pipeline.rom.profile import Profile, Symbol
from pipeline.world import behaviors as B
from tests.test_executor import DELTA, H, W, FakeCache, Sim, make_world

AVATAR, AUTORUN, SB2_PTR = 0x0200588C, 0x02001234, 0x030051BC
MSGS = {"on": "Auto Run Enabled.", "off": "Auto Run Disabled."}     # measured on Seaglass (profile mechanics.run)


class GameSim(Sim):
    """The base game's press model as far as known (expansion 1.9.3, not checked on Seaglass): a tap under 8 frames
    in a direction the player is not facing only turns him; otherwise a step starts on the press's first frame and
    lasts 8 frames running (auto-run on, or B held), 16 walking; a direction still held when a step lands chains the
    next. A press released before the current step lands is lost. R toggles auto-run and (Seaglass, measured live,
    `box`) opens "Auto Run Enabled." / "Auto Run Disabled.": nothing moves until A closes it."""

    def __init__(self, *a, auto=False, r_works=True, box=True, other_text=None, print_frames=30, a_closes=True, **kw):
        super().__init__(*a, **kw)
        self.auto, self.r_works, self.box, self.other_text = auto, r_works, box, other_text
        self.print_frames, self.printing, self.a_closes = print_frames, 0, a_closes
        self.landing = 0                       # frames until the current step lands
        self.sb2 = 0x0200B9AC                  # gSaveBlock2Ptr's value (the game relocates it)
        self.seqs, self.visited = [], []

    def press(self, seq):
        k = seq[0]
        self.seqs.append((k.keys, k.hold, k.release))
        if self.s.mode == "dialogue":          # the box blocks everything; A finishes the text, then closes it
            if k.keys[0] == "A":
                if self.printing:
                    self.printing = 0
                elif self.a_closes:
                    self.s.mode, self.s.text = "overworld", None
            return
        if k.keys[0] == "R":
            self.auto = self.auto != self.r_works
            if self.box:
                self.printing = self.print_frames
                self.s.mode = "dialogue"
                self.s.text = self.other_text or MSGS["on" if self.auto else "off"]
            return
        key, hold = k.keys[0], k.hold
        self.presses.append(key)
        if self.hook and self.hook(self, key):
            return
        if self.landing:
            if hold <= self.landing:           # released before the step landed: lost
                self.landing = max(0, self.landing - hold - k.release)
                return
            hold -= self.landing               # held past the landing: the next step chains from there
            self.landing = 0
        elif self.s.facing != key.lower() and hold < 8:
            self.s.facing = key.lower()        # turn in place (8 frames, over by the end of the press)
            return
        n = 8 if (self.auto or "B" in k.keys) else 16
        tiles = (hold - 1) // n + 1
        self.step(key, tiles)
        self.landing = max(0, tiles * n - hold - k.release)

    def step(self, key, tiles=1):
        d = DELTA[key]
        for _ in range(tiles):
            before = (self.s.x, self.s.y)
            super().step(key, 1)
            if (self.s.x, self.s.y) != before:
                self.visited.append((self.s.x, self.s.y))

    def advance(self, n):
        self.landing = max(0, self.landing - n)
        self.printing = max(0, self.printing - n)
        super().advance(n)

    def read(self, a, b=None):
        if isinstance(a, int):                 # the client's RAM read
            if a == AVATAR + 3:
                return bytes([1 if self.landing else 0])
            if a == AUTORUN:
                return bytes([0x01 if self.auto else 0x00])
            if a == SB2_PTR:
                return self.sb2.to_bytes(4, "little")
            if a == self.sb2 + 0xF2C:
                return bytes([0x40 | (0x01 if self.auto else 0x00)])
            return bytes(b)
        return super().read(a, b)


def profile(run=None, timing=False, ram=False):
    symbols, layouts = {}, {}
    if timing:
        symbols["gPlayerAvatar"] = Symbol(AVATAR, 8)
        layouts["PlayerAvatar"] = {"flags_off": 0, "running_state_off": 2, "tile_transition_off": 3}
    if ram:
        symbols["autoRun"] = Symbol(AUTORUN, 1)
        layouts["AutoRun"] = {"mask": 0x01, "on": 0x01}
    return Profile("t", "", "emerald", "", symbols=symbols, layouts=layouts,
                   mechanics={"run": run} if run else {})


def make(sim, prof=None):
    ex = Executor(sim, prof or profile(), None, reader=sim.read)
    ex.world_cache = FakeCache(sim.world)
    return ex


def corridor(**kw):
    """Row 0 is the only way."""
    cells = {(x, y): (1, 0) for x in range(W) for y in range(1, H)}
    return GameSim(make_world(cells=cells), walls=set(cells), facing="right", **kw)


def test_the_model_the_old_16_frame_press_moved_two_tiles_with_auto_run_on():
    sim = corridor(auto=True)
    sim.press([KeyPress(("Right",), hold=16, release=2)])
    assert (sim.s.x, sim.s.y) == (2, 0)


@pytest.mark.parametrize("auto", [True, False])
def test_a_walk_stops_exactly_before_a_trainer_s_sight_with_nothing_configured(auto):
    sim = corridor(auto=auto)
    ex = make(sim)
    ex._watchers = lambda s, world, objects=None: [{"tiles": {(3, 0)}, "at": [3, 1], "trainer": "Youngster"}]
    r = ex.walk_to(6, 0)
    assert r["status"] == "interrupted" and r["reason"] == "trainer_ahead"
    assert (sim.s.x, sim.s.y) == (2, 0) and (3, 0) not in sim.visited and sim.presses == ["Right"] * 2


@pytest.mark.parametrize("auto", [True, False])
def test_a_walk_over_grass_stops_for_encounter_at_risk_on_the_tile_before(auto):
    cells = {(x, 1): (1, 0) for x in range(W) if x != 2}     # the only way down crosses the grass at (2, 1)
    sim = GameSim(make_world(behaviours={(2, 1): B.MB_TALL_GRASS}, cells=cells), walls=set(cells), facing="right",
                  auto=auto)
    ex = make(sim)
    ex.encounter_check = lambda state, confirm, method="land": None if confirm else "encounter_at_risk: no balls"
    r = ex.walk_to(2, 3, confirm=False)
    assert r["status"] == "interrupted" and r["reason"] == "encounter_at_risk"
    assert (sim.s.x, sim.s.y) == (2, 0) and (2, 1) not in sim.visited


@pytest.mark.parametrize("auto", [True, False])
def test_turn_then_move_one_tile_per_press(auto):
    sim = GameSim(make_world(), facing="down", auto=auto)
    r = make(sim).walk_to(3, 0)
    assert r["status"] == "done" and r["steps"] == 4                # one turn, then three steps
    assert sim.visited == [(1, 0), (2, 0), (3, 0)]


def test_a_press_lost_in_a_landing_step_is_retried_and_never_doubles_a_tile():
    sim = corridor(auto=False)
    sim.landing = 20                                               # a ledge hop still landing when the walk starts
    r = make(sim).walk_to(3, 0)
    assert r["status"] == "done" and r["steps"] == 4 and sim.visited == [(1, 0), (2, 0), (3, 0)]


def test_a_current_s_whole_carry_is_checked_before_the_press():
    cells = {(x, y): (1, 0) for x in range(W) for y in range(H) if y != 2}     # row 2 is the only way
    world = make_world({(x, 2): B.MB_EASTWARD_CURRENT for x in (2, 3, 4)} | {(x, 2): B.MB_OCEAN_WATER for x in (0, 1, 5, 6)},
                       cells=cells)
    sim = GameSim(world, pos=(1, 2), facing="right", walls=set(cells))
    ex = make(sim)
    ex._watchers = lambda s, world, objects=None: [{"tiles": {(4, 2)}, "at": [4, 0], "trainer": "Swimmer"}]
    r = ex.walk_to(6, 2, swim=True)
    assert r["status"] == "interrupted" and r["reason"] == "trainer_ahead" and "(4, 2)" in r["hint"]
    assert sim.presses == [] and (sim.s.x, sim.s.y) == (1, 2)      # once on the current he could not stop


# -- running() / set_running() ------------------------------------------------------------------------------------

TOGGLE = {"kind": "auto_run_toggle", "key": "R"}


def test_running_unknown_none_and_hold_b():
    assert make(corridor()).running() == {"available": None, "kind": "unknown", "key": None, "on": None,
                                          "source": "profile has no mechanics.run {kind: hold_b | auto_run_toggle | none, key}"}
    assert make(corridor(), profile({"kind": "none"})).running()["available"] is False
    ex = make(corridor(), profile({"kind": "hold_b", "key": "B"}))
    assert ex.running()["on"] is False


@pytest.mark.parametrize("auto", [True, False])
def test_running_reads_ram_when_discovered(auto):
    info = make(corridor(auto=auto), profile(TOGGLE, ram=True)).running()
    assert info["on"] is auto and info["source"].startswith("RAM")


@pytest.mark.parametrize("auto", [True, False])
def test_running_reads_the_save_block_flag_through_its_pointer_after_a_restart(auto):
    """Seaglass, measured: SaveBlock2 + 0xF2C bit 0; the save blocks relocate, so the pointer is read every time."""
    sim = corridor(auto=auto)
    prof = profile(TOGGLE)
    prof.symbols.update({"gSaveBlock2Ptr": Symbol(SB2_PTR, 4), "sb2.autoRun": Symbol(0xF2C, 1)})
    prof.layouts["AutoRun"] = {"mask": 0x01, "on": 0x01}
    for base in (0x0200B9AC, 0x0200B984):              # relocated across a warp
        sim.sb2 = base
        info = make(sim, prof).running()                 # a fresh executor: nothing remembered
        assert info["on"] is auto and info["source"] == f"RAM gSaveBlock2Ptr ({base:#x}) + 0xf2c & 0x1"
    assert make(sim, prof).walk_to(2, 0)["status"] == "done" and sim.visited == [(1, 0), (2, 0)]


def test_running_is_unknown_without_ram_or_timing():
    sim = corridor(auto=True)
    ex = make(sim, profile(TOGGLE))
    ex.walk_to(2, 0)
    assert ex.running()["on"] is None
    assert "this server process" in ex.running()["source"]       # in memory only: a restart forgets it


# -- set_running on Seaglass: R shows a message, which is the proof ------------------------------------------------

SEAGLASS = {**TOGGLE, "messages": MSGS}


@pytest.mark.parametrize("auto,want", [(False, True), (True, False)])
def test_set_running_reads_the_message_closes_it_and_ends_in_the_overworld(auto, want):
    sim = corridor(auto=auto)
    ex = make(sim, profile(SEAGLASS))
    r = ex.set_running(want)                         # state unknown before: one R, and it happened to be right
    assert r["status"] == "done" and r["reason"] == "toggled" and r["verified_by"] == "message"
    assert r["texts"] == [MSGS["on" if want else "off"]] and r["running"]["on"] is want
    assert sim.auto is want and sim.s.mode == "overworld"
    assert [k for k, _, _ in sim.seqs] == [("R",), ("A",), ("A",)]   # the first A only finished the printing text
    assert make(sim, profile(SEAGLASS)).set_running(want)["reason"] != "already"   # a new process forgets
    assert ex.set_running(want)["reason"] == "already"


def test_set_running_presses_again_when_the_first_message_is_the_other_state():
    sim = corridor(auto=True)                        # unknown to the tools; the player wants it on
    r = make(sim, profile(SEAGLASS)).set_running(True)
    assert r["reason"] == "toggled" and r["texts"] == [MSGS["off"], MSGS["on"]] and sim.auto
    assert [k for k, _, _ in sim.seqs] == [("R",), ("A",), ("A",), ("R",), ("A",), ("A",)] and sim.s.mode == "overworld"


def test_a_box_whose_text_has_finished_closes_with_one_a():
    sim = corridor(auto=False, print_frames=0)
    r = make(sim, profile(SEAGLASS)).set_running(True)
    assert r["reason"] == "toggled" and [k for k, _, _ in sim.seqs] == [("R",), ("A",)]


def test_a_box_that_will_not_close_still_returns_the_state_the_message_gave():
    """Live 8fdb2ed: auto-run on, state unknown, R said "Auto Run Disabled." and the box stayed open."""
    sim = corridor(auto=True, a_closes=False)
    r = make(sim, profile(SEAGLASS)).set_running(True)
    assert r["status"] == "failed" and r["reason"] == "not_closed" and r["running"]["on"] is False
    assert "Auto Run Disabled." in r["hint"] and sum(k == ("A",) for k, _, _ in sim.seqs) == 4   # bounded


def test_closing_stops_if_the_text_turns_into_something_else():
    sim = corridor(auto=False)
    ex = make(sim, profile(SEAGLASS))
    orig = sim.press

    def press(seq):
        orig(seq)
        if seq[0].keys[0] == "A":
            sim.s.mode, sim.s.text = "dialogue", "Hey, you!"     # another message took the box's place
    sim.press = press
    r = ex.set_running(True)
    assert r["reason"] == "not_closed" and "Hey, you!" in r["hint"]
    assert sum(k == ("A",) for k, _, _ in sim.seqs) == 1                  # nothing more pressed on another text


def test_set_running_stops_on_any_other_text_pressing_nothing_more():
    sim = corridor(auto=False, other_text="Something else.")
    r = make(sim, profile(SEAGLASS)).set_running(True)
    assert r["status"] == "failed" and r["reason"] == "unexpected_text" and "Something else." in r["hint"]
    assert sim.seqs == [(("R",), 2, 8)]


def test_set_running_silent_toggle_confirmed_by_ram():
    sim = corridor(auto=False, box=False)
    r = make(sim, profile(TOGGLE, ram=True)).set_running(True)
    assert r["status"] == "done" and r["reason"] == "toggled" and r["verified_by"] == "ram"
    assert r["running"]["on"] is True and sim.auto and sim.seqs == [(("R",), 2, 8)]


def test_set_running_reports_a_press_that_did_not_change_ram():
    sim = corridor(auto=False, r_works=False, box=False)
    r = make(sim, profile(TOGGLE, ram=True)).set_running(True)
    assert r["status"] == "failed" and r["reason"] == "unverified" and r["running"]["on"] is False


def test_set_running_already_and_a_silent_unknown_press_nothing():
    sim = corridor(auto=True, box=False)
    assert make(sim, profile(TOGGLE, ram=True)).set_running(True)["reason"] == "already"
    r = make(sim, profile(TOGGLE)).set_running(False)
    assert r["status"] == "failed" and r["reason"] == "state_unknown" and sim.seqs == [] and sim.auto


def test_set_running_refuses_off_the_overworld():
    sim = corridor(auto=False)
    ex = make(sim, profile(SEAGLASS))
    sim.s.mode, sim.s.text = "dialogue", "Hi!"
    r = ex.set_running(True)
    assert r["status"] == "failed" and r["reason"] == "not_in_overworld" and sim.seqs == []


def test_hold_b_choice_adds_b_to_every_walking_press():
    sim = corridor()
    ex = make(sim, profile({"kind": "hold_b", "key": "B"}))
    assert ex.set_running(True)["reason"] == "set" and sim.seqs == []
    ex.walk_to(2, 0)
    assert sim.seqs == [(("Right", "B"), 6, 3)] * 2 and sim.visited == [(1, 0), (2, 0)]


# -- R pressed by the player (press_buttons): its message sets the tracked state -----------------------------------

def test_r_through_press_buttons_message_sets_the_state():
    sim = corridor(auto=False)
    ex = make(sim, profile(SEAGLASS))
    sim.press([KeyPress(("R",), 6, 6)])              # what press_buttons does, then it reads the state
    ex.keys_pressed(["r"])
    ex.note_text(sim.read(None, None))
    info = ex.running()
    assert info["on"] is True and "Auto Run Enabled." in info["source"] and "restart" in info["source"]


def test_r_closed_in_the_same_press_buttons_call_makes_the_state_unknown():
    sim = corridor(auto=False, print_frames=0)           # the text had finished: the one A closed it
    ex = make(sim, profile(SEAGLASS))
    assert ex.set_running(True)["reason"] == "toggled" and ex.running()["on"] is True
    sim.press([KeyPress(("R",), 6, 6)])
    sim.press([KeyPress(("A",), 6, 6)])
    ex.keys_pressed(["R", "A"])
    ex.note_text(sim.read(None, None))
    assert ex.running()["on"] is None


def test_a_walk_that_meets_the_message_says_what_it_is_and_advance_dialog_closes_it():
    sim = corridor(auto=False)
    ex = make(sim, profile(SEAGLASS))
    sim.press([KeyPress(("R",), 6, 6)])              # the player pressed R and left the box open
    r = ex.walk_to(3, 0)
    assert r["status"] == "failed" and r["reason"] == "not_in_overworld"      # nothing pressed in the box
    sim.s.mode = "overworld"
    sim.hook = lambda sim, key: (setattr(sim.s, "mode", "dialogue"), setattr(sim.s, "text", MSGS["on"]), True)[2] \
        if (sim.s.x, sim.s.y) == (1, 0) else False                    # the box opens during the walk
    r = ex.walk_to(3, 0)
    assert r["reason"] == "dialogue" and "auto-run toggle's message" in r["hint"] and "advance_dialog" in r["hint"]
    sim.hook = None
    assert ex.advance_dialog()["status"] == "done" and sim.s.mode == "overworld"
    assert ex.running()["on"] is True and "message" in ex.running()["source"]
    assert ex.walk_to(3, 0)["status"] == "done"


def test_a_walk_never_changes_the_tracked_state():
    """Step timing is no run reading (Seaglass: run and walk steps both land within one press): only RAM or the
    message say the state."""
    sim = corridor(auto=True)
    ex = make(sim, profile(SEAGLASS, timing=True))
    assert ex.set_running(True)["reason"] == "toggled" and sim.s.mode == "overworld"
    sim.auto = False                                 # e.g. a map where running is refused: steps walk
    ex.walk_to(2, 0)
    assert ex.running()["on"] is True and "message" in ex.running()["source"]
