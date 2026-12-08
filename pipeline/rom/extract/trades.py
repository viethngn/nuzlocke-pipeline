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
from pipeline.rom.tables import from_layout

INGAME_TRADE_SIZE = 60
NICKNAME_BYTES = 13
SPECIES_OFF, OT_ID_OFF, REQUESTED_OFF = 0x0E, 0x18, 0x38
VAR_0x8004 = 4          # gSpecialVars[0x8004 - SPECIAL_VARS_START 0x8000] (1.9.3 src/scrcmd.c gSpecialVars order)
MAX_TRADES = 64


# expansion (Seaglass) entry layout under the layout spec's key names
_EXP_TRADE = {"size": INGAME_TRADE_SIZE, "nickname_len": NICKNAME_BYTES, "species": SPECIES_OFF, "ot_id": OT_ID_OFF,
              "requested_species": REQUESTED_OFF}


def _entries(rom, t: int, n_species: int, L: dict = _EXP_TRADE, gifts: bool = False) -> list[dict]:
    """The valid entries from t on: both species ids in 1..n_species - 1, a terminated nickname, an OT id that is not 0.
    `gifts` (1.15.2 on): a requested species 0 is valid too (H&S gives entries 12-15 with SPECIES_NONE requested)."""
    out = []
    while len(out) < MAX_TRADES and rom.contains(t, L["size"]):
        species, requested = rom.u16(t + L["species"]), rom.u16(t + L["requested_species"])
        ot_id = rom.u32(t + L["ot_id"])
        if not (0 < species < n_species and (gifts or 0 < requested) and requested < n_species and ot_id
                and 0xFF in rom.bytes_at(t, L["nickname_len"])):
            break
        out.append({"index": len(out), "species": species, "ot_id": ot_id, "requested_species": requested})
        t += L["size"]
    return out


def find_ingame_trades_vanilla(rom, profile) -> dict:
    """pokeemerald sIngameTrades (struct InGameTrade, src/trade.c:150-164) by its pret symbol, checked on trade 0
    (DOTS the SEEDOT from KOBE, src/data/trade.h:989-1001); else the first 4-aligned entry carrying that anchor."""
    from pipeline.rom.charmap import encode_text
    from pipeline.rom.layout import load_layout
    from pipeline.rom.symbols import rom_symbols
    L = load_layout(profile).structs["trade"]
    n_species = int((profile.rom_tables.get("species") or {}).get("count") or 0)
    dots, kobe = encode_text("DOTS"), encode_text("KOBE")

    def ok(t: int) -> list:
        return rom.contains(t, L["size"]) and rom.bytes_at(t + L["nickname"], len(dots)) == dots \
            and rom.bytes_at(t + L["ot_name"], len(kobe)) == kobe and _entries(rom, t, n_species, L)
    sha1, syms = rom_symbols(rom)
    t, ev = syms.get("sIngameTrades"), []
    if t is not None and ok(t):
        ev.append(f"pret symbols {sha1}: sIngameTrades; entry 0 nickname DOTS, OT KOBE")
    else:
        if t is not None:
            ev.append(f"pret symbol sIngameTrades 0x{t:08X} failed its anchor check")
        data, t = rom.bytes_at(0x08000000, len(rom)), None
        p = data.find(dots)
        while p >= 0 and t is None:
            t = 0x08000000 + p if p % 4 == 0 and ok(0x08000000 + p) else None
            p = data.find(dots, p + 1)
        if t is None:
            return {"not_found": "; ".join(ev + ["no 4-aligned trade entry with nickname DOTS and OT KOBE"])}
        ev.append(f"anchor: the 4-aligned entry with nickname DOTS and OT KOBE at 0x{t:08X}")
    got = ok(t)
    return {"addr": f"0x{t:08X}", "trades": got, "evidence": ev + [
        f"{len(got)} entries; entry layout pokeemerald struct InGameTrade: {L['size']} bytes, nickname "
        f"{L['nickname_len']} bytes, species +0x{L['species']:X}, OT id +0x{L['ot_id']:X}, requested species "
        f"+0x{L['requested_species']:X}"]}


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
                        and (got := _entries(rom, t, n_species, gifts=from_layout(profile))):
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

    vanilla = ctx.profile.layout == "vanilla"
    got = (find_ingame_trades_vanilla if vanilla else find_ingame_trades)(ctx.rom, ctx.profile)
    ok = "not_found" not in got
    if not ok and "gSaveBlock1Ptr" not in ctx.profile.symbols and not vanilla:
        ctx.report.not_applicable("in-game trade table from GetInGameTradeSpeciesInfo's pool",
                                  "live discover: `nuz discover <rom-id> --only saveblock` (gSaveBlock1Ptr)",
                                  f"{got['not_found']} (live discovery); a trade is judged as before (a loan)")
        write_json(ctx.rom_id, "trades", got)
        return
    ctx.report.check("in-game trade table " + ("sIngameTrades" if vanilla else "from GetInGameTradeSpeciesInfo's pool"), ok,
                     "; ".join(got["evidence"]) if ok else f"{got['not_found']}; a trade is judged as before (a loan)")
    write_json(ctx.rom_id, "trades", got)
