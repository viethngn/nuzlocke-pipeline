"""Menu driver for the field menus (start menu, party menu, party submenu, field bag).

One function, ``MenuDriver.screen()``, identifies the screen for every tool, from the profile's discovery
evidence (``nuz discover --only field_menus``, D-NNN): callback2, ``sLockFieldControls``, the ``sMenu`` window in
``gWindows`` and ``BagPosition.bagCallback``. Menu entries are selected by their *decoded text*: the menu's
u8 action-id array in RAM indexes a ROM ``{text, func}`` table, and the array is re-read every time (Seaglass
adds FOLLOWER/DEXNAV entries and the party submenu changes per Pokémon). Nothing is indexed by an assumed position.

Every press is followed by a read. A press that does not reach the expected screen or cursor value is retried
once; a second miss raises ``MenuError``. A is pressed only on an entry whose text was matched, or on a party
slot whose cursor value was verified. ``back_to_overworld`` presses only B.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

from pipeline.battle.screen import flat
from pipeline.emu.client import BridgeError, BridgeTimeout, EmuClient, KeyPress
from pipeline.rom.charmap import decode_text
from pipeline.rom.profile import Profile
from pipeline.world.rom_image import ROM_BASE, RomImage

TAP_HOLD, TAP_RELEASE = 4, 20
POLLS = 8
POLL_FRAMES = 15
BACK_PRESSES = 7
ENTRY_SIZE = 8
MAX_TEXT = 40
WINDOW_BYTES = 12
TEXT_BYTES = 0x100
SETTLE_FRAMES = 90


BRIDGE_ERRORS = (BridgeError, BridgeTimeout, OSError)
EWRAM_LO, EWRAM_HI = 0x02000000, 0x02040000
PARTY_INTERNAL = "sPartyMenuInternal"     # static pointer to the heap struct whose actions[] lists the slot submenu
# expansion 1.9.3 party_menu.c sFieldMoves (move ids, FIELD_MOVES_COUNT last): field-move entry k is MENU_FIELD_MOVES + k
FIELD_MOVES = struct.pack("<15H", 15, 148, 249, 70, 57, 19, 291, 127, 100, 91, 290, 208, 135, 230, 14)


class MenuError(Exception):
    def __init__(self, reason: str, hint: str, screen: str | None = None, facts: dict | None = None):
        super().__init__(f"{reason}: {hint}")
        self.reason, self.hint, self.screen, self.facts = reason, hint, screen, facts


def not_ours_hint(reason: str, screen: str, text: str, menu: str) -> str:
    """A reach that met something other than ``menu`` presses nothing on it (B could answer NO to a gift): say what
    is open and what the player calls next."""
    what = ("nobody answered: nothing is open" if screen == "overworld" else
            f"a prompt that is not {menu} is open: answer it with choose (YES is 0)" if reason == "choice_prompt" else
            f"text that is not {menu} is still open: call advance_dialog" if screen == "dialogue" else
            f"an unknown screen ({screen}) is open: look with screenshot")
    return f"{what}; nothing was pressed after the interact" + (f" (text: {text})" if text else "")


START_MENU_HINT = "the start menu is open: press_buttons([\"B\"]) closes it"


def mark_start_menu(st, ex):
    """`st` (marked in place) with screen "start_menu" when the start menu is open (note 344): it locks the field like
    a text box and its list reads as a prompt, so read_state calls it dialogue. Checked only then (a prompt open); an
    unread menu keeps the plain read."""
    if st.mode == "dialogue" and st.prompt_open and not st.screen and not getattr(st, "list_menu", False):
        try:
            if ex.menus.screen() == "start_menu":
                st.screen = "start_menu"
        except Exception:  # noqa: BLE001 - menus not discovered or unreadable: the plain dialogue read stands
            pass
    return st


def party_actions_addr(client, p: Profile) -> int:
    """Address of the party submenu's action ids, read now: *sPartyMenuInternal + layouts.PartyMenuInternal.actions.
    The struct is a heap block that sits elsewhere per map (tides-04 item 95: 0x0201D820 on the field, 0x0201DA9C in
    a Pokémon Center), so the field address sPartySubmenuActions is evidence only and never read."""
    sym, off = p.symbols.get(PARTY_INTERNAL), (p.layouts.get("PartyMenuInternal") or {}).get("actions")
    if sym is None or off is None:
        raise MenuError("not_discovered", f"needs {PARTY_INTERNAL} and layouts.PartyMenuInternal.actions in the "
                        "profile: run `nuz discover <rom> --only field_menus` (nothing was pressed)")
    ptr = struct.unpack("<I", client.read(sym.addr, 4))[0]
    if not EWRAM_LO <= ptr < EWRAM_HI - off - 8:
        raise MenuError("menu_desync", f"{PARTY_INTERNAL} reads 0x{ptr:08X}: no party menu is open")
    return ptr + off


@dataclass
class Snap:
    cb2: int
    lock: int
    menu: dict
    window_open: bool | None
    window_height: int
    bag_callback: int | None


class MenuDriver:
    NEEDS = ("gMain", "sMenu", "sLockFieldControls", "gStartMenuCursor", "gPartyMenuCursor",
             "gPartySubmenuCursor", "sStartMenuActions", PARTY_INTERNAL, "gPlayerPartyCount")

    def __init__(self, client: EmuClient, profile: Profile, rom: RomImage, reader=None):
        self.c, self.p, self.rom = client, profile, rom
        self._reader = reader
        self.presses = 0
        self._rom_data = None
        self._use_bases = None
        self._table_lens: dict[int, int] = {}
        self._field_names: list[str] | None = None
        self._ctx_at: tuple | None = None  # (EWRAM address of the bag's context-menu fields, ROM action table base)

    # -- profile ---------------------------------------------------------------------------
    def check(self) -> None:
        miss = [n for n in self.NEEDS if n not in self.p.symbols]
        miss += [f"mode_signatures.{n}" for n in ("overworld", "party_menu") if n not in self.p.mode_signatures]
        if not self.p.layouts.get("FieldMenus"):
            miss.append("layouts.FieldMenus")
        if "actions" not in (self.p.layouts.get("PartyMenuInternal") or {}):
            miss.append("layouts.PartyMenuInternal.actions")
        if miss:
            raise MenuError("not_discovered", f"needs {', '.join(miss)} in the profile: run "
                            "`nuz discover <rom> --only field_menus` (nothing was pressed)")

    def _addr(self, name: str) -> int:
        return self.p.symbols[name].addr

    # -- reading ---------------------------------------------------------------------------
    def _snap(self) -> Snap:
        s = self.p.symbols
        gw, bp = s.get("gWindows"), s.get("gBagPosition")
        res = self.c.read_many([(self._addr("gMain"), 8), (self._addr("sLockFieldControls"), 1),
                                (self._addr("sMenu"), 12)] + ([(bp.addr, 4)] if bp else []))
        cb2 = struct.unpack_from("<I", res[0], 4)[0]
        raw = res[2]
        menu = {"cursor": raw[2], "min": raw[3], "max": raw[4], "window": raw[5]}
        win, height = None, 0
        if gw is not None and menu["window"] < 32:
            ent = self.c.read(gw.addr + menu["window"] * WINDOW_BYTES, 5)
            win, height = ent[0] != 0xFF, ent[4]
        cb = struct.unpack("<I", res[3])[0] if bp else None
        return Snap(cb2, res[1][0], menu, win, height, cb)

    def _entry_text_ptr(self, base: int, idx: int) -> int | None:
        """table[idx]'s text pointer when the entry has the shape of a {ROM text ptr, Thumb func} entry, else None."""
        try:
            tp, fp = struct.unpack("<II", self.rom.bytes_at(base + idx * ENTRY_SIZE, ENTRY_SIZE))
        except Exception:  # noqa: BLE001 - outside the ROM
            return None
        return tp if 0x08000000 <= tp < 0x0A000000 and 0x08000000 <= fp < 0x0A000000 and fp & 1 else None

    def text_at(self, base: int, idx: int) -> str | None:
        """Decoded text of table[idx] at ROM ``base`` (a {ROM text ptr, Thumb func} entry), or None."""
        tp = self._entry_text_ptr(base, idx)
        try:
            return None if tp is None else decode_text(self.rom.bytes_at(tp, MAX_TEXT))
        except Exception:  # noqa: BLE001 - outside the ROM
            return None

    def table_len(self, base: int) -> int:
        """Entries in the {ROM text, Thumb func} table at ``base``: the first index without that shape (cached)."""
        if base not in self._table_lens:
            n = 0
            while n < 256 and self._entry_text_ptr(base, n) is not None:   # action ids are u8
                n += 1
            self._table_lens[base] = n
        return self._table_lens[base]

    def entries(self, kind: str, count: int | None = None) -> list[str]:
        """The open menu's entry texts, read now: ``start`` or ``party_submenu``."""
        tbl = {"start": "start_menu_items_table", "party_submenu": "party_submenu_items_table"}[kind]
        fm = self.p.layouts["FieldMenus"]
        n = count if count is not None else (lambda m: m["max"] - m["min"] + 1)(self._snap().menu)
        if not 1 <= n <= 12 or tbl not in fm:
            raise MenuError("menu_desync", f"{kind} menu entry count {n} is not plausible")
        ids = self.c.read(self._actions_addr(kind), n)
        # expansion draws a field move's label (id MENU_FIELD_MOVES + move) from the move name, past the table's end
        end = self.table_len(fm[tbl]) if kind == "party_submenu" else 256
        texts = [self._field_move(i - end) if i >= end else self.text_at(fm[tbl], i) for i in ids]
        if None in texts:
            raise MenuError("menu_desync", f"{kind} menu action ids {list(ids)} do not index the ROM table")
        return texts

    def _field_move(self, k: int) -> str:
        # the move sFieldMoves[k] names when the ROM holds that table once, unchanged (found by content), or, from
        # expansion 1.15.2 on, gFieldMoveInfo[k]; else unnamed
        if self._field_names is None:
            self._field_names = []
            if self._rom_data is None:
                self._rom_data = self.rom.bytes_at(ROM_BASE, len(self.rom))
            at = self._rom_data.find(FIELD_MOVES)
            from pipeline.rom.tables import RomTables
            try:
                t = RomTables(self.rom, self.p)
                if at >= 0 and at % 2 == 0 and self._rom_data.find(FIELD_MOVES, at + 1) < 0:
                    ids = struct.unpack_from("<14H", FIELD_MOVES)
                else:
                    from pipeline.rom.field_moves import field_move_table
                    ids = [m for _, m in field_move_table(self.rom, t)[1]]
                    # Cut is entry 0 (FIELD_MOVE_CUT); a run starting otherwise took in a look-alike: every k shifted
                    if ids and (ids[0] != t.move_id("Cut") or len(ids) < t._L["field_move_info"]["count"]):
                        ids = []
                self._field_names = [t.move(m).name for m in ids]
            except Exception:  # noqa: BLE001 - no move table in the profile: the entries stay unnamed
                pass
        return self._field_names[k] if k < len(self._field_names) else "<field move>"

    def _actions_addr(self, kind: str) -> int:
        return self._addr("sStartMenuActions") if kind == "start" else party_actions_addr(self.c, self.p)

    def screen(self) -> str:
        """overworld | dialogue | start_menu | party_menu | party_submenu | field_bag | bag | other."""
        sn = self._snap()
        sig = self.p.mode_signatures
        over, party, bag = sig.get("overworld"), sig.get("party_menu"), sig.get("field_bag") or sig.get("bag")
        fm = self.p.layouts.get("FieldMenus") or {}
        if sn.cb2 == over:
            if sn.lock == 0:
                return "overworld"
            # sStartMenuActions is static and never cleared: a field multichoice's first n ids read as POKéMON/BAG too,
            # so the whole list must end with the start menu's last entry as discovery recorded it (none: not the menu)
            last = (fm.get("start_menu_entries") or [None])[-1]
            # a script's list as long as the start menu passes that too: its window is 2 tiles an entry, the menu's 2 more
            n = sn.menu["max"] - sn.menu["min"] + 1
            script_list = 0 < sn.window_height <= 2 * n
            if sn.window_open and not script_list and last is not None and self._lists_as(sn, "start", ("POKéMON", "BAG", last), last=True):
                return "start_menu"
            return "dialogue"
        if sn.cb2 == party:
            # sMenu.windowId names the message window in the party screen (height 2 tiles) and the list window
            # while a submenu is open (2 tiles per entry); the window stays "open" either way
            n = sn.menu["max"] - sn.menu["min"] + 1
            if sn.window_open and sn.window_height == 2 * n and self._lists_as(sn, "party_submenu", ("CANCEL",), last=True):
                return "party_submenu"
            return "party_menu"
        if sn.cb2 in {sig.get("bag"), bag}:
            fb = fm.get("field_bag_callback")
            return "field_bag" if fb is not None and sn.bag_callback == fb else "bag"
        return "other"

    def facts(self) -> dict:
        """What screen() read, raw, for a failure's result and the event log: its verdict, callback2, the field lock,
        the sMenu bytes, its window, and the open list's decoded entries (action ids when they do not decode)."""
        sn = self._snap()
        out = {"screen": self.screen(), "cb2": hex(sn.cb2), "lock": sn.lock, "sMenu": sn.menu,
               "window_open": sn.window_open, "window_height": sn.window_height}
        kind = {self.p.mode_signatures.get("overworld"): "start",
                self.p.mode_signatures.get("party_menu"): "party_submenu"}.get(sn.cb2)
        if kind and sn.window_open:
            n = sn.menu["max"] - sn.menu["min"] + 1
            try:
                try:
                    out["entries"] = self.entries(kind, n)
                except MenuError:
                    out["ids"] = list(self.c.read(self._actions_addr(kind), n)) if 1 <= n <= 12 else []
            except (KeyError, MenuError):   # a profile without the field-menu symbols or tables: the rest still stands
                pass
        return out

    def _lists_as(self, sn: Snap, kind: str, need: tuple[str, ...], last: bool = False) -> bool:
        try:
            texts = self.entries(kind, sn.menu["max"] - sn.menu["min"] + 1)
        except MenuError:
            return False
        return all(n in texts for n in need) and (not last or texts[-1] == need[-1])

    # -- pressing --------------------------------------------------------------------------
    def tap(self, key: str, frames: int = 30) -> None:
        self.presses += 1
        self.c.press([KeyPress(keys=(key,), hold=TAP_HOLD, release=TAP_RELEASE)])
        self.c.advance(frames)

    def wait(self, pred, polls: int = POLLS) -> bool:
        for i in range(polls):
            if pred():
                return True
            if i + 1 < polls:
                self.c.advance(POLL_FRAMES)
        return False

    def tap_until(self, key: str, pred, frames: int) -> None:
        """``tap``, but the wait after the press ends as soon as ``pred`` reads true (at least ``frames`` when it never
        does, so a press is not called dropped, and pressed again, any sooner than after ``tap``)."""
        self.tap(key, 0)
        self.wait(pred, -(-frames // POLL_FRAMES) + 1)

    def press_once(self, key: str, pred, frames: int = 0, polls: int = POLLS) -> bool:
        """Press ``key`` until ``pred`` reads true; pressed once more only after the whole wait (a dropped press). The first
        press may only have been late: its effect ends the second wait while the second press is still under way, so the time
        between the two passes before ``pred`` is read again. True: it holds, and no press of this call is still to land."""
        self.tap(key, frames)
        if self.wait(pred, polls):
            return True
        self.tap(key, frames)
        if not self.wait(pred, polls):
            return False
        self.c.advance(TAP_HOLD + TAP_RELEASE + frames + (polls - 1) * POLL_FRAMES)
        return pred()

    def press_expect(self, key: str, pred, what: str, *, retry: bool = True) -> None:
        """Press ``key`` and wait for ``pred``; one retry if it was not reached (``press_once``)."""
        if retry:
            if self.press_once(key, pred, 30):
                return
        else:
            self.tap(key)
            if self.wait(pred):
                return
        f = self.facts()
        seen = f"read {f['screen']} (sMenu {f['sMenu']}, window open={f['window_open']} height={f['window_height']}" + (
            f", entries {f['entries']})" if "entries" in f else f", ids {f['ids']})" if "ids" in f else ")")
        raise MenuError("menu_desync", f"{what}: pressed {key} {2 if retry else 1}x and the expected state never showed; "
                        f"{seen}", f["screen"], f)

    def move_cursor(self, sym: str | int | list[int], target: int, what: str) -> None:
        """Down/Up until the u8 at ``sym`` (a symbol, an address, or a list of candidate addresses) is ``target``; every
        press must change it (retry once). With candidates, those that do not read the row a press wanted are dropped
        from the list after it (a byte that stopped tracking the cursor), unless none reads it."""
        addrs = sym if isinstance(sym, list) else [self._addr(sym) if isinstance(sym, str) else sym]
        cur = self.c.read(addrs[0], 1)[0]
        for _ in range(16):
            if cur == target:
                return
            key = "Down" if cur < target else "Up"
            before = cur
            want = cur + 1 if key == "Down" else cur - 1

            def read() -> int:
                got = [(a, self.c.read(a, 1)[0]) for a in addrs]
                addrs[:] = [a for a, v in got if v == want] or addrs
                return dict(got)[addrs[0]]
            moved = self.press_once(key, lambda: read() != before, 20)
            cur = read()
            if not moved:
                raise MenuError("menu_desync", f"{what}: cursor stuck at {cur} on {key}", self.screen())
        raise MenuError("menu_desync", f"{what}: cursor never reached {target} (at {cur})", self.screen())

    # -- navigation ------------------------------------------------------------------------
    def open_start(self) -> None:
        s = self.screen()
        if s != "overworld":
            raise MenuError("not_in_overworld", f"screen is {s}; nothing pressed", s)
        self.press_expect("Start", lambda: self.screen() == "start_menu", "open the start menu")

    def select_text(self, kind: str, text: str, then, what: str) -> None:
        """Cursor onto the entry whose text is ``text`` (read now), verify, press A, wait for ``then``."""
        texts = self.entries(kind)
        if texts.count(text) != 1:
            raise MenuError("entry_not_found", f"{kind} menu has {texts}: no single {text!r} entry")
        sym = {"start": "gStartMenuCursor", "party_submenu": "gPartySubmenuCursor"}[kind]
        self.move_cursor(sym, texts.index(text), f"{kind} menu -> {text}")
        if self.c.read(self._addr(sym), 1)[0] != texts.index(text):
            raise MenuError("menu_desync", f"{what}: cursor not on {text}")
        self.press_expect("A", then, what, retry=False)

    def open_party(self) -> None:
        self.open_start()
        self.select_text("start", "POKéMON", lambda: self.screen() == "party_menu", "open the party menu")
        self.c.advance(SETTLE_FRAMES)            # callback2 changes before the screen takes input

    def party_count(self) -> int:
        return self.c.read(self._addr("gPlayerPartyCount"), 1)[0]

    def party_cursor_to(self, idx: int, second: bool = False) -> None:
        """Move the party cursor to slot ``idx``. While SWITCH waits for its target the moving cursor is the byte
        after gPartyMenuCursor (slotId2, seen live: slotId keeps the slot being moved); ``second`` selects it."""
        n = self.party_count()
        if not 0 <= idx < n:
            raise MenuError("bad_slot", f"party slot {idx} (counted from 0) of 0..{n - 1}")
        addr = self._addr("gPartyMenuCursor") + (1 if second else 0)
        cur = self.c.read(addr, 1)[0]
        for _ in range(n + 3):
            if cur == idx:
                return
            before = cur                   # Down walks slots, CANCEL, then wraps to slot 1
            moved = self.press_once("Down", lambda: self.c.read(addr, 1)[0] != before)
            cur = self.c.read(addr, 1)[0]
            if not moved:
                raise MenuError("menu_desync", f"party cursor stuck at {cur}", self.screen())
        raise MenuError("menu_desync", f"party cursor never reached slot {idx} (counted from 0; at {cur})", self.screen())

    def open_submenu(self, idx: int) -> None:
        """From the party menu: cursor on slot ``idx`` (verified), A, wait for the submenu."""
        self.party_cursor_to(idx)
        self.press_expect("A", lambda: self.screen() == "party_submenu", "open the slot's submenu", retry=False)

    def yes_no(self) -> bool:
        """A YES/NO box is open: the sMenu window is up, two entries, 4 tiles high."""
        sn = self._snap()
        return bool(sn.window_open and sn.menu["max"] - sn.menu["min"] == 1 and sn.window_height == 4)

    def sel_cursor(self) -> int:
        return self.c.read(self._addr("sMenu") + 2, 1)[0]

    BACK_LIMIT, BACK_FRAMES = BACK_PRESSES, 60      # B presses at most, frames after each

    def back_screen(self) -> str:
        """The screen name back_to_overworld reads ("overworld", "other" or a screen B closes)."""
        return self.screen()

    def close_start(self) -> None:
        """B on the start menu: it closes straight to the overworld, which reads at once. (What B opens from the other
        screens still fades in after it reads, so those presses keep the fixed wait.)"""
        self.tap_until("B", lambda: self.back_screen() == "overworld", self.BACK_FRAMES)

    def back_to_overworld(self) -> bool:
        """B (only B) until the overworld is unlocked and stable. B is never pressed on a screen this driver does
        not know (an evolution scene, say: B there cancels it); the loop waits for it to end instead."""
        waited = 0
        for i in range(self.BACK_LIMIT + 1 + 40):
            self.c.advance(30)
            sc = self.back_screen()
            if sc == "overworld":
                self.c.advance(30)
                if self.back_screen() == "overworld":
                    return True
            elif sc == "other":
                waited += 1
                if waited > 40:
                    return False
            elif i < self.BACK_LIMIT:
                self.close_start() if sc == "start_menu" else self.tap("B", self.BACK_FRAMES)
            else:
                return False
        return False

    def after_bridge_error(self, e: Exception, pressed: bool, state_fn, held: str = "",
                           back=None) -> tuple[object | None, str]:
        """A bridge error (timeout, dropped socket) stopped a goal mid-menu. When the bridge answers again, back out
        with B (only B, as after a menu error; ``back`` in place of back_to_overworld, None when it pressed nothing) and
        read the state. Returns (state or None, a hint that says what
        state the game may be in)."""
        what = f"the emulator bridge failed mid-goal ({type(e).__name__}: {e})"
        try:
            self.c.ping()
            closed = (back or self.back_to_overworld)() if pressed else None
            st = state_fn()
        except BRIDGE_ERRORS:
            return None, (f"{what} and still does not answer: nothing more was pressed. The game may still be on a menu "
                          f"or box screen{held}. Check get_state once the emulator answers, then close it with B.")
        if closed is None:
            return st, f"{what}; no B was pressed to back out: a screen may still be open{held}. Check get_state before going on."
        if closed:
            return st, f"{what}; backed out to the overworld with B{held}. Check get_state before going on."
        return st, (f"{what}; could not close the screen with B: it may still be open{held}. Check get_state, "
                    "then close it by hand.")

    # -- bag context menu ------------------------------------------------------------------
    def _ctx_text(self, base: int, k: int) -> str | None:
        """entry_text, plus "" for ACTION_DUMMY ({gText_EmptyString2, NULL}): the blank cell of a 2 x 2 item menu."""
        from pipeline.rom.discover.field_menus import entry_text
        t = entry_text(self._rom_data, base, k)
        o = base - ROM_BASE + k * ENTRY_SIZE
        if t is None and 0 <= o <= len(self._rom_data) - ENTRY_SIZE:
            tp, fp = struct.unpack_from("<II", self._rom_data, o)
            if fp == 0 and ROM_BASE <= tp < ROM_BASE + len(self._rom_data) and self._rom_data[tp - ROM_BASE] == 0xFF:
                return ""
        return t

    def _ctx_ids(self, a: int, raw: bytes, n: int) -> bytes | None:
        """The ``n`` action ids the BagMenu fields at EWRAM ``a`` point at (see _ctx_readings), or None."""
        ptr = struct.unpack_from("<I", raw)[0]
        if raw[8] != n:
            return None
        if ptr == a + 4 and n <= 4:
            return raw[4:4 + n]
        if ROM_BASE <= ptr < ROM_BASE + len(self._rom_data) - n:
            return self._rom_data[ptr - ROM_BASE:ptr - ROM_BASE + n]
        return None

    def _ctx_readings(self, a: int, raw: bytes, n: int, bases) -> list[tuple[int, list[str]]]:
        """(table base, texts) for the BagMenu fields at EWRAM ``a`` (``raw``: its 9 bytes): ``const u8
        *contextMenuItemsPtr; u8 contextMenuItemsBuffer[4]; u8 contextMenuNumItems`` (item_menu.c OpenContextMenu).
        The pointer is that buffer (Items, Key Items: copied and patched there) or a const ROM list the code names by a
        literal (TM/HM, Poké Balls, Berries). Every list ends with CANCEL; a blank cell reads "" and its other texts
        are distinct."""
        from pipeline.rom.discover.field_menus import MAX_INDEX, _literal_refs
        ptr = struct.unpack_from("<I", raw)[0]
        data = self._rom_data
        ids = self._ctx_ids(a, raw, n)
        if ids is None or max(ids) >= MAX_INDEX or len(set(ids)) != n:
            return []
        out = []
        for base in bases:
            texts = [self._ctx_text(base, k) for k in ids]
            named = [t for t in texts if t]
            if None not in texts and texts[-1] == "CANCEL" and len(set(named)) == len(named):
                out.append((base, texts))
        if out and ptr != a + 4 and not _literal_refs(data, ptr):
            return []
        return out

    def context_entries(self) -> list[str]:
        """Texts of the open bag item menu, in grid order ("" for a blank cell): e.g. Items [USE, GIVE, TOSS, CANCEL],
        TM/HM [USE, GIVE, "", CANCEL], read through the bag's own pointer to its action ids (found once by a scan of
        EWRAM, then re-read at that address)."""
        from pipeline.rom.discover.core import snapshot
        from pipeline.rom.discover.field_menus import referenced_table_bases
        sn = self._snap()
        n = sn.menu["max"] - sn.menu["min"] + 1
        if not sn.window_open or not 1 <= n <= 8:
            raise MenuError("menu_desync", f"no item menu is open (sMenu count {n})", self.screen())
        if self._rom_data is None:
            self._rom_data = self.rom.bytes_at(ROM_BASE, len(self.rom))
        if self._use_bases is None:
            self._use_bases = referenced_table_bases(self._rom_data, "USE")       # ROM-side: fixed for the session
        if self._ctx_at is not None:      # the fields seen last time, re-read: still a valid list -> this menu
            a, base = self._ctx_at
            got = self._ctx_readings(a, self.c.read(a, 9), n, [base])
            if got:
                return got[0][1]
        ew = snapshot(self.c, ((EWRAM_LO, 0x40000),))[EWRAM_LO]
        found = [(EWRAM_LO + i, base, texts) for i in range(0, len(ew) - 9, 4) if ew[i + 8] == n
                 for base, texts in self._ctx_readings(EWRAM_LO + i, ew[i:i + 9], n, self._use_bases)]
        if len({tuple(t) for _, _, t in found}) != 1:
            f = self.facts()
            f["candidates"] = [t for _, _, t in found]
            raise MenuError("menu_desync", f"item menu: {len(found)} candidate action lists for {n} entries "
                            f"{f['candidates']}; read {f['screen']} (sMenu {f['sMenu']}, window open={f['window_open']} "
                            f"height={f['window_height']})", f["screen"], f)
        self._ctx_at = found[0][:2]
        return found[0][2]

    def ctx_alias(self, want: str) -> str:
        """``want`` when the open item menu has it; else its one entry that runs the function an entry reading ``want``
        runs in the same ROM action table, under another text: on a bike being ridden 1.9.3 item_menu.c
        (LoadContextMenu) puts ACTION_WALK in USE's cell, and sItemMenuActions gives WALK USE's function
        (ItemMenu_UseOutOfBattle). ``want`` again when there is no single such entry (ctx_select then says so)."""
        from pipeline.rom.discover.field_menus import MAX_INDEX
        texts = self.context_entries()
        if want in texts:
            return want
        a, base = self._ctx_at
        ids = self._ctx_ids(a, self.c.read(a, 9), len(texts))

        def func(k):
            o = base - ROM_BASE + k * ENTRY_SIZE + 4
            return struct.unpack_from("<I", self._rom_data, o)[0] if 0 <= o <= len(self._rom_data) - 4 else None
        runs = {func(k) for k in range(MAX_INDEX) if self._ctx_text(base, k) == want}
        hits = [t for k, t in zip(ids or (), texts) if t and func(k) in runs]
        return hits[0] if len(hits) == 1 else want

    def ctx_select(self, want: str, what: str) -> int:
        """Cursor of the open item menu onto its one entry reading ``want``, moved as the game moves it (item_menu.c
        Task_ItemContext_MultipleRows: a 2-column grid, Up/Down by a row, Left/Right within a row, never into a blank
        cell; a 1-2 entry menu is one column), every press read back from sMenu.cursor. Returns the entry's index;
        the caller presses A."""
        texts = self.context_entries()
        if not want or texts.count(want) != 1:
            raise MenuError("entry_not_found", f"{what}: the item menu has {texts}: no single {want!r} entry; nothing chosen")
        n, target = len(texts), texts.index(want)

        def steps(p):
            if n <= 2:
                return {"Up": p - 1, "Down": p + 1}
            return {"Up": p - 2, "Down": p + 2 if p < n - 2 else -1,
                    "Left": p - 1 if p & 1 else -1, "Right": p + 1 if not p & 1 else -1}
        cur = self.sel_cursor()
        prev, queue = {cur: None}, [cur]
        for p in queue:                                   # breadth-first over the cells the game lets the cursor enter
            for key, q in steps(p).items():
                if 0 <= q < n and texts[q] and q not in prev:
                    prev[q] = (p, key)
                    queue.append(q)
        if target not in prev:
            raise MenuError("menu_desync", f"{what}: {want} cannot be reached from cursor {cur} in {texts}", self.screen())
        path, q = [], target
        while prev[q] is not None:
            p, key = prev[q]
            path.append((key, q))
            q = p
        for key, q in reversed(path):
            self.press_expect(key, lambda q=q: self.sel_cursor() == q, f"{what}: {key} to {texts[q] or 'a blank cell'}")
        if self.sel_cursor() != target or self.context_entries()[target] != want:
            raise MenuError("menu_desync", f"{what}: the cursor is not on {want}", self.screen())
        return target

    # -- bag -------------------------------------------------------------------------------
    def bag_pos(self, pocket: int) -> tuple[int, int, int]:
        """(pocket byte, scroll + cursor in ``pocket``, position count source) from gBagPosition."""
        bp = self.p.symbols.get("gBagPosition")
        pk = self.p.symbols.get("gBagPosition.pocket")
        if bp is None or pk is None:
            raise MenuError("not_discovered", "needs gBagPosition and gBagPosition.pocket (run battle_bag)")
        n = (bp.size - 8) // 4
        raw = self.c.read(bp.addr, bp.size)
        cur = struct.unpack_from("<H", raw, 8 + 2 * pocket)[0]
        scroll = struct.unpack_from("<H", raw, 8 + 2 * n + 2 * pocket)[0]
        return raw[pk.addr - bp.addr], scroll + cur, n

    def bag_to(self, pocket: int, index: int, what: str) -> None:
        """Right/Left to ``pocket`` then Down/Up to item ``index`` of it (scroll + cursor), verified each press."""
        pk = self.p.symbols["gBagPosition.pocket"].addr
        cur, _, n = self.bag_pos(pocket)
        for _ in range(n + 1):
            cur = self.c.read(pk, 1)[0]
            if cur == pocket:
                break
            if not self.press_once("Right", lambda: self.c.read(pk, 1)[0] != cur, 30):
                raise MenuError("menu_desync", f"{what}: pocket stuck at {cur}", self.screen())
        if self.c.read(pk, 1)[0] != pocket:
            raise MenuError("menu_desync", f"{what}: pocket never reached {pocket}", self.screen())
        for _ in range(abs(index - self.bag_pos(pocket)[1]) + 4):      # pockets run to 80+ slots: bound by distance
            _, pos, _ = self.bag_pos(pocket)
            if pos == index:
                return
            key = "Down" if pos < index else "Up"
            if not self.press_once(key, lambda: self.bag_pos(pocket)[1] != pos):
                raise MenuError("menu_desync", f"{what}: bag cursor stuck at {pos}", self.screen())
        raise MenuError("menu_desync", f"{what}: bag cursor never reached item {index}", self.screen())

    def bag_to_item(self, pocket: int, rows, iid: int, what: str) -> None:
        """``bag_to`` item ``iid`` with the bag screen open. Opening it sorts the TM/HM and Berries pockets by id and
        compacts the others in place in the save block (item_menu.c UpdatePocketItemList), so ``rows()`` re-reads the
        pocket now; then the row at scroll + cursor must be ``iid`` before the caller presses A."""
        def read() -> list:
            r = rows()
            return r if isinstance(r, list) else []
        index = next((i for i, r in enumerate(read()) if r["id"] == iid), None)
        if index is None:
            raise MenuError("menu_desync", f"{what}: item {iid} is not in the open bag's pocket; nothing chosen", self.screen())
        self.bag_to(pocket, index, what)
        r, pos = read(), self.bag_pos(pocket)[1]
        if pos >= len(r) or r[pos]["id"] != iid:
            got = r[pos].get("name") if pos < len(r) else None
            raise MenuError("menu_desync", f"{what}: the cursor is on {got!r}, not item {iid}; nothing chosen", self.screen())

    # -- text ------------------------------------------------------------------------------
    def message(self) -> str:
        """The on-screen message (gStringVar4), flattened and lowercased; '' when the profile has none."""
        sym = self.p.symbols.get("gStringVar4")
        if sym is None or not sym.evidence:
            return ""
        return flat(decode_text(self.c.read(sym.addr, TEXT_BYTES)))
