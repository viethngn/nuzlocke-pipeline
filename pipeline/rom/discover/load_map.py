"""`load_map` discovery: the map load's callback2 (CB2_LoadMap), so `nuz dev warp` can start the game's own map load.

The answer names the warp's direction from the player; the step holds that key one step into it (never a guess),
then reads gMain.callback2 once per frame. Every warp ends with
``WarpIntoMap(); SetMainCallback2(CB2_LoadMap);`` and CB2_LoadMap sets callback2 to CB2_DoChangeMap and
gMain.savedCallback to CB2_LoadMap2, which loads the map and returns to CB2_Overworld (expansion 1.9.3 overworld.c,
field_screen_effect.c). So across a warp callback2 reads overworld, then three new Thumb functions, then overworld
again. The first is written as ``mode_signatures["load_map"]`` only when the ROM backs it: its literal pool (the
words in the 0x40 bytes from its start) holds the next two values seen and gMain's address.
"""
from __future__ import annotations

import struct

from pipeline.emu.client import EmuClient, KeyPress
from pipeline.rom.discover.core import Ask, Found

SIGNATURE = "load_map"
BATCH_FRAMES = 120
MAX_BATCHES = 15          # 30 seconds for the warp to load the new map
WALK_HOLD = 16            # frames: one step into the warp (core.step_dir)
POOL_BYTES = 0x40


def _thumb_rom(v: int) -> bool:
    return 0x08000000 <= v < 0x0A000000 and bool(v & 1)


def step_load_map(c: EmuClient, ask: Ask, out: Found, rom) -> bool:
    gm, over = out.symbols.get("gMain"), out.mode_signatures.get("overworld")
    if gm is None or over is None or rom is None:
        out.pending[SIGNATURE] = "needs gMain, mode_signatures.overworld and the ROM; read nothing"
        return False
    answer = ask("Stand one step in front of a door (or stairs, a cave mouth: any warp) on the overworld, facing it. "
                 "Which way is the warp from you? Type up, down, left or right.")
    way = str(answer).strip(" .").lower()
    if way not in ("up", "down", "left", "right"):
        out.pending[SIGNATURE] = f"answer {str(answer).strip()!r} is not up/down/left/right; pressed nothing"
        return False
    c.press([KeyPress(keys=(way.capitalize(),), hold=WALK_HOLD, release=0)])
    seen: list[int] = []                    # callback2 values in order, consecutive repeats dropped
    for _ in range(MAX_BATCHES):
        res = c.batch([cmd for _ in range(BATCH_FRAMES)
                       for cmd in (("read_ranges", {"ranges": [[gm.addr + 4, 4]]}), ("advance", {"frames": 1}))])
        for r in res[::2]:
            v = struct.unpack("<I", bytes.fromhex(r[0]))[0]
            if not seen or seen[-1] != v:
                seen.append(v)
        if over in seen and over in seen[seen.index(over) + 1:]:
            break
    trail = " -> ".join(f"0x{v:08X}" for v in seen[:8])
    i = seen.index(over) if over in seen else -1
    j = seen.index(over, i + 1) if i >= 0 and over in seen[i + 1:] else -1
    if j < 0:
        out.pending[SIGNATURE] = f"no warp seen (callback2 {trail}); nothing written"
        return False
    trip = seen[i + 1:j]
    others = {v for k, v in out.mode_signatures.items() if k != SIGNATURE}
    if len(trip) != 3 or not all(_thumb_rom(v) for v in trip) or trip[0] in others:
        out.pending[SIGNATURE] = (f"callback2 {trail}: not overworld, three new Thumb functions, overworld; nothing written")
        return False
    start = trip[0] & ~1
    pool = {struct.unpack_from("<I", rom.bytes_at(start, POOL_BYTES), k)[0] for k in range(0, POOL_BYTES, 4)}
    missing = [f"0x{v:08X}" for v in (trip[1], trip[2], gm.addr) if v not in pool]
    if missing:
        out.pending[SIGNATURE] = (f"callback2 {trail}: the ROM at 0x{start:08X} does not load {', '.join(missing)} "
                                  "within 0x40 bytes, so it is not CB2_LoadMap; nothing written")
        return False
    old = out.mode_signatures.get(SIGNATURE)
    if old is not None and old != trip[0]:
        out.pending[SIGNATURE] = f"conflict: kept the recorded 0x{old:08X}; this warp read 0x{trip[0]:08X}"
        return False
    out.pending.pop(SIGNATURE, None)
    out.mode_signatures[SIGNATURE] = trip[0]
    out.mechanics[SIGNATURE] = {"kind": "verified", "evidence": [
        f"across a warp callback2 read {trail}; the first new function's literal pool (0x{start:08X}+0x40) holds the "
        f"next two (CB2_DoChangeMap, CB2_LoadMap2) and gMain 0x{gm.addr:08X}"]}
    return True
