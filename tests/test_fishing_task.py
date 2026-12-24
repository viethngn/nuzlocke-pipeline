"""rom/fishing_task.py on a synthetic 1.15.2 ROM: the chain texts -> steps -> task -> printer list, all or nothing."""
import struct

import pytest

from pipeline.rom.charmap import encode_text
from pipeline.rom.fishing_task import TEXTS, record_fishing
from pipeline.rom.layout import load_layout
from pipeline.rom.profile import Profile
from pipeline.world.rom_image import ROM_BASE, RomImage

TABLE, STEPS, TASK, START, WALK, WALK2, TEXT = 0x100, 0x400, 0xC00, 0xD00, 0xE00, 0xE80, 0x1000   # ROM offsets
G_TASKS, HEAD = 0x03006140, 0x0203BFC0


def _profile(engine="pokeemerald-expansion 1.15.2"):
    return Profile("t", "", "pokeemerald", "expansion", mechanics={"engine": engine})


S = load_layout(_profile()).structs


def _w(rom, off, *words):
    struct.pack_into(f"<{len(words)}I", rom, off, *words)


def _bl(rom, at, to):
    d = to - at - 4
    struct.pack_into("<HH", rom, at, 0xF000 | d >> 12 & 0x7FF, 0xF800 | d >> 1 & 0x7FF)


def _walker(rom, at, head):
    """IsTextPrinterActiveOnWindow: ldr r0, =head-8; ldr r1, [r0, #8]; ldr r1, [r1, #nextPrinter]."""
    struct.pack_into("<HHH", rom, at, 0x4807, 0x6881, 0x6809 | S["text_printer"]["next"] // 4 << 6)
    _w(rom, at + 0x20, head - 8)


def build() -> bytearray:
    rom = bytearray(0x2000)
    n = S["fishing"]["end_no_mon"] + 1
    _w(rom, TABLE, *(ROM_BASE + STEPS + 0x40 * i | 1 for i in range(n)))
    at = TEXT
    for step, text in TEXTS.items():
        raw = encode_text(text)
        rom[at:at + len(raw)] = raw
        _w(rom, STEPS + 0x40 * S["fishing"][step] + 0x20, ROM_BASE + at)
        at += len(raw)
    _w(rom, TASK + 0x20, ROM_BASE + TABLE, G_TASKS)
    _w(rom, START + 0x20, ROM_BASE + TASK | 1, G_TASKS)
    _bl(rom, STEPS + 0x40 * (n - 1), WALK)
    _walker(rom, WALK, HEAD)
    return rom


def test_the_whole_chain_writes_the_four_entries():
    p = _profile()
    assert record_fishing(p, RomImage.from_bytes(bytes(build()))) is None
    assert (p.symbols["sFirstTextPrinter"].addr, p.symbols["gTasks"].addr, p.symbols["gTasks"].size) == (HEAD, G_TASKS, 640)
    assert (p.layouts["TextPrinter"]["current_char"], p.layouts["TextPrinter"]["next"]) == (0, 44)
    f = p.layouts["Fishing"]
    assert (f["task_func"], f["bite_steps"], f["step"], f["active"]) == (ROM_BASE + TASK | 1, [8, 9], 8, 4)


def _second_table(rom):
    rom[0x200:0x200 + 72] = rom[TABLE:TABLE + 72]


def _no_text(rom):
    rom[TEXT] = 0


def _second_task_word(rom):                        # another RAM word beside both uses: which is gTasks?
    _w(rom, TASK + 0x28, 0x03001000)
    _w(rom, START + 0x28, 0x03001000)


def _no_start(rom):
    _w(rom, START + 0x20, 0)


def _second_list(rom):
    _bl(rom, STEPS + 0x40 * S["fishing"]["end_no_mon"] + 4, WALK2)
    _walker(rom, WALK2, HEAD + 0x10)


def _no_list(rom):
    _w(rom, WALK, 0)


@pytest.mark.parametrize("damage, why", [
    (_second_table, "2 tables"), (_no_text, "0 tables"), (_second_task_word, "2 functions"), (_no_start, "0 functions"),
    (_second_list, "2 addresses"), (_no_list, "0 addresses")])
def test_one_link_not_unique_leaves_all_pending_and_writes_nothing(damage, why):
    rom, p = build(), _profile()
    damage(rom)
    assert record_fishing(p, RomImage.from_bytes(bytes(rom))).startswith(why)
    assert p.symbols == {} and p.layouts == {}


def test_an_engine_with_the_printer_array_has_nothing_to_find():
    p = _profile("pokeemerald-expansion 1.9.3")
    assert record_fishing(p, None) is None and p.symbols == {} and p.layouts == {}
