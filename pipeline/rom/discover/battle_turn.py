"""`battle_turn` discovery (issue 396): the game's battle turn counter, so the actor stops after every game turn,
a locked move's (Rollout, Outrage, a recharge) included, and counts turns by the game's clock.

pokeemerald / expansion: ``gBattleResults.battleTurnCounter`` (u8): 0 on turn 1, +1 in BattleTurnPassed before the
next action selection (capped at 0xFF). It is found by value: a byte that reads 0, 1, 2, 3 at the action menus of
turns 1-4. Timers and the RNG do not step by exactly one per turn; ``gBattleStruct->arenaTurnCounter`` does, but lives
in the heap (``gHeap``, the first HEAP_SIZE bytes of EWRAM), which is left out.

Presses nothing: the user plays the turns. Runs only through ``nuz discover <rom> --only battle_turn`` on a test run
(the CLI checks ``require_test_run``). Writes the symbol only when every read was the battle's action menu.
"""
from __future__ import annotations

import struct

from pipeline.battle.state import TURN_COUNTER
from pipeline.emu.client import EmuClient
from pipeline.rom.discover.core import EWRAM, Ask, Found, snapshot

TURNS = 4
HEAP = (EWRAM[0], EWRAM[0] + 0x1C000)     # gHeap, HEAP_SIZE 0x1C000 (include/malloc.h)


def turn_candidates(snaps: list[dict[int, bytes]]) -> list[int]:
    """Addresses outside the heap whose byte reads k in snapshot k (k = 0, 1, ...)."""
    out = []
    for base, first in snaps[0].items():
        for off in (i for i, v in enumerate(first) if v == 0):
            addr = base + off
            if not HEAP[0] <= addr < HEAP[1] and all(s[base][off] == k for k, s in enumerate(snaps)):
                out.append(addr)
    return out


def step_battle_turn(c: EmuClient, ask: Ask, out: Found) -> bool:
    gm, ctrl = out.symbols.get("gMain"), out.symbols.get("gBattlerControllerFuncs")
    bat, menu = out.mode_signatures.get("battle"), out.battle_signatures.get("action_menu")
    if None in (gm, ctrl, bat, menu):
        out.pending[TURN_COUNTER] = ("needs gMain, gBattlerControllerFuncs, the battle signature and "
                                     "battle_signatures.action_menu; read nothing")
        return False
    snaps = []
    for k in range(TURNS):
        ask("Start a single battle (a wild one is fine) and stop at its FIRST action menu (FIGHT/BAG/POKéMON/RUN); "
            "press nothing more, then press Enter" if k == 0 else
            f"Turn {k + 1}: in the game pick an ordinary attacking move (no switch, no item, no Rollout, Outrage, "
            "Hyper Beam or two-turn move) and play the turn up to the next action menu; then press Enter")
        cb = struct.unpack("<I", c.read(gm.addr + 4, 4))[0]
        fn = struct.unpack("<I", c.read(ctrl.addr, 4))[0]
        if cb != bat or fn != menu:
            out.pending[TURN_COUNTER] = (f"turn {k + 1}: callback2 0x{cb:08X}, controller 0x{fn:08X}: not the battle's "
                                         "action menu; nothing written")
            return False
        snaps.append(snapshot(c))
    found = turn_candidates(snaps)
    if not found:
        out.pending[TURN_COUNTER] = f"no byte outside the heap read 0..{TURNS - 1} over {TURNS} turns; nothing written"
        return False
    old = out.symbols.get(TURN_COUNTER)
    if old is not None and old.addr not in found:
        out.pending[TURN_COUNTER] = (f"conflict: kept the recorded 0x{old.addr:08X}; this battle found "
                                     f"{', '.join(f'0x{a:08X}' for a in found)}")
        return False
    addr = old.addr if old is not None else found[0]     # every candidate counted the turns alike: the lowest
    out.add(TURN_COUNTER, addr, 1,
            f"read 0..{TURNS - 1} at the action menus of turns 1-{TURNS} (outside the heap); candidates "
            + ", ".join(f"0x{a:08X}" for a in found))
    out.pending.pop(TURN_COUNTER, None)
    return True
