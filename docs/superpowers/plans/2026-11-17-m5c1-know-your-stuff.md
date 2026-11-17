# M5c-1 Bag, Team and PC Lookups Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The playing agent can read every bag pocket, its full team and its PC boxes through lookup tools, and is told by the server's instructions and `help()` which lookups exist and when to use them.

**Architecture:** Discovery steps (in `pipeline/rom/discover/`) find the bag pockets and `gPokemonStoragePtr` with evidence and store them in `profile.json`; `pipeline/state/bag.py` and `pipeline/state/storage.py` read them; `pipeline/nuzlocke/lookups.py` adds `bag`, `team`, `pc`; `pipeline/mcp_server.py` exposes them, adds `help()` and the server `instructions`; the recorder adds `bag`/`team`/`pc` to `state.json`.

**Tech Stack:** Python 3.12 (uv), pytest; existing bridge client, `Profile`, discovery runner, `pokemon.py` decoding, `items.json`/`species.json`.

**Spec:** `docs/superpowers/specs/2026-11-17-m5c1-know-your-stuff-design.md`.

## Global Constraints

- Use `codegraph explore "<names>"` before reading files.
- Nothing in 5c-1 presses a button or writes emulator memory, except discovery steps that already follow the project's discovery rules (ask the operator before any press; never press A on unknown prompts). Reading is free.
- No hard-coded addresses; every found offset is stored in `profile.json` with evidence (D-050/D-055/D-068 pattern).
- The three pocket numberings (item struct pocket, SaveBlock1 array order, bag-screen tab order) are stored separately and never converted by arithmetic. HMs are in the TM/HM pocket; rods in Key Items.
- An unconfirmed pocket or storage reads `not_discovered`, never empty.
- Never track ROMs, saves, save states or patches. Lookup tools are read-only and unrecorded.
- Implementers list choices under "Decisions" in their report; the controller writes the decision log (next free D-113).

## Review Focus

1. **A pocket that is empty in the save** → `not_discovered` with a hint to re-run discovery, never `[]`. Test: Task 1 `test_empty_pocket_not_discovered`.
2. **Quantities** decode with the current session's key (the key changes between sessions, D-104) — never cached. Test: Task 1 `test_key_read_each_call`.
3. **A boxed Pokémon with a bad checksum** is reported as `{bad_checksum: true, slot}` and doesn't break the box. Test: Task 2 `test_bad_checksum_box_slot`.
4. **Level of a boxed Pokémon** at an exact growth-rate boundary EXP is that level, not one below. Test: Task 2 `test_level_at_boundary`.
5. **`help()` and the instructions list every MCP tool** (a new tool without a guide line fails a test). Test: Task 4 `test_guide_covers_every_tool`.

---

### Task 1: Bag pockets — discovery and reader
**Files:** Create `pipeline/rom/discover/bag.py` (step `bag`), `pipeline/state/bag.py`, `tests/test_bag.py`; Modify the discovery runner registration.
**Produces:** `profile.layouts["Bag"]["pockets"] = {"Items"|"Poké Balls"|"TM/HM"|"Berries"|"Key Items": {"offset": int (SaveBlock1-relative), "slots": int, "evidence": [str]}}` (existing `balls_pocket`/`balls_slots` keys stay); `read_bag(client, profile, items: dict) -> dict[str, list[dict] | str]` (`{id, name, qty}` or `"not_discovered"`), reading `gSaveBlock1Ptr`, `gSaveBlock2Ptr` and `sb2.encryptionKey` on every call.
- [ ] Step 1: failing tests (synthetic SaveBlock1 bytes + key) — slots decode; run of same-pocket items confirmed; mixed-pocket run rejected; `test_empty_pocket_not_discovered`; `test_key_read_each_call` (two calls with different keys give the right quantities).
- [ ] Step 2–4: run, implement, run. Then live: `uv run nuz discover seaglass-3.0-b9f4d332 --only bag` against the running mGBA (bridge 127.0.0.1:8888); record which pockets were confirmed and why.
- [ ] Step 5: commit `feat(state): discover and read every bag pocket` (with profile.json).

### Task 2: PC storage — discovery and reader
**Files:** Create `pipeline/rom/discover/storage.py` (step `storage`), `pipeline/state/storage.py`, `tests/test_storage.py`; Modify `pipeline/rom/extract/species.py` (add `growth_rate`, anchored: Bulbasaur medium-slow, Magikarp slow, Pikachu medium-fast… use names the ROM has) and regenerate `species.json`.
**Produces:** symbol `gPokemonStoragePtr`, `profile.layouts["Storage"] = {boxes, per_box, mon_size, names_off, evidence}`; `read_storage(client, profile, species) -> {current_box, boxes: [{index, name, mons: [{slot, mon: Mon | {bad_checksum: True}}]}]}`; `level_from_exp(exp, growth_rate) -> int`; `calc_stats(base, ivs, evs, level, nature) -> dict`.
- [ ] Step 1: failing tests — synthetic storage decode (names, current box, one mon); `test_bad_checksum_box_slot`; `test_level_at_boundary` for each growth rate; stats formula on a known Pokémon (compare a party Pokémon's stored stats from a fixture).
- [ ] Step 2–4: run, implement, run; live: `uv run nuz discover seaglass-3.0-b9f4d332 --only storage`.
- [ ] Step 5: commit `feat(state): discover and read PC storage; growth rates`.

### Task 3: `bag`, `team`, `pc` lookups and state.json
**Files:** Modify `pipeline/nuzlocke/lookups.py`, `pipeline/mcp_server.py`, `pipeline/run/recorder.py` / `pipeline/run/state.py`; Test `tests/test_lookups_bag_team_pc.py`.
**Consumes:** Tasks 1–2. **Produces:** `bag(ex, ..., pocket=None)`, `team(ex, ledger, state, rules)`, `pc(ex, ledger, storage, rules, box=None)` and MCP tools of the same names; `item_info`/`find_item` `in_bag` from `read_bag`; `rules.yaml` key `pc.graveyard_box` (default: last box) in the template and `Rules`; `state.json` `bag`, `team`, `pc` blocks. Fields exactly as the spec's "Lookup tools".
- [ ] Step 1: failing tests — `bag()` groups by pocket name with one-line effects ("heals 20 HP" for Potion, "teaches Surf" for Hm03) and `not_discovered` pockets; `team()` names ability/nature/held item/moves and marks a dead Pokémon from the ledger; `pc()` marks the graveyard box; `item_info("Potion")` has `in_bag`; no emulator → `{error: "no emulator"}`; state.json blocks present.
- [ ] Step 2–4: run, implement, run.
- [ ] Step 5: commit `feat(nuzlocke): bag, team and pc lookups`.

### Task 4: Playing guide
**Files:** Modify `pipeline/mcp_server.py` (FastMCP `instructions=`, `help(topic=None)` tool, first docstring line of every tool names its group: look / act / speak); Create `pipeline/guide.py` (the guide data, one source for both); Test `tests/test_guide.py`.
**Produces:** `GUIDE: dict` with groups, habits and topics (`items`, `team`, `pc`, `encounters`, `bosses`, `rules`); `help(topic=None) -> dict`.
- [ ] Step 1: failing tests — `test_guide_covers_every_tool` (enumerate the FastMCP server's registered tools; each appears in exactly one group and in the instructions text); unknown topic → `{error, topics}`; each habit names an existing tool.
- [ ] Step 2–4: run, implement, run.
- [ ] Step 5: commit `feat(mcp): playing guide in server instructions and help()`.

### Task 5: Live check and docs
- [ ] Step 1: Against the running mGBA: `bag()` matches the in-game bag (take a screenshot of each pocket through the bridge if needed — read-only, or compare with the battle bag already known); `team()` matches the first Pokémon's summary values (stats, nature, ability, moves); `pc()` decodes box names and any boxed Pokémon; `help()` returns the guide.
- [ ] Step 2: README "Bag, team and PC" section and the guide; full `uv run pytest`; commit `docs(m5c1): live check and README`.
