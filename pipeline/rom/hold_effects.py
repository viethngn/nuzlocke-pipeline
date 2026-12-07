"""`HOLD_EFFECT_*` values of pokeemerald-expansion 1.9.3 (include/constants/hold_effects.h).

Value -> name (without the HOLD_EFFECT_ prefix). Values 0..96 follow the vanilla/expansion order and
were checked against the Seaglass ROM item-by-item (every item's value sits on a sensible name, e.g.
Leftovers 43, Choice Band 29, Choice Scarf 67, Life Orb 78, Focus Sash 85, Rocky Helmet 122). Several
names stand for a whole group of items sharing one effect (RESIST_BERRY, PLATE, GEMS, MEGA_STONE ...).
Values with no item in Seaglass are left out; `hold_effect_name` returns "UNKNOWN_<n>" for them.
"""
from __future__ import annotations

from pipeline.rom.engine import load_engine_data

_ORDERED = (
    "NONE RESTORE_HP CURE_PAR CURE_SLP CURE_PSN CURE_BRN CURE_FRZ RESTORE_PP CURE_CONFUSION CURE_STATUS "
    "CONFUSE_SPICY CONFUSE_DRY CONFUSE_SWEET CONFUSE_BITTER CONFUSE_SOUR ATTACK_UP DEFENSE_UP SPEED_UP "
    "SP_ATTACK_UP SP_DEFENSE_UP CRITICAL_UP RANDOM_STAT_UP EVASION_UP RESTORE_STATS MACHO_BRACE EXP_SHARE "
    "QUICK_CLAW FRIENDSHIP_UP MENTAL_HERB CHOICE_BAND FLINCH BUG_POWER DOUBLE_PRIZE REPEL SOUL_DEW "
    "DEEP_SEA_TOOTH DEEP_SEA_SCALE CAN_ALWAYS_RUN PREVENT_EVOLVE FOCUS_BAND LUCKY_EGG SCOPE_LENS STEEL_POWER "
    "LEFTOVERS DRAGON_SCALE LIGHT_BALL GROUND_POWER ROCK_POWER GRASS_POWER DARK_POWER FIGHTING_POWER "
    "ELECTRIC_POWER WATER_POWER FLYING_POWER POISON_POWER ICE_POWER GHOST_POWER PSYCHIC_POWER FIRE_POWER "
    "DRAGON_POWER NORMAL_POWER UP_GRADE SHELL_BELL LUCKY_PUNCH METAL_POWDER THICK_CLUB STICK CHOICE_SCARF "
    "CHOICE_SPECS DAMP_ROCK GRIP_CLAW HEAT_ROCK ICY_ROCK LIGHT_CLAY SMOOTH_ROCK POWER_HERB BIG_ROOT "
    "EXPERT_BELT LIFE_ORB METRONOME MUSCLE_BAND WIDE_LENS WISE_GLASSES ZOOM_LENS LAGGING_TAIL FOCUS_SASH "
    "FLAME_ORB TOXIC_ORB STICKY_BARB IRON_BALL BLACK_SLUDGE DESTINY_KNOT SHED_SHELL QUICK_POWDER "
    "ADAMANT_ORB LUSTROUS_ORB GRISEOUS_ORB ENIGMA_BERRY RESIST_BERRY POWER_ITEM RESTORE_PCT_HP MICLE_BERRY "
    "CUSTAP_BERRY JABOCA_BERRY ROWAP_BERRY KEE_BERRY MARANGA_BERRY PLATE"
).split()

HOLD_EFFECTS: dict[int, str] = {i: n for i, n in enumerate(_ORDERED)}
# Later values (gaps are values no Seaglass item uses).
HOLD_EFFECTS.update({
    117: "FLOAT_STONE", 118: "EVIOLITE", 119: "ASSAULT_VEST", 120: "DRIVE", 121: "GEMS",
    122: "ROCKY_HELMET", 123: "AIR_BALLOON", 124: "RED_CARD", 125: "RING_TARGET", 126: "BINDING_BAND",
    127: "EJECT_BUTTON", 128: "ABSORB_BULB", 129: "CELL_BATTERY", 139: "FAIRY_FEATHER", 140: "MEGA_STONE",
    141: "SAFETY_GOGGLES", 142: "LUMINOUS_MOSS", 143: "SNOWBALL", 144: "WEAKNESS_POLICY", 145: "PRIMAL_ORB",
    154: "PROTECTIVE_PADS", 155: "TERRAIN_EXTENDER", 156: "SEEDS", 157: "ADRENALINE_ORB", 158: "MEMORY",
    159: "Z_CRYSTAL", 169: "UTILITY_UMBRELLA", 170: "EJECT_PACK", 171: "ROOM_SERVICE", 172: "BLUNDER_POLICY",
    173: "HEAVY_DUTY_BOOTS", 174: "THROAT_SPRAY", 175: "ABILITY_SHIELD", 176: "CLEAR_AMULET",
    177: "MIRROR_HERB", 178: "PUNCHING_GLOVE", 179: "COVERT_CLOAK", 180: "LOADED_DICE",
    181: "BOOSTER_ENERGY", 184: "BERSERK_GENE",
})
HOLD_EFFECT_IDS: dict[str, int] = {n: v for v, n in HOLD_EFFECTS.items()}


# vanilla pret pokeemerald include/constants/hold_effects.h (0..66), via data/pokeemerald_hold_effects.json
VANILLA_HOLD_EFFECTS: dict[int, str] = {v: k.removeprefix("HOLD_EFFECT_")
                                        for k, v in load_engine_data("hold_effects", "vanilla")["hold_effects"].items()}


def hold_effect_names(profile) -> dict[int, str]:
    """HOLD_EFFECT_* value -> name from the profile's engine data (1.15.2 on, with its patch)."""
    return {v: k.removeprefix("HOLD_EFFECT_")
            for k, v in load_engine_data("hold_effects", profile)["hold_effects"].items()}


def hold_effect_name(value: int, layout: str | dict | None = None) -> str:
    """`layout` "vanilla", None (1.9.3) or a `hold_effect_names` map."""
    names = layout if isinstance(layout, dict) else VANILLA_HOLD_EFFECTS if layout == "vanilla" else HOLD_EFFECTS
    return names.get(value, f"UNKNOWN_{value}")
