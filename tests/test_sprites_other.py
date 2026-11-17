import json
import struct
import zlib

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.profile import Profile, load_profile
from pipeline.rom.sprites.items import decode_icon, export_items, find_item_icons
from pipeline.rom.sprites.trainers import decode_pic, export_trainers, find_trainer_pics
from pipeline.rom.tables import RomTables
from pipeline.world.rom_image import ROM_BASE, RomImage

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")


def _lz(raw: bytes) -> bytes:
    """Literal-only GBA LZ77 block."""
    out = bytearray([0x10]) + len(raw).to_bytes(3, "little")
    for i in range(0, len(raw), 8):
        chunk = raw[i:i + 8]
        out.append(0)
        out.extend(chunk)
    return bytes(out)


def _synthetic_trainer_rom(n=3):
    """Pic table (n entries) + one trainer table entry per pic; returns (rom, tables)."""
    buf = bytearray(0x4000)
    blob = 0x1000
    ents = 0x200
    for i in range(n):
        pic = _lz(bytes([i + 1]) * 0x800)
        pal = _lz(bytes(32))
        buf[blob:blob + len(pic)] = pic
        pa = ROM_BASE + blob
        blob += (len(pic) + 3) & ~3
        buf[blob:blob + len(pal)] = pal
        pl = ROM_BASE + blob
        blob += (len(pal) + 3) & ~3
        struct.pack_into("<IHHII", buf, ents + i * 32, pa, 0x800, i, pl, i)
    tr = 0x3000
    for i in range(n):
        buf[tr + i * 36 + 0x12] = i
    rom = RomImage.from_bytes(bytes(buf))
    prof = Profile(rom_id="x", sha1="", base="", layout="", rom_tables={"trainers": {"addr": ROM_BASE + tr, "stride": 36, "count": n}})
    return rom, RomTables(rom, prof)


def test_find_trainer_pics_synthetic():
    rom, tables = _synthetic_trainer_rom(3)
    t = find_trainer_pics(rom, tables)
    assert t["addr"] == f"0x{ROM_BASE + 0x200:08X}" and t["count"] == 3 and t["stride"] == 32
    px, pal = decode_pic(rom, t, 2)
    assert len(px) == 64 and len(px[0]) == 64 and px[0][0] == 0x3 and len(pal) == 16


def test_find_trainer_pics_none_when_ids_not_covered():
    rom, tables = _synthetic_trainer_rom(3)
    data = bytearray(rom.bytes_at(ROM_BASE, len(rom)))
    data[0x3000 + 2 * 36 + 0x12] = 9      # a trainer uses pic id 9, beyond the table
    rom2 = RomImage.from_bytes(bytes(data))
    assert find_trainer_pics(rom2, RomTables(rom2, tables.profile)) is None


def test_export_trainers_synthetic(tmp_path):
    rom, tables = _synthetic_trainer_rom(3)
    res = export_trainers(rom, tables, [{"id": 0}, {"id": 1}, {"id": 2}], tmp_path)
    assert set(res) == {"0", "1", "2"} and res["1"] == {"file": "1.png", "trainers": [1]}
    png = (tmp_path / "1.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert tables.profile.rom_tables["trainer_pics"]["count"] == 3


def test_decode_icon_rejects_bad_pointer():
    rom = RomImage.from_bytes(bytes(0x200))
    assert decode_icon(rom, ROM_BASE + 0x40) is None


@needs_rom
def test_rom_roxanne_pic_is_64x64():
    rom = RomImage(ROM_FILE)
    tables = RomTables(rom, load_profile(SEAGLASS))
    table = find_trainer_pics(rom, tables)
    assert table is not None and table["count"] >= 93
    trainers = json.loads((rom_dir(SEAGLASS) / "extracted" / "trainers.json").read_text())
    rox = next(t for t in trainers if t["name"] == "Roxanne")
    pic = rom.u8(int(tables.profile.rom_tables["trainers"]["addr"], 0) + rox["id"] * 36 + 0x12)
    assert pic == 40
    px, pal = decode_pic(rom, table, pic)
    assert (len(px), len(px[0]), len(pal)) == (64, 64, 16)


@needs_rom
def test_rom_pokeball_icon_24x24_transparent_corner(tmp_path):
    rom = RomImage(ROM_FILE)
    tables = RomTables(rom, load_profile(SEAGLASS))
    cfg = find_item_icons(rom, tables)
    assert cfg is not None
    addr = int(tables.profile.rom_tables["items"]["addr"], 0)
    ball = tables.item_id("poké ball")
    px, _ = decode_icon(rom, addr + ball * 84, cfg["pic_off"], cfg["pal_off"])
    assert (len(px), len(px[0])) == (24, 24) and px[0][0] == 0
    res = export_items(rom, tables, tmp_path)
    assert res[str(ball)] == {"slug": "poke-ball", "file": "poke-ball.png"}
    assert (tmp_path / "poke-ball.png").exists()
