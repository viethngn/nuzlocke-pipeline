"""Item icons: 24x24 LZ77 4bpp pic and LZ77 palette, pointed to from each ItemInfo struct.

The item table is anchored on the NAME (D-084), so the icon pointers are read relative to the
name address: pic @ name+0x34, palette @ name+0x38 (struct+0x48 / +0x4C). Found by decoding the
Poke Ball and Potion icons (288 bytes = 9 tiles; palette 32 bytes).
expansion 1.15.2 (`tables.from_layout`): ItemInfo's iconPic (smol) and iconPalette (plain), at the layout's offsets
from the entry itself.
"""
from __future__ import annotations

from pathlib import Path

from pipeline.rom.extract.story import slug as _slug
from pipeline.rom.sprites.gfx import decompress_at, palette, palette_bytes_at, tiles_to_pixels, write_png
from pipeline.rom.tables import _addr
from pipeline.world.rom_image import ROM_BASE, RomImage

ICON_PIC_OFF = 0x34
ICON_PAL_OFF = 0x38
ICON_SIZE = 24
ICON_BYTES = 288
PAL_BYTES = 32


def decode_icon(rom: RomImage, name_addr: int, pic_off: int = ICON_PIC_OFF, pal_off: int = ICON_PAL_OFF,
                raw_pal: bool = False):
    """(pixel rows, RGB palette) for the item whose table entry (1.9.3: its name) sits at `name_addr`, or None."""
    try:
        pic = rom.u32(name_addr + pic_off)
        pal = rom.u32(name_addr + pal_off)
        if not (ROM_BASE <= pic < ROM_BASE + len(rom) and ROM_BASE <= pal < ROM_BASE + len(rom)):
            return None
        data, pal_raw = decompress_at(rom, pic), palette_bytes_at(rom, pal, raw_pal)
        if len(data) != ICON_BYTES or not 0 < len(pal_raw) <= PAL_BYTES:
            return None
        return tiles_to_pixels(data, ICON_SIZE, ICON_SIZE), palette(pal_raw.ljust(PAL_BYTES, b"\0"))
    except ValueError:
        return None


def find_item_icons(rom: RomImage, tables) -> dict | None:
    """Confirm the icon pointer offsets on Poke Ball and Potion; None when they do not decode."""
    t = tables.profile.rom_tables["items"]
    addr, stride = _addr(t["addr"]), int(t["stride"])
    raw_pal = getattr(tables, "from_layout", False)     # const u16 * there, LZ77 on 1.9.3
    pic_off, pal_off = ICON_PIC_OFF, ICON_PAL_OFF
    if raw_pal:
        pic_off, pal_off = tables._L["item"]["icon_pic"], tables._L["item"]["icon_palette"]
    anchors = {}
    for name in ("poké ball", "potion"):
        i = tables.item_id(name)
        if i is None:
            return None
        img = decode_icon(rom, addr + i * stride, pic_off, pal_off, raw_pal)
        if img is None or img[0][0][0] != 0:     # corner pixel is the transparent index
            return None
        anchors[name] = i
    if raw_pal:
        return {"pic_off": pic_off, "pal_off": pal_off, "size": ICON_SIZE, "raw_palettes": True,
                "evidence": [f"layout ItemInfo iconPic +{pic_off}, iconPalette +{pal_off}; Poke Ball (id "
                             f"{anchors['poké ball']}) and Potion (id {anchors['potion']}) decode to "
                             f"{ICON_SIZE}x{ICON_SIZE} with a transparent corner (pic compressed, palette plain)"]}
    return {"pic_off": ICON_PIC_OFF, "pal_off": ICON_PAL_OFF, "size": ICON_SIZE,
            "evidence": [f"Poke Ball (id {anchors['poké ball']}) and Potion (id {anchors['potion']}) decode to "
                         f"{ICON_SIZE}x{ICON_SIZE} with a transparent corner; pic ptr @ name+0x34, palette ptr @ name+0x38 "
                         f"(both LZ77: 288 bytes and up to 32 bytes; short palettes are zero-padded)"]}


def export_items(rom: RomImage, tables, out_dir: Path) -> dict:
    """Write `<slug>.png` per item; returns {"<item id>": {"slug", "file"}}.

    Items whose icon does not decode are listed under "_undecoded" (ids). The found offsets are
    recorded in `tables.profile.rom_tables["item_icons"]` (caller saves the profile).
    """
    rt = tables.profile.rom_tables
    cfg = rt.get("item_icons") or find_item_icons(rom, tables)
    if cfg is None:
        raise ValueError("item icon pointers not found")
    rt["item_icons"] = cfg
    addr, stride, count = _addr(rt["items"]["addr"]), int(rt["items"]["stride"]), int(rt["items"]["count"])
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    result: dict = {}
    undecoded: list[int] = []
    used: set[str] = set()
    for i in range(count):
        item = tables.item(i)
        if not item.name.strip("? "):
            continue
        img = decode_icon(rom, addr + i * stride, cfg["pic_off"], cfg["pal_off"], cfg.get("raw_palettes", False))
        if img is None:
            undecoded.append(i)
            continue
        slug = _slug(item.name) or f"item-{i}"
        if slug in used:
            slug = f"{slug}-{i}"
        used.add(slug)
        px, pal = img
        write_png(out_dir / f"{slug}.png", px, pal)
        result[str(i)] = {"slug": slug, "file": f"{slug}.png"}
    if undecoded:
        result["_undecoded"] = undecoded
    return result
