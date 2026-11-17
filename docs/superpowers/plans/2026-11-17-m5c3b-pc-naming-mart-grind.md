# M5c-3b PC, Naming Screen, Mart and Grind Helper Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** PC storage tools (deposit, withdraw, move, bury, bench, unbench), `nickname` on the game keyboard, `buy`/`sell` at marts, and `grind` to the level cap, each RAM-checked and rules-checked.

**Architecture:** Discovery steps `pc_storage`, `naming_screen`, `mart` in `pipeline/rom/discover/`; tools in `pipeline/exec/pc.py`, `pipeline/exec/naming.py`, `pipeline/exec/mart.py`, `pipeline/exec/grind.py` on 5c-3a's `MenuDriver`; MCP act tools via `_play`; rules engine refusals; events through the recorder.

**Tech Stack:** Python 3.12 (uv), pytest; bridge client, MenuDriver, read_storage, read_bag, battle actor, travel_to, rules engine.

**Spec:** `docs/superpowers/specs/2026-11-17-m5c3b-pc-naming-mart-grind-design.md`.

## Global Constraints

- Use `codegraph explore "<names>"` before reading files.
- Play like a player: no memory writes; never release a Pokémon (RELEASE is never selected). Press A only when RAM shows the expected screen and cursor target (entries by decoded text). Unexpected → stop, nothing more pressed. Never press A/B blindly in battle; never A on unknown prompts.
- No hard-coded addresses/callback values; discovered with evidence; `nuz doctor` needs + `live_verified`.
- Never track ROMs, saves, save states or patches. Live work on a test run, never run-001; restore `.nuz/session.json`.
- Implementers list choices under "Decisions"; the controller writes the decision log (next free D-122).

## Review Focus

1. **Depositing the last living party member** → refused before any press. Test: Task 1 `test_last_living_refused`.
2. **A wrong letter typed** (dropped/duplicated press) → detected from the buffer, backspaced, retyped; never confirms a wrong name. Test: Task 2 `test_wrong_letter_corrected`.
3. **A nickname already used in the run** (party, PC, dead) → refused before typing. Test: Task 2 `test_duplicate_refused`.
4. **Buy price prompt different from list price × qty** → B, `interrupted/price_mismatch`, no money spent. Test: Task 3 `test_price_mismatch`.
5. **Grind would push a Pokémon over the cap** → stops before the KO that would do it (or at target − 1 when EXP is unknown). Test: Task 4 `test_grind_stops_below_cap`.

---

### Task 1: PC storage tools
**Files:** Create `pipeline/rom/discover/pc_storage.py`, `pipeline/exec/pc.py`, `tests/test_pc.py`; Modify places extraction (PC object script anchor), runner, executor, MCP, guide, doctor, rules engine, recorder.
- [ ] Step 1: failing tests (fakes) — deposit/withdraw/move happy paths verified by `read_storage`; bury into the graveyard; bench/unbench; `test_last_living_refused`; withdraw dead refused; graveyard move-out refused; living into graveyard refused; RELEASE never pressed (assert on the press log).
- [ ] Step 2–4: run, implement, run; live: travel_to Petalburg Center, `nuz discover --only pc_storage`, deposit party slot 2 into box 1, withdraw it back (test run).
- [ ] Step 5: commit `feat(exec): PC storage tools with graveyard and benching`.

### Task 2: Naming screen and `nickname`
**Files:** Create `pipeline/rom/discover/naming_screen.py`, `pipeline/exec/naming.py`, `tests/test_naming.py`; Modify MCP, guide (`help("nicknames")` topic with the theme), doctor, rules engine/ledger (`nickname` event, uniqueness), recorder.
- [ ] Step 1: failing tests — keyboard layout decoded from ROM tables (fake); typing path with page switches; `test_wrong_letter_corrected`; `test_duplicate_refused`; unsupported character refused; max length read from the screen.
- [ ] Step 2–4: run, implement, run; live: fresh test run, find_encounter on Route 102 (counts), throw a Poké Ball (catch tool), answer the nickname prompt yes, discovery `naming_screen` while open, then `nickname("<unique name>")`; verify the party nickname in RAM. If the catch fails twice, stay unit-only and say so.
- [ ] Step 5: commit `feat(exec): naming screen and nickname`.

### Task 3: Mart `buy` / `sell`
**Files:** Create `pipeline/rom/discover/mart.py`, `pipeline/exec/mart.py`, `tests/test_mart.py`; Modify MCP, guide, doctor, rules engine (banned items), recorder.
- [ ] Step 1: failing tests — buy one/several, money verified; `test_price_mismatch`; item not sold here refused; not enough money refused; sell happy path; key item / HM sell refused.
- [ ] Step 2–4: run, implement, run; live: `nuz discover --only mart` at Petalburg Mart; buy one Potion; sell one Poké Ball if ≥ 2.
- [ ] Step 5: commit `feat(exec): mart buy and sell`.

### Task 4: Grind helper
**Files:** Create `pipeline/exec/grind.py`, `tests/test_grind.py`; Modify MCP, guide, doctor, recorder (`grind_session`).
- [ ] Step 1: failing tests — stops at target; `test_grind_stops_below_cap`; low HP → `interrupted/low_hp`; trainer battle → stop; never catches/switches unless danger; area-unused refusal passes through from the engine.
- [ ] Step 2–4: run, implement, run; live: `grind(target_level=<lead level + 1>)` on Route 102.
- [ ] Step 5: commit `feat(exec): grind helper to the level cap`.

### Task 5: Docs and wrap-up
- [ ] Step 1: README "PC, naming, mart and grinding"; `nuz doctor` output pasted in the report; abandon the test run (purpose "pipeline live tests (M5c-3b)"); restore session; `uv run pytest -q`; commit `docs(m5c3b): live results and README`.
