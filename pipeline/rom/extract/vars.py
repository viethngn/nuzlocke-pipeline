"""`--only vars`: ``profile.symbols["sb1.vars"]``, the game variables' offset in SaveBlock1, read from the ROM's code.

The variable getter/setter functions (GetVarPointer, VarGet, VarGetIfExist, VarSet in expansion 1.9.3
src/event_data.c) compute ``&gSaveBlock1Ptr->vars[id - VARS_START]`` as ``(id + C) * 2 + *gSaveBlock1Ptr`` and
look special vars up in the gSpecialVars table of RAM pointers; their literal pools hold gSaveBlock1Ptr, that table
and the negative constant C. The engine's own SaveBlock1 offsets are never a fallback: hacks resize SaveBlock1.
"""
from __future__ import annotations

import struct

VARS_START = 0x4000     # expansion 1.9.3 include/constants/vars.h:4
VARS_COUNT = 256        # expansion 1.9.3 include/constants/vars.h:277-278 (VARS_END 0x40FF - VARS_START + 1)
POOL_REACH = 0x10       # words this far from the gSaveBlock1Ptr word count as its literal pool (wider reaches the
                        # neighbouring functions' pools: 0x40 takes in the flag functions' and VarGetObjectEventGraphicsId's)
TABLE_REACH = 0x20      # vanilla compiles GetVarPointer's gSpecialVars pointer 0x18 bytes before gSaveBlock1Ptr
MIN_TABLE = 16          # gSpecialVars holds SPECIAL_VARS_END - SPECIAL_VARS_START + 1 (22 in 1.9.3) RAM pointers


def _ram(w: int) -> bool:
    return 0x02000000 <= w < 0x02040000 or 0x03000000 <= w < 0x03008000     # EWRAM, IWRAM


def _ram_table(rom, t: int) -> int:
    """How many RAM pointers follow one another from ROM address t (0 when t is not an aligned ROM address)."""
    n = 0
    while t % 4 == 0 and rom.contains(t, 4 * (n + 1)) and _ram(rom.u32(t + 4 * n)):
        n += 1
    return n


def _var_pools(rom, sb1_addr: int) -> tuple[dict, set, list, set]:
    """({table: RAM pointers}, negative constants, pools, late constants) of the literal pools holding gSaveBlock1Ptr
    next to a table of >= MIN_TABLE RAM pointers (the variable functions'). Late constants K in (-2*VARS_START,
    -VARS_START) are vanilla's folded form, ``base + 2 * id + K`` (K = offset - 2 * VARS_START)."""
    data = rom.bytes_at(0x08000000, len(rom))
    needle, words, pos = struct.pack("<I", sb1_addr), [], data.find(struct.pack("<I", sb1_addr))
    while pos >= 0:
        if pos % 4 == 0:
            words.append(pos)
        pos = data.find(needle, pos + 1)
    tables, consts, pools, late = {}, set(), [], set()
    for p in words:
        near = [0x08000000 + q for q in range(max(0, p - POOL_REACH), min(len(data) - 3, p + POOL_REACH + 4), 4)]
        wide = [0x08000000 + q for q in range(max(0, p - TABLE_REACH), min(len(data) - 3, p + TABLE_REACH + 4), 4)]
        found = {a: rom.u32(a) for a in wide if _ram_table(rom, rom.u32(a)) >= MIN_TABLE}
        if not found:
            continue
        pools.append(0x08000000 + p)
        tables.update({t: _ram_table(rom, t) for t in found.values()})
        consts |= {w for w in map(rom.u32, near) if 2**32 - VARS_START <= w < 2**32}
        late |= {w for w in map(rom.u32, near) if 2**32 - 2 * VARS_START < w < 2**32 - VARS_START}
    return tables, consts, pools, late


NEEDS_SB1 = "needs gSaveBlock1Ptr and sb1.flags in the profile"
DISCOVER_SB1 = "live discover: `nuz discover <rom-id> --only saveblock` (gSaveBlock1Ptr), then `--only flags` (sb1.flags)"


def special_vars_table(rom, profile) -> int | str:
    """gSpecialVars' ROM address (the one RAM-pointer table the variable functions' pools name), or why not."""
    sb1 = profile.symbols.get("gSaveBlock1Ptr")
    if sb1 is None:
        return "needs gSaveBlock1Ptr in the profile"
    tables, _, pools, _ = _var_pools(rom, sb1.addr)
    return next(iter(tables)) if len(tables) == 1 else \
        f"{len(pools)} pool(s) holding gSaveBlock1Ptr name {len(tables)} RAM-pointer tables, need exactly 1"


def find_vars_symbol(rom, profile) -> dict:
    """``{addr, size, evidence}`` for sb1.vars, or ``{"not_found": why}``. Kept only when the pools holding
    gSaveBlock1Ptr next to a table of >= MIN_TABLE RAM pointers name exactly one such table and exactly one
    constant C in [-VARS_START, 0) (an offset below 0x8000), and 2 * (C + VARS_START) is the flags' end (SaveBlock1 field order
    of expansion 1.9.3 include/global.h: flags, then vars)."""
    sb1, flags = profile.symbols.get("gSaveBlock1Ptr"), profile.symbols.get("sb1.flags")
    if sb1 is None or flags is None:
        return {"not_found": NEEDS_SB1}
    tables, consts, pools, late = _var_pools(rom, sb1.addr)
    where = f"{len(pools)} pool(s) holding gSaveBlock1Ptr 0x{sb1.addr:08X} next to a RAM-pointer table"
    if len(tables) != 1:
        return {"not_found": f"{where}; {len(tables)} distinct tables {[hex(t) for t in tables]}, need exactly 1"}
    is_late = not consts       # no (id + C) * 2 constant: the folded base + 2 * id + K form
    consts = consts or late
    if len(consts) != 1:
        return {"not_found": f"{where}; {len(consts)} distinct negative constants {[hex(c) for c in sorted(consts)]}"
                             f" in those pools, need exactly 1"}
    (table, n), c = next(iter(tables.items())), next(iter(consts))
    offset = c - 2**32 + 2 * VARS_START if is_late else 2 * (c - 2**32 + VARS_START)
    end = flags.addr + flags.size
    if offset != end:
        return {"not_found": f"{where}; constant 0x{c:08X} gives offset 0x{offset:X}, but the flags end at "
                             f"0x{end:X} (sb1.flags 0x{flags.addr:X} + {flags.size})"}
    return {"addr": f"0x{offset:08X}", "size": 2 * VARS_COUNT, "evidence": [
        f"{where} (pools at {', '.join(f'0x{p:08X}' for p in pools)}); one table 0x{table:08X} ({n} RAM pointers)",
        f"one negative constant 0x{c:08X} in those pools: offset = "
        + (f"K + 2 * VARS_START 0x{VARS_START:X}" if is_late else f"2 * (C + VARS_START 0x{VARS_START:X})")
        + f" = 0x{offset:X}",
        f"equals the flags' end 0x{flags.addr:X} + {flags.size} (SaveBlock1 order flags, vars: expansion 1.9.3 "
        f"include/global.h)",
        f"size 2 * VARS_COUNT {VARS_COUNT} is the 1.9.3 constant (include/constants/vars.h), not read from code"]}


def step_vars(ctx) -> None:
    from pipeline.rom.profile import Symbol, save_profile

    got = find_vars_symbol(ctx.rom, ctx.profile)
    ok = "not_found" not in got
    if not ok and got["not_found"] == NEEDS_SB1:
        ctx.report.not_applicable("sb1.vars from the variable functions' literal pools", DISCOVER_SB1,
                                  f"{NEEDS_SB1} (live discovery); no sb1.vars symbol written")
        return
    ctx.report.check("sb1.vars from the variable functions' literal pools", ok,
                     "; ".join(got["evidence"]) if ok else f"{got['not_found']}; no sb1.vars symbol written")
    if ok:
        ctx.profile.symbols["sb1.vars"] = Symbol(int(got["addr"], 16), got["size"], got["evidence"])
        save_profile(ctx.profile)
