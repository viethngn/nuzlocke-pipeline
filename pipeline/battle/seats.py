"""Seats, battle formats and move-target rules for double battles (pure: no emulator, no RAM).

Constants and rules are from pokeemerald-expansion 1.9.3:
include/constants/battle.h (B_POSITION_*, BATTLE_TYPE_*, MOVE_TARGET_*) and
src/battle_controller_player.c (HandleInputChooseMove, HandleInputChooseTarget).
"""

from pipeline.battle.mechanics import _grounded, _n
from pipeline.battle.screen import BATTLE_TYPE_DOUBLE

# index = battler id = B_POSITION_* (include/constants/battle.h)
POSITIONS = ("left", "foe_left", "right", "foe_right")
BATTLER: dict[str, int] = {name: i for i, name in enumerate(POSITIONS)}

# include/constants/battle.h, expansion/1.9.3
BATTLE_TYPE_MULTI = 1 << 6
BATTLE_TYPE_TWO_OPPONENTS = 1 << 15
BATTLE_TYPE_INGAME_PARTNER = 1 << 22

PARTNER_SLOTS = (3, 4, 5)
PARTNER_BATTLES_SUPPORTED = False

# include/constants/battle.h, expansion/1.9.3. ALL_BATTLERS is ((1 << 8) | MOVE_TARGET_USER) there.
MOVE_TARGET = {
    "selected": 0, "depends": 1, "user_or_selected": 2, "random": 4, "both": 8, "user": 16,
    "foes_and_ally": 32, "opponents_field": 64, "ally": 128, "all_battlers": 256 | 16,
}
# profile.mechanics.move_targets kinds that MOVE_TARGET reads: pret pokeemerald include/battle.h:46-53 has the same
# seven bits (no ALLY, no ALL_BATTLERS)
MOVE_TARGET_KINDS = ("expansion", "vanilla")
_T = MOVE_TARGET
_ALL_BIT = 256
_USER_OR_ALLY = _T["user"] | _T["ally"]  # e.g. Acupressure: its own picker case in 1.9.3


def battle_format(flags: int | None) -> str | None:
    if flags is None:
        return None
    if flags & BATTLE_TYPE_INGAME_PARTNER:
        return "partner"
    return "double" if flags & BATTLE_TYPE_DOUBLE else "single"


def seat(battler: int, fmt: str) -> str:
    if battler & 1:
        return "foe"
    return "partner" if battler == 2 and fmt == "partner" else "you"


def you_battlers(fmt: str) -> tuple[int, ...]:
    return (0, 2) if fmt == "double" else (0,)


def can_back_out(fmt: str, left_alive: bool) -> bool:
    """B on the right battler's action menu cancels the left order: double battle with the left present only."""
    return fmt == "double" and left_alive


def target_battler(target: str, user: int) -> int:
    return {"foe_left": 1, "foe_right": 3, "ally": user ^ 2, "self": user}[target]


def target_name(battler: int, user: int) -> str:
    if battler == user:
        return "self"
    if battler == user ^ 2:
        return "ally"
    return POSITIONS[battler]


def _foes(user: int, alive: set[int]) -> list[int]:
    return sorted(b for b in alive if (b ^ user) & 1)


def move_target(move, mon, field: dict | None) -> int | None:
    """The MOVE_TARGET bits the game uses for `mon`'s `move` (a tables Move): 1.9.3 src/battle_util.c
    GetBattlerMoveTargetType, which HandleInputChooseMove calls. None when it hangs on a fact not read.

    - Curse by a non-Ghost (any of its three types): user.
    - EFFECT_EXPANDING_FORCE with the user grounded in Psychic Terrain (IsBattlerTerrainAffected): both. The
      semi-invulnerable exception is left out: a battler choosing a move is not mid Fly/Dig. Unknown when the field
      (terrain, Gravity) is not read.
    - EFFECT_TERA_STARSTORM by SPECIES_TERAPAGOS_STELLAR: both. The ROM's species name does not tell the forms apart,
      so a Terapagos using it is unknown.
    """
    if _n(move.name) == "curse" and "Ghost" not in mon.types:
        return MOVE_TARGET["user"]
    if move.effect_name == "EFFECT_EXPANDING_FORCE":
        f = field or {}
        if not f.get("known"):
            return None
        if "psychic" in _n(f.get("terrain")) and _grounded(mon, f):
            return MOVE_TARGET["both"]
    if move.effect_name == "EFFECT_TERA_STARSTORM" and _n(mon.name).startswith("terapagos"):
        return None
    return move.target


def screen_for(bits: int, user: int, alive: set[int]) -> str | None:
    """The screen A on this move opens, per 1.9.3 HandleInputChooseMove (double battle, B_SHOW_TARGETS on).

    shortcut: 0 PP (picker skipped) is not modelled, callers refuse 0-PP moves before this.
    """
    screen = None
    if not bits & (_T["random"] | _T["both"] | _T["depends"] | _T["foes_and_ally"]
                   | _T["opponents_field"] | _T["user"] | _T["ally"]):
        screen = "picker"
    if bits == _USER_OR_ALLY and user ^ 2 in alive:
        screen = "picker"
    if not bits & (_T["user"] | _T["user_or_selected"]) and len(alive - {user}) <= 1:
        screen = None
    # Runs after the alive-count skip in 1.9.3, so these screens open even with one other battler left.
    # 256 alone is accepted as all_battlers too (the real value also carries the user bit).
    if bits & _ALL_BIT:
        screen = "show_field"
    elif bits & (_T["opponents_field"] | _T["both"] | _T["foes_and_ally"]):
        screen = "show_targets"
    return screen


def reachable(bits: int, user: int, alive: set[int]) -> set[int]:
    """Battlers the picker cursor can stop on (1.9.3 HandleInputChooseTarget)."""
    if bits == _USER_OR_ALLY:
        return {user, user ^ 2}
    out = {b for b in alive if b != user}
    if bits & _T["user_or_selected"]:
        out.add(user)
    return out


def hits(bits: int, user: int, alive: set[int]) -> list[int]:
    """Battlers a move that opens no picker hits now."""
    if bits & _ALL_BIT:
        return sorted(alive)
    if bits & (_T["both"] | _T["opponents_field"] | _T["random"]):
        return _foes(user, alive)
    if bits & _T["foes_and_ally"]:
        return sorted(alive - {user})
    if bits & _T["user"]:  # user, and user-or-ally with the ally gone
        return [user]
    if bits & _T["ally"]:
        return [user ^ 2] if user ^ 2 in alive else []
    others = sorted(alive - {user})
    if len(others) == 1:
        return others
    return _foes(user, alive)  # depends: the game picks at run time, among the foes
