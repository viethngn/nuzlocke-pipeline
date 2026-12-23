"""`battle_text_wait` discovery on a fake client: the mark is written only after a waiting text page AND a non-waiting
printer at a proven-open yes/no box; nothing is ever pressed."""
import struct

from pipeline.rom.charmap import encode_text
from pipeline.rom.discover.core import Found
from pipeline.rom.discover.text_wait import step_battle_text_wait
from pipeline.rom.profile import Symbol
from pipeline.world.rom_image import ROM_BASE, RomImage

GMAIN, CTRL, TEXT, PRN = 0x03001000, 0x03002244, 0x020000CC, 0x0203B51C
BATTLE, OVER, YESNO, BUSY = 0x08080549, 0x08179791, 0x0805CC2D, 0x080666D1
YES_NO_STR = 0x100          # "Yes\nNo" in the fake ROM; the printer's currentChar ends right after its 0xFF


def rom() -> RomImage:
    b = bytearray(0x400)
    raw = encode_text("Yes\nNo")                    # ends in 0xFF
    b[YES_NO_STR - 1] = 0xFF
    b[YES_NO_STR:YES_NO_STR + len(raw)] = raw
    return RomImage.from_bytes(bytes(b))


YES_NO_END = ROM_BASE + YES_NO_STR + len(encode_text("Yes\nNo"))


def printer(cur=0x020000CC, window=0, active=0, state=0) -> bytes:
    p = bytearray(0x24)
    struct.pack_into("<I", p, 0, cur)
    p[4], p[0x1B], p[0x1C] = window, active, state
    return bytes(p)


class Sim:
    """Two screens, switched by each ask: the text page, then the yes/no box. No press method: a press would raise."""

    def __init__(self, screens):
        self.screens, self.i = screens, -1

    def ask(self, q):
        self.i += 1
        return ""

    def read(self, addr, n):
        cb, ctrl, text, printers = self.screens[self.i]
        mem = {GMAIN: struct.pack("<II", 0, cb), CTRL: struct.pack("<I", ctrl),
               TEXT: encode_text(text).ljust(0x100, b"\xff"), PRN: b"".join(printers)}
        for base, d in mem.items():
            if base <= addr and addr + n <= base + len(d):
                return d[addr - base:addr - base + n]
        raise AssertionError(hex(addr))


def found() -> Found:
    out = Found()
    for n, a in (("gMain", GMAIN), ("gBattlerControllerFuncs", CTRL), ("gDisplayedStringBattle", TEXT),
                 ("gTextPrinters", PRN)):
        out.symbols[n] = Symbol(a, 4, ["t"])
    out.mode_signatures["battle"] = BATTLE
    out.battle_signatures["yes_no"] = YESNO
    return out


# Seaglass-like: entry 0 is sTempTextPrinter (last print's window, active, state 0), entry 1 window 0's printer
PAGE = (BATTLE, BUSY, "TWINS GINA & MIA\nwould like to battle!",
        [printer(window=0, active=1), printer(active=1, state=2), printer(window=1)])
BOX = (BATTLE, YESNO, "Use next POKéMON?",
       [printer(YES_NO_END, window=12, active=1), printer(), printer(window=1)])


def run(page=PAGE, box=BOX, out=None):
    out = out or found()
    sim = Sim([page, box])
    return step_battle_text_wait(sim, sim.ask, out, rom()), out


def test_both_states_seen_write_the_verified_mark_on_window_0s_printer():
    ok, out = run()
    m = out.mechanics["battle_text_wait"]
    assert ok and m["kind"] == "verified" and m["printer"] == f"0x{PRN + 0x24:08X}" and len(m["evidence"]) == 2
    assert "state 2" in m["evidence"][0] and "active 0" in m["evidence"][1]


def test_a_page_with_no_waiting_printer_writes_nothing():
    page = PAGE[:3] + ([printer(window=0, active=1), printer(active=1, state=0), printer(window=1)],)
    ok, out = run(page=page)
    assert not ok and "battle_text_wait" not in out.mechanics and "nothing written" in out.pending["battle_text_wait"]


def test_a_box_not_proven_open_writes_nothing():
    for box in ((BATTLE, BUSY) + BOX[2:],                                         # not the yes/no controller
                (BATTLE, YESNO, "I'm in shock--I lost?", BOX[3]),                  # not a known prompt text
                BOX[:3] + ([printer(window=12, active=1), printer(), printer()],),  # no "Yes/No" printed
                (OVER,) + BOX[1:]):                                               # stale text off the battle
        ok, out = run(box=box)
        assert not ok and "battle_text_wait" not in out.mechanics, box


def test_a_printer_still_waiting_at_the_box_writes_nothing():
    box = BOX[:3] + ([printer(YES_NO_END, window=12, active=1), printer(active=1, state=1), printer()],)
    ok, out = run(box=box)
    assert not ok and "battle_text_wait" not in out.mechanics and "does not tell" in out.pending["battle_text_wait"]


def test_missing_prerequisites_ask_nothing():
    out = found()
    del out.battle_signatures["yes_no"]
    sim = Sim([PAGE, BOX])
    assert not step_battle_text_wait(sim, sim.ask, out, rom()) and sim.i == -1
    assert not step_battle_text_wait(sim, sim.ask, found(), None) and sim.i == -1


def test_cli_refuses_outside_a_test_run(monkeypatch, capsys):
    import argparse

    from pipeline import cli, dev

    def no(rom_id):
        raise dev.DevError("no active run")

    monkeypatch.setattr(dev, "require_test_run", no)
    monkeypatch.setattr("pipeline.rom.discover.discover", lambda *a, **k: (_ for _ in ()).throw(AssertionError("ran")))
    args = argparse.Namespace(rom_id="x", layout=None, only="battle_text_wait")
    assert cli.cmd_discover(args) == 1 and "test run" in capsys.readouterr().err


def test_seaglass_profile_carries_the_mark_on_window_0s_printer():
    from pipeline.battle.screen import text_wait_printer
    from pipeline.rom.profile import load_profile
    p = load_profile("seaglass-3.0-b9f4d332")
    assert text_wait_printer(p) == p.symbols["gTextPrinters"].addr == 0x0203B540     # fix wave round 5, item 7


# -- vanilla: the box is proven by the battle script (mechanics.battle_prompts), printers all inactive (D-373) ------
INSTR, COMM, LEARNST, ROMOP = 0x02005000, 0x02005010, 0x02005020, 0x08100000
NICK_OP, YESNO_OP = 0xF3, 0x5A


class ScriptSim(Sim):
    def __init__(self, screens, op=NICK_OP, state=1):
        super().__init__(screens)
        self.op, self.state = op, state

    def read(self, addr, n):
        if addr == ROMOP:
            return bytes([self.op]) * n
        return super().read(addr, n)

    def read_many(self, rs):
        mem = {INSTR: struct.pack("<I", ROMOP), COMM: bytes([self.state, 0]), LEARNST: b"\x00"}
        return [mem[a][:n] for a, n in rs]


def script_profile(prompts=True):
    from pipeline.rom.profile import Profile
    s = {"gBattlescriptCurrInstr": Symbol(INSTR, 4, ["t"]), "gBattleCommunication": Symbol(COMM, 2, ["t"]),
         "gBattleScripting.learnMoveState": Symbol(LEARNST, 1, ["t"])}
    mech = {"battle_prompts": {"opcodes": {"yesnobox": YESNO_OP, "trygivecaughtmonnick": NICK_OP}, "text_opcodes": {},
                               "evidence": ["t"], "state": {"yesnobox": "gBattleCommunication+0",
                                                            "trygivecaughtmonnick": "gBattleCommunication+0"}}
            } if prompts else {}
    return Profile(rom_id="t", sha1="", base="x", layout="vanilla", symbols=s, mechanics=mech)


# vanilla: the question has finished printing, every printer reads active 0
IDLE_BOX = (BATTLE, YESNO, "Give a nickname to the\ncaptured Lotad?", [printer(), printer(), printer()])


def run_script(state=1, box=IDLE_BOX, profile=None):
    out = found()
    sim = ScriptSim([PAGE, box], state=state)
    return step_battle_text_wait(sim, sim.ask, out, rom(), profile or script_profile()), out


def test_script_box_at_state_1_proves_the_box_without_a_yes_no_printer():
    ok, out = run_script()
    m = out.mechanics["battle_text_wait"]
    assert ok and m["kind"] == "verified" and m["printer"] == f"0x{PRN + 0x24:08X}"
    assert "battle script nickname box open" in m["evidence"][1] and "Yes/No" not in m["evidence"][1]


def test_script_state_not_1_is_not_proven_open_and_records_nothing():
    ok, out = run_script(state=0)                    # a plain text page: the box is not up yet
    assert not ok and "battle_text_wait" not in out.mechanics
    assert "battle script box None" in out.pending["battle_text_wait"] and "nothing written" in out.pending["battle_text_wait"]


def test_without_battle_prompts_the_printer_text_proof_stays():
    ok, out = run_script(box=BOX, profile=script_profile(prompts=False))      # "Yes/No" printed to window 12
    assert ok and "'Yes/No' printed to window 12" in out.mechanics["battle_text_wait"]["evidence"][1]
    ok, out = run_script(profile=script_profile(prompts=False))               # idle printers, no script proof
    assert not ok and "battle_text_wait" not in out.mechanics and "'unread'" in out.pending["battle_text_wait"]


def test_run_discovery_passes_the_profile_to_the_step(monkeypatch):
    import pipeline.rom.discover.runner as runner
    got = []
    monkeypatch.setattr(runner, "step_battle_text_wait", lambda c, ask, out, rom, profile=None: got.append(profile) or True)
    prof = script_profile()
    runner.run_discovery(None, lambda q: "", "vanilla", Found(), only={"battle_text_wait"}, profile=prof)
    assert got == [prof] and got[0] is prof


def test_a_box_in_the_roms_own_wording_is_a_known_prompt():
    """Heart & Soul's strings: known by the ROM's extracted file only, and its other questions stay unknown."""
    from dataclasses import replace
    hns = replace(script_profile(), rom_id="pokemon-hns-79ee6df0")
    for shown in ("Would you like to give Lotad a\nnickname?", "Should another move be forgotten and\nreplaced with Ember?",
                  "Do you want to give up on having\nKELPIE learn Ember?"):
        box = (*IDLE_BOX[:2], shown, IDLE_BOX[3])
        assert run_script(box=box, profile=hns)[0], shown
        ok, out = run_script(box=box)
        assert not ok and "battle_text_wait" not in out.mechanics, shown
    assert not run_script(box=(*IDLE_BOX[:2], "Would you like to give up?", IDLE_BOX[3]), profile=hns)[0]
