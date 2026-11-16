"""The `learn_move` discovery step against a simulated learn-move prompt."""
import struct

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


def test_step_learn_move_records_yes_no_forget_screen_and_cursor():
    c, out = PromptSim(), found()
    assert step_learn_move(c, lambda q: "", out), out.pending
    assert out.battle_signatures["yes_no"] == YESNO
    assert out.mode_signatures["move_forget"] == CB_FORGET
    assert out.symbols["gMoveForgetCursor"].addr == HEAP_CURSOR
    assert "heap" in " ".join(out.symbols["gMoveForgetCursor"].evidence)
    # A (Yes) once, then only Down/Up: never A on the forget screen, never B (unconfirmed), no forgetting
    assert c.presses[0] == ("A", "prompt")
    assert all(k in ("Down", "Up") for k, ph in c.presses[1:] if ph == "forget")
    assert "B" not in [k for k, _ in c.presses] and c.phase == "forget" and c.cur == 0
    assert "forget" in out.pending["learn_move.forget_screen"].lower()


def test_step_learn_move_prompt_not_on_screen_presses_nothing():
    c, out = PromptSim(text="Wild TORCHIC appeared!"), found()
    assert not step_learn_move(c, lambda q: "", out)
    assert c.presses == [] and "yes_no" not in out.battle_signatures
    assert "learn_move" in out.pending


def test_step_learn_move_unmoving_cursor_is_pending_not_guessed():
    c, out = PromptSim(forget_cursor_moves=False), found()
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
    c, out = PromptSim(), found()
    run_discovery(c, lambda q: "", "expansion", out, only={"learn_move"})
    assert out.battle_signatures["yes_no"] == YESNO and "gMoveForgetCursor" in out.symbols
