"""Species / move / ability / item tables and the type chart, found in the ROM by name.

Seaglass ships no symbol file, so each table is located from name strings
(see D-054 / the M3 plan, Task 2). Struct layouts come from pokeemerald-expansion
expansion/1.9.3 (`SpeciesInfo`, `MoveInfo`, `AbilityInfo`, `ItemInfo`); the MoveInfo
flag-word offsets below were confirmed against Seaglass anchor moves and differ from
the header comments (see MOVE_* constants).
"""

from __future__ import annotations

import hashlib
import json
import struct
from dataclasses import dataclass, field

from pipeline.rom.charmap import REPLACEMENT, decode_text, encode_text
from pipeline.rom.engine import engine_data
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


def _load_effect_names(layout: str | None = None) -> dict[int, str]:
    eff = json.loads(engine_data("move_effects", layout).read_text())["effects"]
    return {v: k for k, v in eff.items()}


def _addr(v) -> int:
    return int(v, 0) if isinstance(v, str) else int(v)


# -- accessor --------------------------------------------------------------------------

class RomTables:
    """Cached, id-indexed access to the tables recorded in `profile.rom_tables`."""

    def __init__(self, rom: RomImage, profile: Profile):
        self.rom = rom
        self.profile = profile
        self._cache: dict[tuple, object] = {}
        self._effects: dict[int, str] | None = None
        self._item_ids: dict[str, int] | None = None
        self._move_ids: dict[str, int] | None = None
        self.vanilla = getattr(profile, "layout", None) == "vanilla"
        self._L = load_layout(profile).structs if self.vanilla else None
        self.type_names = VANILLA_TYPE_NAMES if self.vanilla else TYPE_NAMES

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

    def species(self, id_: int) -> Species:
        if self.vanilla:
            return self._cached(("species", id_), lambda: self._v_species(id_))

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
        """[{method, param, target}]; 8-byte entries ended by method 0xFFFF (vanilla: 5 slots, empty = method 0)."""
        if self.vanilla:
            return [dict(e) for e in self._cached(("evolutions", species_id), lambda: self._v_evolutions(species_id))]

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
            return Ability(id_, self._text(a, ABILITY_NAME_LEN))
        return self._cached(("abilities", id_), make)

    def item(self, id_: int) -> Item:
        if self.vanilla:
            return self._cached(("items", id_), lambda: self._v_item(id_))

        def make():
            a, _ = self._check("items", id_)
            from pipeline.rom.extract.items import read_item_fields
            return Item(id_, self._text(a, ITEM_NAME_LEN),
                        self._described(self.rom.u32(a + ITEM_DESC_OFF)),
                        **read_item_fields(self.rom, a, (self.profile.rom_tables["items"] or {}).get("fields")))
        return self._cached(("items", id_), make)

    def item_id(self, name: str) -> int | None:
        if self._item_ids is None:
            _, _, count = self._t("items")
            ids: dict[str, int] = {}
            for i in range(count):
                ids.setdefault(self.item(i).name.lower(), i)
            self._item_ids = ids
        return self._item_ids.get(name.lower())

    def move_id(self, name: str) -> int | None:
        """Move id by display name (case-insensitive); reads only the name pointers."""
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
            self._move_ids = ids
        return self._move_ids.get(name.lower())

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
        items.append({"id": i, "name": it.name, "pocket": POCKET_NAMES.get(pocket, str(pocket)),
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


def discover_tables(rom: RomImage, layout: LayoutSpec | None = None, symbols: dict[str, int] | None = None) -> dict:
    """Find every table by its anchors; returns the `rom_tables` dict for the profile.
    A vanilla (pokeemerald) layout takes pret `symbols` (name -> address) first; None keeps the expansion finders."""
    if layout is not None and layout.name == "pokeemerald":
        return _discover_vanilla(rom, layout, symbols)
    out: dict[str, dict] = {}
    data = _rom_bytes(rom)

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
        return count_gapped(first_entry, stride, SPECIES_NAME_OFF, SPECIES_NAME_LEN)

    r = find_name_table(rom, "BULBASAUR", "IVYSAUR", SPECIES_NAME_LEN)
    if r:
        first_name, stride = r
        e0 = first_name - SPECIES_NAME_OFF - stride
        n_sp = count_species(e0 + stride, stride) + 1
        named = count_named(e0, stride, SPECIES_NAME_OFF, SPECIES_NAME_LEN, n_sp)
        out["species"] = {"addr": f"0x{e0:08X}", "stride": stride,
                          "count": n_sp, "named": named,
                          "evidence": [f"BULBASAUR@{first_name:#010x} IVYSAUR@+{stride:#x}; "
                                       f"entry = name - {SPECIES_NAME_OFF:#x}; id 0 = entry - stride",
                                       f"table size {n_sp} (highest id + 1), {named} named species; "
                                       "blank names are unused ids"]}
    r = find_pointer_table(rom, "POUND", "KARATE CHOP", "DOUBLE SLAP")
    if r:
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
    r = find_name_table(rom, "STENCH", "DRIZZLE", ABILITY_NAME_LEN)
    if r:
        first_name, stride = r
        e0 = first_name - stride
        out["abilities"] = {"addr": f"0x{e0:08X}", "stride": stride,
                            "count": count_inline(e0 + stride, stride, 0, ABILITY_NAME_LEN, 1024) + 1,
                            "evidence": [f"STENCH@{first_name:#010x} DRIZZLE@+{stride:#x}"]}
    r = find_name_table(rom, "POKé BALL", "GREAT BALL", ITEM_NAME_LEN)
    if r:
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
    if "species" in out and "moves" in out:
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
    return out
