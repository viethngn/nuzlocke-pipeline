"""mart discovery (``_drive``; step_mart's ``finally`` then leaves with B only)'s second A: pressed only when the first A did not already open the YES/NO price prompt
(expansion 1.9.3: shop.c Task_BuyMenu skips the quantity window for an item with importance; item_menu.c
Task_ItemContext_Sell skips it when one is held)."""
import pytest

from pipeline.rom.discover import mart
from pipeline.rom.discover.core import EWRAM, Found
from pipeline.rom.profile import Symbol
from pipeline.world.rom_image import ROM_BASE

SIG, BAG, FIELD_CB, SELL_CB = 0x08002002, 0x08003003, 1, 7
ITEMS = {"17": {"name": "POTION", "price": 200}}


class Shop:
    """Client and driver in one: a scripted clerk. Messages land ``delay`` frames after the A that causes them."""

    def __init__(self, important=False, one_held=False, delay=0):
        self.important, self.one_held, self.delay = important, one_held, delay
        self.presses, self.frame, self.due = [], 0, None
        self.screen, self.state, self.text = "clerk", "list", "May I help you?"
        self.bought = self.sold = False

    # client
    def advance(self, n):
        self.frame += n
        if self.due and self.frame >= self.due[0]:
            self.text, self.state, self.due = self.due[1], self.due[2], None

    # driver
    def msg(self):
        return self.text

    def lock(self):
        return 1

    def cb2(self):
        return {"buy": SIG, "sell": BAG}.get(self.screen, 0)

    def bag_cb(self):
        return SELL_CB

    def menu(self):
        return {"cursor": 0, "n": 3}

    def wait(self, pred, polls=10, frames=20):
        for _ in range(polls):
            if pred():
                return True
            self.advance(frames)
        return pred()

    def later(self, text, state):
        self.due = (self.frame + self.delay, text, state)
        if not self.delay:
            self.advance(0)

    def tap(self, key, wait=0):
        self.presses.append(key)
        if key == "A" and not self.due:
            if self.state == "yesno":
                self.bought, self.sold = self.screen == "buy" or self.bought, self.screen == "sell" or self.sold
            elif self.screen == "buy" and self.state == "list":
                self.later("You wanted POTION? That'll be ¥200. Will that be okay?" if self.important
                           else "POTION? Certainly. How many would you like?", "yesno" if self.important else "qty")
            elif self.screen == "buy" and self.state == "qty":
                self.later("POTION? And you wanted 1? That will be ¥200.", "yesno")
            elif self.screen == "sell" and self.state == "list":
                self.later("I can pay ¥50. Would that be okay?" if self.one_held
                           else "POTION? How many would you like to sell?", "yesno" if self.one_held else "qty")
            elif self.screen == "sell" and self.state == "qty":
                self.later("I can pay ¥50. Would that be okay?", "yesno")
        self.advance(wait)


@pytest.fixture
def drive(monkeypatch):
    def leave(d):
        d.presses.append("B")
        d.screen, d.state, d.due = "clerk", "list", None
        return True

    def clerk_menu(d, entry, data, table):
        d.screen = ("buy", "sell")[entry]
        return True

    monkeypatch.setattr(mart, "_open_clerk", lambda d: True)
    monkeypatch.setattr(mart, "_leave", leave)
    monkeypatch.setattr(mart, "_clerk_menu", clerk_menu)
    monkeypatch.setattr(mart, "find_text_table", lambda data, texts, stride: [ROM_BASE + 0x100])
    monkeypatch.setattr(mart, "snapshot", lambda c: {EWRAM[0]: b""})
    monkeypatch.setattr(mart, "find_item_list", lambda ews, data, items: [(EWRAM[0] + 0x40, ROM_BASE + 0x200, [17])])
    monkeypatch.setattr(mart, "_bag_first_rows", lambda c, out, items: [ITEMS["17"]])

    def run(g):
        out = Found()
        out.mode_signatures = {"overworld": 0, "bag": BAG}
        out.layouts = {"FieldMenus": {"field_bag_callback": FIELD_CB}}
        out.symbols["gStringVar4"] = Symbol(0x02000800, 4, ["t"])
        ok = mart._drive(g, out, g, b"", ITEMS, {})
        return ok, out
    return run


def test_quantity_window_path_presses_a_twice_on_each_side_and_answers_nothing(drive):
    g = Shop()
    ok, out = drive(g)
    assert ok and out.layouts["Mart"]["sell_divisor"] == 4
    assert g.presses == ["A", "A", "B", "A", "A"] and not g.bought and not g.sold


def test_one_held_item_skips_the_quantity_window_so_the_second_sell_a_is_not_pressed(drive):
    g = Shop(one_held=True)
    ok, out = drive(g)
    assert ok and out.layouts["Mart"]["sell_divisor"] == 4
    assert g.presses == ["A", "A", "B", "A"] and not g.sold


def test_important_item_skips_the_quantity_window_so_the_second_buy_a_is_not_pressed(drive):
    g = Shop(important=True)
    ok, out = drive(g)
    assert not ok and "that'll be" in out.pending["mart"].lower()
    assert g.presses == ["A"] and not g.bought


def test_a_late_message_is_waited_for_without_pressing(drive):
    g = Shop(one_held=True, delay=150)
    ok, _ = drive(g)
    assert ok and g.presses.count("A") == 3 and not g.sold
