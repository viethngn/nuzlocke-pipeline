import json
import struct

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.charmap import encode_text
from pipeline.rom.profile import Profile
from pipeline.world.rom_image import ROM_BASE, RomImage

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")


def a(off):
    return ROM_BASE + off


class Builder:
    def __init__(self, size=0x8000):
        self.buf = bytearray(size)

    def put(self, off, fmt, *v):
        struct.pack_into("<" + fmt, self.buf, off, *v)

    def text(self, off, s):
        b = encode_text(s)
        self.buf[off:off + len(b)] = b

    def header(self, off, layout_off, mapsec, events=0, w=20, h=10):
        self.put(layout_off, "ii", w, h)
        self.put(off, "II", a(layout_off), a(events) if events else 0)
        self.put(off + 8, "I", a(0x7000))            # mapScripts
        self.put(off + 0x14, "B", mapsec)

    def rom(self):
        return RomImage.from_bytes(bytes(self.buf))


def build_maps(case="upper"):
    b = Builder()
    # gMapGroups @0x100: two groups; group0 has 2 maps, group1 has 1 map
    b.put(0x100, "II", a(0x200), a(0x220))
    b.put(0x200, "II", a(0x1000), a(0x1100))
    b.put(0x220, "I", a(0x1200))
    b.header(0x1000, 0x2000, mapsec=0, events=0x3000)
    b.header(0x1100, 0x2100, mapsec=1)
    b.header(0x1200, 0x2200, mapsec=2)
    # decoy pointer array: pointers to arrays of pointers whose "layout" is not a layout
    b.put(0x400, "II", a(0x420), a(0x440))
    b.put(0x420, "I", a(0x460))
    b.put(0x440, "I", a(0x470))
    b.put(0x460, "II", 0xDEADBEEF, 0)               # header with bad layout ptr
    b.put(0x470, "II", a(0x2300), 0)
    b.put(0x2300, "ii", 5000, 5)                    # width out of range
    # region map entries @0x4000, stride 8
    lr, ol, r1 = (("LITTLEROOT TOWN", "OLDALE TOWN", "ROUTE 101") if case == "upper"
                  else ("Littleroot Town", "Oldale Town", "Route 101"))
    b.text(0x5000, lr)
    b.text(0x5020, ol)
    b.text(0x5040, r1)
    for i, off in enumerate((0x5000, 0x5020, 0x5040)):
        b.put(0x4000 + 8 * i, "BBBB", i, 2, 1, 1)
        b.put(0x4000 + 8 * i + 4, "I", a(off))
    return b


def test_find_map_groups_synthetic():
    from pipeline.rom.extract.maps import find_map_groups
    rom = build_maps().rom()
    r = find_map_groups(rom)
    assert r["addr"] == ROM_BASE + 0x100
    assert r["groups"] == [2, 1]
    assert r["evidence"]


def test_find_map_groups_none():
    from pipeline.rom.extract.maps import find_map_groups
    assert find_map_groups(Builder().rom()) is None


@pytest.mark.parametrize("case", ["upper", "title"])
def test_region_map_names_synthetic(case):
    from pipeline.rom.extract.maps import find_region_map_names
    r = find_region_map_names(build_maps(case).rom())
    assert r["addr"] == ROM_BASE + 0x4000 and r["stride"] == 8 and r["count"] == 3
    assert r["evidence"]


def test_region_map_index_anchor_is_validated():
    from pipeline.rom.extract.maps import find_region_map_names
    find = lambda b: find_region_map_names(b.rom(), ["OLDALE TOWN", "ROUTE 101"], 1)     # noqa: E731
    r = find(build_maps())
    assert r["addr"] == ROM_BASE + 0x4000 and r["count"] == 3
    b = build_maps()
    b.put(0x4000, "BBBB", 30, 2, 1, 1)                 # entry 0 off the 28x15 region map
    assert "off the 28x15 region map" in find(b)["not_found"]
    b = build_maps()
    b.put(0x4004, "I", a(0x6000))                      # entry 0's name pointer is not a name
    b.put(0x6000, "I", 0)
    assert "neither NULL nor a name" in find(b)["not_found"]
    b = build_maps()
    b.put(0x4004, "I", 0)                              # a NULL name is fine
    assert find(b)["addr"] == ROM_BASE + 0x4000
    b.put(0x1100 + 0x14, "B", 5)                       # no map header has mapsec 1
    assert "no map header has mapsec 1" in find(b)["not_found"]


def test_list_maps_mapsec():
    from pipeline.rom.extract.maps import find_map_groups, find_region_map_names, list_maps
    rom = build_maps().rom()
    g, n = find_map_groups(rom), find_region_map_names(rom)
    prof = Profile("t", "sha", "pokeemerald", "expansion", rom_tables={
        "map_groups": {**g, "addr": f"0x{g['addr']:08X}"},
        "region_map_names": {**n, "addr": f"0x{n['addr']:08X}"}})
    maps = list_maps(rom, prof)
    assert [(m.group, m.num, m.mapsec, m.mapsec_name) for m in maps] == [
        (0, 0, 0, "Littleroot Town"), (0, 1, 1, "Oldale Town"), (1, 0, 2, "Route 101")]
    assert maps[0].header_addr == ROM_BASE + 0x1000 and maps[0].events_ptr == ROM_BASE + 0x3000
    assert maps[0].scripts_ptr == ROM_BASE + 0x7000 and maps[1].events_ptr == 0


def test_tables_merges_rom_tables(tmp_path, monkeypatch):
    from pipeline import cli, paths
    import pipeline.rom.profile as pm
    import pipeline.rom.tables as tm
    monkeypatch.setattr(cli, "rom_dir", lambda i: tmp_path)
    monkeypatch.setattr(pm, "rom_dir", lambda i: tmp_path)
    (tmp_path / "rom").mkdir()
    (tmp_path / "rom" / "x.gba").write_bytes(bytes(0x100))
    pm.save_profile(Profile("t", "sha", "pokeemerald", "expansion",
                            rom_tables={"map_groups": {"addr": "0x08000100", "groups": [1]}}))
    monkeypatch.setattr(tm, "discover_tables", lambda rom: {"species": {
        "addr": "0x1", "stride": 1, "count": 1}})
    cli.cmd_tables(type("A", (), {"rom_id": "t"})())
    tables = pm.load_profile("t").rom_tables
    assert "map_groups" in tables and "species" in tables


def test_extract_refuses_an_unsupported_layout(tmp_path, monkeypatch, capsys):
    import pipeline.rom.extract as ex
    import pipeline.rom.profile as pm
    monkeypatch.setattr(pm, "rom_dir", lambda i: tmp_path)
    monkeypatch.setattr(ex, "rom_dir", lambda i: tmp_path)
    pm.save_profile(Profile("t", "sha", "pokeemerald", "firered"))   # vanilla is supported since M6
    assert ex.run_extract("t", None) == 2
    assert "extraction supports the expansion layout only (M6 adds others)" in capsys.readouterr().err


def test_steps_dependency_order(monkeypatch):
    import pipeline.rom.extract as ex
    ran = []
    monkeypatch.setattr(ex, "STEPS", {
        "maps": ex.Step(lambda c: ran.append("maps"), deps=[]),
        "trainers": ex.Step(lambda c: ran.append("trainers"), deps=["maps"]),
        "encounters": ex.Step(lambda c: ran.append("encounters"), deps=["maps"])})
    assert ex.plan(["trainers"]) == ["maps", "trainers"]
    assert ex.plan(None) == ["maps", "trainers", "encounters"]
    assert ex.plan(["encounters", "trainers"]) == ["maps", "trainers", "encounters"]


def test_report_sections_and_atomic_json(tmp_path, monkeypatch):
    import pipeline.rom.extract.output as out
    monkeypatch.setattr(out, "rom_dir", lambda i: tmp_path)
    p = out.write_json("t", "maps", [{"a": 1}])
    assert p == tmp_path / "extracted" / "maps.json" and json.loads(p.read_text()) == [{"a": 1}]
    r = out.Report()
    r.table("maps", {"count": 3, "evidence": ["e"]})
    r.needs_confirmation("pick order")
    r.undecoded("script", 0x08001234, "bad cmd")
    r.check("anchor", True, "ok")
    text = r.write("t").read_text()
    order = [text.index(h) for h in ("Needs confirmation", "Checks", "Tables", "Undecoded")]
    assert order == sorted(order)
    assert "0x08001234" in text and "pick order" in text


@needs_rom
def test_seaglass_map_index():
    from pipeline.rom.extract.maps import list_maps
    from pipeline.rom.profile import load_profile
    prof = load_profile(SEAGLASS)
    rom = RomImage(ROM_FILE)
    maps = list_maps(rom, prof)
    names = {m.mapsec_name for m in maps}
    assert "Littleroot Town" in names and "Route 101" in names
    ev = prof.rom_tables["map_groups"]["evidence"]
    assert any(str(len(maps)) in e for e in ev)
