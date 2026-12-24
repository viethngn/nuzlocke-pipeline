# Handover: development and live play (written 2026-11-30, updated 2026-12-01 after tides-05, 2026-12-07 for M6 slice 1 and its cheat-driven live check, 2026-12-08 for the expansion 1.15.2 slice PR 1 and PR 2)

Read this first in any fresh session on this repo, whether it builds the pipeline or runs a real Nuzlocke run. It
collects the method, the rules and the lessons of tides-01 to tides-04 and fix rounds 1 to 6. Sections 2-3 and 5-7
are for live play; sections 9-12 are for development; sections 4 and 8 apply to both. The details behind each line
are in `docs/decision-log.md` (D-001 to D-401, then D-500 to D-539; next free: D-402 on main, D-540 on the expansion slice) and `docs/live-run-notes.md` (items 1 to 400). Keep this file
current: update it at the end of each play session or fix round.

## 1. Where things stand
- `main` has D-212..D-231 (fix rounds during tides-05). Branch `claude/live-run-commentary-44664c` adds only the
  stretch 9-12 notes. Suite: 3756 passed (`uv run pytest -q -m "not live"`).
- **M6 Generality (started 2026-12-06, D-359):** scope is any vanilla ROM fully onboarded, the latest
  pokeemerald-expansion, and CFRU the same. Order (D-360): vanilla Emerald, FireRed, Ruby/Sapphire, latest expansion,
  CFRU, each its own slice. **Slice 1, vanilla Emerald (D-361..D-376), branch
  `claude/vanilla-emerald-extraction-support-0e0e6f`:** spec `docs/superpowers/specs/2026-12-06-m6-vanilla-onboarding-design.md`,
  plan `docs/superpowers/plans/2026-12-06-m6-vanilla-onboarding.md`. Done: layout descriptions per base
  (`pipeline/rom/layout.py`, `pipeline/rom/data/layout_*.json`), pret symbols per SHA-1
  (`pipeline/rom/data/symbols/<sha1>.sym`, applied at onboard and again at every `nuz discover`), vanilla readers for
  tables/extract/discover/play, and `pret_tiebreak` (a live step with several candidates takes the one pret names).
  `roms/emerald-us-f3ae0881` is onboarded end to end: extraction passes, doctor 54/54 after four live rounds on test
  run `vanilla-live-1`, and the play tools were checked live, including Fly, egg hatch and doubles via test cheats
  (D-379; section 7 lists what is left).
- **Automatic onboarding (D-500..D-519, branch `claude/auto-onboarding`):** `nuz onboard --auto <rom.gba>` takes
  a ROM to play-ready with an AI agent CLI answering the judgement steps (spec
  `docs/superpowers/specs/2026-12-07-auto-onboarding-design.md`; code `pipeline/autoboard/`, section 10; commands
  section 11; README "Adding a ROM"). FireRed (M6 slice 2) waits for it (D-500). Still to do: the live runs on
  Emerald and Heart & Soul, and the template check with a different Claude model (D-510).
- **M6 expansion 1.15.2 slice (D-520..D-530), branch `claude/expansion-1-15-c0bcb1`:** spec
  `docs/superpowers/specs/2026-12-07-m6-expansion-1-15-design.md`, plan
  `docs/superpowers/plans/2026-12-07-m6-expansion-1-15.md`. PR 1 is done: engine detection, the 1.15.2 data files,
  tables and extraction. Test ROM: Pokémon Heart & Soul, id `pokemon-hns-79ee6df0`. Its extraction: 44 PASS, 0 FAIL,
  4 N/A. The N/A lines: the field-move rule (Task 10); caps (B_LEVEL_CAP_TYPE is LEVEL_CAP_NONE); sb1.vars and
  trades (they wait for a live `nuz discover`). Seaglass and vanilla extract the same as before.
- **PR 2 (D-532..D-538), branch `claude/expansion-1-15-play`:** the play side for 1.15.2. Play is on for H&S
  (`PLAY_ENGINES` has 1.15.2). What each task added:
  - Task 8 (D-532): battle RAM: the 136-byte BattlePokemon, the Volatiles decode, the renumbered weather and side bits.
  - Task 9 (D-533): moves and items: target names, effect ids, hold effects, evolution conditions, the gen configs
    (crit x2, burn 1/8, spread x0.5 / x1, catch odds).
  - Task 10 (D-534): field and state: the trainerbattle id, 6 bag pockets, 16 badge flags, encounters per time of day,
    caps after the league, field-move unlocks.
  - Task 11 (D-535..D-537): the engine-facts sweep, tile behaviours per engine, the 640-metatile layouts, sideways
    stairs.
  - Final fix wave (D-538): badge stat boosts in the preview, field moves with no YES/NO, the merged effect names, a
    `clock` step stub.
- ROM: Pokémon Seaglass 3.0, id `seaglass-3.0-b9f4d332` (pokeemerald-expansion 1.9.3, English, Emerald base).
- Story `tides`: attempts 1-2 abandoned, 3 lost, tides-04 lost at Winona, **tides-05 lost at Winona** (5 badges, 9
  dead: 3 at Norman, then a white-out to a +6 Dragon Dance Altaria; story log complete, `run_end` e009389). Next real
  run: tides-06 (same steps as section 2, with the new id). The player's lessons board
  (`roms/seaglass-3.0-b9f4d332/player-lessons.md`, git-ignored) carries the Winona and Norman lessons.
- tides-05 stretches 9-12 ran in log-and-continue mode: items 380-400 are logged, not fixed (section 7).

## 2. Starting tides-05
1. `./stop.sh` if an emulator is running (only one you started; never kill other processes without the user).
2. `uv run nuz new-run seaglass-3.0-b9f4d332 tides-05 --story tides`
3. In `roms/seaglass-3.0-b9f4d332/runs/tides-05/rules.yaml` set `nicknames.theme` to
   `"things of the sea and shore: shells, winds, knots, tides, lighthouses, ships and sea birds"`. If the run's
   `rules_hash` must match the edited rules, delete `run.json` and run step 2 again with `--adopt` (that is what
   tides-04 did).
4. `./start.sh seaglass-3.0-b9f4d332 tides-05` (mGBA 0.11 with `--script`; it waits for `bridge up`). It writes
   `.nuz/session.json`; never edit that file by hand.
5. The intro (NEW GAME, Model 1, name Marin, the starter) was played by hand for tides-04. Ask the user who plays it
   this time before pressing anything.
6. The `nuz` MCP server (`.mcp.json`, `NUZ_ROM_ID`) talks to the bridge on port 8888. If its tools say the bridge is
   down after a restart, ask the user to reconnect `nuz` in the app.

## 3. How a real run is played
- **You are the controller.** You do not play. You send an Opus player subagent (`model: "opus"`) one **stretch** at
  a time: one goal (about 250 tool calls at most), then it stops and reports. You read the report, write findings
  into the notes, and send the next stretch.
- **The player prompt carries only the goal and the run's facts.** Standard Nuzlocke play is built into the pipeline:
  the player starts with `help("rules")` (made from the run's `rules.yaml`) and the tool docs. If you catch yourself
  explaining a rule or a habit in a prompt, put it in `pipeline/guide.py` instead (with a decision entry).
- Prompt skeleton (the tides-04 stretch 22 prompt worked):
  - who it is: the player of real run `tides-05`; plays ONLY through `mcp__nuz__*` (ToolSearch "nuz", 60 results);
    no repo files, no shell; start with `help("rules")`, `get_state`, `team`, `bag`;
  - hard rules (section 4, the play part);
  - where the run stands: map and tile, badges, cap, money, party with moves and abilities, bag, the dead count,
    the next boss's team if known (`boss_info`);
  - the goal of this stretch and when to stop (goal done, healed and saved; a wipe; a tool block it cannot solve);
  - the report: what happened, deaths, catches, every tool fault with the call and result.
- **The player decides every gameplay question**, grim ones included (who fights, who is sacrificed). Never pause the
  run to ask the user about battles. The user is asked only for **puzzles**: `ask_user` from the player; you relay
  the question; the answer goes back with `user_answer`.
- **Sky Pillar's climb is the user's** (D-208): the tools take the player to Sky Pillar's door from the sea, then the
  player calls `ask_user`; the user climbs by hand (Mach Bike turns and a fall); then play goes on. Juan's gym needs
  the scene at the top.
- Run status, deaths and the event log are kept by the tools. `uv run nuz check-log <run>` checks the log is
  complete for the comic writer.

## 4. Guardrails (never break)
**Legal and data**
- Never track, copy or commit ROMs (.gba), battery saves (.sav/.srm), save states (.ss*), patches. Everything else
  (extracted data, wiki, docs, sprites) may be tracked. `tests/test_no_rom_tracked.py` guards this.
- Never put the user's name, email or personal details in an external request.

**Play**
- Real runs: no cheats, no save-state loading, no reloading a save. No MCP tool loads a state. `nuz recover` is the
  user's operator command only.
- A fainted Pokémon is dead: `bury` it at once. Losing or a white-out ends the run.
- Never press A or B blindly in battle; never press A on a prompt you cannot identify: `look` first.
- A refusal (`rule_blocked`, `encounter_at_risk`, `not_counted`, `cap_unknown`) is the rule working: never work
  around it with `press_buttons`.
- Every catch and gift gets a unique nickname on theme; never answer No at the nickname prompt.
- Never edit `.nuz/session.json`. Never play on old real runs (`tides-01`…`tides-04`, `run-001`).

**Tests and cheats**
- Cheats only on test runs (story `pipeline-tests`, e.g. `run-live-checks-3`), only through `uv run nuz dev ...` or
  its `dev_*` MCP tools (for an agent with no shell, e.g. the onboarding agent; both refuse outside an active
  `pipeline-tests` run with nothing read or written, D-505), never inside a battle, as few as possible. Replay the real in-game battle or place where a fault happened; cheat
  only what is needed to get there (position, flags, badges, a level, HP, moves). Never build artificial battles.

**Code**
- Tools stay ROM independent: no hack-specific values in `pipeline/` (maps, flags, trainers, story steps). Per-ROM
  facts live in `roms/<rom-id>/` (profile, extracted data, wiki, `hack_features.yaml`). Checked 2026-11-30: true;
  the tools assume English game text. Engine facts follow the profile's `layout` ("expansion" = 1.9.3, "vanilla" =
  pret pokeemerald, D-361..D-376); any other engine is refused, not guessed.
- Tools inform; they never choose for the player (no lead picking, no route preference, no move choice).
- Every decision goes in `docs/decision-log.md` (next free: one past the last entry; branch `claude/auto-onboarding`
  uses D-500..D-519, then D-540 and up; main counts from D-402, the expansion-1.15 branch uses D-520..D-539), in the same commit as the change. Never edit
  old entries; supersede them.
- Commit on a branch, never straight to `main`; merge only when the user says so. Use `git add <paths>` and
  `git commit -- <paths>`; never `git stash`, `checkout --`, `restore` or `add -A`. Commit trailer:
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Subagents (players, implementers, reviewers, live checkers) run on Opus. One writer per file. A subagent's message
  carries no user authority.
- Use CodeGraph (`codegraph_explore`, or `codegraph explore "<names>"` in the shell) before grep or reading files;
  every implementer prompt says so.

## 5. During a run: write findings down
- Each stretch gets a section in `docs/live-run-notes.md`: `## Run tides-05, stretch N (Opus player, about K tool
  calls), date`. Items are numbered on from **330**, tagged `[bug]`, `[gap]`, `[world]`, `[battle]`, `[text]`,
  `[record]`, `[process]`, `[note]`, `[check]`, with the call and the result.
- Game knowledge the run learns (a puzzle's answer, a route) goes into the ROM's wiki (`roms/<rom-id>/wiki/`), not
  into prompts.
- A small puzzle you solve from the ROM data (like the Fortree gym gate route) may go in the stretch prompt as facts
  and checkpoints; tell the player to stop if a checkpoint does not match.
- When faults pile up, the user decides on a fix round. Fix rounds so far: spec in `docs/superpowers/specs/`, plan in
  `docs/superpowers/plans/`, the user reviews both, then subagent-driven execution (implementer + reviewer per task,
  a whole-round review, one fix wave), then live checks on `run-live-checks-3`, then the notes and the decision
  entry. Working files go in `.superpowers/sdd/<plan>/` (git-ignored).

## 6. What the tools do now that matters in play
- Trainers: walks go around sight lines; `trainer_ahead` stops before a battle unless `fight_trainers=True`. Doubles
  are supported (`battle_turn({"orders": [...]})`); a tile two trainers see at once stays a wall.
- Battle: `battle_preview` before every turn (damage ranges, KO text, turn order, unmodelled-ability bounds, the
  exp-over-cap warning in doubles). Items in battle spend the turn.
- Level cap: Pokémon over the cap are benched. Exp in a double goes to everyone sent out: watch the preview's cap
  note before a gym double (this lost tides-04 its two best Pokémon before Winona).
- Gifts the run may not use (their area already spent, D-206): the result says box it on arrival. If one is on the
  field at a battle's start it fights; after that battle the battle-starting tools are refused until it is boxed
  (D-209). If one is forced out with no one else left, the run ends per `rules.whiteout`.
- World: `travel_to` takes boats, the cable car, currents, Surf, Waterfall, Dive (A to dive, B to come up), straight
  Mach Bike lines, and rotating gates. Cracked floors and holes are walls on foot; a hole named as the walk's goal is
  dropped through on purpose. `area_info` shows `reachable_now` for the first Briney boat.
- `press_buttons`: the first tap of a new direction only turns the player; check position with `get_state`. On a
  profile with no RAM symbols yet (onboarding) it still presses and returns `frame` with `state_unread` (why the
  state could not be read) instead of an error; `screenshot` works there too (D-505).

## 7. Open items (not fixed; the player may meet them)
- Vanilla Emerald (M6 slice 1): Fly, egg hatch, a trainer double battle, the TM/HM, Berries and Key Items pockets,
  box slot size and the battle's "Delete a move?" path were checked live with test cheats (D-379). Still open: the heap
  fields `gMoveForgetCursor`, `sStorage.menuItems` and `sChooseBoxMenu.curBox` have no pointer + offset (no step fills
  them; readers re-verify and refuse); `mode:fly_map` and a title mode are not discovered (the title screen reads mode
  "unknown"); `nuz dev warp` needs `load_map` (the doctor names it under `dev_warp`, D-505; the step asks which way a warp one step away is and walks into it itself, so it is a pressing step, D-515); extraction leaves item `effect` empty, secondary ids and egg groups unwritten, trainer nature
  and ability null, Pichu (Mystery Gift) and the Battle Frontier Sudowoodo unextracted. A killed discover step stays
  "running" in `discovery.json` until re-run. The mart counter check is a shortcut (D-375).
- From tides-05 (details in live-run-notes): 355-361, 364, 375-378, and the log-and-continue batch 380-400. Most
  important: 385/386 (an evolution right after a catch has no tool and goes unlogged; the cast drifts), 396
  (`battle_turn` runs every Rollout-locked turn in one call), 380/381 (Petalburg Gym's prompt doors: no tool passes
  them), 393 (the exp-share line in the preview misread; show each participant's share), 391 (moves unread after a
  switch-in in a double), 392 (no pointer to the nearest water), 382, 383, 387/399, 388, 389, 394, 397, 398.
- Live checks still pending: 344's start menu with a yes/no before the Pokédex; the item-watch fix (benched target,
  status cure, doubles).
- 320: a Truant Pokémon that comes in after a faint loafs on its first turn; the preview says it acts (safe side).
- 322: the Briney ride stop can still say "may not be offered yet"; the Groudon/Kyogre tile listed as
  `unknown_effect`; the grid drew a trainer on Route 110 (10,19) where nobody stands.
- 326: at Sky Pillar's closed door the stop says "pick a tile next to it", not `ask_user` (the guide says ask).
- 327: a `no_path` upstream of a current names the wrong place (a Slateport story gate).
- 328: never seen live: a hole drop, the boat flag at a brand-new game, a forced unusable gift, a dash that changes
  map.
- 329: small ones (hole text, a nickname yes refused out of battle with only unusable gifts alive, Acro Bike get-on,
  `nuz extract --only` truncating the extraction report: always run a full `uv run nuz extract <rom-id>`, a Route
  117 script misread).

- Heart & Soul (`pokemon-hns-79ee6df0`, expansion 1.15.2, PR 2 of its slice):
  - Play is on. A live `nuz discover` is still needed; the auto-onboarding session runs it. It must confirm:
    - SaveBlock1 (`sb1.pos` 4, `sb1.location` 8 after the saveVersion shift; flags, vars, money, party 0x23C, bag
      0x564) and SaveBlock2 (encryptionKey, prior 0xAC; playerName).
    - Flags on a save with badges: badge flags 0x880-0x88F (write a `flag_signature.json`), received-HM flags 0x1F5
      and 0x1F7, Exp. Share 0x968, the running flag.
    - Bag: 6 pockets (Items, Medicine, Poke Balls, TM/HM, Berries, Key Items), the bag screen's tab order,
      `balls_pocket`, gBagPosition.pocket.
    - Battle RAM: gBattleMons stride 136, status1 0x50, Volatiles 0x54, otId 0x80; the Volatiles conditions (Sky Drop
      is semiInvulnerable 5); gBattleWeather bits, Tailwind at side bit 4, gFieldStatuses, gBattleTypeFlags, the turn
      counter.
    - Battle prompts and text waits, including the swap-into-party prompt after a catch with a full party; doubles
      target screens (a single-target move keeps the picker) and whether wild doubles happen.
    - Trainers: the trainerbattle id at +3 on a real trainer; trainer sight with the follower present.
    - The clock (gLocalTime / gTimeOfDay): no step reads it yet.
    - Overworld: a live decode of a 640-metatile layout, the follower object (0xFE), the surf bit, the `creeping`
      bit 7 in runningState.
    - Walking: sideways-stairs landings (Routes 31, 42, 49, 50), slow movement on stairs, stair warps, the water north
      arrow warp, north-blocked grass and cave, the Bike (Acro, no tricks).
    - Field moves with no YES/NO, Waterfall's "done" on the first climb tile, a battle right after Rock Smash, the
      party-menu unlocks (Flash 1, Surf 4, Fly 5, Dive 7, Waterfall 8), Rock Smash and Headbutt encounters.
    - Mart sell divisor (expected 2), the PC, menus, naming, egg hatch, learn move, field poison, a real catch throw,
      the WRAP id 13.
  - Encounter odds are per time of day (D-534): `area_info` shows each time's table. The clock is not read: `time_now`
    is null. The `clock` step is only a stub (D-538); build it to read the time.
  - Map layouts by version: H&S has 640 primary metatiles (`layoutVersion`, D-536). Sideways stairs land diagonally;
    walks and `step` model it, but no live walk has checked it yet (D-536, D-537).
  - Badge stat boosts (Gen 3): Attack x1.1 from badge 1, Sp. Atk from badge 7. The preview uses them; with badges
    unread they are in `could_be_up_to`. Defense, Sp. Def and Speed boosts are not modelled (safe side, D-538).
  - Cut, Rock Smash, Strength and Waterfall run on A with no YES/NO. travel_to handles Cut, Rock Smash and Waterfall,
    and checks the Rock Smash encounter first; Strength boulders are walls for planning. The rock_smash table is also
    Headbutt trees' (`area_info` `rom_note`). `interact` on a tree or a rock starts that encounter with no stop.
  - Decided (D-539): when the gym order is free, the cap is the lowest cap among the unbeaten gyms of that run of
    badges (before or after the league), from the owned badge flags; a count alone or unread badges keep badge-flag
    order. Still open, for the user: the cap after badge 16 (today it stays at 69).
  - Red is not read as a boss. The order of gyms 5-7 is not confirmed (three trainers each).
  - The Mach Bike and Dive gates are closed on purpose: H&S has no Mach Bike and no Dive HM.
  - After a re-extract, restart the MCP server: the mechanics, behaviour and map-format caches keep the old data.
  - Every vanilla re-extract drops the "pret symbols" evidence line from the Emerald `profile.json`. This is older
    than the slice: the battle_script step replaces the Symbol's evidence instead of adding to it. Restore the file
    with `git show HEAD:roms/emerald-us-f3ae0881/profile.json > roms/emerald-us-f3ae0881/profile.json`.

## 8. Techniques that worked (for fixes and checks)
- Live checks run the tools from a `git archive HEAD` snapshot with a small driver, on a test run. Run the snapshot
  with `PYTHONPATH=.`, or `uv run python` imports the live package and the check proves nothing (item 307).
- Measure, then write the profile: unknown RAM bits are polled read-only on the test run and written to
  `profile.json` with an evidence line in `profile_report.md` (e.g. underwater bit 0x10, Mach bit 0x02).
- Cite the engine source for every game rule a fix relies on: pokeemerald-expansion tag 1.9.3 for Seaglass,
  `.scratch/exp1152` (1.15.2) and `.scratch/hns` for H&S.
- Each fix gets a test that fails without it; full suite green before each commit.
- `./stop.sh` at the end of every live session.

## 9. What the project is (for development)
- Goal: Claude plays Nuzlocke runs of English Gen 3 GBA ROM hacks in mGBA at the level of goals ("travel to X",
  "fight this turn"), not button by button and not by vision. Code steps, tracks state and writes an event log.
  A separate comic writer (not in this repo) turns each run's log into 4-page comics per story step; this repo only
  exports the log and visual reference assets (sprites, cast, location shots).
- Design: `docs/superpowers/specs/2026-11-14-nuzlocke-pipeline-design.md`, then one spec per fix round.
- Per ROM: a living wiki (`roms/<rom-id>/wiki/`, llm-wiki layout) reused across runs; gyms, trainers, Pokédex,
  moves, items and areas come from `nuz extract` and `nuz wiki`.

## 10. Code map
- `pipeline/bridge/bridge.lua`: runs inside mGBA (`--script`), answers JSON over port 8888 (reads, writes, presses).
  `pipeline/emu/client.py` talks to it. `pipeline/launch/` is `start.sh` / `stop.sh`.
- `pipeline/mcp_server.py`: the `nuz` MCP tools the player uses. `pipeline/guide.py`: `help()` topics and the
  server's instructions, made from the run's rules (the player briefing lives here, not in prompts).
- `pipeline/state/`: reading RAM (party, bag, PC, slots). `pipeline/rom/`: the ROM side: `identify`, `onboard`,
  `profile`, `discover/` (live RAM discovery), `tables.py`, `extract/` (maps, trainers, encounters, scripts, world
  graph, reach), `sprites/`, `wiki/`, `doctor.py`.
- `pipeline/world/`: map data, tile behaviours, the world graph, gates, reach. `pipeline/exec/`: the executor and
  the goal tools (navigator, travel, field moves, menus, items, PC, mart, save, grind, hatch, naming).
- `pipeline/battle/`: battle reading, preview (with the local `@smogon/calc` in `pipeline/calc/`), actions,
  doubles, catching, learning moves, the hit log.
- `pipeline/nuzlocke/`: the rules engine, the run ledger, level caps, families, lookups (`area_info` and friends).
- `pipeline/run/`: the event log recorder, saves, cast, recap, `ask_user`, `check-log`.
- `pipeline/dev.py`: `nuz dev` cheats (test runs only); `dev.cheat` runs one and logs it, shared by `nuz dev` and
  the `dev_*` MCP tools (group `[dev]`, `help("dev")`; kept out of the server instructions, so the player's context
  does not grow). `pipeline/cli.py`: the `nuz` command.
- `pipeline/autoboard/`: automatic onboarding (`nuz onboard --auto`): `driver.py` runs the phases (`PHASES`; each
  `phase_<name>(ctx) -> bool`: `static`, `launch`, `intro`, `discover`, `story_order`, `doctor`, `report`;
  `static` is the base check, `pick_layout` by table strides, onboard, tables, extract), `state.py` keeps
  `roms/<id>/onboarding/state.json` so a re-run resumes, `agent.py` runs the AI agent (`PRESETS` `claude` and
  `codex`, `agent_command` picks `--agent`, `NUZ_AGENT`, `.nuz/agent.json`, `claude`; `ask_agent` reads the last
  `ANSWER:` line (backticks, `**`, `>` around it allowed), one retry with a format reminder; the agent runs in its
  own process group, killed on timeout (default 3600 s, D-515); D-504, D-506, D-510, D-513). `live.py` has the live phases: `launch` (test
  run `autoboard-1`, story `pipeline-tests`, relaxed rules written into its rules.yaml by `relax_rules` (D-546), mGBA via
  the launcher; a relaunch loads the run's newest save state),
  `intro` (the agent plays to the overworld and saves in game), `discover` (`discover()` with `agent_ask`
  answering, one retry) and `flag_signature` (D-507). `story_order.py`: the agent orders the areas from
  `roms/<id>/docs/`, the driver checks the ids, writes a confirmed `area_order` (`by: agent`, `evidence`: the
  transcript) and re-extracts; a bad list twice is a skip with a note, an extract failure a stop; an order a person
  confirmed (`by` not `agent`) is kept (D-508, D-513). `run()` refuses a ROM dir with profile data and no
  `onboarding/state.json`; a `SystemExit` in a phase is a stop with a report (D-513). `brief.md` is the onboarding brief every agent prompt starts with (rule refusals are never worked around; a
  `not_discovered` screen may be got through with `press_buttons`; leave no unrelated prompt open, D-515; reach a state with the `dev_*` cheats first and play only what
  no cheat does, D-550).
  Each agent call's transcript: `roms/<id>/onboarding/calls/<n>-<kind>.txt`. `phase_doctor` (driver.py) loops
  `doctor.diagnose` until every play tool is ready (`dev_*` tools and `unverified` items never block): each named
  discover step runs `--only` with the agent told the row's `when` (a step that asks nothing and finds nothing gets
  `SETUP_ASK`, then one more run in the same attempt, D-549), two attempts per step (`State.attempts`
  `doctor:<step>`; a step that returns without finding anything, status pending or skipped in `discovery.json`, is
  noted "attempt N found nothing: <reason>", not "done", D-515), and each `nuz extract`/`nuz tables` fix runs once (D-509); a tool missing only what no step
  fills (`doctor.NO_STEP` except `mechanics:engine`, `report.needs_person`) is not waited on (D-513). `report.py`: `write_report` writes the
  tracked `roms/<id>/onboarding_report.md` (phases, doctor summary and tools not ready, unverified, cheats from
  `runs/autoboard-1/events.jsonl`, agent calls, story order, agent and model, notes) on every stop and as the last
  phase; a phase that raises is a stop too. Its paths are relative to the repo root (it is tracked).
- Per ROM (`roms/<rom-id>/`): `profile.json` (+ `profile_report.md` evidence), `extracted/`, `hack_features.yaml`,
  `stories.yaml`, `wiki/`, `docs/`, `runs/<run-id>/` (`rules.yaml`, `run.json`, `events.jsonl`, `state.json`,
  `cast.json`, `saves/` and `shots/` git-ignored).
- `roms/emerald-us-f3ae0881/`: vanilla Emerald, fully onboarded (M6 slice 1); runs can start on it.
- `pipeline/rom/layout.py` + `pipeline/rom/data/layout_{expansion_1_9_3,pokeemerald}.json`: struct offsets per base.
  `pipeline/rom/symbols.py`: pret symbols, `PRET_ALIASES`, `PRET_SIZES` (a repeated local taken by its struct size, D-547), `pret_tiebreak`. Engine data files per layout:
  `engine_data(name, layout)` in `pipeline/rom/engine.py`.
- `pipeline/rom/engine.py`: engines and their data. `EXPANSION_LAYOUTS` lists each expansion version with files.
  `engine_data` names the base data file; `load_engine_data(name, profile)` reads it with the ROM's patch merged in.
  `engine_patch` reads the patch, `merge` merges it. `has_engine_files` says if a version has files.
  `PLAY_ENGINES` lists the engines whose play constants are ported (the doctor gates the play tools on it).
- `pipeline/rom/layout.py` `engine_of`: the engine from the ROM's RHH header. `tables.from_layout`: true for an
  expansion ROM on a newer version with its own files (offsets come from its layout).
- `pipeline/rom/data/expansion_1_15_2_*` and `layout_expansion_1_15_2.json`: the 1.15.2 base files (upstream only).
  `scripts/gen_engine_data.py` makes them from the source tree.
- Per ROM: `engine_patch.json` (the hack's changes to its engine's base files) and `anchors.json` (keys:
  `region_map_names`, `trainer`, `wild`, `story`, `method_notes`).

## 11. Commands
- Tests: `uv run pytest -q` (about 1 minute; live tests are excluded by default). Live tests: `uv run pytest -m live`
  with an emulator running. The calc tests need `npm ci --prefix pipeline/calc` (start.sh does it).
- Re-extract after a data change: `uv run nuz extract seaglass-3.0-b9f4d332` (always the full extract, never
  `--only`, see 329), then commit only the changed files under `extracted/`.
- What a ROM still lacks: `uv run nuz doctor <rom-id>`. New ROM: `nuz onboard`, `start.sh`, `nuz discover`,
  `nuz tables`, `nuz extract`, `nuz wiki` (README "Adding a ROM"); read every `general` decision and the `rom:*`
  decisions for the same base first. Automatic: `uv run nuz onboard --auto <rom.gba> [--agent claude|codex|<cmd>]`
  (exit 0 done, 1 stopped with `roms/<id>/onboarding_report.md`, 2 refused while a real run is in
  `.nuz/session.json`, on a ROM dir with profile data and no `onboarding/state.json`, or with `--layout`; re-run to
  resume; it starts mGBA itself (`./stop.sh` when done); D-506, D-507, D-508, D-509).
  The agent: `--agent`, else env `NUZ_AGENT`, else `.nuz/agent.json` `{"command": "..."}` (git-ignored), else the
  preset `claude` (`claude -p --model sonnet ...`, D-503). `codex` is written from Codex's docs, not tested live.
  A template takes `{mcp_config}`, `{rom_id}`, `{model}` (always `gpt-5-codex`, the `codex` preset's), `{repo}`; the
  model is in the command, so another model is another command (README "Adding a ROM" has an Opus example). A resume without `--agent` keeps an earlier
  run's `--agent` (`state.agent`).
  Afterwards a person reviews `area_order` (the agent's order and its evidence) and sets `profile.verified` (D-510).
- YouTube videos (D-620): `uv run nuz ui <rom-id> <run-id> [--replay] [--auto-stop]` serves the overlay on
  `http://localhost:8765/overlay`, recorded by OBS into the long video; `uv run nuz short` cuts a HyperFrames Shorts
  project out of a recording. OBS setup, start order, auto stop and Shorts are in `docs/recording.md`.
- Cheats on a test run: `uv run nuz dev <cmd>` (give-item, set-flag, set-var, set-badges, warp, set-party-mon, ...);
  over MCP the same cheats are `dev_<cmd>` (`dev_give_item`, `dev_warp`, ...), returning `result` done, refused or
  failed.

## 12. How development is done here
- **Flow:** the user names the work. Brainstorm (questions one at a time, options with a recommendation) → a spec in
  `docs/superpowers/specs/` → a plan in `docs/superpowers/plans/` → **the user reviews the plan** → execution, usually
  subagent-driven (one Opus implementer per task, one Opus reviewer per task, a whole-round review, one fix wave) →
  live checks on `run-live-checks-3` → notes, decision entry, a closing report → the user decides to merge.
- **Working files:** `.superpowers/sdd/<plan>/` (git-ignored): ledger `progress.md`, briefs, reports, reviews. Keep
  them until the user decides on the merge. Implementers write a report file and return only status, commits, a test
  line and concerns.
- **Rulings:** while a plan runs, decide small open questions yourself and write each in the ledger as
  `Ruling: what — why — cost if wrong`. Ask the user only about what changes what gets built, a merge or push, or
  anything risky. The closing report lists every ruling with its cost if wrong.
- **Audits:** whole-repo audits live in `docs/audits/<date>/`; their findings become fix items like live-run notes.
- **Talking to the user:** very simple English, short sentences. End each reply with one or two lines on what was
  not checked and the risk (ponytail mode "full"). When asking, give options with your recommendation first. Use
  they/them for the user. Plans always go back to the user for review before building.
- **Code style:** the smallest change that fully works; reuse what exists; a test that fails without each fix;
  `shortcut: <limit>, <when to upgrade>` comments for known limits; cite the engine source for game rules (1.9.3;
  for 1.15.2 `.scratch/exp1152`).
- **Where the next work likely is:** the open items in section 7, and whatever tides-05 finds; M6 slice 2 is
  FireRed (a new base: its layout JSON, symbols file, script and battle data files; read D-359..D-376 first). Every
  change must keep both layouts working: the vanilla tests (`tests/test_*vanilla*`) and Seaglass's byte-identical
  extraction are the guards.
- **Onboarding a vanilla ROM** (what slice 1 found): a new game has no Poké Balls until the first rival battle, so
  `battle_bag`, `bag` and `mart` run after it; `flags` needs `roms/<rom-id>/flag_signature.json` (hand-written, or `--auto`'s; when it matches several places
  the step asks the player to stand at an unpicked item ball, reads memory, then asks for the pickup and the item's name, and keeps the place where only that ball's flag turned on, D-519/D-540); a lone candidate outside its vanilla prior's memory region (EWRAM/IWRAM) stays pending (D-541); Heart & Soul has `roms/pokemon-hns-79ee6df0/guide.sym` (built from source, addresses a few bytes off): a tie-break hint only (D-545);
  `naming_screen` takes about 13 minutes and needs a freshly opened keyboard; `field_menus` needs open ground (the
  player must turn in place). Playing agents run on Sonnet (the user's call).
- **Onboarding a new ROM now** starts with `nuz onboard --auto` (README "Adding a ROM"). Read
  `roms/<id>/onboarding_report.md` when it stops; the transcripts in `roms/<id>/onboarding/calls/` show what the
  agent saw and said. Fix the cause, then re-run to resume. The manual path (`nuz discover`, `nuz doctor`) still
  works for any step.
- **Adding a new expansion version:** make the base files with `scripts/gen_engine_data.py` from the upstream tag.
  Then make the hack's patch with `--base`. Hack facts go in `engine_patch.json` or `anchors.json`, never in
  `pipeline/`. ROM tests skip without the ROM: link it under `roms/<rom-id>/rom/`.
