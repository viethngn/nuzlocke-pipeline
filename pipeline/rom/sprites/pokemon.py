"""Pokemon sprite export: front/back pics, shiny + female variants and party icons.

Seaglass `SpeciesInfo` (stride 0xD0) sprite pointers, found on the Torchic entry by `find_sprite_fields`
(offsets stored in the profile at export time):
  +0x58 frontPic  +0x5c frontPicFemale  +0x60 backPic  +0x64 backPicFemale   (LZ77, 4bpp, 64x64 frames)
  +0x68 palette   +0x6c paletteFemale   +0x70 shinyPalette  +0x74 shinyPaletteFemale (LZ77, 32 bytes)
  +0x78 iconSprite +0x7c iconSpriteFemale (uncompressed 4bpp, 32x64 = two 32x32 frames)
  +0x86 iconPalIndex (low 3 bits) -> shared icon palette table (0x50 is bodyColor, not the icon palette).
expansion 1.15.2 (`tables.from_layout`): the offsets are the layout's, pics are smol and palettes plain u16s.
The icon palette table is the `SpritePalette {ptr, tag}` array with tags 0xDAC0..0xDAC5.
"""
from __future__ import annotations

import struct
from pathlib import Path

from pipeline.rom.extract.story import slug as slug_of
from pipeline.rom.sprites import gfx
from pipeline.world.rom_image import ROM_BASE

FRAME = 64
FRAME_BYTES = FRAME * FRAME // 2          # 2048
ICON_W, ICON_H = 32, 32
ICON_FRAME_BYTES = ICON_W * ICON_H // 2   # 512
ICON_PAL_MASK = 7
ICON_TAG0 = 0xDAC0

# name -> delta from frontPic
_LAYOUT = {"frontPic": 0, "frontPicFemale": 4, "backPic": 8, "backPicFemale": 12, "palette": 16,
           "paletteFemale": 20, "shinyPalette": 24, "shinyPaletteFemale": 28, "iconSprite": 32,
           "iconSpriteFemale": 36}
# the same fields -> layout species key
_LAYOUT_KEYS = {"frontPic": "front_pic", "frontPicFemale": "front_pic_female", "backPic": "back_pic",
                "backPicFemale": "back_pic_female", "palette": "palette", "paletteFemale": "palette_female",
                "shinyPalette": "shiny_palette", "shinyPaletteFemale": "shiny_palette_female",
                "iconSprite": "icon_sprite", "iconSpriteFemale": "icon_sprite_female"}


def _lz(rom, p: int):
    """Decompressed bytes at pointer p, or None."""
    if not rom.contains(p):
        return None
    try:
        return gfx.decompress_at(rom, p)
    except ValueError:
        return None


def find_icon_palettes(rom) -> dict | None:
    """Shared party-icon palette table: consecutive `{ptr, tag}` entries with tags 0xDAC0, 0xDAC1, ...
    (the game's gMonIconPaletteTable); each ptr is a raw 16-colour palette inside the ROM.

    Returns {"addr": bus addr, "stride": 8, "count": n, "palettes": [bus addr, ...], "evidence": [...]}
    or None. The longest tag chain starting at tag 0xDAC0 wins.
    """
    data = rom.bytes_at(ROM_BASE, len(rom))
    pat = struct.pack("<I", ICON_TAG0)
    best = None
    i = data.find(pat)
    while i >= 0:
        if i % 4 == 0 and i >= 4:
            ptrs = []
            j = i - 4
            while j + 8 <= len(data):
                p, tag = struct.unpack_from("<II", data, j)
                if tag != ICON_TAG0 + len(ptrs) or not rom.contains(p, 32):
                    break
                ptrs.append(p)
                j += 8
            if len(ptrs) >= 2 and (best is None or len(ptrs) > len(best[1])):
                best = (i - 4, ptrs)
        i = data.find(pat, i + 1)
    if best is None:
        return None
    off, ptrs = best
    return {"addr": ROM_BASE + off, "stride": 8, "count": len(ptrs), "palettes": ptrs,
            "evidence": [f"{len(ptrs)} SpritePalette entries {{ptr,tag}} at 0x{ROM_BASE + off:08X}, tags "
                         f"0x{ICON_TAG0:04X}..0x{ICON_TAG0 + len(ptrs) - 1:04X}, each ptr a 32-byte palette"]}


def _species_ids(tables) -> list[int]:
    _, _, count = tables._t("species")
    return [i for i in range(1, count) if tables.species(i).name]


def find_sprite_fields(rom, tables, n_icon_palettes: int | None = None,
                       icon_table_addr: int | None = None) -> dict | None:
    """Offsets of the sprite fields in SpeciesInfo: {"fields": {name: off}, "evidence": [...]} or None.

    The 10 pointers are consecutive (see `_LAYOUT`); the run start is the offset on the Torchic entry
    where frontPic decompresses to whole 64x64 frames, backPic to one frame, both palettes to 32 bytes
    (shiny differing from normal) and iconSprite is a ROM pointer that is not LZ data. iconPalIndex is
    the byte whose low 3 bits are < the palette count on every species and agree most along evolutions.
    """
    ids = _species_ids(tables)
    torchic = next((i for i in ids if tables.species(i).name.lower() == "torchic"), None)
    if torchic is None:
        return None
    addr, stride, _ = tables._t("species")
    ent = addr + torchic * stride
    run = None
    for o in range(0x30, stride - 40, 4):
        front, back = _lz(rom, rom.u32(ent + o)), _lz(rom, rom.u32(ent + o + 8))
        pal, shiny = _lz(rom, rom.u32(ent + o + 16)), _lz(rom, rom.u32(ent + o + 24))
        icon = rom.u32(ent + o + 32)
        if (front and len(front) >= 2 * FRAME_BYTES and len(front) % FRAME_BYTES == 0
                and back and len(back) == FRAME_BYTES and pal and len(pal) == 32
                and shiny and len(shiny) == 32 and pal != shiny
                and rom.contains(icon) and _lz(rom, icon) is None):
            run = o
            break
    if run is None:
        return None
    fields = {name: run + d for name, d in _LAYOUT.items()}
    ev = [f"Torchic: frontPic@+0x{run:x} -> {len(front)} bytes = {len(front) // FRAME_BYTES} frames of 64x64; "
          f"backPic@+0x{run + 8:x} -> 2048; palette@+0x{run + 16:x} and shinyPalette@+0x{run + 24:x} -> 32 "
          f"bytes, differ; iconSprite@+0x{run + 32:x} is a non-LZ ROM pointer",
          "female pointers sit at +4 of each pair (frontPicFemale, backPicFemale, paletteFemale, "
          "shinyPaletteFemale, iconSpriteFemale): they decode on forms that have them (Combusken front)"]
    pal_tbl = icon_table_addr
    n = n_icon_palettes or 6
    votes: dict[int, int] = {}
    if pal_tbl:
        data = rom.bytes_at(ROM_BASE, len(rom))
        needle = struct.pack("<I", pal_tbl)
        i = data.find(needle)
        while i >= 0:
            if i % 4 == 0 and i >= 4:
                k = struct.unpack_from("<I", data, i - 4)[0] - addr
                if 0 <= k < stride:
                    # Thumb code before the literal pair: `ldrb Rd,[Rn,#imm]` reads the byte at k+imm
                    for h in range(max(0, i - 0x48), i - 4, 2):
                        hw = struct.unpack_from("<H", data, h)[0]
                        if hw & 0xF800 == 0x7800:
                            off = k + ((hw >> 6) & 31)
                            votes[off] = votes.get(off, 0) + 1
            i = data.find(needle, i + 1)
    cand = sorted(votes.items(), key=lambda kv: -kv[1])
    for off, v in cand:
        if v >= 2 and all((rom.u8(addr + sid * stride + off) & ICON_PAL_MASK) < n for sid in ids):
            fields["iconPalIndex"] = off
            ev.append(f"iconPalIndex@+0x{off:x} (low 3 bits): {v} Thumb functions that index the icon palette "
                      f"table 0x{pal_tbl:08X} read `ldrb [gSpeciesInfo+k+imm]` at this offset then mask with 7 "
                      f"(lsls 29 / lsrs 29-26); values < {n} on all {len(ids)} named species")
            break
    return {"fields": fields, "evidence": ev}


def _rel(p: Path, root: Path) -> str:
    return p.relative_to(root).as_posix()


def export_pokemon(rom, tables, out_dir: Path) -> dict:
    """Write pokemon + icon PNGs under `out_dir` (pokemon/<slug>/, icons/<slug>/).

    Finds and stores sprite offsets / the icon palette table in `tables.profile.rom_tables` when
    absent (the caller saves the profile). Returns
      {"species": {"<id>": {slug, name, frame_size, front[], back, shiny_front[], shiny_back,
                            female{...}?, icon[], icon_palette}},
       "missing": [{id, name, parts[]}],            # required pointers that are null
       "undecoded": [{id, name, part, reason}]}     # pointers that did not decode
    Parts that cannot be decoded are omitted from the entry, never faked. Paths are relative to out_dir.
    """
    out_dir = Path(out_dir)
    rt = tables.profile.rom_tables
    sp = rt["species"]
    if not (rt.get("icon_palettes") or {}).get("palettes"):
        ip = find_icon_palettes(rom)
        if ip:
            rt["icon_palettes"] = ip
    pal_addrs = (rt.get("icon_palettes") or {}).get("palettes", [])
    from_layout = getattr(tables, "from_layout", False)
    if not from_layout and "frontPic" not in (sp.get("fields") or {}):
        found = find_sprite_fields(rom, tables, len(pal_addrs) or None,
                                   (rt.get("icon_palettes") or {}).get("addr"))
        if found:
            sp.setdefault("fields", {}).update(found["fields"])
            sp.setdefault("evidence", []).extend(found["evidence"])
    f = sp.get("fields") or {}
    if from_layout:
        S = tables._L["species"]
        f = {name: S[key] for name, key in _LAYOUT_KEYS.items()}
        f["iconPalIndex"] = S["icon_pal_index"][0]      # iconPalIndex:3 starts its byte (include/pokemon.h)
    addr, stride, count = tables._t("species")
    icon_pals = []
    for p in pal_addrs:
        try:
            icon_pals.append(gfx.palette(rom.bytes_at(p, 32)))
        except Exception:
            icon_pals.append(None)

    result: dict = {"species": {}, "missing": [], "undecoded": []}
    used: set[str] = set()
    for sid in range(1, count):
        name = tables.species(sid).name
        if not name:
            continue
        base = slug_of(name) or f"species-{sid}"
        slug = base if base not in used else f"{base}-{sid}"
        used.add(slug)
        ent = addr + sid * stride
        entry: dict = {"slug": slug, "name": name, "frame_size": [FRAME, FRAME]}
        missing: list[str] = []
        pdir, idir = out_dir / "pokemon" / slug, out_dir / "icons" / slug

        def ptr(field: str) -> int:
            return rom.u32(ent + f[field]) if field in f else 0

        def bad(part: str, reason: str):
            result["undecoded"].append({"id": sid, "name": name, "part": part, "reason": reason})

        def load_pal(field: str, part: str):
            p = ptr(field)
            if not p:
                return None
            try:
                d = gfx.palette_bytes_at(rom, p, from_layout)
            except ValueError:
                d = None
            if d is None or len(d) < 32:
                bad(part, f"palette at 0x{p:08X} did not decompress to 32 bytes")
                return None
            return gfx.palette(d)

        def pic(field: str, pal, part: str, stem: str, frames: bool):
            p = ptr(field)
            if not p:
                return None
            d = _lz(rom, p)
            if d is None:
                bad(part, f"pointer 0x{p:08X} is not a decodable compressed block")
                return None
            if len(d) == 0 or len(d) % FRAME_BYTES:
                bad(part, f"{len(d)} bytes is not a whole number of 64x64 frames")
                return None
            if pal is None:
                bad(part, "no palette")
                return None
            pdir.mkdir(parents=True, exist_ok=True)
            paths = []
            for k in range(len(d) // FRAME_BYTES if frames else 1):
                px = gfx.tiles_to_pixels(d[k * FRAME_BYTES:(k + 1) * FRAME_BYTES], FRAME, FRAME)
                fp = pdir / (f"{stem}-{k}.png" if frames else f"{stem}.png")
                gfx.write_png(fp, px, pal)
                paths.append(_rel(fp, out_dir))
            return paths

        def variant(prefix, front_f, back_f, pal_f, shiny_f, fb_pal, fb_shiny, tag):
            pal = load_pal(pal_f, tag + "palette") or fb_pal
            shiny = load_pal(shiny_f, tag + "shinyPalette") or fb_shiny
            r = {}
            for key, field, pl, stem, frames in (
                    ("front", front_f, pal, prefix + "front", True),
                    ("back", back_f, pal, prefix + "back", False),
                    ("shiny_front", front_f, shiny, prefix + "shiny-front", True),
                    ("shiny_back", back_f, shiny, prefix + "shiny-back", False)):
                paths = pic(field, pl, tag + key, stem, frames)
                if paths:
                    r[key] = paths if frames else paths[0]
            return r, pal, shiny

        main, pal, shiny = variant("", "frontPic", "backPic", "palette", "shinyPalette", None, None, "")
        entry.update(main)
        for field, label in (("frontPic", "front"), ("backPic", "back"), ("palette", "palette"),
                             ("shinyPalette", "shiny_palette")):
            if not ptr(field):
                missing.append(label)
        fem, _, _ = variant("female-", "frontPicFemale", "backPicFemale", "paletteFemale",
                            "shinyPaletteFemale", pal, shiny, "female_")
        if fem:
            entry["female"] = fem
        idx = rom.u8(ent + f["iconPalIndex"]) & ICON_PAL_MASK if "iconPalIndex" in f else None
        ipal = icon_pals[idx] if idx is not None and idx < len(icon_pals) else None
        for field, stem, tag in (("iconSprite", "icon", "icon"),
                                 ("iconSpriteFemale", "female-icon", "female_icon")):
            p = ptr(field)
            if not p:
                if field == "iconSprite":
                    missing.append("icon")
                continue
            if ipal is None:
                bad(tag, f"icon palette index {idx} has no palette")
                continue
            if not rom.contains(p, 2 * ICON_FRAME_BYTES):
                bad(tag, f"icon pointer 0x{p:08X} outside the ROM")
                continue
            px = gfx.tiles_to_pixels(rom.bytes_at(p, 2 * ICON_FRAME_BYTES), ICON_W, 2 * ICON_H)
            idir.mkdir(parents=True, exist_ok=True)
            paths = []
            for k in range(2):
                fp = idir / f"{stem}-{k}.png"
                gfx.write_png(fp, px[k * ICON_H:(k + 1) * ICON_H], ipal)
                paths.append(_rel(fp, out_dir))
            if field == "iconSprite":
                entry["icon"] = paths
            else:
                entry.setdefault("female", {})["icon"] = paths
        if idx is not None:
            entry["icon_palette"] = idx
        if missing:
            result["missing"].append({"id": sid, "name": name, "parts": missing})
        result["species"][str(sid)] = entry
    return result
