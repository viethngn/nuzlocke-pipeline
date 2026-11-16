"""GBA graphics primitives: LZ77, 4bpp tiles, BGR555 palettes, PNG writing."""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

from pipeline.world.rom_image import ROM_BASE, RomError, RomImage


def lz77_decompress(data: bytes) -> bytes:
    """Decompress a GBA BIOS LZ77 (type 0x10) block. Raises ValueError if malformed."""
    if len(data) < 4 or data[0] != 0x10:
        raise ValueError("not an LZ77 (0x10) block")
    size = data[1] | (data[2] << 8) | (data[3] << 16)
    out = bytearray()
    pos = 4
    while len(out) < size:
        if pos >= len(data):
            raise ValueError("LZ77 data truncated")
        flags = data[pos]
        pos += 1
        for bit in range(7, -1, -1):
            if len(out) >= size:
                break
            if flags & (1 << bit):
                if pos + 2 > len(data):
                    raise ValueError("LZ77 data truncated")
                b1, b2 = data[pos], data[pos + 1]
                pos += 2
                length = (b1 >> 4) + 3
                disp = (((b1 & 0xF) << 8) | b2) + 1
                if disp > len(out):
                    raise ValueError("LZ77 back-reference before start of output")
                for _ in range(length):
                    out.append(out[-disp])
            else:
                if pos >= len(data):
                    raise ValueError("LZ77 data truncated")
                out.append(data[pos])
                pos += 1
    return bytes(out[:size])


def decompress_at(rom: RomImage, addr: int) -> bytes:
    """Decompress the LZ77 block at bus address `addr`. Raises ValueError on any failure."""
    try:
        head = rom.bytes_at(addr, 4)
        size = head[1] | (head[2] << 8) | (head[3] << 16)
        # worst case: every byte literal plus one flag byte per 8 items
        want = 4 + size + (size + 7) // 8 + 1
        avail = len(rom) - (addr - ROM_BASE)
        return lz77_decompress(rom.bytes_at(addr, min(want, avail)))
    except RomError as e:
        raise ValueError(str(e)) from e


def palette(raw: bytes) -> list[tuple[int, int, int]]:
    """16 little-endian BGR555 colours -> RGB888."""
    if len(raw) < 32:
        raise ValueError("palette needs 32 bytes")
    out = []
    for (c,) in struct.iter_unpack("<H", raw[:32]):
        r, g, b = c & 31, (c >> 5) & 31, (c >> 10) & 31
        out.append(tuple((v << 3) | (v >> 2) for v in (r, g, b)))
    return out


def tiles_to_pixels(data: bytes, width: int, height: int) -> list[list[int]]:
    """4bpp 8x8 tiles in row-major tile order -> rows of palette indices."""
    tw, th = width // 8, height // 8
    if len(data) < tw * th * 32:
        raise ValueError("tile data too short")
    px = [[0] * width for _ in range(height)]
    for t in range(tw * th):
        tx, ty = (t % tw) * 8, (t // tw) * 8
        base = t * 32
        for y in range(8):
            for x in range(4):
                b = data[base + y * 4 + x]
                px[ty + y][tx + 2 * x] = b & 15
                px[ty + y][tx + 2 * x + 1] = b >> 4
    return px


def _chunk(tag: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))


_SIG = b"\x89PNG\r\n\x1a\n"


def write_png(path, pixels: list[list[int]], pal: list[tuple[int, int, int]], transparent: int = 0) -> None:
    """Write a 4-bit indexed PNG; palette entry `transparent` gets alpha 0."""
    h, w = len(pixels), len(pixels[0])
    plte = bytes(v for c in pal for v in c)
    trns = bytes([0] * (transparent + 1))
    raw = bytearray()
    for row in pixels:
        raw.append(0)
        padded = list(row) + [0] * (w % 2)
        raw.extend((padded[i] << 4) | padded[i + 1] for i in range(0, len(padded), 2))
    png = (_SIG + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 4, 3, 0, 0, 0))
           + _chunk(b"PLTE", plte) + _chunk(b"tRNS", trns)
           + _chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + _chunk(b"IEND", b""))
    Path(path).write_bytes(png)


def write_png_rgba(path, rows: list[list[tuple[int, int, int, int]]]) -> None:
    """Write an 8-bit RGBA PNG from rows of (r, g, b, a)."""
    h, w = len(rows), len(rows[0])
    raw = bytearray()
    for row in rows:
        raw.append(0)
        for px in row:
            raw.extend(px)
    png = (_SIG + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
           + _chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + _chunk(b"IEND", b""))
    Path(path).write_bytes(png)


def contact_sheet(images: list[tuple[list[list[int]], list[tuple[int, int, int]]]],
                  cols: int, transparent: int = 0) -> list[list[tuple[int, int, int, int]]]:
    """Tile (pixels, palette) images in a grid; cells are sized to the largest image.

    Returns RGBA rows (index `transparent` and padding are alpha 0); save with write_png_rgba.
    """
    if not images:
        return []
    cw = max(len(p[0]) for p, _ in images)
    ch = max(len(p) for p, _ in images)
    rows_n = (len(images) + cols - 1) // cols
    clear = (0, 0, 0, 0)
    sheet = [[clear] * (cols * cw) for _ in range(rows_n * ch)]
    for i, (px, pal) in enumerate(images):
        ox, oy = (i % cols) * cw, (i // cols) * ch
        for y, row in enumerate(px):
            for x, idx in enumerate(row):
                if idx != transparent:
                    sheet[oy + y][ox + x] = (*pal[idx], 255)
    return sheet


def read_png_indexed(path) -> tuple[list[list[int]], list[tuple[int, int, int]]]:
    """Read a 4-bit indexed PNG written by `write_png` -> (pixel rows, palette)."""
    data = Path(path).read_bytes()
    if data[:8] != _SIG:
        raise ValueError("not a PNG")
    pos, idat, plte, w, h = 8, b"", b"", 0, 0
    while pos < len(data):
        n, tag = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        if tag == b"IHDR":
            w, h = struct.unpack(">II", body[:8])
            if body[8:10] != bytes([4, 3]):
                raise ValueError("only 4-bit indexed PNGs are supported")
        elif tag == b"PLTE":
            plte = body
        elif tag == b"IDAT":
            idat += body
        pos += 12 + n
    raw = zlib.decompress(idat)
    stride = 1 + (w + 1) // 2
    rows = []
    for y in range(h):
        line = raw[y * stride + 1:(y + 1) * stride]
        row = []
        for b in line:
            row.extend((b >> 4, b & 15))
        rows.append(row[:w])
    pal = [tuple(plte[i:i + 3]) for i in range(0, len(plte), 3)]
    return rows, pal
