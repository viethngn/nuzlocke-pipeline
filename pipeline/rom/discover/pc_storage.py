"""``pc_storage`` discovery: the PC's storage screens. Self-driving: the player stands in front of a Pokémon Center
PC (facing it) with two to five Pokémon in the party; no questions.

Presses A only where the screen was identified first: on the PC (the message and the player's-PC menu are
checked), on the first PC menu entry (its ROM text is the storage PC's), on the DEPOSIT / WITHDRAW entries of the
storage main menu (the ROM table's entry texts, cursor verified), on party slot 1 in deposit mode and on STORE
(the entry list decoded from RAM). Everything else is B. It never selects RELEASE, MARK, SUMMARY or MOVE ITEMS, and
a Pokémon is never deposited (the box chooser is left with B).

What it finds, each from what the screen did (D-068 style: press, one byte +1, restore):
- ``mode_signatures.pc_storage``: callback2 of the box screen (shared by DEPOSIT, WITHDRAW and MOVE POKéMON).
- ``sBoxCursorArea`` / ``sBoxCursorPosition``: two adjacent bytes. Position follows Right/Left by 1 and Down/Up by 6
  in the box; the area byte is 0 in the box, 2 on the box title (Up from the first row) and 1 on the party list.
- the displayed box: byte 0 of the storage struct (``gPokemonStoragePtr``) follows the title arrows.
- ``sStorage.menuItems``: the open Pokémon menu (STORE/WITHDRAW/MOVE/PLACE, SUMMARY, MARK, RELEASE, CANCEL) is an
  array of 8-byte {ROM text pointer, text id, ...}; found by structure (n entries whose pointers decode to menu words
  and end with CANCEL), n from ``sMenu``. Menu text is read from it, never indexed by position.
- ``sChooseBoxMenu.curBox``: the "Deposit in which BOX?" chooser's box index, which follows Right/Left.
- ``sStorage``: the static pointer to the heap block that holds both, with their offsets in ``layouts.PCStorage``
  (``menu_items``, ``chooser_box``): the block sits elsewhere when other blocks live below it, so the tools read pointer +
  offset; without it they have only the two addresses above.
- the ROM tables: the PC menu's name list (SOMEONE'S PC / LANETTE'S PC ... LOG OFF) and the storage main menu's
  {text, description} table (the same five entries; the order differs: expansion MOVE, DEPOSIT, WITHDRAW; vanilla
  WITHDRAW, DEPOSIT, MOVE; found by which order the ROM table has).
The two heap addresses are verified again by the tools on every use (the entry list must decode to menu words).
"""
from __future__ import annotations

import struct

from pipeline.emu.client import EmuClient, KeyPress
from pipeline.rom.charmap import decode_text
from pipeline.rom.discover.core import EWRAM, EWRAM_IWRAM, ROM_RANGE, Found, snapshot
from pipeline.rom.discover.naming_screen import heap_headers
from pipeline.rom.symbols import pret_tiebreak
from pipeline.world.rom_image import ROM_BASE, RomImage

PRODUCES = ("mode:pc_storage", "symbol:sBoxCursorArea", "symbol:sBoxCursorPosition", "symbol:sStorage.menuItems",
            "symbol:sChooseBoxMenu.curBox", "symbol:sStorage", "layout:PCStorage")
NEEDS = ("gMain", "sMenu", "gWindows", "sLockFieldControls", "gStringVar4", "gPokemonStoragePtr", "gPlayerPartyCount")
WINDOW_BYTES = 12
UI_WAIT = 70
STABLE_WAIT = 90
CYCLES = 3
MAIN_MENUS = (("MOVE POKéMON", "DEPOSIT POKéMON", "WITHDRAW POKéMON", "MOVE ITEMS", "SEE YA!"),     # expansion
              ("WITHDRAW POKéMON", "DEPOSIT POKéMON", "MOVE POKéMON", "MOVE ITEMS", "SEE YA!"))     # vanilla pokeemerald
MAIN_MENU = MAIN_MENUS[0]       # the length; the order is whichever ROM table is found (lay["main_menu"])
MENU_ENTRY = 8                  # {const u8 *text; u8 id; ...}
MAX_MENU = 8
MAX_TEXT = 40
BACK_PRESSES = 10
STEP = {1: (0, 1), 2: (0, -1), 3: (-1, 0), 4: (1, 0)}   # facing (gObjectEvents +0x18 low nibble) -> faced tile
FACE_NEEDS = ("gSaveBlock1Ptr", "sb1.pos", "sb1.location", "gObjectEvents")


def faced_place(c: EmuClient, out: Found, places: list | None, kind: str) -> str | None:
    """None when the player faces a ``kind`` place of extracted/places.json ("pc": an MB_PC tile; "mart": the clerk
    object, by local id, standing on the faced tile or, over a counter, one tile further); otherwise why not. Read from RAM before any A."""
    from pipeline.state.reader import MAP_OFFSET, OBJ_COUNT, OBJ_SIZE
    miss = [n for n in FACE_NEEDS if n not in out.symbols] + ([] if places else ["extracted/places.json (nuz extract)"])
    if miss:
        return f"needs {', '.join(miss)} to check what the player faces"
    s = out.symbols
    sb1 = struct.unpack("<I", c.read(s["gSaveBlock1Ptr"].addr, 4))[0]
    x, y = struct.unpack("<HH", c.read(sb1 + s["sb1.pos"].addr, 4))
    g, n = c.read(sb1 + s["sb1.location"].addr, 2)
    raw = c.read(s["gObjectEvents"].addr, OBJ_SIZE * OBJ_COUNT)
    facing, live = None, {}
    for i in range(OBJ_COUNT):
        o = raw[i * OBJ_SIZE:(i + 1) * OBJ_SIZE]
        flags = struct.unpack_from("<I", o, 0)[0]
        if not flags & 1:
            continue
        if flags & (1 << 16):
            facing = STEP.get(struct.unpack_from("<H", o, 0x18)[0] & 0x0F)
        else:
            cx, cy = struct.unpack_from("<hh", o, 0x10)
            live[(cx - MAP_OFFSET, cy - MAP_OFFSET)] = o[0x08]
    if facing is None:
        return "the player object or its facing was not found"
    fx, fy, here = x + facing[0], y + facing[1], f"{g}.{n}"
    for p in places:
        if p.get("kind") != kind or p.get("map") != here:
            continue
        if kind == "pc" and (p["tile"]["x"], p["tile"]["y"]) == (fx, fy):
            return None
        if kind == "mart" and live.get((fx, fy)) == p["object"]["local_id"]:
            return None
        # pret GetInteractedObjectEventId: over a counter tile, A talks to the object one tile further (vanilla Oldale
        # clerk). shortcut: the faced tile's MB_COUNTER is not read here (no World in discovery), so the 2-tile clerk is
        # accepted when the faced tile holds no object; read world.behavior(fx, fy) == B.MB_COUNTER if this over-accepts.
        far = (fx + facing[0], fy + facing[1])
        if kind == "mart" and (fx, fy) not in live and live.get(far) == p["object"]["local_id"]:
            return None
    return f"the faced tile ({fx}, {fy}) on map {here} is not a {kind} of places.json"


# -- ROM: text tables (pure) -------------------------------------------------------------------------
def rom_text(data: bytes, addr: int) -> str | None:
    """The ROM string at ``addr`` (to its 0xFF terminator), or None outside the ROM / not terminated."""
    o = addr - ROM_BASE
    if not ROM_RANGE[0] <= addr < ROM_RANGE[1] or o < 0 or o >= len(data):
        return None
    end = data.find(b"\xff", o, o + MAX_TEXT)
    return None if end == -1 else decode_text(data[o:end + 1])


def pointer_refs(data: bytes, addr: int) -> list[int]:
    """ROM addresses of every 4-aligned u32 equal to ``addr``."""
    pat, out, i = struct.pack("<I", addr), [], 0
    i = data.find(pat)
    while i != -1:
        if i % 4 == 0:
            out.append(ROM_BASE + i)
        i = data.find(pat, i + 1)
    return out


def string_addrs(data: bytes, text: str) -> list[int]:
    from pipeline.rom.discover.field_menus import string_addrs as _sa
    return _sa(data, text)


def find_text_table(data: bytes, texts: tuple[str, ...], stride: int) -> list[int]:
    """Bases of a table of ``stride``-byte entries whose first u32 is a pointer to ``texts[i]`` (entry i)."""
    bases = set()
    for a in string_addrs(data, texts[0]):
        for ref in pointer_refs(data, a):
            bases.add(ref)
    out = []
    for b in sorted(bases):
        got = [rom_text(data, struct.unpack_from("<I", data, b - ROM_BASE + stride * i)[0])
               if b - ROM_BASE + stride * i + 4 <= len(data) else None for i in range(len(texts))]
        if list(texts) == got:
            out.append(b)
    return out


def find_pc_names(data: bytes) -> tuple[int, list[str]] | None:
    """The PC menu's name list: a u32 pointer array that ends at the "LOG OFF" text and starts with the storage PC's
    name (a text ending in "PC"): (base, texts). The first entry is the storage PC (SOMEONE'S / LANETTE'S PC)."""
    for last in string_addrs(data, "LOG OFF"):
        for ref in pointer_refs(data, last):
            for n in (4, 3):
                base = ref - 4 * (n - 1)
                if base < ROM_BASE:
                    continue
                vals = [rom_text(data, struct.unpack_from("<I", data, base - ROM_BASE + 4 * i)[0]) for i in range(n)]
                if None not in vals and vals[0].upper().endswith("PC") and vals[1].upper().endswith("PC"):
                    return base, vals
    return None


# -- RAM: the open Pokémon menu (pure on a snapshot) ---------------------------------------------------
def find_menu_arrays(ewram: bytes, data: bytes, n: int) -> list[tuple[int, list[str], list[int]]]:
    """(address, texts, text ids) of every EWRAM run of ``n`` 8-byte {ROM text pointer, id} entries whose pointers
    decode to non-empty text, with unique text ids, ending with CANCEL."""
    out = []
    if not 2 <= n <= MAX_MENU:
        return out
    for i in range(0, len(ewram) - MENU_ENTRY * n, 4):
        texts, ids, ok = [], [], True
        for k in range(n):
            tp = struct.unpack_from("<I", ewram, i + MENU_ENTRY * k)[0]
            t = rom_text(data, tp) if ROM_RANGE[0] <= tp < ROM_RANGE[1] else None
            if not t or len(t) > 12:
                ok = False
                break
            texts.append(t)
            ids.append(ewram[i + MENU_ENTRY * k + 4])
        if ok and texts[-1] == "CANCEL" and len(set(texts)) == n and len(set(ids)) == n:
            out.append((EWRAM[0] + i, texts, ids))
    return out


# -- RAM: cursors that follow keys (pure) --------------------------------------------------------------
def stable_follow(a0: bytes, a1: bytes, b0: bytes, b1: bytes, c0: bytes, c1: bytes, delta: int) -> set[int]:
    """Offsets whose byte is steady while idle (a0 == a1 == c0 == c1), is steady in the shifted state (b0 == b1) and is
    ``delta`` more there than before: a cursor that followed the key and the key back."""
    return {i for i in range(len(a0))
            if a0[i] == a1[i] == c0[i] == c1[i] and b0[i] == b1[i] and b0[i] == (a0[i] + delta) & 0xFF}


class _Drv:
    """Small reads and presses; every press is followed by a wait and the callers read what changed."""

    def __init__(self, c: EmuClient, out: Found):
        self.c, self.out = c, out
        s = out.symbols
        self.gm, self.lock_a, self.smenu = s["gMain"].addr, s["sLockFieldControls"].addr, s["sMenu"].addr
        self.gw, self.str4 = s["gWindows"].addr, s["gStringVar4"].addr
        self.sto = s["gPokemonStoragePtr"].addr
        self.over = out.mode_signatures["overworld"]
        self.presses: list[str] = []

    def tap(self, key: str, wait: int = UI_WAIT) -> None:
        self.presses.append(key)
        self.c.press([KeyPress(keys=(key,), hold=4, release=20)])
        self.c.advance(wait)

    def cb2(self) -> int:
        return struct.unpack_from("<I", self.c.read(self.gm, 8), 4)[0]

    def lock(self) -> int:
        return self.c.read(self.lock_a, 1)[0]

    def menu(self) -> dict:
        raw = self.c.read(self.smenu, 12)
        return {"cursor": raw[2], "min": raw[3], "max": raw[4], "window": raw[5], "n": raw[4] - raw[3] + 1}

    def window(self, wid: int) -> tuple[bool, int]:
        if wid >= 32:
            return False, 0
        e = self.c.read(self.gw + wid * WINDOW_BYTES, 5)
        return e[0] != 0xFF, e[4]

    def prompt_open(self) -> bool:
        """A vertical menu is open: sMenu's window exists and is two tiles high per entry."""
        m = self.menu()
        ok, h = self.window(m["window"])
        return ok and h == 2 * m["n"]

    def text(self) -> str:
        return decode_text(self.c.read(self.str4, 256))

    def cur_box(self) -> int:
        return self.c.read(struct.unpack("<I", self.c.read(self.sto, 4))[0], 1)[0]

    def in_overworld(self) -> bool:
        return self.cb2() == self.over and self.lock() == 0

    def wait(self, pred, polls: int = 10, frames: int = 20) -> bool:
        for i in range(polls):
            if pred():
                return True
            self.c.advance(frames)
        return pred()

    def snap(self) -> bytes:
        sn = snapshot(self.c, EWRAM_IWRAM)
        return sn[EWRAM[0]] + sn[0x03000000]

    def cycle(self, fwd: str, back: str, delta: int) -> set[int]:
        """Addresses (EWRAM, then IWRAM) that follow ``fwd`` by +delta and ``back`` to the start, over CYCLES presses."""
        cand: set[int] | None = None
        for _ in range(CYCLES):
            self.c.advance(STABLE_WAIT)
            a0 = self.snap()
            self.c.advance(STABLE_WAIT)
            a1 = self.snap()
            self.tap(fwd, STABLE_WAIT)
            b0 = self.snap()
            self.c.advance(STABLE_WAIT)
            b1 = self.snap()
            self.tap(back, STABLE_WAIT)
            c0 = self.snap()
            self.c.advance(STABLE_WAIT)
            c1 = self.snap()
            cur = stable_follow(a0, a1, b0, b1, c0, c1, delta)
            cand = cur if cand is None else cand & cur
        return cand or set()


def _addr(off: int) -> int:
    return EWRAM[0] + off if off < EWRAM[1] else 0x03000000 + off - EWRAM[1]


def step_pc_storage(c: EmuClient, out: Found, rom: RomImage | None, places: list | None = None,
                    profile=None) -> bool:
    missing = [n for n in NEEDS if n not in out.symbols]
    if "overworld" not in out.mode_signatures:
        missing.append("mode_signatures.overworld")
    if rom is None:
        missing.append("a ROM")
    if not (out.layouts.get("Storage")):
        missing.append("layouts.Storage")
    if missing:
        out.pending["pc_storage"] = f"needs {', '.join(missing)} (run the earlier discovery steps); pressed nothing"
        return False
    d = _Drv(c, out)
    if not d.in_overworld():
        out.pending["pc_storage"] = ("not standing in the unlocked overworld (a dialogue, menu or script is open); "
                                     "stand in front of a Pokémon Center PC, facing it; pressed nothing")
        return False
    why = faced_place(c, out, places, "pc")
    if why:
        out.pending["pc_storage"] = f"{why}: stand in front of a Pokémon Center PC, facing it; pressed nothing"
        return False
    if not 2 <= c.read(out.symbols["gPlayerPartyCount"].addr, 1)[0] <= 5:
        out.pending["pc_storage"] = ("needs two to five Pokémon in the party (the last one cannot be deposited, and the "
                                     "game does not open WITHDRAW with a full party); pressed nothing")
        return False
    out.pending.pop("pc_storage", None)
    data = rom.bytes_at(ROM_BASE, len(rom))
    notes: dict = {}
    try:
        ok = _drive(c, out, d, data, notes, profile)
    finally:
        back = _back_out(d)
    if not back:
        out.pending["pc_storage.exit"] = (f"B x{BACK_PRESSES} did not return to the unlocked overworld; "
                                          "left as is: close the PC by hand")
        ok = False
    else:
        out.pending.pop("pc_storage.exit", None)
    lay = out.layouts.setdefault("PCStorage", {})
    lay["evidence"] = notes
    return ok


def _back_out(d: _Drv) -> bool:
    """B (only B) until the overworld is unlocked: every PC screen takes B as cancel (a held Pokémon goes back)."""
    for _ in range(BACK_PRESSES):
        d.c.advance(30)
        if d.in_overworld():
            d.c.advance(30)
            if d.in_overworld():
                return True
        else:
            d.tap("B", 90)
    return d.in_overworld()


def _select(d: _Drv, entries: list[str], text: str, what: str) -> bool:
    """Cursor onto the entry whose text is ``text`` (read from the ROM table, once), verify, press A."""
    if entries.count(text) != 1:
        return False
    want = entries.index(text)
    for _ in range(len(entries) + 1):
        cur = d.menu()["cursor"]
        if cur == want:
            break
        before = cur
        d.tap("Down" if cur < want else "Up", 40)
        if d.menu()["cursor"] == before:
            d.tap("Down" if cur < want else "Up", 40)
            if d.menu()["cursor"] == before:
                return False
    if d.menu()["cursor"] != want:
        return False
    d.tap("A", 60)
    return True


def _drive(c: EmuClient, out: Found, d: _Drv, data: bytes, notes: dict, profile=None) -> bool:
    lay: dict = out.layouts.setdefault("PCStorage", {})
    # 1. the PC and its menu --------------------------------------------------------------------------
    d.tap("A", 60)
    for _ in range(10):                     # "<name> booted up the PC." is read with A, then the menu opens
        if d.lock() == 1 and d.prompt_open():
            break
        if d.lock() == 1 and "booted up the pc" in d.text().lower():
            d.tap("A", 60)
        else:
            d.c.advance(30)
    if not (d.lock() == 1 and d.prompt_open()):
        out.pending["pc_storage"] = ("A did not open the PC's menu (a message, or nothing, showed): stand facing "
                                     "the PC; B pressed to leave")
        return False
    m = d.menu()
    names = find_pc_names(data)
    shown = d.text()
    if m["n"] not in (3, 4, 5) or m["cursor"] != 0 or names is None or not shown.upper().endswith("'S PC"):
        out.pending["pc_storage"] = (f"the open menu is not the PC's (entries {m['n']}, cursor {m['cursor']}, text {shown!r}, "
                                     f"ROM name list {'found' if names else 'missing'}); nothing selected")
        return False
    # what a reading of the ROM's code added (question, storage, rest: state.reader._pc_menu) stays
    lay["pc_menu"] = {**lay.get("pc_menu", {}), "names_table": names[0], "names": names[1], "entries": m["n"]}
    notes["pc_menu"] = (f"{m['n']} entries, cursor 0, text {shown!r} (the player's PC name was the last string built); "
                        f"the ROM name list at 0x{names[0]:08X} is {names[1]}: entry 0 is the storage PC")
    # 2. the storage PC, until the main menu ------------------------------------------------------------
    # a PC menu of 5 (HALL OF FAME) is as long as the main menu: its own string must be gone too
    main_open = lambda: d.prompt_open() and d.menu()["n"] == len(MAIN_MENU) and (  # noqa: E731
        m["n"] != len(MAIN_MENU) or d.text() != shown)
    d.tap("A", 60)
    for _ in range(12):
        if d.lock() == 1 and main_open():
            break
        t = d.text().lower()
        if "accessed" in t or "storage system" in t:
            d.tap("A", 60)
        else:
            d.c.advance(30)
    if not main_open():
        out.pending["pc_storage"] = f"the storage main menu did not open (text {d.text()!r}); nothing more pressed"
        return False
    found = [(b, order) for order in MAIN_MENUS for b in find_text_table(data, order, 8)]
    if len(found) != 1:
        out.pending["pc_storage"] = f"{len(found)} ROM tables list the storage main menu ({MAIN_MENUS}); need exactly one"
        return False
    base, menu = found[0][0], list(found[0][1])
    lay["main_menu_table"], lay["main_menu"] = base, menu
    notes["main_menu"] = (f"5 entries open; the ROM {{text, description}} table at 0x{base:08X} lists {menu} "
                          "in menu order (entry i of the menu = entry i of the table)")
    # 3. WITHDRAW POKéMON: the box screen, its cursor, the displayed box -------------------------------------
    box_cb2 = d.cb2()
    if not _select(d, menu, "WITHDRAW POKéMON", "WITHDRAW POKéMON"):
        out.pending["pc_storage"] = "could not put the main-menu cursor on WITHDRAW POKéMON"
        return False
    if not d.wait(lambda: d.cb2() != box_cb2 and d.cb2() != d.over, polls=30, frames=15):
        out.pending["pc_storage"] = "WITHDRAW POKéMON did not open the box screen (callback2 never changed)"
        return False
    c.advance(120)
    sig = d.cb2()
    if d.cb2() != sig:
        out.pending["pc_storage"] = "the box screen's callback2 is not stable"
        return False
    out.mode_signatures["pc_storage"] = sig
    notes["pc_storage"] = f"callback2 0x{sig:08X} after choosing WITHDRAW POKéMON (the box screen: shared by every mode)"
    horiz, vert = d.cycle("Right", "Left", 1), d.cycle("Down", "Up", 6)
    both = sorted(horiz & vert)
    # the real malloc heap (its block headers: gHeap sits at EWRAM start on vanilla, elsewhere on an expansion ROM)
    heads = heap_headers(snapshot(c, EWRAM_IWRAM)[EWRAM[0]], profile)
    heap = (min(heads), max(h + 16 + size for h, (_, size) in heads.items())) if heads else (0, 0)
    pos_cands = [_addr(a) for a in both if not heap[0] <= _addr(a) < heap[1]]    # a static, not a heap struct copy
    tie: tuple[str, ...] = ()
    if len(pos_cands) != 1:
        pret = pret_tiebreak(out.sha1, "sBoxCursorPosition", pos_cands)
        pos_cands, tie = ([pret[0]], (pret[1],)) if pret else (pos_cands, ())
    if len(pos_cands) != 1:
        out.pending["sBoxCursorPosition"] = (f"{len(both)} bytes follow Right/Left by 1 and Down/Up by 6; "
                                             + ", ".join(f"0x{_addr(a):08X}" for a in both[:8]))
        return False
    pos = pos_cands[0]
    if c.read(pos, 1)[0] != 0:
        out.pending["sBoxCursorArea"] = f"the position (0x{pos:08X}) is not 0 at the box's first slot"
        return False
    in_box = d.snap()
    d.tap("Up", STABLE_WAIT)
    title = d.snap()
    d.tap("Right", STABLE_WAIT)
    title1, box1 = d.snap(), d.cur_box()
    d.tap("Left", STABLE_WAIT)
    box0 = d.cur_box()
    d.tap("Down", STABLE_WAIT)
    back = d.snap()
    # the area by what it does (0 in the box, 2 on the title, 0 back); beside the position as pret declares it when it is
    # there, else (1.15.2: the linker moves statics) settled below by the party list's 1
    areas = [_addr(i) for i, v in enumerate(zip(in_box, title, title1, back)) if v == (0, 2, 2, 0)]
    areas = [pos - 1] if pos - 1 in areas else [a for a in areas if not heap[0] <= a < heap[1]]
    if not areas or box1 != box0 + 1:
        out.pending["sBoxCursorArea"] = (f"Up from the first row did not give area 2 on the title, or the displayed box "
                                         f"did not follow Right on it ({len(areas)} area byte(s), box {box0}->{box1})")
        return False
    out.add("sBoxCursorPosition", pos, 1, "follows Right/Left by 1 and Down/Up by 6 over "
            f"{CYCLES} cycles, steady when idle: 1 candidate (a cursor in the box)", *tie)
    lay["areas"] = {"box": 0, "title": 2}
    lay["cols"] = 6
    notes["cursor"] = (f"0x{pos:08X} position: +1 on Right, +6 on Down; area (sBoxCursorArea) 0 in the box and "
                       f"2 on the title; on the title Right/Left move the displayed box (storage struct byte 0: "
                       f"{box0} -> {box1} -> {box0})")
    # 4. back to the main menu, then DEPOSIT POKéMON ------------------------------------------------------
    for _ in range(3):
        d.tap("B", 90)
        if d.cb2() == d.over and d.prompt_open() and d.menu()["n"] == len(MAIN_MENU):
            break
    if not (d.cb2() == d.over and d.prompt_open() and d.menu()["n"] == len(MAIN_MENU)):
        out.pending["pc_storage"] = "B did not return to the storage main menu from the box screen"
        return False
    if not _select(d, menu, "DEPOSIT POKéMON", "DEPOSIT POKéMON"):
        out.pending["pc_storage"] = "could not put the main-menu cursor on DEPOSIT POKéMON"
        return False
    if not d.wait(lambda: d.cb2() == sig, polls=30, frames=15):
        out.pending["pc_storage"] = "DEPOSIT POKéMON did not open the box screen"
        return False
    c.advance(150)
    now, p0 = {a: c.read(a, 1)[0] for a in areas}, c.read(pos, 1)[0]
    areas = [a for a in areas if now[a] == 1]
    pret = pret_tiebreak(out.sha1, "sBoxCursorArea", areas)
    areas, tie = ([pret[0]], (pret[1],)) if pret else (areas, ())
    if len(areas) != 1 or p0 != 0:
        out.pending["sBoxCursorArea"] = (f"deposit mode starts at the party list's slot 1 (area 1, position 0): position {p0}, "
                                         f"{len(areas)} of {len(now)} area byte(s) read 1: "
                                         + ", ".join(f"0x{a:08X}={v}" for a, v in list(now.items())[:8]))
        return False
    out.add("sBoxCursorArea", areas[0], 1, f"0 in the box, 2 on the box title (Up from row 1), 0 back, 1 in deposit mode's party "
            f"list; {len(now)} byte(s) did so before deposit mode", *tie)
    lay["areas"]["party"] = 1
    # 5. the Pokémon menu on party slot 1 and its entry list -----------------------------------------------
    d.tap("A", 70)
    m = d.menu()
    if not d.prompt_open() or not 2 <= m["n"] <= MAX_MENU:
        out.pending["pc_storage"] = f"A on party slot 1 did not open a menu (entries {m['n']})"
        return False
    arrays = find_menu_arrays(snapshot(c, EWRAM_IWRAM)[EWRAM[0]], data, m["n"])
    if len(arrays) != 1 or "STORE" not in arrays[0][1]:
        out.pending["sStorage.menuItems"] = (f"{len(arrays)} entry lists of {m['n']} menu words ending with CANCEL"
                                              + (f" ({arrays[0][1]})" if arrays else "") + "; STORE expected in it")
        return False
    items_addr, texts, ids = arrays[0]
    out.add("sStorage.menuItems", items_addr, MENU_ENTRY * MAX_MENU,
            f"{m['n']} 8-byte entries {{ROM text pointer, text id}}: {texts} (ids {ids}), found while the menu was open")
    lay["menu_entry"] = MENU_ENTRY
    notes["mon_menu"] = (f"open when gWindows[sMenu.windowId] exists and is 2 tiles per entry high; the entries at "
                         f"0x{items_addr:08X} (a heap struct member: re-verified on every use) are {texts}")
    # 6. STORE: the box chooser's index ----------------------------------------------------------------------
    if not _select_menu(d, data, items_addr, "STORE"):
        out.pending["sChooseBoxMenu.curBox"] = "could not put the menu cursor on STORE"
        return False
    c.advance(100)
    if d.prompt_open():
        out.pending["sChooseBoxMenu.curBox"] = f"STORE did not open the box chooser (menu still open; text {d.text()!r})"
        return False
    cb = d.cycle("Right", "Left", 1)
    cb = sorted(_addr(a) for a in cb if heap[0] <= _addr(a) < heap[1])
    if len(cb) != 1:
        out.pending["sChooseBoxMenu.curBox"] = (f"{len(cb)} heap bytes follow Right/Left in the box chooser"
                                                 + ("" if heads else " (heap not found: no malloc headers)") + "; "
                                                 + ", ".join(f"0x{a:08X}" for a in cb[:8]))
        return False
    out.add("sChooseBoxMenu.curBox", cb[0], 1, f"the box chooser's index: follows Right/Left by 1 over {CYCLES} cycles, "
            "steady when idle: 1 candidate (a heap struct member: re-verified on every use)")
    notes["chooser"] = f"opens with STORE; index byte 0x{cb[0]:08X} follows Right/Left; closed with B (nothing deposited)"
    _storage_pointer(out, snapshot(c, EWRAM_IWRAM), items_addr, cb[0], profile)
    return True


def _storage_pointer(out: Found, sn: dict, items: int, cur: int, profile=None) -> None:
    """sStorage: the one static word that points at the allocated heap block holding both fields, and their offsets."""
    heads = heap_headers(sn[EWRAM[0]], profile)
    lo, hi = min(heads, default=0), max((h + 16 + size for h, (_, size) in heads.items()), default=0)
    block = next((h + 16 for h, (used, size) in heads.items() if used and h + 16 <= min(items, cur)
                  and max(items, cur) < h + 16 + size), None)
    ptrs = [base + 4 * k for base, blob in sn.items() for k, (v,) in enumerate(struct.iter_unpack("<I", blob[:len(blob) // 4 * 4]))
            if v == block and not lo <= base + 4 * k < hi]
    pret = pret_tiebreak(out.sha1, "sStorage", ptrs)
    ptrs, tie = ([pret[0]], (pret[1],)) if pret else (ptrs, ())
    if len(ptrs) != 1:
        out.pending["sStorage"] = (("no allocated heap block holds both the entry list and the chooser's index" if block is None
                                    else f"{len(ptrs)} static words point at the box screen's block 0x{block:08X}: "
                                    + ", ".join(f"0x{a:08X}" for a in ptrs[:8]))
                                   + "; the PC tools fall back on the fixed addresses, which move with the heap")
        return
    out.pending.pop("sStorage", None)
    out.add("sStorage", ptrs[0], 4, f"the only static word that points at the allocated heap block 0x{block:08X} holding "
            f"sStorage.menuItems (+0x{items - block:X}) and sChooseBoxMenu.curBox (+0x{cur - block:X})", *tie)
    out.layouts["PCStorage"].update(menu_items=items - block, chooser_box=cur - block)


def _select_menu(d: _Drv, data: bytes, items_addr: int, text: str) -> bool:
    """Cursor (sMenu) onto the entry whose text is ``text`` in the open Pokémon menu, then A."""
    m = d.menu()
    raw = d.c.read(items_addr, MENU_ENTRY * m["n"])
    texts = [rom_text(data, struct.unpack_from("<I", raw, MENU_ENTRY * k)[0]) for k in range(m["n"])]
    if texts.count(text) != 1:
        return False
    want = texts.index(text)
    for _ in range(m["n"] + 1):
        cur = d.menu()["cursor"]
        if cur == want:
            break
        before = cur
        d.tap("Down" if cur < want else "Up", 40)
        if d.menu()["cursor"] == before:
            return False
    if d.menu()["cursor"] != want:
        return False
    d.tap("A", 60)
    return True

