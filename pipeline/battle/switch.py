"""The party menu inside a battle: a forced switch after "Use next POKéMON?" / a faint, or a voluntary one.

`battle_turn({"switch": n})` picks party slot n here. Nothing is pressed on a guess: the cursor is moved one key
at a time and read back after each press (gPartyMenuCursor, the field_menus symbol: slots 0..n-1, then CANCEL = 7,
Down wraps), A is pressed only with the cursor on the intended slot, and the submenu entry is chosen by its decoded
text (SHIFT or SEND OUT). The submenu's action ids are read through the heap pointer `sPartyMenuInternal` and
`layouts.PartyMenuInternal.actions` (both found by `nuz discover --only field_menus`, which checks them against the
field's sPartySubmenuActions; that array moves with the heap, so its field address is not valid in battle).
Anything unexpected stops with nothing more pressed.
"""

from __future__ import annotations

import struct
from types import SimpleNamespace as NS

from pipeline.exec.menus import MenuDriver
from pipeline.rom.profile import require

CANCEL_SLOT = 7
SWITCH_TEXTS = ("SHIFT", "SEND OUT")       # the submenu entry that puts the mon in
WINDOW_BYTES = 12
SETTLE_FRAMES = 90
SENT_OUT_POLLS = 150        # x IDLE_STEP = 1500 frames, a hard cap for the new battler to show in gBattleMons
IDLE_STEP = 10
REFUSAL_TEXTS = ("can't be switched out", "prevents switching", "can't switch",
                 "already in battle", "already been selected")
EWRAM_LO, EWRAM_HI = 0x02000000, 0x02040000
NEEDS_SYMBOLS = ("gPartyMenuCursor", "sPartyMenuInternal", "sMenu", "gWindows")


class SwitchMixin:
    def _switch_missing(self) -> list[str]:
        p = self.profile
        miss = [f"symbol:{n}" for n in NEEDS_SYMBOLS if n not in p.symbols]
        if "party_menu" not in p.mode_signatures:
            miss.append("mode:party_menu")
        if "actions" not in (p.layouts.get("PartyMenuInternal") or {}):
            miss.append("layout:PartyMenuInternal.actions")
        if "party_submenu_items_table" not in (p.layouts.get("FieldMenus") or {}):
            miss.append("layout:FieldMenus.party_submenu_items_table")
        if getattr(self.tables, "rom", None) is None:
            miss.append("rom image")
        return miss

    def _active_personality(self, battler: int = 0) -> int | None:
        """Personality of gBattleMons[battler] (the player's battler 0 by default); read straight from RAM, the
        party menu is not the battle callback."""
        try:
            bm, lay = require(self.profile, "gBattleMons"), self.profile.layouts["BattlePokemon"]
            # battler 0 needs no stride layout: singles reads exactly as before
            off = battler * int(self.profile.layouts["BattlePokemon.stride"]) if battler else 0
            return struct.unpack("<I", self.client.read(bm.addr + off + lay["personality"], 4))[0]
        except Exception:  # noqa: BLE001 - unknown: the submenu's own entries are the second check
            return None

    # -- reading the menu ---------------------------------------------------------------------
    def _pm_view(self) -> NS:
        """cursor (gPartyMenu.slotId), sub (the slot submenu is open), texts (its decoded entries), sub_cursor."""
        s = self.profile.symbols
        cur_a, menu_a, win_a = s["gPartyMenuCursor"].addr, s["sMenu"].addr, s["gWindows"].addr
        actions_off = self.profile.layouts["PartyMenuInternal"]["actions"]
        ptr_b, cur_b, menu_b = self.client.read_many([(s["sPartyMenuInternal"].addr, 4), (cur_a, 1), (menu_a, 12)])
        ptr = struct.unpack("<I", ptr_b)[0]
        n = menu_b[4] - menu_b[3] + 1
        v = NS(cursor=cur_b[0], sub=False, texts=None, sub_cursor=menu_b[2])
        if not (EWRAM_LO <= ptr < EWRAM_HI - actions_off - 8 and 1 <= n <= 8 and menu_b[5] < 32):
            return v
        win, struct_b = self.client.read_many([(win_a + menu_b[5] * WINDOW_BYTES, 5), (ptr + actions_off, 8)])
        # the submenu is a list window (2 tiles per entry) with as many actions as sMenu has entries (numActions
        # in the struct reads 0 live, so it is not used)
        if win[0] == 0xFF or win[4] != 2 * n:
            return v
        rd = MenuDriver(self.client, self.profile, self.tables.rom)
        base = self.profile.layouts["FieldMenus"]["party_submenu_items_table"]
        texts = [rd.text_at(base, i) for i in struct_b[:n]]
        if None in texts or texts[-1] != "CANCEL":
            return v
        v.sub, v.texts = True, texts
        return v

    # -- cursor ---------------------------------------------------------------------------------
    def _pm_cursor_to(self, call, idx: int, n: int) -> str | None:
        """Down until gPartyMenu.slotId is `idx`; each press must land on the next slot of the ring."""
        ring = [*range(n), CANCEL_SLOT]
        for _ in range(len(ring)):
            cur = self._pm_view().cursor
            if cur == idx:
                return None
            if cur not in ring:
                return "menu_desync"
            self._tap(call, "Down", 4, 8)
            self._wait(call, 24)
            if self._pm_view().cursor != ring[(ring.index(cur) + 1) % len(ring)]:
                return "menu_desync"
        return None if self._pm_view().cursor == idx else "menu_desync"

    def _sub_cursor_to(self, call, idx: int, n: int) -> str | None:
        """Down/Up in the submenu (no wrap) until sMenu.cursorPos is `idx`, read back after every press."""
        for _ in range(n):
            cur = self._pm_view().sub_cursor
            if cur == idx:
                return None
            key, want = ("Down", cur + 1) if cur < idx else ("Up", cur - 1)
            self._tap(call, key, 4, 8)
            self._wait(call, 24)
            if self._pm_view().sub_cursor != want:
                return "menu_desync"
        return None if self._pm_view().sub_cursor == idx else "menu_desync"

    def _cursor_is(self, pers: int, idx: int) -> bool:
        """From RAM, right now: the party menu cursor is on `idx` and gPlayerParty[idx] has personality `pers`."""
        party = self._party()
        return self._pm_view().cursor == idx and idx < len(party) and party[idx] is not None \
            and party[idx].personality == pers

    # -- the pick ---------------------------------------------------------------------------------
    def _switch_in(self, call, pers: int):
        """From the open party menu: the slot holding `pers`, A, then the SHIFT/SEND OUT entry, A. Returns None when
        the menu closed (the caller continues with the battle text), else a failed result."""
        return self._pick_switch(call, pers) or self._confirm_switched(call, pers)

    def _pick_switch(self, call, pers: int):
        """The pick half of `_switch_in`: None once the menu closed after A on SHIFT/SEND OUT, else a failed result
        (a refusal while the menu is open included)."""
        screen = self._screen()
        # shortcut: fixed settle, no input-ready signal discovered; upgrade if one is found
        self._wait(call, SETTLE_FRAMES)             # callback2 flips before the menu takes input (a first key is lost)
        party = self._party()                       # read after the menu opened: it lists the active Pokémon first
        idx = next((i for i, m in enumerate(party) if m is not None and m.personality == pers), None)
        if idx is None:
            return self._res(call, "failed", "illegal_action", self._basic(None, screen),
                             "that Pokémon is not in the party menu; nothing was pressed")

        def fail(reason, hint):
            return self._res(call, "failed", reason, self._basic(None, self._screen()), hint)

        view = self._pm_view()
        if view.sub:
            if view.cursor != idx:
                return fail("menu_desync", "a party submenu is open for another slot; nothing was pressed")
        else:
            if self._pm_cursor_to(call, idx, len(party)) or self._pm_view().cursor != idx:
                return fail("menu_desync", "the party cursor did not follow the keys; A was not pressed")
            if not self._cursor_is(pers, idx):
                return fail("menu_desync", "the party slot under the cursor is not the chosen Pokémon (checked by "
                                           "personality in gPlayerParty); A was not pressed")
            self._tap(call, "A")
            for _ in range(12):
                self._wait(call, 10)
                view = self._pm_view()
                if view.sub:
                    break
            if not view.sub:
                return fail("menu_desync", "no submenu after A on the slot; nothing further was pressed")
        hits = [i for i, t in enumerate(view.texts) if t in SWITCH_TEXTS]
        if len(hits) != 1:
            return fail("illegal_action", f"the submenu {view.texts} has no single SHIFT/SEND OUT entry (is it the "
                                          "active Pokémon?); the submenu is still open, nothing further was pressed")
        if not self._cursor_is(pers, idx):
            return fail("menu_desync", "the open submenu is not the chosen Pokémon's (checked by personality); "
                                       "nothing was pressed")
        if self._sub_cursor_to(call, hits[0], len(view.texts)) or self._pm_view().cursor != idx:
            return fail("menu_desync", "the submenu cursor did not reach the entry; A was not pressed")
        self._tap(call, "A")
        if self._await(call, lambda s: s.mode != "party_menu", 300) is None:
            msg = self._refusal()
            if msg:
                return self._trapped(call, msg)
            return fail("menu_desync", "the party menu is still open after choosing the entry; nothing further was pressed")
        return None

    def _confirm_switched(self, call, pers: int, battler: int = 0):
        """After the menu closed: None once gBattleMons[battler] holds `pers`, else a failed result."""
        # the menu closed: only the battler actually changing confirms the switch (a refusal can show after it closes)
        # nothing is pressed while waiting: until the battler changes, a refusal shows, or an idle decision screen
        # (the action menu, a prompt) appears with no change
        for _ in range(SENT_OUT_POLLS):
            msg = self._refusal()
            if msg:
                return self._trapped(call, msg)
            if self._active_personality(battler) == pers:
                self._turn_open = True              # committed; a no-op on a forced switch, whose turn is open
                return None
            scr = self._screen()
            if scr.mode == "battle" and scr.phase in ("action_menu", "prompt"):
                break
            self._wait(call, IDLE_STEP)
        self._turn_open = True                      # A on the entry closed the menu: assume the turn was spent
        return self._res(call, "failed", "switch_unconfirmed", self._basic(None, self._screen()),
                         "the party menu closed but the chosen Pokémon never showed as the active battler; nothing "
                         "further was pressed: check get_state / battle_preview before acting")

    def _refusal(self) -> str | None:
        """The decoded refusal text on screen ("X can't be switched out!"), else None."""
        msg = " ".join(self._screen().all_text.split())
        return msg if any(p in msg.lower() for p in REFUSAL_TEXTS) else None

    def _trapped(self, call, msg: str):
        """The game refused the switch (a trapping move or ability). One A, only while the refusal text is still on
        screen; nothing else is pressed, whatever follows. Reported as failed/trapped."""
        if self._refusal():
            self._tap(call, "A")
            self._wait(call, 30)
        scr = self._screen()
        return self._res(call, "failed", "trapped", self._basic(None, scr),
                         f"the game refused the switch: {msg!r}; nothing further was pressed"
                         + ("; the party menu is still open: close it with press_buttons B" if scr.mode == "party_menu" else ""))
