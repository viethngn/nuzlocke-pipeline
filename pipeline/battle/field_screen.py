"""What is on screen in a double battle: every battler's controller and cursors, in one bridge round trip.

The doubles counterpart of `screen.read_screen` (which stays as it is for single battles). Never presses anything.
Classified from the profile only: controller signatures in `battle_signatures`, symbols in `symbols`.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from pipeline.battle.screen import (PRINTER_SIZE, is_prompt, printer_state, script_prompt, script_ranges,
                                    text_wait_printer, waits_for_press)
from pipeline.battle.seats import battle_format
from pipeline.battle.state import TEXT_BYTES
from pipeline.emu.client import EmuClient
from pipeline.rom.charmap import decode_text
from pipeline.rom.profile import Profile, require

# battle_signatures names of the controller functions that wait for the player's choice, and the phase each means
CHOOSING = ("action_menu", "move_menu", "target_picker", "show_targets", "show_field")


@dataclass
class FieldScreen:
    cb2: int
    mode: str | None
    format: str | None                  # seats.battle_format; None when gBattleTypeFlags is not discovered
    flags: int | None
    ctrls: tuple[int, int, int, int]
    phase: str | None                   # battle only: one of CHOOSING, prompt or busy
    chooser: int | None                 # battler whose controller is a choosing function
    selecting: int | None               # battler whose controller is battle_signatures.party_select
    action_cursors: tuple               # 4 entries, None where the symbol is narrower
    move_cursors: tuple
    target_cursor: int | None           # gMultiUsePlayerCursor, None when the profile lacks it
    text: str
    vartext: str
    paging: bool | None = None          # the message printer waits for A; None unless battle_text_wait is verified
    printer: str | None = None          # printer_state of the message printer; None unless battle_text_wait is verified

    @property
    def all_text(self) -> str:
        return (self.text + "\n" + self.vartext).strip()


def _known(p: Profile, name: str):
    s = p.symbols.get(name)
    return s if s and s.evidence else None


def read_field_screen(c: EmuClient, p: Profile) -> FieldScreen:
    gmain = require(p, "gMain")
    ctrl_s = require(p, "gBattlerControllerFuncs")
    act = require(p, "gActionSelectionCursor")
    mov = require(p, "gMoveSelectionCursor")
    text_s = require(p, "gDisplayedStringBattle")
    var, flags_s, tcur = _known(p, "gStringVar4"), _known(p, "gBattleTypeFlags"), _known(p, "gMultiUsePlayerCursor")
    prn = text_wait_printer(p)
    nact, nmov = max(1, act.size), max(1, mov.size)
    ranges = [(gmain.addr, 8), (ctrl_s.addr, 16), (act.addr, nact), (mov.addr, nmov), (text_s.addr, TEXT_BYTES)]
    opt = [(s, n) for s, n in ((var, TEXT_BYTES), (flags_s, 4), (tcur, 1)) if s]
    script = script_ranges(p)
    res = c.read_many(ranges + [(s.addr, n) for s, n in opt] + ([(prn, PRINTER_SIZE)] if prn is not None else [])
                      + (script or []))
    got = {s.addr: raw for (s, _), raw in zip(opt, res[5:])}
    cb2 = struct.unpack_from("<I", res[0], 4)[0]
    ctrls = struct.unpack("<4I", res[1])
    text = decode_text(res[4])
    vartext = decode_text(got[var.addr]) if var else ""
    flags = struct.unpack("<I", got[flags_s.addr])[0] if flags_s else None
    pstate = printer_state(res[5 + len(opt)]) if prn is not None else None
    paging = None if pstate is None else pstate == "paging"
    mode = next((n for n, v in p.mode_signatures.items() if v == cb2), None)
    sigs = p.battle_signatures
    kind = {sigs[k]: k for k in CHOOSING if sigs.get(k) is not None}
    chooser = next((b for b, f in enumerate(ctrls) if f in kind), None)
    psel = sigs.get("party_select")
    selecting = next((b for b, f in enumerate(ctrls) if psel is not None and f == psel), None)
    phase = None
    if mode == "battle":
        # a choosing controller wins over the text; a question is never answered by a blind A
        sp = script_prompt(c, p, res[-3:]) if script and chooser is None else None    # the script decides first
        # with an unread printer, a question line the script calls no box waits, never an A (doubles has no
        # printing phase: it reads as a prompt, which presses nothing)
        unread_q = pstate is None and is_prompt(text, None, waits_for_press(res[4]))
        phase = kind[ctrls[chooser]] if chooser is not None else ("prompt" if sp[0] or unread_q else "busy") if sp else \
            "prompt" if is_prompt(text, "idle" if pstate == "printing" else pstate, waits_for_press(res[4])) \
            else "busy"   # doubles has no printing wait: as before

    def cursors(raw: bytes) -> tuple:
        return tuple(raw[b] if b < len(raw) else None for b in range(4))

    return FieldScreen(cb2=cb2, mode=mode, format=battle_format(flags), flags=flags, ctrls=ctrls, phase=phase,
                       chooser=chooser, selecting=selecting, action_cursors=cursors(res[2]),
                       move_cursors=cursors(res[3]), target_cursor=got[tcur.addr][0] if tcur else None,
                       text=text, vartext=vartext, paging=paging, printer=pstate)
