import struct
import zlib

import pytest

from pipeline.rom.sprites import gfx
from pipeline.world.rom_image import ROM_BASE, RomImage

# header 0x10, size 12; flags 0b00000010: 7 literals? bit7 first.
# items: lit 'a','b','c','d','e','f' (6 literals), then block-flag bit set for 7th item:
# back-reference len 6 (nibble 3 -> len 6), disp 6 -> copies "abcdef"
VEC = bytes([0x10, 12, 0, 0, 0b00000010]) + b"abcdef" + bytes([0x30, 0x05])
# flag byte 0b00000010 -> items 0..5 literal(bit7..2 = 0), item6 = bit1 = 1 ref, item7 bit0 unused/0
EXPECT = b"abcdefabcdef"


def test_lz77_roundtrip_known_vector():
    assert gfx.lz77_decompress(VEC) == EXPECT


def test_lz77_truncated_raises():
    with pytest.raises(ValueError):
        gfx.lz77_decompress(VEC[:-1])
    with pytest.raises(ValueError):
        gfx.lz77_decompress(b"\x11\x01\x00\x00\x00a")
    with pytest.raises(ValueError):
        gfx.lz77_decompress(b"\x10\x01")


def test_decompress_at_rom_and_off_rom():
    rom = RomImage.from_bytes(b"\xff" * 8 + VEC)
    assert gfx.decompress_at(rom, ROM_BASE + 8) == EXPECT
    with pytest.raises(ValueError):
        gfx.decompress_at(rom, ROM_BASE + 8 + len(VEC) - 2)
    with pytest.raises(ValueError):
        gfx.decompress_at(rom, ROM_BASE + 0x1000)


def test_palette_conversion():
    raw = struct.pack("<16H", 0x7FFF, 0x001F, *([0] * 14))
    pal = gfx.palette(raw)
    assert len(pal) == 16
    assert pal[0] == (255, 255, 255)
    assert pal[1] == (255, 0, 0)
    assert pal[2] == (0, 0, 0)


def test_tiles_to_pixels():
    t0 = bytes([0x21] + [0x00] * 31)  # first row: left=1, right=2
    t1 = bytes([0x00] * 28 + [0x00, 0x00, 0x00, 0x30])  # last row, last byte: left 0, right 3
    px = gfx.tiles_to_pixels(t0 + t1, 16, 8)
    assert len(px) == 8 and len(px[0]) == 16
    assert px[0][:2] == [1, 2]
    assert px[7][15] == 3
    assert px[7][8 + 6] == 0


def _chunks(png):
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    i, out = 8, []
    while i < len(png):
        n, = struct.unpack(">I", png[i:i + 4])
        out.append((png[i + 4:i + 8], png[i + 8:i + 8 + n]))
        i += 12 + n
    return out


def test_png_transparency(tmp_path):
    pal = [(i * 10, i * 5, i) for i in range(16)]
    px = [[0, 1, 2, 3], [15, 0, 0, 1]]
    p = tmp_path / "a.png"
    gfx.write_png(p, px, pal)
    ch = _chunks(p.read_bytes())
    names = [c[0] for c in ch]
    assert names == [b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"]
    w, h, depth, ctype = struct.unpack(">IIBB", ch[0][1][:10])
    assert (w, h, depth, ctype) == (4, 2, 4, 3)
    assert ch[2][1][0] == 0
    assert len(ch[1][1]) == 48
    raw = zlib.decompress(ch[3][1])
    assert raw == bytes([0, 0x01, 0x23, 0, 0xF0, 0x01])


def test_png_deterministic(tmp_path):
    pal = [(i, i, i) for i in range(16)]
    px = [[i % 16 for i in range(8)] for _ in range(8)]
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    gfx.write_png(a, px, pal)
    gfx.write_png(b, px, pal)
    assert a.read_bytes() == b.read_bytes()


def test_contact_sheet_layout_and_rgba_png(tmp_path):
    pal = [(i, 0, 0) for i in range(16)]
    imgs = [([[0, 1], [1, 1]], pal), ([[2, 2]], pal), ([[1]], pal)]
    sheet = gfx.contact_sheet(imgs, cols=2)
    assert len(sheet) == 2 * 2 and len(sheet[0]) == 2 * 2
    assert sheet[0][0] == (0, 0, 0, 0)      # index 0 transparent
    assert sheet[0][1] == (1, 0, 0, 255)
    assert sheet[0][2] == (2, 0, 0, 255)    # second cell
    assert sheet[2][0] == (1, 0, 0, 255)    # third cell, second row
    assert sheet[3][3] == (0, 0, 0, 0)      # padding transparent
    p = tmp_path / "s.png"
    gfx.write_png_rgba(p, sheet)
    ch = _chunks(p.read_bytes())
    assert struct.unpack(">IIBB", ch[0][1][:10]) == (4, 4, 8, 6)
