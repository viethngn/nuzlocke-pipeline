"""`--only battle_facts`: battle constants checked statically against the ROM (no emulator)."""
from __future__ import annotations

from pipeline.battle.seats import MOVE_TARGET
from pipeline.rom.extract.output import AnchorCheckFailed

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


def step_battle_facts(ctx) -> None:
    from pipeline.rom.profile import save_profile

    ctx.profile.mechanics["move_targets"] = mt = find_move_target_bits(ctx.tables)
    ctx.profile.mechanics["move_fields"] = mf = find_move_fields(ctx.tables)
    ctx.report.check("MOVE_TARGET bits match expansion 1.9.3 (anchor moves)", mt["kind"] == "expansion",
                     "; ".join(mt["evidence"]))
    ctx.report.check("MoveInfo power/type/category/pp/priority offsets (anchor moves)", mf["kind"] == "verified",
                     "; ".join(mf["evidence"]))
    save_profile(ctx.profile)       # the unknown marks are kept: the preview then refuses ROM move data
    if mt["kind"] != "expansion" or mf["kind"] != "verified":
        msg = "battle_facts: an anchor check on the ROM's move table failed (see the checks above)"
        ctx.report.note(msg)
        raise AnchorCheckFailed(msg)
