"""``naming_screen`` discovery: the on-screen keyboard (nickname / name entry). Run it while the keyboard is open
(after answering yes to "Give a nickname to the captured X?"); otherwise it stays pending and presses nothing.

Start condition: the keyboard has JUST been opened (upper-case page, cursor on the first key, empty name). The page and
cursor are not readable until the step has found them, so it cannot move there itself: from another page it ends
pending ("open the naming screen fresh"). It takes about 10 minutes on a real emulator and prints progress lines to
stderr (phases, then every 25 explored cells with the expected total), so a caller can tell it is alive.

Presses only Left/Right/Up/Down, SELECT (the page switch), START (to see which button it selects) and, for one
character per page, A on cell (0, 0) with B right after to delete it. Never confirms (the OK button is never
pressed) and leaves the keyboard open with an empty name.

What it finds, each from what the screen did:
- ``mode_signatures.naming_screen``: callback2 of the keyboard (not any known one).
- the keyboard grids: three 4 x 8 character tables in ROM found by their text ("ABCDEF .", "abcdef .", "01234"),
  decoded with the charmap: nothing is assumed about the layout beyond the text.
- ``sNamingCursor`` (x) / +2 (y): u16 cursor cell; the name buffer, the current page byte and the max length live
  in an allocated heap block (malloc MemBlock header, magic 0xA3A3) at fixed offsets from the block's data start
  (``layouts.NamingScreen``): ``buffer_off``, ``page_off``, ``template_off`` (a ROM template whose byte 1 is the max
  length: read, not assumed). ``sNamingScreen`` (a static pointer to the block) is evidence only: the runtime finds
  the block by its heap header and the template at ``template_off``.
- the cursor graph: every cell the cursor can stand on, and where Left/Right/Up/Down and SELECT take it (the
  keyboard wraps at the edges, rows differ in width, the button column has fewer rows, and a page switch lands
  on a clamped cell): explored from the screen, never modelled. The runtime plans shortest paths over it.
- ``pages``: the page byte's value for each ROM grid, from typing the cell (0, 0) of each page.
"""
from __future__ import annotations

import struct
import sys
from bisect import bisect_left

from pipeline.emu.client import EmuClient, KeyPress
from pipeline.rom.charmap import REPLACEMENT, decode_text, encode_text
from pipeline.rom.discover.core import EWRAM, EWRAM_IWRAM, ROM_RANGE, Found, snapshot
from pipeline.rom.tables import from_layout
from pipeline.world.rom_image import ROM_BASE, RomImage

PRODUCES = ("mode:naming_screen", "symbol:sNamingScreen", "symbol:sNamingCursor", "layout:NamingScreen")
NEEDS = ("gMain",)
ROWS, COLS = 4, 8
DIRS = ("Left", "Right", "Up", "Down")
UI_WAIT = 50
BUF_SPAN = 0x3000            # the struct's size bound when looking for fields from its pointer
PAGE_NAMES = ("lower", "upper", "symbols")
PAGE_FIRST = {"lower": "a", "upper": "A", "symbols": "0"}
EXPECTED_CELLS = 3 * ROWS * COLS + 9    # 3 pages of letters plus a few button cells: only for the progress line
FRESH = "; start from a freshly opened keyboard (upper page, cursor on the first key): open the naming screen fresh and run again"


def say(msg: str) -> None:
    print(f"[naming_screen] {msg}", file=sys.stderr, flush=True)


# -- ROM: keyboard grids (pure) -------------------------------------------------------------------------
def grid_at(data: bytes, addr: int) -> list[list[str]]:
    """The ROWS x COLS keyboard table at ROM ``addr``: one character per byte (a blank is ' ')."""
    o = addr - ROM_BASE
    return [[decode_text(bytes([data[o + r * COLS + c], 0xFF])) or " " for c in range(COLS)] for r in range(ROWS)]


def find_keyboard_pages(data: bytes) -> dict[str, int]:
    """{page name: ROM address} of the lower, upper and symbols grids, found by their first rows' text."""
    def find(text: str, tail: bytes) -> list[int]:
        pat = encode_text(text)[:-1] + tail
        out, i = [], data.find(pat)
        while i != -1:
            out.append(ROM_BASE + i)
            i = data.find(pat, i + 1)
        return out

    dot, comma = encode_text(".")[:-1], encode_text(",")[:-1]
    upper = [a for a in find("ABCDEF", b"\x00" + dot) if _row(data, a + COLS, "GHIJKL ,")]
    lower = [a for a in find("abcdef", b"\x00" + dot) if _row(data, a + COLS, "ghijkl ,")]
    symb = [a for a in find("01234", b"\x00\x00\x00") if _row(data, a + COLS, "56789   ")]
    out = {}
    for name, hits in (("upper", upper), ("lower", lower), ("symbols", symb)):
        if len(hits) == 1:
            out[name] = hits[0]
    return out


def _row(data: bytes, addr: int, text: str) -> bool:
    raw = data[addr - ROM_BASE:addr - ROM_BASE + COLS]
    return decode_text(raw + b"\xff").ljust(COLS) == text or decode_text(raw + b"\xff") == text.rstrip()


# -- the cursor graph (pure) ------------------------------------------------------------------------------
def bfs(graph: dict, start, goal) -> list[str] | None:
    """Shortest key list from state ``start`` to ``goal`` over ``graph`` ({state: {key: state}}), or None."""
    if start == goal:
        return []
    prev = {start: None}
    queue = [start]
    for s in queue:
        for key, nxt in sorted(graph.get(s, {}).items()):
            if nxt in prev:
                continue
            prev[nxt] = (s, key)
            if nxt == goal:
                keys, cur = [], nxt
                while prev[cur] is not None:
                    cur, k = prev[cur][0], prev[cur][1]
                    keys.append(k)
                return keys[::-1]
            queue.append(nxt)
    return None


def explore(read_state, press, keys=DIRS + ("Select",), limit: int = 1500, log=None) -> dict:
    """Learn the cursor graph from the screen. ``read_state()`` -> (page, x, y); ``press(key)`` presses and
    settles. Returns {state: {key: state}}: every state reached, every key tried on it. Moves to a state by
    the shortest known path; a press that lands elsewhere than the graph says is re-planned from where it did land.
    ``log(cells, presses)``, when given, is called every 25 presses-of-a-new-key."""
    graph: dict = {}
    start = read_state()
    graph[start] = {}
    presses = tried = 0
    while presses < limit:
        here = read_state()
        todo = [s for s in graph if any(k not in graph[s] for k in keys)]
        if not todo:
            break
        # nearest unexplored state (BFS length), preferring where we stand
        best = None
        for s in todo:
            path = bfs(graph, here, s)
            if path is not None and (best is None or len(path) < len(best[1])):
                best = (s, path)
        if best is None:
            break
        target, path = best
        for k in path:
            press(k)
            presses += 1
        now = read_state()
        if now != target:                    # a dropped or odd press: look again from here
            graph.setdefault(now, {})
            continue
        key = next(k for k in keys if k not in graph[target])
        press(key)
        presses += 1
        new = read_state()
        graph[target][key] = new
        graph.setdefault(new, {})
        tried += 1
        if log is not None and tried % 25 == 0:
            log(len(graph), presses)
    return graph


def encode_graph(graph: dict) -> dict:
    """{ "page:x,y": {key: "page:x,y"} } for profile.json."""
    f = lambda s: f"{s[0]}:{s[1]},{s[2]}"  # noqa: E731
    return {f(s): {k: f(n) for k, n in e.items()} for s, e in sorted(graph.items())}


def decode_graph(raw: dict) -> dict:
    def g(t: str):
        p, xy = t.split(":")
        x, y = xy.split(",")
        return int(p), int(x), int(y)
    return {g(s): {k: g(n) for k, n in e.items()} for s, e in raw.items()}


# -- RAM ----------------------------------------------------------------------------------------------------
class _Drv:
    def __init__(self, c: EmuClient, out: Found):
        self.c, self.out = c, out
        self.gm = out.symbols["gMain"].addr
        self.cursor = 0
        self.page = 0

    def tap(self, key: str, wait: int = UI_WAIT) -> None:
        self.c.press([KeyPress(keys=(key,), hold=4, release=20)])
        self.c.advance(wait)

    def cb2(self) -> int:
        return struct.unpack_from("<I", self.c.read(self.gm, 8), 4)[0]

    def xy(self) -> tuple[int, int]:
        return struct.unpack("<HH", self.c.read(self.cursor, 4))

    def state(self) -> tuple[int, int, int]:
        x, y = self.xy()
        return self.c.read(self.page, 1)[0], x, y

    def snap(self) -> bytes:
        sn = snapshot(self.c, EWRAM_IWRAM)
        return sn[EWRAM[0]] + sn[0x03000000]


def _addr(off: int) -> int:
    return EWRAM[0] + off if off < EWRAM[1] else 0x03000000 + off - EWRAM[1]


def step_naming_screen(c: EmuClient, out: Found, rom: RomImage | None, profile=None) -> bool:
    missing = [n for n in NEEDS if n not in out.symbols]
    if "overworld" not in out.mode_signatures:
        missing.append("mode_signatures.overworld")
    if rom is None:
        missing.append("a ROM")
    if missing:
        out.pending["naming_screen"] = f"needs {', '.join(missing)} (run the earlier discovery steps); pressed nothing"
        return False
    d = _Drv(c, out)
    known = {v for k, v in out.mode_signatures.items() if k != "naming_screen"}
    cb2 = d.cb2()
    data = rom.bytes_at(ROM_BASE, len(rom))
    pages = find_keyboard_pages(data)
    seen = out.mode_signatures.get("naming_screen")
    if cb2 in known or (seen is not None and cb2 != seen) or len(pages) != 3:
        out.pending["naming_screen"] = (
            "the naming keyboard is not open (callback2 is a known screen, or not the recorded keyboard's) or its ROM "
            f"grids were not found ({sorted(pages)}); open it (answer yes to a nickname prompt) and run again; pressed nothing")
        return False
    # positive evidence before any press: an unknown callback2 alone could be the Fly map, where A flies the player
    if not keyboard_blocks(snapshot(c, EWRAM_IWRAM), data, profile):
        out.pending["naming_screen"] = (f"callback2 0x{cb2:08X} is unknown but no static RAM pointer reaches an allocated heap "
                                        "block holding a naming-screen template (ROM {copyExisting<=1, maxChars 1-16, "
                                        "initialPage<=2, title text}) inside it (true only while the keyboard is live): not the keyboard; pressed nothing")
        return False
    out.pending.pop("naming_screen", None)
    say("keyboard found; discovering the cursor (x,y) cells")
    notes: dict = {}
    lay = out.layouts.setdefault("NamingScreen", {})
    ok = _drive(c, out, d, data, pages, lay, notes, profile)
    lay["evidence"] = notes
    return ok


def _cycle_cands(d: _Drv, fwd: str, back: str, delta: int = 1) -> set[int]:
    cand: set[int] | None = None
    for _ in range(2):
        d.c.advance(60)
        a0 = d.snap()
        d.c.advance(60)
        a1 = d.snap()
        d.tap(fwd, 70)
        b0 = d.snap()
        d.c.advance(60)
        b1 = d.snap()
        d.tap(back, 70)
        c0 = d.snap()
        cur = {i for i in range(len(a0)) if a0[i] == a1[i] == c0[i] and b0[i] == b1[i] and b0[i] == (a0[i] + delta) & 0xFF}
        cand = cur if cand is None else cand & cur
    return cand or set()


PARK = (("Left", "Left", "Left", "Up", "Up"), ("Down",), ("Down",))


def _park(d: _Drv, attempt: int) -> None:
    """Move the cursor toward the middle of a letter page so a press and its reverse are plain +-1 steps. The cursor
    bytes are not known yet, so this is blind (Left/Up/Down are only cursor moves) and tried again, shifted by a row,
    when the cycle finds no x,y pair."""
    for key in PARK[attempt]:
        d.tap(key, 40)


def _drive(c: EmuClient, out: Found, d: _Drv, data: bytes, pages: dict, lay: dict, notes: dict, profile=None) -> bool:
    sig = d.cb2()
    grids = {n: grid_at(data, a) for n, a in pages.items()}
    lay["grids"] = {n: ["".join(r) for r in g] for n, g in grids.items()}
    lay["grid_addr"] = pages
    # cursor x / y: u16 cells that follow Right/Left and Down/Up (from a cell away from the wrap edges)
    pairs: list[int] = []
    xs = ys = set()
    for attempt in range(len(PARK)):
        _park(d, attempt)
        xs = _cycle_cands(d, "Right", "Left")
        ys = _cycle_cands(d, "Down", "Up")
        pairs = sorted(_addr(a) for a in xs if _addr(a) % 2 == 0 and (a + 2) in ys and a + 1 not in xs)
        if pairs:
            break
    if not pairs:
        out.pending["sNamingCursor"] = f"{len(xs)} bytes follow Right/Left, {len(ys)} follow Down/Up: no x,y pair 2 apart" + FRESH
        return False
    cur = pairs[0]
    d.cursor = cur
    if d.xy()[0] >= COLS:                   # the button column (OK/BACK/page): A there could confirm the name
        out.pending["sNamingCursor"] = f"the cursor reads x={d.xy()[0]} (the button column) before the typing A; not pressed"
        return False
    say(f"cursor at 0x{cur:08X}; typing one character to find the name buffer")
    out.add("sNamingCursor", cur, 4, f"u16 x at +0, y at +2: follow Right/Left and Down/Up by 1 (2 cycles), steady when idle; "
            f"lowest of {len(pairs)} pair(s)")
    # the name buffer: type the character under the cursor, find the 0xFF -> code byte, delete it
    before = d.snap()
    d.tap("A", 60)
    after = d.snap()
    d.tap("B", 60)
    again = d.snap()
    typed = [i for i in range(len(before)) if before[i] == 0xFF and after[i] not in (0xFF, 0) and again[i] == 0xFF
             and after[i + 1:i + 2] == b"\xff"]
    # the buffer is a field of the keyboard's heap block; an animated sprite offset (s16 -1 -> -4 -> -1) can read the same
    sn = snapshot(c, EWRAM_IWRAM)
    blocks, heads = keyboard_blocks(sn, data, profile), heap_headers(sn[EWRAM[0]], profile)
    ends = {v: v + min(heads[v - 16][1], BUF_SPAN) for v in blocks}
    held = [i for i in typed if any(v <= _addr(i) < ends[v] for v in blocks)]
    if len(held) != 1:
        out.pending["sNamingScreen"] = (f"{len(typed)} bytes went 0xFF -> a character -> 0xFF when A then B were pressed under the "
                                        f"cursor, {len(held)} of them inside a live keyboard heap block (need one)") + FRESH
        return False
    buf = _addr(held[0])
    # saved only now: the screen typed a character into a name buffer and deleted it (later runs require this value)
    out.mode_signatures["naming_screen"] = sig
    notes["naming_screen"] = (f"callback2 0x{sig:08X}, not a known screen, with the ROM keyboard grids found, a live heap block "
                              "holding a naming template, and A/B typing then deleting one character")
    # the heap struct: the data start of a live keyboard heap block a little below the buffer (offsets are relative to
    # it, as the runtime finds the block again by its heap header; any other RAM word pointing near the buffer can be
    # an incidental copy that dies with the emulator session)
    structs = sorted((v for v in blocks if v <= buf < ends[v]), reverse=True)
    say("name buffer found; cycling Select to find the page byte")
    # the page byte: three distinct steady values over the three Select presses, back to the first
    series = []
    for i in range(4):
        d.c.advance(60)
        a = d.snap()
        d.c.advance(60)
        series.append((a, d.snap()))
        if i < 3:
            d.tap("Select", 80)
    n = len(series[0][0])
    page_cands = [i for i in range(n) if all(a[i] == b[i] for a, b in series)
                  and len({series[0][0][i], series[1][0][i], series[2][0][i]}) == 3 and series[3][0][i] == series[0][0][i]]
    best = None
    for v in structs:
        inside = [_addr(i) for i in page_cands if v <= _addr(i) < ends[v]]
        if len(inside) == 1:
            best = (v, inside[0])
            break
    if best is None:
        out.pending["sNamingScreen"] = (f"no struct below the name buffer 0x{buf:08X} (candidates "
                                        f"{[hex(v) for v in structs]}) holds a byte that cycles over three Select presses")
        return False
    p0, page = best
    aliases = blocks[p0]
    d.page = page
    out.add("sNamingScreen", aliases[0], 4,
            f"pointer to the keyboard's heap block data 0x{p0:08X} (aliases {[hex(a) for a in aliases]}; evidence only, the "
            f"runtime finds the block by its heap header): the name buffer +0x{buf - p0:X} went 0xFF -> character -> 0xFF on "
            f"A then B; the page byte +0x{page - p0:X} cycled over Select")
    lay["buffer_off"], lay["page_off"] = buf - p0, page - p0
    # the max length: a ROM template struct pointed to from the heap struct: {copyExisting, maxChars, ...}
    raw = c.read(p0, ends[p0] - p0)
    tmpl = []
    for i in range(0, len(raw) - 3, 4):
        m = template_max_chars(data, struct.unpack_from("<I", raw, i)[0])
        if m:
            tmpl.append((i, m))
    if len(tmpl) != 1:
        out.pending["NamingScreen.max_chars"] = f"{len(tmpl)} ROM template pointers in the struct (need one)"
        return False
    lay["template_off"], max_chars = tmpl[0]
    # the cursor graph
    say(f"exploring the cursor graph: about {EXPECTED_CELLS} cells x 5 keys, ~1000 presses (slowest phase)")
    graph = explore(d.state, lambda k: d.tap(k, 50), log=lambda n, p: say(f"explored {n} of ~{EXPECTED_CELLS} cells, {p} presses"))
    say(f"graph done: {len(graph)} cells; checking START and the page values")
    # START: which button it selects (never pressed A on it)
    home = d.state()
    d.tap("Start", 60)
    for _ in range(4):                       # the cursor jumps to OK a moment later; a dropped press is repeated once
        if d.state() != home:
            break
        d.c.advance(30)
    if d.state() == home:
        d.tap("Start", 60)
    ok_cell = d.state()
    if ok_cell[1:] == home[1:]:
        out.pending["NamingScreen.start_cell"] = "START did not move the cursor to a button"
        return False
    graph[home]["Start"] = ok_cell
    graph.setdefault(ok_cell, {})
    path = bfs(graph, ok_cell, home)
    if path is None:
        d.tap("Left", 50)
        path = bfs(graph, d.state(), home) or []
    for k in path:
        d.tap(k, 50)
    # page byte value -> ROM grid, by typing the first cell of each page
    values: dict[str, int] = {}
    for s in sorted({s for s in graph}):
        if (s[1], s[2]) != (0, 0) or s[0] in values.values():
            continue
        for _ in range(4):                   # a dropped press (a page switch eats input while it animates) is re-planned
            route = bfs(graph, d.state(), s)
            if not route:                    # None: off the explored graph; []: already there
                break
            for k in route:
                d.tap(k, 80 if k == "Select" else 50)
        if d.state() != s:                   # still elsewhere, maybe on a button (OK): no A there
            continue
        before = d.c.read(p0 + lay["buffer_off"], 1)[0]
        d.tap("A", 60)
        ch = d.c.read(p0 + lay["buffer_off"], 1)[0]
        d.tap("B", 60)
        text = decode_text(bytes([ch, 0xFF])) if before == 0xFF else ""
        name = next((n for n, f in PAGE_FIRST.items() if f == text), None)
        if name is not None and d.c.read(p0 + lay["buffer_off"], 1)[0] == 0xFF:
            values[name] = s[0]
    old = lay.get("pages") or {}
    if sorted(values) != sorted(PAGE_NAMES):
        # a dropped press can miss a page: an earlier complete map that every typed page agrees with is kept
        if not values or sorted(old) != sorted(PAGE_NAMES) or any(old[k] != v for k, v in values.items()):
            out.pending["NamingScreen.pages"] = f"page values by typed character: {values} (need lower, upper and symbols)"
            return False
        notes["pages"] = f"typed {values}; kept the earlier complete map {old}, which agrees"
        values = old
    lay["pages"] = values
    lay["max_chars"] = max_chars
    lay["moves"] = encode_graph(graph)
    lay["start_cell"] = f"{ok_cell[0]}:{ok_cell[1]},{ok_cell[2]}"
    lay["cols"], lay["rows"] = COLS, ROWS
    notes["cursor"] = (f"u16 x/y at 0x{cur:08X}; {len(graph)} cells explored with Left/Right/Up/Down/Select; the keyboard "
                       "wraps, the button column (x = 8) is shorter, and a page switch lands on a clamped cell")
    notes["buffer"] = f"name buffer = struct + 0x{lay['buffer_off']:X}; page byte = struct + 0x{lay['page_off']:X}; typed 1 char per page then B"
    notes["max_chars"] = f"ROM template at struct + 0x{lay['template_off']:X}: byte 1 = {max_chars}"
    notes["start"] = f"START moves the cursor to cell {ok_cell} (the OK button); A was never pressed on it"
    return True


def template_max_chars(data: bytes, ptr: int) -> int | None:
    """maxChars when ``ptr`` is a ROM NamingScreenTemplate {copyExisting <= 1, maxChars 1-16, iconFunction, gender,
    initialPage <= 2, unused, pad, pad, title text pointer}, else None."""
    if not ROM_RANGE[0] <= ptr < ROM_RANGE[1]:
        return None
    t = rom_bytes(data, ptr, 12)
    if not t or t[0] > 1 or not 1 <= t[1] <= 16 or t[4] > 2:
        return None
    title = rom_bytes(data, struct.unpack_from("<I", t, 8)[0], 40)
    text = decode_text(title) if title and 0xFF in title else ""
    return t[1] if text.strip() and REPLACEMENT not in text else None


MALLOC_MAGIC = 0xA3A3     # gflib malloc: MemBlock {u16 allocated, u16 magic, u32 size, prev, next} before each block


def heap_headers(ew: bytes, profile=None) -> dict[int, tuple[int, int]]:
    """{header address: (allocated, size)} of the heap's MemBlock headers in the EWRAM image. From 1.15.2 on (the
    ``profile``'s engine) they are packed: {u16 allocated:1, unused:4, location:11; u16 magic; u32 size:18, location:14}."""
    lo, n = EWRAM
    packed = profile is not None and from_layout(profile)
    out, i = {}, ew.find(b"\xa3\xa3")
    while i != -1:
        k = i - 2
        if k % 4 == 0 and k + 16 <= len(ew):
            flag, _, size, prev, nxt = struct.unpack_from("<HHIII", ew, k)
            if packed:      # the unused bits are never written: whatever RAM held
                flag, size = flag & 1, size & 0x3FFFF
            if flag <= 1 and size < n and all(lo <= p < lo + n and p % 4 == 0 for p in (prev, nxt)):
                out[lo + k] = (flag, size)
        i = ew.find(b"\xa3\xa3", i + 1)
    return out


def keyboard_blocks(sn: dict, data: bytes, profile=None) -> dict[int, list[int]]:
    """{block data address: [static RAM pointer variables holding it]}: allocated heap blocks that hold a ROM
    naming-screen template pointer inside them and are reached from a static RAM pointer variable (outside the heap):
    true only while the keyboard is live. A freed block from an earlier visit keeps its template, but sNamingScreen is
    nulled and only the heap's own links (or heap data) still reach it."""
    ew = sn[EWRAM[0]]
    heads = heap_headers(ew, profile)
    if not heads:
        return {}                 # no heap headers found: a static pointer cannot be told from heap data
    heap_lo = min(heads)
    heap_hi = max(h + 16 + size for h, (_, size) in heads.items())
    hits, memo = [], {}
    for k, (w,) in enumerate(struct.iter_unpack("<I", ew[:len(ew) // 4 * 4])):
        if ROM_RANGE[0] <= w < ROM_RANGE[1]:
            if w not in memo:
                memo[w] = template_max_chars(data, w)
            if memo[w]:
                hits.append(EWRAM[0] + 4 * k)
    out: dict[int, list[int]] = {}
    for base, blob in sn.items():
        for k, (v,) in enumerate(struct.iter_unpack("<I", blob[:len(blob) // 4 * 4])):
            if heap_lo <= base + 4 * k < heap_hi or v % 4 or (v - 16) not in heads:
                continue
            allocated, size = heads[v - 16]
            j = bisect_left(hits, v)
            if allocated and j < len(hits) and hits[j] < v + min(size, BUF_SPAN):
                out.setdefault(v, []).append(base + 4 * k)
    return out


def rom_bytes(data: bytes, addr: int, n: int) -> bytes | None:
    o = addr - ROM_BASE
    return data[o:o + n] if 0 <= o <= len(data) - n else None
