# M5d: complete run log, ask_user, watchdog, badge-1 exit run — design

Status: approved by the user 2026-11-18 ("do everything up until before starting the exit run"). Last part of M5. Builds on the
recorder and event log (5a), the rules engine (5b) and the battle actor (M3).

## Intent
A separate writer agent will read a run's log and do the chapter cuts, the script and the storytelling. This
pipeline only has to hand it a complete, detailed log. The playing agent focuses on playing; **code** does the
logging, so logging never slows play down or depends on the agent remembering to do it.

## Decisions by the user (2026-11-18)
- The chapter split, chapter summaries and highlights leave this pipeline: they belong to the writer agent. The
  event field `chapter` stays `null`. (Supersedes the "5-chapter split" in the spec's M5 row, §6 chapters bullets
  and §10 "Chapter cuts made after each badge".)
- The playing agent's job for the story is the log itself: every event, the cast list and the screenshots.
- Key moments (a foe knocked out by us, one of ours fainting) are recorded in detail, **per hit, inside the battle
  code**, by code, never by an extra agent call.

## Goals
1. Per-hit battle records, and detailed `ko` and `faint` events.
2. `runs/<run>/cast.json`, kept by code.
3. Automatic screenshots at the listed moments, including the first entry to each map; a `screenshot` tool for
   extra shots.
4. `ask_user` and `user_answer` tools.
5. A progress watchdog.
6. `nuz check-log <run>`: lists what is missing from a run's log.
7. Exit: a real run reaches badge 1 under full Nuzlocke rules, with `nuz check-log` clean.

## Non-goals / anti-goals
- No chapter cuts, summaries, highlights or cost-per-chapter (writer agent's job).
- No logging step the agent must remember: a missing agent call never leaves a gap in the facts.
- No extra agent calls per hit or per KO. The agent's thoughts on a moment are the `reason` it already gives
  `battle_turn`; an optional `narrate` stays available but is never prompted.
- No cheats, no `nuz dev`, no save-state loads in the exit run (operator recovery only, logged, with a reason).
- Never press A/B blindly in battle; the hit recorder only reads, it never presses.

## Approaches (chosen: 1)
1. **Per hit, inside the battle actor (chosen by the user).** The actor already reads the battle text page by page
   as it advances ("X used Y!", the HP drop, "It's super effective!", "A critical hit!", "Y fainted!"). It reads
   both battlers' state at each page and closes a hit record when the next action starts. Each faint is tied to
   the exact hit or effect that caused it, including multi-hit moves, poison/burn/weather/recoil damage and a faint
   on the foe's move.
2. Per turn, by diffing state before and after the turn — rejected: guesses which hit did what when both sides hit
   or when residual damage finishes a Pokémon.
3. The agent logs moments itself — rejected by the user: slow, and gaps when it forgets.

## Design

### Per-hit records (battle actor)
- A hit record: `{turn, attacker: side+nick/species, move, target, damage, hp_before, hp_after (both sides),
  crit, effectiveness (super|not_very|immune|normal), missed, multi_hit_index, source: move|poison|burn|weather|
  recoil|item|ability|other, text}`. Side is resolved from the battle state (player vs foe name, "Wild"/"The
  opposing" prefixes as the ROM's text shows them), never guessed from order.
- All hits of a turn go into the existing `turn` event as `hits: [...]`.
- When a battler faints, the hit that caused it becomes a separate event with a screenshot:
  - `ko` (a foe fainted) and `faint` (ours fainted).
  - Both carry the hit plus the full state of attacker and target at that moment:
    - species, nickname, level, HP before/after, status, stat stages, held item, ability
    - the move's predicted damage range and KO odds from the turn's preview
    - the battle kind and the trainer
    - the agent's `reason` for that turn (copied, not asked for)
    - the turn number.
- The rules engine's `death` event (5b) stays the rules fact; it gains `cause: <faint event id>`. A `faint` of one
  of ours under Nuzlocke rules is always followed by its `death`.
- Fields the actor cannot read (e.g. ability unknown) are `null` with `unknown: [field…]`, never invented.

### Cast list (`cast.json`)
- Rebuilt by code from `events.jsonl` (a pure fold, like the ledger) after every event that touches it: catch/gift,
  nickname, level_up, move_learned, evolution, ko, faint, death, PC moves (bench/bury/unbench), party_change.
- One entry per owned Pokémon, keyed by personality: nickname, species (and evolution history), nature, gender,
  shiny, met (area, level, ball, event id), status `party|benched|dead`, level, moves, KO count, sprite references
  from `extracted/sprites/sprites.json` (front, back, shiny, icon), and `moments: [{event, kind, line}]` — catch,
  evolution, each KO it scored, its faint/death, and its first battle.
- Written atomically, like `state.json`.

### Screenshots
- Automatic (`shot` on the event): `battle_start`, `battle_end` (already), `catch`, `nickname`, `evolution`,
  `badge`, `ko`, `faint`, `death`, `ask_user`, and `map_enter` the first time the run enters a map (first visit
  derived from the run's own log).
- `screenshot(note)` MCP `[look]` tool: an extra shot as a `screenshot` event.
- Shots stay git-ignored (spec §7).

### `ask_user` / `user_answer`
- `ask_user(question, kind="puzzle"|"rules"|"other", screenshot=True)`: writes a `user_help` event (with shot),
  sends a desktop notification (best effort; failure noted in the result, never fatal), and returns
  `status: waiting_for_user` with the question id and a hint: stop pressing anything, ask the user in chat.
- `user_answer(question_id, answer)`: writes the answer to the event log and appends it to the ROM wiki
  (puzzle answers on the area's page, rules answers on a rulings page), so later runs find it.

### Progress watchdog
- Progress = first entry to a map, a new badge, a catch/gift, a story flag newly set where the profile can read
  flags. The recorder counts goals since the last progress.
- Budget: `rules.yaml` `watchdog.goals_without_progress` (default 25, my call). Over budget: every goal result
  carries `watchdog: {goals_since_progress, last_progress_event, hint: "consider ask_user"}`, and one `watchdog`
  event is written per crossing. It never stops play by itself.
- Per-goal step budgets already exist (`max_steps`); unchanged.

### `nuz check-log <run> [--json]`
Lists gaps:
- a battle with no hits
- a `ko`/`faint` missing required fields
- a fainted owned Pokémon with no `death`
- cast entries out of step with the party and PC in `state.json`
- events marked `shot` whose file is missing
- maps entered with no first-visit shot.

Exit code 1 when anything is missing.

### Exit run
- A new story, played from a new game save under the default `rules.yaml` (nickname theme set before the start).
- No cheats or memory writes; save states only by `SavePolicy`, recovery operator-only.
- The run ends at badge 1, or earlier on a run end; a run end starts a new attempt in the same story.
- Done when badge 1 is earned and `nuz check-log` is clean.

## My calls after the builder check (2026-11-18)
- **HP per hit:** the actor reads both battlers' HP from RAM when the page after a hit appears and when the next
  action starts (bars animate; the settled value wins). When no settled change can be tied to a hit (e.g. residual
  damage text before the change), the hit is kept from the text with `damage: null` and `unknown: ["hp"]`. Text
  is the record of what happened; HP is best effort.
- **Side and source:** strings that don't match the known patterns give `side: "unknown"` / `source: "other"`,
  never a guess.
- **`death.cause`:** stays the existing string; the engine adds `cause_event: <faint id>`. The recorder writes
  `faint` (from the actor's events) before the engine's after-hook runs, so the order is always faint, then death.
- **Foe item, ability, stat stages:** read from the battle structs when the profile has them; otherwise `null` +
  `unknown`. `check-log` counts a field as present when it has a value or is named in `unknown`.
- **Personality on events:** `catch`, `gift`, `nickname`, `level_up`, `move_learned`, `evolution`, `ko`, `faint`
  carry `personality` from now on. The cast fold keys on it. Old runs aren't backfilled, and `check-log` is meant
  for runs made after M5d.
- **First-visit shots:** per run (attempt), from that run's own log.
- **Watchdog progress flags:** story flags only where the profile already decodes flags (`flag_signature.json`
  for Seaglass); otherwise maps/badges/catches only. Every goal counts, failed ones included.
- **Wiki answers:** written into the ROM's llm-wiki at `roms/<id>/wiki/wiki/` (puzzle answers on
  `areas/<area>.md`, rulings on `rulings.md`), as plain appends with the event id. No ingest step.
- **Exit ROM:** Seaglass 3.0 (`seaglass-3.0-b9f4d332`), new story in `stories.yaml`.

## Left to the builder
How the actor matches text pages to hits, and how residual damage is attributed. The preview fields copied into
`ko`/`faint`. The wiki page layout for answers. The notification command. Each choice goes under "Decisions".

## Checks
Unit, against scripted battle text and RAM fakes:
- a normal hit, a crit, super effective, immune, a miss, a multi-hit, poison finishing a foe
- our Pokémon fainting on the foe's move, then `death.cause`
- cast fold over a scripted event list: catch → nickname → KO → evolution → bench → death
- first-visit shots
- the watchdog crossing
- `ask_user` with notification failure
- check-log on a complete and a gappy log

Live: a test run (pipeline-tests) with one wild battle that KOs a foe, one where a Pokémon faints (test run, cheats
allowed for setup only), then `nuz check-log`. Then the exit run.
