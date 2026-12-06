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
