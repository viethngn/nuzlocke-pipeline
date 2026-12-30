"""battle_turn({"item": name, "target": slot}): use a bag item in battle. Using one spends the turn: the foe moves.

The game routes a USE in the battle bag by the item's ItemInfo.type (our `field_use`; item_menu.c ItemMenu_UseInBattle,
expansion 1.9.3): ITEM_USE_PARTY_MENU (1: potions, status cures, revives, Elixirs) opens the in-battle party menu to pick
the Pokémon; ITEM_USE_BAG_MENU (4: X items, Guard Spec., Poké Doll) acts on the active Pokémon from the bag;
ITEM_USE_PARTY_MENU_MOVES (5: Ether, Max Ether) asks for a move as well and is not supported here. An item with no
battle_usage has no USE in the battle bag; balls belong to `catch`.

The press path is catch's (`_bag_use`: BAG, the pocket, the row read back, USE on the menu naming the item); then, for a
party item, the party menu in battle order (UpdatePartyToBattleOrder): the target is found by personality after the menu
opened, the cursor read back (`_pm_cursor_to`, `_cursor_is`, as for a switch) and A pressed on it (no submenu in this
menu: HandleChooseMonSelection, PARTY_ACTION_USE_ITEM). The game's "It won't have any effect." (CannotUseItemsInBattle)
is printed on the party menu straight from ROM (read through gTextPrinters) or in the bag through gStringVar4; one A
closes it, the bag is backed out of with B (`_to_action_menu`) and the turn is not spent: failed/no_effect.
"""

from __future__ import annotations

import struct

from pipeline.battle.catch import NO_EFFECT, bag_discovered
from pipeline.battle.conditions import MOVE_RE
from pipeline.battle.hits import SPLIT
from pipeline.battle.screen import flat
from pipeline.battle.switch import SETTLE_FRAMES
from pipeline.rom.charmap import decode_text
from pipeline.rom.tables import POCKET_NAMES
from pipeline.state.bag import bag_counts, pick_id, read_bag
from pipeline.world.rom_image import ROM_BASE

PARTY_TARGET, BAG_TARGET, MOVE_TARGET = 1, 4, 5     # ItemInfo.type: ITEM_USE_PARTY_MENU, _BAG_MENU, _PARTY_MENU_MOVES
THROW_BALL = 8                                      # battle_usage EFFECT_ITEM_THROW_BALL
PRINTERS, PRINTER_SIZE = 32, 0x24                   # gTextPrinters: currentChar is the first word of each
OPEN_FRAMES = 300           # USE -> the bag fades out and the party menu opens; a refusal's A -> the bag again
PICK_POLLS = 30             # x IDLE_STEP: after A on the target, the menu closes or shows the refusal
IDLE_STEP = 10
TEXT_FRAMES = 30            # after the A that closes the refusal text


class ItemMixin:
    def _item_missing(self, party_target: bool) -> list[str]:
        miss = bag_discovered(self.profile)
        if party_target:
            miss += self._switch_missing()
            if "gTextPrinters" not in self.profile.symbols:
                miss.append("symbol:gTextPrinters")
        return miss

    def _item_id(self, name: str) -> int | None:
        """The item called `name`; of two items with one name, the one in the bag."""
        ids = self.tables.item_ids(name) if hasattr(self.tables, "item_ids") else []
        if len(ids) < 2:
            return self.tables.item_id(name)
        return pick_id(ids, bag_counts(read_bag(self.client, self.profile, {})) or {})

    def _check_item(self, action: dict, st):
        """(reason, hint) refusing the item action before any press, or (None, info) with what the press path needs."""
        name, target = action["item"], action.get("target")
        iid = self._item_id(name) if isinstance(name, str) else None
        if iid is None:
            return ("unknown_item", f"no item {name!r}; nothing was pressed"), None
        it = self.tables.item(iid)
        if it.battle_usage == THROW_BALL:
            return ("not_usable", f"{it.name} is a ball: throw it with catch; nothing was pressed"), None
        if not it.battle_usage or it.field_use not in (PARTY_TARGET, BAG_TARGET, MOVE_TARGET):
            return ("not_usable", f"{it.name} has no use in battle; nothing was pressed"), None
        if it.field_use == MOVE_TARGET:
            return ("not_usable", f"{it.name} restores one move's PP: picking the move in battle is not supported; "
                                  "nothing was pressed"), None
        party_target = it.field_use == PARTY_TARGET
        if party_target and target is None:
            return ("needs_target", f"{it.name} is used on a party Pokémon: pass target, the Pokémon's nickname or "
                                    "a party slot counted from 0 (as for switch); nothing was pressed"), None
        if not party_target and target is not None:
            return ("bad_action", f"{it.name} acts on the Pokémon in battle and takes no target; nothing was pressed"), None
        miss = self._item_missing(party_target)
        if miss:
            return ("not_discovered", f"items in battle need {', '.join(miss)} in the profile; nothing was pressed"), None
        pocket = getattr(self.tables, "pocket_names", POCKET_NAMES).get(it.pocket)   # the engine's pocket ids
        tab = (((self.profile.layouts.get("Bag") or {}).get("pockets") or {}).get(pocket) or {}).get("index")
        rows = read_bag(self.client, self.profile, {}).get(pocket)
        if tab is None or not isinstance(rows, list):
            return ("not_discovered", f"the {pocket} pocket is not discovered (layouts.Bag.pockets); nothing was pressed"), None
        qty = sum(r["qty"] for r in rows if r["id"] == iid)
        if qty < 1:
            return ("not_in_bag", f"no {it.name} in the bag; nothing was pressed"), None
        mon = None
        if party_target:
            party = self._party()
            if not isinstance(target, int) or isinstance(target, bool) or not 0 <= target < len(party):
                return ("bad_slot", f"target {target!r} is not a party slot 0-{len(party) - 1}; nothing was pressed"), None
            mon = party[target]
            if mon is None:
                return ("bad_slot", f"party slot {target} could not be read; nothing was pressed"), None
            if mon.hp <= 0:
                return ("dead", f"{mon.nickname} has 0 HP (dead): no item, a Revive included, is used on it; "
                                "nothing was pressed"), None
            if mon.is_egg:
                return ("bad_slot", "items are not used on an egg; nothing was pressed"), None
        else:
            mon = self._mon_by_pers(st.player.personality)
        return None, {"id": iid, "name": it.name, "tab": tab, "pocket": pocket, "qty": qty, "mon": mon,
                      "party_target": party_target}

    def _bag_qty(self, info: dict) -> int | None:
        try:
            rows = read_bag(self.client, self.profile, {}).get(info["pocket"])
        except Exception:  # noqa: BLE001 - unreadable: no event is invented
            return None
        return sum(r["qty"] for r in rows if r["id"] == info["id"]) if isinstance(rows, list) else None

    def _use_item(self, call, action: dict, st, scr) -> dict:
        fail, info = self._choose_item(call, action, st, scr)
        if fail:
            return fail
        call.expect_leave = True
        self._turn_open = True
        self._item_watch = [info]
        try:
            out = self._drive(call)
        finally:
            self._item_watch = []
        if ev := self._item_event(info, action):
            out["item_event"] = ev
        return out

    def _choose_item(self, call, action: dict, st, scr) -> tuple[dict | None, dict | None]:
        """The check, the bag and the target pick: (failed result, None), or (None, info) once the item is chosen
        and nothing is committed beyond the game's own (the caller drives the turn)."""
        bad, info = self._check_item(action, st)
        if bad:
            return self._res(call, "failed", bad[0], self._basic(st, scr), bad[1]), None
        self._observe(call, scr.text)
        rows = lambda: read_bag(self.client, self.profile, {}).get(info["pocket"])   # noqa: E731
        fail, _, s = self._bag_use(call, st, info["name"], int(info["tab"]), rows, info["id"])
        if fail:
            return fail, None
        if text := self._bag_refusal(s):                      # X items
            return self._no_effect(call, st, text, lambda: self._bag_refusal(self._screen()) == text), None
        mon = info["mon"]
        info["hp0"], info["status0"] = getattr(mon, "hp", None), getattr(mon, "status", None)
        if info["party_target"]:
            fail = self._pick_target(call, st, mon.personality)
            if fail:
                return fail, None
        return None, info

    def _item_event(self, info: dict, action: dict) -> dict | None:
        """The item_used event when the bag quantity dropped (the game took it), else None."""
        qty = self._bag_qty(info)
        if qty is None or qty >= info["qty"]:
            return None
        mon = info["mon"]
        now = self._mon_by_pers(mon.personality) if mon is not None else None
        after = {k: info.get("after", {}).get(k, getattr(now, k, None)) for k in ("hp", "status")}
        return {
            "type": "item_used", "item": info["name"], "item_id": info["id"], "in_battle": True,
            "target": action.get("target"), "personality": getattr(mon, "personality", None),
            # HP and status once the item took effect (_watch_items), before any move this turn; the end of the call's
            # when no page was read
            "effect": {"hp": [info["hp0"], after["hp"]], "status": [info["status0"], after["status"]]},
            "qty": {"before": info["qty"], "after": qty}}

    def _watch_items(self, raw: str) -> None:
        """Per battle page while an item's turn runs: its target's HP and status from the party (as hp0/status0), kept
        once they change (the item took effect) and read no further from the first move line on. Items act before any
        move, so the after values are the item's, not the foe's hit this turn (an end-of-call read counted that)."""
        for info in self._item_watch:
            mon = info["mon"]
            if mon is None or info.get("moved"):
                continue
            if any((m := MOVE_RE.match(s)) and not self._is_item(m.group(2).strip()) for s in SPLIT.split(raw)):
                info["moved"] = True
                continue
            try:
                now = self._mon_by_pers(mon.personality)
            except Exception:  # noqa: BLE001 - unread: the end-of-call value stands in
                continue
            if now is None:
                continue
            after, landed = info.setdefault("after", {}), info.setdefault("landed", set())
            for k in ("hp", "status"):
                if k not in landed:
                    after[k] = getattr(now, k)
                    if after[k] != info[k + "0"]:
                        landed.add(k)

    def _pick_target(self, call, st, pers: int) -> dict | None:
        """The in-battle party menu opened by USE: A on the slot holding ``pers`` (cursor read back), then either the menu
        closes (the item is used; None) or the game refuses (failed/no_effect, back at the action menu)."""
        def fail(why):
            return self._res(call, "failed", "menu_desync", self._basic(st, self._screen()), why)
        if self._await(call, lambda s: s.mode == "party_menu", OPEN_FRAMES) is None:
            return fail("the party menu did not open after USE; nothing further was pressed (the bag may still be open)")
        # shortcut: fixed settle as for a switch (no input-ready signal discovered); upgrade if one is found
        self._wait(call, SETTLE_FRAMES)
        party = self._party(menu_order=True)                     # battle order now (UpdatePartyToBattleOrder)
        idx = next((i for i, m in enumerate(party) if m is not None and m.personality == pers), None)
        if idx is None:
            return fail("the target is not in the party menu; nothing was chosen (the party menu is still open)")
        if self._pm_cursor_to(call, idx, party) or not self._cursor_is(pers, idx):
            return fail("the party cursor is not on the target (checked by personality); A was not pressed, the "
                        "party menu is still open")
        before = self._printers()
        self._tap(call, "A")
        for _ in range(PICK_POLLS):
            self._wait(call, IDLE_STEP)
            if self._screen().mode != "party_menu":
                return None
            msg = self._printer_text(before)
            if NO_EFFECT in msg:
                return self._no_effect(call, st, msg, lambda: NO_EFFECT in self._printer_text(before), back="bag")
        return fail("the party menu is still open after A on the target, with no refusal text; nothing further was pressed")

    def _no_effect(self, call, st, text: str, showing, back: str | None = None) -> dict:
        """The game refused the item and waits on its text: one A while ``showing()`` (the text is still up), then B back to
        the action menu. ``back`` = "bag": the A closes the party menu and the bag opens again first."""
        if showing():
            self._tap(call, "A")
            self._wait(call, TEXT_FRAMES)
        scr = self._await(call, lambda s: s.mode == back, OPEN_FRAMES) if back else self._screen()
        scr = self._to_action_menu(call, scr) if scr is not None else None
        ok = scr is not None and scr.mode == "battle" and scr.phase == "action_menu"
        reason = "no_effect" if NO_EFFECT in flat(text) else "refused_by_game"
        return self._res(call, "failed", reason if ok else "menu_desync", self._basic(st, scr or self._screen()),
                         f"the game's response: {text!r}; the item was not used and the turn was not spent"
                         + ("" if ok else "; the action menu did not come back: nothing further was pressed"))

    def _printers(self) -> list[int]:
        raw = self.client.read(self.profile.symbols["gTextPrinters"].addr, PRINTERS * PRINTER_SIZE)
        return [struct.unpack_from("<I", raw, i * PRINTER_SIZE)[0] for i in range(PRINTERS)]

    def _printer_text(self, before: list[int]) -> str:
        """The ROM strings of the text printers that moved since ``before`` (flat): the party menu prints its refusal
        straight from ROM, it never reaches gStringVar4. Same reading as the field's (exec/fishing.py _cast_text)."""
        rom, out = self.tables.rom, []
        for p0, p in zip(before, self._printers()):
            if p == p0 or not ROM_BASE <= p < ROM_BASE + len(rom):
                continue
            start = p
            while start > ROM_BASE and p - start < 120 and rom.u8(start - 1) != 0xFF:
                start -= 1
            out.append(flat(decode_text(rom.bytes_at(start, 100))))
        return " ".join(out)
