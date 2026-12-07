"""`--only battle_facts`: battle constants checked statically against the ROM (no emulator)."""
from __future__ import annotations

from pipeline.battle.seats import MOVE_TARGET, MOVE_TARGET_KINDS
from pipeline.nuzlocke.candies import candies
from pipeline.rom.extract.output import AnchorCheckFailed
from pipeline.state.storage import exp_for_level

_T = MOVE_TARGET
# Anchor moves and their `.target` in expansion 1.9.3 src/data/moves_info.h.
# Acupressure is MOVE_TARGET_USER | MOVE_TARGET_ALLY there (not USER_OR_SELECTED).
ANCHORS = {
    "Tackle": _T["selected"], "Counter": _T["depends"], "Acupressure": _T["user"] | _T["ally"],
    "Outrage": _T["random"], "Rock Slide": _T["both"], "Swords Dance": _T["user"],
    "Earthquake": _T["foes_and_ally"], "Spikes": _T["opponents_field"], "Helping Hand": _T["ally"],
    "Haze": _T["all_battlers"],
}
# pret pokeemerald src/data/battle_moves.h (Gen 3: no Acupressure; Helping Hand and Haze are MOVE_TARGET_USER). Its
# seven MOVE_TARGET bits (include/battle.h:46-53) have the values seats.MOVE_TARGET gives them (vanilla has no ALLY or
# ALL_BATTLERS), so a match is kind "vanilla": the bits read as seats.MOVE_TARGET reads them.
ANCHORS_VANILLA = {
    "Tackle": _T["selected"], "Counter": _T["depends"], "Outrage": _T["random"], "Rock Slide": _T["both"],
    "Swords Dance": _T["user"], "Earthquake": _T["foes_and_ally"], "Spikes": _T["opponents_field"],
    "Helping Hand": _T["user"], "Haze": _T["user"],
}
# 1.15.2 on: `.target` is enum MoveTarget (the layout's move.targets), read by name (Move.target_name); exp1152
# src/data/moves_info.h (Helping Hand: B_UPDATED_MOVE_DATA >= GEN_4 -> TARGET_ALLY; Haze TARGET_FIELD)
ANCHORS_ENUM = {
    "Tackle": "TARGET_SELECTED", "Counter": "TARGET_DEPENDS", "Acupressure": "TARGET_USER_OR_ALLY",
    "Outrage": "TARGET_RANDOM", "Rock Slide": "TARGET_BOTH", "Swords Dance": "TARGET_USER",
    "Earthquake": "TARGET_FOES_AND_ALLY", "Spikes": "TARGET_OPPONENTS_FIELD", "Helping Hand": "TARGET_ALLY",
    "Haze": "TARGET_FIELD",
}
# the kind for an enum target: seats.MOVE_TARGET's bits do not read it (Task 9 adds its reader), so it is no
# MOVE_TARGET_KINDS member and the doubles preview refuses it until then
ENUM_KIND = "enum"
MIN_ANCHORS = 6


def _vanilla(tables) -> bool:
    return getattr(getattr(tables, "profile", None), "layout", None) == "vanilla"


def _enum(tables) -> bool:
    from pipeline.rom.tables import from_layout
    return from_layout(getattr(tables, "profile", None))


def find_move_target_bits(tables) -> dict:
    """``profile.mechanics["move_targets"]``: kind expansion (vanilla on a vanilla layout) when at least MIN_ANCHORS
    anchor moves are found and each one's target field equals seats.MOVE_TARGET, else unknown."""
    checked, evidence, bad = {}, [], []
    enum = _enum(tables)
    for name, want in (ANCHORS_VANILLA if _vanilla(tables) else ANCHORS_ENUM if enum else ANCHORS).items():
        mid = tables.move_id(name)
        if mid is None:
            evidence.append(f"{name}: not in the move table")
            continue
        got = tables.move(mid).target_name if enum else tables.move(mid).target
        checked[name] = got
        evidence.append(f"{name} (move {mid}) target {got}, expected {want}")
        if got != want:
            bad.append(name)
    if bad:
        evidence.append(f"mismatch: {', '.join(bad)}")
    if len(checked) < MIN_ANCHORS:
        evidence.append(f"only {len(checked)} anchor moves found, need {MIN_ANCHORS}")
    kind = ("vanilla" if _vanilla(tables) else ENUM_KIND if enum else "expansion") \
        if len(checked) >= MIN_ANCHORS and not bad else "unknown"
    return {"kind": kind, "checked": checked, "evidence": evidence}


# Anchor moves for the MoveInfo field offsets (tables.MOVE_*): (power, type id, category, pp, priority), the same in
# every Gen 6+ mainline game and read so in Seaglass. A hack may rebalance one or two, so a majority must match.
MOVE_FIELD_ANCHORS = {
    "Pound": (40, 1, 0, 35, 0), "Ember": (40, 11, 1, 25, 0), "Thunderbolt": (90, 14, 1, 15, 0),
    "Quick Attack": (40, 1, 0, 30, 1), "Water Gun": (40, 12, 1, 25, 0), "Surf": (90, 12, 1, 15, 0),
    "Flamethrower": (90, 11, 1, 15, 0), "Ice Beam": (90, 16, 1, 10, 0), "Earthquake": (100, 5, 0, 10, 0),
    "Psychic": (90, 15, 1, 10, 0), "Extreme Speed": (80, 1, 0, 5, 2), "Swords Dance": (0, 1, 2, 20, 0),
}
# pret pokeemerald src/data/battle_moves.h, vanilla type ids (Normal 0, Ground 4, Fire 10, Water 11, Electric 13,
# Psychic 14, Ice 15: include/constants/pokemon.h), category by type (Gen 3) and 2 for power 0. No Extreme Speed: its
# Gen 3 name is EXTREMESPEED.
MOVE_FIELD_ANCHORS_VANILLA = {
    "Pound": (40, 0, 0, 35, 0), "Ember": (40, 10, 1, 25, 0), "Thunderbolt": (95, 13, 1, 15, 0),
    "Quick Attack": (40, 0, 0, 30, 1), "Water Gun": (40, 11, 1, 25, 0), "Surf": (95, 11, 1, 15, 0),
    "Flamethrower": (95, 10, 1, 15, 0), "Ice Beam": (95, 15, 1, 10, 0), "Earthquake": (100, 4, 0, 10, 0),
    "Psychic": (90, 14, 1, 10, 0), "Swords Dance": (0, 0, 2, 30, 0),
}


def find_move_fields(tables) -> dict:
    """``profile.mechanics["move_fields"]``: kind verified when more than half of MOVE_FIELD_ANCHORS are in the move
    table and decode to their known power, type, category, PP and priority, else unknown (the calc must not use them)."""
    checked, evidence, bad = {}, [], []
    anchors = MOVE_FIELD_ANCHORS_VANILLA if _vanilla(tables) else MOVE_FIELD_ANCHORS
    for name, want in anchors.items():
        mid = tables.move_id(name)
        if mid is None:
            evidence.append(f"{name}: not in the move table")
            continue
        m = tables.move(mid)
        got = (m.power, m.type, m.category, m.pp, m.priority)
        checked[name] = list(got)
        if got != want:
            bad.append(name)
            evidence.append(f"{name} (move {mid}) power/type/category/pp/priority {got}, expected {want}")
    good = len(checked) - len(bad)
    evidence.append(f"{good} of {len(anchors)} anchor moves match (need more than half)")
    kind = "verified" if good * 2 > len(anchors) else "unknown"
    return {"kind": kind, "checked": checked, "evidence": evidence}



FIELD_FN_REACH, CALLBACK_REACH = 0x40, 0x600     # bytes walked in the field-use function / scanned from its callback
MAX_EXP = max(exp_for_level(100, r) for r in ("erratic", "fast", "medium_fast", "medium_slow", "slow", "fluctuating"))


def _stored_callbacks(rom, fn: int) -> list[int]:
    """Thumb ROM pointers the function at ``fn`` loads from its literal pool and stores (`ldr rX,=cb; str rX,[rY]`):
    the field-use function hands the party menu its callback so (1.9.3 item_use.c ItemUseOutOfBattle_RareCandy)."""
    regs, out = {}, []
    for a in range(fn, fn + FIELD_FN_REACH, 2):
        if not rom.contains(a, 2):
            break
        h = rom.u16(a)
        if h >> 11 == 0x09:                                          # ldr rX, [pc, #imm]
            lit = ((a + 4) & ~3) + (h & 0xFF) * 4
            regs[(h >> 8) & 7] = rom.u32(lit) if rom.contains(lit, 4) else None
        elif h >> 11 == 0x0C and (w := regs.get(h & 7)) and w & 1 and rom.contains(w & ~1, 2):   # str rX, [rY, #imm]
            out.append(w)
        elif h & 0xFF80 == 0x4700 or h >> 8 == 0xBD:                 # bx / pop {.., pc}: the function ends
            break
    return out


def _indexed_literal(rom, a: int) -> int | None:
    """The literal `ldr rA,[pc,#imm]` at ``a`` loads when the next 4 halfwords index it as a u32 table by a 1-based
    number: `sub rY,#1; lsl rY,rY,#2; ldr rZ,[rA,rY]` (1.9.3 pokemon.c sExpCandyExperienceTable[hold_param - 1])."""
    if not rom.contains(a, 10) or (h := rom.u16(a)) >> 11 != 0x09:
        return None
    ra, lit = (h >> 8) & 7, ((a + 4) & ~3) + (h & 0xFF) * 4
    nxt = [rom.u16(a + 2 * i) for i in range(1, 5)]
    for i in range(2):
        sub, lsl, ldr = nxt[i:i + 3]
        y = (sub >> 8) & 7
        if (sub & 0xF8FF == 0x3801 and lsl == 0x0080 | y << 3 | y and ldr >> 9 == 0x2C
                and {(ldr >> 6) & 7, (ldr >> 3) & 7} == {ra, y} and ra != y and rom.contains(lit, 4)):
            return rom.u32(lit)
    return None


def _is_table(rom, t: int, n: int) -> bool:
    """n strictly increasing u32 from t, the first above 0 and the last at most the slowest curve's level-100 exp."""
    if t % 4 or not rom.contains(t, 4 * n):
        return False
    v = [rom.u32(t + 4 * i) for i in range(n)]
    return 0 < v[0] and v[-1] <= MAX_EXP and all(a < b for a, b in zip(v, v[1:]))


def find_exp_candy_table(rom, items) -> dict | None:
    """{addr, values, evidence} of the exp each Exp. Candy gives (index hold_param - 1), or None when the chain is not
    unique: the Exp. Candies' field-use function (``items``: the extracted item records) stores one callback, and that
    callback indexes exactly one table of n values by hold_param (n = the highest Exp. Candy hold_param)."""
    rare, exp = candies(items, None)
    if not exp or not (rare or {}).get("field_use_func"):        # every Exp. Candy has Rare Candy's function
        return None
    fn, n = int(rare["field_use_func"], 16), max(r["hold_param"] for r, _ in exp)
    found = {}
    for cb in _stored_callbacks(rom, fn & ~1):
        for a in range(cb & ~1, (cb & ~1) + CALLBACK_REACH, 2):
            if (t := _indexed_literal(rom, a)) is not None and _is_table(rom, t, n):
                found.setdefault(t, []).append((cb, a))
    if len(found) != 1:
        return None
    (t, refs), = found.items()
    return {"addr": t, "values": [rom.u32(t + 4 * i) for i in range(n)],
            "evidence": [f"Exp. Candy field-use function 0x{fn:08X} stores callback 0x{refs[0][0]:08X}, which reads "
                         f"0x{t:08X} as a table indexed by hold_param - 1 at "
                         + ", ".join(f"0x{a:08X}" for _, a in refs)
                         + f": the only such table within 0x{CALLBACK_REACH:X} bytes holding {n} increasing u32 <= {MAX_EXP}"]}


def record_exp_candy(mechanics: dict, rom, items) -> dict:
    """Write ``mechanics["exp_candy"]`` from the ROM (step_items); a failed finder never replaces a table already known
    (a measured one): the unknown mark goes only where there was none. Returns the record now there."""
    ec = find_exp_candy_table(rom, items)
    if ec or not (mechanics.get("exp_candy") or {}).get("values"):
        mechanics["exp_candy"] = ec or {
            "addr": None, "values": None, "evidence": ["no unique Exp. Candy table (field-use function -> callback -> "
                                                       "hold_param-indexed table); an Exp. Candy under a cap is refused"]}
    return mechanics["exp_candy"]


def step_battle_facts(ctx) -> None:
    from pipeline.rom.profile import save_profile

    ctx.profile.mechanics["move_targets"] = mt = find_move_target_bits(ctx.tables)
    ctx.profile.mechanics["move_fields"] = mf = find_move_fields(ctx.tables)
    enum = _enum(ctx.tables)
    ok_kinds = (ENUM_KIND,) if enum else MOVE_TARGET_KINDS
    ctx.report.check("MOVE_TARGET enum names match the engine data (anchor moves)" if enum else
                     f"MOVE_TARGET bits match {'pokeemerald' if _vanilla(ctx.tables) else 'expansion 1.9.3'} (anchor moves)",
                     mt["kind"] in ok_kinds,
                     "; ".join(mt["evidence"]))
    ctx.report.check("MoveInfo power/type/category/pp/priority offsets (anchor moves)", mf["kind"] == "verified",
                     "; ".join(mf["evidence"]))
    save_profile(ctx.profile)       # the unknown marks are kept: the preview then refuses ROM move data
    if mt["kind"] not in ok_kinds or mf["kind"] != "verified":
        msg = "battle_facts: an anchor check on the ROM's move table failed (see the checks above)"
        ctx.report.note(msg)
        raise AnchorCheckFailed(msg)
