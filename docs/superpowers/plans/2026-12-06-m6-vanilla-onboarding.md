# M6 slice 1: vanilla onboarding Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Vanilla Emerald goes from a clean ROM to ready to play through the same commands as Seaglass, on a layout the code reads from a description instead of from hard-coded expansion offsets.

**Architecture:** A `LayoutSpec` (offsets and sizes per struct, one JSON per base, the expansion one equal to today's constants) is loaded from the profile and used by `RomTables` and the extract steps. A known SHA-1 gets its symbols from a tracked pret `.sym` file; where a symbol is missing or a decoded value fails its anchor, the existing anchor-based discovery finds the table and the result is checked on known values.

**Tech Stack:** Python 3 (uv, pytest), the existing mGBA bridge and nuz MCP tools; pret/pokeemerald source (verified before use).

**Spec:** `docs/superpowers/specs/2026-12-06-m6-vanilla-onboarding-design.md` (decisions D-359 to D-361).

## Global Constraints
- Seaglass output and the suite stay unchanged: `uv run pytest -q -m "not live"` passes before and after every task.
- Every vanilla offset is checked against pret/pokeemerald source and decoded known values before use; anything unread is reported, never guessed.
- ROMs, saves and states are never committed; layout JSON, `.sym` files and code are.
- Tools stay ROM independent: no play logic or hack-specific code in `nuz` tools.
- Each change appends a decision-log entry (next free `D-NNN`) and updates `docs/handover.md` in the same commit.
- Use `codegraph explore` before reading files. Cite pret source for each game rule.

## Review Focus
- A vanilla ROM of an unknown revision (no `.sym`): onboarding must say so and use discovery, not read wrong addresses.
- A species or move id past the vanilla table count (e.g. 412 on Emerald): readers return "out of range", not expansion-sized garbage.
- A profile saved by `nuz tables` on vanilla then re-run: idempotent, no stale expansion fields.
- A stray `layout: "expansion"` default (runner, storage) on a vanilla profile: refused, not used.
- Type chart ids: Normal is 0 in vanilla and 1 in expansion; the calc must receive the right names.

---

### Task 1: Pret sources, verified vanilla facts, symbols file
**Files:** Create `pipeline/rom/data/symbols/f3ae088181bf583e55daf962a92bb46f4f1d07b7.sym` (from pret/pokeemerald `symbols` branch), `pipeline/rom/data/vanilla_pokeemerald_facts.md` (each fact with its pret file and line). Clone pret to git-ignored `.scratch/pret/` (add to `.gitignore`).
**Interfaces:** Produces: the facts file the later tasks cite; the `.sym` file.
- [ ] Clone `pret/pokeemerald` (master and `symbols` branch) into `.scratch/pret/`; add `.scratch/` to `.gitignore`.
- [ ] Write the facts file: struct sizes and field offsets for SpeciesInfo (`gBaseStats`), BattleMove, ItemInfo, Trainer and its four party-mon variants, evolution, learnset format, type chart, WildPokemonHeader, InGameTrade, status2/status3 bits, MOVE_TARGET bits, with the pret path and line.
- [ ] Check: each fact carries a source line; run a script that decodes Bulbasaur (45/49/49/45/65/65) and Treecko from the Emerald ROM with those offsets and prints them. Expected: matches the known base stats.
- [ ] Commit.

### Task 2: LayoutSpec and engine identity
**Files:** Create `pipeline/rom/layout.py`, `pipeline/rom/data/layout_expansion_1_9_3.json`, `pipeline/rom/data/layout_pokeemerald.json`. Modify `pipeline/rom/engine.py`, `pipeline/rom/doctor.py`. Test `tests/test_layout.py`.
**Interfaces:**
- Produces: `@dataclass class LayoutSpec: name: str; structs: dict[str, dict]` and `def load_layout(profile: Profile) -> LayoutSpec` (profile.layout "expansion" → expansion spec, "vanilla" → pokeemerald spec, otherwise `LayoutError`); `engine_mismatch(profile)` accepts `ENGINE` or `"pokeemerald"` and still names both on a mismatch.
- [ ] Test `test_expansion_spec_matches_current_constants`: for Seaglass's profile, `load_layout(p).structs["move"]["size"] == 0x38` and the species name offset equals `SPECIES_NAME_OFF` in `pipeline/rom/tables.py`.
- [ ] Test `test_vanilla_spec_species_size_28` and `test_unknown_layout_raises`; run, expect FAIL.
- [ ] Implement the loader and the two JSON files (expansion values copied from the constants; vanilla from Task 1). Make `engine_mismatch` accept both engines.
- [ ] Run `tests/test_layout.py` and `tests/test_doctor.py`: PASS. Commit.

### Task 3: Symbols import for a known SHA-1
**Files:** Create `pipeline/rom/symbols.py`; Modify `pipeline/rom/onboard.py`. Test `tests/test_symbols.py`.
**Interfaces:**
- Produces: `def parse_sym(text: str) -> dict[str, int]`, `def sym_file_for(sha1: str) -> Path | None`, `def apply_symbols(profile: Profile, syms: dict[str, int]) -> list[str]` (names filled; each entry gets evidence "pret symbols <sha1>"; it never overwrites a symbol already verified live).
- [ ] Test `test_parse_sym_reads_name_and_address`, `test_unknown_sha1_returns_none`, `test_apply_fills_gPlayerParty_0x020244EC_for_emerald` (assert against `roms/emerald-us-f3ae0881/profile.json`'s existing value); run, FAIL.
- [ ] Implement. `onboard` calls `apply_symbols` when `sym_file_for(info.sha1)` exists, otherwise says "no symbols for this ROM: discovery will decide".
- [ ] Run tests: PASS. Commit.

### Task 4: RomTables and `nuz tables` on vanilla
**Files:** Modify `pipeline/rom/tables.py` (`RomTables.species/move/ability/item/learnset/evolutions/type_chart`, `discover_tables`), `pipeline/cli.py:cmd_tables`. Test `tests/test_tables_vanilla.py` (skipped when the Emerald ROM is absent).
**Interfaces:** Consumes `load_layout`. Produces: `discover_tables(rom, layout: LayoutSpec | None = None)` (None keeps expansion behaviour), vanilla tables recorded in `profile.rom_tables` with `fields`; names from the separate `gSpeciesNames`, `gMoveNames`, `gAbilityNames` tables; chart ids shifted so Normal is 0 and returned under the same names as expansion.
- [ ] Tests on the Emerald fixture: `species(1).name == "BULBASAUR"` and base HP 45; `species(277).name == "TREECKO"`; `moves(33).name == "TACKLE"` power 35; `type_chart()["WATER"]["FIRE"] == 2.0`; `species(412)` raises `TablesError` (out of range); run, FAIL.
- [ ] Implement vanilla readers behind the spec; take table addresses from the symbols file first, then from `discover_tables` anchors (fallback), and record which one decided in `evidence`.
- [ ] Run the new tests and `tests/test_tables.py`, `tests/test_species_count.py`: PASS. Commit.

### Task 5: Extract steps part 1: species, items, learnsets, evolutions
**Files:** Modify `pipeline/rom/extract/__init__.py` (remove the layout refusal; choose the layout by `load_layout`), `species.py`, `items.py`, `learnsets.py`; data files `evo_methods`, `hold_effects` for vanilla. Test `tests/test_extract_vanilla_basic.py`.
**Interfaces:** Consumes Task 4. Produces `extracted/species.json`, `items.json`, `learnsets.json` for vanilla in the same shape as Seaglass.
- [ ] Tests: Emerald `species.json["277"]["name"] == "TREECKO"`; Treecko's level-up learnset starts Pound, Leer; `items.json` has "POTION" with price 300; the Pokémon with a trade evolution lists its method name; run, FAIL.
- [ ] Implement via the spec fields (growth +0x13, u8 exp yield, 44-byte items, the vanilla learnset and evolution formats).
- [ ] Run new tests plus the Seaglass extract tests (`tests/test_extract_*.py`): PASS. Commit.

### Task 6: Extract steps part 2: trainers, encounters, trades
**Files:** Modify `pipeline/rom/extract/trainers.py`, `encounters.py`, `trades.py`. Test `tests/test_extract_vanilla_world.py`.
**Interfaces:** Consumes the spec's `trainer`, `party_mon`, `wild_header`, `trade` structs. Produces `trainers.json`, `encounters.json`, `trades.json`.
- [ ] Tests: Roxanne's party is Geodude 12, Geodude 12, Nosepass 15 (read from `trainers.json`); Route 101 land encounters include ZIGZAGOON, WURMPLE, POOCHYENA; the in-game trade table has the vanilla entries with nickname length 11; run, FAIL.
- [ ] Implement: partyFlags picks the party-mon variant; nature and ability come from personality; the four-field wild header.
- [ ] Run new tests and Seaglass tests: PASS. Commit.

### Task 7: Extract steps part 3: script scan, areas, bosses, maps
**Files:** Modify `pipeline/rom/extract/script.py`, `scan.py`, `story.py`, `vars.py`, `battle_text.py`, `battle_script.py`, `maps.py` and add the vanilla data JSONs next to the 1.9.3 ones in `pipeline/rom/data/`. Test `tests/test_extract_vanilla_scan.py`.
**Interfaces:** Produces `areas.json`, `bosses.json` (gyms, E4, Champion, rivals, Team Aqua/Magma) with level caps, `items found`, gifts and static Pokémon.
- [ ] Tests: `bosses.json` has Roxanne with a level cap of 15 and the Champion Wallace (Emerald), eight badge segments; item balls on Route 102 are listed; an unknown script command is reported, not guessed; run, FAIL.
- [ ] Implement with the vanilla opcode table from pret `event.inc` and vanilla specials index.
- [ ] Run new tests and Seaglass script tests: PASS. Commit.

### Task 8: Discovery on vanilla
**Files:** Modify `pipeline/rom/discover/runner.py:314-318`, `storage.py:17`, `battle.py:150`, `field_menus.py`, `doubles.py`, `load_map.py`. Test `tests/test_discover_vanilla.py`.
**Interfaces:** `run_discovery` takes the layout from the profile and refuses a profile with none; steps read the vanilla `RomTables` from Task 4.
- [ ] Test `test_runner_refuses_a_default_layout` (a profile without layout does not fall back to expansion), `test_battle_ability_u8_on_vanilla`; run, FAIL.
- [ ] Implement; keep each existing check as is.
- [ ] Run tests: PASS. Commit.

### Task 9: Play tool constants
**Files:** Modify `pipeline/battle/state.py` (STATUS2_FIELDS per layout), `mechanics.py`, `preview_doubles.py:230`, `exec/executor.py:196`, `state/reader.py` constants listed in `ENGINE_FACTS`. Test `tests/test_play_vanilla.py`.
**Interfaces:** Constants chosen by `load_layout(profile)`; Seaglass values unchanged.
- [ ] Tests: vanilla status2 bit for focus energy equals the pret value (Task 1 facts); `preview_doubles` accepts a vanilla move-target layout; the calc receives the Gen 3 type chart with right names; run, FAIL.
- [ ] Implement behind the layout; no play logic.
- [ ] Run new tests and the full suite: PASS. Commit.

### Task 10: Fallback proof
**Files:** Test `tests/test_vanilla_fallback.py`.
- [ ] Test `test_discovery_finds_tables_without_symbols`: hide the `.sym` file (monkeypatch `sym_file_for` to None) and assert `discover_tables` + the Task 4 readers return the same species, move, item and type-chart tables as with symbols; also `test_unknown_sha1_onboard_says_discovery_decides`.
- [ ] Fix whatever differs in the fallback; PASS. Commit.

### Task 11: Live check and documentation
- [ ] `uv run nuz onboard`/`extract`/`tables`/`discover` on `roms/emerald-us-f3ae0881` end to end; commit the generated profile and extracted data (not the ROM).
- [ ] Live run (`./start.sh emerald-us-f3ae0881 <run-id>`, `uv run pytest -m live`, then the nuz tools): walk, first rival battle, catch, bag, heal, save, nickname, learn a move, PC, Fly, boss info and caps, with minimal test cheats on a test run only.
- [ ] Update `docs/handover.md` (section 1 and the "ROM independent" caveats) and add the decision-log entry; commit.

## Self-review (done)
Spec coverage: layout switch (T2, T4-T7), discovery fallback (T4, T10), onboarding (T3, T8), play constants (T9), live check and docs (T11). Tasks are paired for routing: each has one implementation sub-agent and one testing sub-agent; T1 and T11 are mixed work the overseer sequences. Order is T1 → T2 → T3 → T4 → (T5, T6, T7 in parallel only if they touch different files) → T8 → T9 → T10 → T11.
