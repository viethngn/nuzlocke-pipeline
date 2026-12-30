"""buy / sell against a simulated clerk (clerk menu, buy list with a live ROM list, quantity window, price prompt,
YES/NO, the bag in sell mode), plus the banned-items rule."""
import dataclasses
import struct
from types import SimpleNamespace as NS

import pytest

from pipeline.emu.client import BridgeTimeout
from pipeline.exec.executor import Executor
from pipeline.exec.menus import MenuDriver
from pipeline.rom.charmap import encode_text
from pipeline.rom.discover import EWRAM, IWRAM
from pipeline.rom.discover.mart import find_item_list, parse_buy_prompt, parse_sell_prompt
from pipeline.rom.profile import Profile, Symbol
from pipeline.state.reader import GameState, Obj
from pipeline.world.mapdata import MapData, ObjectEvent
from pipeline.world.world import World
from pipeline.world.rom_image import ROM_BASE, RomImage
from tests.test_nuzlocke_engine import env, make_engine, st  # noqa: F401 - env is a fixture

EW, IW = EWRAM[0], IWRAM[0]
GMAIN, LOCK, SMENU, GWIN, STR4 = IW + 0x14B4, IW + 0x0644, EW + 0x18AD4, EW + 0x3B9C0, EW + 0x3B124
MART, BAGPOS = EW + 0x1D284, EW + 0xB0EC
CB_OVER, CB_LIST, CB_BAG, SELL_CB, FIELD_CB = 0x08179791, 0x081F5A0D, 0x0814E8D9, 0x081F5901, 0x08179C41
MENU_TBL, STRINGS, LIST = 0x2000, 0x1000, 0x2400
ITEMS = {28: {"id": 28, "name": "Potion", "pocket": "Items", "price": 200, "importance": 0},
         1: {"id": 1, "name": "Poké Ball", "pocket": "Poké Balls", "price": 200, "importance": 0},
         43: {"id": 43, "name": "Antidote", "pocket": "Items", "price": 100, "importance": 0},
         2: {"id": 2, "name": "Great Ball", "pocket": "Poké Balls", "price": 600, "importance": 0},
         709: {"id": 709, "name": "Old Rod", "pocket": "Key Items", "price": 0, "importance": 1},
         588: {"id": 588, "name": "Hm01", "pocket": "TM/HM", "price": 0, "importance": 1},
         300: {"id": 300, "name": "Go-Goggles", "pocket": "Items", "price": 1000, "importance": 1}}   # importance: no quantity window
LIST_IDS = [1, 28, 43]
POCKET_INDEX = {"Items": 0, "Poké Balls": 1}


def make_rom(ids=LIST_IDS):
    rom, pos = bytearray(0x4000), STRINGS
    for i, t in enumerate(("BUY", "SELL", "QUIT")):
        raw = encode_text(t)
        rom[pos:pos + len(raw)] = raw
        struct.pack_into("<II", rom, MENU_TBL + 8 * i, ROM_BASE + pos, ROM_BASE + 0x100 + 2 * i + 1)
        pos += len(raw) + 2
    struct.pack_into(f"<{len(ids) + 1}H", rom, LIST, *ids, 0)
    return RomImage.from_bytes(bytes(rom))


def sym(a, n=4):
    return Symbol(a, n, ["t"])


def make_profile():
    s = {"gMain": sym(GMAIN, 1084), "sMenu": sym(SMENU, 12), "sLockFieldControls": sym(LOCK, 1), "gWindows": sym(GWIN, 384),
         "gStringVar4": sym(STR4, 1000), "sMartInfo.itemList": sym(MART, 8), "gBagPosition": sym(BAGPOS, 28),
         "gBagPosition.pocket": sym(BAGPOS + 5, 1), "gBagPosition.cursor": sym(BAGPOS + 10, 2)}
    bag = {"pockets": {"Items": {"index": 0, "offset": 0, "slots": 10}, "Poké Balls": {"index": 1, "offset": 40, "slots": 4}}}
    return Profile(rom_id="t", sha1="", base="x", layout="expansion", symbols=s,
                   mode_signatures={"overworld": CB_OVER, "mart_list": CB_LIST, "bag": CB_BAG},
                   layouts={"FieldMenus": {"field_bag_callback": FIELD_CB}, "Bag": bag,
                            "Mart": {"menu_table": ROM_BASE + MENU_TBL, "menu": ["BUY", "SELL", "QUIT"],
                                     "sell_bag_callback": SELL_CB, "sell_divisor": 4}})


class MartGame:
    """screen: over | clerk | list | bag; sub: browse | msg | qty | prompt. ``slow``: frames a message takes to print
    (0: at once); while it prints Up/Down/B are lost and A only speeds it up (logged as bad: a blind A)."""

    def __init__(self, money=1000, bag=None, drop=(), surcharge=0, lst=None, slow=0):
        self.ew, self.iw = bytearray(0x40000), bytearray(0x8000)
        self.money, self.bag = money, {k: dict(v) for k, v in (bag or {1: {1: 5}, 0: {28: 1}}).items()}   # pocket index -> {id: qty}
        self.list = list(lst or LIST_IDS)
        self.map = (8, 6)
        self.screen, self.sub, self.cur, self.pos, self.qty, self.pocket = "over", "browse", 0, 0, 1, 1
        self.msg, self.log, self.bad, self.drop, self.surcharge, self.entry_presses = "", [], [], list(drop), surcharge, []
        self.slow, self.printing, self.then = slow, 0, None
        self.sync()

    def say(self, msg, then):
        """gStringVar4 holds the whole message at once; ``then`` (the quantity window, the YES/NO) runs once it printed."""
        self.msg, self.sub = msg, "msg"
        self.printing, self.then = self.slow, then
        if not self.slow:
            then()

    def printed(self):
        self.printing = 0
        self.then()

    def qty_window(self):
        self.sub, self.qty, self.msg = "qty", 1, "×001"

    def sell_window(self):
        """SELL's quantity window ends on the money box, then each Up on the offer (item_menu.c PrintItemSoldAmount)."""
        self.sub, self.qty, self.msg = "qty", 1, f"  ¥{self.money}"

    def yes_no(self):
        self.sub, self.cur = "prompt", 0

    def sync(self):
        s = self.screen
        cb2 = {"list": CB_LIST, "bag": CB_BAG}.get(s, CB_OVER)
        struct.pack_into("<II", self.iw, GMAIN - IW, 0, cb2)
        self.iw[LOCK - IW] = 0 if s == "over" else 1
        for i in range(32):
            self.ew[GWIN - EW + 12 * i] = 0xFF
        n = win = None
        if s == "clerk":
            n, win = 3, 1
        elif self.sub == "prompt":
            n, win = 2, 8
        if n:
            self.ew[GWIN - EW + 12 * win:GWIN - EW + 12 * win + 5] = bytes((0, 1, 1, 5, 2 * n))
        self.ew[SMENU - EW + 2:SMENU - EW + 6] = bytes((self.cur if n else 0, 0, (n or 1) - 1, win or 1))
        struct.pack_into("<IH", self.ew, MART - EW, ROM_BASE + LIST, len(self.list))
        struct.pack_into("<I", self.ew, BAGPOS - EW, SELL_CB if s == "bag" else FIELD_CB)
        self.ew[BAGPOS - EW + 5] = self.pocket
        struct.pack_into("<H", self.ew, BAGPOS - EW + 8 + 2 * self.pocket, min(self.pos, 4))
        struct.pack_into("<H", self.ew, BAGPOS - EW + 18 + 2 * self.pocket, max(0, self.pos - 4))
        self.ew[STR4 - EW:STR4 - EW + 160] = encode_text(self.msg).ljust(160, b"\xff")

    def advance(self, n):
        if self.printing:
            self.printing -= n
            if self.printing <= 0:
                self.printed()
                self.sync()
        return 0

    def press(self, seq):
        k = seq[0].keys[0]
        self.log.append((k, self.screen, self.sub))
        if k in self.drop:
            self.drop.remove(k)
            return 0
        if self.printing:
            if k == "A":
                self.bad.append(f"A while printing {self.msg!r}")
                self.printed()
                self.sync()
            return 0
        getattr(self, "on_" + self.screen)(k)
        self.sync()
        return 0

    def read(self, a, n):
        mem, base = (self.ew, EW) if a < IW else (self.iw, IW)
        return bytes(mem[a - base:a - base + n])

    def read_many(self, rs):
        return [self.read(a, n) for a, n in rs]

    # -- screens -----------------------------------------------------------------------
    def on_over(self, k):
        self.bad.append(f"over {k}")

    def on_talk(self, k):                                       # a person's dialogue that is not the clerk menu
        if k == "B":
            self.screen = "over"
        else:
            self.bad.append(f"talk {k}")

    def on_clerk(self, k):
        if k in ("Down", "Up"):
            self.cur = max(0, min(2, self.cur + (1 if k == "Down" else -1)))
        elif k == "B":
            self.screen, self.msg = "over", "Please come again!"
        elif k == "A":
            if self.cur == 0:
                self.screen, self.sub, self.pos = "list", "browse", 0
            elif self.cur == 1:
                self.screen, self.sub, self.pocket, self.pos = "bag", "browse", 1, 0
                self.bag[1] = dict(sorted(self.bag.get(1, {}).items()))   # pocket 1 stands in for a sorted pocket
            else:
                self.screen = "over"

    def items_in(self):
        return list(self.bag.get(self.pocket, {}).items())

    def on_list(self, k):
        n = len(self.list)
        if self.sub == "browse":
            if k in ("Down", "Up"):
                self.pos = max(0, min(n, self.pos + (1 if k == "Down" else -1)))
            elif k == "B":
                self.screen, self.cur = "clerk", 0
            elif k == "A" and self.pos < n:
                it = ITEMS[self.list[self.pos]]
                self.qty = 1
                if it["importance"]:
                    self.say(f"You wanted {it['name']}?\nThat'll be ¥{it['price'] + self.surcharge}. Will that be okay?", self.yes_no)
                else:
                    self.say(f"{it['name']}? Certainly.\nHow many would you like?", self.qty_window)
        elif self.sub == "qty":
            if k == "Up":
                self.qty = min(99, self.qty + 1)
                self.msg = f"×{self.qty:03d}"
            elif k == "Down":
                self.qty = max(1, self.qty - 1)
            elif k == "B":
                self.sub = "browse"
            elif k == "A":
                iid = self.list[self.pos]
                self.say(f"{ITEMS[iid]['name']}? And you wanted {self.qty}?\nThat will be ¥{ITEMS[iid]['price'] * self.qty + self.surcharge}.",
                         self.yes_no)
        elif self.sub == "prompt":
            if k in ("Down", "Up"):
                self.cur = 1 if k == "Down" else 0
            elif k == "B" or (k == "A" and self.cur == 1):
                self.sub = "browse"
            elif k == "A":
                iid = self.list[self.pos]
                cost = ITEMS[iid]["price"] * self.qty + self.surcharge
                self.money -= cost
                pk = POCKET_INDEX[ITEMS[iid]["pocket"]]
                self.bag.setdefault(pk, {})
                self.bag[pk][iid] = self.bag[pk].get(iid, 0) + self.qty
                self.say("Here you go!\nThank you very much.", lambda: setattr(self, "sub", "browse"))

    def on_bag(self, k):
        rows = self.items_in()
        if self.sub == "browse":
            if k in ("Down", "Up"):
                self.pos = max(0, min(len(rows), self.pos + (1 if k == "Down" else -1)))
            elif k in ("Right", "Left"):
                self.pocket, self.pos = (self.pocket + 1) % 2, 0
            elif k == "B":
                self.screen, self.cur = "clerk", 1
            elif k == "A" and self.pos < len(rows):
                iid, have = rows[self.pos]
                self.qty = 1
                if have > 1:
                    self.say(f"{ITEMS[iid]['name']}?\nHow many would you like to sell?", self.sell_window)
                else:
                    self.say(f"I can pay ¥{ITEMS[iid]['price'] // 4 + self.surcharge}.\nWould that be okay?", self.yes_no)
        elif self.sub == "qty":
            if k == "Up":
                self.qty = self.qty + 1 if self.qty < rows[self.pos][1] else 1
                self.msg = f"  ¥{ITEMS[rows[self.pos][0]]['price'] // 4 * self.qty}"
            elif k == "B":
                self.sub = "browse"
            elif k == "A":
                iid = rows[self.pos][0]
                self.say(f"I can pay ¥{ITEMS[iid]['price'] // 4 * self.qty + self.surcharge}.\nWould that be okay?", self.yes_no)
        elif self.sub == "prompt":
            if k in ("Down", "Up"):
                self.cur = 1 if k == "Down" else 0
            elif k == "B" or (k == "A" and self.cur == 1):
                self.sub = "browse"
            elif k == "A":
                iid = rows[self.pos][0]
                self.money += ITEMS[iid]["price"] // 4 * self.qty + self.surcharge
                self.bag[self.pocket][iid] -= self.qty
                if not self.bag[self.pocket][iid]:
                    del self.bag[self.pocket][iid]
                self.say("Turned over the item.", lambda: setattr(self, "sub", "browse"))

    def state(self):
        return GameState(frame=0, mode="overworld" if self.screen == "over" else "dialogue", map_group=self.map[0], map_num=self.map[1], x=1, y=5,
                         party=[], money=self.money)


def make_exec(g, banned=()):
    ex = Executor(g, make_profile(), make_rom(g.list), reader=lambda c, p: g.state())
    ex._items_cache = ITEMS
    ex._read_bag = lambda: {"Items": [{"id": i, "name": ITEMS[i]["name"], "qty": q} for i, q in g.bag.get(0, {}).items()],
                            "Poké Balls": [{"id": i, "name": ITEMS[i]["name"], "qty": q} for i, q in g.bag.get(1, {}).items()],
                            "Key Items": [{"id": 709, "name": "Old Rod", "qty": 1}], "TM/HM": []}

    def reach(goal, s, res, iid, town=None, **kw):
        g.screen, g.cur, g.sub = "clerk", 0, "browse"
        g.sync()
        return None
    ex._reach_clerk = reach
    return ex


def clean(g):
    assert g.bad == [] and g.screen == "over"


def real_reach_exec(g, opens, greeting, reason="choice_prompt", sub="browse", status="interrupted"):
    """An executor whose _reach_clerk runs for real: in the mart, in front of the clerk; interact opens ``opens``."""
    ex = make_exec(g)
    del ex._reach_clerk
    ex._nav = lambda: NS(places=[{"map": "8.6", "kind": "mart"}])
    ex._clerks = lambda key, iid, s=None: [NS()]
    ex.world_cache = NS(get=lambda *a: None)
    ex._nurse_spot = lambda world, s, o, held=None: ((1, 5), "up")

    def interact(face):
        g.screen, g.sub, g.cur, g.msg = opens, sub, 0, greeting
        g.sync()
        return {"status": status, "reason": reason, "hint": greeting or None}
    ex.interact = interact
    return ex


def test_the_clerk_menu_is_recognised_by_its_screen_not_its_greeting():
    g = MartGame(money=1000)
    r = real_reach_exec(g, "clerk", "Welcome to the herb shop!").buy("Potion", 1)
    assert r["status"] == "done" and r["reason"] == "bought"
    clean(g)


def test_someone_elses_yes_no_is_left_alone():
    g = MartGame(money=1000)
    r = real_reach_exec(g, "talk", "Take this Pokémon?", sub="prompt").buy("Potion", 1)
    assert r["status"] == "failed" and r["reason"] == "no_clerk_menu" and r["closed"] is False
    assert "choose (YES is 0)" in r["hint"] and g.log == []


def test_a_script_still_running_is_left_alone():
    g = MartGame(money=1000)
    r = real_reach_exec(g, "talk", "Long ago, the sea...", reason="step_budget").buy("Potion", 1)
    assert r["reason"] == "no_clerk_menu" and r["closed"] is False and "advance_dialog" in r["hint"] and g.log == []


def test_nobody_there_closes_nothing():
    g = MartGame(money=1000)
    r = real_reach_exec(g, "over", "", reason="no_dialogue", status="done").buy("Potion", 1)
    assert r["reason"] == "no_clerk_menu" and r["closed"] is False and g.log == []


def test_an_a_that_chose_buy_as_the_clerk_menu_opened_is_backed_out_to_the_menu():
    g = MartGame(money=1000)                         # a stall's greeting waits for A; instant text: that A chose BUY
    r = real_reach_exec(g, "list", "Welcome to my little stall!").sell("Poké Ball", 2)
    assert r["status"] == "done" and r["reason"] == "sold" and g.log[0] == ("B", "list", "browse")
    clean(g)


def test_a_shop_screen_the_reach_landed_on_is_closed_with_b():
    class NoMenuAfterB(MartGame):
        def on_list(self, k):
            self.screen = "over" if k == "B" else self.screen
    g = NoMenuAfterB(money=1000)
    r = real_reach_exec(g, "list", "").buy("Potion", 1)
    assert r["reason"] == "no_clerk_menu" and r["closed"] is True
    assert {k for k, *_ in g.log} == {"B"}
    clean(g)


def left_open_exec(g, facing):
    """The clerk menu left open by hand (a sale done with press_buttons), the player facing ``facing``."""
    ex = make_exec(g)
    ex._nav = lambda: NS(places=[{"map": "8.6", "kind": "mart", "object": {"x": 1, "y": 3, "local_id": 1}}])
    g.state = lambda: dataclasses.replace(MartGame.state(g), facing=facing, text=g.msg if g.screen != "over" else "")
    g.screen, g.cur, g.msg = "clerk", 0, "Is there anything else I can do for you?"
    g.sync()
    return ex


def test_a_clerk_menu_left_open_in_front_of_the_clerk_is_closed_with_b_first():
    g = MartGame(money=1000)
    r = left_open_exec(g, "up").sell("Poké Ball", 2)     # the clerk two tiles up, across the counter
    assert r["status"] == "done" and r["closed_shop"] is True and g.log[0] == ("B", "clerk", "browse")
    clean(g)


def shop_open_exec(opens, lag=0):
    """``opens`` (list | bag | clerk) left open by hand, the real _reach_clerk, read_state's modes; the field stays locked
    for ``lag`` reads after the shop closed."""
    g = MartGame(money=1000)
    ex = real_reach_exec(g, "clerk", "Hi")
    ex._nav = lambda: NS(places=[{"map": "8.6", "kind": "mart", "object": {"x": 1, "y": 3, "local_id": 1}}])
    left = [lag]

    def state():
        s = dataclasses.replace(MartGame.state(g), facing="up")
        if g.screen in ("list", "bag"):
            return dataclasses.replace(s, mode="unknown", screen="mart_list" if g.screen == "list" else None)
        if g.screen == "over" and left[0]:
            left[0] -= 1
            return dataclasses.replace(s, mode="dialogue")
        return dataclasses.replace(s, text=g.msg if g.screen != "over" else "")
    g.state, g.screen, g.msg = state, opens, "Can I help you?"
    g.sync()
    return g, ex


@pytest.mark.parametrize("lag", [0, 4])
@pytest.mark.parametrize("opens", ["list", "bag", "clerk"])
def test_buy_and_sell_go_on_in_the_same_call_from_an_open_shop(opens, lag):
    for call, reason in ((lambda ex: ex.buy("Potion", 2), "bought"), (lambda ex: ex.sell("Poké Ball", 2), "sold")):
        g, ex = shop_open_exec(opens, lag)
        r = call(ex)
        assert (r["status"], r["reason"], r.get("closed_shop")) == ("done", reason, True), r
        clean(g)


def test_a_field_that_stays_locked_after_the_shop_closed_says_the_shop_was_closed():
    g, ex = shop_open_exec("list", lag=10_000)
    r = ex.buy("Potion", 1)
    assert r["reason"] == "not_in_overworld" and "the shop was closed with B" in r["hint"], r
    assert "nothing pressed" not in r["hint"] and [k for k, *_ in g.log] == ["B", "B"] and r["steps"] == 2
    assert r["closed_shop"] is True


def test_a_refusal_after_closing_the_shop_says_the_b_came_first():
    g, ex = shop_open_exec("list")
    ex._open_clerks, ex._sold_at = lambda *a: [], lambda *a: []
    r = ex.buy("Potion", 1)
    assert r["reason"] == "not_sold_here" and r["hint"].startswith("the open shop was closed with B first; then: "), r


def menu_goal(ex):
    """A goal of another driver than the shop's (use_item, a PC tool, ...): done as soon as the field is free."""
    d = MenuDriver(ex.client, ex.profile, ex.rom)
    d.check = lambda: None
    return ex._goal_run(d, {"type": "x"}, ex._state(), lambda d, res: res("done", "ok"))


@pytest.mark.parametrize("goal", [lambda ex: ex.buy("Potion", 1), menu_goal])
@pytest.mark.parametrize("lands", [False, True])
@pytest.mark.parametrize("nth", [1, 2])
def test_a_bridge_failure_while_the_shop_closes_is_backed_out_and_counted(goal, lands, nth):
    g, ex = shop_open_exec("list")
    press, tries = g.press, []

    def flaky(seq):
        tries.append(seq)
        if len(tries) != nth or lands:
            press(seq)
        if len(tries) == nth:
            raise BridgeTimeout("timeout")
    g.press, g.ping = flaky, lambda: None
    r = goal(ex)
    assert (r["reason"], r["steps"], r["closed_shop"]) == ("bridge_error", len(tries), True), r
    assert "backed out to the overworld with B" in r["hint"] and {k for k, *_ in g.log} == {"B"}
    clean(g)


def test_a_bridge_failure_on_a_message_that_is_no_shop_presses_nothing_and_claims_no_b():
    for fail_at in range(2, 6):                       # 1: the read before the goal
        g, ex = shop_open_exec("clerk")
        g.screen = "talk"
        g.sync()
        n, state, read_many, g.ping = [0], g.state, g.read_many, lambda: None

        def hit(f, *a):
            n[0] += 1
            if n[0] == fail_at:
                raise BridgeTimeout("timeout")
            return f(*a)
        g.state, g.read_many = lambda: hit(state), lambda rs: hit(read_many, rs)
        r = menu_goal(ex)
        assert g.log == [] and r["steps"] == 0 and "closed_shop" not in r, r
        assert r["reason"] != "bridge_error" or "no B was pressed" in r["hint"], r


def test_a_buy_list_b_does_not_close_is_said_so_without_sending_the_player_back_to_buy():
    g, ex = shop_open_exec("list")
    g.on_list = lambda k: None
    r = ex.buy("Potion", 1)
    assert "did not close with B" in r["hint"] and "buy(item, qty)" not in r["hint"] and "closed_shop" not in r, r


def test_a_menu_not_in_front_of_a_clerk_is_left_alone_and_named():
    g = MartGame(money=1000)
    r = left_open_exec(g, "down").sell("Poké Ball", 2)
    assert r["status"] == "failed" and r["reason"] == "not_in_overworld" and g.log == []
    assert "anything else" in r["hint"] and "choose" in r["hint"]


def test_a_battle_from_the_interact_passes_through():
    g = MartGame(money=1000)
    assert real_reach_exec(g, "over", "", reason="battle").buy("Potion", 1)["reason"] == "battle" and g.log == []


# -- pure parsing ------------------------------------------------------------------------------------------------
def test_prompts_are_parsed():
    assert parse_buy_prompt("Poké Ball? And you wanted 3?\nThat will be ¥600.") == ("Poké Ball", 3, 600)
    assert parse_buy_prompt("Potion? And you wanted 12? That will be ¥2,400.") == ("Potion", 12, 2400)
    assert parse_buy_prompt("×001") is None
    assert parse_sell_prompt("I can pay ¥50.\nWould that be okay?") == 50 and parse_sell_prompt("Welcome!") is None


def test_item_list_is_found_by_structure():
    rom = make_rom()
    data = rom.bytes_at(ROM_BASE, len(rom))
    ew = bytearray(0x1000)
    struct.pack_into("<IH", ew, 0x200, ROM_BASE + LIST, 3)
    struct.pack_into("<IH", ew, 0x300, ROM_BASE + LIST, 4)                   # wrong count: not a shop list
    items = {str(k): v for k, v in ITEMS.items()}
    assert [(a - EW, ids) for a, _, ids in find_item_list(bytes(ew), data, items)] == [(0x200, LIST_IDS)]


# -- buy ------------------------------------------------------------------------------------------------------------
def test_buy_one_and_several_verified_by_money_and_bag():
    g = MartGame(money=1000)
    r = make_exec(g).buy("Potion", 2)
    assert r["status"] == "done" and r["reason"] == "bought" and r["money"] == {"before": 1000, "after": 600}
    assert r["mart_event"] == {"type": "bought", "item": "Potion", "item_id": 28, "qty": 2, "total": 400,
                               "money_before": 1000, "money_after": 600}
    assert r["qty_in_bag"] == {"before": 1, "after": 3}
    clean(g)
    g = MartGame(money=1000)
    assert make_exec(g).buy("Antidote")["money"]["after"] == 900
    clean(g)


def test_a_dropped_down_buys_the_right_item_after_correcting_the_cursor():
    g = MartGame(money=1000, drop=["Down"])                                    # the cursor stays on Poké Ball
    r = make_exec(g).buy("Antidote", 1)
    assert r["status"] == "done" and g.bag[0][43] == 1 and g.bag[1][1] == 5 and g.money == 900
    clean(g)


def test_price_mismatch_backs_out_and_spends_nothing():
    g = MartGame(money=1000, surcharge=50)
    r = make_exec(g).buy("Potion", 1)
    assert r["status"] == "interrupted" and r["reason"] == "price_mismatch" and g.money == 1000
    assert "250" in r["hint"] and g.screen == "over" and g.bad == []
    assert 28 not in g.bag.get(0, {}) or g.bag[0][28] == 1


def test_buy_refuses_before_pressing():
    ex = make_exec(MartGame(money=300))
    g = ex.client
    assert ex.buy("Potion", 2)["reason"] == "not_enough_money"
    assert ex.buy("Potiin")["reason"] == "unknown_item"
    assert ex.buy("Potion", 0)["reason"] == "bad_quantity" and ex.buy("Potion", 100)["reason"] == "bad_quantity"
    assert ex.buy("Old Rod")["reason"] == "not_for_sale"
    assert g.log == []


def test_item_not_in_the_live_list_is_refused_with_the_list():
    g = MartGame(money=5000)
    ex = make_exec(g)
    ex._nav = lambda: NS(places=[])
    r = ex.buy("Great Ball", 1)                                      # a later shop variant: not in this list
    assert r["status"] == "failed" and r["reason"] == "not_sold_here" and "Antidote" in r["hint"] and g.money == 5000
    assert g.screen == "over" and not any(k == "A" and sub in ("qty", "prompt") for k, s, sub in g.log)


def test_a_single_unit_only_when_the_shop_skips_the_quantity_window():
    g = MartGame(money=1000, bag={1: {1: 1}})
    r = make_exec(g).sell("Poké Ball", 1)
    assert r["status"] == "done" and g.money == 1050 and g.bag[1] == {}
    clean(g)


# -- sell -------------------------------------------------------------------------------------------------------------
def test_sell_happy_path_checks_the_offer_and_the_bag():
    g = MartGame(money=1000)
    r = make_exec(g).sell("Poké Ball", 2)
    assert r["status"] == "done" and r["reason"] == "sold" and g.money == 1100 and g.bag[1][1] == 3
    assert r["mart_event"]["type"] == "sold" and r["mart_event"]["total"] == 100 and r["qty_in_bag"] == {"before": 5, "after": 3}
    clean(g)


def test_sell_reads_the_row_after_the_bag_sorts_the_pocket(monkeypatch):
    monkeypatch.setitem(ITEMS, 2, {**ITEMS[2], "price": 200})  # same price: the offer alone cannot tell them apart
    g = MartGame(money=1000, bag={1: {2: 1, 1: 1}})           # RAM order [Great Ball, Poké Ball]; SELL opens it sorted
    r = make_exec(g).sell("Great Ball", 1)
    assert r["status"] == "done" and g.bag[1] == {1: 1} and g.money == 1050
    clean(g)


def test_sell_price_mismatch_backs_out():
    g = MartGame(money=1000, surcharge=7)
    r = make_exec(g).sell("Poké Ball", 1)
    assert r["status"] == "interrupted" and r["reason"] == "price_mismatch" and g.money == 1000 and g.bag[1][1] == 5
    assert g.screen == "over"


# -- slow text: nothing is pressed until the quantity window or the price YES/NO is open ---------------------------------
SLOW = 200                                                     # frames a message takes to print (slow text speed)


def test_sell_a_stack_of_one_at_slow_text_presses_no_a_before_the_offer_is_checked():
    g = MartGame(money=1000, bag={1: {1: 1}}, slow=SLOW)       # one held: no quantity window, the offer at once
    r = make_exec(g).sell("Poké Ball", 1)
    assert r["status"] == "done" and g.money == 1050 and g.bag[1] == {}
    clean(g)                                                   # no A while the offer printed
    g = MartGame(money=1000, bag={1: {1: 1}}, slow=SLOW, surcharge=7)
    r = make_exec(g).sell("Poké Ball", 1)
    assert r["reason"] == "price_mismatch" and g.money == 1000 and g.bag[1] == {1: 1}
    clean(g)


def test_buy_an_important_item_at_slow_text_presses_no_a_before_the_price_is_checked():
    lst = [*LIST_IDS, 300]
    g = MartGame(money=5000, lst=lst, slow=SLOW)               # importance: "You wanted X? That'll be ¥Y." and YES/NO
    r = make_exec(g).buy("Go-Goggles", 1)
    assert r["status"] == "done" and g.money == 4000 and g.bag[0][300] == 1
    clean(g)
    g = MartGame(money=5000, lst=lst, slow=SLOW, surcharge=50)
    r = make_exec(g).buy("Go-Goggles", 1)
    assert r["reason"] == "price_mismatch" and g.money == 5000 and 300 not in g.bag[0]
    clean(g)
    g = MartGame(money=5000, lst=lst, slow=SLOW)
    r = make_exec(g).buy("Go-Goggles", 2)                      # only one can be bought this way
    assert r["status"] == "failed" and r["reason"] == "quantity_unavailable" and g.money == 5000
    clean(g)


def test_quantity_three_at_slow_text_loses_no_up():
    g = MartGame(money=1000, slow=SLOW)
    r = make_exec(g).buy("Potion", 3)
    assert r["status"] == "done" and g.money == 400 and g.bag[0][28] == 4
    clean(g)
    g = MartGame(money=1000, slow=SLOW)
    r = make_exec(g).sell("Poké Ball", 3)
    assert r["status"] == "done" and g.money == 1150 and g.bag[1][1] == 2
    clean(g)


def test_key_items_hms_and_more_than_held_are_refused_before_pressing():
    g = MartGame()
    ex = make_exec(g)
    assert ex.sell("Old Rod")["reason"] == "not_sellable" and ex.sell("Hm01")["reason"] == "not_sellable"
    assert ex.sell("Poké Ball", 6)["reason"] == "not_in_bag" and ex.sell("Antidote")["reason"] == "not_in_bag"
    assert g.log == []


def test_not_discovered_presses_nothing():
    g = MartGame()
    ex = make_exec(g)
    del ex.profile.layouts["Mart"]
    r = ex.buy("Potion")
    assert r["reason"] == "not_discovered" and "--only mart" in r["hint"] and g.log == []


# -- rules ---------------------------------------------------------------------------------------------------------------
def test_banned_items_cannot_be_bought(env):
    eng = make_engine(env, banned_items=["great ball"])
    assert "banned" in eng.check("buy", {"item": "Great Ball", "qty": 1}, st())
    assert eng.check("buy", {"item": "Potion", "qty": 1}, st()) is None
    assert eng.check("sell", {"item": "Great Ball", "qty": 1}, st()) is None


def test_a_shop_goal_clears_stale_evolution_answers_like_every_field_goal():
    g = MartGame(money=1000)
    ex = make_exec(g)
    ex._battle = NS(_evo={"cb2": 1, "nick": "M1"})
    ex._learn_allow_evo = False
    assert ex.buy("Potion", 1)["status"] == "done"
    assert ex._battle._evo is None and ex._learn_allow_evo is True


def test_a_turn_tap_that_moved_the_player_passes_through_unchanged():
    g = MartGame(money=1000)
    ex = real_reach_exec(g, "over", "")
    ex.interact = lambda face: {"status": "interrupted", "reason": "moved", "hint": "the turn tap moved the player"}
    r = ex.buy("Potion", 1)
    assert (r["status"], r["reason"], r["hint"]) == ("interrupted", "moved", "the turn tap moved the player")
    assert "closed" not in r and g.log == []


def test_a_trainer_stop_on_the_way_to_the_mart_names_what_the_player_can_call():
    """buy and sell take no fight_trainers: a two-trainer stop's "call again with fight_trainers=True" is not passed
    on alone; the hint names the walk that can."""
    g = MartGame(money=1000)
    ex = real_reach_exec(g, "clerk", "")
    ex._nav = lambda: NS(places=[{"map": "9.9", "kind": "mart"}])
    ex.travel_to = lambda target, **kw: {"status": "interrupted", "reason": "trainer_ahead", "hint": "A and B would see you",
                                   "double": True, "two_trainers": True}
    r = ex.buy("Potion", 1)
    assert r["reason"] == "trainer_ahead" and "buy and sell take no fight_trainers" in r["hint"]
    assert 'travel_to("9.9", fight_trainers=True)' in r["hint"]          # the mart that sells it, not any mart


def test_a_door_stop_on_the_way_to_the_mart_names_the_travel_that_can_try_it():
    """Review of a5d0b6b: buy takes no try_doors and calling it again stops again: the hint names travel_to."""
    from pipeline.exec.travel import TRY_DOORS
    g = MartGame(money=1000)
    ex = real_reach_exec(g, "clerk", "")
    ex._nav = lambda: NS(places=[{"map": "9.9", "kind": "mart"}])
    ex.travel_to = lambda target, **kw: {"status": "interrupted", "reason": "door_condition_unknown", "steps": 0,
                                         "doors": [{"map": "0.1", "at": [3, 3], "needs": ["flag 0x50 set"]}],
                                         "hint": "nothing was pressed: the way goes through the door at (3, 3) of map 0.1, "
                                                 "which opens only flag 0x50 set" + TRY_DOORS}
    r = ex.buy("Potion", 1)
    assert r["reason"] == "door_condition_unknown" and r["doors"][0]["at"] == [3, 3]
    assert "Call again" not in r["hint"] and 'travel_to("9.9", try_doors=True), then call the tool again' in r["hint"]
    assert r["resume"] == "walk there with travel_to first (see hint), then call the tool again"


def test_a_detour_stop_on_the_way_to_the_mart_names_the_travel_that_walks_around():
    g = MartGame(money=1000)
    ex = real_reach_exec(g, "clerk", "")
    ex._nav = lambda: NS(places=[{"map": "9.9", "kind": "mart"}])
    ex.travel_to = lambda target, **kw: {"status": "interrupted", "reason": "trainer_ahead", "hint": "the way around is long",
                                   "detour": True}
    r = ex.buy("Potion", 1)
    assert r["reason"] == "trainer_ahead" and 'travel_to("9.9", detour_limit=None)' in r["hint"]
    assert r["resume"] == "walk there with travel_to first (see hint), then call the tool again"


def test_the_walk_to_the_clerk_never_stops_for_a_detour():
    g = MartGame(money=1000)
    ex = real_reach_exec(g, "clerk", "")
    ex._nurse_spot = lambda world, s, o, held=None: ((s.x + 2, s.y), "up")
    seen = []
    ex.walk_to = lambda x, y, **kw: seen.append(kw) or {"status": "interrupted", "reason": "trainer_ahead", "hint": "h"}
    r = ex.buy("Potion", 1)
    ex.buy("Potion", 1, confirm=True)       # a street stall's walk can cross grass: the caller's consent goes through
    assert r["reason"] == "trainer_ahead" and seen == [{"confirm": False, "detour_limit": None},
                                                       {"confirm": True, "detour_limit": None}]



def test_a_clerk_whose_only_front_tile_is_held_by_an_object_that_never_moves_refuses_at_once():
    """The clerk (1,1) walled on its other sides, so (1,2) is the only tile in front; object 4 (face down) stands there."""
    g = MartGame(money=1000)
    ex = real_reach_exec(g, "clerk", "")
    del ex._nurse_spot
    ex._clerks = lambda key, iid, s=None: [{"local_id": 1, "x": 1, "y": 1}]
    w, h = 6, 8
    gw = w + 15
    grid = [0] * (gw * (h + 14))
    for x, y in ((0, 1), (2, 1), (1, 0)):
        grid[(y + 7) * gw + x + 7] = 1 << 10
    world = World(8, 6, w, h, grid, MapData(0, w, h, bytes(1024), bytes(1024)), set())
    world.map.objects = [ObjectEvent(local_id=4, graphics_id=20, x=1, y=2, elevation=0, script=0, flag_id=0,
                                     movement_type=8)]
    ex.world_cache = NS(get=lambda *a: world)
    frames = [0]
    g.advance = lambda n: frames.__setitem__(0, frames[0] + n) or 0
    base = g.state
    g.state = lambda: dataclasses.replace(base(), objects=[Obj(4, 1, 2, 0, 20, False)])
    walks = []
    ex.walk_to = lambda *a, **kw: walks.append(a) or {"status": "done", "reason": "reached", "steps": 2}
    r = ex.buy("Potion", 1)
    assert (r["status"], r["reason"], r["blocked_by"]) == ("failed", "clerk_blocked", {"local_id": 4, "at": [1, 2]})
    assert r["hint"].startswith("object local id 4 stands on (1,2), the only reachable tile in front of the clerk; another Mart")
    assert frames == [0] and walks == [] and g.log == []


def stacked_clerks_exec(g, front_obj=None, boxed=False):
    """A Mart counter: clerks 1 at (1,1) and 2 at (1,2) behind counter tiles (2,1), (2,2), walled behind; the floor is
    x >= 3, so clerk 1's only front tile is (3,1). The other clerk's tile (1,2) touches clerk 1 but no one can reach it.
    ``front_obj``: a wanderer (local 4) staying on (3,1); ``boxed``: the player at (5,5) walled in, (3,1) free."""
    ex = real_reach_exec(g, "clerk", "")
    del ex._nurse_spot
    ex._clerks = lambda key, iid, s=None: [{"local_id": 1, "x": 1, "y": 1}]
    w, h = 8, 8
    gw = w + 15
    attrs = b"".join(i.to_bytes(2, "little") for i in range(512))       # metatile id = behaviour
    grid = [0] * (gw * (h + 14))
    walls = [(0, 0), (1, 0), (2, 0), (0, 1), (0, 2), (0, 3), (1, 3), (2, 3)]
    walls += [(4, 5), (6, 5), (5, 4), (5, 6)] if boxed else []
    for x, y in walls:
        grid[(y + 7) * gw + x + 7] = 1 << 10
    for y in (1, 2):
        grid[(y + 7) * gw + 2 + 7] = 0x80 | 1 << 10                        # MB_COUNTER, solid
    world = World(8, 6, w, h, grid, MapData(0, w, h, attrs, bytes(1024)), set())
    world.map.objects = [ObjectEvent(local_id=i, graphics_id=20, x=1, y=i, elevation=0, script=0, flag_id=0,
                                     movement_type=8) for i in (1, 2)] + (
        [ObjectEvent(local_id=4, graphics_id=20, x=3, y=1, elevation=0, script=0, flag_id=0, movement_type=2)]
        if front_obj else [])
    ex.world_cache = NS(get=lambda *a: world)
    g.advance = lambda n: 0
    base = g.state
    objs = [Obj(1, 1, 1, 0, 20, False), Obj(2, 1, 2, 0, 20, False)] + ([Obj(4, 3, 1, 0, 20, False)] if front_obj else [])
    g.state = lambda: dataclasses.replace(base(), x=5, y=5, objects=objs)
    ex.walk_to = lambda *a, **kw: {"status": "done", "reason": "reached", "steps": 2}
    return ex


def test_a_wanderer_on_the_front_tile_is_named_not_the_other_clerk():
    r = stacked_clerks_exec(MartGame(money=1000), front_obj=True).buy("Potion", 1)
    assert (r["reason"], r["blocked_by"]) == ("clerk_blocked", {"local_id": 4, "at": [3, 1]})
    assert r["hint"].startswith("object local id 4 stands on (3,1), the only reachable tile in front of the clerk")


def test_a_free_front_tile_out_of_reach_is_no_access_not_the_other_clerk():
    r = stacked_clerks_exec(MartGame(money=1000), boxed=True).buy("Potion", 1)
    assert r["reason"] == "no_access_to_clerk" and "blocked_by" not in r


# -- which shop buy walks to (places.json marts, shop events per clerk, distance by _routes) --------------------------
SHOPS = [{"map": "1.1", "kind": "mart", "town": "Lavaridge Town"},        # the Herb Shop: nearest, no Potion
         {"map": "1.2", "kind": "mart", "town": "Lavaridge Town"},
         {"map": "2.2", "kind": "mart", "town": "Fallarbor Town"},
         {"map": "3.3", "kind": "mart", "town": "Mauville City"}]
STEPS = {"1.1": 5, "1.2": 9, "2.2": 40, "3.3": 80}


def shop_exec(g, sells, here=None):
    """Outside a mart (map 8.6) unless ``here``; ``sells``: the marts whose shop event lists the item."""
    ex = real_reach_exec(g, "clerk", "")
    ex._nav = lambda: NS(places=SHOPS + ([{"map": here, "kind": "mart", "town": "Here"}] if here else []),
                         map_names={k: f"Map {k}" for k in STEPS})
    ex._clerks = lambda key, iid, s=None: [NS()] if key in sells else []
    ex._routes = lambda keys, s, limit=4: [{"map": k, "steps": STEPS[k], "trainers_on_path": []} for k in keys
                                                if k in STEPS][:limit]
    went, ex.travel_kw = [], []
    ex.travel_to = lambda target, **kw: (went.append(target), ex.travel_kw.append(kw)) and {
        "status": "interrupted", "reason": "battle", "hint": "h"}
    return ex, went



def test_a_stale_world_graph_refuses_the_walk_to_a_mart():
    for sells in ({"1.2"}, {"1.2", "2.2"}):          # one seller (travel) or several (routes first)
        g = MartGame(money=1000)
        ex, went = shop_exec(g, sells)
        ex._graph_stale = lambda: True
        r = ex.buy("Potion", 1)
        assert (r["status"], r["reason"]) == ("failed", "world_graph_stale") and went == [] and g.log == []

def test_buy_walks_past_a_nearer_shop_that_does_not_sell_the_item():
    g = MartGame(money=1000)
    ex, went = shop_exec(g, {"1.2", "3.3"})
    ex.buy("Potion", 1)
    assert went == ["1.2"]


def test_buy_walks_to_the_only_far_shop_that_sells_it():
    g = MartGame(money=1000)
    ex, went = shop_exec(g, {"3.3"})
    ex.buy("Potion", 1)
    assert went == ["3.3"]


def test_buy_takes_the_town_and_refuses_before_travel_when_nothing_sells_it():
    g = MartGame(money=1000)
    ex, went = shop_exec(g, {"1.2", "3.3"})
    ex.buy("Potion", 1, town="Mauville City")
    assert went == ["3.3"]
    ex.buy("Potion", 1, town=" 1.2 ")                               # the mart's map id
    assert went == ["3.3", "1.2"]
    r = ex.buy("Potion", 1, town="Fallarbor Town Mart")
    assert r["reason"] == "not_sold_here" and went == ["3.3", "1.2"] and r["goal"]["town"] == "Fallarbor Town Mart"
    assert [x["map"] for x in r["sold_at"]] == ["1.2", "3.3"]
    r = ex.buy("Potion", 1, town="Nowhere")
    assert r["reason"] == "bad_target" and "Mauville City" in r["towns"] and went == ["3.3", "1.2"]
    ex, went = shop_exec(g, set())
    r = ex.buy("Potion", 1)
    assert (r["status"], r["reason"], r["sold_at"], went) == ("failed", "not_sold_here", [], [])
    assert g.log == []


def test_inside_a_mart_that_does_not_sell_it_says_where_it_is_sold():
    g = MartGame(money=1000)
    ex, went = shop_exec(g, {"1.2", "3.3", "2.2"}, here="8.6")
    r = ex.buy("Potion", 1)
    assert r["status"] == "failed" and r["reason"] == "not_sold_here" and went == [] and g.log == []
    assert r["sold_at"] == [{"map": "1.2", "map_name": "Map 1.2", "town": "Lavaridge Town"},
                            {"map": "2.2", "map_name": "Map 2.2", "town": "Fallarbor Town"},
                            {"map": "3.3", "map_name": "Map 3.3", "town": "Mauville City"}]
    assert "sold_at_order" not in r
    ex._graph_stale = lambda: True
    assert ex.buy("Potion", 1)["sold_at_order"] == "by map key, not distance: the world graph is stale"


def test_a_shop_variant_without_the_item_also_says_where_it_is_sold():
    g = MartGame(money=5000)
    ex, _ = shop_exec(g, {"8.6", "2.2"}, here="8.6")
    r = ex.buy("Great Ball", 1)                                      # the event lists it, the live list does not
    assert r["reason"] == "not_sold_here" and "Antidote" in r["hint"]
    assert [x["map"] for x in r["sold_at"]] == ["2.2", "8.6"]        # 8.6 is not routed here: it goes last


# -- Task 19 review: the walk to a shop stops for an encounter at risk; buy says which shop it used ----------------
def test_buy_and_sell_pass_confirm_to_the_walk_false_by_default():
    g = MartGame(money=1000)
    ex, _ = shop_exec(g, {"1.2"})
    ex.buy("Potion", 1)
    ex.buy("Potion", 1, confirm=True)
    ex.sell("Potion", 1)
    ex.sell("Potion", 1, confirm=True)
    assert ex.travel_kw == [{"confirm": False}, {"confirm": True}, {"confirm": False}, {"confirm": True}]


def test_an_encounter_at_risk_on_the_way_to_the_shop_is_returned_with_how_to_go_ahead():
    g = MartGame(money=1000)
    ex, _ = shop_exec(g, {"1.2"})
    ex.travel_to = lambda target, **kw: {"status": "interrupted", "reason": "encounter_at_risk", "hint": "no Poke Balls",
                                         "resume": "call travel_to again with the same target and confirm=True to continue from here"}
    r = ex.buy("Potion", 1)
    assert (r["status"], r["reason"], r["hint"]) == ("interrupted", "encounter_at_risk", "no Poke Balls")
    assert r["resume"] == "call the tool again with confirm=True to continue from here" and g.log == []


def test_no_reachable_seller_among_several_presses_nothing_and_says_where_it_is_sold():
    g = MartGame(money=1000)
    ex, went = shop_exec(g, {"1.2", "3.3"})
    ex._routes = lambda keys, s, limit=4: []
    r = ex.buy("Potion", 1)
    assert (r["status"], r["reason"], went, g.log) == ("failed", "no_path", [], [])
    assert "no walking path" in r["hint"] and [x["map"] for x in r["sold_at"]] == ["1.2", "3.3"]


def test_a_done_buy_says_which_shop_it_went_to():
    g = MartGame(money=1000)
    ex, went = shop_exec(g, {"1.2"})

    def travel(target, **kw):
        went.append(target)
        g.map = (1, 2)
        return {"status": "done", "reason": "arrived", "steps": 9}
    ex.travel_to = travel
    r = ex.buy("Potion", 1)
    assert r["status"] == "done" and r["shop"] == {"map": "1.2", "town": "Lavaridge Town", "steps": 9}


def test_not_sold_hint_says_only_what_the_map_data_knows():
    g = MartGame(money=1000)
    ex, _ = shop_exec(g, set())
    assert "no shop the map data (places.json) marks as a mart" in ex.buy("Potion", 1)["hint"]


def test_a_trainer_stop_on_the_way_to_the_mart_or_the_clerk_carries_the_trainers_bag():
    """Task 20 review: buy's trainer_ahead keeps the walk's `trainers` (team and bag), not only the hint."""
    seen = {"avoided": False, "on_path": [{"trainer": "Hiker Ed", "at": [4, 0], "items": ["Hyper Potion"]}]}
    g = MartGame(money=1000)
    ex = real_reach_exec(g, "clerk", "")
    ex._nav = lambda: NS(places=[{"map": "9.9", "kind": "mart"}])
    ex.travel_to = lambda target, **kw: {"status": "interrupted", "reason": "trainer_ahead", "hint": "h", "trainers": seen}
    assert ex.buy("Potion", 1)["trainers"] == seen
    g = MartGame(money=1000)
    ex = real_reach_exec(g, "clerk", "")
    ex._nurse_spot = lambda world, s, o, held=None: ((s.x + 2, s.y), "up")
    ex.walk_to = lambda x, y, **kw: {"status": "interrupted", "reason": "trainer_ahead", "hint": "h", "trainers": seen}
    assert ex.buy("Potion", 1)["trainers"] == seen


def test_a_blocked_way_to_the_mart_counts_the_steps_says_it_moved_and_promises_no_continue():
    """As the PC tools (7f82ed3): the steps walked, a `moved` entry, travel_to's own hint and no "call again"."""
    g = MartGame(money=1000)
    ex, _ = shop_exec(g, {"1.2"})

    def travel(target, **kw):
        g.map = (7, 7)
        return {"status": "failed", "reason": "blocked", "steps": 30, "blocked": [[7, 6, "left"]],
                "hint": "object local id 15 at (7, 6) was in the way"}
    ex.travel_to = travel
    r = ex.buy("Potion", 1)
    assert (r["status"], r["reason"], r["steps"], r["blocked"]) == ("failed", "blocked", 30, [[7, 6, "left"]])
    assert r["moved"] == {"from": {"map": "8.6", "at": [1, 5]}, "steps": 30, "to": {"map": "7.7", "at": [1, 5]}}
    assert r["hint"].startswith("object local id 15 at (7, 6) was in the way. Calling the tool again meets the same stop")
    assert "resume" not in r and g.log == []
    ex.travel_to = lambda target, **kw: {"status": "interrupted", "reason": "dialogue", "steps": 0, "hint": "hi"}
    r = ex.sell("Potion", 1)
    assert "moved" not in r and r["hint"] == "hi"


def test_after_a_trip_a_refused_or_done_buy_counts_the_steps_and_says_where_the_player_stands():
    for refusal in (True, False):
        g = MartGame(money=1000)
        ex, _ = shop_exec(g, {"1.2"})

        def travel(target, **kw):
            g.map = (1, 2)
            return {"status": "done", "reason": "arrived", "steps": 9}
        ex.travel_to = travel
        if refusal:
            ex.interact = lambda face: {"status": "failed", "reason": "door_ahead", "hint": "a door is ahead", "steps": 0}
        r = ex.buy("Potion", 1)
        assert r["moved"] == {"from": {"map": "8.6", "at": [1, 5]}, "steps": 9, "to": {"map": "1.2", "at": [1, 5]}}
        if refusal:
            assert (r["status"], r["reason"], r["steps"]) == ("failed", "door_ahead", 9) and g.log == []
        else:
            assert r["status"] == "done" and r["steps"] > 9          # the presses at the clerk, then the 9 tiles


def test_interacts_refusals_pass_through_with_their_own_hint():
    for reason in ("door_ahead", "facing_unknown", "tiles_unread"):
        g = MartGame(money=1000)
        ex = real_reach_exec(g, "over", "")
        ex.interact = lambda face, reason=reason: {"status": "failed", "reason": reason, "hint": f"{reason} hint"}
        r = ex.buy("Potion", 1)
        assert (r["status"], r["reason"], r["hint"]) == ("failed", reason, f"{reason} hint") and g.log == []


TRIP_STOPS = [  # travel_to's own stop shapes: (stop, the resume the tool must give, the key it must copy)
    ({"status": "interrupted", "reason": "ride", "steps": 3, "ride": {"map": "0.0", "at": [4, 2], "to": "0.7"},
      "hint": "a ride; once you land, call travel_to again with the same target"}, None, "ride"),
    ({"status": "interrupted", "reason": "step_trigger", "steps": 1, "trigger": {"at": [3, 0], "kind": "push_back"},
      "hint": "pushed back"}, None, "trigger"),
    ({"status": "interrupted", "reason": "warp_ahead", "steps": 1, "hint": "a hole"}, None, None),
    ({"status": "interrupted", "reason": "prompt_door", "steps": 2, "door": {"map": "8.1", "at": [1, 0], "face": "up"},
      "resume": "answer_prompt('yes') to go through, then call travel_to again with the same target", "hint": "go?"},
     "answer_prompt('yes') to go through, then call the tool again", "door"),
    ({"status": "interrupted", "reason": "dialogue", "steps": 1, "arrival": {"map": "0.1", "at": [1, 1]},
      "resume": "call travel_to again with the same target to continue from here", "hint": "hi"},
     "call the tool again to continue from here", "arrival"),
]


def test_buy_passes_travels_stop_through_whole():
    """Final review (world 1, rest 3): buy said "call the tool again" at a ride, a step trigger and a prompt door."""
    for stop, resume, key in TRIP_STOPS:
        g = MartGame(money=1000)
        ex, _ = shop_exec(g, {"1.2"})
        ex.travel_to = lambda target, stop=stop, **kw: dict(stop)
        r = ex.buy("Potion", 1)
        assert r["reason"] == stop["reason"] and r.get("resume") == resume and g.log == [], r
        assert key is None or r[key] == stop[key]
        assert "travel_to again with the same target" not in r["hint"]


def test_unreachable_sellers_say_a_boat_or_closed_gate_is_needed():
    g = MartGame(money=1000)
    ex, _ = shop_exec(g, {"1.2", "3.3"})
    ex._routes = lambda keys, s, limit=4: []
    h = ex.buy("Potion", 1)["hint"]
    assert "2 marts sell this item" in h and "boat" in h and "closed gate" in h and "nothing was pressed" in h


# -- a clerk whose shop opens only after a story flag (places.json mart `when`): buy/sell go to another mart ---------
GATE = [[{"flag": 272, "set": True}]]
LOCAL = {"1.1": 1, "1.2": 2, "2.2": 3, "3.3": 4, "8.6": 5}


def flags_with(*ns):
    fl = bytearray(64)
    for n in ns:
        fl[n // 8] |= 1 << n % 8
    return bytes(fl)


def gated_exec(g, sells, flags=flags_with(), when=GATE, here=None):
    """shop_exec whose Lavaridge Herb Shop (1.1, the nearest) is gated by ``when``; the world flags read ``flags``."""
    ex, went = shop_exec(g, sells)
    ex._nav = lambda: NS(places=[dict(p, object={"local_id": LOCAL[p["map"]]}, **({"when": when} if p["map"] in ("1.1", here) else {}))
                                 for p in SHOPS + ([{"map": here, "kind": "mart", "town": "Here"}] if here else [])],
                         map_names={k: f"Map {k}" for k in STEPS})
    ex._clerks = lambda key, iid, s=None: [{"local_id": LOCAL[key]}] if key in sells else []
    ex._shops = lambda: [{"map": k, "object_id": LOCAL[k], "items": [{"item": 28}]} for k in sorted(sells)]
    base = g.state
    ex._state = lambda: dataclasses.replace(base(), flags=flags)
    return ex, went


def test_buy_leaves_out_a_shut_clerk_and_goes_to_the_open_one():
    ex, went = gated_exec(MartGame(money=1000), {"1.1", "1.2"})
    ex.buy("Potion", 1)
    assert went == ["1.2"]                                           # 1.1 is nearer, but shut


def test_the_clerk_is_open_again_once_the_flag_is_set():
    ex, went = gated_exec(MartGame(money=1000), {"1.1", "1.2"}, flags=flags_with(272))
    r = ex.buy("Potion", 1)
    assert went == ["1.1"] and "closed_marts" not in r


def test_a_gate_that_cannot_be_read_shuts_nothing():
    for flags in (b"", bytes(10)):                                   # no flags read; flag 272 lies past the flags read
        ex, went = gated_exec(MartGame(money=1000), {"1.1", "1.2"}, flags=flags)
        r = ex.buy("Potion", 1)
        assert went == ["1.1"] and "closed_marts" not in r
    ex, went = gated_exec(MartGame(money=1000), {"1.1", "1.2"}, when=[[{"var": 0x4000, "op": "eq", "value": 3}]])
    ex.buy("Potion", 1)                                              # a variable check nothing reads (no `var`)
    assert went == ["1.1"]


def test_one_open_path_of_the_gate_keeps_the_clerk_open():
    ex, went = gated_exec(MartGame(money=1000), {"1.1", "1.2"}, when=GATE + [[{"flag": 273, "set": True}]],
                          flags=flags_with(273))
    ex.buy("Potion", 1)
    assert went == ["1.1"]


def test_a_done_buy_names_the_marts_it_left_out_and_when_they_open():
    g = MartGame(money=1000)
    ex, went = gated_exec(g, {"1.1", "1.2"})

    def travel(target, **kw):
        went.append(target)
        g.map = (1, 2)
        return {"status": "done", "reason": "arrived", "steps": 9}
    ex.travel_to = travel
    r = ex.buy("Potion", 1)
    assert r["status"] == "done" and went == ["1.2"]
    (c,) = r["shop"]["closed_marts"]
    assert (c["map"], c["town"]) == ("1.1", "Lavaridge Town") and "272" in c["opens"]


def test_when_only_a_shut_clerk_sells_it_nothing_is_walked_and_the_hint_says_why():
    g = MartGame(money=1000)
    ex, went = gated_exec(g, {"1.1"})
    r = ex.buy("Potion", 1)
    assert (r["status"], r["reason"], went, g.log) == ("failed", "not_sold_here", [], [])
    assert r["sold_at"] == [] and [c["map"] for c in r["closed_marts"]] == ["1.1"] and "closed_marts" in r["hint"]


def test_buy_inside_a_shut_mart_goes_to_an_open_seller():
    ex, went = gated_exec(MartGame(money=1000), {"1.2", "8.6"}, here="8.6")
    ex.buy("Potion", 1)
    assert went == ["1.2"]


def test_sell_walks_to_the_nearest_open_mart_not_the_nearest_of_all():
    ex, went = gated_exec(MartGame(money=1000), set())
    ex.sell("Potion", 1)
    assert went == ["1.2"]                                           # the shut 1.1 (5 steps) is left out
    ex, went = gated_exec(MartGame(money=1000), set(), flags=flags_with(272))
    ex.sell("Potion", 1)
    assert went == ["mart"]                                          # nothing shut: travel_to picks the nearest itself


def test_sell_routes_to_a_mart_building_not_a_street_stall_as_travel_to_mart_does():
    ex, went = gated_exec(MartGame(money=1000), set())
    places = ex._nav().places
    next(p for p in places if p["map"] == "1.2")["outdoor"] = True
    ex._nav = lambda: NS(places=places, map_names={})
    ex.sell("Potion", 1)
    assert went == ["2.2"]                                           # 1.1 shut, 1.2 a stall


def test_sell_inside_a_shut_mart_walks_to_an_open_one():
    ex, went = gated_exec(MartGame(money=1000), set(), here="8.6")
    ex.sell("Potion", 1)
    assert went == ["1.2"]


def test_sell_with_no_open_mart_reachable_presses_nothing_and_names_the_shut_ones():
    g = MartGame(money=1000)
    ex, went = gated_exec(g, set())
    ex._routes = lambda keys, s, limit=4: []
    r = ex.sell("Potion", 1)
    assert (r["status"], r["reason"], went, g.log) == ("failed", "no_places", [], [])
    assert [c["map"] for c in r["closed_marts"]] == ["1.1"]


def test_sell_with_a_stale_world_graph_refuses_when_a_clerk_is_shut():
    ex, went = gated_exec(MartGame(money=1000), set())
    ex._graph_stale = lambda: True
    assert ex.sell("Potion", 1)["reason"] == "world_graph_stale" and went == []


def test_no_gated_clerk_leaves_the_walk_unchanged():
    ex, went = gated_exec(MartGame(money=1000), {"1.1", "1.2"}, when=None)
    r = ex.buy("Potion", 1)
    assert went == ["1.1"] and "closed_marts" not in r
    ex.sell("Potion", 1)
    assert went == ["1.1", "mart"]


def test_buy_and_sell_pass_on_wild_to_travel_and_list_its_wild_runs():
    """notes 428, 437: on_wild reaches travel_to only when not the default; its runs and its why-not come back."""
    run = {"species": "Poochyena", "level": 4, "area": "Route 101", "verdict": "dupe"}

    def walked(stop=None):
        g = MartGame(money=1000)
        ex, _ = shop_exec(g, {"1.2"})

        def travel(target, **kw):
            ex.travel_kw.append(kw)
            if stop:
                return stop
            g.map = (1, 2)
            return {"status": "done", "reason": "arrived", "steps": 9, "wild_runs": [run]}
        ex.travel_to = travel
        return ex
    for call in (lambda ex, **kw: ex.buy("Potion", 1, **kw), lambda ex, **kw: ex.sell("Potion", 1, **kw)):
        ex = walked()
        r = call(ex, on_wild="run")
        assert r["status"] == "done" and ex.travel_kw == [{"confirm": False, "on_wild": "run"}]
        assert r["wild_runs"] == [run]
        ex = walked()
        call(ex)
        assert ex.travel_kw == [{"confirm": False}]
        ex = walked({"status": "interrupted", "reason": "battle", "steps": 3, "hint": "h",
                     "wild_not_run": "not run: not a single battle"})
        r = call(ex, on_wild="run")
        assert r["reason"] == "battle" and r["wild_not_run"] == "not run: not a single battle"


def test_buy_with_a_town_passes_on_the_still_object_that_blocks_the_way():
    """D-290: Lilycove's rival stands in the Department Store's only way: buy names her as travel_to does."""
    g = MartGame(money=1000)
    ex, went = shop_exec(g, {"3.3"})
    by = [{"local_id": 3, "name": "May", "kind": "trainer", "at": [27, 7], "talk_from": [27, 8], "facing": "up"}]
    ex.travel_to = lambda target, **kw: went.append(target) and None or {
        "status": "failed", "reason": "no_path", "hint": "the way is blocked by May at (27, 7)", "blocked_by": by}
    r = ex.buy("Potion", 1, town="Mauville City")
    assert went == ["3.3"] and r["reason"] == "no_path" and r["blocked_by"] == by and g.log == []


# -- D-346: a shop variant shut now does not sell; not_sold_here names only the shut marts of the asked town ----------
LATER = [[{"flag": 300, "set": True}]]


def variant_exec(flags=flags_with()):
    """Lavaridge 1.1's clerk lists Potion only in a variant open once flag 300 is set (its other variant is open);
    Fallarbor 2.2's clerk sells it but is shut (GATE). The real _clerks reads these shop events."""
    g = MartGame(money=1000)
    ex, went = shop_exec(g, set())
    del ex._clerks
    places = [dict(p, object={"local_id": LOCAL[p["map"]]}, **({"when": GATE} if p["map"] == "2.2" else {}))
              for p in SHOPS]
    ex._nav = lambda: NS(places=places, map_names={})
    ex._shops = lambda: [{"map": "1.1", "object_id": 1, "items": [{"item": 28}], "when": LATER},
                         {"map": "1.1", "object_id": 1, "items": [{"item": 13}], "when": [[{"flag": 300, "set": False}]]},
                         {"map": "2.2", "object_id": 3, "items": [{"item": 28}]}]
    base = g.state
    ex._state = lambda: dataclasses.replace(base(), flags=flags)
    return ex, went, g


def test_a_shop_variant_shut_now_is_not_a_seller_and_is_named_with_what_opens_it():
    ex, went, g = variant_exec()
    r = ex.buy("Potion", 1, town="Lavaridge Town")
    assert (r["status"], r["reason"], went, g.log) == ("failed", "not_sold_here", [], [])
    (c,) = r["closed_marts"]                                         # Fallarbor's shut 2.2 is not in the asked town
    assert (c["map"], c["town"]) == ("1.1", "Lavaridge Town") and "300" in c["opens"] and "closed_marts" in r["hint"]
    ex, went, _ = variant_exec(flags=flags_with(300))
    ex.buy("Potion", 1, town="Lavaridge Town")
    assert went == ["1.1"]


def test_a_town_with_no_shut_mart_names_none():
    ex, went, _ = variant_exec()
    r = ex.buy("Potion", 1, town="Mauville City")
    assert r["reason"] == "not_sold_here" and "closed_marts" not in r and "story step" not in r["hint"]
    r = ex.buy("Potion", 1)                                          # no town: every shut seller
    assert r["reason"] == "not_sold_here" and [c["map"] for c in r["closed_marts"]] == ["1.1", "2.2"]


# -- a badge-count mart (`pokemart NULL`): what buy, sell and find_item say at 0, 1 and 8 badges ----------------------
def badge_mart():
    """(executor factory by badge count, shop events): the events as the extractor writes them from a synthetic ROM."""
    from tests.test_extract_scan import BADGES, STOCK, STOCK_B, mart_ctx, of
    shops = of(mart_ctx(STOCK, STOCK_B), "shop")

    def at(n):
        g = MartGame(money=1000)
        ex, went = shop_exec(g, set())
        del ex._clerks
        ex._items_cache = {28: ITEMS[28], **{i: {"id": i, "name": f"Item{i}", "pocket": "Items", "price": 100, "importance": 0}
                                             for i in range(1, 12)}}
        ex._nav = lambda: NS(places=[{"map": "0.0", "kind": "mart", "town": "Violet City", "object": {"local_id": 2}}], map_names={})
        ex._shops = lambda: shops
        base = g.state
        ex._state = lambda: dataclasses.replace(base(), flags=flags_with(*BADGES[:n]), badges=list(range(1, n + 1)))
        return ex, went, g
    return at, shops


@pytest.mark.parametrize("n, sold, later", [(0, [1], [3, 10]), (1, [1, 3], [4, 10]), (8, [1, 3, 10], [])])
def test_a_badge_count_mart_sells_what_the_badges_open(n, sold, later):
    at, _ = badge_mart()
    for i in sold:
        ex, went, _ = at(n)
        ex.buy(f"Item{i}", 1)
        assert went == ["0.0"], i
    for i in later + [2, 11]:                                        # 2 and 11: in only one of the two tables
        ex, went, g = at(n)
        r = ex.buy(f"Item{i}", 1)
        assert (r["reason"], r["sold_at"], went, g.log) == ("not_sold_here", [], [], []), i
        assert [(c["map"], c["opens"]) for c in r.get("closed_marts", [])] == (
            [("0.0", f"with {i - 2} or more badges")] if i in later else []), i
    ex, went, _ = at(n)
    ex.sell("Potion", 1)
    assert went == ["mart"]                                          # the clerk buys at any badge count


def test_find_item_names_a_badge_count_mart_once_and_only_for_items_every_table_sells(tmp_path):
    from pipeline.nuzlocke.lookups import find_item
    from pipeline.rom.extract.items import build_sources
    src = build_sources(badge_mart()[1], None)
    ex = NS(dir=tmp_path, areas={}, items={i: {"name": f"Item{i}", "sources": src.get(i, [])} for i in range(1, 12)})
    assert {i: len(find_item(ex, name=f"Item{i}")["shops"]) for i in ex.items} == {
        i: 0 if i in (2, 11) else 1 for i in range(1, 12)}
    assert {i: find_item(ex, name=f"Item{i}")["shops"][0].get("badges_needed") for i in (1, 3, 10)} == {1: None, 3: 1, 10: 8}


# -- two items with one name: a shop means the one it sells -------------------------------------------------------
def test_buy_takes_the_twin_this_clerk_sells_not_the_one_in_the_bag(monkeypatch):
    monkeypatch.setitem(ITEMS, 11, {**ITEMS[28], "id": 11})
    g = MartGame(money=1000, bag={0: {11: 5}})          # carried, sold by another Mart only
    ex = make_exec(g)
    ex._clerks = lambda key, iid, s=None: [NS()] if iid == 28 else []
    ex._sellers = lambda iid, s: {"1.2"} if iid == 11 else set()
    assert ex._selling([11, 28], g.state()) == {11: 1, 28: 2}
    r = ex.buy("Potion", 1)
    assert (r["status"], r["mart_event"]["item_id"]) == ("done", 28), r
    ex._clerks, ex._sellers = lambda key, iid, s=None: [], lambda iid, s: set()
    assert ex._selling([11, 28], g.state()) == {11: 0, 28: 0}


@pytest.mark.parametrize("carried", [28, 1028])
def test_sell_takes_the_carried_twin(monkeypatch, carried):
    monkeypatch.setitem(ITEMS, 1028, {**ITEMS[28], "id": 1028})
    g = MartGame(money=1000, bag={0: {carried: 2}}, lst=LIST_IDS)
    r = make_exec(g).sell("Potion", 1)
    assert (r["status"], r["mart_event"]["item_id"]) == ("done", carried), r
