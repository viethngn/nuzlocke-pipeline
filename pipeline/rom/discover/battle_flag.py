"""`battle_flag` discovery: a bit of gMain that is set only while a battle runs (pokeemerald's ``gMain.inBattle``), so
get_state reads the party menu opened inside a battle (its callback2 is the field party menu's) as a battle.

Found by its behaviour, not by offset: gMain's bytes are snapshotted on the overworld, the field party menu, a battle's
action menu and that battle's party menu; a bit set in every battle snapshot and clear in every other one is a
candidate, unless its aligned word looks like a pointer in any snapshot. Several candidates get more rounds (a later
turn, the battle's party menu again, the overworld after the battle, the field party menu again; up to ``ROUNDS``
times), each skippable. Exactly one: written as ``gMain.inBattle`` (addr of its byte,
size 1, ``mask`` its bit); otherwise nothing is written. Presses nothing: the user moves the game between the states.
Runs only through ``nuz discover <rom> --only battle_flag`` on a test run (the CLI checks ``require_test_run``).
"""
from __future__ import annotations

import struct

from pipeline.emu.client import EmuClient
from pipeline.rom.discover.core import Ask, Found
from pipeline.state.reader import BATTLE_FLAG

SPAN = 0x500    # read when the profile does not record gMain's size
ROUNDS = 3      # most repeats of the optional MORE round while several bits still fit
POINTER_TOPS = (0x02, 0x03, 0x08, 0x09)   # GBA memory map: EWRAM, IWRAM, ROM

BASE = [
    ("Walk to the overworld with no menu or message open (not in a battle); press nothing more, then press Enter",
     "overworld", False),
    ("Open the START menu and choose POKéMON: stop on the party screen (not in a battle); then press Enter",
     "party_menu", False),
    ("Close the menus, start a single battle (a wild one is fine) and stop at its action menu "
     "(FIGHT/BAG/POKéMON/RUN); then press Enter", "battle", True),
    ("In that battle choose POKéMON: stop on the party screen (the switch screen); press nothing more, then press "
     "Enter", "party_menu", True),
]
MORE = [
    ("Press B back to the action menu, pick an ordinary attacking move and play to the next action menu; "
     "then press Enter, or type skip", "battle", True),
    ("Choose POKéMON again: stop on the battle's party screen; then press Enter, or type skip", "party_menu", True),
    ("Press B back and finish the battle (win or run); stop on the overworld with no message open; then press Enter, "
     "or type skip", "overworld", False),
    ("Open the START menu and choose POKéMON again (field party screen); then press Enter, or type skip",
     "party_menu", False),
]


def flag_candidates(snaps: list[tuple[bytes, bool]]) -> list[tuple[int, int]]:
    """(offset, bit mask) of the bits set in every battle snapshot and clear in every other one, skipping every byte of
    a 4-byte-aligned word that holds a pointer (top byte EWRAM/IWRAM/ROM) in any snapshot: a flag is never a pointer."""
    n = min(len(s) for s, _ in snaps)
    ptr = {w for s, _ in snaps for w in range(n // 4) if s[w * 4 + 3] in POINTER_TOPS}
    out = []
    for off in range(n):
        if off // 4 in ptr:
            continue
        bits = 0xFF
        for s, battle in snaps:
            bits &= s[off] if battle else ~s[off]
        out += [(off, 1 << b) for b in range(8) if bits >> b & 1]
    return out


def step_battle_flag(c: EmuClient, ask: Ask, out: Found) -> bool:
    gm, sigs = out.symbols.get("gMain"), out.mode_signatures
    need = [n for n in ("overworld", "party_menu", "battle") if n not in sigs]
    if gm is None or need:
        out.pending[BATTLE_FLAG] = (f"needs gMain and the mode signatures overworld, party_menu, battle "
                                    f"(missing: {', '.join(need) or 'gMain'}); read nothing")
        return False
    span = gm.size if gm.size > 8 else SPAN
    snaps: list[tuple[bytes, bool]] = []

    def take(prompt: str, screen: str, battle: bool, optional: bool) -> bool | None:
        """True: snapshot taken; None: skipped; False: the screen was wrong (pending set)."""
        if ask(prompt).strip().lower() == "skip" and optional:
            return None
        raw = c.read(gm.addr, span)
        cb = struct.unpack_from("<I", raw, 4)[0]
        if cb != sigs[screen]:
            out.pending[BATTLE_FLAG] = (f"snapshot {len(snaps) + 1} ({'battle ' if battle else ''}{screen}): callback2 "
                                        f"0x{cb:08X} is not the {screen} signature 0x{sigs[screen]:08X}; nothing written")
            return False
        snaps.append((raw, battle))
        return True

    for q, screen, battle in BASE:
        if not take(q, screen, battle, False):
            return False
    found = flag_candidates(snaps)
    for q, screen, battle in MORE * ROUNDS:
        if len(found) <= 1:
            break
        got = take(f"{len(found)} bits still fit. " + q, screen, battle, True)
        if got is None:
            break
        if not got:
            return False
        found = flag_candidates(snaps)
    named = ", ".join(f"0x{gm.addr + o:08X} mask 0x{m:02X}" for o, m in found)
    if len(found) != 1:
        out.pending[BATTLE_FLAG] = (f"{len(found)} candidate bits over {len(snaps)} snapshots"
                                    f"{' (' + named + ')' if found else ''}; nothing written")
        return False
    off, mask = found[0]
    out.add(BATTLE_FLAG, gm.addr + off, 1, f"gMain+0x{off:X} bit mask 0x{mask:02X}: set in every battle snapshot "
            f"(action menu, party screen), clear on the overworld and the field party screen ({len(snaps)} snapshots)")
    out.symbols[BATTLE_FLAG].mask = mask
    out.pending.pop(BATTLE_FLAG, None)
    return True
