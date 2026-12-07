"""Play-side battle RAM on pokeemerald-expansion 1.15.2 (Heart & Soul v2.0.6), on synthetic RAM built from the compiled
offsets in pipeline/rom/data/layout_expansion_1_15_2.json (no live battle). Expected values:
.superpowers/sdd/expansion-1-15/inventory.md section D. Tests that parse the 1.15.2 headers skip when .scratch/exp1152
or .scratch/hns is absent."""
import re
import struct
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
    # 1.9.3 with no status2-side value and no gStatuses3: still unknown, as before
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
