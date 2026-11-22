import json

from pipeline.battle.matchup import boss_matchup
from pipeline.battle.mechanics import rules_for
from pipeline.rom.tables import Move, Species
from pipeline.state.pokemon import Mon
from tests.test_preview import MOVES, SPECIES, FakeCalc, FakeTables

R9 = rules_for({"gen": 9})
NORMAL, WATER, FIGHTING, FLYING = 1, 12, 2, 3
MORE_SPECIES = {
    50: Species(50, "Makuhita", {"hp": 72, "atk": 60, "def": 30, "spe": 25, "spa": 20, "spd": 30},
                (FIGHTING, FIGHTING), (0, 0, 0), 180),
    51: Species(51, "Wingull", {"hp": 40, "atk": 30, "def": 30, "spe": 85, "spa": 55, "spd": 30},
                (WATER, FLYING), (0, 0, 0), 190),
    52: Species(52, "Spinda", {"hp": 60, "atk": 60, "def": 60, "spe": 60, "spa": 60, "spd": 60},
                (NORMAL, NORMAL), (0, 0, 0), 255),
}
MORE_MOVES = {
    30: Move(30, "Vital Throw", FIGHTING, 0, 70, 100, 10, effect_name="EFFECT_HIT"),
    31: Move(31, "Metronome", NORMAL, 2, 0, 0, 10, effect_name="EFFECT_METRONOME"),
}


class Tables(FakeTables):
    def species(self, i):
        return MORE_SPECIES.get(i) or SPECIES.get(i) or Species(i, "", SPECIES[3].base, (NORMAL, NORMAL), (0, 0, 0), 0)
    def move(self, i): return MORE_MOVES.get(i) or MOVES[i]
    def _t(self, name): return 0, 0, 53

    def move_id(self, name):
        return next((i for i, m in {**MOVES, **MORE_MOVES}.items() if m.name.lower() == name.lower()), None)


class AbilityCalc(FakeCalc):
    """FakeCalc, x1.5 for a Tangled Feet attacker, x0.5 into a Contrary defender (made-up effects)."""
    def calc(self, a, d, m, field=None):
        res = dict(super().calc(a, d, m, field))
        k = (1.5 if a.get("ability") == "Tangled Feet" else 1) * (0.5 if d.get("ability") == "Contrary" else 1)
        return {**res, "minPct": res["minPct"] * k, "maxPct": res["maxPct"] * k}


def member(species, nick, moves, level=15, spe=30, personality=1):
    return Mon(personality=personality, ot_id=0, nickname=nick, species=species, held_item=0, exp=0,
               moves=moves, pp=[10] * len(moves), evs={k: 0 for k in ("hp", "atk", "def", "spe", "spa", "spd")},
               ivs={k: 31 for k in ("hp", "atk", "def", "spe", "spa", "spd")}, ability_slot=0, is_egg=False,
               level=level, hp=40, max_hp=40, stats={"atk": 30, "def": 30, "spe": spe, "spa": 30, "spd": 30},
               status=0, shiny=False, nature=0)


def foe(species, moves, level=16, **kw):
    return {"species": species, "level": level, "moves": moves, "item": None, "ivs": None, **kw}


def test_makuhita_vs_wingull_best_hits_and_speed():
    boss = {"team": [foe("Makuhita", ["Tackle", "Vital Throw"], ability="Thick Fat")]}
    gull = member(51, "Tern", [3, 12], spe=30)
    out = boss_matchup(boss, [gull], Tables(), FakeCalc(), R9)
    assert out[0]["foe"] == "Makuhita" and out[0]["ability"] == "Thick Fat"
    vs = out[0]["vs"][0]
    assert vs["name"] == "Tern"
    assert vs["foe_best"]["move"] == "Vital Throw" and vs["foe_best"]["maxPct"] == 140
    assert "goes_first" in vs["foe_best"] and "critMaxPct" in vs["foe_best"]
    assert vs["my_best"]["move"] == "Wing Attack" and vs["my_best"]["maxPct"] == 120
    assert vs["faster"] == "you"        # Makuhita Lv 16 base 25 speed: 18 against 30
    slow = boss_matchup(boss, [member(51, "Tern", [3, 12], spe=10)], Tables(), FakeCalc(), R9)
    assert slow[0]["vs"][0]["faster"] == "foe"


def test_unknown_ability_takes_the_worst_over_ability_one_of():
    boss = {"team": [foe("Spinda", ["Tackle"], ability_one_of=["Own Tempo", "Tangled Feet", "Contrary"])]}
    out = boss_matchup(boss, [member(51, "Tern", [12])], Tables(), AbilityCalc(), R9)
    assert out[0]["ability_one_of"] == ["Own Tempo", "Tangled Feet", "Contrary"] and "ability" not in out[0]
    vs = out[0]["vs"][0]
    assert vs["foe_best"]["maxPct"] == 120         # Tangled Feet's: the foe's highest
    assert vs["my_best"]["maxPct"] == 60           # into Contrary: ours the lowest


def test_unknown_damage_and_an_unmodelled_bound_survive():
    boss = {"team": [foe("Spinda", ["Tackle", "Metronome", "Nosuchmove"], ability="Madeupability")]}
    vs = boss_matchup(boss, [member(51, "Tern", [12])], Tables(), FakeCalc(), R9)[0]["vs"][0]
    assert vs["foe_best"]["unknown"] == ["Metronome", "Nosuchmove"]      # never taken as 0
    assert vs["foe_best"]["could_be_up_to"] > vs["foe_best"]["maxPct"]
    assert vs["foe_best"]["ability_unmodelled"] == "Madeupability"


def test_ambiguous_species_name_gives_no_numbers_and_eggs_are_skipped():
    class Forms(Tables):
        def species(self, i): return SPECIES[1] if i == 5 else super().species(i)
    egg = member(51, "Egg", [12], personality=9)
    egg.is_egg = True
    out = boss_matchup({"team": [foe("Torchic", ["Tackle"])]}, [egg], Forms(), FakeCalc(), R9)
    assert "ambiguous" in out[0]["error"] and "vs" not in out[0]
    out = boss_matchup({"team": [foe("Torchic", ["Tackle"], species_id=1)]}, [egg], Forms(), FakeCalc(), R9)
    assert out[0]["vs"] == []


def test_three_foes_against_six_fit_the_size_target():
    team = [foe(s, ["Tackle", "Vital Throw", "Ember", "Wing Attack"], ability_one_of=["Own Tempo", "Contrary"],
                may_include_hidden=True) for s in ("Makuhita", "Spinda", "Wingull")]
    party = [member(51, f"Gull{i}", [3, 12, 1, 6], personality=i) for i in range(6)]
    out = boss_matchup({"team": team}, party, Tables(), FakeCalc(), R9)
    assert all(len(r["vs"]) == 6 for r in out)
    assert len(json.dumps(out)) <= 6000


class NatureCalc(FakeCalc):
    """FakeCalc, x1.1 for an Adamant physical attacker, x0.9 into an Impish physical defender (made up)."""
    def calc(self, a, d, m, field=None):
        res = dict(super().calc(a, d, m, field))
        phys = m["overrides"]["category"] == "Physical"
        k = (1.1 if phys and a["nature"] == "Adamant" else 1) * (0.9 if phys and d["nature"] == "Impish" else 1)
        return {**res, "minPct": res["minPct"] * k, "maxPct": res["maxPct"] * k}


def test_unknown_nature_takes_the_worst_per_number_and_a_known_one_alone():
    gull = member(51, "Tern", [12], spe=18)       # Makuhita Lv 16 speed: 17 neutral, 18 Jolly
    out = boss_matchup({"team": [foe("Makuhita", ["Vital Throw"], ability="Thick Fat")]}, [gull], Tables(),
                       NatureCalc(), R9)
    vs = out[0]["vs"][0]
    assert out[0]["nature"] == "unknown: worst case shown"
    assert round(vs["foe_best"]["maxPct"], 1) == 154.0      # Adamant: the foe's highest
    assert round(vs["my_best"]["maxPct"], 1) == 108.0       # into Impish: ours the lowest
    assert vs["faster"] == "tie"                            # Jolly: the foe's best case
    known = boss_matchup({"team": [foe("Makuhita", ["Vital Throw"], ability="Thick Fat", nature="Hardy")]},
                         [gull], Tables(), NatureCalc(), R9)
    assert known[0]["nature"] == "Hardy"
    vs = known[0]["vs"][0]
    assert vs["foe_best"]["maxPct"] == 140 and vs["my_best"]["maxPct"] == 120 and vs["faster"] == "you"
