"""catch(ball): BAG -> the ball pocket -> the ball -> USE, then the usual battle_turn waiting rules.

Needs the `bag` discovery (gBagPosition.pocket/.cursor, the bag callback2, the ball pocket and its
slots in SaveBlock1) before anything is pressed; until then `failed/not_discovered`.
Rule checks (an encounter already used) come in M5; M3 only says so in the hint.
"""

from __future__ import annotations

import struct

from pipeline.battle.screen import flat
from pipeline.exec.menus import MenuDriver, MenuError
from pipeline.rom.profile import Profile

UNKNOWN_KIND = ("wild or trainer battle unknown (gBattleTypeFlags unread): treated as a trainer battle; "
                "nothing was pressed; `nuz discover <rom> --only trainer` during a trainer battle reads it")
RULES_NOTE = "the rules engine checks the throw (area, dupes, run state)"
BAG_OPEN_FRAMES = 120
ITEM_MENU_FRAMES = 60       # wait for the item action menu (USE/CANCEL) after selecting the ball
ITEM_MENU_SETTLE = 12       # then let it start accepting input before pressing USE
USE_LEAVE_FRAMES = 90       # after USE, callback2 must leave the bag within this
POLL = 4
BAG_SETTLE = 30             # after the bag opens, before any bag press
SELECT_TRIES = 3
USE_TRIES = 3
NO_EFFECT = "have any effect"   # gText_WontHaveEffect, "It won't have any effect." (flat; any apostrophe)


# gBagPosition: the shared MenuDriver.bag_to reads scroll + cursor; sMenu / sLockFieldControls: its desync screen
BAG_SYMBOLS = ("gBagPosition", "gBagPosition.pocket", "gSaveBlock1Ptr", "gSaveBlock2Ptr",
               "sb1.bagPokeBalls", "sb2.encryptionKey", "sMenu", "sLockFieldControls")


def bag_discovered(p: Profile) -> list[str]:
    miss = []
    for sym in BAG_SYMBOLS:
        s = p.symbols.get(sym)
        if s is None or not s.evidence:
            miss.append(sym)
    if "bag" not in p.mode_signatures:
        miss.append("mode_signatures.bag")
    if "balls_pocket" not in (p.layouts.get("Bag") or {}):
        miss.append("layouts.Bag.balls_pocket")
    return miss


class CatchMixin:
    def _ball_slots(self) -> list[tuple[int, int]]:
        """[(item id, quantity)] of the ball pocket, in bag order (quantity XOR the encryption key)."""
        p, sy = self.profile, self.profile.symbols
        n = int(p.layouts["Bag"].get("balls_slots", 16))
        p1, p2 = self.client.read_many([(sy["gSaveBlock1Ptr"].addr, 4), (sy["gSaveBlock2Ptr"].addr, 4)])
        sb1, sb2 = struct.unpack("<I", p1)[0], struct.unpack("<I", p2)[0]
        raw, key = self.client.read_many([(sb1 + sy["sb1.bagPokeBalls"].addr, 4 * n),
                                          (sb2 + sy["sb2.encryptionKey"].addr, 4)])
        key16 = struct.unpack("<I", key)[0] & 0xFFFF
        out = []
        for i in range(n):
            item, qty = struct.unpack_from("<HH", raw, 4 * i)
            if item:
                out.append((item, qty ^ key16))
        return out

    def catch(self, ball: str) -> dict:
        call = self._begin({"type": "catch", "ball": ball})
        scr = self._screen()
        if stop := self._double_stop(call, scr):
            return stop
        call.closed_first = self._sub_menu(scr)
        scr = self._to_action_menu(call, scr)
        if scr is None:
            return self._back_failed(call)
        if scr.mode != "battle" or scr.phase != "action_menu":
            return self._res(call, "failed", "not_my_turn", self._basic(None, scr),
                             f"catch needs the action menu (screen: {scr.mode}/{scr.phase})")
        st = self._battle_state()
        if scr.is_trainer is not False:     # unknown counts as a trainer battle, as in the preview
            return self._res(call, "failed", "illegal_action", self._basic(st, scr),
                             "no catching a trainer's Pokémon" if scr.is_trainer else UNKNOWN_KIND)
        missing = bag_discovered(self.profile)
        if missing:
            return self._res(call, "failed", "not_discovered", self._basic(st, scr),
                             "bag not discovered: " + ", ".join(missing) + ". Nothing was pressed.")
        item = self.tables.item_id(ball)
        if item is None:
            return self._res(call, "failed", "illegal_action", self._basic(st, scr), f"unknown item {ball!r}")
        slots = self._ball_slots()
        if not any(it == item and q > 0 for it, q in slots):
            have = ", ".join(f"{self.tables.item(i).name} x{q}" for i, q in slots) or "no balls"
            return self._res(call, "failed", "no_ball", self._basic(st, scr), f"no {ball} in the bag ({have})")
        cap = self._exp_cap_note([st.player.personality])   # before the throw: the exp it gives changes the party
        rows = lambda: [{"id": i, "name": self.tables.item(i).name} for i, _ in self._ball_slots()]   # noqa: E731
        fail, retries, s = self._bag_use(call, st, ball, int(self.profile.layouts["Bag"]["balls_pocket"]), rows, item)
        if fail:
            return fail
        if text := self._bag_refusal(s):
            r = self._no_effect(call, st, text, lambda: self._bag_refusal(self._screen()) == text)
            r["hint"] += ("; no ball was thrown. You can still KO it for EXP or run; throw again only when the reason in "
                          "that text has passed or is fixed")
            return r
        call.expect_leave = True
        self._turn_open = True
        r = self._drive(call)
        r["hint"] = (RULES_NOTE + self._retry_note(retries).replace("; ", "\n", 1)
                     + ("\n" + r["hint"] if r.get("hint") else ""))
        if cap:
            r["level_cap"] = cap
        return r

    def _bag_use(self, call, st, name: str, pocket: int, rows, iid: int):
        """From the action menu: BAG, item ``iid``'s row in bag tab ``pocket`` (found in ``rows()`` after the bag opened,
        the row read back: MenuDriver.bag_to_item), A, then USE on the item menu that names ``name``. Returns (failed
        result or None, retries, the last screen read): None once callback2 left the bag after USE, or while the bag
        shows the game's refusal (`_bag_refusal`), which the caller handles."""
        err = self._grid_to(call, "action", 1, {0, 1, 2, 3})        # BAG
        if err:
            return self._catch_desync(call, st), [], None
        self._tap(call, "A")
        bag_cb2 = self.profile.mode_signatures["bag"]
        if self._await(call, lambda s: s.cb2 == bag_cb2, BAG_OPEN_FRAMES) is None:
            return self._catch_desync(call, st, "the bag did not open after A on BAG"), [], None
        self._wait(call, BAG_SETTLE)
        rd = MenuDriver(self.client, self.profile, self.tables.rom)
        try:
            rd.bag_to_item(pocket, rows, iid, name)       # opening the bag compacts the pocket: its rows are read now
            at = rd.bag_pos(pocket)[:2]
        except MenuError as e:
            return self._catch_desync(call, st, e.hint), [], None
        finally:
            call.steps += rd.presses
        in_menu = lambda s: s.cb2 == bag_cb2 and "is selected" in flat(s.all_text)   # noqa: E731
        retries: list[str] = []
        for attempt in range(SELECT_TRIES):
            self._tap(call, "A")                                      # select the item
            waited = 0
            while True:
                self._wait(call, POLL)
                waited += POLL
                s = self._screen()
                if s.cb2 != bag_cb2:
                    return self._catch_desync(call, st, f"left the bag after selecting {name}"), retries, s
                if in_menu(s) or waited >= ITEM_MENU_FRAMES:
                    break
            if in_menu(s):
                break
            if attempt + 1 == SELECT_TRIES:
                return self._catch_desync(call, st, f"the item menu did not open after selecting {name}"
                                          + self._retry_note(retries)), retries, s
            if rd.bag_pos(pocket)[:2] != at:
                return self._catch_desync(call, st, f"the bag cursor changed while selecting {name}"), retries, s
            retries.append("select A repeated (dropped)")
        self._wait(call, ITEM_MENU_SETTLE)
        for attempt in range(USE_TRIES):
            s = self._screen()
            if s.cb2 != bag_cb2:
                break                   # a late-opening menu took the last select A as USE: no blind A
            if not in_menu(s):
                return self._catch_desync(call, st, "unknown bag screen before USE" + self._retry_note(retries)), retries, s
            if f"{flat(name)} is selected" not in flat(s.all_text):
                self._tap(call, "B")                                  # the item menu names another item: close it
                return self._catch_desync(call, st, f"the item menu names another item, not {name}"), retries, s
            self._tap(call, "A")                                      # USE (first entry of the item menu)
            waited = 0
            while True:
                self._wait(call, POLL)
                waited += POLL
                s = self._screen()
                if s.cb2 != bag_cb2 or waited >= USE_LEAVE_FRAMES:
                    break       # never on a text alone: the game writes "won't have any effect" for a used X item too
            if s.cb2 != bag_cb2 or self._bag_refusal(s):
                break
            if not in_menu(s):
                return self._catch_desync(call, st, "unknown bag screen after USE" + self._retry_note(retries)), retries, s
            if attempt + 1 == USE_TRIES:
                return self._catch_desync(call, st, "USE did not register; the item menu (USE/CANCEL) is still open"
                                          + self._retry_note(retries)), retries, s
            retries.append("USE A repeated (dropped)")
        return None, retries, s

    def _bag_refusal(self, s) -> str:
        """The message the open bag shows instead of its item menu once USE was pressed (the game refused the item), on
        one line; "" when the bag closed, shows no new text, or asks a question (A would answer it)."""
        text = " ".join(s.vartext.split())
        shown = s.cb2 == self.profile.mode_signatures["bag"] and "is selected" not in flat(text) and "?" not in text
        return text if shown else ""

    def _catch_desync(self, call, st, why: str = "cursor did not match after a press") -> dict:
        return self._res(call, "failed", "menu_desync", self._basic(st, self._screen()),
                         why + "; nothing further was pressed (the bag may still be open)")

    @staticmethod
    def _retry_note(retries: list[str]) -> str:
        return ("; " + ", ".join(retries)) if retries else ""
