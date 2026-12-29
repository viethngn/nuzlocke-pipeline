"""Damp on the field stops explosions: singles, doubles, switch-ins and the boss matchup. The rule is expansion's
CancelerExplodingDamp (IsAbilityOnField(ABILITY_DAMP), any living battler, the user and its ally included) with
GetBattlerAbility's order: Gastro Acid, then Neutralizing Gas and Mold Breaker unless an Ability Shield is held."""
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from pipeline.battle.matchup import boss_matchup
from pipeline.battle.mechanics import rules_for
from pipeline.battle.preview import battle_preview, damp_stops
from pipeline.battle.preview_doubles import doubles_preview
from pipeline.battle.seats import MOVE_TARGET
from pipeline.rom.tables import Move
from tests import test_matchup as tm, test_preview as tp, test_preview_doubles as td
from tests.test_preview import FakeCalc, bmon, state

R9 = rules_for({"gen": 9})
ALL = MOVE_TARGET["foes_and_ally"]
BOOM, MISTY, BLOWN, SPEED, SUNSTEEL = 900, 901, 902, 903, 904
MOVES = {
    BOOM: Move(BOOM, "Explosion", 1, 0, 250, 100, 5, effect_name="EFFECT_EXPLOSION", target=ALL, flags={"damp_banned"}),
    # 1.15.2: neither has an exploding effect, only the flag
    MISTY: Move(MISTY, "Misty Explosion", 1, 1, 100, 100, 5, effect_name="EFFECT_TERRAIN_BOOST", target=ALL,
                flags={"damp_banned"}),
    BLOWN: Move(BLOWN, "Mind Blown", 11, 1, 150, 100, 5, effect_name="EFFECT_MAX_HP_50_RECOIL", target=ALL,
                flags={"damp_banned"}),
}
EXTRA = {SPEED: Move(SPEED, "Extreme Speed", 1, 0, 80, 100, 5, effect_name="EFFECT_HIT", priority=2),
         SUNSTEEL: Move(SUNSTEEL, "Sunsteel Strike", 9, 0, 100, 100, 5, effect_name="EFFECT_HIT")}
tp.MOVES.update({**MOVES, **EXTRA})
td.MOVES.update(MOVES)
ZERO = {"minPct": 0, "maxPct": 0, "critMaxPct": 0}


def stopped(r):
    return "Damp" in r.get("fails", "") and {k: r.get(k) for k in ZERO} == ZERO and r["ko"] is None


def singles(you="Blaze", foe="Blaze", move=BOOM, **kw):
    return battle_preview(state(bmon(1, moves=(move, 1), ability=you, **kw), bmon(3, moves=(move, 1), ability=foe)),
                          tp.T, FakeCalc())


# -- the rule --------------------------------------------------------------------------------------

@pytest.mark.parametrize("user, others, stops", [
    ({"ability": "Damp"}, [{}], True),                                                    # the user's own
    ({}, [{"ability": "Damp"}], True),
    ({}, [{}, {}, {"ability": "Damp"}], True),
    ({}, [{}], False),
    ({}, [{"ability": "Damp", "hp": 0}], False),
    ({}, [{"ability": "Damp", "gastro_acid": True}], False),
    ({}, [{"ability": "Damp", "gastro_acid": True, "item": "Ability Shield"}], False),    # the shield is no help here
    ({"ability": "Mold Breaker"}, [{"ability": "Damp"}], False),
    ({"ability": "Teravolt"}, [{"ability": "Damp"}], False),
    ({"ability": "Mold Breaker"}, [{"ability": "Damp", "item": "Ability Shield"}], True),
    ({"ability": "Mold Breaker", "gastro_acid": True}, [{"ability": "Damp"}], True),      # its own ability is off
    ({}, [{"ability": "Damp"}, {"ability": "Neutralizing Gas"}], False),
    ({"ability": "Neutralizing Gas"}, [{"ability": "Damp"}], False),
    ({}, [{"ability": "Damp", "item": "Ability Shield"}, {"ability": "Neutralizing Gas"}], True),
    ({}, [{"ability": "Damp"}, {"ability": "Neutralizing Gas", "hp": 0}], True),
    ({}, [{"ability": "Damp"}, {"ability": "Neutralizing Gas", "gastro_acid": True}], True),
    ({"ability": ""}, [{"ability": "Damp"}], False),                                      # may be Mold Breaker: not sure
    ({}, [{"ability": "Damp"}, {"ability": ""}], False),                                  # may be Neutralizing Gas
    ({"ability": ""}, [{"ability": "Damp", "item": "Ability Shield"}], True),             # sure whatever is unread
])
def test_which_damp_counts(user, others, stops):
    user, *others = [bmon(1, **m) for m in (user, *others)]
    mv = {"name": "Explosion", "effect_name": "EFFECT_EXPLOSION", "flags": set()}
    assert bool(damp_stops(user, mv, [user, *others])) is stops


@pytest.mark.parametrize("mv, stops", [
    ({"effect_name": "EFFECT_EXPLOSION"}, True), ({"effect_name": "EFFECT_MIND_BLOWN"}, True),       # 1.9.3: no flag
    ({"effect_name": "EFFECT_TERRAIN_BOOST", "flags": {"damp_banned"}}, True),
    ({"effect_name": "EFFECT_TERRAIN_BOOST"}, False), ({"effect_name": "EFFECT_MAX_HP_50_RECOIL"}, False),
    ({"effect_name": "EFFECT_MEMENTO"}, False), ({"effect_name": "EFFECT_FINAL_GAMBIT"}, False)])
def test_which_moves_damp_stops(mv, stops):
    m = bmon(1, ability="Damp")
    assert bool(damp_stops(m, {"name": "X", **mv}, [m])) is stops


# -- singles ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("abilities", [("Damp", "Blaze"), ("Blaze", "Damp")])
@pytest.mark.parametrize("move", MOVES)
def test_singles_damp_on_either_side_stops_both_sides_explosions_only(abilities, move):
    p = singles(*abilities, move=move)
    for side in ("mine", "theirs"):
        boom, tackle = p[side]
        assert stopped(boom) and boom["expected_pct"] == 0
        assert not boom.keys() & {"self_damage_pct", "self_damage_why", "kills_on_rolls", "could_be_up_to", "error"}
        assert tackle["maxPct"] == 80 and "fails" not in tackle
    name = MOVES[move].name
    assert not [w for w in p["warnings"] if name in w]
    assert p["order"]["basis"] == {"you": "Tackle", "foe": "Tackle"}


@pytest.mark.parametrize("move, cost", [(BOOM, 100), (BLOWN, 50)])
def test_singles_without_damp_the_user_pays_and_the_hit_warns(move, cost):
    p = singles(move=move)
    assert p["mine"][0]["maxPct"] == p["theirs"][0]["maxPct"] == MOVES[move].power * 2
    assert p["mine"][0]["self_damage_pct"] == cost and "fails" not in p["mine"][0]
    # Mold Breaker goes through the foe's Damp, and then its user faints
    broken = singles("Mold Breaker", "Damp", move=move)["mine"][0]
    assert broken["self_damage_pct"] == cost and "fails" not in broken and broken["maxPct"] > 0


def test_gastro_acid_on_the_holder_lets_it_through():
    assert "fails" not in singles("Damp", gastro_acid=True)["theirs"][0]


def test_gastro_acid_takes_mold_breaker_from_its_user_but_not_from_the_move():
    def hit(move, foe, **kw):
        return singles("Mold Breaker", foe, move=move, **kw)["mine"][0]
    assert stopped(hit(BOOM, "Damp", gastro_acid=True)) and "self_damage_pct" not in hit(BOOM, "Damp", gastro_acid=True)
    assert hit(SPEED, "Sturdy", gastro_acid=True)["survives_at_1"] == "Sturdy"
    assert "survives_at_1" not in hit(SPEED, "Sturdy")
    assert "survives_at_1" not in hit(SUNSTEEL, "Sturdy", gastro_acid=True)
    mv = {"name": "Sunsteel Strike", "effect_name": "EFFECT_EXPLOSION"}       # made up: no such explosion exists
    assert damp_stops(bmon(1, gastro_acid=True), mv, [bmon(3, ability="Damp")]) is None


def test_a_stopped_explosion_is_no_danger_after_a_setup_move():
    foe = bmon(3, moves=(7, BOOM), ability="Blaze")
    warned = lambda ab: [w for w in battle_preview(state(bmon(1, ability=ab), foe), tp.T, FakeCalc())["warnings"]
                         if "Explosion" in w]
    assert warned("Blaze") and not warned("Damp")


def test_unread_badges_add_no_upper_bound_to_a_stopped_explosion():
    rules = rules_for({"gen": 3, "engine": "pokeemerald"})
    r = battle_preview(state(bmon(1, moves=(BOOM,)), bmon(3, ability="Damp")), tp.T, FakeCalc(), rules=rules)["mine"][0]
    assert stopped(r) and not r.get("could_be_up_to")


# -- doubles ---------------------------------------------------------------------------------------

SEATS = ("left", "foe_left", "right", "foe_right")


class Tables(td.Tables):
    def ability(self, i): return NS(name="Damp") if i == 2 else super().ability(i)


def field(damp=(), moves=None, fmt="double", **over):
    """Four battlers with a known ability (Damp on the seats in `damp`), each with Pound but for `moves` {seat: ids};
    `over` {seat: fields}."""
    seats = {s: replace(td.mon(s, (moves or {}).get(s, (5,))),
                        **{"ability": "Damp" if s in damp else "Blaze", **over.get(s, {})}) for s in SEATS}
    return td.field_state(**seats, fmt=fmt)


def doubles(fs, calc=None, **kw):
    return doubles_preview(fs, Tables(), calc or td.SpreadCalc(), screens={"picker", "show_targets", "show_field"}, **kw)


@pytest.mark.parametrize("holder", SEATS)
def test_doubles_damp_on_any_seat_stops_both_sides(holder):
    out = doubles(field({holder}, {"left": (BOOM, 2), "foe_left": (BOOM, 2)}))
    mine, quake = out["mine"]["left"]
    assert set(mine["vs"]) == {"foe_left", "foe_right", "ally"}
    theirs = out["theirs"]["foe_left"][0]
    for r in (*mine["vs"].values(), *theirs["vs"].values()):
        assert stopped(r) and not r.keys() & {"fullPct", "spreadPct", "self_damage_pct"}
        assert holder in r["fails"]
    assert not [w for w in out["warnings"] if "Explosion" in w]
    assert quake["vs"]["foe_left"]["maxPct"] == 150 and quake["vs"]["foe_left"]["fullPct"][1] == 200     # untouched
    assert out["theirs"]["foe_left"][1]["vs"]["left"]["spreadPct"][1] == 150


@pytest.mark.parametrize("over", [{}, {"foe_right": {"ability": "Damp", "hp": 0}},
                                  {"foe_right": {"ability": "Damp", "volatile": {"gastro_acid": True}}},
                                  {"foe_right": {"ability": "Damp"}, "right": {"ability": "Neutralizing Gas"}},
                                  {"foe_right": {"ability": "Damp"}, "right": {"ability": ""}}])
def test_doubles_an_explosion_nothing_stops_keeps_its_numbers_and_warnings(over):
    out = doubles(field(moves={"left": (BOOM,), "foe_left": (BOOM,)}, **over))
    r = out["mine"]["left"][0]["vs"]
    assert r["foe_left"]["maxPct"] > 300 and r["ally"]["maxPct"] == 500 and "fails" not in r["foe_left"]
    assert r["foe_left"]["self_damage_pct"] == 100
    warns = "\n".join(out["warnings"])
    assert "your left's Explosion hits your right too and can KO it" in warns
    assert "the foe's Explosion can KO your left" in warns


def test_doubles_mold_breaker_passes_its_partners_and_a_foes_damp_but_the_plain_foe_does_not():
    out = doubles(field({"right", "foe_right"}, {"left": (BOOM,), "foe_left": (BOOM,)},
                        left={"ability": "Mold Breaker"}))
    assert all(r["maxPct"] > 300 and "fails" not in r for r in out["mine"]["left"][0]["vs"].values())
    assert all(stopped(r) for r in out["theirs"]["foe_left"][0]["vs"].values())


def test_together_leaves_a_stopped_explosion_out_but_keeps_the_foes_other_move():
    def together(damp, moves):
        ws = doubles(field(damp, {"foe_left": moves}), FakeCalc())["warnings"]
        return [w for w in ws if "together" in w]
    assert any("Explosion" in w for w in together((), (BOOM,)))
    assert together({"right"}, (BOOM,)) == []                       # Pound's 60% alone
    both = together({"right"}, (BOOM, 5))
    assert both and all("foe_left (Pound)" in w and "Explosion" not in w for w in both)
    # stopped, next to a partner that KOes alone: "no damage", never "damage unknown"
    ws = doubles(field({"right"}, {"foe_left": (BOOM,), "foe_right": (2,)}), FakeCalc())["warnings"]
    assert any("foe_left (no damage)" in w for w in ws) and not any("unknown" in w for w in ws)


def test_the_partners_explosion_is_stopped_too():
    p = doubles(field({"foe_left"}, {"right": (BOOM,)}, fmt="partner"))
    assert all(stopped(r) for r in p["partner"]["moves"][0]["vs"].values())
    assert not [w for w in p["warnings"] if "Explosion" in w]


# -- switch-ins ------------------------------------------------------------------------------------

def bench_boom(fs, slot_ability=0):
    m = td._party(2, "Tide")
    m.ability_slot = slot_ability      # species 1: slot 0 Blaze, slot 2 Damp (Tables)
    s = doubles(fs, bench=[(2, m)])["switch_ins"][0]
    return s["theirs"]["foe_left"][0], s.get("warning") or ""


def boom_field(damp=(), **kw):
    return field(damp, {"foe_left": (BOOM,)}, **kw)


def test_a_switch_in_with_damp_stops_the_foes_explosion():
    r, w = bench_boom(boom_field(), 2)
    assert stopped(r) and "Tide" in r["fails"] and "Explosion" not in w
    r, w = bench_boom(boom_field())
    assert r["maxPct"] == 500 and "Explosion can KO Tide" in w


@pytest.mark.parametrize("damp, fmt, stops", [
    ({"foe_right"}, "double", True), ({"foe_left"}, "double", True),
    ({"left"}, "double", False), ({"right"}, "double", False),        # the holder may be the one that leaves
    ({"right"}, "partner", True), ({"left"}, "partner", False)])      # beside a partner only the left one can
def test_a_switch_in_counts_only_a_damp_that_stays(damp, fmt, stops):
    r, w = bench_boom(boom_field(damp, fmt=fmt))
    assert stopped(r) is stops and ("Explosion can KO Tide" in w) is not stops


@pytest.mark.parametrize("left, right, foe, stops", [
    ({}, {}, {}, True),                                                             # either way one stays
    ({"hp": 0}, {}, {}, False),                                                     # the living one may leave
    ({}, {"volatile": {"gastro_acid": True}}, {}, False),
    ({}, {}, {"ability": "Mold Breaker"}, False),
    ({"item": "Ability Shield"}, {}, {"ability": "Mold Breaker"}, False),           # the shield may be the one to leave
    ({}, {"item": "Ability Shield"}, {"ability": "Mold Breaker"}, False),
    ({"item": "Ability Shield"}, {"item": "Ability Shield"}, {"ability": "Mold Breaker"}, True),
    ({}, {}, {"ability": "Mold Breaker", "volatile": {"gastro_acid": True}}, True),
    ({"item": "Ability Shield"}, {}, {}, True),
    ({"item": "Ability Shield"}, {}, {"ability": ""}, False),
])
def test_a_switch_in_beside_two_damp_holders_of_ours(left, right, foe, stops):
    r, w = bench_boom(boom_field({"left", "right"}, left=left, right=right, foe_left=foe))
    assert stopped(r) is stops and ("Explosion can KO Tide" in w) is not stops
    if stops:
        assert "whichever of yours stays" in r["fails"]


def test_two_damp_holders_beside_a_partner_count_the_partners_only():
    r, _ = bench_boom(boom_field({"left", "right"}, fmt="partner"))
    assert stopped(r) and "whichever" not in r["fails"]
    r, _ = bench_boom(boom_field({"left", "right"}, fmt="partner", right={"volatile": {"gastro_acid": True}}))
    assert not stopped(r)


def test_a_singles_switch_in_with_damp():
    m = td._party(2, "Tide")
    m.ability_slot = 2
    s = battle_preview(state(bmon(1), bmon(3, moves=(BOOM,), ability="Blaze")), Tables(), FakeCalc(),
                       bench=[(2, m)])["switch_ins"][0]
    assert stopped(s["theirs"][0]) and "warning" not in s
    # our active Damp leaves with the switch
    m.ability_slot = 0
    p = battle_preview(state(bmon(1, ability="Damp"), bmon(3, moves=(BOOM,), ability="Blaze")), Tables(), FakeCalc(),
                       bench=[(2, m)])
    assert stopped(p["theirs"][0]) and p["switch_ins"][0]["theirs"][0]["maxPct"] == 500


# -- matchup ---------------------------------------------------------------------------------------

class MatchTables(tm.Tables):
    def ability(self, i): return NS(name="Damp") if i == 5 else super().ability(i)

    def move_id(self, name):
        return next((i for i, m in {**MOVES, **EXTRA}.items() if m.name == name), None) or super().move_id(name)


def vs(foe, me):
    return boss_matchup({"team": [foe]}, [me], MatchTables(), FakeCalc(), R9)[0]["vs"][0]


@pytest.mark.parametrize("ability, best", [
    ({"ability": "Own Tempo"}, "Explosion"), ({"ability": "Damp"}, "Tackle"),
    ({"ability_one_of": ["Own Tempo", "Damp"]}, "Tackle"), ({"ability_one_of": ["Damp", "Own Tempo"]}, "Tackle"),
    ({"ability_one_of": ["Own Tempo", "Tangled Feet"]}, "Explosion")])
def test_matchup_our_explosion_counts_only_when_no_possible_ability_stops_it(ability, best):
    got = vs(tm.foe("Spinda", ["Tackle"], **ability), tm.member(1, "Tern", [BOOM, 1]))["my_best"]
    assert got["move"] == best and got["maxPct"] == {"Explosion": 500, "Tackle": 80}[best]


def test_matchup_only_a_stopped_explosion_is_no_move():
    assert vs(tm.foe("Spinda", ["Tackle"], ability="Damp"), tm.member(1, "Tern", [BOOM]))["my_best"] == {"move": None}


def test_matchup_a_foes_explosion_into_our_damp():
    damp, plain = tm.member(53, "Moss", [1]), tm.member(51, "Tern", [1])
    both, only = (tm.foe("Spinda", m, ability="Own Tempo") for m in (["Explosion", "Tackle"], ["Explosion"]))
    assert vs(both, plain)["foe_best"]["move"] == "Explosion"
    out = vs(both, damp)
    assert out["foe_best"]["move"] == "Tackle" and "fails" not in out["foe_best"]
    assert not [w for w in out.get("warnings", ()) if "Explosion" in w]
    best = vs(only, damp)["foe_best"]
    assert best["maxPct"] == 0 and "Damp" in best["fails"] and "unknown" not in best


def test_matchup_our_priority_move_that_may_fail_is_not_our_best():
    """Psychic Surge: Quick Attack fails on Psychic Terrain, one of the two runs."""
    me = tm.member(53, "Moss", [5, 6])
    alone = tm.member(53, "Moss", [5])
    assert vs(tm.foe("Spinda", ["Tackle"], ability="Psychic Surge"), alone)["my_best"] == {"move": None}
    assert vs(tm.foe("Spinda", ["Tackle"], ability="Own Tempo"), alone)["my_best"]["move"] == "Quick Attack"
    assert vs(tm.foe("Spinda", ["Tackle"], ability="Psychic Surge"), me)["my_best"]["move"] == "Flamethrower"


class GuardTables(MatchTables):
    def ability(self, i): return NS(name="Queenly Majesty") if i == 5 else super().ability(i)


def foe_best(moves, member=53, **ability):
    foe = tm.foe("Spinda", moves, **(ability or {"ability": "Own Tempo"}))
    return boss_matchup({"team": [foe]}, [tm.member(member, "Moss", [1])], GuardTables(), FakeCalc(), R9)[0]["vs"][0]["foe_best"]


def test_matchup_a_foes_failing_move_does_not_outrank_one_that_lands():
    for moves in (["Extreme Speed", "Tackle"], ["Tackle", "Extreme Speed"]):
        got = foe_best(moves)
        assert (got["move"], got["maxPct"]) == ("Tackle", 80) and "fails" not in got
    # every hit fails: the row stays, with its reason
    got = foe_best(["Extreme Speed"])
    assert (got["move"], got["maxPct"], got["fails"]) == ("Extreme Speed", 160, "Queenly Majesty blocks priority moves")


@pytest.mark.parametrize("ability", [
    {"ability": "Psychic Surge"},                                       # fails on its terrain, lands without
    {"ability_one_of": ["Own Tempo", "Psychic Surge"]}, {"ability_one_of": ["Psychic Surge", "Own Tempo"]}])
def test_matchup_a_foes_move_that_fails_in_some_runs_keeps_its_danger(ability):
    got = foe_best(["Extreme Speed", "Tackle"], member=1, **ability)
    assert (got["move"], got["maxPct"]) == ("Extreme Speed", 160) and "fails" not in got


def test_matchup_one_possible_ability_past_our_guard_keeps_the_danger():
    got = foe_best(["Extreme Speed", "Tackle"], ability_one_of=["Own Tempo", "Mold Breaker"])
    assert (got["move"], got["maxPct"], got["by_ability"]) == ("Extreme Speed", 160, "Mold Breaker")


# -- the real calc ---------------------------------------------------------------------------------

def test_real_calc():
    import shutil
    from pipeline.calc.service import CALC_DIR, CalcService
    if shutil.which("node") is None or not (CALC_DIR / "node_modules").is_dir():
        pytest.skip("node/calc not installed")
    svc = CalcService()
    try:
        for move, cost in ((BOOM, 100), (MISTY, None), (BLOWN, None)):      # the fixture's HP is not the calc's
            on, off = (battle_preview(state(bmon(1, moves=(move, 1)), bmon(3, moves=(1,), ability=a)), tp.T, svc)["mine"]
                       for a in ("Damp", "Own Tempo"))
            assert stopped(on[0]) and "self_damage_pct" not in on[0] and on[1]["maxPct"] == off[1]["maxPct"] > 0
            assert off[0]["maxPct"] > 0 and (cost is None or off[0]["self_damage_pct"] == cost)
        seats = {"left": (BOOM,), "foe_left": (BOOM,)}
        on, off = (doubles(field(d, seats), svc) for d in ({"foe_right"}, ()))
        assert all(stopped(r) for o in (on["mine"]["left"], on["theirs"]["foe_left"]) for r in o[0]["vs"].values())
        assert off["mine"]["left"][0]["vs"]["foe_left"]["fullPct"][1] > off["mine"]["left"][0]["vs"]["foe_left"]["maxPct"] > 0
        assert any("Explosion" in w for w in off["warnings"]) and not any("Explosion" in w for w in on["warnings"])
    finally:
        svc.close()
