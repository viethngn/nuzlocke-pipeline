import json

from types import SimpleNamespace as NS

import pytest

from pipeline.battle.matchup import _foe, boss_matchup
from pipeline.battle.mechanics import rules_for
from pipeline.nuzlocke.rules import Rules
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
    53: Species(53, "Sturdymon", {"hp": 40, "atk": 30, "def": 30, "spe": 85, "spa": 55, "spd": 30},
                (NORMAL, NORMAL), (5, 0, 0), 190),
    52: Species(52, "Spinda", {"hp": 60, "atk": 60, "def": 60, "spe": 60, "spa": 60, "spd": 60},
                (NORMAL, NORMAL), (0, 0, 0), 255),
}
MORE_MOVES = {
    30: Move(30, "Vital Throw", FIGHTING, 0, 70, 100, 10, effect_name="EFFECT_HIT"),
    31: Move(31, "Metronome", NORMAL, 2, 0, 0, 10, effect_name="EFFECT_METRONOME"),
    32: Move(32, "Counter", FIGHTING, 0, 1, 100, 20, effect_name="EFFECT_COUNTER"),
}


class Tables(FakeTables):
    def ability(self, i): return NS(name="Sturdy") if i == 5 else super().ability(i)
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
    # live (Brawly's Meditite): 2x the in-battle number, nothing said why: the row names what was unknown and the
    # one ability whose runs gave the top hit
    assert out[0]["worst_case_over"] == "abilities Own Tempo, Tangled Feet, Contrary; nature"
    assert vs["foe_best"]["by_ability"] == "Tangled Feet"
    tie = boss_matchup(boss, [member(51, "Tern", [12])], Tables(), FakeCalc(), R9)[0]   # no ability changes it
    assert "by_ability" not in tie["vs"][0]["foe_best"] and tie["worst_case_over"].startswith("abilities ")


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
    assert out[0]["vs"] == [] and out[0]["worst_case_over"] == "ability (unknown, not modelled); nature"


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
    assert known[0]["nature"] == "Hardy" and "worst_case_over" not in known[0]
    assert out[0]["worst_case_over"] == "nature" and "by_ability" not in vs
    vs = known[0]["vs"][0]
    assert vs["foe_best"]["maxPct"] == 140 and vs["my_best"]["maxPct"] == 120 and vs["faster"] == "you"


def test_a_tie_across_abilities_keeps_the_sturdy_row_whole():
    boss = {"team": [foe("Spinda", ["Tackle"], ability_one_of=["Own Tempo", "Sturdy"], nature="Hardy")]}
    vs = boss_matchup(boss, [member(51, "Tern", [17])], Tables(), FakeCalc(), R9)[0]["vs"][0]
    assert vs["my_best"]["move"] == "Double-Edge" and "Sturdy" in vs["my_best"]["ko"]


def test_bounds_are_not_hits():
    boss = {"team": [foe("Makuhita", ["Tackle", "Counter"], ability="Thick Fat", nature="Hardy")]}
    vs = boss_matchup(boss, [member(51, "Tern", [12, 32])], Tables(), FakeCalc(), R9)[0]["vs"][0]
    assert vs["my_best"]["move"] == "Wing Attack"            # our Counter's bound never raises ours
    assert vs["foe_best"]["move"] == "Tackle"                # the foe's Counter does not hide its real hit
    assert [b["move"] for b in vs["foe_best"]["bounds"]] == ["Counter"]
    assert vs["foe_best"]["bounds"][0]["up_to"] > 0 and vs["foe_best"]["bounds"][0]["why"]


def test_warnings_name_a_priority_ko_and_a_setup_move():
    gull = member(51, "Tern", [12])
    gull.hp = 20
    boss = {"team": [foe("Makuhita", ["Quick Attack", "Vital Throw", "Swords Dance"], ability="Thick Fat",
                         nature="Hardy")]}
    vs = boss_matchup(boss, [gull], Tables(), FakeCalc(), R9)[0]["vs"][0]
    assert vs["foe_best"]["move"] == "Vital Throw"
    assert any("Quick Attack" in w and "goes first" in w for w in vs["warnings"])
    assert any(w.startswith("after Swords Dance") and "Vital Throw" in w and "up to" in w for w in vs["warnings"])
    boss["team"][0]["moves"] = ["Tackle", "Swords Dance"]       # the preview's line gets the number, once
    vs = boss_matchup(boss, [member(51, "Tern", [12])], Tables(), FakeCalc(), R9)[0]["vs"][0]
    assert vs["warnings"] == ["after Swords Dance (setup move), the foe's Tackle can KO Tern with a critical hit "
                              "(up to 80.0%)"]


class FieldCalc(FakeCalc):
    """FakeCalc, plus sun (Fire x1.5, Water x0.5) and an attacker's Attack stage -1 (physical x2/3), made up."""
    def calc(self, a, d, m, field=None):
        res = dict(super().calc(a, d, m, field))
        t, phys = m["overrides"]["type"], m["overrides"]["category"] == "Physical"
        k = {"Fire": 1.5, "Water": 0.5}.get(t, 1) if (field or {}).get("weather") == "sun" else 1
        k *= 2 / 3 if phys and a["boosts"].get("atk") == -1 else 1
        return {**res, "minPct": res["minPct"] * k, "maxPct": res["maxPct"] * k}


def test_a_foe_intimidate_lowers_our_attack():
    boss = {"team": [foe("Makuhita", ["Tackle"], ability_one_of=["Thick Fat", "Intimidate"], nature="Hardy")]}
    vs = boss_matchup(boss, [member(51, "Tern", [12])], Tables(), FieldCalc(), R9)[0]["vs"][0]
    assert vs["my_best"]["maxPct"] == 80                     # Wing Attack 120 at Attack -1


def test_a_drought_foe_is_taken_with_and_without_sun():
    boss = {"team": [foe("Spinda", ["Ember", "Tackle"], ability_one_of=["Own Tempo", "Drought"], nature="Hardy")]}
    out = boss_matchup(boss, [member(51, "Tern", [3])], Tables(), FieldCalc(), R9)
    vs = out[0]["vs"][0]
    assert out[0]["field"] == "sun may be up (foe's Drought)"
    assert vs["foe_best"]["move"] == "Ember" and vs["foe_best"]["maxPct"] == 120     # in sun: the foe's highest
    assert vs["my_best"]["maxPct"] == 40                     # Water Gun in sun: ours the lowest


def test_setup_numbers_stand_alone_and_a_crit_ko_next_to_the_plain_one_is_dropped():
    from pipeline.battle.matchup import _warnings
    ko = "after Swords Dance (setup move), the foe's Tackle can KO Tern"
    previews = [{"warnings": [ko], "theirs": []},
                {"warnings": [ko + " with a critical hit"], "theirs": [
                    {"move": "Growl", "if_used": {"best": {"move": "Tackle", "maxPct": 50.0}}}]}]
    assert _warnings(previews) == [ko, "after Growl: Tackle up to 50.0%"]


def test_a_foe_tie_takes_the_run_our_sturdy_does_not_hold_in_either_order():
    rock = member(53, "Rock", [12])               # Sturdy at full HP; Vital Throw does 140%
    for order in (["Own Tempo", "Mold Breaker"], ["Mold Breaker", "Own Tempo"]):
        boss = {"team": [foe("Makuhita", ["Vital Throw"], ability_one_of=order, nature="Hardy")]}
        best = boss_matchup(boss, [rock], Tables(), FakeCalc(), R9)[0]["vs"][0]["foe_best"]
        assert best["move"] == "Vital Throw" and not best.keys() & {"survives_at_1", "may_survive_at_1"}
        assert "Sturdy" not in (best["ko"] or "")


class SolidCalc(FakeCalc):
    """FakeCalc, x0.75 into a Solid Rock defender (made up)."""
    def calc(self, a, d, m, field=None):
        res = dict(super().calc(a, d, m, field))
        k = 0.75 if d.get("ability") == "Solid Rock" else 1
        return {**res, "minPct": res["minPct"] * k, "maxPct": res["maxPct"] * k}


def test_another_runs_sturdy_caveat_stays_on_our_lower_row():
    boss = {"team": [foe("Spinda", ["Tackle"], ability_one_of=["Solid Rock", "Sturdy"], nature="Hardy")]}
    best = boss_matchup(boss, [member(51, "Tern", [17])], Tables(), SolidCalc(), R9)[0]["vs"][0]["my_best"]
    assert best["maxPct"] == 180                   # Double-Edge into Solid Rock: ours the lowest
    assert "Sturdy" in best["may_survive_at_1"] and "unless" in best["ko"]


def test_a_growing_move_ranks_by_its_top_and_keeps_its_highest_top(monkeypatch):
    # a Rollout at 18% now growing to 250% beats Stomp's 30%; the merge over natures keeps the highest top
    def preview(state, *a, **kw):
        top = 250.0 if state.foe.nature == "Adamant" else 200.0
        return {"speed": "you first", "mine": [], "theirs": [
            {"move": "Stomp", "maxPct": 30.0, "critMaxPct": 45.0, "goes_first": 0.0},
            {"move": "Rollout", "maxPct": 18.0 if top == 250 else 20.0, "critMaxPct": 27.0, "goes_first": 0.0,
             "grows_to": top, "power_assumed": "x1: its next use in a row", "fallback": True}]}
    monkeypatch.setattr("pipeline.battle.matchup.battle_preview", preview)
    boss = {"team": [foe("Makuhita", ["Rollout", "Tackle"], ability="Thick Fat")]}
    best = boss_matchup(boss, [member(51, "Tern", [12])], Tables(), FakeCalc(), R9)[0]["vs"][0]["foe_best"]
    assert best["move"] == "Rollout" and best["maxPct"] == 18.0 and best["grows_to"] == 250.0
    assert best["power_assumed"] and best["fallback"] is True


# -- trainer EVs by badges (rules.yaml battle.trainer_evs_by_badges) ---------------------------
# Lv 100, IVs 0: a stat is 2 * base + EV // 4 + 5, HP 2 * base + EV // 4 + 110; 128 EVs are +32
IV0 = dict.fromkeys(("hp", "atk", "def", "spe", "spa", "spd"), 0)


@pytest.mark.parametrize("sid, nature, hp, stats", [
    # Makuhita 72/60/30/25/20/30: Atk 125 > SpA 45; Def 65 = SpD 65, the tie goes to SpD
    (50, "Hardy", 286, {"atk": 157, "def": 65, "spe": 87, "spa": 45, "spd": 97}),
    # Spinda, 60 in all: both ties go to the special side
    (52, "Hardy", 262, {"atk": 125, "def": 125, "spe": 157, "spa": 157, "spd": 157}),
    # Impish (+Def, -SpA) breaks both ties before the EVs: Atk 125 > 112, Def 137 > 125; then Def 157 * 1.1
    (52, "Impish", 262, {"atk": 157, "def": 172, "spe": 157, "spa": 112, "spd": 125}),
    # Wingull 40/30/30/85/55/30: SpA 115 > Atk 65
    (51, "Hardy", 222, {"atk": 65, "def": 65, "spe": 207, "spa": 147, "spd": 97}),
])
def test_trainer_evs_go_where_the_game_puts_them(sid, nature, hp, stats):
    """CreateNPCTrainerPartyFromTrainer (tx_Challenges_TrainerScalingEVs): HP, Speed, Atk if Atk > SpA else SpA, Def if
    Def > SpD else SpD, compared on the stats before these EVs."""
    mon, _ = _foe({"level": 100, "ivs": IV0, "moves": []}, sid, "", nature, Tables(), 128)
    assert (mon.max_hp, mon.hp, mon.stats) == (hp, hp, stats)


def test_trainer_ev_by_badges():
    ev = Rules.from_dict({"battle": {"trainer_evs_by_badges": [0, 200, 128]}}).trainer_ev
    assert ev(0) == (0, "badges owned: 0") and ev(1)[0] == 200 and ev(2)[0] == 128
    assert ev(8) == (128, "badges owned: 8")                       # past the end: the last value
    assert ev(None)[0] == 200 and "unread" in ev(None)[1]          # the highest, not the last
    for off in ({}, {"battle": {"trainer_evs_by_badges": []}}, {"battle": {"trainer_evs_by_badges": None}}):
        assert Rules.from_dict(off).trainer_ev(3) is None


@pytest.mark.parametrize("bad", [128, "128", [12, "24"], [12.5], [True], [-1], [253], {0: 12}])
def test_bad_trainer_evs_name_the_key(bad):
    with pytest.raises(ValueError, match="battle.trainer_evs_by_badges"):
        Rules.from_dict({"battle": {"trainer_evs_by_badges": bad}})


@pytest.mark.parametrize("bad", [None, "false", "no", 0, []])
def test_bad_trainer_items_names_the_key(bad):
    with pytest.raises(ValueError, match="battle.trainer_items"):
        Rules.from_dict({"battle": {"trainer_items": bad}})


def test_matchup_says_the_evs_only_when_given():
    boss, gull = {"team": [foe("Makuhita", ["Tackle"], level=100, ivs=IV0, nature="Hardy")]}, member(51, "Tern", [12])
    row = lambda *ev: boss_matchup(boss, [gull], Tables(), FakeCalc(), R9, *ev)[0]  # noqa: E731
    off, zero = row(), row((0, "badges owned: 0"))
    assert "evs" not in off and row(None) == off
    assert zero.pop("evs").startswith("0 in HP") and zero == off      # an EV of 0: said, the same numbers


def test_a_plain_one_hit_ko_is_foe_bests_own_numbers_not_a_warning():
    for move in ("Vital Throw", "Tackle"):            # 140% of max HP; 80%, 120% with a critical hit
        out = boss_matchup({"team": [foe("Makuhita", [move], ability="Thick Fat")]}, [member(51, "Tern", [12])], Tables(),
                           FakeCalc(), R9)[0]
        assert out["vs"][0]["foe_best"]["critMaxPct"] >= 100 and "can KO" not in str(out), out
