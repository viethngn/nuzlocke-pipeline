"""pc_deposit, pc_withdraw, pc_move (and bury / bench / unbench on top of them): the PC's box screen.

Every goal refuses before any press when it cannot work (bad slot or box, a full box or party, the last Pokémon),
then plays like a player: stand in front of a Pokémon Center PC (``places.json`` kind ``pc``; travelling there when
needed), interact, choose the storage PC (first entry of the PC menu, its ROM text checked), choose DEPOSIT /
WITHDRAW / MOVE POKéMON from the storage main menu by the ROM table's text, drive the box screen with cursors that
are read back after every press (``sBoxCursorArea``/``sBoxCursorPosition``, the displayed box, the box chooser's
index) and press A on a Pokémon menu entry only after decoding that menu from RAM and matching the entry's text
(STORE, WITHDRAW, MOVE, PLACE). RELEASE, MARK, SUMMARY and MOVE ITEMS are never selected. Every result is read back
from ``read_storage`` and the party; menu errors stop the goal, press B back out, and come back as
failed/interrupted with the reason. Nothing writes memory.
"""
from __future__ import annotations

import re
from types import SimpleNamespace

from pipeline.exec.dialogue import INTERACT_REFUSALS
from pipeline.exec.field import held_hint
from pipeline.exec.travel import STALE_HINT, door_stop_hint, said_for, trip_stop
from pipeline.exec.menus import EWRAM_HI, EWRAM_LO, MenuDriver, MenuError, not_ours_hint
from pipeline.exec.result import goal_result
from pipeline.rom.charmap import decode_text
from pipeline.state.storage import box_index


def with_trip(out: dict, trip: dict, now) -> dict:
    """A PC or Mart result after a walk there: the tiles walked count in `steps` (with the presses) and `moved` says
    from where to where (``now``: the state at the end); a result that already says `moved` is left as it is."""
    if trip.get("steps") and "moved" not in out:
        out["steps"] = out.get("steps", 0) + trip["steps"]
        out["moved"] = {"from": trip["from"], "steps": trip["steps"],
                        "to": {"map": f"{now.map_group}.{now.map_num}", "at": [now.x, now.y]}}
    if trip.get("wild_runs"):
        out["wild_runs"] = trip["wild_runs"]
    return out

ALLOWED_ENTRIES = ("STORE", "WITHDRAW", "MOVE", "PLACE")   # the only Pokémon-menu entries A is ever pressed on
PARTY_SLOTS = 6
POLL_STORAGE = 12
MESSAGE_LIMIT = 14
GOAL_BACK = 16
# the PC menu builds the player's own entry in gStringVar4 (a name is 7 letters at most, so no "Accessed SOMEONE'S PC")
OWN_PC_RE = re.compile(r".{1,7}['’]s pc")
REDISCOVER = "run `nuz discover <rom> --only pc_storage` standing in front of a Pokémon Center PC"


class PcDriver(MenuDriver):
    NEEDS = ("gMain", "sMenu", "sLockFieldControls", "gWindows", "gStringVar4", "gPokemonStoragePtr",
             "gPlayerPartyCount", "sBoxCursorArea", "sBoxCursorPosition", "sStorage.menuItems",
             "sChooseBoxMenu.curBox")

    # -- profile ---------------------------------------------------------------------------
    def check(self) -> None:
        miss = [n for n in self.NEEDS if n not in self.p.symbols]
        miss += [f"mode_signatures.{n}" for n in ("overworld", "pc_storage") if n not in self.p.mode_signatures]
        lay = self.p.layouts.get("PCStorage") or {}
        miss += [f"layouts.PCStorage.{k}" for k in ("pc_menu", "main_menu_table", "main_menu", "areas") if k not in lay]
        if not self.p.layouts.get("Storage"):
            miss.append("layouts.Storage")
        if miss:
            raise MenuError("not_discovered", f"needs {', '.join(miss)} in the profile: run `nuz discover <rom> --only "
                            "pc_storage` standing in front of a Pokémon Center PC (nothing was pressed)")

    @property
    def lay(self) -> dict:
        return self.p.layouts["PCStorage"]

    @property
    def boxes(self) -> int:
        return self.p.layouts["Storage"]["boxes"]

    def _storage_addr(self, name: str, field: str) -> int:
        """A field of the box screen's struct, read now: *sStorage + layouts.PCStorage.<field>. The struct is a heap block
        that sits elsewhere when other blocks live below it; a profile without the pointer has only the address ``name``
        had during discovery."""
        import struct
        ptr_at, off = self.p.symbols.get("sStorage"), self.lay.get(field)
        if ptr_at is None or off is None:
            return self._addr(name)
        ptr = struct.unpack("<I", self.c.read(ptr_at.addr, 4))[0]
        if not EWRAM_LO <= ptr < EWRAM_HI - off - 64:
            raise MenuError("menu_desync", f"the box screen's pointer is unreadable: sStorage reads 0x{ptr:08X}")
        return ptr + off

    # -- screens ---------------------------------------------------------------------------
    def pc_screen(self) -> str:
        """overworld | dialogue | pc_menu | pc_main | menu | pss | other. The PC menu and the storage main menu are
        overworld tasks (callback2 = overworld, controls locked, a vertical menu two tiles per entry); the box
        screen has its own callback2 for every mode."""
        sn = self._snap()
        sig = self.p.mode_signatures
        if sn.cb2 == sig["pc_storage"]:
            return "pss"
        if sn.cb2 == sig["overworld"]:
            if sn.lock == 0:
                return "overworld"
            n = sn.menu["max"] - sn.menu["min"] + 1
            if sn.window_open and sn.window_height == 2 * n:
                # with HALL OF FAME the PC menu can be as long as the storage main menu
                if n == len(self.lay["main_menu"]):
                    return "pc_menu" if self.own_entry() else "pc_main"
                if n in (3, 4):
                    return "pc_menu"
                return "menu"
            return "dialogue"
        return "other"

    def own_entry(self) -> bool:
        """The last string built is "<player>'s PC": the PC menu's, which every message after it overwrites."""
        return bool(OWN_PC_RE.fullmatch(self.message()))

    def sel_count(self) -> int:
        m = self._snap().menu
        return m["max"] - m["min"] + 1

    def rom_text(self, ptr: int) -> str | None:
        try:
            if not 0x08000000 <= ptr < 0x0A000000:
                return None
            return decode_text(self.rom.bytes_at(ptr, 40)).split("\n")[0]
        except Exception:  # noqa: BLE001 - outside the ROM
            return None

    def main_entries(self) -> list[str]:
        """The storage main menu's entry texts, from the ROM {text, description} table (re-read every time)."""
        import struct
        base, want = self.lay["main_menu_table"], self.lay["main_menu"]
        got = [self.rom_text(struct.unpack("<I", self.rom.bytes_at(base + 8 * i, 4))[0]) for i in range(len(want))]
        if got != want:
            raise MenuError("menu_desync", f"the storage main menu table reads {got}, discovery saw {want}")
        return got

    def pc_names(self) -> list[str]:
        import struct
        t = self.lay["pc_menu"]
        got = [self.rom_text(struct.unpack("<I", self.rom.bytes_at(t["names_table"] + 4 * i, 4))[0])
               for i in range(len(t["names"]))]
        if got != t["names"]:
            raise MenuError("menu_desync", f"the PC menu's name list reads {got}, discovery saw {t['names']}")
        return got

    def item_texts(self, n: int) -> list[str] | None:
        """Entry texts of the open Pokémon menu: n 8-byte {ROM text pointer, id, ...} entries from RAM."""
        import struct
        raw = self.c.read(self._storage_addr("sStorage.menuItems", "menu_items"), self.lay.get("menu_entry", 8) * n)
        out = [self.rom_text(struct.unpack_from("<I", raw, self.lay.get("menu_entry", 8) * k)[0]) for k in range(n)]
        return None if None in out or not all(out) else out

    def mon_menu(self) -> list[str] | None:
        """The open Pokémon menu's entries (a vertical menu in the box screen that ends with CANCEL), else None. A
        stale list is never read as a menu: the window must be open and two tiles per entry high."""
        sn = self._snap()
        n = sn.menu["max"] - sn.menu["min"] + 1
        if not (sn.window_open and sn.window_height == 2 * n and 2 <= n <= 8):
            return None
        texts = self.item_texts(n)
        return texts if texts and texts[-1] == "CANCEL" else None

    def _menu_window(self) -> bool:
        sn = self._snap()
        n = sn.menu["max"] - sn.menu["min"] + 1
        return bool(sn.window_open and sn.window_height == 2 * n and 2 <= n <= 8)

    def pc_cursor(self) -> tuple[int, int]:
        a, p = self.c.read(self._addr("sBoxCursorArea"), 1)[0], self.c.read(self._addr("sBoxCursorPosition"), 1)[0]
        return a, p

    def cur_box(self) -> int:
        import struct
        ptr = struct.unpack("<I", self.c.read(self._addr("gPokemonStoragePtr"), 4))[0]
        return self.c.read(ptr, 1)[0]

    def chooser(self) -> int:
        return self.c.read(self._storage_addr("sChooseBoxMenu.curBox", "chooser_box"), 1)[0]

    # -- pressing --------------------------------------------------------------------------
    def press_until(self, key: str, read, want, what: str) -> None:
        """Press ``key`` until ``read()`` is ``want``; a press that changed nothing is repeated once (``press_once``)."""
        if self.press_once(key, lambda: read() == want, 20, 9):
            return
        raise MenuError("menu_desync", f"{what}: pressed {key} twice and the expected value {want} never showed "
                        f"(read {read()})", self.pc_screen())

    def select_entry(self, entries: list[str], text: str, then, what: str) -> None:
        """sMenu cursor onto the entry whose text is ``text`` (once in ``entries``), verify, A, wait for ``then``."""
        if entries.count(text) != 1:
            raise MenuError("entry_not_found", f"{what}: no single {text!r} among {entries}")
        want = entries.index(text)
        for _ in range(len(entries) + 1):
            cur = self.sel_cursor()
            if cur == want:
                break
            nxt = cur + (1 if cur < want else -1)
            self.press_until("Down" if cur < want else "Up", self.sel_cursor, nxt, f"{what}: menu cursor")
        if self.sel_cursor() != want:
            raise MenuError("menu_desync", f"{what}: the menu cursor is not on {text!r}")
        self.press_expect("A", then, what, retry=False)

    # -- the PC and the storage main menu ----------------------------------------------------
    def open_storage(self) -> None:
        """At the PC menu (cursor on the storage PC): A, read the messages, stop at the storage main menu."""
        if self.pc_screen() != "pc_menu":
            raise MenuError("unexpected_screen", f"the PC menu is not open (screen {self.pc_screen()}); nothing pressed",
                            self.pc_screen())
        names = self.pc_names()
        if not names[0].upper().endswith("PC") or not (
                self.own_entry() or self.sel_count() == self.lay["pc_menu"]["entries"]):
            raise MenuError("unexpected_screen", f"the open menu is not the PC's ({names}); nothing pressed")
        if self.sel_cursor() != 0:
            self.press_until("Up", self.sel_cursor, 0, "PC menu cursor")
        self.tap("A", 60)
        for _ in range(MESSAGE_LIMIT):
            sc = self.pc_screen()
            if sc == "pc_main":
                self.main_entries()
                return
            msg = self.message()
            if sc == "dialogue" and ("accessed" in msg or "storage system" in msg):
                self.tap("A", 60)
            else:
                self.c.advance(30)
        raise MenuError("menu_desync", f"the storage main menu never opened (screen {self.pc_screen()}, text {self.message()!r})")

    def enter_mode(self, text: str) -> None:
        self.select_entry(self.main_entries(), text, lambda: self.pc_screen() == "pss", f"choose {text}")
        self.c.advance(120)                                   # the screen takes input a moment after the callback

    # -- the box screen ------------------------------------------------------------------------
    def party_to(self, idx: int) -> None:
        """Deposit mode: the party list's cursor (0..5, 6 = CANCEL; Down wraps) onto party slot ``idx``."""
        area, pos = self.pc_cursor()
        if area != self.lay["areas"]["party"]:
            raise MenuError("menu_desync", f"the cursor is in area {area}, not the party list", self.pc_screen())
        for _ in range(PARTY_SLOTS + 2):
            area, pos = self.pc_cursor()
            if pos == idx:
                return
            self.press_until("Down", lambda: self.pc_cursor()[1], (pos + 1) % (PARTY_SLOTS + 1), "party cursor")
        raise MenuError("menu_desync", f"the party cursor never reached party slot {idx}", self.pc_screen())

    def to_title(self) -> None:
        """Up until the cursor is on the box title (area 2): the row above the first box row."""
        title, box = self.lay["areas"]["title"], self.lay["areas"]["box"]
        for _ in range(7):
            area, pos = self.pc_cursor()
            if area == title:
                return
            if area != box:
                raise MenuError("menu_desync", f"the cursor is in area {area}, not the box", self.pc_screen())
            if not self.press_once("Up", lambda: self.pc_cursor() != (area, pos), 20):
                raise MenuError("menu_desync", f"the cursor is stuck at {pos}", self.pc_screen())
        if self.pc_cursor()[0] != title:
            raise MenuError("menu_desync", "the cursor never reached the box title", self.pc_screen())

    def set_box(self, target: int) -> None:
        """On the box title: Right/Left (the shorter way round) until the displayed box is ``target`` (0-based)."""
        n = self.boxes
        for _ in range(n):
            cur = self.cur_box()
            if cur == target:
                return
            fwd = (target - cur) % n
            key, nxt = ("Right", (cur + 1) % n) if fwd <= n // 2 else ("Left", (cur - 1) % n)
            self.press_until(key, self.cur_box, nxt, "box arrow")
        if self.cur_box() != target:
            raise MenuError("menu_desync", f"the displayed box never reached box {target}", self.pc_screen())

    def box_goto(self, slot: int) -> None:
        """Box area: the cursor onto box slot ``slot`` (0-based): off the title with Down, then Left/Right, then
        Down/Up, each press read back (+-1 across, +-6 down)."""
        cols, box, title = self.lay.get("cols", 6), self.lay["areas"]["box"], self.lay["areas"]["title"]
        area, pos = self.pc_cursor()
        if area == title:
            self.press_until("Down", lambda: self.pc_cursor()[0], box, "off the box title")
            area, pos = self.pc_cursor()
        if area != box:
            raise MenuError("menu_desync", f"the cursor is in area {area}, not the box", self.pc_screen())
        for _ in range(cols * 2 + 6):
            area, pos = self.pc_cursor()
            if pos == slot:
                return
            r, c = divmod(pos, cols)
            rt, ct = divmod(slot, cols)
            if c != ct:
                key, nxt = ("Right", pos + 1) if c < ct else ("Left", pos - 1)
            else:
                key, nxt = ("Down", pos + cols) if r < rt else ("Up", pos - cols)
            self.press_until(key, lambda: self.pc_cursor()[1], nxt, "box cursor")
        raise MenuError("menu_desync", f"the box cursor never reached box slot {slot}", self.pc_screen())

    def mon_menu_pick(self, text: str, what: str) -> None:
        """A on the Pokémon under the cursor, wait for its menu, pick ``text`` (only STORE/WITHDRAW/MOVE/PLACE)."""
        if text not in ALLOWED_ENTRIES:
            raise MenuError("entry_not_found", f"{what}: {text!r} is not an entry this tool selects")
        self.tap("A", 30)
        if not self.wait(lambda: self.mon_menu() is not None or self._menu_window(), polls=8):
            raise MenuError("menu_desync", f"{what}: no Pokémon menu opened", self.pc_screen())
        if self.mon_menu() is None:
            raise MenuError("not_discovered", f"{what}: a menu is open but the entry list at sStorage.menuItems does not "
                            f"decode to menu texts ending in CANCEL (the heap address moved): {REDISCOVER}", self.pc_screen())
        texts = self.mon_menu()
        self.select_entry(texts, text, lambda: True, what)

    def chooser_to(self, target: int, what: str) -> None:
        """The "Deposit in which BOX?" chooser: Right/Left (shorter way) until its index is ``target``, then A. A
        only after the index followed an arrow: curBox keeps its last value when the chooser is not open (the game
        answered STORE with a message instead), so a value already on ``target`` is proven with Right, Left."""
        n = self.boxes
        if self.mon_menu() is not None:
            raise MenuError("menu_desync", f"{what}: the Pokémon menu is still open", self.pc_screen())
        cur = self.chooser()
        if cur >= n:
            raise MenuError("not_discovered", f"{what}: sChooseBoxMenu.curBox reads {cur}, not a box (the heap address "
                            f"moved): {REDISCOVER}", self.pc_screen())

        def arrow(key: str, nxt: int) -> None:
            try:
                self.press_until(key, self.chooser, nxt, f"{what}: chooser arrow")
            except MenuError as e:
                raise MenuError("not_discovered", f"sChooseBoxMenu.curBox does not follow {key}: the box chooser is not "
                                f"open (a message such as \"That's your last POKéMON!\" or mail), or {REDISCOVER} "
                                f"({e.hint})", self.pc_screen()) from e

        if cur == target:
            arrow("Right", (cur + 1) % n)
        for _ in range(n):
            cur = self.chooser()
            if cur == target:
                break
            fwd = (target - cur) % n
            key, nxt = ("Right", (cur + 1) % n) if fwd <= n // 2 else ("Left", (cur - 1) % n)
            arrow(key, nxt)
        if self.chooser() != target:
            raise MenuError("menu_desync", f"{what}: the chooser never reached box {target}")
        self.tap("A", 60)

    # -- leaving: back_to_overworld (MenuDriver) on the PC screens. Every PC screen takes B as cancel; an unknown
    # callback2 (a screen change in flight) is waited out, never pressed on.
    BACK_LIMIT, BACK_FRAMES = GOAL_BACK, 90

    def back_screen(self) -> str:
        return self.pc_screen()


class PcMixin:
    """Expects Executor's client, profile, rom, world_cache, _state(), travel_to, interact, walk_to, _nav,
    _species (GrindMixin) and _nurse_spot (the stand-in-front-of-it spot works for any tile); the PC has its own driver."""

    _pc_driver_cache: PcDriver | None = None
    @property
    def pc_driver(self) -> PcDriver:
        if self._pc_driver_cache is None:
            self._pc_driver_cache = PcDriver(self.client, self.profile, self.rom)
        return self._pc_driver_cache

    def _read_pc(self) -> dict:
        from pipeline.state.storage import read_storage

        return read_storage(self.client, self.profile, self._species())

    # -- helpers ---------------------------------------------------------------------------
    @staticmethod
    def _others_alive(party: list, slot: int) -> bool:
        """The game's STORE check (IsRemovingLastPartyMon): some party member other than ``slot`` (1-based) is a
        living non-egg, whatever the stored one's own HP. An unreadable member counts as not alive."""
        return any(i != slot - 1 and hasattr(m, "personality") and getattr(m, "is_egg", True) is False
                   and (getattr(m, "hp", 0) or 0) > 0 for i, m in enumerate(party))

    @staticmethod
    def _graveyard(storage: dict, graveyard) -> int:
        from pipeline.nuzlocke.lookups import graveyard_index
        return graveyard_index(SimpleNamespace(graveyard_box=graveyard), [b["name"] for b in storage["boxes"]])

    @staticmethod
    def _box_mon(storage: dict, box: int, slot: int):
        for m in storage["boxes"][box]["mons"]:
            if m["slot"] == slot:
                return m["mon"]
        return None

    @staticmethod
    def _free_slot(storage: dict, box: int) -> int | None:
        used = {m["slot"] for m in storage["boxes"][box]["mons"]}
        per = max([m["slot"] for b in storage["boxes"] for m in b["mons"]] + [29]) + 1
        return next((s for s in range(per) if s not in used), None)

    def _find_pc(self, key: int, storage: dict | None = None):
        """(box, slot) of the boxed Pokémon whose _mon_key is ``key`` (not personality alone: Ninjask/Shedinja share one)."""
        st = storage if storage is not None else self._read_pc()
        for b in st["boxes"]:
            for m in b["mons"]:
                if self._mon_key(m["mon"]) == key:
                    return b["index"], m["slot"]
        return None

    # -- reaching the PC --------------------------------------------------------------------
    def _reach_pc(self, goal: dict, s, res, confirm: bool = False, trip: dict | None = None):
        """Stand in front of a Center PC and open its menu. Returns None when the PC menu is open, else a result.
        ``confirm`` goes to the travel (its encounter_at_risk stop is handed back); ``trip`` gets {from, steps} walked."""
        trip = trip if trip is not None else {}
        nav = self._nav()
        pcs = {p["map"]: p for p in nav.places if p["kind"] == "pc"}
        if not pcs:
            return res("failed", "no_places", hint="extracted/places.json has no PC tile (run nuz extract --only places)")
        key = f"{s.map_group}.{s.map_num}"
        steps = 0
        trip.update({"from": {"map": key, "at": [s.x, s.y]}, "steps": 0})
        if key not in pcs and getattr(self, "_graph_stale", bool)():
            return res("failed", "world_graph_stale", hint=STALE_HINT)
        if key not in pcs:
            t = self.travel_to("pokemon_center", confirm=confirm)
            steps += t.get("steps", 0)
            trip["steps"] = steps
            if t["status"] != "done":
                now = self._state()
                kw = {k: t[k] for k in ("trainers", "grass", "blocked", "repeated_stop", "closed", "tried_warps", "live_nodes",
                                               "blocked_by", "no_exit") if t.get(k)}
                if steps:       # the walk stopped part-way: the player is no longer where the call began
                    kw["moved"] = {"from": {"map": key, "at": [s.x, s.y]}, "steps": steps,
                                   "to": {"map": f"{now.map_group}.{now.map_num}", "at": [now.x, now.y]}}
                # a block or a failed plan is met again by the same call: the travel replans the same way
                stuck = t["status"] == "failed" or t["reason"] == "blocked"
                hint = said_for(t.get("hint") or "", "the tool") or None
                if t["reason"] == "trainer_ahead":
                    hint = (f"{t.get('hint')}. The PC tools take no fight_trainers or detour_limit: walk there first "
                            'with travel_to("pokemon_center", fight_trainers=True) (or travel_to("pokemon_center", '
                            "detour_limit=None) to walk around), then call the tool again")
                elif t["reason"] == "door_condition_unknown":
                    hint, kw["doors"] = door_stop_hint(hint, "The PC tools take", "pokemon_center"), t.get("doors")
                elif stuck:
                    hint = (f"{hint or t['reason']}. Calling the tool again meets the same stop until the way is clear; "
                            "or walk to another Center with travel_to first, then call the tool again")
                kw.update(trip_stop(t, "the tool"))     # travel's resume (none where it gives none), ride, door, ...
                if t["reason"] in ("trainer_ahead", "door_condition_unknown"):
                    kw["resume"] = "walk there with travel_to first (see hint), then call the tool again"
                return res(t["status"], t["reason"], now, hint, legs=t.get("legs"), steps=steps, **kw)
            s = self._state()
            key = f"{s.map_group}.{s.map_num}"
            if key not in pcs:
                return res("failed", "not_in_center", s, hint=f"travel ended on map {key}, not in a Pokémon Center")
        tile = pcs[key]["tile"]
        world = self.world_cache.get(self.client, self.profile, self.rom, s)
        spot, s, held = self._front_spot(world, s, tile)
        if s.mode != "overworld":
            return res(*self._not_walkable(s))
        if spot is None and held:
            return res("failed", "pc_blocked", s, held_hint(held, "this PC", "another Center's PC: "
                       "travel_to('<town> pokemon center'), then call again"),
                       blocked_by={k: held[0][k] for k in ("local_id", "at")})
        if spot is None:
            return res("failed", "no_access_to_pc", s, hint="no reachable tile in front of the PC")
        stand, face = spot
        if (s.x, s.y) != stand:
            # the PC tools take no detour_limit: inside a Center a way around is never long enough to ask about
            w = self.walk_to(*stand, confirm=True, detour_limit=None)
            trip["steps"] += w.get("steps", 0)
            if w["status"] != "done":
                return res(w["status"], w["reason"], self._state(), w.get("hint"))
        r = self.interact(face)
        st = self._state()
        text = " ".join(x for x in (r.get("hint"), st.text) if x)
        if r["status"] == "interrupted" and r["reason"] in ("battle", "moved") or r["reason"] in INTERACT_REFUSALS:
            return res(r["status"], r["reason"], st, r.get("hint"))
        sc = self.pc_driver.pc_screen()
        if sc == "pc_menu":
            return None
        if sc in ("pc_main", "pss"):  # our own screen: B (only B) closes it
            closed = self.pc_driver.back_to_overworld()
            return res("failed", "no_pc_menu", self._state(), text or None, text_seen=text or None, closed=closed)
        return res("failed", "no_pc_menu", st, not_ours_hint(r["reason"], sc, text, "the PC menu"), text_seen=text or None,
                   closed=False)
        return None

    # -- the shared shell -----------------------------------------------------------------------
    def _pc_run(self, goal: dict, s, body, confirm: bool = False, **extra) -> dict:
        d = self.pc_driver
        held: list = []                                # a Pokémon taken out of a box by this goal, not yet placed
        trip: dict = {}
        out = self._goal_run(d, goal, s, lambda d, res: body(d, res, held),
                             reach=lambda s, res: self._reach_pc(goal, s, res, confirm, trip=trip) or d.open_storage(),
                             failed=("bad_slot", "last_pokemon"), opens="the PC opens", noun="the PC", held=held, **extra)
        return with_trip(out, trip, self._state()) if trip.get("steps") else out

    # -- pc_deposit ---------------------------------------------------------------------------
    def pc_deposit(self, slot: int, box, why: str = "manual", confirm: bool = False) -> dict:
        goal = {"type": "pc_deposit", "slot": slot, "box": box}
        s = self._state()
        n = len(s.party)
        if not isinstance(slot, int) or isinstance(slot, bool) or not 1 <= slot <= n or not hasattr(s.party[slot - 1], "personality"):
            return goal_result("failed", goal, "bad_slot", 0, s, f"party slots count from 0: 0..{n - 1}")
        if not self._others_alive(s.party, slot):
            return goal_result("failed", goal, "last_pokemon", 0, s, "no other party Pokémon is alive and not an egg: the "
                               "game refuses STORE (\"That's your last POKéMON!\"); catch or withdraw a living one first")
        mon = s.party[slot - 1]
        try:
            st = self._read_pc()
        except Exception as e:  # noqa: BLE001
            return goal_result("failed", goal, "not_discovered", 0, s, f"the PC cannot be read: {e}")
        if not isinstance(st.get("boxes"), list):
            return goal_result("failed", goal, "not_discovered", 0, s, "PC storage is not discovered (nuz discover --only storage)")
        b = box_index(st, box)
        if b is None:
            return goal_result("failed", goal, "bad_box", 0, s, f"boxes count from 0: 0..{len(st['boxes']) - 1}, or a box name")
        free = self._free_slot(st, b)
        if free is None:
            return goal_result("failed", goal, "box_full", 0, s, f"box {b} ({st['boxes'][b]['name']}) is full: pick another")
        pers, k = mon.personality, self._mon_key(mon)
        # pc_* event data (box, slot, party_slot, from_box, from_slot) count from 1, as logged since the first run; the MCP
        # boundary shows the player its copy counted from 0
        event = {"type": "pc_deposit", "personality": pers, "species": mon.species, "nickname": mon.nickname,
                 "box": b + 1, "box_name": st["boxes"][b]["name"], "slot": free + 1, "party_slot": slot, "why": why}

        def body(d, res, held):
            d.enter_mode("DEPOSIT POKéMON")
            d.party_to(slot - 1)
            d.mon_menu_pick("STORE", f"store {mon.nickname}")
            d.c.advance(60)
            try:
                d.chooser_to(b, "box chooser")
            except MenuError as e:
                if self._others_alive(self._state().party, slot):
                    raise
                raise MenuError("last_pokemon", "the game answered STORE with \"That's your last POKéMON!\": no other "
                                "party Pokémon is alive and not an egg") from e
            if not d.wait(lambda: self._find_pc(k) is not None, POLL_STORAGE):
                raise MenuError("menu_desync", f"{mon.nickname} is not in a box after STORE")
            if not d.back_to_overworld():
                return res("failed", "not_closed", hint="deposited, but the PC did not close with B")
            now = self._find_pc(k)
            party = [self._mon_key(m) for m in self._state().party]
            if now is None or k in party:
                return res("failed", "not_deposited", hint=f"after the goal {mon.nickname} is {'still in the party' if k in party else 'nowhere'}")
            event.update(box=now[0] + 1, slot=now[1] + 1, box_name=st["boxes"][now[0]]["name"])
            return res("done", "deposited", self._state(), pc_event=event, box=now[0] + 1, box_slot=now[1] + 1)

        return self._pc_run(goal, s, body, confirm=confirm)

    # -- pc_withdraw -----------------------------------------------------------------------------
    def pc_withdraw(self, box, box_slot: int, why: str = "manual", confirm: bool = False) -> dict:
        goal = {"type": "pc_withdraw", "box": box, "box_slot": box_slot}
        s = self._state()
        try:
            st = self._read_pc()
        except Exception as e:  # noqa: BLE001
            return goal_result("failed", goal, "not_discovered", 0, s, f"the PC cannot be read: {e}")
        if not isinstance(st.get("boxes"), list):
            return goal_result("failed", goal, "not_discovered", 0, s, "PC storage is not discovered (nuz discover --only storage)")
        b = box_index(st, box)
        if b is None:
            return goal_result("failed", goal, "bad_box", 0, s, f"boxes count from 0: 0..{len(st['boxes']) - 1}, or a box name")
        if not isinstance(box_slot, int) or isinstance(box_slot, bool) or not 1 <= box_slot <= 30:
            return goal_result("failed", goal, "bad_slot", 0, s, "box slots count from 0: 0..29 (row by row, 6 across)")
        mon = self._box_mon(st, b, box_slot - 1)
        if mon is None or not hasattr(mon, "personality"):
            return goal_result("failed", goal, "empty_slot", 0, s, f"box {b} slot {box_slot - 1} holds no Pokémon")
        if len(s.party) >= PARTY_SLOTS:
            return goal_result("failed", goal, "party_full", 0, s, "the party has 6 Pokémon: deposit one first")
        pers, k = mon.personality, self._mon_key(mon)
        name = mon.nickname or str(mon.species)
        event = {"type": "pc_withdraw", "personality": pers, "species": mon.species, "nickname": mon.nickname,
                 "box": b + 1, "box_name": st["boxes"][b]["name"], "slot": box_slot, "why": why}

        def body(d, res, held):
            d.enter_mode("WITHDRAW POKéMON")
            d.to_title()
            d.set_box(b)
            d.box_goto(box_slot - 1)
            if d.pc_cursor() != (d.lay["areas"]["box"], box_slot - 1) or d.cur_box() != b:
                raise MenuError("menu_desync", "the cursor is not on the Pokémon to withdraw")
            now = self._box_mon(self._read_pc(), b, box_slot - 1)
            if now is None or self._mon_key(now) != k:
                raise MenuError("menu_desync", f"box {b} slot {box_slot - 1} no longer holds {name}")
            d.mon_menu_pick("WITHDRAW", f"withdraw {name}")
            if not d.wait(lambda: self._find_pc(k) is None, POLL_STORAGE):
                raise MenuError("menu_desync", f"{name} is still in the box after WITHDRAW")
            if not d.back_to_overworld():
                return res("failed", "not_closed", hint="withdrawn, but the PC did not close with B")
            party = [self._mon_key(m) for m in self._state().party]
            if k not in party:
                return res("failed", "not_withdrawn", hint=f"{name} left the box but is not in the party")
            event["party_slot"] = party.index(k) + 1
            return res("done", "withdrawn", self._state(), pc_event=event, party_slot=event["party_slot"])

        return self._pc_run(goal, s, body, confirm=confirm)

    # -- pc_move -------------------------------------------------------------------------------
    def pc_move(self, from_box, from_slot: int, to_box, why: str = "manual", confirm: bool = False) -> dict:
        goal = {"type": "pc_move", "from_box": from_box, "from_slot": from_slot, "to_box": to_box}
        s = self._state()
        try:
            st = self._read_pc()
        except Exception as e:  # noqa: BLE001
            return goal_result("failed", goal, "not_discovered", 0, s, f"the PC cannot be read: {e}")
        if not isinstance(st.get("boxes"), list):
            return goal_result("failed", goal, "not_discovered", 0, s, "PC storage is not discovered (nuz discover --only storage)")
        fb, tb = box_index(st, from_box), box_index(st, to_box)
        if fb is None or tb is None:
            return goal_result("failed", goal, "bad_box", 0, s, f"boxes count from 0: 0..{len(st['boxes']) - 1}, or a box name")
        if fb == tb:
            return goal_result("failed", goal, "same_box", 0, s, "pick a different box: moving inside a box is not supported")
        if not isinstance(from_slot, int) or isinstance(from_slot, bool) or not 1 <= from_slot <= 30:
            return goal_result("failed", goal, "bad_slot", 0, s, "box slots count from 0: 0..29 (row by row, 6 across)")
        mon = self._box_mon(st, fb, from_slot - 1)
        if mon is None or not hasattr(mon, "personality"):
            return goal_result("failed", goal, "empty_slot", 0, s, f"box {fb} slot {from_slot - 1} holds no Pokémon")
        free = self._free_slot(st, tb)
        if free is None:
            return goal_result("failed", goal, "box_full", 0, s, f"box {tb} ({st['boxes'][tb]['name']}) is full")
        pers, k = mon.personality, self._mon_key(mon)
        name = mon.nickname or str(mon.species)
        event = {"type": "pc_move", "personality": pers, "species": mon.species, "nickname": mon.nickname,
                 "from_box": fb + 1, "from_slot": from_slot, "box": tb + 1, "box_name": st["boxes"][tb]["name"],
                 "slot": free + 1, "why": why}

        def body(d, res, held):
            d.enter_mode("MOVE POKéMON")
            d.to_title()
            d.set_box(fb)
            d.box_goto(from_slot - 1)
            now = self._box_mon(self._read_pc(), fb, from_slot - 1)
            if d.cur_box() != fb or now is None or self._mon_key(now) != k:
                raise MenuError("menu_desync", f"box {fb} slot {from_slot - 1} no longer holds {name}")
            d.mon_menu_pick("MOVE", f"pick up {name}")
            held.append(name)
            if not d.wait(lambda: self._find_pc(k) is None, POLL_STORAGE):
                raise MenuError("menu_desync", f"{name} was not picked up")
            d.to_title()
            d.set_box(tb)
            d.box_goto(free)
            if d.cur_box() != tb or d.pc_cursor() != (d.lay["areas"]["box"], free):
                raise MenuError("menu_desync", f"the cursor is not on the free slot {free} of box {tb}")
            d.mon_menu_pick("PLACE", f"place {name}")
            if not d.wait(lambda: self._find_pc(k) is not None, POLL_STORAGE):
                raise MenuError("menu_desync", f"{name} is not in a box after PLACE")
            held.clear()
            if not d.back_to_overworld():
                return res("failed", "not_closed", hint="moved, but the PC did not close with B")
            got = self._find_pc(k)
            if got is None:
                return res("failed", "not_moved", hint=f"{name} is nowhere after the move")
            event.update(box=got[0] + 1, slot=got[1] + 1)
            return res("done", "moved", self._state(), pc_event=event, box=got[0] + 1, box_slot=got[1] + 1)

        return self._pc_run(goal, s, body, confirm=confirm)

    # -- bury / bench / unbench ------------------------------------------------------------------
    def bury(self, slot: int, graveyard="last", keep_item: bool = False, confirm: bool = False) -> dict:
        """Deposit the dead party Pokémon in ``slot`` into the graveyard box. One holding an item is refused
        (holds_item, nothing pressed) unless ``keep_item``: no tool reaches an item in the graveyard box."""
        goal = {"type": "bury", "slot": slot}
        s = self._state()
        try:
            st = self._read_pc()
            g = self._graveyard(st, graveyard)
        except Exception as e:  # noqa: BLE001
            return goal_result("failed", goal, "not_discovered", 0, s, f"the PC cannot be read: {e}")
        mon = s.party[slot - 1] if isinstance(slot, int) and not isinstance(slot, bool) and 1 <= slot <= len(s.party) else None
        held = getattr(mon, "held_item", 0)
        item = ((self._item_table().get(held) or {}).get("name") or f"item {held}") if held else None
        # a last_pokemon refusal comes from pc_deposit, which presses nothing either; it still names the item below
        if item and not keep_item and self._others_alive(s.party, slot):
            out = goal_result("failed", goal, "holds_item", 0, s,
                              f"{mon.nickname} holds {item}: take_item first, or bury(..., keep_item=True) to bury it "
                              "with the item (it is then out of reach in the graveyard box)")
            out["held_item"] = item
            return out
        out = self.pc_deposit(slot, g + 1, why="bury", confirm=confirm)
        out["goal"] = goal
        if out.get("reason") == "no_path":     # the walk to a Center found no route (the League rooms lead only on)
            # someone to talk to, or a map with scripted exits: a PC may still be reached, so travel's hint stays
            open_way = out.get("blocked_by") or out.get("no_exit")
            out["reason"] = "no_path" if open_way else "no_pc_reachable"
            out["hint"] = (f"{mon.nickname}'s death is recorded; "
                           + ("" if open_way else "no Pokémon Center PC can be reached from here; ")
                           + "it stays in the party and must not be sent out; call bury again at the next PC"
                           + ("" if out.get("steps") else "; nothing was pressed")
                           + (f". The way to a PC: {out.get('hint')}" if open_way else ""))
        if item:
            out["held_item"] = item
            note = (f"{mon.nickname} held {item}: the item went to the graveyard box with it" if out.get("status") == "done"
                    else f"{mon.nickname} holds {item}")
            out["hint"] = f"{note}; {out['hint']}" if out.get("hint") else note
        return out

    def bench(self, slot: int, box=None, graveyard="last", confirm: bool = False) -> dict:
        """Deposit the party Pokémon in ``slot`` into a non-graveyard box: ``box``, else the first with room."""
        goal = {"type": "bench", "slot": slot, "box": box}
        s = self._state()
        try:
            st = self._read_pc()
            g = self._graveyard(st, graveyard)
        except Exception as e:  # noqa: BLE001
            return goal_result("failed", goal, "not_discovered", 0, s, f"the PC cannot be read: {e}")
        if box is None:
            pick = next((b["index"] for b in st["boxes"] if b["index"] != g and self._free_slot(st, b["index"]) is not None), None)
            if pick is None:
                return goal_result("failed", goal, "box_full", 0, s, "every box but the graveyard is full")
            box = pick + 1
        elif box_index(st, box) == g:
            return goal_result("failed", goal, "graveyard_box", 0, s, "the graveyard box takes the dead only (use bury)")
        out = self.pc_deposit(slot, box, why="bench", confirm=confirm)
        out["goal"] = goal
        return out

    def unbench(self, box, box_slot: int, confirm: bool = False) -> dict:
        out = self.pc_withdraw(box, box_slot, why="unbench", confirm=confirm)
        out["goal"] = {"type": "unbench", "box": box, "box_slot": box_slot}
        return out
