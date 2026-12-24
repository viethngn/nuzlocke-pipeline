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
REAL_FIRST_ROWS = mart._bag_first_rows


class Shop:
    """Client and driver in one: a scripted clerk. Messages land ``delay`` frames after the A that causes them."""

    def __init__(self, important=False, one_held=False, delay=0, offer=50, window=0):
        self.important, self.one_held, self.delay, self.offer = important, one_held, delay, offer
        self.window = window        # frames from the quantity question to its window (which overwrites gStringVar4)
        self.presses, self.frame, self.due = [], 0, None
        self.screen, self.state, self.text = "clerk", "list", "May I help you?"
        self.bought = self.sold = False

    # client
    def advance(self, n):
        self.frame += n
        if self.due and self.frame >= self.due[0]:
            self.text, self.state, self.due = self.due[1], self.due[2], None
            if self.state == "qty":     # the question prints; then the window opens and writes x01 over it
                self.due = (self.frame + self.window, "\u00d701", "qty_open")
                self.advance(0)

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
        if key == "A" and (not self.due or self.state == "qty"):
            if self.state == "yesno":
                self.bought, self.sold = self.screen == "buy" or self.bought, self.screen == "sell" or self.sold
            elif self.screen == "buy" and self.state == "list":
                self.later("You wanted POTION? That'll be ¥200. Will that be okay?" if self.important
                           else "POTION? Certainly. How many would you like?", "yesno" if self.important else "qty")
            elif self.state == "qty":
                pass                    # A while the question prints only finishes the text
            elif self.screen == "buy" and self.state == "qty_open":
                self.later("POTION? And you wanted 1? That will be ¥200.", "yesno")
            elif self.screen == "sell" and self.state == "list":
                self.later(f"I can pay ¥{self.offer}. Would that be okay?" if self.one_held
                           else "POTION? How many would you like to sell?", "yesno" if self.one_held else "qty")
            elif self.screen == "sell" and self.state == "qty_open":
                self.later(f"I can pay ¥{self.offer}. Would that be okay?", "yesno")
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
        out.symbols["gBagPosition"] = Symbol(BP_ADDR, 0x1C, ["t"])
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


def test_the_quantity_a_waits_for_the_window_to_overwrite_the_question(drive):
    g = Shop(window=150)        # vanilla Emerald: an A while "How many would you like?" prints is spent on the text
    ok, out = drive(g)
    assert ok and out.layouts["Mart"]["sell_divisor"] == 4
    assert g.presses == ["A", "A", "B", "A", "A"] and not g.bought and not g.sold


@pytest.mark.parametrize("name, ok", [("Potion", True), ("SUPER POTION", False), (None, False)])
def test_the_price_prompts_item_matches_items_json_but_for_its_case(drive, monkeypatch, name, ok):
    monkeypatch.setitem(ITEMS, "17", {"name": name, "price": 200})
    g = Shop()
    got, out = drive(g)                                              # the clerk says "POTION? And you wanted 1? ..."
    assert got is ok and not g.bought
    assert ok or f"expected {name!r} x 1 for 200" in out.pending["mart"]


# -- the real _bag_first_rows: only the first row of the pocket shown counts --------------------------------------------
BALL, POTION_300 = {"name": "POKE BALL", "price": 200}, {"name": "POTION", "price": 300}
BAG_ITEMS = {**ITEMS, "1": BALL, "2": POTION_300, "3": {"name": "RARE CANDY", "price": 400}, "4": {"name": "ANTIDOTE", "price": 200}}
PK_ADDR, BP_ADDR = 0x02000905, 0x02000900


class BagShop(Shop):
    """Shop + a bag whose shown pocket (gBagPosition.pocket) moves on Right; ``pockets`` = {index: [item ids]}."""

    def __init__(self, pockets, shown, cursor=None, scroll=None, n=5, **kw):
        super().__init__(one_held=True, **kw)
        self.n = n
        self.pockets, self.pocket, self.cursor, self.scroll = pockets, shown, cursor or {}, scroll or {}

    @property
    def sell_presses(self):
        return self.presses[self.presses.index("B") + 1:]

    def read(self, addr, n):
        assert (addr, n) == (BP_ADDR, 8 + 4 * self.n), (hex(addr), n)     # struct BagPosition: pocket +5, cursor[n] +8, scroll[n]
        raw = bytearray(n)
        raw[5] = self.pocket
        for k in range(self.n):
            raw[8 + 2 * k], raw[8 + 2 * self.n + 2 * k] = self.cursor.get(k, 0), self.scroll.get(k, 0)
        return bytes(raw)

    def tap(self, key, wait=0):
        if key == "Right":
            self.pocket = (self.pocket + 1) % self.n
        super().tap(key, wait)


@pytest.fixture
def bag_drive(drive, monkeypatch):
    # the buy side comes first and ends with the clerk-leave B: g.sell_presses is what follows
    monkeypatch.setattr(mart, "_bag_first_rows", REAL_FIRST_ROWS)

    def run(g, pocket_symbol=True, bp_size=0x1C):
        import pipeline.state.bag as sbag
        names = {0: "Items", 1: "Poké Balls", 2: "TM/HM", 3: "Berries", 4: "Key Items"}
        if g.n == 6:
            names[5] = "Medicine"
        monkeypatch.setattr(sbag, "read_bag", lambda c, prof, items: {n: [{"id": i} for i in g.pockets.get(k, [])]
                                                                      for k, n in names.items()})
        out = Found()
        out.mode_signatures = {"overworld": 0, "bag": BAG}
        out.layouts = {"FieldMenus": {"field_bag_callback": FIELD_CB},
                       "Bag": {"pockets": {n: {"index": k} for k, n in names.items()}}}
        out.symbols["gStringVar4"] = Symbol(0x02000800, 4, ["t"])
        out.symbols["gBagPosition"] = Symbol(BP_ADDR, bp_size, ["t"])
        if pocket_symbol:
            out.symbols["gBagPosition.pocket"] = Symbol(PK_ADDR, 1, ["t"])
        return mart._drive(g, out, g, b"", BAG_ITEMS, {}), out
    return run


def test_balls_pocket_shown_gives_one_candidate_and_divisor_2(bag_drive):
    g = BagShop({0: [], 1: [1], 2: [3]}, shown=1, offer=100)          # ball 200 / 100; other pockets would add 4 (400/100)
    ok, out = bag_drive(g)
    assert ok, (out.pending, g.presses)
    assert out.layouts["Mart"]["sell_divisor"] == 2
    assert g.sell_presses[0] == "A"


def test_empty_shown_pocket_is_skipped_with_one_right_and_no_a_before_it(bag_drive):
    g = BagShop({0: [], 1: [2]}, shown=0, offer=150)                  # Items empty (row 0 = CLOSE BAG), Balls holds a 300 item
    ok, out = bag_drive(g)
    assert ok and out.layouts["Mart"]["sell_divisor"] == 2
    assert g.sell_presses[:2] == ["Right", "A"] and g.sell_presses.count("Right") == 1


def test_every_pocket_empty_is_pending_and_never_presses_a(bag_drive):
    g = BagShop({}, shown=0)
    ok, out = bag_drive(g)
    assert not ok and "hold a sellable item" in out.pending["Mart.sell_divisor"]
    assert g.sell_presses == ["Right"] * 5      # _drive never presses A; step_mart's finally (_leave) presses B


def test_unpriced_first_item_counts_as_empty(bag_drive):
    g = BagShop({0: [9]}, shown=0)                                    # id 9 not in items.json: no price
    ok, out = bag_drive(g)
    assert not ok and "A" not in g.sell_presses


def test_pocket_symbol_missing_falls_back_to_gbagposition_plus_5(bag_drive):
    g = BagShop({1: [1]}, shown=1, offer=100)                         # no gBagPosition.pocket symbol: the pocket byte is gBagPosition+5
    ok, out = bag_drive(g, pocket_symbol=False)
    assert ok and out.layouts["Mart"]["sell_divisor"] == 2


def test_the_item_under_the_cursor_is_the_one_priced_not_row_0(bag_drive):
    # Cursor on ANTIDOTE (200, offer 100 -> divisor 2); row 0 = RARE CANDY (400) would give 4.
    g = BagShop({0: [3, 4]}, shown=0, cursor={0: 1}, offer=100)
    ok, out = bag_drive(g)
    assert ok and out.layouts["Mart"]["sell_divisor"] == 2


def test_scroll_plus_cursor_is_the_row(bag_drive):
    g = BagShop({0: [3, 3, 4]}, shown=0, cursor={0: 1}, scroll={0: 1}, offer=100)
    ok, out = bag_drive(g)
    assert ok and out.layouts["Mart"]["sell_divisor"] == 2


def test_cursor_on_close_bag_is_not_a_row(bag_drive):
    g = BagShop({0: [3]}, shown=0, cursor={0: 1})
    ok, out = bag_drive(g)
    assert not ok and "A" not in g.sell_presses


def test_unreadable_cursor_is_pending_and_presses_nothing(bag_drive):
    g = BagShop({0: [3, 4]}, shown=0, offer=100)
    ok, out = bag_drive(g, bp_size=8)
    assert not ok and "too small" in out.pending["Mart.sell_divisor"] and g.sell_presses == []


def test_six_pockets_read_the_last_pockets_row_and_all_are_tried(bag_drive):
    g = BagShop({5: [3, 3, 4]}, shown=5, cursor={5: 1}, scroll={5: 1}, offer=100, n=6)     # row 2: ANTIDOTE 200 / 100
    ok, out = bag_drive(g, bp_size=0x20)
    assert ok and out.layouts["Mart"]["sell_divisor"] == 2 and g.sell_presses[0] == "A"
    g = BagShop({}, shown=0, n=6)
    ok, out = bag_drive(g, bp_size=0x20)
    assert not ok and g.sell_presses == ["Right"] * 6
