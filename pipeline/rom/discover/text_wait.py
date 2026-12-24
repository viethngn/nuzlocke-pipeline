"""`battle_text_wait` discovery: proves on this ROM that the battle message printer's wait-for-A read tells a text page
from an open yes/no box. Presses nothing.

Runs only through ``nuz discover <rom> --only battle_text_wait`` on a test run (the CLI checks ``require_test_run``).
It writes ``mechanics.battle_text_wait`` {kind: verified, printer, evidence}, which `battle/screen.py` needs before it
pages an unknown "?" line, only after it has seen both, live:
  1. a plain battle text page waiting for A (a trainer's "... would like to battle!" or defeat line, before any A):
     exactly one of the first printers is window 0's (windowId byte 0), active and in a wait state;
  2. a real battle yes/no box open: callback2 battle, the controller == ``battle_signatures.yes_no``, a known prompt
     text, and the box itself: with `mechanics.battle_prompts` in the profile the battle script's box state (yesnobox,
     trygivecaughtmonnick, ... at state 1, as learn_move reads it; D-373), else a printer of another window whose last
     string was the box's own "Yes/No" (ROM; on vanilla that print has finished and no printer is active): that same
     window-0 printer is NOT waiting.
The recorded ``gTextPrinters`` address (the fishing check) may be sTempTextPrinter, which sits right before
sTextPrinters on expansion (its windowId follows every print): the step finds window 0's printer by its bytes and
never assumes an index.
"""

from __future__ import annotations

import struct

from pipeline.battle.screen import (PRINTER_ACTIVE, PRINTER_SIZE, PRINTER_STATE, PRINTER_WINDOW, TEXT_WAIT, flat,
                                    printer_paging)
from pipeline.battle.texts import PROMPTS, load_texts
from pipeline.emu.client import EmuClient
from pipeline.rom.charmap import decode_text
from pipeline.rom.discover.core import Ask, Found
from pipeline.rom.discover.learn_move import _script_box
from pipeline.world.rom_image import RomImage

CANDIDATES = 3           # printer entries looked at from the recorded gTextPrinters address


def _printers(c: EmuClient, base: int) -> list[bytes]:
    raw = c.read(base, CANDIDATES * PRINTER_SIZE)
    return [raw[i * PRINTER_SIZE:(i + 1) * PRINTER_SIZE] for i in range(CANDIDATES)]


def _desc(raw: bytes) -> str:
    return (f"currentChar 0x{struct.unpack_from('<I', raw)[0]:08X} windowId {raw[PRINTER_WINDOW]} "
            f"active {raw[PRINTER_ACTIVE]} state {raw[PRINTER_STATE]}")


def _last_string(rom: RomImage, cur: int) -> str | None:
    """The ROM string a finished printer printed: the one ending (0xFF) right before its currentChar."""
    end = cur - 1
    if not rom.contains(end) or rom.u8(end) != 0xFF:
        return None
    start = end
    while start > end - 64 and rom.contains(start - 1) and rom.u8(start - 1) != 0xFF:
        start -= 1
    return flat(decode_text(rom.bytes_at(start, end - start + 1)))


def step_battle_text_wait(c: EmuClient, ask: Ask, out: Found, rom: RomImage | None, profile=None) -> bool:
    gm, ctrl, text, prn = (out.symbols.get(n) for n in
                           ("gMain", "gBattlerControllerFuncs", "gDisplayedStringBattle", "gTextPrinters"))
    bat, yes_no = out.mode_signatures.get("battle"), out.battle_signatures.get("yes_no")
    if None in (gm, ctrl, text, prn, bat, yes_no) or rom is None:
        out.pending[TEXT_WAIT] = ("needs gMain, gBattlerControllerFuncs, gDisplayedStringBattle, gTextPrinters, the battle "
                                  "signature, battle_signatures.yes_no (--only learn_move) and the ROM; pressed nothing")
        return False

    def screen():
        cb = struct.unpack("<I", c.read(gm.addr + 4, 4))[0]
        fn = struct.unpack("<I", c.read(ctrl.addr, 4))[0]
        return cb, fn, flat(decode_text(c.read(text.addr, 0x100))), _printers(c, prn.addr)

    ask("In a battle, stop on a plain text page that waits for A (a trainer's '... would like to battle!' or the "
        "trainer's defeat line), with the down arrow showing; press nothing in the game, then press Enter")
    cb, _, shown, ps = screen()
    hits = [k for k, p in enumerate(ps) if p[PRINTER_WINDOW] == 0 and printer_paging(p)]
    if cb != bat or len(hits) != 1:
        out.pending[TEXT_WAIT] = (f"text page: callback2 0x{cb:08X}, text {shown[:50]!r}, printers "
                                  f"{[_desc(p) for p in ps]}: need the battle and exactly one window-0 printer active "
                                  "and waiting; nothing written")
        return False
    k = hits[0]
    page = f"text page {shown[:60]!r}: printer +0x{k * PRINTER_SIZE:X} {_desc(ps[k])}"

    ask("Now open a real battle yes/no box and leave it unanswered ('Use next POKéMON?', 'Give a nickname to the "
        "captured X?' or 'Delete a move to make room for X?'), with YES/NO showing; then press Enter")
    cb, fn, shown, ps = screen()
    kind = _script_box(c, profile)      # "unread" without battle_prompts: the printer text proves the box instead
    if kind == "unread":
        box = [p for p in ps if p[PRINTER_WINDOW] != 0
               and _last_string(rom, struct.unpack_from("<I", p)[0]) == "yes no"]
        proof = f"'Yes/No' printed to window {box[0][PRINTER_WINDOW]}" if box else None
    else:
        proof = f"battle script {kind} box open" if kind else None
    known = load_texts(getattr(profile, "rom_id", None)).any([k for k, _ in PROMPTS], shown)
    if cb != bat or fn != yes_no or not known or proof is None:
        out.pending[TEXT_WAIT] = (f"yes/no box not proven open: callback2 0x{cb:08X}, controller 0x{fn:08X}, text "
                                  f"{shown[:50]!r}, battle script box {kind!r}, printers {[_desc(p) for p in ps]}; "
                                  "nothing written")
        return False
    if ps[k][PRINTER_WINDOW] != 0 or printer_paging(ps[k]):
        out.pending[TEXT_WAIT] = (f"at the open yes/no box ({shown[:50]!r}) printer +0x{k * PRINTER_SIZE:X} reads "
                                  f"{_desc(ps[k])}: the wait read does not tell a box from a page; nothing written")
        return False
    out.pending.pop(TEXT_WAIT, None)
    out.mechanics[TEXT_WAIT] = {
        "kind": "verified", "printer": f"0x{prn.addr + k * PRINTER_SIZE:08X}",
        "evidence": [page, f"yes/no box {shown[:60]!r} (controller yes_no, {proof}): "
                           f"printer +0x{k * PRINTER_SIZE:X} {_desc(ps[k])}"]}
    return True
