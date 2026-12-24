"""battle_turn({"item": name, "target": n}) on the fake battle: BAG -> Items pocket -> row -> USE -> party menu -> A."""
from pipeline.battle.actor import BattleActor
from tests.helpers.fake_battle import WONT, FakeBattle, FakeTables, act, bmon, make_profile, text
from tests.test_actor import OVER, PARTY4, tables

KNOWN = ("over", "battle", "bag", "party")
HOT = 0x11111111                          # PARTY4[0], on the field; PARTY4[1] is dead, PARTY4[2] BENCHED at 15/20
ITEMS = [(121, 1), (28, 3)]               # X Attack (row 0), Potion x3 (row 1)


def selected(f):
    return f"{FakeTables().item(f.items[f.vals['icur']][0]).name.upper()} is\nselected."


def heal(f):
    """A on the party slot: the game takes the Potion and the battle heals BENCHED (party slot 2)."""
    if f.vals["pcur"] != 2:
        return "bad"
    f.party[2]["hp"] = 20
    f.items[1] = (28, 2)
    return "used"


def nodes(on_target=heal, ring=(0, 1, 2, 7)):
    return {"act": act(lambda f: "bag" if f.vals["act"] == 1 else None),
            "bag": {"cb2": "bag", "cursor": [{"name": "pocket", "kind": "hlist", "max": 4},
                                             {"name": "icur", "kind": "list", "max": 1}],
                    "on": {"A": lambda f: "bagsub" if f.vals["pocket"] == 0 else None, "B": "act"}},
            "bagsub": {"cb2": "bag", "vartext": selected,
                       "on": {"A": lambda f: "pm" if f.vals["icur"] == 1 else "xused", "B": "bag"}},
            "pm": {"cb2": "party", "text": "", "cursor": {"name": "pcur", "kind": "ring", "ring": list(ring)},
                   "on": {"A": on_target}},
            "pmno": {"cb2": "party", "text": "", "printer": WONT + 25, "on": {"A": "bag"}},
            "used": text("You used\nPOTION!", "hp"), "hp": text("BENCHED's HP was\nrestored.", "foe"),
            "foe": text("Wild Wurmple used\nTackle!", "act2"), "act2": act(None, on={"A": None}),
            "xused": text("You used\nX ATTACK!", "foe"),
            "bad": {"cb2": "party", "text": "", "on": {}}, "over": OVER}


def run(action, n=None, items=None):
    f = FakeBattle(n or nodes(), "act", party=[dict(m) for m in PARTY4], player=bmon(personality=HOT),
                   items=list(items if items is not None else ITEMS))
    a = BattleActor(f, make_profile(KNOWN, bag=True, items=True, party_menu=True), tables(), reader=f.reader)
    return f, a.battle_turn(action)


def test_potion_on_a_hurt_party_member_heals_and_spends_the_turn():
    f, r = run({"item": "Potion", "target": 2})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert f.keys() == ["Right", "A", "Down", "A", "A", "Down", "Down", "A", "A", "A", "A"] and not f.unexpected
    assert "foe" in f.visited and f.cur == "act2"                     # the foe moved after the item
    ev = r["item_event"]
    assert ev["type"] == "item_used" and ev["item"] == "Potion" and ev["target"] == 2 and ev["personality"] == 0x33333333
    assert ev["effect"]["hp"] == [15, 20] and ev["qty"] == {"before": 3, "after": 2}


def test_x_item_acts_on_the_active_pokemon_without_a_party_menu():
    f, r = run({"item": "X Attack"})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert "pm" not in f.visited and "foe" in f.visited and not f.unexpected


def test_party_cursor_readback_mismatch_chooses_nothing():
    f, r = run({"item": "Potion", "target": 2}, n=nodes(ring=(0, 1, 7)))     # Down from slot 1 skips slot 2
    assert (r["status"], r["reason"]) == ("failed", "menu_desync"), r
    assert ("pm", "A") not in f.presses and f.cur == "pm" and "item_event" not in r


def test_bag_row_readback_mismatch_chooses_nothing():
    n = nodes()
    n["bag"]["cursor"][1]["max"] = 0                                     # the row cursor never reaches the Potion
    f, r = run({"item": "Potion", "target": 2}, n=n)
    assert (r["status"], r["reason"]) == ("failed", "menu_desync"), r
    assert ("bag", "A") not in f.presses and "bagsub" not in f.visited


def test_no_effect_leaves_the_action_menu_and_spends_nothing():
    f, r = run({"item": "Potion", "target": 2}, n=nodes(on_target=lambda f: "pmno"))
    assert (r["status"], r["reason"]) == ("failed", "no_effect"), r
    assert "won't have any effect" in r["hint"] and f.cur == "act" and not f.unexpected
    assert f.presses[-2:] == [("pmno", "A"), ("bag", "B")] and "item_event" not in r and "foe" not in f.visited


def test_x_item_no_effect_in_the_bag_backs_out():
    n = nodes()
    n["bagsub"]["on"]["A"] = "bagno"
    n["bagno"] = {"cb2": "bag", "vartext": "It won't have any effect.", "on": {"A": "bag"}}
    f, r = run({"item": "X Attack"}, n=n)
    assert (r["status"], r["reason"]) == ("failed", "no_effect"), r
    assert f.presses[-2:] == [("bagno", "A"), ("bag", "B")] and f.cur == "act"


def test_x_item_used_while_the_bag_fades_with_the_no_effect_text_is_no_refusal():
    """CannotUseItemsInBattle writes "won't have any effect" to gStringVar4 even when it lets the item through."""
    n = nodes()
    n["bagsub"]["on"]["A"] = "fade"
    n["fade"] = {"cb2": "bag", "vartext": "It won't have any effect.", "auto": (30, "xused"), "on": {}}
    f, r = run({"item": "X Attack"}, n=n)
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert ("fade", "A") not in f.presses and not f.unexpected


def test_refusals_before_any_press():
    cases = [({"item": "Potion"}, "needs_target"), ({"item": "Potion", "target": 1}, "dead"),
             ({"item": "Potion", "target": 6}, "bad_slot"), ({"item": "X Attack", "target": 0}, "bad_action"),
             ({"item": "Revive", "target": 2}, "not_in_bag"), ({"item": "Ether", "target": 0}, "not_usable"),
             ({"item": "Nugget"}, "not_usable"), ({"item": "Poké Ball"}, "not_usable"),
             ({"item": "Moon Dust"}, "unknown_item"), ({"item": "Potion", "target": 0, "move": 1}, "bad_action")]
    for action, reason in cases:
        f, r = run(action)
        assert (r["status"], r["reason"]) == ("failed", reason), (action, r)
        assert f.presses == [], action
    f, r = run({"item": "Potion", "target": 2}, items=[(121, 1)])
    assert r["reason"] == "not_in_bag" and f.presses == []


# -- Task 9: the pick split from the commit (singles presses pinned) -----------------------------
def test_x_item_keys_unchanged():
    f, r = run({"item": "X Attack"})
    assert f.keys() == ["Right", "A", "A", "A", "A", "A"] and not f.unexpected


def test_choose_item_then_event():
    f = FakeBattle(nodes(), "act", party=[dict(m) for m in PARTY4], player=bmon(personality=HOT), items=list(ITEMS))
    a = BattleActor(f, make_profile(KNOWN, bag=True, items=True, party_menu=True), tables(), reader=f.reader)
    action = {"item": "Potion", "target": 2}
    call, scr = a._begin({"type": "battle_turn", **action}), a._screen()
    fail, info = a._choose_item(call, action, a._battle_state(), scr)
    assert fail is None and info["name"] == "Potion" and f.cur == "used"
    assert f.keys() == ["Right", "A", "Down", "A", "A", "Down", "Down", "A"]          # nothing after the target's A
    ev = a._item_event(info, action)
    assert ev["type"] == "item_used" and ev["qty"] == {"before": 3, "after": 2} and ev["effect"]["hp"] == [15, 20]
    f.items[1] = (28, 3)                                                              # quantity back up: no event
    assert a._item_event(info, action) is None
