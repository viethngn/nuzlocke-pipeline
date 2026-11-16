"""Trainer pictures: the gTrainerSprites-style table (64x64 LZ77 4bpp pic + LZ77 palette per pic id).

Seaglass has no symbol file, so the table is found by structure. Each 32-byte entry is
`{u32 pic ptr, u16 size = 0x800, u16 tag = pic id, u32 palette ptr, u32 tag = pic id, ...}`;
the pic decompresses to 0x800 bytes (64x64 4bpp) and the palette to 32 bytes. The table is the
run of such entries whose tags count up from 0; every pic id the ROM's trainers use must lie in it.
"""
from __future__ import annotations

import struct
from pathlib import Path

from pipeline.rom.extract.trainers import T_PIC
from pipeline.rom.sprites.gfx import decompress_at, palette, tiles_to_pixels, write_png
from pipeline.rom.tables import _addr
from pipeline.world.rom_image import ROM_BASE, RomImage

STRIDE = 32
PIC_BYTES = 0x800      # 64x64 at 4bpp
PAL_BYTES = 32
PIC_SIZE = 64


def _entry_ok(rom: RomImage, a: int, tag: int) -> bool:
    try:
        ptr, size, t, pal, ptag = struct.unpack("<IHHII", rom.bytes_at(a, 16))
        return (size, t, ptag) == (PIC_BYTES, tag, tag) \
            and len(decompress_at(rom, ptr)) == PIC_BYTES \
            and len(decompress_at(rom, pal)) == PAL_BYTES
    except Exception:    # RomError / ValueError / struct.error: not an entry
        return False


def _count(rom: RomImage, base: int) -> int:
    n = 0
    while _entry_ok(rom, base + n * STRIDE, n):
        n += 1
    return n


def used_pic_ids(rom: RomImage, tables) -> set[int]:
    t = tables.profile.rom_tables["trainers"]
    addr, stride = _addr(t["addr"]), int(t["stride"])
    return {rom.u8(addr + i * stride + T_PIC) for i in range(int(t["count"]))}


def find_trainer_pics(rom: RomImage, tables) -> dict | None:
    """Locate the trainer pic table; None when no run covers every pic id the trainers use."""
    data = rom.bytes_at(ROM_BASE, len(rom))
    used = used_pic_ids(rom, tables)
    need = max(used) + 1 if used else 1
    best = None
    for o in range(0, len(data) - 16, 4):
        # cheap prefilter: size 0x800 and tag 0 in the u16 pair, palette tag 0
        if struct.unpack_from("<I", data, o + 4)[0] != PIC_BYTES or struct.unpack_from("<I", data, o + 12)[0] != 0:
            continue
        addr = ROM_BASE + o
        if not _entry_ok(rom, addr, 0):
            continue
        n = _count(rom, addr)
        if n >= need and (best is None or n > best[1]):
            best = (addr, n)
    if best is None:
        return None
    addr, n = best
    return {"addr": f"0x{addr:08X}", "stride": STRIDE, "count": n,
            "evidence": [f"{n} consecutive 32-byte entries (pic ptr, 0x800 | tag<<16, palette ptr, tag) with tags 0..{n - 1}; "
                         f"each pic decompresses to 0x800 bytes (64x64 4bpp), palette to 32; trainers use pic ids up to {need - 1}"]}


def decode_pic(rom: RomImage, table: dict, pic_id: int):
    """(pixel rows, RGB palette) for a trainer pic id, or None when it does not decode."""
    if not 0 <= pic_id < int(table["count"]):
        return None
    a = _addr(table["addr"]) + pic_id * STRIDE
    try:
        ptr, pal = rom.u32(a), rom.u32(a + 8)
        return (tiles_to_pixels(decompress_at(rom, ptr), PIC_SIZE, PIC_SIZE),
                palette(decompress_at(rom, pal)))
    except ValueError:
        return None


def export_trainers(rom: RomImage, tables, trainers: list[dict], out_dir: Path) -> dict:
    """Write `<pic id>.png` per pic id used by `trainers` (dicts with `id`).

    Returns {"<pic id>": {"file": "<pic id>.png", "trainers": [trainer ids]}}; pic ids that do not
    decode are listed under the "_undecoded" key as {"pic ids": [...]}-free plain list of ids.
    The found table is recorded in `tables.profile.rom_tables["trainer_pics"]` (caller saves).
    """
    rt = tables.profile.rom_tables
    table = rt.get("trainer_pics") or find_trainer_pics(rom, tables)
    if table is None:
        raise ValueError("trainer pic table not found")
    rt["trainer_pics"] = table
    tbl = _addr(rt["trainers"]["addr"]), int(rt["trainers"]["stride"])
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    by_pic: dict[int, list[int]] = {}
    for t in trainers:
        pic = rom.u8(tbl[0] + t["id"] * tbl[1] + T_PIC)
        by_pic.setdefault(pic, []).append(t["id"])
    result: dict = {}
    undecoded: list[int] = []
    for pic in sorted(by_pic):
        img = decode_pic(rom, table, pic)
        if img is None:
            undecoded.append(pic)
            continue
        px, pal = img
        write_png(out_dir / f"{pic}.png", px, pal)
        result[str(pic)] = {"file": f"{pic}.png", "trainers": sorted(by_pic[pic])}
    if undecoded:
        result["_undecoded"] = undecoded
    return result
