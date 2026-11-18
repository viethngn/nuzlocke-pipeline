"""catch(ball): BAG -> the ball pocket -> the ball -> USE, then the usual battle_turn waiting rules.

Needs the `bag` discovery (gBagPosition.pocket/.cursor, the bag callback2, the ball pocket and its
slots in SaveBlock1) before anything is pressed; until then `failed/not_discovered`.
Rule checks (an encounter already used) come in M5; M3 only says so in the hint.
"""

from __future__ import annotations

import struct

from pipeline.battle.screen import flat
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


def bag_discovered(p: Profile) -> list[str]:
    miss = []
    for sym in ("gBagPosition.pocket", "gBagPosition.cursor", "gSaveBlock1Ptr", "gSaveBlock2Ptr",
                "sb1.bagPokeBalls", "sb2.encryptionKey"):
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

    def _bag_value(self, name: str) -> int:
        addr = self.profile.symbols[name].addr
        if name == "gBagPosition.pocket":            # u8; the next byte is pocketSwitchArrowPos
            return self.client.read(addr, 1)[0]
        return struct.unpack("<H", self.client.read(addr, 2))[0]

    def _bag_to(self, call, name: str, target: int, fwd: str, back: str) -> bool:
        cur = self._bag_value(name)
        while cur != target:
            key = fwd if target > cur else back
            expect = cur + (1 if key == fwd else -1)
            self._tap(call, key, 4, 8)
            self._wait(call, 24)
            cur = self._bag_value(name)
            if cur != expect:
                return False
        return True

    def catch(self, ball: str) -> dict:
        call = self._begin({"type": "catch", "ball": ball})
        scr = self._screen()
        if stop := self._double_stop(call, scr):
            return stop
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
        idx = next((i for i, (it, q) in enumerate(slots) if it == item and q > 0), None)
        if idx is None:
            have = ", ".join(f"{self.tables.item(i).name} x{q}" for i, q in slots) or "no balls"
            return self._res(call, "failed", "no_ball", self._basic(st, scr), f"no {ball} in the bag ({have})")
        err = self._grid_to(call, "action", 1, {0, 1, 2, 3})        # BAG
        if err:
            return self._catch_desync(call, st)
        self._tap(call, "A")
        bag_cb2 = self.profile.mode_signatures["bag"]
        s = self._await(call, lambda s: s.cb2 == bag_cb2, BAG_OPEN_FRAMES)
        if s is None:
            return self._catch_desync(call, st, "the bag did not open after A on BAG")
        self._wait(call, BAG_SETTLE)
        balls = int(self.profile.layouts["Bag"]["balls_pocket"])
        if not self._bag_to(call, "gBagPosition.pocket", balls, "Right", "Left"):
            return self._catch_desync(call, st, "bag pocket cursor did not follow the press")
        if not self._bag_to(call, "gBagPosition.cursor", idx, "Down", "Up"):
            return self._catch_desync(call, st, "bag item cursor did not follow the press")
        in_menu = lambda s: s.cb2 == bag_cb2 and "is selected" in flat(s.all_text)
        retries: list[str] = []
        for attempt in range(SELECT_TRIES):
            self._tap(call, "A")                                      # select the ball
            waited = 0
            while True:
                self._wait(call, POLL)
                waited += POLL
                s = self._screen()
                if s.cb2 != bag_cb2:
                    return self._catch_desync(call, st, "left the bag after selecting the ball")
                if in_menu(s) or waited >= ITEM_MENU_FRAMES:
                    break
            if in_menu(s):
                break
            if attempt + 1 == SELECT_TRIES:
                return self._catch_desync(call, st, "the item menu did not open after selecting the ball"
                                          + self._retry_note(retries))
            if self._bag_value("gBagPosition.pocket") != balls or self._bag_value("gBagPosition.cursor") != idx:
                return self._catch_desync(call, st, "the bag cursor changed while selecting the ball")
            retries.append("select A repeated (dropped)")
        self._wait(call, ITEM_MENU_SETTLE)
        for attempt in range(USE_TRIES):
            s = self._screen()
            if s.cb2 != bag_cb2:
                break                   # a late-opening menu took the last select A as USE: no blind A
            if not in_menu(s):
                return self._catch_desync(call, st, "unknown bag screen before USE" + self._retry_note(retries))
            self._tap(call, "A")                                      # USE (first entry of the item menu)
            waited = 0
            while True:
                self._wait(call, POLL)
                waited += POLL
                s = self._screen()
                if s.cb2 != bag_cb2 or waited >= USE_LEAVE_FRAMES:
                    break
            if s.cb2 != bag_cb2:
                break
            if not in_menu(s):
                return self._catch_desync(call, st, "unknown bag screen after USE" + self._retry_note(retries))
            if attempt + 1 == USE_TRIES:
                return self._catch_desync(call, st, "USE did not register; the item menu (USE/CANCEL) is still open"
                                          + self._retry_note(retries))
            retries.append("USE A repeated (dropped)")
        call.expect_leave = True
        self._turn_open = True
        r = self._drive(call)
        r["hint"] = (RULES_NOTE + self._retry_note(retries).replace("; ", "\n", 1)
                     + ("\n" + r["hint"] if r.get("hint") else ""))
        return r

    def _catch_desync(self, call, st, why: str = "cursor did not match after a press") -> dict:
        return self._res(call, "failed", "menu_desync", self._basic(st, self._screen()),
                         why + "; nothing further was pressed (the bag may still be open)")

    @staticmethod
    def _retry_note(retries: list[str]) -> str:
        return ("; " + ", ".join(retries)) if retries else ""
