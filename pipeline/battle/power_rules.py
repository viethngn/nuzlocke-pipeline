"""Moves whose power the game changes in battle and the calc does not: by the ROM move's `effect_name`
(expansion names, checked against `pipeline/rom/data/expansion_1_9_3_move_effects.json`).

A foe's move is shown at the worst power the game allows this turn; ours keep base power with a note."""
from __future__ import annotations

# Power multiplier by consecutive landed use (1st, 2nd, ...). Ice Ball shares EFFECT_ROLLOUT in the expansion.
CHAIN: dict[str, tuple[int, ...]] = {
    "EFFECT_ROLLOUT": (1, 2, 4, 8, 16),
    # shortcut: the engine caps Fury Cutter's count by its move-data generation (recalled: 3 steps at Gen 6+, 4 at
    # Gen 5, 5 before; not in the repo or the cited effect list), so the longest table for every generation; make
    # the step count a GEN_RULES entry once the expansion source is checked
    "EFFECT_FURY_CUTTER": (1, 2, 4, 8, 16),
    "EFFECT_ECHOED_VOICE": (1, 2, 3, 4, 5),
}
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


def _uses(mv: dict, streak: tuple[str, int]) -> int:
    return streak[1] if streak[0].casefold() == mv["name"].casefold() else 0


def chain_power(mv: dict, streak: tuple[str, int] | None, *, curled: bool = False,
                other: tuple[str, int] | None = None) -> tuple[int, int] | None:
    """(power of the next use, power at the chain's top step) for a growing move, None for any other. The next use
    is the top step when `streak` (the user's (last move, landed uses in a row)) is None: unknown. A shared chain
    also needs `other` (the other side's streak): None, the default, is unknown."""
    eff = mv.get("effect_name", "")
    steps, power = CHAIN.get(eff), mv.get("power") or 0
    if not steps or not power:
        return None
    k = 2 if curled and eff in CURL_DOUBLES else 1
    shared = eff in SHARED_CHAIN
    if streak is None or (shared and other is None):
        return power * steps[-1] * k, power * steps[-1] * k
    # shortcut: both sides' counts added: never below the game's per-turn counter when the two take turns, but a turn
    # where the user switched to another move in between drops its part; a per-turn counter in the tracker fixes it
    n = _uses(mv, streak) + (_uses(mv, other) if shared else 0)
    # shortcut: past the last step Rollout starts over but the top step is kept (never shows less), refine if it misleads
    n = min(n, len(steps) - 1)
    return power * steps[n] * k, power * steps[-1] * k


def shown_power(mv: dict, side: str, streak: tuple[str, int] | None, *, curled: bool = False,
                other: tuple[str, int] | None = None) -> tuple[int, dict] | None:
    """(power to send to the calc, keys for the row), or None when no rule applies. `streak` is the user's
    (last move, landed uses in a row), None when unknown; `curled` = the user has Defense Curl up.
    Foe chain: the next step (the top one when the streak is unknown) and `grows_to` = the top step's POWER,
    which the caller replaces with that power's maxPct. Foe x2 group: the doubled power. Foe Rage Fist: the top
    power. Ours: base power and `grows` in words. `other`: the other side's streak, for a shared chain."""
    eff, power = mv.get("effect_name", ""), mv.get("power") or 0
    steps, cond, hits = CHAIN.get(eff), DOUBLES.get(eff), GROWS_WITH_HITS.get(eff)
    if not power or not (steps or cond or hits):
        return None
    if side != "foe":
        if hits:
            return power, {"grows": f"+x1 for each hit the user has taken, up to x{hits}"}
        return power, {"grows": f"x{'/x'.join(map(str, steps[1:]))} on each use in a row" if steps else f"x2 {cond}"}
    if cond:
        return power * 2, {"power_assumed": f"x2: {cond}"}
    if hits:
        return power * hits, {"power_assumed": f"x{hits}: its power grows with each hit the user has taken "
                                               f"(not counted)"}
    nxt, top = chain_power(mv, streak, curled=curled, other=other)
    unknown = streak is None or (eff in SHARED_CHAIN and other is None)
    why = "how many times in a row it has been used is unknown" if unknown else "its next use in a row"
    if unknown and eff in CURL_DOUBLES and not curled:
        why += "; a Defense Curl the tracker did not see would double it again"
    return nxt, {"power_assumed": f"x{nxt // power}: {why}", "grows_to": top}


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
