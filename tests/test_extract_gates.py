"""Rotating gates: the engine tables found by their bytes, the puzzles through the loaders' map-key compares."""
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from pipeline.rom.extract.gates import _patterns, find_gate_puzzles, find_gate_tables
from pipeline.rom.extract.maps import list_maps
from pipeline.rom.profile import load_profile
from pipeline.world.rom_image import RomImage

ROM = next(iter((Path(__file__).resolve().parent.parent / "roms").glob("seaglass-*/rom/*.gba")), None)
W = 0x02001000          # made-up config word (EWRAM)
SB1 = 0x03001234        # made-up gSaveBlock1Ptr
CFG = 0x08003000
GATES = [(2, 3, 5, 1), (7, 4, 0, 2), (1, 9, 3, 0)]
MAPS = [SimpleNamespace(group=12, num=1, header_addr=0x08002000)]


def rom(gates=GATES, layout_twice=False):
    data = bytearray(0x4000)
    tables = b"".join(_patterns().values())     # push N S W E, swept cw, acw, arm layout
    data[0x100:0x100 + len(tables)] = tables
    arm = 0x08000100 + len(tables) - 96
    struct.pack_into("<II", data, 0x800, arm, W)    # a CanRotate-like pool
    # loader: ldr r3,=SB1; ldr r3,[r3]; mov r2,#4; ldrsh r3,[r3,r2]; mov r2,#0x86; lsl r2,#1; cmp r3,r2; beq L;
    # bx lr; nop; L: mov r3,#count; ldr r2,=CFG; bx lr; nop; pool SB1, CFG, W
    code = [0x4B06, 0x681B, 0x2204, 0x5E9B, 0x2286, 0x0052, 0x4293, 0xD001, 0x4770, 0x46C0,
            0x2300 | len(gates), 0x4A02, 0x4770, 0x46C0]
    struct.pack_into(f"<{len(code)}H", data, 0x1000, *code)
    struct.pack_into("<III", data, 0x101C, SB1, CFG, W)
    struct.pack_into("<I", data, 0x2000, 0x08002100)        # map header -> layout 20 x 25
    struct.pack_into("<ii", data, 0x2100, 20, 25)
    for i, g in enumerate(gates):
        struct.pack_into("<hhBBH", data, 0x3000 + 8 * i, *g, 0)
    if layout_twice:
        data[0x3800:0x3800 + 96] = tables[-96:]
    return RomImage.from_bytes(bytes(data))


def test_tables_and_a_three_gate_puzzle_are_found():
    r = rom()
    t = find_gate_tables(r)
    assert t["addrs"]["arm_layout"] == "0x08000180" and len(t["push"]) == 4 and len(t["swept_cw"]) == 8
    got = find_gate_puzzles(r, t, MAPS)
    p = got["puzzles"]["12.1"]
    assert [(*g["at"], g["shape"], g["orientation"]) for g in p["gates"]] == GATES
    assert p["orientation_vars"]["var"] == 0x4000 and got["refused"] == []


def test_a_table_found_twice_is_refused():
    t = find_gate_tables(rom(layout_twice=True))
    assert "arm_layout found 2 times" in t["not_found"]
    assert "not_found" in find_gate_puzzles(rom(), t, MAPS)


def test_a_gate_outside_its_map_refuses_the_puzzle():
    r = rom(gates=GATES + [(20, 3, 0, 0)])
    got = find_gate_puzzles(r, find_gate_tables(r), MAPS)
    assert got["puzzles"] == {} and "gate(s) [3]" in got["refused"][0]


@pytest.mark.skipif(ROM is None, reason="needs the Seaglass ROM")
def test_real_rom_puzzles():
    r = RomImage(ROM)
    got = find_gate_puzzles(r, find_gate_tables(r), list_maps(r, load_profile(ROM.parent.parent.name)))
    assert {m: len(p["gates"]) for m, p in got["puzzles"].items()} == {"12.1": 8, "29.8": 11}
