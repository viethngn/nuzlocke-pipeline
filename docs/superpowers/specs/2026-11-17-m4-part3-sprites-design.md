# M4 part 3: sprite export — short design

Status: approved by the user 2026-11-17. Contract: D-072 (sprites + manifest), D-092 (tracked), D-071 (UI uses ROM sprites).

**Intent.** The stream overlay's team bar, the tracker and memorial scenes (M7), and the comic writer's reference art
need the hack's own sprites, taken from the ROM so changed or added species are right.

**Approach (one sensible way).** Anchor everything on tables already found (D-050 style, confirmed on known values):
- Pokémon: the SpeciesInfo pointer fields near the learnset pointers — front pic, back pic, palette, shiny palette,
  icon sprite, icon palette index, and female variants where present — found and confirmed on Torchic.
- Front/back pics and palettes are LZ77-compressed (GBA BIOS format 0x10); icons are uncompressed 4bpp with shared
  icon palettes (anchored by the icon palette index range). Front pics hold the animation frames stacked vertically.
- Trainers: the trainer-pic table indexed by the pic id in `trainers.json` (pic + palette).
- Items: the icon pic/palette pointers in each item's struct (relative to the name anchor, D-084).

**Output.** `uv run nuz sprites <rom-id>` writes `extracted/sprites/`:
`pokemon/<slug>/front-<n>.png`, `back.png`, `shiny-front-<n>.png`, `shiny-back.png` (+ `female-…` variants),
`icons/<slug>/icon-0.png`, `icon-1.png`, `trainers/<pic-id>.png`, `items/<slug>.png`, `sheets/<set>.png` contact sheets,
and `sprites.json` (species/trainer/item id → files, frame size, undecoded list). PNG: indexed colour, index 0
transparent, native size; written with a stdlib (zlib) PNG writer — no new dependency. Slugs as `nuz tables`/D-093
naming (lowercase ASCII, `-`; collisions get `-<id>`). Undecodable sprites are listed, never faked.

**Checks.** Synthetic tests for LZ77, 4bpp → pixels, PNG bytes; ROM tests for Torchic (front 64×64 frames, 2 frames,
non-empty), a known icon and a trainer pic; deterministic output (two runs byte-identical); live: compare one battle
front sprite and one party icon with an mGBA screenshot.

**Non-goals.** Overworld/follower sprites, animations beyond the stored frames, UI.
