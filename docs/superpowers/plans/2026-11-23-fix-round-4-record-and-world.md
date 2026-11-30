# Fix Round 4: The Run Record and the World Data: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task (one Opus implementer per task, a task review after each). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the event log says who was caught, named, given, lent, fought and killed, by whom, in the slot numbers the tools use, and says "unknown" where it does not know. The world graph and the walk tools know what the ROM already says: which objects never move, which tiles run a script, who sets each story flag, which doors open behind a prompt, where wild Pokémon live (sand and ash too) and what each building is called.

**Architecture:** the record changes sit in the engine, the ledger and the recorder (`pipeline/nuzlocke/engine.py`, `ledger.py`, `pipeline/run/recorder.py`), plus one file each for grind, the field learn, the hit log, the cast and check-log. The world changes are new facts read at extraction (`pipeline/rom/extract/`, `pipeline/world/graph.py`, two new extracted files `flag_setters.json` and `triggers.json`, one new profile table `rom_tables.tile_attributes`) and their use in the planner and the travel code (`pipeline/exec/navigator.py`, `executor.py`, `travel.py`, `field.py`, `pc.py`). No new store, no new dependency, no tool gains an argument.

**Tech Stack:** Python 3.12, `uv run pytest`, `nuz extract` (reads the ROM file only).

**Spec:** `docs/superpowers/specs/2026-11-22-fix-round-design.md` (round 4). Evidence: `docs/audits/2026-11-22/` report 1 (findings 5, 7, 9, 10, 11, 15, 16, 19), 2 (4, 13, 18), 5 (2, 3, 5, 6, 7, 11, 12), 6 (4, 13, 15, 17); the round 2 live report `.superpowers/sdd/2026-11-22-fix-round-2-walking-menus-packets/task-24-live-report.md` ("Tool faults met" 5, 7, 10, 11, 12, 13, 14, 24); the round 1 live report `.superpowers/sdd/2026-11-22-fix-round-1-preview-safety/task-13-live-report.md` (fault 15); the round 3 live report `.superpowers/sdd/2026-11-22-fix-round-3-tools-stay-tools/task-33-live-report.md` (the `recap` name collision); `.superpowers/sdd/round-4-inputs.md`. Decisions D-177, D-181, D-182, D-186, D-189, D-193 to D-196. Read your task's finding before you start. Line numbers below were checked against `3c082bd`.

## Global Constraints
- **Tools stay tools:** no task picks a route, a Center, a move or a lead. A fact read from the ROM is shown or used to plan; a choice stays an argument the tool already has.
- **ROM independence:** nothing specific to Seaglass or any hack in `pipeline/`. A tile, flag, object or trigger rule is read from the ROM's own structures (map events, object templates, decoded scripts, the tile attribute table), never from a map name, a coordinate or a species. Per-ROM facts go under `roms/<rom-id>/` (`profile.json`, `extracted/`, `hack_features.yaml`).
- **The log is true:** unknown is written as unknown (a key in the event's `unknown` list or a null), an event is never invented, and every reader (ledger fold, cast, check-log, recap, `state.json`) still reads the old logs of `roms/seaglass-3.0-b9f4d332/runs/` without a crash. A changed event shape keeps its old keys or a reader tells the two shapes apart (each task names its readers).
- **No blind presses.** No implementer task presses a button, starts the emulator or the MCP server. Tasks 2 and 30 are the controller's, on a test run (story `pipeline-tests`). Test cheats only there (D-181, D-182).
- **Tracked data:** `roms/seaglass-3.0-b9f4d332/extracted/*.json`, `extraction_report.md` and `profile.json` are tracked, so a task that regenerates them commits them (new files in `extracted/` too). `roms/*/rom/`, saves, states, `runs/*/` of the tides and live-check runs and `wiki/wiki/areas/` are not tracked and are never added. Never commit a `.gba`, `.sav` or `.ss*`.
- **Text budgets:** tool docstrings at most 25,000 characters in all (24,987 now), `instructions()` at most 12,000 with a rules file (11,988 now). No code task edits `pipeline/mcp_server.py` or `pipeline/guide.py`: each reports its new result keys and refusals with one sentence each, and Task 29 writes them into `help` topic details (`guide.TOPICS[...]["details"]`), never into a docstring.
- Find code with `codegraph explore "<names>"` first. Before changing a function, grep every caller (each task names them).
- Every task: failing test first, then the fix, then `uv run pytest` for the files named, then the full suite (about 2,850 tests, green), then commit on branch `live-fixes` ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never push, never merge.
- A ruling you make on the way goes to your report. The controller writes it to `docs/decision-log.md` (next free: D-197) in the commit of that task. The proposed rulings of this plan are listed at its end; the controller logs each one with the task that builds it.

## Who can work at the same time
Groups touch disjoint files. Tasks inside one group share files and run in order, by one writer.
- **M (measurements):** Task 1 (an implementer, ROM file only, writes a report and no code) and Task 2 (the controller, on the test run). Both start at once. Task 13 waits for Task 2; Tasks 24 and 25 wait for Task 1; Task 19 reads Task 1's answer on the prompt doors.
- **R (record core):** Tasks 3 to 7, in order. `pipeline/nuzlocke/engine.py`, `pipeline/nuzlocke/ledger.py`, `pipeline/run/recorder.py`, `pipeline/state/slots.py`, `pipeline/battle/preview.py` (Task 6 only), `pipeline/battle/actor.py` (Task 6 only), tests `test_nuzlocke_engine.py`, `test_naming.py`, `test_rules_wiring.py`, `test_run_recorder.py`, `test_slot_names.py`, `test_preview.py` (Task 6), `test_actor_items.py` (Task 6). Starts at once.
- **L (one file each):** Task 8 (`pipeline/exec/grind.py`, `tests/test_grind.py`), Task 9 (`pipeline/exec/items.py`, `tests/test_field_learn_move.py`), Task 10 (`pipeline/battle/hits.py`, `hits_doubles.py`, `tests/test_hits.py`, `tests/test_hits_doubles.py`), Task 12 (`pipeline/dev.py`, `pipeline/cli.py`, `tests/test_dev.py`) and Task 13 (`pipeline/rom/extract/trainers.py`, `pipeline/rom/extract/story.py` if the team copy needs it, `pipeline/battle/condition_discovery.py`, their tests) start at once (13 after Task 2). Task 11 (`pipeline/run/cast.py`, `check_log.py`, `recap.py`, `tests/test_cast.py`, `test_check_log.py`, `test_recap.py`) starts when Task 6 is done.
- **W (walking and world):** Tasks 14 to 26, in order, one writer: `pipeline/exec/navigator.py`, `executor.py`, `travel.py`, `field.py`, `pc.py`, `pipeline/world/graph.py`, `world.py`, `behaviors.py`, `grid.py`, `reach.py`, `place_names.py`, `pipeline/rom/extract/` (new `flags.py`, `triggers.py`, `tiles.py`; `__init__.py`, `places.py`), and their tests (`test_navigator.py`, `test_executor.py`, `test_travel.py`, `test_field.py`, `test_pc.py`, `test_world_graph.py`, `test_world.py`, `test_grid.py`, `test_reach.py`, `test_place_names.py`, `test_places.py`, `test_trainer_sight.py`, new `test_extract_flags.py`, `test_extract_triggers.py`, `test_extract_tiles.py`). Starts at once. Task 24 waits for Task 27 (it imports the shared name normaliser). Task 26 (re-extraction) waits for Task 13 as well.
- **K (knowledge):** Tasks 27 and 28, in order. `pipeline/names.py` (new), `pipeline/nuzlocke/lookups.py`, `pipeline/state/reader.py`, `pipeline/rom/discover/m1.py`, `pipeline/rom/profiles/BPEE_vanilla.json`, tests `test_lookups.py`, `test_reader.py`, `test_discover.py`. Starts at once.
- **D (texts):** Task 29, the only writer of `pipeline/mcp_server.py`, `pipeline/guide.py`, `tests/test_mcp_tools.py`, `tests/test_guide.py`. Starts when R, L, W and K are done.
- Task 30 runs last.

**Dev cheats:** one new, `nuz dev remove-item` (Task 12: the sandstorm check needs a party without the Go-Goggles on a test run that has them). Every other check is reached with `warp`, `set-flag`, `set-badges`, `set-party-mon`, `add-party-mon`, `give-item`, `set-money`, `heal-party` (checked against `pipeline/dev.py` and `pipeline/cli.py:337`). No variable cheat: the profile has no `sb1.vars` symbol, so the one check that would need it (Wally's loan, Task 5) is covered by a unit test built from the real tides-04 events (see "Not planned").

## Review Focus
Inputs no single task's main test covers, most likely first. Each has its test in the task named.
1. **Old logs.** Events without `slots_from`, `battle_info`, `usable`, `temporary_party`, `trainer_basis`, and catches with `nickname: null`: the ledger fold, `build_cast`, `check_log` and `recap` read the tides-04 log (untracked, present locally) without a crash and give the same counts as before for what did not change. Test in Task 7 (folds a copy of 200 tides-04 lines kept as a fixture) and Task 11.
2. **A still object a script moves** (an NPC with no hide flag that `applymovement` walks away, or one standing on a warp tile): the graph must not wall a way the game opens. Test in Task 14.
3. **A grind call that played several battles:** each battle's events in order, a death inside it with its `cause_event`, and no `battle_start` invented for a battle the log already opened. Test in Task 8.
4. **A step trigger whose variable is not a temporary one** (a scene already done, so the trigger is inert now): it is never a wall in the planner, only a cost. Test in Task 18.
5. **A profile without `tile_attributes`** (an older profile, or a ROM where the finder failed): every encounter check falls back to the hand list and says so, and the encounter-at-risk stop does not open for a tile it cannot judge. Test in Task 22.
6. **A gift that arrives in the box and is later withdrawn:** it is one gift, never a second one when it shows up in the party. Test in Task 4.

---

## Group M: measurements

### Task 1: ROM survey for the extraction tasks (no game; an implementer reads the ROM file)

**Files:**
- Create: `.superpowers/sdd/2026-11-23-fix-round-4-record-and-world/task-1-rom-survey.md` (the answers, git-ignored; a scratch script may live in the scratchpad, never in `pipeline/`)

**Method:** read `roms/seaglass-3.0-b9f4d332/rom/*.gba` with `RomImage`, `decode_map_header`, `pipeline.rom.extract.script.walk` and `load_cmds`, and the extracted JSON. No code in `pipeline/` changes. Each answer cites the map, event index, script address and the decoded commands.

**Questions (each answer picks a branch in a later task):**
1. **Boats and Fiery Path (Task 25, audit r6 #17, items 130, 218).** Which graph edge would carry the player from Route 104 (Mr. Briney's cottage) to Dewford Town (maps of area `dewford-town`: 0.11, 3.0 to 3.5)? Is there a `warp`-family command in a script `script_warps` does not reach (a branch after `special`, `multichoice`, a `call` into a script it does not walk), or does the boat move the player with a dynamic warp / `setdynamicwarp` it misses? For Fiery Path (24.14): which edge on the cheapest way from Mauville City (0.2) is closed before segment 5 in the free and story passes of `apply_reach`, and does the game close it at 1 badge? Answer with "A: the walker misses the command at <addr>" or "B: the path is closed by <edge> because <reason>".
2. **Prompt doors (Task 19, audit r1 #11, items 264, 265).** Petalburg Gym's inner doors: bg event or object? Is the script a yes/no (`msgbox` of the yes/no type or `yesnobox`) then a `warp`-family command, with no `checkitem` / `checkflag` before the warp? Or a `setmetatile` plus `applymovement`?
3. **Obstacle cluster (Task 19, r1 #15, item 250).** Route 111 near Mirage Tower: the extracted gate edge whose `at` is (19,102): which cells form its cluster, which hold the Rock Smash object (expected (19,100)) and a flagged object ((19,101))?
4. **Signs (Task 24, r6 #15, items 108, 118, 131, 160).** Is there a sign bg event (kind 0 to 4) within 3 tiles of the street-side door of Devon Corporation (Rustboro), Stern's Shipyard (Slateport) and Mr. Briney's Cottage (Route 104)? Its first `msgbox` text, decoded.
5. **Step triggers (Tasks 17, 18; r1 #7; items 179, 193, 197, 210, 217, 220, 225).** Route 111's coord events: x, y, elevation, var, value; does the script `checkitem` the Go-Goggles; does it ever `setvar` its own var or `setflag`? Mauville Gym's switch triggers: `setmetatile` present? Meteor Falls 1F (24.0) (14,18): var 0x40BF, value 0, which flag it sets (819 expected). Route 111 (17,37) (item 225): is there a coord event on or next to it?
6. **Flag setters (Task 16, r1 #9, r6 #4, items 162, 178, 187, 217, 277).** Flags 882, 837, 804, 819, 969: every `setflag` or `removeobject` that sets each (map, event kind, tile, local id, `checkitem` / `checkflag` before it), and for 969 the object whose hide flag it is.
7. **Solid objects (Tasks 14, 15; r1 #5; items 159, 177, 207, 209, 221, 249, 287).** The movement type of: Route 113's object at (7,6) (Sophie), Fallarbor Center (5.4) local id 4 (the NPC on (10,2)), the item ball of item 287. Are they in the still set of Task 14? Is any of them moved by a script of its own map (`applymovement` or `setobjectxy` with its local id)?
8. **Tile attributes (Task 22, r2 #4, items 125, 136, 180, 201, 213).** At `0x086994FC`: the bytes for behaviours 0x00 to the first byte above 7. Is there a literal-pool word `0x086994FC` in the ROM? How many 4-aligned offsets in the ROM satisfy the content test of Task 22?
9. **Items with no cause found from code:** 181 (`plan_path` on Route 117 from (47,5) to (52,1) with no objects: a path, or none; the elevation and collision of the fence tiles), 212 (Route 113's buried trainers: their `trainer_type` and `trainer_range`).

- [ ] **Step 1:** Answer each question in the report, with evidence. Where the answer is "not found", say what was searched.
- [ ] **Step 2:** No commit: `.superpowers/sdd/` is git-ignored (its own `.gitignore`), like every task report. The controller copies any answer that changes a later task's branch into that task's brief, and logs a decision for each per-ROM finding that changes behaviour.

---

### Task 2: Live measurement: a trainer Pokémon's nature and ability, the player's gender byte (controller, test run)

Not an implementer task. Test run `run-live-checks-3` (story `pipeline-tests`). The report names the commit under test (D-188 method).

**Questions:**
1. **Nature (Task 13; round 3 note "the five-nature worst case can go").** In three real trainer battles (Brawly in the Dewford Gym, Norman in the Petalburg Gym, one route trainer), read each foe's personality from `gEnemyParty` (+0, u32) before turn 1. Is `personality % 25` the same in a second battle against the same trainer (a rematch, or the same battle after reloading the test run's in-game save) and equal to the TrainerMon nature field in `extracted/trainers.json`'s source bytes (`trainers.py` `M_TAIL`, the nature/gender/shiny byte; 0 reads as Hardy)? Answer A: fixed per party slot and equal to the field. B: it varies between battles.
2. **Ability (item 268, the null abilities).** For the same foes, read the battler's ability from `gBattleMons` (the ability offset the battle state reader uses). Is it the species' first ability, a slot picked by `personality & 1`, or another rule? Answer with the rule, or "no rule fits".
3. **Gender byte (Task 28).** With the test run's player (its gender seen on the trainer card), read `SaveBlock2 + 8` (u8). Expected 0 for a boy, 1 for a girl.

**Cheats:** `warp` into each gym, `set-badges`, `set-party-mon` to bring the party to the levels the gyms ask. Nothing inside a battle is cheated.

- [ ] Write the answers to `.superpowers/sdd/2026-11-23-fix-round-4-record-and-world/task-2-live-report.md` and log a decision (D-197 onward) for the answer of question 1.

---

## Group R: the record core

### Task 3: A catch named in the PC reaches the log (audit r5 #2; items 113, 128, 168, 185, 199, 216, 229, 258, 272 log side; 121 cast side)

**Files:**
- Modify: `pipeline/nuzlocke/engine.py` (`after`, the dead `catch` branch at lines 561 to 564; `_on_battle_end` line 1168, the `put("catch", ...)` at line 1195), `pipeline/nuzlocke/ledger.py` (`summary`, line 150), `pipeline/run/recorder.py` (new `_repair_names`, called from `around` after the engine's `after`)
- Test: `tests/test_naming.py`, `tests/test_rules_wiring.py`, `tests/test_run_recorder.py`

**Interfaces:**
- The `nickname_missing` rule_note for a catch is written in `_on_battle_end`, right after `put("catch", ...)`, when `name` is None and `rules.nicknames_required`. The branch in the `events` loop (lines 561 to 564) is deleted. `tests/test_naming.py:363` passes a `catch` inside `events`, which production never does: rewrite it to go through `_on_battle_end`.
- `RunLedger.summary()["dead"]` names a member with no nickname by its species id as `"species <id>"`, never a raw personality. `summary()` gains nothing else.
- `Recorder._repair_names(self, after, ids) -> None`: when `engine.ledger.unnamed` is not empty, after a `nickname` call (any status) and after every PC tool call (`PC_TOOLS`), read the boxes with `read_storage(self.client, self.profile, species)` as `_lookup_blocks` does. For each unnamed key found in a box whose nickname is not its species name (casefolded): emit `nickname {personality, species, name, where: "box", box, box_slot, source: "rules"}` (box and slot from the read, counted from 0, with `slots_from: 0`, see Task 7). An unreadable PC changes nothing.
- Readers of `nickname`: `ledger.apply` (clears `unnamed`, adds to `nicknames`), `cast.fold_cast`, `check_log` (personality), `recap`. The new `source` and `where: "box"` keys are extra; old events have neither.

- [ ] **Step 1: Failing tests:** a catch event written by `_on_battle_end` with no name → one `rule_note nickname_missing` with that personality, and `ledger.unnamed` holds it. A recorder fake whose PC read has that personality in box 0 slot 3 named "Squall" → after a `pc_deposit` call a `nickname` event `{name: "Squall", where: "box", box: 0, box_slot: 3, source: "rules"}` and `ledger.unnamed` empty. A dead member with no nickname → `summary()["dead"] == ["species 258"]`.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(log): a catch named in the PC gets its nickname event; the missing-name note fires for real catches`

---

### Task 4: A gift received into the PC is logged, and a gift whose area is used is unusable (audit r5 #5, D-177; item 273 gift part)

**Files:**
- Modify: `pipeline/nuzlocke/engine.py` (`after`: the gift scan at the `_on_gifts` call; `_on_gifts` line 1206; `check` for `pc_withdraw`, `unbench`, `choose_party` and `battle_turn` switch, beside the dead-Pokémon checks at lines 264 to 300 and `_dead_slot` line 402), `pipeline/nuzlocke/ledger.py` (`apply`, new `unusable`)
- Test: `tests/test_nuzlocke_engine.py`, `tests/test_rules_wiring.py`

**Interfaces:**
- A `nickname` event in this call's `events` whose personality the ledger does not own (no `via`) and that is not in the party after the call is a gift received into the box: `gift {area_id, area_key, species, family, personality, nickname, level, counts, why, where: "box"}`. `level` is the nickname event's level when it carries one, else null with `unknown: ["level"]`. It is judged as `_on_gifts` judges a party gift (same `counts` / `why`).
- Every `gift` with `why == "area already used"` carries `usable: false` (D-177). Other gifts carry no `usable` key (old logs read as usable).
- `RunLedger.unusable: set[int]` (mon keys), filled by `gift` events with `usable` False.
- Refusals, `rule_blocked: <name> arrived after <area>'s encounter was used: it is kept but never fielded (D-177)`: `pc_withdraw` and `unbench` of that Pokémon (by the box read the engine already does for the dead), `choose_party` with it in `slots`, a `battle_turn` switch to it. An unusable gift that lands in the party gets one `rule_note {note: "unusable_in_party", personality, species, why}` whose `why` says to deposit it.
- A gift already owned (its personality in `party_mons` with `via`) is never written again, wherever it shows up later (Review Focus 6).
- Readers of `gift`: `ledger.apply` (`_owned`, `areas_used` only when `counts`), `cast.fold_cast` (`_status` gives "party" for a gift: Task 11 reads `where: "box"` as "benched"), `recap`.

- [ ] **Step 1: Failing tests:** a call whose events hold `nickname {personality: 77, species: 351, name: "Doldrums"}`, the party full and without 77, on a map whose area is already used → one `gift` with `where: "box"`, `counts: false`, `usable: false`; `ledger.unusable == {key}`; `families_caught` holds Castform's family. Then `check("pc_withdraw", ...)` for that box slot → starts with `rule_blocked`. A later call with 77 in the party → no second `gift`. A gift on an unused area → no `usable` key.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(rules): a gift sent to the PC is logged, and a gift on a used area is kept but never fielded (D-177)`

---

### Task 5: A scripted loan is a temporary party, not a gift (audit r5 #6)

**Files:**
- Modify: `pipeline/nuzlocke/engine.py` (`after`, before `_on_gifts`), `pipeline/nuzlocke/ledger.py` (`apply`, new `temporary`)
- Test: `tests/test_nuzlocke_engine.py`

**Interfaces:**
- In `after`, when an owned party member of `before` (its key in `party_mons` with `via`) is missing from `after`, the tool is not in `PC_TOOLS`, no `death` was written in this call and no member fainted: the unowned members of `after` are a temporary party. Write `rule_note {note: "temporary_party", added: [{personality, species, level}], removed: [{personality, species}]}` and no `gift`.
- `RunLedger.temporary: set[int]`, filled by that note; `_on_gifts` skips these keys in every later call. When the owned members come back the set stays (a loan is never a gift later).
- Fixture: the tides-04 events e000585 to e000595 (Wally's scene: e000587 `party_change` added Zigzagoon and removed Bowline; e000594 the party is back), copied into the test as dicts.

- [ ] **Step 1: Failing test:** the engine fed with that scene's before and after states → a `temporary_party` note, no `gift`, `areas_used` without petalburg-city. The next call with the lent Zigzagoon still in the party → no `gift`. A plain gift (nobody removed) → `gift` as today.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(rules): a party swapped by a script is a loan, not a gift, and spends no area`

---

### Task 6: Trainer battles are named, and each battle starts the per-battle state afresh (audit r5 #3; round 3 Task 8 deferred minors)

**Files:**
- Modify: `pipeline/battle/preview.py` (factor `match_trainers` out of `trainer_items`, line 1566), `pipeline/run/recorder.py` (`_battle_kind` line 416, `_ensure_battle` around line 983, `_derive` line 693), `pipeline/nuzlocke/ledger.py` (`apply`: `battle_info`, new `battle_starts`), `pipeline/battle/actor.py` (`_check_new_battle`, line 1519)
- Test: `tests/test_run_recorder.py`, `tests/test_preview.py`, `tests/test_actor_items.py`, `tests/test_nuzlocke_engine.py` (ledger)

**Interfaces:**
- `match_trainers(enemy_party, trainers: list[dict]) -> list[dict]`: the trainers whose party matches species and level per slot (the test `trainer_items` already does). `trainer_items` calls it; its output is unchanged.
- `battle_start` of a trainer battle: when `match_trainers` gives exactly one trainer, `trainer: "<class_name> <name>"` (as `trainer_items` writes names, e.g. "Leader Brawly"), `trainer_id: <id>`, `trainer_basis: "party"`. Else, when the start call's text has "would like to battle", the text name and `trainer_basis: "text"`. Else no `trainer` key (as today).
- When a later `battle_turn` text in the same open trainer battle has "X would like to battle" and the open battle has no trainer: one event `battle_info {battle_start: <event id>, trainer: "X", trainer_basis: "text"}`. The recorder sets `_battle_data["trainer"]`; the ledger sets `_trainer` and `last_battle["trainer"]`.
- `RunLedger.battle_starts: int`, one per `battle_start` of any kind.
- `BattleActor._check_new_battle` keys the per-battle reset on `ledger.battle_starts` (was `len(ledger.trainer_battles)`): a battle logged with a kind other than "trainer", or closed late, still resets `_items_used`.
- Readers of `battle_start.trainer`: `ledger.apply` (line 70), `rules.segment_index` through `trainer_battles` (`_beat` matches the name: test "Leader Winona" passes `_beat` for the Winona boss), `cast.fold_cast` (first battle line), `recorder._shot_data` and `battle_item` events, `engine._cause`, `recap`, `check_log`. New event type `battle_info`: `ledger.apply`, `recorder`, Task 11's `cast` and `check_log`.

- [ ] **Step 1: Failing tests:** an enemy party Makuhita Lv 16, Meditite Lv 16 that matches one trainer (Leader Brawly) → `battle_start.trainer == "Leader Brawly"`, `trainer_basis == "party"`. Two matching trainers and a start text with no intro, then a turn with "TRAINER MAY would like to battle!" → one `battle_info` naming "TRAINER MAY", and `ledger.last_battle["trainer"] == "TRAINER MAY"`. `segment_index` past the last badge moves on a won battle named "Leader Winona". The actor: a battle_start of kind None after one with items used → `_items_used == []` at the next preview.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(log): trainer battles are named from the matched party or the intro text; the per-battle state resets on every new battle`

---

### Task 7: The log counts slots from 0, as the tools do (round 2 live fault 11)

**Files:**
- Modify: `pipeline/state/slots.py` (new `LOG_FROM_ONE`, `to_zero`), `pipeline/run/recorder.py` (`around` line 480, `_derive`'s event copies at lines 724 to 738 and the MOVE_EVENTS path)
- Test: `tests/test_slot_names.py`, `tests/test_run_recorder.py`

**Interfaces:**
- `LOG_FROM_ONE: dict[str, tuple[str, ...]]`: tool -> index keys its args and events count from 1 inside (the field and PC tools: `party_order`, `give_item`, `take_item`, `use_item`, `pc_deposit`, `pc_withdraw`, `pc_move`, `bury`, `bench`, `unbench`, `choose_party`, `nickname`, and `learn_move` for the field learn's `slot`). Build it by grepping every producer of `slot`, `slot_a`, `slot_b`, `slots`, `party_slot`, `box`, `box_slot`, `from_box`, `from_slot`, `to_box`, `from`, `to` in `pipeline/exec/` and `pipeline/battle/choose_party.py`; a producer that already counts from 0 (the battle tools, the battle learn) is left out. List them in the report.
- `to_zero(d: dict, keys) -> dict`: a copy with those keys lowered by 1 (lists too) and `slots_from: 0` added. `mcp_server._down` keeps working for the player's copy (it runs after the recorder and is unchanged).
- The recorder writes `goal_start.args`, `goal_end.args`, `decision` args and every event it emits from these tools' results (`item_event`, `item_events`, `pc_event`, `nickname_event`, `party_event`, `party_reorder`'s `from` / `to`, and `new_events` with a `slot` key, e.g. `tm_taught`, field `move_learned`, field `evolution`, `level_up`) through `to_zero`. The engine still receives the args as they are (it counts from 1 for these tools).
- Old events have no `slots_from` and count from 1. Readers in `pipeline/` of these keys: none (grep: `cast`, `check_log`, `recap`, `ledger` read no slot key). The comic writer reads `slots_from`.
- Review Focus 1: fold a fixture of 200 tides-04 lines (copied into `tests/fixtures/tides04_head.jsonl`) through `RunLedger.from_events`, `build_cast` and `check_log` before and after: same output.

- [ ] **Step 1: Failing tests:** `take_item` with the player's slot 0 (inside 1) → `goal_start.args.slot == 0`, the `item_taken` event `slot == 0` and `slots_from == 0` (the run-live-checks-3 events e001724 to e001727 logged 1). `pc_deposit` → `pc_deposit.box`, `slot`, `party_slot` all from 0. A `battle_turn` switch event is unchanged. The fixture fold is unchanged.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(log): slots and boxes in the log count from 0 like the tools, marked slots_from`

---

## Group L: one file each

### Task 8: `grind` hands back the events of every battle it played (audit r5 #7; items 271 log side, 301)

**Files:**
- Modify: `pipeline/exec/grind.py` (`grind` line 196: `finish`; `_grind_battle` line 280)
- Test: `tests/test_grind.py`

**Interfaces:**
- `grind`'s result `new_events` is the concatenation, in order, of the `new_events` of every `battle_turn` call it made (all battles, the stopping one included), and of `find_encounter`'s when it carries any. Nothing else changes in the result (`RESULT_KEYS` already lists `new_events`).
- The recorder already turns `new_events` into `ko`, `faint`, `hits` (inside `turn`), `battle_end` and closes each battle with `_ensure_battle(force=True)`. Test at the grind level with a fake executor, and once end to end with the recorder fake of `tests/test_run_recorder.py` (read-only use of that file's helpers; no edit to it): two won battles then a third in which the lead faints → three `battle_end` events (two won), a `faint` with its `hit`, and the engine's `death` with `cause_event` pointing at that `faint` (Review Focus 3: no second `battle_start` for a battle the log already opened).

- [ ] **Step 1: Failing tests:** as above. Today `new_events` is empty and the death has `cause_event: null` (tides-04 e009231).
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(grind): hand back every battle's events so the log keeps its hits, faints and deaths`

---

### Task 9: The field learn's record: a cancelled TM, and evolutions by name (round 2 live fault 12; `items.py` from/to ids)

**Files:**
- Modify: `pipeline/exec/items.py` (`field_learn_move` line 522, its skip path; the evolution events at lines 550 and 745)
- Test: `tests/test_field_learn_move.py`

**Interfaces:**
- `learn_move(None)` on a field learn question writes `move_skipped {move, slot, personality, item?}` (the `item` when a TM / HM was being taught, as `tm_taught` carries it), the same type the battle learn writes (`battle/learn.py:198`).
- The field `evolution` events write `from` and `to` as species names and `to_species` as the id, as D-189 rules for battle evolutions (today ids in `from` / `to`).
- Readers: the recorder MOVE_EVENTS path (`to_species` used when present), `cast.fold_cast` (`from` / `to` in the line, `to_species` for the species), `check_log` (`move_skipped` is not in `PERSONALITY_TYPES`: unchanged).

- [ ] **Step 1: Failing tests:** TM39 taught to a member with four moves, `learn_move(None)` → one `move_skipped` with `move: "Rock Tomb"` and `item: "TM39"` (live: none). A field evolution of Combusken → `{from: "Combusken", to: "Blaziken", to_species: 257}`.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(log): a cancelled field learn is logged, and field evolutions name their species`

---

### Task 10: The hit log: Leech Seed's heal, binding damage, self moves (round 2 live faults 5, 13, 14)

**Files:**
- Modify: `pipeline/battle/hits.py` (`_sentence` line 207, the sap branch near line 237, `_residual` line 264, `_begin` line 319), `pipeline/battle/hits_doubles.py` where the same sentence is handled
- Test: `tests/test_hits.py`, `tests/test_hits_doubles.py`

**Interfaces:**
- **Sap:** "X's health is sapped by Leech Seed!" writes two records: the sap on X (`side` of X, `source: "other"`, `damage` known, no `damage` in `unknown`) and a heal on the seeder's seat `{source: "leech_seed", damage: -n, heal: true}` with n the same HP (the game heals the seeder by what it drained, capped at the seeder's missing HP; when the seeder's HP is read, the cap is applied; else `unknown: ["heal_cap"]`). The seeder's next record (berry, hit) then starts from its HP after the heal.
- **Binding:** "X is hurt by <move>!" for a binding move (Sand Tomb, Wrap, Bind, Fire Spin, Whirlpool, Clamp, Infestation, Magma Storm, Snap Trap, Thunder Cage: the moves whose effect is `EFFECT_BIND` in the extracted move table, not a name list) → `side` the other side of X, `move` the move, `source: "move"`, attacker the foe battler that used it when the tracker saw it; else `attacker: null, unknown: ["attacker"]`.
- **Self move:** a move whose target is the user (the move table's target `MOVE_TARGET_USER`; Bulk Up, Swords Dance) never opens a hit record on the other side. It writes nothing, or a stat note if the hit log has one.
- Readers: `recorder._shot_data`, the `turn.hits` list, `engine._cause` (`hit.source`), `check_log` (`hit_above_preview`, `moment_unattributed`). `source: "leech_seed"` is new; `check_log` treats a heal (`damage < 0`) as no hit.

- [ ] **Step 1: Failing tests:** the run-live-checks-3 turn texts (e000665 Oran Berry then sap: the berry record `damage == -10`, a heal record `-6` on our Poochyena); Sand Tomb residual on our Poochyena from a foe that used Sand Tomb → `side == "foe"`, `move == "Sand Tomb"`; Makuhita's Bulk Up → no record with `target` our Pokémon. The same three in a doubles feed.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(hits): Leech Seed heals its seeder on record, binding damage names its side and move, self moves hit no one`

---

### Task 11: The cast and check-log (audit r5 #11, #12; round 2 live fault 24; round 3 live: the recap name collision) (waits for Task 6)

**Files:**
- Modify: `pipeline/run/cast.py` (`fold_cast`: the death line at 153, the evolution branch at 138, `_status` at 32, new `battle_info` and `rule_note temporary_party` handling; new `cause_text`), `pipeline/run/recap.py` (`_death` line 19 calls `cause_text`; the dead set at line 68 by mon key), `pipeline/run/check_log.py` (new gap kinds)
- Test: `tests/test_cast.py`, `tests/test_recap.py`, `tests/test_check_log.py`

**Interfaces:**
- `cause_text(cause: dict, hit: dict | None = None) -> str` in `cast.py`: "Foe Altaria's Dragon Breath (Leader Winona)", "its own Double-Edge", "hurt itself in its confusion", "a wild Masquerain's Bubble Beam", "cause unknown". `recap._death` uses it (its output for the existing recap tests stays the same words).
- The cast's death moment line: `"Died: " + cause_text(...)`, never a dict.
- Evolution: when the member's `nickname` equals (casefolded) the `from` species name, the cast sets it to the `to` name (the game renames a Pokémon that has no nickname). A gift's `where: "box"` (Task 4) sets `status: "benched"`.
- `battle_info` (Task 6) fills the trainer of the `first_battle` moment written for that `battle_start` id.
- A death of a member whose status is "party" sets "dead"; a later `pc_deposit` with `why: "bury"` keeps "dead" (live: buried Torchic and Poochyena stayed "party"). Find the event that left them "party" in `roms/seaglass-3.0-b9f4d332/runs/run-live-checks-3/events.jsonl` (e000032, e000036 and their deaths and burials) and copy those lines as the fixture.
- `recap`'s dead set is built from death events by mon key (personality, species), never by nickname (round 3 live: an `add-party-mon` copy named "Poochyena" made the living lead read dead).
- `check_log` gap kinds: `missing_nickname` (a cast member caught or given, with no nickname at the end of the log, under `nicknames_required`), `missing_trainer` (a trainer `battle_start` with no `trainer` and no `battle_info` before its `battle_end`), `death_without_cause` (`cause_event` null). The detail names the member, the battle or the death.

- [ ] **Step 1: Failing tests:** a death with cause `{battle: trainer, trainer: "Leader Winona", attacker: {species: "Altaria"}, move: "Dragon Breath"}` → moment line "Died: Foe Altaria's Dragon Breath (Leader Winona)". An unnamed Torchic (nickname "TORCHIC") evolving → nickname "Combusken" and `check_log` on the run-live-checks-3 fixture has no `cast_out_of_step`. `recap` with a living "Poochyena" and a dead copy of the same name → only the copy is dead. `check_log` on a log with one unnamed catch, one nameless trainer battle and one death with `cause_event: null` → exactly the three new gaps.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(cast): death lines in words, evolutions rename the unnamed, burials stay dead; check-log finds missing names, trainers and causes`

---

### Task 12: `nuz dev remove-item` (a cheat the checks need)

**Files:**
- Modify: `pipeline/dev.py` (new `remove_item` beside `give_item`, line 71), `pipeline/cli.py` (the `dev` parser, line 337)
- Test: `tests/test_dev.py`

**Interfaces:**
- `remove_item(client, profile, items, name, qty=None) -> dict`: removes `qty` (all when None) of the item from its pocket, compacting nothing (the slot becomes id 0, qty 0 when emptied), verified by a read-back like `give_item`. Refused outside a test run (`require_test_run`) and in a battle (`_outside_battle`). Logged with `log_cheat`. `nuz dev remove-item <name> [--qty n]`.

- [ ] **Step 1: Failing tests:** a fake bag with Go-Goggles x1 → removed, the slot reads 0 / 0; qty 2 of 5 Potions → 3 left; an item not in the bag → `DevError`; in a battle → `DevError`.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(dev): remove-item for test runs`

---

### Task 13: Battle data owed: the trainer Pokémon's nature, and the condition priors (round 3 notes; waits for Task 2)

**Files:**
- Modify: `pipeline/rom/extract/trainers.py` (the party decode, `M_TAIL` line 23), `pipeline/rom/extract/story.py` (only if the boss team copy drops the new key), `pipeline/battle/condition_discovery.py` (`STATUS3_PRIORS` line 33, `FIELD_PRIORS` line 42)
- Test: `tests/test_extract_trainers.py`, `tests/test_discover_battle.py` (or the test that reads the priors)

**Interfaces:**
- **If Task 2 answered A:** each party mon in `trainers.json` gains `nature: "<Name>"` decoded from the TrainerMon nature field (the bit layout Task 2 confirmed), and `bosses.json` teams carry it. `matchup.boss_matchup` already uses `t["nature"]` when present (`matchup.py:183`), so its five-nature worst case drops by itself. If Task 2's ability question found a rule, `ability` is filled the same way with `ability_basis: "rule"`; else unchanged.
- **If B:** no extractor change; Task 2's decision entry says why the worst case stays, and this task does only the priors.
- **Priors:** every bit in `STATUS3_PRIORS` and `FIELD_PRIORS` is copied from pokeemerald-expansion `include/constants/battle.h` at tag `expansion/1.9.3` (fetch the file; cite the line in a comment). The round 3 note: Fairy Lock is `1 << 11` in `gFieldStatuses`, `1 << 31` of `gStatuses3` is Sky Drop, not Laser Focus. Keys whose value changes are listed in the report; a key the profile already verified (`gStatuses3` leech_seed) is not touched.

- [ ] **Step 1: Failing tests:** (A) a party mon whose nature byte reads 3 (Adamant in the game's order) → `nature == "Adamant"` (with the byte position Task 2 gives). Priors: `FIELD_PRIORS["fairy_lock"] == 1 << 11` and `"laser_focus"` maps to the header's bit.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(data): trainer Pokémon natures from the ROM; condition priors from the engine's headers`

---

## Group W: walking and the world data

### Task 14: Objects that never move are solid (audit r1 #5; items 142, 159, 177, 207, 209, 221, 249, 287)

**Files:**
- Modify: `pipeline/exec/navigator.py` (new `STILL_TYPES`, `plan_path` line 121: `npcs` at line 136, costs at 196 and 208), `pipeline/world/graph.py` (`_gate_cells` line 150), `pipeline/exec/executor.py` (`walk_to` line 654, before the first plan)
- Test: `tests/test_navigator.py`, `tests/test_world_graph.py`, `tests/test_executor.py`

**Interfaces:**
- `STILL_TYPES: frozenset[int]` = MOVEMENT_TYPE_NONE (0), MOVEMENT_TYPE_LOOK_AROUND (1) and every key of `_FACINGS` (face-fixed, turners, in-place walkers), from expansion 1.9.3 `include/constants/event_object_movement.h` (cite it). Any other type is a wanderer or unknown and keeps `NPC_COST`.
- `plan_path`: a live object (not a follower) whose template (`world.map.objects` by `local_id`) has a movement type in `STILL_TYPES` is impassable, at its live position (a trainer that walked up stays where it stopped until the map reloads). A live object with no template keeps `NPC_COST`.
- `walk_to`: when the goal tile holds such an object, `failed/occupied` before any press, hint "object local id N stands on (x,y)", key `occupied: {local_id, at}`.
- Graph `_gate_cells`: an object with no hide flag and a still movement type is a solid cell (left out of every region, no gate), unless a script on its own map moves it (`applymovement` / `setobjectxy` / `setobjectxyperm` naming its local id; walk the map's object, coord, bg and map scripts as `script_warps` does): then it stays open floor as today (Review Focus 2). An item ball (its script in `_item_ball_scripts`) with a flag becomes the gate `item_ball:<flag>` instead of `flag_clear:<flag>`; graph notes count both kinds.
- Readers of gate strings: `travel.GateView.check` (add `item_ball:<n>`: open when flag n is set, else "an item ball at (x,y) of map g.n is in the way: pick it up with interact"), `world/reach.py` (`startswith("flag_clear")` for the free pass: `item_ball:` counts as open in both passes, as a ball can always be picked up), `lookups` (no reader of gate strings: grep).
- Callers of `plan_path` (all keep their arguments): `executor.py:101, 113, 766, 789`, `field.py:229, 237, 468`, `travel.py:539, 584, 668`.

- [ ] **Step 1: Failing tests:** a corridor one tile wide with a live object of movement type 8 (face down) on it and a 30-step way round → the path goes round; with type 2 (wander) → through, as today. Goal on that tile → `occupied`, no press. Graph: the same map with no flag on the object → two regions; the object moved by an `applymovement` in its map's script → one region. An item ball with flag 1039 → a gate `item_ball:1039`; `GateView.check` closed with the "pick it up" reason until flag 1039 is set.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(walk): objects that never move are walls in the planner and the world graph`

---

### Task 15: A PC whose only front tile is taken (round 2 live fault 10)

**Files:**
- Modify: `pipeline/exec/field.py` (`_nurse_spot` line 450), `pipeline/exec/pc.py` (`_reach_pc` line 368, the `no_access_to_pc` branch at line 409)
- Test: `tests/test_pc.py`, `tests/test_field.py`

**Interfaces:**
- `_nurse_spot(world, s, nurse) -> tuple | None` gains `held: list[dict]` through a second return path: it returns `(None, held)` when every front tile is unreachable because an object stands on it (`held` = `[{local_id, at, still: bool}]`). Callers: `heal_at_center` (`field.py`) and `_reach_pc` (`pc.py`); both unpack the new shape.
- `_reach_pc`: a held front tile by a wanderer (not still): wait up to 300 frames with no press (the executor's frame wait), re-read, plan once more. A still object, or a wanderer still there after the wait: `failed/pc_blocked`, nothing more pressed, hint "object local id 4 stands on (10,2), the only tile in front of this PC; another Center's PC: travel_to('<town> pokemon center'), then call again", key `blocked_by: {local_id, at}`. The PC tools take no new argument.
- `heal_at_center`'s nurse: the same `pc_blocked`-style reason named `nurse_blocked`.

- [ ] **Step 1: Failing tests:** the Fallarbor Center fixture with a still object on (10,2) → `pc_blocked` before any walk press, `blocked_by.at == [10, 2]`. A wanderer that leaves after 100 frames → the deposit goes on. A wanderer that stays → `pc_blocked` after one wait and no press.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(pc): a PC whose only front tile is taken says who stands there instead of bumping`

---

### Task 16: Who sets each story flag (audit r1 #9, r6 #4; items 162, 178, 187, 217, 277)

**Files:**
- Create: `pipeline/rom/extract/flags.py` (`step_flag_setters`)
- Modify: `pipeline/world/graph.py` (factor `event_scripts` out of `script_warps`, line 551), `pipeline/rom/extract/__init__.py` (register the step: deps `["maps", "scripts"]`), `pipeline/exec/travel.py` (`Nav.load` line 118, `GateView.check` line 61, `_gate_view` line 335)
- Test: create `tests/test_extract_flags.py`; modify `tests/test_travel.py`, `tests/test_world_graph.py`

**Interfaces:**
- `event_scripts(rom, profile, maps) -> Iterator[dict]`: `{map: "g.n", source: "object"|"coord"|"bg"|"map_script", at: [x, y] | None, local_id: int | None, elevation: int | None, var: int | None, value: int | None, script: int}` for every script `script_warps` walks today. `script_warps` uses it (its output unchanged: test by comparing the Seaglass edge count, 176 script_warp edges).
- `extracted/flag_setters.json`: `{"setters": {"<flag>": [{map, source, at, local_id, script: "0x...", how: "setflag"|"removeobject", needs: {items: [ids], flags: [ids], var: [var, value] | null}}]}, "hide_flag_of": {"<flag>": [{map, local_id, at}]}}`. `removeobject <id>` sets the hide flag of object `<id>` on the script's map (the engine's `RemoveObjectEventByLocalIdAndMap` sets it). `needs` are the `checkitem` / `checkflag` the script runs before that command, and the coord event's var and value. Trainer flags (`trainerbattle`) are left out.
- `GateView.check` for a closed `flag_clear:<n>`: the reason names the object (`hide_flag_of`) and the setters, for example "the object at 9.0 (5,5) (local id 1) blocks this way until flag 882 is set; flag 882 is set by talking to object 1 at 9.0 (5,5)" or "by stepping on (14,18) of 24.0 while var 0x40BF is 0". At most three setters, then "and N more". No setter found: today's text plus "no script in the ROM sets it (a hidden script or code sets it)". It is a fact, not advice.
- Readers: `travel_to`'s `closed` list and `no_path` hint, `heal_at_center` and the PC tools pass the hint through.

- [ ] **Step 1: Failing tests:** a fixture map whose object script runs `checkitem 20` then `setflag 882` → `setters["882"] == [{source: "object", local_id: 1, how: "setflag", needs: {items: [20], flags: [], var: null}, ...}]`; a coord event with var 0x40BF value 0 that sets flag 819 → `needs.var == [0x40BF, 0]`; a `removeobject 3` → flag of object 3 in `setters` with `how: "removeobject"` and in `hide_flag_of`. `GateView.check` on `flag_clear:882` → the reason contains "talking to object 1 at 9.0 (5,5)".
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(extract): who sets each story flag, named when a gate is closed`

---

### Task 17: Step triggers are extracted and sorted (audit r1 #7, extraction part)

**Files:**
- Create: `pipeline/rom/extract/triggers.py` (`step_triggers`)
- Modify: `pipeline/rom/extract/__init__.py` (register: deps `["maps", "scripts"]`), `pipeline/world/graph.py` (`_gate_cells`: item gates for repeating triggers)
- Test: create `tests/test_extract_triggers.py`; modify `tests/test_world_graph.py`

**Interfaces:**
- Coord events read with `x@0, y@2, elevation@4, var@6, value@8, script@12` (`scan.py:26` keeps only x, y, script: add `CO_ELEV, CO_VAR, CO_VALUE` there, used by `event_scripts` from Task 16).
- `extracted/triggers.json`: `{"g.n": [{at: [x, y], elevation, var, value, script: "0x...", kind: "scene"|"map_change"|"repeating", item: <id> | null, sets: {flags: [...], vars: [...]}}]}`. Sorting, in this order: `scene` when the script `setvar`s its own var or `setflag`s anything; `map_change` when it runs `setmetatile`; else `repeating`. `item`: the item of a `checkitem` the script runs before its effect (the Go-Goggles case), else null.
- Graph: a `repeating` trigger tile with an `item` becomes a gate cell `item:<id>`; other triggers do not change the regions. `GateView.check` on `item:<id>`: open when the bag holds the item (the Key Items pocket read; unknown bag → closed "the bag is unread"), else "a step trigger at (x,y) turns you back unless you carry <item name>". `world/reach.py`: `item:` gates count as open from the segment the item is obtainable (as HM items are: `_item_sources`).
- Scene triggers are also setters in `flag_setters.json` (Task 16 reads `source: "coord"` with `var` / `value` already).

- [ ] **Step 1: Failing tests:** a coord event whose script `checkitem 266` then `applymovement` the player back and never sets its var → `kind: "repeating"`, `item: 266`, and a gate cell `item:266` on that tile. One that `setvar`s its own var → `scene`. One with `setmetatile` → `map_change`. `GateView.check` on `item:266` with the item in the Key Items pocket → open.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(extract): step triggers with their condition and kind; item-gated push-backs are gates`

---

### Task 18: Step triggers in the live walk (audit r1 #7, planner part; items 179, 193, 197, 210, 220, 225)

**Files:**
- Modify: `pipeline/exec/navigator.py` (`plan_path`: new `TRIGGER_COST`, argument `triggers`), `pipeline/exec/executor.py` (`walk_to`, `step`, `_stop_hint` line 588), `pipeline/exec/travel.py` (`Nav.load` reads `triggers.json`; `_routes` and `_walk` pass the map's triggers)
- Test: `tests/test_navigator.py`, `tests/test_executor.py`, `tests/test_travel.py`

**Interfaces:**
- `TRIGGER_COST = 1000.0` (as `SIGHT_COST`). `plan_path(..., triggers: dict[tuple[int, int], dict] = {})`: a `repeating` tile costs `TRIGGER_COST` unless its `item` is in the bag (the caller passes only the triggers that apply); a `map_change` tile costs `TRIGGER_COST` unless it is the goal; a `scene` tile costs nothing extra. Never a wall: a non-temporary var may already make it inert (Review Focus 4).
- The executor builds the map's triggers from `Nav.triggers["g.n"]` and the bag (Key Items read once per call; unread bag: every `repeating` trigger costs).
- A walk stopped on or next to a trigger tile (`dialogue`, `script_lock`, `repeated_stop`) names it in the hint: "a step trigger at (16,40) runs a script here (it turns you back unless you carry Go-Goggles)" or "a floor switch at (4,12) changes the room's tiles". Result key `trigger: {at, kind, item?}`.
- No var is read (no profile symbol). The result never claims a trigger fired; it says the tile has one.

- [ ] **Step 1: Failing tests:** Route 111 fixture with a repeating trigger (item 266) on the short way and a way round of 12 more steps → the path goes round without the item, straight with it. A `map_change` tile on the short way to (8,9) → avoided; as the goal → walked onto. A walk stopped by dialogue at (16,40) → hint names the trigger and `trigger.kind == "repeating"`.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(walk): the planner avoids step triggers it cannot pass and names them when a walk stops there`

---

### Task 19: Prompt doors and the obstacle's own cell (audit r1 #11, #15; items 250, 264, 265)

**Files:**
- Modify: `pipeline/world/graph.py` (`script_warps` line 551: `prompt_door`; `build_graph_from_sources` line 316: `obstacle` on field-move gate edges), `pipeline/exec/travel.py` (`GateView.check`, `_do_edge` line 605, `_obstacle_dir` line 692)
- Test: `tests/test_world_graph.py`, `tests/test_travel.py`

**Interfaces:**
- A script warp record whose `source` is `bg`, whose script shows a yes/no (`yesnobox`, or `msgbox` with the yes/no type) before the warp command and runs no `checkitem` / `checkflag` before it, gets `prompt_door: true`. Its graph edge is `{kind: "script_warp", gate: "prompt_door", at, ...}` (other script warps keep `gate: "story"`). If Task 1 found the Petalburg doors to be another shape, the test uses the fixture and Task 30 records what the ROM has.
- `GateView.check`: `gate == "prompt_door"` is open (checked before the `script_warp` closed rule). `world/reach.py` treats it as open in every pass (its gate is not "story").
- `_do_edge` for `prompt_door`: walk to the reachable tile next to `at` that faces it, `interact(face)`; only a `choice_prompt` result is answered, with `choose(0)`; then the map must change (else `failed/door_did_not_open`, hint with the text seen). Any other prompt: `interrupted/unexpected_prompt`, as `_field_move` does.
- Field-move gate edges (cut, rock_smash, strength) carry `obstacle: [x, y]`: the cell of the edge's cluster that holds the object with that gate, nearest to `at`. `_obstacle_dir` uses `obstacle` when present: walk to a reachable neighbour of it and face it. Without the key (an old graph), today's search around `at`.
- Readers of graph edges: `travel` (new keys used), `reach.py`, `place_names.derive` (reads `kind`, `from`, `to`, `at`: `script_warp` edges are ignored there).

- [ ] **Step 1: Failing tests:** a bg sign script `msgbox "Go through?" yesno; goto_if_eq ... ; warp 8 1 ...` → `prompt_door: true`, the edge's gate `prompt_door`, `GateView.check` open; the same with `checkflag` first → `story`. `_do_edge` on a prompt door with a fake that shows a yes/no → presses `choose(0)` and reports the map change. A cluster with the rock at (19,100) and a flagged object at (19,101), `at` (19,102) → `obstacle == [19, 100]` and `_obstacle_dir` faces (19,100) from a neighbour.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(travel): doors behind a yes/no are walked through; field moves face the obstacle's own tile`

---

### Task 20: `travel_to` starts on the live grid when a script changed the room (audit r1 #10; items 179 heal part, 193, 265)

**Files:**
- Modify: `pipeline/exec/travel.py` (`travel_to` line 371: the `not_on_graph` branch at line 446 and the `no_path` branch at line 461)
- Test: `tests/test_travel.py`

**Interfaces:**
- On `not_on_graph`, or on `no_path` from the player's own node, before failing: for each warp of the current map whose graph node has a plan to the goal (`nav.plan`), nearest first, the first one `plan_path` reaches on the live grid is walked to (`walk_to` with the call's `fight_trainers`, `confirm`, `detour_limit`), and the loop goes on from there. The leg is listed with `kind: "live_grid"`. None reachable: today's failure, with `tried_warps: [[x, y], ...]` (at most 4).
- Callers: `heal_at_center`, `buy`, `sell`, the PC tools (they read `status` / `reason` only).

- [ ] **Step 1: Failing test:** a gym fixture whose ROM grid puts the player in a region with no route out while the live grid (a barrier opened by `setmetatile`) reaches the exit warp → `done`, `legs[0].kind == "live_grid"`. No warp reachable → `no_path` with `tried_warps`.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(travel): a room changed by a script is left by the live grid before the graph takes over`

---

### Task 21: Arrivals: holes, geysers and the next map's trainers (audit r1 #16; items 238, 239, 240; round 3 Task 21 deferred minor)

**Files:**
- Modify: `pipeline/exec/executor.py` (`_stop_hint` line 588; `walk_to` and `step` line 897 when the next tile is off the map), `pipeline/exec/travel.py` (`_do_edge` before a `warp`, `script_warp` or `connection` leg; reuse `_arrival` line 561, `_template_objs` line 286, `_watchers`)
- Test: `tests/test_executor.py`, `tests/test_trainer_sight.py`, `tests/test_travel.py`

**Interfaces:**
- `_stop_hint` with `prev` on another map: "the map changed to g.n (<name>); the walk stopped at (x,y)" in place of "on its way to <goal>" (item 240).
- Before a warp or connection leg in `travel_to`, and before the step off the map edge in `walk_to` and `step`: the destination map's template trainers (`_template_objs` with the live flags, `_watchers` on that map's world) that are unbeaten and see the arrival tile or one of its four neighbours stop the walk with `interrupted/trainer_ahead` before the step, `arrival: {map, at}` and the trainers, unless `fight_trainers=True`. The neighbours cover a landing one tile past the warp (a geyser) without a hack fact; the result says "at or next to the arrival tile".
- Callers of `_stop_hint`: `walk_to`, `step`. Of `_do_edge`: `travel_to` only.

- [ ] **Step 1: Failing tests:** a warp whose destination tile is seen by an unbeaten trainer → stop before the warp press, `arrival.map` set; the same with `fight_trainers=True` → the warp is taken. A trainer that sees only the tile next to the arrival → stop. A `step` off a map edge into a seen tile → stop with nothing pressed. `_stop_hint` after a warp with dialogue → "the map changed to".
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(travel): trainers watching an arrival stop the walk before the warp or the map edge`

---

### Task 22: Encounter tiles from the ROM's own table (audit r2 #4; round 1 fault 15, round 2 fault 7; items 125, 136, 180, 201, 213)

**Files:**
- Create: `pipeline/rom/extract/tiles.py` (`find_tile_attributes`)
- Modify: `pipeline/rom/extract/__init__.py` (`_finders`, and the report list at line 150), `pipeline/world/world.py` (`World.tile_attrs`, `World.encounter_kind`, `WorldCache.get`), `pipeline/world/behaviors.py` (`encounter_kind`, line 141 `is_tall_grass` kept for the fallback), `pipeline/exec/field.py` (`LAND_ENCOUNTER` / `WATER_ENCOUNTER` lines 20 and 21, `find_encounter` line 61, `_pace_pair` line 203), `pipeline/exec/executor.py` (`ENCOUNTER_TILES` line 43, uses at lines 424, 812, 816, 969), `pipeline/exec/navigator.py` (the grass cost at lines 198 and 214), `pipeline/exec/travel.py` (`_grass_tiles` line 581), `pipeline/world/grid.py` (line 35)
- Test: create `tests/test_extract_tiles.py`; modify `tests/test_field.py`, `tests/test_executor.py`, `tests/test_navigator.py`, `tests/test_grid.py`

**Interfaces:**
- `find_tile_attributes(rom) -> dict | None`: `{addr, count, encounter: [behaviour ids with bit 0], surfable: [ids with bit 1], basis}`. Content test at each 4-aligned offset: every byte up to `count` is at most 7, the behaviours of `behaviors._SURFABLE` (waterfall excluded) have bit 1, `MB_TALL_GRASS` and `MB_LONG_GRASS` have bit 0, `MB_NORMAL` is 0; `count` runs to the first byte above 7, at most 256. Kept only when exactly one candidate also has a literal-pool word pointing at it (`ROM_BASE + addr` as a u32 in the ROM). Else None. `TILE_FLAG_HAS_ENCOUNTERS = 1`, `TILE_FLAG_SURFABLE = 2` are expansion 1.9.3 engine facts (cite `include/metatile_behavior.h` or `src/metatile_behavior.c`). Expected on Seaglass: `addr == 0x086994FC` and `encounter` holds 0x06, 0x24, 0x25 (Task 1 question 8).
- Registered in `_finders()` as `"tile_attributes"`; written to `profile.rom_tables["tile_attributes"]` by `run_extract` (as `object_item_native` is). Not found: the extraction reports it and fails like the other finders (every pokeemerald-based ROM has the table).
- `behaviors.encounter_kind(attrs: dict | None, mb: int) -> "land" | "water" | None`: land = bit 0 and not bit 1, water = bit 0 and bit 1. `attrs` None: the hand lists of today (land: tall grass, long grass, cave, indoor encounter; water: surfable but waterfall), and callers say `tiles_basis: "hand list"` where they report tiles (Review Focus 5).
- `World.tile_attrs` set by `WorldCache.get` from the profile; `World.encounter_kind(x, y)`.
- Use sites: `find_encounter` and `_pace_pair` (land / water by kind), the executor's encounter-at-risk checks (lines 424, 812, 969: a tile is at risk when its kind is the method's), the avoid-grass cost in `plan_path` (land encounter tiles, so ash and sand count: the walk's "grass avoided" is then true), `_grass_tiles`, the grid's `"` cell. `no_encounter_tiles`' hint says "no land encounter tiles (by the ROM's tile table)".
- `mcp_server.get_state`'s `tall_grass` list (line 380) is Task 29's.

- [ ] **Step 1: Failing tests:** a synthetic ROM with a table at 0x1000 and a literal 0x08001000 → found, `encounter` includes 0x24; a second identical table without a literal → still one; two with literals → None. On the real ROM (skipped when the `.gba` is absent, as other ROM tests do) → `addr == 0x086994FC`. `find_encounter("land")` on a map of ash grass (0x24) only → paces there (today `no_encounter_tiles`). `walk_to(avoid_grass=True)` prefers a floor way over a desert sand (0x25) way of equal length. No `tile_attributes` → hand list and `tiles_basis` in the result.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(field): wild encounter tiles come from the ROM's tile table (sand and ash included)`

---

### Task 23: The surf bit is confirmed by surfing (audit r2 #18, r1 #19; item 276)

**Files:**
- Modify: `pipeline/exec/travel.py` (`_do_edge`: the `surf` gate after `_field_move`), `pipeline/exec/field.py` (new `_confirm_surf_bit`), `pipeline/exec/executor.py` (`_why_unreachable` line 87)
- Test: `tests/test_travel.py`, `tests/test_field.py`, `tests/test_executor.py`

**Interfaces:**
- After a `done` Surf field move, `_is_surfing(s)` reads True and `layouts.PlayerAvatar.surf_bit_confirmed` is False: `_confirm_surf_bit()` sets it True, writes `PlayerAvatar.evidence.surf_bit` "read set right after the tool's own Surf at <map> (x,y), frame n" and saves the profile with `save_profile`. The leg's result gains `surf_bit_confirmed: true` once. A read of False after a done Surf changes nothing and the leg says `surf_bit_unconfirmed: "read clear while surfing"`.
- `_why_unreachable` for a water target: "the target tile (x,y) is water: travel_to([g, n, x, y]) surfs there when the party can use Surf".
- Proposed ruling (end of plan): a tool may write this one profile fact from its own act.

- [ ] **Step 1: Failing tests:** a fake surf leg with the bit read set and the profile unconfirmed → profile saved with `surf_bit_confirmed: true`; a second surf leg → no save. Read clear → no save, `surf_bit_unconfirmed`. `walk_to` onto water while walking → the hint names `travel_to`.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(field): the surfing bit is confirmed the first time the tools surf`

---

### Task 24: Buildings named from their signs, and town buildings on a bad target (audit r6 #15; items 108, 118, 131, 160; waits for Tasks 1 and 27)

**Files:**
- Modify: `pipeline/rom/extract/places.py` (`find_places` line 81: new `signs`), `pipeline/world/place_names.py` (`derive` line 22), `pipeline/exec/travel.py` (`_norm` line 46 becomes `names.norm_words`; `_resolve_name` line 245: the error lists the town's buildings)
- Test: `tests/test_places.py`, `tests/test_place_names.py`, `tests/test_travel.py`

**Interfaces:**
- `places.json` gains `signs: [{map, at: [x, y], text}]`: every bg event of kind 0 to 4 whose script's first `msgbox` / `message` text decodes, `text` its first line (up to the first line break), trimmed.
- `derive`: a building whose door (the street-side warp tile `door(k)`) has a sign within 3 tiles on the street map takes the sign's first line, title-cased as the game writes it in the text, as its name: "Rustboro City: Devon Corp." with `basis: "sign at x,y"`. Kind names (Gym, Pokémon Center, Mart) come first as today; a sign never renames them. Two signs: the nearer.
- `_resolve_name`'s unknown-place error gains `buildings: [names]` of the town the query names (any word of the query that is a town name), at most 10.
- If Task 1 found no sign by the three buildings, the derive change stays (general) and Task 30 says those three are still unnamed.

- [ ] **Step 1: Failing tests:** a fixture town with a door at (26,19) and a sign at (27,20) reading "DEVON CORP.\nRUSTBORO" → map named "Rustboro City: Devon Corp." `travel_to("Devon Corp")` resolves it. `travel_to("Rustboro Bakery")` → `bad_target` with `buildings` listing the town's named buildings.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(places): buildings named from the sign at their door, and listed on a bad target`

---

### Task 25: Area access for boats and gated ways (audit r6 #17; items 130, 218; waits for Task 1)

**Files:**
- Modify: per Task 1's answer to question 1. **A** (the walker misses the boat's warp): `pipeline/world/graph.py` (`script_warps`: walk the missed branch kind) so the boat becomes a `script_warp` edge with its `checks`. **B** (a graph edge closes a way the game opens): the module that builds that edge (`graph.py` or `world/reach.py`). Both: `pipeline/world/reach.py` (`_gates` line 142 and `_conflict` line 152: the gates named are only those on the cheapest path that is not already open at the area's segment).
- Test: `tests/test_world_graph.py`, `tests/test_reach.py`

**Interfaces:**
- A script warp whose `checks.flags` are all set by events reachable at segment s (`flag_setters.json`, Task 16) counts as open from segment s in the free pass (the audit's rule), so a boat ride that needs only a story flag gives its area that segment with basis `reach`.
- `segment_conflict.why` and `area_info`'s `opens` name only the gates on the cheapest path still closed at the area's segment.
- The exact fix inside A or B is the one Task 1 names; the test reproduces Task 1's case in a small fixture graph.

- [ ] **Step 1: Failing tests:** a fixture: start → port (segment 0) → script warp with `checks.flags: [F]`, F set by an object reachable at segment 1 → island area `first_segment_reach == 1`, basis `reach`. A path with a Strength gate and a free path of equal segment → no Strength in `segment_conflict`. Task 1's case reproduced.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(reach): boats that need a story flag open their area, and only gates still closed are named`

---

### Task 26: Re-extract the ROM's data and check it (waits for Tasks 13, 14, 16, 17, 19, 22, 24, 25)

**Files:**
- Regenerate: `roms/seaglass-3.0-b9f4d332/extracted/` (all steps: `uv run nuz extract seaglass-3.0-b9f4d332`), `profile.json` (`rom_tables.tile_attributes`)
- Test: `tests/test_rom_audit_fixes.py` (or a new `tests/test_extracted_seaglass.py`, skipped when the extracted files are absent)

**What changes in the data:** `world_graph.json` (solid objects, item-ball gates, item gates, prompt doors, obstacle cells), `script_events.json` (unchanged shape), new `flag_setters.json` and `triggers.json`, `areas.json` (`by_map` for every header variant: round 3 note; reach segments), `species.json` (`hidden_ability`: the extractor change exists, the file is stale), `trainers.json` and `bosses.json` (`nature` if Task 2 said A), `places.json` (`signs`).

**Checks (each a test over the extracted files):**
- Route 113 has two land regions joined only through row 10 (audit r1 #5's check), and the tile (7,6) is in no region.
- `flag_setters.json` names Dock's script for 882 and the (14,18) coord event of 24.0 for 819; 969 is in `hide_flag_of`.
- `triggers.json` has Route 111's sandstorm tiles as `repeating` with the Go-Goggles' item id, and the Mauville Gym switches as `map_change`.
- Every species entry has `hidden_ability` (a key, null allowed); every area has `by_map` with each of its maps that has a wild table.
- `profile.json` `rom_tables.tile_attributes.addr == "0x086994FC"`.
- `extraction_report.md` has no new failed check (diff it against the old one and list the new lines in the report).

- [ ] **Step 1:** Write the checks (they fail on the stale data).
- [ ] **Step 2:** Run the extraction; run the checks (PASS); full suite (PASS).
- [ ] **Step 3:** Commit the regenerated tracked files and the checks: `data(seaglass): re-extract with solid objects, flag setters, triggers, prompt doors, tile table, hidden abilities`

---

## Group K: knowledge

### Task 27: Names keep ♂ and ♀, and a boss is found in a wiki line in any case (audit r6 #13, item 138; D-194 4, round 3 Task 28 minor)

**Files:**
- Create: `pipeline/names.py` (`norm_words`)
- Modify: `pipeline/nuzlocke/lookups.py` (`_norm` line 128, `_names_boss` line 427)
- Test: `tests/test_lookups.py`

**Interfaces:**
- `norm_words(s) -> str`: NFKD, "♂" → " m", "♀" → " f", "é" → "e", lower case, runs of other characters to one space, stripped ("Nidoran♂" → "nidoran m"). `lookups._norm(s) = norm_words(s).replace(" ", "")`. Task 24 makes `travel._norm` this function.
- `_names_boss(b, text)`: the name matches on word boundaries in any case. Exception, for a name that is also an English function word (`FUNCTION_WORDS = ("may", "will", "can", "might", "must", "shall")`, English, not a hack fact): only in capitals ("MAY"), or capitalised not at the start of a sentence (the line's start or after `.`, `!`, `?`), or by the `[topic]` id as today. Proposed ruling (end of plan).

- [ ] **Step 1: Failing tests:** `species_info("Nidoran♂")` and `species_info("nidoran m")` give species 32, `"Nidoran♀"` 29. A wiki line "beat norman with Spinda gone" names Norman; "May I suggest a plan" does not name May; "then May used Mudkip" and "MAY's Mudkip" do.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(lookups): the gender signs survive name matching, and wiki lines find a boss in any case`

---

### Task 28: The player's gender drops the other rival's rows (round 3 note; waits for Task 27, same file)

**Files:**
- Modify: `pipeline/rom/discover/m1.py` (`step_saveblock2` line 190), `pipeline/rom/profiles/BPEE_vanilla.json` (`sb2.playerGender`, addr 8, size 1, evidence `pret/pokeemerald include/global.h`), `pipeline/state/reader.py` (`GameState.player_gender`, `read_state` line 150), `pipeline/nuzlocke/lookups.py` (the rival rows: `_area_trainers` line 476 and `boss_info`'s variant handling near line 602)
- Test: `tests/test_discover.py`, `tests/test_reader.py`, `tests/test_lookups.py`

**Interfaces:**
- `step_saveblock2` asks "Is your character a boy or a girl?" after the name and records `sb2.playerGender` when the byte at `SaveBlock2 + 8` is 0 for boy or 1 for girl as answered; a mismatch records nothing.
- `GameState.player_gender: "male" | "female" | None` (None: no symbol or a byte other than 0 or 1).
- `area_info` trainers and `boss_info`: a row whose variant has `player_gender` different from the state's is left out; with the gender unread, both stay with `player_gender` as today. The Seaglass profile gets the symbol in Task 30 (`nuz discover seaglass-3.0-b9f4d332 --only saveblock2` on the test run, Task 2's question 3 confirms the offset).

- [ ] **Step 1: Failing tests:** a reader fake with byte 1 at SaveBlock2 + 8 → `player_gender == "female"`; a rival row with `player_gender: "male"` is dropped from `area_info` for that state and kept with the gender unread. Discovery with the answer "girl" and byte 1 → the symbol is added; byte 0 → not.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(state): the player's gender, so rival rows for the other gender are left out`

---

## Group D: texts

### Task 29: Help details for what this round added (waits for R, L, W, K)

**Files:**
- Modify: `pipeline/guide.py` (`TOPICS[...]["details"]`), `pipeline/mcp_server.py` (`get_state` line 380 only: `tall_grass` from `world.encounter_kind`)
- Test: `tests/test_guide.py`, `tests/test_mcp_tools.py`

**Interfaces:**
- `get_state(detail=True)`'s `tall_grass` lists land encounter tiles by the ROM's table (key name kept; the `walking` topic says so).
- Topic details gain, from the task reports: `occupied`, `pc_blocked` / `nurse_blocked` with `blocked_by`, the flag-setter wording of `closed`, `item_ball:` and `item:` gates, `trigger` in a walk stop, `prompt_door` legs and `door_did_not_open`, `live_grid` legs and `tried_warps`, `arrival` in `trainer_ahead`, `tiles_basis`, `surf_bit_confirmed`, `buildings` in `bad_target`, the D-177 refusal and `unusable_in_party`, `temporary_party`. No docstring changes. No new habit in `HABITS`.
- **Targets:** docstrings at most 25,000 characters (unchanged), `instructions()` at most 12,000 (unchanged).

- [ ] **Step 1: Failing tests:** `test_new_refusals_documented` finds `occupied`, `pc_blocked`, `door_did_not_open` in the details of their tools; the budgets hold.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `docs(tools): help details for the record and world facts of round 4`

---

## Task 30: Test-run checks (controller, with a player agent on a test run)

Not an implementer task. Test run `run-live-checks-3` (story `pipeline-tests`). Each check goes to the real place where the fault happened (D-182). Cheats only bring the test run there (`warp`, `set-flag`, `set-badges`, `set-party-mon`, `add-party-mon`, `give-item`, `remove-item`, `set-money`, `heal-party`). Nothing inside a battle is cheated. The report names the commit under test. First: restart the MCP server or use the `git archive` snapshot method (D-188 4); run `nuz discover seaglass-3.0-b9f4d332 --only saveblock2` (Task 28) and commit the profile change it writes.

**Record (group R, L):**
- [ ] **Catch into the PC (Task 3, items 113 and repeats):** party of six (`add-party-mon`), an unused area (`area_info` says unused), catch, name it at the prompt. Proof: `catch.nickname` set or a `nickname {where: "box", source: "rules"}` after the next PC tool; `state.json` `nuzlocke.dead` has no number.
- [ ] **Gift into the PC (Task 4, D-177):** Weather Institute (Route 119) with a full party, after Route 119's encounter is spent (one wild battle, run); `set-flag` the flags Task 1 / `script_events.json` name for the Castform gift. Proof: `gift {where: "box", usable: false}`; `pc_withdraw` of it is `rule_blocked`.
- [ ] **Trainer names (Task 6):** Brawly (Dewford Gym, `warp`, `set-badges 1`) and Route 113's Sophie and Coby double. Proof: `battle_start.trainer` "Leader Brawly" with `trainer_basis: "party"`; the double names both or logs `battle_info`.
- [ ] **Slots from 0 (Task 7):** `give_item(0, "Potion")`, `pc_deposit`. Proof: `goal_start.args.slot == 0`, events with `slots_from: 0`.
- [ ] **Grind's battles (Task 8, items 271, 301):** Route 119 (used), `grind(move=...)` for 3 battles. Proof: three `battle_end` in the log for that call, `ko` events with hits.
- [ ] **Field TM cancel (Task 9):** `use_item("TM39", <member with four moves>)`, `learn_move(None)`. Proof: `move_skipped` with `item`.
- [ ] **Hit log (Task 10, faults 5, 13, 14):** Route 111 desert, the Sandshrew battle of the round 2 session (`set-party-mon` Leech Seed, Oran Berry, HP 70); a foe Sand Tomb; Brawly's Makuhita Bulk Up. Proof: berry -10 and a seeder heal; Sand Tomb `side: "foe"`; no hit with our Pokémon as Bulk Up's target.
- [ ] **Cast and check-log (Task 11, fault 24):** evolve an unnamed member (`set-party-mon --exp-to-next 1`), bury a dead one. `nuz check-log` on this run: no `cast_out_of_step`; on tides-04 (read only): the counts of `missing_nickname`, `missing_trainer`, `death_without_cause` written in the report.
- [ ] **Nature (Task 13, if A):** `boss_info("Brawly", vs_party=True)`: each foe row has a nature, not "unknown: worst case shown".

**World (group W, K):**
- [ ] **Solid objects (Task 14, items 159, 209, 249):** Route 113, `travel_to` across it with Sophie on (7,6). Proof: the way goes by row 10 with no bump; `walk_to(7,6)` → `occupied`.
- [ ] **PC front tile (Task 15, fault 10):** Fallarbor Center (5.4), `bury` or `pc_deposit` with the NPC on (10,2). Proof: `pc_blocked` naming local id 4, no bump; or, if it is a wanderer, the wait and then the deposit.
- [ ] **Flag setters (Task 16, items 162, 217, 277):** `set-flag 882 off`, `travel_to` past the shipyard gate: `closed` names Dock at 9.0 (5,5). Meteor Falls 819 off: names (14,18) on 24.0 and var 0x40BF. Fortree 969 off: names the Kecleon object.
- [ ] **Step triggers (Tasks 17, 18, items 197, 210, 220, 225):** Route 111 north to south with the Go-Goggles, then `remove-item Go-Goggles` and again. Proof: with them the way crosses the sand; without, the planner goes round or the stop names the trigger and the item. Mauville Gym (item 179): `walk_to(8,9)` does not step on (4,12); `walk_to(4,12)` does.
- [ ] **Prompt doors (Task 19, items 264, 265):** Petalburg Gym with the badges its doors need: `travel_to` an inner room. Proof: a `prompt_door` leg, `choose(0)` pressed only on the yes/no.
- [ ] **Obstacle cell (Task 19, item 250):** Mirage Tower's rock at (19,100) with Rock Smash usable. Proof: the leg faces (19,100); no `no_obstacle_found`.
- [ ] **Live grid (Task 20, items 179, 193):** inside the Mauville Gym after the badge, `heal_at_center()`. Proof: a `live_grid` leg, then the Center.
- [ ] **Arrivals (Task 21, items 239, 240):** Lavaridge Town's geyser or hole leg towards a trainer's sight. Proof: `trainer_ahead` with `arrival` before the warp; the hint after a map change says "the map changed to".
- [ ] **Encounter tiles (Task 22, items 125, 136, 180, 201, 213):** `find_encounter()` on Route 106 sand, the Route 111 desert and Route 113's ash. Proof: each paces and starts a battle; on an unused area `walk_to` over ash stops with `encounter_at_risk`.
- [ ] **Surf (Task 23, item 276):** `travel_to` across Route 119's water. Proof: `surf_bit_confirmed: true` once, then `find_encounter("water")` works; `profile.json` changed (commit it).
- [ ] **Buildings (Task 24, items 118, 131, 160):** `travel_to("Devon Corp")`, `"Stern's Shipyard"`, `"Briney"`. Proof: resolved, or `bad_target` with `buildings` (as Task 1 found the signs).
- [ ] **Area access (Task 25, items 130, 218):** `area_info("dewford-town")` and `area_info("fiery-path")`. Proof: segments as Task 1 expects, no `segment_conflict` naming a gate the walk does not need.
- [ ] **Names and gender (Tasks 27, 28, item 138):** `species_info("Nidoran♂")`; `area_info` on a route with a rival fight: only this player's rival rows.
- [ ] **Items with no cause found from code, in this round's areas:** 143 (Brawly's Arm Thrust KO: log the page order of the KO turn and whether the KO event's effectiveness matches "It's super effective!"); 181 (Route 117 from (47,5): `find_encounter()` does not pick the fenced day-care grass at (52,1), or Task 1's `plan_path` answer explains it); 210 (Route 111 (11,44): the player's elevation read, then `walk_to(11,40)`); 225 (Route 111 (17,37): is it a trigger tile in `triggers.json`; walk onto it and record whether the position moved after "reached").
- [ ] Add a section to `docs/live-run-notes.md` naming the items round 4 closed: 108, 113, 118, 125, 128, 130, 131, 136, 138, 142, 159, 160, 162, 168, 177, 178, 179, 180, 185, 187, 193, 197, 199, 201, 207, 209, 210, 213, 216, 217, 218, 220, 221, 225, 229, 238, 239, 240, 249, 250, 258, 264, 265, 271, 272, 273 (gift part), 276, 277, 287, 301 (those whose check passed), plus the new record faults (loan, trainer names, gift to the PC). In part: 121 (the cast follows evolutions; the actor's name was round 2), 164 ("reachable side": solid objects), 212 (trainers listed since round 2's live session, task-24 report line 92). Add any new fault seen.

## Not planned, why
- **r5 #3 (b)** (the trainer id from RAM, `gTrainerBattleOpponent_A`, through a discovery step): Task 6 names the trainer from the extracted party match, which needs no RAM symbol and is ROM independent; the text is the fallback. Revisit if a hack gives two trainers the same party often (rematches already do; they get the text).
- **The loan's live check (r5 #6):** Wally's scene needs a variable the test run cannot set (no `sb1.vars` symbol, no var cheat). Task 5's test is built from the real tides-04 events e000585 to e000595 (D-182: a fault with no reachable replay is covered by unit tests, and the round's notes say so).
- **r6 #4's `area_info` `opens` naming flag setters:** `area_info`'s `opens` lists a method's requirements (badges, moves, items), not story flags; the flag setters reach the player through `travel_to`'s `closed` (Task 16).
- **Round 2 live faults 1 to 4:** fixed by 381e357 (evolution cancel), 89ee572 (Pokédex page), 9d5c8a0 (a catch sent to the PC logged), 66a0ae2 (`interact` at a door); re-checked live in round 3's Task 33 (PASS for 1 and 4 so far).
- **`.superpowers/sdd/round-4-inputs.md` line "62: Task 14 ... Fix round 4 sent":** the fourth fix iteration of round 2's Task 14 (evolution scenes), not this round; closed by 381e357 and re-checked live in round 3.
- **Round 3 deferred minors outside this round's areas:** grind in a wild double said "danger" without naming the double (fixed by 50820f6, `double_battle` stop); a perish count lost on a server restart without the battle log (a tracker limit; no harm seen); an ice chain one tile too long (an extra stop, never a missed one); the grid's worst case 878 of 880 characters (under its bound); `_bench` / `_field_bench` comparing by personality (a live Shedinja beside Ninjask; no live case, round 5 with the other identity work).
- **The step across a map edge into a trainer's sight (round 3 Task 21 minor):** planned in Task 21.
- **r1 #23** (delete `_grass_tiles`): not in round 4's list; Task 22 makes it count the ROM's encounter tiles, which removes the disagreement the finding describes for sand and ash. Deleting it is lean work for round 5.
- **r5 #13, r1 #21, r1 #24, r6 #5, r6 #6** (hack constants, English strings, HM badges, the trainer flag base, `RIVAL_GENDER` by the names May and Brendan): round 5 (ROM independence). Task 28 keeps reading `RIVAL_GENDER` as it is.
- **161, 165, 190** (objects missing from the live list): round 5 (r1 #20); the byte dump was taken in round 3's Task 33.
- **A var read for step triggers:** no profile symbol for the variables; Task 18 prices triggers instead of walling them, so an inert trigger costs a detour, never a refusal. Revisit when a `sb1.vars` discovery exists.
- **D-177's per-run override in `rules.yaml`:** not asked for; the refusal names the rule so the user can ask for it.

## Proposed rulings (the controller logs each with the task that builds it)
1. (Task 6) A trainer battle is named from the extracted party when exactly one trainer has it, else from the intro text, else left unknown; no RAM trainer id is discovered. Cost if wrong: a rematch whose party equals another trainer's is named only by text, and unknown when the text was missed.
2. (Task 7) The log counts slots and boxes from 0 like the tools from this round on; such events carry `slots_from: 0`, and an event without it counts from 1. Cost: two conventions in one long-lived log; every reader must look at the key.
3. (Task 14) An object whose template movement type is NONE, LOOK_AROUND or one of the face/turn/in-place types is a wall in the planner and a solid cell in the graph; a wanderer keeps a cost; a still object a script of its map moves stays open floor in the graph. Cost: a still NPC moved by a script on another map looks solid until the map reloads; the walk then bumps as today.
4. (Tasks 17, 18) A step trigger is never a wall in the live planner: a push-back or floor switch costs as much as a trainer's sight tile; the graph gates only a push-back whose script checks an item. No variable is read. Cost: an inert trigger makes a needless detour.
5. (Task 4) A gift received into the PC is judged like a party gift, and D-177 is enforced: a gift whose area is used carries `usable: false` and is refused by `pc_withdraw`, `unbench`, `choose_party` and a battle switch; in the party it gets a `rule_note` asking to deposit it. Cost: a story Pokémon the game later requires in battle needs a user override.
6. (Task 5) A party swapped by a script (owned members gone with no PC tool and no death) is a loan: `rule_note temporary_party`, never a gift, and its Pokémon never become gifts later. Cost: a hack that takes a Pokémon and gives another for good would log the new one as a loan, not a gift (it then spends no area).
7. (Task 23) The executor writes `surf_bit_confirmed` to the ROM's profile when it reads the bit set right after its own successful Surf. Cost: a coincidental bit read once would confirm a wrong bit; it is the expansion's own bit, so the risk is low.
8. (Task 27) A boss name matches a wiki line in any case, except a name that is an English function word (may, will, can, might, must, shall), which matches only in capitals, capitalised mid-sentence, or by topic id. Cost: a boss named like another common word ("Rose") can pick up a stray line.
9. (Task 21) Before a warp or a map-edge step, an unbeaten trainer of the destination map that sees the arrival tile or a tile next to it stops the walk. The neighbour ring stands in for any landing offset (a geyser) without a hack fact. Cost: an occasional stop for a trainer that would not have seen the real landing tile.
10. (Task 15) A PC or nurse front tile held by a still object refuses at once with who stands there; one held by a wanderer is waited for once (300 frames, no press). Cost: one wasted wait when a wanderer happens to stand still.
11. (Task 11) The cast renames a member with no nickname when it evolves (its name equals the old species name). Cost: a nickname chosen equal to the species name is renamed in the cast as the game would not; the log keeps the truth.
12. (Task 8) `grind` hands back the events of every battle it played, not only the last. Cost: a longer `new_events` list in the grind result.
