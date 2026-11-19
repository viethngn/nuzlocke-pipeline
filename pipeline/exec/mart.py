"""buy and sell at a Poké Mart clerk.

Refuses before any press (unknown item, bad quantity, not enough money, an item no clerk of this mart sells, a key item
or HM to sell, more than the bag holds), then plays like a player: stand in front of a clerk (``places.json`` kind
``mart``; travelling to the nearest mart when not in one), interact, choose BUY or SELL from the clerk menu by the ROM
table's text, and drive the list with closed-loop checks:

- BUY: the clerk's item list is read live from RAM (a pointer to a ROM list of ids plus its count: it changes per clerk
  and with the badge count, several shop variants exist). The cursor is moved by Down/Up from the top and A opens the
  quantity window; the item is only known at the price prompt ("<Item>? And you wanted N? That will be ¥T."): a wrong item
  is backed out with B and the cursor corrected by the list distance. The prompt's item, quantity and total must equal
  the request and items.json's price x quantity before YES is pressed (else B, ``price_mismatch``, no money spent).
- SELL: the bag opens in sell mode (its callback differs from the field bag's); the item is chosen with the bag-position
  readbacks the field tools use, the quantity with Up, and the offer ("I can pay ¥X.") must equal quantity x
  price / ``sell_divisor`` (discovered: this ROM pays a quarter) before YES.
Money (``state.money``) and the bag are re-read after every goal and must have changed by exactly the price shown.
Only B leaves a screen. Nothing writes memory.
"""
from __future__ import annotations

import json
import re

from pipeline import paths
from pipeline.exec.menus import BRIDGE_ERRORS, MenuDriver, MenuError
from pipeline.exec.result import goal_result
from pipeline.rom.charmap import decode_text
from pipeline.rom.discover.mart import money, parse_buy_prompt, parse_sell_prompt

MAX_QTY = 99
GOAL_BACK = 14
POLLS = 12
TEXT_POLLS = 48                    # x 15 frames: a shop question printing at slow text speed (8 frames a letter)
QTY_RE = re.compile(r"^×(\d+)$")
THATLL_RE = re.compile(r"^you wanted (.+?)\? that'll be\D*([\d,]+)")


def buy_prompt(text: str) -> tuple[str, int, int] | None:
    """parse_buy_prompt, plus the one-unit question of an item with importance (no quantity window):
    "You wanted <Item>? That'll be ¥T. Will that be okay?" -> (item, 1, T)."""
    got = parse_buy_prompt(text)
    if got:
        return got
    flat_text = " ".join(text.split())
    m = THATLL_RE.search(flat_text.lower())
    return (flat_text[len("you wanted "):len("you wanted ") + len(m.group(1))], 1, money(m.group(2))) if m else None


class MartDriver(MenuDriver):
    NEEDS = ("gMain", "sMenu", "sLockFieldControls", "gWindows", "gStringVar4", "sMartInfo.itemList", "gBagPosition",
             "gBagPosition.pocket")

    def check(self) -> None:
        miss = [n for n in self.NEEDS if n not in self.p.symbols]
        miss += [f"mode_signatures.{n}" for n in ("overworld", "mart_list", "bag") if n not in self.p.mode_signatures]
        lay = self.p.layouts.get("Mart") or {}
        miss += [f"layouts.Mart.{k}" for k in ("menu_table", "menu", "sell_bag_callback", "sell_divisor") if k not in lay]
        if not (self.p.layouts.get("FieldMenus") or {}).get("field_bag_callback"):
            miss.append("layouts.FieldMenus.field_bag_callback")
        if miss:
            raise MenuError("not_discovered", f"needs {', '.join(miss)} in the profile: run `nuz discover <rom> --only mart` in "
                            "front of a clerk (nothing was pressed)")

    @property
    def lay(self) -> dict:
        return self.p.layouts["Mart"]

    def mart_screen(self) -> str:
        """overworld | dialogue | clerk_menu | mart_list | sell_bag | other."""
        sn = self._snap()
        sig = self.p.mode_signatures
        if sn.cb2 == sig["mart_list"]:
            return "mart_list"
        if sn.cb2 == sig["bag"]:
            return "sell_bag" if sn.bag_callback == self.lay["sell_bag_callback"] else "other"
        if sn.cb2 == sig["overworld"]:
            if sn.lock == 0:
                return "overworld"
            n = sn.menu["max"] - sn.menu["min"] + 1
            if sn.window_open and sn.window_height == 2 * n and n == len(self.lay["menu"]):
                return "clerk_menu"
            return "dialogue"
        return "other"

    def text(self) -> str:
        """The shop's message (gStringVar4) with its case kept, whitespace collapsed."""
        return " ".join(decode_text(self.c.read(self._addr("gStringVar4"), 0xC0)).split())

    def clerk_entries(self) -> list[str]:
        import struct
        base, want = self.lay["menu_table"], self.lay["menu"]
        got = []
        for i in range(len(want)):
            tp = struct.unpack("<I", self.rom.bytes_at(base + 8 * i, 4))[0]
            got.append(decode_text(self.rom.bytes_at(tp, 20)).split("\n")[0])
        if got != want:
            raise MenuError("menu_desync", f"the clerk menu table reads {got}, discovery saw {want}")
        return got

    def live_list(self) -> list[int]:
        """The item ids this clerk sells right now (the ROM list behind sMartInfo.itemList)."""
        import struct
        a = self._addr("sMartInfo.itemList")
        ptr, count = struct.unpack("<IH", self.c.read(a, 6))
        if not 0x08000000 <= ptr < 0x0A000000 or not 1 <= count <= 60:
            raise MenuError("not_discovered", f"sMartInfo.itemList reads 0x{ptr:08X} / {count}: not a shop list; run "
                            "`nuz discover <rom> --only mart`")
        return list(struct.unpack(f"<{count}H", self.rom.bytes_at(ptr, 2 * count)))

    def choose(self, text: str) -> None:
        """Clerk menu: cursor onto ``text`` (BUY / SELL), verify, A."""
        entries = self.clerk_entries()
        if self.mart_screen() != "clerk_menu":
            raise MenuError("unexpected_screen", f"the clerk menu is not open (screen {self.mart_screen()}); nothing pressed")
        want = entries.index(text)
        for _ in range(len(entries) + 1):
            cur = self.sel_cursor()
            if cur == want:
                break
            nxt = cur + (1 if cur < want else -1)
            self.press_expect("Down" if cur < want else "Up", lambda: self.sel_cursor() == nxt, f"clerk menu to {text}")
        if self.sel_cursor() != want:
            raise MenuError("menu_desync", f"the clerk menu cursor is not on {text}")
        self.tap("A", 60)

    def shown_qty(self) -> int | None:
        """The open quantity window's count: both shops write "×NNN" to gStringVar4 when it opens and on every change."""
        m = QTY_RE.match(self.text())
        return int(m.group(1)) if m else None

    def pick_quantity(self, qty: int, what: str, priced) -> None:
        """A on the chosen item, then nothing until the game shows one of two states (its question prints first, and a
        press while it prints is lost or skips it): the quantity window ("×001": Up to ``qty``, each step read back, A),
        or the price question already (``priced(text)``: a stack of one on SELL, an item with importance on BUY skip
        the window, so only 1 is possible). Ends with the YES/NO open; the caller checks the price before YES."""
        self.tap("A", 70)
        if not self.wait(lambda: self.shown_qty() is not None or priced(self.text()), TEXT_POLLS):
            raise MenuError("menu_desync", f"{what}: neither the quantity window nor the price question showed (the shop "
                            f"says {self.text()!r}); nothing confirmed")
        if self.shown_qty() is None:                       # the price question: the quantity window was skipped
            if qty != 1:
                self.wait(self.yes_no, TEXT_POLLS)
                self.tap("B", 70)
                raise MenuError("quantity_unavailable", f"{what}: the shop skipped the quantity window (only 1 is possible); backed out")
        else:
            for _ in range(qty - 1):
                n = self.shown_qty()
                self.press_expect("Up", lambda: self.shown_qty() == n + 1, f"{what}: quantity {n + 1}")
            if self.shown_qty() != qty:
                raise MenuError("menu_desync", f"{what}: the quantity window shows {self.text()!r}, not {qty}; nothing confirmed")
            self.tap("A", 70)
        if not self.wait(self.yes_no, TEXT_POLLS):
            raise MenuError("menu_desync", f"{what}: no YES/NO after the quantity (the shop says {self.text()!r}); nothing confirmed")

    def confirm_yes(self, what: str) -> None:
        """A on YES: only with the yes/no open and its cursor on entry 0."""
        if not self.wait(self.yes_no, 6):
            raise MenuError("menu_desync", f"{what}: no YES/NO is open")
        if self.sel_cursor() != 0:
            raise MenuError("menu_desync", f"{what}: the YES/NO cursor is not on YES")
        self.tap("A", 60)

    BACK_LIMIT, BACK_FRAMES = GOAL_BACK, 80      # back_to_overworld (MenuDriver) on the shop screens

    def back_screen(self) -> str:
        return self.mart_screen()


class MartMixin:
    """Expects Executor's client, profile, rom, world_cache, _state(), travel_to, interact, walk_to, _nav, _nurse_spot,
    _find_item, _read_bag."""

    _mart_cache: MartDriver | None = None
    _shop_cache: list | None = None

    @property
    def mart_driver(self) -> MartDriver:
        if self._mart_cache is None:
            self._mart_cache = MartDriver(self.client, self.profile, self.rom)
        return self._mart_cache

    def _shops(self) -> list[dict]:
        if self._shop_cache is None:
            try:
                ev = json.loads((paths.rom_dir(self.profile.rom_id) / "extracted" / "script_events.json").read_text())
            except (OSError, ValueError):
                ev = []
            ev = ev if isinstance(ev, list) else ev.get("events", [])
            self._shop_cache = [e for e in ev if e.get("type") == "shop"]
        return self._shop_cache

    def _clerks(self, key: str, iid: int | None) -> list[dict]:
        """Mart objects of map ``key`` (places.json), those with a shop variant containing ``iid`` first/only."""
        nav = self._nav()
        objs = [p["object"] for p in nav.places if p["kind"] == "mart" and p["map"] == key]
        if iid is None:
            return objs
        out = []
        for o in objs:
            for e in self._shops():
                if e.get("map") == key and e.get("object_id") == o["local_id"] and any(x["item"] == iid for x in e.get("items", [])):
                    out.append(o)
                    break
        return out

    def _reach_clerk(self, goal: dict, s, res, iid: int | None):
        """Stand in front of a clerk (one that can sell ``iid`` when given) and open the clerk menu. None when open."""
        nav = self._nav()
        marts = {p["map"] for p in nav.places if p["kind"] == "mart"}
        if not marts:
            return res("failed", "no_places", hint="extracted/places.json has no mart (run nuz extract --only places)")
        key = f"{s.map_group}.{s.map_num}"
        if key not in marts:
            t = self.travel_to("mart")
            if t["status"] != "done":
                return res(t["status"], t["reason"], self._state(), t.get("hint") if t["reason"] != "trainer_ahead" or t.get("two_trainers") else
                           f"{t.get('hint')}. buy and sell take no fight_trainers: walk there first with "
                           'travel_to("mart", fight_trainers=True)', legs=t.get("legs"),
                           resume="call the tool again to continue")
            s = self._state()
            key = f"{s.map_group}.{s.map_num}"
            if key not in marts:
                return res("failed", "not_in_mart", s, hint=f"travel ended on map {key}, not in a Mart")
        clerks = self._clerks(key, iid)
        if not clerks:
            return res("failed", "not_sold_here", s, hint=f"no clerk in this mart ({key}) sells that item in any shop variant "
                       "(script_events.json): another mart may")
        world = self.world_cache.get(self.client, self.profile, self.rom, s)
        spot = None
        for o in clerks:
            spot = self._nurse_spot(world, s, o)
            if spot:
                break
        if spot is None:
            return res("failed", "no_access_to_clerk", s, hint="no reachable tile in front of a clerk")
        stand, face = spot
        if (s.x, s.y) != stand:
            w = self.walk_to(*stand)
            if w["status"] != "done":
                return res(w["status"], w["reason"], self._state(), w.get("hint"))
        r = self.interact(face)
        st = self._state()
        text = " ".join(x for x in (r.get("hint"), st.text) if x)
        if r["status"] == "interrupted" and r["reason"] == "battle":
            return res("interrupted", "battle", st)
        if r["reason"] != "choice_prompt" or not re.search(r"serve|help you", text, re.I):
            return res("failed", "no_clerk_menu", st, text or None, text_seen=text or None)
        return None

    def _mart_run(self, goal: dict, s, body, iid: int | None, **extra) -> dict:
        d = self.mart_driver
        presses0 = d.presses

        def res(status, reason, st=None, hint=None, **kw):
            out = goal_result(status, goal, reason, d.presses - presses0, st or s, hint)
            out.update(extra)
            out.update(kw)
            return out

        try:
            d.check()
            if self._state().mode != "overworld":
                return res("failed", "not_in_overworld", hint="shops open from the overworld only; nothing pressed")
            r = self._reach_clerk(goal, s, res, iid)
            if r is not None:
                return r
            return body(d, res)
        except MenuError as e:
            back = d.back_to_overworld() if d.presses > presses0 else True
            status = "failed" if e.reason in ("not_discovered", "not_sold_here", "entry_not_found", "not_in_overworld", "quantity_unavailable") else "interrupted"
            return res(status, e.reason, self._state(), e.hint + ("" if back else " (could not close the shop with B: close it by hand)"))
        except BRIDGE_ERRORS as e:
            st, hint = d.after_bridge_error(e, d.presses > presses0, self._state)
            return res("interrupted", "bridge_error", st, hint)

    @staticmethod
    def _qty_ok(qty) -> bool:
        return isinstance(qty, int) and not isinstance(qty, bool) and 1 <= qty <= MAX_QTY

    # -- buy ------------------------------------------------------------------------------------------------
    def buy(self, item: str, qty: int = 1) -> dict:
        goal = {"type": "buy", "item": item, "qty": qty}
        s = self._state()
        rec, near = self._find_item(item)
        if rec is None:
            return goal_result("failed", goal, "unknown_item", 0, s, f"no item {item!r}" + (f"; did you mean {near}" if near else ""))
        if not self._qty_ok(qty):
            return goal_result("failed", goal, "bad_quantity", 0, s, f"quantity is 1..{MAX_QTY}")
        price = rec.get("price")
        if not price:
            return goal_result("failed", goal, "not_for_sale", 0, s, f"{rec['name']} has no price (nothing pressed)")
        total = price * qty
        if s.money is None:
            return goal_result("failed", goal, "not_discovered", 0, s, "money is not readable (sb1.money): nothing pressed")
        if total > s.money:
            return goal_result("failed", goal, "not_enough_money", 0, s, f"{qty} x {rec['name']} costs {total}, you have {s.money}; nothing pressed")
        iid, name, money0, have0 = rec["id"], rec["name"], s.money, self._bag_qty(rec)

        def body(d, res):
            d.choose("BUY")
            if not d.wait(lambda: d.mart_screen() == "mart_list", 30):
                raise MenuError("menu_desync", "BUY did not open the buy list")
            d.c.advance(60)
            ids = d.live_list()
            if iid not in ids:
                raise MenuError("not_sold_here", f"this clerk's list right now is {[self._item_name(i) for i in ids]}: {name} is "
                                "not in it (a shop variant that opens with more badges?)")
            guess, target = 0, ids.index(iid)
            for attempt in range(4):
                for _ in range(abs(target - guess)):
                    d.tap("Down" if target > guess else "Up", 30)
                guess = target
                d.pick_quantity(qty, f"buy {name}", lambda t: buy_prompt(t) is not None)
                parsed = None
                for _ in range(6):
                    parsed = buy_prompt(d.text())
                    if parsed:
                        break
                    d.c.advance(20)
                if parsed is None or not d.yes_no():
                    raise MenuError("menu_desync", f"no price prompt after the quantity (the shop says {d.text()!r}); nothing confirmed")
                got_name, got_qty, got_total = parsed
                if got_name.casefold() == name.casefold():
                    break
                other = next((i for i in ids if self._item_name(i).casefold() == got_name.casefold()), None)
                d.tap("B", 70)                          # back to the list: the cursor stays on the wrong item
                if other is None or attempt == 3:
                    raise MenuError("menu_desync", f"the cursor is on {got_name!r}, which is not in the list; nothing bought")
                guess = ids.index(other)
            else:
                raise MenuError("menu_desync", "could not reach the item in the list")
            if (got_qty, got_total) != (qty, total):
                d.tap("B", 70)
                d.back_to_overworld()
                return res("interrupted", "price_mismatch", self._state(),
                           f"the prompt says {got_qty} x {got_name} for {got_total}; asked for {qty} for {total} (price {price} each): "
                           "backed out, no money spent")
            d.confirm_yes("buy")
            if not d.wait(lambda: self._state().money == money0 - total, POLLS):
                raise MenuError("menu_desync", f"money is {self._state().money} after YES, expected {money0 - total}")
            if not d.back_to_overworld():
                return res("failed", "not_closed", hint="bought, but the shop did not close with B")
            now, have = self._state().money, self._bag_qty(rec)
            if now != money0 - total or have < have0 + qty:
                return res("failed", "not_verified", self._state(), f"money {money0} -> {now} (expected {money0 - total}); {name} in the bag {have0} -> {have} (expected +{qty})")
            ev = {"type": "bought", "item": name, "item_id": iid, "qty": qty, "total": total, "money_before": money0, "money_after": now}
            return res("done", "bought", self._state(), mart_event=ev, qty_in_bag={"before": have0, "after": have},
                       money={"before": money0, "after": now})

        return self._mart_run(goal, s, body, iid, item=name)

    def _item_name(self, iid: int) -> str:
        return (self._item_table().get(iid) or {}).get("name") or f"item {iid}"

    # -- sell -----------------------------------------------------------------------------------------------
    def sell(self, item: str, qty: int = 1) -> dict:
        goal = {"type": "sell", "item": item, "qty": qty}
        s = self._state()
        rec, near = self._find_item(item)
        if rec is None:
            return goal_result("failed", goal, "unknown_item", 0, s, f"no item {item!r}" + (f"; did you mean {near}" if near else ""))
        if not self._qty_ok(qty):
            return goal_result("failed", goal, "bad_quantity", 0, s, f"quantity is 1..{MAX_QTY}")
        name = rec["name"]
        if rec.get("importance") or rec.get("pocket") == "Key Items" or name.lower().startswith("hm") or not rec.get("price"):
            return goal_result("failed", goal, "not_sellable", 0, s, f"{name} is a key item, an HM or has no price: it cannot be sold (nothing pressed)")
        have0 = self._bag_qty(rec)
        if have0 < qty:
            return goal_result("failed", goal, "not_in_bag", 0, s, f"the bag holds {have0} {name}, not {qty} (nothing pressed)")
        if s.money is None:
            return goal_result("failed", goal, "not_discovered", 0, s, "money is not readable (sb1.money): nothing pressed")
        rows = self._read_bag().get(rec.get("pocket"))
        pidx = ((self.profile.layouts.get("Bag") or {}).get("pockets") or {}).get(rec.get("pocket"), {}).get("index")
        if not isinstance(rows, list) or pidx is None:
            return goal_result("failed", goal, "not_discovered", 0, s, f"the {rec.get('pocket')} pocket is not readable")
        money0 = s.money

        def body(d, res):
            div = d.lay["sell_divisor"]
            expected = qty * (rec["price"] // div)
            d.choose("SELL")
            if not d.wait(lambda: d.mart_screen() == "sell_bag", 30):
                raise MenuError("menu_desync", "SELL did not open the bag in sell mode")
            d.c.advance(60)
            d.bag_to_item(pidx, lambda: self._read_bag().get(rec.get("pocket")), rec["id"], f"find {name}")
            d.pick_quantity(qty, f"sell {name}", lambda t: parse_sell_prompt(t) is not None)
            offer = None
            for _ in range(6):
                offer = parse_sell_prompt(d.text())
                if offer is not None and d.yes_no():
                    break
                d.c.advance(20)
            if offer is None or not d.yes_no():
                raise MenuError("menu_desync", f"no offer prompt (the shop says {d.text()!r}); nothing sold")
            if offer != expected:
                d.tap("B", 70)
                d.back_to_overworld()
                return res("interrupted", "price_mismatch", self._state(),
                           f"the offer is {offer} for {qty} x {name}; expected {expected} ({rec['price']} / {div} each): backed out, nothing sold")
            d.confirm_yes("sell")
            if not d.wait(lambda: self._state().money == money0 + offer, POLLS):
                raise MenuError("menu_desync", f"money is {self._state().money} after YES, expected {money0 + offer}")
            if not d.back_to_overworld():
                return res("failed", "not_closed", hint="sold, but the shop did not close with B")
            now, have = self._state().money, self._bag_qty(rec)
            if now != money0 + offer or have != have0 - qty:
                return res("failed", "not_verified", self._state(), f"money {money0} -> {now} (expected {money0 + offer}); {name} {have0} -> {have} (expected -{qty})")
            ev = {"type": "sold", "item": name, "item_id": rec["id"], "qty": qty, "total": offer, "money_before": money0, "money_after": now}
            return res("done", "sold", self._state(), mart_event=ev, qty_in_bag={"before": have0, "after": have},
                       money={"before": money0, "after": now})

        return self._mart_run(goal, s, body, None, item=name)
