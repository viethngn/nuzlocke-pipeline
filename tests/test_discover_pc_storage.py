"""pc_storage discovery helpers: ROM text tables, the open Pokémon menu's entry list, cursor bytes (all pure)."""
import struct

from pipeline.rom.charmap import encode_text
from pipeline.rom.discover.pc_storage import (
    find_menu_arrays, find_pc_names, find_text_table, rom_text, stable_follow, step_pc_storage,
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
