"""Play-side engine constants on a vanilla (pret pokeemerald) layout (M6 task 9), each checked against pret.

pret source: `.scratch/pret/pokeemerald` (tests that parse it skip when it is absent); the line numbers below are
pret's. The Emerald ROM and the Gen 3 calc (node) are optional: their tests skip when missing."""
import importlib
import json
import re
import shutil
import struct
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from pipeline.battle import mechanics
from pipeline.battle.condition_discovery import (FIELD_PRIORS, STATUS3_PRIORS, VANILLA_STATUS3_PRIORS,
                                                 resolve_pairs)
from pipeline.battle.field import weather_from_ram
from pipeline.battle.mechanics import norm_move
from pipeline.battle.preview import (DEFENDING_TYPES, _type_of, coverage, defending_types, to_calc_move,
                                     to_calc_pokemon)
from pipeline.battle.preview_doubles import doubles_preview
from pipeline.battle.seats import MOVE_TARGET, MOVE_TARGET_KINDS
from pipeline.battle.state import (BOOST_KEYS, STATUS2_FIELDS, VANILLA_STATUS2_FIELDS, BattleMon, decode_battle_mon,
                                   decode_volatile, move_entry)
from pipeline.calc.service import CALC_DIR, CalcService
from pipeline.rom.engine import ENGINE_FACTS
from pipeline.rom.extract.battle_facts import ANCHORS, ANCHORS_VANILLA, find_move_target_bits
from pipeline.rom.profile import Profile, Symbol, load_reference
from pipeline.rom.tables import (CATEGORIES, TYPE_NAMES, VANILLA_SECONDARY, VANILLA_TYPE_NAMES, Move, type_list,
                                 type_name)
from tests.test_extract_battle_facts import FakeTables as TargetTables
from tests.test_field_tracker import WX, _Mem
from tests.test_preview import FakeCalc
from tests.test_preview_doubles import Tables as DoublesTables, field_state
from tests.test_tables_vanilla import emerald, needs_rom  # noqa: F401  (emerald is a fixture)

PRET = Path(__file__).resolve().parent.parent / ".scratch" / "pret" / "pokeemerald"
needs_pret = pytest.mark.skipif(not PRET.is_dir(), reason="pret/pokeemerald checkout (.scratch/pret) not present")
needs_calc = pytest.mark.skipif(shutil.which("node") is None or not (CALC_DIR / "node_modules").is_dir(),
                                reason="node or pipeline/calc/node_modules missing (npm ci --prefix pipeline/calc)")
VANILLA_SEED = load_reference("BPEE_vanilla").mechanics


def _defines(header: str) -> dict[str, int]:
    """`#define NAME <int or (1 << n)>` of a pret header (only the plain ones)."""
    out = {}
    for m in re.finditer(r"^#define (\w+)\s+(\d+|\(1 << \d+\))\s*(?://.*)?$", (PRET / header).read_text(), re.M):
        out[m.group(1)] = eval(m.group(2))          # noqa: S307 - a digit run or (1 << n) by the regex
    return out


# -- (1) status2 --------------------------------------------------------------------------------------------------

# pret include/constants/battle.h:129-155 (STATUS2_*): name -> (shift, width)
PRET_STATUS2 = {
    "confusion_turns": (0, 3), "flinched": (3, 1), "uproar_turns": (4, 3), "bide_turns": (8, 2),
    "lock_confuse_turns": (10, 2), "multiple_turns": (12, 1), "wrapped": (13, 3), "infatuated": (16, 4),
    "focus_energy": (20, 1), "transformed": (21, 1), "recharge": (22, 1), "rage": (23, 1), "substitute": (24, 1),
    "destiny_bond": (25, 1), "cant_escape": (26, 1), "nightmare": (27, 1), "cursed": (28, 1),
    "foresight": (29, 1), "defense_curl": (30, 1), "torment": (31, 1),
}
# the expansion table as it was before task 9 (git d4d44322): Seaglass must read it unchanged
EXPANSION_STATUS2 = (
    ("confusion_turns", 0, 3), ("flinched", 3, 1), ("uproar_turns", 4, 3), ("torment", 7, 1),
    ("bide_turns", 8, 2), ("lock_confuse_turns", 10, 2), ("multiple_turns", 12, 1), ("wrapped", 13, 1),
    ("powder", 14, 1), ("infatuated", 16, 4), ("defense_curl", 20, 1), ("transformed", 21, 1),
    ("recharge", 22, 1), ("rage", 23, 1), ("substitute", 24, 1), ("destiny_bond", 25, 1),
    ("cant_escape", 26, 1), ("nightmare", 27, 1), ("cursed", 28, 1), ("foresight", 29, 1),
    ("dragon_cheer", 30, 1), ("focus_energy", 31, 1),
)


def test_vanilla_status2_fields_are_pret_s():
    assert {n: (s, w) for n, s, w in VANILLA_STATUS2_FIELDS} == PRET_STATUS2
    names = {n for n, _, _ in VANILLA_STATUS2_FIELDS}
    assert not names & {"powder", "dragon_cheer"}                     # Gen 4+ / expansion only
    assert (mask := sum(((1 << w) - 1) << s for _, s, w in VANILLA_STATUS2_FIELDS)) == 0xFFFFFF7F
    assert mask & (1 << 7) == 0                                       # STATUS2_UNUSED (battle.h:136)


def test_decode_volatile_vanilla_bits():
    d = decode_volatile(1 << 20, vanilla=True)
    assert d["focus_energy"] and not d["defense_curl"] and not d["torment"]
    assert decode_volatile(1 << 30, vanilla=True)["defense_curl"]
    assert decode_volatile(1 << 31, vanilla=True)["torment"] and not decode_volatile(1 << 31, True)["focus_energy"]
    assert decode_volatile(1 << 7, vanilla=True) == decode_volatile(0, vanilla=True)    # the unused bit reads as nothing
    assert decode_volatile(5 << 13, vanilla=True)["wrapped"]                            # any of the 3 turn bits
    assert decode_volatile(1 << 15, vanilla=True)["wrapped"]                            # bit 15 is a wrapped bit
    assert decode_volatile(3 << 0, vanilla=True)["confusion_turns"] == 3
    assert decode_volatile(0b101 << 4, vanilla=True)["uproar_turns"] == 5
    assert decode_volatile(1 << 19, vanilla=True)["infatuated"]                         # STATUS2_INFATUATION bits 16-19


def test_expansion_status2_unchanged():
    assert STATUS2_FIELDS == EXPANSION_STATUS2
    assert decode_volatile(1 << 31)["focus_energy"] and decode_volatile(1 << 30)["dragon_cheer"]
    assert decode_volatile(1 << 7)["torment"] and decode_volatile(1 << 14)["powder"]
    assert decode_volatile(1 << 20)["defense_curl"] and not decode_volatile(1 << 20)["focus_energy"]
    assert decode_volatile(0xDEADBEEF) == decode_volatile(0xDEADBEEF, vanilla=False)


# -- (2) the BattlePokemon read -----------------------------------------------------------------------------------

# pret include/pokemon.h:261-298 BattlePokemon, size 0x58: u8 ability 0x20, u8 types[2] 0x21, u8 unknown 0x23
VLAY = {"species": 0x00, "attack": 0x02, "defense": 0x04, "speed": 0x06, "spAttack": 0x08, "spDefense": 0x0A,
        "moves": 0x0C, "ivs": 0x14, "statStages": 0x18, "ability": 0x20, "types": 0x21, "pp": 0x24, "hp": 0x28,
        "level": 0x2A, "friendship": 0x2B, "maxHP": 0x2C, "item": 0x2E, "nickname": 0x30, "personality": 0x48,
        "status1": 0x4C, "status2": 0x50}
WATER_GUN = Move(55, "WATER GUN", 11, 1, 40, 100, 25, effect_name="EFFECT_HIT", type_name="Water")


class VanillaStandIn:
    """What state.py reads off RomTables for a vanilla layout, without the ROM."""
    vanilla = True
    type_names = VANILLA_TYPE_NAMES

    def species(self, i): return NS(name="WINGULL", gender_ratio=127)
    def ability(self, i): return NS(name={51: "KEEN EYE"}[i])         # a u16 read of 0x20 would ask for 51 + (11 << 8)
    def item(self, i): raise AssertionError("no held item here")
    def move(self, i): return WATER_GUN


def _battle_mon(types: tuple[int, int], unused: int = 0, ability: int = 51) -> bytes:
    raw = bytearray(0x58)
    struct.pack_into("<H", raw, VLAY["species"], 309)                  # SPECIES_WINGULL (species.h:315)
    struct.pack_into("<H", raw, VLAY["hp"], 20)
    struct.pack_into("<H", raw, VLAY["maxHP"], 22)
    raw[VLAY["level"]] = 7
    raw[VLAY["statStages"]:VLAY["statStages"] + 8] = bytes([6] * 8)
    raw[VLAY["ability"]] = ability
    raw[VLAY["types"]:VLAY["types"] + 2] = bytes(types)
    raw[0x23] = unused
    struct.pack_into("<H", raw, VLAY["moves"], 55)
    raw[VLAY["pp"]] = 25
    struct.pack_into("<I", raw, VLAY["status2"], 1 << 20)             # focus energy
    return bytes(raw)


def test_battle_mon_water_flying_foe():
    m = decode_battle_mon(_battle_mon((11, 2)), VLAY, VanillaStandIn())   # TYPE_WATER 11, TYPE_FLYING 2 (pokemon.h:8,17)
    assert m.types == ["Water", "Flying"]
    assert m.ability == "KEEN EYE"
    assert m.moves[0]["type"] == "Water" and m.moves[0]["category"] == "Special"
    assert m.volatile["focus_energy"] and not m.volatile["torment"]       # status2 read with the vanilla bits
    assert (m.hp, m.max_hp, m.level) == (20, 22, 7)


def test_battle_mon_single_type_has_no_phantom_second_type():
    # a mono-typed mon stores the type twice; the unused byte at 0x23 reads 0 = Normal and must not be a type
    m = decode_battle_mon(_battle_mon((12, 12), unused=0), VLAY, VanillaStandIn())   # TYPE_GRASS 12
    assert m.types == ["Grass"]
    assert decode_battle_mon(_battle_mon((11, 11), unused=0), VLAY, VanillaStandIn()).types == ["Water"]
    assert decode_battle_mon(_battle_mon((11, 9)), VLAY, VanillaStandIn()).types == ["Water"]   # TYPE_MYSTERY 9 is no type
    assert decode_battle_mon(_battle_mon((0, 0)), VLAY, VanillaStandIn()).types == ["Normal"]    # a real Normal stays


def test_battle_mon_ability_zero_is_none():
    assert decode_battle_mon(_battle_mon((11, 2), ability=0), VLAY, VanillaStandIn()).ability == ""


# -- (3) RomTables on the Emerald ROM -----------------------------------------------------------------------------

@needs_rom
def test_move_type_names(emerald):
    _, _, t, _, _ = emerald
    assert t.vanilla and t.type_names is VANILLA_TYPE_NAMES
    assert t.move(t.move_id("Tackle")).type_name == "Normal"             # battle_moves.h: TYPE_NORMAL
    assert t.move(t.move_id("Flamethrower")).type_name == "Fire"         # TYPE_FIRE 10
    assert t.move(t.move_id("Surf")).type_name == "Water"                # TYPE_WATER 11
    assert t.move(t.move_id("Bite")).type_name == "Dark"                 # TYPE_DARK 17
    assert t.move(t.move_id("Bite")).type == 17 and TYPE_NAMES[17] == "Dragon"    # the raw id is not expansion's
    assert type_name(t, t.move(t.move_id("Flamethrower")).type) == "Fire"
    assert type_list(t, t.species(309).types) == ["Water", "Flying"]     # Wingull


@needs_rom
def test_secondary_effects_from_the_effect_id_and_chance(emerald):
    _, _, t, _, _ = emerald
    ids = json.loads((Path(mechanics.__file__).parent.parent / "rom" / "data"
                      / "expansion_1_9_3_move_effect_ids.json").read_text())["ids"]
    flame = t.move(t.move_id("Flamethrower"))             # EFFECT_BURN_HIT, secondaryEffectChance 10 (battle_moves.h)
    assert flame.effect_name == "EFFECT_BURN_HIT"
    assert flame.secondary == [{"effect": ids["MOVE_EFFECT_BURN"], "chance": 10, "self": False}]
    bite = t.move(t.move_id("Bite"))                      # EFFECT_FLINCH_HIT, chance 30
    assert bite.secondary == [{"effect": ids["MOVE_EFFECT_FLINCH"], "chance": 30, "self": False}]
    assert t.move(t.move_id("Tackle")).secondary == []
    assert t.move(t.move_id("Fly")).secondary == []       # Bounce's effect id, chance 0: no secondary
    # Overheat lowers the user's Sp. Atk (MOVE_EFFECT_SP_ATK_TWO_DOWN | AFFECTS_USER | CERTAIN)
    oh = t.move(t.move_id("Overheat")).secondary
    assert [(e["effect"], e["self"]) for e in oh] == [(ids["MOVE_EFFECT_SP_ATK_MINUS_2"], True)]


@needs_rom
def test_wrap_and_bind_are_binding(emerald):
    from pipeline.battle.hits import MOVE_EFFECT_WRAP, _binding
    _, _, t, _, _ = emerald
    for name in ("Wrap", "Bind"):                         # EFFECT_TRAP, secondaryEffectChance 100 (battle_moves.h)
        mv = t.move(t.move_id(name))
        assert mv.effect_name == "EFFECT_TRAP"
        assert mv.secondary == [{"effect": MOVE_EFFECT_WRAP, "chance": 100, "self": False}]
        assert _binding(mv)
    assert not _binding(t.move(t.move_id("Tackle")))


def test_vanilla_secondary_names_are_in_the_effect_vocabulary():
    ids = json.loads((Path(mechanics.__file__).parent.parent / "rom" / "data"
                      / "expansion_1_9_3_move_effect_ids.json").read_text())["ids"]
    for effect, (name, _) in VANILLA_SECONDARY.items():
        assert f"MOVE_EFFECT_{name}" in ids, (effect, name)           # Move.secondary is built from these ids
    assert VANILLA_SECONDARY["EFFECT_BURN_HIT"] == ("BURN", False)    # battle_scripts_1.s:362 setmoveeffect MOVE_EFFECT_BURN
    assert VANILLA_SECONDARY["EFFECT_FLINCH_HIT"] == ("FLINCH", False)     # :668 MOVE_EFFECT_FLINCH
    assert VANILLA_SECONDARY["EFFECT_TRAP"] == ("WRAP", False)


@needs_pret
def test_vanilla_secondary_matches_pret_scripts_and_covers_every_chance_move():
    script = (PRET / "data" / "battle_scripts_1.s").read_text()
    label_of = {m.group(2): m.group(1) for m in re.finditer(r"\.4byte (BattleScript_\w+)\s+@ (EFFECT_\w+)", script)}
    blocks = {m.group(1): m.group(2) for m in re.finditer(r"^(\w+)::\n((?:(?!^\w+::).*\n)*)", script, re.M)}

    def move_effect(label, seen=()):                       # setmoveeffect X, following one `goto BattleScript_Effect*`
        body = blocks.get(label, "")
        if m := re.search(r"setmoveeffect (.+)", body):
            return m.group(1).strip()
        if (g := re.search(r"goto (BattleScript_Effect\w+)", body)) and g.group(1) not in seen:
            return move_effect(g.group(1), seen + (label,))

    rename = {"SP_ATK_TWO_DOWN": "SP_ATK_MINUS_2"}        # pret's name for the id the expansion calls SP_ATK_MINUS_2
    checked = 0
    for effect, (name, user) in VANILLA_SECONDARY.items():
        got = move_effect(label_of[effect])
        if got is None:                                    # a script that picks the effect itself (Trap, Twineedle, ...)
            continue
        parts = [p.strip() for p in got.split("|")]
        base = parts[0].removeprefix("MOVE_EFFECT_")
        assert rename.get(base, base) == name, (effect, got)
        assert ("MOVE_EFFECT_AFFECTS_USER" in parts) == user, (effect, got)
        checked += 1
    assert checked >= 25
    # every move with a secondaryEffectChance has its effect in the table (Toxic and Swagger are status moves at 100)
    moves = (PRET / "src" / "data" / "battle_moves.h").read_text()
    chance = {}
    for m in re.finditer(r"\[(MOVE_\w+)\] =\s*\{(.*?)\n    \},", moves, re.S):
        eff = re.search(r"\.effect = (\w+)", m.group(2)).group(1)
        if int(re.search(r"secondaryEffectChance = (\d+)", m.group(2)).group(1)):
            chance.setdefault(eff, []).append(m.group(1))
    assert set(chance) - set(VANILLA_SECONDARY) == {"EFFECT_TOXIC", "EFFECT_SWAGGER"}


# -- (4) norm_move ------------------------------------------------------------------------------------------------

def test_norm_move_names_the_vanilla_type_itself():
    fire = Move(52, "EMBER", 10, 1, 40, 100, 25, type_name="Fire")      # pret TYPE_FIRE 10 (expansion 10 is ???)
    assert norm_move(fire)["type"] == "Fire"
    assert norm_move({"name": "EMBER", "type": 10, "category": 1, "type_name": "Fire"})["type"] == "Fire"
    assert norm_move(Move(52, "EMBER", 10, 1, 40, 100, 25))["type"] == "???"   # no type_name: the expansion table


def test_norm_move_expansion_unchanged():
    assert norm_move(Move(52, "Ember", 11, 1, 40, 100, 25))["type"] == "Fire"
    assert norm_move({"name": "Surf", "type": 12, "category": 1})["type"] == "Water"
    assert norm_move({"name": "Surf", "type": "Water", "category": "Special"})["type"] == "Water"
    assert norm_move(Move(1, "Tackle", 1, 0, 40, 100, 35))["category"] == "physical"


def test_type_helpers_by_layout():
    van, exp = NS(type_names=VANILLA_TYPE_NAMES), NS()                  # a stand-in with no type_names is expansion
    assert type_name(van, 9) == "???" and type_name(exp, 9) == "Steel"
    assert type_name(van, 10) == "Fire" and type_name(exp, 10) == "???" and type_name(exp, 11) == "Fire"
    assert type_name(van, 99, None) is None and type_name(van, 99) == "???"
    assert type_list(van, [11, 2]) == ["Water", "Flying"]
    assert type_list(van, [0, 0, 9]) == ["Normal", "Normal"]            # repeats kept, ??? left out
    assert type_list(exp, [1, 1, 10]) == ["Normal", "Normal"]
    assert type_list(exp, (12, 3)) == ["Water", "Flying"]
    assert _type_of(Move(1, "X", 10, 1, 40, 100, 5, type_name="Fire")) == "Fire"
    assert _type_of(Move(1, "X", 11, 1, 40, 100, 5)) == "Fire"
    assert len(defending_types(van)) == 17 and "Fairy" not in defending_types(van) and "???" not in defending_types(van)
    assert defending_types(exp) == DEFENDING_TYPES and "Fairy" in DEFENDING_TYPES


@needs_pret
def test_vanilla_type_ids_are_pret_s():
    ids = {k.removeprefix("TYPE_"): v for k, v in _defines("include/constants/pokemon.h").items()
           if re.fullmatch(r"TYPE_[A-Z]+", k) and v < 18}               # pokemon.h:6-23
    assert {i: ("???" if n == "MYSTERY" else n.title()) for n, i in ids.items()} == VANILLA_TYPE_NAMES


def test_coverage_by_a_vanilla_move_type():
    chart = {"Fire": {"Grass": 2.0, "Water": 0.5}, "Normal": {"Ghost": 0.0}}
    fire = Move(52, "EMBER", 10, 1, 40, 100, 25, type_name="Fire")      # id 10 is ??? on expansion
    out = coverage([fire], chart, ["Grass", "Water", "Ghost"])
    assert out["super_effective"] == ["Grass"] and out["resisted"] == ["Water"]


# -- (5) weather bits, MOVE_TARGET kinds ---------------------------------------------------------------------------

def _vprofile(**mech) -> Profile:
    return Profile(rom_id="t", sha1="", base="pokeemerald", layout="vanilla",
                   symbols={"gBattleWeather": Symbol(WX, 2, ["t"])}, mechanics={**VANILLA_SEED, **mech})


def test_weather_bits_come_from_the_vanilla_profile():
    p = _vprofile()
    assert {int(k): v for k, v in p.mechanics["weather_bits"].items()} == {   # battle.h:232-243 B_WEATHER_*
        0: "rain", 1: "rain", 2: "rain", 3: "sand", 4: "sand", 5: "sun", 6: "sun", 7: "hail"}
    got = {b: weather_from_ram(_Mem({WX: (1 << b).to_bytes(2, "little")}), p) for b in range(8)}
    assert got == {0: "rain", 1: "rain", 2: "rain", 3: "sand", 4: "sand", 5: "sun", 6: "sun", 7: "hail"}
    # the expansion's map differs (3 heavy rain, 5 sand): the profile's map is what the vanilla read uses
    assert mechanics.WEATHER_BITS[3] != "sand" and mechanics.WEATHER_BITS[5] != "sun"
    assert weather_from_ram(_Mem({WX: b"\0\0"}), p) is None


@needs_pret
def test_weather_bits_match_pret_header():
    d = _defines("include/constants/battle.h")
    kinds = {"RAIN": "rain", "SANDSTORM": "sand", "SUN": "sun", "HAIL": "hail"}
    want = {}
    for k, v in d.items():
        if m := re.fullmatch(r"B_WEATHER_(RAIN|SANDSTORM|SUN|HAIL)_(\w+)", k):
            want[v.bit_length() - 1] = kinds[m.group(1)]
    assert {int(k): v for k, v in VANILLA_SEED["weather_bits"].items()} == want


def test_move_target_kinds():
    assert "vanilla" in MOVE_TARGET_KINDS and "expansion" in MOVE_TARGET_KINDS
    assert "unknown" not in MOVE_TARGET_KINDS


def test_seed_move_targets_in_the_vanilla_profile():
    mt = VANILLA_SEED["move_targets"]
    assert mt["kind"] == "vanilla" and mt["evidence"] and "include/battle.h:46-53" in mt["evidence"][0]
    from pipeline.cli import VANILLA_SEED as SEEDED, _seed_vanilla_mechanics
    assert "move_targets" in SEEDED
    p = NS(mechanics={})
    _seed_vanilla_mechanics(p)
    assert p.mechanics["move_targets"]["kind"] == "vanilla"
    p = NS(mechanics={"move_targets": {"kind": "expansion"}})                     # a recorded value is kept
    _seed_vanilla_mechanics(p)
    assert p.mechanics["move_targets"]["kind"] == "expansion"


def test_move_target_bits_are_pret_s():
    # pret include/battle.h:46-53 (SELECTED 0, DEPENDS 1<<0, USER_OR_SELECTED 1<<1, RANDOM 1<<2, BOTH 1<<3, USER 1<<4,
    # FOES_AND_ALLY 1<<5, OPPONENTS_FIELD 1<<6); vanilla has no ALLY and no ALL_BATTLERS
    want = {"selected": 0, "depends": 1, "user_or_selected": 2, "random": 4, "both": 8, "user": 16,
            "foes_and_ally": 32, "opponents_field": 64}
    assert {k: MOVE_TARGET[k] for k in want} == want
    ev = VANILLA_SEED["move_targets"]["evidence"][0]
    assert "DEPENDS 1<<0, USER_OR_SELECTED 1<<1, RANDOM 1<<2, BOTH 1<<3, USER 1<<4, FOES_AND_ALLY 1<<5, " \
           "OPPONENTS_FIELD 1<<6" in ev


@needs_pret
def test_move_target_bits_match_pret_header():
    d = {k.removeprefix("MOVE_TARGET_").lower(): v for k, v in _defines("include/battle.h").items()
         if k.startswith("MOVE_TARGET_")}
    assert d == {"selected": 0, "depends": 1, "user_or_selected": 2, "random": 4, "both": 8, "user": 16,
                 "foes_and_ally": 32, "opponents_field": 64}
    assert all(MOVE_TARGET[k] == v for k, v in d.items())


def test_battle_facts_names_the_kind_by_layout():
    t = TargetTables(dict(ANCHORS_VANILLA))
    t.profile = NS(layout="vanilla")
    assert find_move_target_bits(t)["kind"] == "vanilla"
    assert find_move_target_bits(TargetTables(dict(ANCHORS)))["kind"] == "expansion"     # no vanilla profile


@needs_rom
def test_battle_facts_anchors_on_the_emerald_rom(emerald):
    _, _, t, _, _ = emerald
    out = find_move_target_bits(t)
    assert out["kind"] == "vanilla", out["evidence"]


class _KindTables(DoublesTables):
    def __init__(self, kind):
        self.profile = NS(mechanics={"move_targets": {"kind": kind}} if kind else {})


@pytest.mark.parametrize("kind,noted", [("vanilla", False), ("expansion", False), ("unknown", True), (None, True)])
def test_doubles_preview_accepts_the_kind(kind, noted):
    out = doubles_preview(field_state(), _KindTables(kind), FakeCalc(), screens={"picker"})
    assert any("MOVE_TARGET bits are not checked" in n for n in out["notes"]) is noted


# -- (6) STATUS3 priors -------------------------------------------------------------------------------------------

def _flip(item, side, base, bit, size=4, n=16):
    before = bytearray(n * 4)
    after = bytearray(before)
    idx = {"you": 0, "foe": 1}[side]
    struct.pack_into("<I", after, idx * size, 0)
    struct.pack_into("<I", after, idx * size, 1 << bit)
    return {"item": item, "side": side, "kind": None, "text": "t", "base": base, "before": before.hex(),
            "after": after.hex()}


def test_vanilla_status3_priors_are_pret_s():
    # pret include/constants/battle.h:158-177: LEECHSEED 2, MINIMIZED 8, CHARGED_UP 9, ROOTED 10, IMPRISONED_OTHERS 13,
    # MUDSPORT 16, WATERSPORT 17 (the Gen 4+ statuses do not exist)
    assert VANILLA_STATUS3_PRIORS == {"leech_seed": 1 << 2, "minimize": 1 << 8, "charge": 1 << 9, "ingrain": 1 << 10,
                                      "imprison": 1 << 13, "mud_sport": 1 << 16, "water_sport": 1 << 17}
    # on expansion these two bits are Gastro Acid and Embargo, and Mud / Water Sport are gFieldStatuses
    assert STATUS3_PRIORS["gastro_acid"] == 1 << 16 and STATUS3_PRIORS["embargo"] == 1 << 17
    assert FIELD_PRIORS["mud_sport"] == 1 << 3 and FIELD_PRIORS["water_sport"] == 1 << 4
    assert not set(VANILLA_STATUS3_PRIORS) & {"gastro_acid", "embargo", "aqua_ring", "magnet_rise", "heal_block"}


@needs_pret
def test_vanilla_status3_priors_match_pret_header():
    d = _defines("include/constants/battle.h")
    assert d["STATUS3_LEECHSEED"] == 1 << 2 and d["STATUS3_MINIMIZED"] == 1 << 8 and d["STATUS3_CHARGED_UP"] == 1 << 9
    assert d["STATUS3_ROOTED"] == 1 << 10 and d["STATUS3_IMPRISONED_OTHERS"] == 1 << 13
    assert d["STATUS3_MUDSPORT"] == 1 << 16 and d["STATUS3_WATERSPORT"] == 1 << 17
    assert d["SIDE_STATUS_SPIKES"] == 1 << 4
    assert not [k for k in d if "FIELD" in k and k.startswith("STATUS_FIELD")]      # no gFieldStatuses bits in pret


def test_mud_and_water_sport_resolve_to_gstatuses3_on_vanilla():
    base = 0x02024000
    pairs = [_flip("mud_sport", "you", base, 16), _flip("water_sport", "foe", base, 17)]
    out = resolve_pairs(pairs, _vprofile())
    assert out["gStatuses3"]["addr"] == base and out["gStatuses3"]["size"] == 16
    assert "gFieldStatuses" not in out and "gFieldStatuses" not in out["pending"]       # vanilla has none
    # the same flips on the default (expansion) read are not per-battler status3 bits
    ex = resolve_pairs(pairs)
    assert "gStatuses3" not in ex and "gFieldStatuses" in ex["pending"]
    # an expansion-only status is not a vanilla prior: nothing to resolve
    assert "gStatuses3" in resolve_pairs([_flip("gastro_acid", "you", base, 16)], _vprofile())["pending"]


def test_vanilla_weather_discovery_uses_the_profile_bits():
    word = 0x02025000

    def weather(item, bit, base=word):
        before, after = bytearray(8), bytearray(8)
        struct.pack_into("<H", after, 2, 1 << bit)
        return {"item": item, "side": None, "kind": None, "text": "t", "base": base,
                "before": before.hex(), "after": after.hex()}
    calm = {"item": "leech_seed", "side": "you", "kind": None, "text": "t", "base": word,
            "before": bytes(8).hex(), "after": bytes(8).hex()}
    pairs = [weather("weather_sun", 5), calm]                   # B_WEATHER_SUN_TEMPORARY is bit 5 (battle.h:239)
    assert resolve_pairs(pairs, _vprofile())["gBattleWeather"]["addr"] == word + 2
    assert "gBattleWeather" not in resolve_pairs(pairs)         # on the expansion map bit 5 is sand, not sun


# -- (7) the Gen 3 damage calc ------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def gen3(emerald):
    rom, prof, t, _, _ = emerald
    svc = CalcService(type_chart=t.type_chart(), gen=3)
    yield t, svc
    svc.close()


def _bm(t, sid, types, base=None):
    sp = t.species(sid)
    mon = BattleMon(species_id=sid, name=sp.name, level=50, hp=200, max_hp=200,
                    status={"name": None, "sleep_turns": 0, "toxic_counter": 0}, types=types, ability="",
                    stats={"atk": 100, "def": 100, "spe": 100, "spa": 100, "spd": 100},
                    boosts=dict.fromkeys(BOOST_KEYS, 0), moves=[], nature="Hardy",
                    ivs=dict.fromkeys(("hp", "atk", "def", "spe", "spa", "spd"), 31))
    spec = to_calc_pokemon(mon, t)
    if base:
        spec["overrides"]["baseStats"] = {**spec["overrides"]["baseStats"], **base}
    return spec


def _move(t, name):
    return to_calc_move(move_entry(t, t.move_id(name), 10))


@needs_rom
def test_type_chart_is_gen3_by_name(emerald):
    _, _, t, _, _ = emerald
    c = t.type_chart()                          # pret src/battle_main.c gTypeEffectiveness (:347, :446)
    assert c["Water"]["Fire"] == 2.0 and c["Fire"]["Water"] == 0.5
    assert c["Normal"]["Ghost"] == 0.0 and c["Ghost"]["Normal"] == 0.0
    assert c["Ghost"]["Steel"] == 0.5 and c["Dark"]["Steel"] == 0.5       # Gen 3: Steel resists Ghost and Dark
    # the types vanilla lacks are inert (RomTables.type_chart: 1.0)
    assert all(c[a].get(d, 1.0) == 1.0 for a in ("Fairy", "Stellar") for d in c) and c["Water"]["Fairy"] == 1.0


@needs_rom
@needs_calc
def test_gen3_calc_type_effectiveness(gen3):
    t, svc = gen3
    att = _bm(t, 277, ["Grass"])
    dmg = lambda mv, types: svc.calc(att, _bm(t, 277, types), _move(t, mv))["max"]   # noqa: E731
    neutral, vs_fire = dmg("Water Gun", ["Normal"]), dmg("Water Gun", ["Fire"])
    assert neutral > 0 and abs(vs_fire - 2 * neutral) <= 2                  # Water vs Fire x2 (battle_main.c:347)
    assert dmg("Tackle", ["Ghost"]) == 0 and dmg("Tackle", ["Normal"]) > 0   # Normal vs Ghost: no effect (:446)
    assert dmg("Water Gun", ["Water"]) < neutral                             # resisted


@needs_rom
@needs_calc
def test_gen3_category_follows_the_type(gen3):
    t, svc = gen3
    # include/battle.h:466 IS_TYPE_PHYSICAL(type) = type < TYPE_MYSTERY: Ghost (7) physical, Dark (17) special
    assert CATEGORIES[t.move(t.move_id("Lick")).category] == "Physical"
    assert CATEGORIES[t.move(t.move_id("Bite")).category] == "Special"
    assert CATEGORIES[t.move(t.move_id("Shadow Ball")).category] == "Physical"
    assert CATEGORIES[t.move(t.move_id("Crunch")).category] == "Special"
    phys, spec = {"atk": 200, "spa": 20}, {"atk": 20, "spa": 200}           # base stats: a physical vs a special attacker
    foe = _bm(t, 277, ["Grass"])
    dmg = lambda mv, base: svc.calc(_bm(t, 277, ["Grass"], base), foe, _move(t, mv))["max"]   # noqa: E731
    assert dmg("Lick", phys) > 2 * dmg("Lick", spec)                          # Ghost: Attack
    assert dmg("Bite", spec) > 2 * dmg("Bite", phys)                          # Dark: Sp. Atk
    assert dmg("Tackle", phys) > 2 * dmg("Tackle", spec) and dmg("Water Gun", spec) > 2 * dmg("Water Gun", phys)


# -- SETUP_STAGES: Gen 3 values pret contradicts, through setup_stages(3) ------------------------------------------

# pret pokeemerald battle_scripts_1.s / battle_script_commands.c (.scratch/pret/pokeemerald)
EXPANSION_SETUP = {"EFFECT_MINIMIZE": {"eva": 2}, "EFFECT_STOCKPILE": {"def": 1, "spd": 1}, "EFFECT_CHARGE": {"spd": 1}}


def test_minimize_is_plus_one_evasion_in_gen3():
    # battle_scripts_1.s:1479 setstatchanger STAT_EVASION, 1
    assert mechanics.setup_stages(3)["EFFECT_MINIMIZE"] == {"eva": 1}


def test_stockpile_raises_nothing_in_gen3():
    # battle_script_commands.c Cmd_stockpile:6850 only counts; Spit Up / Swallow read the counter
    assert "EFFECT_STOCKPILE" not in mechanics.setup_stages(3)


def test_charge_raises_nothing_in_gen3():
    # battle_scripts_1.s:2297 setcharge: STATUS3_CHARGED_UP only
    assert "EFFECT_CHARGE" not in mechanics.setup_stages(3)


@pytest.mark.parametrize("gen", [4, 9])
def test_setup_stages_gen4_plus_is_the_table(gen):
    assert mechanics.setup_stages(gen) is mechanics.SETUP_STAGES
    assert {e: mechanics.SETUP_STAGES[e] for e in EXPANSION_SETUP} == EXPANSION_SETUP


def test_gen3_setup_stages_keep_every_other_effect():
    g3 = mechanics.setup_stages(3)
    assert {e: st for e, st in g3.items() if e not in EXPANSION_SETUP} == \
        {e: st for e, st in mechanics.SETUP_STAGES.items() if e not in EXPANSION_SETUP}


def test_import_time_effect_map_is_the_expansion_table():
    for e, st in EXPANSION_SETUP.items():
        assert mechanics.EFFECT_MAP[e] == ("raise", st)


def test_raised_follows_the_generation():
    assert mechanics.raised({}, "EFFECT_MINIMIZE", "") == {"eva": 2}
    assert mechanics.raised({}, "EFFECT_MINIMIZE", "", 9) == {"eva": 2}
    assert mechanics.raised({}, "EFFECT_MINIMIZE", "", 3) == {"eva": 1}


def test_status_move_check_minimize_by_gen():
    from tests.test_mechanics import KNOWN, mon, mv
    m = mv("Minimize", category="Status", effect="EFFECT_MINIMIZE")
    assert "eva +0 -> +2" in mechanics.status_move_check(mon(), mon(), m, KNOWN, mechanics.rules_for({"gen": 9}))["why"]
    assert "eva +0 -> +1" in mechanics.status_move_check(mon(), mon(), m, KNOWN, mechanics.rules_for({"gen": 3}))["why"]
    charge = mv("Charge", category="Status", effect="EFFECT_CHARGE")   # no stat to raise in Gen 3: not a raise
    assert "raises: spd" in mechanics.status_move_check(mon(), mon(), charge, KNOWN, mechanics.rules_for({"gen": 9}))["why"]
    assert "raises" not in mechanics.status_move_check(mon(), mon(), charge, KNOWN, mechanics.rules_for({"gen": 3}))["why"]


def test_foe_minimize_preview_follows_the_profile_gen(monkeypatch):
    from pipeline.rom.tables import Move
    from tests import test_preview as tp
    monkeypatch.setitem(tp.MOVES, 27, Move(27, "Minimize", tp.NORMAL, tp.STAT, 0, 0, 20, effect_name="EFFECT_MINIMIZE"))
    monkeypatch.setitem(tp.MOVES, 24, Move(24, "Charge", tp.ELEC, tp.STAT, 0, 0, 20, effect_name="EFFECT_CHARGE"))

    def if_used(gen, move):
        out = tp.battle_preview(tp.state(tp.bmon(1), tp.bmon(3, moves=(27, 24, 1), ability="")), tp.T, tp.FakeCalc(),
                                rules=mechanics.rules_for({"gen": gen}))
        return next(r for r in out["theirs"] if r["move"] == move).get("if_used")
    assert if_used(3, "Minimize")["boosts"] == {"eva": 1}
    assert if_used(9, "Minimize")["boosts"] == {"eva": 2}
    assert if_used(9, "Charge")["boosts"] == {"spd": 1}
    assert if_used(3, "Charge") is None


# -- (8) the engine inventory -------------------------------------------------------------------------------------

@pytest.mark.parametrize("module", sorted(ENGINE_FACTS))
def test_engine_facts_modules_import(module):
    assert importlib.import_module(module)
    assert ENGINE_FACTS[module]


def test_engine_facts_name_the_task9_constants():
    for module, needle in (("pipeline.battle.state", "VANILLA_STATUS2_FIELDS"),
                           ("pipeline.battle.condition_discovery", "VANILLA_STATUS3_PRIORS"),
                           ("pipeline.rom.tables", "VANILLA_SECONDARY"),
                           ("pipeline.battle.seats", "MOVE_TARGET_KINDS")):
        assert needle in ENGINE_FACTS[module]
        assert hasattr(importlib.import_module(module), needle)
