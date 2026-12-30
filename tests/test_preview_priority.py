"""Live-run note 105 (tides-04, Route 116): a trainer's Tyrogue on its first turn used Fake Out (priority +3, 100%
flinch) and our faster Poliwag flinched, while `battle_preview` said `order: you first`, act 1.0 and no warning."""
from dataclasses import replace

import pytest

from pipeline.battle.conditions import Conditions
from pipeline.battle.mechanics import first_chance, flinch_chance, rules_for
from pipeline.battle.preview import battle_preview
from pipeline.rom.tables import Move
from tests import test_preview_doubles as d
from tests.test_conditions_preview import _party_mon
from tests.test_preview import MOVES, FakeCalc, T, bmon, fld, state

R9 = rules_for({"gen": 9})
NORMAL, DARK, PHYS = 1, 17, 0
FAKE_OUT, QUICK_ATTACK, BITE, EXTREME_SPEED = 40, 41, 42, 43
MOVES.setdefault(FAKE_OUT, Move(FAKE_OUT, "Fake Out", NORMAL, PHYS, 40, 100, 10, effect_name="EFFECT_FIRST_TURN_ONLY",
                                priority=3, secondary=[{"effect": 9, "chance": 100, "self": False}]))
MOVES.setdefault(QUICK_ATTACK, Move(QUICK_ATTACK, "Quick Attack", NORMAL, PHYS, 40, 100, 30, effect_name="EFFECT_HIT",
                                    priority=1))
MOVES.setdefault(EXTREME_SPEED, Move(EXTREME_SPEED, "Extreme Speed", NORMAL, PHYS, 80, 100, 5, effect_name="EFFECT_HIT",
                                     priority=2))
FOCUS_PUNCH = 44
MOVES.setdefault(FOCUS_PUNCH, Move(FOCUS_PUNCH, "Focus Punch", 2, PHYS, 150, 100, 20, effect_name="EFFECT_FOCUS_PUNCH",
                                   priority=-3))
MOVES.setdefault(BITE, Move(BITE, "Bite", DARK, PHYS, 60, 100, 25, effect_name="EFFECT_HIT",
                            secondary=[{"effect": 9, "chance": 30, "self": False}]))


def _cond(turn, first_move=None, since=1, foe_pv=7):
    """The hit memory saw the foe come in on turn `since`; `first_move` is its first move since then."""
    return Conditions(turn=turn, first_move={"you": None, "foe": first_move},
                      hits={"battlers": {foe_pv: {"side": "foe", "since": since, "hit_by": [], "overlord": 0}}})


def _tyrogue(field=None, me=None):
    me = me or bmon(1, moves=(3,), spe=32, hp=33)                 # our Poliwag: faster, Water Gun
    foe = replace(bmon(3, moves=(1, FAKE_OUT), spe=11, ability=""), personality=7)
    return state(me, foe, field)


def _preview(s, cond=None, **kw):
    return battle_preview(replace(s, conditions=cond) if cond else s, T, FakeCalc(), rules=R9, **kw)


def test_fake_out_on_its_first_turn_warns_and_takes_our_turn():
    p = _preview(_tyrogue(), _cond(turn=1))
    assert p["speed"] == "you first"
    assert p["act"]["you"]["p"] == 0
    assert any("Fake Out" in r for r in p["act"]["you"]["reasons"])
    w = [x for x in p["warnings"] if "Fake Out" in x]
    assert w and "goes first" in w[0] and "flinch" in w[0] and "not act" in w[0]
    assert any("Fake Out" in line and "+3" in line for line in p["order"]["priority"])
    assert next(r for r in p["theirs"] if r["move"] == "Fake Out")["priority"] == 3


def test_fake_out_after_its_first_turn_is_no_threat():
    for cond in (_cond(turn=2, first_move="Fake Out"), _cond(turn=3, since=1)):
        p = _preview(_tyrogue(), cond)
        assert p["act"]["you"]["p"] == 1.0
        assert not any("Fake Out" in x for x in p["warnings"])
        assert any("Fake Out" in line and "first turn" in line for line in p["order"]["priority"])


def test_inner_focus_covert_cloak_and_modifiers():
    foe = bmon(2)
    assert flinch_chance(foe, MOVES[FAKE_OUT], bmon(1, ability="Inner Focus")) == 0
    assert flinch_chance(foe, MOVES[FAKE_OUT], bmon(1, item="Covert Cloak")) == 0
    assert flinch_chance(foe, MOVES[FAKE_OUT], bmon(1)) == 1
    assert flinch_chance(bmon(2, ability="Serene Grace"), MOVES[BITE], bmon(1)) == 0.6
    assert flinch_chance(bmon(2, item="King's Rock"), MOVES[1], bmon(1)) == 0.1


def test_a_faster_bite_lowers_act_a_slower_one_does_not():
    me = bmon(1, moves=(3,), spe=50)
    assert _preview(state(me, bmon(2, moves=(BITE,), spe=10)))["act"]["you"]["p"] == 1.0
    fast = _preview(state(me, bmon(2, moves=(BITE,), spe=90)))
    assert fast["act"]["you"]["p"] == 0.7 and "Bite" in fast["act"]["you"]["reasons"][-1]


def test_a_foe_priority_move_that_kos_is_warned_also_in_switch_ins():
    me = bmon(1, moves=(3,), spe=90, hp=10)                       # FakeCalc: Quick Attack 80% of 40 HP
    s = state(me, bmon(2, moves=(QUICK_ATTACK,), spe=10))
    p = _preview(s, bench=[(1, _party_mon("BUOY", 10))])
    assert any("Quick Attack" in x and "goes first" in x and "KO" in x for x in p["warnings"])
    row = p["switch_ins"][0]
    assert "Quick Attack" in row["warning"] and "goes first" in row["warning"]


def test_psychic_terrain_blocks_the_priority_move_against_a_grounded_target():
    p = _preview(_tyrogue(fld(terrain="psychic")), _cond(turn=1))
    assert p["act"]["you"]["p"] == 1.0 and not any("Fake Out" in x for x in p["warnings"])
    assert any("Fake Out" in line and "Psychic Terrain" in line for line in p["order"]["priority"])
    flying = bmon(1, moves=(3,), spe=32, types=["Flying"])
    assert _preview(_tyrogue(fld(terrain="psychic"), flying), _cond(turn=1))["act"]["you"]["p"] == 0


def test_our_priority_move_says_it_goes_first():
    p = _preview(state(bmon(1, moves=(QUICK_ATTACK, 3), spe=10), bmon(2, moves=(1,), spe=90)))
    line = next(x for x in p["order"]["priority"] if "Quick Attack" in x)
    assert line.startswith("your") and "before" in line and "Tackle" in line
    assert p["mine"][0]["priority"] == 1 and "priority" not in p["mine"][1]


def test_lagging_tail_and_quick_claw_in_first_chance():
    fast_tail, slow = bmon(1, spe=90, item="Lagging Tail"), bmon(2, spe=10)
    assert first_chance(fast_tail, MOVES[1], "you", slow, MOVES[1], fld(), R9) == 0
    claw = bmon(2, spe=10, item="Quick Claw")
    assert first_chance(claw, MOVES[1], "foe", bmon(1, spe=90), MOVES[1], fld(), R9) == 0.2


def test_doubles_order_names_priority_movers():
    d.MOVES.setdefault(FAKE_OUT, MOVES[FAKE_OUT])
    out = d.preview(d.field_state(foe_left=d.mon("FoeA", moves=(1, FAKE_OUT), spe=10)))
    foe_a = next(o for o in out["order"] if o["pos"] == "foe_left")
    assert foe_a["priority"] == ["Fake Out +3"]
    assert all("priority" not in o for o in out["order"] if o["pos"] != "foe_left")
    assert not any("priority is not included" in n for n in out["notes"])


def test_fake_out_past_its_turn_fails_and_is_never_assumed():
    """Item 145: Fake Out stayed the foe's assumed move after its first turn."""
    s = state(bmon(1, moves=(3,), spe=32), replace(bmon(3, moves=(FAKE_OUT, 1), spe=11, ability=""), personality=7))
    p1 = _preview(s, _cond(turn=1))
    assert p1["order"]["basis"]["foe"] == "Fake Out" and p1["theirs"][0]["goes_first"] == 1
    p = _preview(s, _cond(turn=2, first_move="Fake Out"))
    fo = p["theirs"][0]
    assert fo["fails"] == "it works only on its user's first turn out" and "maxPct" in fo
    assert p["order"]["basis"]["foe"] == "Tackle"


def test_every_row_says_whether_it_goes_first_and_no_move_is_assumed():
    """Audit r3 #14: a slower foe with Quick Attack and a stronger Bite showed one order, from the Bite it was
    assumed to use."""
    me = bmon(1, moves=(3,), spe=90)
    p = _preview(state(me, bmon(2, moves=(QUICK_ATTACK, BITE), spe=10)), bench=[(1, _party_mon("BUOY", 40))])
    assert "assumed_moves" not in p
    assert [(r["move"], r["goes_first"]) for r in p["theirs"]] == [("Quick Attack", 1), ("Bite", 0)]
    # we are faster: 1, naming the foe's priority move that still goes first, with the range
    assert p["mine"][0]["goes_first"] == 1 and p["mine"][0]["goes_first_range"] == [0, 1]
    assert p["mine"][0]["goes_first_unless"] == "the foe uses Quick Attack (priority +1)"
    assert p["order"]["basis"] == {"you": p["mine"][0]["move"], "foe": "Bite"}
    for row in p["switch_ins"]:
        assert "first" not in row and all("goes_first" in r for r in row["theirs"])


def test_a_foe_move_at_0_pp_does_not_count_for_our_goes_first():
    """The PP is read from RAM: the foe cannot use its 0-PP Quick Attack."""
    foe = bmon(2, moves=(QUICK_ATTACK, BITE), spe=10)
    foe.moves[0]["pp"] = 0
    p = _preview(state(bmon(1, moves=(3,), spe=90), foe))
    assert "no_pp" in p["theirs"][0] and p["mine"][0]["goes_first"] == 1


def test_a_foe_row_goes_first_against_any_of_our_moves_not_only_our_basis():
    """Our basis is a priority move; we also have Tackle, which the faster foe outspeeds."""
    p = _preview(state(bmon(1, moves=(EXTREME_SPEED, 1), spe=10), bmon(2, moves=(1,), spe=90)))
    assert p["order"]["basis"]["you"] == "Extreme Speed"
    assert p["theirs"][0]["goes_first"] == 1 and p["theirs"][0]["goes_first_range"] == [0, 1]


def test_a_foe_priority_ko_is_warned_when_only_our_basis_outprioritises_it():
    """Our basis Extreme Speed goes before the foe's Quick Attack; picking Tackle does not."""
    p = _preview(state(bmon(1, moves=(EXTREME_SPEED, 1), spe=90, hp=10), bmon(2, moves=(QUICK_ATTACK,), spe=10)))
    assert p["order"]["basis"]["you"] == "Extreme Speed"
    assert any("Quick Attack" in x and "goes first" in x and "KO" in x for x in p["warnings"])


def test_doubles_rows_carry_no_goes_first_unless(monkeypatch):
    """The foe has a priority move beside Tackle, so the singles pass under each doubles row writes `goes_first_unless`."""
    monkeypatch.setitem(d.MOVES, 7, replace(d.MOVES[5], id=7, name="Quick Attack", priority=1))
    out = d.preview(d.field_state(left=d.mon("Gale", moves=(1,), spe=99),
                                  foe_left=d.mon("FoeA", moves=(1, 7), spe=10)))
    rows = [v for rs in out["mine"].values() for r in rs for v in r["vs"].values()]
    assert rows and not any("goes_first_unless" in r for r in rows)


def test_doubles_rows_carry_no_singles_goes_first():
    out = d.preview(d.field_state(foe_left=d.mon("FoeA", moves=(1, 5))), bench=[(2, _party_mon("BUOY", 40))])
    rows = [v for rs in out["mine"].values() for r in rs for v in r["vs"].values()]
    rows += [v for rs in out["theirs"].values() for r in rs for v in r["vs"].values()]
    rows += [x for s in out["switch_ins"] for rs in s["theirs"].values() for x in rs]
    assert rows and not any(r.keys() & {"goes_first", "goes_first_range", "goes_first_unknown"} for r in rows)
    # the foe's moves unread: the singles pass marks ours goes_first_unknown, doubles strips it too
    out = d.preview(d.field_state(foe_left=d.mon("FoeA", moves=())))
    rows = [v for rs in out["mine"].values() for r in rs for v in r["vs"].values()]
    assert rows and not any(r.keys() & {"goes_first", "goes_first_range", "goes_first_unknown"} for r in rows)


def test_doubles_rows_carry_no_pp_and_blocked():
    foe = d.mon("FoeA", moves=(1, 5))
    foe.moves[0]["pp"] = 0
    me = d.mon("Gale", moves=(1, 5))
    me.moves[0]["pp"] = 0
    out = d.preview(d.field_state(left=me, foe_left=foe))
    theirs = out["theirs"]["foe_left"][0]["vs"]["left"]
    assert theirs["no_pp"] is True and "maxPct" in theirs
    assert d._row(out, "left", "Tackle")["vs"]["foe_left"]["blocked"] == "no PP left"


def test_unread_foe_moves_are_not_we_go_first():
    """Review of item a: with the foe's moves unread our faster row showed goes_first 1."""
    p = _preview(state(bmon(1, moves=(3,), spe=90), bmon(2, moves=(), spe=10)))
    assert p["mine"][0]["goes_first"] == 0 and p["mine"][0]["goes_first_unknown"] is True
    known = _preview(state(bmon(1, moves=(3,), spe=90), bmon(2, moves=(1,), spe=10)))
    assert known["mine"][0]["goes_first"] == 1 and "goes_first_unknown" not in known["mine"][0]


def test_our_flinch_is_judged_against_the_foes_fastest_usable_move():
    """Review of item b: our Bite goes before the foe's basis Surf but not before its Quick Attack."""
    p = _preview(state(bmon(1, moves=(BITE,), spe=50), bmon(2, moves=(10, QUICK_ATTACK), spe=10)))
    assert p["order"]["basis"]["foe"] == "Surf"
    assert not any("Bite" in r for r in p["act"]["foe"]["reasons"])


def test_a_priority_0_ko_is_warned_against_our_only_focus_punch():
    """Review of item c: our only move Focus Punch (-3); the slower foe's Tackle goes first and can KO."""
    p = _preview(state(bmon(1, moves=(FOCUS_PUNCH,), spe=90, hp=10), bmon(2, moves=(1,), spe=10)))
    assert any("Tackle" in x and "goes first and can KO" in x for x in p["warnings"])
    plain = _preview(state(bmon(1, moves=(1,), spe=90, hp=10), bmon(2, moves=(1,), spe=10)))
    assert not any("goes first and can KO" in x for x in plain["warnings"])


def test_a_priority_0_ko_is_not_warned_when_we_also_carry_a_faster_move():
    """Task 7 review: our Tackle and Focus Punch, we are faster: the foe's Tackle does not outprioritise us."""
    p = _preview(state(bmon(1, moves=(1, FOCUS_PUNCH), spe=90, hp=10), bmon(2, moves=(1,), spe=10)))
    assert not any("goes first and can KO" in x for x in p["warnings"])
    qa = _preview(state(bmon(1, moves=(1, EXTREME_SPEED), spe=90, hp=10), bmon(2, moves=(QUICK_ATTACK,), spe=10)))
    assert any("Quick Attack" in x and "goes first and can KO" in x for x in qa["warnings"])


def test_unread_foe_moves_claim_no_flinch_from_our_fake_out():
    """Task 7 review: with the foe's moves unread our Fake Out and Bite are not said to go first."""
    p = _preview(state(bmon(1, moves=(FAKE_OUT, BITE), spe=90), bmon(2, moves=(), spe=10)), _cond(turn=1))
    assert not any(n in r for r in p["act"]["foe"]["reasons"] for n in ("Fake Out", "Bite"))
    bite = next(r for r in p["mine"] if r["move"] == "Bite")
    assert "30% flinch (only if you move first)" in bite["effects"]
    known = _preview(state(bmon(1, moves=(BITE,), spe=90), bmon(2, moves=(1,), spe=10)))
    assert "30% flinch" in known["mine"][0]["effects"]


QA_PLUS_1 = "the foe uses Quick Attack (priority +1)"


@pytest.mark.parametrize("mine, theirs, spe, pp, first, why, unless", [
    (3, (QUICK_ATTACK, BITE), 10, 10, 1, None, QA_PLUS_1),           # faster, but for the one priority move
    (3, (QUICK_ATTACK, EXTREME_SPEED), 10, None, 0,
     "the foe's Quick Attack (priority +1), Extreme Speed (priority +2)", None),
    (QUICK_ATTACK, (EXTREME_SPEED,), 10, 10, 0, "the foe's Extreme Speed (priority +2)", None),
    (QUICK_ATTACK, (QUICK_ATTACK,), 10, 10, 1, None, None),          # we are faster in the same bracket
    (3, (BITE,), 10, 10, 1, None, None), (3, (QUICK_ATTACK, BITE), 10, 0, 1, None, None),
    (3, (QUICK_ATTACK,), 90, 10, 0, None, None),                     # its Speed says it already
    (3, (QUICK_ATTACK, BITE), 90, 10, 0, None, None),                # slower: 0 is the truth, nothing to except
    (3, (QUICK_ATTACK,), 50, 10, 0, None, None),
    (3, (QUICK_ATTACK, BITE), 50, 10, 0.5, None, QA_PLUS_1),         # a Speed tie
    (QUICK_ATTACK, (QUICK_ATTACK, BITE), 90, 10, 1, None, QA_PLUS_1),    # our priority, slower in its bracket
    (FOCUS_PUNCH, (BITE,), 10, 10, 0, None, None), (3, (), 10, 10, 0, None, None)])
def test_goes_first_is_the_equal_priority_answer_with_the_priority_moves_named(mine, theirs, spe, pp, first, why, unless):
    foe = bmon(2, moves=theirs, spe=spe)
    if theirs:
        foe.moves[0]["pp"] = pp
    row = _preview(state(bmon(1, moves=(mine,), spe=50), foe))["mine"][0]
    assert (row["goes_first"], row.get("goes_first_why"), row.get("goes_first_unless")) == (first, why, unless)


def test_in_trick_room_the_slower_one_goes_first_unless_a_priority_move():
    p = _preview(state(bmon(1, moves=(3,), spe=10), bmon(2, moves=(QUICK_ATTACK, BITE), spe=90), fld(trick_room=True)))
    assert p["mine"][0]["goes_first"] == 1 and p["mine"][0]["goes_first_unless"] == QA_PLUS_1
    p = _preview(state(bmon(1, moves=(3,), spe=90), bmon(2, moves=(QUICK_ATTACK, BITE), spe=10), fld(trick_room=True)))
    assert p["mine"][0]["goes_first"] == 0 and "goes_first_unless" not in p["mine"][0]
