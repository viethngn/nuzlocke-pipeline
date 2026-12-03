"""Field moves: the badge each one needs and the rule for using one on the field, from the ROM's obstacle scripts.

`profile.mechanics["field_moves"]` = {rule, badges {move: badge number}, evidence {move or "rule": why}}, written by
the `world_graph` step (find_field_moves). Rules: "hm_in_bag" (the scripts `checkitem` the HM: badge + the HM in the
bag), "party_knows" (they `checkpartymove`: badge + a party member that knows the move), None (neither or both seen:
not one rule). A move whose badge no script checks keeps the base reference's badge, said in its evidence; one whose
scripts disagree takes the latest badge they check (never an earlier one than true).
"""
from __future__ import annotations

from functools import cache

BASE = "BPEE_vanilla"
BASE_BASIS = "base reference, not read from this ROM"
RULE_OF_CHECK = {"checkitem": "hm_in_bag", "checkpartymove": "party_knows"}


@cache
def _base() -> dict:
    from pipeline.rom.profile import load_reference
    return load_reference(BASE).mechanics["field_moves"]


def field_moves(profile) -> dict:
    """The profile's field-move record; without one (an old profile), the base reference's, with `basis` said."""
    fm = (getattr(profile, "mechanics", None) or {}).get("field_moves")
    return fm if fm else {**_base(), "basis": BASE_BASIS}


def field_move_badges(profile) -> dict[str, int]:
    return dict(field_moves(profile)["badges"])


def field_move_rule(profile) -> str | None:
    # "hm_can_learn": the HM in the bag and a party member that can learn the move (D-320's unlearned_hm_use, D-337)
    fm = field_moves(profile)
    return "hm_can_learn" if fm.get("unlearned_hm_use") is True else fm.get("rule")


def find_field_moves(scripts: list[dict]) -> dict:
    """The field-move record from the obstacle scripts' evidence (graph.obstacle_script_map: each {script, move,
    badge, badge_flag, check}). A move gets the badge its scripts check (the latest one when they disagree); the rule is
    the one check every script makes."""
    base = _base()
    badges = dict(base["badges"])
    evidence = {m: BASE_BASIS for m in badges}
    by_move: dict[str, list[dict]] = {}
    for s in scripts:
        by_move.setdefault(s["move"], []).append(s)
    for move, ss in by_move.items():
        got = {s["badge"] for s in ss}
        where = ", ".join(f"obstacle script {s['script']} checkflag {s['badge_flag']} = badge {s['badge']}" for s in ss)
        badges[move] = max(got)
        evidence[move] = where + " (mechanics.badge_flags)" + (
            f"; the scripts disagree: the latest, badge {max(got)}, is taken" if len(got) > 1 else "")
    checks = {s["check"] for s in scripts}
    rule = RULE_OF_CHECK.get(next(iter(checks))) if len(checks) == 1 else None
    evidence["rule"] = (f"{rule}: every obstacle script ({len(scripts)}) makes the check {next(iter(checks))}; "
                        "taken for every field move (the Surf, Waterfall and Dive checks in game code are not read)"
                        if rule else f"no single rule: the obstacle scripts' checks are {sorted(checks) or 'none'}")
    return {"rule": rule, "badges": badges, "evidence": evidence}
