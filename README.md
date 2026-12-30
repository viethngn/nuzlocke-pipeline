# nuzlocke-pipeline

An AI plays Pokémon Nuzlocke runs by itself. It thinks in goals; code presses the buttons, keeps the rules and writes down every step.

## The idea

![A loop: the AI picks a goal, code plays it out, the game answers, a referee checks the rules, the AI gets a report and plans again. Every step writes to a run diary that becomes comics and videos.](docs/diagrams/concept-loop.png)

## Architecture

![The player agent sends goals to the nuz MCP server. Each call passes the rules engine and recorder, then the play engine, which drives the game in mGBA through a Lua bridge. A ROM toolkit prepares per-ROM data, and the run log feeds stories and video.](docs/diagrams/architecture.png)

The sources are `docs/diagrams/concept-loop.html` and `docs/diagrams/architecture.html`. After an edit, export each one again as a PNG with the same name.

## Starting a session

```
./start.sh <rom-id> [run-id] [--recover --reason "why"]
./stop.sh
```

`start.sh` launches mGBA (`$MGBA`, default `/Applications/mGBA.app/Contents/MacOS/mGBA`)
with the ROM from `roms/<rom-id>/rom/` and `--script bridge.lua`, then waits until the bridge
answers: `bridge up: <title> <code> frame=<n>`. It refuses to start if the bridge port
(`$NUZ_BRIDGE_PORT`, default 8888) is already in use.

**mGBA version:** `--script` needs mGBA 0.11 (a development build from mgba.io). With 0.10.x,
`start.sh` opens the ROM and prints the steps to load `bridge.lua` by hand
(Tools > Scripting... > File > Load script...), then waits up to 5 minutes.

`stop.sh` saves a state to `roms/<rom-id>/runs/<run-id>/saves/` (if a run is active and the
bridge answers), then closes mGBA.

## Damage calculator setup

The local damage calc (`pipeline/calc`, Node + `@smogon/calc`) needs `npm ci --prefix pipeline/calc`
once. `start.sh` runs it automatically if `pipeline/calc/node_modules` is missing (and npm is on
PATH); tests skip the calc suite if `node` or `node_modules` is absent.

## Adding a ROM

### Automatic (`--auto`)

```
uv run nuz onboard --auto <path/to/rom.gba> [--agent claude|codex|<command>]
```

One command takes a ROM to play-ready. Python does the steps. An AI agent CLI answers the judgement steps
(the intro, discover's questions, the story order). The code is in `pipeline/autoboard/`.

It runs these phases in order: `static` (base check, layout pick, `onboard`, `tables`, `extract`), `launch`
(starts mGBA on the test run), `intro` (the agent plays to the overworld), `discover`, `story_order` (the agent
orders the areas from `roms/<id>/docs/`), `doctor` (runs the steps doctor names until the play tools are ready,
two attempts each; a step that found nothing is noted with its reason; a step that asks nothing and finds the
game elsewhere has the agent set its state up, then runs again in the same attempt) and `report`. Each agent call times out
after an hour. A second run resumes from `roms/<id>/onboarding/state.json`: finished phases are not redone.

- **Test run only.** It plays on run `autoboard-1`, story `pipeline-tests`. Cheats are allowed only there. If a
  real run is active, `--auto` refuses before it presses a key. Its `rules.yaml` is relaxed at every launch (D-546):
  no per-area encounter limit, no dupes clause, gifts never use an area, no level cap, nicknames optional, and a
  white-out does not end the run. It tests the tools, not a Nuzlocke.
- **Ready** means every play tool is ready in `nuz doctor` (`dev_*` cheat tools excluded). Unverified items never
  block. A tool that misses only what no discover step fills (for example `symbol:gTextPrinters` on a ROM without
  pret symbols) is not waited on: the report lists it under "Needs a person". `mechanics:engine` still blocks.
- **Unsupported base** (for example FireRed): it stops in the `static` phase with "base not supported yet" and
  still writes the report. An Emerald-based engine whose table sizes match no layout file stops there too, with
  "engine not supported: no layout matches" and the sizes it measured.
- **Expansion version from the header:** a ROM whose RHH header names an expansion version with files in
  `pipeline/rom/data` (1.9.3, 1.15.2) takes that version's layout, not a size guess. A hack that changes that
  version's structs (Heart & Soul: SpeciesInfo is 268 bytes) needs `roms/<id>/engine_patch.json` (and
  `anchors.json` where its extraction asks for one) before `--auto`, made from its source with
  `scripts/gen_engine_data.py --base`. Without it `nuz tables` misses a table and the stop note says so.
- **Guide addresses:** `roms/<id>/guide.sym` (pret .sym format, RAM lines) holds a hack's symbols built from its
  source when the build is near but not identical to the release. Discovery uses it only to break a tie: the
  candidate within 0x100 of the guide address, when every other one is farther by more than that (D-545).
- **A ROM dir it did not make:** if `roms/<id>/` already has a profile with data (tables or symbols) and no
  `onboarding/state.json`, `--auto` refuses (exit 2) before any phase, so a hand-onboarded ROM such as
  `roms/emerald-us-f3ae0881/` is never rewritten. `--layout` does not go with `--auto` (it picks the layout).
- **Restarts:** the intro ends with an in-game save. When a resume starts mGBA again and the test run has a save
  state (`./stop.sh` writes one), it loads the newest one (a `recovery` event, reason "autoboard resume").
- **Exit code:** 0 done, 1 stopped (see the report), 2 refused (a real run is active, a ROM dir it did not make, or
  `--layout` with `--auto`).
- **Where things land:** `roms/<id>/onboarding_report.md` (tracked: phases, doctor summary, unverified items,
  cheats used, agent calls, notes). `roms/<id>/onboarding/` (git-ignored): `state.json` and one transcript per
  agent call, `calls/<n>-<kind>.txt`. mGBA stays open; stop it with `./stop.sh`.

**The agent setting.** The first one found wins: `--agent`, then the env var `NUZ_AGENT`, then
`.nuz/agent.json` at the repo root (git-ignored) as `{"command": "..."}`, then the preset `claude`. A resume
without `--agent` keeps the `--agent` an earlier run gave (saved in `state.json`). The value is a preset name or a full command template.

- `claude` (default): Claude Code, `claude -p --model sonnet --mcp-config {mcp_config} --strict-mcp-config
  --allowedTools mcp__nuz__*`. Sonnet is the user's choice (D-503).
- `codex`: `codex exec`. Written from Codex's docs and not yet tested live.

A template may use `{mcp_config}` (a per-call MCP config with the `nuz` server), `{rom_id}`, `{model}` and
`{repo}`. `{model}` is always `gpt-5-codex` (the `codex` preset's model); for any other model, write it into the
command. The prompt goes in on stdin. The agent's answer is the last line of its output that starts with
`ANSWER:`. The model is part of the command, so to change it, change the command. For example, Opus in
`.nuz/agent.json`:

```json
{"command": "claude -p --model opus --mcp-config {mcp_config} --strict-mcp-config --allowedTools mcp__nuz__*"}
```

**What still needs a person afterwards:** review `area_order` in `profile.json` (the agent's confirmed order and
its evidence, the transcript) and `profile.verified`.

### Manual

```
uv run nuz onboard <path/to/rom.gba> [--layout vanilla|expansion]   # creates roms/<rom-id>/
./start.sh <rom-id>                                                # load a save in the overworld
uv run nuz discover <rom-id>                                       # guided, ~5 min, answers prompts
uv run nuz doctor <rom-id>                                         # what each tool still needs, and the discover step that fixes it
uv run nuz new-run <rom-id> <run-id>                               # runs/<run-id>/ with default rules.yaml
```

`onboard` copies the ROM, writes a `profile.json` skeleton (fingerprint for ROM checks) and a
`hack_features.yaml` survey to fill in. `discover` finds the RAM addresses the hack moved
(party, SaveBlock pointers, `gMain`, enemy party) by walking, warping through a door and
starting a wild battle, and writes `profile.json` plus `profile_report.md` with the evidence
for each address. Run rules live in `runs/<run-id>/rules.yaml` and are per run.

## MCP server

`.mcp.json` registers the `nuz` server (`python -m pipeline.mcp_server`, `NUZ_ROM_ID` selects
the ROM profile). Basic tools: `get_state(detail=False)` (mode, map, position, party, enemy; the open start
menu reads as `mode: "menu"`, `menu: "start"`), `look()` (the current screen as an image, not recorded) and
`press_buttons(seq)` (raw keys, returns the new state). `screenshot(note)` logs a `screenshot` event for the
comic writer and also returns the image. It refuses to run if the loaded ROM's
fingerprint doesn't match the profile.

Goal tools (each returns `{status, reason, ...}`):
- `walk_to(x, y, avoid_grass=True)` walks to a tile, re-planning; warp tiles and off-map edge tiles change maps. Grass avoidance is best effort: when grass is the only way it walks through it and reports `grass`. When that grass is an unused area's one encounter, the rules engine's `find_encounter` check runs first: at risk (no balls, a hurt lead, one Pokémon alive while another waits in the PC) it stops before the first grass step with `interrupted/encounter_at_risk` unless `confirm=True`; otherwise `grass.note` says a wild battle there will count (`travel_to` and `heal_at_center` take the same `confirm`). Trainer sight lines are avoided first: every unbeaten trainer on the map (ROM object template: trainer type, sight range, movement type; beaten = flag `0x500 + trainer id` read from its `trainerbattle` script; an unreadable flag counts as unbeaten) sees each way its movement type can face (a FACE_X_AND_Y type only its listed ways, any other turner all four) up to its range, stopped by a solid tile or a tile of another elevation than its own; it battles only when it faces you as you step, so a turner may let you pass. The planner walks around those tiles; when the only way crosses one, `walk_to` stops on the tile before with `interrupted/trainer_ahead` (trainer, team, party HP in the hint) unless `fight_trainers=True`. A trainer whose ROM trainer entry has `doubleBattle` set is avoided and fought like any other (`DOUBLE_BATTLES_SUPPORTED` in navigator.py, D-156); its `trainer_ahead` stop has `double: true` and a hint naming `battle_turn({"orders": [...]})`, and with fewer than two usable Pokémon the hint warns that the game does not start a double battle (expansion 1.9.3 `GetMonsStateToDoubles`; not checked on Seaglass). A tile two unbeaten trainers see at once (one battle against both) is a wall even with `fight_trainers=True` while `TWO_TRAINER_BATTLES_SUPPORTED` is False: the planner goes around it, else the walk stops before it with `trainer_ahead`, `double: true` and `two_trainers: true`. The result carries `trainers: {avoided, on_path: [{trainer, at, team, double?}]}` when the map has an unbeaten trainer. `travel_to` and `heal_at_center` take the same `fight_trainers` (default False).
- `interact(direction=None)` faces a direction, presses A and advances the dialogue.
- `advance_dialog()` presses through open dialogue until it closes or a prompt opens.
- `choose(option)` picks a 0-based option in the open prompt menu.

`get_state(detail=True)` adds `objects`, `text` and, in overworld/dialogue, map `exits`.
`get_state(detail="route")` shows the current grid, recent observed tiles and map
transitions, and the latest navigation target, plan and blocker when available. Older
logs show goal endpoints and recorded map changes.
In a battle `get_state` also returns a `battle` block (`phase`, both actives' HP and status,
`prompt_kind` at a yes/no prompt).

Battle tools (need the damage calc above and the battle discovery steps below):
- `battle_preview()` is read-only. For each side's known moves it gives the damage range (% of
  the target's max HP), KO text, crit worst case, hit chance and expected %. It also gives turn
  order, chance to act, stat stages (`boosts`), tracked conditions, field, end-of-turn HP and
  warnings.
- `battle_turn(action)` takes exactly one of `{"move": 0-3}`, `{"switch": 0-5}`, `{"run": true}`,
  `{"item": name, "target": 0-5}`, `{"advance": true}` (press through intro text to the action menu) or
  `{"evolution": "allow"|"cancel"}`. The item action uses a bag item when `battle.items_allowed`
  is true: medicine on party slot `target` (numbered as for `switch`; the in-battle party menu
  is matched by personality, its cursor read back), X items, Guard Spec. or Poké Doll on the
  active Pokémon with no target. It spends the turn. Dead targets, banned items and items not in
  the bag are refused before any press; "It won't have any effect." comes back as
  `failed/no_effect` at the action menu with the turn not spent. A used item is logged as
  `item_used` (`in_battle: true`). Ether-type items (pick a move) are not supported in battle. It presses through the resulting text and stops at the
  next decision: the next turn's preview, a prompt, an evolution, the party menu, an unknown
  screen (nothing pressed) or the battle's end. A battle only counts as over once the overworld
  has been stable for 30 frames.
- `catch(ball)` throws a ball by its in-game name ("Poké Ball") in a wild battle.
- `learn_move(forget, reason)` answers "Delete a move to make room for X?"; `forget=None` keeps
  the current moves. The packet from the previous result shows the trade-offs, and `reason`
  goes into the event log.
- `answer_prompt(answer, reason)` answers yes/no prompts that have no tool of their own: use
  next Pokémon, nickname, shift.

Battle discovery runs with `--only`, live, with the battle on screen:

```
uv run nuz tables <rom-id>                                  # species/move/item tables + type chart
uv run nuz discover <rom-id> --only battle_ram              # wild battle at the FIGHT menu
uv run nuz discover <rom-id> --only battle_bag                 # wild battle, with Poké Balls in the bag
uv run nuz discover <rom-id> --only bag                     # pure RAM read, after battle_bag and `nuz extract` (also runs by default)
uv run nuz discover <rom-id> --only trainer                 # a wild battle, then a trainer battle
uv run nuz discover <rom-id> --only learn_move              # at the first "Delete a move?" prompt
uv run nuz discover <rom-id> --only conditions              # after battles queued condition snapshots
uv run nuz discover <rom-id> --only hm_unlearned            # overworld, an HM in the bag, a party mon that can learn it but doesn't: may HMs be used unlearned?
```

## Extracting ROM data

```
uv run nuz tables <rom-id>        # must run first: finds the tables extraction reads
uv run nuz extract <rom-id> [--only maps|trainers|encounters|scripts|learnsets|species|items|story|world_graph|places|reach|fly ...]
```

`--only` also runs the steps the chosen step depends on, plus `scripts` after `trainers` (trainers writes empty maps that scripts fills) and `reach` after `story` (story rewrites `areas.json`). Extraction is offline (it reads the ROM, no emulator) and never prompts. Output goes to `roms/<rom-id>/extracted/`:

- `maps.json`: every map (group, number) with its map section and location name
- `trainers.json`: trainer parties, classes and AI flags
- `encounters.json`: wild encounter slots per map and method
- `script_events.json`: decoded map scripts and the events they trigger
- `learnsets.json`: level-up, TM/HM and tutor moves per species
- `areas.json`: areas (one per location name) in an estimated story order you confirm (by the first badge segment each is reached in), with their maps, gifts and items, and encounters per method with what each needs (`requires`) and the segment it opens in (`available_from_segment`)
- `bosses.json`: gym leaders, rivals and other bosses, with level caps
- `fly.json`: Fly destinations (town, map section, landing map, visited flag, region-map square), step `fly`
- `extraction_report.md`: checks, table sizes, undecoded items

"Needs confirmation" at the top of the report lists what you must confirm. For area order, edit `profile.json` -> `area_order` and set `confirmed: true`. Species and item counts show both table size and named entries: Seaglass has 1489 species ids but only 502 named ones (blank names are unused ids).

## Sprites

```
uv run nuz sprites <rom-id>       # needs `nuz tables` first; offline, ~6 s, deterministic
```

Writes PNGs and a manifest to `roms/<rom-id>/extracted/sprites/` (tracked in git, D-092) and saves the found sprite offsets and evidence into `profile.json` (`rom_tables.species.fields`, `icon_palettes`, `trainer_pics`, `item_icons`).

- `pokemon/<slug>/`: `front-0/1.png` (two 64x64 frames), `back.png`, `shiny-front-*`, `shiny-back`, and `female-*` variants where the species has them
- `icons/<slug>/`: party icons, `icon-0/1.png` (32x32, two animation frames)
- `trainers/<pic id>.png`: 64x64 trainer pictures; `items/<slug>.png`: 24x24 bag icons
- `sheets/`: contact sheets `pokemon-front.png`, `icons.png`, `trainers.png`, `items.png`
- `sprites.json`: `pokemon` (by species id), `trainers` (by pic id, with the trainer ids that use it), `items` (by item id), `undecoded`, `counts`. File paths are relative to the sprites folder.

Seaglass: 502 Pokemon, 93 trainer pictures and 719 item icons exported. Not decoded: the 108 TM/HM items (ids 582-689). Their icon pointers are zero in the item struct; the game draws one shared disc icon tinted by move type in code, so there is no per-item image. They are listed under `undecoded` with that reason.

## Wiki

```
uv run nuz wiki <rom-id>          # creates roms/<rom-id>/wiki/ (layout, CLAUDE.md, index, log, conflicts); safe to rerun
```

Each ROM has an llm-wiki (the `llm-wiki` plugin, Karpathy's LLM Wiki pattern) at `roms/<rom-id>/wiki/`: sources in `raw/`, pages in `wiki/wiki/`, and the rules for writing them in `wiki/CLAUDE.md`.

What belongs in the wiki: the hack's docs, puzzle answers, tips, boss and area strategies, and lessons from runs. What does not: ROM facts (species, moves, stats, trainer teams, encounters, items). Those stay in `roms/<rom-id>/extracted/` and are read through the M5 lookup tools. Where a doc disagrees with the extracted data, the row goes in `wiki/wiki/conflicts.md`. Pages may hold spoilers, so the stream overlay never shows them.

Ingest and lint use the plugin's scripts with its venv (`~/.llm-wiki-venv`) and need `roms/<rom-id>/wiki/.wikirc.json` (git-ignored; copy `.wikirc.example.json`). Use absolute paths for the source file:

```
PLUGIN=<path to>/llm-wiki
WIKI=$PWD/roms/<rom-id>/wiki
~/.llm-wiki-venv/bin/python3 $PLUGIN/skills/ingest/scripts/ingest.py --wiki-root $WIKI --source "$PWD/roms/<rom-id>/docs/<file>" --no-commit
# write or update pages, index.md and log.md, then:
~/.llm-wiki-venv/bin/python3 $PLUGIN/skills/ingest/scripts/ingest.py --wiki-root $WIKI --commit-only --slug <slug>
~/.llm-wiki-venv/bin/python3 $PLUGIN/skills/lint/scripts/lint.py --wiki-root $WIKI    # JSON report
```

The wiki has no repo of its own, so the plugin's commits land in this repo: ingest on a branch, never on `main`. `auto_push` stays false. Images in a source are skipped unless a vision endpoint is set in `.wikirc.json`.

Other files the tools write:

- `uv run nuz tables <rom-id> --json` prints the species, move, item and ability tables, with move and item descriptions, as JSON.
- `roms/<rom-id>/discovery.json` is written by `nuz discover`, one entry per step with `status` (pending, running, done, skipped, failed), `found` symbols, `evidence`, times and any open `question`. It is overwritten on each run and is tracked.

## Runs

A run is `roms/<rom-id>/runs/<run-id>/`. `uv run nuz new-run <rom-id> <run-id> [--story <id>] [--adopt]` creates it and writes `run.json` (`story`, `attempt`, `status`, `started`, `ended`, `rules_hash`, `nickname_theme`). The story defaults to the run id; a second run in the same story is attempt 2. `roms/<id>/stories.yaml` lists the stories. `--adopt` only adds `run.json` to an existing folder. The active run is the one in `.nuz/session.json` (`./start.sh <rom-id> [run-id]` writes it).

While a run is active, every play tool of the MCP server is recorded (`reason` is an optional argument on the play tools; `narrate(text, mood)` adds a story line):
- `events.jsonl`: append-only, one JSON object per line: `{id, t, frame, segment, chapter, type, map, map_name, xy, data, source, stream_safe}` plus `shot` (a path under `shots/`) or `save` (a path under `saves/`) when there is one. Ids are `e000001`, ... and increase. `segment` is the badge count (the rules' guarded count; a `badge` event carries its own badge number); when the badges cannot be read it is `null` and the event has `unknown: ["segment"]`. A top-level `unknown` lists fields the code could not read. Types: `goal_start`, `decision` (chosen action, the battle preview when in a battle, the `reason`), `goal_end`, `map_enter` (`first_visit`), `dialogue`, `battle_start` (`kind` wild or trainer), `turn`, `battle_end`, `level_up`, `move_learned`, `evolution`, `party_change`, `party_reorder`, `flag_set`, `heal`, `manual_input`, `narration`, `recovery`, and `record_error` (`{tool, key, event, why}`: an actor event without a type, not logged). `battle_end` has `outcome` `won|lost|ran|caught|foe_fled|unknown` (`foe_fled`: the wild Pokémon fled, e.g. Teleport; `unknown` also carries `unknown: ["outcome"]`), and `late: true` when the call that wrote it did not end the battle (it had ended before, or the call failed); a catch closed by the nickname keyboard is not late, and its `catch` carries the `nickname` (written just before it). The recorder is one per MCP server process.
- `state.json`: rewritten after every goal: map, area, position, party with moves, `badges` (count), `badge_numbers`, `money`, `goal`, `level_cap` (from the rules and the badge count) and `last_event_id`.
- `saves/`: save states. `goal-<event id>.ss0` before each goal (only the newest 5 are kept), `battle-<id>.ss0` at a trainer battle, `milestone-<kind>-<id>.ss0` (never rolled), `stop-*` from `./stop.sh`.
- `shots/`: screenshots at the first visit to a map and at battle start and end. They are local only and not committed; neither are `saves/`.

Recovery is for the operator only. No MCP tool loads a state. It works while the MCP server is running; it waits for
any in-flight goal to finish:

```
uv run nuz recover <rom-id> <run-id> --reason "why" [--state saves/<file>]   # default: newest state in saves/
./start.sh <rom-id> <run-id> --recover --reason "why"                       # same, once the bridge is up
```

It loads the state and appends a `recovery` event (source `user`).

### Run report and operator handoff

`uv run nuz run-report [rom-id] <run-id> [--json]` reads the run log offline. It
shows goal outcomes, recurring failures by target and stop location, recent
milestones and how many calls have passed since the last one. Specify the ROM
when several ROMs have a run with the same name.

```sh
uv run nuz operator status
uv run nuz operator pause --reason "Inspect the dialogue"
uv run nuz operator press '[{"keys":["B"]}]' --reason "Close the prompt"
uv run nuz operator resume --reason "Ready to continue"
```

Pause lets the active goal finish and blocks further MCP play goals. Use
`operator press` to record manual input through the same rules and recorder.
Resume takes a fresh state reading and keeps the run paused if the screen is
unrecognized; `--force` resumes anyway and logs `forced`. Read-only MCP tools
remain available and never wait for the lock, except `screenshot` and
`battle_preview`.

## Run log for the writer agent

A writer agent that cuts chapters and writes the story reads only these files of `roms/<rom-id>/runs/<run-id>/` (the pipeline does no chapter work; `chapter` stays `null`):
- `events.jsonl`: the complete record, in the event types of "Runs" and "Rules and lookups" plus:
  - `turn.data.hits`: one record per hit `{turn, side, attacker, move, target, damage, hp_before, hp_after, crit, effectiveness, missed, multi_hit_index, source, text, unknown}`. A field the code could not read is `null` and named in `unknown`. A field with a value that is named in `unknown` is inferred, not read (`damage`; `effectiveness` from the type chart when its text page was skipped).
  - `ko` (a foe fainted) and `faint` (ours; `faint_unknown` when the side could not be told): the closing hit, full state of attacker and target (`species_id`, HP, status, stages, item, ability), `battle_kind`, `trainer`, the preview's `prediction`, the agent's `reason` for that turn, and a `shot`. `death` (rules) carries `cause_event`, the `faint` id.
  - `screenshot` (tool `screenshot(note)`), `user_help` and `user_answer` (`ask_user` / `user_answer`: the answer is also appended to the ROM's wiki), `watchdog` (budget crossed without a new map, badge, catch or flag), `map_enter` with `first_visit`.
  - Indices: an event with `slots_from: 0` counts every slot, box and party index from 0, as the tools do. An event without it is from an older log: its field and PC indices (`slot`, `box`, `box_slot`, `party_slot`, `from_box`, `from_slot`, `to_box`, `slots`, `slot_a`, `slot_b`, party_reorder's `from`/`to`) count from 1; battle indices (`turn.action`, a battle `item_used.target`, `move_slot`) always counted from 0. `pipeline.state.slots.slot0(data, key)` gives the 0-based number for either shape.
  - Battles: `battle_start.foe_from: "events"` is a battle that began and ended inside one call (grind): its foe comes from its own events, its shiny is unread, `unknown` names what it could not tell. `battle_start.trainer_basis` is `party` (one trainer of the ROM's data has this foe party; `trainer_id` with it) or `text` (the intro text); `battle_info {battle_start, trainer, trainer_basis: "text"}` names an open trainer battle from text read later. `turn` events with `tool: "grind"` carry each grind turn's hits. A battle whose end no call saw is closed `unknown` (late) unless its own evidence shows the outcome. A hit with `source: "leech_seed"` and `heal: true` is the seeder healed (negative `damage`); a binding move's turn damage is `source: "move"` with that `move`.
  - Catches and gifts: `encounter.shiny` may be null with `unknown: ["shiny"]`; `encounter.surf_bit_unconfirmed: true` or `method_read` when its land/water method came from a surf bit not yet confirmed. A `gift` with `where: "box"` went straight to the PC (level unknown); `usable: false` marks a gift after its area was used (D-177). Rule notes: `nickname_missing` (a catch unnamed at its battle's end), `nickname_duplicate` (a name typed past the tools is already used), `catch_named_in_box` (an unread catch taken to be the Pokémon named in a box, `unknown: ["identity"]`), `catch_seen_in_party` (an unread catch taken to be the Pokémon of its species and level that joined the party; its `name` is null when it carries only its species name, and a `nickname_missing` note follows), `unusable_in_party`, `unusable_fielded_forced` (a forced switch to an unusable gift, the only one left), `temporary_party` (`added`, `removed`, `why`: a loan, never the run's). A `nickname` event with `where: "box"` and `source: "rules"` names a Pokémon from the PC. `move_skipped` is logged (in battle with `personality: null`). `evolution` events from `use_item` / field `learn_move` give `from` / `to` as names and `to_species` as the id. The `remove-item` dev cheat logs `cheat` with `slots`, `removed` and `qty` (the amount left).
  - Automatic `shot` fields on `battle_start`, `battle_end`, `catch`, `nickname`, `evolution`, `badge`, `ko`, `faint`, `death`, `user_help` and the first `map_enter` of a map.
- `cast.json`: one entry per owned Pokémon, folded from the log (catch and gift events create it): nickname, species and evolutions, status `party|benched|dead|away` (`away`: lent out by a script; a gift sent to the PC starts `benched`), level, moves, KO count, sprite references and `moments` (catch, evolution, KOs, faint/death, first battle) with the event ids. A run started from a save with a party already built (the test runs) has no cast entries for those Pokémon.
- `shots/`: the PNGs the events point at (local only).
- `state.json`: the latest snapshot; `uv run nuz check-log [rom-id] <run-id> [--json]` (the ROM id is needed only when several ROMs have this run id) lists what is missing (exit 1 on gaps): a `ko`/`faint` without its fields or shot, a `faint` without a `death`, a shot file that is not on disk, a battle with a faint but no hits, a first map visit without a shot, a Pokémon without a personality, a state.json party that is not in the cast (or the reverse), unreadable lines, `missing_nickname` (a caught or given Pokémon with no nickname, or only its species name, when nicknames are required), `missing_trainer` (a trainer battle ended with no trainer name), `death_without_cause` (a death names no faint), `moment_outside_battle` (a `ko` or `faint` written while no battle was open), `surf_bit_unconfirmed` (an encounter whose land or water method came from a surf bit not yet confirmed on this ROM). The cast's death moment reads "Died: " and its cause; an unnamed member's nickname follows its evolutions. state.json `nuzlocke.dead` names a fallen Pokémon with no nickname `"species <id>"`; `nuzlocke.unnamed` lists catches still unnamed.

## Story skills

Five project skills in `.claude/skills/` turn a run log into a Nuzlocke story, one episode at a time, with the author in the loop (D-300–D-319):
- `story-beats`: material from a span of a run (what happened, who fought, who died), read through `story-beats/scripts/record.py`.
- `story-shape`: works out the next episode with the author before any page is written.
- `story-draft`: writes the episode's pages from the agreed shape; alternate takes go in `takes/`.
- `story-review`: how a draft reads, and whether it reads as machine-made.
- `story-continuity`: checks a draft's facts (mons, deaths, species, badges) against the run log.

The skills hold no story of their own: narrator, cast, tone and format come from each story's files under `docs/stories/` (see `docs/stories/README.md`) and the shared craft notes in `.claude/skills/story-craft.md`.

## Rules and lookups

With an active run the recorder hands every play tool to the rules engine (`pipeline/nuzlocke/`), which reads `rules.yaml` of the run and writes its own events (source `rules`) into the same `events.jsonl`. Valid edits take effect at the next goal boundary. Unreadable rules stop play until corrected.
- `encounter` on a wild or static battle start: `{area_id, area_name, area_key, method, species, family, level, shiny, verdict, why, uses_area}`. Verdicts: `counts` (the area's first encounter), `area_used` (the area's encounter is already used), `dupe` (family already caught, dupes clause on), `shiny` (shiny clause: catchable, does not use the area when it is used), `no_area` (the map is in no area; counts as `counts`), `not_counted` (`encounters.count_from: first_balls`, the default: met before the run first owned a Poké Ball, so the area stays unused and the dupes clause does not apply; `count_from: start` counts from the first battle). The first time the Poké Balls pocket is read non-empty at an encounter the engine logs `balls_received` (a `catch` proves it too); from then on encounters count even with an empty pocket. A pocket that cannot be read judges the encounter as counting, with `unknown: ["balls"]`.
- `encounter_end` `{encounter, outcome: caught|fled|fainted|ran|lost|unknown}` (from the `battle_end` outcome: `foe_fled` is `fled`, `won` is `fainted`; `unknown` when the battle's end could not be read), `catch`, `gift` (`counts` false for the starter or an area already used), `death`, `whiteout`, `badge`, `run_end`, and `rule_note` (`over_cap`, `dead_pokemon_used`, `party_unreadable`, `bench_forced`, `nickname_missing`, `set_status_failed`, `illegal_catch`), which is logged and never blocks.
- Refusals press nothing and return `failed` with reason `rule_blocked` (for example, an illegal catch) or `run_over` (a lost run; a won run keeps playing). The refusal still writes `goal_start`/`goal_end`.
- With `level_cap.league: champion`, the Champion's cap is never refused at League entry (Elite Four doors lock behind the party): in any Elite Four room's overworld before the first League battle, a play result warns `LEAGUE ENTRY OVER THE CAP` naming who is over it; from the first League battle's start the cap is lifted (an entry over the cap, with an unread party or matched only by the lead is a `league_entry` rule_note). The Champion beaten after every Elite Four member, in any order, writes `run_end` `won` once (`unknown: ["trainer"]` when matched only by the lead), sets run.json to won and completes `next_boss()`; play goes on for the post-game, where a loss is a `post_game_loss` rule_note. Both use the ROM's extracted boss and progression data; without it nothing changes.
- Every play result gets a `rules` block: `{over_cap, cap, warnings}` and, when the call started an encounter, its `verdict`. `state.json` has a `nuzlocke` block: `{areas_used, families_caught, dead, open_encounter, run_over, over_cap}`.
- The wild battle preview has `catch`: `[{ball, count, chance, note?}]` for the balls in the bag, plus `catch_assumes`. The chance is the game's own catch calculation (pokeemerald-expansion 1.9.3 `Cmd_handleballthrow`: integer odds, then four shake checks, about odds/255; no level term) with the ball's multiplier for the ROM's mechanics generation. The turn comes from the battle's conditions tracker (the first turn when it is not tracked); fishing and surfing from the open encounter's method; the Repeat Ball counts only when the run caught this exact species; Fast, Moon, Love and Dream Balls read the battle and the tables. A ball whose bonus needs a fact that is not read (time of day and cave for Dusk, weight for Heavy, Ultra Beast for Beast, an unknown encounter method for Lure and Dive) shows its base chance with `note: "bonus not counted: ..."`. Critical capture is not modelled, so a throw can be slightly better than shown.

Six read-only lookup tools (not recorded; they work without an emulator or a run, then leave out the run-state fields): `area_info(area="here")` (methods, what opens them, families with chance, level range, `new` and `odds_new` after the dupes clause, gifts, statics), `species_info(name)`, `boss_info(name_or_id)`, `next_boss()` (by the run's badge count, 0 without a run), `find_item(name)` (shops, item balls, hidden items, gifts; with the emulator it marks `taken` from the save's flags) and `item_info(name)` (price, pocket, description, hold effect, battle use, decoded `effect`, and for balls the catch modifier rule and, with a discovered bag, `in_bag`). Unknown names return `{error, did_you_mean}`.

`uv run nuz extract <rom-id>` writes `extracted/species.json` (types, base stats, abilities, catch rate, family, evolutions) and `extracted/items.json` (`price`, `pocket`, `description`, `hold_effect`, `hold_param`, `battle_usage`, `effect`, `effect_source`, `sources`). Item effects are derived, not hand-typed: the item struct fields are located by anchors (Poké Ball price and pocket, Potion heals 20, a hold effect in the known enum), and `effect` is decoded from the battle usage, the hold parameter and the description; `effect_source` names which of them each field came from (e.g. `heal_hp: battle_usage+hold_param`).

## Bag, team and PC

Three read-only lookup tools (group `[look]`, never recorded, they need the emulator and answer `{error: "no emulator"}`
without it):

- `bag(pocket=None)`: pockets by name, each item with its quantity and a one-line effect from `items.json` ("heals 20 HP",
  "teaches Surf"; an HM also says whether the badge for field use is owned). Pockets that are not discovered are listed
  under `not_discovered`.
- `team()`: every party slot in full: types, level, EXP to the next level, HP, status, nature, ability (from the species'
  ability slot, hidden ability included), held item with its effect, moves (type, category, power, accuracy, PP and max PP
  with PP Ups), stats, IVs, EVs, shiny, and the Nuzlocke standing from the run ledger (dead, over the level cap, how and
  where it was obtained).
- `pc(box=None)`: the current box, every box (counted from 0) with its name and Pokémon, and which box is the graveyard (rules.yaml
  `pc.graveyard_box`: `last` by default, a number counted from 1 or a box name). `box` (a number counted from 0 or a name) returns one box with every field.

`item_info` and `find_item` add `in_bag` (the quantity carried, 0 when none) from the same bag read.

**Pockets.** The bag is read from SaveBlock1 through the game's pocket table (`gBagPockets`, one pointer plus capacity per
pocket), which the `bag` discovery step finds (it searches RAM when two pockets hold items; with a symbol file that names
`gBagPockets` it reads the table there, and one pocket that holds an item is enough). A pocket is named by what it holds; a pocket that has never held an item is
named from the table's enum order and is stored with `named_by: enum order` and `unverified: true`, and `bag()` repeats
that flag per pocket. Put an item in it and re-run `nuz discover <rom-id> --only bag` to confirm the name.

**PC storage.** `gPokemonStoragePtr` and the `Storage` layout (boxes, slots per box, slot size) are found by the `storage`
discovery step from the box names. A boxed Pokémon has no level, HP or stats in RAM, so they are computed from its EXP and
the species' growth rate (`growth_rate` in `species.json`), base stats, IVs, EVs and nature, and checked against the party.
On the expansion layout a boxed Pokémon keeps its damage and status (`hpLost`, `compressedStatus`; the Gen 8+ PC does not heal on deposit), so `pc` shows its real HP and status and one at 0 HP is treated as dead; vanilla heals on deposit, so its boxed Pokémon are full and healthy.

**state.json.** After each recorded call the run's `state.json` carries `bag` (pocket to `[name, qty]`), `team` (compact:
nickname, species, level, HP, status, dead, `unusable`: a gift that came after its area was used, D-177) and `pc` (`current_box`, `counts` per box, `graveyard`). A block that cannot be
read keeps its previous value and never adds an error to a tool result.

**The guide.** The server's `instructions` list every tool by group (look, act, speak) with the habits (check `team` and
`bag` before decisions, `area_info` before an encounter, `boss_info` before a boss); `help()` returns the same as JSON and
`help("items")`, `help("team")`, `help("pc")`, `help("encounters")`, `help("bosses")`, `help("rules")`, `help("strategy")` (the general play lessons) say which tool
answers what. `tests/test_guide.py` fails if a tool is missing from the guide.

**The default briefing.** The playing agent's standard Nuzlocke instructions come from the pipeline: the server
`instructions` open with "How this Nuzlocke run works and how to play it" (permadeath and `bury`, the one encounter per
area with `count_from`, dupes, shiny and gift clauses, nicknames and the theme, the level cap, banned items, repels,
battle style, white-out, cheats, and which refusals are rules), worded from the active run's `rules.yaml` (the template's
defaults when no run is active), and `help("rules")` returns the same `briefing` recomputed on every call (the
instructions are fixed when the server starts, so they tell the agent to call it first). An operator's prompt only needs
the goal.

**Doctor.** `uv run nuz doctor <rom-id> [--json]` lists, per MCP tool, the profile symbols, layouts, signatures and tables
it needs, which are missing or unverified, and the `nuz discover <rom-id> --only <step>` that fixes each and the game moment
to run it at. It always exits 0. `bag` and `storage` are pure RAM reads and `field_menus` drives itself, so all three run in the default `nuz discover`.

## Getting around

Goal tools (group `[act]`, recorded) move the player across maps and find wild battles. The walking ones sit on `walk_to`, so they stop on a battle, dialogue or an unknown prompt; call the same tool again to resume from where you stand. `fly` uses the game's Fly map instead.

**World graph.** `uv run nuz extract <rom-id>` writes `extracted/world_graph.json`: per map the walkable regions (land and water) as nodes, and edges for warps, map connections, ledges and gates. A gate is a step the player cannot always take: Surf, Cut, Rock Smash, Waterfall (badge plus the HM in the bag), Strength and Dive (not supported yet), and `flag_clear:<n>` (an object or NPC that a story flag removes). Gates come from the obstacle scripts of the map's objects and from tile behaviour. Story events the map data does not show (boats, scripted blockers without a flag) are not invented.

**Scripted warps.** A `warp` command inside a script (a cutscene or story move) becomes a one-way `script_warp` edge with gate `story`. Travel plans around it and never tries to walk it (a script moves the player there, not a walk). Reach analysis treats it as a story edge.

**Reach-based area order.** `areas.json` has a second ordering next to the level-based one: `first_segment_reach` / `order_reach`, from two passes over the graph, one with story edges (script warps, `flag_clear`) closed and one with them open. `area_info` uses it (`segment_basis: "reach"`). Where the level-based guess and the reach disagree, the area (and the method) carries `segment_conflict: {level, reach, why}`, for example "no path without Surf; a transport the map data doesn't show may exist". Both numbers are shown; nothing is silently dropped. An area with no level evidence that only a script warp reaches (a ticket ferry) gets `segment_basis: "ticket"` and `access: {needs, candidates, from}` when the warp's script checks an item (or a flag a gift sets) that is given somewhere reachable; its segment is the later of the port's and the gift's, and the lookups say "needs the <ticket> (from <where>)". With no such source it is `event: true` and the lookups say "event-only: not reachable in normal play".

**places.json.** `extracted/places.json` lists the Pokémon Centers (the nurse object found through the shared heal script) and Marts (interiors whose object script opens a shop). `travel_to` and `heal_at_center` read it.

**`travel_to(target, avoid_grass=True)`.** Targets: a place or area name ("Rustboro City", "route-104"; a town or route name means its outdoor map, not its houses), `"group.num"`, `[group, num]` (arrive on that map), `[group, num, x, y]` (that tile), `"pokemon_center"` / `"mart"` (the nearest one reachable now) or "Rustboro City Pokemon Center" / "... Mart". It plans over the graph with the gates open right now and walks leg by leg. A Cut tree or Surf water on the way is handled with the field-move prompt, answering yes only when the prompt names that move. Result: `{status, reason, legs, grass}`; `grass` says whether tall grass was needed on a leg (with `avoid_grass` it is only used when no other way exists). `failed/no_path` lists the closed gates and why, or says the current map has no exit in the graph (a scripted exit such as the moving truck's: walk to one of its exits). When an object stands in the only way, `blocked_by` names it (a trainer with `beaten`) and where to talk to it from (D-290). A Strength boulder is a wall at its starting tile even after it is pushed: the hint says to go by hand, leave and re-enter the map to reset it, or `ask_user` (D-295). Interrupts: a battle (`interrupted/battle`: use `battle_turn`), dialogue, a map change that was not the goal, an unknown prompt or the step budget. Calling it again with the same target resumes.

**`find_encounter(method="land", max_steps=200, purpose=None)`.** Paces between two neighbouring encounter tiles of the map (tall grass, cave floor; surfable water for `"water"` while surfing) until a battle starts, then returns `done/battle`; call `battle_turn({"advance": true})` next. The rules engine records the `encounter` as for any wild battle. If the area's encounter is already used it refuses with `rule_blocked` and presses nothing, unless `purpose="grind"` (the battle is then recorded with verdict `area_used` and cannot be caught). It never uses a Repel. Before a step it checks the world graph: when no encounter tile of the method is reachable on foot from the player's region it fails `no_reachable_encounter_tiles`, naming the nearest tile and the gate in the way (Littleroot's grass is behind a Cut tree).

**`heal_at_center()`.** Travels to a Pokémon Center (or starts there if inside one), walks across the counter to the nurse, talks to her, answers yes only to the heal question and presses through to the end. It writes a `heal` event with every party member's HP before and after. The Center is chosen by steps, not map hops: the four graph-cheapest Centers are walked out leg by leg on each map's ROM grid (warp and connection arrivals, unbeaten trainers' sight from the object templates on maps ahead, live on the current one), and the nearest whose way crosses no sight wins (else the one crossing the fewest); `center: {town, map, steps, trainers_on_path, why}` is in every result after the choice. When every way crosses a sight line it stops at once with `interrupted/trainer_ahead` (nothing pressed) unless `fight_trainers=True`. A party member under half HP while the bag holds potions adds a line to the hint (`use_item` heals in the field), and so does every member with a status: the status in words, what its ability does with it when it interacts (Poison Heal, Guts...: a fact, curing is the player's call), the narrowest cure in the bag (an Antidote before a Full Heal) or else the Center and a Mart cure, and for poison whether walking hurts it in this ROM (`mechanics.field_poison` in the profile, decoded from the ROM: in Seaglass it does not). `party_hp` rows carry each member's `status`. Only done results carry `party_hp: {before, after}`; every other result has `healed: false` and `party_hp: {now}`. `find_encounter` paces out of unbeaten trainers' sight when it can; `buy`, `sell` and the PC tools take no `fight_trainers` and say to `travel_to(..., fight_trainers=True)` first on a `trainer_ahead` stop.

**`fly(destination)`.** Flies to a visited town in one call: Start > POKéMON > a healthy party member that knows Fly (else one whose species can learn it, from `extracted/learnsets.json`) > Fly, then the region-map cursor (pushed to the top-left corner, then one square per press to the town's square) and A. Destinations, their maps and visited flags come from `extracted/fly.json`; the submenu's field-move entries are named from the ROM's field-move table. Refusals press nothing: not visited, already there, indoors (map type), no Fly user, not extracted. Whether a Pokémon may use an HM it has not learned differs per ROM: the profile's `mechanics.field_moves.unlearned_hm_use` (set by the `hm_unlearned` discovery step) decides it up front (`fly_not_learned`, or `hm_not_in_bag` when the HM is missing); while it is unknown, the game's own party menu decides (`fly_not_learned` with the menus closed when it does not list Fly; D-320). The game's own refusals (a missing badge) come back as `fly_refused` with the menus closed. `done/flew` only when the player stands on the town's map; otherwise `wrong_destination` or `not_flown` say what the screen shows. The Fly map is recognised by `mode_signatures.fly_map` in the profile (measured live; D-297–D-299). `travel_to` never flies on its own.

**Not supported yet:** Dive, Strength puzzles (a boulder is a wall at its starting tile), and boats or other transport the map data does not show (such areas show a `segment_conflict`).

## Field menus

`uv run nuz discover <rom-id> --only field_menus` (self-driving, from the overworld) finds the start menu, party menu, party submenu and field bag, their cursor bytes and `gPlayerAvatar`. Menu entries are read from the ROM, not guessed: each menu keeps a u8 action-id array in RAM that indexes a ROM `{text, func}` table. `mode_signatures` has `start_menu` (the overworld's callback2), `party_menu`, `party_submenu` (the party's) and `field_bag` (the battle bag's); `layouts.FieldMenus` records what tells screens that share a callback2 apart (the `sMenu` window in `gWindows`, `sLockFieldControls`, `BagPosition.bagCallback`). `layouts.PlayerAvatar.surf_bit_confirmed` stays false until the player is seen surfing.

Act tools (group `[act]`, recorded; a party `slot` is a nickname or a party index counted from 0, as `team` lists it, e.g. `use_item("Potion", "Gale")` or `use_item("Potion", 0)` for the lead; `resolved` names who it went to), all driven by `pipeline/exec/menus.py` (every press is followed by a read, one retry on a dropped press, entries chosen by text, only B to back out):
- `party_order(slot_a, slot_b)`: SWITCH in the party menu, order read back from RAM; event `party_reorder`.
- `give_item(slot, item)` / `take_item(slot)`: party submenu ITEM, GIVE or TAKE; held item verified in RAM; events `item_given` / `item_taken`. A swap prompt is answered yes only when it names the held item and asks to switch the two. Not holdable items (importance above 0, Mail) are refused before any press; `holdable` / `holdable_basis` are in `item_info` and `bag`.
- `use_item(item, slot, move=None, allow_evolution=True, allow_over_cap=False)` (field only; in a battle use `battle_turn({"item": ...})`): medicine, Rare Candy, stones, PP items, TMs/HMs through BAG, the item, USE. A move-learn prompt returns `interrupted/learn_move` unanswered; an evolution is let through. An evolution that then asks to learn a move returns `interrupted/evolution_learn_move` with `packet` and `move`: call `learn_move`, which answers inside the scene and closes the menus; `interrupted/evolution_learn_refused` when the scene could not be handed over: call `ask_user`. `use_repel(item=None)`.
- `exp_share()` (look) and `set_exp_share(on)` (act): the key-item Exp. Share's state is the flag decoded from its field-use function by `nuz extract --only items` (`profile.mechanics.exp_share`: kind party/held/none, flag; Seaglass 3.0: item 461, flag 0x20). `set_exp_share` uses it from the bag and reads the flag back (the game's "turned on/off" text when the flag is unknown); a held-item Exp. Share is `failed/not_toggleable` (use `give_item` / `take_item`). Not live-verified yet.
- `fish(rod)` and `find_encounter("old_rod" | "good_rod" | "super_rod" | "rod", max_casts=20)`: the rod comes from the Key Items pocket (no registered-item shortcut), after turning to adjacent water; A is pressed at "Oh! A bite!". The encounter's `method` (land, water, rod) reaches the rules engine. A wild battle met while walking (`walk_to`, `travel_to`, `heal_at_center`, `buy`, `sell`, the PC tools) is `land`, or `water` when the surf bit reads set, and `unknown` when the bit cannot be read; `grind` is `land`, `interact` is `static`, `press_buttons` stays `unknown`. `find_encounter("water")` needs the surf bit: it is refused as `not_discovered` while the bit is unconfirmed and reads not surfing.
- Rules: dead (0 HP) targets are refused for give, take and use (a Revive too); `banned_items` in `rules.yaml`; `encounters.repel_manipulation: forbidden` refuses `use_repel`; a Rare Candy, or an Exp. Candy whose exp would pass the level cap, is `rule_blocked` (the Exp. Candy hint says how many of each size still fit; `cap_unknown` when the growth rate or exp cannot be read) unless `allow_over_cap=True`, which lifts only that pipeline refusal: a game with its own Rare Candy cap (Seaglass) still refuses, `failed/no_effect` with the game's text in the hint.

Live status (`nuz doctor` shows `live_verified`): `party_order`, `give_item`, `take_item`, medicine, Rare Candy and TMs through `use_item`, `use_repel` and `fish` (Old Rod at the Route 102 pond; the bite text is read from the text printers, `gTextPrinters`) were run on the real game; stones/evolution, PP items, Good/Super Rod and `find_encounter("water")` are unit-tested only. A TM or Rare Candy on a Pokémon with four moves hands the field's "Should a move be deleted...?" question over (`interrupted/learn_move`); `learn_move(forget)` answers it outside a battle (`field_learn_move`: YES, the forget screen, the cursor read back, A), `learn_move(None)` skips it. Outside a battle it can also end `interrupted/learn_move` (another level-up move), `interrupted/evolution_learn_move` (with `packet` and `move`: call `learn_move` again) or `interrupted/evolution_learn_refused` (call `ask_user`), and its result carries an `evolution` event when a Rare Candy's learn went on into an evolution. `allow_evolution=False` stops a Rare Candy's evolution (note `evolution cancelled`); a stone's evolution cannot be stopped in the game, so it evolves and the notes say it could not be stopped.

## PC, naming, mart and grinding

All four are driven on the real game like the field menus: every press is followed by a RAM read, entries are chosen by their ROM text, only B backs out, results are read back. Each has a discovery step run with `--only` at the right place (`nuz doctor` lists what is missing).
- **PC** (`nuz discover <rom> --only pc_storage` in front of a Center PC, 2+ Pokémon in the party): `pc_deposit(slot, box)`, `pc_withdraw(box, box_slot)`, `pc_move(from_box, from_slot, to_box)`, `bury(slot, keep_item=False)` (dead Pokémon into the graveyard box, `rules.pc.graveyard_box`, default the last box), `bench(slot, box=None, force=False)` (over the level cap) and `unbench(box, box_slot)`. Party slots and box slots are a nickname or an index counted from 0, boxes a number counted from 0 or a box name (e.g. `pc_deposit("Gale", 0)` puts Gale in the first box); results count from 0 too (the log marks such events `slots_from: 0`). Only `rules.pc.graveyard_box` in `rules.yaml` counts from 1. The Center PC is a map tile (MB_PC) in `places.json`. Rules: dead Pokémon never leave a box, nothing leaves the graveyard, living Pokémon never enter it, the last living member cannot be deposited, `unbench` waits for the cap. RELEASE is never selectable. Events `pc_deposit`, `pc_withdraw`, `pc_move`.
- **Naming** (`--only naming_screen` with the keyboard open): `nickname(name)` after answering yes to "Give a nickname...?" (`answer_prompt`). The keyboard grids come from ROM tables and the cursor graph (wraps, a shorter button column, page switches) is explored from the screen; the planner takes the shortest path, re-plans from the RAM cursor and checks the name buffer after every letter. Names are unique across the ledger, party, PC and the fallen; the run's `nicknames.theme` is in the result and in `help("nicknames")`. Event `nickname`.
- **Mart** (`--only mart` in front of a clerk): `buy(item, qty)` and `sell(item, qty)`. The clerk's live list is the truth (Seaglass has several shop variants per clerk that grow with badges); the price prompt must name the item and show quantity x price, the sell offer must equal quantity x price / `sell_divisor` (a quarter in this ROM), and money and the bag are re-read. Events `bought`, `sold`.
- **Grinding**: `grind(move, target_level=None, max_battles=20)` repeats `find_encounter(purpose="grind")` on a used area with the lead and the damaging `move` you name (its name or move slot counted from 0; never a ball), up to the target (never above the level cap). It never reorders, switches, runs, heals or uses items; it stops between battles on a fainted member, a status or no PP, and inside a battle hands it back unpressed (`interrupted/danger`, `cap_limit`, ...) for `battle_turn`. **Party-wide EXP needs the Exp. Share key item in this save** (given by Scott in Petalburg): without it only the Pokémon that fights gains. Event `grind_session`.

### Test-run cheats (`nuz dev`)

`nuz dev give-item <rom> <item> [qty]`, `nuz dev set-money <rom> <amount>`, `nuz dev heal-party <rom>` write the bag, money or party HP through the bridge, verify by re-reading and log a `cheat` event. They are a CLI only (never an MCP tool) and refuse unless the active run (`.nuz/session.json`) has story `pipeline-tests` and status active: real runs never cheat. Every cheat refuses inside a battle (no cheat may change a battle, D-182), and also when the profile cannot tell whether a battle is on.

## Tests

`uv run pytest` runs the offline suite. `uv run pytest -m live` needs mGBA running with the
bridge (`./start.sh <rom-id>`; reader tests also need `NUZ_ROM_ID`).
