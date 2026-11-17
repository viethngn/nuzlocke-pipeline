"""party_order, give_item, take_item: party management through the field menus (pipeline.exec.menus).

Each goal refuses before any press when it cannot work (bad slot, unknown or missing item, nothing held), drives
the menus by decoded entry text, checks the result in RAM (the party's personality order, the Pokémon's held
item) and ends back in the overworld. Menu errors stop the goal, B out, and come back as failed/interrupted with
the reason; a prompt is answered only when its text names the items involved.
"""
from __future__ import annotations

import difflib

from pipeline.exec.menus import MenuDriver, MenuError
from pipeline.exec.result import goal_result

SWAP_WORDS = ("swap", "switch the two", "already holding", "would you like", "make it hold")
FINISH_POLLS = 40


def _pers(state) -> list:
    return [getattr(m, "personality", None) for m in state.party]


class ItemsMixin:
    """Expects Executor's client, profile, rom, _state()."""

    _items_cache: dict | None = None
    _menus_cache: MenuDriver | None = None

    @property
    def menus(self) -> MenuDriver:
        if self._menus_cache is None:
            self._menus_cache = MenuDriver(self.client, self.profile, self.rom)
        return self._menus_cache

    def _item_table(self) -> dict[int, dict]:
        if self._items_cache is None:
            from pipeline import paths
            from pipeline.nuzlocke.lookups import Extracted

            self._items_cache = Extracted(paths.rom_dir(self.profile.rom_id) / "extracted").items
        return self._items_cache

    def _find_item(self, name: str) -> tuple[dict | None, list[str]]:
        items = self._item_table()
        by = {v["name"].lower(): v for v in items.values() if v.get("name")}
        rec = by.get((name or "").strip().lower())
        return rec, ([] if rec else difflib.get_close_matches((name or "").lower(), list(by), n=3))

    def _read_bag(self):
        from pipeline.state.bag import read_bag
        return read_bag(self.client, self.profile, self._item_table())

    # -- shared plumbing ---------------------------------------------------------------------
    def _menu_run(self, goal: dict, s, body, **extra) -> dict:
        d = self.menus
        presses0 = d.presses

        def res(status, reason, st=None, hint=None, **kw):
            out = goal_result(status, goal, reason, d.presses - presses0, st or s, hint)
            out.update(extra)
            out.update(kw)
            return out

        try:
            d.check()
            if self._state().mode != "overworld":
                return res("failed", "not_in_overworld", hint="menus open from the overworld only; nothing pressed")
            return body(d, res)
        except MenuError as e:
            back = d.back_to_overworld() if d.presses > presses0 else True
            st = self._state()
            status = "failed" if e.reason in ("not_discovered", "bad_slot", "entry_not_found", "not_in_overworld") else "interrupted"
            return res(status, e.reason, st, e.hint + ("" if back else " (could not close the menu with B: close it by hand)"))

    def _slot(self, s, slot: int):
        if not isinstance(slot, int) or not 1 <= slot <= len(s.party):
            return None
        m = s.party[slot - 1]
        return m if hasattr(m, "personality") else None

    def _held(self, personality: int) -> int | None:
        for m in self._state().party:
            if getattr(m, "personality", None) == personality:
                return m.held_item
        return None

    def _in_submenu(self, d: MenuDriver, absent: str):
        def pred():
            try:
                return d.screen() == "party_submenu" and absent not in d.entries("party_submenu")
            except MenuError:
                return False
        return pred

    # -- party_order -------------------------------------------------------------------------
    def party_order(self, slot_a: int, slot_b: int) -> dict:
        goal = {"type": "party_order", "slot_a": slot_a, "slot_b": slot_b}
        s = self._state()
        n = len(s.party)
        if not (isinstance(slot_a, int) and isinstance(slot_b, int) and 1 <= slot_a <= n and 1 <= slot_b <= n):
            return goal_result("failed", goal, "bad_slot", 0, s, f"slots are 1..{n}")
        if slot_a == slot_b:
            return goal_result("failed", goal, "same_slot", 0, s, "pick two different slots")
        before = _pers(s)
        want = list(before)
        want[slot_a - 1], want[slot_b - 1] = want[slot_b - 1], want[slot_a - 1]

        def body(d, res):
            d.open_party()
            d.open_submenu(slot_a - 1)
            d.select_text("party_submenu", "SWITCH", lambda: d.screen() == "party_menu", "choose SWITCH")
            d.party_cursor_to(slot_b - 1, second=True)
            d.tap("A", 30)
            if not d.wait(lambda: _pers(self._state()) == want, 12):
                raise MenuError("menu_desync", "the party order did not change after confirming the swap")
            if not d.back_to_overworld():
                return res("failed", "not_closed", hint="swapped, but the menu did not close with B")
            after = _pers(self._state())
            if after != want:
                return res("failed", "order_mismatch", hint=f"expected {want}, read {after}")
            return res("done", "reordered", self._state(), reordered=True, **{"from": slot_a, "to": slot_b},
                       personalities=after)

        return self._menu_run(goal, s, body)

    # -- take_item ---------------------------------------------------------------------------
    def take_item(self, slot: int) -> dict:
        goal = {"type": "take_item", "slot": slot}
        s = self._state()
        mon = self._slot(s, slot)
        if mon is None:
            return goal_result("failed", goal, "bad_slot", 0, s, f"slots are 1..{len(s.party)}")
        if not mon.held_item:
            return goal_result("failed", goal, "holding_nothing", 0, s, f"{mon.nickname} holds no item; nothing pressed")
        items = self._item_table()
        held = mon.held_item
        name = (items.get(held) or {}).get("name") or f"item {held}"

        def body(d, res):
            d.open_party()
            d.open_submenu(slot - 1)
            d.select_text("party_submenu", "ITEM", self._in_submenu(d, "SUMMARY"), "choose ITEM")
            d.select_text("party_submenu", "TAKE", lambda: True, "choose TAKE")
            if not d.wait(lambda: self._held(mon.personality) == 0, FINISH_POLLS // 4):
                raise MenuError("menu_desync", f"{mon.nickname} still holds {name} after TAKE")
            if not d.back_to_overworld():
                return res("failed", "not_closed", hint="took the item, but the menu did not close with B")
            if self._held(mon.personality) != 0:
                return res("failed", "not_taken", hint="the held item is still set")
            return res("done", "taken", self._state(), item_event={
                "type": "item_taken", "item": name, "item_id": held, "slot": slot, "personality": mon.personality})

        return self._menu_run(goal, s, body, item=name)

    # -- give_item ---------------------------------------------------------------------------
    def give_item(self, slot: int, item: str) -> dict:
        goal = {"type": "give_item", "slot": slot, "item": item}
        s = self._state()
        mon = self._slot(s, slot)
        if mon is None:
            return goal_result("failed", goal, "bad_slot", 0, s, f"slots are 1..{len(s.party)}")
        rec, near = self._find_item(item)
        if rec is None:
            return goal_result("failed", goal, "unknown_item", 0, s, f"no item {item!r}" + (f"; did you mean {near}" if near else ""))
        from pipeline.nuzlocke.lookups import holdable_info

        hold, basis = holdable_info(rec)
        if hold is False:
            reason = "mail_unsupported" if basis.startswith("mail") else "not_holdable"
            return goal_result("failed", goal, reason, 0, s, f"{rec['name']} cannot be given: {basis} (nothing pressed)")
        iid, name, pocket = rec["id"], rec["name"], rec.get("pocket")
        if mon.held_item == iid:
            return goal_result("failed", goal, "already_holding", 0, s, f"{mon.nickname} already holds {name}")
        bag = self._read_bag()
        rows = bag.get(pocket) if isinstance(bag, dict) else None
        if not isinstance(rows, list) or not any(r["id"] == iid for r in rows):
            return goal_result("failed", goal, "not_in_bag", 0, s, f"{name} is not in the {pocket} pocket (nothing pressed)")
        pidx = ((self.profile.layouts.get("Bag") or {}).get("pockets") or {}).get(pocket, {}).get("index")
        if pidx is None:
            return goal_result("failed", goal, "not_discovered", 0, s, f"the {pocket} pocket has no gBagPockets index")
        index = next(i for i, r in enumerate(rows) if r["id"] == iid)
        old = (self._item_table().get(mon.held_item) or {}).get("name") if mon.held_item else None

        def body(d, res):
            d.open_party()
            d.open_submenu(slot - 1)
            d.select_text("party_submenu", "ITEM", self._in_submenu(d, "SUMMARY"), "choose ITEM")
            d.select_text("party_submenu", "GIVE", lambda: d.screen() in ("bag", "field_bag"), "choose GIVE")
            d.bag_to(pidx, index, f"find {name}")
            d.tap("A", 40)                                  # the verified item: give it (or ask to swap)
            answered = 0
            for i in range(FINISH_POLLS):
                if self._held(mon.personality) == iid:
                    break
                msg = d.message()
                if any(w in msg for w in SWAP_WORDS):
                    # the game's text names only the held item ("X is already holding one Potion. Would you like
                    # to switch the two items?"); the new one is the item whose bag slot we verified before A
                    if old and old.lower() in msg and answered < 4:
                        d.tap("A", 40)                      # Yes (or past the text), the prompt names the held item
                        answered += 1
                        d.wait(lambda: self._held(mon.personality) == iid, 6)     # let the swap play out
                        continue
                    d.tap("B", 40)
                    raise MenuError("unexpected_prompt", f"a prompt that does not name the held item {old!r} is open: {msg!r}")
                if i >= 6 and d.screen() in ("bag", "field_bag"):
                    raise MenuError("unknown_screen", "the bag is still open after A (an item menu may be showing); nothing more pressed")
                d.c.advance(30)
            else:
                raise MenuError("menu_desync", f"{mon.nickname} does not hold {name} after the give")
            if not d.back_to_overworld():
                return res("failed", "not_closed", hint="given, but the menu did not close with B")
            if self._held(mon.personality) != iid:
                return res("failed", "not_given", hint="the held item changed back")
            return res("done", "given", self._state(), item_event={
                "type": "item_given", "item": name, "item_id": iid, "slot": slot, "personality": mon.personality,
                **({"replaced": old} if old else {})})

        return self._menu_run(goal, s, body, item=name)
