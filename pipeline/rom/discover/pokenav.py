"""`pokenav` discovery: the PokéNav's callback2, so the state reader can say the PokéNav is open (note 344): no tool
drives it, and every act tool refuses there instead of reading the screen as a menu, a lock or a prompt.

Presses nothing: the user opens the PokéNav (START -> POKéNAV) and holds it while gMain.callback2 is read. Every
PokéNav page (main menu, Match Call, a call in it, the region map) runs under one callback2 (CB2_Pokenav in
pokeemerald pokenav.c, set by CB2_InitPokeNav and by the tutorial's opener alike), so one read covers them.

Runs only through ``nuz discover <rom> --only pokenav``. It writes ``mode_signatures["pokenav"]`` (and
``mechanics.pokenav`` with the evidence) only for a read that is stable (READS equal values), a Thumb ROM function,
and none of the profile's other screens.
"""
from __future__ import annotations

from pipeline.emu.client import EmuClient
from pipeline.rom.discover.core import Ask, Found
from pipeline.rom.discover.title import READS, _read

SIGNATURE = "pokenav"


def step_pokenav(c: EmuClient, ask: Ask, out: Found) -> bool:
    gm = out.symbols.get("gMain")
    if gm is None:
        out.pending[SIGNATURE] = "needs gMain (run the earlier discovery steps); read nothing"
        return False
    ask("Open the PokéNav in the game (START, then POKéNAV) and wait on its main menu; press nothing more in the "
        "game, then press Enter here")
    vals = _read(c, gm.addr + 4)
    v = vals[0]
    others = {s: k for k, s in out.mode_signatures.items() if k != SIGNATURE}
    seen = f"callback2 {' '.join(f'0x{x:08X}' for x in dict.fromkeys(vals))} over {READS} reads"
    why = ("not stable" if len(set(vals)) > 1 else
           "not a Thumb ROM function" if not (0x08000000 <= v < 0x0A000000 and v & 1) else
           f"the {others[v]} screen's" if v in others else
           f"conflict: kept the recorded 0x{out.mode_signatures[SIGNATURE]:08X}"
           if out.mode_signatures.get(SIGNATURE, v) != v else None)
    if why:
        out.pending[SIGNATURE] = f"{seen}: {why}; nothing written"
        return False
    out.mode_signatures[SIGNATURE] = v
    out.mechanics[SIGNATURE] = {"kind": "verified", "evidence": [f"PokéNav main menu open: {seen}"]}
    out.pending.pop(SIGNATURE, None)
    return True
