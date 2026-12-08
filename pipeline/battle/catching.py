"""Poke Ball modifiers and catch chance (pure functions), as pokeemerald-expansion 1.9.3 `Cmd_handleballthrow` (1.15.2
on, its ComputeCaptureOdds: catch_odds_115).

`ball_modifier(ball, ctx, gen)` is the ball multiplier; `gen` stands for the `B_*_BALL_MODIFIER` configs (the
expansion default is GEN_LATEST; Seaglass's own config is not public, so the ROM's `gen` rule is assumed for all;
1.15.2 on, `ball_gens` gives each ball its own config).
Heavy Ball changes the species catch RATE instead (`catch_rate_adjust`). `catch_chance` is the game's integer maths:
    odds = (rate * ball% / 100) * (3*maxHP - 2*HP) / (3*maxHP), x2 sleep/freeze, x1.5 poison/burn/paralysis/frostbite;
    odds > 254 is a sure catch, else 4 shake checks each passing when Random() < 1048560 / Sqrt(Sqrt(16711680 / odds)),
so the chance is about odds/255. No level term. Critical capture (B_CRITICAL_CAPTURE, on by default) is left out:
it never fires with 47 or fewer species caught and otherwise adds at most about 1 to 7 points (more with the
Catching Charm), so the chance shown can be slightly low.
"""
from __future__ import annotations

import bisect
import re
from math import isqrt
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
    fishing: bool = False          # Lure Ball counts fishing only (Dive Ball: either)
    family_caught: bool = False    # the game checks this species' Pokédex caught flag, not the family
    target_weight: float | None = None          # kg; None = unknown (Heavy Ball then changes nothing)
    # optional facts the spec list leaves out; unknown means the ball is treated as not triggering
    target_base_speed: int | None = None
    moon_stone_line: bool = False
    opposite_gender_same_species: bool = False
    target_asleep: bool = False
    ultra_beast: bool = False
    badges: int | None = None      # badges owned (1.15.2's missing-badge malus); None = unread
    unknown: set = field(default_factory=set)   # names of the fields above the caller could not read


def _n(name: str) -> str:
    return re.sub(r"[^a-z]", "", (name or "").lower().replace("é", "e"))


def _types(ctx: CatchContext) -> set:
    return {str(t).lower() for t in ctx.target_types}


def _timer(ctx: CatchContext, gen: int) -> float:
    # the game's battleTurnCounter is 0 on the first turn; ctx.turn is 1 there
    return min(400, 100 + (ctx.turn - 1) * (30 if gen >= 5 else 10)) / 100


def _nest(ctx: CatchContext, gen: int) -> float:
    lvl = ctx.target_level
    if gen >= 6:
        return (410 - lvl * 10) / 100 if lvl < 30 else 1.0
    if gen >= 5:
        return (410 - lvl * 10) / 100 if lvl < 31 else 1.0
    return max(100, 400 - lvl * 10) / 100 if lvl < 31 else 1.0      # the game: <= 90 becomes 100


def _level(ctx: CatchContext, gen: int) -> float:
    p, t = ctx.player_level, max(1, ctx.target_level)
    if p >= 4 * t:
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
    "safariball": lambda c, g: 1.5 if g <= 7 else 1.0,
    "sportball": lambda c, g: 1.5 if g <= 7 else 1.0,
    "netball": lambda c, g: (3.5 if g >= 7 else 3.0) if _types(c) & {"bug", "water"} else 1.0,
    "duskball": lambda c, g: (3.0 if g >= 7 else 3.5) if (c.is_night or c.in_cave) else 1.0,
    "quickball": lambda c, g: (5.0 if g >= 5 else 4.0) if c.turn <= 1 else 1.0,
    "timerball": lambda c, g: _timer(c, g),
    "repeatball": lambda c, g: (3.5 if g >= 7 else 3.0) if c.family_caught else 1.0,
    "nestball": lambda c, g: _nest(c, g),
    "diveball": lambda c, g: 3.5 if (c.surfing_or_fishing or c.fishing) else 1.0,
    "levelball": lambda c, g: _level(c, g),
    "lureball": lambda c, g: (4.0 if g >= 8 else 5.0 if g >= 7 else 3.0) if c.fishing else 1.0,
    "moonball": lambda c, g: 4.0 if c.moon_stone_line else 1.0,
    "fastball": lambda c, g: 4.0 if (c.target_base_speed or 0) >= 100 else 1.0,
    "loveball": lambda c, g: 8.0 if c.opposite_gender_same_species else 1.0,
    "dreamball": lambda c, g: 4.0 if (g >= 8 and c.target_asleep) else 1.0,
    "beastball": lambda c, g: 0.1,
}


# ball -> the context fields its bonus depends on that a caller may not know, and what each field is (row notes)
_NEEDS = {"duskball": ("is_night", "in_cave"), "diveball": ("surfing_or_fishing",), "lureball": ("fishing",),
          "repeatball": ("family_caught",), "heavyball": ("target_weight",), "beastball": ("ultra_beast",),
          "moonball": ("moon_stone_line",), "fastball": ("target_base_speed",)}
_WHAT = {"is_night": "time of day and cave not read", "in_cave": "time of day and cave not read",
         "surfing_or_fishing": "how the battle started (fishing, surfing) unknown",
         "fishing": "how the battle started (fishing, surfing) unknown",
         "family_caught": "this species' Pokédex caught flag not read", "target_weight": "the foe's weight not read",
         "ultra_beast": "Ultra Beast or not is not read", "moon_stone_line": "Moon Stone evolution unknown",
         "target_base_speed": "the foe's base Speed unknown"}


def unknown_note(ball: str, ctx: CatchContext) -> str | None:
    """'bonus not counted: ...' when `ball`'s bonus depends on a field in `ctx.unknown`, else None."""
    what = dict.fromkeys(_WHAT[k] for k in _NEEDS.get(_n(ball), ()) if k in ctx.unknown)
    return "bonus not counted: " + "; ".join(what) if what else None


def ball_modifier(ball: str, ctx: CatchContext, gen: int) -> float:
    """Multiplier on the catch value for `ball`; 1.0 for balls without a catch effect (Heal, Luxury, Friend,
    Heavy, Cherish, Park, unknown names)."""
    n = _n(ball)
    if ctx.ultra_beast and n != "masterball":       # every ball but the Beast Ball is x0.1 on an Ultra Beast
        return 5.0 if n == "beastball" else 0.1
    f = _BALLS.get(n)
    return float(f(ctx, gen)) if f else 1.0


def catch_rate_adjust(ball: str, rate: int, ctx: CatchContext, gen: int) -> int:
    """Species catch rate after the ball: only Heavy Ball changes it (weight tiers, minimum 1)."""
    if _n(ball) != "heavyball" or ctx.target_weight is None:
        return rate
    if gen >= 7:
        cuts, deltas = (100.0, 200.0, 300.0), (-20, 0, 20, 30)
    elif gen >= 4:
        cuts, deltas = (204.8, 307.2, 409.6), (-20, 20, 30, 40)
    else:
        cuts, deltas = (102.4, 204.8, 307.2, 409.6), (-20, 0, 20, 30, 40)
    delta = deltas[bisect.bisect_right(cuts, ctx.target_weight)]
    if rate < 21 and delta == -20:
        return 1
    return (rate + delta) & 0xFF          # the game's catchRate is a u8


def status_bonus(status) -> float:
    s = (status or "none").lower()
    if s in ("slp", "sleep", "frz", "freeze", "frozen"):
        return 2.0
    if s in ("psn", "poison", "tox", "toxic", "brn", "burn", "par", "paralysis", "frb", "frostbite"):
        return 1.5
    return 1.0


# 1.15.2 ComputeCaptureOdds' sBadgeLevel (exp1152 and hns src/battle_script_commands.c:10862): under
# B_MISSING_BADGE_CATCH_MALUS GEN_9 each level past the next missing badge's costs x0.8; 8 badges or more, none
BADGE_LEVELS = (25, 30, 35, 40, 45, 50, 55, 60, 100)


def catch_odds_115(catch_rate: int, max_hp: int, hp: int, status, modifier: float, cfg: dict, level: int,
                   player_level: int, badges: int | None) -> int:
    """1.15.2 ComputeCaptureOdds (hns src/battle_script_commands.c:10874-10933): HP first, then the ball, then the
    B_MISSING_BADGE_CATCH_MALUS, B_LOW_LEVEL_CATCH_BONUS and B_INCAPACITATED_CATCH_BONUS terms of `cfg` (their gens).
    `badges` None counts as none: the lowest odds."""
    odds = (max_hp * 3 - max(1, hp) * 2) * max(1, catch_rate) // (3 * max_hp) * round(modifier * 100) // 100
    n, malus, low = min(badges or 0, 8), cfg.get("B_MISSING_BADGE_CATCH_MALUS"), cfg.get("B_LOW_LEVEL_CATCH_BONUS", 0)
    if malus == 8 and n < 8 and player_level < level:
        odds = odds * 410 // 4096
    if malus == 9 and n < 8:
        for cap in BADGE_LEVELS[n:]:
            if level <= cap:
                break
            odds = odds * 4 // 5
    if low == 8 and level <= 20:
        odds = odds * (30 - level) // 10
    elif low >= 9 and level <= 13:
        odds = odds * (36 - level * 2) // 10
    bonus = status_bonus(status)
    if bonus == 2.0:
        odds = odds * 25 // 10 if cfg.get("B_INCAPACITATED_CATCH_BONUS", 0) >= 5 else odds * 2
    elif bonus == 1.5:
        odds = odds * 15 // 10
    return odds


def catch_chance(catch_rate: int, max_hp: int, hp: int, status, modifier: float, cfg: dict | None = None,
                 level: int = 1, player_level: int = 1, badges: int | None = None) -> float:
    """Chance the ball catches: the game's integer odds and four shake checks (no critical capture). `cfg`: the ROM's
    catch configs (rules catch_configs, 1.15.2 on): catch_odds_115 with the target's `level`, the active Pokemon's
    `player_level` and the `badges` count; None: 1.9.3's odds."""
    if modifier >= MASTER:
        return 1.0
    if max_hp <= 0:
        return 0.0
    if cfg is not None:
        odds = catch_odds_115(catch_rate, max_hp, hp, status, modifier, cfg, level, player_level, badges)
    else:
        odds = (catch_rate * round(modifier * 100) // 100) * (max_hp * 3 - max(1, hp) * 2) // (3 * max_hp)
        bonus = status_bonus(status)
        if bonus == 2.0:
            odds *= 2
        elif bonus == 1.5:
            odds = odds * 15 // 10
    if odds > 254:
        return 1.0
    if odds <= 0:
        return 0.0                         # the game would divide by zero; no catch is the safe reading
    shake = 1048560 // isqrt(isqrt(16711680 // odds))     # Random() is 0..65535, a shake passes below this
    return (min(shake, 65536) / 65536) ** 4


def catch_options(balls, *, catch_rate: int, max_hp: int, hp: int, status, ctx: CatchContext, gen: int,
                  ball_gens: dict | None = None, catch_configs: dict | None = None) -> list:
    """`[{ball, count, chance}]` for `balls` = [(name, count)] (the bag's ball pocket). `ball_gens` ({ball: gen}, the
    ROM's own B_*_BALL_MODIFIER configs, rules_for) overrides `gen` per ball; `catch_configs` (rules_for, 1.15.2 on)
    takes the 1.15.2 odds (catch_chance)."""
    out = []
    unread = (catch_configs or {}).get("B_MISSING_BADGE_CATCH_MALUS") in (8, 9) and ctx.badges is None
    for name, count in balls:
        g = (ball_gens or {}).get(_n(name), gen)
        rate = catch_rate_adjust(name, catch_rate, ctx, g)
        p = catch_chance(rate, max_hp, hp, status, ball_modifier(name, ctx, g), catch_configs, ctx.target_level,
                         ctx.player_level, ctx.badges)
        out.append({"ball": name, "count": count, "chance": p if p <= 0 or p >= 1 else min(max(round(p, 3), 0.001), 0.999)})   # only exact 0 / 1 show as 0 / 1
        note = "; ".join(x for x in (unknown_note(name, ctx), unread and
                                     "badge count unread: shown with no badges (the lowest chance)") if x)
        if note:
            out[-1]["note"] = note
    return out
