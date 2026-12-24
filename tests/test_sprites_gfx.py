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


def smol(lits, lo: bytes, words: int | None = None) -> bytes:
    """Mode 1 (nothing coded) smol block: u16 literals, instruction bytes, image size in 4-byte words."""
    n = len(lits) // 2 if words is None else words
    return struct.pack("<II", 1 | n << 4 | len(lits) << 18, len(lo) << 19) + struct.pack(f"<{len(lits)}H", *lits) + lo


# one 64-byte image through the encoder (tools/compresSmol, its test/compression/mode_N file names) in every mode
SMOL_IMAGE = bytes.fromhex("1111213211112222213211111112222222221111111122222132111111122222"
                           "1111111111111111111111111111111111112132111122222132111111122222")
SMOL_BLOCKS = {
    1: "01012800000060001111213211112222111222222222111111112132000302030003060808010610",
    2: "0201300083004000c0981100000000000000000057cf56c8170eea020009060808010610",
    3: "03013000b50040006c030000000000400000000338111fcbca9c201e0009060808010610",
    4: "0401280083006000663120004001140000000000a02c7573d90800001111213211112222111222222222111111112132",
    5: "05012800c300600066312000400114000000000080b80d000000000000000000a02c7573d9e45318da16d511",
    6: "06012800c30060006631200040011400000000006c0300400000004000000002a02c7573d950b8107ec839f0",
}


@pytest.mark.parametrize("mode", SMOL_BLOCKS)
def test_smol_every_mode(mode):
    # in modes 2 and 5 the bitstream ends before the unused state bits of the very last symbol
    data = bytes.fromhex(SMOL_BLOCKS[mode])
    assert data[0] & 15 == mode
    assert gfx.smol_decompress(data) == SMOL_IMAGE


def test_smol_two_byte_length_and_offset():
    lits = list(range(1000, 1202))
    lo = bytes([0, 201 & 0x7F | 0x80, 201 >> 7,                               # 201 literals
                300 & 0x7F | 0x80, 300 >> 7, 200 & 0x7F | 0x80, 200 >> 7])    # one literal, 300 back from 200
    want = list(lits)
    for _ in range(300):
        want.append(want[-200])
    assert gfx.smol_decompress(smol(lits, lo, 251)) == struct.pack("<502H", *want)


def _edit(mode, at, xor):
    d = bytearray.fromhex(SMOL_BLOCKS[mode])
    d[at] ^= xor
    return bytes(d)


@pytest.mark.parametrize("data, why", [
    (bytes.fromhex(SMOL_BLOCKS[1])[:7], "smol data truncated"),
    (bytes.fromhex(SMOL_BLOCKS[1])[:-1], "smol data truncated"),
    (bytes.fromhex(SMOL_BLOCKS[5])[:-4], "smol data truncated"),
    (struct.pack("<II", *struct.unpack_from("<II", bytes.fromhex(SMOL_BLOCKS[5]))[:1],
                 struct.unpack_from("<II", bytes.fromhex(SMOL_BLOCKS[5]))[1] - (1 << 6))
     + bytes.fromhex(SMOL_BLOCKS[5])[8:], "smol bitstream truncated"),        # header claims one word less
    (_edit(1, 0, 1), "not a smol block"),                                     # mode 0
    (_edit(1, 0, 6), "not a smol block"),                                     # mode 7
    (smol([1, 2], b""), "not a smol block"),
    (_edit(2, 8, 1), "smol symbol frequencies"),
    (smol([1, 2], bytes([1, 2]), 1), "back-reference before start"),
    (smol([1, 2], bytes([1, 0]), 1), "back-reference before start"),
    (smol([1, 2], bytes([0, 3])), "smol literals truncated"),
    (smol([1, 2], bytes([0, 2, 0])), "smol instructions truncated"),
    (smol([1, 2], bytes([0, 0x82])), "smol instructions truncated"),
    (smol([1, 2], bytes([0, 2]), 2), "does not fill its image size"),         # too short for the header
    (smol([1, 2, 3, 4], bytes([0, 4]), 1), "does not fill its image size"),   # too long
])
def test_smol_malformed_raises(data, why):
    with pytest.raises(ValueError, match=why):
        gfx.smol_decompress(data)


def test_decompress_at_picks_the_format_by_header():
    block = bytes.fromhex(SMOL_BLOCKS[5])
    rom = RomImage.from_bytes(VEC.ljust(20, b"\xff") + block)      # the smol block ends the ROM
    assert gfx.decompress_at(rom, ROM_BASE) == EXPECT
    assert gfx.decompress_at(rom, ROM_BASE + 20) == SMOL_IMAGE
    with pytest.raises(ValueError):
        gfx.decompress_at(RomImage.from_bytes(block[:-4]), ROM_BASE)
    with pytest.raises(ValueError):
        gfx.decompress_at(RomImage.from_bytes(block[:6]), ROM_BASE)


def test_palette_bytes_at_raw_compressed_and_off_rom():
    raw = bytes(range(32))
    packed = b"\x10\x20\0\0" + b"".join(b"\0" + raw[i:i + 8] for i in range(0, 32, 8))
    rom = RomImage.from_bytes(raw + packed)
    assert gfx.palette_bytes_at(rom, ROM_BASE, True) == raw
    assert gfx.palette_bytes_at(rom, ROM_BASE + 32, False) == raw
    for is_raw in (True, False):
        with pytest.raises(ValueError):
            gfx.palette_bytes_at(rom, ROM_BASE + len(rom) - 8, is_raw)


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


def png_pixels(p):
    """(rows of palette indexes, RGB palette) of a PNG this module wrote: 4-bit indexed, no row filter."""
    ch = dict(_chunks(p.read_bytes()))
    w, h = struct.unpack(">II", ch[b"IHDR"][:8])
    raw, n, pal = zlib.decompress(ch[b"IDAT"]), w // 2 + 1, ch[b"PLTE"]
    return ([[v for b in raw[y * n + 1:(y + 1) * n] for v in (b >> 4, b & 15)] for y in range(h)],
            [tuple(pal[i:i + 3]) for i in range(0, 48, 3)])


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
