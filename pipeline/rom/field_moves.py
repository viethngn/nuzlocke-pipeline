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


def find_field_moves(scripts: list[dict], unlocks: dict[str, dict] | None = None) -> dict:
    """The field-move record from the obstacle scripts' evidence (graph.obstacle_script_map: each {script, move,
    badge, badge_flag, check}). A move gets the badge its scripts check (the latest one when they disagree); the rule is
    the one check every script makes. When the scripts make different checks, `rules` gives each scripted move the one
    check its scripts make (RULE_OF_CHECK; None = both the HM and a party member that knows it). `unlocks`
    (find_field_move_unlocks, 1.15.2 on) gives a move no script checks its badge from the game's own unlock check."""
    base = _base()
    checked = [s for s in scripts if s["check"]]        # a whirlpool's script tests its badge alone: no rule to read there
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
            f"; the scripts disagree: the latest, badge {max(got)}, is taken" if len(got) > 1 else "") + (
            "; the script checks nothing else" if not any(s["check"] for s in ss) else "")
    for move, u in (unlocks or {}).items():
        if move in by_move:
            if u["badge"] != badges[move]:
                evidence[move] += f"; the party menu's own check is badge {u['badge']} ({u['evidence']})"
        elif move in badges:
            badges[move], evidence[move] = u["badge"], u["evidence"]
    checks = {s["check"] for s in checked}
    rule = RULE_OF_CHECK.get(next(iter(checks))) if len(checks) == 1 else None
    out = {"rule": rule, "badges": badges, "evidence": evidence}
    if rule:
        evidence["rule"] = (f"{rule}: every obstacle script ({len(checked)}) makes the check {next(iter(checks))}; "
                            "taken for every field move (the Surf, Waterfall and Dive checks in game code are not "
                            "read)")
        return out
    evidence["rule"] = f"no single rule: the obstacle scripts' checks are {sorted(checks) or 'none'}"
    per = {m: {s["check"] for s in ss} for m, ss in by_move.items() if any(s["check"] for s in ss)}
    # a script that also checks another flag (H&S FLAG_RECEIVED_HM_CUT) keeps both: the HM stands for that flag
    flagged = {m: sorted({f for s in ss for f in s.get("other_flags", ())}) for m, ss in by_move.items()}
    if len(checks) > 1 and all(len(c) == 1 for c in per.values()):
        out["rules"] = {m: None if flagged[m] else RULE_OF_CHECK.get(next(iter(c))) for m, c in per.items()}
        evidence["rule"] += ("; one rule per move: " + ", ".join(
            f"{m} {out['rules'][m] or 'HM and party_knows'} ({next(iter(per[m]))}"
            + (f", also checkflag {', '.join(flagged[m])}" if flagged[m] else "") + ")" for m in sorted(per))
            + "; the other moves need both the HM and a party member that knows it (their game-code checks are not "
              "read)")
    return out


def field_move_table(rom, tables) -> tuple[int | None, tuple[tuple[int, int], ...], str]:
    """1.15.2 on: (ROM offset, ((isUnlockedFunc, move id), ...) in table order, why) of gFieldMoveInfo
    (include/field_move.h: fieldMoveFunc, isUnlockedFunc, moveID; the layout's `field_move_info`): the one run of
    entries with two Thumb ROM pointers and a move id holding each base field move once. (None, (), why) when it is
    not found. The run may take in a look-alike entry at either end: a caller that indexes it checks its start."""
    import re
    import struct

    from pipeline.world.rom_image import ROM_BASE
    L = (getattr(tables, "_L", None) or {}).get("field_move_info")
    if not L:
        return None, (), "the layout has no field_move_info"
    size, mv_off = L["size"], L["move"]
    names = {m: tables.move_id(m) for m in _base()["badges"]}
    want = {i: m for m, i in names.items() if i is not None}
    data = rom.bytes_at(ROM_BASE, len(rom))

    def entry(o):
        if o < 0 or o + size > len(data):
            return None
        f, u = struct.unpack_from("<II", data, o)
        ok = all(p & 1 and ROM_BASE <= p < ROM_BASE + len(data) for p in (f, u))
        return (u, struct.unpack_from("<H", data, o + mv_off)[0]) if ok else None

    tables_found = set()
    for m in re.finditer(re.escape(struct.pack("<H", names.get("Cut") or 0)), data):
        o = m.start() - mv_off
        if o % 4 or entry(o) is None:
            continue
        while entry(o - size) is not None:
            o -= size
        run, k = [], o
        while (e := entry(k)) is not None:
            run.append(e)
            k += size
        if sorted(mv for _, mv in run if mv in want) == sorted(want):
            tables_found.add((o, tuple(run)))
    if len(tables_found) != 1:
        return None, (), f"{len(tables_found)} gFieldMoveInfo candidate(s) holding {', '.join(names)} once each"
    o, run = next(iter(tables_found))
    return o, run, f"gFieldMoveInfo at 0x{ROM_BASE + o:08X}, {len(run)} entries"


def find_field_move_unlocks(rom, tables, badge_flags: list[int]) -> tuple[dict[str, dict], str]:
    """1.15.2 on: ({move: {badge, evidence}}, why) from gFieldMoveInfo (field_move_table). Each isUnlockedFunc must
    decode to one call with a badge flag in r0 (FlagGet(FLAG_BADGEnn_GET), hns src/field_move.c). ({}, why) when the
    table is not found; a move whose function does not decode is left out (it keeps the base reference)."""
    from pipeline.rom.extract.items import _r0_calls
    from pipeline.world.rom_image import ROM_BASE
    o, run, why = field_move_table(rom, tables)
    if o is None:
        return {}, why
    want = {tables.move_id(m): m for m in _base()["badges"]}
    badge_of = {f: i + 1 for i, f in enumerate(badge_flags)}
    out = {}
    for fn, mv in run:
        if mv not in want:
            continue
        calls, where = _r0_calls(rom, fn), f"gFieldMoveInfo 0x{ROM_BASE + o:08X} {want[mv]}: isUnlockedFunc 0x{fn:08X}"
        if len(calls) == 1 and calls[0][0] in badge_of:
            out[want[mv]] = {"badge": badge_of[calls[0][0]],
                             "evidence": f"{where} = FlagGet(0x{calls[0][0]:03X}) = badge {badge_of[calls[0][0]]}"}
    return out, why
