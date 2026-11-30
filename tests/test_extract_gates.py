"""Rotating gates: the engine tables found by their bytes, the puzzles through the loaders' map-key compares."""
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from pipeline.rom.extract.gates import PUSH, _patterns, find_gate_puzzles, find_gate_tables
from pipeline.rom.extract.maps import list_maps
from pipeline.rom.profile import load_profile
from pipeline.world.rom_image import RomImage

ROM = next(iter((Path(__file__).resolve().parent.parent / "roms").glob("seaglass-*/rom/*.gba")), None)
W = 0x02001000          # made-up config word (EWRAM)
SB1 = 0x03001234        # made-up gSaveBlock1Ptr
CFG, CFG2 = 0x08003000, 0x08003400
GATES = [(2, 3, 5, 1), (7, 4, 0, 2), (1, 9, 3, 0)]
MAPS = [SimpleNamespace(group=12, num=1, header_addr=0x08002000), SimpleNamespace(group=14, num=1, header_addr=0x08002000)]


def _loader(data, base, count, cfg, key_imm=0x86, extra_mov=False):
    """At `base`: ldr r3,=SB1; ldr r3,[r3]; mov r2,#4; ldrsh r3,[r3,r2]; mov r2,#key_imm; lsl r2,#1; cmp r3,r2;
    beq L; bx lr; nop; L: [mov r1,#5;] mov r3,#count; ldr r2,=cfg; bx lr; nop; then the pool SB1, cfg, W."""
    code = [None, 0x681B, 0x2204, 0x5E9B, 0x2200 | key_imm, 0x0052, 0x4293, 0xD001, 0x4770, 0x46C0,
            *([0x2105] if extra_mov else []), 0x2300 | count, None, 0x4770, 0x46C0]
    pool = base + (2 * len(code) + 3 & ~3)
    ldr_cfg = 2 * code.index(None, 1)
    code[0] = 0x4B00 | (pool - (base + 4 & ~3)) // 4
    code[ldr_cfg // 2] = 0x4A00 | (pool + 4 - (base + ldr_cfg + 4 & ~3)) // 4
    struct.pack_into(f"<{len(code)}H", data, base - 0x08000000, *code)
    struct.pack_into("<III", data, pool - 0x08000000, SB1, cfg, W)


def rom(gates=GATES, layout_twice=False, second=None, extra_mov=False, two_words=False, cfg2_gates=None):
    data = bytearray(0x4000)
    tables = b"".join(_patterns().values())     # push N S W E, swept cw, acw, arm layout
    data[0x100:0x100 + len(tables)] = tables
    arm = 0x08000100 + len(tables) - 96
    struct.pack_into("<III", data, 0x800, arm, W, 0x02002000 if two_words else 0)    # a CanRotate-like pool
    _loader(data, 0x08001000, len(gates), CFG, extra_mov=extra_mov)
    if second:      # (count, cfg, key_imm) of a second loader
        _loader(data, 0x08001100, *second)
    struct.pack_into("<I", data, 0x2000, 0x08002100)        # map header -> layout 20 x 25
    struct.pack_into("<ii", data, 0x2100, 20, 25)
    for base, gs in ((0x3000, gates), (0x3400, cfg2_gates or [])):
        for i, g in enumerate(gs):
            struct.pack_into("<hhBBH", data, base + 8 * i, *g[:4], g[4] if len(g) > 4 else 0)
    if layout_twice:
        data[0x3800:0x3800 + 96] = tables[-96:]
    return RomImage.from_bytes(bytes(data))


def puzzles(r):
    return find_gate_puzzles(r, find_gate_tables(r), MAPS)


def test_tables_and_a_three_gate_puzzle_are_found():
    r = rom()
    t = find_gate_tables(r)
    assert t["addrs"]["arm_layout"] == "0x08000180" and len(t["swept_cw"]) == 8
    assert [bytes(p) for p in t["push"]] == [PUSH["south"], PUSH["north"], PUSH["west"], PUSH["east"]]  # push[dir-1]
    got = find_gate_puzzles(r, t, MAPS)
    p = got["puzzles"]["12.1"]
    assert [(*g["at"], g["shape"], g["orientation"]) for g in p["gates"]] == GATES
    assert p["orientation_vars"]["var"] == 0x4000 and got["refused"] == [] and got["unread_loaders"] == []


def test_a_table_found_twice_is_refused():
    t = find_gate_tables(rom(layout_twice=True))
    assert "arm_layout found 2 times" in t["not_found"]
    assert "not_found" in find_gate_puzzles(rom(), t, MAPS)


def test_two_common_ewram_words_are_refused():
    assert "share 2 EWRAM words" in puzzles(rom(two_words=True))["not_found"]


@pytest.mark.parametrize("bad, why", [((20, 3, 0, 0), "gate(s) [3]"), ((1, 1, 0, 4), "gate(s) [3]"),
                                      ((1, 1, 0, 0, 1), "gate(s) [3]"), ((1, 1, 12, 0), "gate(s) [3]")])
def test_a_bad_gate_refuses_the_puzzle_as_unknown(bad, why):
    # outside the map, orientation 4, nonzero padding, shape past the layout
    got = puzzles(rom(gates=GATES + [bad]))
    assert why in got["puzzles"]["12.1"]["refused"] and "gates" not in got["puzzles"]["12.1"]


def test_loaders_that_disagree_refuse_that_map():
    got = puzzles(rom(second=(2, CFG, 0x86)))
    assert "loaders disagree on map 12.1" in got["puzzles"]["12.1"]["refused"]


def test_one_config_for_two_maps_is_named():
    got = puzzles(rom(second=(3, CFG, 0x87)))       # 0x87 << 1 = 0x010E: map 14.1
    assert all("loaded for maps ['12.1', '14.1']" in got["puzzles"][m]["refused"] for m in ("12.1", "14.1"))


def test_a_second_puzzle_on_its_own_config():
    got = puzzles(rom(second=(1, CFG2, 0x87), cfg2_gates=[(4, 4, 7, 3)]))
    assert got["puzzles"]["14.1"]["gates"] == [{"at": [4, 4], "shape": 7, "orientation": 3}]


def test_two_count_movs_in_one_block_leave_the_load_unread():
    got = puzzles(rom(extra_mov=True))
    assert "not_found" in got


def test_an_unread_loader_beside_a_read_one_is_listed():
    got = puzzles(rom(second=(1, CFG2, 0x87), cfg2_gates=[(4, 4, 7, 3)], extra_mov=True))
    assert "14.1" in got["puzzles"] and "12.1" not in got["puzzles"]
    assert [u["config"] for u in got["unread_loaders"]] == ["0x08003000"] and got["refused"]


@pytest.mark.skipif(ROM is None, reason="needs the Seaglass ROM")
def test_real_rom_puzzles():
    r = RomImage(ROM)
    got = find_gate_puzzles(r, find_gate_tables(r), list_maps(r, load_profile(ROM.parent.parent.name)))
    assert {m: len(p["gates"]) for m, p in got["puzzles"].items()} == {"12.1": 8, "29.8": 11}
    assert [(*g["at"], g["shape"], g["orientation"]) for g in got["puzzles"]["12.1"]["gates"]] == [
        (6, 7, 5, 1), (9, 15, 5, 2), (3, 19, 5, 1), (2, 6, 4, 1), (9, 12, 4, 0), (6, 23, 4, 0), (12, 22, 4, 0),
        (6, 3, 3, 2)]
    assert got["unread_loaders"] == [] and got["refused"] == []
