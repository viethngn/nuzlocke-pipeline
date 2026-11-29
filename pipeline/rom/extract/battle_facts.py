"""`--only battle_facts`: battle constants checked statically against the ROM (no emulator)."""
from __future__ import annotations

from pipeline.battle.seats import MOVE_TARGET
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
MIN_ANCHORS = 6


def find_move_target_bits(tables) -> dict:
    """``profile.mechanics["move_targets"]``: kind expansion when at least MIN_ANCHORS anchor moves are found and each
    one's target field equals seats.MOVE_TARGET, else unknown."""
    checked, evidence, bad = {}, [], []
    for name, want in ANCHORS.items():
        mid = tables.move_id(name)
        if mid is None:
            evidence.append(f"{name}: not in the move table")
            continue
        got = tables.move(mid).target
        checked[name] = got
        evidence.append(f"{name} (move {mid}) target {got}, expected {want}")
        if got != want:
            bad.append(name)
    if bad:
        evidence.append(f"mismatch: {', '.join(bad)}")
    if len(checked) < MIN_ANCHORS:
        evidence.append(f"only {len(checked)} anchor moves found, need {MIN_ANCHORS}")
    kind = "expansion" if len(checked) >= MIN_ANCHORS and not bad else "unknown"
    return {"kind": kind, "checked": checked, "evidence": evidence}


# Anchor moves for the MoveInfo field offsets (tables.MOVE_*): (power, type id, category, pp, priority), the same in
# every Gen 6+ mainline game and read so in Seaglass. A hack may rebalance one or two, so a majority must match.
MOVE_FIELD_ANCHORS = {
    "Pound": (40, 1, 0, 35, 0), "Ember": (40, 11, 1, 25, 0), "Thunderbolt": (90, 14, 1, 15, 0),
    "Quick Attack": (40, 1, 0, 30, 1), "Water Gun": (40, 12, 1, 25, 0), "Surf": (90, 12, 1, 15, 0),
    "Flamethrower": (90, 11, 1, 15, 0), "Ice Beam": (90, 16, 1, 10, 0), "Earthquake": (100, 5, 0, 10, 0),
    "Psychic": (90, 15, 1, 10, 0), "Extreme Speed": (80, 1, 0, 5, 2), "Swords Dance": (0, 1, 2, 20, 0),
}


def find_move_fields(tables) -> dict:
    """``profile.mechanics["move_fields"]``: kind verified when more than half of MOVE_FIELD_ANCHORS are in the move
    table and decode to their known power, type, category, PP and priority, else unknown (the calc must not use them)."""
    checked, evidence, bad = {}, [], []
    for name, want in MOVE_FIELD_ANCHORS.items():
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
    evidence.append(f"{good} of {len(MOVE_FIELD_ANCHORS)} anchor moves match (need more than half)")
    kind = "verified" if good * 2 > len(MOVE_FIELD_ANCHORS) else "unknown"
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


def _is_table(rom, t: int, n: int) -> bool:
    """n strictly increasing u32 from t, the first above 0 and the last at most the slowest curve's level-100 exp."""
    if t % 4 or not rom.contains(t, 4 * n):
        return False
    v = [rom.u32(t + 4 * i) for i in range(n)]
    return 0 < v[0] and v[-1] <= MAX_EXP and all(a < b for a, b in zip(v, v[1:]))


def find_exp_candy_table(rom, items) -> dict | None:
    """{addr, values, evidence} of the exp each Exp. Candy gives (index hold_param - 1), or None when the chain is not
    unique: the Exp. Candies' field-use function (``items``: the extracted item records) stores one callback, and that
    callback's literal pools point at exactly one table of n values (n = the highest Exp. Candy hold_param)."""
    exp = candies(items, None)[1]
    fns = {int(r["field_use_func"], 16) for r, _ in exp if r.get("field_use_func")}
    if len(fns) != 1:
        return None
    (fn,), n = fns, max(r["hold_param"] for r, _ in exp)
    found = {}
    for cb in _stored_callbacks(rom, fn & ~1):
        base = cb & ~1
        for a in range(base & ~3, base + CALLBACK_REACH, 4):
            if rom.contains(a, 4) and _is_table(rom, w := rom.u32(a), n):
                found.setdefault(w, []).append((cb, a))
    if len(found) != 1:
        return None
    (t, refs), = found.items()
    return {"addr": t, "values": [rom.u32(t + 4 * i) for i in range(n)],
            "evidence": [f"Exp. Candy field-use function 0x{fn:08X} stores callback "
                         + ", ".join(f"0x{cb:08X} whose literal at 0x{a:08X}" for cb, a in refs)
                         + f" is the only pointer (within 0x{CALLBACK_REACH:X} bytes) to {n} increasing u32 <= {MAX_EXP}"]}


def step_battle_facts(ctx) -> None:
    from pipeline.rom.profile import save_profile

    ctx.profile.mechanics["move_targets"] = mt = find_move_target_bits(ctx.tables)
    ctx.profile.mechanics["move_fields"] = mf = find_move_fields(ctx.tables)
    ctx.report.check("MOVE_TARGET bits match expansion 1.9.3 (anchor moves)", mt["kind"] == "expansion",
                     "; ".join(mt["evidence"]))
    ctx.report.check("MoveInfo power/type/category/pp/priority offsets (anchor moves)", mf["kind"] == "verified",
                     "; ".join(mf["evidence"]))
    ec = find_exp_candy_table(ctx.rom, (ctx.data.get("items") or {}).values())
    if ec or not (ctx.profile.mechanics.get("exp_candy") or {}).get("values"):     # a measured table is kept
        ctx.profile.mechanics["exp_candy"] = ec or {
            "addr": None, "values": None, "evidence": ["no unique Exp. Candy table (field-use function -> callback -> "
                                                       "literal pool); an Exp. Candy under a cap is refused"]}
    ec = ctx.profile.mechanics["exp_candy"]
    ctx.report.check("Exp. Candy exp table known (ROM, or a measured one kept)", bool(ec["values"]), "; ".join(ec["evidence"]))
    save_profile(ctx.profile)       # the unknown marks are kept: the preview then refuses ROM move data
    if mt["kind"] != "expansion" or mf["kind"] != "verified":
        msg = "battle_facts: an anchor check on the ROM's move table failed (see the checks above)"
        ctx.report.note(msg)
        raise AnchorCheckFailed(msg)
