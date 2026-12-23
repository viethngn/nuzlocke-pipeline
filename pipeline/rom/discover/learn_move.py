"""`learn_move` discovery: the yes/no controller, the forget-move screen and its cursor.

Runs only through ``nuz discover <rom> --only learn_move``, live, at the first real 4-move learn
prompt ("Delete a move to make room for X?"). In order:
  1. Reads the controller function while the prompt is up and records it as
     ``battle_signatures["yes_no"]`` (D-057). Nothing is pressed before that. That controller is the player's idle
     routine (D-130; vanilla PlayerBufferRunCommand), a "printing finished" gate for the play tools, never proof of a
     box: where the profile has ``mechanics.battle_prompts`` the battle script must show the box open (state 1).
  Nothing is pressed unless the screen backs the text (both buffers keep stale strings): the battle prompt needs
  callback2 == battle and the yes/no controller; the field one needs the YES/NO box itself open (a two-option sMenu
  whose window is up and 4 tiles high, cursor on YES), not only the question's text: the party menu holds the whole
  question in gStringVar4 while it still pages "X wants to learn..." / "However..." (live, field TM).
  2. Presses A (Yes) once (battle: Up first, as its cursor is not a known symbol; only when the yes/no controller was
     recorded on an earlier run or prompt, and the live one equals it: a first sight records it and stops), finds the forget screen's callback2 -> ``mode_signatures["move_forget"]``.
  3. Presses Down/Up (two cycles) to find the cursor byte -> symbol ``gMoveForgetCursor``: evidence only. It lives in
     the summary screen's heap struct (no malloc header of its own), whose address differs between the field and a
     battle (tides-04), so `learn_move` calibrates the cursor on the screen itself every time.
  4. STOPS on the forget screen. It never presses A there (that would forget a move), and it does not
     press B: whether B on that screen returns to "Stop learning X?" is not confirmed from the
     expansion source, so the controller backs out by hand and reports what B did.
"""

from __future__ import annotations

import struct

from pipeline.battle.screen import flat
from pipeline.battle.texts import load_texts
from pipeline.emu.client import EmuClient
from pipeline.rom.charmap import decode_text
from pipeline.rom.discover.battle import UI_WAIT, _byte, _cands, _cycle, _is_rom, _tap
from pipeline.rom.discover.core import Ask, Found
from pipeline.rom.discover.dialogue import _wait_printed

ENTER_POLLS = 12
FORGET_SYMBOL = "gMoveForgetCursor"


def _u32(c: EmuClient, addr: int) -> int:
    return struct.unpack("<I", c.read(addr, 4))[0]


def _script_box(c: EmuClient, profile) -> str | None:
    """The battle script's open box kind (screen.SCRIPT_KINDS) or None when none is up; "unread" when the profile lacks
    `mechanics.battle_prompts` or the script cannot say. The controller recorded as yes_no is the player controller's idle
    routine on both engines (D-130; vanilla 0x08057505 PlayerBufferRunCommand): it never proves a box, the script does."""
    from pipeline.battle.screen import script_prompt, script_ranges
    ranges = script_ranges(profile) if profile is not None else None
    got = script_prompt(c, profile, c.read_many(ranges)) if ranges else None
    return "unread" if got is None else got[0]


def step_learn_move(c: EmuClient, ask: Ask, out: Found, profile=None) -> bool:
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
        "replaced with X?' (a TM or Rare Candy on a Pokémon with 4 moves); the ROM may word them differently")
    shown = flat(decode_text(c.read(text.addr, 0x100)))
    texts = load_texts(getattr(profile, "rom_id", None))     # the ROM's own wording; Emerald's literals as the fallback
    learn, nickname = bool(texts.match("delete_a_move", shown)), bool(texts.match("give_a_nickname", shown))
    shown_var = _var_text(c, out)
    cb = _u32(c, gm.addr + 4)
    # both text buffers keep their last string after the prompt closes: the text alone never earns a press
    if "should a move be deleted" in shown_var and not learn:
        if cb in (over, bat) or _field_yes_no(c, out) != 0:
            out.pending["learn_move"] = (f"field text {shown_var[:50]!r} but no YES/NO box with the cursor on YES is open "
                                         f"off the overworld (callback2 0x{cb:08X}): stale text, or the question still "
                                         "paging; press A through its pages until YES/NO shows, then run again. Pressed nothing")
            return False
        return _forget_screen(c, out, gm, over, bat, field=True)
    if not learn and not nickname:
        out.pending["learn_move"] = (f"no learn-move or nickname prompt is showing (battle text {shown[:50]!r}, field text "
                                     f"{shown_var[:50]!r}); pressed nothing")
        return False
    if cb != bat:
        out.pending["learn_move"] = (f"battle text {shown[:50]!r} but callback2 0x{cb:08X} is not the battle's: stale text; "
                                     "pressed nothing")
        return False
    want = "learn_move" if learn else "nickname"
    box = _script_box(c, profile)
    if box not in ("unread", want):     # the text stays after the box closes; the idle controller proves nothing
        out.pending["learn_move"] = (f"battle text {shown[:50]!r} but the battle script has no {want} box open "
                                     f"(reads {box!r}): stale text or the question still printing; pressed nothing")
        return False
    had = out.battle_signatures.get("yes_no")
    yes_no = _record_yes_no(c, out, ctrl)
    if yes_no is None or not learn:
        return yes_no is not None                                   # the nickname prompt stays unanswered
    if had is None:     # first sight: the controller is known only by being unrecorded, not enough for Up+A
        out.pending["learn_move"] = (f"recorded the battle yes/no controller 0x{yes_no:08X} on first sight (callback2 battle, "
                                     "the learn-move question in the battle text, a Thumb pointer distinct from the menu signatures); "
                                     "pressed nothing. Run --only learn_move again at the prompt to go on")
        return False
    _tap(c, "Up", 40)            # the battle YES/NO cursor is not a discovered symbol: Up puts it on YES and never answers
    if _u32(c, ctrl.addr) != yes_no or _u32(c, gm.addr + 4) != bat or _script_box(c, profile) not in ("unread", want):
        out.pending["learn_move"] = "the YES/NO controller left after Up: not the prompt; nothing more pressed"
        return False
    return _forget_screen(c, out, gm, over, bat, field=False)


def _field_yes_no(c: EmuClient, out: Found) -> int | None:
    """The cursor (0 = YES) of an open YES/NO box (a two-option sMenu whose window is up and 4 tiles high, as
    MenuDriver.yes_no reads it), or None when none is open or it cannot be read."""
    from pipeline.rom.discover.field_menus import WINDOW_BYTES, WINDOW_COUNT, read_smenu
    sm, gw = out.symbols.get("sMenu"), out.symbols.get("gWindows")
    if sm is None or gw is None:
        return None
    m = read_smenu(c, sm.addr)
    if m["max"] - m["min"] != 1 or m["window"] >= WINDOW_COUNT:
        return None
    ent = c.read(gw.addr + m["window"] * WINDOW_BYTES, 5)
    return m["cursor"] if ent[0] != 0xFF and ent[4] == 4 else None


def _record_yes_no(c: EmuClient, out: Found, ctrl) -> int | None:
    """Record the running controller as ``battle_signatures.yes_no``. A verified value that differs is kept, never replaced
    on this weaker evidence: the conflict goes to pending."""
    yes_no = _u32(c, ctrl.addr)
    old = out.battle_signatures.get("yes_no")
    taken = set(out.battle_signatures.values()) - {old}
    if not _is_rom(yes_no) or not yes_no & 1 or yes_no in taken:
        out.pending["yes_no"] = (f"controller 0x{yes_no:08X} is not a Thumb function pointer distinct from "
                                 "the menu signatures; pressed nothing")
        return None
    if old is not None and old != yes_no:
        out.pending["yes_no"] = (f"conflict: kept the recorded yes_no 0x{old:08X}; this prompt's controller reads "
                                 f"0x{yes_no:08X}; pressed nothing")
        return None
    out.pending.pop("yes_no", None)
    out.battle_signatures["yes_no"] = yes_no                       # recorded before any press (D-057)
    return yes_no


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


def _var_text(c: EmuClient, out: Found) -> str:
    var = out.symbols.get("gStringVar4")
    return flat(decode_text(c.read(var.addr, 0x100))) if var is not None else ""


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
            if "stop" in _var_text(c, out):                        # NO was answered: "Stop trying to teach X?" (YES = give up)
                out.pending["move_forget"] = "'Stop trying to teach' came up after the first A; nothing more pressed"
                return False
            if _field_yes_no(c, out) is None:                      # the YES/NO closed: "Which move should be forgotten?" (a
                pressed = True                                     # ROM string, not in gStringVar4) waits for A: once,
                _wait_printed(c)                                   # after it has printed (an A while it prints is spent
                _tap(c, "A", 90)                                   # on the text, live vanilla Emerald, D-548)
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
                "summary screen's heap struct (not a fixed global): evidence only, learn_move calibrates the cursor on "
                "the screen every time")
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

