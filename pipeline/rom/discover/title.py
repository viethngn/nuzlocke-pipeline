"""`title` discovery: the title screen's and the main menu's callback2, so the state reader can say the game sits there
instead of the tools guessing it. Presses nothing: the user holds each screen while gMain.callback2 is read.

Runs only through ``nuz discover <rom> --only title``. It writes ``mode_signatures["title"]`` and ``["main_menu"]``
(and ``mechanics.title`` with the evidence) only for a read that is stable (READS equal values), a Thumb ROM function,
and none of the profile's other screens. One value for both screens is written once, as ``title``.
"""
from __future__ import annotations

import struct

from pipeline.emu.client import EmuClient
from pipeline.rom.discover.core import Ask, Found

SIGNATURE = "title"
SCREENS = ("title", "main_menu")
READS = 60


def _read(c: EmuClient, addr: int) -> list[int]:
    res = c.batch([cmd for _ in range(READS) for cmd in (("read_ranges", {"ranges": [[addr, 4]]}),
                                                         ("advance", {"frames": 1}))])
    return [struct.unpack("<I", bytes.fromhex(r[0]))[0] for r in res[::2]]


def step_title(c: EmuClient, ask: Ask, out: Found) -> bool:
    gm = out.symbols.get("gMain")
    if gm is None:
        out.pending[SIGNATURE] = "needs gMain (run the earlier discovery steps); read nothing"
        return False
    ask("Start the game (or reset it) and wait on the title screen; press nothing more in the game, then press Enter")
    title = _read(c, gm.addr + 4)
    ask("Now press Start once in the game to reach the main menu (CONTINUE / NEW GAME), press nothing more, "
        "then press Enter here")
    menu = _read(c, gm.addr + 4)
    others = {v: k for k, v in out.mode_signatures.items() if k not in SCREENS}
    seen, notes, wrote = [], [], {}
    for name, vals in (("title", title), ("main_menu", menu)):
        v = vals[0]
        trail = " ".join(f"0x{x:08X}" for x in dict.fromkeys(vals))
        seen.append(f"{name}: callback2 {trail} over {READS} reads")
        why = ("not stable" if len(set(vals)) > 1 else
               "not a Thumb ROM function" if not (0x08000000 <= v < 0x0A000000 and v & 1) else
               f"the {others[v]} screen's" if v in others else
               f"conflict: kept the recorded 0x{out.mode_signatures[name]:08X}"
               if out.mode_signatures.get(name, v) != v else None)
        if why:
            notes.append(f"{name}: {why}; nothing written")
        elif v not in wrote.values():          # one value for both screens: written once, as title
            wrote[name] = v
    if not wrote:
        out.pending[SIGNATURE] = "; ".join(seen + notes)
        return False
    out.mode_signatures.update(wrote)
    out.mechanics[SIGNATURE] = {"kind": "verified", "evidence": seen}
    if notes:
        out.pending[SIGNATURE] = "; ".join(notes)
    else:
        out.pending.pop(SIGNATURE, None)
    return True
