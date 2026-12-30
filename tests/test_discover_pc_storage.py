"""pc_storage discovery helpers: ROM text tables, the open Pokémon menu's entry list, cursor bytes (all pure)."""
import struct
from types import SimpleNamespace

import pytest

from pipeline.rom.charmap import encode_text
from pipeline.rom.discover import pc_storage
from pipeline.rom.discover.pc_storage import (
    MAIN_MENUS, _drive, find_menu_arrays, find_pc_names, find_text_table, rom_text, stable_follow, step_pc_storage,
)
from pipeline.rom.discover.core import Found
from pipeline.world.rom_image import ROM_BASE

TEXTS = ["MOVE POKéMON", "DEPOSIT POKéMON", "WITHDRAW POKéMON", "MOVE ITEMS", "SEE YA!", "SOMEONE'S PC", "LANETTE'S PC",
         "'s PC", "LOG OFF", "STORE", "SUMMARY", "MARK", "RELEASE", "CANCEL"]


def rom():
    data, pos, ptr = bytearray(0x3000), 0x1000, {}
    for t in TEXTS:
        raw = encode_text(t)
        data[pos:pos + len(raw)] = raw
        ptr[t] = ROM_BASE + pos
        pos += len(raw) + 2
    main = TEXTS[:5]
    for i, t in enumerate(main):                          # {text, description} entries
        struct.pack_into("<II", data, 0x100 + 8 * i, ptr[t], ptr["CANCEL"])
    for i, t in enumerate(TEXTS[5:9]):                    # the PC name list
        struct.pack_into("<I", data, 0x200 + 4 * i, ptr[t])
    return bytes(data), ptr


def test_rom_text_decodes_to_the_terminator_and_rejects_outside_the_rom():
    data, ptr = rom()
    assert rom_text(data, ptr["STORE"]) == "STORE"
    assert rom_text(data, 0x02000000) is None and rom_text(data, ROM_BASE + 0x9000) is None


def test_main_menu_table_is_found_by_its_entry_texts_in_order():
    data, _ = rom()
    assert find_text_table(data, tuple(TEXTS[:5]), 8) == [ROM_BASE + 0x100]
    assert find_text_table(data, ("DEPOSIT POKéMON", "MOVE POKéMON"), 8) == []        # wrong order: not a table


def _two_orders(tables):
    """A ROM image with the main-menu table(s) in the given orders (indices into MAIN_MENUS), plus the PC name list."""
    data, ptr = rom()
    data = bytearray(data)
    for k, o in enumerate(tables):
        for i, t in enumerate(MAIN_MENUS[o]):
            struct.pack_into("<II", data, 0x400 + 0x100 * k + 8 * i, ptr[t], ptr["CANCEL"])
    struct.pack_into("<II", data, 0x100, 0, 0)           # blank the default table rom() lays down
    return bytes(data)


def test_vanilla_order_is_found_and_the_expansion_order_is_not():
    data = _two_orders([1])
    assert find_text_table(data, MAIN_MENUS[1], 8) == [ROM_BASE + 0x400]
    assert find_text_table(data, MAIN_MENUS[0], 8) == []


class _Drv:
    """The emulator-facing driver, stubbed to reach the main-menu table check: a PC menu of 3, then (second A) the main menu of 5."""
    def __init__(self):
        self.taps, self.c = 0, SimpleNamespace(advance=lambda f: None)
    def tap(self, key, wait=0): self.taps += 1
    def lock(self): return 1
    def cb2(self): return 0
    def prompt_open(self): return True
    def menu(self): return {"n": 3 if self.taps < 2 else 5, "cursor": 0}
    def text(self): return "RED'S PC"


def _run(monkeypatch, data):
    seen = []
    monkeypatch.setattr(pc_storage, "_select", lambda d, menu, *a: seen.append(menu) or False)
    out = Found()
    return out, _drive(None, out, _Drv(), data, {}), seen


@pytest.mark.parametrize("tables", [[0, 1], []])
def test_drive_stops_unless_exactly_one_main_menu_order_matches(monkeypatch, tables):
    out, ok, seen = _run(monkeypatch, _two_orders(tables))
    assert ok is False and seen == []
    assert "need exactly one" in out.pending["pc_storage"] and f"{len(tables)} ROM tables" in out.pending["pc_storage"]


@pytest.mark.parametrize("which", [0, 1])
def test_drive_stores_the_order_found_and_selects_by_text_from_it(monkeypatch, which):
    out, ok, seen = _run(monkeypatch, _two_orders([which]))
    assert seen == [list(MAIN_MENUS[which])]             # _select got the order found, not a fixed one
    assert out.layouts["PCStorage"]["main_menu"] == list(MAIN_MENUS[which])
    assert out.layouts["PCStorage"]["main_menu_table"] == ROM_BASE + 0x400


def test_rediscovery_keeps_what_was_read_from_the_code_and_renews_the_rest(monkeypatch):
    monkeypatch.setattr(pc_storage, "_select", lambda *a: False)
    out = Found()
    out.layouts["PCStorage"] = {"pc_menu": {"question": "Which PC?", "storage": {"flag": 1}, "rest": {"3": []}, "entries": 9}}
    _drive(None, out, _Drv(), _two_orders([0]), {})
    got = out.layouts["PCStorage"]["pc_menu"]
    assert (got["question"], got["storage"], got["rest"], got["entries"]) == ("Which PC?", {"flag": 1}, {"3": []}, 3)
    assert got["names_table"] == ROM_BASE + 0x200


@pytest.mark.parametrize("dropped", [False, True])
def test_a_pc_menu_of_five_is_not_taken_for_the_main_menu(monkeypatch, dropped):
    """``dropped``: the A on the storage PC is lost, the PC menu stays: nothing more may be chosen on it."""
    class Five(_Drv):
        def menu(self): return {"n": 5, "cursor": 0}
        def text(self): return "RED'S PC" if self.taps < 2 or dropped else "POKéMON Storage System opened."
    seen, out, d = [], Found(), Five()
    monkeypatch.setattr(pc_storage, "_select", lambda d, menu, *a: seen.append(menu) or False)
    _drive(None, out, d, _two_orders([0]), {})
    assert out.layouts["PCStorage"]["pc_menu"]["entries"] == 5
    assert seen == ([] if dropped else [list(MAIN_MENUS[0])]) and (d.taps == 2 or not dropped)


def test_pc_name_list_ends_at_log_off_and_starts_with_the_storage_pc():
    data, _ = rom()
    base, names = find_pc_names(data)
    assert base == ROM_BASE + 0x200 and names == ["SOMEONE'S PC", "LANETTE'S PC", "'s PC", "LOG OFF"][:len(names)]
    assert names[0] == "SOMEONE'S PC" and names[-1] == "LOG OFF"


def test_menu_arrays_are_found_by_structure_and_stale_ones_need_the_right_count():
    data, ptr = rom()
    ew = bytearray(0x1000)
    words = ["STORE", "SUMMARY", "MARK", "RELEASE", "CANCEL"]
    for k, t in enumerate(words):
        struct.pack_into("<IBBBB", ew, 0x400 + 8 * k, ptr[t], [1, 6, 8, 7, 0][k], 0, 0, 0)
    found = find_menu_arrays(bytes(ew), data, 5)
    assert [(a - 0x02000000, t) for a, t, _ in found] == [(0x400, words)]
    assert find_menu_arrays(bytes(ew), data, 6) == [] and find_menu_arrays(bytes(ew), data, 1) == []


def test_stable_follow_keeps_only_bytes_that_follow_the_key_and_the_key_back():
    a, b = bytes([5, 5, 9, 1]), bytes([6, 7, 9, 2])
    ok = stable_follow(a, a, b, b, a, a, 1)
    assert ok == {0, 3}                                  # byte 1 moved by 2, byte 2 did not move
    moving = bytes([5, 5, 9, 2])
    assert stable_follow(a, moving, b, b, a, a, 1) == {0}  # byte 3 was not steady while idle


def test_step_presses_nothing_without_what_it_needs():
    out = Found()
    assert step_pc_storage(object(), out, None) is False
    assert "pressed nothing" in out.pending["pc_storage"] and "gMain" in out.pending["pc_storage"]


# -- the faced tile before the first A -------------------------------------------------------------------------
EW, IW = 0x02000000, 0x03000000
GMAIN, LOCK, SMENU, GWIN, STR4, STO, PARTYN = IW + 0x100, IW + 0x200, IW + 0x300, EW + 0x400, EW + 0x800, IW + 0x500, IW + 0x600
SB1P, OBJS, SB1 = IW + 0x700, EW + 0x1000, EW + 0x5000
POS, LOC = 0x0, 0x4
CB_OVER = 0x08001001


class Overworld:
    """The unlocked overworld: the player at (10, 2) on map 2.2 facing ``facing``; one object (local id 3) at (10, 1)."""

    def __init__(self, facing=2):
        self.ew, self.iw, self.presses = bytearray(0x40000), bytearray(0x8000), []
        struct.pack_into("<II", self.iw, GMAIN - IW, 0, CB_OVER)
        self.iw[PARTYN - IW] = 3
        struct.pack_into("<I", self.iw, SB1P - IW, SB1)
        struct.pack_into("<HH", self.ew, SB1 - EW + POS, 10, 2)
        self.ew[SB1 - EW + LOC:SB1 - EW + LOC + 2] = bytes([2, 2])
        struct.pack_into("<I", self.ew, OBJS - EW, 1 | 1 << 16)                 # the player
        struct.pack_into("<H", self.ew, OBJS - EW + 0x18, facing)
        o = OBJS - EW + 0x24
        struct.pack_into("<I", self.ew, o, 1)
        self.ew[o + 0x08] = 3
        struct.pack_into("<hh", self.ew, o + 0x10, 10 + 7, 1 + 7)

    def read(self, a, n):
        mem, base = (self.ew, EW) if a < IW else (self.iw, IW)
        return bytes(mem[a - base:a - base + n])

    def read_many(self, rs):
        return [self.read(a, n) for a, n in rs]

    def press(self, seq):
        self.presses.append(seq[0].keys[0])
        return 0

    def advance(self, n):
        return 0


def _ow_found():
    from pipeline.rom.profile import Symbol
    out = Found()
    for name, a in (("gMain", GMAIN), ("sLockFieldControls", LOCK), ("sMenu", SMENU), ("gWindows", GWIN),
                    ("gStringVar4", STR4), ("gPokemonStoragePtr", STO), ("gPlayerPartyCount", PARTYN),
                    ("gSaveBlock1Ptr", SB1P), ("sb1.pos", POS), ("sb1.location", LOC), ("gObjectEvents", OBJS)):
        out.symbols[name] = Symbol(a, 4, ["t"])
    out.mode_signatures = {"overworld": CB_OVER}
    out.layouts = {"Storage": {"x": 1}, "FieldMenus": {"field_bag_callback": 1}}
    out.symbols["gBagPosition"] = Symbol(EW + 0x3000, 4, ["t"])
    return out


PLACES = [{"kind": "pc", "map": "2.2", "town": "Oldale Town", "tile": {"x": 10, "y": 1}},
          {"kind": "mart", "map": "2.2", "town": "Oldale Town", "object": {"x": 10, "y": 1, "local_id": 3}}]


def test_faced_place_reads_the_tile_and_the_object_in_front():
    from pipeline.rom.discover.pc_storage import faced_place
    out = _ow_found()
    assert faced_place(Overworld(facing=2), out, PLACES, "pc") is None
    assert faced_place(Overworld(facing=2), out, PLACES, "mart") is None
    assert "not a pc" in faced_place(Overworld(facing=1), out, PLACES, "pc")
    assert "not a mart" in faced_place(Overworld(facing=4), out, PLACES, "mart")
    assert "places.json" in faced_place(Overworld(), out, None, "pc")


def _oldale_mart(objs):
    """The Overworld fake moved to vanilla Oldale Mart (map 2.4), player (1, 5) facing up; ``objs``: {(x, y): local_id}."""
    from pipeline.state.reader import OBJ_SIZE
    c = Overworld(facing=2)
    struct.pack_into("<HH", c.ew, SB1 - EW + POS, 1, 5)
    c.ew[SB1 - EW + LOC:SB1 - EW + LOC + 2] = bytes([2, 4])
    for i, ((x, y), lid) in enumerate(objs.items()):
        o = OBJS - EW + OBJ_SIZE * (1 + i)
        c.ew[o:o + OBJ_SIZE] = bytes(OBJ_SIZE)
        struct.pack_into("<I", c.ew, o, 1)
        c.ew[o + 0x08] = lid
        struct.pack_into("<hh", c.ew, o + 0x10, x + 7, y + 7)
    return c


MART_PLACES = [{"kind": "mart", "map": "2.4", "town": "Oldale Town", "object": {"x": 1, "y": 3, "local_id": 1}}]


@pytest.mark.parametrize("objs, matched", [
    ({(1, 3): 1}, True),                  # live Oldale case: counter (1, 4) empty, clerk 2 tiles along the facing
    ({(1, 4): 1}, True),                  # clerk on the faced tile: the old behaviour
    ({(1, 4): 5, (1, 3): 1}, False),      # another object on the faced tile blocks the 2-tile reach
    ({(2, 3): 1}, False),                 # 2 tiles away but diagonal, not along the facing
    ({(1, 2): 1}, False),                 # 3 tiles away
])
def test_faced_place_mart_clerk_one_tile_over_the_counter(objs, matched):
    from pipeline.rom.discover.pc_storage import faced_place
    why = faced_place(_oldale_mart(objs), _ow_found(), MART_PLACES, "mart")
    assert (why is None) if matched else ("not a mart" in why)


def test_faced_place_pc_does_not_reach_a_second_tile():
    from pipeline.rom.discover.pc_storage import faced_place
    pc = [{"kind": "pc", "map": "2.4", "town": "Oldale Town", "tile": {"x": 1, "y": 3}}]
    assert "not a pc" in faced_place(_oldale_mart({}), _ow_found(), pc, "pc")


def test_pc_storage_and_mart_press_nothing_unless_facing_the_pc_or_clerk():
    from pipeline.rom.discover.mart import step_mart
    from pipeline.world.rom_image import RomImage
    rom_img = RomImage.from_bytes(rom()[0])
    c, out = Overworld(facing=1), _ow_found()
    assert step_pc_storage(c, out, rom_img, PLACES) is False
    assert c.presses == [] and "pressed nothing" in out.pending["pc_storage"]
    assert step_mart(c, out, rom_img, {"1": {}}, PLACES) is False
    assert c.presses == [] and "pressed nothing" in out.pending["mart"]
    assert step_pc_storage(c, out, rom_img, None) is False and c.presses == []


# -- the real ROMs (skipped when absent) ---------------------------------------------------------------------
def _real(rom_id):
    from pipeline.paths import rom_dir
    files = sorted((rom_dir(rom_id) / "rom").glob("*.gba"))
    if not files:
        pytest.skip(f"{rom_id} ROM not present")
    return files[0].read_bytes()


def test_vanilla_emerald_rom_has_exactly_the_vanilla_order_at_sMainMenuTexts():
    data = _real("emerald-us-f3ae0881")
    assert find_text_table(data, MAIN_MENUS[1], 8) == [0x085716C0]       # pret sMainMenuTexts (the vanilla .sym)
    assert find_text_table(data, MAIN_MENUS[0], 8) == []


def test_seaglass_rom_has_exactly_the_expansion_order_at_the_profiled_table():
    import json
    from pipeline.paths import rom_dir
    data = _real("seaglass-3.0-b9f4d332")
    stored = json.loads((rom_dir("seaglass-3.0-b9f4d332") / "profile.json").read_text())["layouts"]["PCStorage"]["main_menu_table"]
    assert find_text_table(data, MAIN_MENUS[0], 8) == [stored]
    assert find_text_table(data, MAIN_MENUS[1], 8) == []


# --- the box screen's heap range comes from the malloc block headers, not a fixed address (D-373) -----------------
from pipeline.rom.discover.core import EWRAM  # noqa: E402
from pipeline.rom.discover.naming_screen import heap_headers  # noqa: E402

VANILLA_SHA1 = "f3ae088181bf583e55daf962a92bb46f4f1d07b7"


def _heap_image(start: int, sizes: list[int]) -> tuple[bytes, int]:
    """An EWRAM image holding pret's MemBlock chain {u16 flag, u16 0xA3A3, u32 size, prev, next} + data, from ``start``;
    returns (image, end of the last block's data)."""
    ew, at, blocks = bytearray(EWRAM[1]), start, []
    for s in sizes:
        blocks.append(at)
        at += 16 + s
    for i, h in enumerate(blocks):    # pret: the first block's prev and the last block's next point at the first
        prev, nxt = blocks[i - 1] if i else blocks[0], blocks[i + 1] if i + 1 < len(blocks) else blocks[0]
        struct.pack_into("<HHIII", ew, h - EWRAM[0], i % 2, 0xA3A3, sizes[i], prev, nxt)
    return bytes(ew), at


def test_heap_headers_parse_pret_memblock_chain_and_range_is_the_chains_span():
    ew, end = _heap_image(0x02000000, [0x40, 0x1000, 0x1BF70 - 0x1050 - 0x30 * 3, 0x30])
    heads = heap_headers(ew)
    assert sorted(heads) == [0x02000000, 0x02000050, 0x02001060, 0x02001060 + 16 + 0x1BF70 - 0x1050 - 0x90]
    assert heads[0x02000000] == (0, 0x40) and heads[0x02000050] == (1, 0x1000)
    assert max(h + 16 + size for h, (_, size) in heads.items()) == end


# Position candidates are EWRAM offsets (cycle() output); the box screen's struct copies sit in the heap.
VANILLA = dict(heap=(0x02000000, [0x100, 0x1BE00 - 0x20]), static=0x02039D79, copy=0x02005000, cur=0x02001234)
SEAGLASS = dict(heap=(0x0201D810, [0x100, 0x1C000 - 0x120]), static=0x0201A175, copy=0x02020000, cur=0x02022B4C)


class _BoxDrv:
    """Scripted driver for _drive up to the end of step 6: cycle() answers are popped from ``sets`` (Right/Left, Down/Up,
    then the chooser); the area byte (or each of a list) is scripted to the box -> title -> box (snap) -> party (read) sequence."""
    over = 0

    def __init__(self, sets, area_addr):
        self.taps, self.last, self.sets, self.chooser, self.boxes = 0, "", list(sets), False, iter([1, 0])
        self.reads, self.areas_at = [], area_addr if isinstance(area_addr, list) else [area_addr]
        self.areas = iter([0, 2, 2, 0])
        self.c = SimpleNamespace(advance=lambda f: None, read=self.read)

    def read(self, addr, n):
        self.reads.append(addr)
        return b"\1" if addr in self.areas_at else b"\0"
    def snap(self):
        ram, v = bytearray(EWRAM[1]), next(self.areas)
        for a in self.areas_at:
            ram[a - EWRAM[0]] = v
        return bytes(ram)
    def tap(self, key, wait=0): self.taps, self.last = self.taps + 1, key
    def lock(self): return 1
    def cb2(self): return self.over if self.last == "B" else 1
    def prompt_open(self): return not self.chooser
    def menu(self): return {"n": 3 if self.taps < 2 else 5, "cursor": 0}
    def text(self): return "RED'S PC"
    def wait(self, pred, polls=0, frames=0): return True
    def cur_box(self): return next(self.boxes)
    def cycle(self, fwd, back, delta): return self.sets.pop(0)


def _box_run(monkeypatch, heap, pos_cands, cur_cands, sha1=VANILLA_SHA1, headers=True, area=None,
             statics=(0x030000F0,), copies=()):
    """_drive through the cursor (3) and the chooser (6) with a synthetic heap; ``area`` is the area byte the scripted
    reads answer for (the expected position - 1)."""
    ew = _heap_image(heap[0], heap[1])[0] if headers else bytes(EWRAM[1])
    off = lambda a: a - EWRAM[0]
    pos = {off(a) for a in pos_cands}
    sets = [pos, pos, {off(a) for a in cur_cands}]
    d = _BoxDrv(sets, area)
    block = heap[0] + 16 + heap[1][0] + 16 if heap else 0       # the box screen's block: the second one, allocated
    ew, iw = bytearray(ew), bytearray(0x8000)
    for a in (*statics, *copies):                               # sStorage, and other words holding the block
        struct.pack_into("<I", *((iw, a - 0x03000000) if a >= 0x03000000 else (ew, off(a))), block)
    monkeypatch.setattr(pc_storage, "snapshot", lambda c, regions=None: {EWRAM[0]: bytes(ew), 0x03000000: bytes(iw)})
    monkeypatch.setattr(pc_storage, "_select", lambda *a: True)
    monkeypatch.setattr(pc_storage, "find_menu_arrays", lambda *a: [(block + 0x40, ["STORE", "CANCEL"], [0, 1])])
    monkeypatch.setattr(pc_storage, "_select_menu", lambda dd, *a: setattr(dd, "chooser", True) or True)
    out = Found()
    out.sha1 = sha1
    ok = _drive(d.c, out, d, _two_orders([1]), {})
    return out, ok, d


@pytest.mark.parametrize("case", [VANILLA, SEAGLASS], ids=["vanilla", "seaglass"])
def test_heap_range_keeps_the_static_position_and_the_heap_curbox(monkeypatch, case):
    # the static is outside the chain and the heap copy inside it; only the static survives as the single candidate
    out, ok, d = _box_run(monkeypatch, case["heap"], [case["static"], case["copy"]], [case["cur"]],
                           area=case["static"] - 1)
    assert ok is True and not out.pending
    assert out.symbols["sBoxCursorPosition"].addr == case["static"]
    assert out.symbols["sBoxCursorArea"].addr == case["static"] - 1
    assert out.symbols["sChooseBoxMenu.curBox"].addr == case["cur"]
    # the block's static pointer and both offsets, so the tools follow the heap
    assert out.symbols["sStorage"].addr == 0x030000F0
    assert out.layouts["PCStorage"]["menu_items"] == 0x40
    assert out.layouts["PCStorage"]["chooser_box"] == case["cur"] - case["heap"][0] - 0x120
    assert "pret symbols" not in out.symbols["sBoxCursorPosition"].evidence      # no tie-break needed


def test_curbox_outside_the_heap_is_dropped(monkeypatch):
    out, ok, _ = _box_run(monkeypatch, VANILLA["heap"], [VANILLA["static"]], [0x02039D00],
                       area=0x02039D78)
    assert ok is False and "0 heap bytes" in out.pending["sChooseBoxMenu.curBox"]


def test_pret_names_the_vanilla_cursor_statics_sCursorPosition_and_sCursorArea():
    from pipeline.rom.symbols import pret_tiebreak
    assert pret_tiebreak(VANILLA_SHA1, "sCursorPosition", [0x02039000, 0x02039D79])[0] == 0x02039D79
    assert pret_tiebreak(VANILLA_SHA1, "sCursorArea", [0x02039000, 0x02039D78])[0] == 0x02039D78


def test_two_static_candidates_on_vanilla_take_the_pret_one(monkeypatch):
    other = 0x02039000
    out, ok, d = _box_run(monkeypatch, VANILLA["heap"], [other, 0x02039D79], [VANILLA["cur"]],
                           area=0x02039D78)
    assert ok is True and out.symbols["sBoxCursorPosition"].addr == 0x02039D79 and out.symbols["sBoxCursorArea"].addr == 0x02039D78


def test_two_static_candidates_on_an_unknown_rom_stay_pending(monkeypatch):
    out, ok, _ = _box_run(monkeypatch, VANILLA["heap"], [0x02039000, 0x02039D79], [VANILLA["cur"]], sha1="0" * 40)
    assert ok is False and "sBoxCursorPosition" in out.pending


def test_no_headers_found_leaves_an_empty_range_so_curbox_is_pending_not_silent(monkeypatch):
    # position: with no heap every candidate is a static; curBox: nothing is inside an empty range, so it gets an
    # explicit pending message (it must not vanish silently)
    out, ok, _ = _box_run(monkeypatch, None, [0x02039D79], [VANILLA["cur"]], headers=False, area=0x02039D78)
    assert ok is False
    assert "0 heap bytes" in out.pending["sChooseBoxMenu.curBox"]
    assert "sChooseBoxMenu.curBox" not in out.symbols


def test_heap_headers_read_the_packed_1_15_2_block_only_for_that_engine():
    """{u16 allocated:1, unused:4, location:11; magic; u32 size:18, location:14; prev; next}."""
    ew, end = _heap_image(0x02000000, [0x40, 0x1000])
    packed = bytearray(ew)
    for h, alloc, size in ((0, 0, 0x40), (0x50, 1, 0x1000)):
        struct.pack_into("<HHI", packed, h, alloc | 0x15 << 1 | 0x2AB << 5, 0xA3A3, size | 0x1234 << 18)
    prof = lambda e: SimpleNamespace(rom_id="t", layout="expansion", mechanics={"engine": f"pokeemerald-expansion {e}"})
    want = {0x02000000: (0, 0x40), 0x02000050: (1, 0x1000)}
    assert heap_headers(bytes(packed), prof("1.15.2")) == want
    for old in (None, prof("1.9.3")):
        assert heap_headers(ew, old) == want and heap_headers(bytes(packed), old) == {}


@pytest.mark.parametrize("areas, want", [
    ([0x0203A000], 0x0203A000),                             # away from position-1: known by what it does
    ([0x0203A000, 0x02039D78], 0x02039D78),                 # position-1 behaves too: preferred
    ([0x0203A000, 0x0203A100], None),
])
def test_area_byte_is_found_by_behaviour_with_position_minus_1_first(monkeypatch, areas, want):
    out, ok, _ = _box_run(monkeypatch, VANILLA["heap"], [0x02039D79], [VANILLA["cur"]], sha1="0" * 40, area=areas)
    if want is None:
        assert not ok and "2 of 2 area byte(s)" in out.pending["sBoxCursorArea"] and "sBoxCursorArea" not in out.symbols
    else:
        assert ok and out.symbols["sBoxCursorArea"].addr == want


# -- sStorage: the one static word that points at the box screen's block ---------------------------------------
def _no_pointer(out, ok):
    assert ok is True and "sStorage" not in out.symbols and "menu_items" not in out.layouts["PCStorage"]
    return out.pending["sStorage"]


def test_two_static_pointers_on_an_unknown_rom_leave_sStorage_pending_the_same_way_each_time(monkeypatch):
    def run():
        return _no_pointer(*_box_run(monkeypatch, VANILLA["heap"], [0x02039D79], [VANILLA["cur"]], sha1="0" * 40,
                                     area=0x02039D78, statics=(0x030000F0, 0x03000200))[:2])
    why = run()
    assert why == run() and "2 static words" in why and "0x030000F0, 0x03000200" in why and "move with the heap" in why


def test_two_static_pointers_on_vanilla_take_prets_and_a_copy_inside_the_heap_does_not_count(monkeypatch):
    from pipeline.rom.symbols import pret_addrs
    pret = next(iter(pret_addrs(VANILLA_SHA1, "sStorage")[1]))
    for statics in ((0x030000F0, pret), (pret,)):
        out, _, _ = _box_run(monkeypatch, VANILLA["heap"], [0x02039D79], [VANILLA["cur"]], area=0x02039D78,
                             statics=statics, copies=(0x02000400,))
        assert out.symbols["sStorage"].addr == pret and "sStorage" not in out.pending


def test_fields_in_different_heap_blocks_give_no_pointer(monkeypatch):
    out, ok, _ = _box_run(monkeypatch, (0x02000000, [0x100, 0x1000, 0x1A000]), [0x02039D79], [VANILLA["cur"]],
                          area=0x02039D78)
    assert "no allocated heap block holds both" in _no_pointer(out, ok)


@pytest.mark.parametrize("party, refused", [(1, True), (2, False), (5, False), (6, True)])
def test_discovery_presses_nothing_unless_the_party_is_two_to_five(monkeypatch, party, refused):
    from pipeline.world.rom_image import RomImage
    drove = []
    monkeypatch.setattr(pc_storage, "_drive", lambda *a: drove.append(1) or False)
    c, out = Overworld(), _ow_found()
    c.iw[PARTYN - IW] = party
    step_pc_storage(c, out, RomImage.from_bytes(rom()[0]), PLACES)
    assert bool(drove) is not refused and c.presses == []
    if refused:
        why = out.pending["pc_storage"]
        assert "two to five" in why and "WITHDRAW with a full party" in why and "pressed nothing" in why
