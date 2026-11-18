"""Sprite export: Pokemon, trainers and items -> PNG files, a manifest and contact sheets."""
from __future__ import annotations

import json
from pathlib import Path

from pipeline.paths import rom_dir

TM_REASON = ("TM/HM icon pointers are zero in the item struct; the game draws a shared disc icon "
             "tinted by move type in code, so there is no per-item image to export")
SHEETS = {  # name -> (columns)
    "pokemon-front": 24, "icons": 32, "trainers": 12, "items": 32,
}


def _sheet(out: Path, name: str, files: list[Path], cols: int) -> int:
    from pipeline.rom.sprites import gfx
    imgs = [gfx.read_png_indexed(f) for f in files]
    if not imgs:
        return 0
    (out / "sheets").mkdir(parents=True, exist_ok=True)
    gfx.write_png_rgba(out / "sheets" / f"{name}.png", gfx.contact_sheet(imgs, cols))
    return len(imgs)


def build_sprites(rom, tables, trainers: list[dict], out: Path) -> dict:
    """Export every sprite kind under `out` and write sheets + sprites.json; returns the manifest."""
    import shutil

    from pipeline.rom.extract import items as item_ext
    from pipeline.rom.sprites.items import export_items
    from pipeline.rom.sprites.pokemon import export_pokemon
    from pipeline.rom.sprites.trainers import export_trainers

    for d in ("pokemon", "icons", "trainers", "items", "sheets"):
        shutil.rmtree(out / d, ignore_errors=True)
    out.mkdir(parents=True, exist_ok=True)

    pk = export_pokemon(rom, tables, out)
    tr = export_trainers(rom, tables, trainers, out / "trainers")
    it = export_items(rom, tables, out / "items")
    undecoded: list = [{"kind": "pokemon", **u} for u in pk["undecoded"]]
    undecoded += [{"kind": "pokemon", "id": m["id"], "name": m["name"], "part": p, "reason": "null pointer"}
                  for m in pk["missing"] for p in m["parts"]]
    undecoded += [{"kind": "trainer", "pic_id": i, "reason": "pic or palette did not decode"}
                  for i in tr.pop("_undecoded", [])]
    bad_items = it.pop("_undecoded", [])
    tm = [i for i in bad_items if item_ext.is_tm(rom, tables, int(i))]       # the TM/HM pocket, read from the item data
    if tm:
        undecoded.append({"kind": "item", "ids": sorted(tm), "range": [min(tm), max(tm)], "reason": TM_REASON})
    other = [i for i in bad_items if i not in tm]
    if other:
        undecoded.append({"kind": "item", "ids": sorted(other), "reason": "icon did not decode"})

    for v in tr.values():
        v["file"] = f"trainers/{v['file']}"
    for v in it.values():
        v["file"] = f"items/{v['file']}"

    sheets = {
        "pokemon-front": [out / e["front"][0] for e in pk["species"].values() if e.get("front")],
        "icons": [out / e["icon"][0] for e in pk["species"].values() if e.get("icon")],
        "trainers": [out / v["file"] for v in tr.values()],
        "items": [out / v["file"] for v in it.values()],
    }
    counts = {k: _sheet(out, k, files, SHEETS[k]) for k, files in sheets.items()}
    manifest = {"pokemon": pk["species"], "trainers": tr, "items": it, "undecoded": undecoded,
                "counts": {"pokemon": len(pk["species"]), "trainers": len(tr), "items": len(it),
                           "undecoded": len(undecoded), "sheets": counts}}
    (out / "sprites.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    return manifest


def export_sprites(rom_id: str) -> Path:
    """Export all sprites for `rom_id` to extracted/sprites/; returns the manifest path.

    Saves the profile (found sprite offsets and evidence). Deterministic: a second run rewrites
    identical bytes.
    """
    from pipeline.rom.profile import load_profile, save_profile
    from pipeline.rom.tables import RomTables
    from pipeline.world.rom_image import RomImage

    root = rom_dir(rom_id)
    roms = sorted((root / "rom").glob("*.gba"))
    if not roms:
        raise FileNotFoundError(f"no .gba in {root / 'rom'}")
    rom = RomImage(roms[0])
    prof = load_profile(rom_id)
    tables = RomTables(rom, prof)
    tj = root / "extracted" / "trainers.json"
    trainers = json.loads(tj.read_text()) if tj.exists() else []
    out = root / "extracted" / "sprites"
    build_sprites(rom, tables, trainers, out)
    save_profile(prof)
    return out / "sprites.json"
