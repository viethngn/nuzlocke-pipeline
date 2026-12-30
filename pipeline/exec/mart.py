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
from pipeline.exec.dialogue import INTERACT_REFUSALS
from pipeline.exec.field import held_hint
from pipeline.exec.menus import MenuDriver, MenuError, not_ours_hint
from pipeline.exec.pc import with_trip
from pipeline.exec.result import goal_result
from pipeline.exec.navigator import DELTA, map_var
from pipeline.exec.travel import (PLACE_RE, STALE_HINT, _norm, _when_text, door_stop_hint, match_towns, said_for,
                                  trip_stop, when_holds, wild_kw)
from pipeline.rom.charmap import decode_text
from pipeline.rom.extract.scan import MART_LEVELS
from pipeline.rom.discover.mart import money, parse_buy_prompt, parse_sell_prompt

MAX_QTY = 99
GOAL_BACK = 14
POLLS = 12
SOLD_AT_LISTED = 5
STOCK_MAY_CHANGE = " (stock can change with the story: a clerk's own BUY list is the truth)"
TEXT_POLLS = 48                    # x 15 frames: a shop question printing at slow text speed (8 frames a letter)
QTY_RE = re.compile(r"^×(\d+)$")
YEN_RE = re.compile(r"¥([\d,]+)$")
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


def _shut_now(rec: dict, s) -> bool:
    # a place's or shop variant's `when` or badge count reads failing now; an unread check shuts nothing
    held = getattr(s, "badges", None)
    if "badges" in rec and held is not None and min(len(held), MART_LEVELS - 1) != rec["badges"]:
        return True
    flag = lambda n: s.flag(n) if len(s.flags or b"") > n // 8 else None  # noqa: E731
    return bool(rec.get("when")) and when_holds(rec["when"], map_var(s), flag, lambda i: None) is False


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

    def shown_yen(self) -> int | None:
        m = YEN_RE.search(self.text())
        return money(m.group(1)) if m else None

    def pick_quantity(self, qty: int, what: str, priced, unit: int | None = None) -> None:
        """A on the chosen item, then nothing until the game shows one of two states (its question prints first, and a
        press while it prints is lost or skips it): the quantity window (opens at 1: Up to ``qty``, each step read
        back, A), or the price question already (``priced(text)``: a stack of one on SELL, an item with importance on
        BUY skip the window, so only 1 is possible). Ends with the YES/NO open; the caller checks the price before YES."""
        # BUY's window writes "×N" last; SELL's (``unit``: the offer for one) writes "×N", then "¥<offer>", and on
        # opening the money box "¥<money>" (expansion 1.9.3 item_menu.c PrintItemSoldAmount, InitSellHowManyInput)
        shown = self.shown_qty if unit is None else self.shown_yen
        count = self.shown_qty if unit is None else lambda: (y // unit if unit and (y := self.shown_yen()) is not None
                                                              and y % unit == 0 else None)
        self.tap("A", 70)
        if not self.wait(lambda: priced(self.text()) or shown() is not None, TEXT_POLLS):
            raise MenuError("menu_desync", f"{what}: neither the quantity window nor the price question showed (the shop "
                            f"says {self.text()!r}); nothing confirmed")
        if priced(self.text()):                            # the price question: the quantity window was skipped
            if qty != 1:
                self.wait(self.yes_no, TEXT_POLLS)
                self.tap("B", 70)
                raise MenuError("quantity_unavailable", f"{what}: the shop skipped the quantity window (only 1 is possible); backed out")
        else:
            for n in range(1, qty):
                self.press_expect("Up", lambda: count() == n + 1, f"{what}: quantity {n + 1}")
            if (unit is None or qty > 1) and count() != qty:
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
    """Expects Executor's client, profile, rom, world_cache, _state(), travel_to, interact, walk_to, _nav, _front_spot,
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

    def _clerks(self, key: str, iid: int | None, s=None) -> list[dict]:
        """Mart objects of map ``key`` (places.json), those with a shop variant containing ``iid`` first/only (with
        ``s``: a variant whose `when` reads failing now does not count)."""
        nav = self._nav()
        objs = [p["object"] for p in nav.places if p["kind"] == "mart" and p["map"] == key]
        if iid is None:
            return objs
        out = []
        for o in objs:
            for e in self._shops():
                if e.get("map") == key and e.get("object_id") == o["local_id"] and any(x["item"] == iid for x in e.get("items", [])) \
                        and not (s is not None and _shut_now(e, s)):
                    out.append(o)
                    break
        return out

    def _selling(self, ids, s) -> dict[int, int]:
        """{id: 2 when a clerk of this map sells it, 1 when another Mart does, 0}: which of `ids` a shop means by a name."""
        here = f"{s.map_group}.{s.map_num}"
        return {i: 2 if self._clerks(here, i, s) else int(bool(self._sellers(i, s))) for i in ids}

    def _shut(self, s) -> dict[tuple[str, int], dict]:
        """{(map, local id): place} of the clerks whose `when` (places.json: the checks every path of their script to the
        shop passes) reads failing now: that shop is not open yet (a story flag or variable). An unread check shuts none."""
        return {(p["map"], p["object"]["local_id"]): p for p in self._nav().places if p["kind"] == "mart" and _shut_now(p, s)}

    def _open_clerks(self, key: str, iid: int | None, shut: dict, s=None) -> list[dict]:
        clerks = self._clerks(key, iid, s)
        return [o for o in clerks if (key, o["local_id"]) not in shut] if shut else clerks

    def _shut_for(self, iid: int, s, shut: dict, maps: set) -> list[dict]:
        """closed_marts for ``iid`` on ``maps``: each clerk there with a shop variant listing ``iid`` that is shut now,
        the clerk itself or every such variant (a badge count or story flag not reached)."""
        clerks = {(p["map"], (p.get("object") or {}).get("local_id")): p for p in self._nav().places if p["kind"] == "mart"}
        variants: dict = {}
        for e in self._shops():
            k = (e.get("map"), e.get("object_id"))
            if k[0] in maps and k in clerks and any(x["item"] == iid for x in e.get("items", [])):
                variants.setdefault(k, []).append(e)
        out = []
        for k, es in sorted(variants.items()):
            if k in shut:
                out += self._closed_marts({k: shut[k]})
            elif all(_shut_now(e, s) for e in es):
                paths = [p for e in es if "badges" not in e for p in e["when"]]
                opens = [_when_text(paths, lambda i: f"item {i}")] if paths else []
                if by_count := [e for e in es if "badges" in e]:    # each count's stock holds the one's before: the fewest
                    e = min(by_count, key=lambda e: e["badges"])
                    opens.append(" ".join(([f"with {e['badges']} or more badges"] if e["badges"] else [])
                                          + ([_when_text(e["when"], lambda i: f"item {i}")] if e.get("when") else [])))
                out.append({"map": k[0], "town": clerks[k].get("town"), "opens": " or ".join(opens)})
        return out

    @staticmethod
    def _closed_marts(shut: dict) -> list[dict]:
        """The shut clerks as a result names them: {map, town, opens (the condition, in words)}."""
        return [{"map": k[0], "town": p.get("town"), "opens": _when_text(p["when"], lambda i: f"item {i}")}
                for k, p in sorted(shut.items())]

    def _sellers(self, iid: int, s) -> dict[str, dict]:
        """Mart maps (places.json) with a clerk, open now, whose shop event lists ``iid`` -> the place."""
        shut = self._shut(s)
        return {p["map"]: p for p in self._nav().places if p["kind"] == "mart" and self._open_clerks(p["map"], iid, shut, s)}

    def _nearest_first(self, s, maps) -> list[str]:
        """``maps`` by walked steps (_routes) from here; those _routes did not reach or rank go last, by key."""
        maps = sorted(maps)
        if len(maps) < 2:
            return maps
        near = [r["map"] for r in sorted(self._routes(maps, s, limit=SOLD_AT_LISTED), key=lambda r: r["steps"])]
        return near + [m for m in maps if m not in near]

    def _sold_at(self, s, iid: int) -> list[dict]:
        """Where the shop events sell ``iid``: [{map, map_name, town}], nearest first (by map key on a stale world graph:
        no distances), at most SOLD_AT_LISTED."""
        sellers, names = self._sellers(iid, s), getattr(self._nav(), "map_names", {})
        return [{"map": k, "map_name": names.get(k), "town": sellers[k].get("town")}
                for k in self._nearest_first(s, sellers)[:SOLD_AT_LISTED]]

    def _reach_clerk(self, goal: dict, s, res, iid: int | None, town: str | None = None, confirm: bool = False,
                     shop: dict | None = None, trip: dict | None = None, on_wild: str = "stop"):
        """Stand in front of a clerk (one that can sell ``iid`` when given) and open the clerk menu. None when open.
        Outside a mart, buy (``iid``) goes to the nearest mart whose clerk sells it, or to one in ``town``; sell to the
        nearest mart. ``confirm`` goes to travel_to (its encounter_at_risk stop); ``shop`` gets {map, town, steps}."""
        nav = self._nav()
        marts = {p["map"] for p in nav.places if p["kind"] == "mart"}
        if not marts:
            return res("failed", "no_places", hint="extracted/places.json has no mart (run nuz extract --only places)")
        key = f"{s.map_group}.{s.map_num}"
        streets = {p["map"] for p in nav.places if p["kind"] == "mart" and p.get("outdoor")}
        shut = self._shut(s)        # a clerk whose shop opens only after a story step is no Mart to go to yet
        open_marts = {p["map"] for p in nav.places if p["kind"] == "mart" and (p["map"], p["object"]["local_id"]) not in shut} \
            if shut else marts
        closed = {"closed_marts": self._closed_marts(shut)} if shut else {}
        target = "mart" if key not in open_marts else None
        if iid is None and shut and target:     # sell: travel_to("mart") would pick the nearest of all, shut ones too
            if getattr(self, "_graph_stale", bool)():
                return res("failed", "world_graph_stale", hint=STALE_HINT)
            # buildings only, as travel_to("mart") picks (a stall's street is no place to arrive at)
            near = self._routes(sorted(open_marts - streets), s, limit=SOLD_AT_LISTED)
            if not near:
                return res("failed", "no_places", hint="no Mart whose shop is open now can be reached from here (no plan over "
                           "the world graph); some marts are shut until a story step (`closed_marts`); nothing was pressed",
                           **closed)
            target = min(near, key=lambda r: r["steps"])["map"]
        # a street with a stall is not "in a Mart": the search runs (it keeps this street when its stall sells it)
        if iid is not None and (key not in open_marts or key in streets or town):
            sellers = self._sellers(iid, s)
            if town:                            # a town, "<town> mart" or the mart's map "g.n"
                want = _norm(town)
                m = PLACE_RE.fullmatch(want)
                want = (m.group("town") or "") if m and m.group("mart") else want
                hits = match_towns(want, (p.get("town") for p in nav.places if p["kind"] == "mart"))
                if len(hits) > 1 and town.strip() not in marts:
                    return res("failed", "bad_target", hint=f"{town!r} matches several towns: pass one of `candidates`; "
                               "nothing was pressed", candidates=hits)
                in_town = {p["map"] for p in nav.places if p["kind"] == "mart"
                           and (p["map"] == town.strip() or (hits and p.get("town") == hits[0]))}
                if not in_town:
                    return res("failed", "bad_target", hint=f"no mart in {town!r}; nothing was pressed",
                               towns=sorted({p.get("town") for p in nav.places if p["kind"] == "mart" and p.get("town")}))
                sellers = {k: p for k, p in sellers.items() if k in in_town}
            if not sellers:
                shut_here = self._shut_for(iid, s, shut, in_town if town else marts)
                return res("failed", "not_sold_here", hint=f"no shop the map data (places.json) marks as a mart"
                           f"{f' in {town}' if town else ''} has this item in a known stock list (script_events.json)"
                           f"{' and is open now (`closed_marts`: shut until a story step)' if shut_here else ''}{STOCK_MAY_CHANGE}; "
                           "nothing was pressed", **({"closed_marts": shut_here} if shut_here else {}))
            if key not in sellers and getattr(self, "_graph_stale", bool)():
                return res("failed", "world_graph_stale", hint=STALE_HINT)
            near = [] if key in sellers or len(sellers) < 2 else self._routes(sorted(sellers), s, limit=SOLD_AT_LISTED)
            if key in sellers:
                target = None
            elif len(sellers) == 1:
                target = next(iter(sellers))
            elif not near:      # sold, but not on foot from here (an island a story boat reaches, a closed gate)
                sold = self._sold_at(s, iid)
                where = ", ".join(m["map_name"] or m["map"] for m in sold)
                return res("failed", "no_path", hint=f"{len(sellers)} marts sell this item ({where}"
                           f"{', ...' if len(sellers) > len(sold) else ''}) but no walking path over the world graph "
                           "reaches any of them from here: a boat or other scripted ride, or a closed gate, is needed "
                           "first; nothing was pressed", sold_at=sold)
            else:
                target = min(near, key=lambda r: r["steps"])["map"]
        steps = 0
        trip = trip if trip is not None else {}
        trip.update({"from": {"map": key, "at": [s.x, s.y]}, "steps": 0})
        if target is not None and getattr(self, "_graph_stale", bool)():
            return res("failed", "world_graph_stale", hint=STALE_HINT)
        if target is not None:
            t = self.travel_to(target, confirm=confirm, **wild_kw(on_wild))
            steps = trip["steps"] = t.get("steps", 0)
            trip["wild_runs"] = t.get("wild_runs")
            if t["status"] != "done":
                now = self._state()
                kw = {k: t[k] for k in ("trainers", "grass", "blocked", "repeated_stop", "wild_not_run") if t.get(k)}
                if steps:       # the walk stopped part-way: the player is no longer where the call began
                    kw["moved"] = {"from": {"map": key, "at": [s.x, s.y]}, "steps": steps,
                                   "to": {"map": f"{now.map_group}.{now.map_num}", "at": [now.x, now.y]}}
                # a block or a failed plan is met again by the same call: the travel replans the same way
                stuck = t["status"] == "failed" or t["reason"] == "blocked"
                hint = said_for(t.get("hint") or "", "the tool") or None
                if t["reason"] == "trainer_ahead":
                    hint = (f"{t.get('hint')}. buy and sell take no fight_trainers or detour_limit: walk there first "
                            f'with travel_to("{target}", fight_trainers=True) (or travel_to("{target}", detour_limit=None) '
                            "to walk around), then call the tool again")
                elif t["reason"] == "door_condition_unknown":
                    hint, kw["doors"] = door_stop_hint(hint, "buy and sell take", target), t.get("doors")
                elif stuck:
                    hint = (f"{hint or t['reason']}. Calling the tool again meets the same stop until the way is clear; "
                            "or walk to another Mart with travel_to first, then call the tool again")
                kw.update(trip_stop(t, "the tool"))     # travel's resume (none where it gives none), ride, door, ...
                if t["reason"] in ("trainer_ahead", "door_condition_unknown"):
                    kw["resume"] = "walk there with travel_to first (see hint), then call the tool again"
                return res(t["status"], t["reason"], now, hint, legs=t.get("legs"), steps=steps, **kw)
            s = self._state()
            key = f"{s.map_group}.{s.map_num}"
            if key not in marts:
                return res("failed", "not_in_mart", s, hint=f"travel ended on map {key}, not in a Mart")
        if shop is not None:
            shop.update(map=key, town=next((p.get("town") for p in nav.places if p["kind"] == "mart" and p["map"] == key),
                                           None), steps=steps, **closed)
        clerks = self._open_clerks(key, iid, shut, s)
        if not clerks:
            here = closed.get("closed_marts", []) if iid is None else self._shut_for(iid, s, shut, {key})
            return res("failed", "not_sold_here", s, hint=f"no known stock list (script_events.json) of a clerk in this mart ({key}) "
                       "has this item" + (" and is open now (`closed_marts`)" if here else "") + STOCK_MAY_CHANGE
                       + "; another mart may sell it",
                       **({"closed_marts": here} if here else {}))
        world = self.world_cache.get(self.client, self.profile, self.rom, s)
        spot, held = None, []
        for o in clerks:
            spot, s, h = self._front_spot(world, s, o)
            if s.mode != "overworld":
                return res(*self._not_walkable(s))
            held += h
            if spot:
                break
        if spot is None and held:
            return res("failed", "clerk_blocked", s, held_hint(held, "the clerk", "another Mart: "
                       "travel_to('<town> mart'), then call again"),
                       blocked_by={k: held[0][k] for k in ("local_id", "at")})
        if spot is None:
            return res("failed", "no_access_to_clerk", s, hint="no reachable tile in front of a clerk")
        stand, face = spot
        if (s.x, s.y) != stand:
            # buy and sell take no detour_limit: inside a Mart a way around is never long enough to ask about;
            # the caller's confirm, since a street stall's walk can cross encounter tiles
            w = self.walk_to(*stand, confirm=confirm, detour_limit=None)
            trip["steps"] += w.get("steps", 0)
            if w["status"] != "done":
                return res(w["status"], w["reason"], self._state(), w.get("hint"),
                           **({"trainers": w["trainers"]} if w.get("trainers") else {}))
        r = self.interact(face)
        st = self._state()
        text = " ".join(x for x in (r.get("hint"), st.text) if x)
        if r["status"] == "interrupted" and r["reason"] in ("battle", "moved") or r["reason"] in INTERACT_REFUSALS:
            return res(r["status"], r["reason"], st, r.get("hint"))
        sc = self.mart_driver.mart_screen()
        if sc == "clerk_menu":
            return None
        if sc in ("mart_list", "sell_bag"):  # our own screen: B (only B) closes it
            # a message that waits for A right before the clerk menu (a stall's greeting): with instant text that A
            # also chose BUY, in the frame the menu opened (odyssey-01-6, 07:00). One B is back on the clerk menu.
            d = self.mart_driver
            d.tap("B", 60)
            if d.wait(lambda: d.mart_screen() == "clerk_menu", TEXT_POLLS):
                return None
            closed = d.back_to_overworld()
            return res("failed", "no_clerk_menu", self._state(), text or None, text_seen=text or None, closed=closed)
        return res("failed", "no_clerk_menu", st, not_ours_hint(r["reason"], sc, text, "the clerk menu"), text_seen=text or None,
                   closed=False)
        return None

    def _close_shop(self, s) -> bool | None:
        """B out of a shop left open (its lists, or the clerk menu while facing a places.json clerk up to two tiles
        ahead, across a counter) as after a buy or sell: closed or not. None, nothing pressed, on any other screen."""
        d = self.mart_driver
        try:
            d.check()
        except MenuError:
            return None
        sc = d.mart_screen()
        if sc == "clerk_menu":
            dx, dy = DELTA.get(s.facing, (0, 0))
            ahead = {(s.x + k * dx, s.y + k * dy) for k in (1, 2)}
            key = f"{s.map_group}.{s.map_num}"
            if not any(p["kind"] == "mart" and p["map"] == key and (p["object"]["x"], p["object"]["y"]) in ahead
                       for p in self._nav().places):
                return None
        elif sc not in ("mart_list", "sell_bag"):
            return None
        return d.back_to_overworld()

    def _mart_run(self, goal: dict, s, body, iid: int | None, town: str | None = None, confirm: bool = False,
                  shop: dict | None = None, on_wild: str = "stop", **extra) -> dict:
        trip: dict = {}
        out = self._goal_run(self.mart_driver, goal, s, body,
                             reach=lambda s, res: self._reach_clerk(goal, s, res, iid, town, confirm=confirm, shop=shop,
                                                                    trip=trip, on_wild=on_wild),
                             failed=("not_sold_here", "quantity_unavailable"), opens="shops open", noun="the shop", **extra)
        return with_trip(out, trip, self._state()) if trip.get("steps") else out

    @staticmethod
    def _qty_ok(qty) -> bool:
        return isinstance(qty, int) and not isinstance(qty, bool) and 1 <= qty <= MAX_QTY

    # -- buy ------------------------------------------------------------------------------------------------
    def buy(self, item: str, qty: int = 1, town: str | None = None, confirm: bool = False, on_wild: str = "stop") -> dict:
        goal = {"type": "buy", "item": item, "qty": qty, **({"town": town} if town else {})}
        s = self._state()
        rec, near = self._find_item(item, lambda ids: self._selling(ids, s))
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

        shop: dict = {}
        r = self._mart_run(goal, s, body, iid, town, confirm=confirm, shop=shop, item=name, on_wild=on_wild)
        if r["status"] == "done":
            r["shop"] = shop
        if r["reason"] == "not_sold_here":
            r["sold_at"] = self._sold_at(self._state(), iid)
            if getattr(self, "_graph_stale", bool)():
                r["sold_at_order"] = "by map key, not distance: the world graph is stale"
        return r

    # -- sell -----------------------------------------------------------------------------------------------
    def sell(self, item: str, qty: int = 1, confirm: bool = False, on_wild: str = "stop") -> dict:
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
            d.pick_quantity(qty, f"sell {name}", lambda t: parse_sell_prompt(t) is not None, unit=rec["price"] // div)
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

        return self._mart_run(goal, s, body, None, confirm=confirm, item=name, on_wild=on_wild)
