# M5b Rules Engine, Lookups and Items Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The run's `rules.yaml` is enforced in code with verdict events in the 5a log, the agent gets read-only lookup tools over `extracted/` with run state applied, and `extracted/` gains `species.json` and a structured `items.json`.

**Architecture:** `pipeline/nuzlocke/` holds rules, families, a `RunLedger` folded from `events.jsonl`, the `RulesEngine` (check before a tool, rule events after) and `lookups.py`. The recorder (`pipeline/run/recorder.py`) gets a public `emit` and calls the engine. Extraction adds `pipeline/rom/extract/species.py` and extends `pipeline/rom/extract/items.py`. Catch odds live in `pipeline/battle/catching.py`.

**Tech Stack:** Python 3.12 (uv), pytest; existing `RomTables`, `EventLog`, `Recorder`, `SavePolicy`, state reader.

**Spec:** `docs/superpowers/specs/2026-11-17-m5b-rules-lookups-design.md` (including its "Builder check" section, which overrides the body where they differ).

## Global Constraints

- Use `codegraph explore "<names>"` before reading files.
- Never track ROMs, patches, saves (`.sav`, `.srm`), save states (D-090). `tests/test_no_rom_tracked.py` stays green. Extracted JSON is tracked.
- No hard-coded RAM/ROM addresses; ROM struct fields are found by anchors and recorded in `extraction_report.md` (D-050/D-055/D-084).
- The engine never edits or deletes events; its state is a fold over `events.jsonl`. It writes only through `Recorder.emit` (source `rules`).
- Recording never changes a tool's own result fields; it may add `event_ids`, `rules` and `record_error` (5a).
- No MCP tool loads a save state. Lookups are read-only, unrecorded, never in the stream overlay.
- ROM-dependent tests use the `needs_rom` skip pattern from `tests/test_tables.py`.
- Implementers list choices/deviations under "Decisions" in their report; the controller writes the decision log (next free D-109).

## Review Focus

1. **Process restart mid-run:** a new `RulesEngine` rebuilt from `events.jsonl` gives the same verdict as the live one (areas used, families caught, dead). Test: Task 4 `test_ledger_rebuild_matches_live`.
2. **A shiny of a caught family in a used area** → `shiny`, catchable, area not consumed. Test: Task 4 `test_shiny_overrides_dupes_and_used_area`.
3. **A refused `catch`** presses nothing and still ends the goal `failed/rule_blocked` with `goal_end` written. Test: Task 5 `test_catch_refused_presses_nothing`.
4. **A family whose base form has a higher species id than an evolution** gets the base form as family id. Test: Task 1 `test_family_id_is_root_not_lowest_id`.
5. **`area_info` with every family on a route already caught** returns `odds_new: {}` and says the encounter can only roll dupes, instead of dividing by zero. Test: Task 6 `test_odds_all_caught`.

---

### Task 1: `species.json` and families

**Files:** Create `pipeline/rom/extract/species.py`, `pipeline/nuzlocke/__init__.py`, `pipeline/nuzlocke/families.py`, `pipeline/rom/evo_methods.py` (expansion 1.9.3 `EVO_*` id → name table); Modify the `nuz extract` pipeline to write `extracted/species.json`; Test `tests/test_families.py`, `tests/test_extract_species.py`.
**Produces:** `families(evolutions: dict[int, list[dict]]) -> dict[int, int]` (species → family id = root of its component: the member with no incoming edge, lowest such id if several). `extracted/species.json` = `{"<id>": {name, types, base: {hp,atk,def,spa,spd,spe}, abilities, catch_rate, family, evolutions: [{method, method_name, param, target, target_name}]}}` for named species. `load_families(extracted_dir) -> dict[int, int]`.
- [ ] Step 1: failing tests — Eevee and all eeveelutions one family with root Eevee; Wurmple/Silcoon/Beautifly/Cascoon/Dustox one family; Shedinja own family when passed `shedinja_separate=True` (Nincada→Shedinja edge dropped); `test_family_id_is_root_not_lowest_id` (synthetic: 900→5 gives family 900 for both); `@needs_rom`: species.json Bulbasaur catch_rate 45, types Grass/Poison, Pikachu's family root is Pichu if Pichu evolves into it in this ROM.
- [ ] Step 2–4: run (fail), implement, run (pass); `uv run nuz extract seaglass-3.0-b9f4d332` writes species.json.
- [ ] Step 5: commit `feat(extract): species.json and evolution families` (with the generated json).

### Task 2: `items.json` (base fields and sources)

**Files:** Modify `pipeline/rom/extract/items.py`, `pipeline/rom/tables.py` (Item gains fields), extraction report writer; Create `pipeline/rom/hold_effects.py` (expansion 1.9.3 `HOLD_EFFECT_*` order); Test `tests/test_extract_items.py`.
**Produces:** `extracted/items.json` = `{"<id>": {id, name, pocket, price, description, hold_effect, hold_effect_name, hold_param, battle_usage, field_use, importance, fling_power, tm_move?, effect_ptr, sources: [{type: shop|item_ball|hidden_item|gift_item, map, map_name, area_id, x, y, segment}]}}`. Struct offsets found by anchors relative to the name (struct starts 0x14 before it, size 0x54, D-084): Poké Ball price 200, Potion price 200 or the ROM's value confirmed against a shop, Leftovers `hold_effect_name == "LEFTOVERS"`, Choice Band `CHOICE_BAND`, X Attack battle_usage non-zero and equal to X Defend's. Report section "Items" lists anchors and offsets.
- [ ] Step 1: failing tests — synthetic struct decode; `@needs_rom`: the anchors above; Net Ball pocket = balls pocket; every `shop` item in `script_events.json` appears with a shop source; Potion has ≥1 source.
- [ ] Step 2–4: run, implement, run; regenerate items.json.
- [ ] Step 5: commit `feat(extract): items.json with price, hold effect, usage and sources`.

### Task 3: Item effects, ball modifiers, catch chance

**Files:** Modify `pipeline/rom/extract/items.py` (decode `effect`); Create `pipeline/battle/catching.py`; Modify the wild battle preview (`pipeline/battle/preview.py` or where previews are built) to add `catch`; Test `tests/test_item_effects.py`, `tests/test_catching.py`.
**Consumes:** Task 2's `effect_ptr`, `battle_usage`, `hold_param`. **Produces:** items.json `effect` dict with keys from: `heal_hp` (int), `heal_percent`, `heal_full`, `cure` (list of `poison|burn|freeze|sleep|paralysis|confusion|infatuation`), `revive` (`half|full`), `pp` (`{amount, all_moves}`), `stat_stage` (`{atk|def|spa|spd|spe|acc|eva|crit: n}`), `ev`, `level_up`, `evolution`. `ball_modifier(ball: str, ctx: CatchContext, gen: int) -> float` (`CatchContext(target_types, target_level, player_level, turn, is_night, in_cave, surfing_or_fishing, family_caught, target_weight)`) and `catch_chance(catch_rate, max_hp, hp, status, modifier) -> float` (Gen 5+ shake formula, no critical capture). Wild previews gain `catch: [{ball, count, chance}]` for balls in the bag.
- [ ] Step 1: failing tests — synthetic effect bytes decode; `@needs_rom`: Potion `{heal_hp: 20}` (or the ROM's amount, matched to its description), Antidote cure poison, Full Heal cures all, Revive half, X Attack stat_stage atk ≥1; `catch_chance(45, 100, 1, "none", 1.0)` matches the formula value to 3 decimals (compute in the test from the published formula); Net Ball ×3.5 on a Water target gen ≥7, ×1 on Fire; Quick Ball ×5 turn 1 only; Master Ball chance 1.0.
- [ ] Step 2–4: run, implement, run; regenerate items.json.
- [ ] Step 5: commit `feat(items): decoded item effects; ball modifiers and catch chance`.

### Task 4: Rules, ledger and engine (pure)

**Files:** Create `pipeline/nuzlocke/rules.py`, `pipeline/nuzlocke/ledger.py`, `pipeline/nuzlocke/engine.py`; Test `tests/test_nuzlocke_engine.py`.
**Consumes:** Task 1 `load_families`. **Produces:** `load_rules(run_dir) -> Rules`; `RunLedger.from_events(events, area_of_map, families)` + `apply(event)`; `RulesEngine(run_dir, rules, extracted_dir)` with `check(tool, args, state) -> str | None` and `after(tool, args, result, before, after, events: list[dict], emit) -> dict` (returns the `rules` result block: `{over_cap, cap, warnings, verdict?}`), where `emit(type, data, *, state, shot=False, milestone=None) -> str` is the recorder's writer. Events and verdicts exactly as the spec's "Rule events" and Builder check.
- [ ] Step 1: failing tests (fake states/events, `emit` collects calls) — first wild battle in an area → `counts`; second → `area_used`; dupe family → `dupe` and area not used; `test_shiny_overrides_dupes_and_used_area`; `separate_fishing_surf` true lets a second method count; `no_area`; `encounter_end` outcome mapped; caught → `catch` with milestone `catch`; starter gift does not count, second gift counts when `static_and_gift_count`; static in used area catchable only when that rule is false; HP 0 → `death` once per personality with milestone; all party dead or white-out → `run_end` lost and `set_status` called, then `check` returns `run_over`; `continue_with_penalty` logs `whiteout` only; `check("catch")` refuses `area_used`/`dupe`, allows `counts`/`shiny`; badge rise → `badge` with new cap and milestone; over-cap listed; within-one-level warning; `test_ledger_rebuild_matches_live`.
- [ ] Step 2–4: run, implement, run.
- [ ] Step 5: commit `feat(nuzlocke): rules, run ledger and engine`.

### Task 5: Recorder and MCP wiring

**Files:** Modify `pipeline/run/recorder.py`, `pipeline/run/state.py`, `pipeline/mcp_server.py`; Test `tests/test_run_recorder.py`, `tests/test_rules_wiring.py`.
**Consumes:** Task 4. **Produces:** `Recorder.emit(type, data, *, source="tracker", state=None, shot=False, milestone=None) -> str` (keeps the recorder's last-seen id in step; `milestone` calls `SavePolicy.milestone`; `shot` takes the screenshot as 5a does). `Recorder(..., engine=None)`; `around()` calls `engine.check` after `goal_start` and before the call (refusal → result `{"status": "failed", "reason": "rule_blocked", "hint": <why>}`, call not made, `goal_end` written) and `engine.after` after `_derive`, merging its block into the result as `rules`. `state.json` gains `nuzlocke` per spec. MCP server builds one engine per active run.
- [ ] Step 1: failing tests — `test_catch_refused_presses_nothing` (the call callable is never invoked); a wild battle result produces `encounter` (source rules) after `battle_start` and the recorder does not `_rebuild` on the next call; engine exception → `record_error`, tool result intact; state.json `nuzlocke` shape; play tools refuse with `run_over` after `run_end`.
- [ ] Step 2–4: run, implement, run; full suite.
- [ ] Step 5: commit `feat(run): rules engine wired into the recorder and MCP tools`.

### Task 6: Lookup tools

**Files:** Create `pipeline/nuzlocke/lookups.py`; Modify `pipeline/mcp_server.py`; Test `tests/test_lookups.py`.
**Consumes:** Tasks 1–4 (species.json, items.json, ledger, rules); `areas.json`, `encounters.json`, `bosses.json`, `trainers.json`, `script_events.json`; `story.py` `HM_BADGE`/`METHOD_HM`/`METHOD_ROD`. **Produces:** `area_info(area="here")`, `species_info(name)`, `boss_info(name_or_id)`, `next_boss()`, `find_item(name)`, `item_info(name)` as pure functions `(extracted, ledger|None, state|None, rules|None, **args) -> dict` and as MCP tools. Unknown names return `{error, did_you_mean: [...]}`. Fields per spec "Lookup tools".
- [ ] Step 1: failing tests — `@needs_rom`/extracted-based: Route 102 land families with chances summing to 100; with Poochyena's family caught, `odds_new` renormalised over the rest; `test_odds_all_caught`; water method on Route 102 `opens` names Surf + badge 5 before badge 5, `open` after; `species_info("Ralts")` has catch rate, family, and Route 102 among locations; `next_boss()` with 0 badges is the first gym leader with the segment cap; `find_item("Potion")` lists a shop; `item_info("Net Ball")` has the modifier rule; misspelt name → `did_you_mean`; no run → no run-state fields.
- [ ] Step 2–4: run, implement, run.
- [ ] Step 5: commit `feat(nuzlocke): lookup tools area_info, species_info, boss_info, next_boss, find_item, item_info`.

### Task 7: Live check and docs

- [ ] Step 1: With mGBA running (`./start.sh seaglass-3.0-b9f4d332 <a new test run>` — create it with `nuz new-run seaglass-3.0-b9f4d332 run-m5b-test --story pipeline-tests`, then mark it `abandoned` with purpose "pipeline live tests (M5b)" when done), drive the executor + recorder + engine in-process as `mcp_server` builds them: trigger a wild battle on a route → `encounter` with the right area and `counts`; run; trigger a second → `area_used`; `catch` refused with `rule_blocked`; `area_info("here")`, `item_info("Net Ball")`, `next_boss()` answer sensibly.
- [ ] Step 2: README section "Rules and lookups" (rule events, refusals, lookup tools, species.json/items.json); full `uv run pytest`; commit (test run's events/run.json tracked, no saves/shots). Decisions listed in the report for the controller's log.
