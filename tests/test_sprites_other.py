import hashlib
import json
import struct
from types import SimpleNamespace

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.profile import Profile, load_profile
from pipeline.rom.sprites.items import decode_icon, export_items, find_item_icons
from pipeline.rom.sprites.pokemon import export_pokemon
from pipeline.rom.sprites.trainers import decode_pic, export_trainers, find_trainer_pics
from pipeline.rom.tables import RomTables
from pipeline.world.rom_image import ROM_BASE, RomImage
from tests.test_sprites_gfx import png_pixels, smol

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")
HNS = "pokemon-hns-79ee6df0"
HNS_ROMS = sorted((rom_dir(HNS) / "rom").glob("*.gba"))
needs_hns = pytest.mark.skipif(not HNS_ROMS, reason="Heart & Soul ROM not present")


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


def test_item_icons_at_the_layouts_offsets(tmp_path):
    names = ["????????", "POKé BALL", "POTION"]
    buf = bytearray(0x400)
    for i in (1, 2):
        # one literal, then 143 copies of it: 288 bytes of pixel (0, i); the first tile's corner is transparent
        pic = smol([i << 4, 0], bytes([0x80 | 143 & 0x7F, 143 >> 7, 1]), 72)
        buf[0x100 * i:0x100 * i + len(pic)] = pic
        struct.pack_into("<16H", buf, 0x100 * i + 0x80, *[0x1F << 5 * i] * 16)
        struct.pack_into("<II", buf, i * 24 + 8, ROM_BASE + 0x100 * i, ROM_BASE + 0x100 * i + 0x80)
    prof = Profile("x", "", "", "", rom_tables={"items": {"addr": ROM_BASE, "stride": 24, "count": 3}})
    tables = SimpleNamespace(profile=prof, from_layout=True, _L={"item": {"icon_pic": 8, "icon_palette": 12}},
                             item=lambda i: SimpleNamespace(name=names[i]),
                             item_id=lambda n: [x.lower() for x in names].index(n))
    res = export_items(RomImage.from_bytes(bytes(buf)), tables, tmp_path)
    assert res == {"1": {"slug": "poke-ball", "file": "poke-ball.png"}, "2": {"slug": "potion", "file": "potion.png"}}
    px, pal = png_pixels(tmp_path / "potion.png")
    assert px[0][:4] == [0, 2, 0, 0] and pal[2] == (0, 0, 255)
    cfg = prof.rom_tables["item_icons"]
    assert (cfg["pic_off"], cfg["pal_off"], cfg["raw_palettes"]) == (8, 12, True)


def test_trainer_pic_id_at_the_layouts_offset(tmp_path):
    buf = bytearray(0x1000)
    for i in range(3):
        pic = smol([0x1111 * (i + 1), 0], bytes([0x80 | 1023 & 0x7F, 1023 >> 7, 1]), 512)
        at = 0x400 + 0x100 * i
        buf[at:at + len(pic)] = pic
        struct.pack_into("<16H", buf, at + 0x80, *[0x1F << 5 * i] * 16)
        # struct TrainerSprite: y_offset, then frontPic
        struct.pack_into("<IIHHII", buf, 0x200 + 32 * i, 8, ROM_BASE + at, 0x800, i, ROM_BASE + at + 0x80, i)
    prof = Profile("x", "", "pokeemerald", "expansion", mechanics={"engine": "pokeemerald-expansion 1.15.2"},
                   rom_tables={"trainers": {"addr": ROM_BASE + 0x800, "stride": 52, "count": 2}})
    for i, pic in enumerate((2, 1)):
        buf[0x800 + 52 * i + 30] = pic
        buf[0x800 + 52 * i + 0x12] = 0xEE       # 1.9.3's place for the pic id
    rom = RomImage.from_bytes(bytes(buf))
    res = export_trainers(rom, RomTables(rom, prof), [{"id": 0}, {"id": 1}], tmp_path)
    assert res == {"1": {"file": "1.png", "trainers": [1]}, "2": {"file": "2.png", "trainers": [0]}}
    px, pal = png_pixels(tmp_path / "2.png")
    assert px == [[3] * 64] * 64 and pal[3] == (0, 0, 255)
    assert prof.rom_tables["trainer_pics"]["addr"] == f"0x{ROM_BASE + 0x204:08X}"
    assert prof.rom_tables["trainer_pics"]["raw_palettes"] is True


def _digest(*files):
    """sha1 of the frames' palette indexes, then the 16 colours as 5-bit RGB."""
    imgs = [png_pixels(f) for f in files]
    return hashlib.sha1(bytes(v for px, _ in imgs for row in px for v in row)
                        + bytes(c >> 3 for rgb in imgs[0][1] for c in rgb)).hexdigest()


@needs_hns
def test_hns_names_map_to_the_hacks_own_images(tmp_path):
    """The digests are of the hack's source files (graphics/ in its tree), not of an export."""
    rom, prof = RomImage(HNS_ROMS[0]), load_profile(HNS)
    for found in ("icon_palettes", "trainer_pics", "item_icons"):
        prof.rom_tables.pop(found, None)
    prof.rom_tables["species"]["count"] = 156       # up to Cyndaquil
    tables = RomTables(rom, prof)
    mons = export_pokemon(rom, tables, tmp_path)
    assert mons["missing"] == [] and mons["undecoded"] == []
    cyn = next(e for e in mons["species"].values() if e["name"] == "Cyndaquil")
    assert _digest(*(tmp_path / f for f in cyn["icon"])) == \
        "5042f35ad41dfb9a830a6736fec17487a3174929"      # pokemon/cyndaquil/icon.png, pokemon/icon_palettes/pal3.pal
    assert _digest(*(tmp_path / f for f in cyn["front"])) == \
        "a940c1c3105ce553e1994a64e1a58c5421c764fa"      # anim_front_gba.png, normal_gba.pal
    assert _digest(*(tmp_path / f for f in cyn["shiny_front"])) == \
        "8cedc348e8e1b7dde6ea7946493873c765b7c493"      # anim_front_gba.png, shiny_gba.pal
    assert _digest(tmp_path / cyn["back"]) == \
        "165c97d3bf9523fbf245ac583a236c409e20b1fa"      # back_gba.png, normal_gba.pal

    items = export_items(rom, tables, tmp_path)
    assert _digest(tmp_path / items[str(tables.item_id("potion"))]["file"]) == \
        "0a81046a56ad2f89661660f871c337a5ee477267"      # items/icons/potion.png, items/icon_palettes/potion.pal

    trainers = json.loads((rom_dir(HNS) / "extracted" / "trainers.json").read_text())
    pics = export_trainers(rom, tables, trainers, tmp_path)
    falkner = next(t["id"] for t in trainers if t["name"] == "Falkner")
    assert _digest(tmp_path / next(v["file"] for v in pics.values() if falkner in v["trainers"])) == \
        "f11d23cf82ccb4c764887ce58c41ecaafa66b476"      # trainers/front_pics/leader_falkner_hns.png and its .pal
