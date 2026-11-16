import struct
from types import SimpleNamespace

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.extract import learnsets as ls
from pipeline.rom.extract.output import Report
from pipeline.rom.profile import Profile
from pipeline.world.rom_image import ROM_BASE, RomImage

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")


def a(off):
    return ROM_BASE + off


def test_split_tm_tutor():
    assert ls.split_teachable([5, 7, 9, 11], {5, 9}) == ([5, 9], [7, 11])


def test_teachable_split_tm_tutor():
    buf = bytearray(0x1000)
    # items: stride 0x54; item 0 key item, items 1 and 2 are TMs teaching moves 5 and 9
    for i, (pocket, mv) in enumerate([(5, 0), (3, 5), (3, 9)]):
        struct.pack_into("<B", buf, 0x100 + i * 0x54 + 45, pocket)
        struct.pack_into("<H", buf, 0x100 + i * 0x54 - 16, mv)
    # species: stride 0x20, ids 0..2 (2 = unused id, blank name); teachable pointer at +0x10
    struct.pack_into("<I", buf, 0x200 + 0x20 + 0x10, a(0x400))
    struct.pack_into("<3H", buf, 0x400, 5, 7, 0xFFFF)
    rom = RomImage.from_bytes(bytes(buf))
    prof = Profile("t", "s", "pokeemerald", "expansion", rom_tables={
        "species": {"addr": a(0x200), "stride": 0x20, "count": 3, "fields": {"teachableLearnset": 0x10}},
        "items": {"addr": a(0x100), "stride": 0x54, "count": 3}})
    tables = SimpleNamespace(
        profile=prof, _t=lambda n: (a(0x200), 0x20, 3),
        species=lambda i: SimpleNamespace(name="" if i == 2 else f"S{i}"),
        move=lambda m: SimpleNamespace(name=f"M{m}"),
        learnset=lambda i: [(1, 5)], evolutions=lambda i: [])
    ctx = SimpleNamespace(rom=rom, profile=prof, tables=tables, report=Report())
    out = ls.decode_learnsets(ctx)
    assert set(out) == {"1"}
    e = out["1"]
    assert e["teachable"] == [5, 7] and e["tm"] == [5] and e["tutor"] == [7]
    assert e["teachable_names"] == ["M5", "M7"] and e["level_up"] == [[1, 5, "M5"]]


@needs_rom
def test_seaglass_learnsets():
    from pipeline.rom.profile import load_profile
    from pipeline.rom.tables import RomTables
    prof = load_profile(SEAGLASS)
    rom = RomImage(ROM_FILE)
    ctx = SimpleNamespace(rom=rom, profile=prof, tables=RomTables(rom, prof), report=Report())
    out = ls.decode_learnsets(ctx)
    assert prof.rom_tables["species"]["fields"]["teachableLearnset"] == 0x90
    tor = next(v for v in out.values() if v["name"].lower() == "torchic")
    names = [m[2] for m in tor["level_up"][:4]]
    assert tor["level_up"][0][0] == 1 and "Scratch" in names and "Growl" in names
    assert tor["tm"] and len(tor["teachable"]) == len(tor["tm"]) + len(tor["tutor"])
    assert len(out) > 400


def test_tm_move_read_from_own_struct():
    from pipeline.rom.extract.items import tm_moves
    buf = bytearray(0x400)
    # name-anchored entries: item 0 is a TM (move 7), item 1 is a TM (move 9); the NEXT item's
    # secondaryId (name+0x44 of the previous) must not be used
    for i, mv in enumerate([7, 9]):
        struct.pack_into("<B", buf, 0x100 + i * 0x54 + 45, 3)
        struct.pack_into("<H", buf, 0x100 + i * 0x54 - 16, mv)
    prof = Profile("t", "s", "pokeemerald", "expansion",
                   rom_tables={"items": {"addr": a(0x100), "stride": 0x54, "count": 2}})
    assert tm_moves(RomImage.from_bytes(bytes(buf)), SimpleNamespace(profile=prof)) == {0: 7, 1: 9}


@needs_rom
def test_seaglass_hm_moves():
    from pipeline.rom.extract.items import tm_moves
    from pipeline.rom.profile import load_profile
    from pipeline.rom.tables import RomTables
    prof = load_profile(SEAGLASS)
    rom = RomImage(ROM_FILE)
    t = RomTables(rom, prof)
    tm = tm_moves(rom, t)
    mv = lambda item: t.move(tm[t.item_id(item)]).name
    assert [mv(f"HM0{i}") for i in (1, 3, 7)] == ["Cut", "Surf", "Waterfall"]
    assert mv("TM01") == "Focus Punch"
