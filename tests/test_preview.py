import json
import math
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from pipeline import paths
from pipeline.battle.mechanics import rules_for
from pipeline.battle.conditions import Conditions, Entry
from pipeline.battle.preview import (STAT_KEYS, _kills, battle_preview, calc_stats,
                                     compact_row, compact_switch_ins, evolution_packet, infer_evs,
                                     move_learn_packet, switch_warning, to_calc_move, to_calc_pokemon,
                                     type_chart_patch)
from pipeline.battle.state import BattleMon, BattleState
from pipeline.calc.service import CalcError, CalcService
from pipeline.rom.tables import GEN9_TYPE_CHART, Move, Species, TYPE_NAMES

R9 = rules_for({"gen": 9})
NORMAL, FIRE, WATER, GRASS, ELEC, GROUND, FLYING, GHOST = 1, 11, 12, 13, 14, 5, 3, 8
PHYS, SPEC, STAT = 0, 1, 2


def _chart():
    return {TYPE_NAMES[a]: {TYPE_NAMES[d]: GEN9_TYPE_CHART[a][d] / 0x1000 for d in TYPE_NAMES}
            for a in TYPE_NAMES}


MOVES = {
    1: Move(1, "Tackle", NORMAL, PHYS, 40, 100, 35, effect_name="EFFECT_HIT", flags={"contact"}),
    2: Move(2, "Ember", FIRE, SPEC, 40, 100, 25, effect_name="EFFECT_HIT",
            secondary=[{"effect": 3, "chance": 10, "self": False}]),
    3: Move(3, "Water Gun", WATER, SPEC, 40, 100, 25, effect_name="EFFECT_HIT"),
    4: Move(4, "Thunder Wave", ELEC, STAT, 0, 90, 20, effect_name="EFFECT_PARALYZE"),
    5: Move(5, "Quick Attack", NORMAL, PHYS, 40, 100, 30, effect_name="EFFECT_HIT", priority=1),
    6: Move(6, "Flamethrower", FIRE, SPEC, 90, 100, 15, effect_name="EFFECT_HIT"),
    7: Move(7, "Swords Dance", NORMAL, STAT, 0, 0, 20, effect_name="EFFECT_ATTACK_UP_2"),
    8: Move(8, "Earthquake", GROUND, PHYS, 100, 100, 10, effect_name="EFFECT_HIT"),
    9: Move(9, "Scratch", NORMAL, PHYS, 40, 100, 35, effect_name="EFFECT_HIT"),
    10: Move(10, "Surf", WATER, SPEC, 90, 100, 15, effect_name="EFFECT_HIT"),
    11: Move(11, "Fakemove", NORMAL, PHYS, 50, 100, 10),
    12: Move(12, "Wing Attack", FLYING, PHYS, 60, 100, 35, effect_name="EFFECT_HIT"),
    13: Move(13, "Slash", NORMAL, PHYS, 70, 100, 20, effect_name="EFFECT_HIT", crit_stage=1),
    14: Move(14, "Frost Breath", 16, SPEC, 60, 90, 10, effect_name="EFFECT_HIT", flags={"always_crit"}),
    15: Move(15, "Rollout", NORMAL, PHYS, 30, 90, 20, effect_name="EFFECT_ROLLOUT"),
    16: Move(16, "Payback", NORMAL, PHYS, 50, 100, 10, effect_name="EFFECT_PAYBACK"),
    17: Move(17, "Double-Edge", NORMAL, PHYS, 120, 100, 15, effect_name="EFFECT_HIT", flags={"contact"}),
    18: Move(18, "High Jump Kick", 2, PHYS, 130, 90, 10, effect_name="EFFECT_RECOIL_IF_MISS", flags={"contact"}),
}
SPECIES = {
    1: Species(1, "Torchic", {"hp": 45, "atk": 60, "def": 40, "spe": 45, "spa": 70, "spd": 50},
               (FIRE, FIRE), (1, 0, 2), 45),
    2: Species(2, "Combusken", {"hp": 60, "atk": 85, "def": 60, "spe": 55, "spa": 85, "spd": 60},
               (FIRE, 2), (1, 0, 2), 45),
    3: Species(3, "Fakemon", {"hp": 50, "atk": 50, "def": 50, "spe": 50, "spa": 50, "spd": 50},
               (NORMAL, NORMAL), (0, 0, 0), 45),
    4: Species(4, "Nidoran♀", {"hp": 55, "atk": 47, "def": 52, "spe": 41, "spa": 40, "spd": 40},
               (4, 4), (0, 0, 0), 45),
}
ABIL = {1: "Blaze", 2: "Speed Boost", 0: ""}


class FakeTables:
    profile = None

    def species(self, i): return SPECIES[i]
    def move(self, i): return MOVES[i]
    def ability(self, i): return NS(name=ABIL[i])
    def item(self, i): return NS(name="Charcoal")
    def type_chart(self): return _chart()
    def type_chart_diff_vs_gen9(self): return []

    def learnset(self, sid):
        return {1: [(1, 9), (6, 2), (10, 3), (16, 6)], 2: [(0, 5), (1, 9), (6, 2), (14, 6), (20, 8)]}.get(sid, [])

    def evolutions(self, sid):
        return {1: [{"method": 4, "param": 16, "target": 2}]}.get(sid, [])


T = FakeTables()


def bmon(species_id=1, moves=(1,), types=None, spe=50, hp=40, status=None, boosts=None,
         ability="Blaze", item=None, level=20, **kw):
    sp = SPECIES[species_id]
    mv = [{"id": i, "name": MOVES[i].name, "pp": 10, "type": TYPE_NAMES[MOVES[i].type],
           "category": {0: "Physical", 1: "Special", 2: "Status"}[MOVES[i].category],
           "power": MOVES[i].power, "accuracy": MOVES[i].accuracy} for i in moves]
    return BattleMon(
        species_id=species_id, name=sp.name, level=level, hp=hp, max_hp=40,
        status={"name": status, "sleep_turns": 0, "toxic_counter": 0},
        types=types if types is not None else [TYPE_NAMES[t] for t in dict.fromkeys(sp.types)],
        ability=ability, stats={"atk": 40, "def": 40, "spe": spe, "spa": 40, "spd": 40},
        boosts={"atk": 0, "def": 0, "spe": 0, "spa": 0, "spd": 0, "acc": 0, "eva": 0, **(boosts or {})},
        moves=mv, item=item, nature="Hardy", ivs={k: 31 for k in ("hp", "atk", "def", "spe", "spa", "spd")},
        volatile=kw)


def fld(**kw):
    f = {"weather": None, "side": {"you": {}, "foe": {}}, "terrain": None, "trick_room": None,
         "source": "text", "known": True}
    f.update(kw)
    return f


def state(player, foe, field=None):
    return BattleState(True, player, foe, field or fld())


class FakeCalc:
    """Damage = power*2 % (halved by a defender-side reflect for physical, rain x1.5 water /
    x0.5 fire); records requests."""
    def __init__(self): self.calls = []

    def calc(self, a, d, m, field=None):
        self.calls.append((a, d, m, field))
        p = m["overrides"].get("basePower", 0) * 2.0
        f = field or {}
        if f.get("weather") == "rain":
            p *= {"Water": 1.5, "Fire": 0.5}.get(m["overrides"]["type"], 1)
        if m["overrides"]["category"] == "Physical" and (f.get("defenderSide") or {}).get("reflect"):
            p /= 2
        if m.get("isCrit"):
            p *= 1.5
        return {"minPct": p * 0.85, "maxPct": p, "min": int(p * 0.34), "max": int(p * 0.4),
                "koChance": {"text": "3HKO"}, "recoil": [3, 6] if m["name"] == "Double-Edge" else [0, 0]}


# -- bridge ----------------------------------------------------------------------------------

def test_unknown_species_uses_override_fallback():
    spec = to_calc_pokemon(bmon(3), T)
    assert spec["species"] == "Mew" and spec["fallback"] is True
    assert spec["overrides"]["baseStats"] == SPECIES[3].base
    assert "fallback" not in to_calc_pokemon(bmon(1), T)
    mv = to_calc_move({"name": "Fakemove", "type": "Normal", "category": "Physical", "power": 50})
    assert mv["name"] == "Tackle" and mv["fallback"] and mv["overrides"]["basePower"] == 50
    known = to_calc_move({"name": "Flamethrower", "type": "Fire", "category": "Special", "power": 90})
    assert known["name"] == "Flamethrower" and "fallback" not in known
    assert to_calc_pokemon(bmon(4), T)["species"] == "Nidoran-F"


def test_overrides_take_rom_types():
    m = bmon(1, types=["Water", "Flying"])      # species table says Fire
    assert to_calc_pokemon(m, T)["overrides"]["types"] == ["Water", "Flying"]
    assert to_calc_pokemon(bmon(1, types=[]), T)["overrides"]["types"][0] == "Fire"


def test_status_move_no_calc():
    calc = FakeCalc()
    p = battle_preview(state(bmon(1, moves=(4, 1)), bmon(2, moves=(1,), types=["Ground"])), T, calc)
    row = p["mine"][0]
    assert row["status"] is True and "minPct" not in row
    assert all(c[2]["name"] != "Thunder Wave" for c in calc.calls)


def test_speed_order_with_boosts():
    a, b = bmon(1, spe=50), bmon(2, spe=60)
    assert battle_preview(state(a, b), T, FakeCalc())["speed"] == "foe first"
    a = bmon(1, spe=50, boosts={"spe": 1})
    p = battle_preview(state(a, b), T, FakeCalc())
    assert p["speed"] == "you first" and p["order"]["first"] == "you"
    assert battle_preview(state(bmon(1, spe=60), b), T, FakeCalc())["speed"] == "tie"


def test_player_stats_reproduced():
    base = SPECIES[1].base
    ivs = {"hp": 10, "atk": 11, "def": 12, "spe": 13, "spa": 14, "spd": 15}
    evs = {"hp": 4, "atk": 0, "def": 0, "spe": 8, "spa": 12, "spd": 0}
    s = calc_stats(base, 5, ivs, evs, "Modest")     # +spa -atk
    assert s == {"hp": 20, "atk": 9, "def": 9, "spe": 10, "spa": 13, "spd": 10}


# -- amendments ------------------------------------------------------------------------------

def test_burn_passed_to_calc():
    calc = FakeCalc()
    battle_preview(state(bmon(1, moves=(1,), status="brn"), bmon(2)), T, calc)
    a, d, m, f = calc.calls[0]
    assert a["status"] == "brn" and a["ability"] == "Blaze" and a["boosts"]["atk"] == 0
    assert "status" not in d


def test_preview_rows_have_hit_and_effects():
    p = battle_preview(state(bmon(1, moves=(2,)), bmon(3, moves=(1,), ability="")), T, FakeCalc())
    r = p["mine"][0]
    assert r["hit"] == 1.0 and r["effects"] == ["10% burn"] and r["ko"] == "3HKO"
    assert r["expected_pct"] == round((r["minPct"] + r["maxPct"]) / 2, 1)
    assert p["hp"] == {"you": "40/40", "foe": "40/40"}


def test_rolled_hit_count_row_says_its_hits_and_averages_them():
    """Audit A2: a 2-5-hit move's row says min is 2 hits and max 5 (`hit_count`); expected_pct uses the game's
    average count (3.1: 2 and 3 hits 35% each, 4 and 5 hits 15% each), not the middle of 2 and 5 hits."""
    class MultiCalc(FakeCalc):
        def calc(self, a, d, m, field=None):
            return {"minPct": 10.0 * 2, "maxPct": 12.0 * 5, "koChance": {"text": "2HKO"}, "hits": [2, 5]}
    r = battle_preview(state(bmon(1, moves=(1,)), bmon(3, moves=(1,), ability="")), T, MultiCalc())["mine"][0]
    assert r["hit_count"] == [2, 5] and (r["minPct"], r["maxPct"], r["critMaxPct"]) == (20.0, 60.0, 60.0)
    assert r["expected_pct"] == round((10.0 + 12.0) / 2 * 3.1, 1)


def test_status_move_row_reports_why():
    foe = bmon(2, moves=(1,), types=["Ground"])
    row = battle_preview(state(bmon(1, moves=(4,)), foe), T, FakeCalc())["mine"][0]
    assert row["works"] is False and row["why"]


def test_order_and_act_in_preview():
    me = bmon(1, moves=(5, 6), spe=10, status="par")
    foe = bmon(2, moves=(1,), spe=200, confusion_turns=2)
    p = battle_preview(state(me, foe), T, FakeCalc())
    assert p["order"]["basis"]["you"] == "Flamethrower"        # highest expected damage
    assert p["order"]["first"] == "foe"
    assert p["act"]["you"]["p"] == pytest.approx(0.75) and p["act"]["foe"]["p"] < 1
    assert p["status"]["you"] == "PAR" and p["status"]["foe"] == "confused (1–4 turns)"
    me = bmon(1, moves=(5,), spe=10)
    p = battle_preview(state(me, foe), T, FakeCalc())
    assert p["order"]["first"] == "you" and "priority" in p["order"]["why"]


# -- field -----------------------------------------------------------------------------------

def test_rain_boosts_water_halves_fire():
    calc = FakeCalc()
    s = state(bmon(1, moves=(3, 2)), bmon(2, moves=(1,)), fld(weather="rain"))
    p = battle_preview(s, T, calc)
    dry = battle_preview(state(bmon(1, moves=(3, 2)), bmon(2, moves=(1,))), T, FakeCalc())
    assert calc.calls[0][3]["weather"] == "rain"
    assert p["mine"][0]["maxPct"] == pytest.approx(dry["mine"][0]["maxPct"] * 1.5)
    assert p["mine"][1]["maxPct"] == pytest.approx(dry["mine"][1]["maxPct"] * 0.5)


def test_reflect_on_defender_side_only():
    calc = FakeCalc()
    f = fld(side={"you": {}, "foe": {"reflect": True}})
    battle_preview(state(bmon(1, moves=(1,)), bmon(2, moves=(1,)), f), T, calc)
    mine = next(c for c in calc.calls if c[0]["species"] == "Torchic")
    theirs = next(c for c in calc.calls if c[0]["species"] == "Combusken")
    assert mine[3]["defenderSide"]["reflect"] and not mine[3]["attackerSide"].get("reflect")
    assert theirs[3]["attackerSide"]["reflect"] and not theirs[3]["defenderSide"].get("reflect")


def test_field_passed_to_mechanics():
    me = bmon(1, moves=(1,), spe=50, ability="Swift Swim")
    foe = bmon(2, moves=(1,), spe=80)
    assert battle_preview(state(me, foe), T, FakeCalc())["order"]["first"] == "foe"
    assert battle_preview(state(me, foe, fld(weather="rain")), T, FakeCalc())["order"]["first"] == "you"


def test_field_unknown_flagged():
    p = battle_preview(state(bmon(1), bmon(2), fld(source="none", known=False)), T, FakeCalc())
    assert p["field_known"] is False and p["field"]["note"] == "field unknown"
    p = battle_preview(state(bmon(1), bmon(2), fld(weather="sun", source="text",
                       side={"you": {"reflect": True}, "foe": {}})), T, FakeCalc())
    assert p["field_known"] is True and p["field"]["weather"] == "sun"
    assert p["field"]["screens"] == {"you": ["reflect"], "foe": []}


def test_type_chart_patch_empty_for_gen9():
    assert type_chart_patch(T) == {}
    t = NS(type_chart_diff_vs_gen9=lambda: [{"attacker": "Fire", "defender": "Water", "rom": 1.0}])
    assert type_chart_patch(t) == {"Fire": {"Water": 1.0}}


def test_type_chart_patch_sends_the_whole_rom_chart_for_another_gen():
    assert type_chart_patch(T, 3) == T.type_chart() and type_chart_patch(T, 9) == {}


def test_a_species_move_ability_unknown_to_the_calc_gen_is_flagged():
    """The names of an older calc generation (CalcService.names): what it lacks falls back and is flagged."""
    known = {"species": {}, "moves": {}, "abilities": {}, "items": {}}
    spec = to_calc_pokemon(bmon(1), T, **{f"known_{k}": known[k] for k in ("species", "abilities", "items")})
    assert spec["species"] == "Mew" and spec["fallback"] is True
    assert spec["ability_unmodelled"] == "Blaze" and "ability" not in spec
    mv = to_calc_move({"name": "Flare Blitz", "type": "Fire", "category": "Physical", "power": 120}, {})
    assert mv["name"] == "Tackle" and mv["fallback"] is True and mv["overrides"]["basePower"] == 120


def test_an_item_unknown_to_the_calc_gen_is_flagged():
    spec = to_calc_pokemon(bmon(1, item="Life Orb"), T, known_items={"leftovers": "Leftovers"})
    assert "item" not in spec and spec["item_unmodelled"] == "Life Orb"


# -- packets ---------------------------------------------------------------------------------

def _opt(pk, label): return next(o for o in pk["options"] if o["option"] == label)


def test_move_learn_packet_coverage_delta():
    mon = bmon(1, moves=(1, 2, 7, 4))        # Tackle, Ember, Swords Dance, Thunder Wave
    pk = move_learn_packet(mon, 8, T, R9)    # Earthquake
    assert [o["option"] for o in pk["options"]] == [f"forget slot {i}" for i in range(4)] + ["skip"]
    skip = _opt(pk, "skip")
    assert skip["gains"] == [] and skip["loses"] == []
    f0 = _opt(pk, "forget slot 0")           # lose Tackle, gain Earthquake
    assert "Rock" in f0["coverage"]["super_effective"] and "Flying" in f0["coverage"]["neutral"]
    assert any(g.startswith("Rock:") for g in f0["gains"])
    assert any(g.startswith("Fire") or g.startswith("Steel") for g in f0["gains"])
    f1 = _opt(pk, "forget slot 1")           # lose Ember: Grass/Bug/Ice/Steel lose super-effective
    assert any(x.startswith("Grass:") for x in f1["loses"])
    assert f1["keeps"] == {"status": True, "setup": True, "priority": False}
    assert not _opt(pk, "forget slot 2")["keeps"]["setup"]


def test_move_learn_packet_stab_and_stat_fit():
    mon = bmon(1, moves=(1, 2))
    pk = move_learn_packet(mon, 6, T, R9)    # Flamethrower, Fire/Special
    assert pk["new"]["stab"] is True and pk["new"]["uses_stat"] == "spa"
    cur = {m["name"]: m for m in pk["current"]}
    assert cur["Tackle"]["stab"] is False and cur["Tackle"]["uses_stat"] == "atk"
    assert cur["Ember"]["stab"] and cur["Ember"]["secondary"] == ["10% burn"]
    assert pk["mon"]["atk"] == 40 and pk["mon"]["spa"] == 40
    assert pk["new"]["pp"] == "15/15"
    only_normal = move_learn_packet(bmon(1, moves=(1,)), 7, T, R9)
    assert "Ghost" in _opt(only_normal, "skip")["coverage"]["immune"]
    assert _opt(pk, "forget slot 1")["redundant_with"] == []
    assert _opt(pk, "skip")["redundant_with"] == []
    assert {"move": "Ember", "with": "Flamethrower"} in _opt(pk, "forget slot 0")["redundant_with"]


def test_move_learn_packet_upcoming():
    pk = move_learn_packet(bmon(1, moves=(1,), level=8), 6, T, R9, level_cap=15)
    assert pk["upcoming"]["moves"] == [{"level": 10, "move": "Water Gun"},
                                       {"level": 16, "move": "Flamethrower"}]
    ev = pk["upcoming"]["evolutions"][0]
    assert ev["to"] == "Combusken" and ev["level"] == 16 and ev["within_level_cap"] is False
    assert pk["notes"] == ["relearner: unknown"]


def test_move_learn_packet_party_mon():
    mon = NS(species=1, level=5, moves=[1, 2, 0, 0], pp=[35, 25, 0, 0],
             stats={"atk": 9, "def": 8, "spe": 9, "spa": 11, "spd": 9})
    pk = move_learn_packet(mon, 3, T, R9)
    assert [m["name"] for m in pk["current"]] == ["Tackle", "Ember"] and pk["mon"]["spa"] == 11
    assert len(pk["options"]) == 3


def test_evolution_packet_moves_before_after():
    mon = bmon(1, moves=(1, 2), level=8)
    pk = evolution_packet(mon, 1, 2, T)
    assert pk["from"] == "Torchic" and pk["to"] == "Combusken"
    assert pk["base_stats"]["delta"]["atk"] == 25 and pk["types"]["after"] == ["Fire", "Fighting"]
    # Torchic learns Water Gun @10 and Quick Attack... evolved never learns Water Gun
    lost = {m["move"]: m["evolved_level"] for m in pk["moves"]["pre_evo_moves_delayed_or_lost"]}
    assert lost == {"Water Gun": "never"}
    assert pk["moves"]["on_evolution"] == ["Quick Attack"]
    assert "gained_on_evolving" not in pk["moves"]
    assert all(m["level"] > 0 for m in pk["moves"]["evolved_learns_next"])
    assert pk["moves"]["now"] == ["Tackle", "Ember"]


def test_evolution_packet_lists_moves_the_evolved_form_learns_at_a_passed_level():
    """Vulpix -> Ninetales shape: Torchic learns move 6 at 16, Combusken at 14; evolving at 15 loses it."""
    pk = evolution_packet(bmon(1, moves=(1, 2), level=15), 1, 2, T)
    lost = {m["move"]: m["evolved_level"] for m in pk["moves"]["pre_evo_moves_delayed_or_lost"]}
    assert lost[T.move(6).name] == "never"


# -- real calc (optional) ----------------------------------------------------------------------

def test_rain_with_real_calc():
    import shutil
    from pipeline.calc.service import CALC_DIR
    if shutil.which("node") is None or not (CALC_DIR / "node_modules").is_dir():
        pytest.skip("node/calc not installed")
    svc = CalcService()
    try:
        dry = battle_preview(state(bmon(1, moves=(3,)), bmon(2, moves=(1,))), T, svc)
        wet = battle_preview(state(bmon(1, moves=(3,)), bmon(2, moves=(1,)), fld(weather="rain")), T, svc)
    finally:
        svc.close()
    assert wet["mine"][0]["maxPct"] > dry["mine"][0]["maxPct"] * 1.3


def test_gastro_acid_with_real_calc():
    """A suppressed ability gives the numbers of a Pokemon with none, never the species' own (Torchic's, Fakemon's)."""
    import shutil
    from pipeline.calc.service import CALC_DIR
    if shutil.which("node") is None or not (CALC_DIR / "node_modules").is_dir():
        pytest.skip("node/calc not installed")
    svc = CalcService()

    def top(move, me, foe):
        r = battle_preview(state(bmon(3, moves=(move,), **me), bmon(3, moves=(1,), **foe)), T, svc)["mine"][0]
        assert "error" not in r and "ability_unmodelled" not in r
        return r["maxPct"], r.get("no_effect")
    none, off = {"ability": "Ball Fetch"}, {"gastro_acid": True}
    try:
        tackle, quake = top(1, none, none)[0], top(8, none, none)[0]
        huge, coat = {"ability": "Huge Power"}, {"ability": "Fur Coat"}
        assert top(1, huge, none)[0] > 1.7 * tackle and top(1, {**huge, **off}, none)[0] == tackle
        assert top(1, none, coat)[0] < 0.6 * tackle and top(1, none, {**coat, **off})[0] == tackle
        lev = {"ability": "Levitate"}
        assert top(8, none, lev) == (0, "ability: Levitate") and top(8, none, {**lev, **off}) == (quake, None)
        assert top(1, {**huge, **off}, {**coat, **off})[0] == tackle
        # Mold Breaker's own Gastro Acid gives the target's ability back
        breaker = {"ability": "Mold Breaker"}
        assert top(8, breaker, lev)[0] == quake and top(8, {**breaker, **off}, lev)[0] == 0
        # a species whose own first ability the calc would fill in: Bronzor's Levitate
        SPECIES[905] = Species(905, "Bronzor", SPECIES[3].base, (NORMAL, NORMAL), (0, 0, 0), 45)
        foe = bmon(905, moves=(1,), ability="Levitate", gastro_acid=True)
        assert battle_preview(state(bmon(3, moves=(8,), **none), foe), T, svc)["mine"][0]["maxPct"] == quake
        foe = bmon(905, moves=(1,), ability="Levitate", smack_down=True)
        r = battle_preview(state(bmon(3, moves=(8,), **none), foe), T, svc)["mine"][0]
        assert r["maxPct"] == quake and "grounded" in r
    finally:
        SPECIES.pop(905, None)
        svc.close()


@pytest.mark.parametrize("shield", [None, "Ability Shield"])
def test_an_ability_shield_keeps_shell_armor_from_a_sure_no_crit_row(shield):
    foe = bmon(3, moves=(1,), ability="Shell Armor", item=shield)
    r = battle_preview(state(bmon(1, moves=(1,), ability="Mold Breaker"), foe), T, FakeCalc())["mine"][0]
    assert (r["crit_chance"] == 0) is (r["critMaxPct"] == r["maxPct"]) is bool(shield)


@pytest.mark.parametrize("ability", ["Contrary", "Simple", "Color Change", "Ripen"])
def test_item_notes_leave_out_an_ability_under_gastro_acid(ability):
    def notes(**v):
        foe = bmon(2, moves=(1,), ability=ability, item="Oran Berry", **v)
        p = battle_preview(state(bmon(1), foe), _BerryTables(), FakeCalc())
        assert p["facts"]["foe"]["ability"] == ability
        return " ".join(p["item_notes"]["foe"])
    plain = "Oran Berry: heals 10 HP when its holder falls to half HP or less"
    assert ability in notes() and notes(gastro_acid=True) == plain


def test_crit_worst_case_row():
    p = battle_preview(state(bmon(1, moves=(2, 4)), bmon(3, moves=(1,), ability="")), T, FakeCalc())
    r = p["mine"][0]
    assert r["critMaxPct"] == pytest.approx(r["maxPct"] * 1.5) and r["crit_chance"] == pytest.approx(1 / 24, abs=1e-3)
    assert "critMaxPct" not in p["mine"][1]
    assert p["theirs"][0]["critMaxPct"] > p["theirs"][0]["maxPct"]


def test_crit_chance_modifiers_and_armor():
    calc = FakeCalc()
    me = bmon(1, moves=(1,), item="Scope Lens", focus_energy=True)
    p = battle_preview(state(me, bmon(3, moves=(1,), ability="")), T, calc)
    assert p["mine"][0]["crit_chance"] == 1.0            # stage 3 at Gen 9
    p = battle_preview(state(me, bmon(3, moves=(1,), ability="Battle Armor")), T, calc)
    assert p["mine"][0]["crit_chance"] == 0.0
    assert any(c[2].get("isCrit") for c in calc.calls)


def test_crit_chance_reads_the_rom_move_crit_stage():
    def cc(move, foe=None, field=None, **kw):
        p = battle_preview(state(bmon(1, moves=(move,), **kw), foe or bmon(3, moves=(1,), ability=""), field),
                           T, FakeCalc())
        return p["mine"][0]["crit_chance"]
    assert cc(13) == 0.125                                   # Slash: ROM crit stage 1
    assert cc(1) == pytest.approx(1 / 24, abs=1e-3)          # stage 0
    assert cc(14) == 1.0                                     # Frost Breath: always crits
    assert cc(13, foe=bmon(3, moves=(1,), ability="Shell Armor")) == 0.0
    assert cc(14, foe=bmon(3, moves=(1,), ability="Shell Armor")) == 0.0
    assert cc(13, field=fld(side={"you": {}, "foe": {"lucky_chant": True}})) == 0.0
    assert cc(13, focus_energy=True) == 1.0                  # stage 3
    assert cc(13, item="Razor Claw") == 0.5                  # stage 2
    assert cc(1, laser_focus=True) == 1.0
    assert cc(1, ability="Merciless", foe=bmon(3, moves=(1,), ability="", status="psn")) == 1.0


def test_foe_stats_note_and_ev_inference():
    foe = bmon(2, moves=(1,), level=20)
    base = SPECIES[2].base
    ivs = foe.ivs
    foe.max_hp = calc_stats(base, 20, ivs, {}, "Hardy")["hp"]
    zero = {k: 0 for k in ivs}
    ram = calc_stats(base, 20, ivs, {**zero, "atk": 252}, "Hardy")
    foe.stats = {k: calc_stats(base, 20, ivs, zero, "Hardy")[k] for k in ("atk", "def", "spe", "spa", "spd")}
    foe.stats["atk"] = ram["atk"]
    calc = FakeCalc()
    me = bmon(1, moves=(1,))
    p = battle_preview(state(me, foe), T, calc)
    assert "foe stats differ" in p["stats_note"] and "atk" in p["stats_note"]
    foe_spec = next(c[0] for c in calc.calls if c[0]["species"] == "Combusken")
    assert calc_stats(base, 20, ivs, foe_spec["evs"], "Hardy")["atk"] == ram["atk"]
    assert 0 < foe_spec["evs"]["atk"] <= 252
    # one unsolvable stat keeps the solved Attack; one above what 252 EVs give takes 252, the safe side
    foe.stats["spe"] += 50
    calc = FakeCalc()
    p = battle_preview(state(me, foe), T, calc)
    assert "no EV solves spe" in p["stats_note"] and "assumed EV 252" in p["stats_note"]
    evs = next(c[0] for c in calc.calls if c[0]["species"] == "Combusken")["evs"]
    assert calc_stats(base, 20, ivs, evs, "Hardy")["atk"] == ram["atk"]
    assert evs["spe"] == 252


def test_unsolvable_foe_stat_takes_the_higher_side():
    base = SPECIES[2].base
    ivs = {k: 31 for k in STAT_KEYS}
    zero = dict.fromkeys(STAT_KEYS, 0)
    stat = lambda k, ev: calc_stats(base, 20, ivs, {**zero, k: ev}, "Hardy")[k]  # noqa: E731
    # an EV step never adds 2 points below level 100, so a stat fails to solve only past either end:
    # Defense below EV 0's keeps EV 0 (higher: our damage not overstated), Sp. Atk above 252's takes 252
    stats = {k: stat(k, 0) for k in ("atk", "def", "spe", "spa", "spd")}
    stats["def"] -= 3
    stats["spa"] = stat("spa", 252) + 5
    stats["atk"] = stat("atk", 100)
    foe = NS(species_id=2, level=20, ivs=ivs, nature="Hardy", max_hp=stat("hp", 0), stats=stats)
    evs, note = infer_evs(foe, NS(species=lambda i: NS(base=base)))
    assert evs["def"] == 0 and evs["spa"] == 252 and stat("atk", evs["atk"]) == stats["atk"]
    assert "no EV solves def" in note and "spa (RAM" in note


def test_on_evolution_labelled_not_level_zero():
    mon = bmon(2, moves=(1,), level=5)
    pk = move_learn_packet(mon, 6, T, R9)
    assert pk["upcoming"]["on_evolution"] == ["Quick Attack"]
    assert all(m["level"] > 0 for m in pk["upcoming"]["moves"])


def test_evolution_method_names():
    pk = move_learn_packet(bmon(1, moves=(1,), level=8), 6, T, R9)
    assert pk["upcoming"]["evolutions"][0]["method"] == "EVO_LEVEL"


def test_preview_shows_nonzero_boosts_only():
    p = battle_preview(state(bmon(1), bmon(2, boosts={"atk": -1})), T, FakeCalc())
    assert p["boosts"] == {"foe": {"atk": -1}}
    p = battle_preview(state(bmon(1, boosts={"spe": 2, "eva": -1}), bmon(2)), T, FakeCalc())
    assert p["boosts"] == {"you": {"spe": 2, "eva": -1}}
    assert battle_preview(state(bmon(1), bmon(2)), T, FakeCalc())["boosts"] == {}


def test_foe_shedinja_hp_1_needs_no_ev_note():
    base = {"hp": 1, "atk": 90, "def": 45, "spe": 40, "spa": 30, "spd": 30}
    ivs = {k: 31 for k in base}
    stats = calc_stats(base, 25, ivs, {}, "Hardy")
    assert stats["hp"] == 1
    foe = NS(species_id=292, level=25, ivs=ivs, nature="Hardy", max_hp=1,
             stats={k: v for k, v in stats.items() if k != "hp"})
    assert infer_evs(foe, NS(species=lambda i: NS(base=base))) == (None, None)


# -- variable-power moves: the ROM's placeholder power 1 never reaches the calc --------------------

def _mv(name, type_, cat, power, effect):
    return {"id": 0, "name": name, "type": type_, "category": cat, "power": power, "pp": 10, "accuracy": 100,
            "effect_name": effect}


RETURN = _mv("Return", "Normal", "Physical", 1, "EFFECT_RETURN")
IV31 = {k: 31 for k in ("hp", "atk", "def", "spe", "spa", "spd")}


def test_return_power_from_friendship():
    assert to_calc_move(RETURN, mon=NS(friendship=255))["overrides"]["basePower"] == 102
    assert to_calc_move(RETURN, mon=NS(friendship=0))["overrides"]["basePower"] == 1
    frus = _mv("Frustration", "Normal", "Physical", 1, "EFFECT_FRUSTRATION")
    assert to_calc_move(frus, mon=NS(friendship=0))["overrides"]["basePower"] == 102


def test_return_friendship_unknown_max_for_foe_unknown_for_us():
    foe = to_calc_move(RETURN, mon=NS(friendship=None), foe=True)
    assert foe["overrides"]["basePower"] == 102 and "friendship" in foe["note"]
    mine = to_calc_move(RETURN, mon=NS(friendship=None))
    assert mine["unknown"] and "basePower" not in mine["overrides"]


def test_hidden_power_type_from_ivs():
    hp = _mv("Hidden Power", "Normal", "Special", 60, "EFFECT_HIDDEN_POWER")
    assert to_calc_move(hp, mon=NS(ivs=IV31))["overrides"] == {"type": "Dark", "category": "Special",
                                                                "basePower": 60}
    # type bits 0b111100 = 60: 15*60//63 + 2 = 16, past Mystery -> 17 Dragon
    assert to_calc_move(hp, mon=NS(ivs=dict(IV31, hp=30, atk=30)))["overrides"]["type"] == "Dragon"


def test_no_placeholder_power_reaches_calc():
    fixed = to_calc_move({"name": "Flamethrower", "type": "Fire", "category": "Special", "power": 90})
    assert fixed["overrides"]["basePower"] == 90
    for name, eff in (("Low Kick", "EFFECT_LOW_KICK"), ("Seismic Toss", "EFFECT_LEVEL_DAMAGE"),
                      ("Gyro Ball", "EFFECT_GYRO_BALL")):
        cm = to_calc_move(_mv(name, "Fighting", "Physical", 1, eff))
        assert "basePower" not in cm["overrides"] and "unknown" not in cm
    for name, eff in (("Counter", "EFFECT_COUNTER"), ("Super Fang", "EFFECT_SUPER_FANG"),
                      ("Beat Up", "EFFECT_BEAT_UP"), ("Zap Thing", "EFFECT_WHATEVER")):
        cm = to_calc_move(_mv(name, "Normal", "Physical", 1, eff))
        assert cm["unknown"] and cm["note"] and "basePower" not in cm["overrides"]
    cm = to_calc_move(_mv("Present", "Normal", "Physical", 1, "EFFECT_PRESENT"))
    assert cm["overrides"]["basePower"] == 120 and cm["power_range"] == (40, 120) and "unknown" not in cm


def test_preview_row_for_unmodelled_move_says_unknown():
    MOVES[13] = Move(13, "Present", NORMAL, PHYS, 1, 90, 15, effect_name="EFFECT_BEAT_UP")
    calc = FakeCalc()
    try:
        p = battle_preview(state(bmon(1, moves=(13, 1)), bmon(3, moves=(1,), ability="")), T, calc)
    finally:
        del MOVES[13]
    row = p["mine"][0]
    assert row["damage"] == "unknown" and "minPct" not in row and "maxPct" not in row and row["note"]
    assert all(c[2]["name"] != "Present" for c in calc.calls)
    assert p["order"]["basis"]["you"] == "Tackle"


def _theirs(effect, me, foe_kw, cat=PHYS):
    """The foe's row for a power-1 move of `effect` (id 99) against `me`; `foe_kw` builds the foe (bmon)."""
    MOVES[99] = Move(99, "Odd Move", NORMAL, cat, 1, 100, 10, effect_name=effect)
    calc = FakeCalc()
    try:
        p = battle_preview(state(me, bmon(3, moves=(99,), **{"ability": "", **foe_kw})), T, calc)
    finally:
        del MOVES[99]
    assert all(c[2]["name"] != "Odd Move" for c in calc.calls)
    return p["theirs"][0]


def test_bide_row_is_a_bound_from_the_foes_hp_and_warns_only_when_it_can_ko():
    from pipeline.battle.preview import switch_warning
    from pipeline.exec.grind import one_shot
    me = bmon(1, moves=(1,), hp=40)
    r = _theirs("EFFECT_BIDE", me, dict(hp=15, level=6))
    # not storing yet: all it can store is what it takes and survives, 15 - 1 HP; twice that is 28 of our 40 HP
    assert r["bound"] and r["maxPct"] == 70.0 and "minPct" not in r and "damage" not in r and r["why"]
    assert "expected_pct" not in r and "note" not in r
    assert switch_warning([r], "TANK", 40, 40) is None
    assert not one_shot({"theirs": [r]}, NS(hp=40, max_hp=40))
    w = switch_warning([r], "TANK", 20, 40)
    assert "Odd Move can KO TANK" in w and "at most" in w and "unknown" not in w
    assert one_shot({"theirs": [r]}, NS(hp=20, max_hp=40))
    # storing already: what it has stored is unread, so the bound is from its max HP: 2 x 39 = 78 HP
    r = _theirs("EFFECT_BIDE", me, dict(hp=15, level=6, bide_turns=1))
    assert r["maxPct"] == 195.0
    assert one_shot({"theirs": [{"move": "Present", "damage": "unknown"}]}, NS(hp=40, max_hp=40))


def _ranged(effect, mine=(1,), theirs=(1,), cat=PHYS, foe_ability=""):
    """A preview where move 99 (power 1, `effect`) is in `mine` / `theirs` (move ids for bmon)."""
    MOVES[99] = Move(99, "Odd Move", NORMAL, cat, 1, 100, 10, effect_name=effect)
    calc = FakeCalc()
    try:
        p = battle_preview(state(bmon(1, moves=mine), bmon(3, moves=theirs, ability=foe_ability)), T, calc)
    finally:
        del MOVES[99]
    return p, calc


def test_foe_magnitude_runs_the_calc_at_both_ends_of_its_power():
    p, calc = _ranged("EFFECT_MAGNITUDE", theirs=(99,))
    powers = [m["overrides"]["basePower"] for a, d, m, f in calc.calls if a["species"] == "Mew"]
    assert 10 in powers and 150 in powers
    r = p["theirs"][0]
    assert "damage" not in r and "note" not in r
    assert (r["minPct"], r["maxPct"], r["critMaxPct"]) == (17.0, 300.0, 450.0)   # min at 10, max at 150
    assert r["why"] == "power rolls 10-150" and r["ko"].startswith("at power 150")
    assert not [w for w in p["warnings"] if "unknown" in w]


def test_our_ranged_rows_show_the_true_range_present_may_heal_spit_up_count_unread():
    p, _ = _ranged("EFFECT_PRESENT", mine=(99,))
    r = p["mine"][0]
    assert (r["minPct"], r["maxPct"]) == (0.0, 240.0) and "heals" in r["why"] and r["why"].startswith("power rolls")
    p, _ = _ranged("EFFECT_SPIT_UP", theirs=(99,), cat=SPEC)
    r = p["theirs"][0]
    assert (r["minPct"], r["maxPct"]) == (170.0, 600.0) and "Stockpile" in r["why"] and "not tracked" in r["why"]
    p, _ = _ranged("EFFECT_TRUMP_CARD", mine=(99,))
    assert (p["mine"][0]["minPct"], p["mine"][0]["maxPct"]) == (68.0, 400.0)


def test_ranged_foe_row_is_lifted_by_an_unmodelled_ability():
    p, _ = _ranged("EFFECT_MAGNITUDE", theirs=(99,), foe_ability="Water Power")
    assert p["theirs"][0]["could_be_up_to"] == 600.0


def test_unknown_foe_damage_against_the_active_pokemon_is_warned():
    p, _ = _ranged("EFFECT_BEAT_UP", theirs=(99, 1))
    assert p["theirs"][0]["damage"] == "unknown"
    assert "damage of the foe's Odd Move against your Torchic is unknown: not known to be safe" in p["warnings"]


def test_a_move_that_calls_another_is_unknown_damage_not_status():
    p, _ = _ranged("EFFECT_METRONOME", theirs=(99,), cat=STAT)
    r = p["theirs"][0]
    assert r["damage"] == "unknown" and r["why"] == "calls another move"
    assert "status" not in r and "works" not in r
    assert "Odd Move" in switch_warning(p["theirs"], "TANK", 40, 40)
    assert any("Odd Move against your Torchic is unknown" in w for w in p["warnings"])


def test_counter_mirror_coat_metal_burst_bound_by_the_users_hp():
    me = bmon(1, moves=(1,), hp=40)
    assert _theirs("EFFECT_COUNTER", me, dict(hp=11))["maxPct"] == 55.0
    assert _theirs("EFFECT_MIRROR_COAT", me, dict(hp=11), cat=SPEC)["maxPct"] == 55.0
    assert _theirs("EFFECT_METAL_BURST", me, dict(hp=11))["maxPct"] == 40.0  # 16 HP


def test_exact_damage_rows_ohko_super_fang_endeavor_psywave():
    foe = dict(hp=10, level=20)
    r = _theirs("EFFECT_OHKO", bmon(1, hp=30, level=20), foe)
    assert r["minPct"] == r["maxPct"] == 75.0 and "bound" not in r
    assert _theirs("EFFECT_OHKO", bmon(1, hp=30, level=21), foe)["maxPct"] == 0       # fails on a higher level
    assert _theirs("EFFECT_OHKO", bmon(1, hp=30, ability="Sturdy"), dict(foe, ability="Keen Eye"))["maxPct"] == 0
    assert _theirs("EFFECT_OHKO", bmon(1, hp=30, ability="Sturdy"), foe)["maxPct"] == 75   # its ability unread: it may break Sturdy
    assert _theirs("EFFECT_OHKO", bmon(1, hp=40, item="Focus Sash"), foe)["maxPct"] == 97.5  # 39 HP
    assert _theirs("EFFECT_SUPER_FANG", bmon(1, hp=31), foe)["maxPct"] == 37.5       # 15 HP
    assert _theirs("EFFECT_ENDEAVOR", bmon(1, hp=31), foe)["maxPct"] == 75          # at most 30 of 40 HP: the user may be hurt first
    assert _theirs("EFFECT_ENDEAVOR", bmon(1, hp=9), foe)["bound"] is True
    assert _theirs("EFFECT_OHKO", bmon(1, hp=30, ability="Sturdy"), dict(foe, ability="Mold Breaker"))["maxPct"] == 75
    r = _theirs("EFFECT_PSYWAVE", bmon(1, hp=40), foe)
    assert (r["minPct"], r["maxPct"]) == (25.0, 75.0) and "expected_pct" in r       # 10..30 HP at Lv 20


def test_return_real_calc_range():
    import shutil
    from pipeline.calc.service import CALC_DIR
    if shutil.which("node") is None or not (CALC_DIR / "node_modules").is_dir():
        pytest.skip("node/calc not installed")
    MOVES[14] = Move(14, "Return", NORMAL, PHYS, 1, 100, 20, effect_name="EFFECT_RETURN")
    me, foe = bmon(3, moves=(14, 1), ability=""), bmon(3, moves=(14,), ability="")
    me.friendship = 255
    for m in (me, foe):  # RAM stats = EV 0 stats, so no EVs are inferred and both sides mirror
        st = calc_stats(SPECIES[3].base, 20, m.ivs, {}, "Hardy")
        m.max_hp, m.hp, m.stats = st["hp"], st["hp"], {k: v for k, v in st.items() if k != "hp"}
    svc = CalcService()
    try:
        p = battle_preview(state(me, foe), T, svc)
    finally:
        svc.close()
        del MOVES[14]
    ret, tackle = p["mine"]
    assert 2.2 < ret["maxPct"] / tackle["maxPct"] < 2.9      # 102 vs 40 power, not the placeholder 1
    assert p["theirs"][0]["maxPct"] == ret["maxPct"] and "friendship" in p["theirs"][0]["note"]


def test_no_effect_row_and_a_real_calc_error_stay_apart():
    from pipeline.calc.service import CalcError

    class Calc(FakeCalc):
        def calc(self, a, d, m, field=None):
            if m["overrides"]["type"] == "Water":
                return {"minPct": 0, "maxPct": 0, "koChance": None, "noEffect": "ability: Water Absorb"}
            if m["overrides"]["type"] == "Fire":
                raise CalcError("boom")
            return super().calc(a, d, m, field)
    p = battle_preview(state(bmon(1, moves=(3, 2, 1)), bmon(2)), T, Calc())
    wg, ember, tackle = p["mine"]
    assert (wg["minPct"], wg["maxPct"], wg["expected_pct"]) == (0, 0, 0) and "error" not in wg
    assert wg["no_effect"] == "ability: Water Absorb"
    assert ember["error"] == "boom" and "no_effect" not in ember and "minPct" not in ember
    assert "no_effect" not in tackle and tackle["maxPct"] > 0


def test_unverified_move_fields_give_unknown_damage():
    """A ROM profile whose MoveInfo offsets did not pass battle_facts: no damage numbers, every move unknown."""
    class Unverified(FakeTables):
        profile = NS(mechanics={"gen": 9})
    calc = FakeCalc()
    p = battle_preview(state(bmon(1, moves=(6, 4)), bmon(2, moves=(1,))), Unverified(), calc, rules=R9)
    for row in p["mine"] + p["theirs"]:
        assert row["damage"] == "unknown" and "minPct" not in row and "not verified" in row["note"]
        assert not row.get("status")
    assert calc.calls == []

    class Verified(FakeTables):
        profile = NS(mechanics={"gen": 9, "move_fields": {"kind": "verified"}})
    assert "minPct" in battle_preview(state(bmon(1, moves=(6,)), bmon(2, moves=(1,))), Verified(), FakeCalc(),
                                      rules=R9)["mine"][0]


# -- moves whose power grows or doubles -------------------------------------------------------------

def _rollout_state(streak, ability="Blaze"):
    st = state(bmon(1, moves=(15,)), bmon(2, moves=(15,), ability=ability))
    st.conditions = Conditions(streak=streak)
    return st


def test_foe_rollout_is_sent_at_its_next_step_and_says_how_far_it_grows():
    calc = FakeCalc()
    p = battle_preview(_rollout_state({"you": ("", 0), "foe": ("rollout", 2)}), T, calc)
    foe_powers = [m["overrides"]["basePower"] for a, d, m, f in calc.calls if a["species"] == "Combusken"]
    assert foe_powers[0] == 120                                    # third hit in a row: x4
    row = p["theirs"][0]
    assert row["maxPct"] == 240 and row["power_assumed"].startswith("x4")
    assert row["grows_to"] == 960                                  # x16 at the top step


def test_foe_rollout_with_an_unknown_streak_is_shown_at_the_top_step():
    p = battle_preview(_rollout_state({"you": None, "foe": None}), T, FakeCalc())
    assert p["theirs"][0]["maxPct"] == 960 and p["theirs"][0]["grows_to"] == 960


def test_grows_to_is_lifted_by_an_unmodelled_foe_ability():
    p = battle_preview(_rollout_state({"you": ("", 0), "foe": ("rollout", 1)}, ability="Water Power"), T, FakeCalc())
    assert p["theirs"][0]["grows_to"] == 1920


def test_our_rollout_shows_its_next_use_and_how_far_it_grows():
    p = battle_preview(_rollout_state({"you": ("rollout", 2), "foe": ("", 0)}), T, FakeCalc())
    row = p["mine"][0]
    assert row["maxPct"] == 240 and row["power_assumed"] == "x4: its next use in a row"
    assert isinstance(row["grows"], str) and row["grows_to"] == 960
    assert row["next_hit"] == [204.0, 240.0]                       # the third use in a row: x4
    unknown = battle_preview(_rollout_state({"you": None, "foe": None}), T, FakeCalc())["mine"][0]
    assert unknown["grows_to"] == 960 and "next_hit" not in unknown


def test_foe_echoed_voice_goes_to_the_calc_at_its_top_power_whatever_the_streaks():
    MOVES.setdefault(40, Move(40, "Echoed Voice", NORMAL, SPEC, 40, 100, 15, effect_name="EFFECT_ECHOED_VOICE"))

    def preview(streak):
        calc = FakeCalc()
        st = state(bmon(1, moves=(40,)), bmon(2, moves=(40,)))
        st.conditions = Conditions(streak=streak)
        p = battle_preview(st, T, calc)
        return next(m for a, d, m, f in calc.calls if a["species"] == "Combusken")["overrides"]["basePower"], p
    for streak in ({"you": ("echoed voice", 1), "foe": ("", 0)}, {"you": ("", 0), "foe": ("echoed voice", 3)},
                   {"you": None, "foe": None}):
        power, p = preview(streak)
        assert power == 200 and "any battler" in p["theirs"][0]["power_assumed"]
        mine = p["mine"][0]                       # ours: base power, how far it grows, no next step
        assert mine["maxPct"] == 80 and mine["grows_to"] == 400 and "next_hit" not in mine


def test_foe_grows_to_is_never_below_its_own_row(monkeypatch):
    import pipeline.battle.preview as pv
    real = pv.row_adjust

    def raise_foe(row, side, *a, **kw):        # a row_adjust factor the extra grows_to calc does not see
        real(row, side, *a, **kw)
        if side == "foe":
            row["maxPct"] = 5000.0
    monkeypatch.setattr(pv, "row_adjust", raise_foe)
    row = battle_preview(_rollout_state({"you": ("", 0), "foe": ("", 0)}), T, FakeCalc())["theirs"][0]
    assert row["grows_to"] == 5000.0


def test_foe_payback_is_doubled_once():
    calc = FakeCalc()
    p = battle_preview(state(bmon(1, moves=(1,)), bmon(2, moves=(16,))), T, calc)
    m = next(m for a, d, m, f in calc.calls if a["species"] == "Combusken")
    assert m["overrides"]["basePower"] == 100 and m["name"] == "Tackle"   # not the calc's own Payback x2 again
    assert p["theirs"][0]["power_assumed"].startswith("x2")


# -- abilities the calc does not know --------------------------------------------------------------

def test_unknown_foe_ability_is_flagged_and_bounded():
    p = battle_preview(state(bmon(), bmon(ability="Water Power")), T, FakeCalc())
    row = next(r for r in p["theirs"] if "maxPct" in r)
    assert row["ability_unmodelled"] == "Water Power"
    assert row["could_be_up_to"] == math.ceil(round(row["maxPct"] * 20, 6)) / 10       # rounded up: never less
    assert row["crit_could_be_up_to"] == math.ceil(round(row["critMaxPct"] * 20, 6)) / 10
    assert all("could_be_up_to" not in r for r in p["mine"])          # our rows are never raised


def test_our_unknown_ability_is_flagged_not_bounded():
    p = battle_preview(state(bmon(ability="Water Power"), bmon()), T, FakeCalc())
    row = p["mine"][0]
    assert row["ability_unmodelled"] == "Water Power" and "could_be_up_to" not in row
    assert all("ability_unmodelled" not in r for r in p["theirs"])


def test_unread_ability_is_not_flagged():
    p = battle_preview(state(bmon(), bmon(ability="")), T, FakeCalc())
    assert all("ability_unmodelled" not in r for r in p["theirs"])


def test_kills_and_switch_warning_use_the_bound():
    r = {"move": "Bubble Beam", "maxPct": 70.0, "critMaxPct": 80.0, "could_be_up_to": 105.0}
    assert _kills(r, "maxPct", 100, 100)
    assert "can KO" in switch_warning([r], "Lighthouse", 100, 100)
    assert not _kills({"move": "Bubble Beam", "maxPct": 70.0}, "maxPct", 100, 100)
    assert _kills({"critMaxPct": 80.0, "crit_could_be_up_to": 120.0}, "critMaxPct", 100, 100)


def _profiled(effects):
    class Profiled(FakeTables):
        profile = NS(mechanics={"move_fields": {"kind": "verified"}, "ability_effects": effects})
    return Profiled()


def test_profile_type_boost_replaces_the_flag():
    foe = bmon(2, moves=(3, 1), ability="Water Power")
    plain = battle_preview(state(bmon(), foe), T, FakeCalc())["theirs"]
    boosted = battle_preview(state(bmon(), foe), _profiled({"Water Power": {"type_boost": {"Water": 1.5}}}),
                             FakeCalc())["theirs"]
    water, tackle = boosted
    assert water["maxPct"] == plain[0]["maxPct"] * 1.5 and water["critMaxPct"] == plain[0]["critMaxPct"] * 1.5
    assert water["minPct"] == plain[0]["minPct"] * 1.5
    assert water["ability_applied"] == "Water Power"
    assert water["ko"] != plain[0]["ko"] and "not recomputed" in water["ko"]   # the calc's text was for unboosted
    assert plain[1]["ko"].startswith(tackle["ko"] + "; ")      # unflagged: no "if its ability boosts it" tail
    assert tackle["maxPct"] == plain[1]["maxPct"]              # another type is not boosted
    for r in boosted:
        assert "ability_unmodelled" not in r and "could_be_up_to" not in r


def test_profile_as_sends_that_ability_to_the_calc():
    t = _profiled({"Water Power": {"as": "Torrent"}})
    spec = to_calc_pokemon(bmon(ability="Water Power"), t)
    assert spec["ability"] == "Torrent" and "ability_unmodelled" not in spec
    assert to_calc_pokemon(bmon(ability="Water Power"), T)["ability_unmodelled"] == "Water Power"
    assert "ability" not in to_calc_pokemon(bmon(ability="Water Power"), T)    # nothing unknown goes to the calc
    bad = to_calc_pokemon(bmon(ability="Water Power"), _profiled({"Water Power": {"as": "Not An Ability"}}))
    assert "ability" not in bad and bad["ability_unmodelled"] == "Water Power"


def test_foe_boost_and_bound_round_up():
    class Calc(FakeCalc):
        def calc(self, a, d, m, field=None):
            return {"minPct": 10.1, "maxPct": 10.1, "koChance": None}     # 10.1 * 1.5 = 15.15; the bound 10.1 * 2 = 20.2
    t = _profiled({"Water Power": {"type_boost": {"Water": 1.5}}})
    foe, me = bmon(2, moves=(3,), ability="Water Power"), bmon(moves=(3,), ability="Water Power")
    p = battle_preview(state(me, foe), t, Calc())
    assert p["theirs"][0]["maxPct"] == 15.2 and p["mine"][0]["maxPct"] == round(10.1 * 1.5, 1)
    assert battle_preview(state(bmon(), bmon(ability="Water Power")), T, Calc())["theirs"][0]["could_be_up_to"] == 20.2


def test_seaglass_profile_doubles_water_power_water_moves():
    """D-191: a Water Power Masquerain's Bubble Beam hit 58 and 60 HP of 130 against a plain top of 33."""
    from pipeline.rom.profile import load_profile
    effects = load_profile("seaglass-3.0-b9f4d332").mechanics["ability_effects"]

    class Calc(FakeCalc):
        def calc(self, a, d, m, field=None):
            top = 33 * (1.5 if m.get("isCrit") else 1)
            return {"minPct": 28 / 130 * 100, "maxPct": top / 130 * 100, "koChance": None}
    foe = bmon(2, moves=(3, 1), ability="Water Power")
    water, tackle = battle_preview(state(bmon(), foe), _profiled(effects), Calc())["theirs"]
    assert water["ability_applied"] == "Water Power" and water["maxPct"] * 130 / 100 >= 60
    assert "could_be_up_to" not in water and "ability_unmodelled" not in water
    assert tackle["maxPct"] == pytest.approx(33 / 130 * 100)               # not Water: plain, no bound
    assert not {"could_be_up_to", "ability_unmodelled", "ability_applied"} & set(tackle)


def test_profile_without_mechanics_does_not_raise():
    foe = bmon(2, moves=(3,), ability="Water Power")
    base = battle_preview(state(bmon(), foe), T, FakeCalc())                   # profile = None
    bare = NS(species=T.species, move=T.move, ability=T.ability, item=T.item, type_chart=T.type_chart,
              type_chart_diff_vs_gen9=T.type_chart_diff_vs_gen9)              # no profile attribute
    assert battle_preview(state(bmon(), foe), bare, FakeCalc())["theirs"] == base["theirs"]
    assert base["theirs"][0]["ability_unmodelled"] == "Water Power" and "could_be_up_to" in base["theirs"][0]

    class NoMechanics(FakeTables):
        profile = NS(mechanics=None)
    row = battle_preview(state(bmon(), foe), NoMechanics(), FakeCalc())["theirs"][0]
    assert row["ability_unmodelled"] == "Water Power"            # move data unverified: no numbers, still flagged


# -- damage our Pokemon does to itself (fix round 1, task 5) ----------------------------------------

def test_our_recoil_row_shows_self_damage_and_a_foe_row_never_does():
    p = battle_preview(state(bmon(1, moves=(17, 1)), bmon(2, moves=(17,))), T, FakeCalc())
    de, tackle = p["mine"]
    assert de["self_damage_pct"] == 15.0 and "recoil" in de["self_damage_why"]      # 6 of our 40 HP
    assert "self_damage_pct" not in tackle
    assert all("self_damage_pct" not in r for r in p["theirs"])


def test_contact_into_rough_skin_adds_the_chip_and_an_unread_ability_adds_nothing():
    rough = battle_preview(state(bmon(1, moves=(17, 1, 2)), bmon(2, ability="Rough Skin")), T, FakeCalc())
    de, tackle, ember = rough["mine"]
    assert tackle["self_damage_pct"] == 12.5 and "Rough Skin" in tackle["self_damage_why"]   # 5 of 40 HP
    assert de["self_damage_pct"] == 27.5                     # recoil 6 + chip 5: both happen on the same hit
    assert "self_damage_pct" not in ember                    # no contact
    helmet = battle_preview(state(bmon(1), bmon(2, ability="", item="Rocky Helmet")), T, FakeCalc())
    assert helmet["mine"][0]["self_damage_pct"] == 15.0      # 40 // 6 = 6 HP
    unread = battle_preview(state(bmon(1), bmon(2, ability="")), T, FakeCalc())
    assert "self_damage_pct" not in unread["mine"][0]


def test_crash_on_a_miss_is_half_our_max_hp():
    row = battle_preview(state(bmon(1, moves=(18,)), bmon(2)), T, FakeCalc())["mine"][0]
    assert row["self_damage_on_miss_pct"] == 50.0


def test_confused_active_pokemon_gets_its_self_hit():
    calc = FakeCalc()
    p = battle_preview(state(bmon(1, confusion_turns=2), bmon(2)), T, calc)
    hit = p["confusion_self_hit"]
    assert hit["chance"] == R9["confusion_self_hit"] and hit["maxPct"] > 0
    a, d, m, _ = calc.calls[-1]
    assert d == {k: v for k, v in a.items() if k != "item"} | {"ability": "Ball Fetch"}
    assert m["overrides"] == {"basePower": 40, "type": "???", "category": "Physical"}
    assert "confusion_self_hit" not in battle_preview(state(bmon(1), bmon(2)), T, FakeCalc())


def test_contact_chip_shows_when_the_damage_is_not_calculated():
    class ErrCalc(FakeCalc):
        def calc(self, a, d, m, field=None):
            raise CalcError("boom")
    row = battle_preview(state(bmon(1), bmon(2, ability="Rough Skin")), T, ErrCalc())["mine"][0]
    assert "error" in row and row["self_damage_pct"] == 12.5
    assert "only the contact chip" in row["self_damage_why"]


def test_crash_on_a_miss_follows_the_generation_rule():
    old = battle_preview(state(bmon(1, moves=(18,)), bmon(2)), T, FakeCalc(), rules=rules_for({"gen": 4}))
    row = old["mine"][0]                     # half the 260% it would deal to a 40 HP target: 52 HP of our 40
    assert row["self_damage_on_miss_pct"] == math.ceil(row["maxPct"] * 40 / 100) / 2 / 40 * 100
    new = battle_preview(state(bmon(1, moves=(18,)), bmon(2)), T, FakeCalc(), rules=rules_for({"gen": 5}))
    assert new["mine"][0]["self_damage_on_miss_pct"] == 50.0


# -- a foe setup move: next-turn numbers ---------------------------------------------------------

MOVES[19] = Move(19, "Dragon Dance", 15, STAT, 0, 0, 20, effect_name="EFFECT_DRAGON_DANCE")
MOVES[20] = Move(20, "Metronome", NORMAL, STAT, 0, 0, 10, effect_name="EFFECT_METRONOME")
MOVES[21] = Move(21, "Counter", 2, PHYS, 1, 100, 20, effect_name="EFFECT_COUNTER", flags={"contact"})
MOVES[22] = Move(22, "Pound", NORMAL, PHYS, 30, 100, 35, effect_name="EFFECT_HIT")
MOVES[23] = Move(23, "Defense Curl", NORMAL, STAT, 0, 0, 40, effect_name="EFFECT_DEFENSE_CURL")
MOVES[24] = Move(24, "Charge", ELEC, STAT, 0, 0, 20, effect_name="EFFECT_CHARGE")
MOVES[25] = Move(25, "Thunder Shock", ELEC, SPEC, 40, 100, 30, effect_name="EFFECT_HIT")
MOVES[26] = Move(26, "Acupressure", NORMAL, STAT, 0, 0, 30, effect_name="EFFECT_ACUPRESSURE")


class BoostCalc(FakeCalc):
    """FakeCalc whose damage grows 50% per attacker Attack stage (a stand-in for the stage multiplier)."""
    def calc(self, a, d, m, field=None):
        r = dict(super().calc(a, d, m, field))
        k = 1 + 0.5 * a["boosts"].get("atk", 0)
        return {**r, "minPct": r["minPct"] * k, "maxPct": r["maxPct"] * k}


def test_foe_setup_row_shows_the_next_turn():
    calc = BoostCalc()
    out = battle_preview(state(bmon(1, moves=(1,), spe=50), bmon(3, moves=(19, 17), spe=40, ability="")), T, calc,
                         rules=R9)
    dd = next(r for r in out["theirs"] if r["move"] == "Dragon Dance")
    assert dd["works"] is True
    iu = dd["if_used"]
    assert iu["boosts"] == {"atk": 1, "spe": 1}
    assert iu["best"]["move"] == "Double-Edge" and iu["best"]["maxPct"] == 360.0   # 240 x 1.5 at +1
    assert iu["best"]["critMaxPct"] > iu["best"]["maxPct"]
    assert iu["speed"] == "foe first"                       # 40 x 1.5 = 60 > 50
    assert any(a["boosts"]["atk"] == 1 for a, *_ in calc.calls)
    assert "after Dragon Dance (setup move), the foe's Double-Edge can KO Torchic" in out["warnings"]
    assert "if_used" not in next(r for r in out["theirs"] if r["move"] == "Double-Edge")


def test_foe_setup_if_used_is_scaled_like_the_row_for_an_unmodelled_ability():
    out = battle_preview(state(bmon(1, hp=40), bmon(3, moves=(19, 1), ability="Water Power")), T, BoostCalc(),
                         rules=R9)
    best = next(r for r in out["theirs"] if r["move"] == "Dragon Dance")["if_used"]["best"]
    assert best["could_be_up_to"] == 240.0                  # 80 x 1.5 at +1, then the 2.0 bound


def test_foe_setup_calc_error_keeps_the_row():
    class Boom(FakeCalc):
        def calc(self, a, d, m, field=None):
            if a["boosts"].get("atk"):
                raise CalcError("boom")
            return super().calc(a, d, m, field)
    out = battle_preview(state(bmon(1), bmon(3, moves=(19, 1), ability="")), T, Boom(), rules=R9)
    dd = next(r for r in out["theirs"] if r["move"] == "Dragon Dance")
    assert "boom" in dd["if_used"]["error"] and "best" not in dd["if_used"]
    assert [r["move"] for r in out["theirs"]] == ["Dragon Dance", "Tackle"]
    assert any("after Dragon Dance (setup move)" in w and "Tackle" in w and "unknown" in w for w in out["warnings"])


def test_foe_setup_if_used_names_unknown_damage_moves():
    # FakeCalc: Pound 60%, crit 90%: no KO, so the unknown Metronome gets the line
    out = battle_preview(state(bmon(1), bmon(3, moves=(19, 20, 22), ability="")), T, FakeCalc(), rules=R9)
    iu = next(r for r in out["theirs"] if r["move"] == "Dragon Dance")["if_used"]
    assert iu["unknown"] == ["Metronome"] and iu["best"]["move"] == "Pound"
    assert any("after Dragon Dance (setup move)" in w and "Metronome" in w and "unknown" in w
               for w in out["warnings"])


# -- semi-invulnerable turns (audit 3-preview #9) ----------------------------------------------------------------
DIG, BULK_UP, QUAKE, MAGNITUDE, GUSTY, SKYHIT, STRUGGLE = 60, 61, 62, 63, 64, 65, 66
MOVES.setdefault(DIG, Move(DIG, "Dig", GROUND, PHYS, 80, 100, 10, effect_name="EFFECT_SEMI_INVULNERABLE",
                           flags={"contact"}))
MOVES.setdefault(BULK_UP, Move(BULK_UP, "Bulk Up", 2, STAT, 0, 0, 20, effect_name="EFFECT_BULK_UP", target=16))
MOVES.setdefault(QUAKE, Move(QUAKE, "Quake", GROUND, PHYS, 100, 100, 10, effect_name="EFFECT_EARTHQUAKE",
                             flags={"damages_underground"}))
MOVES.setdefault(MAGNITUDE, Move(MAGNITUDE, "Magnitude", GROUND, PHYS, 1, 100, 30, effect_name="EFFECT_MAGNITUDE",
                                 flags={"damages_underground"}))
MOVES.setdefault(GUSTY, Move(GUSTY, "Gusty", FLYING, SPEC, 40, 100, 35, effect_name="EFFECT_HIT",
                             flags={"wind", "damages_airborne_double"}))
MOVES.setdefault(SKYHIT, Move(SKYHIT, "Skyhit", 2, PHYS, 85, 90, 15, effect_name="EFFECT_HIT",
                              flags={"damages_airborne"}))
MOVES.setdefault(STRUGGLE, Move(STRUGGLE, "Struggle", NORMAL, PHYS, 50, 0, 1, effect_name="EFFECT_RECOIL_HP_25",
                                flags={"contact"}))


def _hidden(side, me_moves=(17, BULK_UP), foe_moves=(DIG, 1), me_hp=40, spe=50, where="underground", move="dig"):
    st = state(bmon(1, moves=me_moves, hp=me_hp, spe=spe), bmon(3, moves=foe_moves, ability="", spe=60))
    c = Conditions()
    c.vol[side]["semi_invulnerable"] = Entry(move=move, state=where)
    st.conditions = c
    return st


def test_our_moves_miss_a_foe_underground_when_we_move_first():
    """Item 254: a wild foe underground kept our normal hit chance and OHKO text, and our move missed."""
    p = battle_preview(_hidden("foe", spe=200), T, FakeCalc())
    de = p["mine"][0]
    assert de["hit"] == 0.0 and de["misses"] == "the target is underground" and de["expected_pct"] == 0
    assert not de["ko"] and de["maxPct"] == 240                     # the numbers stay for the next turn
    assert "misses" not in p["mine"][1] and p["mine"][1]["hit"] == 1.0  # Bulk Up is not aimed at it


def test_when_the_hidden_foe_lands_first_our_move_hits_it_normally():
    p = battle_preview(_hidden("foe", spe=50), T, FakeCalc())
    de = p["mine"][0]
    assert de["hit"] == 1.0 and "misses" not in de and de["ko"] == "3HKO" and de["expected_pct"] > 0
    dig = p["theirs"][0]
    assert dig["maxPct"] == 160 and dig["hit"] == 1.0              # its own row: full damage on the turn it lands
    w = [x for x in p["warnings"] if "lands this turn" in x]
    assert w == ["the foe's Dig lands this turn: 136.0-160.0% (it goes first) and can KO your Torchic at 40/40 HP"]


def test_a_speed_tie_against_a_hidden_foe_keeps_the_numbers_and_says_when_it_misses():
    de = battle_preview(_hidden("foe", spe=60), T, FakeCalc())["mine"][0]
    assert de["hit"] == 1.0 and de["ko"] == "3HKO"
    assert de["misses"] == "the target is underground if you move first"


def test_dig_landing_without_a_ko_and_going_second():
    p = battle_preview(_hidden("foe", me_hp=40, spe=200, foe_moves=(1, DIG)), T,
                       type("Weak", (FakeCalc,), {"calc": lambda self, a, d, m, f=None: {
                           "minPct": 10.0, "maxPct": 12.0, "koChance": {"text": "4HKO"}}})())
    assert "the foe's Dig lands this turn: 10.0-12.0% (it goes second)" in p["warnings"]


def test_the_move_a_hidden_battler_is_locked_into_is_the_pick():
    p = battle_preview(_hidden("foe", foe_moves=(6, DIG)), T, FakeCalc())     # Flamethrower would out-damage Dig
    assert p["order"]["basis"]["foe"] == "Dig"
    p = battle_preview(_hidden("you", me_moves=(17, DIG)), T, FakeCalc())
    assert p["order"]["basis"]["you"] == "Dig"


def test_a_foe_move_that_reaches_our_hidden_pokemon_is_doubled_and_the_others_are_noted():
    plain = battle_preview(state(bmon(1, moves=(17,)), bmon(3, moves=(QUAKE, 1), ability="", spe=60)), T,
                           FakeCalc())["theirs"][0]
    p = battle_preview(_hidden("you", me_moves=(17,), foe_moves=(QUAKE, 1)), T, FakeCalc())
    q, tackle = p["theirs"]
    assert (q["minPct"], q["maxPct"], q["critMaxPct"]) == (plain["minPct"] * 2, plain["maxPct"] * 2,
                                                         plain["critMaxPct"] * 2)
    assert q["hit"] == 1.0 and "underground" in q["hidden_x2"]
    assert tackle["maxPct"] == 80 and "hidden_x2" not in tackle and tackle["hit"] == 1.0   # shown hitting: safe side
    assert any("Tackle" in n and "Quake" not in n and "underground" in n for n in p["notes"])


def test_airborne_flags_double_or_reach_by_their_bit():
    p = battle_preview(_hidden("you", me_moves=(17,), foe_moves=(GUSTY, SKYHIT), where="air", move="fly"), T,
                       FakeCalc())
    gust, sky = p["theirs"]
    assert gust["maxPct"] == 160 and "in the air" in gust["hidden_x2"]
    assert sky["maxPct"] == 170 and "hidden_x2" not in sky
    assert not any("Gusty" in n or "Skyhit" in n for n in p.get("notes", []))


def test_our_moves_that_reach_a_hidden_foe_double_only_when_we_move_first_magnitude_too():
    """We move first: x2 (the foe is still hidden). Second: it has surfaced, normal numbers. A tie: normal numbers
    plus the x2 range, so a possible KO on a catch target stays visible."""
    plain = battle_preview(state(bmon(1, moves=(QUAKE, MAGNITUDE), spe=200), bmon(3, moves=(DIG,), ability="")),
                           T, FakeCalc())["mine"]
    for spe in (200, 50, 60):
        mine = battle_preview(_hidden("foe", me_moves=(QUAKE, MAGNITUDE), spe=spe), T, FakeCalc())["mine"]
        for r, base in zip(mine, plain):
            assert r["hit"] == 1.0 and "misses" not in r
            x2 = [round(base["minPct"] * 2, 1), round(base["maxPct"] * 2, 1)]
            if spe == 200:
                assert [r["minPct"], r["maxPct"]] == x2 and "hidden_x2" in r and "x2_if_you_move_first" not in r
                assert r["expected_pct"] > base["expected_pct"]
            else:
                assert (r["minPct"], r["maxPct"]) == (base["minPct"], base["maxPct"]) and "hidden_x2" not in r
                want = {"minPct": x2[0], "maxPct": x2[1], "critMaxPct": round(base["critMaxPct"] * 2, 1)}
                assert r.get("x2_if_you_move_first") == (want if spe == 60 else None)


def test_our_recoil_follows_the_doubled_hit():
    plain = battle_preview(state(bmon(1, moves=(QUAKE,), spe=200), bmon(3, moves=(DIG,), ability="")), T,
                           type("Recoil", (FakeCalc,), {"calc": lambda self, a, d, m, f=None: {
                               **FakeCalc.calc(self, a, d, m, f), "recoil": [4, 4]}})())["mine"][0]
    r = battle_preview(_hidden("foe", me_moves=(QUAKE,), spe=200), T,
                       type("Recoil", (FakeCalc,), {"calc": lambda self, a, d, m, f=None: {
                           **FakeCalc.calc(self, a, d, m, f), "recoil": [4, 4]}})())["mine"][0]
    assert plain["self_damage_pct"] == 10.0 and r["self_damage_pct"] == 20.0 and "_recoil" not in r


# -- 0 PP (audit 3-preview #13) ----------------------------------------------------------------------------------
def _pp(m, *pps):
    for mv, pp in zip(m.moves, pps):
        mv["pp"] = pp
    return m


def test_our_move_with_no_pp_is_blocked_and_never_assumed():
    """Item 153: our 0-PP move was the assumed one and battle_turn refused it."""
    p = battle_preview(state(_pp(bmon(1, moves=(6, 1)), 0, 5), bmon(3, moves=(1,), ability="")), T, FakeCalc())
    assert p["mine"][0]["blocked"] == "no PP left" and "blocked" not in p["mine"][1]
    assert p["order"]["basis"]["you"] == "Tackle"


def test_a_foe_move_with_no_pp_keeps_its_numbers_but_is_blocked_and_never_assumed():
    """Item 245: Torkoal's Overheat at 0 PP was the foe's assumed move."""
    p = battle_preview(state(bmon(1), _pp(bmon(3, moves=(6, 1), ability=""), 0, 5)), T, FakeCalc())
    ft = p["theirs"][0]
    assert ft["no_pp"] is True and ft["maxPct"] == 180 and ft["blocked"] == "no PP left"
    assert p["order"]["basis"]["foe"] == "Tackle" and "foe_struggle" not in p


def test_a_foe_with_no_pp_left_struggles_and_a_foe_with_no_moves_read_does_not_raise():
    p = battle_preview(state(bmon(1), _pp(bmon(3, moves=(6, 1), ability=""), 0, 0)), T, FakeCalc())
    assert p["foe_struggle"] is True and p["order"]["basis"]["foe"] is None
    assert any("Struggle" in w and "not shown" in w for w in p["warnings"])     # these tables give no Struggle
    p = battle_preview(state(bmon(1), bmon(3, moves=(), ability="")), T, FakeCalc())
    assert p["theirs"] == [] and "foe_struggle" not in p and p["order"]["basis"]["foe"] is None


def test_foe_setup_best_is_ranked_by_the_bound():
    # Tackle at +1: 120, bound 240 (unmodelled ability); Counter: 150 (2x the foe's 30 HP), no bound
    out = battle_preview(state(bmon(1, hp=40), bmon(3, moves=(19, 1, 21), hp=30, ability="Water Power")), T,
                         BoostCalc(), rules=R9)
    iu = next(r for r in out["theirs"] if r["move"] == "Dragon Dance")["if_used"]
    assert iu["best"]["move"] == "Tackle" and iu["best"]["maxPct"] < 150 <= iu["best"]["could_be_up_to"]


def test_foe_setup_does_not_rank_a_bound_as_a_hit():
    # Counter's 150% (2x the foe's 60 HP of our 80) is at most what it returns, not raised by Dragon Dance
    out = battle_preview(state(bmon(1, hp=40), bmon(3, moves=(19, 21), hp=60, ability="")), T, BoostCalc(), rules=R9)
    iu = next(r for r in out["theirs"] if r["move"] == "Dragon Dance")["if_used"]
    assert next(r for r in out["theirs"] if r["move"] == "Counter").get("bound")
    assert "best" not in iu
    assert not [w for w in out["warnings"] if "(setup move)" in w and "Counter" in w]


def test_foe_setup_ko_warning_by_a_critical_hit_only():
    out = battle_preview(state(bmon(1, hp=40), bmon(3, moves=(19, 22), ability="")), T, BoostCalc(), rules=R9)
    assert "after Dragon Dance (setup move), the foe's Pound can KO Torchic with a critical hit" in out["warnings"]


def test_foe_defense_curl_doubles_rollout_after_it():
    out = battle_preview(state(bmon(1), bmon(3, moves=(23, 15), ability="")), T, FakeCalc(), rules=R9)
    roll = next(r for r in out["theirs"] if r["move"] == "Rollout")
    iu = next(r for r in out["theirs"] if r["move"] == "Defense Curl")["if_used"]
    assert iu["boosts"] == {"def": 1} and iu["best"]["maxPct"] == 2 * roll["maxPct"]


def test_foe_charge_sends_a_charged_attacker_after_it():
    calc = FakeCalc()
    out = battle_preview(state(bmon(1), bmon(3, moves=(24, 25), ability="")), T, calc, rules=R9)
    assert next(r for r in out["theirs"] if r["move"] == "Charge")["if_used"]["boosts"] == {"spd": 1}
    charged = [m for a, d, m, f in calc.calls if (f["attackerSide"] or {}).get("charge")]
    assert charged and all(m["overrides"]["type"] == "Electric" for m in charged)


def test_foe_acupressure_assumes_the_worst_raise():
    out = battle_preview(state(bmon(1), bmon(3, moves=(26, 1), ability="")), T, BoostCalc(), rules=R9)
    iu = next(r for r in out["theirs"] if r["move"] == "Acupressure")["if_used"]
    assert iu["boosts"] == {"atk": 2, "spa": 2, "spe": 2} and "overstates" in iu["assumed"]
    assert iu["best"]["move"] == "Tackle"


def test_switch_ins_keep_the_after_setup_ko_warning():
    from tests.test_conditions_preview import _party_mon
    p = battle_preview(state(bmon(1, hp=40), bmon(3, moves=(19, 1), ability="")), T, BoostCalc(), rules=R9,
                       bench=[(1, _party_mon("BUOY", 40))])   # 80% plain, 120% at +1
    row = p["switch_ins"][0]
    assert "after Dragon Dance (setup move), the foe's Tackle can KO BUOY" in row["warning"]


# -- suppressed weather (Cloud Nine / Air Lock): the worse of with and without it ---------------

def _sup(weather="rain", **kw):
    return fld(weather=weather, weather_suppressed=True, **kw)


def test_suppressed_weather_foe_rows_take_the_larger_ours_the_smaller():
    me, foe = bmon(1, moves=(3, 2), ability=""), bmon(2, moves=(2, 3), ability="")
    p = battle_preview(state(me, foe, _sup()), T, FakeCalc())
    ember, gun = p["theirs"]
    assert ember["maxPct"] == 80 and ember["critMaxPct"] == 120 and ember["minPct"] == 68   # not the halved 40
    assert gun["maxPct"] == 120                                                              # the in-rain number
    mgun, member = p["mine"]
    assert mgun["maxPct"] == 80 and member["maxPct"] == 40                                   # ours: the smaller
    assert all("suppressed" in r["weather_uncertain"] for r in p["theirs"] + p["mine"])
    assert any("rain is up but its effects may be off" in w for w in p["warnings"])


def test_unsuppressed_weather_runs_one_calc_per_row_as_before():
    me, foe = bmon(1, moves=(3, 2), ability=""), bmon(2, moves=(2, 3), ability="")
    calc, dry = FakeCalc(), FakeCalc()
    p = battle_preview(state(me, foe, fld(weather="rain")), T, calc)
    battle_preview(state(bmon(1, moves=(3, 2), ability=""), bmon(2, moves=(2, 3), ability="")), T, dry)
    assert len(calc.calls) == len(dry.calls)
    assert p["theirs"][0]["maxPct"] == 40 and p["theirs"][1]["maxPct"] == 120
    assert not any("weather_uncertain" in r for r in p["theirs"] + p["mine"])
    assert not any("effects may be off" in w for w in p["warnings"])
    battle_preview(state(bmon(1, moves=(3, 2), ability=""), bmon(2, moves=(2, 3), ability=""),
                         fld(weather=None, weather_suppressed=True)), T, nothing := FakeCalc())
    assert len(nothing.calls) == len(dry.calls)          # no weather up: nothing to doubt


def test_suppressed_weather_ko_judged_at_the_larger_number():
    from tests.test_conditions_preview import _party_mon
    bench = [(1, _party_mon("BUOY", 30))]                # Ember: 80% without rain kills 30/40, 40% (60% crit) in it does not
    plain = battle_preview(state(bmon(1, ability=""), bmon(2, moves=(2,), ability=""), fld(weather="rain")), T,
                           FakeCalc(), bench=bench)
    assert "warning" not in plain["switch_ins"][0]
    sup = battle_preview(state(bmon(1, ability=""), bmon(2, moves=(2,), ability=""), _sup()), T, FakeCalc(),
                         bench=bench)
    assert "Ember" in sup["switch_ins"][0]["warning"]
    assert sup["switch_ins"][0]["theirs"][0]["weather_uncertain"]


def test_an_unconfirmed_weather_phrase_takes_the_worse_of_the_states_it_leaves_open():
    # rain's start is not confirmed on this ROM and no RAM weather: a Water row is the worse of rain and none
    src = "text (unconfirmed phrases: it started to rain)"
    me, foe = bmon(1, moves=(3, 2), ability=""), bmon(2, moves=(3, 2), ability="")
    p = battle_preview(state(me, foe, fld(weather_may_be=["rain"], source=src)), T, FakeCalc())
    gun, ember = p["theirs"]
    assert gun["maxPct"] == 120 and ember["maxPct"] == 80          # the foe's: the in-rain Water, the dry Fire
    mgun, member = p["mine"]
    assert mgun["maxPct"] == 80 and member["maxPct"] == 40         # ours: the smaller of each
    assert all("the weather may also be rain (" + src + ")" in r["weather_uncertain"] for r in p["theirs"] + p["mine"])
    assert any("the weather may also be rain" in w for w in p["warnings"])
    assert not any("Cloud Nine" in w for w in p["warnings"])
    # no battle_text.json (no *_may_be keys) or nothing open: today's numbers, one calc per row
    calc_open = FakeCalc()
    battle_preview(state(bmon(1, moves=(3, 2), ability=""), bmon(2, moves=(3, 2), ability=""),
                         fld(weather_may_be=["rain"], source=src)), T, calc_open)
    for f in (fld(), fld(weather_may_be=[], terrain_may_be=[])):
        calc = FakeCalc()
        p = battle_preview(state(bmon(1, moves=(3, 2), ability=""), bmon(2, moves=(3, 2), ability=""), f), T, calc)
        assert [r["maxPct"] for r in p["theirs"]] == [80, 80]
        assert 0 < len(calc.calls) < len(calc_open.calls)        # one run per row, not two
        assert not any("weather_uncertain" in r for r in p["theirs"] + p["mine"])


def test_an_unconfirmed_terrain_phrase_takes_the_worse_of_the_states_it_leaves_open():
    # Misty Terrain may be up unseen: the foe's Thunder Wave works (it works without it), ours does not
    me, foe = bmon(1, moves=(4, 3), ability=""), bmon(2, moves=(4, 3), ability="")
    calc = FakeCalc()
    p = battle_preview(state(me, foe, fld(terrain_may_be=["misty"])), T, calc)
    assert p["theirs"][0]["works"] is True and p["mine"][0]["works"] is False
    assert {c[3]["terrain"] for c in calc.calls} == {None, "misty"}     # each damage row ran in both
    assert "the terrain may also be misty" in p["theirs"][1]["weather_uncertain"]
    plain = battle_preview(state(bmon(1, moves=(4, 3), ability=""), bmon(2, moves=(4, 3), ability="")), T, FakeCalc())
    assert plain["mine"][0]["works"] is True


def test_heart_and_souls_own_phrase_check_leaves_no_phantom_weather_and_counts_a_real_one():
    """nuzmode-test-1: replaced wordings in the ROM's battle_text.json put a sandstorm in every preview."""
    from pipeline.battle.conditions import ConditionsTracker
    from pipeline.battle.texts import load_texts
    t = ConditionsTracker(phrase_check=load_texts("pokemon-hns-79ee6df0").phrase_check)
    assert t.phrase_check

    def preview():
        calc = FakeCalc()
        st = state(bmon(1, moves=(3, 2), ability=""), bmon(2, moves=(3, 2), ability=""), t.field.export())
        return battle_preview(st, T, calc, rules=R9), {c[3]["weather"] for c in calc.calls}

    def calm():
        p, seen = preview()
        assert seen == {None} and p["end_of_turn"]["you"]["hp_after"] == 40
        assert not any("weather_uncertain" in r for r in p["theirs"] + p["mine"])
        assert not any("may also be" in str(r.get("ko")) or "weather" in str(r.get("ko")) for r in p["theirs"] + p["mine"])
    t.feed("You encountered a wild Pidgey!")
    calm()
    t.feed("A sandstorm kicked up!")
    p, seen = preview()
    assert seen == {"sand"} and p["end_of_turn"]["you"]["hp_after"] < 40
    assert not any("weather_uncertain" in r for r in p["theirs"] + p["mine"])
    t.reset()                                               # the next battle
    t.feed("You encountered a wild Pidgey!")
    calm()


def test_a_priority_move_fails_for_the_foe_only_in_every_possible_terrain_and_for_us_in_any():
    # Psychic Terrain shown, its end unconfirmed: the foe's Quick Attack may land; ours still fails
    gone = fld(terrain="psychic", terrain_may_be=[None])
    p = battle_preview(state(bmon(1, moves=(5,), ability=""), bmon(3, moves=(5,), ability=""), gone), T, FakeCalc())
    assert "fails" not in p["theirs"][0] and "Psychic Terrain" in p["mine"][0]["fails"]
    # no terrain shown, Psychic may be up unseen: ours fails, the foe's lands
    up = fld(terrain_may_be=["psychic"])
    p = battle_preview(state(bmon(1, moves=(5,), ability=""), bmon(3, moves=(5,), ability=""), up), T, FakeCalc())
    assert "Psychic Terrain" in p["mine"][0]["fails"] and "fails" not in p["theirs"][0]
    # certain Psychic Terrain: both fail, as today
    p = battle_preview(state(bmon(1, moves=(5,), ability=""), bmon(3, moves=(5,), ability=""), fld(terrain="psychic")),
                       T, FakeCalc())
    assert p["mine"][0]["fails"] and p["theirs"][0]["fails"]


def test_our_secondary_effect_is_left_out_when_a_protecting_terrain_may_be_up():
    me, foe = bmon(1, moves=(2,), ability=""), bmon(3, moves=(1,), ability="")
    assert battle_preview(state(me, foe), T, FakeCalc())["mine"][0]["effects"] == ["10% burn"]
    p = battle_preview(state(bmon(1, moves=(2,), ability=""), bmon(3, moves=(1,), ability=""),
                             fld(terrain_may_be=["misty"])), T, FakeCalc())
    assert not p["mine"][0].get("effects")


def test_the_entry_poison_counts_when_misty_terrain_may_be_gone():
    from tests.test_conditions_preview import _party_mon, tracker
    spikes = "Poison Spikes were scattered all\naround your team's feet!"
    for f, status in ((fld(terrain="misty"), None), (fld(terrain="misty", terrain_may_be=[None]), "psn")):
        s = state(bmon(1, moves=(1,)), bmon(2, moves=(1,)), f)
        s.conditions = tracker([spikes]).export()
        row = battle_preview(s, T, FakeCalc(), bench=[(1, _party_mon("TIDE", 40, species=3))])["switch_ins"][0]
        assert row["entry"]["status"] == status


def test_the_weather_note_names_every_open_state_under_cloud_nine():
    me, foe = bmon(1, moves=(3,), ability=""), bmon(2, moves=(3,), ability="")
    p = battle_preview(state(me, foe, _sup(weather_may_be=[None, "sun"], source="text (x)")), T, FakeCalc())
    note = p["theirs"][0]["weather_uncertain"]
    assert "suppressed" in note and "the weather may also be sun (text (x))" in note


def test_a_foe_truant_whose_loaf_text_is_unconfirmed_carries_its_damage_on_the_row():
    from pipeline.battle.conditions import ConditionsTracker
    for check, hits in (({"loaf": False}, True), (None, False)):
        t = ConditionsTracker(phrase_check=check)
        t.set_names(you="Torchic", foe="Fakemon")
        t.feed("Foe FAKEMON used Tackle!")
        t.end_turn()
        st = state(bmon(1, moves=(1,), ability=""), bmon(3, moves=(1,), ability="Truant"))
        st.conditions = t.export()
        row = battle_preview(st, T, FakeCalc())["theirs"][0]
        assert (row["expected_pct"] > 0) is hits


def test_suppressed_weather_speed_accuracy_and_end_of_turn_take_the_worse_side():
    # Swift Swim: rain would double ours; suppressed, the foe is assumed to go first
    p = battle_preview(state(bmon(1, spe=40, ability="Swift Swim"), bmon(2, spe=50, ability=""), _sup()), T,
                       FakeCalc(), rules=R9)
    assert p["speed"] == "foe first" and p["order"]["first"] == "foe"
    # the foe's Swift Swim: assumed to have the boost
    p = battle_preview(state(bmon(1, spe=50, ability=""), bmon(2, spe=40, ability="Swift Swim"), _sup()), T,
                       FakeCalc(), rules=R9)
    assert p["speed"] == "foe first"
    # Rain Dish: our heal is not assumed
    p = battle_preview(state(bmon(1, hp=20, ability="Rain Dish"), bmon(2, ability=""), _sup()), T, FakeCalc(),
                       rules=R9)
    assert p["end_of_turn"]["you"]["hp_after"] == 20
    MOVES[99] = Move(99, "Thunder", ELEC, SPEC, 110, 70, 10, effect_name="EFFECT_THUNDER")
    try:
        p = battle_preview(state(bmon(1, moves=(99,), ability=""), bmon(2, moves=(99,), ability=""), _sup("sun")),
                           T, FakeCalc(), rules=R9)
        assert p["theirs"][0]["hit"] == 0.7 and p["mine"][0]["hit"] == 0.5     # sun: 50%, none: 70%
        p = battle_preview(state(bmon(1, moves=(99,), ability=""), bmon(2, moves=(99,), ability=""), _sup()),
                           T, FakeCalc(), rules=R9)
        assert p["theirs"][0]["hit"] == 1.0 and p["mine"][0]["hit"] == 0.7     # rain: always hits
    finally:
        del MOVES[99]


def test_a_foe_with_no_pp_left_gets_a_struggle_row():
    class WithStruggle(FakeTables):
        def move_id(self, name): return STRUGGLE if name.lower() == "struggle" else None
    p = battle_preview(state(bmon(1), _pp(bmon(3, moves=(6, 1), ability=""), 0, 0)), WithStruggle(), FakeCalc())
    st = p["theirs"][-1]
    assert st["struggle"] is True and st["move"] == "Struggle" and st["maxPct"] == 100
    assert p["foe_struggle"] is True and p["order"]["basis"]["foe"] == "Struggle"


def test_suppressed_sun_still_shows_a_foe_freeze_chance():
    MOVES[99] = Move(99, "Ice Beam", 16, SPEC, 90, 100, 10, effect_name="EFFECT_HIT",
                     secondary=[{"effect": 4, "chance": 10, "self": False}])
    try:
        def beam(field):
            return battle_preview(state(bmon(1, ability=""), bmon(2, moves=(99,), ability=""), field), T,
                                  FakeCalc(), rules=R9)["theirs"][0].get("effects")
        sup = beam(_sup("sun"))
        assert sup and sup == beam(fld())                 # as with no weather: the freeze chance is shown
        assert sup != beam(fld(weather="sun"))            # real sun: can't freeze
    finally:
        del MOVES[99]


class _ErrIn(FakeCalc):
    def __init__(self, rain: bool):
        super().__init__()
        self.rain = rain

    def calc(self, a, d, m, field=None):
        if ((field or {}).get("weather") == "rain") == self.rain:
            raise CalcError("boom")
        return super().calc(a, d, m, field)


@pytest.mark.parametrize("rain, run", [(False, "without"), (True, "with")])
def test_suppressed_weather_one_failed_run_keeps_the_numbers_and_the_error(rain, run):
    p = battle_preview(state(bmon(1, moves=(3,), ability=""), bmon(2, moves=(2,), ability=""), _sup()), T,
                       _ErrIn(rain), rules=R9)
    ember, gun = p["theirs"][0], p["mine"][0]
    assert ember["maxPct"] == (40 if not rain else 80) and ember["error"] == f"{run} the weather: boom"
    assert gun["maxPct"] == (120 if not rain else 80) and "weather_uncertain" in gun
    assert any("Ember" in w and "unknown" in w for w in p["warnings"])


def _dd_ember(rain: bool, hp: int, moves=(19, 2, 22)):
    """The foe's Dragon Dance, Ember (and Pound, 60%) with rain suppressed; one run of Ember fails: Ember keeps 80%
    (crit 120%) without rain, 40% (crit 60%) in it."""
    out = battle_preview(state(bmon(1, hp=hp, ability=""), bmon(3, moves=moves, ability=""), _sup()), T,
                         _ErrIn(rain), rules=R9)
    iu = next(r for r in out["theirs"] if r["move"] == "Dragon Dance")["if_used"]
    return iu, [w for w in out["warnings"] if "after Dragon Dance" in w]


def test_suppressed_weather_setup_best_keeps_a_row_with_numbers_and_an_error():
    iu, _ = _dd_ember(True, 40)
    assert iu["best"]["move"] == "Ember" and iu["best"]["maxPct"] == 80       # above Pound's 60%
    assert "Ember" in iu["error"]


def test_suppressed_weather_setup_ko_seen_through_a_row_with_an_error():
    _, warns = _dd_ember(True, 30)
    assert any("the foe's Ember can KO" in w and "critical" not in w for w in warns)
    assert not any("unknown" in w for w in warns)


def test_suppressed_weather_setup_no_ko_still_calls_the_error_row_unknown():
    iu, warns = _dd_ember(False, 40, moves=(19, 2))
    assert iu["best"]["move"] == "Ember" and iu["best"]["maxPct"] == 40
    assert not any("can KO" in w for w in warns)
    assert any("Ember" in w and "unknown: not known to be safe" in w for w in warns)


def test_suppressed_weather_landing_order_is_the_worse_one():
    st = state(bmon(1, moves=(17,), spe=40, ability="Swift Swim"), bmon(3, moves=(DIG, 1), ability="", spe=60),
               _sup())
    c = Conditions()
    c.vol["foe"]["semi_invulnerable"] = Entry(move="dig", state="underground")
    st.conditions = c
    land = [w for w in battle_preview(st, T, FakeCalc(), rules=R9)["warnings"] if "lands this turn" in w]
    assert land and "(it goes first)" in land[0]


def test_struggle_is_typeless_through_the_real_calc():
    """Struggle hits a Ghost and is not resisted by Rock: the row must not take the ROM's Normal type, even when the
    calc does not know the move by its ROM name."""
    import shutil
    from pipeline.calc.service import CALC_DIR
    if shutil.which("node") is None or not (CALC_DIR / "node_modules").is_dir():
        pytest.skip("node/calc not installed")
    renamed = 67
    MOVES.setdefault(renamed, Move(renamed, "Last Resortz", NORMAL, PHYS, 50, 0, 1, effect_name="EFFECT_RECOIL_HP_25"))

    class WithStruggle(FakeTables):
        def move_id(self, name): return renamed if name.lower() == "struggle" else None
    svc = CalcService()
    try:
        got = {t: battle_preview(state(bmon(1, types=[t]), _pp(bmon(3, moves=(6,), ability=""), 0)), WithStruggle(),
                                 svc)["theirs"][-1] for t in ("Ghost", "Rock", "Steel", "Psychic")}
    finally:
        svc.close()
    assert all(r["struggle"] for r in got.values())
    assert got["Ghost"]["maxPct"] > 0 and "no_effect" not in got["Ghost"]
    assert got["Rock"]["maxPct"] == got["Steel"]["maxPct"] == got["Psychic"]["maxPct"] == got["Ghost"]["maxPct"]


def test_the_note_names_struggle_when_our_hidden_pokemon_faces_it():
    class WithStruggle(FakeTables):
        def move_id(self, name): return STRUGGLE if name.lower() == "struggle" else None
    st = _hidden("you", me_moves=(17,), foe_moves=(6, 1))
    _pp(st.foe, 0, 0)
    p = battle_preview(st, WithStruggle(), FakeCalc())
    assert any("Struggle" in n for n in p["notes"])



class _Mid(FakeCalc):
    """40-55% (crit 80%): no OHKO at the normal numbers, a possible one at x2."""
    def calc(self, a, d, m, field=None):
        res = FakeCalc.calc(self, a, d, m, field)
        if m["name"] == "Tackle" and m["overrides"]["type"] == "Ground":
            k = 1.5 if m.get("isCrit") else 1
            res = {**res, "minPct": 40.0 * k, "maxPct": 55.0 * k, "koChance": {"text": "2HKO"}}
        return res


def test_uncertain_order_ko_text_says_the_doubled_hit_can_ko():
    r = battle_preview(_hidden("foe", me_moves=(QUAKE,), spe=60), T, _Mid())["mine"][0]
    assert r["x2_if_you_move_first"] == {"minPct": 80.0, "maxPct": 110.0, "critMaxPct": 165.0}
    assert r["ko"] == "2HKO; if you move first it is doubled: possible OHKO"


def test_crash_on_a_miss_uses_the_doubled_hit_unless_we_move_second():
    crash = 68
    MOVES.setdefault(crash, Move(crash, "Quakekick", GROUND, PHYS, 50, 90, 10, effect_name="EFFECT_RECOIL_IF_MISS",
                                 flags={"damages_underground"}))
    g4 = rules_for({"gen": 4})
    got = {spe: battle_preview(_hidden("foe", me_moves=(crash,), spe=spe), T, FakeCalc(), rules=g4)["mine"][0]
           for spe in (200, 60, 50)}
    plain = math.ceil(100 * 40 / 100) / 2 / 40 * 100              # half of a 100% hit on a 40 HP target
    assert got[50]["self_damage_on_miss_pct"] == plain
    assert got[200]["self_damage_on_miss_pct"] == got[60]["self_damage_on_miss_pct"] == plain * 2


def test_the_doubled_recoil_never_replaces_a_larger_one_kept_from_the_weather():
    class RainRecoil(FakeCalc):
        def calc(self, a, d, m, field=None):
            return {**FakeCalc.calc(self, a, d, m, field),
                    "recoil": [8, 8] if (field or {}).get("weather") == "rain" else [2, 2]}
    st = _hidden("foe", me_moves=(QUAKE,), spe=200)
    st.field = _sup()
    r = battle_preview(st, T, RainRecoil())["mine"][0]
    assert "hidden_x2" in r and r["self_damage_pct"] == 20.0         # 8 HP of 40 kept; the x2 of 2 is only 4


# -- final fix wave: the unmodelled-ability bound reaches the KO text and the warnings -------------------------------

class _Surf(FakeCalc):
    """Every hit 50-60%, a crit 72%."""
    def calc(self, a, d, m, field=None):
        return {"minPct": 50.0, "maxPct": 72.0 if m.get("isCrit") else 60.0, "koChance": {"text": "2HKO"}}


def test_a_foe_bound_that_can_ko_our_active_pokemon_reaches_the_ko_text_and_the_warnings():
    p = battle_preview(state(bmon(1, hp=32), bmon(2, moves=(10,), ability="Water Power")), T, _Surf())
    r = p["theirs"][0]
    assert (r["maxPct"], r["critMaxPct"], r["could_be_up_to"]) == (60.0, 72.0, 120.0)
    assert r["ko"].startswith("2HKO; ") and "possible OHKO" in r["ko"] and "Water Power" in r["ko"]
    assert any("Surf" in w and "Water Power" in w and "can KO" in w for w in p["warnings"])
    plain = battle_preview(state(bmon(1, hp=32), bmon(2, moves=(10,), ability="Blaze")), T, _Surf())
    assert plain["theirs"][0]["ko"] == "2HKO" and not any("can KO" in w for w in plain["warnings"])


def test_a_foe_crit_bound_alone_is_warned():
    class Calc(FakeCalc):
        def calc(self, a, d, m, field=None):
            return {"minPct": 40.0, "maxPct": 54.0 if m.get("isCrit") else 45.0, "koChance": {"text": "3HKO"}}
    p = battle_preview(state(bmon(1, hp=40), bmon(2, moves=(10,), ability="Water Power")), T, Calc())
    assert "OHKO only with a critical hit" in p["theirs"][0]["ko"]            # bound 90%, crit bound 108% vs 40/40
    assert any("critical hit" in w and "Water Power" in w for w in p["warnings"])


def test_struggle_when_every_foe_move_is_at_zero_pp_even_a_disabled_one():
    class WithStruggle(FakeTables):
        def move_id(self, name): return STRUGGLE if name.lower() == "struggle" else None
    st = state(bmon(1), _pp(bmon(3, moves=(6, 1), ability=""), 0, 0))
    c = Conditions()
    c.vol["foe"]["disable"] = Entry(move="Tackle")
    st.conditions = c
    p = battle_preview(st, WithStruggle(), FakeCalc())
    assert "blocked" in p["theirs"][1] and p["foe_struggle"] is True and p["theirs"][-1]["move"] == "Struggle"


def test_our_doubled_hit_on_a_hidden_foe_gets_a_recomputed_ko_text():
    r = battle_preview(_hidden("foe", me_moves=(QUAKE,), spe=200), T, FakeCalc())["mine"][0]
    assert "hidden_x2" in r and r["ko"] == "guaranteed OHKO"


# -- facts: both sides' types, ability and item (audit r3 #11) ------------------------------------

SPECIES.setdefault(5, Species(5, "Volbeat", {"hp": 65, "atk": 73, "def": 75, "spe": 85, "spa": 47, "spd": 85},
                              (7, 7), (0, 0, 0), 45))


class _BerryTables(FakeTables):
    """Oran Berry is item 1 with the RESTORE_HP hold effect (1), 10 HP; Sitrus Berry RESTORE_PCT_HP (100), 25%."""
    _ITEMS = {1: ("Oran Berry", 1, 10), 2: ("Sitrus Berry", 100, 25), 3: ("Charcoal", 0, 0)}

    def item_id(self, name):
        return next((i for i, (n, _, _) in self._ITEMS.items() if n.lower() == name.lower()), None)

    def item(self, i):
        n, eff, param = self._ITEMS[i]
        return NS(name=n, hold_effect=eff, hold_param=param)


def test_facts_show_both_sides_types_ability_and_item_with_a_berry_note():
    from tests.test_conditions_preview import _party_mon
    foe = bmon(2, moves=(1,), types=["Water", "Dark"], ability="Rough Skin", item="Oran Berry")
    p = battle_preview(state(bmon(1), foe), _BerryTables(), FakeCalc(),
                       bench=[(1, _party_mon("LANTERN", 40, species=5))])
    assert p["facts"]["foe"] == {"types": ["Water", "Dark"], "ability": "Rough Skin", "item": "Oran Berry"}
    assert p["facts"]["you"] == {"types": ["Fire"], "ability": "Blaze", "item": None}
    assert p["item_notes"] == {"foe": ["Oran Berry: heals 10 HP when its holder falls to half HP or less"]}
    assert p["switch_ins"][0]["facts"]["types"] == ["Bug"]
    assert p["field"]["source"] == "text"


def test_item_notes_name_stat_turning_abilities_and_stay_out_when_empty():
    p = battle_preview(state(bmon(1, item="Sitrus Berry"), bmon(2, ability="Contrary")), _BerryTables(), FakeCalc())
    assert p["item_notes"]["foe"][0].startswith("Contrary")
    assert p["item_notes"]["you"] == ["Sitrus Berry: heals 25% of max HP when its holder falls to half HP or less"]
    assert "item_notes" not in battle_preview(state(bmon(1, item="Charcoal"), bmon(2)), _BerryTables(), FakeCalc())


def test_a_heal_berry_note_is_doubled_by_ripen():
    p = battle_preview(state(bmon(1, item="Oran Berry", ability="Ripen"), bmon(2)), _BerryTables(), FakeCalc())
    assert p["item_notes"]["you"] == ["Oran Berry: heals 20 HP when its holder falls to half HP or less "
                                      "(doubled: Ripen)"]


# -- a foe's Counter / Mirror Coat / Metal Burst returns our own hit (audit r3 #24) --------------------------------
ROCK_SMASH, MIRROR_COAT, METAL_BURST = 150, 151, 152
MOVES.setdefault(ROCK_SMASH, Move(ROCK_SMASH, "Rock Smash", 2, PHYS, 19, 100, 15, effect_name="EFFECT_HIT"))
MOVES.setdefault(MIRROR_COAT, Move(MIRROR_COAT, "Mirror Coat", 15, SPEC, 1, 100, 20,
                                   effect_name="EFFECT_MIRROR_COAT"))
MOVES.setdefault(METAL_BURST, Move(METAL_BURST, "Metal Burst", 9, PHYS, 1, 100, 10,
                                   effect_name="EFFECT_METAL_BURST"))


class _NoCritCalc(FakeCalc):
    def calc(self, a, d, m, field=None):
        return super().calc(a, d, {**m, "isCrit": False}, field)


def _countered(foe_moves, foe_hp=50, calc=None, pp=10):
    from dataclasses import replace
    me = replace(bmon(1, moves=(ROCK_SMASH, 2), hp=90), max_hp=90)
    foe = _pp(replace(bmon(3, moves=foe_moves, hp=foe_hp, ability=""), max_hp=100), *[pp] * len(foe_moves))
    rows = battle_preview(state(me, foe), T, calc or _NoCritCalc())["mine"]
    return {r["move"]: r.get("countered") for r in rows}


def test_our_rows_show_what_a_foe_counter_would_return():
    # Rock Smash 38% of the foe's 100 HP = 38 HP, doubled = 76 of our 90 HP; Ember is special
    assert _countered((21,)) == {"Rock Smash": {"move": "Counter", "maxPct": 84.5}, "Ember": None}
    # our 68-80 HP Ember is capped at the foe's 75 HP: 150 back, more than our 90
    assert _countered((MIRROR_COAT,), foe_hp=75) == {"Rock Smash": None,
                                                     "Ember": {"move": "Mirror Coat", "maxPct": 166.7}}
    assert _countered((METAL_BURST,), foe_hp=75) == {"Rock Smash": {"move": "Metal Burst", "maxPct": 63.4},  # 57/90
                                                     "Ember": {"move": "Metal Burst", "maxPct": 124.5}}   # 112/90
    assert _countered((1,)) == {"Rock Smash": None, "Ember": None}
    assert _countered((21,), pp=0) == {"Rock Smash": None, "Ember": None}        # it cannot use it
    # our critical hit counts: Rock Smash crit 57 HP of the foe's 100 -> 114 back of our 90; Ember's 120 capped at 100
    assert _countered((21, METAL_BURST), foe_hp=100, calc=FakeCalc()) == {
        "Rock Smash": {"move": "Counter", "maxPct": 126.7}, "Ember": {"move": "Metal Burst", "maxPct": 166.7}}


def test_no_counter_bound_when_our_lowest_hit_surely_kos():
    # Ember 68-80 HP against 50 HP: the foe cannot survive to return it; Sturdy-like survival keeps the bound
    assert _countered((MIRROR_COAT,)) == {"Rock Smash": None, "Ember": None}


def test_the_counter_bound_is_all_the_foe_has_left_when_our_hit_is_not_fully_known():
    from dataclasses import replace
    foe = replace(bmon(3, moves=(21,), hp=50, ability=""), max_hp=100)
    me = replace(bmon(1, moves=(ROCK_SMASH,), hp=90, ability="Water Power"), max_hp=90)   # unmodelled: 50 HP x2
    assert battle_preview(state(me, foe), T, _NoCritCalc())["mine"][0]["countered"] == {"move": "Counter",
                                                                                         "maxPct": 111.2}

    MOVES[154] = Move(154, "Beat Up", NORMAL, PHYS, 1, 100, 10, effect_name="EFFECT_BEAT_UP")   # no calc numbers
    try:
        r = battle_preview(state(replace(me, ability="Blaze", moves=bmon(1, moves=(154,)).moves), foe), T,
                           _NoCritCalc())["mine"][0]
    finally:
        del MOVES[154]
    assert r["damage"] == "unknown" and r["countered"] == {"move": "Counter", "maxPct": 111.2}


SHELL_SIDE_ARM = 153
MOVES.setdefault(SHELL_SIDE_ARM, Move(SHELL_SIDE_ARM, "Shell Side Arm", 3, SPEC, 45, 100, 10,
                                      effect_name="EFFECT_SHELL_SIDE_ARM"))


def test_a_move_whose_category_is_picked_in_battle_is_countered_as_either():
    from dataclasses import replace
    me = replace(bmon(1, moves=(SHELL_SIDE_ARM,), hp=90), max_hp=90)
    foe = replace(bmon(3, moves=(21,), hp=100, ability=""), max_hp=100)
    assert battle_preview(state(me, foe), T, _NoCritCalc())["mine"][0]["countered"]["move"] == "Counter"


# -- how many of the 16 rolls KO (audit r3 #20, items 203, 230) -------------------------------------------------------

class _Rolls(FakeCalc):
    """One hit: 15 rolls of 28 HP and one of 36 (70-90% of 40 HP); `ko` the library's text for `rolls`."""
    def __init__(self, rolls=(28,) * 15 + (36,), ko="6.3% chance to OHKO"):
        super().__init__()
        self.rolls, self.ko = list(rolls), ko

    def calc(self, a, d, m, field=None):
        k = 1.5 if m.get("isCrit") else 1
        return {"minPct": 70.0 * k, "maxPct": 90.0 * k, "koChance": {"text": self.ko}, "rolls": self.rolls,
                "recoil": [0, 0]}


def test_a_ko_chance_says_how_many_of_the_16_rolls_ko():
    for side, st in (("mine", state(bmon(1), bmon(2, hp=30))), ("theirs", state(bmon(1, hp=30), bmon(2)))):
        r = battle_preview(st, T, _Rolls())[side][0]
        assert r["ko"] == "6.3% chance to OHKO" and r["kills_on_rolls"] == "1 of 16", (side, r)


def test_no_rolls_key_on_a_sure_ko_no_ko_or_a_multi_hit_move():
    sure = battle_preview(state(bmon(1), bmon(2, hp=20)), T, _Rolls(ko="guaranteed OHKO"))["mine"][0]
    none = battle_preview(state(bmon(1), bmon(2, hp=40)), T, _Rolls(ko="possible 2HKO"))["mine"][0]
    multi = battle_preview(state(bmon(1), bmon(2, hp=30)), T, FakeCalc())["mine"][0]    # no `rolls`: not one hit
    assert not any("kills_on_rolls" in r for r in (sure, none, multi))


def test_no_rolls_key_once_the_row_numbers_are_not_the_rolls_any_more():
    """A doubled hit on a hidden foe is judged again on the doubled numbers: the plain rolls no longer apply."""
    class Calc(_Rolls):
        def calc(self, a, d, m, field=None):
            return {**super().calc(a, d, m, field), "minPct": 35.0, "maxPct": 45.0}
    st = _hidden("foe", me_moves=(QUAKE,), spe=200)
    st.foe.hp = 30
    r = battle_preview(st, T, Calc())["mine"][0]
    assert "hidden_x2" in r and "kills_on_rolls" not in r


# -- run odds in wild battles (task 15) ------------------------------------------------------------------------------
def test_preview_run_odds_in_wild_battles_only():
    me, foe = bmon(1, spe=40), bmon(3, spe=80, ability="Keen Eye")
    assert "run" not in battle_preview(state(me, foe), T, FakeCalc())
    wild = BattleState(False, me, foe, fld())
    assert battle_preview(wild, T, FakeCalc(), run_tries=1)["run"] == {"tries": 1, "chance": 94 / 256,
                                                                      "next_chance": 124 / 256}
    unread = BattleState(None, me, foe, fld())
    assert battle_preview(unread, T, FakeCalc())["run"] == {"unknown": "battle type unread"}
    locked = BattleState(False, me, foe, fld(fairy_lock=True))     # memory (the actor's read) holds it
    assert battle_preview(locked, T, FakeCalc())["run"]["blocked"] == "you are trapped by Fairy Lock"
    from pipeline.battle.conditions import ConditionsTracker
    from pipeline.battle.field import FieldTracker
    from pipeline.battle.preview import wild_run
    ct = ConditionsTracker(FieldTracker())
    ct.feed("No one will be able to run away during the next turn!")
    assert "fairy_lock" in ct.fld                                   # the text says Fairy Lock
    text_says = BattleState(False, me, foe, fld(), conditions=ct.export())
    assert wild_run(text_says, R9, 0)["blocked"] == "you are trapped by Fairy Lock"
    for mem, want in ((False, 64 / 256), (None, None)):            # memory wins; unread is unknown, not a chance
        st = BattleState(False, me, foe, fld(fairy_lock=mem), conditions=ct.export())
        r = wild_run(st, R9, 0)
        assert r["chance"] == want and (mem is not None or "Fairy Lock" in r["unknown"])


# -- the foe trainer's bag items (task 8) ------------------------------------------------------
def _trainer(cls, name, party, items):
    return {"class_name": cls, "name": name, "party": [{"species": s, "level": lv} for s, lv in party],
            "items": [{"item": 1, "item_name": i} for i in items]}


NORMAN = [(327, 27), (289, 29)]           # Spinda Lv 27, Slaking Lv 29


def test_trainer_items_minus_the_ones_it_used():
    from pipeline.battle.preview import trainer_items
    foe = [NS(species=s, level=lv) for s, lv in NORMAN]
    rows = [_trainer("Leader", "Norman", NORMAN, ["Hyper Potion", "Hyper Potion"]),
            _trainer("Youngster", "Joey", [(327, 27)], ["Potion"])]
    assert trainer_items(foe, rows, ["Hyper Potion"]) == {"trainer": "Leader Norman", "items": ["Hyper Potion"]}
    # a use whose owner is unread never lowers the count: only the known uses come off, flagged
    assert trainer_items(foe, rows, ["Hyper Potion"], used_unknown=True) == {
        "trainer": "Leader Norman", "items": ["Hyper Potion"], "used_unknown": True}


def test_trainer_items_several_matches():
    from pipeline.battle.preview import trainer_items
    foe = [NS(species=s, level=lv) for s, lv in NORMAN]
    same = [_trainer("Leader", "Norman", NORMAN, ["Full Restore"]), _trainer("Leader", "Norman", NORMAN, ["Full Restore"])]
    assert trainer_items(foe, same, []) == {"trainer": "Leader Norman", "items": ["Full Restore"]}
    diff = [_trainer("Leader", "Norman", NORMAN, ["Full Restore"]), _trainer("Ace", "Bob", NORMAN, ["Potion"])]
    assert trainer_items(foe, diff, []) == {"items_unknown": ["Leader Norman", "Ace Bob"]}


def test_trainer_items_none_without_a_match_or_items():
    from pipeline.battle.preview import trainer_items
    foe = [NS(species=s, level=lv) for s, lv in NORMAN]
    assert trainer_items(foe, [_trainer("Leader", "Norman", NORMAN, [])], []) is None     # matched, no items
    # no match, or an unread party: unknown is said, never an absent key
    assert trainer_items(foe, [_trainer("Leader", "Norman", [(327, 27)], ["Potion"])], []) == {
        "unknown": "no trainer in the ROM's data has this party"}
    assert trainer_items([], [_trainer("A", "B", [], ["Potion"])], []) == {"unknown": "the foe's party is unread"}


# -- compact switch-in rows for turn results ---------------------------------------------------

_SEC_MOVES = {
    201: Move(201, "Fire Fang", FIRE, PHYS, 65, 95, 15, effect_name="EFFECT_HIT", flags={"contact"},
              secondary=[{"effect": 3, "chance": 10, "self": False}, {"effect": 9, "chance": 10, "self": False}]),
    202: Move(202, "Thunderbolt", ELEC, SPEC, 90, 100, 15, effect_name="EFFECT_HIT",
              secondary=[{"effect": 5, "chance": 10, "self": False}]),
    203: Move(203, "Crunch", 17, PHYS, 80, 100, 15, effect_name="EFFECT_HIT",
              secondary=[{"effect": 23, "chance": 20, "self": False}]),
    204: Move(204, "Ice Beam", 15, SPEC, 90, 100, 10, effect_name="EFFECT_HIT",
              secondary=[{"effect": 4, "chance": 10, "self": False}]),
}


def _six_member_preview(monkeypatch):
    """The active Pokemon and five on the bench; the foe knows four damaging moves with secondary effects."""
    from tests.test_conditions_preview import _party_mon
    for i, m in _SEC_MOVES.items():
        monkeypatch.setitem(MOVES, i, m)
    bench = [(i, _party_mon(f"M{i}", 40, personality=10 + i, species=4)) for i in range(1, 6)]
    return battle_preview(state(bmon(1), bmon(2, moves=tuple(_SEC_MOVES), ability="")), T, FakeCalc(), rules=R9,
                          bench=bench)


def _hit_pct(r):
    return max(r.get("could_be_up_to") or 0, r.get("maxPct") or 0)


def test_turn_summary_switch_ins_are_compact(monkeypatch):
    import json
    from pipeline.battle.preview import compact_turn
    full = _six_member_preview(monkeypatch)
    rows = full["switch_ins"]
    assert any(r.get("effects") for s in rows for r in s["theirs"])          # the fixture has the heavy keys
    small = compact_switch_ins(rows)
    summary = compact_turn({**full, "switch_ins": list(rows)})
    sizes = (len(json.dumps(rows)), len(json.dumps(small)), len(json.dumps(full)), len(json.dumps(summary)))
    print("switch_ins full/compact, preview full/turn summary:", *sizes)
    assert sizes[1] <= 0.65 * sizes[0] and sizes[3] <= 0.75 * sizes[2]
    assert summary["switch_ins_full"] == "battle_preview" and full["switch_ins"] is rows   # the preview is unchanged
    for f, c in zip(rows, small):
        assert {k: f[k] for k in ("slot", "name", "hp", "warning") if k in f} == \
            {k: v for k, v in c.items() if k != "worst_hit"}
        fr = next(r for r in f["theirs"] if r["move"] == c["worst_hit"]["move"])
        assert c["worst_hit"] == compact_row(fr)                               # same numbers, never fewer
        assert all(_hit_pct(r) <= _hit_pct(fr) for r in f["theirs"] if bool(r.get("ko")) == bool(fr.get("ko")))
        assert fr.get("ko") or not any(r.get("ko") for r in f["theirs"])
        assert c["worst_hit"]["effects"] == fr["effects"] and "expected_pct" not in c["worst_hit"]


def test_worst_hit_is_a_ko_before_a_higher_max_pct():
    c = compact_switch_ins([{"slot": 1, "theirs": [
        {"move": "Big", "maxPct": 90, "critMaxPct": 130},
        {"move": "Kill", "maxPct": 60, "ko": True},
        {"move": "Small", "maxPct": 10}]}])[0]
    assert c["worst_hit"] == {"move": "Kill", "maxPct": 60, "ko": True} and "theirs" not in c
    # no KO: the highest maxPct or could_be_up_to (an unknown's ceiling counts)
    c = compact_switch_ins([{"slot": 1, "theirs": [{"move": "A", "maxPct": 50},
                                                   {"move": "B", "maxPct": 20, "could_be_up_to": 70}]}])[0]
    assert c["worst_hit"]["move"] == "B"
    # nothing hits: no worst_hit
    assert "worst_hit" not in compact_switch_ins([{"slot": 1, "theirs": [{"move": "Growl", "maxPct": 0}]}])[0]


def _actor_turn(full):
    """The turn result the actor hands out, and the holder of its (compact, full) switch_ins pair."""
    from pipeline.battle.actor import BattleActor
    holder = NS()
    return BattleActor._compact_turn(holder, {**full, "switch_ins": list(full["switch_ins"])}), holder


def test_compact_rows_keep_the_prediction(monkeypatch, tmp_path):
    """The turn result holds only the worst hit; the recorder takes the actor's full rows, so a lesser move's hit
    (Crunch on M3) still gets its whole prediction."""
    from tests.test_run_recorder import make, st as rec_state
    full = _six_member_preview(monkeypatch)
    summary, holder = _actor_turn(full)
    m3 = next(r for r in summary["switch_ins"] if r.get("name") == "M3")
    assert m3["worst_hit"]["move"] != "Crunch"                                     # a non-worst move
    rec, _ = make(tmp_path, [rec_state()])
    hit = {"move": "Crunch", "side": "foe", "target": "M3", "source": "move"}       # M3 switched in and was hit
    party = [NS(personality=10 + i) for i in range(6)]
    ev = {"type": "faint", "hit": hit, "personality": 13}
    rec._preview = full
    whole = rec._shot_data({}, ev, party)["prediction"]
    rec.switch_ins_reader = lambda: holder.turn_switch_ins
    rec._preview = rec._full_summary({"state_summary": summary})
    assert "switch_ins_full" not in rec._preview
    assert whole["maxPct"] and rec._shot_data({}, ev, party)["prediction"] == whole


def test_recorder_logs_the_full_switch_ins_in_preview_after(monkeypatch, tmp_path):
    from tests.test_run_recorder import events, make, mon as rec_mon, st as rec_state
    full = _six_member_preview(monkeypatch)
    summary, holder = _actor_turn(full)
    rec, d = make(tmp_path, [rec_state(), rec_state("battle", enemy=[rec_mon(9)])] + [rec_state("battle")] * 4)
    rec._screen = lambda c, p: NS(is_trainer=False, mode="battle")
    rec.switch_ins_reader = lambda: holder.turn_switch_ins
    rec.around("walk_to", {}, lambda: {"status": "interrupted", "reason": "battle"})
    rec.around("battle_turn", {}, lambda: {"status": "done", "reason": "turn", "state_summary": summary})
    after = [e for e in events(d) if e["type"] == "turn"][-1]["data"]["preview_after"]
    assert after["switch_ins"] == full["switch_ins"] and "switch_ins_full" not in after
    assert summary["switch_ins"][0].get("worst_hit") and "theirs" not in summary["switch_ins"][0]   # result unchanged


def test_recorder_never_takes_switch_ins_of_an_older_turn(monkeypatch):
    from pipeline.run.recorder import Recorder
    full = _six_member_preview(monkeypatch)
    old, holder = _actor_turn(full)                     # the actor's last turn
    now = {**old, "switch_ins": list(old["switch_ins"])}   # same rows, another turn's list
    rec = NS(switch_ins_reader=lambda: holder.turn_switch_ins)
    assert Recorder._full_summary(rec, {"state_summary": now}) is now
    assert Recorder._full_summary(rec, {"state_summary": old})["switch_ins"] == full["switch_ins"]
    for reader in (None, lambda: None, lambda: 1 / 0):     # no actor, no turn yet, a failing read
        assert Recorder._full_summary(NS(switch_ins_reader=reader), {"state_summary": old}) is old


def test_compact_keeps_error_rows_entry_and_doubles_rows_per_foe():
    err = {"slot": 2, "error": "KeyError: 7"}
    entry = {"slot": 3, "name": "BUOY", "hp": "0/40", "entry": {"damage": 40, "lines": ["x"], "status": None,
                                                                 "speed": 0}, "theirs": [], "warning": "faints"}
    dbl = {"slot": 4, "name": "GULL", "hp": "20/40", "warning": "w",
           "theirs": {"foe_left": [{"move": "Surf", "maxPct": 50, "bound": True, "why": "w", "hit": 1.0,
                                    "spreadPct": 37.5, "weather_uncertain": "x", "ability_unmodelled": "A",
                                    "could_be_up_to": 65}],
                      "foe_right": {"error": "boom"}}}
    a, b, c = compact_switch_ins([err, entry, dbl])
    assert a is err and b == {k: v for k, v in entry.items() if k != "theirs"}
    assert c == {"slot": 4, "name": "GULL", "hp": "20/40", "warning": "w",
                 "worst_hit": {"foe": "foe_left", "move": "Surf", "maxPct": 50, "could_be_up_to": 65, "bound": True,
                               "ability_unmodelled": "A", "weather_uncertain": "x", "why": "w"}}


def _worst(*theirs):
    return compact_switch_ins([{"slot": 1, "theirs": list(theirs)}])[0]["worst_hit"]


def test_compact_row_keeps_effects_on_us_and_self_raises_not_self_drops():
    assert _worst({"move": "Scald", "maxPct": 20, "effects": ["30% burn"]})["effects"] == ["30% burn"]
    assert "effects" not in _worst({"move": "Overheat", "maxPct": 30, "effects": ["100% self Sp. Atk -2"]})
    assert _worst({"move": "Flame Charge", "maxPct": 10, "effects": ["100% self Speed +1"]})["effects"] == \
        ["100% self Speed +1"]
    contrary = ["100% self Sp. Atk -2 (Contrary: raises it)"]
    assert _worst({"move": "Overheat", "maxPct": 30, "effects": contrary})["effects"] == contrary


def test_compact_row_keeps_the_fallback_mark():
    assert _worst({"move": "Odd", "maxPct": 20, "fallback": True})["fallback"] is True


def test_compact_row_keeps_a_high_crit_chance_only():
    assert _worst({"move": "A", "maxPct": 20, "crit_chance": 0.5})["crit_chance"] == 0.5
    assert "crit_chance" not in _worst({"move": "B", "maxPct": 20, "crit_chance": 0.042})


def test_compact_switch_ins_drop_facts_and_min_pct():
    c = compact_switch_ins([{"slot": 1, "name": "GULL", "facts": {"types": ["Water"]},
                             "theirs": [{"move": "A", "minPct": 17, "maxPct": 20}]}])[0]
    assert c == {"slot": 1, "name": "GULL", "worst_hit": {"move": "A", "maxPct": 20}}


# -- review fixes: kills_on_rolls safety branches and the countered bound ---------------------------------------

def test_no_rolls_key_on_a_type_boosted_row():
    foe = bmon(2, moves=(3, 1), ability="Water Power")
    t = _profiled({"Water Power": {"type_boost": {"Water": 1.5}}})
    water, tackle = battle_preview(state(bmon(1, hp=30), foe), t, _Rolls())["theirs"]
    assert water["ability_applied"] == "Water Power" and "kills_on_rolls" not in water
    assert tackle["kills_on_rolls"] == "1 of 16"


def test_no_rolls_key_when_sturdy_surely_leaves_the_foe_at_1_hp():
    class Calc(_Rolls):
        def calc(self, a, d, m, field=None):
            return {**super().calc(a, d, m, field), "minPct": 95.0, "maxPct": 100.0}
    r = battle_preview(state(bmon(1), bmon(2, hp=40, ability="Sturdy")), T, Calc(rolls=(38,) * 15 + (40,)))["mine"][0]
    assert r["survives_at_1"].startswith("Sturdy") and "kills_on_rolls" not in r
    plain = battle_preview(state(bmon(1), bmon(2, hp=40, ability="")), T, Calc(rolls=(38,) * 15 + (40,)))["mine"][0]
    assert plain["kills_on_rolls"] == "1 of 16"


def test_no_rolls_key_on_a_foe_row_raised_by_an_unmodelled_ability():
    r = battle_preview(state(bmon(1, hp=30), bmon(2, ability="Water Power")), T, _Rolls())["theirs"][0]
    assert "could_be_up_to" in r and "kills_on_rolls" not in r


def test_no_rolls_key_on_a_row_that_misses():
    st = _hidden("foe", spe=200)
    st.foe.hp = 30
    r = battle_preview(st, T, _Rolls())["mine"][0]
    assert r["misses"] and "kills_on_rolls" not in r


class _SureKoCalc(_NoCritCalc):
    """Every hit 110-120% of the target's max HP: a sure KO unless something leaves it at 1 HP."""
    def calc(self, a, d, m, field=None):
        return {**super().calc(a, d, m, field), "minPct": 110.0, "maxPct": 120.0}


def _rock_smash_row(foe_ability, me_ability="Blaze", foe_hp=100, calc=None):
    from dataclasses import replace
    me = replace(bmon(1, moves=(ROCK_SMASH,), hp=90, ability=me_ability), max_hp=90)
    foe = replace(bmon(3, moves=(21,), hp=foe_hp, ability=foe_ability), max_hp=100)
    return battle_preview(state(me, foe), T, calc or _SureKoCalc())["mine"][0]


def test_a_sure_ko_returns_nothing_unless_an_ability_may_let_the_foe_survive():
    assert "countered" not in _rock_smash_row("Keen Eye")
    assert _rock_smash_row("Water Power")["countered"]["move"] == "Counter"            # the foe's: maybe Sturdy-like
    assert _rock_smash_row("Keen Eye", me_ability="Water Power")["countered"]["move"] == "Counter"   # ours


def test_a_sturdy_foe_at_full_hp_keeps_the_counter_bound():
    r = _rock_smash_row("Sturdy")
    assert r["survives_at_1"].startswith("Sturdy") and r["countered"]["move"] == "Counter"


def test_a_row_whose_calc_failed_gets_the_counter_bound_at_all_the_foe_has_left():
    class Boom(_NoCritCalc):
        def calc(self, a, d, m, field=None):
            if m["name"] == "Rock Smash":
                raise CalcError("boom")
            return super().calc(a, d, m, field)
    r = _rock_smash_row("", foe_hp=50, calc=Boom())
    assert "error" in r and r["countered"] == {"move": "Counter", "maxPct": 111.2}      # 50 HP x2 of our 90


# -- final fix B: the countered bound never rests on a row we lowered on purpose; rolls and compact rows ------------

def _ember_countered(me_ability="Blaze", field=None):
    from dataclasses import replace
    me = replace(bmon(1, moves=(2,), hp=90, ability=me_ability), max_hp=90)
    foe = replace(bmon(3, moves=(MIRROR_COAT,), hp=75, ability=""), max_hp=100)
    return battle_preview(state(me, foe, field), T, _NoCritCalc())["mine"][0]


def test_the_countered_bound_takes_all_the_foe_has_left_under_a_suppressed_weather():
    # rain suppressed: our Ember shows the smaller (rain-halved) 40%, yet the foe may take 75 HP and return 150
    r = _ember_countered(field=_sup("rain"))
    assert r["weather_uncertain"] and r["maxPct"] == 40
    assert r["countered"] == {"move": "Mirror Coat", "maxPct": 166.7}
    assert _ember_countered()["countered"] == {"move": "Mirror Coat", "maxPct": 166.7}   # 80% capped at 75 HP: as before


def test_the_countered_bound_takes_all_the_foe_has_left_when_our_ability_fact_is_unsure():
    from dataclasses import replace

    class Gendered(FakeTables):
        def species(self, i): return replace(super().species(i), gender_ratio=127)
    # our Ember 68-80 HP of the foe's 100 HP: the plain bound is 80 HP x2 of our 90; all 100 HP when our row may be low
    foe = replace(bmon(3, moves=(MIRROR_COAT,), hp=100, ability=""), max_hp=100)
    for ab, t, want in (("Keen Eye", T, 177.8), ("Stakeout", T, 222.3), ("Rivalry", Gendered(), 222.3),
                        ("Rivalry", T, 177.8)):       # Stakeout off with the switch-in unread; Rivalry, gender unread
        me = replace(bmon(1, moves=(2,), hp=90, ability=ab), max_hp=90)
        r = battle_preview(state(me, foe), t, _NoCritCalc())["mine"][0]
        assert r["countered"] == {"move": "Mirror Coat", "maxPct": want}, (ab, t)


def test_no_rolls_key_on_our_row_into_an_unmodelled_foe_ability():
    r = battle_preview(state(bmon(1), bmon(2, hp=30, ability="Water Power")), T, _Rolls())["mine"][0]
    assert r["ko"] and "kills_on_rolls" not in r
    assert battle_preview(state(bmon(1), bmon(2, hp=30, ability="")), T, _Rolls())["mine"][0]["kills_on_rolls"]


def test_compact_row_keeps_an_unnamed_self_effect_and_the_rolls():
    w = _worst({"move": "Odd", "maxPct": 20, "kills_on_rolls": "3 of 16", "effects": ["100% self effect 123"]})
    assert w["effects"] == ["100% self effect 123"] and w["kills_on_rolls"] == "3 of 16"


def test_match_trainers_by_species_and_level_per_slot():
    from pipeline.battle.preview import match_trainers
    foe = [NS(species=s, level=lv) for s, lv in NORMAN]
    rows = [_trainer("Leader", "Norman", NORMAN, []), _trainer("Youngster", "Joey", [(327, 27)], []),
            _trainer("Ace", "Bob", [(327, 27), (289, 30)], [])]
    assert match_trainers(foe, rows) == [rows[0]]
    assert match_trainers([], rows) == [] and match_trainers(None, rows) == []


def test_trainer_items_of_two_opponents_match_each_half_of_the_party():     # task 30 fault 3
    from pipeline.battle.preview import trainer_items
    a, b = [(10, 7), (11, 7)], [(12, 8)]
    foe = [NS(species=s, level=lv, slot=i) for i, (s, lv) in zip((0, 1, 3), a + b)]
    rows = [_trainer("Sailor", "Ned", a, ["Potion"]), _trainer("Sailor", "Ivo", b, ["Super Potion"])]
    assert trainer_items(foe, rows, [], two=True) == {"trainer": "Sailor Ned and Sailor Ivo",
                                                      "items": ["Potion", "Super Potion"]}
    assert trainer_items(foe, rows, ["Potion"], two=True)["items"] == ["Super Potion"]
    assert trainer_items(foe, [_trainer("Sailor", "Ned", a, []), _trainer("Sailor", "Ivo", b, [])], [], two=True) is None
    # one half unmatched or the slots unread: unknown is said, never an absent key (never "no items")
    assert "unknown" in trainer_items(foe, rows[:1], [], two=True)
    assert "unknown" in trainer_items([NS(species=s, level=lv) for s, lv in a + b], rows, [], two=True)
    assert trainer_items(foe, rows, []) == {"unknown": "no trainer in the ROM's data has this party"}   # read as one


def test_trainer_items_unread_bad_checksum_slot_does_not_raise():
    from pipeline.battle.preview import match_trainers, trainer_items
    trainers = [{"party": [{"species": 1, "level": 5}], "items": []}]
    for party in ([{"bad_checksum": True}], [NS(species=1, level=5, slot=0), {"bad_checksum": True}]):
        assert match_trainers(party, trainers) == []
        assert trainer_items(party, trainers, []) == {"unknown": "the foe's party is unread"}
        assert "unread" in trainer_items(party, trainers, [], two=True)["unknown"]


def test_item_notes_names_the_hold_effect_in_the_roms_layout(monkeypatch):
    """Hold effect 28 is vanilla CURE_ATTRACT but expansion MENTAL_HERB: item_notes names it per the tables' layout."""
    import pipeline.battle.preview as pv
    monkeypatch.setattr(pv, "_HEAL_BERRIES", {"CURE_ATTRACT": "van {}", "MENTAL_HERB": "exp {}"})
    f = {"item": "x", "ability": None}
    for vanilla, want in ((True, "x: van 0"), (False, "x: exp 0")):
        tables = NS(vanilla=vanilla, item_id=lambda n: 1, item=lambda i: NS(hold_effect=28, hold_param=0))
        assert pv.item_notes(f, tables) == [want]


# -- a sure critical hit is the row's own numbers; our own move can faint its user ------------------------------------

MOVES[94] = Move(94, "Frost Breath", 16, SPEC, 60, 90, 10, effect_name="EFFECT_HIT", flags={"always_crit"})
MOVES[95] = Move(95, "Seismic Toss", 2, PHYS, 1, 100, 20, effect_name="EFFECT_LEVEL_DAMAGE", flags={"contact"})


def _hns_crit():
    return {**R9, "crit_mult": 2.0}


def test_a_sure_crit_is_the_row_s_own_numbers_on_both_sides():
    sure = {"item": "Scope Lens", "focus_energy": True}
    for side, me, foe in (("mine", bmon(1, moves=(1,), **sure), bmon(3, ability="Blaze")),
                          ("theirs", bmon(1), bmon(3, moves=(1,), ability="Blaze", **sure))):
        r = battle_preview(state(me, foe), T, FakeCalc())[side][0]
        assert r["crit_chance"] == 1.0
        assert (r["minPct"], r["maxPct"], r["critMaxPct"]) == (pytest.approx(102.0), 120.0, 120.0), side
        assert r["expected_pct"] == pytest.approx(111.0)


def test_a_sure_crit_at_the_rom_s_multiplier_judges_the_ko_on_it():
    class Tenth(FakeCalc):
        def calc(self, a, d, m, field=None):
            r = super().calc(a, d, m, field)
            return {**r, "minPct": r["minPct"] / 4, "maxPct": r["maxPct"] / 4}
    foe = bmon(3, moves=(1,), ability="Blaze", laser_focus=True)
    r = battle_preview(state(bmon(1, hp=20), foe), T, Tenth(), rules=_hns_crit())["theirs"][0]
    assert r["crit_chance"] == 1.0 and r["minPct"] == pytest.approx(25.5)     # the calc's crit roll: a floor
    assert r["maxPct"] == r["critMaxPct"] == 62.5                             # 30% x4/3 + 9 of 40 HP
    assert r["ko"] == "possible OHKO (guaranteed 2HKO)"
    maybe = battle_preview(state(bmon(1, hp=20), bmon(3, moves=(1,), ability="Blaze")), T, Tenth(),
                           rules=_hns_crit())["theirs"][0]
    assert (maybe["maxPct"], maybe["critMaxPct"]) == (20.0, 62.5)


def test_armor_and_lucky_chant_leave_no_crit_and_an_unread_breaker_still_may():
    me = bmon(1, moves=(94,), focus_energy=True)
    chant = fld(side={"you": {}, "foe": {"lucky_chant": True}})
    for foe, field in ((bmon(3, ability="Shell Armor"), None), (bmon(3, ability="Blaze"), chant)):
        r = battle_preview(state(me, foe, field), T, FakeCalc(), rules=_hns_crit())["mine"][0]
        assert r["crit_chance"] == 0.0 and r["critMaxPct"] == r["maxPct"] == 120.0
    unread = bmon(3, moves=(1,), ability="")
    r = battle_preview(state(bmon(1, ability="Shell Armor"), unread), T, FakeCalc())["theirs"][0]
    assert r["critMaxPct"] > r["maxPct"]


def test_switch_ins_take_the_foe_s_sure_crit():
    from tests.test_conditions_preview import _party_mon
    foe = bmon(3, moves=(1,), ability="Blaze", laser_focus=True)
    rows = battle_preview(state(bmon(1), foe), T, FakeCalc(), bench=[(1, _party_mon("BUOY", 40))])["switch_ins"]
    assert rows[0]["theirs"][0]["maxPct"] == rows[0]["theirs"][0]["critMaxPct"] == 120.0


def test_real_calc_sure_crit_always_crit_moves_and_lucky_chant():
    svc = CalcService()
    try:
        def row(move, foe_ability="Blaze", field=None, **kw):
            return battle_preview(state(bmon(1, moves=(move,), **kw), bmon(3, ability=foe_ability), field), T,
                                  svc)["mine"][0]
        plain, sure = row(1), row(1, laser_focus=True)
        assert (sure["maxPct"], sure["critMaxPct"]) == (plain["critMaxPct"],) * 2 and sure["minPct"] > plain["minPct"]
        frost, armor = row(94), row(94, "Shell Armor")
        chant = row(94, field=fld(side={"you": {}, "foe": {"lucky_chant": True}}))
        assert frost["maxPct"] == frost["critMaxPct"] > armor["maxPct"]
        toss = battle_preview(state(bmon(1, moves=(95,), laser_focus=True), bmon(3)), T, svc, rules=_hns_crit())["mine"][0]
        assert toss["minPct"] == toss["maxPct"] == toss["critMaxPct"] > 0      # fixed damage: no crit in it
        assert armor["maxPct"] == armor["critMaxPct"] == chant["maxPct"] == chant["critMaxPct"]
    finally:
        svc.close()


MOVES[90] = Move(90, "Explosion", NORMAL, PHYS, 250, 100, 5, effect_name="EFFECT_EXPLOSION")
MOVES[91] = Move(91, "Memento", 17, STAT, 0, 100, 10, effect_name="EFFECT_MEMENTO")
MOVES[92] = Move(92, "Steel Beam", 8, SPEC, 140, 95, 5, effect_name="EFFECT_MAX_HP_50_RECOIL")
MOVES[93] = Move(93, "Curse", 7, STAT, 0, 0, 10, effect_name="EFFECT_CURSE")


def _self_ko(move, hp, foe_ability="Blaze", **kw):
    p = battle_preview(state(bmon(1, moves=(move,), hp=hp, **kw), bmon(3, ability=foe_ability)), T, FakeCalc())
    return [w for w in p["warnings"] if "can faint it" in w]


def test_a_move_whose_own_cost_can_faint_its_user_warns():
    assert _self_ko(17, 6) == ["your Torchic's own Double-Edge can faint it at 6/40 HP: recoil up to 6 HP"]
    assert _self_ko(17, 7) == [] == _self_ko(1, 1)
    assert "crash" in _self_ko(18, 20)[0] and _self_ko(18, 21) == []
    assert _self_ko(92, 20) and not _self_ko(92, 21) and not _self_ko(92, 1, ability="Magic Guard")
    assert "makes its user faint" in _self_ko(90, 40)[0] and _self_ko(91, 40)
    assert not _self_ko(90, 40, "Damp")
    assert _self_ko(93, 20, types=["Ghost"]) and not _self_ko(93, 20)


def test_struggle_with_no_pp_left_warns():
    me = bmon(1, moves=(1,), hp=10)
    me.moves[0]["pp"] = 0
    assert any("Struggle's recoil (up to 10 HP)" in w for w in battle_preview(state(me, bmon(3)), T, FakeCalc())["warnings"])


def test_recoil_counts_a_critical_hit_up_to_what_the_target_has_left():
    from pipeline.battle.preview import recoil_with_crit
    assert recoil_with_crit({"recoil": [3, 9]}, 1, False) == [3, 9]
    assert recoil_with_crit({"recoil": [3, 9], "recoilMost": 40}, 4 / 3, False) == [3, 18]
    assert recoil_with_crit({"recoil": [3, 9], "recoilMost": 11}, 4 / 3, False) == [3, 11]
    svc = CalcService()
    try:
        def cost(**kw):
            return battle_preview(state(bmon(1, moves=(17,), **kw), bmon(3)), T, svc)["mine"][0].get("self_damage_pct", 0)
        assert cost() > 0 and cost(ability="Rock Head") == cost(ability="Magic Guard") == 0
    finally:
        svc.close()


def test_grind_s_danger_check_stops_a_move_that_faints_its_user():
    from pipeline.exec.grind import danger_hint, one_shot
    for move, hp, stops in ((90, 40, True), (17, 6, True), (17, 7, False)):
        p = battle_preview(state(bmon(1, moves=(move,), hp=hp), bmon(3, moves=())), T, FakeCalc())
        name, m = MOVES[move].name, NS(nickname="Kit", hp=hp, max_hp=40)
        assert one_shot({**p, "theirs": []}, m, name) is stops, name
        assert not stops or f"{name}'s self-damage" in danger_hint({**p, "theirs": []}, m, name)


def test_real_calc_sure_crit_multi_hit_and_no_effect_at_the_roms_multiplier():
    """Heart & Soul's x2: a sure crit's KO text is judged on the row's own bounds; a 0% row gets no crit slack."""
    svc = CalcService()
    try:
        def row(foe, **kw):
            m = {"id": 0, "name": "Double Slap", "pp": 10, "type": "Normal", "category": "Physical", "power": 15,
                 "accuracy": 85}
            me = bmon(1, **kw)
            me.moves = [m]
            return battle_preview(state(me, foe), T, svc, rules=_hns_crit())["mine"][0]
        plain, sure = row(bmon(3)), row(bmon(3), laser_focus=True)
        assert sure["hit_count"] == [2, 5] and sure["minPct"] > plain["minPct"]
        assert sure["maxPct"] == sure["critMaxPct"] == plain["critMaxPct"] > plain["maxPct"]
        assert sure["ko"].startswith("possible 2HKO (guaranteed ") and "kills_on_rolls" not in sure
        none = row(bmon(3, types=["Ghost"]))
        assert none["no_effect"] and none["maxPct"] == none["critMaxPct"] == 0
    finally:
        svc.close()


def test_a_move_that_cannot_be_used_gives_no_self_ko_warning():
    me = bmon(1, moves=(90, 1), hp=40)
    me.moves[0]["pp"] = 0
    assert not [w for w in battle_preview(state(me, bmon(3)), T, FakeCalc())["warnings"] if "can faint it" in w]


# -- a foe's move at 0 PP -----------------------------------------------------------------------------------------
def _pp_threat(pps, moves=(6, 1), last=None, hidden=None, tables=T, item=None, first=None, disabled=None, **volatile):
    """The preview of a foe with `moves` at `pps`, and the danger its rows tell a Pokémon coming in."""
    st = state(bmon(1), _pp(bmon(3, moves=moves, ability="", item=item, **volatile), *pps))
    st.conditions = Conditions(last_move={"you": None, "foe": last}, first_move={"you": None, "foe": first})
    if hidden:
        st.conditions.vol["foe"]["semi_invulnerable"] = Entry(move=hidden, state="underground")
    if disabled:
        st.conditions.vol["foe"]["disable"] = Entry(move=disabled)
    p = battle_preview(st, tables, BoostCalc())
    worst = compact_switch_ins([{"slot": 1, "theirs": p["theirs"]}])[0].get("worst_hit", {}).get("move")
    return p, worst, switch_warning(p["theirs"], "Gull", 40, 40) or ""


@pytest.mark.parametrize("pps, kw, threat", [
    ((0, 5), {}, False), ((1, 5), {}, True), ((None, 5), {}, True), ((None, 0), {}, True),
    ((0, 5), {"lock_confuse_turns": 2, "last": "flamethrower"}, True),       # its last PP started what it is locked in
    ((0, 0), {"multiple_turns": True, "last": "Flamethrower"}, True),
    ((0, 5), {"lock_confuse_turns": 2}, True),                               # which move is not known
    ((0, 5), {"lock_confuse_turns": 2, "last": "tackle"}, False),
    ((0, 5), {"lock_confuse_turns": 0, "last": "flamethrower"}, False)])
def test_a_foe_move_at_0_pp_is_a_threat_only_while_it_is_locked_in(pps, kw, threat):
    p, worst, warning = _pp_threat(pps, **kw)                                # Flamethrower 180%, Tackle 80%
    assert (worst == "Flamethrower", "Flamethrower" in warning, p["order"]["basis"]["foe"] == "Flamethrower") == \
        (threat,) * 3
    assert "foe_struggle" not in p


def test_a_foe_underground_on_its_last_pp_still_lands():
    p, _, _ = _pp_threat((0, 5), moves=(DIG, 1), hidden="dig")
    assert p["order"]["basis"]["foe"] == "Dig" and "blocked" not in p["theirs"][0]
    assert any("Dig lands this turn" in w for w in p["warnings"])


def test_a_foes_setup_move_at_0_pp_warns_of_nothing():
    warned = [any("(setup move)" in w for w in _pp_threat((pp, 5), moves=(19, 12))[0]["warnings"]) for pp in (5, None, 0)]
    assert warned == [True, True, False]


def test_an_encore_whose_move_has_no_pp_left_is_over():
    st = state(bmon(1), _pp(bmon(3, moves=(6, 1), ability=""), 0, 5))
    st.conditions = Conditions()
    st.conditions.vol["foe"]["encore"] = Entry(move="flamethrower")
    p = battle_preview(st, _Struggles(), BoostCalc())
    assert "foe_struggle" not in p and [("blocked" in r) for r in p["theirs"]] == [True, False]


class _Struggles(FakeTables):
    def move_id(self, name): return STRUGGLE if name.lower() == "struggle" else None


@pytest.mark.parametrize("pps, kw", [
    ((0, 0), {}), ((0, 5), {"item": "Choice Band", "first": "Flamethrower", "last": "Flamethrower"}),
    ((0, 5), {"disabled": "tackle"})], ids=["all-at-0", "choice-locked-into-0", "disabled-and-0"])
def test_a_foe_with_no_move_it_can_use_struggles(pps, kw):
    p, worst, _ = _pp_threat(pps, tables=_Struggles(), **kw)
    assert p.get("foe_struggle") is True and worst == p["order"]["basis"]["foe"] == "Struggle"


# -- a Ghost's Curse, and a foe's Pursuit on our switch ----------------------------------------------------------------
MOVES[96] = Move(96, "Pursuit", 18, PHYS, 40, 100, 20, effect_name="EFFECT_PURSUIT", flags={"contact"})


def _foe_row(foe, me=None, last=None, calc=None, **kw):
    """The foe's first row, and the warnings on leaving, setting up or being cursed."""
    st = state(me or bmon(1), foe)
    st.conditions = Conditions(last_move={"you": None, "foe": last}, first_move={"you": None, "foe": last})
    p = battle_preview(st, T, calc or FakeCalc(), **kw)
    return p["theirs"][0], [w for w in p["warnings"] if "switches out" in w or "(setup move)" in w]


@pytest.mark.parametrize("gen", [3, 9])
def test_a_foe_ghosts_curse_warns_of_its_drain_and_is_no_setup(gen):
    rules = rules_for({"gen": gen})
    row, (warn,) = _foe_row(bmon(3, moves=(93, 1), types=["Ghost"]), rules=rules)
    assert row["works"] is True and "if_used" not in row and "(10 HP)" in warn and "Curse" in warn
    row, (warn,) = _foe_row(bmon(3, moves=(93, 1)), rules=rules)
    assert row["if_used"]["boosts"] == {"atk": 1, "def": 1, "spe": -1} and "(setup move)" in warn
    for me in ({"cursed": True}, {"substitute": True}, {"ability": "Magic Guard"}):
        row, warns = _foe_row(bmon(3, moves=(93, 1), types=["Ghost"]), bmon(1, **me), rules=rules)
        assert warns == [] and row["works"] is (me == {"ability": "Magic Guard"}), me
    spent = _pp(bmon(3, moves=(93, 1), types=["Ghost"]), 0, 5)
    assert _foe_row(spent, rules=rules)[1] == []


def test_a_foes_pursuit_shows_its_doubled_numbers_on_our_switch():
    row, (warn,) = _foe_row(bmon(3, moves=(96,)))
    assert row["maxPct"] == 80 and row["if_you_switch"] == {"minPct": 136, "maxPct": 160, "critMaxPct": 240}
    assert "136.0-160.0%" in warn and "can KO it at 40/40 HP" in warn
    row, (warn,) = _foe_row(bmon(3, moves=(96,), ability="Weirdness"))         # not modelled: the bound, doubled too
    assert row["if_you_switch"]["could_be_up_to"] == 320 and "-320.0%" in warn
    assert "if_you_switch" in compact_row(row)

    class Boom(FakeCalc):
        def calc(self, *a, **k):
            raise CalcError("boom")
    row, (warn,) = _foe_row(bmon(3, moves=(96,)), calc=Boom())
    assert row["if_you_switch"] == {"error": "boom"} and "damage unknown" in warn and "None" not in warn


class NoEffect(FakeCalc):
    def calc(self, *a, **k):
        return {**super().calc(*a, **k), "minPct": 0, "maxPct": 0, "noEffect": "immune"}


@pytest.mark.parametrize("pps, kw, last, there", [
    ((None, 5), {}, None, True), ((0, 5), {}, None, False),
    ((5, 5), {"item": "Choice Band"}, "tackle", False), ((5, 5), {"item": "Choice Band"}, "pursuit", True),
    ((5, 5), {"lock_confuse_turns": 2}, "tackle", False), ((5, 5), {"recharge": True}, "tackle", False)])
def test_a_pursuit_the_foe_cannot_pick_says_nothing_of_our_switch(pps, kw, last, there):
    foe = lambda: _pp(bmon(3, moves=(96, 1), **kw), *pps)      # noqa: E731
    row, warns = _foe_row(foe(), last=last)
    assert ("if_you_switch" in row, len(warns)) == (there, int(there))
    row, warns = _foe_row(foe(), last=last, calc=NoEffect())
    assert "if_you_switch" not in row and warns == []


def test_real_calc_doubles_pursuit_once():
    svc = CalcService()
    try:
        row, _ = _foe_row(bmon(3, moves=(96,)), calc=svc)
        assert 1.7 < row["if_you_switch"]["maxPct"] / row["maxPct"] < 2.1
    finally:
        svc.close()


def test_switch_ins_rows_do_not_speak_of_leaving_again():
    from pipeline.battle.preview import switch_ins
    st, m = state(bmon(1), bmon(3, moves=(96,))), NS(species=1, level=20, hp=40, max_hp=40, moves=[1], pp=[10], status=0,
        ability_slot=0, stats={"atk": 40, "def": 40, "spe": 50, "spa": 40, "spd": 40}, held_item=0, personality=5, nature=0,
        ivs={k: 31 for k in ("hp", *STAT_KEYS)}, evs={}, nickname="Gull", friendship=70)
    (row,) = switch_ins(st, T, FakeCalc(), [(1, m)], R9, Conditions())
    assert row["theirs"][0]["maxPct"] == 80 and "if_you_switch" not in row["theirs"][0], row
    assert "switches out" not in row.get("warning", "")


def test_a_ghosts_curse_is_not_kept_as_setup_when_learning_a_move():
    for types, setup in ((["Ghost"], False), (["Normal"], True)):
        skip = move_learn_packet(bmon(3, moves=(93, 1), types=types), 9, T, R9)["options"][-1]
        assert (skip["keeps"]["setup"], skip["keeps"]["status"]) == (setup, not setup), types


@pytest.mark.parametrize("allowed", [True, False, None])     # None: the profile does not say
def test_move_learn_packet_marks_an_hm_row_only_when_the_game_refuses(monkeypatch, tmp_path, allowed):
    """Item table: HM01 teaches Ember (2), TM01 teaches Tackle (1). `not_possible` sits on the HM row alone."""
    (tmp_path / "extracted").mkdir()
    items = tmp_path / "extracted" / "items.json"
    items.write_text(json.dumps({"1": {"name": "Hm01", "tm_move": 2}, "2": {"name": "Tm01", "tm_move": 1}}))
    monkeypatch.setattr(paths, "rom_dir", lambda rom_id: tmp_path)
    mech = {} if allowed is None else {"can_forget_hm": allowed}
    monkeypatch.setattr(T, "profile", NS(rom_id="x", mechanics=mech, symbols={}))

    def marked(moves, new):
        pk = move_learn_packet(bmon(1, moves=moves), new, T, R9)
        assert [o["option"] for o in pk["options"]] == [f"forget slot {i}" for i in range(len(moves))] + ["skip"]
        return {o["option"]: o["not_possible"] for o in pk["options"] if "not_possible" in o}

    got = marked((1, 2, 7, 4), 8)
    assert list(got) == (["forget slot 1"] if allowed is False else []) and all("HM" in why for why in got.values())
    assert marked((1, 7, 4, 8), 2) == {}          # the HM move is the new one: every row is open
    assert marked((1, 7, 4, 6), 8) == {}          # a party member with no HM
    items.write_text(json.dumps({"2": {"name": "Tm01", "tm_move": 1}}))
    assert marked((1, 2, 7, 4), 8) == {}          # an item table without HMs


# -- a switch that a trap stops, Last Resort -------------------------------------------------------------------------
MOVES.update({190: Move(190, "U-turn", 7, PHYS, 70, 100, 20, effect_name="EFFECT_HIT_ESCAPE"),
              191: Move(191, "Last Resort", NORMAL, PHYS, 140, 100, 5, effect_name="EFFECT_LAST_RESORT"),
              192: Move(192, "Rest", 14, STAT, 0, 0, 10, effect_name="EFFECT_REST", flags={"healing"})})


def test_a_trapped_pokemon_is_told_it_cannot_switch_and_its_u_turn_stays():
    def out(foe="Keen Eye", bench=((1, None),), field=None, **vol):
        return battle_preview(state(bmon(3, moves=(190,), **vol), bmon(1, ability=foe), field), T, FakeCalc(), bench=list(bench))
    for q in (out(cant_escape=True), out("Shadow Tag"), out(field=fld(fairy_lock=True))):
        assert q["switch_blocked"] and any("cannot switch out" in w for w in q["warnings"])
        assert "blocked" not in q["mine"][0] and q["mine"][0]["maxPct"] > 0
    for q in (out(), out("Shadow Tag", bench=())):                       # nobody to switch to: nothing to say
        assert not {"switch_blocked", "switch_unknown"} & set(q) and not any("switch out" in w for w in q["warnings"])
    assert "unread" in out("")["switch_unknown"]


@pytest.mark.parametrize("used, fails", [(0, "Tackle, U-turn"), (0b001, "U-turn"), (0b101, "U-turn"), (0b011, None), (None, None)])
@pytest.mark.parametrize("side", ["mine", "theirs"])
def test_last_resort_fails_until_the_others_were_used(side, used, fails):
    vol = {} if used is None else {"used_moves": used}
    a, b = bmon(3, moves=(1, 190, 191), **vol), bmon(3)
    row = battle_preview(state(*((a, b) if side == "mine" else (b, a))), T, FakeCalc())[side][2]
    assert ("may_fail" in row) == (used is None) and (row["maxPct"] > 0) == (fails is None)
    assert row.get("fails") is None if fails is None else row["fails"].endswith(f"not yet {fails}")


def test_last_resort_alone_fails_and_an_unconfirmed_status2_never_names_moves():
    row = battle_preview(state(bmon(3, moves=(191,), used_moves=0), bmon(3)), T, FakeCalc())["mine"][0]
    assert row["fails"] == "its user knows no other move"

    class Inferred(type(T)):
        profile = NS(symbols={"gBattleMons": NS(evidence=["inferred status2 (zero at discovery)"])}, mechanics={})
    row = battle_preview(state(bmon(3, moves=(1, 191), used_moves=0), bmon(3)), Inferred(), FakeCalc())["mine"][1]
    assert "fails" not in row and "not known" in row["may_fail"]


def test_heal_block_stops_a_rest_row():
    row = battle_preview(state(bmon(3, moves=(192,), hp=20, heal_block=True), bmon(1)), T, FakeCalc())["mine"][0]
    assert "Heal Block" in row["blocked"]


def test_the_trap_warning_names_only_a_known_move_that_still_switches():
    def line(*moves, pp=10):
        me = bmon(3, moves=moves, cant_escape=True)
        me.moves[-1]["pp"] = pp
        return next(w for w in battle_preview(state(me, bmon(1)), T, FakeCalc(), bench=[(1, None)])["warnings"] if "switch out" in w)
    assert "U-turn" in line(1, 190)
    assert "does not stop" not in line(1) and "does not stop" not in line(1, 190, pp=0)


@pytest.mark.parametrize("item", ["Iron Ball", "Air Balloon"])
@pytest.mark.parametrize("name, kind", [("Acrobatics", FLYING), ("Knock Off", 18)])
def test_an_embargoed_item_is_still_held_for_acrobatics_and_knock_off(item, name, kind):
    """Both read gBattleMons[].item, not the hold effect (hns battle_util.c:6421, :6619; 1.9.3 :8949, :9149): Embargo
    changes neither."""
    MOVES[902] = Move(902, name, kind, PHYS, 60, 100, 20, effect_name="EFFECT_" + name.upper().replace(" ", "_"))
    svc = CalcService(gen=9)

    def top(**vol):
        a, b = (bmon(1, moves=(902,), item=item, **vol) for _ in range(2))
        return battle_preview(state(a, b), T, svc)["mine"][0]["maxPct"]
    assert top(embargo=True) == top() > 0


# -- a foe whose battle stats are below what its IVs give (a script filled them before the IVs were rolled) -------
def _ram_foe(evs=None, ivs=31, **stats):
    """A level 50 Combusken whose RAM stats are those of EV `evs` and IV `ivs`, then `stats`."""
    foe = bmon(2, level=50)
    real = calc_stats(SPECIES[2].base, 50, {k: ivs for k in STAT_KEYS}, {**dict.fromkeys(STAT_KEYS, 0), **(evs or {})},
                      "Hardy")
    real.update(stats)
    foe.max_hp = foe.hp = real.pop("hp")
    foe.stats = real
    return foe


def test_a_foe_below_its_ivs_is_calculated_from_its_battle_stats():
    foe = _ram_foe(ivs=0)
    calc = FakeCalc()
    p = battle_preview(state(bmon(1), foe), T, calc, rules=R9)
    spec = next(a for a, d, m, f in calc.calls if a["overrides"]["baseStats"]["atk"] == SPECIES[2].base["atk"])
    got = calc_stats(SPECIES[2].base, 50, spec["ivs"], spec["evs"], spec["nature"])
    assert got == {**foe.stats, "hp": foe.max_hp}
    assert "below what its IVs give" in p["stats_note"] and "atk" in p["stats_note"]
    assert foe.ivs["atk"] == 31                                   # the state's own IVs are left alone


def test_stat_ivs_leaves_evs_to_infer_evs_and_never_fails_on_stats_it_cannot_explain():
    from pipeline.battle.preview import stat_ivs
    assert stat_ivs(_ram_foe(), T) == (None, None)
    trained = _ram_foe(evs={"atk": 252, "spe": 252})
    assert stat_ivs(trained, T) == (None, None) and infer_evs(trained, T)[0]["atk"] > 0
    ivs, note = stat_ivs(_ram_foe(evs={"spe": 252}, ivs=31, atk=calc_stats(SPECIES[2].base, 50, dict.fromkeys(STAT_KEYS, 4),
                                                                          dict.fromkeys(STAT_KEYS, 0), "Hardy")["atk"]), T)
    assert ivs["atk"] <= 4 and ivs["spe"] == 31 and "atk" in note and "spe" not in note
    for odd in (_ram_foe(atk=1), replace(_ram_foe(), level=80)):        # hand-edited, a level that does not match
        before = stat_ivs(odd, T)
        assert before[0] is None or all(0 <= v <= 31 for v in before[0].values())
        assert battle_preview(state(bmon(1), odd), T, FakeCalc(), rules=R9)["stats_note"]
    assert stat_ivs(replace(_ram_foe(ivs=0), ivs={}), T) == (None, None)        # IVs unread


# -- a one-hit KO at the current HP -----------------------------------------------------------
def _ko_warns(me, foe, **kw):
    return [w for w in battle_preview(state(me, foe), T, FakeCalc(), rules=R9, **kw)["warnings"] if " can KO " in w]


@pytest.mark.parametrize("hp, want", [      # FakeCalc's Tackle on 40 max HP: 32 at most, 48 with a critical hit
    (32, ["the foe's Tackle can KO your Torchic in one hit at 32/40 HP"]),
    (33, ["a critical hit from the foe's Tackle can KO your Torchic at 33/40 HP"]),
    (40, ["a critical hit from the foe's Tackle can KO your Torchic at 40/40 HP"])])
def test_a_foe_hit_that_can_ko_at_the_current_hp_is_warned(hp, want):
    assert _ko_warns(bmon(1, hp=hp), bmon(2, moves=(1,))) == want


def test_no_ko_warning_when_no_foe_move_can():
    assert _ko_warns(bmon(1), bmon(2, moves=(7,))) == []                                   # only a setup move
    assert _ko_warns(bmon(1, hp=33, ability="Shell Armor"), bmon(2, moves=(1,))) == []     # never a critical hit
    assert _ko_warns(bmon(1, hp=33, ability="Shell Armor"), bmon(2, moves=(1,), ability="Mold Breaker")) != []
    assert _ko_warns(bmon(1, hp=32, ability="Shell Armor"), bmon(2, moves=(1,))) != []     # the plain hit still can
    s = state(bmon(1, hp=33), bmon(2, moves=(1,)))
    s.conditions = Conditions()
    s.conditions.side["you"]["lucky_chant"] = Entry(turns=3)
    assert not [w for w in battle_preview(s, T, FakeCalc(), rules=R9)["warnings"] if " can KO " in w]


def test_an_unmodelled_abilitys_bound_alone_is_warned_once():
    (crit, bound) = _ko_warns(bmon(1, hp=33), bmon(2, moves=(1,), ability="Madeup"))
    assert crit.startswith("a critical hit from") and "if its ability Madeup boosts it" in bound
    assert _ko_warns(bmon(1, hp=20), bmon(2, moves=(1,), ability="Madeup")) == [
        "the foe's Tackle can KO your Torchic in one hit at 20/40 HP"]


# -- Roost: the foe's moves after it ----------------------------------------------------------
ROOSTS = {82: Move(82, "Roost", FLYING, STAT, 0, 0, 10, effect_name="EFFECT_ROOST", target=16),
          83: Move(83, "Rock Slide", 6, PHYS, 75, 90, 10, effect_name="EFFECT_HIT"),
          84: Move(84, "Thunderbolt", ELEC, SPEC, 90, 100, 10, effect_name="EFFECT_HIT"),
          85: Move(85, "Ice Beam", 16, SPEC, 90, 100, 10, effect_name="EFFECT_HIT")}


class ChartCalc(FakeCalc):
    """FakeCalc at a tenth of its damage, by the type chart."""
    def calc(self, a, d, m, field=None):
        r = super().calc(a, d, m, field)
        k = math.prod(_chart()[m["overrides"]["type"]].get(t, 1) for t in d["overrides"]["types"]) / 10
        return {**r, "minPct": r["minPct"] * k, "maxPct": r["maxPct"] * k}


def _roost(monkeypatch, types=("Flying",), spe=90, hp=10, foe_moves=(8, 83, 84, 85), calc=None):
    for i, m in ROOSTS.items():
        monkeypatch.setitem(MOVES, i, m)
    p = battle_preview(state(bmon(3, moves=(82,), types=list(types), spe=spe, hp=hp, ability=""),
                             bmon(2, moves=foe_moves, spe=50)), T, calc or ChartCalc(), rules=R9)
    now = {r["move"]: r["maxPct"] for r in p["theirs"]}
    return p, now, {r["move"]: r["maxPct"] for r in p["mine"][0].get("hits_after", [])}


@pytest.mark.parametrize("types, stays", [(("Flying",), 1), (("Water", "Flying"), 2)])
def test_roost_shows_the_foes_hits_on_the_types_left(monkeypatch, types, stays):
    _, now, after = _roost(monkeypatch, types)
    assert now["Earthquake"] == 0 and after["Earthquake"] == pytest.approx(20)        # the ground reaches it
    for move in ("Rock Slide", "Thunderbolt", "Ice Beam"):                           # Flying's weakness is gone
        assert after[move] == pytest.approx(now[move] / 2), move
    assert after["Thunderbolt"] == pytest.approx(18 * stays)                         # Water's own stays; pure Flying is Normal


def test_roost_has_no_hits_after_when_the_foe_moves_first_or_it_fails(monkeypatch):
    for kw in ({"spe": 10}, {"hp": 40}, {"types": ("Water",)}):
        p, _, after = _roost(monkeypatch, **kw)
        assert after == {} and not any("Roost" in w for w in p["warnings"]), kw


def test_roost_warns_of_a_hit_that_can_ko_it_on_the_ground(monkeypatch):
    class Big(ChartCalc):
        def calc(self, a, d, m, field=None):
            r = super().calc(a, d, m, field)
            return {**r, "minPct": r["minPct"] * 4, "maxPct": r["maxPct"] * 4}
    p, _, _ = _roost(monkeypatch, foe_moves=(8,), calc=Big())      # Earthquake 80% of 40 = 32 HP, over the healed 30
    assert [w for w in p["warnings"] if "can KO" in w] == [
        "after your Fakemon's Roost, not Flying until the turn ends, the foe's Earthquake can KO it at 30/40 HP"]


def test_each_foe_ko_is_warned_once_and_a_delayed_hit_names_its_turn():
    def ko(moves, hp, **kw):
        p = battle_preview(state(bmon(1, hp=hp), bmon(3, moves=moves, ability="")), T, BoostCalc(), rules=R9, **kw)
        return [w for w in p["warnings"] if "can KO" in w]
    plain, setup = "the foe's Tackle can KO your Torchic in one hit at 30/40 HP", "after Dragon Dance (setup move), the foe's Tackle can KO Torchic"
    assert ko((19, 1), 30, bench=[]) == [plain]                    # the boost adds nothing
    assert ko((19, 1), 30) == [plain, setup]                       # matchup drops the plain line itself
    crit, added = ko((19, 1), 40, bench=[])                        # a crit KO, which the boost makes a plain one
    assert crit.startswith("a critical hit from") and added == setup
    (one,) = ko((5,), 1, bench=[])                                 # Quick Attack: its priority line says it
    assert "goes first and can KO" in one
    for turns, when in ((1, "this turn"), (2, "the next turn"), (3, "the turn after next")):
        st = state(bmon(1), bmon(3, moves=(1,)))
        st.conditions = Conditions()
        st.conditions.side["you"]["future_sight"] = Entry(turns=turns, move="Future Sight", by="gone")
        (w,) = [w for w in battle_preview(st, T, FakeCalc(), rules=R9)["warnings"] if "Future Sight" in w]
        assert f"lands at the end of {when}, after the moves" in w
