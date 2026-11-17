"""Poke Ball modifiers and catch chance (pure functions; Gen 3 to Gen 9 values, keyed by the ROM's mechanics gen).

`ball_modifier(ball, ctx, gen)` is the multiplier on the catch value `a`; Heavy Ball changes the species
catch RATE instead (`catch_rate_adjust`). `catch_chance` is the Gen 5+ four-shake formula,
    a = (3*maxHP - 2*HP) * rate * ball / (3*maxHP) * status,   b = 65536 / (255/a)^0.1875,   P = (b/65536)^4,
with a >= 255 a sure catch. Critical capture (Gen 5+) is left out, so a first throw can be slightly better
than shown. The Gen 3/4 shake check gives the same per-shake odds; Gen 7+'s low-level bonus is an
optional extra (`low_level_bonus`). Values follow the published per-generation tables.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

MASTER = 255.0          # a >= 255 is a sure catch, whatever the rate


@dataclass
class CatchContext:
    target_types: list = field(default_factory=list)
    target_level: int = 1
    player_level: int = 1          # level of the active party Pokemon (Level Ball)
    turn: int = 1                  # 1 on the first turn of the battle
    is_night: bool = False
    in_cave: bool = False
    surfing_or_fishing: bool = False
    family_caught: bool = False
    target_weight: float | None = None          # kg; None = unknown (Heavy Ball then changes nothing)
    # optional facts the spec list leaves out; unknown means the ball is treated as not triggering
    target_base_speed: int | None = None
    moon_stone_line: bool = False
    opposite_gender_same_species: bool = False
    target_asleep: bool = False
    ultra_beast: bool = False


def _n(name: str) -> str:
    return re.sub(r"[^a-z]", "", (name or "").lower().replace("é", "e"))


def _types(ctx: CatchContext) -> set:
    return {str(t).lower() for t in ctx.target_types}


def _timer(ctx: CatchContext, gen: int) -> float:
    if gen <= 4:
        return min(4.0, (ctx.turn + 10) / 10)
    return min(4.0, 1 + ctx.turn * 1229 / 4096)


def _nest(ctx: CatchContext, gen: int) -> float:
    lvl = ctx.target_level
    if gen <= 4:
        return max(1.0, (40 - lvl) / 10) if lvl <= 29 else 1.0
    return max(1.0, (41 - lvl) / 10) if lvl <= 30 else 1.0


def _level(ctx: CatchContext, gen: int) -> float:
    p, t = ctx.player_level, max(1, ctx.target_level)
    if p > 4 * t:
        return 8.0
    if p > 2 * t:
        return 4.0
    if p > t:
        return 2.0
    return 1.0


# ball name (normalised) -> f(ctx, gen) -> multiplier
_BALLS = {
    "pokeball": lambda c, g: 1.0,
    "greatball": lambda c, g: 1.5,
    "ultraball": lambda c, g: 2.0,
    "masterball": lambda c, g: MASTER,
    "premierball": lambda c, g: 1.0,
    "safariball": lambda c, g: 1.5,
    "sportball": lambda c, g: 1.5,
    "netball": lambda c, g: (3.5 if g >= 7 else 3.0) if _types(c) & {"bug", "water"} else 1.0,
    "duskball": lambda c, g: (3.0 if g >= 8 else 3.5) if (c.is_night or c.in_cave) else 1.0,
    "quickball": lambda c, g: (5.0 if g >= 8 else 4.0) if c.turn <= 1 else 1.0,
    "timerball": lambda c, g: _timer(c, g),
    "repeatball": lambda c, g: (3.5 if g >= 7 else 3.0) if c.family_caught else 1.0,
    "nestball": lambda c, g: _nest(c, g),
    "diveball": lambda c, g: 3.5 if c.surfing_or_fishing else 1.0,
    "levelball": lambda c, g: _level(c, g),
    "lureball": lambda c, g: (4.0 if g >= 7 else 3.0) if c.surfing_or_fishing else 1.0,
    "moonball": lambda c, g: 4.0 if c.moon_stone_line else 1.0,
    "fastball": lambda c, g: 4.0 if (c.target_base_speed or 0) >= 100 else 1.0,
    "loveball": lambda c, g: 8.0 if c.opposite_gender_same_species else 1.0,
    "dreamball": lambda c, g: 4.0 if (g >= 8 and c.target_asleep) else 1.0,
    "beastball": lambda c, g: (5.0 if c.ultra_beast else 0.1) if g >= 7 else 1.0,
}


def ball_modifier(ball: str, ctx: CatchContext, gen: int) -> float:
    """Multiplier on the catch value for `ball`; 1.0 for balls without a catch effect (Heal, Luxury, Friend,
    Heavy, Cherish, Park, unknown names)."""
    f = _BALLS.get(_n(ball))
    return float(f(ctx, gen)) if f else 1.0


def catch_rate_adjust(ball: str, rate: int, ctx: CatchContext, gen: int) -> int:
    """Species catch rate after the ball: only Heavy Ball changes it (weight tiers, minimum 1)."""
    if _n(ball) != "heavyball" or ctx.target_weight is None:
        return rate
    w = ctx.target_weight
    cuts = (100.0, 200.0, 300.0) if gen >= 7 else (204.8, 307.2, 409.6)
    delta = -20 if w < cuts[0] else 0 if w < cuts[1] else 20 if w < cuts[2] else 30
    return max(1, rate + delta)


def status_bonus(status) -> float:
    s = (status or "none").lower()
    if s in ("slp", "sleep", "frz", "freeze", "frozen"):
        return 2.0
    if s in ("psn", "poison", "tox", "toxic", "brn", "burn", "par", "paralysis"):
        return 1.5
    return 1.0


def low_level_bonus(level: int, gen: int) -> float:
    """Gen 7+: a target of level 20 or lower is easier (max(1, (30 - level) / 10))."""
    return max(1.0, (30 - level) / 10) if gen >= 7 and level <= 20 else 1.0


def catch_chance(catch_rate: int, max_hp: int, hp: int, status, modifier: float, *,
                 level_bonus: float = 1.0) -> float:
    """Chance the ball catches (four shake checks; no critical capture). 1.0 when `a` reaches 255."""
    if max_hp <= 0:
        return 0.0
    a = (3 * max_hp - 2 * max(1, hp)) * catch_rate * modifier / (3 * max_hp) * status_bonus(status) * level_bonus
    if a >= 255:
        return 1.0
    if a <= 0:
        return 0.0
    b = 65536 / (255 / a) ** 0.1875
    return (b / 65536) ** 4


def catch_options(balls, *, catch_rate: int, max_hp: int, hp: int, status, ctx: CatchContext, gen: int) -> list:
    """`[{ball, count, chance}]` for `balls` = [(name, count)] (the bag's ball pocket)."""
    out = []
    low = low_level_bonus(ctx.target_level, gen)
    for name, count in balls:
        rate = catch_rate_adjust(name, catch_rate, ctx, gen)
        p = catch_chance(rate, max_hp, hp, status, ball_modifier(name, ctx, gen), level_bonus=low)
        out.append({"ball": name, "count": count, "chance": round(p, 3)})
    return out
