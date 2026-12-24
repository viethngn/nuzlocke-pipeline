import struct
from types import SimpleNamespace

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.profile import Profile
from pipeline.rom.sprites import pokemon as pk
from pipeline.world.rom_image import ROM_BASE, RomImage
from tests.test_sprites_gfx import png_pixels, smol

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")

STRIDE = 0x80
FIELDS = {"frontPic": 0x40, "frontPicFemale": 0x44, "backPic": 0x48, "backPicFemale": 0x4C, "palette": 0x50,
          "paletteFemale": 0x54, "shinyPalette": 0x58, "shinyPaletteFemale": 0x5C, "iconSprite": 0x60,
          "iconSpriteFemale": 0x64, "iconPalIndex": 0x68}


def lz(data: bytes) -> bytes:
    """Literal-only LZ77 stream."""
    out = bytearray([0x10]) + len(data).to_bytes(3, "little")
    for i in range(0, len(data), 8):
        out.append(0)
        out.extend(data[i:i + 8])
    return bytes(out)


def pal_bytes(c1):
    return struct.pack("<16H", 0, c1, *([0x7FFF] * 14))


class Builder:
    def __init__(self):
        self.buf = bytearray(0x10000)
        self.pos = 0x2000

    def put(self, data: bytes) -> int:
        a = ROM_BASE + self.pos
        self.buf[self.pos:self.pos + len(data)] = data
        self.pos += (len(data) + 3) & ~3
        return a


def make(names, setup):
    b = Builder()
    icon_pals = [b.put(pal_bytes(0x001F + i)) for i in range(2)]
    tbl = b.put(b"".join(struct.pack("<II", p, 0xDAC0 + i) for i, p in enumerate(icon_pals)))
    for sid, name in enumerate(names):
        ent = 0x1000 + sid * STRIDE
        b.buf[ent + 0x2C:ent + 0x2C + 13] = name.encode().ljust(13, b"\x00")[:13]
    setup(b)
    rom = RomImage.from_bytes(bytes(b.buf))
    prof = Profile("t", "s", "pokeemerald", "expansion", rom_tables={
        "species": {"addr": ROM_BASE + 0x1000, "stride": STRIDE, "count": len(names), "fields": dict(FIELDS)},
        "icon_palettes": {"addr": tbl, "palettes": icon_pals}})
    tables = SimpleNamespace(profile=prof, _t=lambda n: (ROM_BASE + 0x1000, STRIDE, len(names)),
                             species=lambda i: SimpleNamespace(name=names[i]))
    return rom, tables, b


def set_ptr(b, sid, field, v):
    struct.pack_into("<I", b.buf, 0x1000 + sid * STRIDE + FIELDS[field], v)


def full_species(b, sid, idx=1):
    tile = bytes([0x21] * 32)
    set_ptr(b, sid, "frontPic", b.put(lz(tile * 64 + tile * 64)))
    set_ptr(b, sid, "backPic", b.put(lz(tile * 64)))
    set_ptr(b, sid, "palette", b.put(lz(pal_bytes(0x1111))))
    set_ptr(b, sid, "shinyPalette", b.put(lz(pal_bytes(0x2222))))
    set_ptr(b, sid, "iconSprite", b.put(bytes([0x11] * 512 + [0x22] * 512)))
    b.buf[0x1000 + sid * STRIDE + FIELDS["iconPalIndex"]] = idx


def png_size(p):
    d = p.read_bytes()
    return struct.unpack(">II", d[16:24])


def test_export_synthetic(tmp_path):
    rom, tables, _ = make(["", "Foo"], lambda b: full_species(b, 1))
    r = pk.export_pokemon(rom, tables, tmp_path)
    e = r["species"]["1"]
    assert e["slug"] == "foo" and e["name"] == "Foo" and e["frame_size"] == [64, 64]
    assert len(e["front"]) == 2 and len(e["shiny_front"]) == 2
    assert png_size(tmp_path / e["front"][1]) == (64, 64)
    assert png_size(tmp_path / e["back"]) == (64, 64)
    assert (tmp_path / e["front"][0]).read_bytes() != (tmp_path / e["shiny_front"][0]).read_bytes()
    assert len(e["icon"]) == 2 and png_size(tmp_path / e["icon"][0]) == (32, 32)
    assert e["icon"][0].startswith("icons/foo/") and e["front"][0].startswith("pokemon/foo/")
    assert r["missing"] == [] and r["undecoded"] == [] and "female" not in e
    assert "0" not in r["species"]  # blank-name id skipped


def test_missing_parts_listed(tmp_path):
    rom, tables, _ = make(["", "Foo"], lambda b: None)
    r = pk.export_pokemon(rom, tables, tmp_path)
    assert r["missing"] == [{"id": 1, "name": "Foo",
                             "parts": ["front", "back", "palette", "shiny_palette", "icon"]}]
    assert r["undecoded"] == [] and "front" not in r["species"]["1"]


def test_bad_pointer_undecoded(tmp_path):
    def setup(b):
        full_species(b, 1)
        set_ptr(b, 1, "backPic", b.put(b"\xff" * 16))      # in ROM, not LZ77
        set_ptr(b, 1, "iconSprite", ROM_BASE + 0xFFFFFF)   # off the ROM
    rom, tables, _ = make(["", "Foo"], setup)
    r = pk.export_pokemon(rom, tables, tmp_path)
    parts = {u["part"] for u in r["undecoded"]}
    assert parts == {"back", "shiny_back", "icon"}
    e = r["species"]["1"]
    assert "back" not in e and "icon" not in e and len(e["front"]) == 2


def test_wrong_frame_multiple_undecoded(tmp_path):
    def setup(b):
        full_species(b, 1)
        set_ptr(b, 1, "frontPic", b.put(lz(b"\x11" * 100)))
    rom, tables, _ = make(["", "Foo"], setup)
    r = pk.export_pokemon(rom, tables, tmp_path)
    assert {u["part"] for u in r["undecoded"]} == {"front", "shiny_front"}


def test_slug_collision_and_female(tmp_path):
    def setup(b):
        full_species(b, 1)
        full_species(b, 2)
        set_ptr(b, 2, "frontPicFemale", b.put(lz(bytes([0x31] * 4096))))
        set_ptr(b, 2, "iconSpriteFemale", b.put(bytes([0x11] * 1024)))
    rom, tables, _ = make(["", "Mr. Foo", "Mr Foo"], setup)
    r = pk.export_pokemon(rom, tables, tmp_path)
    assert r["species"]["1"]["slug"] == "mr-foo" and r["species"]["2"]["slug"] == "mr-foo-2"
    fem = r["species"]["2"]["female"]
    assert len(fem["front"]) == 2 and len(fem["icon"]) == 2 and fem["shiny_front"]
    assert (tmp_path / fem["front"][0]).exists()


def test_find_icon_palettes_synthetic():
    rom, tables, b = make(["", "Foo"], lambda b: None)
    ip = pk.find_icon_palettes(rom)
    assert ip["count"] == 2 and ip["palettes"] == tables.profile.rom_tables["icon_palettes"]["palettes"]


def test_from_layout_offsets_smol_pics_and_plain_palettes(tmp_path):
    def setup(b):
        full_species(b, 1)
        set_ptr(b, 1, "backPic", b.put(smol([0x1111], bytes([0x80 | 1023 & 0x7F, 1023 >> 7, 1]), 512)))
        for f, colour in (("palette", 0x1F), ("shinyPalette", 0x1F << 5), ("paletteFemale", 0x1F << 10)):
            set_ptr(b, 1, f, b.put(pal_bytes(colour)))
        set_ptr(b, 1, "frontPicFemale", b.put(lz(bytes([0x31] * 2048))))
        b.buf[0x1000 + STRIDE + FIELDS["iconPalIndex"]] = 0xF9      # iconPalIndex:3 = 1, the byte's other bits set
    rom, tables, _ = make(["", "Foo"], setup)
    # the offsets are only in the layout: the profile has none, and nothing is searched for or saved there
    del tables.profile.rom_tables["species"]["fields"]
    tables.from_layout = True
    tables._L = {"species": {key: FIELDS[f] for f, key in pk._LAYOUT_KEYS.items()}
                 | {"icon_pal_index": [FIELDS["iconPalIndex"], 0, 3]}}
    r = pk.export_pokemon(rom, tables, tmp_path)
    assert r["missing"] == [] and r["undecoded"] == [] and "fields" not in tables.profile.rom_tables["species"]
    e = r["species"]["1"]
    px, pal = png_pixels(tmp_path / e["back"])
    assert px == [[1] * 64] * 64 and pal[1] == (255, 0, 0)
    assert png_pixels(tmp_path / e["shiny_front"][0])[1][1] == (0, 255, 0)
    fem, pal = png_pixels(tmp_path / e["female"]["front"][0])
    assert fem[0][:2] == [1, 3] and pal[1] == (0, 0, 255)
    assert len(e["icon"]) == 2 and e["icon_palette"] == 1


@needs_rom
def test_seaglass_torchic(tmp_path):
    from pipeline.rom.profile import load_profile
    from pipeline.rom.tables import RomTables
    prof = load_profile(SEAGLASS)
    rom = RomImage(ROM_FILE)
    tables = RomTables(rom, prof)
    prof.rom_tables["species"]["fields"].pop("frontPic", None)
    pal = pk.find_icon_palettes(rom)
    assert pal["count"] == 6 and len(pal["palettes"]) == 6
    found = pk.find_sprite_fields(rom, tables, pal["count"], pal["addr"])
    f = found["fields"]
    assert (f["frontPic"], f["backPic"], f["palette"], f["shinyPalette"], f["iconSprite"]) == \
        (0x58, 0x60, 0x68, 0x70, 0x78)
    assert f["iconPalIndex"] == 0x86
    r = pk.export_pokemon(rom, tables, tmp_path)
    tor = next(v for v in r["species"].values() if v["name"].lower() == "torchic")
    assert len(tor["front"]) == 2 and png_size(tmp_path / tor["front"][0]) == (64, 64)
    assert png_size(tmp_path / tor["back"]) == (64, 64)
    assert (tmp_path / tor["front"][0]).read_bytes() != (tmp_path / tor["shiny_front"][0]).read_bytes()
    assert len(tor["icon"]) == 2 and png_size(tmp_path / tor["icon"][0]) == (32, 32)
    d = (tmp_path / tor["icon"][0]).read_bytes()
    assert b"tRNS" in d and d[d.index(b"tRNS") + 4] == 0
    assert len(r["species"]) > 400
