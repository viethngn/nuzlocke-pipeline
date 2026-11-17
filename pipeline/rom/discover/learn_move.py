"""`learn_move` discovery: the yes/no controller, the forget-move screen and its cursor.

Runs only through ``nuz discover <rom> --only learn_move``, live, at the first real 4-move learn
prompt ("Delete a move to make room for X?"). In order:
  1. Reads the controller function while the prompt is up and records it as
     ``battle_signatures["yes_no"]`` (D-057). Nothing is pressed before that.
  2. Presses A (Yes) once, finds the forget screen's callback2 -> ``mode_signatures["move_forget"]``.
  3. Presses Down/Up (two cycles) to find the cursor byte -> symbol ``gMoveForgetCursor``. The cursor
     lives in the summary screen's heap struct, so its address is only a candidate until it has
     followed the presses twice; `learn_move` re-checks it before every A.
  4. STOPS on the forget screen. It never presses A there (that would forget a move), and it does not
     press B: whether B on that screen returns to "Stop learning X?" is not confirmed from the
     expansion source, so the controller backs out by hand and reports what B did.
"""

from __future__ import annotations

import struct

from pipeline.battle.screen import flat
from pipeline.emu.client import EmuClient
from pipeline.rom.charmap import decode_text
from pipeline.rom.discover.battle import UI_WAIT, _byte, _cands, _cycle, _is_rom, _tap
from pipeline.rom.discover.core import Ask, Found

ENTER_POLLS = 12
FORGET_SYMBOL = "gMoveForgetCursor"


def _u32(c: EmuClient, addr: int) -> int:
    return struct.unpack("<I", c.read(addr, 4))[0]


def step_learn_move(c: EmuClient, ask: Ask, out: Found) -> bool:
    gm = out.symbols.get("gMain")
    ctrl = out.symbols.get("gBattlerControllerFuncs")
    text = out.symbols.get("gDisplayedStringBattle")
    over, bat = out.mode_signatures.get("overworld"), out.mode_signatures.get("battle")
    if None in (gm, ctrl, text, over, bat):
        out.pending["learn_move"] = ("needs gMain, gBattlerControllerFuncs, gDisplayedStringBattle and the "
                                     "overworld/battle signatures (run --only battle_ram first)")
        return False
    ask("Open one of these prompts and leave it unanswered, then press Enter: a battle's 'Delete a move to make room for X?' "
        "(4 moves known), a battle's 'Give a nickname to the captured X?', or the field's 'Should a move be deleted and "
        "replaced with X?' (a TM or Rare Candy on a Pokémon with 4 moves)")
    shown = flat(decode_text(c.read(text.addr, 0x100)))
    var = out.symbols.get("gStringVar4")
    shown_var = flat(decode_text(c.read(var.addr, 0x100))) if var is not None else ""
    field = "should a move be deleted" in shown_var and "delete a move" not in shown
    if not field and "delete a move" not in shown:
        if "give a nickname" in shown:
            return _yes_no_only(c, out, ctrl, shown)
        out.pending["learn_move"] = (f"no learn-move or nickname prompt is showing (battle text {shown[:50]!r}, field text "
                                     f"{shown_var[:50]!r}); pressed nothing")
        return False
    if field:
        return _forget_screen(c, out, gm, over, bat, field=True)
    cb2 = gm.addr + 4
    yes_no = _u32(c, ctrl.addr)
    taken = set(out.battle_signatures.values()) - {out.battle_signatures.get("yes_no")}
    if not _is_rom(yes_no) or not yes_no & 1 or yes_no in taken:
        out.pending["yes_no"] = (f"controller 0x{yes_no:08X} is not a Thumb function pointer distinct from "
                                 "the menu signatures; pressed nothing")
        return False
    out.pending.pop("yes_no", None)
    out.battle_signatures["yes_no"] = yes_no                       # recorded before any press (D-057)
    return _forget_screen(c, out, gm, over, bat, field=False)


def _ladder(c: EmuClient) -> list[int]:
    """Bytes that read k, k+1, k+2, k+3 over three Down presses (steady while idle) and are back at k after three Up presses:
    stricter than a single press-and-back cycle, which the summary screen's animated tiles satisfy dozens of times."""
    from pipeline.rom.discover.core import snapshot

    def steady() -> bytes:
        c.advance(40)
        a = snapshot(c)
        c.advance(40)
        b = snapshot(c)
        return {base: bytes(x if x == y else 0xEE for x, y in zip(a[base], b[base])) for base in a}, a

    frames = []
    for i in range(4):
        frames.append(steady())
        if i < 3:
            _tap(c, "Down", 40)
    for _ in range(3):
        _tap(c, "Up", 40)
    back = steady()
    out = []
    for base in frames[0][1]:
        n = len(frames[0][1][base])
        for off in range(n):
            vals = [f[1][base][off] for f in frames]
            if all(f[0][base][off] == f[1][base][off] for f in frames) and vals == [vals[0] + k for k in range(4)] \
                    and back[1][base][off] == vals[0] and back[0][base][off] == vals[0]:
                out.append(base + off)
    return out


def _yes_no_only(c: EmuClient, out: Found, ctrl, shown: str) -> bool:
    """A battle yes/no (the nickname question) is up: record its controller as ``battle_signatures.yes_no`` and press
    nothing (the prompt stays unanswered). The Delete-a-move question is the same kind of yes/no in the same battle
    menu code; the learn_move tool still checks the screen text before every press."""
    yes_no = _u32(c, ctrl.addr)
    taken = set(out.battle_signatures.values()) - {out.battle_signatures.get("yes_no")}
    if not _is_rom(yes_no) or not yes_no & 1 or yes_no in taken:
        out.pending["yes_no"] = (f"controller 0x{yes_no:08X} is not a Thumb function pointer distinct from "
                                 "the menu signatures; pressed nothing")
        return False
    out.pending.pop("yes_no", None)
    out.battle_signatures["yes_no"] = yes_no
    return True


def _forget_screen(c: EmuClient, out: Found, gm, over, bat, *, field: bool) -> bool:
    cb2 = gm.addr + 4
    start = _u32(c, cb2)
    _tap(c, "A", 60)                                               # Yes -> the forget-move screen
    forget = None
    pressed = False
    for _ in range(ENTER_POLLS):
        v = _u32(c, cb2)
        if v not in (over, bat) and v != start:
            forget = v
            break
        if field and not pressed:
            pressed = True                                         # the field says "Which move should be forgotten?" (a ROM
            _tap(c, "A", 90)                                       # string, not in gStringVar4) and waits for A: once
        c.advance(UI_WAIT)
    if forget is None:
        out.pending["move_forget"] = "callback2 did not leave the prompt's screen after Yes; nothing more pressed"
        return False
    out.pending.pop("move_forget", None)
    out.mode_signatures["move_forget"] = forget
    cands = _ladder(c)
    ok = True
    if len(cands) == 1:
        out.pending.pop(FORGET_SYMBOL, None)
        out.add(FORGET_SYMBOL, cands[0], 1,
                "forget-move screen: byte +1 on Down and back on Up, 2 cycles; 1 candidate. It sits in the "
                "summary screen's heap struct (not a fixed global): learn_move re-reads it before every A")
        if _byte(c, cands[0]) > 4:
            out.pending[FORGET_SYMBOL] = f"candidate reads {_byte(c, cands[0])} after the cycles, not 0-4"
            del out.symbols[FORGET_SYMBOL]
            ok = False
    else:
        out.pending[FORGET_SYMBOL] = "forget cursor byte +/-1 on Down/Up; " + _cands(cands)
        ok = False
    out.pending["learn_move.forget_screen"] = (
        "left open on the forget-move screen: A was NOT pressed there. Press B yourself and note whether it "
        "returns to 'Stop learning X?' (then answer as you like); learn_move's skip path relies on No at "
        "'Delete a move?' instead, so B here is not needed by the code")
    return ok
