"""Species / move / ability / item tables and the type chart, found in the ROM by name.

Seaglass ships no symbol file, so each table is located from name strings
(see D-054 / the M3 plan, Task 2). Struct layouts come from pokeemerald-expansion
expansion/1.9.3 (`SpeciesInfo`, `MoveInfo`, `AbilityInfo`, `ItemInfo`); the MoveInfo
flag-word offsets below were confirmed against Seaglass anchor moves and differ from
the header comments (see MOVE_* constants). An expansion ROM on a later version with its own files (1.15.2,
`from_layout`) is read through its LayoutSpec and engine data instead (D-525).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import struct
from dataclasses import dataclass, field

from pipeline.names import norm_words
from pipeline.rom.charmap import REPLACEMENT, decode_text, encode_text
from pipeline.rom.engine import ENGINE, engine_data, has_engine_files, load_engine_data
from pipeline.rom.evo_methods import EVO_LEVEL, EVO_NONE
from pipeline.rom.layout import LayoutSpec, load_layout
from pipeline.rom.profile import Profile
from pipeline.world.rom_image import ROM_BASE, RomImage

EFFECTS_JSON = engine_data("move_effects")
# expansion MOVE_EFFECT_* ids by name: the vocabulary of `Move.secondary` and pipeline.battle.mechanics
_MOVE_EFFECT_IDS: dict[str, int] = json.loads(engine_data("move_effect_ids").read_text())["ids"]

# Expansion type ids -> @smogon/calc type names.
TYPE_NAMES = {
    1: "Normal", 2: "Fighting", 3: "Flying", 4: "Poison", 5: "Ground", 6: "Rock",
    7: "Bug", 8: "Ghost", 9: "Steel", 10: "???", 11: "Fire", 12: "Water", 13: "Grass",
    14: "Electric", 15: "Psychic", 16: "Ice", 17: "Dragon", 18: "Dark", 19: "Fairy",
    20: "Stellar",
}
NUM_TYPES = 21
# Vanilla (pret pokeemerald) type ids are the expansion ids minus one: Normal 0 .. Mystery 9 .. Dark 17.
VANILLA_TYPE_NAMES = {i - 1: n for i, n in TYPE_NAMES.items() if 1 <= i <= 18}
VANILLA_TYPE_MYSTERY = 9    # Gen 3 split: IS_TYPE_PHYSICAL(t) is t < TYPE_MYSTERY (pret include/battle.h:466)
# BattleMove.flags bits (vanilla_pokeemerald_facts.md, include/constants/pokemon.h:211-216); bit 1 is PROTECT_AFFECTED
VANILLA_MOVE_FLAGS = {"contact": 0, "magic_coat": 2, "snatch": 3, "mirror_move": 4, "kings_rock": 5}
# Gen 3 keeps a damaging move's side effect in its EFFECT_* id: the MOVE_EFFECT_* its battle script sets (pret
# data/battle_scripts_1.s, setmoveeffect / sMULTIHIT_EFFECT; Sky Attack, Stomp and Twister flinch, Bounce paralyses),
# by expansion name so `Move.secondary` reads as on expansion. True = MOVE_EFFECT_AFFECTS_USER. Only moves with a
# secondaryEffectChance get it (Fly and Dig share Bounce's effect with chance 0).
VANILLA_SECONDARY = {
    "EFFECT_POISON_HIT": ("POISON", False), "EFFECT_POISON_TAIL": ("POISON", False),
    "EFFECT_TWINEEDLE": ("POISON", False), "EFFECT_POISON_FANG": ("TOXIC", False),
    "EFFECT_BURN_HIT": ("BURN", False), "EFFECT_BLAZE_KICK": ("BURN", False), "EFFECT_THAW_HIT": ("BURN", False),
    "EFFECT_FREEZE_HIT": ("FREEZE", False), "EFFECT_PARALYZE_HIT": ("PARALYSIS", False),
    "EFFECT_THUNDER": ("PARALYSIS", False), "EFFECT_SEMI_INVULNERABLE": ("PARALYSIS", False),
    "EFFECT_FLINCH_HIT": ("FLINCH", False), "EFFECT_FLINCH_MINIMIZE_HIT": ("FLINCH", False),
    "EFFECT_TWISTER": ("FLINCH", False), "EFFECT_SNORE": ("FLINCH", False), "EFFECT_SKY_ATTACK": ("FLINCH", False),
    "EFFECT_CONFUSE_HIT": ("CONFUSION", False), "EFFECT_TRI_ATTACK": ("TRI_ATTACK", False),
    "EFFECT_TRAP": ("WRAP", False), "EFFECT_ATTACK_DOWN_HIT": ("ATK_MINUS_1", False),
    "EFFECT_DEFENSE_DOWN_HIT": ("DEF_MINUS_1", False), "EFFECT_SPEED_DOWN_HIT": ("SPD_MINUS_1", False),
    "EFFECT_SPECIAL_ATTACK_DOWN_HIT": ("SP_ATK_MINUS_1", False),
    "EFFECT_SPECIAL_DEFENSE_DOWN_HIT": ("SP_DEF_MINUS_1", False), "EFFECT_ACCURACY_DOWN_HIT": ("ACC_MINUS_1", False),
    "EFFECT_ATTACK_UP_HIT": ("ATK_PLUS_1", True), "EFFECT_DEFENSE_UP_HIT": ("DEF_PLUS_1", True),
    "EFFECT_ALL_STATS_UP_HIT": ("ALL_STATS_UP", True), "EFFECT_OVERHEAT": ("SP_ATK_MINUS_2", True),
    "EFFECT_RAMPAGE": ("THRASH", True), "EFFECT_UPROAR": ("UPROAR", True), "EFFECT_PAY_DAY": ("PAYDAY", False),
    "EFFECT_THIEF": ("STEAL_ITEM", False), "EFFECT_KNOCK_OFF": ("KNOCK_OFF", False),
    "EFFECT_SECRET_POWER": ("SECRET_POWER", False),
}
CATEGORIES = {0: "Physical", 1: "Special", 2: "Status"}


def type_name(tables, t, default: str | None = "???") -> str | None:
    """Type id `t`'s name by the ROM's own type ids (`RomTables.type_names`; a stand-in without them: TYPE_NAMES)."""
    return getattr(tables, "type_names", TYPE_NAMES).get(t, default)


def type_list(tables, ids) -> list[str]:
    """The named types among `ids` (in order, repeats kept), by the ROM's own type ids (`RomTables.type_names`; a
    stand-in table without them: TYPE_NAMES), leaving out ??? (expansion 10, vanilla 9) and unnamed ids."""
    names = getattr(tables, "type_names", TYPE_NAMES)
    return [names[t] for t in ids if names.get(t, "???") != "???"]

SPECIES_NAME_OFF = 0x2C      # SpeciesInfo.speciesName
SPECIES_NAME_LEN = 13
ABILITY_NAME_LEN = 17
ITEM_NAME_LEN = 44           # ItemInfo.name; pad bytes are zero
ITEM_DESC_OFF = -0x08        # ItemInfo.description ptr, relative to the NAME anchor (D-084); confirmed on Potion/Poke Ball
DESC_MAX = 400               # longest description read
POCKET_NAMES = {1: "Items", 2: "Poké Balls", 3: "TM/HM", 4: "Berries", 5: "Key Items"}
_POCKET_ENUMS = ("POCKET_ITEMS", "POCKET_POKE_BALLS", "POCKET_TM_HM", "POCKET_BERRIES", "POCKET_KEY_ITEMS")


def layout_pocket_names(pockets: dict[str, int]) -> dict[int, str]:
    """POCKET_* enum (layout item.pockets, patch merged) -> the names above; another pocket gets its enum name in
    title case (POCKET_MEDICINE -> Medicine)."""
    named = dict(zip(_POCKET_ENUMS, POCKET_NAMES.values()))
    return {v: named.get(k, k.removeprefix("POCKET_").replace("_", " ").title()) for k, v in pockets.items()}

# MoveInfo (stride is discovered; 0x38 on Seaglass). Offsets confirmed on Seaglass anchors.
MOVE_EFFECT_OFF = 0x08       # u16
MOVE_BF1_OFF = 0x0A          # u16: type:5 category:2 power:9
MOVE_BF2_OFF = 0x0C          # u16: accuracy:7 target:9
MOVE_PP_OFF = 0x0E           # u8
MOVE_W1_OFF = 0x14           # u32: priority s4 @0, strikeCount @11-14, crit @15-16, alwaysCrit @17, numAdditional @18-19, flags
MOVE_W2_OFF = 0x18           # u32: dance @0, wind @1, slicing @2, healing @3, damages* @7-10, ignoresSubstitute @13
MOVE_DESC_OFF = 0x04         # MoveInfo.description (const u8 *)
MOVE_ADDL_PTR_OFF = 0x24     # AdditionalEffect *
W1_FLAGS = {
    "always_crit": 17, "contact": 20, "ignores_protect": 21, "magic_coat": 22, "punching": 25,
    "biting": 27, "pulse": 28, "sound": 29, "ballistic": 30, "powder": 31,
}
# bits 7-10: the move still hits a target underground / underwater / in the air (Dig, Dive, Fly), the airborne one
# of bit 10 for double damage (checked on Seaglass: Earthquake, Surf, Thunder, Gust)
W2_FLAGS = {"dance": 0, "wind": 1, "slicing": 2, "healing": 3, "damages_underground": 7, "damages_underwater": 8,
            "damages_airborne": 9, "damages_airborne_double": 10, "thaws_user": 12, "ignores_substitute": 13}
# layout move flag (MoveInfo field name) -> the pipeline's flag name (W1_FLAGS / W2_FLAGS)
LAYOUT_MOVE_FLAGS = {
    "alwaysCriticalHit": "always_crit", "makesContact": "contact", "ignoresProtect": "ignores_protect",
    "magicCoatAffected": "magic_coat", "punchingMove": "punching", "bitingMove": "biting", "pulseMove": "pulse",
    "soundMove": "sound", "ballisticMove": "ballistic", "powderMove": "powder", "danceMove": "dance",
    "windMove": "wind", "slicingMove": "slicing", "healingMove": "healing", "damagesUnderground": "damages_underground",
    "damagesUnderwater": "damages_underwater", "damagesAirborne": "damages_airborne",
    "damagesAirborneDoubleDamage": "damages_airborne_double", "thawsUser": "thaws_user",
    "ignoresSubstitute": "ignores_substitute", "dampBanned": "damp_banned",
}
# 1.15.2 merged effects the play code keys on by their 1.9.3 names (preview, mechanics, hits): the 1.9.3 name from
# MoveInfo.argument (hns include/move.h:159-193, src/data/moves_info.h); any other argument keeps the 1.15.2 name
NON_VOLATILE_EFFECTS = {"MOVE_EFFECT_SLEEP": "EFFECT_SLEEP", "MOVE_EFFECT_POISON": "EFFECT_POISON",
                        "MOVE_EFFECT_TOXIC": "EFFECT_TOXIC", "MOVE_EFFECT_PARALYSIS": "EFFECT_PARALYZE",
                        "MOVE_EFFECT_BURN": "EFFECT_WILL_O_WISP"}
# reflectDamage {damagePercent:12, damageCategories:4} -> name; categories bit 0 physical, bit 1 special
REFLECT_EFFECTS = {(200, 1): "EFFECT_COUNTER", (200, 2): "EFFECT_MIRROR_COAT", (150, 3): "EFFECT_METAL_BURST"}


def play_effect(name: str, arg: int, explosion: bool, status_ids: dict) -> str:
    """A 1.15.2 effect name as the play code knows it (the 1.9.3 name it replaced), from the move's argument word."""
    if name == "EFFECT_NON_VOLATILE_STATUS":
        return NON_VOLATILE_EFFECTS.get(next((k for k, v in status_ids.items() if v == arg), ""), name)
    if name == "EFFECT_FIXED_PERCENT_DAMAGE" and arg == 50:      # Super Fang, Nature's Madness, Ruination
        return "EFFECT_SUPER_FANG"
    if name == "EFFECT_REFLECT_DAMAGE":
        return REFLECT_EFFECTS.get((arg & 0xFFF, arg >> 12 & 0xF), name)
    if name == "EFFECT_HIT" and explosion:                       # Self-Destruct, Explosion
        return "EFFECT_EXPLOSION"
    return "EFFECT_RECOIL_HP_25" if name == "EFFECT_STRUGGLE" else name


MAX_EVOLUTIONS = 128         # read cap of a 1.15.2 evolutions list (no engine max; Milcery has dozens of Alcremie forms)
ITEM_TEXT_MAX = 32           # longest item name read through ItemInfo.name (a pointer from 1.15.2 on)
# profile.rom_tables species field name -> its layout key
_LAYOUT_SPECIES_FIELDS = {"levelUpLearnset": "level_up_learnset", "teachableLearnset": "teachable_learnset"}

# gTypeEffectivenessTable at Gen 9 settings (B_UPDATED_TYPE_MATCHUPS >= GEN_6), indexed
# [attacker][defender] over type ids 0..20 (None, Normal, Fighting, Flying, Poison, Ground,
# Rock, Bug, Ghost, Steel, Mystery, Fire, Water, Grass, Electric, Psychic, Ice, Dragon, Dark,
# Fairy, Stellar). Source: pokeemerald-expansion expansion/1.9.3 src/data/types_info.h;
# the gen-switch macros take their Gen 9 values (BUG_RS 1.0, PSN_RS 0.5, PSY_RS 2.0,
# STL_RS 1.0, FIR_RS 0.5). Units are uq4_12 (stored as u32 in Seaglass).
N, H, D, Z = 0x1000, 0x0800, 0x2000, 0
GEN9_TYPE_CHART: tuple[tuple[int, ...], ...] = (
    (N, N, N, N, N, N, N, N, N, N, N, N, N, N, N, N, N, N, N, N, N),
    (N, N, N, N, N, N, H, N, Z, H, N, N, N, N, N, N, N, N, N, N, N),
    (N, D, N, H, H, N, D, H, Z, D, N, N, N, N, N, H, D, N, D, H, N),
    (N, N, D, N, N, N, H, D, N, H, N, N, N, D, H, N, N, N, N, N, N),
    (N, N, N, N, H, H, H, N, H, Z, N, N, N, D, N, N, N, N, N, D, N),
    (N, N, N, Z, D, N, D, H, N, D, N, D, N, H, D, N, N, N, N, N, N),
    (N, N, H, D, N, H, N, D, N, H, N, D, N, N, N, N, D, N, N, N, N),
    (N, N, H, H, H, N, N, N, H, H, N, H, N, D, N, D, N, N, D, H, N),
    (N, Z, N, N, N, N, N, N, D, N, N, N, N, N, N, D, N, N, H, N, N),
    (N, N, N, N, N, N, D, N, N, H, N, H, H, N, H, N, D, N, N, D, N),
    (N, N, N, N, N, N, N, N, N, N, N, N, N, N, N, N, N, N, N, N, N),
    (N, N, N, N, N, N, H, D, N, D, N, H, H, D, N, N, D, H, N, N, N),
    (N, N, N, N, N, D, D, N, N, N, N, D, H, H, N, N, N, H, N, N, N),
    (N, N, N, H, H, D, D, H, N, H, N, H, D, H, N, N, N, H, N, N, N),
    (N, N, N, D, N, Z, N, N, N, N, N, N, D, H, H, N, N, H, N, N, N),
    (N, N, D, N, D, N, N, N, N, H, N, N, N, N, N, H, N, N, Z, N, N),
    (N, N, N, D, N, D, N, N, N, H, N, H, H, D, N, N, H, D, N, N, N),
    (N, N, N, N, N, N, N, N, N, H, N, N, N, N, N, N, N, D, N, Z, N),
    (N, N, H, N, N, N, N, N, D, N, N, N, N, N, N, D, N, N, H, H, N),
    (N, N, D, N, H, N, N, N, N, H, N, H, N, N, N, N, N, D, D, N, N),
    (N, N, N, N, N, N, N, N, N, N, N, N, N, N, N, N, N, N, N, N, N),
)


class TablesError(Exception):
    pass


# -- finders ---------------------------------------------------------------------------

def _rom_bytes(rom: RomImage) -> bytes:
    return rom.bytes_at(ROM_BASE, len(rom))


def _name_variants(name: str) -> list[str]:
    out = [name]
    if name.title() != name:
        out.append(name.title())
    return out


def _occurrences(data: bytes, needle: bytes) -> list[int]:
    out, i = [], data.find(needle)
    while i >= 0:
        out.append(i)
        i = data.find(needle, i + 1)
    return out


def _string_offsets(data: bytes, name: str) -> list[int]:
    """ROM offsets of the 0xFF-terminated encoding of `name` (upper-case form first,
    then title case); an empty list when neither is present."""
    for v in _name_variants(name):
        try:
            hits = _occurrences(data, encode_text(v))
        except ValueError:
            continue
        if hits:
            return hits
    return []


def _pad_ok(data: bytes, off: int, name: str, name_len: int) -> bool:
    end = off + len(name) + 1
    if end > len(data):
        return False
    tail = data[end:off + name_len]
    return all(b in (0x00, 0xFF) for b in tail)


def find_name_table(rom: RomImage, first: str, second: str, name_len: int):
    """Table whose entries hold the name inline: (addr of first name, stride) or None."""
    data = _rom_bytes(rom)
    for variant in _name_variants(first):
        enc1 = encode_text(variant)
        # the second anchor must use the same case convention as the first
        v2 = second if variant == first else second.title()
        enc2 = encode_text(v2)
        p1s = [p for p in _occurrences(data, enc1) if _pad_ok(data, p, variant, name_len)]
        p2s = {p for p in _occurrences(data, enc2) if _pad_ok(data, p, v2, name_len)}
        for p1 in p1s:
            for stride in range(0x10, 0x201, 4):
                if p1 + stride in p2s:
                    return ROM_BASE + p1, stride
    return None


def find_pointer_table(rom: RomImage, first: str, second: str, third: str | None = None):
    """Table whose entries start with a name pointer: (addr of first entry's pointer slot,
    stride) or None. The two (or three) pointers must repeat at one stride."""
    data = _rom_bytes(rom)

    def slots(name: str) -> set[int]:
        out: set[int] = set()
        for off in _string_offsets(data, name):
            if off > 0 and data[off - 1] not in (0x00, 0xFF):
                continue                       # inside a longer string
            for q in _occurrences(data, struct.pack("<I", ROM_BASE + off)):
                if q % 4 == 0:
                    out.add(q)
        return out

    s1, s2 = slots(first), slots(second)
    s3 = slots(third) if third else None
    for q1 in sorted(s1):
        for stride in range(0x10, 0x201, 4):
            if q1 + stride in s2 and (s3 is None or q1 + 2 * stride in s3):
                return ROM_BASE + q1, stride
    return None


def find_type_chart(rom: RomImage, min_rows: int = 18):
    """Address of the 21x21 u32 type chart: the block matching the Gen 9 chart in at least
    `min_rows` of 21 rows, with Normal->Ghost = 0 and Fighting->Normal = 0x2000.
    Returns the bus address or None."""
    data = _rom_bytes(rom)
    rows = [struct.pack("<21I", *r) for r in GEN9_TYPE_CHART]
    votes: dict[int, int] = {}
    for i, row in enumerate(rows):
        if len(set(GEN9_TYPE_CHART[i])) == 1:
            continue                           # all-1.0 rows match anywhere
        for p in _occurrences(data, row):
            base = p - 84 * i
            if base >= 0:
                votes[base] = votes.get(base, 0) + 1
    best = None
    for base, v in votes.items():
        if v < 2 or base + 84 * 21 > len(data):
            continue
        matched = sum(data[base + 84 * i:base + 84 * (i + 1)] == rows[i] for i in range(21))
        if matched < min_rows:
            continue
        if struct.unpack_from("<I", data, base + 84 * 1 + 4 * 8)[0] != 0:
            continue
        if struct.unpack_from("<I", data, base + 84 * 2 + 4 * 1)[0] != 0x2000:
            continue
        if best is None or matched > best[0]:
            best = (matched, base)
    return None if best is None else ROM_BASE + best[1]


# -- records ---------------------------------------------------------------------------

@dataclass
class Species:
    id: int
    name: str
    base: dict
    types: tuple
    abilities: tuple
    catch_rate: int
    gender_ratio: int = 255


@dataclass
class Move:
    id: int
    name: str
    type: int
    category: int
    power: int
    accuracy: int
    pp: int
    effect: int = 0
    effect_name: str = ""
    priority: int = 0
    target: int = 0
    strike_count: int = 0
    crit_stage: int = 0
    flags: set = field(default_factory=set)
    secondary: list = field(default_factory=list)
    description: str = ""
    type_name: str = ""          # set where the type id is not expansion's (vanilla): mechanics.norm_move reads it
    target_name: str = ""        # 1.15.2 on: the MOVE_TARGET enum name of `target` (the layout's move.targets)


@dataclass
class Ability:
    id: int
    name: str


@dataclass
class Item:
    id: int
    name: str
    description: str = ""
    pocket: int = 0                  # 1 items, 2 balls, 3 TM/HM, 4 berries, 5 key items
    price: int = 0                   # the fields below need profile items "fields" (nuz extract finds them)
    hold_effect: int = 0
    hold_param: int = 0
    battle_usage: int = 0
    field_use: int = 0
    importance: int = 0
    fling_power: int = 0
    field_use_func: int = 0


def _display(name: str) -> str:
    return name if any("a" <= c <= "z" for c in name) else name.title()


def _load_effect_names(profile_or_layout=None) -> dict[int, str]:
    eff = load_engine_data("move_effects", profile_or_layout)["effects"]
    return {v: k for k, v in eff.items()}


def _addr(v) -> int:
    return int(v, 0) if isinstance(v, str) else int(v)


UNREAD_TARGET = "TARGET_UNREAD"     # a move target value outside the layout's MoveTarget enum (seats: unknown)


def from_layout(profile) -> bool:
    """An expansion ROM on a version with its own files past ENGINE (1.15.2): offsets from its LayoutSpec, ids from
    its engine data. ENGINE, an unrecorded engine and a version without files keep the constants here (Seaglass;
    `nuz doctor` reports a version without files)."""
    engine = (getattr(profile, "mechanics", None) or {}).get("engine") or ENGINE
    return getattr(profile, "layout", None) == "expansion" and engine != ENGINE \
        and has_engine_files(engine)


def _bf(rom: RomImage, a: int, f) -> int:
    """The layout bitfield f = [byte, bit, width] of the struct at a."""
    byte, bit, width = f
    return int.from_bytes(rom.bytes_at(a + byte, (bit + width + 7) // 8), "little") >> bit & ((1 << width) - 1)


# -- accessor --------------------------------------------------------------------------

class RomTables:
    """Cached, id-indexed access to the tables recorded in `profile.rom_tables`."""

    def __init__(self, rom: RomImage, profile: Profile):
        self.rom = rom
        self.profile = profile
        self._cache: dict[tuple, object] = {}
        self._effects: dict[int, str] | None = None
        self._item_ids: dict[str, list[int]] | None = None
        self._move_ids: dict[str, int] | None = None
        self.vanilla = getattr(profile, "layout", None) == "vanilla"
        self.from_layout = from_layout(profile)
        self._L = load_layout(profile).structs if self.vanilla or self.from_layout else None
        self.type_names = VANILLA_TYPE_NAMES if self.vanilla else TYPE_NAMES
        self.pocket_names = layout_pocket_names(self._L["item"]["pockets"]) if self.from_layout else POCKET_NAMES

    def _t(self, name: str) -> tuple[int, int, int]:
        t = self.profile.rom_tables.get(name)
        if not t:
            raise TablesError(f"no {name} table in profile {self.profile.rom_id}; run `nuz tables`")
        return _addr(t["addr"]), int(t["stride"]), int(t.get("count", 0))

    def _cached(self, key, make):
        if key not in self._cache:
            self._cache[key] = make()
        return self._cache[key]

    def _check(self, table: str, id_: int) -> tuple[int, int]:
        addr, stride, count = self._t(table)
        if id_ < 0 or (count and id_ >= count):
            raise TablesError(f"{table} id {id_} out of range")
        return addr + id_ * stride, stride

    def _text(self, addr: int, n: int) -> str:
        return _display(decode_text(self.rom.bytes_at(addr, n)))

    # -- vanilla (pret pokeemerald) readers: offsets from layout_pokeemerald.json; names stay as stored (upper case)

    def _v_name(self, table: str, id_: int, n: int) -> str:
        a, _ = self._check(table, id_)
        return decode_text(self.rom.bytes_at(a, n))

    def _v_species(self, id_: int) -> Species:
        S, r = self._L["species"], self.rom
        a, _ = self._check("species", id_)
        t, ab = a + S["types"], a + S["abilities"]
        return Species(id_, self._v_name("species_names", id_, S["name_len"]),
                       dict(zip(("hp", "atk", "def", "spe", "spa", "spd"), r.bytes_at(a + S["base_stats"], 6))),
                       (r.u8(t), r.u8(t + 1)), (r.u8(ab), r.u8(ab + 1)),
                       r.u8(a + S["catch_rate"]), r.u8(a + S["gender_ratio"]))

    def _v_move(self, id_: int) -> Move:
        M, r = self._L["move"], self.rom
        a, _ = self._check("moves", id_)
        typ, power, fl = r.u8(a + M["type"]), r.u8(a + M["power"]), r.u8(a + M["flags"])
        prio = r.u8(a + M["priority"])
        prio -= 256 if prio >= 128 else 0
        # no split field in Gen 3: physical below Mystery, special from it; power 0 is a status move
        cat = 2 if power == 0 else (0 if typ < VANILLA_TYPE_MYSTERY else 1)
        flags = {n for n, bit in VANILLA_MOVE_FLAGS.items() if fl >> bit & 1}
        if not fl >> 1 & 1:
            flags.add("ignores_protect")
        effect = r.u8(a + M["effect"])
        if self._effects is None:
            self._effects = _load_effect_names("vanilla")
        # gMoveDescriptionPointers skips MOVE_NONE: move id n is entry n - 1 (pret src/data/text/move_descriptions.h)
        desc = ""
        if 1 <= id_ and "move_descriptions" in self.profile.rom_tables:
            d, _ = self._check("move_descriptions", id_ - 1)
            desc = self._described(r.u32(d))
        effect_name = self._effects.get(effect, f"EFFECT_{effect}")
        chance, sec = r.u8(a + M["secondary_chance"]), VANILLA_SECONDARY.get(effect_name)
        secondary = [{"effect": _MOVE_EFFECT_IDS[f"MOVE_EFFECT_{sec[0]}"], "chance": chance, "self": sec[1]}] \
            if sec and chance else []
        return Move(id_, self._v_name("move_names", id_, M["name_len"]), typ, cat, power,
                    r.u8(a + M["accuracy"]), r.u8(a + M["pp"]), effect, effect_name,
                    prio, r.u8(a + M["target"]), flags=flags, secondary=secondary, description=desc,
                    type_name=VANILLA_TYPE_NAMES.get(typ, "???"))

    def _v_item(self, id_: int) -> Item:
        I, r = self._L["item"], self.rom
        a, _ = self._check("items", id_)
        return Item(id_, decode_text(r.bytes_at(a + I["name"], I["name_len"])),
                    self._described(r.u32(a + I["description"])), pocket=r.u8(a + I["pocket"]),
                    price=r.u16(a + I["price"]), hold_effect=r.u8(a + I["hold_effect"]),
                    hold_param=r.u8(a + I["hold_param"]), battle_usage=r.u8(a + I["battle_usage"]),
                    field_use=r.u8(a + I["field_use"]), importance=r.u8(a + I["importance"]),
                    field_use_func=r.u32(a + I["field_use_func"]))

    def _v_learnset(self, species_id: int) -> list[tuple[int, int]]:
        L, r = self._L["learnset"], self.rom
        a, _ = self._check("learnsets", species_id)
        p, out = r.u32(a), []
        while ROM_BASE <= p < ROM_BASE + len(r) - 1 and len(out) < 128:
            v = r.u16(p)
            if v == L["end"]:
                break
            out.append((v >> L["level_shift"], v & L["move_mask"]))
            p += L["size"]
        return out

    def _v_evolutions(self, species_id: int) -> list[dict]:
        E, r = self._L["evolution"], self.rom
        a, _ = self._check("evolutions", species_id)
        out = []
        for k in range(E["per_species"]):
            e = a + k * E["size"]
            if (method := r.u16(e + E["method"])) != E["end_method"]:
                out.append({"method": method, "param": r.u16(e + E["param"]), "target": r.u16(e + E["target"])})
        return out

    def _v_type_chart(self, base: int) -> dict[str, dict[str, float]]:
        """Triples (attacker, defender, multiplier x10) to the expansion chart's names and shape; unlisted pairs
        and the types vanilla lacks (Fairy, Stellar) are 1.0. The Foresight marker only splits the list."""
        T = self._L["type_chart"]
        chart = {a: {d: 1.0 for d in TYPE_NAMES.values()} for a in TYPE_NAMES.values()}
        for _ in range(1024):
            atk, dfn, mult = self.rom.bytes_at(base, 3)
            base += T["entry_size"]
            if atk == T["end"]:
                break
            if atk != T["foresight"]:
                chart[VANILLA_TYPE_NAMES[atk]][VANILLA_TYPE_NAMES[dfn]] = mult / T["one_x"]
        return chart

    # -- expansion 1.15.2 on: offsets from the LayoutSpec, ids from load_engine_data(name, profile)

    def _x_species(self, id_: int) -> Species:
        S, r = self._L["species"], self.rom
        a, _ = self._check("species", id_)
        t, ab, w = a + S["types"], a + S["abilities"], S["abilities_width"]
        named = any(r.bytes_at(a + S["name"], S["name_len"]))
        return Species(id_, self._text(a + S["name"], S["name_len"]) if named else "",
                       dict(zip(("hp", "atk", "def", "spe", "spa", "spd"), r.bytes_at(a + S["base_stats"], 6))),
                       (r.u8(t), r.u8(t + 1)),
                       tuple(int.from_bytes(r.bytes_at(ab + k * w, w), "little") for k in range(S["abilities_count"])),
                       r.u8(a + S["catch_rate"]), r.u8(a + S["gender_ratio"]))

    def _status_ids(self) -> dict:
        """The engine's MOVE_EFFECT ids (play_effect's argument names), read once."""
        if getattr(self, "_move_effect_ids", None) is None:
            self._move_effect_ids = load_engine_data("move_effect_ids", self.profile)["ids"]
        return self._move_effect_ids

    def _x_move(self, id_: int) -> Move:
        M, X, r = self._L["move"], self._L["additional_effect"], self.rom
        a, _ = self._check("moves", id_)
        if self._effects is None:
            self._effects = _load_effect_names(self.profile)
        prio = _bf(r, a, M["priority"])
        prio -= 16 if prio >= 8 else 0                    # s4
        flags = {n for f, n in LAYOUT_MOVE_FLAGS.items() if _bf(r, a, M["flags"][f])}
        secondary, ptr = [], r.u32(a + M["additional_effects"])
        if ROM_BASE <= ptr < ROM_BASE + len(r):
            for k in range(_bf(r, a, M["num_additional_effects"])):
                e = ptr + k * X["size"]
                if eff := r.u8(e + X["move_effect"]):    # MOVE_EFFECT 0 is "no effect"
                    secondary.append({"effect": eff, "chance": r.u8(e + X["chance"]), "self": bool(_bf(r, e, X["self"]))})
        effect, target = r.u16(a + M["effect"]), _bf(r, a, M["target"])
        ename = play_effect(self._effects.get(effect, f"EFFECT_{effect}"), r.u32(a + M["argument"]),
                            bool(_bf(r, a, M["flags"]["explosion"])), self._status_ids())
        return Move(id_, _display(decode_text(r.bytes_at(r.u32(a + M["name_ptr"]), 24))), _bf(r, a, M["type"]),
                    _bf(r, a, M["category"]), _bf(r, a, M["power"]), _bf(r, a, M["accuracy"]), r.u8(a + M["pp"]),
                    effect, ename, prio, target,
                    _bf(r, a, M["strike_count"]), _bf(r, a, M["crit_stage"]), flags, secondary,
                    self._described(r.u32(a + M["description"])),
                    target_name={v: k for k, v in M["targets"].items()}.get(target, UNREAD_TARGET))

    def _x_item(self, id_: int) -> Item:
        I, r = self._L["item"], self.rom
        a, _ = self._check("items", id_)
        p = r.u32(a + I["name_ptr"])
        name = _display(decode_text(r.bytes_at(p, ITEM_TEXT_MAX))) if ROM_BASE <= p < ROM_BASE + len(r) else ""
        return Item(id_, name, self._described(r.u32(a + I["description"])), pocket=_bf(r, a, I["pocket"]),
                    price=r.u32(a + I["price"]), hold_effect=r.u8(a + I["hold_effect"]),
                    hold_param=r.u8(a + I["hold_param"]), battle_usage=r.u8(a + I["battle_usage"]),
                    field_use=r.u8(a + I["type"]), importance=_bf(r, a, I["importance"]),
                    fling_power=r.u8(a + I["fling_power"]), field_use_func=r.u32(a + I["field_use_func"]))

    def _x_evolutions(self, species_id: int) -> list[dict]:
        """12-byte entries ended by end_method; each with its EvolutionParam conditions by name."""
        E, P, r = self._L["evolution"], self._L["evolution_param"], self.rom
        evo_none = load_engine_data("evolution_methods", self.profile)["methods"]["EVO_NONE"]
        cond = {v: k for k, v in load_engine_data("evolution_conditions", self.profile)["conditions"].items()}
        ok = lambda q: ROM_BASE <= q < ROM_BASE + len(r)          # noqa: E731
        p, out = self._ptr(species_id, "evolutions"), []
        while p is not None and len(out) < MAX_EVOLUTIONS:
            if (method := r.u16(p + E["method"])) == E["end_method"]:
                break
            if method != evo_none:
                q, conds = r.u32(p + E["params"]), []
                while ok(q) and len(conds) < 16 and (c := r.u16(q + P["condition"])) != P["end"]:
                    conds.append({"condition": cond.get(c, f"IF_{c}"),
                                  "args": [r.u16(q + P[k]) for k in ("arg1", "arg2", "arg3")]})
                    q += P["size"]
                out.append({"method": method, "param": r.u16(p + E["param"]), "target": r.u16(p + E["target"]),
                            "conditions": conds})
            p += E["size"]
        return out

    def species(self, id_: int) -> Species:
        if self.vanilla:
            return self._cached(("species", id_), lambda: self._v_species(id_))
        if self.from_layout:
            return self._cached(("species", id_), lambda: self._x_species(id_))

        def make():
            a, _ = self._check("species", id_)
            r = self.rom
            b = r.bytes_at(a, 6)
            base = dict(zip(("hp", "atk", "def", "spe", "spa", "spd"), b))
            return Species(
                id_, self._text(a + SPECIES_NAME_OFF, SPECIES_NAME_LEN)
                if any(r.bytes_at(a + SPECIES_NAME_OFF, SPECIES_NAME_LEN)) else "", base,
                (r.u8(a + 6), r.u8(a + 7)),
                (r.u16(a + 0x18), r.u16(a + 0x1A), r.u16(a + 0x1C)),
                r.u8(a + 8), r.u8(a + 0x12))
        return self._cached(("species", id_), make)

    def move(self, id_: int) -> Move:
        if self.vanilla:
            return self._cached(("moves", id_), lambda: self._v_move(id_))
        if self.from_layout:
            return self._cached(("moves", id_), lambda: self._x_move(id_))

        def make():
            a, _ = self._check("moves", id_)
            r = self.rom
            bf1, bf2 = r.u16(a + MOVE_BF1_OFF), r.u16(a + MOVE_BF2_OFF)
            effect = r.u16(a + MOVE_EFFECT_OFF)
            if self._effects is None:
                self._effects = _load_effect_names()
            w1, w2 = r.u32(a + MOVE_W1_OFF), r.u32(a + MOVE_W2_OFF)
            prio = w1 & 0xF
            if prio >= 8:
                prio -= 16
            flags = {n for n, bit in W1_FLAGS.items() if w1 >> bit & 1}
            flags |= {n for n, bit in W2_FLAGS.items() if w2 >> bit & 1}
            secondary = []
            n_add = w1 >> 18 & 3
            ptr = r.u32(a + MOVE_ADDL_PTR_OFF)
            if n_add and ROM_BASE <= ptr < ROM_BASE + len(r):
                for k in range(n_add):
                    eff, bits, chance = struct.unpack("<HBB", r.bytes_at(ptr + 4 * k, 4))
                    if eff:      # MOVE_EFFECT 0 is the engine's "no effect" (battle.h starts at SLEEP 1)
                        secondary.append({"effect": eff, "chance": chance, "self": bool(bits & 1)})
            name = decode_text(r.bytes_at(r.u32(a), 24))
            return Move(
                id_, _display(name), bf1 & 0x1F, bf1 >> 5 & 3, bf1 >> 7,
                bf2 & 0x7F, r.u8(a + MOVE_PP_OFF), effect,
                self._effects.get(effect, f"EFFECT_{effect}"), prio, bf2 >> 7,
                w1 >> 11 & 0xF, w1 >> 15 & 3, flags, secondary,
                self._described(r.u32(a + MOVE_DESC_OFF)))
        return self._cached(("moves", id_), make)

    def _described(self, ptr: int) -> str:
        """Text at a description pointer; "" when the pointer is null or outside the ROM."""
        r = self.rom
        if not (ROM_BASE <= ptr < ROM_BASE + len(r)):
            return ""
        return decode_text(r.bytes_at(ptr, min(DESC_MAX, ROM_BASE + len(r) - ptr))).strip()

    def _species_field(self, name: str) -> int:
        t = self.profile.rom_tables.get("species") or {}
        off = (t.get("fields") or {}).get(name)
        if off is None:
            raise TablesError(f"no species field {name} in profile {self.profile.rom_id}; "
                              "run `nuz tables`")
        if self.from_layout:      # recorded only once its structure check held; the offset is the layout's
            return int(self._L["species"][_LAYOUT_SPECIES_FIELDS.get(name, name)])
        return int(off)

    def _ptr(self, id_: int, field_name: str) -> int | None:
        a, _ = self._check("species", id_)
        p = self.rom.u32(a + self._species_field(field_name))
        return p if ROM_BASE <= p < ROM_BASE + len(self.rom) else None

    def learnset(self, species_id: int) -> list[tuple[int, int]]:
        """Level-up moves as [(level, move_id)] in ROM order (level 0 = learned on evolving)."""
        if self.vanilla:
            return list(self._cached(("learnset", species_id), lambda: self._v_learnset(species_id)))

        def make():
            p = self._ptr(species_id, "levelUpLearnset")
            out: list[tuple[int, int]] = []
            while p is not None and len(out) < 128:
                move, level = struct.unpack("<HH", self.rom.bytes_at(p, 4))
                if move == 0xFFFF:
                    break
                out.append((level, move))
                p += 4
            return out
        return list(self._cached(("learnset", species_id), make))

    def evolutions(self, species_id: int) -> list[dict]:
        """[{method, param, target}]; 8-byte entries ended by method 0xFFFF (vanilla: 5 slots, empty = method 0).
        1.15.2 on: the layout's entries, each with "conditions" [{condition: IF_* name, args}]."""
        if self.vanilla:
            return [dict(e) for e in self._cached(("evolutions", species_id), lambda: self._v_evolutions(species_id))]
        if self.from_layout:
            return [dict(e) for e in self._cached(("evolutions", species_id), lambda: self._x_evolutions(species_id))]

        def make():
            p = self._ptr(species_id, "evolutions")
            out: list[dict] = []
            while p is not None and len(out) < 16:
                method, param, target = struct.unpack("<HHH", self.rom.bytes_at(p, 6))
                if method == 0xFFFF:
                    break
                if method != EVO_NONE:                         # EVO_NONE marks a form, not an evolution
                    out.append({"method": method, "param": param, "target": target})
                p += 8
            return out
        return [dict(e) for e in self._cached(("evolutions", species_id), make)]

    def ability(self, id_: int) -> Ability:
        def make():
            a, _ = self._check("abilities", id_)
            if self.vanilla:
                return Ability(id_, decode_text(self.rom.bytes_at(a, self._L["ability_name"]["name_len"])))
            if self.from_layout:
                N = self._L["ability_name"]
                return Ability(id_, self._text(a + N["name"], N["name_len"]))
            return Ability(id_, self._text(a, ABILITY_NAME_LEN))
        return self._cached(("abilities", id_), make)

    def item(self, id_: int) -> Item:
        if self.vanilla:
            return self._cached(("items", id_), lambda: self._v_item(id_))
        if self.from_layout:
            return self._cached(("items", id_), lambda: self._x_item(id_))

        def make():
            a, _ = self._check("items", id_)
            from pipeline.rom.extract.items import read_item_fields
            return Item(id_, self._text(a, ITEM_NAME_LEN),
                        self._described(self.rom.u32(a + ITEM_DESC_OFF)),
                        **read_item_fields(self.rom, a, (self.profile.rom_tables["items"] or {}).get("fields")))
        return self._cached(("items", id_), make)

    def item_ids(self, name: str) -> list[int]:
        """Every item id with this name (two items can share one), lowest first."""
        if self._item_ids is None:
            _, _, count = self._t("items")
            ids: dict[str, list[int]] = {}
            for i in range(count):
                ids.setdefault(self.item(i).name.lower(), []).append(i)
            self._item_ids = ids
        return self._item_ids.get(name.lower(), [])

    def item_id(self, name: str) -> int | None:
        return next(iter(self.item_ids(name)), None)

    def move_id(self, name: str) -> int | None:
        """Move id by display name (in any case, with or without its accents); reads only the name pointers."""
        if self._move_ids is None:
            a0, stride, count = self._t("moves")
            ids: dict[str, int] = {}
            for i in range(1, count):
                if self.vanilla:
                    ids.setdefault(self.move(i).name.lower(), i)
                    continue
                ptr = self.rom.u32(a0 + i * stride)
                if ROM_BASE <= ptr < ROM_BASE + len(self.rom) - 24:
                    ids.setdefault(_display(decode_text(self.rom.bytes_at(ptr, 24))).lower(), i)
            for n, i in list(ids.items()):
                ids.setdefault(norm_words(n), i)
            self._move_ids = ids
        return self._move_ids.get(name.lower(), self._move_ids.get(norm_words(name) or None))

    def type_chart(self) -> dict[str, dict[str, float]]:
        """{attacker: {defender: multiplier}} over the named types (TYPE_NAMES)."""
        def make():
            t = self.profile.rom_tables.get("type_chart")
            if not t:
                raise TablesError("no type_chart in profile; run `nuz tables`")
            base = _addr(t["addr"])
            if self.vanilla:
                return self._v_type_chart(base)
            raw = struct.unpack("<441I", self.rom.bytes_at(base, 441 * 4))
            return {TYPE_NAMES[a]: {TYPE_NAMES[d]: raw[a * 21 + d] / 0x1000
                                    for d in TYPE_NAMES} for a in TYPE_NAMES}
        return self._cached(("type_chart",), make)

    def tables_json(self) -> dict:
        return tables_json(self.rom, self.profile)

    def type_chart_diff_vs_gen9(self) -> list[dict]:
        """Cells where this ROM's chart differs from the Gen 9 reference."""
        t = self.profile.rom_tables["type_chart"]
        raw = struct.unpack("<441I", self.rom.bytes_at(_addr(t["addr"]), 441 * 4))
        out = []
        for a in range(NUM_TYPES):
            for d in range(NUM_TYPES):
                if raw[a * 21 + d] != GEN9_TYPE_CHART[a][d]:
                    out.append({"attacker": TYPE_NAMES[a], "defender": TYPE_NAMES[d],
                                "rom": raw[a * 21 + d] / 0x1000,
                                "gen9": GEN9_TYPE_CHART[a][d] / 0x1000})
        return out


def tables_json(rom: RomImage, profile: Profile) -> dict:
    """Read-only export of the decoded tables (named ids only) for UIs: `nuz tables <id> --json`."""
    from pipeline.rom.extract.items import tm_moves

    t = RomTables(rom, profile)
    rt = profile.rom_tables

    def counts(name: str) -> dict:
        e = rt.get(name) or {}
        return {"size": int(e.get("count", 0)), "named": int(e.get("named", 0))}

    out: dict = {"counts": {"species": counts("species"), "items": counts("items")}}
    out["species"] = [
        {"id": s.id, "name": s.name, "types": [t.type_names.get(x, str(x)) for x in s.types],
         "base": s.base, "abilities": list(s.abilities)}
        for s in (t.species(i) for i in range(1, t._t("species")[2])) if s.name]
    moves = []
    for i in range(1, t._t("moves")[2]):
        try:
            m = t.move(i)
        except (struct.error, IndexError, KeyError):
            continue
        if m.name:
            moves.append({"id": m.id, "name": m.name, "type": t.type_names.get(m.type, str(m.type)),
                          "category": CATEGORIES.get(m.category, str(m.category)),
                          "power": m.power, "accuracy": m.accuracy, "pp": m.pp,
                          "priority": m.priority, "effect_name": m.effect_name,
                          "description": m.description})
    out["moves"] = moves
    tms = tm_moves(rom, t)
    items = []
    for i in range(1, t._t("items")[2]):
        it = t.item(i)
        if not it.name:
            continue
        pocket = it.pocket   # read at fields["pocket"] or the D-084 offset, as pocket_off does
        mv = tms.get(i)
        items.append({"id": i, "name": it.name, "pocket": t.pocket_names.get(pocket, str(pocket)),
                      "tm_move": t.move(mv).name if mv else None, "description": it.description})
    out["items"] = items
    out["abilities"] = [{"id": a.id, "name": a.name}
                        for a in (t.ability(i) for i in range(1, t._t("abilities")[2])) if a.name]
    out["type_chart"] = t.type_chart()
    return out


# -- discovery (used by `nuz tables`) -----------------------------------------------------

MAX_BLANK_RUN = 512


def _valid_name(b: bytes) -> bool:
    end = b.find(0xFF)
    return end > 0 and REPLACEMENT not in decode_text(b[:end + 1])


def _find_species_fields(rom: RomImage, found: dict) -> dict | None:
    """Offsets of SpeciesInfo.levelUpLearnset and .evolutions, found on the Torchic entry:
    the learnset pointer decodes to Scratch,Growl at level 1 and Ember at 6; the evolutions
    pointer to a level evolution at 16 into the next species (Combusken). Confirmed on Bulbasaur
    (Vine Whip in its learnset, a level evolution into species 2)."""
    prof = Profile("tmp", "", "pokeemerald", "expansion", rom_tables=found)
    t = RomTables(rom, prof)
    count = int(found["species"].get("count", 0))
    names = {}
    try:
        names = {t.species(i).name.lower(): i for i in range(1, count)}
        tor = names["torchic"]
        mv = {t.move(i).name: i for i in range(1, int(found["moves"]["count"]))}
    except (KeyError, TablesError):
        return None
    addr, stride, _ = t._t("species")
    ent = addr + tor * stride

    def ptrs():
        for off in range(0, stride - 3, 4):
            v = rom.u32(ent + off)
            if ROM_BASE <= v < ROM_BASE + len(rom) - 16:
                yield off, v

    learn = evo = None
    for off, v in ptrs():
        pairs = struct.unpack("<6H", rom.bytes_at(v, 12))
        if pairs[:4] == (mv["Scratch"], 1, mv["Growl"], 1) and pairs[4:] == (mv["Ember"], 6):
            learn = off
        e = struct.unpack("<4H", rom.bytes_at(v, 8))
        if e[0] == EVO_LEVEL and e[1] == 16 and e[2] == tor + 1 and e[3] == 0 \
                and rom.u16(v + 8) == 0xFFFF:
            evo = off
    if learn is None or evo is None:
        return None
    return {"levelUpLearnset": learn, "evolutions": evo}


# Vanilla pokeemerald tables: pret symbol, entry count (vanilla_pokeemerald_facts.md "Vanilla ids and counts").
# shortcut: counts are vanilla Emerald's; a vanilla-layout hack that adds species/moves/items needs them discovered.
VANILLA_TABLES = {
    "species": ("gSpeciesInfo", 412), "species_names": ("gSpeciesNames", 412), "moves": ("gBattleMoves", 355),
    "move_names": ("gMoveNames", 355), "abilities": ("gAbilityNames", 78), "items": ("gItems", 377),
    "learnsets": ("gLevelUpLearnsets", 412), "evolutions": ("gEvolutionTable", 412),
    "type_chart": ("gTypeEffectiveness", 0),
    "tmhm_learnsets": ("gTMHMLearnsets", 412), "tutor_learnsets": ("sTutorLearnsets", 412),
    "tutor_moves": ("gTutorMoves", 30), "tmhm_moves": ("sTMHMMoves", 58),
    "move_descriptions": ("gMoveDescriptionPointers", 354),
}
# level-up lists as (level << 9) | move: Bulbasaur L1 TACKLE, L4 GROWL, L7 LEECH SEED; Ivysaur all three at L1.
# Both anchors are needed: species 0 points at Bulbasaur's list too.
_BULBASAUR_LEARNSET = bytes.fromhex("21022d08490e")
_IVYSAUR_LEARNSET = bytes.fromhex("21022d024902")
_POUND_DESC = encode_text("Pounds the foe with\nforelegs or tail.")    # pret src/data/text/move_descriptions.h:4


def _vanilla_anchors(L: dict) -> dict[str, tuple[int, list[tuple[int, bytes]]]]:
    """table -> (stride, [(entry id, bytes expected at the entry start)]); the first anchor is the one searched."""
    S, M, I, E = L["species"], L["move"], L["item"], L["evolution"]
    return {
        "species_names": (S["name_len"], [(1, encode_text("BULBASAUR")), (2, encode_text("IVYSAUR"))]),
        "species": (S["size"], [(1, bytes([45, 49, 49, 45, 65, 65])), (2, bytes([60, 62, 63, 60, 80, 80]))]),
        "move_names": (M["name_len"], [(1, encode_text("POUND")), (2, encode_text("KARATE CHOP"))]),
        # effect, power, type, accuracy, pp of POUND and KARATE CHOP
        "moves": (M["size"], [(1, bytes([0, 40, 0, 100, 35])), (2, bytes([43, 50, 1, 100, 25]))]),
        "abilities": (L["ability_name"]["size"], [(1, encode_text("STENCH")), (2, encode_text("DRIZZLE"))]),
        "items": (I["size"], [(1, encode_text("MASTER BALL")), (0, encode_text("????????")),
                              (4, encode_text("POKé BALL"))]),
        # Bulbasaur: EVO_LEVEL 16 -> IVYSAUR; Ivysaur: EVO_LEVEL 32 -> VENUSAUR
        "evolutions": (E["size"] * E["per_species"], [(1, bytes.fromhex("040010000200")),
                                                      (2, bytes.fromhex("040020000300"))]),
        # (NORMAL, ROCK, x0.5), (NORMAL, STEEL, x0.5), (FIRE, FIRE, x0.5), (FIRE, WATER, x0.5)
        "type_chart": (L["type_chart"]["entry_size"], [(0, bytes.fromhex("000505000805" "0a0a050a0b05"))]),
        # u32[2] TM/HM bits in FOREACH_TMHM order and u32 tutor bits (bit n = gTutorMoves[n]) of Bulbasaur and Treecko,
        # from pret src/data/pokemon/tmhm_learnsets.h and tutor_learnsets.h (all species decoded equal on Emerald)
        "tmhm_learnsets": (8, [(1, bytes.fromhex("20073584081ee400")), (277, bytes.fromhex("21077dccc01ee400"))]),
        "tutor_learnsets": (4, [(1, bytes.fromhex("9a40b425")), (277, bytes.fromhex("ffc0b42b"))]),
        # MEGA_PUNCH, SWORDS_DANCE, MEGA_KICK, BODY_SLAM (tutor_learnsets.h:1); FOCUS_PUNCH, DRAGON_CLAW, WATER_PULSE,
        # CALM_MIND (FOREACH_TMHM, include/constants/tms_hms.h)
        "tutor_moves": (2, [(0, struct.pack("<4H", 5, 14, 25, 34))]),
        "tmhm_moves": (2, [(0, struct.pack("<4H", 264, 337, 352, 347))]),
    }


def _discover_vanilla(rom: RomImage, layout: LayoutSpec, symbols: dict[str, int] | None) -> dict:
    """pret symbols first, each checked on its anchors; the anchor finder decides when a symbol is missing or wrong."""
    data = _rom_bytes(rom)
    sha1 = hashlib.sha1(data).hexdigest()

    def at(addr: int, b: bytes) -> bool:
        o = addr - ROM_BASE
        return 0 <= o and data[o:o + len(b)] == b

    def learnsets_ok(addr: int) -> bool:
        o = addr + 4 - ROM_BASE
        return 0 <= o <= len(data) - 8 and at(struct.unpack_from("<I", data, o)[0], _BULBASAUR_LEARNSET) \
            and at(struct.unpack_from("<I", data, o + 4)[0], _IVYSAUR_LEARNSET)

    def descriptions_ok(addr: int) -> bool:
        o = addr - ROM_BASE
        return 0 <= o <= len(data) - 4 and at(struct.unpack_from("<I", data, o)[0], _POUND_DESC)

    anchors = _vanilla_anchors(layout.structs)
    strides = {n: st for n, (st, _) in anchors.items()} | {"learnsets": 4, "move_descriptions": 4}

    def ok(name: str, addr: int) -> bool:
        if name == "learnsets":
            return learnsets_ok(addr)
        if name == "move_descriptions":
            return descriptions_ok(addr)
        st, an = anchors[name]
        return all(at(addr + i * st, b) for i, b in an)

    def find(name: str) -> tuple[int, str] | None:
        if name == "learnsets":
            for p in _occurrences(data, _BULBASAUR_LEARNSET):
                for q in _occurrences(data, struct.pack("<I", ROM_BASE + p)):
                    if q % 4 == 0 and learnsets_ok(ROM_BASE + q - 4):
                        return ROM_BASE + q - 4, "entries 1, 2 point at Bulbasaur's and Ivysaur's level-up lists"
            return None
        if name == "move_descriptions":
            for p in _occurrences(data, _POUND_DESC):
                for q in _occurrences(data, struct.pack("<I", ROM_BASE + p)):
                    if q % 4 == 0:
                        return ROM_BASE + q, "entry 0 points at POUND's description"
            return None
        st, an = anchors[name]
        i0, b0 = an[0]
        for p in _occurrences(data, b0):
            addr = ROM_BASE + p - i0 * st
            if ok(name, addr):
                return addr, f"entry {i0} anchor {b0.hex()} and {len(an) - 1} more at stride {st}"
        return None

    out: dict[str, dict] = {}
    for name, (sym, count) in VANILLA_TABLES.items():
        addr, ev = (symbols or {}).get(sym), []
        if addr is not None and ok(name, addr):
            ev.append(f"pret symbols {sha1}: {sym}")
        else:
            if addr is not None:
                ev.append(f"pret symbol {sym} 0x{addr:08X} failed its anchor check")
            hit = find(name)
            if hit is None:
                continue
            addr = hit[0]
            ev.append(f"anchor finder _discover_vanilla.find({name!r}): {hit[1]}")
        if name == "type_chart":
            o = addr - ROM_BASE
            while data[o + count * 3] != layout.structs["type_chart"]["end"] and count < 1024:
                count += 1
            count += 1                                  # the end triple
        out[name] = {"addr": f"0x{addr:08X}", "stride": strides[name], "count": count, "evidence": ev}
    return out


def discover_tables(rom: RomImage, layout: LayoutSpec | None = None, symbols: dict[str, int] | None = None,
                    profile: Profile | None = None) -> dict:
    """Find every table by its anchors; returns the `rom_tables` dict for the profile.
    A vanilla (pokeemerald) layout takes pret `symbols` (name -> address) first; None keeps the expansion finders.
    A `profile` on an engine past ENGINE (`from_layout`) reads offsets and sizes from its LayoutSpec; each stride
    must equal the layout's struct size."""
    if layout is not None and layout.name == "pokeemerald":
        return _discover_vanilla(rom, layout, symbols)
    out: dict[str, dict] = {}
    data = _rom_bytes(rom)
    L = load_layout(profile).structs if profile is not None and from_layout(profile) else None
    sp_off, sp_len = (L["species"]["name"], L["species"]["name_len"]) if L else (SPECIES_NAME_OFF, SPECIES_NAME_LEN)
    ab_len = L["ability_name"]["name_len"] if L else ABILITY_NAME_LEN

    def sized(key: str, stride: int) -> bool:
        return L is None or stride == L[key]["size"]

    def count_inline(first_entry: int, stride: int, name_off: int, name_len: int, limit: int) -> int:
        n = 0
        while n < limit:
            o = first_entry - ROM_BASE + n * stride + name_off
            if o + name_len > len(data) or not _valid_name(data[o:o + name_len]):
                break
            n += 1
        return n

    def count_gapped(first_entry: int, stride: int, name_off: int, name_len: int) -> int:
        """Entries after id 0 up to the last valid name. All-zero names are gaps (expansion
        leaves unused ids blank), not the end; the table ends at the first garbage name or after
        MAX_BLANK_RUN blanks in a row (longest real gap on Seaglass is 288; 512 leaves margin)."""
        n = last = blanks = 0
        while True:
            o = first_entry - ROM_BASE + n * stride + name_off
            if o + name_len > len(data):
                break
            name = data[o:o + name_len]
            if _valid_name(name):
                last, blanks = n + 1, 0
            elif not any(name):
                blanks += 1
                if blanks > MAX_BLANK_RUN:
                    break
            else:
                break
            n += 1
        return last

    def count_named(first_entry: int, stride: int, name_off: int, name_len: int, count: int) -> int:
        """Entries 1..count-1 with a valid name (id 0 is a placeholder; blanks are unused ids)."""
        n = 0
        for i in range(1, count):
            o = first_entry - ROM_BASE + i * stride + name_off
            if o + name_len <= len(data) and _valid_name(data[o:o + name_len]):
                n += 1
        return n

    def count_species(first_entry: int, stride: int) -> int:
        return count_gapped(first_entry, stride, sp_off, sp_len)

    r = find_name_table(rom, "BULBASAUR", "IVYSAUR", sp_len)
    if r and sized("species", r[1]):
        first_name, stride = r
        e0 = first_name - sp_off - stride
        n_sp = count_species(e0 + stride, stride) + 1
        named = count_named(e0, stride, sp_off, sp_len, n_sp)
        out["species"] = {"addr": f"0x{e0:08X}", "stride": stride,
                          "count": n_sp, "named": named,
                          "evidence": [f"BULBASAUR@{first_name:#010x} IVYSAUR@+{stride:#x}; "
                                       f"entry = name - {sp_off:#x}; id 0 = entry - stride",
                                       f"table size {n_sp} (highest id + 1), {named} named species; "
                                       "blank names are unused ids"]}
    r = find_pointer_table(rom, "POUND", "KARATE CHOP", "DOUBLE SLAP")
    if r and sized("move", r[1]):
        slot, stride = r
        e0 = slot - stride
        n = 1
        while True:
            o = e0 - ROM_BASE + n * stride
            if o + 4 > len(data):
                break
            p = struct.unpack_from("<I", data, o)[0]
            if not (ROM_BASE <= p < ROM_BASE + len(data)) or not _valid_name(
                    data[p - ROM_BASE:p - ROM_BASE + 24]):
                break
            n += 1
        out["moves"] = {"addr": f"0x{e0:08X}", "stride": stride, "count": n,
                        "evidence": [f"name pointers to POUND/KARATE CHOP/DOUBLE SLAP at "
                                     f"{slot:#010x} stride {stride:#x}; id 0 = entry - stride"]}
    r = find_name_table(rom, "STENCH", "DRIZZLE", ab_len)
    if r and sized("ability_name", r[1]):
        first_name, stride = r
        e0 = first_name - stride
        out["abilities"] = {"addr": f"0x{e0:08X}", "stride": stride,
                            "count": count_inline(e0 + stride, stride, 0, ab_len, 1024) + 1,
                            "evidence": [f"STENCH@{first_name:#010x} DRIZZLE@+{stride:#x}"]}
    if L:
        out.update(_layout_items(rom, data, L["item"]))
    elif r := find_name_table(rom, "POKé BALL", "GREAT BALL", ITEM_NAME_LEN):
        first_name, stride = r
        zero = first_name - stride
        z = rom.bytes_at(zero, ITEM_NAME_LEN)
        if decode_text(z) == "????????":
            n_it = count_gapped(first_name, stride, 0, ITEM_NAME_LEN) + 1
            named_it = count_named(zero, stride, 0, ITEM_NAME_LEN, n_it)
            out["items"] = {"addr": f"0x{zero:08X}", "stride": stride,
                            "count": n_it, "named": named_it,
                            "anchors": {"POKé BALL": 1, "GREAT BALL": 2},
                            "evidence": [f"POKé BALL@{first_name:#010x} GREAT BALL@+{stride:#x}; "
                                         f"id 0 is '????????' at {zero:#010x}; count = last valid name "
                                         "(blank names are gaps, PK/MN glyphs are text)",
                                         f"table size {n_it} (highest id + 1), {named_it} named items; "
                                         "blank names are unused ids"]}
    if L and "species" in out and "moves" in out:
        _layout_species_fields(rom, out, profile)
    elif "species" in out and "moves" in out:
        fields = _find_species_fields(rom, out)
        if fields:
            out["species"]["fields"] = fields
            out["species"]["evidence"].append(
                f"levelUpLearnset @{fields['levelUpLearnset']:#x}, evolutions @{fields['evolutions']:#x}: "
                "Torchic pointers decode to Scratch,Growl@1 + Ember@6 and a level-16 evolution into "
                "the next species; Bulbasaur has Vine Whip")
    chart = find_type_chart(rom)
    if chart is not None:
        out["type_chart"] = {"addr": f"0x{chart:08X}", "stride": 84, "count": 21,
                             "evidence": ["21x21 u32 block matching the Gen 9 chart in >=18 rows; "
                                          "Normal->Ghost 0, Fighting->Normal 0x2000"]}
    if L and "items" in out and "moves" in out:
        out.update(_layout_tm_moves(rom, data, out, profile))
        if "tm_moves" not in out:
            _tm_failed(out)
    return out


def _layout_items(rom: RomImage, data: bytes, I: dict) -> dict:
    """ItemInfo by its name pointer (1.15.2: `const u8 *name` at I["name_ptr"]): POKé BALL, GREAT BALL, ULTRA BALL
    pointers at the layout's stride; id 0 is "????????"; the table ends at the first entry without a valid name."""
    r = find_pointer_table(rom, "POKé BALL", "GREAT BALL", "ULTRA BALL")
    if not r or r[1] != I["size"]:
        return {}
    slot, stride = r
    e0 = slot - I["name_ptr"] - stride

    def name(i: int) -> bytes | None:
        o = e0 - ROM_BASE + i * stride + I["name_ptr"]
        p = struct.unpack_from("<I", data, o)[0] if o + 4 <= len(data) else 0
        b = data[p - ROM_BASE:p - ROM_BASE + ITEM_TEXT_MAX] if ROM_BASE <= p < ROM_BASE + len(data) else b""
        return b if _valid_name(b) else None

    if name(0) is None or decode_text(name(0)) != "????????":
        return {}
    n = 1
    while name(n) is not None:
        n += 1
    return {"items": {"addr": f"0x{e0:08X}", "stride": stride, "count": n, "named": n - 1,
                      "anchors": {"POKé BALL": 1, "GREAT BALL": 2},
                      "evidence": [f"name pointers to POKé BALL/GREAT BALL/ULTRA BALL at {slot:#010x} stride "
                                   f"{stride:#x} (layout size); entry = slot - {I['name_ptr']:#x}; id 0 '????????'",
                                   f"table size {n}: entries up to the first without a valid name pointer"]}}


def _layout_species_fields(rom: RomImage, found: dict, profile: Profile) -> None:
    """Checks the layout's levelUpLearnset and evolutions offsets on structure, over every named species: a valid
    pointer to (move, level) pairs ended by 0xFFFF within the layout's max; a null or valid pointer to layout-sized
    evolutions ended by end_method, with targets inside the table; Bulbasaur's first is EVO_LEVEL (the engine data
    file) 16 into species 2. Records `fields` on found["species"] when every check holds, else a failed evidence line."""
    L = load_layout(profile).structs
    S, LS, E = L["species"], L["learnset"], L["evolution"]
    sp, n_moves = found["species"], int(found["moves"]["count"])
    addr, stride, count = _addr(sp["addr"]), int(sp["stride"]), int(sp["count"])
    evo_level = load_engine_data("evolution_methods", profile)["methods"]["EVO_LEVEL"]
    ok = lambda p: ROM_BASE <= p < ROM_BASE + len(rom) - 16          # noqa: E731

    def learnset_ok(p: int) -> bool:
        for k in range(LS["max"] + 1):
            move, level = rom.u16(p + 4 * k + LS["move"]), rom.u16(p + 4 * k + LS["level"])
            if move == LS["end"]:
                return True
            if not (0 < move < n_moves and level <= 100):
                return False
        return False

    def evos_ok(p: int) -> bool:
        for k in range(MAX_EVOLUTIONS):
            e = p + k * E["size"]
            if rom.u16(e + E["method"]) == E["end_method"]:
                return True
            q = rom.u32(e + E["params"])
            if rom.u16(e + E["target"]) >= count or (q and not ok(q)):
                return False
        return False

    bad, named = [], 0
    for i in range(1, count):
        a = addr + i * stride
        if not any(rom.bytes_at(a + S["name"], S["name_len"])):
            continue
        named += 1
        lp, ep = rom.u32(a + S["level_up_learnset"]), rom.u32(a + S["evolutions"])
        if not (ok(lp) and learnset_ok(lp)) or not (ep == 0 or (ok(ep) and evos_ok(ep))):
            bad.append(i)
    ep = rom.u32(addr + stride + S["evolutions"])
    bulba = ok(ep) and (rom.u16(ep + E["method"]), rom.u16(ep + E["param"]), rom.u16(ep + E["target"])) \
        == (evo_level, 16, 2)
    line = (f"levelUpLearnset @{S['level_up_learnset']:#x}, evolutions @{S['evolutions']:#x} (layout): {named} named "
            f"species, {len(bad)} failing the learnset / evolution structure check"
            f"{' ' + str(bad[:10]) if bad else ''}; Bulbasaur evolves EVO_LEVEL {evo_level} at 16 into 2: {bulba}")
    if bad or not bulba:
        sp["evidence"].append("FAILED " + line)
        sp["fields"] = {"levelUpLearnset": None, "evolutions": None}     # None drops a stale recorded offset
        return
    sp["fields"] = {"levelUpLearnset": S["level_up_learnset"], "evolutions": S["evolutions"]}
    sp["evidence"].append(line)


def _layout_tm_moves(rom: RomImage, data: bytes, found: dict, profile: Profile) -> dict:
    """gTMHMItemMoveIds ({item, move} pairs, entry 0 the {0, 0} failsafe): entry 1 is TM01's item id with a valid
    move, entry 2 TM02's; the table runs while the item is in the TM/HM pocket and the move valid."""
    T = load_layout(profile).structs["tm_moves"]
    t = RomTables(rom, dataclasses.replace(profile, rom_tables=found))
    tm01, tm02, n_moves = t.item_id("TM01"), t.item_id("TM02"), int(found["moves"]["count"])
    tm_pocket = t._L["item"]["pockets"]["POCKET_TM_HM"]
    if tm01 is None or tm02 is None:
        return {}

    def entry(a: int) -> tuple[int, int]:
        return rom.u16(a + T["item"]), rom.u16(a + T["move"])

    for q in _occurrences(data, bytes(T["size"]) + struct.pack("<H", tm01)):
        e0 = ROM_BASE + q
        if q % 4 or not (0 < entry(e0 + T["size"])[1] < n_moves) or entry(e0 + 2 * T["size"])[0] != tm02:
            continue
        n = 1
        while True:
            item, move = entry(e0 + n * T["size"])
            if not (0 < item < t._t("items")[2] and t.item(item).pocket == tm_pocket and 0 < move < n_moves):
                break
            n += 1
        return {"tm_moves": {"addr": f"0x{e0:08X}", "stride": T["size"], "count": n,
                             "evidence": [f"entry 0 {{0, 0}}, entry 1 TM01 (item {tm01}) -> move "
                                          f"{entry(e0 + T['size'])[1]} ({t.move(entry(e0 + T['size'])[1]).name}), "
                                          f"entry 2 TM02 (item {tm02}); {n - 1} machines (item in the TM/HM "
                                          f"pocket {tm_pocket}, valid move)"]}}
    return {}


def _tm_failed(found: dict) -> None:
    """No gTMHMItemMoveIds match: the items table says so (TMs would teach nothing); `nuz tables` reports it missing."""
    found["items"]["evidence"].append("FAILED tm_moves: no {0, 0} entry followed by TM01's item id with a valid move "
                                      "and TM02's item id")
