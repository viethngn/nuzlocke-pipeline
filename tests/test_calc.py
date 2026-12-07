import json
import shutil
from pathlib import Path

import pytest

from pipeline.calc.service import CalcError, CalcService

CALC_DIR = Path(__file__).resolve().parent.parent / "pipeline" / "calc"
FIXTURE = Path(__file__).parent / "fixtures" / "calc_parity.json"

pytestmark = pytest.mark.skipif(
    shutil.which("node") is None or not (CALC_DIR / "node_modules").is_dir(),
    reason="node or pipeline/calc/node_modules missing (npm ci --prefix pipeline/calc)",
)

CASES = json.loads(FIXTURE.read_text())["cases"]

GARCHOMP = {"species": "Garchomp", "level": 100, "ability": "Rough Skin", "nature": "Jolly", "evs": {"atk": 252}}
HEATRAN = {"species": "Heatran", "level": 100, "ability": "Flash Fire", "nature": "Hardy", "evs": {"hp": 252}}


@pytest.fixture(scope="module")
def svc():
    s = CalcService()
    yield s
    s.close()


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_known_calc(svc, case):
    if case["minPct"] is None or case["maxPct"] is None:
        pytest.skip("parity values not filled yet")
    r = svc.calc(case["attacker"], case["defender"], case["move"])
    assert r["minPct"] == pytest.approx(case["minPct"], abs=0.05)
    assert r["maxPct"] == pytest.approx(case["maxPct"], abs=0.05)
    if "min" in case:
        assert r["min"] == case["min"]
    if "max" in case:
        assert r["max"] == case["max"]


def test_basic_shape(svc):
    r = svc.calc(GARCHOMP, HEATRAN, {"name": "Earthquake"})
    assert len(r["damage"]) == 16
    assert r["min"] <= r["max"]
    assert 0 < r["minPct"] <= r["maxPct"]


def test_conditions_field_options(svc):
    """Task 8: Gravity grounds a Flying target (Earthquake lands), Charge doubles Electric, Magic Room is accepted."""
    flier = {"species": "Corviknight", "level": 100, "ability": "Pressure", "nature": "Hardy"}
    eq = {"name": "Earthquake"}
    assert svc.calc(GARCHOMP, flier, eq)["noEffect"] == "type immunity: Ground does not affect Flying/Steel"
    assert svc.calc(GARCHOMP, flier, eq, {"gravity": True})["max"] > 0
    zap = {"species": "Raichu", "level": 100, "ability": "Static", "nature": "Hardy"}
    bolt = {"name": "Thunderbolt"}
    base = svc.calc(zap, HEATRAN, bolt)["max"]
    charged = svc.calc(zap, HEATRAN, bolt, {"attackerSide": {"charge": True}})["max"]
    assert 1.9 <= charged / base <= 2.1
    assert svc.calc(zap, HEATRAN, bolt, {"magicRoom": True, "wonderRoom": True,
                                         "defenderSide": {"spikes": 2, "stealth_rock": True}})["max"] > 0


def test_overrides_change_damage(svc):
    base = svc.calc(GARCHOMP, HEATRAN, {"name": "Earthquake"})
    boosted = svc.calc(GARCHOMP, HEATRAN, {"name": "Earthquake", "overrides": {"basePower": 200}})
    assert boosted["max"] > base["max"]


def test_stab_applied(svc):
    # Garchomp is Dragon/Ground; override types to include vs exclude Ground (the move's type).
    with_stab = svc.calc({**GARCHOMP, "overrides": {"types": ["Ground"]}}, HEATRAN, {"name": "Earthquake"})
    no_stab = svc.calc({**GARCHOMP, "overrides": {"types": ["Normal"]}}, HEATRAN, {"name": "Earthquake"})
    assert 1.45 <= with_stab["max"] / no_stab["max"] <= 1.55


def test_a_move_that_does_nothing_is_a_zero_row_with_the_reason(svc):
    wooper = {"species": "Wooper", "level": 10}
    immune = svc.calc(wooper, {"species": "Hoothoot", "level": 10}, {"name": "Mud-Slap"})
    assert (immune["minPct"], immune["maxPct"]) == (0, 0) and "error" not in immune
    assert immune["noEffect"] == "type immunity: Ground does not affect Normal/Flying"
    absorb = svc.calc(wooper, {"species": "Poliwag", "level": 10, "ability": "Water Absorb"}, {"name": "Water Gun"})
    assert (absorb["minPct"], absorb["maxPct"]) == (0, 0) and absorb["noEffect"] == "ability: Water Absorb"
    assert "noEffect" not in svc.calc(GARCHOMP, HEATRAN, {"name": "Earthquake"})


def test_bad_species_error(svc):
    with pytest.raises(CalcError):
        svc.calc({"species": "Notamon", "level": 50}, HEATRAN, {"name": "Earthquake"})
    assert svc.calc(GARCHOMP, HEATRAN, {"name": "Earthquake"})["max"] > 0


def test_restarts_after_death(svc):
    svc.calc(GARCHOMP, HEATRAN, {"name": "Earthquake"})
    svc._proc.kill()
    svc._proc.wait()
    assert svc.calc(GARCHOMP, HEATRAN, {"name": "Earthquake"})["max"] > 0


SUICUNE = {"species": "Suicune", "level": 50, "ability": "Pressure", "nature": "Modest"}
def test_field_weather_and_screens_reach_calc(svc):
    water, fire = {"name": "Surf"}, {"name": "Flamethrower"}
    base = svc.calc(SUICUNE, HEATRAN, water)["max"]
    rain = svc.calc(SUICUNE, HEATRAN, water, {"weather": "rain"})["max"]
    assert 1.45 <= rain / base <= 1.55
    fbase = svc.calc(HEATRAN, SUICUNE, fire)["max"]
    frain = svc.calc(HEATRAN, SUICUNE, fire, {"weather": "rain"})["max"]
    assert 0.45 <= frain / fbase <= 0.55
    # Reflect on the defender's side halves physical damage; on the attacker's side it does nothing
    eq = {"name": "Earthquake"}
    plain = svc.calc(GARCHOMP, HEATRAN, eq)["max"]
    assert svc.calc(GARCHOMP, HEATRAN, eq, {"defenderSide": {"reflect": True}})["max"] < plain * 0.6
    assert svc.calc(GARCHOMP, HEATRAN, eq, {"attackerSide": {"reflect": True}})["max"] == plain


def test_type_chart_patch():
    s = CalcService(type_chart={"Normal": {"Ghost": 1}})
    try:
        r = s.calc({"species": "Snorlax", "level": 50}, {"species": "Gengar", "level": 50},
                   {"name": "Tackle"})
        assert r["max"] > 0
    finally:
        s.close()


def test_is_crit_raises_damage(svc):
    base = svc.calc(GARCHOMP, HEATRAN, {"name": "Earthquake"})["max"]
    crit = svc.calc(GARCHOMP, HEATRAN, {"name": "Earthquake", "isCrit": True})["max"]
    assert 1.4 <= crit / base <= 1.6


def test_multi_hit_moves_sum_every_hit(svc):
    """Double Kick (2 hits): min/max cover both hits, like the calc's desc; a fixed count has no `hits`."""
    machop = {"species": "Machop", "level": 20, "nature": "Hardy"}
    zig = {"species": "Zigzagoon", "level": 20, "nature": "Hardy"}
    dk = svc.calc(machop, zig, {"name": "Double Kick"})
    assert f"{dk['minPct']} - {dk['maxPct']}%" in dk["desc"] and dk["minPct"] > 100, dk
    assert len(dk["damage"]) == 16 and dk["damage"][0] == dk["min"] and dk["damage"][-1] == dk["max"]
    assert "hits" not in dk


def test_a_rolled_hit_count_shows_fewest_hits_min_and_most_hits_max(svc):
    """Audit A2: a 2-5-hit move was shown at the calc's default 3 hits; the game can roll 5. min is 2 hits at the
    lowest roll, max (and the KO text) 5 hits at the highest; Skill Link 5-5, Loaded Dice 4-5."""
    foe = {"species": "Snorlax", "level": 50, "nature": "Hardy"}
    base = {"species": "Cloyster", "level": 50, "nature": "Hardy"}
    plain = svc.calc({**base, "ability": "Shell Armor"}, foe, {"name": "Icicle Spear"})
    five = svc.calc({**base, "ability": "Skill Link"}, foe, {"name": "Icicle Spear"})
    dice = svc.calc({**base, "ability": "Shell Armor", "item": "Loaded Dice"}, foe, {"name": "Icicle Spear"})
    assert plain["hits"] == [2, 5] and five["hits"] == [5, 5] and dice["hits"] == [4, 5]
    assert plain["max"] == five["max"] == dice["max"], (plain, five, dice)
    assert abs(plain["min"] / five["min"] - 2 / 5) < 0.05 and abs(dice["min"] / five["min"] - 4 / 5) < 0.05
    assert plain["koChance"]["text"].startswith(f"{five['koChance']['text']} at 5 hits; "), (plain, five)
    # the auditor's case: Bullet Seed's max is 5 hits, not 3
    lud = {"species": "Ludicolo", "level": 20, "nature": "Hardy"}
    zig25 = {"species": "Zigzagoon", "level": 25, "nature": "Hardy"}
    seed = svc.calc(lud, zig25, {"name": "Bullet Seed"})
    assert seed["hits"] == [2, 5]
    assert seed["max"] == svc.calc({**lud, "ability": "Skill Link"}, zig25, {"name": "Bullet Seed"})["max"]
    # a fixed-count move is untouched by Loaded Dice
    dk = {"species": "Machop", "level": 20, "nature": "Hardy"}
    zig = {"species": "Zigzagoon", "level": 20, "nature": "Hardy"}
    assert svc.calc({**dk, "item": "Loaded Dice"}, zig, {"name": "Double Kick"})["max"] == \
        svc.calc(dk, zig, {"name": "Double Kick"})["max"]


def test_a_rolled_hit_count_weights_the_ko_chance_by_the_hit_odds(svc):
    """Audit r3 #10: the KO chance of a 2-5-hit move is weighted by the game's odds (2, 3: 35%; 4, 5: 15%), not
    taken at 5 hits; maxPct stays at the most hits. 10-13 per hit on 40 HP: 3 hits never KO, 4 always do."""
    att = {"species": "Hariyama", "level": 22, "nature": "Hardy", "ability": "Thick Fat"}
    foe = {"species": "Pikachu", "level": 20, "nature": "Hardy", "curHP": 40}
    arm = {"name": "Arm Thrust"}
    r = svc.calc(att, foe, arm)
    assert (r["min"], r["max"]) == (20, 65), r
    assert r["koChance"]["chance"] == pytest.approx(0.3)
    assert r["koChance"]["text"] == "OHKO on 4 or 5 hits (30%)"
    linked = svc.calc({**att, "ability": "Skill Link"}, foe, arm)
    assert linked["koChance"]["chance"] == 1 and linked["max"] == r["max"]
    assert svc.calc({**att, "item": "Loaded Dice"}, foe, arm)["koChance"]["chance"] == 1
    # a partial count: 3 hits (30-39) KO 36 HP on some rolls only, so its share is under its 35%
    part = svc.calc(att, {**foe, "curHP": 36}, arm)["koChance"]
    assert part["text"].startswith("OHKO on 3, 4 or 5 hits (") and 0.3 < part["chance"] < 0.65, part
    # a crit row: 15-19 per hit, so 2 hits never KO 40 HP and 3 always do
    crit = svc.calc(att, foe, {**arm, "isCrit": True})
    assert crit["koChance"]["text"] == "OHKO on 3, 4 or 5 hits (65%)" and crit["max"] > r["max"]


def test_a_rolled_hit_count_2hko_names_the_fewest_hits_case_too(svc):
    """Review r3 task 11: a 2HKO-or-slower text at the most hits read like Skill Link's; at 2 hits a turn it is far
    slower. The text names both ends and the chance and n are the fewest-hits ones; the numbers stay as they were."""
    att = {"species": "Hariyama", "level": 22, "nature": "Hardy", "ability": "Thick Fat"}
    lax = {"species": "Snorlax", "level": 30, "nature": "Hardy"}
    r = svc.calc(att, lax, {"name": "Arm Thrust"})
    assert r["koChance"]["text"] == "guaranteed 3HKO at 5 hits; possible 6HKO at 2 hits", r
    assert r["koChance"]["n"] == 6 and (r["min"], r["max"]) == (24, 70)
    assert svc.calc({**att, "ability": "Skill Link"}, lax, {"name": "Arm Thrust"})["koChance"]["text"] == \
        "guaranteed 3HKO"


def test_switch_in_boosts_already_in_the_ram_stages_are_not_added_again(svc):
    """Download and Wind Rider raise a stat stage in the game (battle_util.c); the stages we send from RAM already
    hold it, so the calc gives exactly the damage of those stages, on either side. Intimidate stays a no-op."""
    foe = {"species": "Geodude", "level": 30, "nature": "Hardy"}  # SpD <= Def: the calc's Download picks SpA
    pory = {"species": "Porygon", "level": 30, "nature": "Hardy", "boosts": {"spa": 1}}
    plain = svc.calc({**pory, "ability": "Trace"}, foe, {"name": "Psybeam"})["max"]
    assert svc.calc({**pory, "ability": "Download"}, foe, {"name": "Psybeam"})["max"] == plain
    assert plain > svc.calc({**pory, "ability": "Trace", "boosts": {}}, foe, {"name": "Psybeam"})["max"]
    shif = {"species": "Shiftry", "level": 30, "nature": "Hardy", "boosts": {"atk": 1}}
    tw = {"attackerSide": {"tailwind": True}}
    assert svc.calc({**shif, "ability": "Wind Rider"}, foe, {"name": "Razor Leaf"}, tw)["max"] == \
        svc.calc({**shif, "ability": "Early Bird"}, foe, {"name": "Razor Leaf"}, tw)["max"]
    # defender side: Foul Play uses the Wind Rider defender's own Attack and stages, under its Tailwind
    sneasel = {"species": "Sneasel", "level": 30, "nature": "Hardy"}
    dtw = {"defenderSide": {"tailwind": True}}
    assert svc.calc(sneasel, {**shif, "ability": "Wind Rider"}, {"name": "Foul Play"}, dtw)["max"] == \
        svc.calc(sneasel, {**shif, "ability": "Early Bird"}, {"name": "Foul Play"}, dtw)["max"]
    # Wind Rider keeps its wind-move immunity
    assert svc.calc(sneasel, {**shif, "ability": "Early Bird"}, {"name": "Gust"}, dtw)["max"] > 0
    assert svc.calc(sneasel, {**shif, "ability": "Wind Rider"}, {"name": "Gust"}, dtw)["noEffect"] == "ability: Wind Rider"
    # an Intimidate foe does not lower the attacker again: the RAM stages are used as sent
    mach = {"species": "Machop", "level": 30, "nature": "Hardy", "boosts": {"atk": -1}}
    gyara = {"species": "Gyarados", "level": 30, "nature": "Hardy"}
    assert svc.calc(mach, {**gyara, "ability": "Intimidate"}, {"name": "Karate Chop"})["max"] == \
        svc.calc(mach, {**gyara, "ability": "Moxie"}, {"name": "Karate Chop"})["max"]


def test_calc_spread_in_doubles(svc):
    eq = {"name": "Earthquake"}
    single = svc.calc(GARCHOMP, HEATRAN, eq)["maxPct"]
    double = svc.calc(GARCHOMP, HEATRAN, eq, {"gameType": "Doubles"})["maxPct"]
    assert double == pytest.approx(0.75 * single, abs=1)


def test_calc_target_override_pins_spread(svc):
    """The doubles preview decides spread from the ROM's target bits, so the calc's own move target is
    overridden: "normal" is full damage in Doubles, "allAdjacentFoes" is x0.75 for a single-target move."""
    dbl = {"gameType": "Doubles"}
    single = svc.calc(GARCHOMP, HEATRAN, {"name": "Earthquake"})["maxPct"]
    pinned = svc.calc(GARCHOMP, HEATRAN, {"name": "Earthquake", "overrides": {"target": "normal"}}, dbl)["maxPct"]
    assert pinned == single
    tackle = svc.calc(GARCHOMP, HEATRAN, {"name": "Tackle"}, dbl)["maxPct"]
    spread = svc.calc(GARCHOMP, HEATRAN, {"name": "Tackle", "overrides": {"target": "allAdjacentFoes"}},
                      dbl)["maxPct"]
    assert spread == pytest.approx(0.75 * tackle, abs=1)


def test_calc_reflect_two_thirds_in_doubles(svc):
    """expansion 1.9.3 GetScreensModifier: 0.667 in a double battle, 0.5 in a single."""
    eq = {"name": "Earthquake", "overrides": {"target": "normal"}}
    bare = svc.calc(GARCHOMP, HEATRAN, eq, {"gameType": "Doubles"})["maxPct"]
    refl = svc.calc(GARCHOMP, HEATRAN, eq, {"gameType": "Doubles", "defenderSide": {"reflect": True}})["maxPct"]
    assert refl == pytest.approx(bare * 2732 / 4096, abs=1)


def test_ko_text_past_nine_hits_is_worked_out_from_the_rolls(svc):
    """Live item 90: the calc library writes no KO text past 9 hits; the service works it out from the rolls and
    the target's current HP. All sixteen rolls equal: one value and a guaranteed NHKO."""
    chingling = {"species": "Chingling", "level": 6}                       # 23 HP
    burned = svc.calc({"species": "Shroomish", "level": 2, "status": "brn"}, chingling, {"name": "Tackle"})
    assert set(burned["damage"]) == {1} and burned["minPct"] == burned["maxPct"] == 4.3
    assert burned["koChance"]["text"] == "guaranteed 23HKO"
    ranged = svc.calc({"species": "Magikarp", "level": 1}, chingling, {"name": "Tackle"})
    assert (ranged["min"], ranged["max"]) == (1, 2)
    assert ranged["koChance"]["text"] == "possible 12HKO (guaranteed 23HKO)"
    hurt = svc.calc({"species": "Magikarp", "level": 1}, {**chingling, "curHP": 21}, {"name": "Tackle"})
    assert hurt["koChance"]["text"] == "possible 11HKO (guaranteed 21HKO)"


def test_recoil_in_hp_of_the_attacker(svc):
    """Task 5: [min, max] HP the attacker loses to its own hit; [0, 0] for a plain move or with Rock Head."""
    r = svc.calc(GARCHOMP, HEATRAN, {"name": "Double-Edge"})
    assert 0 < r["recoil"][0] <= r["recoil"][1] == max(1, r["max"] * 33 // 100)
    assert svc.calc(GARCHOMP, HEATRAN, {"name": "Earthquake"})["recoil"] == [0, 0]
    rock = {**GARCHOMP, "ability": "Rock Head"}
    assert svc.calc(rock, HEATRAN, {"name": "Double-Edge"})["recoil"] == [0, 0]
    orb = svc.calc({**GARCHOMP, "item": "Life Orb"}, HEATRAN, {"name": "Earthquake"})
    assert orb["recoil"][0] == orb["recoil"][1] > 0


def test_confusion_self_hit_is_typeless_so_a_ghost_takes_it(svc):
    from pipeline.battle.preview import _CONFUSION_HIT
    gengar = {"species": "Gengar", "level": 50, "nature": "Hardy"}
    assert svc.calc(gengar, gengar, _CONFUSION_HIT)["max"] > 0


def test_confusion_self_hit_skips_our_own_defensive_ability_and_item(svc):
    from types import SimpleNamespace as NS
    from pipeline.battle.mechanics import rules_for
    from pipeline.battle.preview import confusion_self_hit
    r9 = rules_for({"gen": 9})
    shedinja = {"species": "Shedinja", "level": 50, "nature": "Hardy", "ability": "Wonder Guard"}
    assert confusion_self_hit(shedinja, NS(max_hp=1), svc, r9)["maxPct"] > 0
    mon = {"species": "Dusclops", "level": 50, "nature": "Hardy", "ability": "Frisk"}
    plain = confusion_self_hit(mon, NS(max_hp=100), svc, r9)
    for guard in ({"ability": "Fluffy"}, {"ability": "Fur Coat"}, {"item": "Eviolite"}):
        assert confusion_self_hit({**mon, **guard}, NS(max_hp=100), svc, r9) == plain


def test_a_one_hit_move_returns_its_16_rolls_a_multi_hit_move_none(svc):
    eq = svc.calc(GARCHOMP, HEATRAN, {"name": "Earthquake"})
    assert eq["rolls"] == eq["damage"] and len(eq["rolls"]) == 16
    machop, zig = {"species": "Machop", "level": 20, "nature": "Hardy"}, {"species": "Zigzagoon", "level": 20}
    assert "rolls" not in svc.calc(machop, zig, {"name": "Double Kick"})
    assert "rolls" not in svc.calc(machop, zig, {"name": "Bullet Seed"})


# -- the ROM's mechanics generation (CalcService(gen=...)); numbers hand-checked against the Gen 3 / Gen 5+ formulas --

IV31 = {k: 31 for k in ("hp", "atk", "def", "spa", "spd", "spe")}
ZIG50 = {"species": "Zigzagoon", "level": 50, "nature": "Hardy", "ivs": IV31}   # Atk 50, SpA 50
MACHOP50 = {"species": "Machop", "level": 50, "nature": "Hardy", "ivs": IV31}   # HP 145, Def 70, SpD 55


@pytest.fixture(scope="module")
def gen3():
    s = CalcService(gen=3)
    yield s
    s.close()


def test_gen3_category_follows_the_type_and_a_crit_doubles(gen3):
    # Tackle (35 BP, physical): floor(22*35*50/70/50)+2 = 13, STAB 19, rolls 85-100% -> 16-19
    t = gen3.calc(ZIG50, MACHOP50, {"name": "Tackle"})
    assert (t["min"], t["max"]) == (16, 19) and "Atk" in t["desc"]
    # Gen 3 crit x2 before STAB: 26 * 1.5 = 39 -> 33-39
    c = gen3.calc(ZIG50, MACHOP50, {"name": "Tackle", "isCrit": True})
    assert (c["min"], c["max"]) == (33, 39)
    # Bite is Dark, so special in Gen 3 even when the ROM says Physical: 50 SpA vs 55 SpD, 60 BP -> 26, x0.5 -> 11-13
    # (physical would be 50 Atk vs 70 Def -> max 10)
    for move in ({"name": "Bite"}, {"name": "Bite", "overrides": {"type": "Dark", "category": "Physical"}}):
        b = gen3.calc(ZIG50, MACHOP50, move)
        assert (b["min"], b["max"]) == (11, 13) and "SpA" in b["desc"], move


def test_gen9_is_unchanged_and_the_default_without_gen():
    from pipeline.battle.mechanics import rules_for
    assert rules_for({})["gen"] == 9 and rules_for({})["assumed"] is True       # a profile without mechanics.gen
    plain, nine = CalcService(), CalcService(gen=9)
    try:
        assert plain.names is None and "lifeorb" in nine.names["items"]
        for move in ({"name": "Tackle"}, {"name": "Bite"}, {"name": "Tackle", "isCrit": True}):
            a, b = plain.calc(ZIG50, MACHOP50, move), nine.calc(ZIG50, MACHOP50, move)
            assert a["damage"] == b["damage"], move
        bite = plain.calc(ZIG50, MACHOP50, {"name": "Bite"})
        assert "Atk" in bite["desc"]                     # Gen 4+: Bite is physical
        crit = plain.calc(ZIG50, MACHOP50, {"name": "Tackle", "isCrit": True})["max"]
        assert crit / plain.calc(ZIG50, MACHOP50, {"name": "Tackle"})["max"] == pytest.approx(1.5, abs=0.06)
    finally:
        plain.close()
        nine.close()


def test_gen3_names_leave_out_what_the_generation_lacks(gen3):
    """The preview maps through these names: a newer species/move falls back to Mew/Tackle with `fallback`."""
    n = gen3.names
    assert "zigzagoon" in n["species"] and "garchomp" not in n["species"]
    assert "bite" in n["moves"] and "flareblitz" not in n["moves"]
    assert "intimidate" in n["abilities"] and "technician" not in n["abilities"]
    assert "leftovers" in n["items"] and "lifeorb" not in n["items"]


def test_gen3_a_name_unknown_to_the_generation_errors_not_nan(gen3):
    """Sent raw (the preview never does for species and moves), a newer species or move is a CalcError, not NaN."""
    with pytest.raises(CalcError):
        gen3.calc({"species": "Garchomp", "level": 50}, MACHOP50, {"name": "Tackle"})
    with pytest.raises(CalcError):
        gen3.calc(ZIG50, MACHOP50, {"name": "Flare Blitz"})
    with pytest.raises(CalcError, match="Fairy"):        # no ROM chart sent: the type is unknown, said so
        gen3.calc(ZIG50, MACHOP50, {"name": "Tackle", "overrides": {"type": "Fairy"}})


def test_gen3_a_rom_type_the_generation_lacks_comes_from_the_rom_chart():
    s = CalcService(gen=3, type_chart={"Normal": {"Fairy": 1}, "Fairy": {"Fighting": 2, "Normal": 1}})
    try:
        r = s.calc(ZIG50, MACHOP50, {"name": "Tackle", "overrides": {"type": "Fairy", "category": "Special"}})
        # special (the ROM's category kept), no STAB, x2: floor(22*35*50/55/50)+2 = 16 -> 32 -> 27-32
        assert (r["min"], r["max"]) == (27, 32) and "SpA" in r["desc"]
    finally:
        s.close()


def test_gen3_an_item_the_generation_lacks_is_silently_ignored(gen3):
    """Life Orb / Muscle Band do not exist in Gen 3: the calc drops them without a word (16-19, as with no item).
    The preview sends an unknown item raw (`calc_name(...) or mon.item`) and flags nothing: see test_preview."""
    for item in ("Life Orb", "Muscle Band"):
        r = gen3.calc({**ZIG50, "item": item}, MACHOP50, {"name": "Tackle"})
        assert (r["min"], r["max"]) == (16, 19), item


def test_stat_mods_raise_the_raw_stat_with_the_game_s_rounding(gen3):
    """D-538: a Gen 3 badge boost, stat_mods atk 4506 (UQ_4_12(1.1)): Atk 50 -> (4506 * 50 + 2047) >> 12 = 55, kept
    through calculate()'s clones. Tackle: floor(770 * 55 / 70 / 50) + 2 = 14, STAB 21 -> 17-21 (plain 16-19)."""
    t = gen3.calc({**ZIG50, "stat_mods": {"atk": 4506}}, MACHOP50, {"name": "Tackle"})
    assert (t["min"], t["max"]) == (17, 21)
