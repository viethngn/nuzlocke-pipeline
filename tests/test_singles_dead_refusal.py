"""Issue 404: in a single battle, an active Pokemon dead by the rules (revived, HP > 0) may only switch out."""
from pipeline.nuzlocke.ledger import RunLedger
from tests.helpers.fake_battle import bmon
from tests.test_actor import PARTY4, mk, simple_turn

ACTIVE = PARTY4[0]["personality"]


def _actor(dead_slot=0, ledger=True):
    party = [dict(p) for p in PARTY4]
    f, a = mk(simple_turn(), party=party, player=bmon(255, personality=ACTIVE))
    if ledger:
        led = RunLedger()
        led.dead[led.key(party[dead_slot])] = "e1"
        a.run_ledger = lambda: led
    return f, a


def test_dead_active_move_is_refused_with_nothing_pressed():
    f, a = _actor()
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"]) == ("failed", "rule_blocked"), r
    assert "dead by the rules" in r["hint"] and "switch" in r["hint"]
    assert f.presses == []


def test_dead_active_item_is_refused_with_nothing_pressed():
    f, a = _actor()
    r = a.battle_turn({"item": "Potion", "target": 0})
    assert (r["status"], r["reason"]) == ("failed", "rule_blocked"), r
    assert f.presses == []


def test_dead_active_may_switch_to_a_living_member():
    f, a = _actor()
    r = a.battle_turn({"switch": 2})
    assert r["reason"] != "rule_blocked", r          # not_discovered here: the fake has no party menu


def test_living_active_move_is_unaffected():
    f, a = _actor(dead_slot=2)                       # a bench member is dead, the active one lives
    r = a.battle_turn({"move": 0})
    assert r["status"] == "done" and r["reason"] == "turn", r
    assert f.presses


def test_no_ledger_no_refusal():
    f, a = _actor(ledger=False)
    r = a.battle_turn({"move": 0})
    assert r["status"] == "done" and r["reason"] == "turn", r


def test_dead_member_sharing_the_personality_but_not_the_species_does_not_block_the_active():
    party = [dict(p) for p in PARTY4]
    party[0]["species"] = 300                        # dead Ninjask-alike; the living active (species 255) shares its personality
    f, a = mk(simple_turn(), party=party, player=bmon(255, personality=ACTIVE))
    led = RunLedger()
    led.dead[led.key(party[0])] = "e1"
    a.run_ledger = lambda: led
    r = a.battle_turn({"move": 0})
    assert r["status"] == "done" and r["reason"] == "turn", r
    assert f.presses


def test_switching_in_a_revived_member_dead_by_the_rules_is_refused():
    f, a = _actor(dead_slot=2)                       # BENCHED: dead in the ledger, HP > 0 after a scripted heal
    r = a.battle_turn({"switch": 2})
    assert (r["status"], r["reason"]) == ("failed", "rule_blocked"), r
    assert "dead by the rules" in r["hint"] and f.presses == []
