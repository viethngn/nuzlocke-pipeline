"""Play-side battle RAM on pokeemerald-expansion 1.15.2 (Heart & Soul v2.0.6), on synthetic RAM built from the compiled
offsets in pipeline/rom/data/layout_expansion_1_15_2.json (no live battle). Expected values:
.superpowers/sdd/expansion-1-15/inventory.md section D. Tests that parse the 1.15.2 headers skip when .scratch/exp1152
or .scratch/hns is absent."""
import re
import struct
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from pipeline.battle import mechanics
from pipeline.battle.condition_discovery import STATUS3_PRIORS, resolve_pairs
from pipeline.battle.field import weather_from_ram
from pipeline.battle.state import VOLATILES_FIELDS, decode_battle_mon
from pipeline.rom.discover import step_battle_ram
from pipeline.rom.discover.battle import WINDOW
from pipeline.rom.engine import load_engine_data
from pipeline.rom.layout import load_layout
from pipeline.rom.profile import Profile, Symbol
from pipeline.rom.tables import Move
from tests import test_discover_battle as tdb
from tests.test_field_tracker import WX, _Mem

HNS = "pokemon-hns-79ee6df0"
ENGINE = "pokeemerald-expansion 1.15.2"
SCRATCH = Path(__file__).resolve().parent.parent / ".scratch"
needs_src = pytest.mark.skipif(not (SCRATCH / "exp1152").is_dir() or not (SCRATCH / "hns").is_dir(),
                               reason=".scratch/exp1152 and .scratch/hns checkouts not present")


def _profile(**kw) -> Profile:
    return Profile(HNS, "", "pokeemerald", "expansion", mechanics={"engine": ENGINE}, **kw)


L = load_layout(_profile()).structs
BP, VOL = L["battle_pokemon"], L["volatiles"]
# the discovered-layout names state.py reads, at the compiled offsets
LAY = {"species": BP["species"], "attack": BP["attack"], "defense": BP["defense"], "speed": BP["speed"],
       "spAttack": BP["sp_attack"], "spDefense": BP["sp_defense"], "moves": BP["moves"], "ivs": BP["hp_iv"][0],
       "statStages": BP["stat_stages"], "ability": BP["ability"], "types": BP["types"], "pp": BP["pp"], "hp": BP["hp"],
       "level": BP["level"], "maxHP": BP["max_hp"], "item": BP["item"], "nickname": BP["nickname"],
       "personality": BP["personality"], "status1": BP["status1"], "status2": BP["volatiles"], "otId": BP["ot_id"]}


def _bits(**members) -> int:
    """A Volatiles block as one int with each member set to its value."""
    v = 0
    for m, x in members.items():
        byte, bit, width = VOL[m]
        assert x < 1 << width
        v |= x << (8 * byte + bit)
    return v


# -- BattlePokemon and Volatiles -----------------------------------------------------------------------------------

def test_battle_pokemon_is_136_with_volatiles_at_0x54():
    """inventory D: sizeof 136 (hns include/pokemon.h:337), status1 0x50, Volatiles (44 bytes) 0x54, otId 0x80."""
    assert BP["size"] == 136 and BP["status1"] == 0x50 and BP["volatiles"] == 0x54 and VOL["size"] == 44
    assert (BP["ot_id"], BP["met_level"], BP["is_shiny"]) == (0x80, 0x84, 0x85)


def test_volatiles_bits_are_the_inventory_s():
    """inventory D, bit numbers from 0x54 (hns include/pokemon.h:327)."""
    def at(m):
        byte, bit, width = VOL[m]
        return 8 * byte + bit, width
    want = {"confusionTurns": (0, 3), "flinched": (3, 1), "uproarTurns": (4, 3), "torment": (7, 1),
            "bideTurns": (8, 2), "rampageTurns": (10, 3), "multipleTurns": (13, 1), "wrapped": (14, 1),
            "wrappedBy": (16, 4), "powder": (30, 1), "infatuation": (32, 4), "defenseCurl": (36, 1),
            "transformed": (37, 1), "rage": (38, 1), "substitute": (39, 1), "destinyBond": (40, 2),
            "escapePrevention": (42, 1), "nightmare": (43, 1), "cursed": (44, 1), "foresight": (45, 1),
            "dragonCheer": (46, 1), "focusEnergy": (47, 1), "leechSeed": (65, 4), "minimize": (72, 1),
            "chargeTimer": (73, 2), "root": (75, 1), "imprison": (78, 1), "gastroAcid": (80, 1), "embargo": (81, 1),
            "smackDown": (82, 1), "telekinesis": (83, 1), "miracleEye": (84, 1), "magnetRise": (85, 1),
            "healBlock": (86, 1), "aquaRing": (87, 1), "laserFocus": (88, 1)}
    assert {m: at(m) for m in want} == want


def test_every_volatile_member_is_in_the_layout_and_every_status3_fact_is_read():
    assert all(m in VOL for _, m in VOLATILES_FIELDS)
    names = [n for n, _ in VOLATILES_FIELDS]
    assert len(names) == len(set(names)) and set(STATUS3_PRIORS) <= set(names)


class Tables115:
    """What state.py reads off RomTables for the 1.15.2 layout, without the ROM."""
    vanilla = False
    from_layout = True
    _L = L

    def species(self, i): return NS(name="CHIKORITA", gender_ratio=31)
    def ability(self, i): return NS(name="OVERGROW")
    def item(self, i): raise AssertionError("no held item here")
    def move(self, i): return Move(33, "TACKLE", 0, 0, 40, 100, 35, effect_name="EFFECT_HIT", type_name="Normal")


def _battle_mon(vol: int, status1: int = 0) -> bytes:
    raw = bytearray(BP["size"])
    struct.pack_into("<H", raw, LAY["species"], 152)
    struct.pack_into("<HH", raw, LAY["hp"], 20, 0)
    struct.pack_into("<H", raw, LAY["maxHP"], 22)
    raw[LAY["level"]] = 7
    raw[LAY["statStages"]:LAY["statStages"] + 8] = bytes([6] * 8)
    struct.pack_into("<H", raw, LAY["ability"], 65)
    raw[LAY["types"]:LAY["types"] + 3] = bytes([12, 12, 0])
    struct.pack_into("<H", raw, LAY["moves"], 33)
    raw[LAY["pp"]] = 35
    struct.pack_into("<I", raw, LAY["status1"], status1)
    raw[LAY["status2"]:LAY["status2"] + VOL["size"]] = vol.to_bytes(VOL["size"], "little")
    struct.pack_into("<I", raw, LAY["otId"], 0xFFFFFFFF)          # the next field must not leak into the volatiles
    return bytes(raw)


def test_volatiles_decode_from_the_layout():
    vol = _bits(confusionTurns=3, rampageTurns=4, substitute=1, infatuation=2, focusEnergy=1, leechSeed=2,
                rechargeTimer=1, chargeTimer=2, root=1, laserFocus=1, escapePrevention=1, destinyBond=2)
    m = decode_battle_mon(_battle_mon(vol, status1=1 << 4), LAY, Tables115())
    v = m.volatile
    assert m.status["name"] == "brn"
    assert v["confusion_turns"] == 3 and v["lock_confuse_turns"] == 4
    for k in ("substitute", "infatuated", "focus_energy", "leech_seed", "recharge", "charge", "ingrain",
              "laser_focus", "cant_escape", "destiny_bond"):
        assert v[k] is True, k
    for k in ("flinched", "wrapped", "powder", "torment", "minimize", "aqua_ring", "smack_down", "magnet_rise"):
        assert v[k] is False, k
    assert set(v) == {n for n, _ in VOLATILES_FIELDS} | {"sky_dropped"}


def test_volatiles_are_not_read_as_status2():
    """Substitute is bit 39 of Volatiles; the 1.9.3 status2 u32 has substitute at 24 and focus energy at 31."""
    v = decode_battle_mon(_battle_mon(_bits(substitute=1)), LAY, Tables115()).volatile
    assert v["substitute"] and not v["focus_energy"]
    assert decode_battle_mon(_battle_mon(0), LAY, Tables115()).volatile == dict.fromkeys(
        [*(n for n, _ in VOLATILES_FIELDS), "sky_dropped"], False) | {"confusion_turns": 0, "uproar_turns": 0, "bide_turns": 0,
                                                   "lock_confuse_turns": 0}


# -- weather, side and field priors ----------------------------------------------------------------------------------

def test_weather_bits_on_1_15_2():
    p = _profile(symbols={"gBattleWeather": Symbol(WX, 2, ["t"])})
    got = {b: weather_from_ram(_Mem({WX: (1 << b).to_bytes(2, "little")}), p) for b in range(10)}
    assert got == {0: "rain", 1: "heavy_rain", 2: "rain", 3: "sun", 4: "harsh_sun", 5: "sand", 6: "hail", 7: "snow",
                   8: None, 9: "strong_winds"}          # fog (8) has no name, as on 1.9.3
    # 1.9.3 and no engine keep the old map: bit 3 is heavy rain there
    for mech in ({"engine": "pokeemerald-expansion 1.9.3"}, {}):
        q = Profile("x", "", "pokeemerald", "expansion", symbols=p.symbols, mechanics=mech)
        assert weather_from_ram(_Mem({WX: (1 << 3).to_bytes(2, "little")}), q) == "heavy_rain"


def _enum(path: Path, name: str) -> list[str]:
    body = re.search(rf"enum {name}\s*\{{(.*?)\}};", path.read_text(), re.S).group(1)
    return [m.group(1) for m in re.finditer(r"^\s*(\w+)\s*,", body, re.M)]


@needs_src
@pytest.mark.parametrize("tree", ["exp1152", "hns"])
def test_weather_bits_match_the_header(tree):
    order = _enum(SCRATCH / tree / "include/constants/battle.h", "BattleWeather")
    kinds = {"BATTLE_WEATHER_RAIN": "rain", "BATTLE_WEATHER_RAIN_PRIMAL": "heavy_rain",
             "BATTLE_WEATHER_RAIN_DOWNPOUR": "rain", "BATTLE_WEATHER_SUN": "sun", "BATTLE_WEATHER_SUN_PRIMAL": "harsh_sun",
             "BATTLE_WEATHER_SANDSTORM": "sand", "BATTLE_WEATHER_HAIL": "hail", "BATTLE_WEATHER_SNOW": "snow",
             "BATTLE_WEATHER_STRONG_WINDS": "strong_winds"}
    assert mechanics.weather_bits(_profile()) == {order.index(k): v for k, v in kinds.items()}
    assert "BATTLE_WEATHER_FOG" in order


@needs_src
@pytest.mark.parametrize("tree", ["exp1152", "hns"])
def test_side_status_tailwind_is_bit_4_and_spikes_is_gone(tree):
    h = (SCRATCH / tree / "include/constants/battle.h").read_text()
    assert re.search(r"#define SIDE_STATUS_TAILWIND\s+\(1 << 4\)", h)
    assert "SIDE_STATUS_SPIKES" not in h and "HAZARDS_SPIKES" in h
    assert "gStatuses3" not in (SCRATCH / tree / "include/battle.h").read_text()


def _flip(item, side, base, bit, size=4, n=16):
    before, after = bytearray(n * 4), bytearray(n * 4)
    struct.pack_into("<I", after, {"you": 0, "foe": 1}[side] * size, 1 << bit)
    return {"item": item, "side": side, "kind": None, "text": "t", "base": base, "before": before.hex(),
            "after": after.hex()}


def test_discovery_priors_on_1_15_2():
    base = 0x02024000
    p = _profile()
    # 1.9.3 status3 pairs resolve gStatuses3 there; on 1.15.2 the symbol does not exist
    pairs = [_flip("leech_seed", "you", base, 2), _flip("leech_seed", "foe", base, 2)]
    assert resolve_pairs(pairs)["gStatuses3"]["addr"] == base
    out = resolve_pairs(pairs, p)
    assert "gStatuses3" not in out and "not on this engine" in out["pending"]["gStatuses3"]
    # a Spikes pair that flips bit 4 is Tailwind on 1.15.2: no side-status symbol from it
    spikes = [_flip("spikes", "you", base, 4), _flip("spikes", "foe", base, 4)]
    assert "gSideStatuses" in resolve_pairs(spikes)
    assert "gSideStatuses" not in resolve_pairs(spikes, p)
    tailwind = [_flip("tailwind", "you", base, 4), _flip("tailwind", "foe", base, 4)]
    assert resolve_pairs(tailwind, p)["gSideStatuses"]["addr"] == base


def test_weather_discovery_uses_the_1_15_2_bits():
    word = 0x02025000
    before, after = bytearray(8), bytearray(8)
    struct.pack_into("<H", after, 2, 1 << 3)                       # BATTLE_WEATHER_SUN is 3 on 1.15.2
    sun = {"item": "weather_sun", "side": None, "kind": None, "text": "t", "base": word,
           "before": before.hex(), "after": after.hex()}
    calm = {"item": "leech_seed", "side": "you", "kind": None, "text": "t", "base": word,
            "before": bytes(8).hex(), "after": bytes(8).hex()}
    assert resolve_pairs([sun, calm], _profile())["gBattleWeather"]["addr"] == word + 2
    assert "gBattleWeather" not in resolve_pairs([sun, calm])      # 1.9.3: bit 3 is heavy rain


# -- MOVE_EFFECT names by engine (mechanics._ID carry) ---------------------------------------------------------------

def test_secondary_names_take_the_engine_s_ids():
    ids = load_engine_data("move_effect_ids", _profile())["ids"]
    r = mechanics.rules_for(_profile())
    mon = NS(ability="", item=None, status={}, volatile={}, types=["Normal"])
    mv = {"name": "x", "type": "Normal", "category": "special", "power": 60, "accuracy": 100,
          "secondary": [{"effect": ids["MOVE_EFFECT_ALL_STATS_UP"], "chance": 10, "self": True}]}
    assert ids["MOVE_EFFECT_ALL_STATS_UP"] == 34          # 35 on 1.9.3; 34 there is NIGHTMARE
    assert mechanics.secondary_summary(mon, mon, mv, r) == ["10% self all stats +1"]
    assert mechanics.secondary_summary(mon, mon, mv, mechanics.rules_for(None)) == ["10% self nightmare"]
    assert "effect_names" not in mechanics.rules_for(Profile("x", "", "pokeemerald", "expansion",
                                                             mechanics={"engine": "pokeemerald-expansion 1.9.3"}))


def test_module_level_effect_ids_hold_on_1_15_2():
    """_FLINCH, _CONFUSION and the status ids stay module-level: 1.15.2 keeps their numbers."""
    ids = load_engine_data("move_effect_ids", _profile())["ids"]
    for n in ("FLINCH", "CONFUSION", "SLEEP", "POISON", "BURN", "FREEZE", "PARALYSIS", "TOXIC", "FROSTBITE"):
        assert ids[f"MOVE_EFFECT_{n}"] == mechanics._ID[f"MOVE_EFFECT_{n}"], n


# -- discovery of the larger block ------------------------------------------------------------------------------------

def test_step_battle_ram_reads_the_136_byte_block():
    """otId sits at 0x80, past the 1.9.3 window (0x80): discovery takes the window from the 1.15.2 layout."""
    assert BP["ot_id"] >= WINDOW
    c = tdb.BattleSim()
    off = tdb.BMONS - tdb.EW
    c.ew[off:off + BP["size"]] = tdb.bmon(LAY, BP["size"], c.lead, ability=66)
    c.ew[off + BP["size"]:off + 2 * BP["size"]] = tdb.bmon(LAY, BP["size"], c.enemy, ability=67, types=(12, 12, 0))

    class T(tdb.Tables):
        profile = _profile()
    out = tdb._out()
    assert step_battle_ram(c, lambda q: "", "expansion", T(), out), out.pending
    got = out.layouts["BattlePokemon"]
    assert out.layouts["BattlePokemon.stride"] == 136 and out.symbols["gBattleMons"].size == 4 * 136
    assert (got["otId"], got["status1"], got["status2"]) == (0x80, 0x50, 0x54)
    assert {k: got[k] for k in LAY} == LAY


# -- fix round 1: Sky Drop, the actor's RAM traps, discovery on an engine without gStatuses3 --------------------------

def test_sky_drop_from_semi_invulnerable():
    from pipeline.battle.state import STATE_SKY_DROP
    assert decode_battle_mon(_battle_mon(_bits(semiInvulnerable=STATE_SKY_DROP)), LAY, Tables115()).volatile[
        "sky_dropped"] is True
    assert decode_battle_mon(_battle_mon(_bits(semiInvulnerable=3)), LAY, Tables115()).volatile[
        "sky_dropped"] is False                                    # STATE_ON_AIR: the dropper, not the target


@needs_src
@pytest.mark.parametrize("tree", ["exp1152", "hns"])
def test_state_sky_drop_matches_the_header(tree):
    from pipeline.battle.state import STATE_SKY_DROP
    order = re.search(r"enum SemiInvulnerableState\s*\{(.*?)\};",
                      (SCRATCH / tree / "include/constants/battle.h").read_text(), re.S).group(1)
    assert [m.group(1) for m in re.finditer(r"(STATE_\w+)", order)].index("STATE_SKY_DROP") == STATE_SKY_DROP


def _actor_115():
    from tests.test_actor import mk, simple_turn
    f, a = mk(simple_turn())
    a.profile.mechanics["engine"] = ENGINE
    return a


def test_ram_traps_keep_the_volatiles_read_after_a_restart():
    a = _actor_115()
    a._items_unread = True                                         # a restart lost the text
    st = NS(player=NS(volatile={"ingrain": True, "sky_dropped": False}), field={})
    a._ram_traps(st)
    assert st.player.volatile == {"ingrain": True, "sky_dropped": False}
    # the same 1.15.2 actor with an empty volatile dict (no Volatiles read) and no gStatuses3: still unknown, as before
    st = NS(player=NS(volatile={}), field={})
    a._ram_traps(st)
    assert st.player.volatile == {"ingrain": None, "sky_dropped": None}


def test_discovery_snapshots_stop_without_gstatuses3():
    from pipeline.battle.actor import BattleActor
    from pipeline.rom.profile import Symbol as Sym
    a = _actor_115()
    p = a.profile
    p.symbols["gBattleWeather"] = Sym(0x100, 2, ["t"])
    assert BattleActor(a.client, p, a.tables)._snap_ok is False
    p.mechanics["engine"] = "pokeemerald-expansion 1.9.3"           # 1.9.3 still wants gStatuses3
    assert BattleActor(a.client, p, a.tables)._snap_ok is True


def test_disable_structs_are_not_on_1_15_2():
    assert "not on this engine" in resolve_pairs([], _profile())["pending"]["gDisableStructs"]
    assert "needs value pairs" in resolve_pairs([])["pending"]["gDisableStructs"]
    assert "needs value pairs" in resolve_pairs([], _profile())["pending"]["gSideTimers"]   # still there


def test_engine_facts_name_the_actor():
    from pipeline.rom.engine import ENGINE_FACTS
    assert "gStatuses3" in ENGINE_FACTS["pipeline.battle.actor"]


# -- Task 9: moves and items in play (D-533) -------------------------------------------------------------------------

def _mv(name="x", target="TARGET_SELECTED", **kw) -> Move:
    """A 1.15.2 Move: `target` the raw enum, `target_name` its name (the layout's move.targets)."""
    targets = L["move"]["targets"]
    return Move(1, name, 0, 0, 40, 100, 10, target=targets[target], target_name=target, **kw)


def test_move_targets_by_name_on_1_15_2():
    """exp1152 src/battle_controller_player.c HandleInputChooseMove; inventory A3 (Pound target 1 = SELECTED)."""
    from pipeline.battle import seats
    assert mechanics.target_of(_mv()) == "TARGET_SELECTED" and _mv().target == 1
    assert mechanics.target_of(Move(1, "x", 0, 0, 40, 100, 10, target=8)) == 8          # 1.9.3: the bits
    full, lone = {0, 1, 2, 3}, {0, 1}
    assert seats.screen_for("TARGET_SELECTED", 0, lone) == "picker"       # 1.15.2 keeps the picker with one foe left
    assert seats.screen_for(0, 0, lone) is None                           # 1.9.3 skips it
    assert seats.screen_for("TARGET_USER_AND_ALLY", 0, full) == "show_targets"
    assert seats.hits("TARGET_USER_AND_ALLY", 0, full) == [0, 2]
    assert seats.screen_for("TARGET_FIELD", 0, full) == "show_field" and seats.hits("TARGET_FIELD", 0, full) == [0, 1, 2, 3]
    assert seats.screen_for("TARGET_USER_OR_ALLY", 0, full) == "picker"
    assert seats.reachable("TARGET_USER_OR_ALLY", 0, full) == {0, 2}
    assert seats.screen_for("TARGET_USER_OR_ALLY", 0, lone) is None and seats.hits("TARGET_USER_OR_ALLY", 0, lone) == [0]
    assert seats.reachable("TARGET_OPPONENT", 0, full) == {1, 3}           # Me First: foes only
    assert seats.reachable("TARGET_SMART", 0, full) == {1, 2, 3}
    assert seats.hits("TARGET_BOTH", 0, full) == [1, 3] and seats.spread("TARGET_FOES_AND_ALLY")
    assert not seats.spread("TARGET_OPPONENTS_FIELD") and seats.spread(8) and not seats.spread(64)
    assert "enum" in seats.MOVE_TARGET_KINDS


def test_move_target_overrides_by_name():
    """GetBattlerMoveTargetType (exp1152 src/battle_util.c:9545): Curse by a non-Ghost targets its user; a terrain move
    that may hit both foes is unknown under a terrain (its argument is not read)."""
    from pipeline.battle.seats import move_target
    mon = NS(types=["Normal"], name="Snorlax")
    assert move_target(_mv("Curse", "TARGET_SELECTED"), mon, None) == "TARGET_USER"
    tb = _mv("Expanding Force", effect_name="EFFECT_TERRAIN_BOOST")
    assert move_target(tb, mon, {"known": True, "terrain": "psychic"}) is None
    assert move_target(tb, mon, None) is None
    assert move_target(tb, mon, {"known": True, "terrain": None}) == "TARGET_SELECTED"


def test_aimed_at_a_pokemon_by_name():
    """status_move_check / misses_hidden read 1.15.2 names: Haze (TARGET_FIELD) aims at no Pokemon."""
    assert mechanics._off_target("TARGET_FIELD") and mechanics._off_target("TARGET_USER_AND_ALLY")
    assert not mechanics._off_target("TARGET_OPPONENT") and not mechanics._off_target(0)
    mon = NS(ability="", item=None, status={}, volatile={"substitute": True}, types=["Normal"], hp=10, max_hp=10, boosts={})
    haze = {"name": "Haze", "type": "Ice", "category": "status", "power": 0, "accuracy": 0,
            "effect_name": "EFFECT_HAZE", "target": "TARGET_FIELD"}
    assert mechanics.status_move_check(mon, mon, haze, {}, mechanics.rules_for(_profile()))["works"] is True  # no Substitute stops it
    row = replace(_mv("Haze", "TARGET_FIELD", effect_name="EFFECT_HAZE"), category=2)    # a tables Move: enum 12
    assert mechanics.norm_move(row)["target"] == "TARGET_FIELD"


def test_move_effect_wrap_is_13_on_1_15_2():
    """hns include/constants/battle.h:477 (enum MoveEffect: NONE 0 .. FROSTBITE 7, then WRAP 13); 1.9.3 14."""
    from pipeline.battle.hits import MOVE_EFFECT_WRAP, NO_TARGET, HitTracker, _binding, wrap_id
    assert wrap_id(_profile()) == 13 and wrap_id(None) == MOVE_EFFECT_WRAP == 14
    row = _mv(secondary=[{"effect": 13, "chance": 100, "self": False}])
    assert _binding(row, wrap_id(_profile())) and not _binding(row)
    assert HitTracker.wrap == 14
    assert mechanics.target_of(_mv(target="TARGET_FIELD")) in NO_TARGET
    assert mechanics.target_of(_mv(target="TARGET_SELECTED")) not in NO_TARGET


def test_actor_sets_the_engine_s_wrap_id():
    from pipeline.battle.actor import BattleActor
    a = _actor_115()
    assert a.hits.wrap == 14                                         # built before the engine was set
    b = BattleActor(a.client, a.profile, a.tables)
    assert b.hits.wrap == b.field_hits.wrap == 13


def test_move_summary_names_secondaries_by_engine():
    """preview._sec_text (learn-move packet) takes the engine's MOVE_EFFECT names: 13 is WRAP on 1.15.2."""
    from pipeline.battle import preview
    names = mechanics.effect_names(_profile())[0]
    assert preview._sec_text([{"effect": 13, "chance": 0}], names) == ["100% trap (binding)"]
    assert preview._sec_text([{"effect": 13, "chance": 0}]) == ["100% charging"]      # 1.9.3: 13 is CHARGING


def test_item_notes_take_the_1_15_2_hold_effect_ids():
    """HOLD_EFFECT_RESTORE_PCT_HP has its own number on 1.15.2 (hns include/constants/hold_effects.h)."""
    from pipeline.battle import preview
    he = load_engine_data("hold_effects", _profile())["hold_effects"]["HOLD_EFFECT_RESTORE_PCT_HP"]
    tables = NS(vanilla=False, from_layout=True, profile=_profile(), item_id=lambda n: 1,
                item=lambda i: NS(hold_effect=he, hold_param=25))
    assert preview.item_notes({"item": "Sitrus Berry", "ability": None}, tables) == \
        ["Sitrus Berry: heals 25% of max HP when its holder falls to half HP or less"]
    old = NS(**{**tables.__dict__, "from_layout": False})              # the 1.9.3 table names that id otherwise
    assert preview.item_notes({"item": "Sitrus Berry", "ability": None}, old) != preview.item_notes(
        {"item": "Sitrus Berry", "ability": None}, tables)


def test_evolution_text_with_conditions():
    """1.15.2 evolutions: EVO_LEVEL 0 with IF_MIN_FRIENDSHIP (Golbat), an item condition named (hns
    include/constants/pokemon.h:276-345)."""
    from pipeline.battle import preview
    from pipeline.rom.evo_methods import method_names
    names, m = method_names(_profile()), load_engine_data("evolution_methods", _profile())["methods"]
    tables = NS(species=lambda i: NS(name=f"sp{i}"), item=lambda i: NS(name=f"item{i}"), move=lambda i: NS(name="m"))
    e = {"method": m["EVO_LEVEL"], "param": 0, "target": 2,
         "conditions": [{"condition": "IF_MIN_FRIENDSHIP", "args": [160, 0, 0]}]}
    out = preview._evo_text(e, tables, names)
    assert out["method"] == "EVO_LEVEL" and "level" not in out and out["conditions"][0]["args"] == [160, 0, 0]
    held = preview._evo_text({"method": m["EVO_TRADE"], "param": 0, "target": 3,
                              "conditions": [{"condition": "IF_HOLD_ITEM", "args": [7, 0, 0]}]}, tables, names)
    assert held["method"] == "EVO_TRADE" and held["conditions"][0]["item"] == "item7"
    assert preview._evo_text({"method": m["EVO_LEVEL"], "param": 16, "target": 2, "conditions": []}, tables,
                             names)["level"] == 16


def test_if_bag_item_count_is_a_condition():
    """IF_BAG_ITEM_COUNT (Shedinja's condition) ends in COUNT but is no sentinel: exp1152 include/constants/pokemon.h:316."""
    c = load_engine_data("evolution_conditions", _profile())["conditions"]
    assert c["IF_BAG_ITEM_COUNT"] == 36 and c["IF_REGION"] == 37 and c["CONDITIONS_END"] == 39


def test_shedinja_edge_by_name():
    """1.15.2 makes Shedinja by EVO_SPLIT_FROM_EVO (4): shedinja_separate and shedinja_species read it by name."""
    from pipeline.nuzlocke.families import families, shedinja_species
    sp = {1: {"evolutions": [{"method": 1, "method_name": "LEVEL", "param": 20, "target": 2},
                             {"method": 4, "method_name": "SPLIT_FROM_EVO", "param": 2, "target": 3}]},
          2: {"evolutions": []}, 3: {"evolutions": []}}
    assert shedinja_species(sp) == {3}
    assert families({k: v["evolutions"] for k, v in sp.items()}, shedinja_separate=True) == {1: 1, 2: 1, 3: 3}
    # the 1.9.3 id without a name still works (tables evolutions)
    assert families({1: [{"method": 14, "target": 3}], 3: []}, shedinja_separate=True) == {1: 1, 3: 3}


def test_gen_rules_from_the_config():
    """H&S sets B_CRIT_MULTIPLIER, B_PARALYSIS_SPEED, B_CONFUSION_SELF_DMG_CHANCE, B_PARALYZE_ELECTRIC,
    B_TOXIC_NEVER_MISS and most ball modifiers to GEN_3 (hns include/config/battle.h); upstream is GEN_LATEST (9)."""
    r = mechanics.rules_for(_profile())
    assert r["gen"] == 9 and r["assumed"] is False
    assert (r["crit_mult"], r["para_speed"], r["confusion_self_hit"]) == (2.0, 0.25, 0.5)
    assert r["paralyze_electric_immune"] is False and r["toxic_poison_user_never_misses"] is False
    assert r["powder_grass_immune"] is True and r["crit_stage_chances"][0] == 1 / 24
    assert r["ball_gens"]["quickball"] == 3 and r["ball_gens"]["repeatball"] == 9
    up = mechanics.rules_for(Profile("x", "", "pokeemerald", "expansion", mechanics={"engine": ENGINE}))
    assert up["crit_mult"] == 1.5 and up["ball_gens"]["quickball"] == 9
    for old in (None, Profile("x", "", "pokeemerald", "expansion",
                              mechanics={"engine": "pokeemerald-expansion 1.9.3", "gen": 9})):
        assert "ball_gens" not in mechanics.rules_for(old) and mechanics.rules_for(old)["crit_mult"] == 1.5


@needs_src
@pytest.mark.parametrize("tree", ["exp1152", "hns"])
def test_battle_config_matches_the_header(tree):
    """The battle_config data (patch merged for hns) equals include/config/battle.h, GEN_LATEST read as 9."""
    text = (SCRATCH / tree / "include/config/battle.h").read_text()
    got = load_engine_data("battle_config", _profile() if tree == "hns" else Profile("x", "", "pokeemerald", "expansion",
                                                                                      mechanics={"engine": ENGINE}))
    for name, gen in got["configs"].items():
        v = re.search(rf"^#define {name}\s+(\w+)", text, re.M).group(1)
        assert gen == (9 if v == "GEN_LATEST" else int(v.removeprefix("GEN_"))), name


def test_catch_odds_take_each_ball_s_gen():
    """Quick Ball x4 at B_QUICK_BALL_MODIFIER GEN_3, x5 at GEN_5+ (hns src/battle_script_commands.c:10700)."""
    from pipeline.battle.catching import CatchContext, catch_options
    kw = {"catch_rate": 45, "max_hp": 100, "hp": 100, "status": None, "ctx": CatchContext(), "gen": 9}
    three = catch_options([("Quick Ball", 1)], ball_gens={"quickball": 3}, **kw)[0]["chance"]
    nine = catch_options([("Quick Ball", 1)], **kw)[0]["chance"]
    assert three < nine


def test_doubles_preview_reads_enum_targets(monkeypatch):
    """doubles_preview on 1.15.2 target names: spread rows (BOTH, FOES_AND_ALLY) and the picker for SELECTED."""
    from tests import test_preview_doubles as tpd
    names = {1: "TARGET_SELECTED", 2: "TARGET_FOES_AND_ALLY", 3: "TARGET_BOTH", 4: "TARGET_USER"}
    for i, n in names.items():
        monkeypatch.setitem(tpd.MOVES, i, replace(tpd.MOVES[i], target=L["move"]["targets"][n], target_name=n))
    out = tpd.preview(tpd.field_state())
    eq, slide, tackle = (tpd._row(out, "left", m) for m in ("Earthquake", "Rock Slide", "Tackle"))
    assert eq["spread"] and set(eq["vs"]) == {"foe_left", "foe_right", "ally"} and eq["screen"] == "show_targets"
    assert slide["spread"] and set(slide["vs"]) == {"foe_left", "foe_right"}
    assert tackle["screen"] == "picker" and set(tackle["vs"]) == {"foe_left", "foe_right", "ally"}
    assert tpd._row(out, "left", "Swords Dance")["screen"] is None


def test_spread_copy_reads_enum_targets():
    """hits_doubles._spread_hit asks seats.spread / hits with the row's target name (a str & bits raised before)."""
    from pipeline.battle.hits_doubles import FieldHitTracker
    t = FieldHitTracker(move_row=lambda n: _mv(n, "TARGET_BOTH"))
    t._move = {"turn": t.turn, "source": "move", "attacker_pos": "left", "move": "Rock Slide", "unknown": []}
    t._move_before = {"foe_right": {"hp": 20}}
    out = t._spread_hit("foe_right", {"foe_right": {"nickname": "B"}})
    assert out and out["target_pos"] == "foe_right" and out["hp_after"] == 0


def test_discovery_picks_moves_by_enum_screen():
    """rom/discover/doubles._move_for asks screen_for with the target name: Rock Slide (enum 6) opens show_targets."""
    from pipeline.rom.discover.doubles import _move_for
    moves = {1: _mv("Rock Slide", "TARGET_BOTH"), 2: _mv("Tackle", "TARGET_SELECTED")}
    fs = NS(alive=lambda: {0, 1, 2, 3}, battlers=[NS(moves=[{"id": 1, "pp": 5}, {"id": 2, "pp": 5}])])
    tables = NS(move=moves.get)
    assert _move_for(fs, tables, "show_targets") == (0, {"id": 1, "pp": 5})
    assert _move_for(fs, tables, "picker") == (1, {"id": 2, "pp": 5})


def test_species_info_shows_evolution_conditions(tmp_path):
    """species_info's family members carry a 1.15.2 evolution's conditions (Golbat: LEVEL 0 + IF_MIN_FRIENDSHIP)."""
    import json
    from pipeline.nuzlocke import lookups
    cond = [{"condition": "IF_MIN_FRIENDSHIP", "args": [160, 0, 0]}]
    sp = {"1": {"name": "Golbat", "family": 1, "evolutions": [{"method": 1, "method_name": "LEVEL", "param": 0,
                                                               "target": 2, "target_name": "Crobat",
                                                               "conditions": cond}]},
          "2": {"name": "Crobat", "family": 1, "evolutions": []}}
    (tmp_path / "species.json").write_text(json.dumps(sp))
    out = lookups.species_info(lookups.Extracted(tmp_path), name="Golbat")
    assert out["family"]["members"][0]["evolutions"] == [{"method": "LEVEL", "param": 0, "target": "Crobat",
                                                          "conditions": cond}]


# -- Task 9 fix round 1 (D-533) -------------------------------------------------------------------------------------

def _crit_preview(rules, **foe):
    """The foe's Tackle on us: FakeCalc 80% x0.25 = 20% max, its crit 30% at the calc's x1.5; we are at 14/40. The foe
    holds no item and both have a read ability (Blaze; fix round 4: an unread defender's is wide) unless `foe` says
    otherwise."""
    from tests import test_preview as tp

    class Quarter(tp.FakeCalc):
        def calc(self, a, d, m, field=None):
            r = super().calc(a, d, m, field)
            return {**r, "minPct": r["minPct"] / 4, "maxPct": r["maxPct"] / 4}
    st = tp.state(tp.bmon(1, moves=(9,), hp=14), tp.bmon(3, moves=(1,), **{"ability": "Blaze", **foe}))
    return tp.battle_preview(st, tp.T, Quarter(), rules=rules)


def test_crit_numbers_take_the_rom_s_multiplier():
    """B_CRIT_MULTIPLIER GEN_3 is x2 (hns include/config/battle.h:6, src/battle_util.c:7477) while the calc runs Gen 9
    (x1.5): critMaxPct is scaled by 2/1.5 plus CRIT_SLACK_HP (9 of 40 HP: 22.5%), rounded up. Fix round 2: at 17/40 HP
    the scale alone (40% = 16 HP) misses a true x2 KO by 1 HP; the slack flags it."""
    hns = mechanics.rules_for(_profile())
    assert mechanics.crit_ratio(hns) == 2.0 / 1.5 and mechanics.crit_ratio(mechanics.rules_for(None)) == 1.0
    row = _crit_preview(hns)["theirs"][0]
    assert row["critMaxPct"] == 62.5 and row["maxPct"] == 20.0
    plain = _crit_preview(dict(mechanics.GEN_RULES[9]))["theirs"][0]
    assert plain["critMaxPct"] == 30.0                                       # vanilla / Seaglass: the calc's own
    from pipeline.battle.preview import switch_warning      # the switch-in crit-KO warning (grind.one_shot's rule)
    assert switch_warning([row], "Kit", 17, 40) == "a critical hit from the foe's Tackle can KO Kit at 17/40 HP"
    assert switch_warning([{**row, "critMaxPct": 40.0}], "Kit", 17, 40) is None      # the scale alone: missed
    assert switch_warning([plain], "Kit", 14, 40) is None


def test_grounded_crit_takes_the_rom_s_multiplier():
    """preview_conditions.row_adjust's second crit write (a grounded Flying target) is scaled the same way."""
    from pipeline.battle.preview_conditions import row_adjust
    from tests import test_preview as tp
    target = tp.bmon(1, types=["Flying"], smack_down=True)
    mv = {"name": "Earthquake", "type": "Ground", "category": "Physical", "power": 100}
    cm = {"name": "Earthquake", "overrides": {"basePower": 100, "type": "Ground", "category": "Physical"}}
    specs = {"you": {"overrides": {}}, "foe": {"overrides": {"types": ["Flying"]}}}
    for k, crit in ((1.0, 300.0), (2.0 / 1.5, 422.5)):         # x4/3 plus 9 of 40 HP
        row = {"minPct": 0.0, "maxPct": 0.0}
        row_adjust(row, "you", target, mv, cm, specs, "foe", tp.FakeCalc(), {}, {}, crit_k=k)
        assert row["critMaxPct"] == crit and row["grounded"]
    row = {"minPct": 0.0, "maxPct": 0.0}               # fix round 3: an other-chain attacker also gets the wide bound
    row_adjust(row, "you", target, mv, cm, specs, "foe", tp.FakeCalc(), {}, {}, crit_k=2.0 / 1.5, wide=True)
    assert (row["critMaxPct"], row["crit_could_be_up_to"]) == (422.5, 447.5)


def test_burn_and_frostbite_follow_b_burn_damage():
    """hns src/battle_end_turn.c:525, :550: max HP / 8 below GEN_7 (H&S GEN_3), / 16 from Gen 7; Heatproof halves."""
    from pipeline.battle.condition_rules import end_of_turn
    from tests import test_preview as tp
    hns, up = mechanics.rules_for(_profile()), mechanics.rules_for(None)
    assert hns["burn_divisor"] == 8 and "burn_divisor" not in up

    def lost(status, rules, ability=""):
        m = tp.bmon(1, status=status, ability=ability)
        return 40 - end_of_turn("you", m, tp.bmon(3), None, {}, rules)["hp_after"]
    assert (lost("brn", hns), lost("brn", up), lost("brn", None)) == (5, 2, 2)
    assert (lost("frb", hns), lost("frb", up)) == (5, 2)
    assert lost("brn", hns, "Heatproof") == 2


def test_doubles_spread_follows_b_multiple_targets_dmg():
    """hns src/battle_util.c:7406-7411: GEN_3 two targets x0.5, three or more x1.0 (Gen 4+: x0.75 both)."""
    from tests import test_preview_doubles as tpd
    hns = mechanics.rules_for(_profile())
    assert hns["spread_mult"] == (0.5, 1.0) and "spread_mult" not in mechanics.rules_for(None)
    out = tpd.doubles_preview(tpd.field_state(), tpd.TB, tpd.SpreadCalc(), screens={"picker", "show_targets"},
                              rules=hns)
    slide, eq = tpd._row(out, "left", "Rock Slide"), tpd._row(out, "left", "Earthquake")
    # x0.5 plus SPREAD_SLACK_HP (3 of 40 HP: 7.5%); minPct takes no slack
    assert slide["vs"]["foe_left"]["maxPct"] == 82.5 and slide["vs"]["foe_left"]["fullPct"][1] == 150.0
    assert slide["vs"]["foe_left"]["minPct"] == 63.8
    assert slide["vs"]["foe_left"]["spread_mult"] == 0.5
    assert eq["vs"]["foe_left"]["maxPct"] == 200.0 and "fullPct" not in eq["vs"]["foe_left"]   # three hit: x1.0
    old = tpd.doubles_preview(tpd.field_state(), tpd.TB, tpd.SpreadCalc(), screens={"picker", "show_targets"})
    assert tpd._row(old, "left", "Rock Slide")["vs"]["foe_left"]["maxPct"] == 112.5         # unchanged: x0.75


def test_a_gen_1_or_2_config_is_reported_not_modelled(monkeypatch):
    """GEN_RULES covers Gen 3-9: a GEN_2 config keeps the default gen's rule and says so, never a KeyError."""
    real = mechanics.load_engine_data

    def fake(name, profile=None):
        d = real(name, profile)
        if name == "battle_config":
            d = {**d, "configs": {**d["configs"], "B_CRIT_MULTIPLIER": 2, "B_QUICK_BALL_MODIFIER": 1}}
        return d
    monkeypatch.setattr(mechanics, "load_engine_data", fake)
    mechanics._engine_data.cache_clear()
    r = mechanics.rules_for(_profile())
    mechanics._engine_data.cache_clear()
    assert r["crit_mult"] == 1.5 and "quickball" not in r["ball_gens"]
    assert r["not_modelled"] == ["B_CRIT_MULTIPLIER GEN_2: rules shown are GEN_9's",
                                 "B_QUICK_BALL_MODIFIER GEN_1: rules shown are GEN_9's"]
    assert set(r["not_modelled"]) <= set(_crit_preview(r)["notes"])


def test_an_unread_target_is_unknown():
    """A target_name outside the layout's enum (tables UNREAD_TARGET): no target type, no discovered screen."""
    from pipeline.battle import seats
    from pipeline.rom.tables import UNREAD_TARGET
    mv = replace(_mv(), target=99, target_name=UNREAD_TARGET)
    assert mechanics.target_of(mv) == UNREAD_TARGET
    assert seats.move_target(mv, NS(types=["Normal"], name="X"), {"known": True}) is None
    assert seats.screen_for(UNREAD_TARGET, 0, {0, 1, 2, 3}) == "unread"


def test_vanilla_and_1_9_3_keep_burn_and_spread():
    """Fix round 2: burn_divisor and spread_mult come only from battle_config data (1.15.2 on). Vanilla (gen 3) and
    Seaglass (1.9.3, gen 9) keep burn 1/16 and spread x0.75 as before Task 9; crit_ratio is 1 on both."""
    from pipeline.battle.condition_rules import end_of_turn
    from pipeline.rom.profile import load_profile
    from tests import test_preview as tp
    from tests import test_preview_doubles as tpd
    for rom in ("emerald-us-f3ae0881", "seaglass-3.0-b9f4d332"):
        r = mechanics.rules_for(load_profile(rom))
        assert "burn_divisor" not in r and "spread_mult" not in r and mechanics.crit_ratio(r) == 1.0, rom
        burned = tp.bmon(1, status="brn", ability="")
        assert 40 - end_of_turn("you", burned, tp.bmon(3), None, {}, r)["hp_after"] == 2, rom
        out = tpd.doubles_preview(tpd.field_state(), tpd.TB, tpd.SpreadCalc(), screens={"picker", "show_targets"},
                                  rules=r)
        assert tpd._row(out, "left", "Rock Slide")["vs"]["foe_left"]["maxPct"] == 112.5, rom
        assert tpd._row(out, "left", "Earthquake")["vs"]["foe_left"]["maxPct"] == 150.0, rom


def test_an_unread_target_is_aimed():
    """Fix round 2: an unread target can miss a hidden (Fly / Dig) target, the safe side; a FIELD move cannot."""
    from pipeline.rom.tables import UNREAD_TARGET
    assert not mechanics._off_target(UNREAD_TARGET) and mechanics._off_target("TARGET_FIELD")


# -- Task 9 fix round 3 (D-533): the other-modifier chain ------------------------------------------------------------

def test_an_itemless_attacker_keeps_the_narrow_crit_slack():
    """No held item, a read ability outside the chain: critMaxPct at x4/3 + 9 HP and no could-be-up-to."""
    row = _crit_preview(mechanics.rules_for(_profile()))["theirs"][0]
    assert row["critMaxPct"] == 62.5 and "crit_could_be_up_to" not in row


def test_a_life_orb_attacker_gets_the_wide_crit_bound():
    """Life Orb (GetAttackerItemsModifier, hns src/battle_util.c:7674) is outside the 9 HP envelope: the row also says
    crit_could_be_up_to at x4/3 + 19 HP (47.5%), and _kills / switch_warning judge by it."""
    from pipeline.battle.preview import switch_warning
    row = _crit_preview(mechanics.rules_for(_profile()), item="Life Orb")["theirs"][0]
    assert row["critMaxPct"] == 62.5 and row["crit_could_be_up_to"] == 87.5
    assert switch_warning([row], "Kit", 30, 40) == "a critical hit from the foe's Tackle can KO Kit at 30/40 HP"
    assert switch_warning([{k: v for k, v in row.items() if k != "crit_could_be_up_to"}], "Kit", 30, 40) is None
    plain = _crit_preview(dict(mechanics.GEN_RULES[9]), item="Life Orb")["theirs"][0]
    assert "crit_could_be_up_to" not in plain                                 # ratio 1: Seaglass / vanilla untouched


def test_an_unread_item_or_ability_takes_the_wide_path():
    """An item whose name reads empty, or an unread ability, may be in the chain: the wide bound."""
    from pipeline.battle.preview_conditions import other_chain
    hns = mechanics.rules_for(_profile())
    assert _crit_preview(hns, item="")["theirs"][0]["crit_could_be_up_to"] == 87.5
    assert _crit_preview(hns, ability="")["theirs"][0]["crit_could_be_up_to"] == 87.5
    plain, foe = NS(item=None, ability="Blaze"), NS(volatile={}, ability="Blaze")
    assert not other_chain(plain, foe, "EFFECT_HIT")
    assert other_chain(NS(item=None, ability="Sniper"), foe, "EFFECT_HIT")
    assert other_chain(plain, foe, "EFFECT_COLLISION_COURSE")
    assert other_chain(plain, NS(volatile={"glaive_rush": True}, ability="Blaze"), "EFFECT_HIT")   # pre-roll x2 (:7773)
    from pipeline.battle.state import VOLATILES_FIELDS
    assert ("glaive_rush", "glaiveRush") in VOLATILES_FIELDS and "glaiveRush" in VOL


@needs_src
def test_the_other_chain_sets_come_from_the_source():
    """OTHER_CHAIN_ABILITIES / _EFFECTS are hns src/battle_util.c's own case labels: GetAttackerAbilitiesModifier and
    GetCollisionCourseElectroDriftModifier; GetAttackerItemsModifier multiplies only by a held item's effect."""
    from pipeline.battle.mechanics import _n
    from pipeline.battle.preview_conditions import OTHER_CHAIN_ABILITIES, OTHER_CHAIN_EFFECTS
    src = (SCRATCH / "hns" / "src" / "battle_util.c").read_text()

    def body(fn):
        start = re.search(rf"^static inline \w+ {fn}\(", src, re.M).start()
        return src[start:src.index("\n}\n", start)]
    abilities = {_n(a.replace("_", " ")) for a in re.findall(r"case ABILITY_(\w+):", body("GetAttackerAbilitiesModifier"))}
    assert abilities == OTHER_CHAIN_ABILITIES
    assert set(re.findall(r"(EFFECT_\w+)", body("GetCollisionCourseElectroDriftModifier"))) == OTHER_CHAIN_EFFECTS
    assert set(re.findall(r"case (HOLD_EFFECT_\w+):", body("GetAttackerItemsModifier"))) == \
        {"HOLD_EFFECT_METRONOME", "HOLD_EFFECT_EXPERT_BELT", "HOLD_EFFECT_LIFE_ORB"}     # any held item: wide
    chain = body("GetOtherModifiers")
    assert {f for f in re.findall(r"(Get\w+Modifier)\(", chain) if "Attacker" in f or "CollisionCourse" in f} == \
        {"GetAttackerAbilitiesModifier", "GetAttackerItemsModifier", "GetCollisionCourseElectroDriftModifier"}
    assert "DAMAGE_APPLY_MODIFIER(GetGlaiveRushModifier(ctx->battlerDef));" in body("DoMoveDamageCalcVars")


def test_a_wide_spread_row_says_could_be_up_to():
    """x0.5 spread: a Life Orb attacker's row adds could_be_up_to at x0.5 + 7 HP (17.5%); a plain one has none."""
    from tests import test_preview_doubles as tpd
    hns = mechanics.rules_for(_profile())
    for item, bound in ((None, None), ("Life Orb", 92.5)):
        gale = tpd.mon("Gale", (1, 2, 3, 4))
        gale.ability, gale.item = "Blaze", item
        foes = {k: tpd.mon(k) for k in ("FoeA", "FoeB")}
        for m in foes.values():
            m.ability = "Blaze"     # fix round 4: an unread defender's ability is wide
        out = tpd.doubles_preview(tpd.field_state(left=gale, foe_left=foes["FoeA"], foe_right=foes["FoeB"]), tpd.TB,
                                  tpd.SpreadCalc(),
                                  screens={"picker", "show_targets"}, rules=hns)
        foe = tpd._row(out, "left", "Rock Slide")["vs"]["foe_left"]
        assert foe["maxPct"] == 82.5 and foe.get("could_be_up_to") == bound, item


# -- Task 9 fix round 4 (D-533): doubled rows, the defender's side -----------------------------------------------------

def _hidden_foe(spe):
    """Our Life Orb holder's Quake on a wild foe underground (40/40 HP, ability read): the calc gives 4-5%, crit 7.5%.
    At x4/3: critMaxPct 32.5 (+9 HP), crit_could_be_up_to 57.5 (+19 HP); doubled 65 and 115. Only the doubled wide
    bound reaches the foe's 100%."""
    from pipeline.battle.conditions import Conditions, Entry
    from tests import test_preview as tp

    class Small(tp.FakeCalc):
        def calc(self, a, d, m, field=None):
            r = super().calc(a, d, m, field)
            return {**r, "minPct": 4.0, "maxPct": 7.5 if m.get("isCrit") else 5.0, "koChance": {"text": "9HKO"}}
    st = tp.state(tp.bmon(1, moves=(tp.QUAKE,), spe=spe, item="Life Orb"), tp.bmon(3, moves=(tp.DIG,), spe=60))
    st.conditions = Conditions()
    st.conditions.vol["foe"]["semi_invulnerable"] = Entry(move="dig", state="underground")
    return tp.battle_preview(st, tp.T, Small(), rules=mechanics.rules_for(_profile()))["mine"][0]


def test_a_doubled_row_doubles_its_wide_crit_bound():
    """R3-1: hidden_x2 (we move first) and x2_if_you_move_first (a speed tie) double crit_could_be_up_to with the row,
    so _kills judges the doubled bound, not a stale half-size one."""
    from pipeline.battle.preview import _kills
    first = _hidden_foe(200)
    assert "hidden_x2" in first and (first["critMaxPct"], first["crit_could_be_up_to"]) == (65.0, 115.0)
    assert _kills(first, "critMaxPct", 40, 40)
    x2 = _hidden_foe(60)["x2_if_you_move_first"]
    assert (x2["critMaxPct"], x2["crit_could_be_up_to"]) == (65.0, 115.0) and _kills(x2, "critMaxPct", 40, 40)


def test_minimize_and_tar_shot_double_the_wide_bound():
    """R3-1: row_adjust's Minimize (Stomp) and Tar Shot (a Fire move) doubles take the bounds along."""
    from pipeline.battle.preview import _kills
    from pipeline.battle.preview_conditions import crit_into, row_adjust
    from tests import test_preview as tp
    for vol, mv in (("minimize", {"name": "Stomp", "type": "Normal", "category": "Physical", "power": 65}),
                    ("tar_shot", {"name": "Ember", "type": "Fire", "category": "Special", "power": 40})):
        target = tp.bmon(3, **{vol: True})
        row = {"minPct": 4.0, "maxPct": 5.0}
        crit_into(row, 7.5, 2.0 / 1.5, target, True)
        row_adjust(row, "you", target, mv, {}, {}, "foe", tp.FakeCalc(), {}, {}, crit_k=2.0 / 1.5, wide=True)
        assert (row["critMaxPct"], row["crit_could_be_up_to"]) == (65.0, 115.0), vol
        assert _kills(row, "critMaxPct", 40, 40), vol


def test_a_doubled_spread_row_doubles_its_bounds():
    """R3-1 in doubles: the x0.5 spread copy of x2_if_you_move_first is the spread row doubled, bounds included."""
    from pipeline.battle.preview_doubles import _spread_row
    full = {"minPct": 4.0, "maxPct": 5.0, "critMaxPct": 32.5, "crit_could_be_up_to": 57.5,
            "x2_if_you_move_first": {"minPct": 8.0, "maxPct": 10.0, "critMaxPct": 65.0, "crit_could_be_up_to": 115.0}}
    s = _spread_row(full, 0.5, NS(max_hp=40, hp=40), wide=True)
    assert s["crit_could_be_up_to"] == 46.3                               # 57.5 x0.5 + 7 HP (17.5%)
    assert s["x2_if_you_move_first"]["crit_could_be_up_to"] == 92.6


def test_fluffy_or_an_unread_defender_takes_the_wide_path():
    """R3-2: GetDefenderAbilitiesModifier (hns src/battle_util.c:7604-7609) gives Fluffy x2 against a non-contact Fire
    move; an unread defender ability may be it."""
    from pipeline.battle.preview_conditions import other_chain
    us = NS(item=None, ability="Blaze")
    assert not other_chain(us, NS(volatile={}, ability="Blaze"), "EFFECT_HIT")
    assert other_chain(us, NS(volatile={}, ability="Fluffy"), "EFFECT_HIT")
    assert other_chain(us, NS(volatile={}, ability=""), "EFFECT_HIT")
    assert _crit_preview(mechanics.rules_for(_profile()))["theirs"][0].get("crit_could_be_up_to") is None
    from tests import test_preview as tp
    st = tp.state(tp.bmon(1, moves=(9,), hp=14, ability="Fluffy"), tp.bmon(3, moves=(1,)))
    row = tp.battle_preview(st, tp.T, tp.FakeCalc(), rules=mechanics.rules_for(_profile()))["theirs"][0]
    assert "crit_could_be_up_to" in row


@needs_src
def test_fluffy_is_the_only_defender_side_raiser():
    """GetOtherModifiers' defender-side steps (hns src/battle_util.c:7580-7701, screens :7527): only Fluffy's block
    multiplies past x1."""
    from pipeline.battle.mechanics import _n
    from pipeline.battle.preview_conditions import OTHER_CHAIN_DEFENDER_ABILITIES
    src = (SCRATCH / "hns" / "src" / "battle_util.c").read_text()

    def body(fn):
        start = re.search(rf"^static inline \w+ {fn}\(", src, re.M).start()
        return src[start:src.index("\n}\n", start)]
    def given(text):        # the modifiers set or returned, not the ones a condition compares against
        return [float(x) for x in re.findall(r"(?<![<>]= )(?<![<>] )UQ_4_12\(([\d.]+)\)", text)]
    raisers = set()
    for block in body("GetDefenderAbilitiesModifier").split("break;"):
        if any(x > 1 for x in given(block)):
            raisers |= {_n(a.replace("_", " ")) for a in re.findall(r"case ABILITY_(\w+):", block)}
    assert raisers == OTHER_CHAIN_DEFENDER_ABILITIES == {"fluffy"}
    for fn in ("GetDefenderPartnerAbilitiesModifier", "GetDefenderItemsModifier", "GetScreensModifier"):
        assert given(body(fn)) and max(given(body(fn))) <= 1, fn


def test_an_unmodelled_ability_bounds_the_wide_number():
    """R3-a: a foe row with both a wide crit bound and an unmodelled ability: the ability bound (x2) of the wide one."""
    from pipeline.battle.preview import ability_rows
    row = {"minPct": 10.0, "maxPct": 20.0, "critMaxPct": 32.5, "crit_could_be_up_to": 57.5}
    ability_rows(row, {"ability_unmodelled": "Mystery"}, None, True)
    assert (row["could_be_up_to"], row["crit_could_be_up_to"]) == (40.0, 115.0)


def test_a_type_boost_scales_the_wide_bound():
    """R3-1's sweep: ability_rows' profile type_boost multiplies the row after crit_into, so the bound with it."""
    from pipeline.battle.preview import ability_rows
    row = {"minPct": 10.0, "maxPct": 20.0, "critMaxPct": 32.5, "crit_could_be_up_to": 57.5}
    ability_rows(row, {"ability_boost": {"name": "Boost", "type_boost": {"Fire": 1.5}}}, "Fire", True)
    assert (row["critMaxPct"], row["crit_could_be_up_to"]) == (48.8, 86.3)


# -- Task 11 (D-535): the engine-facts sweep ---------------------------------------------------------------------------

def test_text_only_volatiles_decode_from_the_volatiles():
    """Taunt, Encore, Disable, Yawn, Perish Song and the rest of conditions.DISCOVERABLE_VOL are Volatiles members."""
    from pipeline.battle.conditions import DISCOVERABLE_VOL
    v = decode_battle_mon(_battle_mon(_bits(tauntTimer=3, encoreTimer=2, yawn=1, perishSong=1, perishSongTimer=2,
                                            saltCure=1, throatChopTimer=1, tarShot=1)), LAY, Tables115()).volatile
    for k in ("taunt", "encore", "drowsy", "perish", "salt_cure", "throat_chop", "tar_shot"):
        assert v[k] is True, k
    for k in ("disable", "syrup_bomb", "octolock", "power_trick", "no_retreat"):
        assert v[k] is False, k
    assert v["perish_timer"] == 2
    assert DISCOVERABLE_VOL <= set(v)                 # every text-only volatile has its member: none left text-only


def test_apply_ram_reads_the_text_only_volatiles_where_the_decode_has_them():
    from pipeline.battle.conditions import ConditionsTracker, Entry
    t = ConditionsTracker(ram_confirmed=True)
    t.apply_ram("foe", {"taunt": True, "perish": True, "perish_timer": 1, "encore": False})
    assert t.vol["foe"]["taunt"].source == "ram" and t.vol["foe"]["perish"].count == 2   # the next print is 1
    t.vol["foe"]["encore"] = Entry(turns=3, move="Tackle")
    t.apply_ram("foe", {"taunt": True, "perish": True, "perish_timer": 1, "encore": False})
    assert "encore" not in t.vol["foe"]               # the RAM owns it: off in RAM, gone
    t.apply_ram("foe", {"taunt": False, "perish": True, "perish_timer": 0})
    assert "taunt" not in t.vol["foe"] and t.vol["foe"]["perish"].count == 2      # an entry keeps its text count
    old = ConditionsTracker(ram_confirmed=True)        # 1.9.3: status2 has no such key, the text entry stays
    old.vol["you"]["taunt"] = Entry(turns=3)
    old.apply_ram("you", {"substitute": False})
    assert old.vol["you"]["taunt"].turns == 3


def test_no_discovery_pairs_for_symbols_the_engine_lacks():
    from pipeline.battle.condition_discovery import wanted
    hns, old = _profile(), NS(mechanics={"engine": "pokeemerald-expansion 1.9.3"})
    for name in ("taunt", "leech_seed", "salt_cure"):
        assert not wanted(hns, {"name": name, "kind": "vol"}) and wanted(old, {"name": name, "kind": "vol"})
    assert not wanted(hns, {"name": "spikes", "kind": "side"}) and wanted(old, {"name": "spikes", "kind": "side"})
    assert wanted(hns, {"name": "tailwind", "kind": "side"}) and wanted(hns, {"name": "weather_rain", "kind": "weather"})
    assert wanted(hns, {"name": "gravity", "kind": "field"}) and wanted(None, {"name": "taunt", "kind": "vol"})


def test_the_actor_queues_no_pair_for_a_volatile_on_1_15_2():
    a = _actor_115()
    a._snap_ok, a._snap_before = True, b"\0" * 8
    a._window = lambda: b"\1" * 8
    a.profile.symbols["gBattleMons"] = Symbol(0x2000000, 4, ["t"])
    a.conditions.start_events[:] = [{"name": "taunt", "side": "foe", "kind": "vol"},
                                    {"name": "weather_rain", "side": None, "kind": "weather"}]
    a._queue_discovery("It started to rain!")
    assert [p["item"] for p in a.discovery.pairs] == ["weather_rain"]


def test_rules_for_loads_the_engine_json_once(monkeypatch):
    seen = []
    real = mechanics.load_engine_data

    def counting(name, profile=None):
        seen.append(name)
        return real(name, profile)
    monkeypatch.setattr(mechanics, "load_engine_data", counting)
    mechanics._engine_data.cache_clear()
    mechanics._effect_names_of.cache_clear()
    for _ in range(3):
        mechanics.rules_for(_profile())
    assert sorted(seen) == ["battle_config", "move_effect_ids"]
    mechanics._engine_data.cache_clear()
    mechanics._effect_names_of.cache_clear()


def test_the_ko_text_follows_the_wide_crit_bound():
    """A Life Orb foe's crit: critMaxPct 62.5% (25 of 40 HP), crit_could_be_up_to 87.5% (35 HP). At 30/40 HP only the
    bound KOs, so the ko text says so, as _kills does."""
    from tests import test_preview as tp

    class Quarter(tp.FakeCalc):
        def calc(self, a, d, m, field=None):
            r = super().calc(a, d, m, field)
            return {**r, "minPct": r["minPct"] / 4, "maxPct": r["maxPct"] / 4}
    hns = mechanics.rules_for(_profile())
    for item, tail in (("Life Orb", True), (None, False)):
        st = tp.state(tp.bmon(1, moves=(9,), hp=30), tp.bmon(3, moves=(1,), ability="Blaze", item=item))
        row = tp.battle_preview(st, tp.T, Quarter(), rules=hns)["theirs"][0]
        assert ("at its bound" in (row["ko"] or "")) is tail, item
    assert row["ko"] is None or "critical" not in row["ko"]
    assert "OHKO only with a critical hit" in tp.battle_preview(
        tp.state(tp.bmon(1, moves=(9,), hp=30), tp.bmon(3, moves=(1,), ability="Blaze", item="Life Orb")), tp.T,
        Quarter(), rules=hns)["theirs"][0]["ko"]


def test_species_times_include_the_fallback_times():
    """Pidgey has a Day slot only: Morning and Evening fall back to Day (OW_TIME_OF_DAY_FALLBACK), so its `times` say
    morning, day and evening; Hoothoot's night slot stays night."""
    from pipeline.rom.extract import story as S
    from pipeline.rom.extract.maps import MapInfo
    tod = S.time_of_day(_profile())
    assert tod["fallback"] == "day"
    slot = lambda sid, t: {"species": sid, "species_name": f"M{sid}", "min": 2, "max": 3, "chance": 50, "time": t}  # noqa: E731
    enc = {"0.11": {"methods": {"land": {"rate": 20, "slots": [slot(16, "day"), slot(163, "night")]}}}}
    out = S.build_areas([MapInfo(0, 11, 0, 1, "Route", 0, 0)], enc, [], tod=tod)
    merged = {s["species"]: s for s in out["areas"][0]["encounters"]["land"]["slots"]}
    assert merged[16]["times"] == ["morning", "day", "evening"] and merged[163]["times"] == ["night"]


def test_catch_odds_on_1_15_2_take_the_level_badge_and_sleep_terms():
    """1.15.2 ComputeCaptureOdds at GEN_9 (hns src/battle_script_commands.c:10874-10933): a Lv5 target x2.6, a Lv40
    target with no badges x0.8^4 (past 25, 30, 35 and... not 40), a sleeping one x2.5."""
    from pipeline.battle.catching import catch_chance, catch_odds_115
    cfg = mechanics.rules_for(_profile())["catch_configs"]
    assert cfg == {"B_INCAPACITATED_CATCH_BONUS": 9, "B_LOW_LEVEL_CATCH_BONUS": 9, "B_MISSING_BADGE_CATCH_MALUS": 9}
    assert "catch_configs" not in mechanics.rules_for(None)
    base = (300 - 2 * 50) * 45 // 300                                      # 30: half HP, rate 45, Poke Ball
    assert catch_odds_115(45, 100, 50, None, 1.0, cfg, 20, 20, 8) == base
    assert catch_odds_115(45, 100, 50, None, 1.0, cfg, 5, 5, 8) == base * 26 // 10
    assert catch_odds_115(45, 100, 50, None, 1.0, cfg, 40, 40, 0) == base * 4 // 5 * 4 // 5 * 4 // 5
    assert catch_odds_115(45, 100, 50, None, 1.0, cfg, 40, 40, 3) == base
    assert catch_odds_115(45, 100, 50, "slp", 1.0, cfg, 20, 20, 8) == base * 25 // 10
    assert catch_chance(45, 100, 50, None, 1.0, cfg, 5, 5, 8) > catch_chance(45, 100, 50, None, 1.0)   # 1.9.3 odds


def test_catch_options_say_when_the_badge_count_is_unread():
    from pipeline.battle.catching import CatchContext, catch_options
    cfg = mechanics.rules_for(_profile())["catch_configs"]
    kw = {"catch_rate": 45, "max_hp": 100, "hp": 50, "status": None, "gen": 9, "catch_configs": cfg}
    unread = catch_options([("Poke Ball", 1)], ctx=CatchContext(target_level=40), **kw)[0]
    read = catch_options([("Poke Ball", 1)], ctx=CatchContext(target_level=40, badges=8), **kw)[0]
    assert "badge count unread" in unread["note"] and "note" not in read and unread["chance"] < read["chance"]


@needs_src
def test_constants_kept_from_1_9_3_match_the_hns_header():
    """Inventory section D rows marked the same: STATUS1, BATTLE_TYPE, B_POSITION and STATUS_FIELD bits."""
    from pipeline.battle import screen, seats, state
    from pipeline.battle.condition_discovery import FIELD_PRIORS
    h = (SCRATCH / "hns/include/constants/battle.h").read_text()

    def bit(name):
        return 1 << int(re.search(rf"#define {name}\s+\(1 << (\d+)\)", h).group(1))
    assert (state.STATUS1_PSN, state.STATUS1_BRN, state.STATUS1_FRZ, state.STATUS1_PAR, state.STATUS1_TOX,
            state.STATUS1_FRB) == tuple(bit(f"STATUS1_{n}") for n in ("POISON", "BURN", "FREEZE", "PARALYSIS",
                                                                     "TOXIC_POISON", "FROSTBITE"))
    assert re.search(r"#define STATUS1_SLEEP\s+\(1 << 0 \| 1 << 1 \| 1 << 2\)", h)
    assert (screen.BATTLE_TYPE_DOUBLE, state.BATTLE_TYPE_TRAINER, seats.BATTLE_TYPE_MULTI,
            seats.BATTLE_TYPE_TWO_OPPONENTS, seats.BATTLE_TYPE_INGAME_PARTNER) == tuple(
        bit(f"BATTLE_TYPE_{n}") for n in ("DOUBLE", "TRAINER", "MULTI", "TWO_OPPONENTS", "INGAME_PARTNER"))
    assert bit("BATTLE_TYPE_FIRST_BATTLE") == 1 << 4                        # actor._ram_traps
    pos = re.search(r"enum BattlerPosition\s*\{(.*?)\}", h, re.S)
    names = re.findall(r"B_POSITION_(\w+)", pos.group(1)) if pos else re.findall(r"#define B_POSITION_(\w+)\s+\d", h)
    assert names[:4] == ["PLAYER_LEFT", "OPPONENT_LEFT", "PLAYER_RIGHT", "OPPONENT_RIGHT"]
    assert seats.POSITIONS == ("left", "foe_left", "right", "foe_right")
    field = {"magic_room": "MAGIC_ROOM", "wonder_room": "WONDER_ROOM", "mud_sport": "MUDSPORT",
             "water_sport": "WATERSPORT", "gravity": "GRAVITY", "ion_deluge": "ION_DELUGE", "fairy_lock": "FAIRY_LOCK"}
    assert FIELD_PRIORS == {k: bit(f"STATUS_FIELD_{v}") for k, v in field.items()}


def test_engine_facts_name_the_catch_odds():
    from pipeline.rom.engine import ENGINE_FACTS
    assert "ComputeCaptureOdds" in ENGINE_FACTS["pipeline.battle.catching"]
    assert "text-only conditions" in ENGINE_FACTS["pipeline.battle.state"]


# -- final fix wave (D-538): Gen 3 badge boosts, field moves with no prompt, renamed effects ---------------------------

def test_badge_boost_rules_are_h_and_s_only():
    """hns include/config/battle.h:30, :253-263: B_BADGE_BOOST GEN_3, Attack on badge 1, Sp. Atk on 7, Speed on 3; x1.1 is
    UQ_4_12(1.1) = 4506 (src/battle_util.c:9135). Upstream 1.15.2 (GEN_LATEST), 1.9.3 and vanilla get none."""
    r = mechanics.rules_for(_profile())
    assert r["badge_boost"] == {"mod": 4506, "atk": 1, "spa": 7, "spe": 3}
    assert mechanics.BADGE_BOOST_SAFE_SIDE in r["not_modelled"]
    for other in (Profile("x", "", "pokeemerald", "expansion", mechanics={"engine": ENGINE}), None,
                  Profile("x", "", "pokeemerald", "expansion", mechanics={"engine": "pokeemerald-expansion 1.9.3",
                                                                          "gen": 9})):
        assert "badge_boost" not in mechanics.rules_for(other)


def _boost_preview(badges, hp=20):
    """Our Tackle (FakeCalc 80% max at 40 HP) raised by the attacker's stat_mods atk / 4096, on a foe at `hp`/40:
    32 HP plain, 35.2 boosted."""
    from tests import test_preview as tp

    class Boost(tp.FakeCalc):
        def calc(self, a, d, m, field=None):
            r = super().calc(a, d, m, field)
            k = (a.get("stat_mods") or {}).get("atk", 4096) / 4096
            return {**r, "minPct": r["minPct"] * k / 2, "maxPct": r["maxPct"] * k / 2}
    st = replace(tp.state(tp.bmon(1, moves=(1,)), tp.bmon(3, moves=(9,), hp=hp)), badges=badges)
    return tp.battle_preview(st, tp.T, Boost(), rules=mechanics.rules_for(_profile()))


def test_an_owned_attack_badge_raises_our_hit_to_a_ko():
    """Foe at 17/40 HP: 40% (16 HP) does not KO; with badge 1 owned x1.1 = 44% (17.6 HP) does. Badge 7 alone (Sp. Atk)
    does not touch a physical hit."""
    from pipeline.battle.preview import _kills
    plain = _boost_preview([7], hp=17)["mine"][0]
    boosted = _boost_preview([1], hp=17)["mine"][0]
    assert plain["maxPct"] == 40.0 and "could_be_up_to" not in plain and not _kills(plain, "maxPct", 17, 40)
    assert boosted["maxPct"] == 40.0 * 4506 / 4096 and _kills(boosted, "maxPct", 17, 40)


def test_unread_badges_put_the_boost_in_the_bound():
    """Badges unread: the shown numbers stay the plain ones, could_be_up_to carries x1.1, and the KO text and the
    _kills rule judge by it."""
    from pipeline.battle.preview import _kills
    out = _boost_preview(None, hp=17)
    row = out["mine"][0]
    assert row["maxPct"] == 40.0 and row["could_be_up_to"] == 40.0 * 4506 / 4096
    assert "at its bound" in row["ko"] and _kills(row, "maxPct", 17, 40)
    assert any("badges unread" in n for n in out["notes"])


@pytest.mark.parametrize("badges,shown", [([], False), (None, True), ([1], True), ([3], True)])
def test_the_badge_boost_note_is_hidden_only_when_no_badge_is_owned(badges, shown):
    assert (mechanics.BADGE_BOOST_SAFE_SIDE in (_boost_preview(badges).get("notes") or [])) is shown


def test_read_badges_reads_the_engine_badge_flags():
    """H&S badge flags 0x880.. (16): the flags byte window from sb1.flags; badges 1 and 7 set. No sb1.flags: None."""
    from pipeline.state.reader import read_badges
    sb1, flags_off = 0x02025A00, 0x1270

    class C:
        def read(self, addr, n):
            if addr == 0x03005D8C:
                return struct.pack("<I", sb1)
            mem = bytearray(0x200)
            mem[0x880 // 8] = 1 | 1 << 6         # 0x880 and 0x886 share a byte
            off = addr - sb1 - flags_off
            return bytes(mem[off:off + n])
    p = _profile(symbols={"gSaveBlock1Ptr": Symbol(0x03005D8C, 4, ["t"]), "sb1.flags": Symbol(flags_off, 0x12C, ["t"])})
    assert read_badges(C(), p) == [1, 7]
    assert read_badges(C(), _profile(symbols={"gSaveBlock1Ptr": Symbol(0x03005D8C, 4, ["t"])})) is None


def test_play_effect_maps_the_merged_effects_by_argument():
    """hns include/move.h:159-193: nonVolatileStatus is a MOVE_EFFECT id, reflectDamage {damagePercent:12,
    damageCategories:4}; an argument with no 1.9.3 effect keeps the 1.15.2 name."""
    from pipeline.rom.tables import play_effect
    ids = load_engine_data("move_effect_ids", _profile())["ids"]
    assert play_effect("EFFECT_NON_VOLATILE_STATUS", ids["MOVE_EFFECT_PARALYSIS"], False, ids) == "EFFECT_PARALYZE"
    assert play_effect("EFFECT_NON_VOLATILE_STATUS", ids["MOVE_EFFECT_FREEZE"], False, ids) == \
        "EFFECT_NON_VOLATILE_STATUS"
    assert play_effect("EFFECT_REFLECT_DAMAGE", 200 | 2 << 12, False, ids) == "EFFECT_MIRROR_COAT"
    assert play_effect("EFFECT_FIXED_PERCENT_DAMAGE", 25, False, ids) == "EFFECT_FIXED_PERCENT_DAMAGE"
    assert play_effect("EFFECT_HIT", 0, True, ids) == "EFFECT_EXPLOSION" and play_effect("EFFECT_HIT", 0, False,
                                                                                         ids) == "EFFECT_HIT"


def _field_move_run(move, gone_after: int | None, prompt: str | None = None, moves_player: bool = False):
    """TravelMixin._field_move on a fake executor facing right at a tree at (6, 5): `gone_after` reads until the object
    goes (None: it stays), `prompt` a yes/no text, `moves_player` Waterfall's climb."""
    from pipeline.exec.travel import TravelMixin
    from pipeline.state.reader import Obj
    reads = {"n": 0}
    tree = Obj(1, 6, 5, 3, 82, False)

    def state():
        reads["n"] += 1
        gone = gone_after is not None and reads["n"] > gone_after
        return NS(mode="overworld", x=5, y=4 if moves_player and gone else 5, text=prompt,
                  objects=[] if gone else [tree])
    ex = NS(_state=state, client=NS(advance=lambda n: None), choose=lambda i: {"status": "done", "steps": 1},
            interact=lambda d, button="A": {"status": "done", "reason": "choice_prompt" if prompt else "advanced",
                                           "steps": 2})
    return TravelMixin._field_move(ex, move, "right")


def test_a_field_move_with_no_prompt_is_done_when_its_object_goes():
    """H&S Cut and Rock Smash run on A with no YES/NO (field_move_scripts_hns.inc:11, :77): the tree gone is done; one
    that stays (no badge, no HM) is still refused. Waterfall (:393): the climb moved the player."""
    assert _field_move_run("Cut", gone_after=3)["reason"] == "field_move"
    assert _field_move_run("Cut", gone_after=None)["reason"] == "field_move_refused"
    assert _field_move_run("Waterfall", gone_after=2, moves_player=True)["reason"] == "field_move"
    # vanilla and Seaglass: the prompt that names the move is still answered yes
    assert _field_move_run("Cut", gone_after=None, prompt="Would you like to CUT it?")["reason"] == "field_move"

