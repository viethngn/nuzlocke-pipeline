"""GBA graphics primitives: LZ77 and smol decompression, 4bpp tiles, BGR555 palettes, PNG writing."""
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


def _tans_table(freqs: bytes) -> list[tuple[int, int, int, int]]:
    """64 states -> (symbol, next state base, bits to read, their mask) from 12 bytes of packed symbol frequencies
    (src/decompress.c UnpackFrequencies, sYkTemplate, BuildDecompressionTable)."""
    words = struct.unpack("<3I", freqs)
    f = [w >> (6 * i) & 0x3F for w in words for i in range(5)]
    f.append(sum((w >> 30) << (2 * i) for i, w in enumerate(words)))
    if sum(f) != 64:
        raise ValueError("smol symbol frequencies do not fill the 64 states")
    out = []
    for sym, n in enumerate(f):
        for x in range(n, 2 * n):
            k = 7 - x.bit_length()
            out.append((sym, (x << k) - 64, k, (1 << k) - 1))
    return out


def smol_decompress(data: bytes) -> bytes:
    """Decompress a pokeemerald-expansion "smol" block (1.15.2 include/decompress.h struct SmolHeader; the encoder is
    tools/compresSmol). Raises ValueError if malformed.

    Header: mode:4 imageSize:14 (in 4-byte units) symSize:14 | initialState:6 bitstreamSize:13 (words) loSize:13.
    Then the tANS frequencies (12 bytes per coded stream, lo first), the bitstream both coded streams share, and
    whichever stream is stored plain (symbols first). `lo` holds the copy instructions, `sym` the u16 literals.
    """
    if len(data) < 8:
        raise ValueError("smol data truncated")
    w0, w1 = struct.unpack_from("<II", data)
    mode, size, n_sym = w0 & 15, (w0 >> 4 & 0x3FFF) * 4, w0 >> 18
    state, n_bits, n_lo = w1 & 63, (w1 >> 6 & 0x1FFF) * 4, w1 >> 19
    if not 1 <= mode <= 6 or not n_sym or not n_lo:
        raise ValueError("not a smol block")
    lo_coded, sym_coded, delta = mode in (4, 5, 6), mode in (2, 3, 5, 6), mode in (3, 6)
    bits_at = 8 + 12 * (lo_coded + sym_coded)
    plain_at = bits_at + (n_bits if mode != 1 else 0)
    if len(data) < plain_at + (0 if sym_coded else 2 * n_sym) + (0 if lo_coded else n_lo):
        raise ValueError("smol data truncated")
    bits = have = 0

    def coded(freqs_at: int, n_bytes: int, delta: bool) -> bytes:
        """The next `n_bytes` of the bitstream, low nibble first; the state and bit position run on between streams."""
        nonlocal state, bits, have, bits_at
        table = _tans_table(data[freqs_at:freqs_at + 12])
        nibbles, prev = bytearray(), 0
        for _ in range(2 * n_bytes):
            sym, base, k, mask = table[state]
            if have < k:
                bits |= int.from_bytes(data[bits_at:bits_at + 4], "little") << have
                have += 32
                bits_at += 4
            state = base + (bits & mask)
            bits >>= k
            have -= k
            if delta:
                sym = prev = (prev + sym) & 15
            nibbles.append(sym)
        # the state after the very last symbol is never used, so the encoder may leave its bits out
        if 8 * bits_at - have - k > 8 * plain_at:
            raise ValueError("smol bitstream truncated")
        return bytes(a | b << 4 for a, b in zip(nibbles[::2], nibbles[1::2]))

    lo = coded(8, n_lo, False) if lo_coded else None
    sym = coded(20 if lo_coded else 8, 2 * n_sym, delta) if sym_coded else None
    if sym is None:
        sym = data[plain_at:plain_at + 2 * n_sym]
        plain_at += 2 * n_sym
    if lo is None:
        lo = data[plain_at:plain_at + n_lo]

    # DecodeInstructions: (length, offset) pairs, each one byte or two (bit 7 of the first: the second holds bits 7+)
    out, pos, at = bytearray(), 0, 0

    def number() -> int:
        nonlocal pos
        n = 2 if pos < n_lo and lo[pos] & 0x80 else 1
        if pos + n > n_lo:
            raise ValueError("smol instructions truncated")
        v = lo[pos] & 0x7F | (lo[pos + 1] << 7 if n == 2 else 0)
        pos += n
        return v

    while pos < n_lo:
        length, offset = number(), number()
        lits = 2 * (1 if length else offset)      # no length: `offset` literals; else one literal, then the copy
        if at + lits > len(sym):
            raise ValueError("smol literals truncated")
        out += sym[at:at + lits]
        at += lits
        if length:
            if not 0 < 2 * offset <= len(out):
                raise ValueError("smol back-reference before start of output")
            run = out[-2 * offset:]
            out += (run * (length // offset + 1))[:2 * length]
        if len(out) > size:
            break
    if len(out) != size:
        raise ValueError("smol data does not fill its image size")
    return bytes(out)


def decompress_at(rom: RomImage, addr: int) -> bytes:
    """Decompress the block at bus address `addr`: LZ77, or smol by the header's mode nibble as the engine does
    (src/decompress.c DecompressDataWithHeaderWram). Raises ValueError on any failure."""
    try:
        head = rom.bytes_at(addr, 4)
        if 1 <= head[0] & 15 <= 6:
            w0, w1 = struct.unpack("<II", rom.bytes_at(addr, 8))
            # at most: header, both frequency tables, the bitstream and both streams plain
            want = 32 + 4 * (w1 >> 6 & 0x1FFF) + 2 * (w0 >> 18) + (w1 >> 19)
            return smol_decompress(rom.bytes_at(addr, min(want, len(rom) - (addr - ROM_BASE))))
        size = head[1] | (head[2] << 8) | (head[3] << 16)
        # worst case: every byte literal plus one flag byte per 8 items
        want = 4 + size + (size + 7) // 8 + 1
        avail = len(rom) - (addr - ROM_BASE)
        return lz77_decompress(rom.bytes_at(addr, min(want, avail)))
    except RomError as e:
        raise ValueError(str(e)) from e


def palette_bytes_at(rom: RomImage, addr: int, raw: bool) -> bytes:
    """The palette's bytes at `addr`: compressed, or (`raw`) 16 plain colours. Raises ValueError on any failure."""
    if not raw:
        return decompress_at(rom, addr)
    try:
        return rom.bytes_at(addr, 32)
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
