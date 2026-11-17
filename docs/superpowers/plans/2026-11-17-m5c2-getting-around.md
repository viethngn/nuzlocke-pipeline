# M5c-2 Getting Around Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A ROM-built world graph with gated edges, `travel_to`, reachability-based area order, `find_encounter` (land/water) and `heal_at_center`.

**Architecture:** `pipeline/world/graph.py` builds `extracted/world_graph.json` (extract step `world_graph`); `pipeline/world/reach.py` (extract step `reach`) adds reach-based segments to `areas.json`; `pipeline/exec/travel.py` plans with live gates and executes with `walk_to`/`interact`/dialogue; MCP act tools `travel_to`, `find_encounter`, `heal_at_center`.

**Tech Stack:** Python 3.12 (uv), pytest; existing `RomImage`, `mapdata.py`, `navigator.py`, `Executor.walk_to`, dialogue reader, `read_bag`, `GameState.flag`.

**Spec:** `docs/superpowers/specs/2026-11-17-m5c2-getting-around-design.md`.

## Global Constraints

- Use `codegraph explore "<names>"` before reading files.
- No hard-coded map ids, graphics ids, script addresses or RAM addresses: anchors with evidence in `extraction_report.md` / profile.
- Never press A on an unknown prompt; a yes/no is answered only when its text names the expected action. Never press A/B blindly in battle. Tools stop on battles, scripts, unexpected dialogue.
- HMs are checked in the TM/HM pocket, rods in Key Items (5c-1 `read_bag`), badges from state (D-085).
- Never track ROMs, saves, save states or patches. Play tools are recorded through the recorder (`_play`).
- Implementers list choices under "Decisions"; the controller writes the decision log (next free D-117).

## Review Focus

1. **A warp whose destination warp id is out of range** (common in hacks) → edge dropped and reported, graph build doesn't crash. Test: Task 1 `test_bad_warp_dest_reported`.
2. **`travel_to` interrupted by a wild battle mid-route** returns `interrupted/battle` with position and remaining legs; calling it again continues. Test: Task 3 `test_resume_after_battle`.
3. **A yes/no prompt whose text doesn't name the expected field move** → `interrupted/unexpected_prompt`, nothing pressed on it. Test: Task 3 `test_wrong_prompt_not_answered`.
4. **Target unreachable** → `failed/no_path` naming the blocking gates and the nearest reachable node, not a timeout. Test: Task 3 `test_no_path_names_gates`.
5. **`find_encounter` in an area whose encounter is used** → `rule_blocked` unless `purpose="grind"`. Test: Task 4 `test_find_encounter_rule_blocked`.

---

### Task 1: World graph
**Files:** Create `pipeline/world/graph.py`, `tests/test_world_graph.py`; Modify `pipeline/world/mapdata.py` (decode object event templates: localId, graphicsId, x, y, elevation, script, flagId), extract runner (step `world_graph`, writes `extracted/world_graph.json` + report section).
**Produces:** `build_graph(rom, profile, maps) -> Graph` and `Graph.to_json()/from_json()`; node/edge fields exactly as the spec; `obstacle_scripts(rom, profile, maps) -> dict[str, int]` (cut/rock_smash/strength script addresses with evidence).
- [ ] Step 1: failing tests — synthetic: warp edge, connection edge with offset, surf gate to a water region, ledge one-way, `flag_clear` gate from a flagged blocking object, `test_bad_warp_dest_reported`; `@needs_rom`: a path Littleroot → Route 101 → Oldale with no gates; Dewford Town has no gate-free path from Littleroot; at least one `cut` gate exists in the graph.
- [ ] Step 2–4: run, implement, run; full `uv run nuz extract seaglass-3.0-b9f4d332`.
- [ ] Step 5: commit `feat(world): ROM world graph with gated edges`.

### Task 2: Reachability and area order
**Files:** Create `pipeline/world/reach.py`, `tests/test_reach.py`; Modify extract runner (step `reach` after `world_graph` and `story`), `pipeline/nuzlocke/lookups.py` (`area_info` prefers reach values; live `open` from TM/HM / Key Items pockets and badges).
**Produces:** `areas.json` per area `first_segment_reach`, `segment_basis`, per method `opens_segment_reach`; report section listing areas left on the level basis.
- [ ] Step 1: failing tests — synthetic graph: area behind surf gets the surf segment; rod method gets the rod's obtainable segment; unreachable area keeps level basis; `@needs_rom`: Route 101/102 segment 0 by reach; Dewford/Pacifidlog not segment 0 (D-089); `area_info` water method `opens` names Hm03 in the TM/HM pocket + badge 5.
- [ ] Step 2–4: run, implement, run; full extract.
- [ ] Step 5: commit `feat(world): reach-based area order and method opening`.

### Task 3: `travel_to`
**Files:** Create `pipeline/exec/travel.py`, `tests/test_travel.py`; Modify `pipeline/exec/executor.py` (method), `pipeline/mcp_server.py` (act tool, `[act]` docstring), `pipeline/guide.py` (group + habit), `pipeline/rom/doctor.py` (`TOOL_NEEDS`).
**Produces:** `Executor.travel_to(target, avoid_grass=True, max_legs=50) -> dict`; MCP `travel_to(target, avoid_grass=True, reason=None)`.
- [ ] Step 1: failing tests with a fake executor/world (scripted states) — plan and execute two legs across a warp; `test_resume_after_battle`; field-move gate: interact + yes only on matching prompt text; `test_wrong_prompt_not_answered`; `test_no_path_names_gates`; target forms (name, area, [g,n], [g,n,x,y]); grass avoided unless needed (result says so).
- [ ] Step 2–4: run, implement, run.
- [ ] Step 5: commit `feat(exec): travel_to over the world graph`.

### Task 4: `find_encounter` and `heal_at_center`
**Files:** Create `pipeline/exec/field.py`, `tests/test_field.py`; Modify executor, `pipeline/mcp_server.py`, `pipeline/guide.py`, `pipeline/rom/doctor.py`; nurse script anchor (extract report or graph JSON).
**Produces:** `Executor.find_encounter(method="land", max_steps=200, purpose=None)`, `Executor.heal_at_center()`; MCP act tools; `heal` event in the recorder (party HP before/after).
- [ ] Step 1: failing tests — land: walks grass tiles until battle → `done`; water refused when not surfing; rod → `failed/not_supported`; `test_find_encounter_rule_blocked` (via the rules engine check — add `find_encounter` to the engine's checked tools; `purpose="grind"` allowed); heal: travels, interacts nurse, answers Yes only on the heal prompt text, `heal` event written.
- [ ] Step 2–4: run, implement, run.
- [ ] Step 5: commit `feat(exec): find_encounter and heal_at_center`.

### Task 5: Live check and docs
- [ ] Step 1: test run `run-m5c2-test` (story pipeline-tests; restore `.nuz/session.json` to run-001 after; mark abandoned, purpose "pipeline live tests (M5c-2)"): `travel_to` to the next town's Pokémon Center from the current town; `heal_at_center()`; `travel_to` a route and `find_encounter("land")` → wild battle with an `encounter` verdict; run from it with `battle_turn`.
- [ ] Step 2: README "Getting around" section; full `uv run pytest`; commit `docs(m5c2): live check and README`.
