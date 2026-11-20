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
- Look tool `running()` -> `{available, kind, key, on, source}`, like `exp_share()`:
  - hold_b: `on` is the player's `set_running` choice (every walked step then holds B with the direction).
  - auto_run_toggle: from RAM when `symbol autoRun` + `layouts.AutoRun {mask, on}` are discovered; else from the last
    timed one-tile step on foot (landed within 12 frames of the press start: ran; else walked: off, or not allowed
    there); else `on: null` with why. A key press of the toggle through `press_buttons` makes a timed state stale.
- Act tool `set_running(on)`, like `set_exp_share`: hold_b: done/set, nothing pressed. auto_run_toggle: done/already;
  refuses with nothing pressed when the state is unknown (`state_unknown`: a blind tap could turn it the wrong way),
  off the overworld, kind none or unknown; else taps the key once and reads back: done/toggled (RAM), failed/unverified
  (RAM unchanged), or done/pressed (timing only: expected until the next walked step confirms it).
- The guide says running is the player's choice, does not change encounters or trainer sight as far as known, and the
  walk tools stay exact either way.

### Discovery (test runs only)
`nuz discover <rom> --only run_state` (`pipeline/rom/discover/run_state.py`; `discover` calls `require_test_run`):
stand on an open outdoor tile with no grass or trainer in reach. It steps one tile out and back, timing the step with
avatar byte +3, taps R, records snapshots, steps out and back again, taps R again: the byte that changed with the first
tap, stayed put while idle and walking, and came back with the second, is `autoRun`; the faster steps say which value is
on. It writes `layouts.PlayerAvatar.tile_transition_off` and `symbol autoRun` + `layouts.AutoRun`. Not run yet.

### Rejected
- Holding a direction over a checked straight stretch: the hold can't be exact (run or walk speed, turns, a frame
  either way) so it can overshoot into a sight tile.
- A profile on/off switch (the first design): overruled by the owner.

## 3. Live checks on a TEST run before the real run relies on this
Until they pass, the real run walks with the short press and a fixed landing wait (exact by the base game's rules
above, but those rules are unconfirmed on Seaglass), `running()` reads `on: null`, and `set_running` refuses.

1. **The short press moves one tile.** Auto-run OFF, on an open straight route, facing right: `press_buttons`
   `[{"keys": ["Right"], "hold": 6, "release": 3}]` ten times with `get_state` after each. Safe: x grows by exactly 1
   per press. Then press R and repeat: still exactly 1 per press, never 2.
2. **A tap facing another way only turns.** Facing down, one `Right` hold 6 / release 3: safe if position is unchanged
   and facing reads right; the next press moves one tile.
3. **The walker with auto-run ON and OFF.** For each state (toggle with R via `press_buttons`): `walk_to` a tile 6
   tiles away on a route: done, `steps` = tiles + turns, never `overshot`. `walk_to` past an unbeaten trainer's sight
   line with no way round: `interrupted/trainer_ahead` with the player on the tile before the sight tile (read
   `get_state` pos), no battle. `walk_to` across an unused area's grass with no Poké Balls (or a hurt lead):
   `interrupted/encounter_at_risk` on the tile before the grass. Then `find_encounter` still starts a battle, and
   `interact` right after a walk works.
4. **Indoors and on no-run tiles.** Same as 1 inside a building and on a no-run metatile with auto-run ON: still one
   tile per press; note whether steps are walk speed there (then the timed state reads "walked" there: expected).
5. **Ledge.** `walk_to` down across a ledge with auto-run ON: done, the hop counted as one step, no `stuck`.
6. **Discovery.** `nuz discover seaglass-3.0-b9f4d332 --only run_state` on the open route. Safe: it reports `autoRun`
   with one candidate, `tile_transition_off` written, steps ~8 vs ~16 frames, and the player back on the start tile
   with auto-run as it was (check with `running()` and by eye).
7. **The tools.** `running()` after discovery reads the same on/off as the screen (run speed). `set_running(true)`
   then `set_running(false)`: done/toggled each time, verified_by ram, and the next walk is visibly running / walking.
   Does auto-run stay on after a map change, a battle, save + reload? (`running()` before and after each.)
8. Then log the decision (D-NNN) with the results; the real run may then use `set_running`.

Code: `pipeline/exec/executor.py` (`_press`, `_land`, `_observe_step`, `running`, `set_running`, `keys_pressed`, the
walk loop), `pipeline/mcp_server.py` (`running`, `set_running`, `press_buttons`), `pipeline/guide.py`,
`pipeline/rom/doctor.py`, `pipeline/rom/discover/run_state.py`; tests in `tests/test_running.py`,
`tests/test_discover_run_state.py`, `tests/test_executor.py`.
