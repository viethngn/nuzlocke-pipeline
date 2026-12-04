"""D-345, checked independently: the singles switch check (_check_switch) through doubles' _check_slot."""
from pipeline.nuzlocke.ledger import RunLedger
from tests.helpers.fake_battle import bmon
from tests.test_actor import PARTY4, mk, simple_turn
from tests.test_actor_switch import HOT, KNOWN, pm_nodes

ON_FIELD = (HOT, 255)            # PARTY4[0], HOTWINGS, on the field


def _actor(party=None, dead=(), nodes=None, start="act", player=None):
    party = [dict(p) for p in (party or PARTY4)]
    f, a = mk(nodes or simple_turn(), start, known=KNOWN, party=party, party_menu=True,
              player=player or bmon(255, personality=HOT))
    led = RunLedger()
    for i in dead:
        led.dead[led.key(party[i])] = f"e{i}"
    a.run_ledger = lambda: led
    return f, a


def test_each_refusal_names_what_is_wrong():
    egg = dict(PARTY4[2], nickname="EGG", is_egg=True)
    f, a = _actor(party=[*PARTY4, egg])
    assert a._check_switch(1, ON_FIELD) == ("illegal_action", "SIDEKICK has fainted")         # 0 HP, not in the ledger
    assert a._check_switch(3, ON_FIELD) == ("illegal_action", "switch: party slot 3 is an Egg")
    assert a._check_switch(4, ON_FIELD) == ("illegal_action", "switch: party slot 4 is empty")
    assert a._check_switch(0, ON_FIELD) == ("illegal_action", "HOTWINGS is already on the field")
    for bad in (6, -1, True, "2"):
        assert a._check_switch(bad, ON_FIELD) == ("illegal_action", f"party slot {bad!r} is not 0-5")
    assert a._check_switch(2, ON_FIELD) is None                                              # living, healthy: allowed


def test_dead_by_the_rules_wins_over_fainted_and_a_living_member_beside_the_dead_is_allowed():
    f, a = _actor(dead=(1, 2))
    assert a._check_switch(1, ON_FIELD) == ("rule_blocked", "SIDEKICK is dead by the rules")   # 0 HP and dead
    assert a._check_switch(2, ON_FIELD) == ("rule_blocked", "BENCHED is dead by the rules")    # HP 15, dead
    f, a = _actor(dead=(1,))
    assert a._check_switch(2, ON_FIELD) is None


def test_an_unreadable_ledger_falls_back_to_hp():
    f, a = _actor()
    a.run_ledger = lambda: (_ for _ in ()).throw(OSError("ledger unreadable"))
    assert a._check_switch(2, ON_FIELD) is None and a._check_switch(1, ON_FIELD)[1] == "SIDEKICK has fainted"


def test_forced_switch_at_the_party_menu_refuses_a_revived_dead_one_with_the_party_and_no_press():
    f, a = _actor(dead=(2,), nodes=pm_nodes(), start="pm", player=bmon(hp=0, personality=HOT))
    r = a.battle_turn({"switch": 2})
    assert (r["status"], r["reason"]) == ("failed", "rule_blocked"), r
    assert r["hint"] == "BENCHED is dead by the rules; party now: see `party`" and r["party"]
    assert f.presses == []


def test_forced_switch_to_a_living_one_still_goes_through():
    f, a = _actor(dead=(1,), nodes=pm_nodes(), start="pm", player=bmon(hp=0, personality=HOT))
    r = a.battle_turn({"switch": 2})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
