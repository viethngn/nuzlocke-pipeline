# Running in the walker (2026-11-20)

Owner: "there's a run mechanic to go faster. Consider to use it, too?" Seaglass 3.0 (pokeemerald-expansion 1.9.3)
toggles auto-run with R (D-026); other hacks hold B (running shoes) or ride a bike.

## 1. Findings

### How the walker moves today
- Every walk goes through `Executor.walk_to` (travel_to, find_encounter, heal_at_center, PC, mart all call it). One
  press per planned tile: `_press` = `KeyPress(dir, hold=16, release=2)`, one bridge `press` request that returns
  after 18 emulated frames (the Lua `DEFERRED.press` ticks once per frame). Then `_await` reads state: 2 round trips
  (`read_many`, then `batch(ping, read_ranges)`), answered on socket receive, not per frame, so about 1 to 2 frames.
  It advances only after a map change or a lock. So a tile costs about 19 to 20 frames (~0.33 s at 1x) and 3 round
  trips; the time is almost all the key hold.
- Before each press the loop checks the NEXT planned tile only: trainer sight (`sight`, `walls`), then
  `encounter_at_risk` grass. After the press, `after_press` stops on battle, dialogue, script lock, warp, map change,
  faint. D-028 accepts a position further along the path as progress (`test_autorun_two_tiles_counts_as_progress`).
- `_settle_step` waits 20 frames at the end of a walk, only on an encounter tile.
- Step counts (`steps`, `max_steps`, `step_budget`, `PACE_STEPS`, travel's route estimates) count presses, not
  frames: unchanged by running. No code counts tiles for repels or egg steps (the repel counter was never located).
  Discovery's `core.step_dir` (hold 16, release 6) is test-run only.

### What running changes in the game (expansion 1.9.3, from the base's known source; Seaglass not checked)
- A walk step is 16 frames, a run step 8 (2 px/frame). A turn in place is 8 frames.
- A step starts when a direction is held on the frame the player is free; a held key at the step's last frame chains
  the next step. So a hold of N frames can cover several steps.
- **Hazard today:** with auto-run ON and `mechanics.run` unset, the 16-frame hold crosses one run-step boundary:
  2 tiles per press. The second tile skips the sight and encounter_at_risk checks. Keep R unpressed on real runs
  (`press_buttons` allows R) until this ships.
- Running does not change wild encounter odds (only bikes, flutes and abilities do in Gen 3 code), trainer sight,
  or per-step counters (repel, egg, poison). Not confirmed on the Seaglass ROM.
- Where running is refused: map header `allowRunning` (expansion `OW_RUNNING_INDOORS` lets you run indoors at
  GEN_LATEST) and no-run metatiles (`MetatileBehavior_IsRunningDisallowed`). On those tiles the player walks at
  16 frames. Seaglass's setting is unknown.
- Auto-run state: its storage (a flag or a save-block byte) is Seaglass's own code, not in vanilla expansion
  1.9.3. Not known offline whether it persists across maps, saves or battles. `gPlayerAvatar.flags` bit 7
  (PLAYER_AVATAR_FLAG_DASH) is a candidate "this step ran" bit; unverified.

## 2. Options
- **(a) One short press per tile in run mode.** Hold 6 (< one 8-frame run step), release 3: at most one step per
  press, whatever the speed. Every per-tile check stays exactly as it is. Cost: on a walk-speed tile a press made
  while the last step is still landing is lost; it is retried once (not counted as a wall). Gain: about 10 frames
  instead of 18 per run tile (about 45%); a 50-tile travel_to saves about 7 s at 1x. Map fades are unchanged.
- **(b) Hold over a checked straight stretch, then read the position.** Faster, but the hold time can't be exact
  (run or walk speed, turns, ±1 frame), so it can overshoot into a sight tile. A held direction or B during a
  script's message moves a yes/no cursor or answers it. Rejected: it breaks "every stop is exact".

## 3. Recommendation: (a), built and OFF
Profile `mechanics.run = {kind: hold_b | auto_run_toggle | none, key, evidence}`. Unset (Seaglass today) keeps the
16/2 walking press. `hold_b` adds the key (B) to each short press. `auto_run_toggle` sends a short press only; the
executor never toggles R. Short presses are safe whether auto-run is on or off; only the speed depends on it.
Code: `pipeline/exec/executor.py` (`_run`, `_press`, the retry rule, `_settle_step` lets a walk-speed last step land
off encounter tiles); tests in `tests/test_executor.py` (`test_run_*`, `test_hold_b_*`, `test_auto_run_*`).

Risks: B held for 6 frames while a message opens could speed its text (hold_b only); a real wall costs one more
press in run mode; a lost-press pattern on walk-speed tiles makes those tiles slower than today (about 24 frames).

## 4. Live checks before setting `mechanics.run` (test run only)
1. On an open straight route, auto-run OFF: `press_buttons` Right hold 32: 2 tiles. Press R, then repeat: 4 tiles
   confirms R toggles running at 8 frames per tile.
2. Run ON: Right hold 6 / release 3 ten times: exactly 10 tiles, one per press, never 2.
3. Same indoors and on a no-run tile: still at most one tile per press; count the lost presses.
4. Does auto-run stay on after a map change, a battle, save + reload? Read `gPlayerAvatar.flags` bit 7 while running
   and walking (candidate state read).
5. Set `mechanics.run: {kind: auto_run_toggle, key: R}` on the test profile and run `walk_to`/`travel_to` past a
   trainer's sight line and into unused grass: interrupted/trainer_ahead and encounter_at_risk stop on the same
   tiles as with it unset; `find_encounter` still starts a battle; `interact` right after a walk works.
6. Then log the decision (D-NNN) and set it on the Seaglass profile.
