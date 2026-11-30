"""sTileBitAttributes: one byte per metatile behaviour saying whether a wild battle can start on it."""
from __future__ import annotations

import re
import struct

from pipeline.world import behaviors as B
from pipeline.world.rom_image import ROM_BASE, RomImage

# pokeemerald-expansion 1.9.3 src/metatile_behavior.c: TILE_FLAG_HAS_ENCOUNTERS (1 << 0), TILE_FLAG_SURFABLE (1 << 1),
# TILE_FLAG_UNUSED (1 << 2, set on MB_NORMAL in some ROMs, so MB_NORMAL is only required to have bits 0 and 1 clear).
TILE_FLAG_HAS_ENCOUNTERS = 1
TILE_FLAG_SURFABLE = 2
_MAX_FLAGS = 7
_MAX_COUNT = 256


def _content_re() -> re.Pattern:
    """Every byte 0..7 up to the highest behaviour tested; MB_NORMAL without bits 0 and 1, tall and long grass with
    bit 0, every surfable behaviour but the waterfall with bit 1."""
    surf = B._SURFABLE - {B.MB_WATERFALL}
    n = max(surf | {B.MB_TALL_GRASS, B.MB_LONG_GRASS}) + 1

    def cls(i):
        ok = [v for v in range(_MAX_FLAGS + 1)
              if (i != B.MB_NORMAL or not v & 3)
              and (i not in (B.MB_TALL_GRASS, B.MB_LONG_GRASS) or v & TILE_FLAG_HAS_ENCOUNTERS)
              and (i not in surf or v & TILE_FLAG_SURFABLE)]
        return b"[" + b"".join(re.escape(bytes([v])) for v in ok) + b"]"
    return re.compile(b"(?=(" + b"".join(cls(i) for i in range(n)) + b"))", re.S)


def find_tile_attributes(rom: RomImage) -> dict | None:
    """The table whose content passes `_content_re` at a 4-aligned offset and whose address a 4-aligned literal-pool
    word holds; unless exactly one such table exists, {"not_found": why} naming how many and where (for the report).
    `count` runs to the first byte above 7 (at most 256)."""
    data = rom.bytes_at(ROM_BASE, len(rom))
    found = []
    for m in _content_re().finditer(data):
        off = m.start()
        if off % 4:
            continue
        refs = _aligned_hits(data, struct.pack("<I", ROM_BASE + off))
        if refs:
            found.append((off, refs))
    if len(found) != 1:
        return {"not_found": f"{len(found)} pointed-at candidate tables (one is needed)"
                + (": " + ", ".join(f"{ROM_BASE + o:#010x}" for o, _r in found[:8]) if found else "")}
    off, refs = found[0]
    count = next((i for i in range(min(_MAX_COUNT, len(data) - off)) if data[off + i] > _MAX_FLAGS),
                 min(_MAX_COUNT, len(data) - off))
    table = data[off:off + count]
    return {"addr": ROM_BASE + off, "count": count,
            "encounter": [i for i, v in enumerate(table) if v & TILE_FLAG_HAS_ENCOUNTERS],
            "surfable": [i for i, v in enumerate(table) if v & TILE_FLAG_SURFABLE],
            "basis": f"the one 4-aligned table of bytes 0..7 with MB_NORMAL bits 0-1 clear, tall/long grass bit 0, "
                     f"surfable water bit 1, and a literal-pool word pointing at it ({len(refs)} words, first at "
                     f"{ROM_BASE + refs[0]:#010x})"}


def _aligned_hits(data: bytes, word: bytes) -> list[int]:
    out, i = [], data.find(word)
    while i >= 0:
        if i % 4 == 0:
            out.append(i)
        i = data.find(word, i + 1)
    return out
