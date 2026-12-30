"""Moves whose power the game changes in battle and the calc does not: by the ROM move's `effect_name`
(expansion names, checked against `pipeline/rom/data/expansion_1_9_3_move_effects.json`).

A foe's move is shown at the worst power the game allows this turn; ours at its next use's power when that is known,
else at base power with a note."""
from __future__ import annotations

# Power multiplier by consecutive landed use (1st, 2nd, ...). Ice Ball shares EFFECT_ROLLOUT in the expansion.
CHAIN: dict[str, tuple[int, ...]] = {
    "EFFECT_ROLLOUT": (1, 2, 4, 8, 16),
    "EFFECT_FURY_CUTTER": (1, 2, 4, 8, 16),
    "EFFECT_ECHOED_VOICE": (1, 2, 3, 4, 5),
}
# Highest power a chain reaches: Fury Cutter stops at 160 in every generation (base 40 / 20 / 10), so the longest
# table above serves them all.
MAX_POWER: dict[str, int] = {"EFFECT_FURY_CUTTER": 160}
# Chains whose count rises on every turn ANY battler used the move (Echoed Voice), not only the user's own uses.
SHARED_CHAIN = {"EFFECT_ECHOED_VOICE"}
# Rollout / Ice Ball power doubles after the user's Defense Curl.
CURL_DOUBLES = {"EFFECT_ROLLOUT"}

# x2 when a condition the calc does not model holds. Avalanche shares EFFECT_REVENGE in the expansion.
DOUBLES: dict[str, str] = {
    "EFFECT_ASSURANCE": "if the target was already hurt this turn",
    "EFFECT_REVENGE": "if the user was hit first this turn",
    "EFFECT_PAYBACK": "if the user moves after the target",
    "EFFECT_STOMPING_TANTRUM": "if the user's last move failed",
    "EFFECT_LASH_OUT": "if the user's stats were lowered this turn",
    "EFFECT_RETALIATE": "if an ally fainted last turn",
}
# Base power times (1 + hits the user has taken), up to this multiplier: Rage Fist 50 -> 350.
GROWS_WITH_HITS: dict[str, int] = {"EFFECT_RAGE_FIST": 7}
# The calc doubles these itself on its own reading (raw Speed, any lowered stage): send them as its plain
# stand-in move once the x2 is in the power, so it counts once.
CALC_SELF_DOUBLES = {"EFFECT_PAYBACK", "EFFECT_LASH_OUT"}


def chain_power(mv: dict, streak: tuple[str, int] | None, *, curled: bool = False
                ) -> tuple[int | None, int] | None:
    """(power of the next use, power at the chain's top step) for a growing move, None for any other. The next use
    is None (not known) when `streak` (the user's (last move, landed uses in a row)) is None, or for a shared
    chain, whose count the tracker does not keep."""
    eff = mv.get("effect_name", "")
    steps, power = CHAIN.get(eff), mv.get("power") or 0
    if not steps or not power:
        return None
    k = 2 if curled and eff in CURL_DOUBLES else 1
    top = min(power * steps[-1] * k, MAX_POWER.get(eff, 9999))
    if streak is None or eff in SHARED_CHAIN:
        return None, top
    # shortcut: past the last step Rollout starts over but the top step is kept (never shows less), refine if it misleads
    n = min(streak[1] if streak[0].casefold() == mv["name"].casefold() else 0, len(steps) - 1)
    return min(power * steps[n] * k, top), top


def shown_power(mv: dict, side: str, streak: tuple[str, int] | None, *, curled: bool = False,
                unknown_why: str | None = None) -> tuple[int, dict] | None:
    """(power to send to the calc, keys for the row), or None when no rule applies. `streak` is the user's
    (last move, landed uses in a row), None when unknown (`unknown_why` says why); `curled` = the user has Defense
    Curl up.
    Foe chain: the next step (the top one when the streak is unknown or the chain is shared) and `grows_to` = the
    top step's POWER, which the caller replaces with that power's maxPct. Foe x2 group: the doubled power. Foe Rage
    Fist: the top power. Ours: `grows` in words, a chain at its next step (the first one when the streak is unknown),
    the rest at base power."""
    eff, power = mv.get("effect_name", ""), mv.get("power") or 0
    steps, cond, hits = CHAIN.get(eff), DOUBLES.get(eff), GROWS_WITH_HITS.get(eff)
    if not power or not (steps or cond or hits):
        return None
    if side != "foe":
        if hits:
            return power, {"grows": f"+x1 for each hit the user has taken, up to x{hits}"}
        if eff in SHARED_CHAIN:
            return power, {"grows": f"x{'/x'.join(map(str, steps[1:]))} on each turn in a row any battler uses it"}
        if not steps:
            return power, {"grows": f"x2 {cond}"}
        nxt = chain_power(mv, streak or ("", 0), curled=curled)[0]
        grows = f"x{'/x'.join(map(str, steps[1:]))} on each use in a row" \
            + (f", never above {MAX_POWER[eff]} power" if eff in MAX_POWER else "")
        if streak is None:
            return nxt, {"grows": grows,
                         "power_assumed": f"x{nxt / power:g}: the least its next use can have; how many times in a "
                                          f"row it has been used is not known ({unknown_why or 'reason not recorded'})"}
        return nxt, {"grows": grows,
                     **({"power_assumed": f"x{nxt / power:g}: its next use in a row"
                         + (", Defense Curl counted" if curled and eff in CURL_DOUBLES else "")}
                        if nxt != power else {})}
    if cond:
        return power * 2, {"power_assumed": f"x2: {cond}"}
    if hits:
        return power * hits, {"power_assumed": f"x{hits}: its power grows with each hit the user has taken "
                                               f"(not counted)"}
    nxt, top = chain_power(mv, streak, curled=curled)
    if eff in SHARED_CHAIN:
        why = "its power rises every turn any battler uses it; that count is not tracked"
    elif nxt is None:
        why = f"how many times in a row it has been used is unknown ({unknown_why or 'reason not recorded'})"
        if eff in CURL_DOUBLES and not curled:
            why += "; a Defense Curl the tracker did not see would double it again"
    else:
        why = "its next use in a row"
    return nxt or top, {"power_assumed": f"x{(nxt or top) / power:g}: {why}", "grows_to": top}


# Power the game rolls or sets in battle within a known range (lowest, highest): the row runs the calc at both ends.
# Present may heal the target instead; Spit Up fails with no Stockpile and the count is not tracked.
POWER_RANGE: dict[str, tuple[int, int]] = {
    "EFFECT_MAGNITUDE": (10, 150),
    "EFFECT_PRESENT": (40, 120),
    "EFFECT_TRUMP_CARD": (40, 200),
    "EFFECT_SPIT_UP": (100, 300),
}
# Moves that use another move (which may hit hard): not harmless status moves, their damage is unknown.
CALLS_A_MOVE = frozenset({"EFFECT_NATURE_POWER", "EFFECT_METRONOME", "EFFECT_ASSIST", "EFFECT_COPYCAT",
                          "EFFECT_MIRROR_MOVE", "EFFECT_ME_FIRST", "EFFECT_SLEEP_TALK"})
