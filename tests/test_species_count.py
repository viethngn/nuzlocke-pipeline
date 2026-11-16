import pytest

from pipeline.paths import rom_dir
from pipeline.rom.charmap import encode_text
from pipeline.rom.profile import Profile
from pipeline.rom.tables import RomTables, discover_tables
from pipeline.world.rom_image import ROM_BASE, RomImage

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")
STRIDE = 0xD0


def _name(buf, off, s):
    b = encode_text(s)
    buf[off:off + len(b)] = b


def _species_rom(gap, tail):
    """id 0 blank, 1 BULBASAUR, 2 IVYSAUR, `gap` blank entries, then `tail`."""
    buf = bytearray(0x400 + STRIDE * (gap + 6))
    _name(buf, 0x400 + STRIDE + 0x2C, "BULBASAUR")
    _name(buf, 0x400 + STRIDE * 2 + 0x2C, "IVYSAUR")
    off = 0x400 + STRIDE * (3 + gap) + 0x2C
    if tail == "name":
        _name(buf, off, "BUDEW")
    elif tail == "garbage":
        buf[off:off + 13] = bytes([0x8B, 0x0E, 0x27, 0xCD, 1, 0x62, 0x5E, 0x1F, 0x9A, 0xF7, 0x0E, 0x63, 0x90])
    return RomImage.from_bytes(bytes(buf))


def test_species_count_spans_blank_gap():
    assert discover_tables(_species_rom(5, "name"))["species"]["count"] == 3 + 5 + 1


def test_species_count_ends_at_garbage():
    assert discover_tables(_species_rom(5, "garbage"))["species"]["count"] == 3


def test_species_blank_id_has_empty_name():
    buf = bytearray(0x1000)
    _name(buf, 0x400 + STRIDE + 0x2C, "BULBASAUR")
    prof = Profile("t", "sha", "pokeemerald", "expansion",
                   rom_tables={"species": {"addr": f"0x{ROM_BASE + 0x400:08X}", "stride": STRIDE, "count": 4}})
    assert RomTables(RomImage.from_bytes(bytes(buf)), prof).species(3).name == ""


@needs_rom
def test_seaglass_species_count_spans_gaps():
    rom = RomImage(ROM_FILE)
    found = discover_tables(rom)
    assert found["species"]["count"] >= 1374
    prof = Profile("t", "sha", "pokeemerald", "expansion", rom_tables=found)
    t = RomTables(rom, prof)
    assert t.species(461).name == "Weavile" and t.species(1373).name == "Dudunsparce"
    assert t.species(390).name == ""


def _items_rom(gap, tail):
    """id 0 '????????', POKé BALL, GREAT BALL, `gap` blank entries, then `tail`."""
    stride, nl = 84, 44
    buf = bytearray(0x400 + stride * (gap + 8))
    _name(buf, 0x400, "????????")
    _name(buf, 0x400 + stride, "POKé BALL")
    _name(buf, 0x400 + stride * 2, "GREAT BALL")
    off = 0x400 + stride * (3 + gap)
    if tail == "name":
        _name(buf, off, "PKMN Box")
        buf[off:off + 2] = bytes([0x53, 0x54])        # PK MN glyphs: text, not garbage
        buf[off + 2:off + 3] = bytes([0x00])
        buf[off + 3:off + 5] = bytes([0xCC, 0xFF])
    elif tail == "garbage":
        buf[off:off + 13] = bytes([0x8B, 0x0E, 0x27, 0xCD, 1, 0x62, 0x5E, 0x1F, 0x9A, 0xF7, 0x0E, 0x63, 0x90])
    return RomImage.from_bytes(bytes(buf))


def test_items_count_spans_blank_gap_and_ligatures():
    assert discover_tables(_items_rom(4, "name"))["items"]["count"] == 3 + 4 + 1


def test_items_count_ends_at_garbage():
    assert discover_tables(_items_rom(4, "garbage"))["items"]["count"] == 3


@needs_rom
def test_seaglass_items_count_covers_whole_table():
    import json
    t = json.loads((rom_dir(SEAGLASS) / "profile.json").read_text())["rom_tables"]["items"]
    assert t["count"] >= 828          # the item-ball native's bound
    prof = Profile("t", "sha", "pokeemerald", "expansion", rom_tables={"items": t})
    tables = RomTables(RomImage(ROM_FILE), prof)
    assert tables.item(717).name.startswith("PKMN")
    assert tables.item(827).name


def test_named_count_excludes_blanks():
    sp = discover_tables(_species_rom(5, "name"))["species"]
    assert (sp["count"], sp["named"]) == (9, 3)       # BULBASAUR, IVYSAUR, BUDEW; blanks unnamed
    assert "3 named species" in sp["evidence"][-1] and "table size 9" in sp["evidence"][-1]
    it = discover_tables(_items_rom(4, "name"))["items"]
    assert (it["count"], it["named"]) == (8, 3)       # id 0 placeholder not counted


def test_report_shows_named():
    from pipeline.rom.extract.output import Report
    r = Report()
    r.table("species", {"table size": 1489, "named": 502})
    assert "- table size: 1489" in r.render() and "- named: 502" in r.render()


def test_cli_tables_prints_named(tmp_path, monkeypatch, capsys):
    import argparse
    import pipeline.cli as cli
    import pipeline.rom.profile as pr
    import pipeline.rom.tables as tb
    prof = Profile("t", "sha", "pokeemerald", "expansion")
    monkeypatch.setattr(cli, "rom_dir", lambda i: tmp_path)
    (tmp_path / "rom").mkdir()
    (tmp_path / "rom" / "x.gba").write_bytes(b"\0")
    monkeypatch.setattr(pr, "load_profile", lambda i: prof)
    monkeypatch.setattr(pr, "save_profile", lambda p: None)
    monkeypatch.setattr(tb, "discover_tables", lambda rom: {
        "species": {"addr": "0x08000000", "stride": 208, "count": 1489, "named": 502}})
    monkeypatch.setattr("pipeline.world.rom_image.RomImage", lambda p: None)
    cli.cmd_tables(argparse.Namespace(rom_id="t"))
    assert "count 1489 (502 named)" in capsys.readouterr().out


def test_report_note_section():
    from pipeline.rom.extract.output import Report
    r = Report()
    assert "## Notes\n\n- none" in r.render()
    r.note("hello")
    md = r.render()
    assert "## Notes\n\n- hello" in md and md.index("## Checks") < md.index("## Notes") < md.index("## Tables")
