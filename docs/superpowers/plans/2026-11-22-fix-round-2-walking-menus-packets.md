# Fix Round 2: Walking, Menus and Packets: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task (one Opus implementer per task, a task review after each). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** walks stop looping through doors and say honestly why they stopped, the party submenu and the naming screen work in the cases that needed hand presses, the evolution and learn packets name the right Pokémon, no A lands on a screen it was not meant for, and the hit log records what really happened.

**Architecture:** every change sits in code that already owns the behaviour. Walking: `pipeline/exec/executor.py` (`walk_to`, its `after_press` and `arrived`), `navigator.py` (`plan_path`), `travel.py` (`travel_to`, `_cross`). Field screens: `pipeline/state/reader.py` (`read_state`), `exec/dialogue.py`, `exec/menus.py`, `exec/naming.py`, `exec/mart.py`, `exec/pc.py`, `exec/items.py`. Battle: `pipeline/battle/actor.py`, `learn.py`, `screen.py`, `hits.py`, and `pipeline/run/recorder.py` for the log. One new dev cheat in `pipeline/dev.py`. No new module.

**Tech Stack:** Python 3.12, `uv run pytest`.

**Spec:** `docs/superpowers/specs/2026-11-22-fix-round-design.md` (round 2). Evidence: `docs/audits/2026-11-22/1-walking.md` (findings 1 to 4, 6, 12), `2-menus.md` (1, 2, 3, 11, 12, 13, 16, 17), `4-actor.md` (1 to 8, 10, 12, 13), `5-rules-log.md` (1). Read your task's finding before you start. Line numbers in the audit have moved by up to 15 lines since round 1. The code at each place is unchanged.

## Global Constraints
- **Tools stay tools:** no task picks a route, a move, a lead or an answer. A walk stops and says why. A screen is answered only where the player asked for it.
- **ROM independence:** nothing specific to Seaglass or any hack in `pipeline/`. Table lengths, effects and window shapes are read from the ROM, the profile or RAM. Per-ROM facts go under `roms/<rom-id>/`.
- **No blind presses:** never press A or B on a screen not positively identified, and never A on an unknown prompt. No MCP tool loads a save state.
- Find code with `codegraph explore "<names>"` first. Before changing a function, grep every caller (each task names them).
- Every task: failing test first, then the fix, then `uv run pytest` green for the files named, then the full suite, then commit on branch `live-fixes` with trailer `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`. Never push, never merge.
- No implementer task presses a button or starts the game. Tasks 1 and 24 are the controller's, on a test run.
- A ruling you make on the way goes to your report. The controller writes it to `docs/decision-log.md` (next free: D-188) in the commit of that task.

## Who can work at the same time
Groups touch disjoint files. Tasks inside one group share files and run in order, by one writer.
- **C:** Task 0 (`dev.py`, `cli.py`). Runs first, alone. Task 1 (controller) then runs on a test run.
- **W (walking):** Tasks 2 to 6 (`executor.py`, `navigator.py`, `travel.py`, `mcp_server.py` docstrings). Can start at once.
- **D (field text):** Tasks 7, 8, 9 (`dialogue.py`, `reader.py`). Task 9 waits for Task 1.
- **M (menus):** Tasks 10, 11 (`menus.py`, `mart.py`, `pc.py`). Can start at once.
- **N (naming):** Tasks 12, 13 (`naming.py`). Can start at once.
- **B (battle and log):** Tasks 14 to 23 (`actor.py`, `learn.py`, `screen.py`, `hits.py`, `recorder.py`, `items.py`). Task 18 waits for Task 1.
- W, D, M, N and B may run in parallel. Only group W edits `mcp_server.py`. Task 24 runs after all of them.

## Review Focus
Inputs no single task's main test covers, most likely first. Each has its test in the task named.
1. **A goal warp whose destination is dynamic (0x7F) or a door tile with no warp event:** keeps today's `done/reached`. Test in Task 3.
2. **A walk that starts on an arrival doormat and whose goal is a doormat too:** the arrow is pressed only at the goal. Tests in Tasks 2 and 5.
3. **A profile without a verified `battle_text_wait`** (printer unread): today's prompt rule stays. Test in Task 18.
4. **Nicknames that contain each other or a "."** ("SEA" and "SEAGULL", "MR. MIME"): the longest party nickname wins. Test in Task 14.
5. **Doubles:** `FieldHitTracker` gets Tasks 22 and 23 through the shared `_close` and `feed`. Test in Task 22.
6. **A surfer whose goal is an off-map connection tile:** still planned. Test in Task 6.

---

### Task 0: A dev cheat for a full party

Two checks need six party members (Task 24: the nickname with a full party, and `pc_deposit` from a Center door needs a second member). `nuz dev` cannot add a party member today (D-183: warp, set-party-mon, set-flag, set-badges).

**Files:**
- Modify: `pipeline/dev.py`, `pipeline/cli.py` (a `nuz dev add-party-mon` subcommand)
- Test: `tests/test_dev.py`

**Interfaces:**
- Produces: `add_party_mon(client, profile, tables, from_slot: int, *, personality: int | None = None) -> dict` in `dev.py`. It copies party member `from_slot` (0-based) into the first empty slot in the game's own party format: a new personality (random, or the one given, never equal to one in the party or the PC), the substructs decrypted with the old key and re-encrypted in the new personality's order and key, the checksum rewritten, the nickname set to the species name, then `gPlayerPartyCount` raised by one. Same species, level, moves and OT. Returns `{"slot", "copy_of", "personality", "after"}` read back with `decode_party_mon`.
- Refusals, every one before the first write: not a test run (`require_test_run`), in a battle (`_in_battle`), the party already six, `from_slot` empty or failing its checksum, the profile without `gPlayerParty` / `gPlayerPartyCount`. Reuses `_mon_view`, `PARTY_STRIDE` and the substruct helpers `set_party_mon` uses. Logged through `log_cheat` like the others.
- On a test run the rules engine may log the copy as a gift. The result says so in `note`. Checks ignore it.

- [ ] **Step 1: Failing tests** in `tests/test_dev.py`, on its fake client: a party of one gains slot 1, count 2, and the copy decodes with `decode_party_mon` to the same species and level and a different personality. A party of six, a slot past the count, and a battle each raise `DevError` with nothing written (the fake's write log is empty). `nuz dev add-party-mon` outside a `pipeline-tests` run is refused (pattern of `test_cheats_only_in_an_active_pipeline_tests_run`).
- [ ] **Step 2:** `uv run pytest tests/test_dev.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement. No Seaglass value in code.
- [ ] **Step 4:** Full suite. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(dev): add-party-mon copies a member into an empty party slot (test runs only)`

---

### Task 1: Measurement of prompts and stray A presses (controller, on a test run)

Not an implementer task. The design says one test run settles which of two proposed causes holds. Two questions:
- **Q1 (field, items 123, 157, 206, 259, 269, 273, 279):** a false `prompt_open` comes from a stale `sMenu.windowId`. Is that window's shape different from a menu of sMenu's entry count (height not `2 * (max - min + 1)` tiles, or width 20 tiles or more) at every false case, while it matches at a real yes/no? Yes: Task 9 variant A. No: Task 9 variant B.
- **Q2 (battle, items 99, 173, 223, 260 and 166, 286):** at the false yes/no, does the message printer read "printing" (active 1, state not 1 to 3) on the first read of the "?" line, and was the A before the bag opened pressed on a page whose printer was not "paging"? Yes to both: Task 18 variant A. A plain "?" line that reads idle (active 0) with no box, or an A pressed on a paging page: Task 18 variant B.

**What to record:** a read-only Python snippet run by the controller against the bridge (`pipeline.emu.client`, addresses from the profile), never committed. Every 2 frames from the first text to the stop: frame, `gMain.callback2`, the battle printer's 0x24 bytes (`mechanics.battle_text_wait.printer`), the 12 bytes of `sMenu`, the 12 bytes of `gWindows[sMenu.windowId]`, `gActionSelectionCursor`, the tool's verdict (`prompt_open`, `phase`), and each press made. One JSONL file per case in `roms/<rom-id>/runs/<test-run>/measure/<case>.jsonl`.

**Cases:** (a) a real field yes/no (the nurse's "heal?") as the control. (b) Briney's boat ride (items 123, 157), reached with `warp` and the flags its script checks (`set-flag`), or a Match Call if one comes by itself. (c) a trainer's closing "?" line: the trainer of item 173 ("Have you no compassion or pity?", found in the tides-04 log by that text), reached with `warp` and `set-badges`. (d) "Use next POKéMON?" in any battle where a member faints. (e) a Poké Ball that breaks free in a wild battle, thrown with `catch`.

- [ ] Record the five cases. Write the answer to Q1 and Q2, with the frames that decide them, as a decision-log entry (D-188 or the next free). If (b) cannot be reached with the existing cheats, say so in the entry: Q1 is then answered from (a) and the Match Call if one came, and the boat stays a Task 24 check.

---

### Task 2: A walk presses an arrow-warp direction only at its goal (audit r1 #1)

**Files:**
- Modify: `pipeline/exec/executor.py` (`walk_to`: `after_press`, `arrived`)
- Test: `tests/test_executor.py`

**Interfaces:**
- `after_press` no longer presses the arrow (delete the `arrow` block after `_poll_map_change`). When the player stands on the goal and the goal tile has an arrow direction, `after_press` returns None so the loop reaches `arrived()`, which presses it. The `"warp did not trigger"` result stays only for a goal warp with no arrow direction.
- Callers: `after_press` and `arrived` are closures of `walk_to`. `walk_to`'s callers (travel, field, pc, mart, items, heal) see no new key.

- [ ] **Step 1: Failing tests**
```python
def test_first_press_from_a_doormat_that_only_turns_never_presses_the_arrow():
    # (3,5) is a warp event and MB_SOUTH_ARROW_WARP; the player stands on it facing up
    # hook: the first press only turns (facing changes, no move), later presses step
    r = make(sim).walk_to(1, 5)
    assert "Down" not in sim.presses and r["status"] == "done" and (sim.s.map_group, sim.s.map_num) == (0, 0)

def test_goal_doormat_with_a_warp_event_still_gets_its_arrow():
    # goal (3,5) is a warp event and MB_SOUTH_ARROW_WARP; the map changes only after Down on it
    r = make(sim).walk_to(3, 5)
    assert sim.presses[-1] == "Down" and r["status"] == "done"
```
`test_arrow_warp_presses_direction` must still pass.
- [ ] **Step 2:** `uv run pytest tests/test_executor.py -q`. Expected: the two new tests FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `tests/test_executor.py tests/test_travel.py`, then the full suite. Expected: PASS.
- [ ] **Step 5:** Commit: `fix(walk): press an arrow warp's direction only when it is the goal`

---

### Task 3: A warp goal counts as reached only at its own destination, and `travel_to` remembers every leg start (audit r1 #3)

**Files:**
- Modify: `pipeline/exec/executor.py` (`after_press`, map-change branch), `pipeline/exec/travel.py` (`travel_to`), `pipeline/mcp_server.py` (the `walk_to` and `travel_to` docstrings name the two new reasons)
- Test: `tests/test_executor.py`, `tests/test_travel.py`

**Interfaces:**
- `walk_to`: when the goal is a warp event whose destination is fixed (not `DYNAMIC_MAP` 0x7F, the constant `graph.py` uses), a map change to any other map returns `interrupted/wrong_warp` with key `from_tile: [x, y]` (the tile before the press) and a hint naming the map entered. The `remaining <= 2` door rule stays only for goals that are not warp events (a door behaviour with no event, an off-map connection tile).
- `travel_to`: `starts: set[tuple[str, tuple[int, int]]]` of (graph node, player tile) at each leg start replaces `last`. A second visit returns `failed/loop` with key `loop: [leg, leg]` (the two leg dicts that ended there). The old `failed/stuck` of `travel_to` is gone (a one-leg repeat is a loop too). `walk_to`'s own `failed/stuck` is unchanged.
- Callers of the reasons: `travel_to` itself treats any non-done leg as a stop, so `wrong_warp` stops the trip. `_reach_pc` and `_reach_clerk` pass the reason through. Nothing greps `"stuck"` from `travel_to` (checked).

- [ ] **Step 1: Failing tests.** In `tests/test_executor.py`: goal warp `Warp(2, 0, 0, 0, 1, 5)` but the map changes to 1.6 → `reason == "wrong_warp"` and `r["from_tile"]`. Destination 0x7F.0x7F → `done/reached` as today. In `tests/test_travel.py`: a fake world whose leg A to B lands back where leg 1 started → `r["reason"] == "loop"`, `len(r["loop"]) == 2`, and fewer than 5 legs walked.
- [ ] **Step 2:** Run both files. Expected: FAIL.
- [ ] **Step 3:** Implement. Update the two docstrings in `mcp_server.py`.
- [ ] **Step 4:** Full suite. Expected: PASS.
- [ ] **Step 5:** Commit: `fix(walk): a warp goal is reached only at its destination, travel_to stops on a loop`

---

### Task 4: `unreachable` only before any press, `blocked` after, naming what is in the way (audit r1 #6)

**Files:**
- Modify: `pipeline/exec/executor.py` (`walk_to`'s replan, `_why_unreachable`), `pipeline/exec/travel.py` (`_cross`), `pipeline/mcp_server.py` (`walk_to` docstring)
- Test: `tests/test_executor.py`, `tests/test_travel.py`

**Interfaces:**
- When `plan_path` returns None and `steps == 0`: `failed/unreachable` as today. When `steps > 0`: `failed/blocked` with keys `blocked: [[x, y, dir], ...]` (the bumped edges) and `moved: {"from": [x, y], "steps": n}`.
- `_why_unreachable(world, goal, swim, goal_special, *, start, start_elev, objects) -> str` (new keyword arguments, called from the one place in `walk_to`). Two new tests before the old wall text: when a plan without objects succeeds, it names each object on that path: `"object local id N at (x,y) is in the way"`. Else it names the nearest reachable tile within 3 of the goal, tried nearest first, at most 12 plans: `"the nearest tile you can reach is (x,y)"`.
- `_cross` keeps trying candidates only on `unreachable` (nothing pressed). On `blocked` it returns, because the player has moved. Ruling for the report.

- [ ] **Step 1: Failing tests:** a walk that moves 2 steps, then a wall appears (the `Sim` gains it) and no plan is left → `reason == "blocked"`, `r["moved"]["steps"] == 2`, `r["blocked"]` non-empty. An object on the only corridor tile and no presses → `unreachable` with `"object local id"` in the hint. `test_unreachable_presses_nothing` and `test_unreachable_says_the_target_tile_is_blocked` unchanged.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(walk): unreachable only before the first press, blocked after, with what is in the way`

---

### Task 5: The planner steps on no warp the caller did not ask for (audit r1 #2)

**Files:**
- Modify: `pipeline/exec/navigator.py` (`plan_path`)
- Test: `tests/test_navigator.py`, `tests/test_executor.py`

**Interfaces:**
- In `plan_path`: a tile in `warp_tiles` that is not the goal costs `WALL_COST` (crossed only when nothing else is left). A step out of a tile that is in `warp_tiles` and has an arrow direction, in that direction, is skipped (it fires the arrow warp). Both rules use warp events, not behaviour (D-040: stairs with behaviour 0 still warp).
- Callers (30): `executor.walk_to`, `travel._nudge_warp` (it plans from a warp tile to a neighbour: the arrow-side neighbour is now skipped, the other three remain), `field.py` (`_pace_pair`, `find_encounter`), `travel._grass_tiles`. No signature change.
- Breaks: `test_non_goal_warp_tile_interrupts` pins the old behaviour. Rewrite it: `walk_to(5, 0)` with the warp at (2,0) goes around through row 1, `done`, map unchanged.

- [ ] **Step 1: Failing tests** in `tests/test_navigator.py`: a warp event in the straight line is avoided when a detour exists. In a one-tile corridor it is crossed. From a start tile that is a warp event with `MB_SOUTH_ARROW_WARP`, no path begins with `"down"`, and with walls on the three other sides the result is None. The rewritten executor test.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(walk): plans avoid warps that are not the goal and never leave an arrow warp its way`

---

### Task 6: A path enters the next map's border strip only on its last step (audit r1 #4)

**Files:**
- Modify: `pipeline/exec/navigator.py` (`plan_path`: `enterable` both branches, and the `collision_ok`/landing check of `ledge_landing`)
- Test: `tests/test_navigator.py`

**Interfaces:**
- An off-map tile (`not world.on_map(x, y)`) is enterable only when it is the goal. `enter_elevation` and `_offmap_ok` stay as they are (`graph.py` and `reach.py` call `enter_elevation` for regions).
- Callers: as Task 5.

- [ ] **Step 1: Failing tests:** a map with a west connection and a wall on row 1 from x=0 to x=6 (gap at (7,1)), start (0,2), goal (0,0): today the path goes out to x=-1 and back, after the fix it goes through the gap at (7,1). `plan_path(... goal=(-1, 2))` with the west connection still returns a path ending at the strip. The same off-map goal while `swim=True` over water also plans. `test_offmap_needs_connection` unchanged.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(walk): stay on the map until the connection step`

---

### Task 7: `interact` never walks (audit r1 #12)

**Files:**
- Modify: `pipeline/exec/dialogue.py` (`interact`)
- Test: `tests/test_dialogue.py`

**Interfaces:**
- Skip the direction tap when `s.facing == direction`. After a tap, read the state. If the position changed, return `interrupted/moved` with a hint naming both tiles, and press no A.
- Callers: `field.py:321` (`heal_at_center`), `mart._reach_clerk`, `pc._reach_pc`, `travel._field_move`. Each already treats any reason other than `choice_prompt` (or done) as a failure, so `moved` is reported, not walked on.

- [ ] **Step 1: Failing tests:** facing up, `interact("up")` presses `["A", ...]` with no `"Up"`. A tap that moves the player → `reason == "moved"` and `"A" not in sim.presses`. `test_interact_turns_then_a_then_advances` unchanged.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(dialogue): interact taps only to turn, and stops if the tap moved the player`

---

### Task 8: Long dialogue is read whole and paged without a false stall (audit r2 #16)

**Files:**
- Modify: `pipeline/state/reader.py` (`TEXT_BYTES`, `GameState`), `pipeline/exec/dialogue.py` (`_advance_loop`)
- Test: `tests/test_reader.py` or `tests/test_dialogue.py` (where `Mem` lives), `tests/test_dialogue.py`

**Interfaces:**
- `TEXT_BYTES = 1000` (the game's `gStringVar4` size). `GameState` gains `box_sig: int | None = None`: a hash of window 0's pixel bytes the reader already reads (`box_idx`), None when not read.
- `_advance_loop` resets `stalled` when the text changed OR `box_sig` changed since the last press.
- Callers of `GameState(...)`: many tests build it by keyword, the new field has a default.

- [ ] **Step 1: Failing tests:** a 600-byte message decodes whole. A Sim whose text stays the same for 25 presses but whose `box_sig` changes on each press, then closes → `done/closed`. The existing stall test (`box_sig` constant) still stops at `STALL_PRESSES`.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(dialogue): read the whole message and count a new page as progress`

---

### Task 9: `prompt_open` only for a window shaped like the open menu (audit r2 #3, do the variant Task 1 picks)

**Files:**
- Modify: `pipeline/state/reader.py` (`read_state`)
- Test: `tests/test_dialogue.py` (the `Mem` fake)

**Variant A (Q1 = yes): the shape check.**
- Produces `menu_window_ok(win: bytes, n: int) -> bool` in `reader.py`: allocated (`win[0] != 0xFF`), `win[4] == 2 * n` and `win[3] < 20`. `prompt_open = win_idx >= 0 and menu_window_ok(res2[win_idx], max - min + 1)`. `MenuDriver.screen()` and `hatch.scene()` already use the height rule.
- Tests: a Match-Call-shaped window (width 27, height 4) with a two-entry sMenu → `prompt_open` False. A yes/no window (width 6, height 4) → True. A window whose height is 2 for a three-entry menu → False.

**Variant B (Q1 = no): a running menu task.**
- `prompt_open` also needs a `gTasks` entry whose `func` is one of `profile.mechanics["menu_input_tasks"]`. A discovery step `nuz discover <rom> --only menu_tasks` (pattern of `load_map`: presses nothing, the user opens a nurse yes/no and a multichoice, the step records the task funcs that the ROM's literal pool confirms). Without the profile key, the reader keeps today's rule and says so in `summary()`.

Either way:
- Callers of `prompt_open`: `dialogue._advance_loop`, `choose`, `answer_prompt`, `travel_to`, `find_encounter`, `field.py`, `_reach_clerk` / `_reach_pc` through `interact`. None changes.
- Breaks: `test_mode_overworld_unlocked_and_prompt_flag` (its `Mem` writes only the allocated byte). Give `Mem` a window shape argument and a yes/no shape by default.
- [ ] **Step 1 to 4:** failing tests, run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(reader): a prompt is open only when its window is the menu's` (variant A) or `fix(reader): a prompt is open only while a menu task runs` (variant B)

---

### Task 10: The party submenu is recognised when a Pokémon knows a field move (audit r2 #1)

**Files:**
- Modify: `pipeline/exec/menus.py` (`MenuDriver.entries`, a new `table_len`)
- Test: `tests/test_menus.py`

**Interfaces:**
- Produces `MenuDriver.table_len(base: int) -> int`: the first index whose entry is not a valid `{ROM text, Thumb func}` (`text_at` returns None), cached per base.
- `entries("party_submenu")`: an id at or past `table_len` reads `"<field move>"`. An id inside the table that fails to decode still raises `menu_desync`. The start menu is unchanged.
- Callers of `entries` and `screen()`: `party_order`, `take_item`, `give_item`, `grind` (through `party_order`), `facts()`. SWITCH, ITEM and CANCEL are still picked by text, so none changes.

- [ ] **Step 1: Failing tests:** a fake ROM table of 33 entries and live ids `[0, 35, 1, 2, 8, 32, 7]` → `entries` has 7 texts with `"<field move>"` second, and `screen() == "party_submenu"`. An id of 5 whose entry is broken → `MenuError("menu_desync")`. `test_unrecognised_submenu_reports_what_was_read_and_presses_nothing_on_it` unchanged.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(menus): field-move entries past the submenu table keep the submenu recognised`

---

### Task 11: A reach step that fails after a press closes what it opened (audit r2 #11)

**Files:**
- Modify: `pipeline/exec/mart.py` (`_reach_clerk`), `pipeline/exec/pc.py` (`_reach_pc`)
- Test: `tests/test_mart.py`, `tests/test_pc.py`

**Interfaces:**
- The clerk menu is recognised by `self.mart_driver.mart_screen() == "clerk_menu"` and the PC menu by `self.pc_driver.pc_screen() in ("pc_menu", "pc_main")`, not by the English regexes (deleted).
- When the reach fails after `interact` pressed anything, it calls the driver's `back_to_overworld()` (B only) and the result gains `closed: bool`.
- Callers: `_mart_run` (`buy`, `sell`), `_pc_run` (`pc_deposit`, `pc_withdraw`, `pc_move`, `bury`). Their `failed` lists are unchanged.

- [ ] **Step 1: Failing tests:** a clerk whose greeting does not say "serve" or "help you" but whose screen reads `clerk_menu` → the body runs. A clerk that opens a non-menu dialogue → `no_clerk_menu`, B pressed, `closed is True`, no A after the interact. The same pair for the PC.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(mart,pc): recognise the menu by its screen and close it when the reach fails`

---

### Task 12: `nickname` finishes the game's "sent to the PC" message (audit r2 #2)

**Files:**
- Modify: `pipeline/exec/naming.py` (`NamingDriver`, `NamingMixin.nickname`)
- Test: `tests/test_naming.py`

**Interfaces:**
- Produces `NamingDriver.finish_sent_to_pc() -> bool`: waits until the message text stops changing (two reads 30 frames apart), then presses A at most twice, each followed by `wait(lambda: not self.on_keyboard(), 12)`. True when the keyboard closed.
- In `nickname`: read the party count before typing. After `confirm`, when the keyboard is still open, the kind is `"pokemon"` and the count was 6, call it (the game's own rule in `naming_screen.c`: a caught Pokémon named with a full party gets this message inside the naming screen). Any other case stays `menu_desync` with no A. The result gains `sent_to_pc: true`. The readback through `_find_named` (which already searches the PC) is unchanged.

- [ ] **Step 1: Failing tests:** a fake where the keyboard stays open after OK until one A, party count 6 → `done/named`, `where == "box"`, `sent_to_pc is True`, the last press `"A"`. The same with party count 5 → `menu_desync` and no A after OK.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(naming): press through the game's sent-to-PC message after naming with a full party`

---

### Task 13: A space in a nickname (audit r2 #17)

**Files:**
- Modify: `pipeline/exec/naming.py` (`char_cells`)
- Test: `tests/test_naming.py`

**Interfaces:**
- `char_cells` keeps blank cells as typeable for `" "`. The buffer check after each A (`type_char`) already proves a blank typed a space. Leading and trailing spaces stay refused (`bad_name`).
- Callers: `nickname`, `plan_char` tests.

- [ ] **Step 1: Failing tests:** `char_cells({"grids": {"upper": ["AB C"]}})[" "] == [("upper", 2, 0)]`. `nickname("Beacon Fire")` on the fake keyboard types it and the buffer reads `"Beacon Fire"`.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(naming): blank keyboard cells type a space`

---

### Task 14: The evolving Pokémon is named from the party, and the log fills a missing identity from the party diff (audit r4 #1, #13, r5 #1)

**Files:**
- Modify: `pipeline/battle/actor.py` (`_evolving_name`, `_learn_prompt`), `pipeline/run/recorder.py` (the `MOVE_EVENTS` loop near line 701)
- Test: `tests/test_actor.py`, `tests/test_actor_learn.py`, `tests/test_run_recorder.py`

**Interfaces:**
- `_evolving_name(self, scr: Screen) -> str | None` (no longer static): the party nickname X, case-insensitive, for which `"X is evolving"` occurs in the flat text, the longest when several match. None when none matches. Callers: `_other_evolving`, `_evolution_stop` (line 1072).
- `_learn_prompt`: searches `call.lines`, then `self._battle_lines`, for "is trying to learn". When `self._evo` exists with `personality` None, the single-4-move-member guess is skipped and the packet is None with a `packet_note`.
- Recorder: `if data.get("personality") is None` replaces `if "personality" not in data`. Produces `_evolved(before, after) -> tuple | None` in `recorder.py`: the party member, matched by personality, whose species changed. An `evolution` event with personality None takes `personality`, `from`, `to_species` and `to` from it. A `move_learned` event of the same call with `mon` None takes that member's personality.

- [ ] **Step 1: Failing tests**
```python
def test_evolving_name_is_a_party_nickname_not_the_page_before():
    # party nicknames ["Bowline"], vartext "Marin got ¥220 for winning! What? Bowline is evolving!"
    assert a._evolving_name(scr) == "Bowline"
    # party ["Breakwater"], "Breakwater grew to LV. 17! What? Breakwater is evolving!" -> "Breakwater"
    # party ["SEA", "SEAGULL"], "What? SEAGULL is evolving!" -> "SEAGULL"; party ["MR. MIME"] -> "MR. MIME"
```
`_learn_prompt` after an evolution whose personality is None, with one other 4-move member: `packet is None`. Recorder: an `evolution` event `{"personality": None, ...}` with the party before `[p=7, species 258]` and after `[p=7, species 259]` is logged with `personality == 7`, `from == 258`, `to_species == 259`.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS). Existing evolution tests use `"What?\nHOTWINGS is evolving!"` with HOTWINGS in the party and keep passing.
- [ ] **Step 5:** Commit: `fix(evolution): name the evolving Pokémon from the party, the log fills identity from the party`

---

### Task 15: A learn question inside an evolution scene stays the actor's (audit r4 #7)

**Files:**
- Modify: `pipeline/battle/actor.py` (`in_evolution_scene`, `_learn_prompt` marks the pending learn), `pipeline/battle/learn.py` (`learn_move`)
- Test: `tests/test_actor_learn.py`

**Interfaces:**
- `_pending_learn` gains `"evo": True` when it came from `self._evo`.
- `in_evolution_scene()` is also True when `_pending_learn.get("evo")` and the screen's text is that learn's question (`prompt_kind(text) == "learn_move"`). Each call appends the read `cb2` to `self._evo["cb2_seen"]`, and the learn result carries `observed_callback2` (to settle the cb2 drift on the test run).
- `learn_move`: `call.evo_mode = "allow"` when `_evo` has decision `"allow"` and either the scene's cb2 or the forget screen (`owns_forget_screen()`) is open.
- Caller: `mcp_server.py:727` routes on `in_evolution_scene()`, unchanged.

- [ ] **Step 1: Failing tests:** the scene's cb2 at the question differs from the one at the "is evolving" stop → `in_evolution_scene()` is True and `learn_move(1)` presses on. After the forget, the "Poof!" and "learned" pages are pressed through to the end of the scene (no `unexpected_text`, no `script_lock`).
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(learn): finish a learn inside an evolution scene without hand presses`

---

### Task 16: The TM count after the learn, and `move_slot` on every learn event (audit r2 #12, #13, r4 #10)

**Files:**
- Modify: `pipeline/exec/items.py` (`use_item`, `field_learn_move` and its `learned`/`finish`, the item event builder near line 718), `pipeline/battle/actor.py` (the `move_learned` event near line 910), `pipeline/battle/learn.py` (line 278)
- Test: `tests/test_field_learn_move.py`, `tests/test_actor_learn.py`

**Interfaces:**
- `self._tm_pending: dict | None` on the executor (`{"item", "item_id", "qty_before"}`), set by `use_item` when it hands over at the learn question for a TM or HM, cleared where `_learn_allow_evo` is cleared.
- `field_learn_move`'s result gains `qty: {"before", "after"}` (the bag re-read in `finish`) and `item_event` (`item_used`, as `use_item` writes it). Its learn event is `tm_taught` with `item` when `_tm_pending` is set.
- Every `move_learned` and `tm_taught` event, field and battle, gains `move_slot` (the index of the new move in the moves after). The battle ones also gain `personality`. `slot` stays the party slot counted from 1 (old logs and readers). Ruling for the report.
- Readers: `recorder.MOVE_EVENTS` passes the keys through. `cast.py` and `check_log.py` read no `slot` (checked).

- [ ] **Step 1: Failing tests:** TM39 handed over at the question with four moves, then `field_learn_move(2)` → `r["qty"] == {"before": 1, "after": 0}`, the event type `tm_taught`, `move_slot == 2`. A battle learn into slot 1 → the actor's `move_learned` has `move_slot == 1` and the learner's `personality`. `test_field_learn_move.py:71` (`slot == 2`) unchanged.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(items): TM count read after the learn, move_slot on every learn event`

---

### Task 17: A locked move that plays several turns does not time out (audit r4 #12)

**Files:**
- Modify: `pipeline/battle/actor.py` (`Call`, `_observe`, `_drive_loop`)
- Test: `tests/test_actor.py`

**Interfaces:**
- `Call.quiet_frames: int`, reset to 0 by `_observe` when it appends a new line, raised wherever `call.frames` is. `_drive_loop` times out on `call.quiet_frames >= MAX_FRAMES`. `call.frames` stays in the timeout result.

- [ ] **Step 1: Failing tests:** a turn whose pages change every 200 frames for 5000 frames, then the action menu → `done/turn`. `test_timeout_after_3000_frames` (one page forever) still times out.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(battle): time out on frames without new text, not on the call's length`

---

### Task 18: The printer's state decides a question and an A press (audit r4 #4, #5a, do the variant Task 1 picks)

**Files:**
- Modify: `pipeline/battle/screen.py` (`printer_paging`, `is_prompt`, `Screen`, `read_screen`), `pipeline/battle/actor.py` (`_on_battle`)
- Test: `tests/test_battle_state.py`, `tests/test_actor.py`

**Variant A (Q2 = yes): three printer states.**
- Produces `printer_state(raw: bytes) -> str` in `screen.py`: `"printing"` (active, state not in `PRINTER_WAITS`), `"paging"` (active, state in it), `"idle"` (not active). `Screen.printer: str | None`. `Screen.paging` stays, as `printer == "paging"`, for its callers.
- `is_prompt(text, printer: str | None = None)`: an unknown "?" line is a prompt only when `printer == "idle"`. A known `PROMPT_KINDS` line is a prompt as today. `printer is None` (profile unverified) keeps today's rule.
- `read_screen`: phase `"printing"` when the printer prints. `_on_battle` waits `IDLE_STEP` on `"printing"`. On `"busy"` it presses A only when `scr.printer` is `"paging"` or None, else waits.
- Supersedes the item 99 ruling: the controller logs it.

**Variant B (Q2 = no): the yes/no window decides.**
- The controller writes the battle yes/no window's id and shape measured at "Use next POKéMON?" to `profile.mechanics.battle_yesno_window`. `is_prompt` calls an unknown "?" line a prompt only when that `gWindows` entry is allocated with that shape. A presses keep today's rule, and Task 19 catches a stray one.

Either way:
- Callers of `is_prompt` and `printer_paging`: `read_screen`, `doubles.py` (grep it), discovery `battle_text_wait`. Keep their outputs for an unverified profile.
- Tests: "Have you no compassion or pity?" with the printer printing → phase `printing`, then idle with no box → `busy` (variant A) or `busy` because no yes/no window (variant B). "Use next POKéMON?" → `prompt` in every state. A profile without `battle_text_wait` → today's phases (the existing `test_idle_controller_with_text_is_busy_and_with_question_is_prompt` unchanged). Variant A: no A pressed while the printer prints.
- [ ] **Step 1 to 4:** failing tests, run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(battle): a question or an A press waits for the printer` (variant A) or `fix(battle): an unknown question needs the yes/no window` (variant B)

---

### Task 19: A bag a stray A opened is closed, not reported as unknown (audit r4 #5b)

**Files:**
- Modify: `pipeline/battle/actor.py` (`_on_other`)
- Test: `tests/test_actor.py`

**Interfaces:**
- In `_on_other`: when `scr.mode == "bag"`, the battle bag is open (`self._battle_bag()`) and `call.text_after_move` is set, call `_to_action_menu(call, scr)` (B only) and return `_turn_done(call, scr)`, as the move-menu case does. Otherwise `unknown_screen` as today.

- [ ] **Step 1: Failing test:** after a ball, an A lands on the next action menu and opens the bag → `done/turn`, the last press `"B"`, no second A.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(battle): back out of a bag a stray A opened after a throw`

---

### Task 20: A wild battle ended by Roar or Whirlwind has an outcome (audit r4 #6, D-178)

**Files:**
- Modify: `pipeline/battle/actor.py` (`_outcome`, `_ended`)
- Test: `tests/test_actor.py`, `tests/test_nuzlocke_engine.py`

**Interfaces:**
- `FORCE_OUT_EFFECTS = frozenset({"EFFECT_ROAR", "EFFECT_HIT_SWITCH_TARGET"})` in `actor.py` (check both names against the expansion effect list the repo uses).
- Before `_outcome`'s last return, for a battle that is not a trainer's: the last `MOVE_RE` line in the lines, whose move's `_move_effect` is in the set, gives `"foe_fled"` when its user has a `FOE_PREFIXES` prefix and `"ran"` when ours. `self._ended_by` holds the move name, and `_ended` adds `ended_by` to the result and the `battle_end` event.
- The engine already maps `foe_fled` and `ran` to a spent area (`OUTCOMES`).

- [ ] **Step 1: Failing tests:** lines `["Wild Tropius used Whirlwind!"]`, effect `EFFECT_ROAR` in `FakeTables`, battle ends → `reason == "foe_fled"`, `ended_by == "Whirlwind"`. Our Roar → `ran`. In the engine test a `battle_end` with outcome `foe_fled` on an open encounter spends the area.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(battle): a wild battle ended by a forced switch counts as fled or ran`

---

### Task 21: A berry heal is its own record, not taken off the hit (audit r4 #2)

**Files:**
- Modify: `pipeline/battle/hits.py` (`HEAL_RE`)
- Test: `tests/test_hits.py`

**Interfaces:**
- `HEAL_RE` gains `^(.+?)'s (.+?) restored health` as an item heal with `d=None`. The move's hit closes at the berry page, before the HP rises.

- [ ] **Step 1: Failing test:** "Swellow used Peck!" with the foe at 50, then "Foe Makuhita's Sitrus Berry restored health!" with the foe at 20, then a page with the foe at 32 → the Peck hit has `damage == 30`, and a heal record follows.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(hits): the berry heal line closes the hit before the heal`

---

### Task 22: A forced switch is not logged as damage (audit r4 #3)

**Files:**
- Modify: `pipeline/battle/hits.py` (`_close`)
- Test: `tests/test_hits.py`, `tests/test_hits_doubles.py`

**Interfaces:**
- In `_close`: when `o["tpid"]` is set and the seat's personality after differs, `hp_after` and `damage` are None, `"hp"` joins `unknown`, and the hit gains `target_left: True`. It reaches `FieldHitTracker` through the shared `_close`.

- [ ] **Step 1: Failing tests:** "Foe Tropius used Whirlwind!" on Sandpiper at 57, then the seat holds another personality at 10 → `damage is None`, `target_left is True`. The same in a double-battle seat in `tests/test_hits_doubles.py`.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(hits): no damage across a forced switch`

---

### Task 23: A trainer's item is an item event, not a hit (audit r4 #8)

**Files:**
- Modify: `pipeline/battle/hits.py` (`HitTracker.__init__`, `feed`'s `MOVE_RE` branch, delete `ITEM_USERS`), `pipeline/battle/actor.py` (lines 151 and 152 pass the lookup)
- Test: `tests/test_hits.py`

**Interfaces:**
- `HitTracker(sides=None, effect=None, is_item=None)`: `is_item(name) -> bool` (the actor passes `lambda n: self.tables.move_id(n) is None and self.tables.item_id(n) is not None`). A `MOVE_RE` line whose name is an item emits `{"type": "battle_item", "user": <name>, "item": <item>, "turn": n}` and opens no hit. Ruling for the report: one event type for every user, the player's included, and no hand list of users.
- The recorder logs any typed actor event, so `battle_item` reaches the log without a change there.

- [ ] **Step 1: Failing tests:** "LEADER BRAWLY used Super Potion!" → no hit, one `battle_item` with `user == "LEADER BRAWLY"`. `test_bag_item_use_is_not_a_move_hit` still passes (its hits list is unchanged).
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(hits): a trainer's item use is an item event, not a hit`

---

### Task 24: Test-run checks (controller, with a player agent on a test run)

Not an implementer task. A fresh test run (story `pipeline-tests`). Each check goes to the real place where the fault happened in tides-04 (D-182), found in `roms/<rom-id>/runs/tides-04/events.jsonl` (read-only, never copied or loaded). Cheats only bring the test run there: `warp`, `set-flag`, `set-badges`, `set-party-mon`, `give-item`, `add-party-mon`. Nothing inside a battle is cheated.

- [ ] **Door loops (Tasks 2, 3, 5, items 122, 182, 274, 285, 299):** `warp` onto a Pokémon Center's entry doormat (the Fortree Center, (7,8)) with two party members (`add-party-mon`), then `pc_deposit` one. Proof: no `map_changed`, the PC menu opens, the deposit is done.
- [ ] **Ladder and door arrivals (Tasks 2, 5, items 127, 141, 211, 227, 248, 266):** `warp` into Granite Cave Steven's room and take the ladder to 1F (arrive at (5,10)), then `walk_to` a tile beside it. The same from Meteor Falls' arrival (27,17), and one Down-side step from Fiery Path's arrival. Proof: no warp fires, `done`.
- [ ] **Leg loops and the seam (Tasks 3, 6, items 158, 209, 221, 249):** `travel_to` east over Route 113 from Fallarbor with Picnicker Sophie beaten (`set-flag` her trainer flag), and `travel_to` Slateport from the shipyard door (2,14). Proof: no 50-leg loop. A loop, if any, stops at once with `failed/loop`. No step into Fallarbor's border strip unless the leg is the connection.
- [ ] **Blocked versus unreachable (Task 4, items 142, 159, 177, 294):** on Route 113 `walk_to` a tile east of Sophie. Proof: `unreachable` with nothing pressed, or `blocked` with `moved` and "object local id N" in the hint. Never `unreachable` after steps.
- [ ] **Interact (Task 7, items 156, 270, 295):** `warp` to the tile below the Dewford Center door facing up, `interact("up")`. Proof: no warp, no step.
- [ ] **Long dialogue (Task 8, item 267):** the Petalburg Gym Guide. Proof: the whole speech in the result, `done/closed`.
- [ ] **Field prompts (Task 9, items 123, 157, 259, 279):** Briney's boat or a Match Call as in Task 1. Proof: `prompt_open` false, `advance_dialog` goes through, the nurse's yes/no still reads as a prompt.
- [ ] **Party submenu (Task 10, items 198, 252, 288):** `set-party-mon` gives slot 0 Rock Smash, then `party_order(0, 1)` and `take_item` on that slot. Proof: both done.
- [ ] **Shop menu left open (Task 11, item 237):** `buy("Energy Root")` in the Lavaridge Herb Shop. Proof: bought, or a failure with `closed: true` and the overworld back.
- [ ] **Full party nickname and a space (Tasks 12, 13, items 113, 200):** party of six with `add-party-mon`, Poké Balls with `give-item`, a catch on an unused route, `answer_prompt("yes")`, `nickname("Beacon Fire")`. Proof: `done/named`, `sent_to_pc: true`, the box holds "Beacon Fire", one `nickname` event.
- [ ] **Evolution and learn (Tasks 14, 15, items 115, 192, 205, 256):** the trainer battle of item 115 (found in the log by "for winning! What?"), with `set-party-mon` putting a member one exp short of its evolution level. Then the evolution of item 192 with its learn question. Proof: the packet names the member, the `evolution` event has personality, `from` and `to_species`, `learn_move` finishes the scene without hand presses. Record `observed_callback2` in the notes.
- [ ] **TM count and slots (Task 16, items 233, 257):** `give-item` TM39, a member with four moves (`set-party-mon`), `use_item` then `learn_move(2)`. Proof: `qty.after == qty.before - 1`, `move_slot == 2`.
- [ ] **Lock timeout (Task 17, item 184):** the Rollout battle of item 184. Proof: no `timeout`.
- [ ] **Battle prompts and the stray A (Tasks 18, 19, items 173, 223, 166, 286):** the trainer of item 173 to its closing line, and a wild battle with a ball that breaks free. Proof: no `choice_prompt` on the closing line, no `unknown_screen` after the ball.
- [ ] **Hit log (Tasks 20 to 23, items 144, 152, 194, 243, 281, 303):** Brawly's gym battle (Makuhita's Sitrus Berry, his Super Potions), and wild Tropius on Route 119 until one uses Whirlwind (D-182: if none does in 10 battles, the unit tests stand and the notes say so). Proof: the Peck hit equals the HP lost before the berry, `battle_item` events and no `side: unknown` hit, `foe_fled` with `ended_by`, no damage across the switch.
- [ ] **Items with no cause found from code, in this round's areas:** 143 (log the page order of one multi-hit KO with "super effective"), 181 (`plan_path` on Route 117 from (47,5) to (52,1), then walk it), 210 (read the player's elevation at Route 111 (11,44) and `walk_to(11,40)`), 212 (the template `trainer_type` and range of the buried trainers on Route 113), 225 (`walk_to(17,37)` from (17,38) on Route 111). Write each finding to the notes. A cause found becomes a decision-log entry and, if small, a fix in this round. 161, 165, 190 are round 5 (r1 #20), 244 is round 3.
- [ ] `nuz check-log` on the test run reports no new `missing_personality` gap.
- [ ] Add a section to `docs/live-run-notes.md` naming the items round 2 closed: 99, 113, 115, 119, 121, 122, 123, 124, 127, 128, 140, 141, 144, 156, 157, 158, 163, 166, 168, 173, 174, 182, 184, 185, 188, 192, 194, 198, 199, 200, 205, 206, 209, 211, 215, 216, 221, 223, 227, 229, 233, 236, 241, 243, 248, 252, 256, 257, 258, 259, 260, 266, 267, 269, 270, 272, 273 (evolution and prompt parts), 274, 275, 279, 281, 284, 285, 286, 288, 295, 299, 303, 304. In part: 142, 159, 177, 207, 214, 249, 294 (the stop is honest, solid objects are round 4), 152, 231 (logged, shown before a battle in round 3), 237 (menu part, the shop choice is round 3), 265 (loop part, prompt doors are round 4). Add any new fault seen.

## Not planned, why
- **r2 #15** (`_reach_pc` stops on the first `map_changed`): its cause is the walk (Tasks 2, 3, 5). The door check in Task 24 proves it. A retry loop in `_reach_pc` would hide the next walk fault.
- **r2 #19** (catch `unknown_screen`, the menus auditor's hypothesis): the same cause as r4 #5, covered by Tasks 18 and 19.
- **r4 #14** (Pokédex and evolution screen signatures): no item needs it once Task 1 shows what screen item 286 was. If Task 1 shows a Dex page, it becomes a small task of this round.
- **r1 #13, #14** (two-trainer tiles, `fight_trainers` detours), **r1 #5** (solid objects), **r2 #4** (encounter tiles): rounds 3 and 4, per the design.
