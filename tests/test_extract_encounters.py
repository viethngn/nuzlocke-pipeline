import struct
from types import SimpleNamespace

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.extract import encounters as enc
from pipeline.rom.extract.maps import MapInfo
from pipeline.rom.extract.output import Report
from pipeline.rom.profile import Profile
from pipeline.world.rom_image import ROM_BASE, RomImage

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")

HDR = 0x100          # header array
STRIDE = 24


def a(off):
    return ROM_BASE + off


def _maps():
    return [MapInfo(0, 16, 0, 16, "Route 101", 0, 0), MapInfo(0, 17, 0, 17, "Route 102", 0, 0)]


def _slots(buf, off, species, lo=2, hi=3):
    for i, sp in enumerate(species):
        struct.pack_into("<BBH", buf, off + 4 * i, lo, hi, sp)


def build(bad_second=False, garbage_after=True):
    buf = bytearray(0x2000)
    _slots(buf, 0x400, range(1, 13))                      # land slots
    struct.pack_into("<BxxxI", buf, 0x440, 20, a(0x400))  # land info
    _slots(buf, 0x500, range(1, 11), 5, 30)               # fishing slots
    struct.pack_into("<BxxxI", buf, 0x540, 30, a(0x500))
    struct.pack_into("<BBH5I", buf, HDR, 0, 16, 0, a(0x440), 0, 0, 0, a(0x540))
    second = 0x7F000000 if bad_second else a(0x440)
    struct.pack_into("<BBH5I", buf, HDR + STRIDE, 0, 17, 0, second, 0, 0, 0, 0)
    struct.pack_into("<BBH5I", buf, HDR + 2 * STRIDE, 0xFF, 0xFF, 0, 0, 0, 0, 0, 0)
    if garbage_after:
        struct.pack_into("<BBH5I", buf, HDR + 3 * STRIDE, 0, 16, 0, a(0x440), 0, 0, 0, 0)
    return RomImage.from_bytes(bytes(buf))


def ctx_for(rom, found):
    prof = Profile("t", "sha", "pokeemerald", "expansion", rom_tables={"wild_headers": found})
    tables = SimpleNamespace(species=lambda i: SimpleNamespace(name=f"S{i}"))
    return SimpleNamespace(rom=rom, profile=prof, tables=tables, report=Report(),
                           data={"maps": _maps()})


def test_decode_wild_synthetic():
    rom = build()
    found = enc.find_wild_headers(rom, _maps())
    assert found["addr"] == a(HDR) and found["stride"] == STRIDE and found["count"] == 2
    ctx = ctx_for(rom, found)
    out = enc.decode_encounters(ctx)
    r = out["0.16"]
    assert r["map_name"] == "Route 101" and r["mapsec"] == 16
    land = r["methods"]["land"]
    assert land["rate"] == 20 and [s["chance"] for s in land["slots"]] == enc.LAND_CHANCES
    assert land["slots"][0] == {"species": 1, "species_name": "S1", "min": 2, "max": 3, "chance": 20}
    assert [s["species"] for s in r["methods"]["old_rod"]["slots"]] == [1, 2]
    assert [s["chance"] for s in r["methods"]["old_rod"]["slots"]] == [70, 30]
    assert [s["species"] for s in r["methods"]["good_rod"]["slots"]] == [3, 4, 5]
    assert [s["chance"] for s in r["methods"]["good_rod"]["slots"]] == [60, 20, 20]
    assert [s["chance"] for s in r["methods"]["super_rod"]["slots"]] == [40, 40, 15, 4, 1]
    assert r["methods"]["super_rod"]["rate"] == 30
    assert "water" not in r["methods"]


def test_wild_table_ends_at_terminator():
    rom = build(garbage_after=True)
    ctx = ctx_for(rom, enc.find_wild_headers(rom, _maps()))
    assert set(enc.decode_encounters(ctx)) == {"0.16", "0.17"}
    assert not ctx.report.undecoded_items


def test_wild_header_pointer_outside_rom_ends_table():
    rom = build(bad_second=True)
    ctx = ctx_for(rom, {"addr": a(HDR), "stride": STRIDE, "count": 2})
    out = enc.decode_encounters(ctx)
    assert set(out) == {"0.16"}
    assert any(k == "wild_header" for k, _, _ in ctx.report.undecoded_items)


def test_duplicate_headers_become_variants_and_hidden_note():
    rom = build(garbage_after=False)
    buf = bytearray(rom.bytes_at(ROM_BASE, len(rom)))
    # entries: 0.16, 0.17, 0.16 (variant), terminator; hidden table on the variant
    _slots(buf, 0x600, [1, 2, 3])
    struct.pack_into("<BxxxI", buf, 0x640, 0, a(0x600))
    struct.pack_into("<BBH5I", buf, HDR + 2 * STRIDE, 0, 16, 0, a(0x440), 0, 0, a(0x640), 0)
    struct.pack_into("<BBH5I", buf, HDR + 3 * STRIDE, 0xFF, 0xFF, 0, 0, 0, 0, 0, 0)
    rom = RomImage.from_bytes(bytes(buf))
    ctx = ctx_for(rom, {"addr": a(HDR), "stride": STRIDE, "count": 3})
    out = enc.decode_encounters(ctx)
    v = out["0.16"]["variants"]
    assert [x["index"] for x in v] == [0, 1]
    assert v[0]["methods"] is out["0.16"]["methods"] and "hidden" not in v[0]["methods"]
    h = v[1]["methods"]["hidden"]
    assert h["note"] == enc.HIDDEN_NOTE and all(s["chance"] is None for s in h["slots"])
    assert "variants" not in out["0.17"] and not ctx.report.undecoded_items


def test_find_wild_headers_none():
    assert enc.find_wild_headers(RomImage.from_bytes(bytes(0x1000)), _maps()) is None


@needs_rom
def test_seaglass_route101():
    from pipeline.rom.extract.maps import list_maps
    from pipeline.rom.profile import load_profile
    from pipeline.rom.tables import RomTables

    prof = load_profile(SEAGLASS)
    rom = RomImage(ROM_FILE)
    maps = list_maps(rom, prof)
    found = enc.find_wild_headers(rom, maps)
    assert found and found["count"] > 50
    prof.rom_tables["wild_headers"] = found
    ctx = SimpleNamespace(rom=rom, profile=prof, tables=RomTables(rom, prof), report=Report(),
                          data={"maps": maps})
    out = enc.decode_encounters(ctx)
    land = out["0.16"]["methods"]["land"]
    names = {s["species_name"] for s in land["slots"]}
    assert {"Zigzagoon", "Wurmple"} <= names
    assert sum(s["chance"] for s in land["slots"]) == 100
