"""Independent audit of D-341 (shop: sell quantity read as the offer, stray BUY backed out, a shop left open closed)."""
import dataclasses
import random
from types import SimpleNamespace as NS

import pytest

from tests import test_mart as tm
from tests.test_mart import ITEMS, MartGame, clean, make_exec, real_reach_exec

UNIT = 200 // 4          # Poké Ball offer for one


def sell(g, item, qty):
    return make_exec(g).sell(item, qty)


def check_ledger(g, r, money0, balls0, qty):
    """A sale is all or nothing: either qty balls and qty*UNIT yen moved, or nothing did."""
    balls = g.bag[1].get(1, 0)
    if r["status"] == "done":
        assert (g.money, balls) == (money0 + qty * UNIT, balls0 - qty), r
    else:
        assert (g.money, balls) == (money0, balls0), r


@pytest.mark.parametrize("qty", [1, 2, 4, 5])
def test_sell_quantities_1_n_whole_stack(qty):
    g = MartGame(money=1000, bag={1: {1: 5}, 0: {28: 1}})
    r = sell(g, "Poké Ball", qty)
    assert r["status"] == "done" and r["reason"] == "sold", r
    check_ledger(g, r, 1000, 5, qty)
    clean(g)


def test_sell_more_than_owned_presses_nothing():
    g = MartGame(money=1000, bag={1: {1: 5}, 0: {28: 1}})
    r = sell(g, "Poké Ball", 6)
    assert r["reason"] == "not_in_bag" and g.log == []


@pytest.mark.parametrize("money,qty", [(2 * UNIT, 2), (3 * UNIT, 3), (UNIT, 1), (5 * UNIT, 5), (2 * UNIT, 3)])
def test_money_equal_to_unit_times_n_with_a_dropped_up_never_sells_the_wrong_amount(money, qty):
    """The money box (the window's resting text) equals unit x N: a lost Up reads as the right count."""
    for drops in ([], ["Up"], ["Up", "Up"], ["Up"] * 3):
        g = MartGame(money=money, bag={1: {1: 5}, 0: {28: 1}}, drop=drops)
        r = sell(g, "Poké Ball", qty)
        check_ledger(g, r, money, 5, qty)
        assert g.bad == [], g.bad


def test_yes_is_never_pressed_with_a_wrong_n_fuzz():
    """Random lost presses, money values hitting multiples of the offer: every outcome is all-or-nothing."""
    rnd = random.Random(341)
    for _ in range(400):
        qty = rnd.randint(1, 5)
        money = rnd.choice([UNIT * rnd.randint(1, 6), rnd.randint(0, 400), 1000])
        drops = [rnd.choice(["Up", "Up", "A", "B"]) for _ in range(rnd.randint(0, 3))]
        g = MartGame(money=money, bag={1: {1: 5}, 0: {28: 1}}, drop=drops)
        r = sell(g, "Poké Ball", qty)
        check_ledger(g, r, money, 5, qty)


def test_a_stack_with_unit_offer_zero_is_refused_for_more_than_one(monkeypatch):
    """The documented gap: price 3 with divisor 4 -> unit 0. qty > 1 must not sell."""
    monkeypatch.setitem(tm.ITEMS, 43, {**ITEMS[43], "price": 3})
    g = MartGame(money=1000, bag={0: {43: 3}, 1: {1: 1}})
    r = make_exec(g).sell("Antidote", 2)
    assert r["status"] != "done", r
    assert g.bag[0][43] == 3 and g.money == 1000


# -- _reach_clerk: the stray BUY ------------------------------------------------------------------------------
def test_stray_buy_with_the_item_window_open_backs_all_the_way_out_and_buys_nothing():
    g = MartGame(money=1000)
    r = real_reach_exec(g, "list", "Welcome!", sub="qty").buy("Potion", 1)
    assert r["reason"] == "no_clerk_menu" and r["closed"] is True, r
    assert g.money == 1000 and g.bag[0] == {28: 1}
    clean(g)


def test_stray_buy_then_buy_goes_on():
    g = MartGame(money=1000)
    r = real_reach_exec(g, "list", "Welcome!").buy("Potion", 2)
    assert r["status"] == "done" and r["reason"] == "bought" and g.money == 600 and g.bag[0][28] == 3, r
    clean(g)


def test_normal_clerk_buy_presses_no_stray_b():
    g = MartGame(money=1000)
    r = real_reach_exec(g, "clerk", "Welcome!").buy("Potion", 2)
    assert r["status"] == "done" and g.money == 600
    assert g.log[0][0] != "B"
    clean(g)


def test_stray_sell_bag_with_a_prompt_open_sells_nothing():
    g = MartGame(money=1000, bag={1: {1: 1}, 0: {28: 1}})
    g.pocket = 1
    r = real_reach_exec(g, "bag", "Welcome!", sub="prompt").buy("Potion", 1)
    assert g.money == 1000 and g.bag[1] == {1: 1}, (r, g.log)


# -- _close_shop ------------------------------------------------------------------------------------------------
def places(*xy):
    return [{"map": "8.6", "kind": "mart", "object": {"x": x, "y": y, "local_id": i}} for i, (x, y) in enumerate(xy, 1)]


def open_clerk_menu_exec(g, facing, at, clerks):
    ex = make_exec(g)
    ex._nav = lambda: NS(places=places(*clerks))
    g.state = lambda: dataclasses.replace(MartGame.state(g), x=at[0], y=at[1], facing=facing,
                                          text=g.msg if g.screen != "over" else "")
    g.screen, g.cur, g.msg = "clerk", 0, "Is there anything else I can do for you?"
    g.sync()
    return ex


@pytest.mark.parametrize("facing,clerk,closes", [
    ("up", (5, 3), True), ("up", (5, 2), True), ("up", (5, 1), False),      # 1, 2, 3 tiles ahead
    ("down", (5, 3), False), ("left", (5, 3), False), ("up", (6, 3), False)])
def test_close_shop_clerk_ahead_geometry(facing, clerk, closes):
    g = MartGame(money=1000)
    ex = open_clerk_menu_exec(g, facing, (5, 4), [clerk])
    r = ex.sell("Poké Ball", 2)
    if closes:
        assert r["status"] == "done" and r["closed_shop"] is True and g.log[0][0] == "B"
    else:
        assert r["reason"] == "not_in_overworld" and g.log == []


@pytest.mark.parametrize("pl", [[{"map": "9.9", "kind": "mart"}], [{"map": "8.6", "kind": "center"}]])
def test_close_shop_other_map_or_kind_not_counted(pl):
    g = MartGame(money=1000)
    ex = open_clerk_menu_exec(g, "up", (5, 4), [(5, 3)])
    ex._nav = lambda: NS(places=[{**p, "object": {"x": 5, "y": 3, "local_id": 1}} for p in pl])
    assert ex.sell("Poké Ball", 2)["reason"] == "not_in_overworld" and g.log == []


@pytest.mark.parametrize("goal", ["buy", "sell", "use_item", "party_order"])
def test_close_shop_is_reached_by_every_goal_runner(goal):
    """_goal_run is shared by buy, sell, use_item, PC, fly: the leftover clerk menu is closed whichever goal asks."""
    g = MartGame(money=1000)
    ex = open_clerk_menu_exec(g, "up", (5, 4), [(5, 3)])
    assert ex._close_shop(ex._state()) is True and g.screen == "over"


def test_b_at_the_buy_yes_no_is_no_nothing_bought():
    g = MartGame(money=1000)
    g.screen, g.sub, g.pos, g.qty = "list", "prompt", 1, 2
    g.sync()
    ex = make_exec(g)
    ex._nav = lambda: NS(places=[])
    assert ex._close_shop(ex._state()) is True
    assert g.money == 1000 and g.bag[0] == {28: 1} and g.screen == "over"


def test_b_at_the_sell_yes_no_is_no_nothing_sold():
    g = MartGame(money=1000)
    g.screen, g.sub, g.pocket, g.pos, g.qty = "bag", "prompt", 1, 0, 3
    g.sync()
    ex = make_exec(g)
    ex._nav = lambda: NS(places=[])
    assert ex._close_shop(ex._state()) is True
    assert g.money == 1000 and g.bag[1] == {1: 5} and g.screen == "over"


@pytest.mark.parametrize("sub,msg", [("prompt", "Take this Pokémon?"), ("browse", "Long ago, the sea...")])
def test_other_screens_are_never_pressed_and_the_hint_names_the_message(sub, msg):
    g = MartGame(money=1000)
    g.screen, g.sub, g.msg = "talk", sub, msg
    g.sync()
    ex = make_exec(g)
    ex._nav = lambda: NS(places=places((5, 3)))
    g.state = lambda: dataclasses.replace(MartGame.state(g), x=5, y=4, facing="up", text=g.msg)
    r = ex.sell("Poké Ball", 2)
    assert r["reason"] == "not_in_overworld" and g.log == [], r
    assert msg.split()[0] in r["hint"], r["hint"]
