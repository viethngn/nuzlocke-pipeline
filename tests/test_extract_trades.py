"""The in-game trade table, found through GetInGameTradeSpeciesInfo's literal pool (follow-up item 5, D-202 item 6)."""
import struct
from pathlib import Path

import pytest

from pipeline.rom.extract.trades import find_ingame_trades
from pipeline.rom.profile import Profile, Symbol
from pipeline.world.rom_image import RomImage

SB1, C = 0x030051B8, 0xFFFFCA76
V8004 = 0x03001010                       # gSpecialVars[4] in the fake table below
ROM = next(iter((Path(__file__).resolve().parent.parent / "roms").glob("seaglass-*/rom/*.gba")), None)


def profile():
    return Profile("t", "", "emerald", "expansion", symbols={"gSaveBlock1Ptr": Symbol(SB1, 4, ["x"])},
                   rom_tables={"species": {"count": 500}})


def entry(species, ot_id, requested):
    e = bytearray(60)
    e[:4] = b"\xbb\xbc\xbd\xff"                                  # a made-up 3-letter nickname
    struct.pack_into("<H", e, 0x0E, species)
    struct.pack_into("<I", e, 0x18, ot_id)
    struct.pack_into("<H", e, 0x38, requested)
    return bytes(e)


def rom(trade_pools, tables=((0x2000, [(11, 12345, 22), (33, 70000, 44)]),)):
    """gSpecialVars at 0x08000100 (named by the variable functions' pool at 0x08001000); each trade pool at
    0x08001100 + 0x100*i; each table's entries at its offset, followed by zeros."""
    data = bytearray(0x4000)
    for k in range(16):
        struct.pack_into("<I", data, 0x100 + 4 * k, 0x03001000 + 4 * k)
    for j, w in enumerate((C, SB1, 0x08000100)):
        struct.pack_into("<I", data, 0x1000 + 4 * j, w)
    for i, words in enumerate(trade_pools):
        for j, w in enumerate(words):
            struct.pack_into("<I", data, 0x1100 + 0x100 * i + 4 * j, w)
    for off, entries in tables:
        for i, e in enumerate(entries):
            data[off + 60 * i:off + 60 * (i + 1)] = entry(*e)
    return RomImage.from_bytes(bytes(data))


def test_the_one_table_in_a_pool_with_gspecialvar_0x8004():
    got = find_ingame_trades(rom([[V8004, 0x08002000, 0x03005000], [V8004, 0x08000300]]), profile())
    assert got["addr"] == "0x08002000"
    assert got["trades"] == [{"index": 0, "species": 11, "ot_id": 12345, "requested_species": 22},
                             {"index": 1, "species": 33, "ot_id": 70000, "requested_species": 44}]


def test_two_tables_or_none_refuse():
    two = ((0x2000, [(11, 12345, 22)]), (0x3000, [(5, 9, 6)]))
    assert "not_found" in find_ingame_trades(rom([[V8004, 0x08002000], [V8004, 0x08003000]], two), profile())
    assert "not_found" in find_ingame_trades(rom([[V8004, 0x08000300]]), profile())
    assert "not_found" in find_ingame_trades(rom([[0x03001014, 0x08002000]]), profile())    # gSpecialVar_0x8005


@pytest.mark.skipif(ROM is None, reason="Seaglass ROM not present")
def test_seaglass():
    from pipeline.rom.profile import load_profile
    got = find_ingame_trades(RomImage(ROM), load_profile(ROM.parent.parent.name))
    assert got.get("addr") == "0x08A3DB30", got
    assert sorted(t["ot_id"] for t in got["trades"]) == [38726, 46285, 73996, 91481]
