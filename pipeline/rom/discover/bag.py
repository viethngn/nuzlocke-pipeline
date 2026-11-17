"""``bag`` step: every bag pocket's SaveBlock1 offset, from RAM reads only (no buttons, no asking).

Anchored on ``sb1.bagPokeBalls`` and ``sb2.encryptionKey`` (found by the interactive ``battle_bag``
step); pockets the current save holds no item of stay undiscovered until the step is re-run.
"""

from __future__ import annotations

import struct

from pipeline.emu.client import EmuClient
from pipeline.rom.discover.core import Found
from pipeline.state.bag import MAX_WINDOW, find_pockets

BAG_PENDING = "layouts.Bag.pockets"


def step_bag_pockets(c: EmuClient, out: Found, items: dict | None) -> bool:
    sy = out.symbols
    need = [n for n in ("gSaveBlock1Ptr", "gSaveBlock2Ptr", "sb1.bagPokeBalls", "sb2.encryptionKey")
            if n not in sy]
    if need:
        out.pending[BAG_PENDING] = f"needs {', '.join(need)} in the profile (run battle_bag)"
        return False
    if not items:
        out.pending[BAG_PENDING] = "needs extracted/items.json (run `nuz extract`)"
        return False
    p1, p2 = c.read_many([(sy["gSaveBlock1Ptr"].addr, 4), (sy["gSaveBlock2Ptr"].addr, 4)])
    sb1, sb2 = struct.unpack("<I", p1)[0], struct.unpack("<I", p2)[0]
    anchor = sy["sb1.bagPokeBalls"].addr
    lo = max(0, anchor - MAX_WINDOW)
    data, key = c.read_many([(sb1 + lo, 2 * MAX_WINDOW), (sb2 + sy["sb2.encryptionKey"].addr, 4)])
    key16 = struct.unpack("<I", key)[0] & 0xFFFF
    found = find_pockets(b"\0" * lo + data, key16, items, anchor)
    if not found:
        out.pending[BAG_PENDING] = (f"no pocket confirmed: no run of items of one pocket around "
                                    f"SaveBlock1+0x{anchor:X}")
        return False
    out.pending.pop(BAG_PENDING, None)
    out.layouts.setdefault("Bag", {})["pockets"] = found
    return True
