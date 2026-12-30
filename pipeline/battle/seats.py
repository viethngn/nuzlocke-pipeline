"""Seats, battle formats and move-target rules for double battles (pure: no emulator, no RAM).

Constants and rules are from pokeemerald-expansion 1.9.3:
include/constants/battle.h (B_POSITION_*, BATTLE_TYPE_*, MOVE_TARGET_*) and
src/battle_controller_player.c (HandleInputChooseMove, HandleInputChooseTarget). On 1.15.2 on a move's target is its
enum MoveTarget name (mechanics.target_of; move_targets kind "enum") and the same functions take it by name, by
exp1152 src/battle_controller_player.c (the same in hns).
"""

from pipeline.battle.mechanics import _grounded, _n, target_of
from pipeline.battle.screen import BATTLE_TYPE_DOUBLE
from pipeline.rom.tables import UNREAD_TARGET

# index = battler id = B_POSITION_* (include/constants/battle.h)
POSITIONS = ("left", "foe_left", "right", "foe_right")
BATTLER: dict[str, int] = {name: i for i, name in enumerate(POSITIONS)}

# include/constants/battle.h, expansion/1.9.3
BATTLE_TYPE_MULTI = 1 << 6
BATTLE_TYPE_TWO_OPPONENTS = 1 << 15
BATTLE_TYPE_INGAME_PARTNER = 1 << 22

PARTNER_SLOTS = (3, 4, 5)      # in team order, whatever ours leave empty; the open party menu interleaves them with ours
MENU_PARTNER_ROWS = (1, 4, 5)  # there (party_menu.c TrySwitchInPokemon, a multi battle)

# include/constants/battle.h, expansion/1.9.3. ALL_BATTLERS is ((1 << 8) | MOVE_TARGET_USER) there.
MOVE_TARGET = {
    "selected": 0, "depends": 1, "user_or_selected": 2, "random": 4, "both": 8, "user": 16,
    "foes_and_ally": 32, "opponents_field": 64, "ally": 128, "all_battlers": 256 | 16,
}
# profile.mechanics.move_targets kinds that MOVE_TARGET reads: pret pokeemerald include/battle.h:46-53 has the same
# seven bits (no ALLY, no ALL_BATTLERS)
MOVE_TARGET_KINDS = ("expansion", "vanilla", "enum")
_T = MOVE_TARGET
_ALL_BIT = 256
_USER_OR_ALLY = _T["user"] | _T["ally"]  # e.g. Acupressure: its own picker case in 1.9.3
_SPREAD_BITS = _T["both"] | _T["foes_and_ally"]
# 1.15.2 HandleInputChooseMove: CanSelectBattler's no-picker targets, isUserOrAlly, the B_SHOW_TARGETS screens
_E_NO_PICKER = {"TARGET_RANDOM", "TARGET_BOTH", "TARGET_DEPENDS", "TARGET_FOES_AND_ALLY", "TARGET_OPPONENTS_FIELD",
                "TARGET_USER", "TARGET_ALLY", "TARGET_USER_OR_ALLY", "TARGET_USER_AND_ALLY"}
_E_USER_OR_ALLY = {"TARGET_USER", "TARGET_USER_OR_ALLY", "TARGET_USER_AND_ALLY"}
_E_FIELD = {"TARGET_ALL_BATTLERS", "TARGET_FIELD"}
_E_SPREAD = {"TARGET_BOTH", "TARGET_FOES_AND_ALLY"}                      # include/battle.h IsSpreadMove
_E_SHOW = _E_SPREAD | {"TARGET_OPPONENTS_FIELD", "TARGET_USER_AND_ALLY"}


def battle_format(flags: int | None) -> str | None:
    if flags is None:
        return None
    if flags & BATTLE_TYPE_INGAME_PARTNER:
        return "partner"
    return "double" if flags & BATTLE_TYPE_DOUBLE else "single"


def partner_slots(fmt: str | None, party, ledger=None, order: str = "team") -> set[int]:
    """The indexes of `party` that hold the partner's Pokémon. In team order: those whose `slot` (Mon.slot, else the index:
    with fewer than three of ours the list has no gap where the slots do) is in PARTNER_SLOTS, less what the run ledger
    owns. `order` "menu" (GameState.party_order): any slot can be the partner's, so only the ledger tells; without
    one none is named."""
    if fmt != "partner" or (order == "menu" and ledger is None):
        return set()
    return {i for i, m in enumerate(party) if hasattr(m, "personality")
            and (order == "menu" or getattr(m, "slot", i) in PARTNER_SLOTS)
            and (ledger is None or ledger.key(m) not in ledger.party_mons)}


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


def spread(t) -> bool:
    """`t` (target_of) is a spread move: both foes, or foes and ally."""
    return t in _E_SPREAD if isinstance(t, str) else bool(t & _SPREAD_BITS)


def move_target(move, mon, field: dict | None) -> int | str | None:
    """The MOVE_TARGET bits (1.15.2 on: the MoveTarget name) the game uses for `mon`'s `move` (a tables Move): 1.9.3
    src/battle_util.c GetBattlerMoveTargetType, which HandleInputChooseMove calls. None when it hangs on a fact not read.

    - Curse by a non-Ghost (any of its three types): user.
    - EFFECT_EXPANDING_FORCE with the user grounded in Psychic Terrain (IsBattlerTerrainAffected): both. The
      semi-invulnerable exception is left out: a battler choosing a move is not mid Fly/Dig. Unknown when the field
      (terrain, Gravity) is not read.
    - EFFECT_TERA_STARSTORM by SPECIES_TERAPAGOS_STELLAR: both. The ROM's species name does not tell the forms apart,
      so a Terapagos using it is unknown.
    - 1.15.2 (exp1152 src/battle_util.c:9545): Curse and Tera Starstorm as above; EFFECT_TERRAIN_BOOST with its
      argument's hitsBothFoes on its terrain (CanBattlerHitBothFoesInTerrain): both.
      shortcut: the argument (which terrain, hitsBothFoes) is not read, so such a move under any terrain, or with the
      field unread, is unknown; read MoveInfo.argument.terrainBoost to name Expanding Force.
    """
    t = target_of(move)
    if t == UNREAD_TARGET:
        return None
    if isinstance(t, str):
        if _n(move.name) == "curse" and "Ghost" not in mon.types:
            return "TARGET_USER"
        if move.effect_name == "EFFECT_TERRAIN_BOOST" and (not (field or {}).get("known") or (field or {}).get("terrain")):
            return None
        if move.effect_name == "EFFECT_TERA_STARSTORM" and _n(mon.name).startswith("terapagos"):
            return None
        return t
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


def screen_for(bits: int | str, user: int, alive: set[int]) -> str | None:
    """The screen A on this move opens, per 1.9.3 HandleInputChooseMove (double battle, B_SHOW_TARGETS on); a name per
    1.15.2's (B_SHOW_TARGETS TRUE: hns include/config/battle.h:337), where only a user-or-ally move skips the picker
    with one other battler left.

    shortcut: 0 PP (picker skipped) is not modelled, callers refuse 0-PP moves before this.
    """
    if bits == UNREAD_TARGET:
        return "unread"       # matches no discovered screen
    if isinstance(bits, str):
        screen = None if bits in _E_NO_PICKER else "picker"
        if bits == "TARGET_USER_OR_ALLY" and user ^ 2 in alive:
            screen = "picker"
        if bits in _E_USER_OR_ALLY and len(alive - {user}) <= 1:
            screen = None
        return "show_field" if bits in _E_FIELD else "show_targets" if bits in _E_SHOW else screen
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


def reachable(bits: int | str, user: int, alive: set[int]) -> set[int]:
    """Battlers the picker cursor can stop on (1.9.3 HandleInputChooseTarget; 1.15.2's: TARGET_OPPONENT stops on foes
    only, nothing adds the user). shortcut: CanTargetBattler's Heal Block (Pollen Puff) and Dynamax are not read."""
    if bits in (_USER_OR_ALLY, "TARGET_USER_OR_ALLY"):
        return {user, user ^ 2}
    out = {b for b in alive if b != user}
    if isinstance(bits, str):
        return set(_foes(user, out)) if bits == "TARGET_OPPONENT" else out
    if bits & _T["user_or_selected"]:
        out.add(user)
    return out


def hits(bits: int | str, user: int, alive: set[int]) -> list[int]:
    """Battlers a move that opens no picker hits now."""
    if isinstance(bits, str):
        return _hits_enum(bits, user, alive)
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


def _hits_enum(t: str, user: int, alive: set[int]) -> list[int]:
    """`hits` for a 1.15.2 target name: the battlers its show-targets screen marks (HandleInputChooseMove), else the
    user or ally (GetBattleMoveTarget)."""
    if t in _E_FIELD:
        return sorted(alive)
    if t in ("TARGET_BOTH", "TARGET_OPPONENTS_FIELD", "TARGET_RANDOM"):
        return _foes(user, alive)
    if t == "TARGET_FOES_AND_ALLY":
        return sorted(alive - {user})
    if t == "TARGET_USER_AND_ALLY":
        return sorted({user, user ^ 2} & alive | {user})
    if t in ("TARGET_USER", "TARGET_USER_OR_ALLY"):   # user-or-ally with the ally gone
        return [user]
    if t == "TARGET_ALLY":
        return [user ^ 2] if user ^ 2 in alive else []
    others = sorted(alive - {user})
    return others if len(others) == 1 else _foes(user, alive)   # depends: the game picks at run time
