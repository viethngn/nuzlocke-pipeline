# M4 part 1: ROM data extraction — design

Status: approved by the user 2026-11-16 (D-074). Parent spec: `2026-11-14-nuzlocke-pipeline-design.md` §5.3, §5.9, §5.12, milestone M4.
M4 is split in three (agreed 2026-11-16): **part 1 data** (this doc), part 2 wiki pages + `tables --json` + `discovery.json`, part 3 sprites.

## 1. Intent

Pull everything the Nuzlocke rules (M5), the wiki (part 2) and the UI (M7) need out of the ROM file itself, so the agent
plans routes, encounters, items and boss fights from data instead of memory or screenshots. Seaglass is the first ROM;
nothing Seaglass-specific goes in code (it goes in `profile.json`, found by anchors, like M3's tables — D-050, D-055).

Done when: `uv run nuz extract seaglass-3.0-b9f4d332` writes the files in §4, and the checks in §6 pass.

## 2. Goals, non-goals, anti-goals

Goals
- Trainers with full parties (species, level, moves, held item, ability, IVs/EVs/nature when set), double/rematch flags, and the map each is fought on.
- Wild encounter tables per map: grass, surf, the three rods, rock smash (and whatever extra methods the ROM has), with slot rates and level ranges.
- A map-script scan that finds: trainer battles, **item balls, hidden items, NPC item gifts (`giveitem`), shop stock, TMs**, gift and static Pokémon, and badge flags set in gym scripts. Each found thing records its map, the NPC/object or tile, and the flag that marks it done when the script has one.
- TM/HM and tutor learnsets (the level-up learnsets and evolutions already exist in `RomTables`).
- `areas.json` and `bosses.json` (the D-072 contracts), and level caps.
- `extraction_report.md`: counts, anchors and evidence per table, and everything that couldn't be decoded.

Non-goals (this part)
- Wiki pages, `tables --json`, `discovery.json` (part 2). Sprites (part 3). The rules engine and verdicts (M5).
- Re-exporting tile layouts: navigation already reads maps from the ROM live (`pipeline/world/`).

Anti-goals
- Guessing. An unknown script command, an unrecognised struct or a pointer that fails validation is listed in the report, never filled in.
- Hard-coding Seaglass addresses or offsets in Python.
- Using the hack's docs or web pages as a data source. They are only for checking (§6).

## 3. Approaches

1. **Anchors in the ROM, the M3 way (chosen).** Find each table from values that survive hacks (name strings, pointer
   tables, the map-header chain M2 already walks), take struct layouts from pokeemerald-expansion as priors, and confirm
   each with known decoded values. Same machinery as `tables.py`; findings and evidence land in `profile.json → rom_tables`.
2. **Parse the hack's documentation.** Only covers what the docs mention (no trainer movesets, no slot rates) and goes
   stale on ROM updates. Used as a check instead.
3. **Hand-written per-ROM data.** Doesn't scale to other hacks (M6). Rejected.

## 4. Outputs (`roms/<id>/extracted/`, committed)

| File | Content |
|---|---|
| `trainers.json` | id, class, name, party (species, level, moves, item, ability, IVs/EVs/nature if set), AI flags, double, items the trainer uses, and `maps` (where the scan found it fought). Default movesets are computed like the engine (last four level-up moves at that level) and marked `computed: true`. |
| `encounters.json` | per map: method → slots `{species, min, max, rate}`, plus the table's encounter rate. |
| `script_events.json` | everything the scan found, typed: `trainer_battle`, `item_ball`, `hidden_item`, `gift_item`, `shop`, `gift_mon`, `static_mon`, `badge` — each with map, x/y or object id, flag, and the script address. |
| `learnsets.json` | per species: TM/HM and tutor moves (level-up and evolutions are re-exported here too, so consumers read one file). |
| `areas.json` | areas (see §5.1) in story order, each with its maps, encounter tables, gift/static Pokémon and items. |
| `bosses.json` | ordered bosses (§5.2) with class, name, location, level cap and team. |
| `extraction_report.md` | per table: address, stride, count, evidence; per check in §6: result; undecoded things listed. |

Item names, species and moves are written as both id and display name.

## 5. The parts that need decisions

### 5.1 Areas (for "first encounter per area")
An area is a **map section** (`regionMapSectionId` in the map header — the location name the game shows), so "Route 104"
covers both its halves and "Petalburg Woods" is its own area. Maps with no encounters and no gifts are kept but marked.
The user's custom groupings (spec §5.7) are a later override layer in `profile.json`, not part of extraction.

**Story order (my call):** order areas by the earliest boss segment they belong to, estimated from the lowest wild level
in the area, ties by map-section id. Written to `profile.json → area_order` with `confirmed: false`; the user confirms
or reorders it once (like gym order in §5.9). Until confirmed, `areas.json` says `order_confirmed: false`.

### 5.2 Bosses and level caps
- **Bosses (user, 2026-11-16):** gym leaders, Elite Four, Champion (from trainer class), plus **every rival fight** and
  **Team Aqua/Magma leaders and admins** (Archie, Maxie, Matt, Shelly, Tabitha, Courtney — matched by class and name).
  All appear in `bosses.json` with `kind: gym | elite_four | champion | rival | team_leader | team_admin`.
- **Segments are one per badge** (then one per Elite Four member and the Champion). Only gym leaders / E4 / Champion
  set caps; rival and team bosses carry `segment` and take that segment's cap.
- **Gym order** comes from the badge flag each gym script sets (`setflag FLAG_BADGEnn_GET` → nn). No user step needed
  when every gym script is decoded; otherwise ask once, store in `profile.json`.
- **Level cap per segment** = the highest level on the next gym leader's team; after the 8th badge, the next Elite
  Four member / Champion (spec §5.7).
- **Seaglass's own caps:** pokeemerald-expansion keeps its caps as a table of (badge flag, level) pairs. Find it by
  anchor (the badge flag ids in order). If found, every computed cap is checked against it and differences are reported,
  not silently fixed. If not found, the report says so.

### 5.3 Map-script scan
Walk every map's scripts from the map header (map scripts, object events, coord events, bg events/signs), following
`call`/`goto`/conditional jumps (both branches), decoding commands with the expansion opcode table (lengths and
argument types). A command whose opcode isn't known stops that path; the path and opcode go in the report.
`special` and `callnative` are stepped over (their length is fixed), and decoded when the native/special is one we know
gives or sets up a Pokémon or item (`givemon`, the wild-battle setup, and Seaglass's own gift natives once identified by
their arguments); unknown natives are listed in the report with their arguments, never dropped silently. (My call.) Trainer
battles, gifts, items, shops, statics and badges come from their commands' arguments. Hidden items come from bg events.

### 5.4 Variants (difficulty, starter)
Extraction is **per ROM**, never per run: `nuz extract` takes no run context. Where a fight has variants, every variant is
written and tagged, e.g. `{"variant": {"starter": "mudkip", "difficulty": "normal"}}` (the rival's team follows the
player's starter; Seaglass has a Hard Mode toggle). M5 picks the variant for the run (run-001: Torchic, Hard Mode off).
If parties are scaled at runtime instead of stored, the report says so. Check 2 compares the live rival with the variant
for starter Torchic. (My call.)

### 5.5 Questions to the user
`nuz extract` never stops to ask. Anything that needs a human (area order, gym order if a badge script can't be
decoded) is written with `confirmed: false` and listed at the top of the report; the user confirms by editing
`profile.json` now, and through the discovery/UI flow once part 2 adds it. (My call.)

### 5.6 ROM scope
Expansion layout only (Seaglass). The vanilla Emerald fixture stays a fixture for M1–M3 decoders; vanilla and CFRU
layouts for extraction come with M6. (My call.)

## 6. Checks (the "done" bar)

1. Known-value anchors per table, as M3 did (e.g. Route 101 has Zigzagoon/Wurmple/Poochyena; Roxanne has Nosepass).
2. **Rival fight from M3:** the party seen live (D-067) equals the extracted trainer.
3. **Docs cross-check (script, not shipped):** the official Seaglass PDF lists each species' wild locations ("Wild: 101,
   103, 118"). Compare against `encounters.json` for every species and list mismatches in the report. Gift Pokémon and
   key items listed in the PDF are matched the same way.
4. Level caps vs Seaglass's own cap table (§5.2).
5. One live spot check: walk to a found item ball or hidden item and confirm it's there (part of the verification task).

Mismatches don't fail the build by themselves; each one is explained in the report or fixed.

## 7. Left to the builder
- Exact anchor choices, struct offsets (confirmed by decoded values), opcode table source and validation thresholds.
- Whether TM/tutor data is one `teachable` list (as in later expansion) or separate; output the same shape either way.
- File-level module split under `pipeline/rom/extract/`.
- CLI: `nuz extract <rom-id> [--only trainers|encounters|scripts|learnsets|areas|bosses]`.

## 8. Decision log
New entries from D-074 on: this design (approach, areas = map sections, story-order heuristic, caps check), then
per-ROM findings as they come (`rom:seaglass-3.0-b9f4d332`).
