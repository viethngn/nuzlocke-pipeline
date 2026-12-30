"""Running is the player's choice (owner ruling, running spec 2026-11-20): the walker is exact whatever the run state,
and running() / set_running() track it like exp_share() / set_exp_share()."""
import pytest

from pipeline.emu.client import KeyPress
from pipeline.exec.executor import Executor
from pipeline.rom.profile import Profile, Symbol
from pipeline.state.reader import Obj
from pipeline.world import behaviors as B
from pipeline.world.gates import GateRoom
from pipeline.world.mapdata import ObjectEvent, Warp
from tests.test_executor import DELTA, H, W, FakeCache, Sim, _trig, _with_triggers, make_world
from tests.test_gates import L1, TABLES, puzzle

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


# -- one press held over a straight run of plain tiles (_stretch) ---------------------------------------------------

LONG = 17
ALONG = [(x, 0) for x in range(LONG)]


def tiles_held(hold):
    """How many tiles the walker meant a press to cover: (n - 1) run steps of 8 frames and a 6-frame tap; a surfer
    taps for 3 frames."""
    if hold == 3:
        return 1
    assert (hold - 6) % 8 == 0 and hold <= 94
    return (hold - 6) // 8 + 1


class HeldSim(GameSim):
    """GameSim with a held press played tile by tile, as the base game does: a held turn takes its 8 frames before the
    first step, `on_tile(sim)` runs as each tile is entered, and a lock, a battle or a map change ends the walking.
    `flags` is what gPlayerAvatar.flags reads (0x21 on foot; 0 makes the walker tap, as before the change)."""

    def __init__(self, *a, flags=0x21, frames=None, on_tile=None, **kw):
        super().__init__(*a, **kw)
        self.flags, self.frames, self.on_tile = flags, frames, on_tile
        self.log = []                          # (tile pressed from, tiles meant)
        self.into = []                         # frames the last step still had to land at each press

    def read(self, a, b=None):
        return bytes([self.flags]) if a == AVATAR else super().read(a, b)

    def press(self, seq):
        k = seq[0]
        key, t = k.keys[0], k.hold
        self.seqs.append((k.keys, k.hold, k.release))
        self.presses.append(key)
        self.into.append(self.landing)
        self.log.append(((self.s.x, self.s.y), tiles_held(k.hold)))
        t, self.landing = t - self.landing, max(0, self.landing - t - k.release)
        if t > 0 and self.s.facing != key.lower():
            self.s.facing = key.lower()
            t -= 8
        n = self.frames or (8 if self.auto or "B" in k.keys else 16)
        place = (self.s.map_group, self.s.map_num)
        while t > 0 and self.s.mode == "overworld" and (self.s.map_group, self.s.map_num) == place:
            before = (self.s.x, self.s.y)
            self.step(key, 1)
            t -= n
            if (self.s.x, self.s.y) != before:
                self.landing = max(0, -t - k.release)
                if self.on_tile:
                    self.on_tile(self)


def way(tiles, w=LONG, h=H, behaviours=None, elev=None, warps=(), **kw):
    """A map where only `tiles` are open."""
    cells = {(x, y): (1, 0) for x in range(w) for y in range(h) if (x, y) not in tiles}
    kw = {"facing": "right", "auto": True, **kw}
    return HeldSim(make_world(behaviours, warps, {**cells, **(elev or {})}, w, h), walls=set(cells), **kw)


def held_make(sim, prof=None):
    return make(sim, prof or profile(timing=True))


def sees(ex, *tiles):
    ex._watchers = lambda s, world, objects=None: [{"tiles": set(tiles), "at": [9, 3], "trainer": "Youngster"}]


@pytest.mark.parametrize("transition_byte", [True, False])
@pytest.mark.parametrize("auto,facing", [(True, "right"), (True, "up"), (False, "right"), (False, "up")])
def test_a_held_walk_round_a_corner_enters_every_planned_tile_once(auto, facing, transition_byte):
    plan = ALONG + [(LONG - 1, y) for y in range(1, H)]
    sim = way(plan, auto=auto, facing=facing)
    prof = profile(timing=True)
    if not transition_byte:
        del prof.layouts["PlayerAvatar"]["tile_transition_off"]
    r = held_make(sim, prof).walk_to(*plan[-1])
    assert (r["status"], r["reason"]) == ("done", "reached") and sim.visited == plan[1:]
    assert r["steps"] == len(plan) - 1 and len(sim.presses) < len(plan) - 1
    if auto:            # a held turn costs one tile of the press that turned him
        assert sim.log == ([((0, 0), 12), ((12, 0), 4)] if facing == "right" else [((0, 0), 12), ((11, 0), 5)]) + [
            ((16, 0), 5), ((16, 4), 1)]


@pytest.mark.parametrize("transition_byte", [True, False])
def test_a_walk_step_begun_on_the_last_frame_of_a_hold_has_landed_before_the_next_press(transition_byte):
    sim = way(ALONG, auto=False)
    sim.landing = 13                           # shifts his steps: the 94-frame hold ends one frame into one
    prof = profile(timing=True)
    if not transition_byte:
        del prof.layouts["PlayerAvatar"]["tile_transition_off"]
    r = held_make(sim, prof).walk_to(16, 0)
    assert r["steps"] == 16 and sim.visited == ALONG[1:] and set(sim.into[1:]) == {0}


def test_hold_b_is_held_with_the_direction_and_only_then():
    for choose, keys, presses in ((True, ("Right", "B"), 2), (False, ("Right",), 5)):
        sim = way(ALONG, auto=False)
        ex = held_make(sim, profile({"kind": "hold_b", "key": "B"}, timing=True))
        if choose:
            ex.set_running(True)
        assert ex.walk_to(16, 0)["steps"] == 16 and sim.visited == ALONG[1:]
        assert sim.seqs[0] == (keys, 94, 3) and {k for k, _, _ in sim.seqs} == {keys} and len(sim.seqs) == presses


def _behaviour(mb):
    return lambda: (way(ALONG, behaviours={(8, 0): mb}), None)


def _npc(movement, x=8, y=1, follower=False, ttype=0, rng=0):
    def build():
        sim = way(ALONG)
        sim.s.objects = [Obj(4, x, y, 0, 0, follower)]
        if movement is not None:
            sim.world.map.objects = [ObjectEvent(4, 0, x, y, 0, 0, 0, movement, ttype, rng)]
        return sim, None
    return build


def _seen():
    sim = way(ALONG)
    ex = held_make(sim)
    sees(ex, (8, 0))
    return sim, ex


def _sand():
    sim = way(ALONG, behaviours={(8, 0): B.MB_FOOTPRINTS})       # plain by its id, but this ROM's table gives it encounters
    sim.world.tile_attrs = {"encounter": {B.MB_FOOTPRINTS}, "surfable": set()}
    return sim, None


def _trigger():
    sim = way(ALONG)
    ex = _with_triggers(sim, _trig((8, 0), kind="scene", moves=False))
    ex.profile = profile(timing=True)
    return sim, ex


@pytest.mark.parametrize("build", [
    pytest.param(_behaviour(B.MB_TALL_GRASS), id="grass"),
    pytest.param(_behaviour(B.MB_CAVE), id="cave floor"),
    pytest.param(_sand, id="desert sand with encounters"),
    pytest.param(_behaviour(B.MB_WALK_EAST), id="forced movement"),
    pytest.param(_behaviour(0xEE), id="unknown behaviour"),
    pytest.param(lambda: (way(ALONG, elev={(8, 0): (0, 3)}), None), id="elevation"),
    pytest.param(lambda: (way(ALONG, elev={(8, 0): (0, 15)}), None), id="bridge elevation"),
    pytest.param(_npc(2), id="wandering npc beside it"),
    pytest.param(_npc(None), id="npc without a template beside it"),
    pytest.param(_seen, id="trainer sight with fight_trainers"),
    pytest.param(_trigger, id="step trigger"),
])
def test_a_stretch_ends_before_a_special_tile_which_is_tapped_onto_and_off(build):
    sim, ex = build()
    r = (ex or held_make(sim)).walk_to(16, 0, fight_trainers=True)
    assert r["status"] == "done" and r["steps"] == 16 and sim.visited == ALONG[1:]
    assert sim.log == [((0, 0), 7), ((7, 0), 1), ((8, 0), 1), ((9, 0), 7)]


def test_a_stretch_ends_before_ice_whose_one_tap_carries_him_off_it():
    sim = way(ALONG, behaviours={(8, 0): B.MB_ICE})
    sim.on_tile = lambda sim: HeldSim.step(sim, "Right") if (sim.s.x, sim.s.y) == (8, 0) else None      # ice: no input
    r = held_make(sim).walk_to(16, 0)
    assert r["status"] == "done" and r["steps"] == 15 and sim.visited == ALONG[1:]
    assert sim.log == [((0, 0), 7), ((7, 0), 1), ((9, 0), 7)]


@pytest.mark.parametrize("build,plan", [
    pytest.param(_npc(8), [12, 4], id="an npc that never moves"),
    pytest.param(_npc(None, follower=True), [12, 4], id="the follower"),
    pytest.param(_npc(2, y=2), [12, 4], id="a wandering npc two tiles off"),
    # sight range 3 + 6 tiles it may walk meanwhile: (2, 0) to (14, 0) are within 9 of (8, 3)
    pytest.param(_npc(0x39, y=3, ttype=1, rng=3), [1] * 16, id="a trainer that moves in an unknown way"),
])
def test_which_objects_near_the_way_end_a_stretch(build, plan):
    sim, _ = build()
    assert held_make(sim).walk_to(16, 0, fight_trainers=True)["status"] == "done"
    assert [n for _, n in sim.log] == plan


@pytest.mark.parametrize("movement,loaded,hidden,plan", [
    # sight range 1 + 6 tiles it may walk: (4, 0) to (12, 0) are within 7 of (8, 3)
    (0x39, True, False, [3] + [1] * 10 + [3]), (0x39, False, False, [3] + [1] * 10 + [3]),
    (0x39, False, True, [12, 4]), (8, False, False, [12, 4])],
    ids=["loaded", "only a template", "hidden by its flag", "a template that never moves"])
def test_an_unknown_moving_trainer_clears_the_same_tiles_before_it_loads(movement, loaded, hidden, plan):
    sim, _ = _npc(movement, y=3, ttype=1, rng=1)()
    sim.world.map.objects[0].flag_id = 9
    sim.s.flags = bytes([0, 2 if hidden else 0])
    if not loaded:
        sim.s.objects = []
    assert held_make(sim).walk_to(16, 0, fight_trainers=True)["status"] == "done"
    assert [n for _, n in sim.log] == plan


def _gate_room(sim, ex):
    room = GateRoom(puzzle((3, 4, L1, 0)), TABLES)
    room.orient_from_vars = lambda var: (0,)
    ex._gate_room = lambda s: (room, (0,))


@pytest.mark.parametrize("change", [
    *(pytest.param(lambda sim, ex, f=f: setattr(sim, "flags", f), id=f"flags {f:#x}")
      for f in (0x00, 0x20, 0x22, 0x23, 0x24, 0x28, 0x30, 0x31)),
    pytest.param(lambda sim, ex: ex.profile.symbols.clear(), id="no gPlayerAvatar"),
    pytest.param(lambda sim, ex: setattr(sim.world.map, "map_type", 5), id="underwater map"),
    pytest.param(lambda sim, ex: setattr(sim.s.party[1], "status", 0x08), id="poisoned member"),
    pytest.param(lambda sim, ex: setattr(sim.s.party[1], "status", 0x80), id="badly poisoned member"),
    pytest.param(_gate_room, id="gate room"),
])
def test_a_walk_that_must_not_hold_taps_every_tile(change):
    sim = way(ALONG, party=(10, 10))
    ex = held_make(sim)
    change(sim, ex)
    r = ex.walk_to(16, 0)
    assert r["status"] == "done" and r["steps"] == 16
    assert [k[1:] for k in sim.seqs] == [(3, 6) if sim.flags & 0x08 else (6, 3)] * 16


# -- surfing: a tile takes 4 frames on Heart & Soul, 8 upstream ------------------------------------------------------

def surfer(tiles, frames=4, **kw):
    return way(tiles, behaviours={t: B.MB_OCEAN_WATER for t in tiles}, flags=0x28, frames=frames, **kw)


@pytest.mark.parametrize("frames", [4, 8])
def test_a_surfing_walk_round_a_corner_enters_each_tile_once_and_a_turn_is_no_bump(frames, monkeypatch):
    bumps = []
    monkeypatch.setattr("pipeline.exec.executor.observe_blocker", lambda *a: bumps.append(a))
    plan = ALONG[:6] + [(5, y) for y in range(1, 5)]
    sim = surfer(plan, frames, facing="up")
    r = held_make(sim).walk_to(*plan[-1])
    assert (r["status"], r["reason"]) == ("done", "reached") and sim.visited == plan[1:]
    assert sim.presses == ["Right"] * 6 + ["Down"] * 5 and bumps == []       # each way: a turn, then one tile a press
    assert {k[1:] for k in sim.seqs} == {(3, 6)}


@pytest.mark.parametrize("frames", [4, 8])
def test_surfing_steps_round_a_corner_move_one_tile_each(frames):
    plan = ALONG[:4] + [(3, 1), (3, 2)]
    sim = surfer(plan, frames, facing="up")
    ex = held_make(sim)
    for d, n in (("right", 3), ("down", 2)):
        r = ex.step(d, n)
        assert (r["status"], r["reason"], r["steps"]) == ("done", "stepped", n)
    assert sim.visited == plan[1:]


def test_a_surfer_who_goes_ashore_mid_walk_is_tapped_as_on_foot_from_the_shore_on():
    def ashore(sim):
        if sim.s.x == 8:
            sim.flags, sim.frames = 0x21, None
    sim = way(ALONG, behaviours={t: B.MB_OCEAN_WATER for t in ALONG[:8]}, flags=0x28, frames=4, on_tile=ashore)
    sim.s.party[0].status = 0x08               # poisoned: taps on land too, no held stretch
    assert held_make(sim).walk_to(16, 0)["status"] == "done" and sim.visited == ALONG[1:]
    assert [k[1:] for k in sim.seqs] == [(3, 6)] * 8 + [(6, 3)] * 8


def test_running_by_b_keeps_b_held_in_a_surfer_s_tap():
    sim = surfer(ALONG, auto=False)
    ex = held_make(sim, profile({"kind": "hold_b", "key": "B"}, timing=True))
    ex.set_running(True)
    assert ex.walk_to(4, 0)["status"] == "done" and sim.visited == ALONG[1:5]
    assert sim.seqs == [(("Right", "B"), 3, 6)] * 4


def test_a_burned_member_does_not_stop_the_holding():
    sim = way(ALONG)
    sim.s.party[0].status = 0x10
    assert held_make(sim).walk_to(16, 0)["status"] == "done" and len(sim.presses) == 2


@pytest.mark.parametrize("dest,holds", [((0, 1), [94, 22, 6]), ((0, 0), [6] * 16)], ids=["another map", "same map"])
def test_a_goal_warp_is_stepped_onto_with_a_tap(dest, holds):
    def enter(sim):
        if (sim.s.x, sim.s.y) == (16, 0):
            sim.s.map_group, sim.s.map_num = dest
            sim.s.x, sim.s.y = 2, 3
    sim = way(ALONG, warps=[Warp(16, 0, 0, 1, *dest), Warp(2, 3, 0, 0, 0, 0)], on_tile=enter)
    r = held_make(sim).walk_to(16, 0)
    assert (r["status"], r["reason"]) == ("done", "reached") and [h for _, h, _ in sim.seqs] == holds


def both(scene, *goal, tiles=ALONG, **kw):
    """The same walk held and tapped: ((result, sim), (result, sim)). `scene(sim, ex)` sets it up."""
    out = []
    for flags in (0x21, 0x00):
        sim = way(tiles, flags=flags)
        ex = held_make(sim)
        scene(sim, ex)
        out.append((ex.walk_to(*goal, **kw), sim))
    (_, held), (_, tapped) = out
    assert max(n for _, n in held.log) > 1 and max(n for _, n in tapped.log) == 1
    return out


def test_a_stop_before_a_trainer_s_sight_is_the_one_taps_make():
    (r, sim), (was, tapped) = both(lambda sim, ex: sees(ex, (9, 0), (10, 0)), 16, 0)
    assert r == was and r["reason"] == "trainer_ahead" and r["steps"] == 8
    assert sim.visited == tapped.visited == ALONG[1:9] and sim.log == [((0, 0), 8)]


def test_a_trainer_who_comes_to_see_the_way_ends_the_next_stretch():
    sim = way(ALONG)
    ex = held_make(sim)
    ex._watchers = lambda s, world, objects=None: [{"tiles": {(14, 0)} if s.x else set(), "at": [14, 3], "trainer": "A"}]
    assert ex.walk_to(16, 0, fight_trainers=True)["status"] == "done"
    assert sim.log == [((0, 0), 12), ((12, 0), 1), ((13, 0), 1), ((14, 0), 1), ((15, 0), 1)]


def _npc_steps_in(sim, ex):
    """A wandering NPC, far off when the button goes down, stands on (6, 0) once the player is at (3, 0)."""
    sim.world.map.objects = [ObjectEvent(4, 0, 6, 3, 0, 0, 0, 2)]
    sim.s.objects = [Obj(4, 6, 3, 0, 0, False)]

    def on_tile(sim):
        if (sim.s.x, sim.s.y) == (3, 0):
            sim.s.objects = [Obj(4, 6, 0, 0, 0, False)]
            sim.walls.add((6, 0))
    sim.on_tile = on_tile


def test_an_npc_that_steps_into_the_stretch_is_bumped_by_taps_and_reported_as_before():
    (r, sim), (was, _) = both(_npc_steps_in, 16, 0)
    assert r == was and r["reason"] == "blocked" and r["blocked"] == [[5, 0, "right"]]
    assert r["blocked_by"] == [{"local_id": 4, "at": [6, 0]}]
    assert sim.visited == ALONG[1:6] and sim.log[1:] == [((5, 0), 1)] * 2


def test_an_npc_that_steps_into_the_stretch_is_walked_round_when_there_is_room():
    tiles = ALONG + [(x, 1) for x in range(LONG)]
    (r, sim), _ = both(_npc_steps_in, 16, 0, tiles=tiles)
    assert r["status"] == "done" and (sim.s.x, sim.s.y) == (16, 0) and (6, 0) not in sim.visited


def test_a_wall_the_map_does_not_show_is_recorded_once_and_only_by_taps():
    (r, sim), (was, _) = both(lambda sim, ex: sim.walls.add((6, 0)), 16, 0)
    assert r["reason"] == "blocked" and r["blocked"] == was["blocked"] == [[5, 0, "right"]] and r["hint"] == was["hint"]
    # held to it, held against it (nothing recorded), then the two taps that make a bump
    assert sim.visited == ALONG[1:6] and sim.log == [((0, 0), 12), ((5, 0), 11), ((5, 0), 1), ((5, 0), 1)]


def _at_5(**change):
    def on_tile(sim):
        if (sim.s.x, sim.s.y) == (5, 0):
            for k, v in change.items():
                setattr(sim.s, k, v)
    return lambda sim, ex: setattr(sim, "on_tile", on_tile)


@pytest.mark.parametrize("change,reason", [
    ({"mode": "battle"}, "battle"), ({"mode": "dialogue", "text": "Hey, you!"}, "dialogue"),
    ({"mode": "dialogue"}, "dialogue"), ({"map_num": 7, "x": 1, "y": 1}, "map_changed")])
def test_what_starts_in_the_middle_of_a_held_stretch_is_reported_as_before_and_ends_the_pressing(change, reason):
    (r, sim), (was, _) = both(_at_5(**change), 16, 0)
    assert (r["status"], r["reason"]) == (was["status"], was["reason"]) == ("interrupted", reason)
    assert r.get("hint") == was.get("hint")
    assert r["state_summary"] == was["state_summary"] and sim.log == [((0, 0), 12)]
    if reason != "map_changed":
        assert r["steps"] == was["steps"] == 5


def test_a_step_faster_than_a_run_step_is_an_overshot():
    tiles = [(x, 0) for x in range(40)]
    sim = way(tiles, w=40, frames=4)
    r = held_make(sim).walk_to(39, 0)
    assert (r["status"], r["reason"]) == ("interrupted", "overshot") and len(sim.presses) == 1
    assert (sim.s.x, sim.s.y) == (24, 0) and "past (12, 0)" in r["hint"]


@pytest.mark.parametrize("goal", [(8, 2), (8, 0)], ids=["past a corner", "past the goal"])
def test_a_held_press_that_carries_him_off_the_plan_is_an_overshot_too(goal):
    floor = [(x, 0) for x in range(40)] + [(8, 1), (8, 2)]
    sim = way(floor, w=40, frames=4)
    r = held_make(sim).walk_to(*goal)
    assert (r["status"], r["reason"]) == ("interrupted", "overshot") and sim.log == [((0, 0), 8)]
    assert (sim.s.x, sim.s.y) == (16, 0) and "past (8, 0)" in r["hint"]
    sim = way(floor, w=40)                     # the same way at 8 frames a tile
    assert held_make(sim).walk_to(*goal)["status"] == "done" and sim.s.x == 8 and max(sim.visited)[0] == 8


@pytest.mark.parametrize("auto", [True, False])
@pytest.mark.parametrize("budget", [1, 5, 14])
def test_max_steps_ends_a_stretch(auto, budget):
    sim = way(ALONG, auto=auto)
    r = held_make(sim).walk_to(16, 0, max_steps=budget)
    assert r["reason"] == "step_budget" and r["steps"] == budget and (sim.s.x, sim.s.y) == (budget, 0)
