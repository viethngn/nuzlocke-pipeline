"""`--only battle_facts`: battle constants checked statically against the ROM (no emulator)."""
from __future__ import annotations

from pipeline.battle.seats import MOVE_TARGET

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


def step_battle_facts(ctx) -> None:
    from pipeline.rom.profile import save_profile

    ctx.profile.mechanics["move_targets"] = mt = find_move_target_bits(ctx.tables)
    ctx.report.check("MOVE_TARGET bits match expansion 1.9.3 (anchor moves)", mt["kind"] == "expansion",
                     "; ".join(mt["evidence"]))
    save_profile(ctx.profile)
