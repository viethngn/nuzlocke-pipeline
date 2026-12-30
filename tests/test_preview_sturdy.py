"""Live-run item 100: Sturdy / Focus Sash / Focus Band leave a full-HP target at 1 HP after one hit that would KO it."""
from types import SimpleNamespace as NS

from pipeline.battle.preview import battle_preview, switch_warning
from pipeline.battle.preview_doubles import _ally_ko, _together
from pipeline.exec.grind import one_shot
from pipeline.rom.tables import Move
from tests.test_preview import MOVES, PHYS, T, FakeCalc, bmon, state

SURF = 10       # FakeCalc: 90 power -> 153-180% of max HP


def _mine(foe, me=None, calc=None):
    return battle_preview(state(me or bmon(1, moves=(SURF,)), foe), T, calc or FakeCalc())["mine"][0]


def test_geodude_case_full_hp_sturdy_survives_at_1_and_no_ohko():
    r = _mine(bmon(3, moves=(1,), ability="Sturdy", hp=40))
    assert r["survives_at_1"] == "Sturdy" and "OHKO" not in r["ko"].replace("no OHKO", "")
    assert r["ko"].startswith("no OHKO") and "guaranteed 2HKO" in r["ko"]
    assert r["maxPct"] == 180.0                     # the roll stays: it is the hit that is floored


def test_sturdy_below_full_hp_kos():
    r = _mine(bmon(3, moves=(1,), ability="Sturdy", hp=39))
    assert "survives_at_1" not in r and "may_survive_at_1" not in r and r["ko"] == "3HKO"


def test_a_multi_hit_move_breaks_sturdy_and_sash():
    class MultiCalc(FakeCalc):
        def calc(self, a, d, m, field=None):
            return {"minPct": 120.0, "maxPct": 300.0, "koChance": {"text": "guaranteed OHKO"}, "hits": [2, 5]}
    for kw in ({"ability": "Sturdy"}, {"item": "Focus Sash", "ability": ""}):
        r = _mine(bmon(3, moves=(1,), hp=40, **kw), calc=MultiCalc())
        assert "survives_at_1" not in r and r["ko"] == "guaranteed OHKO"
    MOVES[98] = Move(98, "Double Kick", 2, PHYS, 30, 100, 30, effect_name="EFFECT_HIT", strike_count=2)
    try:
        r = _mine(bmon(3, moves=(1,), ability="Sturdy", hp=40), me=bmon(1, moves=(98,)))
    finally:
        del MOVES[98]
    assert "survives_at_1" not in r


def test_a_mold_breaker_attacker_or_an_ability_ignoring_move_kos():
    r = _mine(bmon(3, moves=(1,), ability="Sturdy"), me=bmon(1, moves=(SURF,), ability="Mold Breaker"))
    assert "survives_at_1" not in r and "may_survive_at_1" not in r
    MOVES[97] = Move(97, "Sunsteel Strike", 9, PHYS, 100, 100, 5, effect_name="EFFECT_HIT")
    try:
        r = _mine(bmon(3, moves=(1,), ability="Sturdy"), me=bmon(1, moves=(97,)))
    finally:
        del MOVES[97]
    assert "survives_at_1" not in r
    # a breaker does not get past a Focus Sash
    r = _mine(bmon(3, moves=(1,), ability="", item="Focus Sash"), me=bmon(1, moves=(SURF,), ability="Mold Breaker"))
    assert r["survives_at_1"] == "Focus Sash"


def test_an_ability_shield_keeps_sturdy_against_a_breaker_and_an_unread_attacker():
    foe = bmon(3, moves=(1,), ability="Sturdy", item="Ability Shield")
    for ability in ("Mold Breaker", ""):
        assert _mine(foe, me=bmon(1, moves=(SURF,), ability=ability))["survives_at_1"] == "Sturdy"
    MOVES[96] = Move(96, "Sheer Cold", 16, 1, 1, 30, 5, effect_name="EFFECT_OHKO")
    try:
        me = bmon(1, moves=(96,), ability="Mold Breaker")
        assert _mine(foe, me=me)["maxPct"] == 0
        assert _mine(bmon(3, moves=(1,), ability="Sturdy"), me=me)["maxPct"] == 100
    finally:
        del MOVES[96]


def test_focus_band_never_promises_a_ko_and_is_never_relied_on():
    r = _mine(bmon(3, moves=(1,), ability="", item="Focus Band", hp=30))
    assert "survives_at_1" not in r and r["may_survive_at_1"].startswith("Focus Band")
    assert "unless" in r["ko"]
    assert one_shot({"theirs": [r]}, NS(hp=30, max_hp=40))


def _theirs_vs(me, foe_ability):
    p = battle_preview(state(me, bmon(3, moves=(SURF,), ability=foe_ability)), T, FakeCalc())
    return p["theirs"][0]


def test_our_sturdy_lead_is_not_warned_only_when_every_fact_is_read():
    me = bmon(1, moves=(1,), ability="Sturdy", hp=40)
    r = _theirs_vs(me, "Rock Head")
    assert r["survives_at_1"] == "Sturdy"
    assert not one_shot({"theirs": [r]}, NS(hp=40, max_hp=40))
    assert switch_warning([r], "ROCK", 40, 40) is None
    # the foe's ability unread: it may be a breaker, the KO warning stays
    r = _theirs_vs(me, "")
    assert "survives_at_1" not in r and "Sturdy" in r["may_survive_at_1"]
    assert one_shot({"theirs": [r]}, NS(hp=40, max_hp=40)) and "can KO" in switch_warning([r], "ROCK", 40, 40)
    # not at full HP
    r = _theirs_vs(bmon(1, moves=(1,), ability="Sturdy", hp=39), "Rock Head")
    assert "survives_at_1" not in r and one_shot({"theirs": [r]}, NS(hp=39, max_hp=40))


def test_doubles_together_still_kos_through_sturdy_and_an_ally_hit_is_floored():
    a = {"move": "Surf", "maxPct": 180.0, "critMaxPct": 270.0, "survives_at_1": "Sturdy"}
    b = {"move": "Tackle", "maxPct": 5.0, "critMaxPct": 7.5}
    assert "together can KO" in _together({"foe_left": [a], "foe_right": [b]},
                                           {"foe_left": "Geodude", "foe_right": "Zubat"}, "ROCK", 40, 40)
    # the second foe does nothing: the floored hit alone leaves it at 1 HP
    assert _together({"foe_left": [a], "foe_right": [dict(b, maxPct=0.0, critMaxPct=0.0)]},
                     {"foe_left": "Geodude", "foe_right": "Zubat"}, "ROCK", 40, 40) is None
    assert _ally_ko(a, "your A", "Surf", "your B", NS(hp=40, max_hp=40)) is None
