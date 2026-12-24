"""The `learn_move` discovery step against a simulated learn-move prompt."""
import json
import struct

import pytest

from pipeline.rom.charmap import encode_text
from pipeline.rom.discover import EWRAM, IWRAM, Found
from pipeline.rom.discover.learn_move import step_learn_move
from pipeline.rom.profile import Symbol

EW, IW = EWRAM[0], IWRAM[0]
GMAIN, CTRL, TEXT = IW + 0x1000, IW + 0x2244, EW + 0x00CC
HEAP_CURSOR = EW + 0x30410           # a byte inside a heap struct, not a fixed global
CB_OVER, CB_BATTLE, CB_FORGET = 0x08001001, 0x08002001, 0x08007001
ACT, MOVE, YESNO = 0x0805CD35, 0x0805D5CD, 0x0805E001


class PromptSim:
    def __init__(self, text="Delete a move to make\nroom for Ember?", forget_cursor_moves=True):
        self.ew, self.iw = bytearray(0x40000), bytearray(0x8000)
        self.phase, self.cur, self.text = "prompt", 0, text
        self.moves = forget_cursor_moves
        self.presses = []
        # unrelated bytes that happen to toggle must not be picked
        self.noise = 0
        self._sync()

    def _sync(self):
        cb2 = {"prompt": CB_BATTLE, "forget": CB_FORGET}[self.phase]
        struct.pack_into("<II", self.iw, GMAIN - IW, 0, cb2)
        struct.pack_into("<I", self.iw, CTRL - IW, YESNO if self.phase == "prompt" else ACT)
        self.ew[TEXT - EW:TEXT - EW + 64] = encode_text(self.text).ljust(64, b"\xff")
        self.ew[HEAP_CURSOR - EW] = self.cur

    def advance(self, n):
        return 0

    def press(self, seq):
        k = seq[0].keys[0]
        self.presses.append((k, self.phase))
        if self.phase == "prompt" and k == "A":
            self.phase = "forget"
        elif self.phase == "forget" and self.moves:
            if k == "Down" and self.cur < 4:
                self.cur += 1
            elif k == "Up" and self.cur > 0:
                self.cur -= 1
        self._sync()
        return 0

    def read(self, addr, n):
        return self.read_many([(addr, n)])[0]

    def read_many(self, rs):
        out = []
        for a, n in rs:
            mem, base = (self.ew, EW) if a < IW else (self.iw, IW)
            out.append(bytes(mem[a - base:a - base + n]))
        return out


def found():
    out = Found()
    out.symbols["gMain"] = Symbol(GMAIN, 1084, ["t"])
    out.symbols["gBattlerControllerFuncs"] = Symbol(CTRL, 16, ["t"])
    out.symbols["gDisplayedStringBattle"] = Symbol(TEXT, 400, ["t"])
    out.mode_signatures = {"overworld": CB_OVER, "battle": CB_BATTLE}
    out.battle_signatures = {"action_menu": ACT, "move_menu": MOVE}
    return out


def test_step_learn_move_first_sight_of_the_battle_yes_no_records_it_and_presses_nothing():
    """On a first run the battle yes/no is known only by being an unrecorded controller: record it, press nothing."""
    c, out = PromptSim(), found()
    assert not step_learn_move(c, lambda q: "", out)
    assert c.presses == [] and out.battle_signatures["yes_no"] == YESNO
    assert "recorded" in out.pending["learn_move"] and "move_forget" not in out.mode_signatures
    assert step_learn_move(c, lambda q: "", out), out.pending                # the next run (recorded value) goes on
    assert c.presses[:2] == [("Up", "prompt"), ("A", "prompt")]


def known():
    out = found()
    out.battle_signatures["yes_no"] = YESNO          # recorded earlier (the nickname prompt, or a first sight)
    return out


def test_step_learn_move_records_yes_no_forget_screen_and_cursor():
    c, out = PromptSim(), known()
    assert step_learn_move(c, lambda q: "", out), out.pending
    assert out.battle_signatures["yes_no"] == YESNO
    assert out.mode_signatures["move_forget"] == CB_FORGET
    assert out.symbols["gMoveForgetCursor"].addr == HEAP_CURSOR
    assert "heap" in " ".join(out.symbols["gMoveForgetCursor"].evidence)
    assert "sMonSummaryScreen" not in out.symbols       # the runtime calibrates the cursor on the screen instead
    # A (Yes) once, then only Down/Up: never A on the forget screen, never B (unconfirmed), no forgetting
    assert c.presses[:2] == [("Up", "prompt"), ("A", "prompt")]     # Up puts the YES/NO cursor on YES first
    assert all(k in ("Down", "Up") for k, ph in c.presses[1:] if ph == "forget")
    assert "B" not in [k for k, _ in c.presses] and c.phase == "forget" and c.cur == 0
    assert "forget" in out.pending["learn_move.forget_screen"].lower()


def test_step_learn_move_prompt_not_on_screen_presses_nothing():
    c, out = PromptSim(text="Wild TORCHIC appeared!"), found()
    assert not step_learn_move(c, lambda q: "", out)
    assert c.presses == [] and "yes_no" not in out.battle_signatures
    assert "learn_move" in out.pending


def test_step_learn_move_unmoving_cursor_is_pending_not_guessed():
    c, out = PromptSim(forget_cursor_moves=False), known()
    assert not step_learn_move(c, lambda q: "", out)
    assert out.battle_signatures["yes_no"] == YESNO and out.mode_signatures["move_forget"] == CB_FORGET
    assert "gMoveForgetCursor" not in out.symbols and "gMoveForgetCursor" in out.pending
    assert [k for k, ph in c.presses if ph == "forget" and k == "A"] == []


def test_step_learn_move_does_not_overwrite_a_taken_signature():
    c, out = PromptSim(), found()
    c.iw[CTRL - IW:CTRL - IW + 4] = struct.pack("<I", ACT)
    # a controller equal to the action menu is not a yes/no box: refuse before pressing
    c._sync = lambda: None
    assert not step_learn_move(c, lambda q: "", out)
    assert c.presses == []


def test_run_discovery_only_learn_move():
    from pipeline.rom.discover import EXTRA_STEPS, run_discovery
    assert "learn_move" in EXTRA_STEPS
    c, out = PromptSim(), known()
    run_discovery(c, lambda q: "", "expansion", out, only={"learn_move"})
    assert out.battle_signatures["yes_no"] == YESNO and "gMoveForgetCursor" in out.symbols


def test_stale_battle_text_in_the_overworld_presses_nothing_and_keeps_yes_no():
    c, out = PromptSim(), found()
    out.battle_signatures["yes_no"] = YESNO
    c.iw[CTRL - IW:CTRL - IW + 4] = struct.pack("<I", 0x0805F001)
    struct.pack_into("<I", c.iw, GMAIN - IW + 4, CB_OVER)
    c._sync = lambda: None
    assert not step_learn_move(c, lambda q: "", out)
    assert c.presses == [] and out.battle_signatures["yes_no"] == YESNO and "stale" in out.pending["learn_move"]


def test_a_verified_yes_no_is_kept_on_conflict():
    c, out = PromptSim(), found()
    out.battle_signatures["yes_no"] = 0x0805F001
    assert not step_learn_move(c, lambda q: "", out)
    assert c.presses == [] and out.battle_signatures["yes_no"] == 0x0805F001 and "conflict" in out.pending["yes_no"]


INSTR, COMM, LEARNST, ROMOP = EW + 0x5000, EW + 0x5010, EW + 0x5020, 0x08100000


class ScriptSim(PromptSim):
    """PromptSim plus the battle script's prompt state: the opcode at gBattlescriptCurrInstr and its state byte."""

    def __init__(self, opcode=0x5A, state=1, close_on_up=False, **kw):
        self.opcode, self.state, self.close_on_up = opcode, state, close_on_up
        super().__init__(**kw)

    def _sync(self):
        super()._sync()
        struct.pack_into("<I", self.ew, INSTR - EW, ROMOP)
        self.ew[LEARNST - EW] = self.state if self.opcode == 0x5A else 0
        self.ew[COMM - EW] = self.state if self.opcode != 0x5A else 0

    def press(self, seq):
        if self.close_on_up and seq[0].keys[0] == "Up":
            self.state = 0
        return super().press(seq)

    def read_many(self, rs):
        return [bytes([self.opcode]) * n if a == ROMOP else super(ScriptSim, self).read_many([(a, n)])[0] for a, n in rs]


def script_profile(prompts=True):
    from pipeline.rom.profile import Profile
    s = {"gBattlescriptCurrInstr": Symbol(INSTR, 4, ["t"]), "gBattleCommunication": Symbol(COMM, 2, ["t"]),
         "gBattleScripting.learnMoveState": Symbol(LEARNST, 1, ["t"])}
    mech = {"battle_prompts": {"opcodes": {"yesnoboxlearnmove": 0x5A, "trygivecaughtmonnick": 0xF3},
                               "text_opcodes": {}, "evidence": ["t"],
                               "state": {"yesnoboxlearnmove": "gBattleScripting.learnMoveState",
                                         "trygivecaughtmonnick": "gBattleCommunication+0"}}} if prompts else {}
    return Profile(rom_id="t", sha1="", base="x", layout="vanilla", symbols=s, mechanics=mech)


def test_script_box_open_records_yes_no_and_goes_on():
    c, out = ScriptSim(), found()
    assert not step_learn_move(c, lambda q: "", out, script_profile())          # first sight: records, presses nothing
    assert c.presses == [] and out.battle_signatures["yes_no"] == YESNO
    assert step_learn_move(c, lambda q: "", out, script_profile()), out.pending
    assert c.presses[:2] == [("Up", "prompt"), ("A", "prompt")] and out.mode_signatures["move_forget"] == CB_FORGET


def test_script_box_open_nickname_prompt_records_yes_no():
    c, out = ScriptSim(opcode=0xF3, text="Give a nickname to the\ncaptured Lotad?"), found()
    assert step_learn_move(c, lambda q: "", out, script_profile())              # nickname prompt: records, stays unanswered
    assert c.presses == [] and out.battle_signatures["yes_no"] == YESNO


def test_idle_controller_without_a_script_box_presses_and_records_nothing():
    for state in (0, 2):                                                        # the plain text page / box not yet up
        c, out = ScriptSim(state=state), found()
        assert not step_learn_move(c, lambda q: "", out, script_profile())
        assert c.presses == [] and "yes_no" not in out.battle_signatures
        assert "no learn_move box open" in out.pending["learn_move"]
    c, out = ScriptSim(opcode=0xF3), found()                                    # another box up: still not this one
    out.battle_signatures["yes_no"] = YESNO
    assert not step_learn_move(c, lambda q: "", out, script_profile())
    assert c.presses == [] and "no learn_move box open" in out.pending["learn_move"]
    c, out = ScriptSim(), known()                                               # a recorded yes_no changes nothing
    c.state = 0
    c._sync()
    assert not step_learn_move(c, lambda q: "", out, script_profile())
    assert c.presses == [] and "no learn_move box open" in out.pending["learn_move"]


def test_script_box_closed_by_up_stops_after_the_up():
    c, out = ScriptSim(close_on_up=True), known()
    assert not step_learn_move(c, lambda q: "", out, script_profile())
    assert c.presses == [("Up", "prompt")]                                      # no A
    assert "left after Up" in out.pending["learn_move"] and "move_forget" not in out.mode_signatures


def test_profile_without_battle_prompts_keeps_the_old_behaviour():
    for prof in (script_profile(prompts=False), None):
        c, out = ScriptSim(state=0), found()                                    # script says "no box": unread, ignored
        assert not step_learn_move(c, lambda q: "", out, prof)
        assert c.presses == [] and out.battle_signatures["yes_no"] == YESNO
        assert step_learn_move(c, lambda q: "", out, prof), out.pending
        assert c.presses[:2] == [("Up", "prompt"), ("A", "prompt")]


SMENU, WINDOWS, VAR4 = EW + 0x2000, EW + 0x3000, EW + 0x4000
CB_PARTY = 0x08003001


class FieldSim(PromptSim):
    """The party menu's "Should a move be deleted...?" YES/NO (sMenu, window 3); A on YES closes it and prints the
    forget question, the next A opens the forget screen. A on NO opens "Stop trying to teach X?" with the cursor on YES."""

    def __init__(self, cursor=0, cb2=CB_PARTY, menu_open=True, height=4):
        self.fcur, self.fcb2, self.menu_open, self.var = cursor, cb2, menu_open, "Should a move be deleted and replaced with Ember?"
        self.height = height                  # the sMenu window's height in tiles: 4 is the YES/NO box
        super().__init__(text="Wild TORCHIC appeared!")
        self.phase = "fprompt"
        self._sync()

    def _sync(self):
        if self.phase in ("fprompt", "fwhich", "stop"):
            struct.pack_into("<II", self.iw, GMAIN - IW, 0, self.fcb2)
            self.ew[TEXT - EW:TEXT - EW + 64] = encode_text(self.text).ljust(64, b"\xff")
            self.ew[VAR4 - EW:VAR4 - EW + 80] = encode_text(self.var).ljust(80, b"\xff")
            self.ew[SMENU - EW:SMENU - EW + 6] = bytes([0, 0, self.fcur, 0, 1, 3])
            self.ew[WINDOWS - EW + 3 * 12] = 0 if self.menu_open and self.phase != "fwhich" else 0xFF
            self.ew[WINDOWS - EW + 3 * 12 + 4] = self.height
        else:
            super()._sync()

    def press(self, seq):
        k = seq[0].keys[0]
        if self.phase == "fprompt" and k == "A":
            self.presses.append((k, self.phase))
            if self.fcur == 0:
                self.phase = "fwhich"
            else:
                self.phase, self.fcur, self.var = "stop", 0, "Stop trying to teach Ember?"
            self._sync()
            return 0
        if self.phase == "fwhich" and k == "A":
            self.presses.append((k, self.phase))
            self.phase = "forget"
            self._sync()
            return 0
        return super().press(seq)


def field_found():
    out = found()
    out.symbols["sMenu"] = Symbol(SMENU, 12, ["t"])
    out.symbols["gWindows"] = Symbol(WINDOWS, 12 * 32, ["t"])
    out.symbols["gStringVar4"] = Symbol(VAR4, 1000, ["t"])
    return out


def test_field_prompt_yes_then_one_a_reaches_the_forget_screen():
    c, out = FieldSim(), field_found()
    step_learn_move(c, lambda q: "", out)
    assert out.mode_signatures["move_forget"] == CB_FORGET
    assert [p for p in c.presses if p[0] == "A"] == [("A", "fprompt"), ("A", "fwhich")]


class PrintingSim(FieldSim):
    """FieldSim whose forget question prints for 120 frames (glyph bytes change each frame); an A while it prints
    only finishes the text (live vanilla Emerald, D-548)."""
    left = 0

    def advance(self, n):
        if self.phase == "fwhich" and self.left > 0:
            self.left = max(0, self.left - n)
            self.ew[0x100 + self.left % 64] ^= 0xFF          # new glyph pixels while printing
        return 0

    def press(self, seq):
        if seq[0].keys[0] == "A" and self.phase == "fwhich" and self.left > 0:
            self.presses.append(("A", "printing"))
            self.left = 0
            return 0
        was = self.phase
        r = super().press(seq)
        if was == "fprompt" and self.phase == "fwhich":
            self.left = 120
        return r


def test_field_forget_question_gets_its_a_only_after_it_has_printed():
    c, out = PrintingSim(), field_found()
    step_learn_move(c, lambda q: "", out)
    assert [p for p in c.presses if p[0] == "A"] == [("A", "fprompt"), ("A", "fwhich")]
    assert out.mode_signatures["move_forget"] == CB_FORGET


def test_field_stale_text_in_the_overworld_presses_nothing():
    c, out = FieldSim(cb2=CB_OVER, menu_open=False), field_found()
    assert not step_learn_move(c, lambda q: "", out)
    assert c.presses == [] and "stale" in out.pending["learn_move"]


def test_field_question_still_paging_presses_nothing():
    # live (field TM): gStringVar4 holds the whole question while the party menu still pages "X wants to learn..." /
    # "However..."; an sMenu with two entries and an open window that is not the 4-tile YES/NO box earns no A
    c, out = FieldSim(height=2), field_found()
    assert not step_learn_move(c, lambda q: "", out)
    assert c.presses == [] and "paging" in out.pending["learn_move"]


def test_field_cursor_on_no_presses_nothing():
    c, out = FieldSim(cursor=1), field_found()
    assert not step_learn_move(c, lambda q: "", out)
    assert c.presses == []


def test_field_stop_question_after_the_first_a_gets_no_second_a():
    c, out = FieldSim(), field_found()
    real = c.press

    def press(seq):                       # the cursor slips to NO between the read and the A
        c.fcur = 1
        return real(seq)
    c.press = press
    assert not step_learn_move(c, lambda q: "", out)
    assert c.presses == [("A", "fprompt")] and c.phase == "stop" and "Stop" in out.pending["move_forget"]


HNS_TEXTS = {"STRINGID_TRYTOLEARNMOVE3": "Should another move be forgotten and replaced with {B_BUFF2}?",
             "STRINGID_STOPLEARNINGMOVE": "Do you want to give up on having {B_BUFF1} learn {B_BUFF2}?",
             "STRINGID_GIVENICKNAMECAPTURED": "Would you like to give {B_DEF_NAME} a nickname?"}
VANILLA_TEXTS = {"STRINGID_TRYTOLEARNMOVE3": "Delete a move to make\nroom for {B_BUFF2}?",
                 "STRINGID_STOPLEARNINGMOVE": "Stop learning\n{B_BUFF2}?",
                 "STRINGID_GIVENICKNAMECAPTURED": "Give a nickname to the\ncaptured {B_DEF_NAME}?"}


@pytest.mark.parametrize("strings, text, kind", [
    (HNS_TEXTS, "Should another move be forgotten and replaced with Ember?", "learn"),
    (HNS_TEXTS, "Would you like to give Lotad a nickname?", "nickname"),
    (HNS_TEXTS, "Do you want to give up on having Lotad learn Ember?", None),
    (VANILLA_TEXTS, "Delete a move to make\nroom for Ember?", "learn"),
    (VANILLA_TEXTS, "Give a nickname to the\ncaptured Lotad?", "nickname"),
    (VANILLA_TEXTS, "Stop learning\nEmber?", None),
])
def test_prompts_are_recognised_by_the_roms_own_battle_strings(tmp_path, monkeypatch, strings, text, kind):
    from pipeline import paths
    (tmp_path / "t" / "extracted").mkdir(parents=True)
    (tmp_path / "t" / "extracted" / "battle_text.json").write_text(json.dumps({"strings": strings}))
    monkeypatch.setattr(paths, "ROMS", tmp_path)
    c, out = PromptSim(text=text), known()
    ok = step_learn_move(c, lambda q: "", out, script_profile(prompts=False))
    if kind == "learn":
        assert ok and c.presses[:2] == [("Up", "prompt"), ("A", "prompt")]
    else:                                                       # the nickname prompt stays unanswered
        assert ok == (kind == "nickname") and c.presses == []
        assert kind or "no learn-move or nickname prompt" in out.pending["learn_move"]
