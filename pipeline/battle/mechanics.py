"""Pure battle rules: turn order, accuracy, chance to act, status-move checks.

No RAM, no emulator, no damage calc. Gen-dependent numbers live in GEN_RULES; `rules_for(profile)`
picks the table for a ROM (gen plus overrides).

Move shape: every function takes a move as either a `pipeline.rom.tables.Move` or a dict like the
ones in `BattleMon.moves` ({name, type, category, power, accuracy, ...}). Dicts may also carry
`priority`, `effect_name`, `flags` (set of names) and `secondary` when the caller enriches them
from RomTables; missing keys default to "none" (priority 0, no flags, no effect). `norm_move`
converts either shape (type/category may be ids or names).
"""

from __future__ import annotations

import functools
import re
from copy import copy
from types import SimpleNamespace

from pipeline.rom.engine import load_engine_data
from pipeline.rom.tables import TYPE_NAMES, UNREAD_TARGET, from_layout

CATEGORY_NAMES = {0: "physical", 1: "special", 2: "status"}
# MOVE_EFFECT_* name -> words; the ids come from the engine's data file (engine.ENGINE: FREEZE is 4, FROSTBITE 7;
# Seaglass ROM: Ice Beam/Blizzard/Ice Punch carry 4)
_ID: dict[str, int] = load_engine_data("move_effect_ids")["ids"]
_STAT_WORDS = (("ATK", "Attack"), ("DEF", "Defense"), ("SPD", "Speed"), ("SP_ATK", "Sp. Atk"), ("SP_DEF", "Sp. Def"),
               ("ACC", "Accuracy"), ("EVS", "Evasion"))
_STAT_NAMES = {**{f"MOVE_EFFECT_{a}_{d}": f"{w} {sign}" for d, sign in (("PLUS_1", "+1"), ("MINUS_1", "-1"),
                                                                       ("PLUS_2", "+2"), ("MINUS_2", "-2"))
                  for a, w in _STAT_WORDS},
               "MOVE_EFFECT_ALL_STATS_UP": "all stats +1", "MOVE_EFFECT_ATK_DEF_DOWN": "Attack -1, Defense -1",
               "MOVE_EFFECT_DEF_SPDEF_DOWN": "Defense -1, Sp. Def -1",
               "MOVE_EFFECT_V_CREATE": "Defense -1, Sp. Def -1, Speed -1"}     # BattleScript_VCreateStatLoss
_WORDS: dict[str, str] = {
    "MOVE_EFFECT_SLEEP": "sleep", "MOVE_EFFECT_POISON": "poison", "MOVE_EFFECT_BURN": "burn",
    "MOVE_EFFECT_FREEZE": "freeze", "MOVE_EFFECT_PARALYSIS": "paralysis", "MOVE_EFFECT_TOXIC": "toxic",
    "MOVE_EFFECT_FROSTBITE": "frostbite", "MOVE_EFFECT_CONFUSION": "confusion", "MOVE_EFFECT_FLINCH": "flinch",
    "MOVE_EFFECT_TRI_ATTACK": "burn, freeze or paralysis", "MOVE_EFFECT_UPROAR": "uproar",
    "MOVE_EFFECT_PAYDAY": "scatters coins", "MOVE_EFFECT_CHARGING": "charging", "MOVE_EFFECT_WRAP": "trap (binding)",
    "MOVE_EFFECT_REMOVE_ARG_TYPE": "removes the user's type", "MOVE_EFFECT_RECHARGE": "must recharge",
    "MOVE_EFFECT_RAGE": "rage", "MOVE_EFFECT_STEAL_ITEM": "steals the item",
    "MOVE_EFFECT_PREVENT_ESCAPE": "prevents escape", "MOVE_EFFECT_NIGHTMARE": "nightmare",
    "MOVE_EFFECT_RAPID_SPIN": "rapid spin", "MOVE_EFFECT_REMOVE_STATUS": "cures the target's status",
    "MOVE_EFFECT_SCALE_SHOT": "Scale Shot stat change", "MOVE_EFFECT_THRASH": "thrash (locked in, then confused)",
    "MOVE_EFFECT_KNOCK_OFF": "knocks off the item", "MOVE_EFFECT_CLEAR_SMOG": "clears stat changes",
    "MOVE_EFFECT_SMACK_DOWN": "grounds the target", "MOVE_EFFECT_FLAME_BURST": "Flame Burst splash",
    "MOVE_EFFECT_FEINT": "breaks protection", "MOVE_EFFECT_SPECTRAL_THIEF": "steals stat raises",
    "MOVE_EFFECT_HAPPY_HOUR": "happy hour", "MOVE_EFFECT_CORE_ENFORCER": "suppresses the ability (Core Enforcer)",
    "MOVE_EFFECT_THROAT_CHOP": "no sound moves (Throat Chop)", "MOVE_EFFECT_INCINERATE": "burns the berry or gem",
    "MOVE_EFFECT_BUG_BITE": "eats the berry", "MOVE_EFFECT_RECOIL_HP_25": "recoil 1/4 of max HP",
    "MOVE_EFFECT_TRAP_BOTH": "traps both", "MOVE_EFFECT_ROUND": "round",
    "MOVE_EFFECT_STOCKPILE_WORE_OFF": "stockpile wears off", "MOVE_EFFECT_DIRE_CLAW": "poison, paralysis or sleep",
    "MOVE_EFFECT_STEALTH_ROCK": "sets Stealth Rock", "MOVE_EFFECT_SPIKES": "sets Spikes",
    "MOVE_EFFECT_SYRUP_BOMB": "Syrup Bomb speed drop", "MOVE_EFFECT_FLORAL_HEALING": "floral healing",
    "MOVE_EFFECT_SECRET_POWER": "Secret Power effect", "MOVE_EFFECT_PSYCHIC_NOISE": "blocks healing (Psychic Noise)",
    "MOVE_EFFECT_TERA_BLAST": "Tera Blast stat drop", **_STAT_NAMES}
MOVE_EFFECT_NAMES = {_ID[n]: w for n, w in _WORDS.items()}
_STAT_EFFECTS = {_ID[n]: w for n, w in _STAT_NAMES.items()}
# FLINCH, CONFUSION and the status ids are the same on every engine with files (1.15.2 keeps 1-9 fixed: "Explicit
# numbers until frostbite", exp1152 include/constants/battle.h); the names above are read per engine (effect_names)
_FLINCH, _CONFUSION = _ID["MOVE_EFFECT_FLINCH"], _ID["MOVE_EFFECT_CONFUSION"]
# secondary MOVE_EFFECT id -> primary status kind it applies (None = not a primary status)
_SEC_STATUS = {_ID[f"MOVE_EFFECT_{n}"]: k for n, k in (("SLEEP", "slp"), ("POISON", "psn"), ("BURN", "brn"),
                                                       ("FREEZE", "frz"), ("PARALYSIS", "par"), ("TOXIC", "tox"),
                                                       ("FROSTBITE", "frb"))}
_STATUS_WORD = {"slp": "asleep", "psn": "poisoned", "tox": "badly poisoned", "brn": "burned",
                "par": "paralyzed", "frz": "frozen", "frb": "frostbitten"}

# Expansion EFFECT_* names (verified against expansion_1_9_3_move_effects.json) we model.
_STATS = {"ATTACK": "atk", "DEFENSE": "def", "SPEED": "spe", "SPECIAL_ATTACK": "spa",
          "SPECIAL_DEFENSE": "spd", "ACCURACY": "acc", "EVASION": "eva"}
EFFECT_MAP: dict[str, tuple] = {
    "EFFECT_SLEEP": ("status", "slp"), "EFFECT_YAWN": ("status", "slp"),
    "EFFECT_PARALYZE": ("status", "par"), "EFFECT_POISON": ("status", "psn"),
    "EFFECT_TOXIC": ("status", "tox"), "EFFECT_WILL_O_WISP": ("status", "brn"),
    "EFFECT_CONFUSE": ("confuse",), "EFFECT_ATTRACT": ("attract",), "EFFECT_LEECH_SEED": ("seed",),
}
# B_WEATHER_* bit -> FieldTracker weather name, of gBattleWeather (expansion 1.9.x; fog bits 14-15 have no name).
# profile.mechanics["weather_bits"] ({"bit": name}) overrides it.
# shortcut: quoted from the expansion headers, not in the repo; the fix round 1 live check (Task 13) confirms it.
WEATHER_BITS = {0: "rain", 1: "rain", 2: "rain", 3: "heavy_rain", 4: "sand", 5: "sand", 6: "sun", 7: "sun",
                8: "harsh_sun", 9: "hail", 10: "hail", 11: "strong_winds", 12: "snow", 13: "snow"}
# BATTLE_WEATHER_* bits by engine where they differ from WEATHER_BITS: 1.15.2 renumbered them (exp1152 and hns
# include/constants/battle.h:425-459: rain 0, primal rain 1, downpour 2, sun 3, primal sun 4, sand 5, hail 6, snow 7,
# fog 8 (no name), strong winds 9)
ENGINE_WEATHER_BITS = {"pokeemerald-expansion 1.15.2": {0: "rain", 1: "heavy_rain", 2: "rain", 3: "sun", 4: "harsh_sun",
                                                        5: "sand", 6: "hail", 7: "snow", 9: "strong_winds"}}


def weather_bits(profile=None) -> dict:
    """The engine's gBattleWeather bit -> name (WEATHER_BITS unless ENGINE_WEATHER_BITS has the profile's engine)."""
    return ENGINE_WEATHER_BITS.get((getattr(profile, "mechanics", None) or {}).get("engine"), WEATHER_BITS)


def effect_names(profile=None) -> tuple[dict, dict]:
    """(MOVE_EFFECT id -> words, the stat-change ids) by the profile's engine data; the module tables (engine.ENGINE)
    for no profile, 1.9.3 and vanilla (tables.from_layout). A name the engine lacks is left out."""
    if not from_layout(profile):
        return MOVE_EFFECT_NAMES, _STAT_EFFECTS
    return _effect_names_of(*_engine_key(profile))


def _engine_key(profile) -> tuple:
    return (getattr(profile, "rom_id", None), getattr(profile, "layout", None),
            (getattr(profile, "mechanics", None) or {}).get("engine"))


# shortcut: cached per (ROM, layout, engine) for the life of the process (rules_for runs on every battle read); a
# re-extracted engine_patch.json needs a restart, as the reader's badge flags
@functools.cache
def _engine_data(name: str, rom_id, layout, engine) -> dict:
    return load_engine_data(name, SimpleNamespace(rom_id=rom_id, layout=layout,
                                                  mechanics={"engine": engine} if engine else {}))


@functools.cache
def _effect_names_of(rom_id, layout, engine) -> tuple[dict, dict]:
    ids = _engine_data("move_effect_ids", rom_id, layout, engine)["ids"]
    return ({ids[n]: w for n, w in _WORDS.items() if n in ids}, {ids[n]: w for n, w in _STAT_NAMES.items() if n in ids})


# MOVE_TARGET_* bits (expansion 1.9.3) of moves aimed at a Pokemon: selected (0), depends, random, both, foes_and_ally
_AT_TARGET = 1 | 4 | 8 | 32
# 1.15.2 on, enum MoveTarget by name (exp1152 include/constants/battle.h:726-741): the same moves, plus SMART (Dragon
# Darts) and OPPONENT (Me First), which aim at a foe
_AT_TARGET_NAMES = {"TARGET_SELECTED", "TARGET_SMART", "TARGET_DEPENDS", "TARGET_OPPONENT", "TARGET_RANDOM",
                    "TARGET_BOTH", "TARGET_FOES_AND_ALLY"}


def target_of(m):
    """A move's target as the play side reads it: its MoveTarget enum name on 1.15.2 on (`Move.target_name`), else the
    MOVE_TARGET bits (`target`). `m` is a tables Move or a move dict."""
    g = m.get if isinstance(m, dict) else (lambda k, d=None: getattr(m, k, d))
    return g("target_name") or g("target", 0) or 0


def _off_target(t) -> bool:
    """`t` (target_of) aims at no Pokemon: its user, a side or the field. An unread target counts as aimed (the safe
    side: it can miss a hidden target)."""
    if isinstance(t, str):
        return t not in _AT_TARGET_NAMES and t != UNREAD_TARGET
    return bool(t and not t & _AT_TARGET)
for _k, _s in _STATS.items():
    EFFECT_MAP[f"EFFECT_{_k}_DOWN"] = ("drop", _s, 1)
    EFFECT_MAP[f"EFFECT_{_k}_DOWN_2"] = ("drop", _s, 2)

# Stat-stage changes on the user, by effect (expansion 1.9.3 battle scripts). Where the game's raise depends on a fact
# not checked here (sun for Growth, Plus/Minus, Grass type, a held Berry) the larger raise is
# listed: the foe's worst case. Left out: Acupressure (a random stat), Psych Up and the swaps (copied stages), and
# moves that raise only an ally or the target (Aromatic Mist, Coaching, Decorate, Swagger, Flatter).
_ALL5 = ("atk", "def", "spa", "spd", "spe")
SETUP_STAGES: dict[str, dict[str, int]] = {
    **{f"EFFECT_{k}_UP": {s: 1} for k, s in _STATS.items()},
    **{f"EFFECT_{k}_UP_2": {s: 2} for k, s in _STATS.items()},
    "EFFECT_DEFENSE_UP_3": {"def": 3}, "EFFECT_SPECIAL_ATTACK_UP_3": {"spa": 3},
    "EFFECT_DRAGON_DANCE": {"atk": 1, "spe": 1}, "EFFECT_BULK_UP": {"atk": 1, "def": 1},
    "EFFECT_CALM_MIND": {"spa": 1, "spd": 1}, "EFFECT_QUIVER_DANCE": {"spa": 1, "spd": 1, "spe": 1},
    "EFFECT_COIL": {"atk": 1, "def": 1, "acc": 1}, "EFFECT_SHIFT_GEAR": {"atk": 1, "spe": 2},
    "EFFECT_SHELL_SMASH": {"atk": 2, "spa": 2, "spe": 2, "def": -1, "spd": -1},
    "EFFECT_BELLY_DRUM": {"atk": 12},           # sets Attack to +6 (raised() ignores Contrary/Simple for it)
    "EFFECT_GROWTH": {"atk": 2, "spa": 2},      # +1 each, +2 in sun
    "EFFECT_ATTACK_SPATK_UP": {"atk": 1, "spa": 1}, "EFFECT_ATTACK_ACCURACY_UP": {"atk": 1, "acc": 1},
    "EFFECT_ATTACK_UP_USER_ALLY": {"atk": 1}, "EFFECT_COSMIC_POWER": {"def": 1, "spd": 1},
    "EFFECT_DEFENSE_CURL": {"def": 1}, "EFFECT_STOCKPILE": {"def": 1, "spd": 1}, "EFFECT_CHARGE": {"spd": 1},
    "EFFECT_AUTOTOMIZE": {"spe": 2}, "EFFECT_MINIMIZE": {"eva": 2}, "EFFECT_TAKE_HEART": {"spa": 1, "spd": 1},
    "EFFECT_STUFF_CHEEKS": {"def": 2}, "EFFECT_TIDY_UP": {"atk": 1, "spe": 1},
    "EFFECT_VICTORY_DANCE": {"atk": 1, "def": 1, "spe": 1}, "EFFECT_FILLET_AWAY": {"atk": 2, "spa": 2, "spe": 2},
    "EFFECT_CLANGOROUS_SOUL": dict.fromkeys(_ALL5, 1), "EFFECT_NO_RETREAT": dict.fromkeys(_ALL5, 1),
    "EFFECT_EXTREME_EVOBOOST": dict.fromkeys(_ALL5, 2), "EFFECT_GEOMANCY": {"spa": 2, "spd": 2, "spe": 2},
    "EFFECT_CURSE": {"atk": 1, "def": 1, "spe": -1},      # not a Ghost user's: setup_stages(types=)
    "EFFECT_ROTOTILLER": {"atk": 1, "spa": 1}, "EFFECT_FLOWER_SHIELD": {"def": 1},
    "EFFECT_GEAR_UP": {"atk": 1, "spa": 1}, "EFFECT_MAGNETIC_FLUX": {"def": 1, "spd": 1},
}
EFFECT_MAP.update({e: ("raise", st) for e, st in SETUP_STAGES.items()})
# Gen 3 differs from the table above (pret battle_scripts_1.s / battle_script_commands.c): Minimize is +1 evasion;
# Stockpile and Charge change no stat (None).
SETUP_STAGES_GEN3: dict[str, dict[str, int] | None] = {
    "EFFECT_MINIMIZE": {"eva": 1}, "EFFECT_STOCKPILE": None, "EFFECT_CHARGE": None}


def ghost_curse(effect: str | None, types) -> bool:
    """Curse by a user of `types` (its current ones) is the Ghost's: it pays HP and curses its target, no stat changes."""
    return effect == "EFFECT_CURSE" and "Ghost" in types


def setup_stages(gen: int = 9, types=()) -> dict[str, dict[str, int]]:
    """SETUP_STAGES as the mechanics generation `gen` plays it for a user of `types` (a Ghost's Curse raises nothing)."""
    table = SETUP_STAGES if gen > 3 else {e: st for e, st in {**SETUP_STAGES, **SETUP_STAGES_GEN3}.items() if st}
    return {e: st for e, st in table.items() if not ghost_curse(e, types)} if "Ghost" in types else table


# A raise with no fixed stage, as a foe's worst case for us: (stages, what is assumed). Not in SETUP_STAGES: our own
# use of it is not described as these raises.
FOE_WORST_RAISE = {"EFFECT_ACUPRESSURE": ({"atk": 2, "spa": 2, "spe": 2},
                                          "one random stat +2: shown as +2 Attack, Sp. Atk and Speed together "
                                          "(overstates)")}


def raised(boosts: dict, effect: str, ability: str, gen: int = 9) -> dict:
    """`boosts` after the user's `effect` (SETUP_STAGES or FOE_WORST_RAISE), clamped to +-6: Contrary inverts, Simple
    doubles. Belly Drum sets +6 whatever the ability (the foe's worst case: the game's Contrary handling differs by
    version); a FOE_WORST_RAISE under Contrary lowers one random stat, so no change is its worst case."""
    ab = _n(ability or "")
    k = 1 if effect == "EFFECT_BELLY_DRUM" else -1 if ab == "contrary" else 2 if ab == "simple" else 1
    stages = setup_stages(gen).get(effect) or FOE_WORST_RAISE[effect][0]
    if effect in FOE_WORST_RAISE:
        k = max(k, 0)
    out = dict(boosts)
    for s, n in stages.items():
        out[s] = max(-6, min(6, out.get(s, 0) + n * k))
    return out


def _gen_rules(g: int) -> dict:
    return {
        "gen": g,
        "para_speed": 0.25 if g <= 6 else 0.5,
        "full_para": 0.25,
        "confusion_self_hit": 0.5 if g <= 6 else 1 / 3,
        "sleep_turns": (2, 5) if g <= 4 else (1, 3),
        "freeze_thaw": 0.2,
        "infatuation": 0.5,
        "crit_stage_chances": ([1 / 16, 1 / 8, 1 / 4, 1 / 3, 1 / 2] if g <= 5 else
                               [1 / 16, 1 / 8, 1 / 2, 1, 1] if g == 6 else
                               [1 / 24, 1 / 8, 1 / 2, 1, 1]),
        "crit_mult": 2.0 if g <= 5 else 1.5,
        "paralyze_electric_immune": g >= 6,
        "powder_grass_immune": g >= 6,
        "prankster_dark_immune": g >= 7,
        "toxic_poison_user_never_misses": g >= 6,
        "burn_halves_facade": g <= 5,
        "gale_wings_needs_full_hp": g >= 7,
        "illuminate_ignores_eva": g >= 9,
        "teleport_switches": g >= 8,          # expansion B_TELEPORT_BEHAVIOR: the player's Teleport is a Baton Pass
        # crash on a miss (High Jump Kick): Gen 5+ half the user's max HP; Gen 3-4 half the damage it would have dealt
        # (the Gen 5 change to the crash rule of High Jump Kick and Jump Kick; Gen 4 also caps it at half the target's
        # max HP, which this ignores: the larger figure is shown)
        "crash_half_max_hp": g >= 5,
        "ghost_escapes": g >= 6,               # expansion B_GHOSTS_ESCAPE: a Ghost flees any wild battle, never trapped
        "shadow_tag_escapes_shadow_tag": g >= 4,   # expansion B_SHADOW_TAG_ESCAPE
        "leaf_guard_stops_rest": g >= 5,       # expansion B_LEAF_GUARD_PREVENTS_REST
    }


GEN_RULES: dict[int, dict] = {g: _gen_rules(g) for g in range(3, 10)}
# rule -> the B_* config that sets it (exp1152 include/config/battle.h; each threshold above is the one the 1.15.2 code
# tests, e.g. src/battle_util.c:7477 B_CRIT_MULTIPLIER >= GEN_6, src/battle_main.c:4994 B_PARALYSIS_SPEED >= GEN_7)
GEN_CONFIGS = {"crit_stage_chances": "B_CRIT_CHANCE", "crit_mult": "B_CRIT_MULTIPLIER", "para_speed": "B_PARALYSIS_SPEED",
               "confusion_self_hit": "B_CONFUSION_SELF_DMG_CHANCE", "burn_halves_facade": "B_BURN_FACADE_DMG",
               "ghost_escapes": "B_GHOSTS_ESCAPE", "paralyze_electric_immune": "B_PARALYZE_ELECTRIC",
               "powder_grass_immune": "B_POWDER_GRASS", "prankster_dark_immune": "B_PRANKSTER_DARK_TYPES",
               "crash_half_max_hp": "B_RECOIL_IF_MISS_DMG", "toxic_poison_user_never_misses": "B_TOXIC_NEVER_MISS",
               "gale_wings_needs_full_hp": "B_GALE_WINGS", "shadow_tag_escapes_shadow_tag": "B_SHADOW_TAG_ESCAPE",
               "illuminate_ignores_eva": "B_ILLUMINATE_EFFECT", "teleport_switches": "B_TELEPORT_BEHAVIOR"}
# rules only an engine with battle_config data (1.15.2 on) gets: rule -> (config, its value at a gen). Elsewhere the
# consumers keep their old defaults (burn 1/16, spread x0.75), vanilla and 1.9.3 included (D-533 fix round 2)
CONFIG_RULES = {
    # burn and frostbite at end of turn: max HP / this (hns src/battle_end_turn.c:525, :550: 16 from Gen 7)
    "burn_divisor": ("B_BURN_DAMAGE", lambda g: 16 if g >= 7 else 8),
    # a doubles move hitting (2, 3 or more) targets (hns src/battle_util.c:7406-7411 GetTargetDamageModifier)
    "spread_mult": ("B_MULTIPLE_TARGETS_DMG", lambda g: (0.75, 0.75) if g >= 4 else (0.5, 1.0)),
}
# catching.py ball name -> its B_*_BALL_MODIFIER (the same thresholds in 1.15.2 Cmd_handleballthrow)
BALL_CONFIGS = {b: f"B_{b.removesuffix('ball').upper()}_BALL_MODIFIER"
                for b in ("netball", "nestball", "repeatball", "timerball", "duskball", "quickball", "lureball",
                          "heavyball", "dreamball", "sportball", "safariball")}


# the catch-odds configs catching.catch_odds_115 reads (1.15.2 ComputeCaptureOdds), as gens
CATCH_CONFIGS = ("B_INCAPACITATED_CATCH_BONUS", "B_LOW_LEVEL_CATCH_BONUS", "B_MISSING_BADGE_CATCH_MALUS")


# the Gen 3 badge boosts preview leaves out: each only makes the shown numbers err on the safe side
BADGE_BOOST_SAFE_SIDE = ("Gen 3 badge boosts to your Defense and Sp. Def (x1.1) are not modelled: the foe's damage is "
                         "shown a little high")
SPEED_BOOST_UNREAD = ("badges unread: a Gen 3 badge boost (x1.1) to your Speed would change who is first (shown as the "
                      "worse for you)")
BADGES_UNREAD = ("badges unread: your Attack, Sp. Atk and Speed may carry a Gen 3 badge boost (x1.1); the rows' "
                 "could_be_up_to include it, the order is shown as the worse for you")
# the battles with no badge boost (hns src/battle_util.c:9147, include/constants/battle.h): LINK, EREADER_TRAINER,
# RECORDED_LINK, SECRET_BASE and FRONTIER (Tower, Dome, Palace, Arena, Factory, Pike, Pyramid)
NO_BADGE_BOOST_BATTLES = 1 << 1 | 1 << 11 | 1 << 25 | 1 << 27 | 1 << 8 | 0x3F << 16


def badge_boost(profile, cfg: dict) -> dict | None:
    """B_BADGE_BOOST at GEN_3 or lower (hns src/battle_util.c:9135-9157): {"mod": the UQ4.12 x1.1 (x1.125 below
    GEN_3), "atk"/"spa"/"spe": the badge number whose flag raises the player's Attack / Sp. Atk / Speed (None:
    unread)}; None from Gen 4."""
    if cfg["configs"].get("B_BADGE_BOOST", 9) > 3:
        return None
    from pipeline.state.reader import _engine_badge_flags
    bf = list((getattr(profile, "mechanics", None) or {}).get("badge_flags") or _engine_badge_flags(profile) or [])
    flags = cfg.get("badge_boost_flags") or {}
    out = {"mod": int((1.125 if cfg["configs"]["B_BADGE_BOOST"] < 3 else 1.1) * 4096 + 0.5)}  # UQ_4_12(n)
    for stat, name in (("atk", "B_FLAG_BADGE_BOOST_ATTACK"), ("spa", "B_FLAG_BADGE_BOOST_SPATK"),
                       ("spe", "B_FLAG_BADGE_BOOST_SPEED")):
        out[stat] = bf.index(flags[name]) + 1 if flags.get(name) in bf else None    # None: which badge is unread
    return out


def crit_ratio(rules: dict) -> float:
    """This ROM's crit multiplier over the calc's own (the calc runs at rules["gen"]); 1.0 when they agree."""
    own = GEN_RULES.get(rules.get("gen"), {}).get("crit_mult")
    return rules["crit_mult"] / own if own and rules.get("crit_mult") else 1.0


def rules_for(profile) -> dict:
    """Rules table for a ROM profile (object with `.mechanics`, or the mechanics dict itself).
    No mechanics recorded -> Gen 9 with `assumed: True` so callers can say so; an engine with a battle_config data
    file (1.15.2 on) and no recorded gen -> GEN_LATEST, each GEN_CONFIGS rule at its config's gen and `ball_gens`."""
    mech = profile if isinstance(profile, dict) else getattr(profile, "mechanics", None)
    mech = mech or {}
    cfg = _engine_data("battle_config", *_engine_key(profile)) if "gen" not in mech and from_layout(profile) else None
    assumed = "gen" not in mech and cfg is None
    gen = int(mech.get("gen", cfg["gen_latest"] if cfg else 9))
    if gen not in GEN_RULES:
        raise ValueError(f"unsupported mechanics gen {gen}")
    rules = dict(GEN_RULES[gen])
    if cfg:
        cv = cfg["configs"]
        rules.update({k: GEN_RULES[cv[b]][k] for k, b in GEN_CONFIGS.items() if cv[b] in GEN_RULES})
        rules.update({k: f(cv[b]) for k, (b, f) in CONFIG_RULES.items() if cv[b] in GEN_RULES})
        rules["ball_gens"] = {ball: cv[b] for ball, b in BALL_CONFIGS.items() if cv[b] in GEN_RULES}
        rules["speed_stages_first"] = True       # effective_speed: 1.15.2 applies the stage before the ability
        # 1.15.2 only: Sweet Veil and Shields Down stop Rest (hns src/battle_script_commands.c:14940), Psych Up copies
        # Focus Energy (B_PSYCH_UP_CRIT_RATIO, GEN_LATEST by default), CanBattlerEscape has no Shed Shell
        rules["sweet_veil_stops_rest"] = rules["psych_up_copies_crit"] = rules["shed_shell_never_runs"] = True
        rules["catch_configs"] = {b: cv[b] for b in CATCH_CONFIGS}
        if (boost := badge_boost(profile, cfg)) is not None:
            rules["badge_boost"] = boost
            rules["not_modelled"] = [*rules.get("not_modelled", []), BADGE_BOOST_SAFE_SIDE]
        # a config at a gen GEN_RULES lacks (GEN_1, GEN_2): its rule stays the default gen's, reported, never guessed
        if off := sorted(b for b in (*GEN_CONFIGS.values(), *BALL_CONFIGS.values(),
                                     *(b for b, _ in CONFIG_RULES.values())) if cv[b] not in GEN_RULES):
            rules["not_modelled"] = [f"{b} GEN_{cv[b]}: rules shown are GEN_{gen}'s" for b in off]
    for k, v in (mech.get("overrides") or {}).items():
        rules[k] = v
    rules["assumed"] = assumed
    names = effect_names(None if isinstance(profile, dict) else profile)
    if names[0] is not MOVE_EFFECT_NAMES:       # an engine past ENGINE: secondary_summary names its ids
        rules["effect_names"] = names
    return rules


# -- helpers ---------------------------------------------------------------------------------

def _n(s) -> str:
    """Normalise an ability/item/move name: lowercase, no spaces, hyphens, apostrophes, dots."""
    return re.sub(r"[ \-'’.]", "", (s or "").lower())


def stage_mult(stage: int) -> float:
    s = max(-6, min(6, stage))
    return (2 + s) / 2 if s >= 0 else 2 / (2 - s)


def acc_stage_mult(stage: int) -> float:
    s = max(-6, min(6, stage))
    return (3 + s) / 3 if s >= 0 else 3 / (3 - s)


def norm_move(m) -> dict:
    """Move dataclass or BattleMon move dict -> dict with name, type (name), category
    ('physical'/'special'/'status'), power, accuracy, priority, effect, flags, secondary."""
    g = (lambda k, d=None: m.get(k, d)) if isinstance(m, dict) else (lambda k, d=None: getattr(m, k, d))
    t, c = g("type"), g("category")
    if isinstance(t, int):
        t = g("type_name") or TYPE_NAMES.get(t, "???")      # a vanilla Move names its own type (ids differ)
    if isinstance(c, int):
        c = CATEGORY_NAMES.get(c, "status")
    return {"name": g("name", "") or "", "type": t or "", "category": (c or "status").lower(),
            "power": g("power", 0) or 0, "accuracy": g("accuracy", 0) or 0,
            "priority": g("priority", 0) or 0, "effect": g("effect_name", "") or g("effect", "") or "",
            "crit_stage": g("crit_stage", 0) or 0, "target": target_of(m),
            "flags": set(g("flags") or ()), "secondary": list(g("secondary") or [])}


def _weather(field) -> str | None:
    w = _n((field or {}).get("weather") or "")
    for key, canon in (("rain", "rain"), ("sun", "sun"), ("sand", "sand"), ("hail", "hail"),
                       ("snow", "hail")):
        if key in w:
            return canon
    return None


def _ab(mon) -> str:
    """Its ability in effect: "suppressed" under Gastro Acid (the engine's GetBattlerAbility: none), "" when unread."""
    if (getattr(mon, "volatile", None) or {}).get("gastro_acid"):
        return "suppressed"
    return _n(getattr(mon, "ability", ""))


_MOLD = {"moldbreaker", "teravolt", "turboblaze"}
# moves that ignore the target's ability as Mold Breaker does (expansion 1.9.3 ignoresTargetAbility)
_IGNORES_ABILITY = {"sunsteelstrike", "moongeistbeam", "photongeyser", "searingsunrazesmash",
                    "menacingmoonrazemaelstrom", "lightthatburnsthesky"}


def breaks_abilities(user, mv: dict, target=None) -> bool | None:
    """True: the hit ignores the target's ability (Mold Breaker, Teravolt, Turboblaze, or a move such as Sunsteel
    Strike); None: the attacker's ability is unread, so it may. Gastro Acid takes the user's ability, not the move's.
    False against a `target` that holds an Ability Shield."""
    if _item(target) == "abilityshield":
        return False
    if _n(mv.get("name")) in _IGNORES_ABILITY:
        return True
    return _ab(user) in _MOLD if _ab(user) else None


def _item(mon) -> str:
    return _n(getattr(mon, "item", None) or "")


def _grounded(mon, field: dict | None = None) -> bool:
    """On the ground: Gravity, Smack Down, Ingrain and an Iron Ball ground it; Flying, Levitate, an Air
    Balloon, Magnet Rise and Telekinesis lift it; an item only while it works (IsBattlerGrounded)."""
    vol, item = getattr(mon, "volatile", None) or {}, _held(mon, mon, field)
    if (field or {}).get("gravity") or vol.get("smack_down") or vol.get("ingrain") or item == "ironball":
        return True
    return not ("Flying" in mon.types or _ab(mon) == "levitate" or item == "airballoon"
                or vol.get("magnet_rise") or vol.get("telekinesis"))


def _boost(mon, key) -> int:
    return int((mon.boosts or {}).get(key, 0))


# -- speed and turn order -----------------------------------------------------------------------

_POWER_ITEMS = {"machobrace", "powerweight", "powerbracer", "powerbelt", "powerlens",
                "powerband", "poweranklet"}


def speed_rules(rules: dict, owned: list | None, field: dict) -> tuple[dict, bool]:
    """(`rules` with `speed_boost`: the badge boost effective_speed gives our side, or None; whether its badge is
    unread). `owned`: the badge numbers, None unread. Unread: whichever is worse for us, the boost only in Trick Room."""
    if not (boost := rules.get("badge_boost")):
        return rules, False
    unread = owned is None or boost.get("spe") is None
    on = bool((field or {}).get("trick_room")) if unread else boost["spe"] in owned
    return {**rules, "speed_boost": boost["mod"] if on else None}, unread


def effective_speed(mon, side: str, field: dict, rules: dict) -> int:
    """The game's integer Speed, cut to a whole number at every step: ability, stage (1.15.2 on,
    rules["speed_stages_first"]: the stage first), our badge boost (speed_rules), held item, Tailwind, paralysis (hns and
    1.9.3 src/battle_main.c GetBattlerTotalSpeedStat, vanilla GetWhoStrikesFirst)."""
    spd, stage = mon.stats["spe"], max(-6, min(6, _boost(mon, "spe")))
    up, down = 10 + 5 * max(stage, 0), 10 - 5 * min(stage, 0)       # gStatStageRatios
    ab, item = _ab(mon), _item(mon)
    st = (mon.status or {}).get("name")
    if rules.get("speed_stages_first"):
        spd = spd * up // down
    w = _weather(field)
    terrain = _n((field or {}).get("terrain") or "")
    if (ab == "swiftswim" and w == "rain") or (ab == "chlorophyll" and w == "sun") \
            or (ab == "sandrush" and w == "sand") or (ab == "slushrush" and w == "hail") \
            or (ab == "surgesurfer" and "electric" in terrain):
        spd *= 2
    if ab == "quickfeet" and st:
        spd = spd * 150 // 100
    if ab == "slowstart":
        spd //= 2
    if not rules.get("speed_stages_first"):
        spd = spd * up // down
    if ab == "unburden" and (mon.volatile or {}).get("unburden"):
        spd *= 2
    if side == "you" and (mod := rules.get("speed_boost")):
        spd = (mod * spd + 2047) // 4096       # uq4_12_multiply_by_int_half_down
    if item == "choicescarf":
        spd = spd * 150 // 100
    elif item == "ironball" or item in _POWER_ITEMS:
        spd //= 2
    elif item == "quickpowder" and _n(mon.name) == "ditto":
        spd *= 2
    if ((field or {}).get("side") or {}).get(side, {}).get("tailwind"):
        spd *= 2
    if st == "par" and ab != "quickfeet":
        spd = int(spd * rules["para_speed"])
    return spd


def _priority(mon, mv: dict, rules: dict, field: dict | None = None) -> int:
    p, ab = mv["priority"], _ab(mon)
    if ab == "prankster" and mv["category"] == "status":
        p += 1
    if ab == "galewings" and mv["type"] == "Flying" and (
            mon.hp >= mon.max_hp or not rules["gale_wings_needs_full_hp"]):
        p += 1
    if ab == "triage" and "healing" in mv["flags"]:
        p += 3
    if (mv["effect"] == "EFFECT_GRASSY_GLIDE" or _n(mv["name"]) == "grassyglide") and "grassy" in _n((field or {}).get("terrain") or "") \
            and _grounded(mon, field):
        p += 1
    return p


def move_priority(mon, move, rules: dict, field: dict | None = None) -> int:
    """The move's priority bracket for this user: the ROM's priority plus Prankster, Gale Wings, Triage and
    Grassy Glide on Grassy Terrain."""
    return _priority(mon, norm_move(move), rules, field)


_LAST = {"stall": "Stall", "laggingtail": "Lagging Tail", "fullincense": "Full Incense"}


def _moves_last(mon) -> str | None:
    """Stall / Lagging Tail / Full Incense: last in its priority bracket (Trick Room or not)."""
    return _LAST.get(_ab(mon)) or _LAST.get(_item(mon))


def turn_order(me, my_move, foe, foe_move, field: dict, rules: dict) -> dict:
    """Who moves first. `foe_move` may be None (unknown). Returns first 'you'/'foe'/'tie'."""
    unc: list[str] = []
    mm = norm_move(my_move)
    fm = norm_move(foe_move) if foe_move is not None else None
    pm = _priority(me, mm, rules, field)
    if fm is None:
        unc.append("foe: unknown move")
        pf = 0
    else:
        pf = _priority(foe, fm, rules, field)
    if pm != pf:
        return {"first": "you" if pm > pf else "foe",
                "why": f"priority {pm:+d} vs {pf:+d}", "uncertain": unc}
    for who, mon in (("you", me), ("foe", foe)):
        ab, item = _ab(mon), _item(mon)
        for cond, label in ((item == "quickclaw", "Quick Claw (20% to move first)"),
                            (ab == "quickdraw", "Quick Draw (30% to move first)"),
                            (item == "custapberry", "Custap Berry (may move first at low HP)"),
                            (ab == "slowstart", "Slow Start (speed halved for 5 turns)"),
                            (ab == "unburden", "Unburden (speed doubles once item is gone)")):
            if cond:
                unc.append(f"{who}: {label}")
    ly, lf = _moves_last(me), _moves_last(foe)
    if bool(ly) != bool(lf):
        return {"first": "foe" if ly else "you", "why": f"same priority; {ly or lf} moves last", "uncertain": unc}
    sy = effective_speed(me, "you", field, rules)
    sf = effective_speed(foe, "foe", field, rules)
    tr = bool((field or {}).get("trick_room"))
    if sy == sf:
        return {"first": "tie", "why": f"speed tie at {sy:g}", "uncertain": unc}
    you_first = (sy < sf) if tr else (sy > sf)
    note = " (Trick Room: slower first)" if tr else ""
    return {"first": "you" if you_first else "foe",
            "why": f"same priority; speed {sy:g} vs {sf:g}{note}", "uncertain": unc}


def _quick(mon, mv: dict) -> float:
    """Chance an item or ability moves `mon` to the front of its priority bracket this turn."""
    ab, item = _ab(mon), _item(mon)
    custap = item == "custapberry" and mon.hp * (2 if ab == "gluttony" else 4) <= mon.max_hp
    return max(0.2 if item == "quickclaw" else 0.0, 0.3 if ab == "quickdraw" and mv["category"] != "status" else 0.0,
               1.0 if custap else 0.0)


def first_chance(user, user_move, user_side: str, other, other_move, field: dict, rules: dict) -> float:
    """Chance `user_move` goes before `other_move`: priority brackets (turn_order), then Stall / Lagging Tail, speed
    and Trick Room (a tie is 0.5), with Quick Claw (20%), Quick Draw (30%) and a Custap Berry at 1/4 HP of either
    side inside one bracket."""
    me, my, foe, fm = (user, user_move, other, other_move) if user_side == "you" else \
        (other, other_move, user, user_move)
    o = turn_order(me, my, foe, fm, field, rules)
    p = 0.5 if o["first"] == "tie" else float(o["first"] == user_side)
    if o["why"].startswith("priority"):
        return p
    qu, qo = _quick(user, norm_move(user_move)), _quick(other, norm_move(other_move))
    return qu * (1 - qo) + (qu * qo + (1 - qu) * (1 - qo)) * p


FIRST_TURN_ONLY = "EFFECT_FIRST_TURN_ONLY"      # Fake Out, First Impression (expansion 1.9.3)
_PRIORITY_GUARD = {"queenlymajesty": "Queenly Majesty", "dazzling": "Dazzling", "armortail": "Armor Tail"}


def priority_blocked(user, move, target, field: dict, rules: dict) -> str | None:
    """Why `user`'s priority move fails against `target` (the other side): Psychic Terrain and a grounded target,
    or Queenly Majesty / Dazzling / Armor Tail (Mold Breaker ignores them).
    shortcut: status moves are left out (the target bits are not read here: Protect and the like target the user)."""
    mv = norm_move(move)
    if mv["category"] == "status" or _priority(user, mv, rules, field) <= 0:
        return None
    if "psychic" in _n((field or {}).get("terrain") or "") and _grounded(target, field):
        return "Psychic Terrain protects a grounded target from priority moves"
    guard = _PRIORITY_GUARD.get(_ab(target))
    if guard and not breaks_abilities(user, mv, target):
        return f"{guard} blocks priority moves"
    return None


def flinch_chance(user, move, target) -> float:
    """Chance the move flinches `target` when it hits first: its own flinch chance (Fake Out 100%, Bite 30%), doubled
    by Serene Grace, none through Inner Focus, Shield Dust or a Covert Cloak (Fake Out's flinch is a secondary effect
    in expansion 1.9.3: chance 100, not 0) or under Sheer Force; else 10% from King's Rock / Razor Fang / Stench on a
    damaging move. shortcut: Serene Grace is not applied to King's Rock and Shield Dust does not stop it."""
    mv = norm_move(move)
    ua, ta = _ab(user), "" if breaks_abilities(user, mv, target) else _ab(target)
    if mv["category"] == "status" or ta == "innerfocus":
        return 0.0
    own = [s.get("chance", 0) or 100 for s in mv["secondary"] if s.get("effect") == _FLINCH and not s.get("self")]
    if own:
        if ua == "sheerforce" or ta == "shielddust" or _item(target) == "covertcloak":
            return 0.0
        return min(100, max(own) * (2 if ua == "serenegrace" else 1)) / 100
    if _item(user) in ("kingsrock", "razorfang") or ua == "stench":
        return 0.0 if ua == "sheerforce" and mv["secondary"] else 0.1
    return 0.0


# Moves that always hit a Minimized target and deal double damage to it (condition: minimize).
MINIMIZE_MOVES = {"stomp", "steamroller", "bodyslam", "dragonrush", "heavyslam", "heatcrash",
                  "flyingpress", "maliciousmoonsault", "supercellslam", "phantomforce", "shadowforce"}


# -- accuracy -----------------------------------------------------------------------------------

# MoveInfo flags that reach a semi-invulnerable target, by its state: {flag: damage multiplier} (expansion 1.9.3)
HIDDEN_REACH = {"underground": {"damages_underground": 2}, "underwater": {"damages_underwater": 2},
                "air": {"damages_airborne": 1, "damages_airborne_double": 2}}


def hidden_reach(move, state: str | None) -> int:
    """0: `move` cannot reach a target in `state`; else its damage multiplier there."""
    flags = norm_move(move)["flags"]
    return max((k for f, k in HIDDEN_REACH.get(state, {}).items() if f in flags), default=0)


def misses_hidden(attacker, defender, move, rules: dict) -> str | None:
    """The defender's semi-invulnerable state when `move`, used before it lands, misses it; None when it would hit
    (No Guard, a Poison user's Toxic, a move not aimed at it, or a ROM flag that reaches that state).
    shortcut: Sky Drop and Lock-On / Mind Reader are not modelled (a locked-on move shows a miss: the safe side for
    our rows); add them if they show up."""
    mv = norm_move(move)
    st = (defender.volatile or {}).get("semi_invulnerable")
    if (not st or "noguard" in (_ab(attacker), _ab(defender)) or _off_target(mv["target"])
            or hidden_reach(mv, st)
            or (_n(mv["name"]) == "toxic" and "Poison" in attacker.types and rules["toxic_poison_user_never_misses"])):
        return None
    return st


def hit_chance(attacker, defender, move, field: dict, rules: dict,
               moves_second: bool | None = None) -> float:
    """Probability (0..1) the move hits. `moves_second` enables Zoom Lens (None/False = off); False (it moves first)
    against a semi-invulnerable target it cannot reach is 0 (`misses_hidden`)."""
    mv = norm_move(move)
    a_ab, d_ab = _ab(attacker), _ab(defender)
    w = _weather(field)
    name = _n(mv["name"])
    acc = mv["accuracy"]
    if moves_second is False and misses_hidden(attacker, defender, move, rules):
        return 0.0
    if a_ab == "noguard" or d_ab == "noguard":
        return 1.0
    dvol = defender.volatile or {}
    if name == "toxic" and "Poison" in attacker.types and rules["toxic_poison_user_never_misses"]:
        return 1.0
    if acc == 0:
        return 1.0
    if dvol.get("telekinesis") and "OHKO" not in mv["effect"].upper():
        return 1.0                      # Telekinesis: every move but OHKO moves always hits
    if dvol.get("minimize") and name in MINIMIZE_MOVES:
        return 1.0
    if name == "blizzard" and w == "hail":
        return 1.0
    if name in ("thunder", "hurricane"):
        if w == "rain":
            return 1.0
        if w == "sun":
            acc = 50
    if d_ab == "wonderskin" and mv["category"] == "status":
        acc = min(acc, 50)
    ignore_eva = (a_ab in ("keeneye", "mindseye") or (a_ab == "illuminate" and rules["illuminate_ignores_eva"])
                  or a_ab == "unaware" or bool(dvol.get("foresight") or dvol.get("miracle_eye")))
    acc_stage = 0 if d_ab == "unaware" else _boost(attacker, "acc")
    eva_stage = 0 if ignore_eva else _boost(defender, "eva")
    p = acc / 100 * acc_stage_mult(max(-6, min(6, acc_stage - eva_stage)))
    if (field or {}).get("gravity"):
        p *= 5 / 3
    if a_ab == "compoundeyes":
        p *= 1.3
    if a_ab == "victorystar":
        p *= 1.1
    if a_ab == "hustle" and mv["category"] == "physical":
        p *= 0.8
    ai, di = _item(attacker), _item(defender)
    if ai == "widelens":
        p *= 1.1
    if ai == "zoomlens" and moves_second:
        p *= 1.2
    if di in ("brightpowder", "laxincense"):
        p *= 0.9
    if (d_ab == "sandveil" and w == "sand") or (d_ab == "snowcloak" and w == "hail"):
        p *= 0.8
    if d_ab == "tangledfeet" and (defender.volatile or {}).get("confusion_turns", 0) > 0:
        p *= 0.5
    return min(1.0, p)


# -- running from a wild battle ----------------------------------------------------------------

_TRAPS = {"cant_escape": "Mean Look or a move like it", "wrapped": "a binding move", "bound": "a binding move",
          "ingrain": "Ingrain", "sky_dropped": "Sky Drop"}      # Octolock sets cant_escape


def trapped(me, foes: list, rules: dict, field: dict | None = None, run: bool = False) -> tuple[str | None, str | None]:
    """(what holds `me` in, None when nothing known does; why that is unknown, else None), for a switch or RUN (`run`)
    (expansion 1.9.3 and 1.15.2 src/battle_util.c IsAbilityPreventingEscape, CanBattlerEscape): never a Ghost (rules);
    a living foe's Shadow Tag, its Arena Trap on a grounded `me`, its Magnet Pull on a Steel one; else a trap on it
    (`me.volatile`: Mean Look, No Retreat, binding, Ingrain, Sky Drop; Fairy Lock in `field`). A Shed Shell
    that works (`_held`) frees from the traps on it (RUN: not on 1.15.2); for a switch the game takes the raw item against
    the abilities, so one that is suppressed still frees from those (hns src/battle_main.c:4506-4518, 1.9.3 :4326). A
    trap whose value is None is unread."""
    if "Ghost" in (me.types or []) and rules.get("ghost_escapes"):
        return None, None
    ab, vol, abilities = _ab(me), me.volatile or {}, [_ab(m) for m in foes if m.hp > 0]
    gas = (field or {}).get("neutralizing_gas") or "neutralizinggas" in (ab, *abilities)
    fld = {**(field or {}), "neutralizing_gas": gas}
    # the item alone matters to `_held` here: its opponent only counts for a Berry
    shell = _held(me, me, fld) == "shedshell" and not (run and rules.get("shed_shell_never_runs"))
    if gas or _item(me) == "shedshell" and not run:     # no trapping ability works then
        abilities = []
    for fab in abilities:
        why = ("the foe's Shadow Tag" if fab == "shadowtag" and not (ab == "shadowtag" and rules.get(
                   "shadow_tag_escapes_shadow_tag")) else
               "the foe's Arena Trap (you are on the ground)" if fab == "arenatrap" and _grounded(me, field) else
               "the foe's Magnet Pull (you are Steel)" if fab == "magnetpull" and "Steel" in (me.types or []) else None)
        if why:
            return why, None
    if not shell:
        traps = {**{w: vol[k] for k, w in _TRAPS.items() if k in vol}, **(
            {"Fairy Lock": fld["fairy_lock"]} if "fairy_lock" in fld else {})}
        if why := next((f"you are trapped by {w}" for w, v in traps.items() if v), None):
            return why, None
        if unread := [w for w, v in traps.items() if v is None]:
            return None, (f"unread whether {' or '.join(dict.fromkeys(unread))} traps you (memory does not "
                          "show it, and the battle text that would is lost or names no position)")
    if not all(abilities):
        return None, "the foe's ability is unread: Shadow Tag, Arena Trap or Magnet Pull would hold you in"
    return None, None


def switch_trap(me, foes: list, rules: dict, field: dict | None = None) -> dict:
    """{"switch_blocked": why}, {"switch_unknown": why} or {} when the game lets `me` switch out (`trapped`; Smoke Ball
    and Run Away do not help)."""
    if me.hp <= 0:
        return {}
    why, unknown = trapped(me, foes, rules, field)
    return {"switch_blocked": why} if why else {"switch_unknown": unknown} if unknown else {}


def run_odds(me, foe, tries: int | None, rules: dict, field: dict | None = None) -> dict:
    """The chance that RUN works now in a wild single battle, in the engine's order (expansion 1.9.3
    src/battle_main.c IsRunningFromBattleImpossible, src/battle_util.c TryRunFromBattle, IsAbilityPreventingEscape,
    CanBattlerEscape): blocked in the game's first battle (`field["first_battle"]`); sure for a Smoke Ball, a Ghost (rules) or Run Away, whatever traps it; then blocked by the
    foe's Shadow Tag, its Arena Trap on a grounded runner, its Magnet Pull on a Steel runner, or a trap on us
    (`me.volatile`: Mean Look, binding, Ingrain, Sky Drop; Fairy Lock in `field`; a Shed Shell frees from those, not on 1.15.2; a
    trap whose value is None is unread: unknown); else odds = (our Speed x 128 / foe Speed + 30 x tries) mod 256 (a
    u8), chance odds / 256, sure when our Speed is not lower. The Speeds are the raw stats (stat stages and paralysis
    do not count). `tries`: this battle's earlier tries that reached the formula; None when unknown.
    {"chance", "tries", "next_chance"} plus `sure`, `blocked` or `unknown` (why chance is None)."""
    out: dict = {"tries": tries}
    ab, fld = _ab(me), field or {}

    def unknown(why: str) -> dict:
        return {**out, "chance": None, "next_chance": None, "unknown": why}
    if fld.get("first_battle"):      # BATTLE_TYPE_FIRST_BATTLE: checked before anything else
        return {**out, "chance": 0.0, "next_chance": 0.0, "blocked": "the game's first battle: no running"}
    if _item(me) == "smokeball":
        return {**out, "chance": 1.0, "next_chance": 1.0, "sure": "Smoke Ball"}
    if "Ghost" in (me.types or []) and rules.get("ghost_escapes"):
        return {**out, "chance": 1.0, "next_chance": 1.0, "sure": "Ghost type"}
    if ab == "runaway":
        return {**out, "chance": 1.0, "next_chance": 1.0, "sure": "Run Away"}
    why, unread = trapped(me, [foe], rules, field, run=True)
    if why:
        return {**out, "chance": 0.0, "next_chance": 0.0, "blocked": why}
    if unread:
        return unknown(unread)
    mine, theirs = me.stats["spe"], foe.stats["spe"]
    if mine >= theirs:
        return {**out, "chance": 1.0, "next_chance": 1.0}
    if tries is None:
        return unknown("this battle's earlier tries are not known (a server restart): each adds 30/256, mod 256")

    def chance(t):
        return ((mine * 128 // theirs + 30 * t) % 256) / 256
    return {**out, "chance": chance(tries), "next_chance": chance(tries + 1)}


# -- critical hits ------------------------------------------------------------------------------

def crit_chance(user, target, move, rules: dict, target_side: dict | None = None) -> float:
    """Probability of a critical hit (expansion CalcCritChanceStageArgs): Lucky Chant on the target's side
    (`target_side`) -> 0; an always-crit move, Laser Focus or Merciless on a poisoned target -> 1; else move
    crit stage + Focus Energy (+2) + Super Luck / Scope Lens / Razor Claw (+1 each) + Leek on Farfetch'd /
    Sirfetch'd or Lucky Punch on Chansey (+2). Battle Armor / Shell Armor on the target -> 0 (Mold Breaker
    ignores)."""
    mv = norm_move(move)
    if (target_side or {}).get("lucky_chant") or (
            _ab(target) in ("battlearmor", "shellarmor") and not breaks_abilities(user, mv, target)):
        return 0.0
    if "always_crit" in mv["flags"] or (user.volatile or {}).get("laser_focus") or (
            _ab(user) == "merciless" and (target.status or {}).get("name") in ("psn", "tox")):
        return 1.0
    stage = mv["crit_stage"]
    if (user.volatile or {}).get("focus_energy"):
        stage += 2
    if _ab(user) == "superluck":
        stage += 1
    item, species = _item(user), _n(getattr(user, "name", ""))
    if item in ("scopelens", "razorclaw"):
        stage += 1
    if (item in ("leek", "stick") and species in ("farfetchd", "sirfetchd")) or (
            item == "luckypunch" and species == "chansey"):
        stage += 2
    chances = rules["crit_stage_chances"]
    return chances[min(stage, len(chances) - 1)]


# -- chance to act -------------------------------------------------------------------------------

def act_chance(mon, rules: dict, move=None, cond=None, side=None) -> dict:
    """Probability the mon uses its chosen move this turn. `move` (optional) enables the
    Sleep Talk / Snore / thawing-move exceptions; `cond` and `side` give Truant's phase."""
    mv = norm_move(move) if move is not None else None
    mname = _n(mv["name"]) if mv else ""
    ab = _ab(mon)
    st = mon.status or {}
    vol = mon.volatile or {}
    p, reasons = 1.0, []
    if vol.get("recharge"):
        return {"p": 0.0, "reasons": ["recharging: can't move"]}
    if vol.get("flinched"):
        return {"p": 0.0, "reasons": ["flinched: can't move"]}
    name = st.get("name")
    if name == "slp":
        turns = st.get("sleep_turns", 0)
        step = 2 if ab == "earlybird" else 1
        if mname in ("sleeptalk", "snore"):
            reasons.append("asleep, but Sleep Talk/Snore work")
        elif turns > step:
            return {"p": 0.0, "reasons": [f"SLP: asleep ({turns} turns left)"]}
        else:
            reasons.append("SLP: wakes up this turn")
    elif name == "frz":
        if mv and ("thaws_user" in mv["flags"] or mname in ("flamewheel", "sacredfire", "scald",
                                                            "burnup", "flareblitz", "fusionflare")):
            reasons.append("FRZ: thawing move, thaws first")
        else:
            p *= rules["freeze_thaw"]
            reasons.append(f"FRZ: {1 - rules['freeze_thaw']:.0%} stays frozen")
    elif name == "par":
        p *= 1 - rules["full_para"]
        reasons.append(f"PAR: {rules['full_para']:.0%} can't move")
    if vol.get("confusion_turns", 0) > 0:
        p *= 1 - rules["confusion_self_hit"]
        reasons.append(f"confused: {rules['confusion_self_hit']:.0%} hits itself")
    if vol.get("infatuated"):
        if ab == "oblivious":
            reasons.append("infatuation ignored (Oblivious)")
        else:
            p *= 1 - rules["infatuation"]
            reasons.append(f"infatuated: {rules['infatuation']:.0%} immobilised")
    tracked = cond is not None and side is not None
    if ab == "truant" and not (vol.get("gastro_acid") or tracked and cond.has(side, "gastro_acid")):
        # shortcut: doubles (FieldState.pair) drops `acted` and `came_in`, so a Truant there stays unknown
        # (ours 0); carry them through the pair when doubles shows Truant
        last = cond.acted.get(side) if tracked else None
        came = cond.came_in.get(side) if tracked else None
        ago = cond.turn - last[0] if last else 0
        # a phase phrase this ROM may word otherwise can leave a loaf or a recharge turn unread: the worse case
        if doubt := [n for n in ("loaf", "recharge") if tracked and n in getattr(cond, "unconfirmed", ())]:
            why = f"the {' and '.join(doubt)} text{' is' if len(doubt) == 1 else 's are'} not confirmed on this ROM"
            if side == "you":
                return {"p": 0.0, "reasons": [f"Truant: phase unknown, assumed to loaf ({why})"]}
            reasons.append(f"Truant: phase unknown, assumed to act ({why})")
            return {"p": p, "reasons": reasons}
        # the foe is shown loafing only on firm evidence (a plain turn count); ours on any, the safe side
        if last and last[1] and ago == 1 and (side == "you" or last[2]):
            return {"p": 0.0, "reasons": ["Truant: loafs this turn"]}
        first = not last and came is not None and cond.turn - came == 1
        if last and (ago == 2 if last[1] else ago == 1) or first and (side == "foe" or came == 0):
            reasons.append("Truant: acts this turn, loafs next")     # a Truant acts on its first turn in
        elif first:     # unverified whether the engine toggles Truant at the end of our switch-in turn
            return {"p": 0.0, "reasons": ["Truant: phase unknown"]}
        elif side == "you":     # phase unknown: never count on our move, always on theirs
            return {"p": 0.0, "reasons": ["Truant: loafs every other turn (phase unknown, assumed to loaf)"]}
        else:
            reasons.append("Truant: loafs every other turn (phase unknown)")
    return {"p": p, "reasons": reasons}


# -- status moves --------------------------------------------------------------------------------

_STATUS_ABILITIES = {
    "slp": {"insomnia", "vitalspirit", "sweetveil", "comatose", "purifyingsalt", "shieldsdown"},
    "psn": {"immunity", "pastelveil", "comatose", "purifyingsalt", "shieldsdown"},
    "tox": {"immunity", "pastelveil", "comatose", "purifyingsalt", "shieldsdown"},
    "brn": {"waterveil", "waterbubble", "comatose", "purifyingsalt", "shieldsdown"},
    "par": {"limber", "comatose", "purifyingsalt", "shieldsdown"},
    "frz": {"magmaarmor", "comatose", "purifyingsalt", "shieldsdown"},
}


def _status_block(user, target, kind: str, mv: dict, rules: dict, field: dict | None,
                  target_side: str = "foe") -> tuple[str | None, bool]:
    """(reason the primary status `kind` can't land, uncertain) from types/abilities/field."""
    ab = _ab(target)
    ignore = breaks_abilities(user, mv, target)
    types = target.types
    if kind in ("psn", "tox") and ("Poison" in types or "Steel" in types) and _ab(user) != "corrosion":
        return f"{'/'.join(t for t in types if t in ('Poison', 'Steel'))}-type can't be poisoned", False
    if kind == "brn" and "Fire" in types:
        return "Fire-type can't be burned", False
    if kind == "par" and "Electric" in types and rules["paralyze_electric_immune"]:
        return "Electric-type can't be paralyzed", False
    if kind == "frz" and "Ice" in types:
        return "Ice-type can't be frozen", False
    if kind == "frb" and "Ice" in types:
        return "Ice-type can't be frostbitten", False
    if not ignore and ab in _STATUS_ABILITIES.get(kind, ()):
        return f"{target.ability} prevents it", False
    known = bool(field and field.get("known"))
    w = _weather(field) if field else None
    if not ignore and ab == "leafguard" and w == "sun":
        return "Leaf Guard in sun prevents it", False
    if kind == "frz" and w == "sun":
        return "can't freeze in harsh sun", False
    if field:
        if (field.get("side") or {}).get(target_side, {}).get("safeguard"):
            return "Safeguard protects it", False
        terrain = _n(field.get("terrain") or "")
        if "misty" in terrain and _grounded(target, field):
            return "Misty Terrain protects a grounded target", False
        if kind == "slp" and "electric" in terrain and _grounded(target, field):
            return "Electric Terrain keeps a grounded target awake", False
    return None, bool(field is not None and not known)


def _held(mon, opp, field: dict | None) -> str:
    """Its held item while it works: "" under Klutz, Embargo, Magic Room; a Berry also under the opponent's Unnerve.
    Neutralizing Gas (`field`) takes Klutz and Unnerve away."""
    item, vol = _item(mon), getattr(mon, "volatile", None) or {}
    off = vol.get("embargo") or (field or {}).get("magic_room") or not (field or {}).get("neutralizing_gas") and (
        _ab(mon) == "klutz" or item.endswith("berry") and _ab(opp) in (
            "unnerve", "asoneicerider", "asoneshadowrider", "asone"))
    return "" if off else item


def _stages(mon) -> str:
    return ", ".join(f"{s} {v:+d}" for s, v in (mon.boosts or {}).items() if v) or "none"


def _rest_check(user, target, f: dict, rules: dict, ally=None, others=()) -> dict:
    """Rest (hns src/battle_move_resolution.c:1196, src/battle_script_commands.c Cmd_trysetrest, :14940; 1.9.3
    BattleScript_EffectRest): what stops it, else its heal, the sleep and a berry that ends it. Doubles: `ally` the
    user's living partner, `others` the living battlers besides the two."""
    no = lambda why: {"works": False, "why": why}  # noqa: E731
    ab, st = _ab(user), user.status or {}
    naps = 1 if ab == "earlybird" else 2        # set to 3, counted down (2 a turn for Early Bird) before each move
    if ab == "comatose" or st.get("name") == "slp" and st.get("sleep_turns", 0) > (2 if ab == "earlybird" else 1):
        return no("fails: already asleep")
    if ab in ("insomnia", "vitalspirit", "purifyingsalt") or ab == "sweetveil" and rules.get("sweet_veil_stops_rest") \
            or ab == "leafguard" and _weather(f) == "sun" and rules.get("leaf_guard_stops_rest"):
        return no(f"fails: its {user.ability} prevents sleep")
    if ally is not None and _ab(ally) == "sweetveil" and rules.get("sweet_veil_stops_rest"):
        return no(f"fails: its ally's {ally.ability} prevents sleep")
    if any((m.volatile or {}).get(k) for m in (user, target, *others) for k in ("uproar_turns", "uproar")) \
            and not (ab == "soundproof" and rules.get("gen", 9) < 5):
        return no("fails: an uproar keeps everyone awake")
    terrain = _n(f.get("terrain") or "")
    if (t := next((t for t in ("electric", "misty") if t in terrain), None)) and _grounded(user, f):
        return no(f"fails: {t.title()} Terrain keeps a grounded user awake")
    berry = _held(user, target, f)
    cured = ", cures its status" if st.get("name") else ""
    full = user.hp >= user.max_hp
    why = f"heals the user fully{'' if full else f' ({user.hp} -> {user.max_hp} HP)'}{cured}" + (
        f"; its {user.item} wakes it at once and is used up: one full heal with no turn asleep"
        if berry in ("chestoberry", "lumberry") else f", then it sleeps {naps} turn{'s' * (naps > 1)}")
    if full:
        return no(f"fails at full HP, as it is now; once the user has lost HP it {why}")
    if ab == "shieldsdown" and rules.get("sweet_veil_stops_rest"):
        return {"works": "unknown", "why": f"fails in its Meteor Form (Shields Down); else {why}"}
    return {"works": True, "why": why if f.get("known") else f"probably {why} (weather/terrain not read)"}


def roost_types(types) -> list[str]:
    """The types of a Flying Pokemon until the end of the turn its Roost worked (expansion 1.9.3 and 1.15.2 GetBattlerTypes)."""
    # shortcut: B_ROOST_PURE_FLYING at its default (a pure Flying type turns Normal), read it if a hack sets it to Gen 4
    return [t for t in types if t != "Flying"] or ["Normal"]


_SUN_HEALS = {"EFFECT_MORNING_SUN", "EFFECT_SYNTHESIS", "EFFECT_MOONLIGHT"}
_HEALS = {"EFFECT_RESTORE_HP", "EFFECT_SOFTBOILED", "EFFECT_ROOST", "EFFECT_SHORE_UP", "EFFECT_SWALLOW", *_SUN_HEALS}


def _heal_check(user, target, eff: str, f: dict) -> dict:
    """A move that heals its own user (hns src/battle_script_commands.c:7401 Cmd_tryhealhalfhealth, :9482
    Cmd_recoverbasedonsunlight, :7587 Swallow; the same in 1.9.3 and vanilla): how much, and that it fails at full HP."""
    full = user.hp >= user.max_hp
    if eff == "EFFECT_SWALLOW":
        rule = "heals 1/4, 1/2 or all of its max HP after 1, 2 or 3 Stockpiles and fails with none (the count is not tracked)"
        return {"works": False, "why": f"fails at full HP, as it is now; else it {rule}"} if full else \
            {"works": "unknown", "why": rule}
    w = None if f.get("weather_suppressed") else f.get("weather")
    kind = _weather({"weather": w})
    n, part = user.max_hp // 2, "1/2"
    if eff == "EFFECT_SHORE_UP":
        if kind == "sand":
            n, part = 20 * user.max_hp // 30, "2/3, in a sandstorm,"
    elif eff in _SUN_HEALS and w and _held(user, target, f) != "utilityumbrella":
        n, part = (20 * user.max_hp // 30, "2/3, in sun,") if kind == "sun" else (user.max_hp // 4, f"1/4, in {w},")
    amount = f"heals {max(1, n)} HP ({part} of its max HP)"
    if not f.get("known") and eff in (*_SUN_HEALS, "EFFECT_SHORE_UP"):
        amount = f"probably {amount} (weather not read)"
    if full:
        return {"works": False, "why": f"fails at full HP, as it is now; once it has lost HP it {amount}"}
    why = f"{amount}: {user.hp} -> {min(user.max_hp, user.hp + max(1, n))} HP"
    if eff == "EFFECT_ROOST" and "Flying" in user.types:
        after = copy(user)
        after.types = roost_types(user.types)
        why += (f"; until the end of this turn it is {'/'.join(after.types)}, not Flying"
                + (", and on the ground" if _grounded(after, f) else "") + ", for moves that come after it")
    return {"works": True, "why": why}


_SCREEN_MOVES = {"EFFECT_LIGHT_SCREEN": ("light_screen", "special"), "EFFECT_REFLECT": ("reflect", "physical")}
OWN_CHECKS = {"EFFECT_REST", "EFFECT_FOCUS_ENERGY", "EFFECT_HAZE", "EFFECT_PSYCH_UP", *_SCREEN_MOVES, *_HEALS}


def _own_check(user, target, mv: dict, f: dict, rules: dict, target_side: str, ally=None, others=()) -> dict:
    """`status_move_check` for OWN_CHECKS: no Substitute, Magic Bounce or type of the target stops these."""
    eff = mv["effect"]
    if eff == "EFFECT_REST":
        return _rest_check(user, target, f, rules, ally, others)
    if eff in _HEALS:
        return _heal_check(user, target, eff, f)
    if eff == "EFFECT_FOCUS_ENERGY":
        if any((user.volatile or {}).get(k) for k in ("focus_energy", "dragon_cheer")):
            return {"works": False, "why": "fails: its critical-hit stage is already raised"}
        c = rules["crit_stage_chances"]
        return {"works": True, "why": f"critical-hit stage +2 until it leaves the field (a plain move's crit chance "
                                      f"{c[0]:.0%} -> {c[2]:.0%})"}
    if eff == "EFFECT_HAZE":
        return {"works": True, "why": "resets every stat stage on the field to 0 (now: the user "
                                      f"{_stages(user)}; the target {_stages(target)})"}
    if eff == "EFFECT_PSYCH_UP":
        if _ab(target) == "goodasgold" and not breaks_abilities(user, mv, target):
            return {"works": False, "why": "Good as Gold blocks status moves"}
        crit = any((m.volatile or {}).get("focus_energy") for m in (user, target)) and rules.get("psych_up_copies_crit")
        return {"works": True, "why": f"the target's stat stages replace the user's (user: {_stages(user)} -> "
                                      f"{_stages(target)})" + ("; Focus Energy is copied too" if crit else "")}
    name, cat = _SCREEN_MOVES[eff]
    side = "you" if target_side == "foe" else "foe"
    if name in ((f.get("screens_may_be_over") or {}).get(side) or ()):
        return {"works": "unknown", "why": f"fails if its side's {mv['name']} is still up: it may be over"}
    if ((f.get("side") or {}).get(side) or {}).get(name):
        return {"works": False, "why": f"fails: {mv['name']} is already up on its side"}
    why = (f"{cat} damage to its side is halved (in doubles cut by a third) for "
           f"{8 if _held(user, target, f) == 'lightclay' else 5} turns; critical hits ignore it")
    return {"works": True, "why": why if f.get("known") else f"probably works: {why} (screens not read)"}


def last_resort(user, effect_of, used: int | None) -> tuple[str | None, str | None]:
    """(why Last Resort fails now, why it may fail when `used` is unread): it needs every other move used since its
    user came in, and one at least (hns src/battle_script_commands.c:7031 CanUseLastResort, 1.9.3 :8582). `used`: the
    engine's usedMoves bits by slot; `effect_of`: a move entry -> its effect name."""
    rest = [(i, m["name"]) for i, m in enumerate(user.moves) if effect_of(m) != "EFFECT_LAST_RESORT"]
    rule = "works only once its user has used all its other moves since it came in"
    if len(user.moves) < 2:
        return "its user knows no other move", None
    if used is None:
        return None, f"{rule}: which it has used is not known"
    left = [n for i, n in rest if not used >> i & 1]
    return (f"{rule}: not yet {', '.join(left)}" if left else None), None


def status_move_check(user, target, move, field: dict, rules: dict,
                      target_side: str = "foe", chart: dict | None = None, ally=None, others=()) -> dict:
    """Would this status (or effect-only) move work? -> {"works": bool | "unknown", "why": str};
    "unknown" for an effect with no modelled check.
    `chart` (the ROM type chart) enables the move-type immunity check, applied to paralysis moves
    of Electric type only (Thunder Wave on Ground); other status moves ignore the chart in-game
    (Glare hits Ghost, Toxic on Steel is a status immunity, not a type one).
    `ally`, `others`: the user's partner and the battlers besides these two in doubles (Rest).
    `why` starts with "probably" when the field (weather/terrain/Safeguard) wasn't read."""
    mv = norm_move(move)
    spec = EFFECT_MAP.get(mv["effect"])
    if spec and spec[0] == "raise":
        spec = ("raise", st) if (st := setup_stages(rules.get("gen", 9), user.types).get(mv["effect"])) else \
            ("curse",) if ghost_curse(mv["effect"], user.types) else None
    ab = _ab(target)
    ignore = breaks_abilities(user, mv, target)
    f = field or {}
    known = bool(f.get("known"))
    no = lambda why: {"works": False, "why": why}  # noqa: E731

    if spec and spec[0] == "raise":
        if mv["effect"] == "EFFECT_BELLY_DRUM" and user.hp <= user.max_hp // 2:
            return no("needs more than half its max HP")
        now = {s: _boost(user, s) for s in spec[1]}
        after = raised(now, mv["effect"], _ab(user), rules.get("gen", 9))
        if after == now:
            return no("no stage can change: " + ", ".join(f"{s} {v:+d}" for s, v in now.items()))
        return {"works": True, "why": "raises: " + ", ".join(f"{s} {now[s]:+d} -> {after[s]:+d}" for s in now
                                                             if after[s] != now[s])}

    if mv["effect"] in OWN_CHECKS:
        return _own_check(user, target, mv, f, rules, target_side, ally, others)
    unmodelled = {"works": "unknown", "why": f"unknown: {mv['effect'] or 'its effect'} is not modelled"}
    if spec is None and _off_target(mv["target"]):
        return unmodelled    # on the user, its side or the field: the target's Substitute, abilities and type don't apply
    if "sound" not in mv["flags"] and (target.volatile or {}).get("substitute") \
            and "ignores_substitute" not in mv["flags"] and _ab(user) != "infiltrator":
        return no("blocked by Substitute")
    if not ignore and ab == "magicbounce" and mv["category"] == "status" and spec != ("curse",):
        return no("reflected by Magic Bounce")
    if not ignore and ab == "goodasgold" and mv["category"] == "status":
        return no("Good as Gold blocks status moves")
    if "powder" in mv["flags"]:
        if "Grass" in target.types and rules["powder_grass_immune"]:
            return no("Grass-type is immune to powder moves")
        if not ignore and ab == "overcoat":
            return no("Overcoat blocks powder moves")
        if _item(target) == "safetygoggles":
            return no("Safety Goggles block powder moves")
    if _ab(user) == "prankster" and mv["category"] == "status" and "Dark" in target.types \
            and rules["prankster_dark_immune"]:
        return no("Prankster status moves fail against Dark-type")
    if not ignore and ab == "soundproof" and "sound" in mv["flags"]:
        return no("Soundproof blocks sound moves")
    if chart is not None and mv["category"] == "status" and mv["effect"] == "EFFECT_PARALYZE" \
            and mv["type"] == "Electric" and type_immune(mv, target, chart):
        return no(f"{mv['type']} has no effect on {'/'.join(target.types)}")

    notes: list[str] = []
    if spec is None:
        if mv["category"] == "status":
            return unmodelled
        return {"works": True, "why": "damaging move; no status effect to check"}

    kind = spec[0]
    if kind == "seed":
        if "Grass" in target.types:
            return no("Grass-type can't be seeded")
        if (target.volatile or {}).get("leech_seed"):
            return no("already seeded")
        return {"works": True, "why": "works"}   # Safeguard, Misty Terrain and weather don't stop it
    if kind == "curse":
        if any((target.volatile or {}).get(k) for k in ("curse", "cursed")):     # tracked text, RAM
            return no("already cursed")
        cost = max(1, user.max_hp // 2)
        pays = f"the user pays half its max HP ({cost} HP" + (", which makes it faint)" if user.hp <= cost else ")")
        return {"works": True, "why": f"{pays}; " + (
            "the target is cursed, but its Magic Guard stops the damage" if ab == "magicguard" else
            "the target loses 1/4 of its max HP at the end of every turn until it switches out")}
    if kind == "status":
        s = spec[1]
        cur = (target.status or {}).get("name")
        if cur:
            return no(f"already {_STATUS_WORD.get(cur, cur)}")
        why, unsure = _status_block(user, target, s, mv, rules, f if f else None, target_side)
        if why:
            return no(why)
        if ab == "synchronize" and s in ("psn", "tox", "brn", "par"):
            notes.append("warning: Synchronize passes the status back to the user")
        unknown = not known
    elif kind == "confuse":
        if (target.volatile or {}).get("confusion_turns", 0) > 0:
            return no("already confused")
        if not ignore and ab == "owntempo":
            return no("Own Tempo prevents confusion")
        if (f.get("side") or {}).get(target_side, {}).get("safeguard"):
            return no("Safeguard protects it")
        if "misty" in _n(f.get("terrain") or "") and _grounded(target, field):
            return no("Misty Terrain protects a grounded target")
        unknown = not known
    elif kind == "attract":
        ug, tg = getattr(user, "gender", None), getattr(target, "gender", None)
        if not ug or not tg:
            return no("needs two gendered Pokemon (one is genderless)")
        if ug == tg:
            return no("needs opposite genders")
        if (target.volatile or {}).get("infatuated"):
            return no("already infatuated")
        if not ignore and ab in ("oblivious", "aromaveil"):
            return no(f"{target.ability} prevents infatuation")
        unknown = False
    else:  # drop
        stat, n = spec[1], spec[2]
        if not ignore and ab == "mirrorarmor":
            return no("Mirror Armor reflects the drop back at the user")
        if not ignore and ab in ("clearbody", "whitesmoke", "fullmetalbody"):
            return no(f"{target.ability} prevents stat drops")
        if (f.get("side") or {}).get(target_side, {}).get("mist"):
            return no("Mist prevents stat drops")
        if not ignore and ((ab == "hypercutter" and stat == "atk")
                           or (ab in ("keeneye", "illuminate") and stat == "acc")
                           or (ab == "bigpecks" and stat == "def")):
            return no(f"{target.ability} prevents that drop")
        if not ignore and ab == "contrary":
            if _boost(target, stat) >= 6:
                return no(f"Contrary: {stat} would rise but is already at +6")
            return {"works": True, "why": f"Contrary: {stat} rises instead of falling"}
        stage = _boost(target, stat)
        if stage <= -6:
            return no(f"{stat} is already at -6")
        if ab == "simple":
            notes.append("Simple doubles the drop")
        unknown = not known
        notes.append(f"{stat} {stage:+d} -> {max(-6, stage - n * (2 if ab == 'simple' else 1)):+d}")
    why = "works" + (f" ({'; '.join(notes)})" if notes else "")
    if unknown:
        why = "probably " + why + " (weather/terrain/Safeguard not read)"
    return {"works": True, "why": why}


def type_immune(move, target, chart: dict) -> bool:
    """True when the move's own type has 0x effectiveness on the target (ROM type chart)."""
    row = chart.get(norm_move(move)["type"], {})
    m = 1.0
    for t in target.types:
        m *= row.get(t, 1.0)
    return m == 0


def secondary_summary(user, target, move, rules: dict, field: dict | None = None,
                      user_first: bool | None = None, target_side: str = "foe") -> list[str]:
    """Readable secondary effects, e.g. ["10% burn"], after ability/item/status immunities."""
    mv = norm_move(move)
    ua, ta = _ab(user), "" if breaks_abilities(user, mv, target) else _ab(target)
    shielded = ta == "shielddust" or _item(target) == "covertcloak"
    names, stat_ids = rules.get("effect_names") or (MOVE_EFFECT_NAMES, _STAT_EFFECTS)
    out = []
    for s in mv["secondary"]:
        # Sheer Force drops chance effects only (Close Combat's sure drop stays); the target's shield, its own only
        if ua == "sheerforce" and s.get("chance") or shielded and not s.get("self"):
            continue
        eff, chance = s["effect"], s.get("chance", 0) or 100
        if ua == "serenegrace":
            chance = min(100, chance * 2)
        name = names.get(eff) or f"unknown effect {eff}"
        if eff in stat_ids:
            # the stat changes land on the user for a self effect
            ab = ua if s.get("self") else ta
            if ab == "contrary":
                name += " (Contrary: lowers it)" if "+" in name else " (Contrary: raises it)"
            elif ab == "simple":
                name += " (Simple: doubled)"
        if s.get("self"):
            out.append(f"{chance}% self {name}")
            continue
        if eff == _FLINCH:
            if user_first is False or ta == "innerfocus":
                continue
            out.append(f"{chance}% flinch" + ("" if user_first else " (only if you move first)"))
            continue
        kind = _SEC_STATUS.get(eff)
        if kind:
            if (target.status or {}).get("name"):
                continue
            why, _ = _status_block(user, target, kind, mv, rules, field, target_side)
            if why:
                continue
        elif eff == _CONFUSION:
            if ta == "owntempo" or (target.volatile or {}).get("confusion_turns", 0) > 0:
                continue
        out.append(f"{chance}% {name}")
    return out
