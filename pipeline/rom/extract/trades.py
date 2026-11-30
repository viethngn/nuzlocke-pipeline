"""`--only trades`: the in-game trade table (extracted/trades.json), read from the ROM's code, never from its text.

GetInGameTradeSpeciesInfo (expansion 1.9.3 src/trade.c) indexes sIngameTrades by gSpecialVar_0x8004, so its literal
pool holds &gSpecialVar_0x8004 (gSpecialVars[4], vars.special_vars_table) next to the table's address. An entry is
INGAME_TRADE_SIZE bytes: a nickname (terminated within NICKNAME_BYTES), species u16 at +0x0E, the original trainer id
u32 at +0x18 and the requested species u16 at +0x38 (measured on Seaglass, task-1-rom-survey.md Q9). The rules read it
to tell a trade (a fixed OT id) from a loan (fix round 5, D-202 item 6).
"""
from __future__ import annotations

import struct

from pipeline.rom.extract.vars import POOL_REACH, special_vars_table

INGAME_TRADE_SIZE = 60
NICKNAME_BYTES = 13
SPECIES_OFF, OT_ID_OFF, REQUESTED_OFF = 0x0E, 0x18, 0x38
VAR_0x8004 = 4          # gSpecialVars[0x8004 - SPECIAL_VARS_START 0x8000] (1.9.3 src/scrcmd.c gSpecialVars order)
MAX_TRADES = 64


def _entries(rom, t: int, n_species: int) -> list[dict]:
    """The valid entries from t on: both species ids in 1..n_species - 1, a terminated nickname, an OT id that is not 0."""
    out = []
    while len(out) < MAX_TRADES and rom.contains(t, INGAME_TRADE_SIZE):
        species, requested = rom.u16(t + SPECIES_OFF), rom.u16(t + REQUESTED_OFF)
        ot_id = rom.u32(t + OT_ID_OFF)
        if not (0 < species < n_species and 0 < requested < n_species and ot_id
                and 0xFF in rom.bytes_at(t, NICKNAME_BYTES)):
            break
        out.append({"index": len(out), "species": species, "ot_id": ot_id, "requested_species": requested})
        t += INGAME_TRADE_SIZE
    return out


def find_ingame_trades(rom, profile) -> dict:
    """``{addr, trades, evidence}`` or ``{"not_found": why}``: the one ROM table, among the pointers sharing a literal
    pool with &gSpecialVar_0x8004, that starts with at least one valid entry; more than one such table refuses."""
    sv = special_vars_table(rom, profile)
    if isinstance(sv, str):
        return {"not_found": f"gSpecialVars: {sv}"}
    n_species = int((profile.rom_tables.get("species") or {}).get("count") or 0)
    if not n_species:
        return {"not_found": "needs the species table count in the profile"}
    var = rom.u32(sv + 4 * VAR_0x8004)
    data, needle = rom.bytes_at(0x08000000, len(rom)), struct.pack("<I", var)
    found: dict[int, list] = {}
    pos = data.find(needle)
    while pos >= 0:
        if pos % 4 == 0:
            for q in range(max(0, pos - POOL_REACH), min(len(data) - 3, pos + POOL_REACH + 4), 4):
                t = rom.u32(0x08000000 + q)
                if t % 4 == 0 and rom.contains(t, INGAME_TRADE_SIZE) and t not in found \
                        and (got := _entries(rom, t, n_species)):
                    found[t] = got
        pos = data.find(needle, pos + 1)
    if len(found) != 1:
        return {"not_found": f"{len(found)} tables of valid {INGAME_TRADE_SIZE}-byte trade entries share a literal pool "
                             f"with &gSpecialVar_0x8004 0x{var:08X} ({[hex(t) for t in found]}), need exactly 1"}
    (t, trades), = found.items()
    return {"addr": f"0x{t:08X}", "trades": trades, "evidence": [
        f"gSpecialVars 0x{sv:08X}[{VAR_0x8004}] = &gSpecialVar_0x8004 0x{var:08X}; the only ROM pointer in its literal "
        f"pools that starts a run of valid entries is 0x{t:08X} ({len(trades)} entries)",
        f"entry layout (expansion 1.9.3 struct InGameTrade as measured on Seaglass): {INGAME_TRADE_SIZE} bytes, species "
        f"+0x{SPECIES_OFF:X}, OT id +0x{OT_ID_OFF:X}, requested species +0x{REQUESTED_OFF:X}"]}


def step_trades(ctx) -> None:
    from pipeline.rom.extract.output import write_json

    got = find_ingame_trades(ctx.rom, ctx.profile)
    ok = "not_found" not in got
    ctx.report.check("in-game trade table from GetInGameTradeSpeciesInfo's pool", ok,
                     "; ".join(got["evidence"]) if ok else f"{got['not_found']}; a trade is judged as before (a loan)")
    write_json(ctx.rom_id, "trades", got)
