# Running in the walker (2026-11-20, revised)

Owner: "there's a run mechanic to go faster. Consider to use it, too?" Seaglass 3.0 (pokeemerald-expansion 1.9.3)
toggles auto-run with R (D-026); other hacks hold B (running shoes) or ride a bike.

Owner's ruling on the first design (a profile switch `mechanics.run` that turned running on): "running shouldn't be a
hard config. It should be the player agent to decide to toggle or hold run or not. Just need to keep track whether
auto run is on or off for move tracking." `press_buttons` keeps allowing R (a guard on it was declined).

## 1. Findings

### How the walker moved before this revision
- Every walk goes through `Executor.walk_to` (travel_to, find_encounter, heal_at_center, PC, mart all call it). One
  press per planned tile, `KeyPress(dir, hold=16, release=2)`; before each press it checks the NEXT planned tile only
  (trainer sight, then `encounter_at_risk`); after it, `after_press` stops on battle, dialogue, script lock, warp,
  map change, faint.
- **The hazard:** with auto-run ON, the 16-frame hold crosses one 8-frame run-step boundary: 2 tiles per press, and
  the second tile skipped the sight and encounter checks. D-028 even accepted any position further along the path as
  progress (`test_autorun_two_tiles_counts_as_progress`).

### The base game (expansion 1.9.3, from knowledge of the source; NOT confirmed on the Seaglass ROM)
- A walk step is 16 frames, a run step 8 (also a surf step). A turn in place is 8 frames. A ledge hop is 32.
- `CheckMovementInputNotOnBike`: a direction other than the facing one, pressed while the player is not already
  moving, only turns him (`TURN_DIRECTION`); if it is still held when the turn ends he walks on. A direction held on a
  step's last frame chains the next step. So a hold of N frames can cover several steps; a hold under 8 frames starts
  at most one step or one turn.
- Input is read only while the player is free: a press released before the current step lands is lost.
- Running does not change wild encounter odds (only bikes, flutes and abilities do in Gen 3 code), trainer sight, or
  per-step counters (repel, egg, poison). Running is refused on maps without `allowRunning` (expansion
  `OW_RUNNING_INDOORS` allows it indoors at GEN_LATEST) and on no-run metatiles: there the player walks at 16 frames
  even with auto-run on. Seaglass's settings are unknown.
- `gPlayerAvatar` (+0 flags, +2 runningState: discovered by `field_menus`) has +3 tileTransitionState in vanilla
  order: non-zero from a step's start to its landing. The auto-run state is Seaglass's own code (a flag or a byte):
  not known offline.

## 2. Design (built)

### The walker is exact whatever the run state; nothing is configured
- One press per planned tile, `hold 6, release 3` (`STEP_HOLD`, `STEP_RELEASE`): under one run step and under a turn,
  so a press starts at most one step or one turn, with auto-run on or off, B held or not, or toggled by the player
  through `press_buttons` at any time.
- Then `_land` waits for that step to land before the next press: it polls `gPlayerAvatar + tile_transition_off` to 0
  when discovered (and so times the step), else a fixed 8 more frames (17 in all, enough for a 16-frame walk step
  begun in the press).
- A press that leaves the player on the same tile is pressed once more (a turn, or a press lost in a step still
  landing, e.g. after a 32-frame ledge hop), then the way counts as blocked: a wall costs two presses.
- Progress is exact: only the planned next position counts (a ledge hop's landing is one planned position: the game
  checks sight and encounters where he lands, not on the ledge). A press that ends further along the path stops the
  walk with `interrupted/overshot` (never expected; the crossed tiles were not checked). Where a press legitimately
  carries the player more than one tile (a water current, the only forced movement the planner models), every tile the
  current can carry him to is checked for sight and `encounter_at_risk` BEFORE the press. Ice is not modelled: a slide
  re-plans from where it ends, or stops as overshot.
- `_settle_step` (wait for a wild battle as the last step lands on an encounter tile) is unchanged.

### Running is the player's choice; the profile holds only facts
- `profile.mechanics.run = {kind: hold_b | auto_run_toggle | none, key, evidence}`: what running the ROM has, never
  an on/off. Seaglass: `{kind: auto_run_toggle, key: R}` from its docs (D-026).
- **Measured live (test run, Rustboro):** Seaglass's R is not silent: it opens a message box "Auto Run Enabled." /
  "Auto Run Disabled." and nothing moves until it is closed (A closed it). The two strings are ROM facts:
  `mechanics.run.messages {on, off}`.
- Look tool `running()` -> `{available, kind, key, on, source}`, like `exp_share()`:
  - hold_b: `on` is the player's `set_running` choice (every walked step then holds B with the direction).
  - auto_run_toggle, in this order: RAM when `layouts.AutoRun {mask, on}` and the byte are known (`sb2.autoRun` /
    `sb1.autoRun`: an offset read through the save-block pointer every time, the blocks relocate; or a fixed
    `autoRun`); else the toggle's own message, seen by any state read of the executor (set_running, a walk that met
    the box, advance_dialog closing it) or by `press_buttons` reading the state after its keys; else `on: null` with
    why. The message lives in the MCP server's memory (a restart forgets it); RAM answers after a restart.
    `press_buttons` pressing R and closing the box in the same call leaves the state unknown until RAM or the next
    message.
  - **Seaglass, measured by hand on a test run (2026-11-20, five toggles labelled by the message):** SaveBlock2 +
    0xF2C, bit 0 (1 = on), right after vanilla's sizeof(SaveBlock2); recorded in the profile as `sb2.autoRun`.
  - Step timing is NOT a run reading any more: on Seaglass a run step and a walk step both finish within the 9-frame
    press (5 and 8 busy frames of `tileTransitionState`), so the executor cannot tell them apart. The transition byte
    only tells `_land` when a step has landed.
- Act tool `set_running(on)`, like `set_exp_share`: hold_b: done/set, nothing pressed. auto_run_toggle with messages:
  done/already when known; else (known or not) taps the key, waits for the message, reads it (the proof:
  `verified_by: "message"`, `texts`), closes it with one A and checks the overworld is back; if it said the other
  state it taps once more. failed/unexpected_text on any other text (nothing more pressed), failed/not_closed,
  failed/unverified. Without messages (a silent toggle) it taps only when RAM knows the state and reads RAM back. A
  walk that stops on the message says what it is and that advance_dialog closes it.
- The guide says running is the player's choice, does not change encounters or trainer sight as far as known, and the
  walk tools stay exact either way.

### Discovery (test runs only)
`nuz discover <rom> --only run_state` (`pipeline/rom/discover/run_state.py`; `discover` calls `require_test_run`):
stand on an open outdoor tile with no grass or trainer in reach. It taps R four times; after each tap it reads the
message (which labels the sample on or off: no order assumed), closes it with A, checks the overworld, then snapshots
RAM idle, steps one tile out and back (timed with avatar byte +3) and snapshots again. The flag is the one byte steady
inside every sample, one value per label, different between labels, outside the text buffers (gStringVar*,
gTextPrinters, and +-0x40 around every copy of the words that tell the two messages apart: the live run found the
message's own string buffer at 0x0203B12F among 16 candidates). Inside a save block it is recorded as an offset
(`sb2.autoRun` / `sb1.autoRun`), else as `autoRun`. When the busy frames under "Enabled" are all below those under
"Disabled" with a gap wider than either side's spread (measured 5 vs 8; no base-game numbers assumed) it writes
`tile_transition_off`. An even number of taps leaves auto-run as found; any other text stops it with nothing more
pressed. A step that found nothing is recorded `pending` with its reason (it said `skipped` before).

### Rejected
- Holding a direction over a checked straight stretch: the hold can't be exact (run or walk speed, turns, a frame
  either way) so it can overshoot into a sight tile.
- A profile on/off switch (the first design): overruled by the owner.

## 3. Live checks on a TEST run

Passed (2026-11-20, Rustboro Center, Rustboro City, Route 116):
- hold 6 / release 3: a tap facing another way only turns; each further press moves exactly 1 tile, auto-run off and
  on, indoors too. With auto-run on the old hold 16 moved 2 tiles, hold 10 and 12 moved 2, hold 8 after a facing
  change only turned: anything >= 10 frames can start two run steps; 6 is safe.
- `travel_to` with auto-run on: 49 then 14 steps across the Center, the city and Route 116, a correct stop on a story
  dialogue, never `overshot`.
- R opens "Auto Run Enabled." / "Auto Run Disabled." (now in the profile); A closes it.

Still to measure:
1. **B closes the auto-run box?** (only A was tried). Not needed by the tools, which use A.
2. **Discovery.** `nuz discover seaglass-3.0-b9f4d332 --only run_state` on an open route tile, auto-run in either
   state. Safe: done with one `autoRun` candidate, `tile_transition_off` written (steps ~8 vs ~16 frames), the player
   on the start tile, in the overworld, auto-run as before (by eye: walk a tile). If pending, send its reason.
3. **set_running.** In one server session: `set_running(true)` with the state unknown, then `set_running(false)`,
   then `set_running(false)` again. Safe: done/toggled with `texts` and verified_by message (a second R only when the
   first message was the other state), the screen in the overworld after each, then done/already; the next walk
   visibly runs / walks. After discovery: `running()` source reads RAM and agrees with the screen.
4. **press_buttons R.** `press_buttons([{"keys": ["R"]}])` alone, then `running()`: on matches the message;
   `advance_dialog` closes it; a `walk_to` called with the box open fails not_in_overworld, nothing pressed.
5. **Trainer sight and grass with auto-run on** (not yet seen live): `walk_to` past an unbeaten trainer's sight line
   with no way round stops with trainer_ahead on the tile before; across an unused area's grass without Poké Balls it
   stops with encounter_at_risk on the tile before. Same with auto-run off.
6. **Ledge** with auto-run on: done, the hop one step, no `stuck`.
7. **Persistence** (with RAM discovered): does auto-run stay on across a map change, a battle, save + reload?
8. Then log the decision (D-NNN); the real run may then use `set_running`.

Code: `pipeline/exec/executor.py` (`_press`, `_land`, `_observe_step`, `run_message`, `note_text`, `running`,
`set_running`, `keys_pressed`, the walk loop), `pipeline/mcp_server.py` (`running`, `set_running`, `press_buttons`),
`pipeline/guide.py`, `pipeline/rom/doctor.py`, `pipeline/rom/discover/run_state.py`, `progress.py`; tests in
`tests/test_running.py`, `tests/test_discover_run_state.py`, `tests/test_executor.py`.

