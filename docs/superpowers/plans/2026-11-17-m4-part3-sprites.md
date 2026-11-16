# M4 Part 3: Sprite Export Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `uv run nuz sprites <rom-id>` exports Pokémon (front frames, back, shiny, female, icons), trainer and item sprites from the ROM as PNGs with a `sprites.json` manifest and contact sheets.

**Architecture:** `pipeline/rom/sprites/` — `gfx.py` (LZ77, 4bpp tiles → pixels, GBA palettes, PNG writer, contact sheet), `pokemon.py`, `trainers.py`, `items.py`, `__init__.py` (`export_sprites`, manifest, CLI). Pointers come from tables already in `profile.json → rom_tables`, new fields confirmed on known values and recorded with evidence.

**Tech Stack:** Python 3.12 stdlib (zlib, struct); existing RomTables / RomImage.

**Spec:** `docs/superpowers/specs/2026-11-17-m4-part3-sprites-design.md`; D-072, D-092.

## Global Constraints

- Use `codegraph explore "<names>"` before reading files.
- No new dependency. No ROM/save/patch ever committed (D-090); sprites ARE committed (D-092).
- No Seaglass address/offset hard-coded: new table/field offsets go in `profile.json → rom_tables` (or the species `fields` dict) with evidence, found from decoded values.
- Deterministic output (two runs byte-identical: fixed zlib level, sorted iteration, no timestamps in PNGs).
- Undecodable sprite → listed in `sprites.json["undecoded"]` with id and reason; never a placeholder image.
- Implementers list choices/deviations/findings under "Decisions" in their report; the controller writes the decision log.

## Review Focus

1. **A species with no back pic / shiny palette / female variant** (blank ids, forms sharing a base pic) → skipped or shared cleanly, manifest says so. Test: Task 2 `test_missing_parts_listed`.
2. **LZ77 data that runs past its declared size or off the ROM** → error caught, sprite listed undecoded. Test: Task 1 `test_lz77_truncated_raises`, Task 2 `test_bad_pointer_undecoded`.
3. **Two species with the same slug** (forms named like their base) → `-<id>` suffix, stable. Test: Task 2 `test_slug_collision`.
4. **Re-running** gives byte-identical files. Test: Task 4 step.
5. **Palette colour 0** is transparent in every PNG. Test: Task 1 `test_png_transparency`.

---

### Task 1: Graphics primitives

**Files:** Create `pipeline/rom/sprites/__init__.py` (empty for now), `pipeline/rom/sprites/gfx.py`, `tests/test_sprites_gfx.py`

**Produces:** `lz77_decompress(data: bytes) -> bytes` (GBA 0x10 header; raises `ValueError` on truncation/bad header); `decompress_at(rom, addr) -> bytes`; `palette(raw: bytes) -> list[tuple[int,int,int]]` (16 BGR555 → RGB888 via `(c << 3) | (c >> 2)`); `tiles_to_pixels(data: bytes, width: int, height: int) -> list[list[int]]` (4bpp 8×8 tiles, row-major tiles, low nibble = left pixel); `write_png(path, pixels, pal, transparent=0) -> None` (indexed PNG, tRNS for index 0, zlib level 9, no time chunk); `contact_sheet(images: list[tuple[pixels, pal]], cols: int) -> (pixels, pal_rgba)` — implementer's choice of representation (sheet may be RGBA truecolour).

- [ ] Step 1: failing tests — `test_lz77_roundtrip_known_vector` (hand-built compressed block with literals and a back-reference), `test_lz77_truncated_raises`, `test_palette_conversion` (0x7FFF → (255,255,255), 0x001F → (255,0,0)), `test_tiles_to_pixels` (2×1 tiles), `test_png_transparency` (parse the written PNG: IHDR 4-bit indexed, PLTE, tRNS first byte 0), `test_png_deterministic`.
- [ ] Step 2–4: run (fail), implement, run (pass); full suite.
- [ ] Step 5: commit `feat(sprites): LZ77, 4bpp, palettes, PNG writer`.

### Task 2: Pokémon sprites

**Files:** Create `pipeline/rom/sprites/pokemon.py`, `tests/test_sprites_pokemon.py`

**Consumes:** Task 1; `RomTables` species table and `rom_tables.species.fields`. **Produces:** `find_sprite_fields(rom, tables) -> dict` (SpeciesInfo offsets for frontPic, frontPicSize?, backPic, palette, shinyPalette, iconSprite, iconPalIndex, female variants if any — priors from expansion 1.9.3 `struct SpeciesInfo`, confirmed on Torchic: its front pic decompresses to a whole number of 64×64 frames, palette decompresses to 32 bytes, icon index is small); `find_icon_palettes(rom) -> dict` (the shared icon palette table: 6 palettes of 16 colours, anchored by being the target of the code/table that the icon index selects — implementer finds and records evidence); `export_pokemon(ctx_like) -> dict` (manifest part: `{"<species id>": {"slug", "name", "frame_size": [64,64], "front": [...], "back": ..., "shiny_front": [...], "shiny_back": ..., "female": {...}?, "icon": [...]}}`) writing under `extracted/sprites/pokemon/<slug>/` and `icons/<slug>/`.
- Skip blank-name ids. Forms with their own pics get their own slug (`-<id>` on collision).

- [ ] Step 1: failing tests — synthetic species entry with LZ pics → files + manifest; `test_missing_parts_listed`; `test_bad_pointer_undecoded`; `test_slug_collision`; `@needs_rom test_seaglass_torchic` (2 front frames 64×64, back 64×64, shiny palette differs from normal, icon 2 frames 32×32, colour 0 transparent).
- [ ] Step 2–4: run, implement, run; record offsets in profile with evidence.
- [ ] Step 5: commit `feat(sprites): pokemon front/back/shiny/icons`.

### Task 3: Trainer and item sprites

**Files:** Create `pipeline/rom/sprites/trainers.py`, `pipeline/rom/sprites/items.py`, `tests/test_sprites_other.py`

**Consumes:** Task 1; `trainers.json` (pic id at Trainer +0x12, D-078), items table (name anchor, struct starts 0x14 before it, D-084). **Produces:** `find_trainer_pics(rom, tables) -> dict` (gTrainerSprites-style table: pic pointer + palette pointer per pic id; anchored on a known trainer's pic decoding to a 64×64 image), `export_trainers(...) -> dict` (`{"<pic id>": {"file", "trainers": [ids]}}`), `export_items(...) -> dict` (`{"<item id>": {"slug", "file"}}`; icon pic/palette pointers in the item struct — find their offsets by decoding Poké Ball/Potion icons to 24×24).
- [ ] Step 1: failing tests — synthetic; `@needs_rom`: Roxanne's pic decodes 64×64; Poké Ball icon 24×24 with transparent corner.
- [ ] Step 2–4: run, implement, run.
- [ ] Step 5: commit `feat(sprites): trainer and item sprites`.

### Task 4: `nuz sprites`, manifest, sheets, live check, docs

**Files:** Modify `pipeline/rom/sprites/__init__.py`, `pipeline/cli.py`, `README.md`, `docs/decision-log.md`; Test `tests/test_sprites_export.py`

**Produces:** `export_sprites(rom_id) -> Path` writing `extracted/sprites/sprites.json` (`{"pokemon": …, "trainers": …, "items": …, "undecoded": [...], "counts": {...}}`) and `sheets/pokemon-front.png`, `sheets/icons.png`, `sheets/trainers.png`, `sheets/items.png`; CLI `nuz sprites <rom-id>`.
- [ ] Step 1: failing test — export on a synthetic ROM writes the manifest shape; second run byte-identical.
- [ ] Step 2–4: run, implement, run; `uv run nuz sprites seaglass-3.0-b9f4d332` twice, `git status` clean after the second.
- [ ] Step 5: live (mGBA running): take an mGBA screenshot in a battle or party menu via the bridge, compare one front sprite and one party icon with the exported PNGs (pixel compare of the region, allowing the screen's palette/position), record the result.
- [ ] Step 6: README "Sprites" section; decision log entries (next D-NNN); full suite; commit with the exported sprites.
