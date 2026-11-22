"""Moves whose power the game changes in battle and the calc does not: by the ROM move's `effect_name`
(expansion names, checked against `pipeline/rom/data/expansion_1_9_3_move_effects.json`).

A foe's move is shown at the worst power the game allows this turn; ours keep base power with a note."""
from __future__ import annotations

# Power multiplier by consecutive landed use (1st, 2nd, ...). Ice Ball shares EFFECT_ROLLOUT in the expansion.
CHAIN: dict[str, tuple[int, ...]] = {
    "EFFECT_ROLLOUT": (1, 2, 4, 8, 16),
    "EFFECT_FURY_CUTTER": (1, 2, 4),
    "EFFECT_ECHOED_VOICE": (1, 2, 3, 4, 5),
}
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
# The calc doubles these itself on its own reading (raw Speed, any lowered stage): send them as its plain
# stand-in move once the x2 is in the power, so it counts once.
CALC_SELF_DOUBLES = {"EFFECT_PAYBACK", "EFFECT_LASH_OUT"}


def chain_power(mv: dict, streak: tuple[str, int] | None, *, curled: bool = False) -> tuple[int, int] | None:
    """(power of the next use, power at the chain's top step) for a growing move, None for any other. The next use
    is the top step when `streak` (the user's (last move, landed uses in a row)) is None: unknown."""
    steps, power = CHAIN.get(mv.get("effect_name", "")), mv.get("power") or 0
    if not steps or not power:
        return None
    k = 2 if curled and mv.get("effect_name") in CURL_DOUBLES else 1
    if streak is None:
        return power * steps[-1] * k, power * steps[-1] * k
    # shortcut: past the last step Rollout starts over but the top step is kept (never shows less), refine if it misleads
    n = min(streak[1], len(steps) - 1) if streak[0].casefold() == mv["name"].casefold() else 0
    return power * steps[n] * k, power * steps[-1] * k


def shown_power(mv: dict, side: str, streak: tuple[str, int] | None, *, curled: bool = False
                ) -> tuple[int, dict] | None:
    """(power to send to the calc, keys for the row), or None when no rule applies. `streak` is the user's
    (last move, landed uses in a row), None when unknown; `curled` = the user has Defense Curl up.
    Foe chain: the next step (the top one when the streak is unknown) and `grows_to` = the top step's POWER,
    which the caller replaces with that power's maxPct. Foe x2 group: the doubled power. Ours: base power and
    `grows` in words."""
    eff, power = mv.get("effect_name", ""), mv.get("power") or 0
    steps, cond = CHAIN.get(eff), DOUBLES.get(eff)
    if not power or not (steps or cond):
        return None
    if side != "foe":
        return power, {"grows": f"x{'/x'.join(map(str, steps[1:]))} on each use in a row" if steps else f"x2 {cond}"}
    if cond:
        return power * 2, {"power_assumed": f"x2: {cond}"}
    nxt, top = chain_power(mv, streak, curled=curled)
    why = "how many times in a row it has hit is unknown" if streak is None else "its next use in a row"
    return nxt, {"power_assumed": f"x{nxt // power}: {why}", "grows_to": top}
