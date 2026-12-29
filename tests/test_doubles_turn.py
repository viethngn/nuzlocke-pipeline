"""Task 12: a whole double-battle turn (orders, back-out, forced replacements) on the four-battler fake.

A or B only on a screen, seat and cursor just read and recognised; anything else stops and says what the game holds.
"""
from types import SimpleNamespace as NS

import pytest

from pipeline.battle.actor import BattleActor
from tests.helpers.fake_battle import WONT, FakeBattle, bmon, both_paths, make_profile, text  # noqa: F401
from tests.test_actor_switch import REFUSALS, able
from tests.test_doubles_entry import KNOWN, PARTY, Tables, mon

pytestmark = pytest.mark.usefixtures("both_paths")

TACKLE_L = {"pos": "left", "move": 0, "target": "foe_right"}
TACKLE_R = {"pos": "right", "move": 0, "target": "foe_left"}
POTION_L = {"pos": "left", "item": "Potion", "target": 2}


def nodes(**extra):
    """Left: FIGHT -> Tackle -> picker (Right to foe_right) -> right: FIGHT -> Tackle -> picker -> two pages."""
    n = {"act": {"ctrls": {0: "act"}, "text": "What will\nGALE do?", "cursor": {"name": "act", "kind": "grid"},
                 "on": {"A": lambda f: {0: "move", 1: "bag"}.get(f.vals["act"]), "B": "act"}},
         "move": {"ctrls": {0: "move"}, "cursor": {"name": "move", "kind": "grid"}, "on": {"A": "tgt", "B": "act"}},
         "tgt": {"ctrls": {0: "tgt"}, "cursor": {"name": "tgt", "kind": "battler", "ring": [1, 3, 2]},
                 "set": {"tgt": 1}, "on": {"A": "w2", "B": "move"}},
         "w2": {"text": "What will\nKNOT do?", "auto": (20, "act2")},
         "act2": {"ctrls": {2: "act"}, "text": "What will\nKNOT do?", "cursor": {"name": "act2", "kind": "grid"},
                  "on": {"A": lambda f: {0: "move2", 2: "pm2"}.get(f.vals["act2"]), "B": "act"}},
         "move2": {"ctrls": {2: "move"}, "cursor": {"name": "move2", "kind": "grid"}, "on": {"A": "tgt2", "B": "act2"}},
         "tgt2": {"ctrls": {2: "tgt"}, "cursor": {"name": "tgt", "kind": "battler", "ring": [1, 3, 0]},
                  "set": {"tgt": 1}, "on": {"A": "t1", "B": "move2"}},
         "t1": text("GALE used\nTackle!", "t2"),
         "t2": text("KNOT used\nTackle!", "nxt"),
         "nxt": {"ctrls": {0: "act"}, "text": "What will\nGALE do?", "on": {}},
         # the left's Potion: BAG -> Items -> USE -> party menu (A on TIDE, slot 2)
         "bag": {"cb2": "bag", "cursor": [{"name": "pocket", "kind": "hlist", "max": 4},
                                          {"name": "icur", "kind": "list", "max": 0}], "on": {"A": "bagsub", "B": "act"}},
         "bagsub": {"cb2": "bag", "vartext": "POTION is\nselected.", "on": {"A": "pmi", "B": "bag"}},
         "pmi": {"cb2": "party", "text": "", "cursor": {"name": "pcur", "kind": "ring", "ring": [0, 1, 2, 7]},
                 "on": {"A": lambda f: "w2" if f.vals["pcur"] == 2 else "bad"}},
         "pmno": {"cb2": "party", "text": "", "printer": WONT + 25, "on": {"A": "bag"}},
         # the right's switch: POKéMON -> party menu for battler 2 -> SEND OUT
         "pm2": {"cb2": "party", "ctrls": {2: "psel"}, "cursor": {"name": "pcur", "kind": "ring", "ring": [0, 1, 2, 7]},
                 "on": {"A": lambda f: "sub2" if f.vals["pcur"] == 2 else "bad"}},
         "sub2": {"cb2": "party", "ctrls": {2: "psel"}, "sub": [16, 0, 7], "set": {"scur": 0},
                  "cursor": {"name": "scur", "kind": "list", "max": 2}, "on": {"A": "t1"}},
         "bad": {"cb2": "party", "on": {}},
         "over": {"cb2": "over"}}
    n.update(extra)
    return n


def mk(n, start="act", *, party=None, player=None, ally=None, items=None, profile=None, **kw):
    f = FakeBattle(n, start, trainer=kw.pop("trainer", True), double=True,
                   party=[dict(p) for p in (party or PARTY)],
                   player=player or mon("Gale", 0xA0, (1, 3, 4, 107)), foe=mon("FoeA", 0xB0),
                   ally=ally or mon("Knot", 0xA2), foe2=mon("FoeB", 0xB2), items=items, **kw)
    p = profile or make_profile(KNOWN, doubles=True, show=True, party_menu=True, bag=True, items=True)
    return f, BattleActor(f, p, Tables(), reader=f.reader)


def test_full_turn_two_moves():
    f, a = mk(nodes())
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert r["entered"] == ["left", "right"] and r["format"] == "double"
    assert f.keys() == ["A", "A", "Right", "A", "A", "A", "A", "A", "A"] and not f.unexpected
    assert ("tgt", "A") in f.presses and ("tgt2", "A") in f.presses and f.cur == "nxt"
    assert "GALE used Tackle!" in r["hint"] and "KNOT used Tackle!" in r["hint"]      # the turn's pages were paged


def test_refusals_press_nothing():
    f, a = mk(nodes())
    for action, reason in (({"move": 0}, "bad_action"), ({"run": True}, "bad_action"),
                           ({"orders": [TACKLE_L]}, "illegal_action"),                       # no order for right
                           ({"orders": [TACKLE_L, {"pos": "right", "move": 1}]}, "illegal_action"),   # empty slot
                           ({"orders": [POTION_L, TACKLE_R]}, "illegal_action")):            # no Potion in the bag
        r = a.battle_turn(action)
        assert (r["status"], r["reason"]) == ("failed", reason), (action, r)
        if reason == "illegal_action":
            assert r["refused"] and "nothing was pressed" in r["hint"], r
    assert f.presses == []


def test_unknown_item_order_says_nothing_was_pressed_once():
    f, a = mk(nodes())
    r = a.battle_turn({"orders": [{"pos": "left", "item": "Moon Dust", "target": 2}, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("failed", "illegal_action"), r
    assert r["refused"][0]["reason"] == "unknown_item" and r["hint"].count("nothing was pressed") == 1, r["hint"]
    assert f.presses == []


def test_second_order_fails_backs_out_to_left_menu():
    n = nodes()
    n["tgt2"]["cursor"]["ring"] = [1, 0]                    # the right's picker never reaches foe_right
    f, a = mk(n)
    r = a.battle_turn({"orders": [TACKLE_L, {"pos": "right", "move": 0, "target": "foe_right"}]})
    assert (r["status"], r["reason"]) == ("failed", "menu_desync"), r
    assert r["entered"] == ["left"] and r["held"] == [] and r["at"] == {"pos": "left", "phase": "action_menu"}
    assert ("tgt2", "A") not in f.presses and f.presses[-3:] == [("tgt2", "B"), ("move2", "B"), ("act2", "B")]
    assert f.cur == "act"


def test_left_item_held_when_b_is_ignored():
    n = nodes()
    n["tgt2"]["cursor"]["ring"] = [1, 0]
    n["act2"]["on"]["B"] = "act2"                           # the game keeps the left's item: B does nothing
    f, a = mk(n, vals={"act": 0}, items=[(28, 3)])
    r = a.battle_turn({"orders": [POTION_L, {"pos": "right", "move": 0, "target": "foe_right"}]})
    assert (r["status"], r["reason"]) == ("failed", "menu_desync"), r
    assert r["entered"] == ["left"] and r["held"] == ["left"] and r["at"] == {"pos": "right", "phase": "action_menu"}
    assert "kept" in r["hint"] and f.presses[-1] == ("act2", "B") and f.cur == "act2"


def test_unidentified_screen_gets_no_b():
    n = nodes()
    n["move2"]["on"]["A"] = "mystery"
    n["mystery"] = {"cb2": "mystery"}
    f, a = mk(n)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("failed", "menu_desync"), r
    assert r["held"] == ["left"] and "B" not in f.keys() and f.cur == "mystery"


def test_right_menu_at_call_start_backs_out_then_enters():
    f, a = mk(nodes(), start="act2")                        # a held left order from earlier: B cancels it first
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert f.presses[0] == ("act2", "B") and f.keys()[1:] == ["A", "A", "Right", "A", "A", "A", "A", "A", "A"]


def test_turn_done_at_either_seat_menu():
    f, a = mk(nodes(), start="act2")
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"]) == ("done", "turn") and f.presses == [], r
    n = nodes()
    n["nxt"]["ctrls"] = {2: "act"}                          # next turn starts at the right's menu (left recharging)
    f, a = mk(n)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("done", "turn") and f.cur == "nxt", r


def test_menu_reopened_with_no_turn_text_is_a_desync():
    n = nodes()
    n["tgt2"]["on"]["A"] = "nxt"                            # the left's menu again, no turn played
    f, a = mk(n)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("failed", "menu_desync"), r
    assert f.presses[-1] == ("tgt2", "A")
    assert r["held"] == [] and r["unknown"] == ["left", "right"], r       # the left's menu again: neither is sure


def test_right_menu_reopened_after_the_orders_holds_the_left_only():
    n = nodes()
    n["tgt2"]["on"]["A"] = "again"
    n["again"] = {"ctrls": {2: "act"}, "text": "What will\nKNOT do?", "on": {}}
    f, a = mk(n)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("failed", "menu_desync"), r
    assert r["entered"] == ["left", "right"] and r["held"] == ["left"] and r["unknown"] == ["right"], r


def test_desync_after_the_turn_played_holds_nothing():
    n = nodes()
    n["t2"] = text("KNOT used\nTackle!", "mm")
    n["mm"] = {"ctrls": {0: "move"}, "on": {}}               # a move menu after the turn that B does not leave
    f, a = mk(n)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("failed", "menu_desync"), r
    assert r["held"] == [] and "unknown" not in r, r


def test_bridge_error_after_the_orders_leaves_them_unknown(monkeypatch):
    from pipeline.emu.client import BridgeTimeout
    f, a = mk(nodes())

    def dead(call, scr):
        raise BridgeTimeout("paused")
    monkeypatch.setattr(a, "_on_double", dead)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("failed", "bridge_error"), r
    assert r["held"] == [] and r["unknown"] == ["left", "right"], r


# Seaglass, live (Task 15): the refusal text waits for A; one A brings the seat's move menu back
BELCH = "Belch cannot\nbe used!"


def refused_right(**extra):
    n = nodes(ref2=text(BELCH, "move2"), **extra)
    n["tgt2"]["on"]["A"] = "ref2"
    return n


def late_refused_right():
    n = refused_right(late={"text": "", "auto": (70, "ref2")})    # after _after_move's poll: the drive reads it
    n["tgt2"]["on"]["A"] = "late"
    return n


def test_right_refused_one_a_then_backs_out_to_the_left():
    for n in (refused_right(), late_refused_right()):
        f, a = mk(n)
        r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
        assert (r["status"], r["reason"]) == ("failed", "move_refused"), r
        assert r["entered"] == ["left"] and r["held"] == [] and "unknown" not in r, r
        assert r["at"] == {"pos": "left", "phase": "action_menu"} and f.cur == "act", r
        assert "right" in r["hint"] and "Belch cannot be used!" in r["hint"] and "Tackle" in r["hint"], r
        assert f.presses.count(("ref2", "A")) == 1
        assert f.presses[f.presses.index(("ref2", "A")) + 1:] == [("move2", "B"), ("act2", "B")], f.presses


def test_left_refused_one_a_then_its_menu():
    n = nodes(ref=text("GALE can't use\nTackle after the taunt!", "move"))
    n["tgt"]["on"]["A"] = "ref"
    f, a = mk(n)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("failed", "move_refused"), r
    assert r["entered"] == [] and r["held"] == [] and "unknown" not in r and f.cur == "act", r
    assert f.presses[f.presses.index(("ref", "A")):] == [("ref", "A"), ("move", "B")], f.presses


def test_text_not_a_refusal_gets_no_a():
    n = nodes(odd={"text": "Something\nhappened!", "on": {}})
    n["tgt"]["on"]["A"] = "odd"
    f, a = mk(n)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("failed", "menu_desync"), r
    assert f.presses[-1] == ("tgt", "A") and ("odd", "A") not in f.presses


def test_refusal_a_without_a_menu_back_says_what_is_unknown():
    n = refused_right(limbo={"text": ""})
    n["ref2"] = text(BELCH, "limbo")
    f, a = mk(n)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("failed", "move_refused"), r
    assert r["held"] == ["left"] and r["unknown"] == ["right"], r
    assert f.presses[-1] == ("ref2", "A") and f.presses.count(("ref2", "A")) == 1 and "B" not in f.keys()


def test_advance_on_a_leftover_refusal_text_is_not_a_turn():
    f, a = mk(refused_right(), start="ref2")
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"]) == ("failed", "move_refused"), r
    assert r["held"] == [] and r["at"] == {"pos": "left", "phase": "action_menu"} and f.cur == "act", r
    assert f.presses == [("ref2", "A"), ("move2", "B"), ("act2", "B")], f.presses


def test_advance_on_turn_text_that_reads_like_a_refusal_is_a_turn():
    n = nodes(tt={"text": "FOEA fell for\nthe taunt!", "auto": (30, "nxt")})    # turn text: it does not wait
    f, a = mk(n, start="tt")
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"]) == ("done", "turn") and f.presses == [], r


def test_advance_first_call_sets_format_and_feeds_field_tracker():
    n = nodes(f1=text("Foe FOEB\nfainted!", "nxt"))
    f, a = mk(n, start="f1")
    f.foe2 = bmon(3, moves=(1, 0, 0, 0), pp=(10, 0, 0, 0), hp=0, name="FoeB", types=(1, 1, 10), personality=0xB2)
    assert a._format is None
    r = a.battle_turn({"advance": True})
    assert a._format == "double" and (r["status"], r["reason"]) == ("done", "turn"), r
    ko = [e for e in r["new_events"] if e["type"] == "ko"]
    assert ko and ko[0]["pos"] == "foe_right" and ko[0]["personality"] == 0xB2, r["new_events"]


def test_struggle_text_between_seats_keeps_the_order_held():
    n = nodes()
    n["act"]["on"]["A"] = lambda f: "nomoves" if f.vals["act"] == 0 else None
    n["nomoves"] = {"text": "GALE has no\nmoves left!", "auto": (40, "w2")}
    left = bmon(3, moves=(1, 3, 0, 0), pp=(0, 0, 0, 0), name="Gale", types=(1, 1, 10), personality=0xA0)
    f, a = mk(n, player=left)
    r = a.battle_turn({"orders": [{"pos": "left", "move": 0}, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("done", "turn") and r["entered"] == ["left", "right"], r


def test_encore_the_left_order_is_forced_and_the_turn_plays():
    n = nodes()
    n["act"]["on"]["A"] = lambda f: "w2" if f.vals["act"] == 0 else None     # FIGHT: no move menu (Encore)
    f, a = mk(n)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("done", "turn") and r["entered"] == ["left", "right"], r
    assert r["forced"]["positions"] == ["left"] and "move" not in f.visited, r


def test_no_move_menu_and_nothing_after_it_hold_unknown_in_the_turn_result():
    n = nodes()
    n["act"]["on"]["A"] = lambda f: "limbo" if f.vals["act"] == 0 else None
    n["limbo"] = {"text": "", "on": {"B": "limbo"}}
    f, a = mk(n)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert r["status"] == "failed" and r["unknown"] == ["left"] and r["entered"] == [], r
    assert "unknown" in r["hint"]


# -- forced replacements ----------------------------------------------------------------------------------------

FOUR = PARTY + [dict(nickname="SHELL", species=3, moves=(1, 0, 0, 0), pp=(10, 0, 0, 0), hp=20, max_hp=20, level=5,
                     personality=0xA6)]


def fainted(party):
    return [dict(p, hp=0) if p["personality"] in (0xA0, 0xA2) else dict(p) for p in party]


def pm(b, slot, on_a):
    return {f"pm{b}": {"cb2": "party", "ctrls": {b: "psel"}, "set": {"pcur": 0},
                       "cursor": {"name": "pcur", "kind": "ring", "ring": [0, 1, 2, 3, 7]},
                       "on": {"A": lambda f: f"sub{b}" if f.vals["pcur"] == slot else "bad"}},
            f"sub{b}": {"cb2": "party", "ctrls": {b: "psel"}, "sub": [16, 0, 7], "set": {"scur": 0},
                        "cursor": {"name": "scur", "kind": "list", "max": 2}, "on": {"A": on_a}}}


def bm(pv, hp=18):
    return bmon(3, moves=(1, 0, 0, 0), pp=(10, 0, 0, 0), hp=hp, types=(1, 1, 10), personality=pv)


def sent(**who):
    def go(f):
        for attr, pv in who.items():
            setattr(f, attr, bm(pv))
        return "go"
    return go


def test_two_replacements_in_order():
    n = nodes(f1=text("KNOT fainted!", "pm0"), gap={"text": "", "auto": (30, "pm2")},
              go=text("Go! TIDE and SHELL!", "nxt"))
    n.update(pm(0, 2, "gap"))                               # the game asks left, then right; both go in together
    n.update(pm(2, 3, sent(player=0xA4, ally=0xA6)))
    f, a = mk(n, start="f1", party=fainted(FOUR), player=bm(0xA0, hp=0),
              ally=bm(0xA2, hp=0))
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"]) == ("interrupted", "choose_switch"), r
    assert r["position"] == "left" and r["empty"] == []
    r = a.battle_turn({"switch": 2})
    assert (r["status"], r["reason"]) == ("interrupted", "choose_switch"), r
    assert r["position"] == "right" and r["switched_in"] == {"left": {"nickname": "TIDE", "personality": 0xA4}}
    r = a.battle_turn({"switch": 3})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert r["position"] == "right" and r["switched_in"] == {"right": {"nickname": "SHELL", "personality": 0xA6}}
    assert not f.unexpected and f.cur == "nxt"


def test_second_replacement_cannot_reuse_first():
    n = nodes(gap={"text": "", "auto": (30, "pm2")})
    n.update(pm(0, 2, "gap"))
    n.update(pm(2, 3, "go"))
    f, a = mk(n, start="pm0", party=fainted(FOUR), player=bm(0xA0, hp=0),
              ally=bm(0xA2, hp=0))
    r = a.battle_turn({"switch": 2})
    assert r["position"] == "right", r
    k = len(f.presses)
    r = a.battle_turn({"switch": 2})
    assert (r["status"], r["reason"]) == ("failed", "illegal_action") and "left" in r["hint"], r
    assert len(f.presses) == k


def test_one_left_for_two_empty():
    n = nodes(f1=text("KNOT fainted!", "pm0"), go=text("Go! TIDE!", "nxt"))
    n.update(pm(0, 2, sent(player=0xA4)))
    f, a = mk(n, start="f1", party=fainted(PARTY), player=bm(0xA0, hp=0),
              ally=bm(0xA2, hp=0))
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"]) == ("interrupted", "choose_switch"), r
    assert r["position"] == "left" and r["empty"] == ["right"]
    r = a.battle_turn({"switch": 2})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert r["position"] == "left" and r["switched_in"]["left"]["personality"] == 0xA4


def test_switch_order_switched_in_per_pos():
    f, a = mk(nodes())
    r = a.battle_turn({"orders": [TACKLE_L, {"pos": "right", "switch": 2}]})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert r["switched_in"] == {"right": {"nickname": "TIDE", "personality": 0xA4}} and not f.unexpected


def test_item_order_event():
    n = nodes()
    n["pmi"]["on"]["A"] = lambda f: (setattr(f, "items", [(28, 2)]), "w2")[1] if f.vals["pcur"] == 2 else "bad"
    f, a = mk(n, items=[(28, 3)])
    r = a.battle_turn({"orders": [POTION_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    [ev] = r["item_events"]
    assert ev["item"] == "Potion" and ev["personality"] == 0xA4 and ev["qty"] == {"before": 3, "after": 2}


def test_item_no_effect_backs_out_of_the_bag():
    n = nodes()
    n["pmi"]["on"]["A"] = "pmno"
    f, a = mk(n, items=[(28, 3)])
    r = a.battle_turn({"orders": [POTION_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("failed", "no_effect"), r
    assert f.presses[-2:] == [("pmno", "A"), ("bag", "B")] and f.cur == "act" and r["held"] == []


def test_item_refused_in_other_words_backs_out_of_the_bag():
    n = nodes()
    n["bagsub"]["on"]["A"] = "said"
    n["said"] = {"cb2": "bag", "vartext": "Items cannot be used\nright now!", "on": {"A": "bag"}}
    f, a = mk(n, items=[(28, 3)])
    r = a.battle_turn({"orders": [POTION_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("failed", "refused_by_game"), r
    assert "Items cannot be used right now!" in r["hint"] and "did not come back" not in r["hint"]
    assert f.presses[-2:] == [("said", "A"), ("bag", "B")] and f.cur == "act" and r["held"] == [] and not f.unexpected


# -- what stays refused ------------------------------------------------------------------------------------------

def test_wild_double_still_unsupported():
    f, a = mk(nodes(), trainer=False)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("interrupted", "double_battle_unsupported"), r
    assert "wild" in r["hint"] and f.presses == []


def test_learn_prompt_after_double_battle():
    n = nodes(t2=text("KNOT used\nTackle!", "f1"), f1=text("FOEB fainted!", "lv"),
              lv=text("GALE grew to\nLv. 6!", "try"), **{"try": text("GALE is trying to\nlearn Ember.", "prompt")})
    n["prompt"] = {"ctrl": "yesno", "text": "Delete a move to make\nroom for Ember?", "on": {"A": None, "B": "stop"}}
    n["stop"] = {"ctrl": "yesno", "text": "Stop learning\nEmber?", "on": {"A": "didnt", "B": "prompt"}}
    n["didnt"] = text("GALE did not learn\nEmber.", "fade")
    n["fade"] = {"text": "", "auto": (40, "over")}
    p = make_profile(KNOWN + ("forget",), doubles=True, show=True, party_menu=True, bag=True, items=True,
                     yes_no=True, forget_cursor=True)
    f, a = mk(n, profile=p)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["reason"], r["prompt_kind"]) == ("choice_prompt", "learn_move"), r
    r = a.learn_move(None, "keep my moves")
    assert r["status"] == "done" and r["reason"] == "battle_won", r
    assert [e for e in r["new_events"] if e["type"] == "move_skipped"]


def test_restart_mid_battle_resumes_the_logged_turn():
    """notes 85: a double battle open in the log after a server restart keeps its turn count."""
    f, a = mk(nodes())
    a.log_battle = lambda: {"turn": 3, "steps": [], "complete": True}
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    hits = next(e["hits"] for e in r["new_events"] if e["type"] == "hits")
    assert hits and {h["turn"] for h in hits} == {3} and a.conditions.turn == 4


def test_a_text_page_gets_its_a_only_once_the_printer_waits():
    """As in singles: a page still printing, or one that advances by itself, gets no A; the waiting page one."""
    n = nodes(t1={"text": "GALE used\nTackle!", "pwait": b"\x01\x00", "auto": (40, "t1w")},
              t1w=text("GALE used\nTackle!", "t2", pwait=True),
              t2={"text": "KNOT used\nTackle!", "auto": (60, "nxt")})
    p = make_profile(KNOWN, doubles=True, show=True, party_menu=True, bag=True, items=True, printers=True)
    f, a = mk(n, profile=p)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert f.keys() == ["A", "A", "Right", "A", "A", "A", "A", "A"] and not f.unexpected   # one page A, on t1w
    assert ("t1w", "A") in f.presses and "KNOT used Tackle!" in r["hint"]


def test_the_field_bench_tells_a_shedinja_from_the_ninjask_on_the_field():
    """Shedinja is born with Ninjask's personality: the field Pokemon is matched by personality and species."""
    party = [dict(p) for p in PARTY] + [dict(PARTY[0], nickname="HUSK", species=292)]
    f, a = mk(nodes(), party=party)
    assert [s for s, _ in a._field_bench(a._field())] == [2, 3]


def test_the_level_up_box_held_on_an_idle_printer_gets_its_as_in_doubles():
    """D-057 in doubles too: the stats box waits on the joypad (an idle printer) under the "grew to" line."""
    from pipeline.battle import actor as actor_mod
    n = nodes(t1=text("GALE grew to\nLV. 6!", "box1", pwait=True), box1=text("GALE grew to\nLV. 6!", "box2"),
              box2=text("GALE grew to\nLV. 6!", "nxt"))
    p = make_profile(KNOWN, doubles=True, show=True, party_menu=True, bag=True, items=True, printers=True)
    f, a = mk(n, profile=p)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert f.keys()[7:] == ["A"] * 3 and not f.unexpected and f.frame >= 2 * actor_mod.LEVEL_BOX_FRAMES


def test_a_refusal_gets_its_one_a_only_while_the_printer_waits():
    p = make_profile(KNOWN, doubles=True, show=True, party_menu=True, bag=True, items=True, printers=True)
    n = refused_right()
    n["ref2"]["pwait"] = True
    f, a = mk(n, profile=p)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("failed", "move_refused") and f.presses.count(("ref2", "A")) == 1, r
    n["ref2"]["pwait"] = False                      # read, and not waiting: no A on it
    f, a = mk(n, profile=p)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert r["status"] == "failed" and ("ref2", "A") not in f.presses, r


def test_a_level_up_line_still_printing_is_not_counted_as_held():
    """A "grew to" page printing longer than LEVEL_BOX_FRAMES gets no A while it prints (the review's Minor 3)."""
    from pipeline.battle import actor as actor_mod
    slow = {"text": "GALE grew to\nLV. 6!", "pwait": b"\x01\x00", "auto": (3 * actor_mod.LEVEL_BOX_FRAMES, "box1"),
            "on": {"A": "box1"}}
    n = nodes(t1=slow, box1=text("GALE grew to\nLV. 6!", "box2"), box2=text("GALE grew to\nLV. 6!", "nxt"))
    p = make_profile(KNOWN, doubles=True, show=True, party_menu=True, bag=True, items=True, printers=True)
    f, a = mk(n, profile=p)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert ("t1", "A") not in f.presses and not f.unexpected, f.presses


def test_a_replacement_sharing_the_partners_personality_is_refused_honestly():
    """Shedinja (HUSK) shares Ninjask's (KNOT, on the right) personality: not "already on the field"."""
    party = [dict(PARTY[0], hp=0), PARTY[1], PARTY[2], dict(PARTY[1], nickname="HUSK", species=292, hp=1)]
    n = nodes()
    n.update(pm(0, 3, "go"))
    f, a = mk(n, start="pm0", party=party, player=bm(0xA0, hp=0))
    r = a.battle_turn({"switch": 3})
    assert (r["status"], r["reason"]) == ("failed", "illegal_action") and "shares its personality" in r["hint"], r
    assert f.presses == []


# -- trapped ---------------------------------------------------------------------------------------------------------
def trap_nodes(said="", tag=False):
    """Both seats' switch: POKéMON -> TIDE -> SEND OUT, where the game says `said`, then its list and that seat's menu."""
    n = nodes()
    n["act"]["on"]["A"] = lambda f: {0: "move", 2: "pm"}.get(f.vals["act"])
    for s, b, back in (("", 0, "act"), ("2", 2, "act2")):
        n["pm" + s] = {**n["pm2"], "ctrls": {b: "psel"}, "on": {"A": lambda f, s=s: "sub" + s if f.vals["pcur"] == 2 else "bad"}}
        n["sub" + s] = {**n["sub2"], "ctrls": {b: "psel"}, "on": {"A": "trap" + s if said else "t1"}}
        n["trap" + s] = {"cb2": "party", "ctrls": {b: "psel"}, "text": "", "vartext": said, "on": {"A": "list" + s}}
        n["list" + s] = {"cb2": "party", "ctrls": {b: "psel"}, "text": "Choose a POKéMON.", "on": {"B": back}}
    f, a = mk(n)
    a.tables.ability = lambda i: NS(name={23: "Shadow Tag", 256: "Neutralizing Gas", 0: ""}.get(i, "Blaze"))
    if tag:
        f.foe2 = able(f.foe2, 23)
    elif said:
        f.foe2 = able(f.foe2, 0)          # unread: switch_unknown, still tried
    return f, a


def order_switch(pos):
    return {"orders": [{"pos": "left", "switch": 2}, TACKLE_R] if pos == "left" else [TACKLE_L, {"pos": "right", "switch": 2}]}


@pytest.mark.parametrize("pos", ["left", "right"])
def test_a_certain_trap_is_refused_before_any_press_at_both_seats(pos):
    f, a = trap_nodes(tag=True)
    r = a.battle_turn(order_switch(pos))
    assert (r["status"], r["reason"]) == ("failed", "illegal_action") and f.presses == [], r
    assert [x["pos"] for x in r["refused"]] == [pos] and "Shadow Tag" in r["hint"]
    f.ally = able(f.ally, 256)                                # our own ally's Neutralizing Gas: no trap
    a.battle_turn(order_switch(pos))
    assert ("sub" if pos == "left" else "sub2", "A") in f.presses


@pytest.mark.parametrize("said", REFUSALS)
@pytest.mark.parametrize("pos", ["left", "right"])
def test_the_games_refusal_at_both_seats_goes_back_to_a_menu_the_next_turn_takes(pos, said):
    f, a = trap_nodes(said)
    r = a.battle_turn(order_switch(pos))
    assert (r["status"], r["reason"]) == ("failed", "trapped") and r["held"] == [], r
    assert r["at"] == {"pos": "left", "phase": "action_menu"} and f.cur == "act" and not f.unexpected
    f.vals.update(act=0, act2=0)
    assert a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})["reason"] == "turn" and f.cur == "nxt"

