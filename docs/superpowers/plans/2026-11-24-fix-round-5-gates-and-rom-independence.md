# Fix Round 5: Rotating Gates and ROM Independence: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task (one Opus implementer per task, a task review after each). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the tools read the game's own variables, so a step trigger, a ride, a door or a swapped layout that the game has already switched off is no longer a stop or a doubt, and a rotating-gate room is planned over the gates' real positions. What is still a Hoenn, English or engine-version fact in `pipeline/` comes from the ROM (the badge script, the starter table, the battle string table, the candy table, the gate tables) or from the profile, and a ROM on another engine version fails loudly instead of silently. The last open items of rounds 1 to 4 are closed or named.

**Architecture:** one new RAM fact, `sb1.vars` (found in the ROM's own `GetVarPointer` code, not by a live signature), read into `GameState.vars` and used by the walk tools (`pipeline/exec/executor.py`, `navigator.py`, `travel.py`). New extraction steps: `vars` (the symbol), `battle_text` (the ROM's battle string table), `rotating_gates` (the gate tables and puzzles), the candy table in `battle_facts`, and the boss, rival and field-move rules in `story.py`, `trainers.py`, `scan.py`, `graph.py`. One per-ROM file, `roms/<rom-id>/extra_edges.json`, for a ride the ROM's scripts cannot show (the cable car). Engine constants stay in code but are tagged with their engine version and checked against the profile. No new store, no new MCP tool, no tool gains an argument.

**Tech Stack:** Python 3.12, `uv run pytest`, `nuz extract` (reads the ROM file only), `nuz discover` (Task 8 only).

**Spec:** `docs/superpowers/specs/2026-11-22-fix-round-design.md` (round 5). Evidence: `docs/audits/2026-11-22/` report 1 (findings 8, 18, 20, 21, 23, 24), 4 (9), 5 (13), 6 (5, 6, 14, 21); `docs/live-run-notes.md` items 186, 293, 296, 297; the round 4 ledger `.superpowers/sdd/2026-11-23-fix-round-4-record-and-world/progress.md` (its "ROUND 5 INPUT" lines and the rulings), the reports `task-30-live-world-report.md`, `task-30-live-record-report.md`, `live-fix-report.md`, `live-fix-record-report.md`, `live-fix-review.md` beside it, and `.superpowers/sdd/round-4-inputs.md`; the "round 5" lines of the round 2 and round 3 ledgers. Decisions D-177, D-181, D-182, D-186, D-188, D-199, D-200 and the round 4 live-fix rulings (logged as D-201 by the controller). Read your task's finding before you start. Line numbers below were checked against `3764d04`; other writers commit in `pipeline/` meanwhile, so find the code by name first.

## Global Constraints
- **Tools stay tools:** tools act, inform and enforce the Nuzlocke rules; they never decide for the player. A choice is an argument or a number the player gives. No task picks a route, a Center, a move, a lead or a gate push the player did not ask for: a plan over gates is the walk the player asked for (`walk_to`, `travel_to`).
- **ROM independence:** nothing specific to Seaglass or any one hack in `pipeline/`. A rule is read from the ROM's own structures (scripts, tables, code literal pools) or from the profile. Facts true for one ROM go under `roms/<rom-id>/` (`profile.json`, `extracted/`, `extra_edges.json`, `hack_features.yaml`). Engine-build constants (expansion 1.9.3 header values) may stay in `pipeline/` only tagged with their engine version (Task 22).
- **The preview never shows less danger than the game can deal, and our rows are never raised.** A text rule this ROM does not confirm makes the preview take the worse case, never the better one (Task 21).
- **Unknown is never safe.** A variable, an orientation, a badge or a template that cannot be read keeps today's careful behaviour (a stop, a doubt, a refusal with the reason), never "open" or "inert".
- **No blind presses.** No implementer task presses a button, starts the emulator or the MCP server. Tasks 2 and 27 are the controller's, on a test run (story `pipeline-tests`).
- **Honest results:** a result says what was read and what was not; it never claims a trigger fired, a gate turned or a ride ran without a read that shows it.
- **The log is true** and a ledger rebuilt from it equals the live one. Every reader (ledger fold, cast, check-log, recap, `state.json`) still reads the old logs of `roms/seaglass-3.0-b9f4d332/runs/` without a crash. An old profile (no `sb1.vars`, `field_moves`, `flag_bases`, `engine`) and an old `world_graph.json` (no `var_when`) behave as today and say so.
- **Tests:** every task has a test that fails without the fix. New fixtures use made-up data (D-201), never a real run's events.
- **Live checks** (Tasks 2, 27) replay real in-game situations on a TEST run reached with minimal `nuz dev` cheats (D-181, D-182); nothing cheated inside a battle; no save state is ever loaded (no MCP tool loads one); real runs are never touched.
- **Tracked data:** `roms/seaglass-3.0-b9f4d332/extracted/*.json`, `extraction_report.md`, `profile.json` and the new `extra_edges.json` are tracked; a task that regenerates them commits them. ROMs, saves, states, patches, `roms/*/rom/`, `runs/*/` and `wiki/wiki/areas/` are never committed. Never commit a `.gba`, `.sav` or `.ss*`.
- **Text budgets:** tool docstrings at most 25,000 characters in all (25,000 now: full), `instructions()` at most 12,000 with a rules file. No code task edits `pipeline/mcp_server.py` or `pipeline/guide.py` (Task 28 excepted, which only shortens): each reports its new result keys and refusals with one sentence each, and Task 26 writes them into `help` topic details (`guide.TOPICS[...]["details"]`).
- **One writer per file at a time;** subagents implement one task each. Find code with `codegraph explore "<names>"` first. Before changing a function, grep every caller (each task names them).
- Every task: failing test first, then the fix, then `uv run pytest` for the files named, then the full suite (about 3,300 tests, green), then commit on branch `live-fixes` ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never push, never merge.
- A ruling you make on the way goes to your report. The controller writes it to `docs/decision-log.md` (the next free D-number when the task lands) in the commit of that task. The proposed rulings of this plan are listed at its end; the controller logs each one with the task that builds it.

## Who can work at the same time
Groups touch disjoint files. Tasks inside one group share files and run in order, by one writer.
- **M (measurements):** Task 1 (an implementer, ROM file and code only, writes a report and no code) and Task 2 (the controller, on the test run). Both start at once. Tasks 3, 9, 11, 12, 13, 16, 18 read Task 1's answers; Tasks 7, 8, 17 read Task 2's.
- **S (state, discovery, dev):** Tasks 3 to 8, in order. `pipeline/rom/extract/vars.py` (new), `pipeline/rom/extract/__init__.py` (Task 3 only: one step registered), `pipeline/state/reader.py`, `pipeline/dev.py`, `pipeline/cli.py`, `pipeline/exec/dialogue.py`, `pipeline/rom/discover/title.py` (new), `pipeline/rom/discover/runner.py`, `pipeline/rom/discover/core.py`, `pipeline/rom/profiles/BPEE_vanilla.json` (Task 4 only), `roms/seaglass-3.0-b9f4d332/profile.json` (Task 3 only), tests `test_extract_vars.py` (new), `test_reader.py`, `test_dev.py`, `conftest.py`, `test_rom_audit_fixes.py`, `test_discover_run_state.py`, `test_discover_text_wait.py`, `test_dialogue.py`, `test_discover_title.py` (new). Task 3 waits for Task 1.
- **E (extraction and knowledge):** Tasks 9 to 13, in order. `pipeline/rom/extract/story.py`, `trainers.py`, `battle_facts.py`, `battle_text.py` (new), `gates.py` (new), `__init__.py` (after Task 3), `pipeline/nuzlocke/lookups.py` (Tasks 9, 10), `pipeline/nuzlocke/candies.py`, `pipeline/rom/data/expansion_1_9_3_battle_string_ids.json` (new), tests `test_extract_story.py`, `test_extract_trainers.py`, `test_lookups.py`, `test_ask.py`, `test_extract_battle_facts.py`, `test_nuzlocke_engine.py` (candy cases), `test_extract_battle_text.py` (new), `test_extract_gates.py` (new). Waits for Task 1; touches `__init__.py` only after Task 3 committed.
- **W (walking and the world):** Tasks 14 to 19, in order. `pipeline/world/graph.py`, `world/grid.py`, `world/gates.py` (new), `world/reach.py`, `pipeline/exec/executor.py`, `navigator.py`, `travel.py`, `pipeline/rom/extract/scan.py`, `world_graph.py`, `reach.py` (the extract wrapper), `pipeline/rom/field_moves.py` (new), and, in Task 16 only, `story.py` and `lookups.py` (after group E is done with them), tests `test_world_graph.py`, `test_executor.py`, `test_navigator.py`, `test_travel.py`, `test_reach.py`, `test_grid.py`, `test_extract_scan.py`, `test_gates.py` (new), `test_field_moves.py` (new). Task 14 starts at once; Task 15 waits for Task 4; Task 16 waits for Tasks 4 and 10; Task 17 waits for Tasks 13 and 2; Task 18 waits for Task 1.
- **B (battle):** Tasks 20 to 23, then 29, in order (Task 29 also writes `pipeline/rom/extract/battle_script.py` (new), `__init__.py` after group E, `profile.json`, `tests/test_extract_battle_script.py`). `pipeline/battle/texts.py` (new), `screen.py`, `actor.py`, `hits.py`, `switch.py`, `doubles.py`, `conditions.py`, `field.py`, `mechanics.py`, `pipeline/run/recorder.py`, `pipeline/exec/grind.py` (one literal), `pipeline/rom/engine.py` (new), `pipeline/rom/tables.py`, `pipeline/rom/doctor.py`, `pipeline/rom/data/expansion_1_9_3_move_effect_ids.json` (new), tests `test_battle_texts.py` (new), `test_actor.py`, `test_run_recorder.py`, `test_conditions_actor.py`, `test_field_tracker.py`, `test_mechanics.py`, `test_doctor.py`, `test_doubles_turn.py`, `test_actor_switch.py`. Task 20 waits for Task 12.
- **L (one file):** Task 24 (`pipeline/rom/charmap.py`, `tests/test_charmap.py`), at once.
- **D (data and texts):** Task 25 (re-extraction) waits for Tasks 9 to 14, 16, 18 and 24. Task 26 (the only writer of `pipeline/mcp_server.py`, `pipeline/guide.py`, `tests/test_mcp_tools.py`, `tests/test_guide.py`) waits for S, E, W, B and L.
- Task 25 also waits for Task 29 (it writes the profile). Task 27 (live) runs after Tasks 25 and 26; Task 28 after Task 27.

**Dev cheats:** one new, `nuz dev set-var` (Task 5): the prompt doors, the first boat's scene, Norman's gym and the partner battle all sit behind a variable. Every other check is reached with `warp`, `set-flag`, `set-badges`, `set-party-mon`, `add-party-mon`, `give-item`, `remove-item`, `set-money`, `heal-party` (checked against `pipeline/dev.py` and `pipeline/cli.py:339`).

## Review Focus
Inputs no single task's main test covers, most likely first. Each has its test in the task named.
1. **A variable that is not in the array** (0x8000 and up: special vars; past `VARS_COUNT`; the array unread): `GameState.var` returns None, never 0, and every user keeps today's "not read" wording. Test in Task 4 and Task 15.
2. **A temporary variable read across a map change** (VAR_TEMP_* are reset when a map loads; a step trigger or a gate orientation read before the new map's scripts ran): the walk re-reads the state after every map change before it judges a trigger or a gate. Test in Task 15 and Task 17.
3. **A gate room with the orientations unread or out of range** (no `sb1.vars`, a byte above 3): `walk_to` refuses before any press (`gates_unread`), never plans with the template orientations. Test in Task 17.
4. **Old data:** a profile without `sb1.vars`, `field_moves`, `flag_bases` or `engine`, a `world_graph.json` without `var_when`, no `battle_text.json`, no `rotating_gates.json`: each tool behaves as at `3764d04` and says what it lacks. Test in Tasks 15, 16, 20, 22.
5. **Bosses on Seaglass stay the same:** the badge-script rule and the starter-line rule give byte-identical `segments` and the same caps as today; only Wally and the team bosses can change. Test in Task 25 (`bosses.json` diff named in the report).
6. **A text template with a placeholder at either end** ("{B_ATK_NAME_WITH_PREFIX} fainted!", "{B_BUFF1}") and a template that is two pages joined: the generated matcher matches the rendered line and nothing wider. Test in Task 20.

---

## Group M: measurements

### Task 1: ROM survey for the round (no game; an implementer reads the ROM file and the engine source)

**Files:**
- Create: `.superpowers/sdd/2026-11-24-fix-round-5-gates-and-rom-independence/task-1-rom-survey.md` (the answers, git-ignored; a scratch script may live in the scratchpad, never in `pipeline/`)

**Method:** read `roms/seaglass-3.0-b9f4d332/rom/*.gba` with `RomImage`, `pipeline.rom.extract.script.walk`, `load_cmds`, the extracted JSON, and the pokeemerald-expansion source at tag `expansion/1.9.3` (fetch the files; cite file and line). No code in `pipeline/` changes. Each answer cites addresses and the decoded bytes or commands.

**Questions (each answer picks a branch in a later task):**
1. **The variables array (Tasks 3, 4).** `GetVarPointer` (1.9.3 `src/event_data.c`): find its code in the ROM: a Thumb function whose literal pool holds `gSaveBlock1Ptr`'s address (the profile's `0x030051B8`) and a ROM pointer to a table of `gSpecialVars` pointers (EWRAM/IWRAM addresses). What constant forms the vars offset (the literal, or the `add`/`lsl` sequence), and what offset does it give in SaveBlock1? Is it `sb1.flags.addr + sb1.flags.size` (0x13C0 + 300 = 0x14EC)? How many functions in the ROM match "literal `gSaveBlock1Ptr` + a pointer to a 0x10+ entry table of RAM pointers within 0x40 bytes"? `VARS_COUNT` in 1.9.3 `include/constants/vars.h` and whether the code's bound compare is 0x8000. Answer: the content test Task 3 can run on any ROM, and its result on this one.
2. **Rotating gates (Tasks 13, 17; audit r1 #8; items 293, 296, 297).** From 1.9.3 `src/rotating_gate.c`: the config entry layout (item 293 says 8 bytes: s16 x, s16 y, u8 shape, u8 orientation; confirm the padding), the arm layout table, the four push tables (indexed by the destination tile minus the gate plus 2), the two swept-tile tables, and the exact rule of `CheckForRotatingGatePuzzleCollision`, `RotatingGate_HasArm` and `RotatingGate_CanRotate` (which tiles are checked, against map collision only or also objects and other gates' arms, and the elevation). Where the orientations live (`GetVarPointer(VAR_TEMP_0)`: one byte per gate or a nibble; which var holds gate k) and when they reset (`RotatingGate_InitPuzzle` on map load: from the config's orientation). How `RotatingGate_InitPuzzle` picks the puzzle for a map (a compare on the layout id, map group / num, or a table): the compared constants on this ROM, and the literal pool that holds both config tables' addresses. Confirm item 293's addresses (0x955D3C, 0x959504, 0x959484, 0x9594C4, 0x9594E4) by content, and name a content test that finds the four engine tables without their addresses (their bytes are engine facts: store them in the report with the source lines). Which maps (keys) use each puzzle.
3. **Bosses (Task 9; audit r6 #5; item 186).** (a) Does every `badge` event of `script_events.json` share its `script` with exactly one `trainer_battle` trainer, and is that trainer the one the class rule calls the leader (expected 8 of 8)? (b) The Elite Four and the Champion: is there a script fact that marks them without class names (a `setflag` / `setvar` after their battle that the Hall of Fame or the next room's door reads; their rooms' `warp` chain)? If none, their trainer class ids on this ROM (from `trainer_class_names`). (c) Team leaders and admins (`TEAM_BOSS_NAMES`): for each, does the defeat set a flag that `flag_setters.json` lists as clearing a gate (a `hide_flag_of` or `clearers` entry)? (d) Rivals: are the rival trainers exactly those whose party holds a member of a starter family (`find_starter_mon` species plus their evolutions from `species.json`) in three variants under one (class, name)? Bit 7 of byte 0x11 (`T_MUSIC_GENDER`) for the May and Brendan rows (expected 1 for May, 0 for Brendan). Is Wally (trainers 519, 656 to 660) in `bosses.json` today, and would any rule above make him a boss?
4. **Field moves (Task 16; audit r1 #21, r6 #6).** For each of Cut, Flash, Rock Smash, Strength, Surf, Fly, Dive, Waterfall: where the ROM checks the badge (an obstacle or field script's `checkflag` on a badge flag, with its address; or a code literal of the badge flag in the function that starts the move, with the function's address); "not found" says what was searched. Do the obstacle scripts `checkitem` the HM (Seaglass's bag rule) or `checkpartymove` (the vanilla rule)? Does the Surf prompt's script check an item, a party move, or neither?
5. **Flag bases (Task 16).** Can `TRAINER_FLAGS_START` (0x500) be confirmed from the ROM (a literal 0x500 in the pool of the function `trainerbattle` uses to test or set a trainer's flag), and `FLAG_SYS_POKEMON_GET` (0x860) from the starter script that `scan.py:435` already finds? Is each badge flag set by exactly one script, and is that script a gym leader's battle script (the check Task 16 runs)?
6. **Candies (Task 11; audit r5 #13).** Where `sExpCandyExperienceTable` lives (1.9.3 `src/pokemon.c`); is it referenced by a literal pool word; how many runs of n strictly increasing u32 values (n = the number of Exp. Candies in `items.json`, values at most the exp of level 100 on the slowest curve) have exactly one literal reference? Answer "A: a unique finder: <test>" or "B: no unique finder".
7. **Battle strings (Tasks 12, 20, 21; audit r4 #9, r5 #13, r6 #14).** Where `gBattleStringsTable` lives and how it can be found by structure (a run of ROM pointers, each to a decodable string ending 0xFF, referenced from the literal pool of `BufferStringBattle`); its first index (`BATTLESTRINGS_TABLE_START` of 1.9.3). For each text our code matches, is the string in the table (its `STRINGID_*` name and index) or elsewhere (its address and the function that references it): the `PROMPT_KINDS` entries (`battle/screen.py:42`), `MOVE_REFUSALS` (`battle/actor.py:71`), `REFUSAL_TEXTS` (`battle/switch.py:26`), `LOST_PATTERNS` (`actor.py:76`), "would like to battle", "want to battle", "got away safely", "defeated", "for winning", "is evolving", "grew to Lv.", "is trying to learn", "data was added to the POKéDEX", "It's super effective!", the `HEAL_RE` heal lines (`battle/hits.py:35`), `LOAF` and `RECHARGE` (`battle/condition_phrases.py:242`). Name each placeholder each one holds.
8. **The cable car (Task 18; round 4 ruling, D-199 4).** The station scripts (bottom on Route 112, top on Mt. Chimney): the `special` or `callnative` that starts the ride; in its C code (1.9.3 `src/cable_car.c`), where the destination is set (`SetWarpDestination` arguments: map group, num, warp id, x, y as literals); the two stations' maps, the tile the player stands on to take the ride, and every flag, item or variable the station script checks before the ride. Answer: the two edge records of Task 18's schema, with their evidence.
9. **Trades (Not planned, trade-vs-loan).** Does any script call the in-game trade specials (`CreateInGameTradePokemon`, `DoInGameTradeScene` of 1.9.3; their `special` ids from the specials table)? Where, and what it asks for.
10. **Match Call window (Task 7; audit r1 #18; round 2 fault 6).** The Match Call text window's template in 1.9.3 `src/match_call.c` (bg, left, top, width, height) and whether the same bytes exist in this ROM; the round 2 measurement saw a 28 x 4 window while `gStringVar4` held the call's text.
12. **The battle script's prompt commands (Task 29; live-fix-2 review, "Direct sign in memory").** `gBattleScriptingCommandsTable` (1.9.3 `src/battle_script_commands.c`): how it is found by structure (a run of Thumb pointers referenced from `RunBattleScriptCommands`' literal pool), and the opcode of `yesnobox`, `yesnoboxlearnmove`, `yesnoboxstoplearningmove` and `trygivecaughtmonnick` on this ROM (the review read 0x67, 0x5A, 0x5B, 0xF3: confirm by the handler each table slot points at, matched to the command names of `pipeline/rom/data/expansion_1_9_3_script_cmds.json`'s battle counterpart, or the 1.9.3 `asm/macros/battle_script.inc` order, cited). The RAM addresses of `gBattlescriptCurrInstr` and `gBattleCommunication` from those handlers' literal pools, and the offset of `gBattleScripting.learnMoveState` from the learn handlers' code. Answer: the content tests Task 29 runs, and their result here.
13. **Places for the live checks (Task 27).** (a) Trainers whose party has Trick Room, and gym leaders or trainers with a Truant or Slow Start Pokémon (`trainers.json` moves and abilities; their maps). (b) The partner (multi) battles: which scripts start one, and the flags and variables they need. (c) Water currents: maps whose tiles have a current behaviour (`behaviors.py`). (d) The variables the Petalburg Gym doors (0x4085 >= 6 seen live) and Mr. Briney's first boat scene need, with the values that open them. (e) Route 131 (36,6): the layout swap's variable and value (live-fix concern: Sky Pillar).

- [ ] **Step 1:** Answer each question in the report, with evidence. Where the answer is "not found", say what was searched.
- [ ] **Step 2:** No commit: `.superpowers/sdd/` is git-ignored. The controller copies any answer that changes a later task's branch into that task's brief, and logs a decision for each per-ROM finding that changes behaviour.

---

### Task 2: Live measurements: the variables, the title screen, the gate orientations (controller, test run)

Not an implementer task. Test run `run-live-checks-3` (story `pipeline-tests`). The report names the commit under test (D-188 method). Reads only: the tools' own reader or a read-only memory poller; nothing pressed by a script outside a tool.

**Questions:**
1. **Vars (Tasks 3, 4).** Read 512 bytes at `*gSaveBlock1Ptr + <Task 1's offset>`. Do the variables of three scenes this save has done read the value the scene's script sets (`triggers.json` `sets.vars` of the Route 119 rival scene, var 0x4072; the Weather Institute scene; the Mauville Gym switches' var 0x4000 right after a switch fired), and those of scenes not done read their trigger value? Answer: the offset holds, or not.
2. **Title screen (Task 8).** Right after `./start.sh`, before any press: `gMain.callback2` at the title screen; after Start, at the main menu (CONTINUE / NEW GAME). Two values, or one.
3. **Gate orientations (Task 17).** In the Fortree Gym (`warp` to its door, flag 969 set): the bytes at `VAR_TEMP_0` and after, on entry and after one gate push by hand with `step`; do they match Task 1's storage rule and the config orientations?
4. **Match Call (Task 7), if one rings during the session:** `gWindows` (32 x 12 bytes) while the call shows: which window holds the call and its shape.

**Cheats:** `warp`, `set-flag` only. Nothing inside a battle.

- [ ] Write the answers to `.superpowers/sdd/2026-11-24-fix-round-5-gates-and-rom-independence/task-2-live-report.md`; log a decision for question 1's answer.

---

## Group S: state, discovery and the dev cheats

### Task 3: `sb1.vars` found in the ROM's own code (waits for Task 1)

**Files:**
- Create: `pipeline/rom/extract/vars.py` (`find_vars_symbol`, `step_vars`)
- Modify: `pipeline/rom/extract/__init__.py` (register `STEPS["vars"] = Step(step_vars, deps=[])`), `roms/seaglass-3.0-b9f4d332/profile.json` (the symbol, by running the step)
- Test: create `tests/test_extract_vars.py`

**Interfaces:**
- `find_vars_symbol(rom, profile) -> dict | None`: `{addr: "0x...", size: 2 * VARS_COUNT, evidence: [...]}`, an offset into SaveBlock1, found by Task 1 question 1's content test (the `GetVarPointer` shape: a pool holding `profile.symbols["gSaveBlock1Ptr"]` and a pointer to a table of RAM pointers; the offset decoded from its constant). Kept only when exactly one function matches and the offset equals `sb1.flags.addr + sb1.flags.size` (the SaveBlock1 field order of 1.9.3 `include/global.h`: `flags` then `vars`; cite it). Else None, with the reason in the report. `VARS_COUNT = 256` (1.9.3 `include/constants/vars.h`, cite).
- `step_vars(ctx)`: writes `profile.symbols["sb1.vars"]` with `save_profile` (as `battle_facts` writes `mechanics`), a report line either way. A ROM without it keeps no symbol.
- If Task 1 found no unique code shape: the step keeps only the field-order rule (`sb1.flags` end) with evidence "field order of 1.9.3 global.h, not read from code", and Task 2's question 1 decides whether it stays (the controller logs it).

- [ ] **Step 1: Failing tests:** a synthetic ROM with one `GetVarPointer`-shaped function (pool: the SaveBlock1 pointer, a pointer to a table of 0x10 IWRAM pointers, the offset constant) → `addr == flags end`; a second matching function → None; an offset that is not the flags' end → None. On the real ROM (skipped when the `.gba` is absent) → `addr == "0x000014EC"` (or Task 1's value).
- [ ] **Step 2 to 4:** run (FAIL), implement, run `uv run nuz extract seaglass-3.0-b9f4d332 --only vars`, full suite (PASS).
- [ ] **Step 5:** Commit (with `profile.json`): `feat(extract): the game variables' place in SaveBlock1, read from the ROM's own code`

---

### Task 4: `GameState` reads the variables and the trainer-flag base (waits for Task 3)

**Files:**
- Modify: `pipeline/state/reader.py` (`GameState` line 73: new `vars`, `var`, `trainer_flags_start`, `trainer_beaten`; `read_state` line 166: one more range in round trip 2), `pipeline/rom/profiles/BPEE_vanilla.json` (`mechanics.flag_bases`, used as the seed by Task 16)
- Test: `tests/test_reader.py`

**Interfaces:**
- `GameState.vars: bytes = b""` (the array, b"" when the profile has no `sb1.vars`); `GameState.var(n: int) -> int | None`: the u16 of var `n` for `0x4000 <= n < 0x4000 + len(vars) // 2`; None otherwise (special vars 0x8000 and up, an unread array). Never 0 for unknown (Review Focus 1).
- `GameState.trainer_flags_start: int | None` from `profile.mechanics["flag_bases"]["trainer_flags_start"]` when present, else None; `GameState.trainer_beaten(tid: int) -> bool | None`: None when the flags or the base are unread. Task 16 moves every `TRAINER_FLAGS_START + tid` read to it.
- `BPEE_vanilla.json` gains `mechanics.flag_bases: {trainer_flags_start: 1280, system_flags: 2144, evidence: "pret/pokeemerald include/constants/flags.h"}` (badge flags stay where they are, `mechanics.badge_flags`).
- `summary()` is unchanged (vars are not shown to the player).

- [ ] **Step 1: Failing tests:** a reader fake with `sb1.vars` at +0x14EC and var 0x4072 = 3 → `s.var(0x4072) == 3`; `s.var(0x8004) is None`; `s.var(0x4000 + 256) is None`; a profile without the symbol → `vars == b""` and `var(0x4072) is None`. `trainer_beaten(265)` with base 0x500 and flag 0x609 set → True; without `flag_bases` → None.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(state): the game variables and the trainer-flag base in GameState`

---

### Task 5: `nuz dev set-var` (a cheat the checks need; waits for Task 3)

**Files:**
- Modify: `pipeline/dev.py` (new `set_var` beside `set_flag`, line 442), `pipeline/cli.py` (the `dev` parser, line 339)
- Test: `tests/test_dev.py`

**Interfaces:**
- `set_var(client, profile, var: int, value: int) -> dict`: writes the u16 at `*gSaveBlock1Ptr + sb1.vars.addr + 2 * (var - 0x4000)`, verified by a read-back (`{var, old, new}`), refused (`DevError`) for `var < 0x4000`, `var >= 0x4000 + VARS_COUNT`, a value over 0xFFFF, no `sb1.vars` symbol, outside a test run (`require_test_run`) and in a battle (`_outside_battle`). Logged with `log_cheat`. `nuz dev set-var <var> <value>` (both accept hex).

- [ ] **Step 1: Failing tests:** a fake client: `set_var(0x4085, 6)` → the word at the right address reads 6, result `{old: 0, new: 6}`; 0x8004 → `DevError`; no symbol → `DevError`; in a battle → `DevError`.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(dev): set-var for test runs`

---

### Task 6: `pipeline/dev.py` finds the active run at call time; `warp` returns after the map has loaded (round 4 fix wave "not done"; world live report "dev warp then get_state")

**Files:**
- Modify: `pipeline/dev.py` (`require_test_run` line 30: `context.active_run()` at call time; `warp` line 462: wait for the load), `tests/conftest.py` (the autouse stand-in for `context.active_run`), and the tests that relied on the import-time binding (`tests/test_dev.py`, `tests/test_rom_audit_fixes.py`, `tests/test_discover_run_state.py`, `tests/test_discover_text_wait.py`; the fix-wave report names 12)
- Test: `tests/test_dev.py`

**Interfaces:**
- `require_test_run` calls `pipeline.run.context.active_run()` each time (no module-level `from ... import active_run`). The conftest stand-in stays for the other tests; the dev tests use a fixture that sets the session file (`launch.SESSION` patched to `tmp_path`, as `test_dev.py:104` does) and lets the real `active_run` read it. The collection-time import workaround the fix wave left is removed.
- `warp(...)`: after the map-load start, read `gMain.callback2` and `sLockFieldControls` every 4 frames, up to `WARP_SETTLE_FRAMES = 240`, until callback2 is the profile's `mode_signatures["overworld"]` and the lock is 0; the result gains `settled: true, settle_frames: n`, or `settled: false` with "the map load did not finish in 240 frames: get_state may read mode dialogue for a moment". No key pressed. Measured live: about 20 frames (world live report, "Dev warp then get_state").

- [ ] **Step 1: Failing tests:** two sessions written one after the other in one test process → `require_test_run` sees the second (today it sees the first). A fake whose callback2 reads the load function for 12 reads then overworld → `settled: true`, nothing pressed; one that never settles → `settled: false` after 240 frames.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(dev): the active run is read when a cheat runs; warp returns once the map has loaded`

---

### Task 7: The Match Call is read as a field message (audit r1 #18; items 259, 269, 279; round 2 fault 6; waits for Task 4, reads Task 1 question 10 and Task 2 question 4)

**Files:**
- Modify: `pipeline/state/reader.py` (`read_state`: read the whole `gWindows` array in round trip 1; new `MATCH_CALL_WINDOW`; the text rule at lines 267 to 289), `pipeline/exec/dialogue.py` (`_advance_loop` line 77, `advance_dialog` line 194)
- Test: `tests/test_reader.py`, `tests/test_dialogue.py`

**Interfaces:**
- `MATCH_CALL_WINDOW = (bg, left, top, width, height)` from 1.9.3 `src/match_call.c` (cite; Task 1 confirms the bytes are in this ROM; the round 2 read saw 28 x 4). An engine fact tagged as Task 22 says.
- `read_state`: when the field is locked (`sLockFieldControls == 1`), window 0 shows no glyph and an allocated window has exactly that template and a glyph pixel (its pixel buffer read as window 0's is), `text` is `gStringVar4` and `GameState.screen = "match_call"` (new field, None otherwise). `mode` is `dialogue` (today the tools see `menu` with no text).
- `advance_dialog` on a Match Call presses A only while the printer waits for it (the existing text-change rule) and returns `done/closed` with the call's pages in `lines` when the lock clears; its press budget for a Match Call is `MATCH_CALL_PRESSES = 60` (a call is up to about 20 pages); the stale hint of the last field message is never returned (round 2: "Registered GYM LEADER ROXANNE").
- The walk tools' `interrupted/dialogue` on a call: `reason` stays `dialogue`, the hint quotes the call's first line (the stop's text is now read). No new reason.

- [ ] **Step 1: Failing tests:** a reader fake with window 0 empty, window 1 allocated as 1/15/28/4 with glyph pixels and `gStringVar4` "… … … beep! ROXANNE: Oh, hello" → `mode == "dialogue"`, `screen == "match_call"`, `text` that string; the same window with no glyph → no text. `advance_dialog` over a fake call of 25 pages → `done/closed`, 25 lines, no stale hint.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(dialogue): a Match Call is read from its own window and paged to its end`

---

### Task 8: The title screen and main menu have a mode (round 4 world live, "After start.sh"; waits for Task 7, reads Task 2 question 2)

**Files:**
- Create: `pipeline/rom/discover/title.py` (`step_title`)
- Modify: `pipeline/rom/discover/core.py` (`EXTRA_STEPS` gains `title`; never in `PRESSING_STEPS`), `pipeline/rom/discover/runner.py` (`run_discovery`: `s_title`), `pipeline/state/reader.py` (`read_state`: mode `title`)
- Test: create `tests/test_discover_title.py`; modify `tests/test_reader.py`

**Interfaces:**
- `step_title(c, ask, out) -> bool`: presses nothing. Asks the user to start the game and stay on the title screen, reads `gMain.callback2` 60 times; asks to press Start once to reach the main menu, reads again. Records `mode_signatures["title"]` and `["main_menu"]` only when each read is stable (60 equal reads) and differs from every known signature; one value for both is recorded once as `title`.
- `read_state`: callback2 equal to either gives `mode = "title"` (a new `Mode` value). Every reader of `Mode` that switches on it (`grep "mode ==\|mode in"` in `pipeline/exec/`) treats `title` as it treats `unknown` today (the walk tools' `not_in_overworld` hint already names the title screen); no tool presses on it.
- The Seaglass profile gets the signatures in Task 27 (`nuz discover seaglass-3.0-b9f4d332 --only title`), committed there.

- [ ] **Step 1: Failing tests:** a fake client whose callback2 reads A for 60 frames, then B after the user's Enter → both recorded; a value that flickers → nothing recorded; a value equal to the overworld's → nothing. The reader with `mode_signatures["title"] == A` and callback2 A → `mode == "title"`.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(state): the title screen and main menu are a mode of their own`

---

## Group E: extraction and knowledge

### Task 9: Bosses by the script that gives a badge; rivals by the starter table; any trainer by name (audit r6 #5; item 186; waits for Task 1)

**Files:**
- Modify: `pipeline/rom/extract/story.py` (`_kind` line 236, `build_bosses` line 253; delete `TEAM_BOSS_NAMES`, `RIVAL_NAMES` lines 18, 19 and `TEAM_LEADER_CLASSES` / `TEAM_ADMIN_CLASSES` lines 20, 21 per Task 1's answer), `pipeline/rom/extract/trainers.py` (delete `RIVAL_LINES`, `PLAYER_FOR_RIVAL`, `RIVAL_GENDER` lines 32 to 36; the variant tagging at lines 296 to 299), `pipeline/nuzlocke/lookups.py` (`boss_info` line 628: the fallback)
- Test: `tests/test_extract_story.py`, `tests/test_extract_trainers.py`, `tests/test_lookups.py`

**Interfaces:**
- **Gym leader:** a trainer whose `trainer_battle` event shares its `script` with a `badge` event; the badge number from that event. A trainer with the same (class, name) and no badge event is its `rematch` as today. `_kind` no longer reads the class name for gyms.
- **Rival:** a (class, name) whose trainers' parties each hold one starter family (the species of `find_starter_mon` and their evolutions, from `species.json` evolution data) and that has a variant for each starter. The variant's `starter` is the player's starter (the one the rival's line beats, as `PLAYER_FOR_RIVAL` encodes today: derive it from the type chart order of the starter table, or, if Task 1 shows the ROM's own pairing table, from that). `player_gender` is the opposite of the trainer's gender bit (byte `T_MUSIC_GENDER` bit 7, 1.9.3 `F_TRAINER_FEMALE`, cite).
- **Elite Four, Champion, team leaders and admins:** by Task 1 question 3's answer: a script fact if one exists; else `profile.mechanics["boss_classes"] = {"elite_four": [class ids], "champion": [...], "team_leader": [...], "team_admin": [...]}` seeded at extraction from the class ids whose decoded names the base reference lists (`BPEE_vanilla.json` gains `mechanics.boss_class_names`: the vanilla English names, an onboarding anchor that fails loudly), checked in the report ("class 31 Elite Four: 4 trainers on maps 16.0 to 16.3").
- `boss_info(name)` with no boss match: a trainer of `trainers.json` with that name gives its view (`_boss_view`'s shape, `kind: "trainer"`, `segment: null`, `boss: false`), several give `matches` as for bosses. Wally works (item 186).
- Readers of `bosses.json` (`next_boss`, `boss_info`, `rules.segment_index`, `story.build_areas`'s `boss_maps`, `reach`): shape unchanged.

- [ ] **Step 1: Failing tests:** a fixture where the gym leader's class is "Kapitän" and his script gives badge 1 → kind `gym`, segment `badge-1`; a fixture rival named "Rin" with three starter-line variants and gender bit 1 → `rival` with `player_gender: "male"`; `boss_info("Wally")` on a fixture with Wally only in trainers → his team, `boss: false`. On the real data (skipped without the files): the 8 badge segments and their caps equal today's.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(story): bosses by the script that gives a badge, rivals by the starter table, any trainer by name`

---

### Task 10: Slugs keep the gender signs; wiki lines from another run say so (round 4 Task 27 note; live-fix record 6h; waits for Task 9)

**Files:**
- Modify: `pipeline/rom/extract/story.py` (`slug` line 31), `pipeline/nuzlocke/lookups.py` (`_wiki_text` line 406, its callers at lines 393 and 624)
- Test: `tests/test_extract_story.py`, `tests/test_lookups.py`, `tests/test_ask.py`

**Interfaces:**
- `slug(text)` = `"-".join(norm_words(text).split())` (`pipeline.names.norm_words`): "Nidoran♂" → "nidoran-m", "Nidoran♀" → "nidoran-f", "Flabébé" → "flabebe" as today. Callers: `onboard.py:20`, `story.py:95, 262`, `run/ask.py:61`. No area or boss id on Seaglass changes (Task 25 checks: no name with a gender sign).
- `_wiki_text(line, run_id: str | None)`: a tools-format line whose key's run is not `run_id` ends with ` (from run <run>)`; `run_id` is `pipeline.run.context.active_run()`'s id at the call (None: every keyed line is marked). Hand-written lines stay whole.

- [ ] **Step 1: Failing tests:** `slug("Nidoran♂") != slug("Nidoran♀")`; a wiki page with a `tides-04/e002561` Q/A line read while the active run is `run-x` → the line ends "(from run tides-04)"; the same run → no mark.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(knowledge): the gender signs survive in slugs; a wiki line from another run names its run`

---

### Task 11: Candy exp from the ROM (audit r5 #13; waits for Task 1)

**Files:**
- Modify: `pipeline/rom/extract/battle_facts.py` (new `find_exp_candy_table`, called in `step_battle_facts` line 72), `pipeline/nuzlocke/candies.py` (`CANDY_EXP` line 7, `candies` line 10)
- Test: `tests/test_extract_battle_facts.py`, `tests/test_nuzlocke_engine.py` (the candy cases)

**Interfaces:**
- **If Task 1 question 6 answered A:** `find_exp_candy_table(rom, items) -> dict | None`: `{addr, values: [...], evidence}` by Task 1's content test (n strictly increasing u32 with one literal reference). Written to `profile.mechanics["exp_candy"]`.
- **If B:** `mechanics.exp_candy` is set only by a live measurement (Task 27: an Exp. Candy S used on a test-run member, exp read before and after), written with that evidence; the finder is not built.
- `candies(items, table: list[int] | None)`: an Exp. Candy's exp is `table[hold_param - 1]`; with no table, Exp. Candies are listed with `exp: None` and the engine's cap check refuses them under a cap (`cap_unknown`: "this ROM's candy exp table is not known") while Rare Candy works as today. `CANDY_EXP` is deleted. Callers: `engine.py:11` (and grind through it).

- [ ] **Step 1: Failing tests:** (A) a synthetic ROM with the table and one literal → found; two literals or none → None. Candies with table `[100, 800, 3000, 10000, 30000]` → as today; with None → an Exp. Candy under a cap is refused with `cap_unknown`, a Rare Candy is not.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(candies): the exp of each candy comes from the ROM, never from one engine version's table`

---

### Task 12: The ROM's battle string table (audit r4 #9, r6 #14; waits for Task 1)

**Files:**
- Create: `pipeline/rom/extract/battle_text.py` (`find_battle_strings`, `step_battle_text`), `pipeline/rom/data/expansion_1_9_3_battle_string_ids.json` (`STRINGID_*` name → id, fetched from 1.9.3 `include/constants/battle_string_ids.h`, with its `source` URL like `expansion_1_9_3_move_effects.json`)
- Modify: `pipeline/rom/extract/__init__.py` (register `battle_text`, deps `[]`)
- Test: create `tests/test_extract_battle_text.py`

**Interfaces:**
- `find_battle_strings(rom) -> dict | None`: `{addr, start, count, basis}` by Task 1 question 7's structural test (no English anchor). None when not unique.
- `extracted/battle_text.json`: `{"table": {addr, start, count} | null, "strings": {"STRINGID_...": "<template>"}, "other": {"<key>": {"addr": "0x...", "template": "..."}}, "phrase_check": {"field.<kind>.<match>": true | false, "conditions.<name>.<match>": ..., "loaf": ..., "recharge": ...}}`. Templates keep placeholders as `{B_ATK_NAME_WITH_PREFIX}` (the 1.9.3 placeholder names of `src/battle_message.c`'s `BattleStringExpandPlaceholders`, cite) and line breaks as `\n`. `strings` holds every id our code uses (Task 20's `KEYS`; the list is in this module); `other` the strings Task 1 found outside the table, found by the address shape Task 1 gives (a literal in the named function's pool), never by their English words.
- `phrase_check`: every `rom` fragment of `battle/field.py` `PHRASES`, `battle/condition_phrases.py` and `LOAF` / `RECHARGE`, true when it occurs in some decoded template of this ROM (whole ROM text when no table). The report lists each false one.
- No table: `table: null`, `strings: {}`, `phrase_check` from a whole-ROM text search; the step does not fail.

- [ ] **Step 1: Failing tests:** a synthetic ROM with a pointer table of 5 strings and a literal pointing at it → found, template 3 decoded with its placeholder; no literal → None. A fragment present / absent → `phrase_check` true / false. On the real ROM (skipped without it): the table found, `STRINGID_PKMNGAINEDEXP`'s template holds "gained".
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(extract): the ROM's battle strings and a check of every hand phrase against them`

---

### Task 13: Rotating gates found by content (audit r1 #8, extraction part; items 293, 297; waits for Task 1)

**Files:**
- Create: `pipeline/rom/extract/gates.py` (`find_gate_tables`, `find_gate_puzzles`, `step_rotating_gates`)
- Modify: `pipeline/rom/extract/__init__.py` (register `rotating_gates`, deps `["maps"]`)
- Test: create `tests/test_extract_gates.py`

**Interfaces:**
- `find_gate_tables(rom) -> dict | None`: the arm layout, the four push tables and the two swept-tile tables, found by their 1.9.3 bytes (an engine fact: the bytes live in this module with the source lines cited, as `tiles.py` keeps its bit meanings), each kept only when found exactly once. Expected on Seaglass: Task 1's addresses.
- `find_gate_puzzles(rom, tables, maps) -> list[dict]`: the puzzle configs through the literal pool that holds the config tables' addresses (Task 1 question 2), each config's entry count from its end marker or the compared count, and the maps it belongs to from the selection code's compares (layout id or map ids, as Task 1 found). Each gate is kept only when its tile (x, y) lies inside its map (a gate sits on the top-left corner of its tile, item 293).
- `extracted/rotating_gates.json`: `{"tables": {arm_layout, push: [4 x 16], swept_cw, swept_acw, basis}, "puzzles": {"g.n": {"gates": [{"at": [x, y], "shape": s, "orientation": o}], "orientation_vars": {"var": 0x4000, "layout": "<Task 1's byte or nibble rule>"}}}}`.
- The tables are copied into the JSON (the planner needs no ROM).

- [ ] **Step 1: Failing tests:** a synthetic ROM with the tables at one place and a pool word pointing at a 3-gate config → found, 3 gates; the arm layout twice → None. On the real ROM (skipped without it): Fortree Gym's map has 8 gates, the Trick House puzzle map 11 (or Task 1's numbers).
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(extract): rotating gate tables and puzzles, found by their content`

---

## Group W: walking and the world

### Task 14: A ride's and a swapped layout's variable condition is kept (live-fix "Not done"; starts at once)

**Files:**
- Modify: `pipeline/world/graph.py` (`script_warps` line 731: the `var_gated` at line 751; `_swap_condition` line 951; `retiled_tiles` line 962; `build_graph_from_sources` line 405: the warp's `var_gated` at line 482)
- Test: `tests/test_world_graph.py`

**Interfaces:**
- A ride entry and a layout-swap warp edge that carry `var_gated: true` also carry `var_when: [[{var, op, value}, ...], ...]`: one list per script path that reaches the ride or the swap, each the path's game-variable checks (`triggers.script_paths`' `when` entries with a `var` in `GAME_VARS`), plus the coord or map-script entry's own `var == value` when the script runs from one. A path with a check the reader cannot state (`compare_var_to_var`) makes the whole list absent (only `var_gated` stays: unknown).
- `var_gated` keeps its meaning for every reader (`travel.is_ride`, `ride_doubt`, `GateView.check`, `world/reach.py:75`). `var_when` is extra; `reach.py` does not read it (a story pass cannot read live variables).

- [ ] **Step 1: Failing tests:** a fixture ride script reached only after `compare_var_to_value 0x405E, 4; goto_if_ge` → `var_when == [[{"var": 0x405E, "op": ">=", "value": 4}]]`; a coord-event ride with var 0x4063 value 1 → that `==` check first in each path; a `compare_var_to_var` path → no `var_when`, `var_gated` true. A layout swap behind `>= 4` → the warp edge's `var_when`.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(world): a ride's and a swapped layout's variable condition is kept in the graph`

---

### Task 15: The walk tools read the variables (round 4 "ROUND 5 INPUT"; live-fix review 2, 8; D-201 "may start a battle"; waits for Tasks 4 and 14)

**Files:**
- Modify: `pipeline/exec/executor.py` (`_battle_triggers` line 529, the `unread_var` at line 560; `_wild_triggers` line 565), `pipeline/exec/navigator.py` (`trigger_costs` line 97: new `var` argument), `pipeline/exec/travel.py` (`GateView` line 118: new field `var`; `check` line 134 for `var_gated` warps; `_need` line 211 and `need_text` line 222 for a door's `var` need; `ride_doubt` line 92 and `ride_absent` line 86; `_gate_view` line 573; every `trigger_costs` caller)
- Test: `tests/test_executor.py`, `tests/test_navigator.py`, `tests/test_travel.py`

**Interfaces:**
- `GateView.var: Callable[[int], int | None] = lambda n: None`; `_gate_view` passes `state.var`.
- A step trigger (battle, wild, push-back, map change, unknown effect) whose `var` reads a value other than its `value` does not run: it is no watcher, no stop and no cost. Read equal: as today, with "starts" instead of "may start" for a battle trigger. Unread (None): exactly today's behaviour and wording.
- `trigger_costs(recs, key_items, var=None)`: `var` is `GameState.var`; callers in `travel.py` (codegraph names 9) pass `s.var`.
- A prompt door's need `{var, op, value}`: `_need` compares when readable (a closed door is `door_locked`-style closed before the trip: "the door at (7,105) of map 8.1 opens only while game variable 0x4085 >= 6 (it reads 2)"), unread as today (`door_condition_unknown`).
- A `var_gated` warp or ride with `var_when`: open / offered when some path's checks all hold; closed / "not offered now" (as `ride_absent`, so `failed/no_path` with `ride` kept, live-fix ruling 8) when every path fails; unread or no `var_when`: today's doubt.
- The variable is read from the state of this call (re-read after every map change: Review Focus 2).

- [ ] **Step 1: Failing tests:** Rustboro's rival trigger fixture (var 0x405A, value 7): var reads 3 → `walk_to` across the gap has no `trainer_ahead`; reads 7 → the stop says "starts a battle"; unread → today's "may start" stop. A push-back trigger whose var reads 1 (value 0) costs nothing in `plan_path`. A prompt door with `{var: 0x4085, op: ">=", value: 6}`: reads 6 → planned open and no `door_condition_unknown`; reads 2 → closed with the read value in the reason. A ride with `var_when` `>= 4`: reads 4 → no var doubt; reads 1 → `no_path` with `ride`. A wild trigger whose var reads otherwise → no `encounter_at_risk` stop.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(walk): step triggers, doors, rides and swapped layouts are judged by the game's own variables when they can be read`

---

### Task 16: Field-move badges and rule, and the flag bases, from the ROM and the profile (audit r1 #21, #24, r6 #6; waits for Tasks 4 and 10, reads Task 1 questions 4 and 5)

**Files:**
- Create: `pipeline/rom/field_moves.py` (`field_move_badges`, `field_move_rule`, `find_field_moves`)
- Modify: `pipeline/rom/extract/scan.py` (`FLAG_BADGE01_GET`, `BADGE_FLAGS`, `FLAG_SYS_POKEMON_GET` lines 33 to 35 and their uses at lines 435 to 440, 642: from `ctx.profile`), `pipeline/rom/extract/story.py` (`HM_BADGE` line 25 deleted; `_add_requirements` line 205), `pipeline/world/graph.py` (`obstacle_script_map` line 106: the badge from the script's own flag, no `HM_BADGE` compare at line 132), `pipeline/rom/extract/world_graph.py` (line 30), `pipeline/rom/extract/reach.py` (lines 5, 33, 53), `pipeline/exec/travel.py` (`HM_BADGE` at lines 22, 188, 594; `TRAINER_FLAGS_START` at line 216; `GateView` gains the party rule), `pipeline/exec/navigator.py` (`TRAINER_FLAGS_START` line 31 and `DOUBLE_BATTLES_SUPPORTED` line 30 with its branch deleted), `pipeline/exec/executor.py` (`TRAINER_FLAGS_START` at lines 520, 543, 624 → `s.trainer_beaten`), `pipeline/nuzlocke/lookups.py` (lines 16, 23, 235, 499, 864)
- Test: create `tests/test_field_moves.py`; modify `tests/test_world_graph.py`, `tests/test_travel.py`, `tests/test_extract_scan.py`, `tests/test_lookups.py`

**Interfaces:**
- `profile.mechanics["field_moves"] = {"rule": "party_knows" | "hm_in_bag_and_party_can_learn", "badges": {"Cut": 1, ...}, "evidence": {...}}`, written by `find_field_moves(rom, profile, obstacle_evidence)` in the `world_graph` step: each badge from the move's own check (an obstacle script's `checkflag` mapped through `mechanics.badge_flags`; Task 1 question 4's place for the others); a move with no check found takes the base reference (`BPEE_vanilla.json` `mechanics.field_moves.badges`, the Gen 3 table) with `basis: "base reference, not read from this ROM"`. The rule: `hm_in_bag_and_party_can_learn` when the obstacle scripts `checkitem` the HM, `party_knows` when they `checkpartymove`.
- `field_move_badges(profile) -> dict[str, int]`, `field_move_rule(profile) -> str | None`: the only readers of the table. An old profile without the key: the base reference with the same `basis` note (no crash).
- `GateView.check` for a field-move gate under `hm_in_bag_and_party_can_learn`: also needs a living, usable party member that can learn the move (the TM/HM compatibility of `learnsets.json`), else closed "no party member can learn Surf"; under `party_knows`: a member that knows it. `_gate_view` builds `party_can: dict[str, bool | None]` (None: party unread).
- `profile.mechanics["flag_bases"]` (seeded from `BPEE_vanilla.json` by Task 4) is read by `scan.py` for the badge, system and starter flags; checked in the report against the ROM (each badge flag set by exactly one gym leader's battle script, Task 1 question 5) and against `flag_signature.json`'s trainer base. A failed check is a report failure, never a silent default.
- Every `TRAINER_FLAGS_START + tid` read becomes `s.trainer_beaten(tid)` (executor, lookups) or `GateView.trainer_beaten` (travel `_need`).

- [ ] **Step 1: Failing tests:** a fixture obstacle script checking badge flag 2153 for Rock Smash on a profile whose badge flags make that badge 5 → the gate needs badge 5 (today the script is dropped). A Surf gate under the bag rule with the HM in the bag and no party member that can learn Surf → closed with that reason. A profile without `field_moves` → badges of the base reference, `basis` said. A trainer base of 0x600 in the profile → the watcher's beaten check reads flag 0x600 + id. On the real data: the Seaglass badges equal today's table (Task 25 diffs `world_graph.json`).
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(world): field-move badges, the field-move rule and the flag bases come from the ROM and the profile`

---

### Task 17: Rotating gates in the planner and the walk (audit r1 #8, planner part; items 293, 294 part, 296, 297; waits for Tasks 13 and 2, after Task 16 in this group)

**Files:**
- Create: `pipeline/world/gates.py` (`GateRoom`, `can_push`, `push`, `arm_tiles`)
- Modify: `pipeline/exec/navigator.py` (`plan_path` line 205: argument `gates`), `pipeline/exec/executor.py` (`walk_to` line 794 and `step` line 1133: build the room, re-read orientations after each step; `room_grid` line 643), `pipeline/world/grid.py` (`text_grid` line 40: arm tiles), `pipeline/exec/travel.py` (`Nav.load` line 314 reads `rotating_gates.json`)
- Test: create `tests/test_gates.py`; modify `tests/test_navigator.py`, `tests/test_executor.py`, `tests/test_grid.py`

**Interfaces:**
- `GateRoom(puzzle: dict, tables: dict)`: `orient_from_vars(var) -> tuple[int, ...] | None` (Task 1's storage rule; None when any byte is unread or above 3); `blocked(x, y, orient) -> bool` (an arm stands there); `can_push(frm, direction, orient) -> int | None` (the gate index that turns, by the push table and `RotatingGate_CanRotate`'s swept-tile check, exactly as Task 1 transcribed it); `push(orient, k, dir) -> tuple`.
- `plan_path(..., gates: tuple[GateRoom, tuple[int, ...]] | None = None)`: the search state becomes (tile, elevation, surf, orientations); a step into an arm tile is allowed only when `can_push` turns its gate, and the next state carries the turned orientation. Every other cost (sight, triggers, grass, still objects, warps) is unchanged. A search over more than `GATE_STATES = 2_000_000` states returns None with the cause (`gates_search_limit`).
- `walk_to` on a map listed in `rotating_gates.json`: orientations from `s.var`; unread → `failed/gates_unread` before any press, hint "this room has rotating gates and their positions (game variables) can not be read: nothing pressed" (Review Focus 3). After each step the orientations are re-read; a mismatch with the plan replans (the existing `MAX_REPLANS`). `unreachable` means no orientation sequence reaches the goal (before any press, round 2's rule).
- `step` into an arm that cannot turn: refused before the press with "a rotating gate's arm at (x,y) can not turn that way".
- `text_grid` draws a gate's centre `+` and its arms `=` (horizontal) or `|` (vertical) from the live orientations; the legend line names them (item 296). The grid's size bound is unchanged.
- `travel_to` legs inside the room are `walk_to` legs: no change there.

- [ ] **Step 1: Failing tests:** a 6 x 6 fixture room with one gate whose arm blocks the only corridor and a push that turns it → `plan_path` returns the push route; with the swept tile walled → None. A two-gate fixture where the first push must happen twice → the route has both. The Fortree Gym puzzle from the extracted tables (skipped without the files) with Task 2's entry orientations → a route from the door to the leader's tile (item 293 found 99 steps). `walk_to` with vars unread → `gates_unread`, no press. The grid of the fixture shows `+` and `=`.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(walk): rotating gate rooms are planned over the gates' live positions`

---

### Task 18: The cable car as a per-ROM ride (round 4 ruling, D-199 4; world live "Cable car"; waits for Task 1)

**Files:**
- Create: `roms/seaglass-3.0-b9f4d332/extra_edges.json` (from Task 1 question 8's answer)
- Modify: `pipeline/rom/extract/world_graph.py` (`step_world_graph` line 11: merge the file's edges), `pipeline/world/graph.py` (one helper `extra_edges(path, graph) -> list[dict]` that validates and adds them)
- Test: `tests/test_world_graph.py`, `tests/test_travel.py`

**Interfaces:**
- Schema of `roms/<rom-id>/extra_edges.json`: `{"edges": [{"kind": "script_warp", "ride": true, "map": "g.n", "at": [x, y], "dest": "g.n", "dest_at": [x, y], "via": "<words the player reads, e.g. cable car>", "checks": {"flags": [...], "items": [...]}, "var_when": [...] | null, "basis": "rom" | "live", "evidence": "<addresses, or the event ids of a live ride>"}]}`. Each record becomes a graph edge `{kind: "script_warp", gate: "story", ride: true, via, extra: true, ...}` between the regions of `at` and `dest_at`; a record whose tiles are in no region is a report failure. `checks` and `var_when` are judged as a script ride's are (`ride_doubt`, Task 15).
- How a new ROM gets it: from the station script's special and its C destination literals (Task 1's method, `basis: "rom"`), or from a ride the player took (the log's map change after `interact` at the station, `basis: "live"`); the file is optional and absent for most ROMs.
- `travel_to` toward the town behind it walks to `at` and stops `interrupted/ride` naming `via` (D-199 3: travel never rides); `area_info`'s reach uses it like any ride (open from the segment its station is reached, when no check stands in the way).

- [ ] **Step 1: Failing tests:** a fixture graph with two regions joined only by an extra edge → `travel_to` the far region stops at `at` with `ride.via == "cable car"`; a record whose `at` is a wall → the step reports it and adds nothing. On the real data: Mt. Chimney's area has a path from Route 112 over the ride edge.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit (with the per-ROM file): `feat(world): rides the scripts cannot show come from a per-ROM file; the cable car is one`

---

### Task 19: Travel lean ends: `_grass_tiles` goes; a building name by its first words (audit r1 #23; world live fault 7 "Devon Corp")

**Files:**
- Modify: `pipeline/exec/travel.py` (`_grass_tiles` line 1121 and its call in `_walk` line 1131 deleted; `_resolve_name` line 447)
- Test: `tests/test_travel.py`

**Interfaces:**
- `_walk` takes "grass needed" from the walk's own result (`walk_to`'s `grass.needed`, which the trip's `seen()` already merges); no second plan.
- `_resolve_name`: when no place equals the query, a place whose normalised name starts with the query's words, or whose building part does ("Devon Corp" → "Rustboro City: Devon Corporation"), resolves when exactly one does; several → `bad_target` with `did_you_mean` listing them.

- [ ] **Step 1: Failing tests:** a leg whose own plan crossed grass while the walk avoided it → the leg is not in `needed_legs`. `travel_to("Devon Corp")` on a fixture with "Rustboro City: Devon Corporation" → resolved; "Devon" with two Devon buildings → `did_you_mean` both.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(travel): grass is counted from the walk itself; a building resolves by its first words`

---

## Group B: battle

### Task 20: Battle text rules from the ROM's strings (audit r4 #9, r5 #13, r6 #14; round 2 note: the Pokédex page; waits for Task 12)

**Files:**
- Create: `pipeline/battle/texts.py` (`KEYS`, `Texts`, `load_texts`)
- Modify: `pipeline/battle/screen.py` (`PROMPT_KINDS` line 42), `pipeline/battle/actor.py` (`LEVEL_UP` line 57, `JOYPAD_PAGE` line 60, `MOVE_REFUSALS` line 71, `LOST_PATTERNS` line 76, `EVOLVING` line 125 and the literals at lines 226, 986, 1183, 1192, 1223, 1461 to 1475), `pipeline/battle/hits.py` (`HEAL_RE` line 35, "super effective" line 62), `pipeline/battle/switch.py` (`REFUSAL_TEXTS` line 26), `pipeline/battle/doubles.py` (line 419), `pipeline/run/recorder.py` (lines 520, 1148 to 1153), `pipeline/exec/grind.py` (line 390)
- Test: create `tests/test_battle_texts.py`; modify `tests/test_actor.py`, `tests/test_run_recorder.py`

**Interfaces:**
- `KEYS: dict[str, tuple[str | None, str]]`: our key → (the `STRINGID_*` name or an `other` key of `battle_text.json`, the fallback regex of today's literal). Keys: `trainer_intro`, `two_trainers_intro`, `got_away`, `lost` (each of `LOST_PATTERNS`), `defeated`, `prize_money`, `evolving`, `grew_to`, `trying_to_learn`, `delete_a_move`, `stop_learning`, `use_next`, `dex_added`, `super_effective`, `no_pp`, `disabled`, `taunt`, `torment`, `imprison`, `encore`, `choice`, `cannot_use`, each heal line of `HEAL_RE`, and the rest of `PROMPT_KINDS` / `MOVE_REFUSALS` / `REFUSAL_TEXTS` by Task 1's table.
- `Texts.match(key, line) -> re.Match | None`: the template turned into a regex (each placeholder `(.+?)`, a name placeholder at the start also absorbing a "Foe " / "Wild " prefix as the ROM renders it, `\n` as any whitespace, case-insensitive, anchored to the line's sentence, never `.*` at either end: Review Focus 6); no template → the fallback literal. `Texts.basis(key) -> "rom" | "fallback"`.
- `load_texts(rom_id) -> Texts` once per actor / recorder (no ROM file read at runtime; `extracted/battle_text.json` only); no file → every key is a fallback, behaviour identical to today.
- Every site above calls `texts.match(...)` instead of its literal; the result shapes are unchanged. `battle_preview` and the turn results do not gain a key.

- [ ] **Step 1: Failing tests:** with a `battle_text.json` fixture whose "got away" template is reworded ("{B_PLAYER_NAME} slipped away!"), a wild battle ended by that line → outcome `ran` (today `unknown`); a level-up template in another wording → `JOYPAD_PAGE` waits for its box; without the file → today's outcomes on the existing actor tests. A template "{B_DEF_NAME_WITH_PREFIX} fainted!" matches "Foe Zubat fainted!" and not "Zubat fainted! Foe Golbat fainted!" as one name.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(battle): text rules are built from the ROM's own strings, English literals only as the fallback`

---

### Task 21: A phrase this ROM does not confirm makes the preview take the worse case (round 3 note: Truant and recharge at runtime; waits for Tasks 12 and 20)

**Files:**
- Modify: `pipeline/battle/conditions.py` (`ConditionsTracker` line 155: the loaf and recharge reads at lines 225 and 230), `pipeline/battle/field.py` (`FieldTracker` line 147), `pipeline/battle/mechanics.py` (the Truant rule near line 621)
- Test: `tests/test_conditions_actor.py`, `tests/test_field_tracker.py`, `tests/test_mechanics.py`

**Interfaces:**
- Both trackers take `phrase_check` from `battle_text.json` (through `Texts`). A Truant foe whose loaf phrase is not confirmed (`phrase_check["loaf"]` false) is "Truant: phase unknown, assumed to act" for the foe (more danger) and "assumed to loaf" for ours (as today's doubles rule), with the reason "the loaf text is not confirmed on this ROM". The same for recharge (`must recharge`): the foe is assumed to act.
- A weather or terrain phrase not confirmed, with no RAM weather (`weather_from_ram` None): the field source says `text (unconfirmed phrases: <names>)` and the preview's existing "weather unknown" path takes the worse of with and without (D-187 8's rule) for those kinds.
- No `battle_text.json`: every phrase counts as confirmed (today's behaviour, the tests that cross-check fragments against the ROM stay).

- [ ] **Step 1: Failing tests:** `phrase_check["loaf"] == false` and a foe Slaking → the preview row for its next turn carries its damage (today p 0), reason named; ours keeps p 0. Rain's start phrase unconfirmed and no RAM weather → a Water move's row is the worse of rain and none.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(preview): a battle phrase the ROM does not confirm leaves its effect at the worse case`

---

### Task 22: Engine constants carry their engine version; a ROM on another version fails loudly (audit r1 #24; round 3 note on `MOVE_EFFECT_NAMES`)

**Files:**
- Create: `pipeline/rom/engine.py` (`ENGINE`, `ENGINE_FACTS`, `engine_mismatch`), `pipeline/rom/data/expansion_1_9_3_move_effect_ids.json` (the `MOVE_EFFECT_*` ids of 1.9.3 `include/constants/battle.h`, with `source`)
- Modify: `pipeline/battle/mechanics.py` (`MOVE_EFFECT_NAMES` lines 21 to 45: loaded from the data file, the words kept as a name → words map), `pipeline/battle/hits.py` (`MOVE_EFFECT_WRAP` line 51: from the data), `pipeline/rom/tables.py` (`EFFECTS_JSON` line 22: chosen by `ENGINE`), `pipeline/rom/doctor.py` (a requirement `engine` for the tools that use engine constants)
- Test: `tests/test_mechanics.py`, `tests/test_doctor.py`

**Interfaces:**
- `ENGINE = "pokeemerald-expansion 1.9.3"`. `ENGINE_FACTS: dict[str, str]`: module → what it holds from that engine (behaviours `world/behaviors.py`, move effects, `MOVE_EFFECT` ids, script commands, special vars in `scan.py` / `triggers.py` / `flags.py`, battle type bits `screen.py` / `seats.py` / `state.py`, `SURFING_FLAG`, status and field bits `condition_discovery.py`, the Match Call window, the gate tables' bytes, `PICKS`, the string ids). One line each; this is the inventory the ruling names.
- `profile.mechanics["engine"]`: the engine and version a ROM is built on (Seaglass: "pokeemerald-expansion 1.9.3", evidence: the struct layouts and tables already confirmed, D-…; the profile line is added by this task through `save_profile`, the only roms/ write). `engine_mismatch(profile) -> str | None`: a text when the profile names another engine or none.
- `nuz doctor` lists `engine` as missing / mismatched for every tool whose module is in `ENGINE_FACTS` (the walk, battle and extraction tools), with the text. The MCP server does not refuse (doctor is the loud place; a ROM without the key is today's Seaglass case until the line is added).

- [ ] **Step 1: Failing tests:** `MOVE_EFFECT_NAMES[4] == "freeze"` read from the data file; a profile with `engine: "pokeemerald-expansion 1.10.0"` → `engine_mismatch` names both versions and `nuz doctor` marks the walk tools; no key → "engine not recorded".
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(engine): engine constants name their engine version and doctor flags a ROM on another`

---

### Task 23: Doubles page text like singles; the bench tells Shedinja from Ninjask (round 2 note "wait-for-paging"; round 3 Task 6 deferred minor; waits for Task 20)

**Files:**
- Modify: `pipeline/battle/doubles.py` (the text-page A presses at lines 204, 446, 662; `_field_bench` line 82), `pipeline/battle/actor.py` (`_bench` line 549)
- Test: `tests/test_doubles_turn.py`, `tests/test_actor_switch.py`

**Interfaces:**
- In doubles an A is pressed on a text page only when the printer waits for it (`scr.printer`, the singles rule of `actor.py` near line 1020, with the same `JOYPAD_PAGE` exception); a page printing or advancing by itself gets no A.
- `_bench(active)` takes the field Pokémon as `(personality, species)`; `_field_bench`'s `out_now` holds pairs. A Shedinja on the bench beside a Ninjask on the field keeps its rows. Callers of `_bench`: grep in `actor.py` and `preview` builders.
- Lean (live-fix-2 review): `began_in` is no longer written for the actor's use; its one reader, `BattleActor._check_new_battle` (`actor.py:1539`, `lb.get("began_in")`), drops it. Grep `began_in` first: if `recorder.py:1254` still writes it and `ledger.py:82` copies it, those stay for old logs' readers and the review's finding is noted in the report as not holding.

- [ ] **Step 1: Failing tests:** a doubles fake whose page is printing → no A until it waits. A party of Ninjask (field) and Shedinja (same personality) → the bench lists Shedinja. (The `began_in` removal is covered by the existing `_check_new_battle` tests staying green.)
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(doubles): text pages wait for the printer; the bench tells two Pokémon with one personality apart`

---

### Task 29: The battle yes/no is read from the battle script, the text rule only as the fallback (live-fix-2 review "Direct sign in memory"; record live fault 6; waits for Task 23 and Task 1 question 12)

**Files:**
- Create: `pipeline/rom/extract/battle_script.py` (`find_battle_prompt_facts`, `step_battle_script`)
- Modify: `pipeline/rom/extract/__init__.py` (register `battle_script`, deps `[]`; after group E's last edit of this file), `pipeline/battle/screen.py` (the prompt detection that uses `PROMPT_KINDS` near lines 50 and 108: a RAM rule first), `pipeline/battle/actor.py` (`_screen` reads the three values in the same batch as the screen read), `roms/seaglass-3.0-b9f4d332/profile.json` (by running the step)
- Test: create `tests/test_extract_battle_script.py`; modify `tests/test_actor.py` (or the screen tests it holds)

**Interfaces:**
- `find_battle_prompt_facts(rom) -> dict | None` (Task 1 question 12's content tests): writes `profile.mechanics["battle_prompts"] = {"opcodes": {"yesnobox": n, "yesnoboxlearnmove": n, "yesnoboxstoplearningmove": n, "trygivecaughtmonnick": n}, "state": {"yesnobox": "gBattleCommunication+0", "yesnoboxlearnmove": "gBattleScripting.learnMoveState", ...}, "evidence": [...]}` and the symbols `gBattlescriptCurrInstr`, `gBattleCommunication`, `gBattleScripting.learnMoveState` (each with its evidence, through `save_profile`). Opcodes come from the ROM's command table matched to the engine's command order (data file of 1.9.3, cited), never literals in code. Not found: nothing written, a report line.
- Screen rule: with the profile facts, a battle yes/no prompt is open exactly when the byte at `*gBattlescriptCurrInstr` is one of the four opcodes and its state byte reads 1 (the review's table); `prompt_kind` from the opcode (`yes_no`, `learn_move`, `stop_learning`, `nickname`), the cursor from `gBattleCommunication[1]`. A '?' line with any other opcode is no prompt (the false prompt of the record live fault 6 and the review's timed-wait case). The forfeit box (`PlayerHandleYesNoInput`, a controller function) keeps the text rule. Without the facts: the text rule of today (with Task 20's templates), and the result's `prompt_basis: "text"`; with them `prompt_basis: "script"` only where today a prompt key is returned (no new key elsewhere).

- [ ] **Step 1: Failing tests:** a fake battle read whose current instruction byte is the `yesnobox` opcode with state 1 and the text "Use next POKéMON?" → a `yes_no` prompt; the same text with state 0 → no prompt; the double's defeat line "... were defeated!?"-shaped with an opcode outside the four → no prompt (today `yes_no`); no profile facts → today's text verdicts on the existing tests. A synthetic ROM with a command table and a pool pointing at it → the four opcodes found; two tables → None.
- [ ] **Step 2 to 4:** run (FAIL), implement, run `uv run nuz extract seaglass-3.0-b9f4d332 --only battle_script`, full suite (PASS).
- [ ] **Step 5:** Commit (with `profile.json`): `fix(battle): a yes/no prompt is read from the battle script's own state; text only as the fallback`

---

## Group L: one file

### Task 24: The PKMN glyphs decode (round 4 record live, "�� TRAINER MAY")

**Files:**
- Modify: `pipeline/rom/charmap.py` (`_EN` line 22)
- Test: `tests/test_charmap.py`

**Interfaces:**
- 0x53 → "PK", 0x54 → "MN" and the other ligature glyphs pret's `charmap.txt` (pokeemerald, cite the lines) maps in 0x50 to 0x5F, as text. `encode_text` keeps refusing what it cannot encode (the reverse map is not used for two-character glyphs).
- Readers that matched a trainer name in battle text (`recorder` intro names, line 520) now see "PKMN TRAINER MAY"; the recorder's `battle_info` name test (round 4 Task 6) passes with the class prefix.

- [ ] **Step 1: Failing tests:** `decode_text(bytes([0x53, 0x54, 0x00, 0xC7, 0xBB, 0xD3, 0xFF]))` → "PKMN MAY"-shaped text (with the real bytes of "MAY"); `encode_text("PKMN")` still encodes letters.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(charmap): the PKMN glyphs decode`

---

## Group D: data and texts

### Task 25: Re-extract the ROM's data and check it (waits for Tasks 9 to 14, 16, 18, 24)

**Files:**
- Regenerate: `roms/seaglass-3.0-b9f4d332/extracted/` (`uv run nuz extract seaglass-3.0-b9f4d332`), `profile.json` (`sb1.vars` kept, `field_moves`, `flag_bases`, `exp_candy` if A, `boss_classes` if used)
- Test: `tests/test_extracted_seaglass.py` (skipped when the extracted files are absent)

**What changes in the data:** `bosses.json` (badge-script gyms, starter-table rivals, Wally as a trainer view), new `battle_text.json`, new `rotating_gates.json`, `world_graph.json` (`var_when`, the cable car edge, obstacle badges from scripts), `areas.json` (reach over the cable car), `trainers.json` (no variant change expected), names decoded with the PKMN glyphs where present.

**Checks (each a test over the extracted files):**
- `bosses.json` `segments` are byte-identical to the file at `3764d04`; the bosses that changed are listed in the report (Review Focus 5).
- `battle_text.json` has a table and every key of `texts.KEYS` that Task 1 placed in the table has a template; the `phrase_check` false entries are listed.
- `rotating_gates.json` has the Fortree Gym's 8 gates and the Trick House puzzle's gates (Task 1's counts).
- The three `var_gated` edges carry `var_when` (or the report says why not); `profile.json` `mechanics.field_moves.badges` equals the Gen 3 table on this ROM with each `basis`.
- The cable car's edge exists and Mt. Chimney's area is not earlier than its level segment says (D-200 3: never earlier by reach alone than the safe floor).
- `extraction_report.md` has no new failed check (diff it against the old one; list the new lines in the report).

- [ ] **Step 1:** Write the checks (they fail on the stale data).
- [ ] **Step 2:** Run the extraction; run the checks (PASS); full suite (PASS).
- [ ] **Step 3:** Commit the regenerated tracked files and the checks: `data(seaglass): re-extract with badge-script bosses, battle strings, gates, variable conditions, the cable car`

---

### Task 26: Help details for what this round added (waits for S, E, W, B, L)

**Files:**
- Modify: `pipeline/guide.py` (`TOPICS[...]["details"]`; help("new_game")), `pipeline/mcp_server.py` (no docstring grows)
- Test: `tests/test_guide.py`, `tests/test_mcp_tools.py`

**Interfaces:**
- Topic details gain, from the task reports: variables read (a trigger, door, ride or swapped layout "reads"; the wording "starts" / "may start"), `gates_unread`, `gates_search_limit`, the gate grid characters, a Match Call read as dialogue, mode `title`, the field-move rule's closed reason, `boss: false` trainer views, "(from run X)" on wiki lines, `cap_unknown` for Exp. Candies, the `ride.via` of an extra edge, a building by its first words, `settled` of `nuz dev warp` (operator topic). help("new_game"): "CONTINUE (A on the top entry) resumes a saved game" (world live report).
- **Targets:** docstrings at most 25,000 characters (unchanged), `instructions()` at most 12,000.

- [ ] **Step 1: Failing tests:** `test_new_refusals_documented` finds `gates_unread` in walk_to's details and `cap_unknown` in use_item's; help("new_game") holds "CONTINUE"; the budgets hold.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `docs(tools): help details for round 5`

---

## Task 27: Test-run checks (controller, with a player agent on a test run)

Not an implementer task. Test run `run-live-checks-3` (story `pipeline-tests`). Each check goes to the real place where the fault happened (D-182). Cheats only bring the test run there (`warp`, `set-flag`, `set-var`, `set-badges`, `set-party-mon`, `add-party-mon`, `give-item`, `remove-item`, `set-money`, `heal-party`). Nothing inside a battle is cheated; no save state is loaded. The report names the commit under test. First: restart the MCP server or use the `git archive` snapshot method (D-188 4); run `nuz discover seaglass-3.0-b9f4d332 --only title` at the title screen (Task 8) and commit the profile change. A memory poller that only reads is allowed for the measurements marked "poll".

**This round's tools:**
- [ ] **Variables (Tasks 3, 4, 15):** Rustboro's south gap before the rival scene (`set-var` to a value other than 7): `travel_to("Route 104")` crosses with no stop; with 7: the stop says "starts a battle". Kyogre's / Groudon's cave triggers after the battle (live-fix "Not done"): no `encounter_at_risk` stop.
- [ ] **Prompt doors behind a variable (Task 15; items 264, 265; round 4 NOT REACHED):** Petalburg Gym, `set-var 0x4085 6` (Task 1 question 13 d): `travel_to` an inner room; a `prompt_door` leg, `choose(0)` pressed only on the yes/no.
- [ ] **The first boat's cottage scene (Task 15; round 4 rides):** Route 104 with Briney's scene variables set as Task 1 found: `travel_to("Dewford Town")` stops at the ride with no variable doubt; by hand `interact` + `choose(0)` + `advance_dialog` lands in Dewford.
- [ ] **Rotating gates (Task 17; items 293, 296, 297):** Fortree Gym (flag 969 set): `travel_to("Fortree City: Gym")` then `walk_to` the leader's front tile: done with no bump, trainers' stops as they come; the grid shows the gates; a second run after a hand push replans. The Trick House gate puzzle if its map is reachable with `warp` and flags.
- [ ] **Match Call (Task 7; items 259, 269, 279):** walk until a call rings (or the Rustboro moment of round 2): the stop quotes the call; `advance_dialog` → `done/closed` with the call's lines.
- [ ] **Title (Task 8):** after `./start.sh`, `get_state` mode `title`; walk tools refuse with the title hint; nothing pressed.
- [ ] **Bosses (Task 9; item 186):** `boss_info("Wally")`, `next_boss()`, `boss_info("May")` with this player's gender.
- [ ] **Field moves (Task 16):** Surf gate with the HM in the bag and no member that can learn Surf (`set-party-mon` moves; a party of non-Water members): closed with the reason; then a member that can learn it: the trip surfs.
- [ ] **Cable car (Task 18):** from Route 112's foot, `travel_to("Mt. Chimney")`: `interrupted/ride` at the station naming "cable car".
- [ ] **Battle texts (Tasks 20, 21, 24):** one trainer battle and one wild run on this ROM: `texts` basis `rom` for each key met (the report lists them), intro "PKMN TRAINER ..." decoded; Norman's Slaking (Truant) in the Petalburg Gym with `set-var 0x4085` as needed: the preview's loaf turns match the game.
- [ ] **Candy (Task 11, if B):** an Exp. Candy S on a test-run member under the cap: exp before and after (writes `mechanics.exp_candy`; commit it).
- [ ] **Battle prompts from the script (Task 29; record fault 6):** the two-trainer double of the Weather Institute (its defeat pages: no prompt), "Use next POKéMON?" after a faint, a learn-move question, a catch's nickname question: each `prompt_basis: "script"` and the right kind.
- [ ] **Devon (Task 19):** `travel_to("Devon Corp")` resolves.

**Items rounds 1 to 4 could not reach:**
- [ ] **A turn-order-reversing field:** the Trick Room trainer Task 1 question 13 a names: the preview's order chance under Trick Room against the game's order.
- [ ] **The detour stop:** `walk_to` with `detour_limit` where the way round a trainer is longer than the limit (Route 111 or a gym): the stop and its numbers.
- [ ] **A refused RUN:** a wild Trapinch (Arena Trap) on Route 111's desert: `battle_turn("run")` refused with the reason, nothing pressed blind.
- [ ] **Walks and PC tools across unused grass:** a `pc_deposit` from a Center whose door path crosses an unused area's grass: `encounter_at_risk` stop.
- [ ] **"The box is full":** party of six, every box but the graveyard full except one slot, catch: the "BOX X was full" variant pages and the catch is logged.
- [ ] **A real in-game trade's original-trainer id:** only if Task 1 question 9 found one: read the traded Pokémon's `ot_id`.
- [ ] **Water currents:** the map Task 1 question 13 c names: `travel_to` across a current; a walk that rides it as one press.
- [ ] **The surf bit at the dismount (poll):** a read-only poller of `gPlayerAvatar` flags and position every frame while `walk_to` leaves the water: does the bit clear before the position reads land.
- [ ] **Sky Pillar (live-fix concern):** `set-var` the Route 131 layout variable as Task 1 question 13 e found; `travel_to` the Sky Pillar door.
- [ ] **After-scene heal at the Weather Institute (record fault 7):** `heal_at_center()` from the Institute door after the scene (flag 890 set).
- [ ] **Enemy party after a scripted or wild battle (D-200 cost):** a trainer battle of three, then a wild battle: `get_state` enemy list is one Pokémon.
- [ ] **A trainer battle started and ended inside one tool call; an Egg's nickname; the '?' defeat line's wait code (record concern); `press_buttons` A on TM screens (round 2 fault 22, time it):** record what is seen.
- [ ] **`choose_party` (audit r6 #21):** the partner battle Task 1 question 13 b names, reached with `set-var` / `set-flag`: `choose_party` on the test run picks, confirms and the battle starts with the chosen three. PASS opens Task 28.
- [ ] Add a section to `docs/live-run-notes.md` naming the items round 5 closed (186, 259, 269, 279, 293, 294 part, 296, 297, 264, 265 and those of the list above whose check passed) and any new fault seen; log the rulings made on the way.

---

### Task 28: `choose_party` runs on real runs (audit r6 #21; waits for Task 27's PASS)

**Files:**
- Modify: `pipeline/battle/choose_party.py` (the `not_live_checked` refusal at line 77), `pipeline/mcp_server.py` (the `choose_party` docstring line 785: the "Not live-checked yet" sentence removed), `pipeline/guide.py` (lines 91 and 859)
- Test: `tests/test_choose_party.py`, `tests/test_guide.py`

**Interfaces:** the refusal and its texts are removed; nothing else changes. If Task 27 did not pass, this task is not built and the report says why.

- [ ] **Step 1: Failing test:** `choose_party` on a fake real run (story not `pipeline-tests`) → proceeds (today `not_live_checked`).
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(battle): choose_party runs on real runs after its live check`

---

## ROM independence: what `pipeline/` still holds, and where it must come from
`grep` over `pipeline/` at `3764d04` (comments and docstrings that only name Seaglass as a source of a measurement are left out).

| Kind | Where | Comes from after this round |
|---|---|---|
| Boss and rival names | `rom/extract/story.py:18-21` (`TEAM_BOSS_NAMES`, `RIVAL_NAMES`, team classes), `story.py:236-249` (`_kind` by "Leader", "Elite Four", "Champion", "Pkmn Trainer") | the badge script, the starter table, the trainer's gender bit, script facts or profile class ids (Task 9) |
| Starter lines | `rom/extract/trainers.py:32-36` (`RIVAL_LINES`, `PLAYER_FOR_RIVAL`, `RIVAL_GENDER` by "may" / "brendan") | `find_starter_mon` + evolutions; gender bit (Task 9) |
| HM badges | `story.py:25` `HM_BADGE`, used at `graph.py:115, 132`, `extract/world_graph.py:30`, `extract/reach.py:5, 33, 53`, `exec/travel.py:22, 188, 594`, `nuzlocke/lookups.py:23, 235, 864` | the moves' own checks in the ROM, else the base reference marked as such (Task 16) |
| Flag numbers | `rom/extract/scan.py:33-35` (badge, system), `exec/navigator.py:31` `TRAINER_FLAGS_START` (used at `executor.py:520, 543, 624`, `travel.py:216`, `lookups.py:499`), `scan.py:32` `FLAG_HIDDEN_ITEMS_START` (marked PRIOR) | `profile.mechanics.flag_bases` and `badge_flags`, checked against the ROM (Tasks 4, 16); the hidden-item base stays a marked prior (Not planned) |
| Candy exp | `nuzlocke/candies.py:7` | the ROM's table or a measured profile value (Task 11) |
| Battle English text | `battle/screen.py:42`, `battle/actor.py:57, 60, 71, 76, 125, 226, 986, 1183, 1192, 1223, 1461-1475`, `battle/hits.py:35, 39, 62`, `battle/switch.py:26`, `run/recorder.py:520, 1148-1153`, `exec/grind.py:390`, the comment-marked Seaglass refusal `actor.py:72` | `battle_text.json` templates, literals as fallback (Task 20) |
| Battle phrase tables | `battle/field.py` `PHRASES`, `battle/condition_phrases.py` (about 100, each with its `rom` fragment) | checked against the ROM at extraction; unconfirmed → worse case (Tasks 12, 21) |
| Field English text | `exec/mart.py:40` (`THATLL_RE`), `exec/field.py:27` (`HEAL_PROMPT`), `exec/items.py:19-23, 504, 902`, `exec/fishing.py:15-18`, `exec/save.py:19`, `exec/hatch.py:42` ("oh?") | Not planned (below) |
| Engine constants | `battle/mechanics.py:21-45` (`MOVE_EFFECT` ids), `battle/hits.py:51`, `battle/screen.py:19, 73`, `battle/seats.py:16-18`, `battle/state.py:15`, `exec/field.py:24`, `exec/executor.py:47`, `battle/choose_party.py:27`, `world/behaviors.py` (all), `world/graph.py:727, 933`, `rom/extract/scan.py:42-46`, `triggers.py:41`, `flags.py:24-25`, `battle/condition_discovery.py` priors, `rom/data/*.json` | stay, tagged with the engine version and checked by doctor (Task 22, ruling 7) |
| Onboarding anchors | `rom/tables.py:670-680` ("POKé BALL", "GREAT BALL"), `rom/discover/battle.py:573`, `rom/extract/maps.py:110` ("LITTLEROOT TOWN"), `rom/extract/__init__.py:50` and `encounters.py:57-213` ("Route 101", Zigzagoon, Wurmple), `rom/extract/items.py:83-90, 194, 452, 477` (item names as anchors), `exec/fishing.py:15` and `story.py:27` (rod names), `exec/items.py:509, 851` ("Rare Candy", "Exp. Share") | Not planned (below) |
| ROM id table | `rom/identify.py:8` | stays: it maps a SHA-1 to its folder, no behaviour |
| No species, map or variable numbers | none found in logic (grep for `species ==`, `map_group ==`, `0x40xx` literals) | — |

## Not planned, why
- **Dive** (no dive edges; Seafloor Cavern has no exit edge; the underwater areas read the last segment): a dive edge needs the dive / emerge connection pairs, the surface-to-floor region mapping and the Dive field-move gate; the areas read late, which errs the safe way (D-200 3). What would be needed: `graph.py` edges for `dive`/`emerge` connections (the code drops them at `build_graph_from_sources`), a `dive` gate in `GateView`, and a live check on Route 124.
- **Bike use** (a `bike` gate exists, the tools ride no bike): riding needs the bike's mode, its gear (Mach vs Acro) and the slope and rail physics in the planner; the gate names the way honestly. Needed: a bike state read (`gPlayerAvatar` flags), a `bike` argument the player gives, physics for slopes and rails.
- **The first boat's variable chain as a reach solver** (D-199 alternatives): with the live variables read (Task 15) the walk tools judge the ride now; a story pass that solves which variable values each segment implies is a solver over scripts, too large and too uncertain; the areas read late with a conflict note (safe).
- **The trade-vs-loan rule:** no log carries an in-game trade and the OT id measured equal to the player's only for catches and gifts (record live report); an OT id cannot tell a loan's lent Pokémon (another trainer's) from a traded one either. Task 1 question 9 and Task 27 record whether a trade exists and its OT id; the rule waits for that evidence (round 4 ruling).
- **Unspawned objects (audit r1 #20; items 161, 165, 190):** done in round 3: the cause was measured (the game spawns objects near the camera only: `t33` dumps) and `room_objects` lists every template with `live: false`.
- **Field English text** (mart, nurse, save, fishing, hatch, learn words in `exec/`): each site fails safe (the tool stops) and is backed by a RAM check where one exists; field strings are not in one table, so each needs its own finder. Revisit when a second ROM rewords one.
- **Onboarding anchors** (English names used to find tables): they fail loudly at onboarding on a ROM that lacks them, never wrong silently; moving them to `BPEE_vanilla.json` changes no behaviour on this ROM.
- **Stale narrow windows read as prompts** (round 2 ruling, "prompt from the menu's own running state"): a false prompt only stops the tool; the running state needs a menu-task read (`gTasks`) the profile lacks. Revisit with a measured case that costs more than a stop.
- **A perish count lost on a server restart** (round 3 deferred): the battle log restores it; it is lost only when the battle log is gone too, and no harm was seen.
- **Look tools stale after a cheat** (round 3 live fault 17): cheat-only; real runs never cheat.
- **Elevation along a slope slide** (live-fix "Not done", a shortcut comment in `graph.py`): a slide ends on its own tile; no case seen.
- **The hidden-item flag base** (`scan.py:32`, marked PRIOR): only used to name hidden items; a wrong base names a hidden item wrongly, never opens a way.
- **`area_info` naming flag setters** (round 4 "Not planned" kept): unchanged reason.
- **Tests replaying real-run events** (D-201): left as they are; new fixtures use made-up data.
- **The re-check report of round 4** (`task-30-live-recheck-report.md`, running while this plan was written): any fault it finds goes to round 5's fix wave, not to a task here.

## Proposed rulings (the controller logs each with the task that builds it)
1. (Task 3) The variables array is found in the ROM's own `GetVarPointer` code and must sit right after the flags array (1.9.3 field order); no live signature is needed, a live read confirms it. Cost if wrong: a wrong offset would make triggers inert that are live; the equality with the flags' end and Task 2's three reads guard it.
2. (Task 15) A step trigger, door, ride or swapped layout whose variable reads otherwise is inert: no stop, no cost, no doubt. Unread keeps today's careful behaviour. Cost: a variable changed by code between the read and the step (rare: scripts change them) gives one stop the tool did not foresee.
3. (Task 17) Rotating gates are planned only with the orientations read live; unread → refused before any press. Cost: a ROM without `sb1.vars` cannot use the gate planner at all.
4. (Task 9) A gym leader is the trainer whose battle script gives a badge; a rival is a trainer name with a variant per starter family; the rival's player gender is the opposite of its gender bit; other bosses by a script fact or by profile class ids. Cost: a hack whose rival has no starter line is not a boss (its cap still comes from the gyms).
5. (Task 16) Field-move badges come from the moves' own checks in the ROM, else from the base reference marked as such; the field-move rule (party knows it, or the HM in the bag and a member that can learn it) is read from the obstacle scripts. Cost: a move whose check lives in C code keeps the reference badge, named.
6. (Tasks 4, 16) Flag bases live in the profile, seeded from the base reference and checked against the ROM in the extraction report. Cost: a hack that moves the trainer flags fails the check loudly instead of silently.
7. (Task 22) Engine-build constants may stay in `pipeline/` only tagged with their engine version; a profile on another version fails in `nuz doctor`. Cost: one profile line per ROM.
8. (Tasks 20, 21) Battle text rules are built from the ROM's string templates; English literals are only the fallback, and a phrase the ROM does not confirm leaves its effect at the worse case. Cost: a template turned into a regex can be wider than the literal; Review Focus 6 bounds it.
9. (Task 11) An Exp. Candy's exp comes from the ROM's table or a measured profile value; with neither, Exp. Candies under a cap are refused (`cap_unknown`). Cost: one refusal per ROM until the table is known.
10. (Task 18) A ride the scripts cannot show (the cable car) comes from `roms/<rom-id>/extra_edges.json`, read from the ROM by hand or learned from a live ride; travel stops at its start like any ride. Cost: one per-ROM file kept by hand.
11. (Task 7) A Match Call is read from its own window as a field message; its window shape is an engine fact. Cost: a hack that redraws the call window is read as a stop with no text, as today.
12. (Task 10) A wiki line written in another run says "(from run X)". Cost: a few more characters per note.
13. (Task 28) `choose_party` runs on real runs after one live PASS (D-155's maturity gate lifted). Cost: a partner screen other than the one checked may still surprise.
14. (Task 23) The bench and the field compare by personality and species. Cost: none known.
15. (Task 6) `nuz dev warp` returns only once the map load has settled (240 frames at most). Cost: up to 4 seconds per warp.
16. (Task 29) A battle yes/no is open exactly when the current battle script instruction is one of the ROM's four prompt commands and its state byte reads 1; the opcodes and addresses come from the ROM's command table and handlers; text stays the fallback (and the rule for the forfeit box). Cost: a hack that adds its own prompt command is read by text, as today.
