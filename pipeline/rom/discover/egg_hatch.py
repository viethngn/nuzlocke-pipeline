"""`egg_hatch` discovery: the hatch scene's callback2 (CB2_EggHatch), so the tools can tell the scene from any other
screen. Presses nothing.

Runs only through ``nuz discover <rom> --only egg_hatch`` on a test run (the CLI checks ``require_test_run``), at an
Egg's hatch, stopped on "Would you like to nickname the newly hatched X?" with YES/NO showing. It writes
``mode_signatures["egg_hatch"]`` (and ``mechanics.egg_hatch`` with the evidence) only when all of these hold:
callback2 is a Thumb ROM function that is none of the profile's other screens, gStringVar4 holds the hatch's nickname
question, and a two-option sMenu with the cursor on YES has its window open and 4 tiles high (the same test
`pipeline/exec/hatch.py` then uses for the question).
"""
from __future__ import annotations

import struct

from pipeline.battle.screen import flat
from pipeline.emu.client import EmuClient
from pipeline.exec.hatch import SIGNATURE, WINDOW_BYTES, WINDOW_COUNT
from pipeline.rom.charmap import decode_text
from pipeline.rom.discover.core import Ask, Found

NEEDS = ("gMain", "sMenu", "gWindows", "gStringVar4")


def step_egg_hatch(c: EmuClient, ask: Ask, out: Found) -> bool:
    missing = [n for n in NEEDS if n not in out.symbols] + \
        [f"mode_signatures.{n}" for n in ("overworld", "battle") if n not in out.mode_signatures]
    if missing:
        out.pending[SIGNATURE] = f"needs {', '.join(missing)} (run the earlier discovery steps); pressed nothing"
        return False
    ask("On a test run, hatch an Egg (walk until \"Oh?\" or \"Huh?\", page it) and stop on \"Would you like to nickname the newly "
        "hatched X?\" with YES/NO showing and the cursor on YES; press nothing more in the game, then press Enter")
    s = out.symbols
    cb2 = struct.unpack_from("<I", c.read(s["gMain"].addr, 8), 4)[0]
    text = flat(decode_text(c.read(s["gStringVar4"].addr, 0x100)))
    m = c.read(s["sMenu"].addr, 12)
    cursor, lo, hi, wid = m[2], m[3], m[4], m[5]
    win = c.read(s["gWindows"].addr + wid * WINDOW_BYTES, 5) if wid < WINDOW_COUNT else b"\xff" * 5
    others = {v for k, v in out.mode_signatures.items() if k != SIGNATURE}
    seen = (f"callback2 0x{cb2:08X}, text {text[:60]!r}, sMenu cursor {cursor} min {lo} max {hi} window {wid} "
            f"(exists {win[0] != 0xFF}, height {win[4]})")
    if not (0x08000000 <= cb2 < 0x0A000000 and cb2 & 1) or cb2 in others:
        out.pending[SIGNATURE] = f"{seen}: callback2 is not a new screen's Thumb function; nothing written"
        return False
    if "nickname" not in text or "hatched" not in text:
        out.pending[SIGNATURE] = f"{seen}: gStringVar4 is not the hatch's nickname question; nothing written"
        return False
    if not (hi - lo == 1 and cursor == 0 and win[0] != 0xFF and win[4] == 4):
        out.pending[SIGNATURE] = f"{seen}: no two-option YES/NO window open with the cursor on YES; nothing written"
        return False
    old = out.mode_signatures.get(SIGNATURE)
    if old is not None and old != cb2:
        out.pending[SIGNATURE] = f"conflict: kept the recorded 0x{old:08X}; {seen}; nothing written"
        return False
    out.pending.pop(SIGNATURE, None)
    out.mode_signatures[SIGNATURE] = cb2
    out.mechanics[SIGNATURE] = {"kind": "verified", "evidence": [seen]}
    return True
