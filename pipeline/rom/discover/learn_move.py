"""`learn_move` discovery: the yes/no controller, the forget-move screen and its cursor.

Runs only through ``nuz discover <rom> --only learn_move``, live, at the first real 4-move learn
prompt ("Delete a move to make room for X?"). In order:
  1. Reads the controller function while the prompt is up and records it as
     ``battle_signatures["yes_no"]`` (D-057). Nothing is pressed before that.
  Nothing is pressed unless the screen backs the text (both buffers keep stale strings): the battle prompt needs
  callback2 == battle and the yes/no controller; the field one needs a two-option sMenu open with the cursor on YES.
  2. Presses A (Yes) once (battle: Up first, as its cursor is not a known symbol; only when the yes/no controller was
     recorded on an earlier run or prompt, and the live one equals it: a first sight records it and stops), finds the forget screen's callback2 -> ``mode_signatures["move_forget"]``.
  3. Presses Down/Up (two cycles) to find the cursor byte -> symbol ``gMoveForgetCursor`` (evidence only: it
     lives in the summary screen's heap struct, whose address differs between the field and a battle; tides-04).
     Then, pressing nothing, finds that struct: the allocated heap block holding the cursor (malloc header), the one
     static EWRAM word pointing at its data -> symbol ``sMonSummaryScreen``, and where in it the shown Pokémon's four
     move ids sit (a party Pokémon's, found once) -> ``layouts.SummaryScreen`` {firstMoveIndex, moves}. `learn_move`
     reads the cursor through that pointer and checks the move list against the learner before any press counts.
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
from pipeline.rom.discover.core import EWRAM, Ask, Found, snapshot
from pipeline.state.pokemon import LAYOUTS, PARTY_MON_SIZE, Mon, decode_party_mon

ENTER_POLLS = 12
FORGET_SYMBOL = "gMoveForgetCursor"
SUMMARY_PTR, SUMMARY_LAYOUT = "sMonSummaryScreen", "SummaryScreen"
SUMMARY_SPAN = 0x8000        # bytes of the struct searched for the move list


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
    shown_var = _var_text(c, out)
    cb = _u32(c, gm.addr + 4)
    # both text buffers keep their last string after the prompt closes: the text alone never earns a press
    if "should a move be deleted" in shown_var and "delete a move" not in shown:
        if cb in (over, bat) or _field_yes_no(c, out) != 0:
            out.pending["learn_move"] = (f"field text {shown_var[:50]!r} but no YES/NO menu with the cursor on YES is open "
                                         f"off the overworld (callback2 0x{cb:08X}); stale text? pressed nothing")
            return False
        return _forget_screen(c, out, gm, over, bat, field=True)
    if "delete a move" not in shown and "give a nickname" not in shown:
        out.pending["learn_move"] = (f"no learn-move or nickname prompt is showing (battle text {shown[:50]!r}, field text "
                                     f"{shown_var[:50]!r}); pressed nothing")
        return False
    if cb != bat:
        out.pending["learn_move"] = (f"battle text {shown[:50]!r} but callback2 0x{cb:08X} is not the battle's: stale text; "
                                     "pressed nothing")
        return False
    had = out.battle_signatures.get("yes_no")
    yes_no = _record_yes_no(c, out, ctrl)
    if yes_no is None or "delete a move" not in shown:
        return yes_no is not None                                   # the nickname prompt stays unanswered
    if had is None:     # first sight: the controller is known only by being unrecorded, not enough for Up+A
        out.pending["learn_move"] = (f"recorded the battle yes/no controller 0x{yes_no:08X} on first sight (callback2 battle, "
                                     "'delete a move' in the battle text, a Thumb pointer distinct from the menu signatures); "
                                     "pressed nothing. Run --only learn_move again at the prompt to go on")
        return False
    _tap(c, "Up", 40)            # the battle YES/NO cursor is not a discovered symbol: Up puts it on YES and never answers
    if _u32(c, ctrl.addr) != yes_no or _u32(c, gm.addr + 4) != bat:
        out.pending["learn_move"] = "the YES/NO controller left after Up: not the prompt; nothing more pressed"
        return False
    return _forget_screen(c, out, gm, over, bat, field=False)


def _field_yes_no(c: EmuClient, out: Found) -> int | None:
    """The cursor (0 = YES) of an open two-option sMenu, or None when none is open or it cannot be read."""
    from pipeline.rom.discover.field_menus import read_smenu, window_open
    sm = out.symbols.get("sMenu")
    if sm is None:
        return None
    m = read_smenu(c, sm.addr)
    return m["cursor"] if m["max"] - m["min"] == 1 and window_open(c, out, m["window"]) else None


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
                pressed = True                                     # ROM string, not in gStringVar4) waits for A: once
                _tap(c, "A", 90)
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
            ok = _summary_struct(c, out, cands[0])
    else:
        out.pending[FORGET_SYMBOL] = "forget cursor byte +/-1 on Down/Up; " + _cands(cands)
        ok = False
    out.pending["learn_move.forget_screen"] = (
        "left open on the forget-move screen: A was NOT pressed there. Press B yourself and note whether it "
        "returns to 'Stop learning X?' (then answer as you like); learn_move's skip path relies on No at "
        "'Delete a move?' instead, so B here is not needed by the code")
    return ok


def _party_moves(c: EmuClient, out: Found) -> list[tuple[int, ...]]:
    """The four move ids of each party Pokémon that knows four moves (any layout that decodes it)."""
    party, cnt = out.symbols.get("gPlayerParty"), out.symbols.get("gPlayerPartyCount")
    if party is None or cnt is None:
        return []
    n = min(_byte(c, cnt.addr), 6)
    raw = c.read(party.addr, 6 * PARTY_MON_SIZE)
    found = []
    for i in range(n):
        for lay in LAYOUTS:
            m = decode_party_mon(raw[i * PARTY_MON_SIZE:(i + 1) * PARTY_MON_SIZE], lay)
            if isinstance(m, Mon) and m.species and all(m.moves):
                found.append(tuple(m.moves[:4]))
                break
    return found


def _summary_struct(c: EmuClient, out: Found, cursor: int) -> bool:
    """``sMonSummaryScreen`` and ``layouts.SummaryScreen``, pressing nothing: the allocated heap block that holds the
    cursor byte, the one static EWRAM word pointing at its data, and the offset of the shown Pokémon's move ids in it."""
    from pipeline.rom.discover.naming_screen import heap_headers
    sn = snapshot(c)
    heads = heap_headers(sn[EWRAM[0]])
    block = next(((h + 16, size) for h, (alloc, size) in heads.items() if alloc and h + 16 <= cursor < h + 16 + size), None)
    if block is None:
        out.pending[SUMMARY_PTR] = f"no allocated heap block (malloc header) holds the forget cursor 0x{cursor:08X}"
        return False
    data, size = block
    lo, hi = min(heads), max(h + 16 + s for h, (_, s) in heads.items())
    blob = sn[EWRAM[0]]
    ptrs = [EWRAM[0] + 4 * k for k, (v,) in enumerate(struct.iter_unpack("<I", blob[:len(blob) // 4 * 4]))
            if v == data and not lo <= EWRAM[0] + 4 * k < hi]
    if len(ptrs) != 1:
        out.pending[SUMMARY_PTR] = (f"heap block 0x{data:08X} holds the forget cursor (+0x{cursor - data:X}); static EWRAM "
                                    f"words pointing at it: {_cands(ptrs)} (need one)")
        return False
    raw = c.read(data, min(size, SUMMARY_SPAN))
    offs = set()
    for moves in _party_moves(c, out):
        pat, i = struct.pack("<4H", *moves), -1
        while (i := raw.find(pat, i + 1)) != -1:
            if i % 2 == 0:
                offs.add(i)
    if len(offs) != 1:
        out.pending[SUMMARY_LAYOUT] = (f"the party's four-move lists sit at {len(offs)} offsets of the summary block "
                                       f"0x{data:08X} (need one; a party Pokémon with four moves must be shown)")
        return False
    out.pending.pop(SUMMARY_PTR, None)
    out.pending.pop(SUMMARY_LAYOUT, None)
    out.add(SUMMARY_PTR, ptrs[0], 4,
            f"the only static EWRAM pointer to the allocated heap block 0x{data:08X} (size 0x{size:X}) holding the forget "
            f"cursor at +0x{cursor - data:X} (Down/Up ladder) and the shown Pokémon's move ids at +0x{min(offs):X}; "
            "learn_move reads the cursor through it every time (the block moves with the heap)")
    out.layouts[SUMMARY_LAYOUT] = {"firstMoveIndex": cursor - data, "moves": min(offs)}
    return True
