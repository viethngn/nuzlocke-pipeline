"""sb1.vars: the game variables' offset in SaveBlock1, read from the variable getter/setter pools."""
import struct
from pathlib import Path

import pytest

from pipeline.rom.extract.vars import VARS_COUNT, find_vars_symbol
from pipeline.rom.profile import Profile, Symbol
from pipeline.world.rom_image import RomImage

SB1 = 0x030051B8
FLAGS = (0x13C0, 300)           # flags end 0x14EC
C_OK = (0x14EC // 2 - 0x4000) & 0xFFFFFFFF      # 0xFFFFCA76: id + C, times 2, is the offset
ROM = next(iter((Path(__file__).resolve().parent.parent / "roms").glob("seaglass-*/rom/*.gba")), None)


def profile(flags=FLAGS):
    return Profile("t", "", "emerald", "expansion",
                   symbols={"gSaveBlock1Ptr": Symbol(SB1, 4, ["x"]), "sb1.flags": Symbol(*flags, ["x"])})


def rom(pools):
    """A ROM with a 16-entry IWRAM pointer table at 0x08000100 (and a second at 0x08000200), and each pool's
    words at 0x08001000 + 0x100*i."""
    data = bytearray(0x4000)
    for base in (0x100, 0x200):
        for k in range(16):
            struct.pack_into("<I", data, base + 4 * k, 0x03001000 + 4 * k)
    for i, words in enumerate(pools):
        for j, w in enumerate(words):
            struct.pack_into("<I", data, 0x1000 + 0x100 * i + 4 * j, w)
    return RomImage.from_bytes(bytes(data))


def test_one_table_and_one_constant_give_the_flags_end():
    # [SB1, C_OK]: no table near, not a pool; 0xFFFFC000 eight words on is a neighbouring function's pool
    pools = [[C_OK, SB1, 0x08000100], [SB1, C_OK], [C_OK, SB1, 0x08000100, 0xFFFF8000, 0, 0, 0, 0, 0, 0xFFFFC000]]
    got = find_vars_symbol(rom(pools), profile())
    assert got["addr"] == "0x000014EC" and got["size"] == 2 * VARS_COUNT
    assert any("0xFFFFCA76" in e for e in got["evidence"])


def test_a_second_constant_refuses():
    pools = [[C_OK, SB1, 0x08000100], [SB1, 0x08000100, 0xFFFFCA80]]
    assert "not_found" in find_vars_symbol(rom(pools), profile())


def test_a_second_table_refuses():
    pools = [[C_OK, SB1, 0x08000100], [SB1, 0x08000200, C_OK]]
    assert "not_found" in find_vars_symbol(rom(pools), profile())


def test_an_offset_off_the_flags_end_refuses():
    pools = [[C_OK, SB1, 0x08000100]]
    got = find_vars_symbol(rom(pools), profile(flags=(0x1270, 300)))
    assert "not_found" in got and "0x14EC" in got["not_found"]


def test_no_pool_refuses():
    assert "not_found" in find_vars_symbol(rom([[SB1, C_OK]]), profile())


@pytest.mark.skipif(ROM is None, reason="Seaglass ROM not present")
def test_seaglass():
    from pipeline.rom.profile import load_profile
    got = find_vars_symbol(RomImage(ROM), load_profile(ROM.parent.parent.name))
    assert got["addr"] == "0x000014EC", got


VANILLA = next(iter((Path(__file__).resolve().parent.parent / "roms").glob("emerald-us-*/rom/*.gba")), None)


@pytest.mark.skipif(VANILLA is None, reason="vanilla Emerald ROM not present")
def test_vanilla_folded_constant():
    # vanilla GetVarPointer folds the offset: base + 2 * id + K, K = 0xFFFF939C
    p = Profile("t", "", "emerald", "vanilla", symbols={"gSaveBlock1Ptr": Symbol(0x03005D8C, 4, ["x"]),
                                                       "sb1.flags": Symbol(0x1270, 300, ["x"])})
    got = find_vars_symbol(RomImage(VANILLA), p)
    assert got["addr"] == "0x0000139C" and got["size"] == 2 * VARS_COUNT, got
    assert any("0xFFFF939C" in e for e in got["evidence"])


@pytest.mark.skipif(ROM is None, reason="Seaglass ROM not present")
def test_seaglass_matches_its_profile():
    import json
    from pipeline.rom.profile import load_profile
    got = find_vars_symbol(RomImage(ROM), load_profile(ROM.parent.parent.name))
    want = json.loads((ROM.parent.parent / "profile.json").read_text())["symbols"]["sb1.vars"]
    assert got == want
