# M4 Part 1: ROM Data Extraction Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `uv run nuz extract <rom-id>` reads the ROM file and writes trainers, wild encounters, the map-script scan (trainer locations, item balls, hidden items, NPC item gifts, shops, TMs, gift/static Pokémon, badges), TM/tutor learnsets, `areas.json`, `bosses.json` and level caps into `roms/<id>/extracted/`, with an evidence report.

**Architecture:** One package `pipeline/rom/extract/`, one module per data kind. Every table is found by anchors in the ROM (D-050), recorded in `profile.json → rom_tables` with evidence, and decoded with pokeemerald-expansion 1.9.3 layouts as priors confirmed by known values (D-055). Extraction is offline (no emulator) and never prompts. A final module derives areas, bosses and caps from the decoded data.

**Tech Stack:** Python 3.12 (uv), pytest; existing `RomImage`, `RomTables`, `decode_text`, `Profile`.

**Spec:** `docs/superpowers/specs/2026-11-16-m4-part1-rom-data-design.md` (approved, D-074). Parent: `docs/superpowers/specs/2026-11-14-nuzlocke-pipeline-design.md` §5.3, §5.7, §5.12. Decision log: `docs/decision-log.md`.

## Global Constraints

- Use `codegraph explore "<names>"` before reading files; the repo is indexed.
- No Seaglass address, offset or count in Python. Found tables go in `profile.json → rom_tables` as `{addr, stride?, count?, evidence: [...]}`; struct field offsets that differ from 1.9.3 go in module constants only when the anchors prove them, and the evidence string says so.
- 1.9.3 headers are priors; their offset comments are unreliable (D-050). Confirm every field with a decoded known value before trusting it.
- Never guess: an unknown opcode, unknown native, failed pointer validation or unplaceable item goes into the report's "Undecoded" list with its address. Nothing is dropped silently, nothing is filled in.
- Every output names ids and display names: `{"species": 286, "species_name": "Poochyena"}` style (`*_name` suffix).
- Output files are JSON, `indent=1`, keys in insertion order, written atomically (temp file + rename) to `roms/<id>/extracted/`. They're committed.
- Extraction is per ROM, never per run. Variants (starter, difficulty) are all written and tagged `variant: {"starter": ..., "difficulty": ...}`.
- `nuz extract` never prompts. Anything needing the user is written `confirmed: false` and listed under "Needs confirmation" at the top of `extraction_report.md`.
- Expansion layout only (`profile.layout == "expansion"`); on another layout `nuz extract` exits 2 with "extraction supports the expansion layout only (M6 adds others)".
- ROM-dependent tests use `needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), ...)` as in `tests/test_tables.py`. Every module also has synthetic tests on `RomImage.from_bytes`.
- Live tests (if any) are marked `live`. ROMs and saves are never committed.
- **Decision log:** implementers list every open choice, deviation and Seaglass finding under "Decisions" in their report; the controller appends them (next free D-NNN, `rom:seaglass-3.0-b9f4d332` for ROM findings).

## Review Focus

1. **Re-running `nuz tables` after `nuz extract`** must not wipe the new `rom_tables` entries (today `cmd_tables` replaces the whole dict). Test: Task 1 `test_tables_merges_rom_tables`.
2. **A map with null event/script pointers or zero counts** is skipped cleanly, and a map whose events point outside the ROM is reported, not a crash. Test: Task 5 `test_scan_map_without_events`, `test_scan_bad_pointer_reported`.
3. **Script loops and shared scripts** (a `goto` back to an earlier address, the same std script called from 200 NPCs) terminate and are decoded once per entry. Test: Task 4 `test_walk_loop_terminates`.
4. **A trainer no script references** (unused, rematch-only) stays in `trainers.json` with `maps: []`; one fought on two maps lists both. Test: Task 5 `test_trainer_maps_many_and_none`.
5. **Garbage at a table's end** (a pointer outside the ROM, a species id past the count) ends the table or reports the entry; it never raises out of `nuz extract`. Test: Task 2 `test_party_bad_pointer_reported`, Task 3 `test_wild_table_ends_at_terminator`.

---

### Task 1: Map index, region-map names, `nuz extract` scaffold

**Files:**
- Create: `pipeline/rom/extract/__init__.py`, `pipeline/rom/extract/maps.py`, `pipeline/rom/extract/output.py`, `tests/test_extract_maps.py`
- Modify: `pipeline/cli.py` (new `extract` command; `cmd_tables` merges into `rom_tables` instead of replacing)

**Interfaces:**
- Produces:
  - `find_map_groups(rom: RomImage) -> dict | None` → `{"addr", "groups": [map count per group], "evidence"}`. gMapGroups = array of pointers to arrays of MapHeader pointers (`map_header_from_groups` already decodes one). Validate: every header has a layout pointer whose width/height are 1..1024 and an events pointer in the ROM or 0.
  - `find_region_map_names(rom: RomImage) -> dict | None` → `{"addr", "stride", "count", "evidence"}`. `gRegionMapEntries` is `{u8 x, y, width, height; const u8 *name}` (8 bytes). Anchor: an entry whose name pointer decodes to "LITTLEROOT TOWN" or "Littleroot Town" (both cases, D-055), next entry "OLDALE TOWN"/"Oldale Town".
  - `@dataclass MapInfo(group: int, num: int, header_addr: int, mapsec: int, mapsec_name: str, events_ptr: int, scripts_ptr: int)`; MapHeader `mapScripts` @0x08, `regionMapSectionId` u8 @0x14 (confirm: Littleroot's mapsec name is Littleroot Town).
  - `list_maps(rom: RomImage, profile: Profile) -> list[MapInfo]` (reads `rom_tables.map_groups` / `region_map_names`).
  - `output.write_json(rom_id: str, name: str, data) -> Path` (atomic), `output.Report` with `table(name, info)`, `needs_confirmation(text)`, `undecoded(kind, addr, detail)`, `check(name, ok: bool, detail)`, `write(rom_id) -> Path` (`extraction_report.md`: "Needs confirmation", "Checks", "Tables", "Undecoded" sections, in that order).
  - `run_extract(rom_id: str, only: list[str] | None) -> int` in `__init__.py`: loads profile + ROM, finds missing tables, saves profile, runs the steps in order `maps, trainers, encounters, scripts, learnsets, story`, writes the report. Later tasks register their step in a `STEPS` dict `{name: fn(ctx) -> None}`; `ctx` is `@dataclass ExtractCtx(rom_id, rom, profile, tables: RomTables, report: Report, data: dict)` where `data` carries decoded results between steps.
  - CLI: `nuz extract <rom-id> [--only NAME ...]`; exit 0, 1 if a required table was not found, 2 on wrong layout.

- [ ] **Step 1: Write failing tests** — `test_find_map_groups_synthetic` (two groups, three headers, decoy pointer array that fails the layout check is skipped), `test_region_map_names_synthetic` (both name cases), `test_list_maps_mapsec`, `test_tables_merges_rom_tables` (profile with `rom_tables = {"map_groups": {...}}`; after `cmd_tables` it still has `map_groups`), `test_extract_refuses_vanilla_layout` (exit 2, message above), and `@needs_rom test_seaglass_map_index`: Littleroot Town and Route 101 are present with those mapsec names; the map count is recorded in evidence.
- [ ] **Step 2: Run `uv run pytest tests/test_extract_maps.py -v`** — expect failures (module missing).
- [ ] **Step 3: Implement** the interfaces above.
- [ ] **Step 4: Run `uv run pytest tests/test_extract_maps.py -v`, then `uv run nuz extract seaglass-3.0-b9f4d332 --only maps`** — tests pass; `profile.json` gains `map_groups` and `region_map_names` with evidence; `extracted/maps.json` lists every map `{group, num, mapsec, mapsec_name}`.
- [ ] **Step 5: Commit** `feat(extract): map index, region-map names, nuz extract scaffold` (include `profile.json`, `extracted/maps.json`, the report).

### Task 2: Trainers and parties

**Files:**
- Create: `pipeline/rom/extract/trainers.py`, `tests/test_extract_trainers.py`

**Interfaces:**
- Consumes: `ExtractCtx`, `RomTables.species/move/item/ability/learnset`.
- Produces: `find_trainers(rom, tables) -> dict | None` (rom_tables `trainers`: addr, stride, count, evidence); `decode_trainers(ctx) -> list[dict]` stored in `ctx.data["trainers"]` and `trainers.json`. Each trainer: `{id, class, class_name, name, double, ai_flags, items[], party: [mon], party_ptr}`; mon: `{species, species_name, level, moves[], move_names[], computed_moves: bool, item, item_name, ability, ability_name, ivs?, evs?, nature?, nickname?}`.
- Priors (1.9.3 `struct Trainer`): `u64 aiFlags`, `const struct TrainerMon *party`, `u16 items[4]`, `u8 trainerClass`, `u8 encounterMusic_gender`, `u8 trainerPic`, `u8 trainerName[13]`, `bool8 doubleBattle:1`, `u8 partySize`; `struct TrainerMon` per `include/data.h` at `expansion/1.9.3`. Anchor: the trainer name strings (e.g. "ROXANNE"/"Roxanne" and the next gym leader), stride from consecutive known trainers, confirmed by party pointers decoding to valid species ≤ species count and levels 1..100.
- Default moves (when a mon has no moves): the last four level-up moves learned at or below its level, in learn order (`computed_moves: true`). Class names: the trainer-class name table (anchor "LEADER"/"Leader"; record it as rom_tables `trainer_class_names`).

- [ ] **Step 1: Failing tests** — `test_decode_trainer_synthetic` (one trainer, two mons, one with moves), `test_default_moves_last_four` (learnset with 6 moves ≤ level → last four), `test_party_bad_pointer_reported` (party pointer outside ROM → trainer kept with `party: []`, one `undecoded` entry), and `@needs_rom test_seaglass_rival_may_route103`: a trainer named May whose party is exactly Mudkip Lv5 exists (the variant for a Torchic player, D-067), and `test_seaglass_roxanne_is_leader` (class name Leader, party not empty).
- [ ] **Step 2: Run** `uv run pytest tests/test_extract_trainers.py -v` — fail.
- [ ] **Step 3: Implement.** Starter variants: tag each rival trainer's `variant.starter` by the rival's own starter line in its party (Mudkip line → player took Torchic, etc.); record the mapping rule as a Decision. Difficulty: report whether hard-mode parties exist as separate trainers; tag `variant.difficulty` only if they do.
- [ ] **Step 4: Run tests; `uv run nuz extract seaglass-3.0-b9f4d332 --only trainers`** — pass; `trainers.json` written; count in the report.
- [ ] **Step 5: Commit** `feat(extract): trainers and parties`.

### Task 3: Wild encounters

**Files:**
- Create: `pipeline/rom/extract/encounters.py`, `tests/test_extract_encounters.py`

**Interfaces:**
- Produces: `find_wild_headers(rom, maps: list[MapInfo]) -> dict | None` (rom_tables `wild_headers`); `decode_encounters(ctx) -> dict` in `ctx.data["encounters"]` and `encounters.json`: `{"<group>.<num>": {"map_name", "mapsec", "methods": {"land"|"water"|"rock_smash"|"old_rod"|"good_rod"|"super_rod": {"rate": int, "slots": [{species, species_name, min, max, chance}]}}}}`.
- Priors (1.9.3): `struct WildPokemonHeader {u8 mapGroup; u8 mapNum; const WildPokemonInfo *land, *water, *rockSmash, *fishing;}` (20 bytes with padding), terminated by mapGroup 0xFF; `WildPokemonInfo {u8 encounterRate; const WildPokemon *wildPokemon;}`; `WildPokemon {u8 minLevel; u8 maxLevel; u16 species;}`. Slot chances: land 20,20,10,10,10,10,5,5,4,4,1,1; water and rock smash 60,30,5,4,1; fishing slots 0–1 old rod 70,30, 2–4 good rod 60,20,20, 5–9 super rod 40,40,15,4,1. If Seaglass's table has a different shape (e.g. time-of-day), stop and report it as a Decision instead of forcing these priors.
- Anchor: an array of headers whose (group, num) pairs are valid maps from `list_maps` and whose Route 101 land table contains species named Zigzagoon and Wurmple (D1 PDF).

- [ ] **Step 1: Failing tests** — `test_decode_wild_synthetic` (land + fishing split into three rods with the chances above), `test_wild_table_ends_at_terminator` (0xFF group ends; garbage after it ignored; a header pointer outside the ROM ends the table and is reported), `@needs_rom test_seaglass_route101` (land has Zigzagoon and Wurmple; chances sum to 100).
- [ ] **Step 2: Run** — fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run tests; `nuz extract ... --only encounters`** — pass; `encounters.json` written.
- [ ] **Step 5: Commit** `feat(extract): wild encounter tables`.

### Task 4: Event-script decoder

**Files:**
- Create: `pipeline/rom/extract/script.py`, `pipeline/rom/data/expansion_1_9_3_script_cmds.json`, `tests/test_extract_script.py`

**Interfaces:**
- The JSON is generated from `asm/macros/event.inc` at tag `expansion/1.9.3` (commit the generator command in the JSON's `"source"` field): `{"source", "cmds": {"0x02": {"name": "end", "args": []}, "0x5c": {"name": "trainerbattle", "args": "special"}, ...}}`, arg types `byte|half|word|ptr|var`.
- Produces:
  - `@dataclass Cmd(addr: int, op: int, name: str, args: list[int], length: int)`.
  - `decode_at(rom, addr, cmds) -> Cmd | None` (None = unknown opcode).
  - `walk(rom, entry: int, cmds) -> WalkResult` where `WalkResult(cmds: list[Cmd], unknown: list[tuple[int, int]], natives: list[Cmd])`: follows `goto`, `call`, `goto_if`/`call_if` (both branches), `gotostd`/`callstd` into the std script table (anchor it: rom_tables `std_scripts`), stops at `end`/`return`/unknown opcode; a visited set per walk; a global cache keyed by entry address.
  - `trainerbattle` length depends on its type byte (1.9.3 macro: types with/without intro/defeat/continue scripts, double variants); decode its trainer id and every script pointer it carries, and walk those.
  - `special` / `callnative` are stepped over (fixed length) and also returned in `natives` with their argument (special id / native function pointer).

- [ ] **Step 1: Failing tests** (synthetic byte strings) — `test_decode_known_cmds` (setflag, setvar, goto, end), `test_walk_branches_both` (`goto_if` → both paths visited), `test_walk_loop_terminates` (goto back to start), `test_unknown_opcode_reported` (path stops, `(addr, op)` in `unknown`), `test_trainerbattle_lengths` (each type byte gives the right length and trainer id), `test_callnative_stepped_over`.
- [ ] **Step 2: Run** — fail.
- [ ] **Step 3: Generate the JSON, implement the decoder.**
- [ ] **Step 4: Run** — pass.
- [ ] **Step 5: Commit** `feat(extract): event-script decoder (expansion 1.9.3 opcodes)`.

### Task 5: Map-script scan

**Files:**
- Create: `pipeline/rom/extract/scan.py`, `tests/test_extract_scan.py`

**Interfaces:**
- Consumes: `list_maps`, `walk`, `ctx.data["trainers"]`.
- Produces: `scan(ctx) -> list[dict]` in `ctx.data["script_events"]` and `script_events.json`; each event `{type, map: "<g>.<n>", map_name, x?, y?, object_id?, flag?, script, ...type fields}`; also fills each trainer's `maps` list in `trainers.json` (rewritten).
  - `trainer_battle`: `trainer`, `trainer_name`.
  - `item_ball`: object event whose script gives an item via the find-item std script (`setorcopyvar VAR_0x8000 item` + `callstd STD_FIND_ITEM`): `item`, `item_name`, `quantity`, `flag` (the object's flag id).
  - `gift_item`: the same through `STD_OBTAIN_ITEM` (`giveitem`) from an NPC/sign/coord script: `item`, `item_name`, `quantity`, `flag` if a `setflag` follows on that path.
  - `hidden_item`: bg events of the hidden-item kind: `item`, `item_name`, `flag` (bg event union, confirm field order on a known hidden item).
  - `shop`: `pokemart` list (u16 items, 0-terminated): `items[{item, item_name}]`.
  - `gift_mon` / `static_mon`: `givemon` and `setwildbattle` (or their 1.9.3 native forms, found via `natives`): `species`, `species_name`, `level`, `item?`.
  - `badge`: `setflag` of `FLAG_BADGE01_GET`..`FLAG_BADGE08_GET` (1.9.3 `include/constants/flags.h`, values from the header; record them): `badge: 1..8`.
  - TMs are `item_ball`/`gift_item`/`shop` entries whose item is in the TM/HM pocket; add `tm_move`, `tm_move_name` from the item's TM move.
- Map events (1.9.3 `struct MapEvents`, `ObjectEventTemplate`, `CoordEvent`, `BgEvent`): walk object scripts, coord-event scripts, sign scripts and every map-script entry (map script table: `u8 type; ptr` pairs, 0-terminated; types 2 and 4 point to `(var, value, script)` lists).
- Unknown opcodes and unknown natives seen on a path go to `report.undecoded` with map and address; counts of each go in the report.

- [ ] **Step 1: Failing tests** (synthetic map with events) — `test_scan_item_ball`, `test_scan_gift_item_with_flag`, `test_scan_hidden_item`, `test_scan_shop`, `test_scan_badge`, `test_scan_map_without_events`, `test_scan_bad_pointer_reported`, `test_trainer_maps_many_and_none`; `@needs_rom test_seaglass_scan`: Roxanne's battle is on a Rustboro gym map and that map's script sets badge 1; the Route 102/104 area has at least one item ball; Petalburg Woods or Route 104 has a gift item; every Poké Mart shop is non-empty; the Exp. Share gift from Scott in Petalburg (D1 p2) or another D1-listed gift item is found.
- [ ] **Step 2: Run** — fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run; `nuz extract ... --only scripts`** — pass; report lists undecoded counts.
- [ ] **Step 5: Commit** `feat(extract): map-script scan (trainers, items, gifts, shops, badges)`.

### Task 6: TM/HM and tutor learnsets

**Files:**
- Create: `pipeline/rom/extract/learnsets.py`, `tests/test_extract_learnsets.py`

**Interfaces:**
- Produces: `decode_learnsets(ctx) -> dict` in `learnsets.json`: `{"<species id>": {"name", "level_up": [[level, move, move_name]], "teachable": [move, ...], "teachable_names": [...], "tm": [...], "tutor": [...], "evolutions": [...]}}` using existing `RomTables.learnset/evolutions`. `teachable` is the 1.9.3 `teachableLearnset` (u16 list ending in 0xFFFF, the SpeciesInfo pointer field found like `_find_species_fields`); `tm` = teachable ∩ TM/HM moves (from the items table), `tutor` = the rest. If Seaglass keeps separate TM and tutor tables instead, output the same shape and log it.

- [ ] **Step 1: Failing tests** — `test_teachable_split_tm_tutor` (synthetic), `@needs_rom test_seaglass_learnsets` (Torchic level-up starts with Scratch/Growl; Torchic's TM list is not empty).
- [ ] **Step 2: Run** — fail. **Step 3: Implement.** **Step 4: Run; `--only learnsets`** — pass.
- [ ] **Step 5: Commit** `feat(extract): TM/HM and tutor learnsets`.

### Task 7: Areas, bosses, level caps

**Files:**
- Create: `pipeline/rom/extract/story.py`, `tests/test_extract_story.py`

**Interfaces:**
- Consumes: `ctx.data["trainers"|"encounters"|"script_events"]`, `list_maps`.
- Produces:
  - `areas.json`: `{"order_confirmed": bool, "areas": [{id: <mapsec slug>, name, mapsec, order, maps: ["g.n"], encounters: {method: [slots]} (merged over the area's maps, keeping per-map detail under `by_map`), gifts: [...], statics: [...], items: [...], min_wild_level}]}`. Order: by `min_wild_level` ascending (areas with no wild encounters after, by mapsec), ties by mapsec id. The order is also written to `profile.json → area_order: {"order": [ids], "confirmed": false}` unless already confirmed (then the confirmed order is used and kept).
  - `bosses.json`: `{"segments": [{id, index, kind: "badge"|"elite_four"|"champion", badge?, cap, cap_source: "computed"|"rom", boss}], "bosses": [{id, kind: gym|elite_four|champion|rival|team_leader|team_admin, trainer, name, class_name, maps, segment, cap, variant?, team}]}`.
  - Gym order from the `badge` events (badge n → the leader fought on that gym map). Segment caps = max party level of that segment's gym leader / E4 member / Champion. Rival and team bosses (Archie, Maxie, Matt, Shelly, Tabitha, Courtney by class + name) take `segment` = the first segment whose cap ≥ their max level (the design's "segment it falls in"; log the rule as a Decision) and that segment's cap.
  - `find_level_cap_table(rom) -> dict | None`: 1.9.3 `sLevelCapFlagMap` = u32 `(flag, level)` pairs starting with `FLAG_BADGE01_GET`, `FLAG_BADGE02_GET` in order. If found: rom_tables `level_caps`, and `report.check("caps vs ROM", ...)` per segment (difference listed, never auto-fixed). If not found: `report.check("caps vs ROM", False, "cap table not found")`.
  - Unconfirmed items (`area_order`, gym order if any badge script was undecoded) → `report.needs_confirmation`.

- [ ] **Step 1: Failing tests** (synthetic data dicts) — `test_area_groups_maps_by_mapsec`, `test_area_order_by_min_level_and_confirmed_kept`, `test_segments_from_badges`, `test_rival_takes_segment_cap`, `test_cap_table_mismatch_reported`, `@needs_rom test_seaglass_story`: 8 badge segments + 4 E4 + champion; segment 1's boss is Roxanne; caps strictly increase; every boss has a non-empty team.
- [ ] **Step 2: Run** — fail. **Step 3: Implement.** **Step 4: Run; full `uv run nuz extract seaglass-3.0-b9f4d332`** — pass; all files written.
- [ ] **Step 5: Commit** `feat(extract): areas, bosses, level caps` (with all `extracted/` files and the profile).

### Task 8: Checks against the docs and the game, docs, decision log

**Files:**
- Modify: `README.md` (an "Extracting ROM data" section: command, outputs, report, confirming `area_order`), `docs/decision-log.md` (controller)
- Scratch (not committed): a script in the session scratchpad that reads the Seaglass PDF text (`uv run --with pypdf`) and compares each species' "Wild: …" locations and the D1 gift/key-item lists with `encounters.json` / `script_events.json`.

- [ ] **Step 1: Run the full suite** — `uv run pytest` green.
- [ ] **Step 2: Docs cross-check** — run the scratch script; paste the mismatch summary into `extraction_report.md` under Checks (`docs: N species match, M mismatches` with each mismatch explained or fixed).
- [ ] **Step 3: Live spot check** (controller, mGBA running on run-001): pick one `item_ball` or `hidden_item` on a reachable early map, `walk_to` it, `interact`, and confirm the item text names the extracted item. Record the result under Checks.
- [ ] **Step 4: README section; controller logs Decisions (D-075+)**, including Seaglass findings (table addresses, struct differences, cap-table result, undecoded counts).
- [ ] **Step 5: Commit** `docs: M4 part 1 checks, README, decision log`.
