# M5c-3a Field Menus Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Self-driving discovery of the field menus and `gPlayerAvatar`, a RAM-checked menu driver, and act tools `party_order`, `give_item`, `take_item`, `use_item`, `use_repel`, `fish` with rules checks and events.

**Architecture:** `pipeline/rom/discover/field_menus.py` (default-run step) writes signatures/cursors/`gPlayerAvatar` to the profile; `pipeline/exec/menus.py` drives menus; `pipeline/exec/items.py` and `pipeline/exec/fishing.py` hold the tools; MCP act tools via `_play`; rules engine refusals and events.

**Tech Stack:** Python 3.12 (uv), pytest; bridge client, state reader, dialogue/menu text reader, `read_bag`, recorder, rules engine.

**Spec:** `docs/superpowers/specs/2026-11-17-m5c3a-field-menus-design.md`.

## Global Constraints

- Use `codegraph explore "<names>"` before reading files.
- Play like a player: no memory writes. Press A only when RAM shows the expected screen and cursor entry (entry identified by its decoded text). Unexpected screen → stop, nothing more pressed. Never press A on unknown prompts; never press A/B blindly in battle.
- No hard-coded addresses or callback values: discovered with evidence into profile.json; `nuz doctor` lists the needs.
- Never track ROMs, saves, save states or patches. Live tests use a test run, never run-001; restore `.nuz/session.json`.
- Implementers list choices under "Decisions"; the controller writes the decision log (next free D-120).

## Review Focus

1. **A menu press that is dropped** (cursor didn't move) → one retry, then stop; never a second A. Test: Task 2 `test_dropped_press_retry_once`.
2. **Discovery started outside the overworld** (dialogue open, battle) → `pending` with the reason, no presses. Test: Task 1 `test_preconditions_block`.
3. **Every tool returns to the overworld** on success and on a handled stop (B out), and reports when it couldn't. Test: Task 2 `test_returns_to_overworld`.
4. **Using an item on a dead Pokémon** (incl. Revive) is refused before any press. Test: Task 3 `test_dead_target_refused`.
5. **Fishing with no rod / rod pocket unverified** → `failed/no_rod` naming the pocket state. Test: Task 4 `test_no_rod`.

---

### Task 1: Discovery `field_menus` + `gPlayerAvatar`
**Files:** Create `pipeline/rom/discover/field_menus.py`, `tests/test_discover_field_menus.py`; Modify the discovery runner (ALL_STEPS), `pipeline/rom/doctor.py` (PRODUCERS).
**Produces:** `mode_signatures.{start_menu, party_menu, party_submenu, field_bag}`, symbols for their cursors (names in the report), `gPlayerAvatar` + `layouts.PlayerAvatar {flags_off, surf_bit, surf_bit_confirmed: false}`.
- [ ] Step 1: failing tests with a fake client (scripted screens/RAM) — signatures and cursor bytes recorded with evidence; `test_preconditions_block`; A pressed only on the entry whose text matches.
- [ ] Step 2–4: run, implement, run; live: `uv run nuz discover seaglass-3.0-b9f4d332 --only field_menus`.
- [ ] Step 5: commit `feat(discover): field menus and player avatar`.

### Task 2: Menu driver, `party_order`, `give_item`, `take_item`
**Files:** Create `pipeline/exec/menus.py`, `pipeline/exec/items.py`, `tests/test_menus.py`; Modify executor, `mcp_server.py`, `guide.py`, `doctor.py`, recorder (events), rules engine (dead-target refusal for give/take).
- [ ] Step 1: failing tests — happy paths; `test_dropped_press_retry_once`; `test_returns_to_overworld`; swap prompt answered only on matching text; events `party_reorder`, `item_given`, `item_taken`.
- [ ] Step 2–4: run, implement, run; live on a test run: swap two party slots and swap back.
- [ ] Step 5: commit `feat(exec): menu driver; party_order, give_item, take_item`.

### Task 3: `use_item`, `use_repel`
**Files:** Modify `pipeline/exec/items.py`, MCP/guide/doctor, rules engine (`banned_items`, repel rule, dead-target incl. revive), `pipeline/rom/templates/rules.yaml`; Test `tests/test_use_item.py`.
- [ ] Step 1: failing tests — Potion on slot; status cure; TM teach hands over to `learn_move` and writes `tm_taught`; evolution stone sequence logged; `test_dead_target_refused`; repel refused when forbidden; banned item refused.
- [ ] Step 2–4: run, implement, run; live: `use_item("Potion", <hurt slot>)` on a test run (hurt the Pokémon first only by a wild battle, never by memory edits; skip if the party is full HP and say so).
- [ ] Step 5: commit `feat(exec): use_item and use_repel`.

### Task 4: `fish` and rod/water `find_encounter`
**Files:** Create `pipeline/exec/fishing.py`, `tests/test_fishing.py`; Modify `pipeline/exec/field.py` (rods, water via the surf bit, method passed to the engine), rules engine (method from the tool), doctor (`fish` `live_verified: false`).
- [ ] Step 1: failing tests — bite then battle (`method` = rod); no nibble; got away; `test_no_rod`; water refused when not surfing / surf bit unconfirmed.
- [ ] Step 2–4: run, implement, run.
- [ ] Step 5: commit `feat(exec): fishing and rod/water encounters`.

### Task 5: Live check and docs
- [ ] Step 1: test run `run-m5c3a-test` (story pipeline-tests; restore session; abandon with purpose "pipeline live tests (M5c-3a)"): repeat Task 2/3 live checks end to end through `_play`; `find_encounter("water")` refuses clearly; `nuz doctor` shows the new tools and `fish` not live-verified.
- [ ] Step 2: README "Field menus" section; `uv run pytest -q`; commit `docs(m5c3a): live check and README`.
