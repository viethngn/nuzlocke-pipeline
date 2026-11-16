# Nuzlocke Pipeline — Design

Date: 2026-11-14
Status: Draft, awaiting approval

## 1. Intent

Let Claude play Nuzlocke challenges on **English Gen 3 Pokémon GBA ROM hacks**, built on Ruby, Sapphire, Emerald, FireRed or LeafGreen, in mGBA. Each run produces a detailed **event log**. A separate script writer, which is not part of this project, turns that log into a 4-page comic per story step.

Two ideas shape the design:

1. **Programmatic, not visual.** Claude chooses *goals*, such as "go to the nearest grass and find an encounter". Deterministic code reads game memory and ROM data, plans the button presses, carries them out, checks the result after every step, tracks state, and writes the event log. Claude is called once per decision, not once per button. Screenshots are a fallback and a log attachment, not the main input.
2. **Knowledge that builds up per ROM.** Each ROM gets its own folder: the ROM itself, a checked address profile, extracted game data, and a living wiki. Later runs and challenges on the same ROM start from everything learned before.

## 2. Goals, non-goals, anti-goals

**Goals**
- Play through a full Nuzlocke run on **Pokémon Emerald Seaglass 3.0** first. It's the primary test ROM, chosen so that hack support is built in from day one. The design target is any English Gen 3 hack. Vanilla US Emerald stays in the repo only as a **reference fixture**: its decompilation addresses are known, which makes it useful for checking decoders and diffing against the hack.
- Goal-level control: one tool call from Claude carries out a whole sub-task and returns a compact result of about 100–300 tokens.
- Battle decisions backed by the Showdown damage calc, using the ROM's real data.
- Enforce Nuzlocke rules in code from a per-run rules file.
- A complete, typed event log with screenshots and save-state references, written by code.
- A per-ROM wiki that improves over runs: mechanics, puzzles, quirks, route notes, lessons learned.
- A human in the loop: Claude asks the user for help with puzzles and unclear rule calls.

**Non-goals**
- Writing or drawing the comic. Consuming the event log is the script writer's job.
- Non-English ROMs, non-Gen-3 games, and other Pokémon GBA games such as Mystery Dungeon and Ranger.
- Speed or real-time play.
- A spectator UI. It could come later.

**Anti-goals** (a failure even if everything else works)
- Claude driving individual buttons or reading screenshots as the normal way to play. Too slow, too many tokens.
- Save-scumming. Save states are never reloaded to undo a death or a bad encounter.
- Using addresses or data offsets that haven't been checked against the actual ROM. Vanilla knowledge is a hypothesis until it's verified.
- Game state that lives only in Claude's context. All state goes to files, so a fresh session can resume.

## 3. Constraints and environment

- macOS, with mGBA **0.10.5** at `/Applications/mGBA.app`. That's the latest stable release and has Lua scripting with sockets, memory, input, screenshots and save states. It has **no `--script` CLI flag**, so a startup script loads the bridge for us (section 5.11). The bridge must use only 0.10.5 features, so it also runs on the mGBA nightly ("0.11-dev"), which does have `--script`.
- Python available through `uv`. **Node.js is not installed** and is needed for the calc (`brew install node`, version 22+).
- **Primary test ROM:** `rom/Pokemon Seaglass V3.0.gba`. SHA1 `b9f4d332d30fc88c379f9e037f9eae3b2755ead4`, 16 MB, an IPS patch on US Emerald. Its header is unchanged (`POKEMON EMER` / `BPEE`), so **ROMs are identified by SHA1, never by header**. What's publicly known about Seaglass 3.0 (to be confirmed during onboarding):
  - **Engine:** built on pokeemerald-expansion. Physical/special split, Fairy type, Gen 4+ abilities and mechanics.
  - **Moves and gimmicks:** reusable TMs, a reworked HM system, optional Z-moves.
  - **Levelling:** party-wide EXP Share, and **soft level caps** that stop Rare Candies and EXP items going past the next gym leader's level. Normal battle EXP still counts, and the cap can be toggled.
  - **Settings:** Default and Challenge modes, set from the book on the player's desk. Smarter AI.
  - **Screens:** the battle UI shows type effectiveness, and the summary screen has an IV/EV viewer.
  - **World:** following Pokémon, new areas and quests, cheat codes through an in-game GameCube, minigames (Scuba Safari, Pinball).
  - **Symbols:** being expansion-based, it doesn't ship a symbol file, so RAM addresses and table offsets have to be **discovered**.
- **Reference fixture:** `rom/1986 - Pokemon Emerald (U)(TrashMan).gba`. SHA1 `f3ae088181bf583e55daf962a92bb46f4f1d07b7`, clean US Emerald.
- The project folder isn't a git repo yet.

## 4. Approaches considered

**Emulator control**

| Option | Verdict |
|---|---|
| A. Use **dmang-dev/mcp-mgba** as-is, with Claude driving buttons, memory and screenshots | Rejected as the main interface. It's a low-level remote: one round trip per action, no waits on conditions, button presses don't report completion, no batching. Claude would end up spending tokens per button, which goes against the core intent. |
| B. Use **struktured-labs/mgba-mcp** | Rejected. Runs headless in batches, has no button input, and is built around Linux. |
| C. **Our own stack** (chosen) | A small Lua bridge with in-emulator primitives (step and verify, advance until a condition, batches), plus a Python executor and an MCP server exposing goal-level tools. It borrows ideas from mcp-mgba (MIT) and from ClaudeUnbound's design (deterministic RAM tools, a route-finder, a checked address map). |

**Getting around**

| Option | Verdict |
|---|---|
| Vision only, as in the Claude Plays Pokémon runs | Rejected by the user: slow and expensive. |
| RAM plus ROM data with A* route-finding (chosen) | The live map grid and positions come from memory; the world graph comes from ROM extraction. Each step is checked against memory. |

**Damage calc**

| Option | Verdict |
|---|---|
| Drive the calc.pokemonshowdown.com website with a browser | Rejected. Slow, fragile, and can't use a hack's modified data. |
| Local **`@smogon/calc`** npm package (chosen) | Deterministic, fast, supports Gen 3. Species, moves and types come from the ROM's extracted data through the package's per-call overrides, or its `adaptable` data layer if those aren't enough. **To verify in M3.** The user can still check numbers on the website. |

## 5. Architecture

```
            ┌────────────────────────────── Claude (player) ───────────────────────────────┐
            │  picks goals · battle choices · catch/nickname · asks user on puzzles          │
            └───────────────▲───────────────────────────────────────────┬───────────────────┘
                 compact result                                     goal tool call (MCP)
            ┌───────────────┴───────────────────────────────────────────▼───────────────────┐
            │  MCP server (Python)                                                            │
            │   ├─ Executor: plans buttons for a goal, steps, checks, stops on interrupts     │
            │   │    ├─ Navigator (A* on live grid + world graph)                              │
            │   │    ├─ Dialogue / menu handlers                                               │
            │   │    └─ Battle actor (+ calc service)                                          │
            │   ├─ State tracker: reads memory → state.json, compares → events.jsonl           │
            │   ├─ Nuzlocke rules engine (rules.yaml)                                          │
            │   └─ ROM profile + extracted data (per-ROM folder)                               │
            └───────────────▲───────────────────────────────────────────┬───────────────────┘
                            │ JSON lines over TCP 127.0.0.1                │
            ┌───────────────┴───────────────────────────────────────────▼───────────────────┐
            │  Lua bridge inside mGBA: memory, keys, screenshots, save states,                │
            │  step_and_verify, run_until(condition, max_frames), batched commands            │
            └───────────────────────────────────────────────────────────────────────────────┘
   Calc service: Node process running @smogon/calc, called by the battle actor (JSON over stdio)
```

### 5.1 Lua bridge (`pipeline/bridge/bridge.lua`)
- Protocol: newline-delimited JSON over loopback TCP. The port is set in config (default 8888, avoiding mcp-mgba's 8765). Requests may be **batches**.
- Primitives: `read_range`, `write_range` (debug only, never used in play), `set_keys` / `press(seq)` with completion reported, `advance(n)`, `run_until(watch_spec, max_frames)` (stops when a memory condition holds, such as the coordinates changing or the battle flag being set), `screenshot(path)`, `save_state(path)`, `load_state(path)`, `info`.
- Commands are handled in the frame callback. A long wait spreads over many frames so the GUI stays responsive.
- The bridge knows nothing about any particular game. All game knowledge lives in Python.

### 5.2 ROM profile and discovery (`pipeline/rom/`)
- `profile.json` per ROM:
  - **Identity:** SHA1, game code, title, base game (`RS`, `E` or `FRLG`).
  - **Engine variant flags:** CFRU, DPE, expansion version, physical/special split, Fairy type, expanded species count.
  - **RAM symbols:** save block pointers, player object, party arrays, map header, live map grid, object events, battle flags and structures, text printer buffer, callbacks.
  - **ROM table offsets:** map groups, species, moves, learnsets, trainers, wild encounters, type chart, items, charmap differences.
- Each entry is stored with **evidence**: its source (decompilation symbols, a pattern search or a pointer trace) and the checks it passed.
- Discovery order:
  1. Bundled profiles for the five vanilla English base ROMs, taken from the pokeruby, pokeemerald and pokefirered symbol files.
  2. A symbol file or ELF shipped by a decompilation-based hack.
  3. Byte-pattern searches and following pointers out of known code for moved tables.
  4. Live checks, for example step once and confirm the coordinates change, or check the party count and checksum.
- For expansion-based hacks such as Seaglass, the vanilla Emerald symbols are only a starting guess. Discovery is anchored on things that survive the expansion's changes: code byte patterns of engine functions, pointer tables like the map groups table, and live-RAM probes (for example, the player's coordinates change by exactly 1 on a step). Struct layouts (species info, moves, trainers, party Pokémon) are matched against known pokeemerald-expansion versions and confirmed by decoding known values.
- CLI: `profile-rom <rom>` creates the profile and a verification report, and asks the user only for what it can't settle.

### 5.2a ROM onboarding: hack feature survey
Whenever a ROM is added, `onboard-rom <rom>` runs before any challenge:
1. **Identify:** SHA1, size, header, and the base game from code fingerprints.
2. **Research:** search the web for the hack's documentation (official site, release posts, docs, spreadsheets). Fetched pages go into the wiki through `ingest`. The user can add more documents later.
3. **Feature survey,** recorded in `profile.json → hack_features` and on a wiki page. Each entry has a source (doc, ROM data, or an in-game check), and the user confirms the survey once:
   - mechanics generation, physical/special split, Fairy, ability and move generation
   - **built-in level caps:** present? soft or hard? what they cap? toggleable? where they're set?
   - EXP Share behaviour (item, or always on for the whole party)
   - TMs reusable or single-use; HM system
   - difficulty modes and the in-game options (where and how they're set)
   - battle-style settings; built-in Nuzlocke or randomizer modes
   - in-game cheats, Mystery Gift codes and shortcuts: these are marked **forbidden** for challenge runs
   - screens that show extra information (type effectiveness, IV/EV viewer), noted for the hidden-information policy
   - minigames and side content that might count as encounter sources
4. **Reconcile with the run rules:** each run's `rules.yaml` says how hack features combine with challenge rules. For example, with built-in soft caps, the pipeline's cap is still enforced by benching; the hack's cap value is used when it can be read from memory or the ROM, and is checked against the extracted gym teams.
5. **Profile and extract** (5.2 and 5.3), then generate the wiki (5.9).

### 5.3 ROM extractor (`pipeline/rom/extract.py`)
Writes into `roms/<id>/extracted/`:
- **Maps:** a world graph of maps, each with its layout (metatile id, collision and elevation per tile), metatile behaviours from the tileset attributes (ledges, water, doors, grass, warps and so on), warps, connections, object events, coordinate events, signs and hidden items. Location names come from the map-section name table.
- **Battle and encounter data:** wild encounter tables (grass, surf, the three fishing rods, rock smash, with slot rates and level ranges), trainers with parties, species data (base stats, types, abilities, catch rate, EV yield, growth rate, Pokédex text), moves (power, accuracy, type, PP, priority, effect id, secondary-effect chance, in-game description text), level-up, TM/HM and tutor learnsets, evolutions, items, and the type chart.
- **Map-script scan:** a small reader for the event-script bytecode in map scripts. It finds:
  - which map each trainer is fought on (`trainerbattle`)
  - item balls and NPC gifts (`finditem`, `giveitem`)
  - gift and static Pokémon (`givemon`, `setwildbattle`)
  - shop inventories (`pokemart`)
  - the story flags each event sets

  Anything the reader can't decode, such as hack-specific commands, is listed in the extraction report rather than guessed.
- **Trainer movesets:** when a trainer party has custom moves, they're stored as-is. Otherwise they're computed the way the engine does it: the last four level-up moves at that level. Abilities come from the trainer data (CFRU/expansion) or the vanilla personality-value formula.
- **Display names:** a name table for species, moves and items, decoded with the base game's character set plus any hack additions. ClaudeUnbound's lesson: some hacks store long item names behind pointers.

If tables can't be found for a hack, navigation falls back to the live grid, and cross-map links are learned by exploring and written into the wiki and `extracted/learned_graph.json`.

### 5.4 State tracker (`pipeline/state/`)
- After every executor step it reads a fixed set of memory regions in one batch and decodes them into a `GameState`:
  - **Mode:** overworld, dialogue, battle, menu, transition or unknown.
  - **Player:** map, x and y, elevation and facing.
  - **Party:** the full decoded party. Gen 3 party data is encrypted and its sections are shuffled; both are undone in code.
  - **Battle:** both sides' active Pokémon, HP, status and stat stages, and the opponent's party where known.
  - **Progress:** bag, money, badges and key flags.
  - **Text:** the dialogue currently on screen.
  - **NPCs:** live object positions.
- It compares each state with the previous one and writes events (section 6). It saves `runs/<run>/state.json` after every goal.
- No LLM is involved.

### 5.5 Executor and goal tools (`pipeline/exec/`, exposed via `pipeline/mcp_server.py`)
Each goal runs as a loop: plan, act, read state, check, and either repeat or stop. Every goal returns:

```json
{"status": "done|interrupted|failed", "goal": "...", "reason": "trainer_spotted|cutscene|choice_prompt|blocked|stuck|...",
 "steps": 23, "state_summary": {...}, "new_events": ["evt ids"], "hint": "optional"}
```

Initial goal tools:

| Tool | Behaviour |
|---|---|
| `get_state(detail)` | Compact or detailed state summary. No emulator actions. |
| `walk_to(x, y)` / `travel_to(map, [x,y])` | A* over the live grid (elevation, ledges as one-way edges, water needs Surf, NPCs as soft obstacles), plus cross-map routing over the world graph. Warps are directional. Every step is checked; if a step fails, the route is re-planned. |
| `find_encounter(area)` | Go to the nearest reachable encounter tiles (grass, cave, water if Surf is available) and pace there until a battle starts. Returns the wild Pokémon and the rules verdict. |
| `interact(target)` | Face an NPC, object or sign and press A. Dialogue then follows the `advance_dialog` rules. |
| `advance_dialog()` | Moves through text without a choice. Stops at yes/no prompts, multiple-choice prompts and naming screens. Every line is logged. |
| `choose(option)` | Answers a prompt. |
| `battle_turn(action)` | Move, switch, item or run. Returns the turn result and the calc preview for the next turn. Refuses illegal actions, such as a move with 0 PP or an item a rule bans. |
| `battle_preview()` | Calc matrix: my moves against the foe's active Pokémon and the other way round, with KO odds and speed order. |
| `catch(ball)` / `nickname(name)` | Includes the rules check, such as whether this route's encounter is already used. |
| `heal_at_center()`, `use_item()`, `party_order()`, `box(…)` | Upkeep. |
| `press_buttons(seq)` | Raw escape hatch for puzzles and unknown screens. Logged as a manual action. |
| `screenshot()` | Fallback vision. Saved to the run folder. |
| `ask_user(question, screenshot?)` | Sends a puzzle or rules question to the user (push notification plus chat) and records the answer in the wiki. |

Common interrupts every goal checks for: a battle starting, being spotted by a trainer, a script or cutscene locking the player, a choice prompt, a party Pokémon fainting, going over the step budget, or no progress (the anti-stuck rule: N steps with no change in position or state).

### 5.6 Battle actor and calc service (`pipeline/battle/`, `pipeline/calc/`)
- The calc service is a small Node script that loads `@smogon/calc`. It's called with attacker, defender, move and field, plus overrides built from the extracted ROM data.
- Mechanics generation comes from the profile: Gen 3 for vanilla and light hacks; a later generation's rules for hacks with the physical/special split or Fairy type.
- The opponent's Pokémon is known from memory (species, level, moves and stats are all in RAM during battle). For planning before a fight, the trainer's party comes from the extracted trainer data.
- **Battle policy:**
  - **Wild fights and trivial trainers:** a code policy picks the move (best calc result, never risking a KO) unless Claude overrides it.
  - **Gyms, rivals, bosses, or any turn where a faint is possible:** Claude decides from the `battle_preview` matrix.

### 5.7 Nuzlocke rules engine (`pipeline/nuzlocke/`)
Per-run `rules.yaml`. **Every rule below is a setting** that can be changed per run; the defaults are what the user chose (2026-11-16):

```yaml
whiteout: run_ends              # or: continue_with_penalty
encounters:
  first_per_area: true
  dupes_clause: true
  shiny_clause: true
  static_and_gift_count: true   # static/gift Pokémon use up the area's encounter
  shedinja: standard_encounter  # counts like any other encounter
  separate_fishing_surf: false  # one encounter per area, whatever the method
  repel_manipulation: allowed
battle:
  style: set                    # always Set; the game option is set during onboarding
  items_allowed: true
hidden_info: wiki_fair          # see agent-decisions doc, section 6
level_cap:
  enabled: true
  source: next_gym_leader_highest   # then Elite Four or Champion
  over_cap: bench               # box them; grinding allowed only up to the cap
  grinding: up_to_cap
cheats_and_codes: forbidden
```

Rule details:
- **Level caps on by default.** The cap is the level of the highest-level Pokémon on the next gym leader's team; after the eighth badge, the next Elite Four member or the Champion. Caps come from the extracted trainer data and are listed on the wiki's level-cap page.
  - The engine blocks battles that would push a Pokémon over the cap: `battle_turn` warns, and the grind helper refuses. If a mandatory battle pushes a Pokémon over the cap anyway, that's logged as a `rule_note` and isn't counted as a violation.
  - A Pokémon that is already over the cap is benched until the cap rises. On hacks with an always-on party-wide EXP Share (like Seaglass), "benched" means **boxed**: any party member gains EXP.
- **First encounter per area only.** Areas are named from map data; the user can define custom area groupings.
- **Faint = dead.** Dead Pokémon are moved to the graveyard box and can't be used again.
- **Everything caught gets a nickname.**
- **Dupes clause:** an encounter whose species line was already caught doesn't count, and the next one on that route does.
- **Shiny clause:** shinies may always be caught.
- **Static and gift Pokémon** count as that area's encounter (configurable).
- **Optional:** a list of banned items.
- **The run is lost when the whole party is dead.**
- The engine is consulted by `catch`, `find_encounter`, `battle_turn` and party changes. Breaking a rule blocks the action, and the reason goes back to Claude.

### 5.8 Save states
- **Automatic save states:** at the start of every goal (a rolling buffer), before every trainer or boss battle, and on every logged milestone.
- **Only for crash recovery** (emulator crash, softlock, pipeline bug).
- Loading one needs a recovery reason recorded in `events.jsonl` (`recovery` event). It's an operator-only command that Claude can't call.

### 5.9 Per-ROM wiki
- Each ROM folder has a `wiki/` set up with the installed `llm-wiki` plugin (`create-wiki`).
- **Superseded by D-093:** the reference data below is served by M5's lookup tools over `extracted/` (with the run's state applied), not as generated wiki pages. The wiki keeps unstructured knowledge only. Original text, kept for history — reference pages every ROM wiki has. These are generated by code from `extracted/`, with no LLM tokens, and regenerated whenever extraction is rerun:

  | Page | Contents | Source |
  |---|---|---|
  | Gyms and level caps | Each gym leader in order, level cap, full team with movesets, items and abilities. Also Elite Four and Champion. | Trainer table and map-script scan |
  | Trainers | Every trainer by map: party, levels, movesets, abilities, held items, rematch and double-battle flags | Trainer table and map-script scan |
  | Pokédex | Every obtainable species: types, base stats, abilities, catch rate, EV yield, growth rate, evolutions, level-up, TM/HM and tutor learnsets, encounter locations with methods, rates and levels, plus gift and static sources | Species, learnset, evolution and encounter tables, plus the map-script scan |
  | Moves | Every move: type, power, accuracy, PP, priority, effect, in-game description | Move table and description text |
  | Type chart | Super-effective, not very effective and immune pairs, including any hack changes | Type-effectiveness table |
  | Items | Every item location: item balls, hidden items, NPC gifts, shops, TMs | Map events and the map-script scan |

  - **Gym order:** for vanilla games it comes from the bundled profile. For hacks it's inferred from trainer class plus the badge flags set in the gym scripts, then confirmed once by the user and stored in `profile.json`.
  - **Coverage gaps:** anything the extractor couldn't place (for example items given by unusual custom scripts) is marked "unverified" on its page and filled in during play or from documents ingested later.
- **Raw sources:** the profile verification report, extraction summaries, and run retrospectives. **Other documents about the ROM** (hack docs, the creator's location guides, changelogs) can be added at any time with the `llm-wiki` `ingest` skill.
- **Learned pages:** an area page per area (hazards, tips), puzzle solutions (including answers the user gave), boss strategy pages, engine quirks, and lessons learned.
- **Updated at the end of each chapter and each run** through a retrospective step, plus whenever the user answers a question.
- **Queried before goals that touch the unknown**, such as a new area, a puzzle or a boss.

### 5.10 Sessions, orchestration and cost
- The player is a Claude Code session using the MCP server, **started by the user**. There is no unattended runner. Each session resumes from `state.json`, `run.md` (a short running summary and current objective) and the recent event-log tail. Nothing depends on chat history.
- Session rotation happens only in a safe overworld state (lesson from ClaudeUnbound).
- **Progress watchdog:** a step budget per goal and per objective. If there's no progress (no new map, flag or badge) for N goals, Claude is pushed to ask the user. Cost is tracked per chapter as a difference, not a running total.

### 5.11 Startup script (`./start.sh <rom-id> [run-id]`)
One command starts a play session:
1. Resolve the ROM folder and the run, creating the run from a `rules.yaml` template if it's new.
2. Launch mGBA with the ROM.
3. Load the bridge:
   - **mGBA 0.10.5 (default):** AppleScript drives mGBA's own menus (Tools → Scripting, then File → Load script…) and types the path to `bridge.lua` into the file dialog. This needs a one-time macOS Accessibility permission for the terminal or Claude app.
   - **If `MGBA` points to a nightly build:** use `--script` instead, with no GUI automation.
4. Wait for the bridge to answer a ping. Retry or fail with a clear message, for example that a stale mGBA is holding the port.
5. Optionally load the run's latest crash-recovery save state (only with `--recover`, which writes a `recovery` event).
6. Print the run summary (`run.md`, party, current objective) for the Claude session to pick up.

`./stop.sh` writes a final save state, flushes the logs and quits mGBA.

### 5.12 UI (M7, built after the backend) and the contracts M4/M5 provide for it
Direction (D-071; full research and wireframes: https://claude.ai/artifact/LAWGGgZ6WBqpd7JwM2efzW):
- **Stream overlay:** a transparent 1920×1080 OBS browser source. mGBA is captured by OBS at 6× (1440×960, top-left). A full-height right column 480 px wide holds the run header, the decision card and the reasoning feed. A 1440×120 team bar sits under the game. A tracker scene (auto-filled Nuzlocke list, box, graveyard) and a memorial card on death are separate scenes. Boss teams and encounter tables are not shown on stream.
- **Management app:** ROMs and onboarding, investigation (discover steps, evidence, questions, tables), extracted data, the wiki, stories and runs, the `rules.yaml` editor, and the event log and chapters.
- **Stack:** a FastAPI UI server (same uv project, separate from the MCP server) tails run files and pushes snapshot + events over a WebSocket that can resume by event id. Svelte (Vite, TypeScript) client. Sprites come from the ROM. The UI never presses buttons.
- **Stories:** a story is a lineage of attempts with the same rules and nickname theme; the attempt number counts runs within it.

Contracts M4/M5 deliver so the UI needs no backend rework (D-072):
- `decision` events `{kind, context, options[{label, numbers}], chosen, reason}`; battle turns embed their preview; `battle_turn` and `catch` take an optional `reason`.
- A `narrate(text, mood?)` MCP tool writing `narration` events, and `goal_start` / `goal_end` from the executor.
- `runs/<run>/state.json`, rewritten atomically after every tool call (party with moves and PP, location and area, mode, badges, money, goal, level cap, last event id).
- `runs/<run>/run.json` `{story, attempt, status, started, ended, rules_hash, nickname_theme}` and `roms/<id>/stories.yaml`. Counts are derived from events.
- M4: `extracted/areas.json` (story order, encounter tables), `extracted/bosses.json` (ordered, class, location, cap, team), and `extracted/sprites/` PNGs with a `sprites.json` manifest (front frames, back, shiny, party icons, trainers, items).
- `encounter` events carry `area_id`, method, shiny and the rules verdict; outcomes `caught | fled | fainted | ran`.
- Discovery writes `roms/<id>/discovery.json` and takes answers through a callback; `nuz tables --json`.
- Event ids are monotonic; fields not fit for stream are marked `stream_safe: false`.

## 6. Event log (contract with the script writer)

`roms/<id>/runs/<run>/events.jsonl` is append-only, one JSON object per line:

```json
{"id":"e000123","t":"2026-11-14T10:22:03Z","frame":1234567,"segment":2,"chapter":3,
 "type":"catch","map":"ROUTE_104","xy":[12,30],
 "data":{"species":"Wingull","nick":"Gale","lv":9,"nature":"Modest","ability":"Keen Eye","ball":"Poke Ball"},
 "source":"tracker|claude|user|rules","shot":"shots/e000123.png","save":"saves/e000123.ss0","note":"optional free text"}
```

Event types:

| Group | Types |
|---|---|
| Story and world | `chapter_start`, `chapter_end`, `map_enter`, `dialogue` (speaker if known, text), `cutscene`, `item_get`, `badge`, `flag_set` (named story flags) |
| Pokémon | `encounter`, `catch`, `encounter_failed` (fled or KO'd, with the rules verdict), `nickname`, `level_up`, `move_learned`, `evolution`, `party_change` |
| Battles | `battle_start` (type, opponent, party preview), `turn` (actions, damage, crits, misses, status, calc odds), `battle_end` (result, MVP, close calls) |
| Nuzlocke | `faint_death` (cause, killer, turn), `rule_block`, `run_end` |
| Meta | `decision` (Claude's reasoning in 1–3 sentences, attached to goals, catches and battle turns), `user_help`, `recovery`, `manual_input` |

- **Chapters: 5 per badge.** Each badge segment (from the start or previous badge up to and including the next gym win) is split into **5 chapters**, and each chapter becomes one 4-page comic. The Elite Four and Champion segment is also 5 chapters.
  - The split happens **after** the segment ends, when the badge is earned, because story beats can't be known ahead of time.
  - Code first proposes cut points at natural boundaries: arriving in a town, a catch, a death, a rival fight, a key story flag. Claude then picks the 4 cuts that make the most balanced and dramatic chapters, in one cheap call over the segment's event summary.
  - The cuts are written back as `chapter_start` and `chapter_end` events. Each event in the log carries `segment` (badge number) and `chapter` (1–5) once the split is done; before that, `chapter` is null.
- **Screenshots:** taken automatically for `chapter_*`, `catch`, `evolution`, `badge`, `faint_death`, `battle_start` and `battle_end`, and for key `dialogue` lines. Claude can request more.
- Each chapter also gets `chapters/s<segment>-c<chapter>.md`: a code-generated summary plus 3–5 lines of Claude-written highlights. These are what the script writer starts from.

**Downstream: Higgsfield.** Comic art, image generation and possibly video will be made later with the Higgsfield MCP, working from the script writer's scripts. That stays out of scope here. To help it keep characters consistent, the pipeline also exports **visual reference assets**, extracted from the ROM by code:
- Front and back battle sprites for every species, with normal and shiny palettes, as PNG.
- Trainer sprites (player, rival, gym leaders, bosses) and overworld sprites.
- A **cast sheet per run**, `runs/<run>/cast.json`, listing each nicknamed party member and its species, sprite references, nature and personality notes, and key moments (event ids). It's updated on catch, evolution and death.
- Location reference screenshots, taken on the first entry to each map.

Event `shot` fields and the cast sheet point to these files, so a script can cite exact references for each panel.

## 7. Folder layout

```
nuzlocke-pipeline/
  pipeline/
    bridge/bridge.lua, json.lua
    emu/client.py               # TCP client, batching
    rom/profile.py, discover.py, extract.py, charmap.py, profiles/{BPEE,BPRE,BPGE,AXVE,AXPE}.json
    state/decode.py, tracker.py, events.py
    exec/navigator.py, dialog.py, executor.py
    battle/actor.py
    calc/server.mjs, client.py
    nuzlocke/rules.py
    mcp_server.py
    cli.py                      # profile-rom, extract, new-run, recover, report
  roms/<rom-id>/                # rom-id = slug of title + SHA1 prefix
    rom/  (.gba, optional .ips/.ups/.bps patch)
    profile.json, profile_report.md
    extracted/
    wiki/                       # llm-wiki
    runs/<run-id>/rules.yaml, run.md, state.json, events.jsonl, chapters/, shots/, saves/
  start.sh, stop.sh             # session startup / shutdown (section 5.11)
  docs/
  tests/                        # offline: decoders against saved RAM dumps and save states
```

The existing `rom/` files move to `roms/seaglass-3.0-b9f4d332/rom/` (primary) and `roms/emerald-us-f3ae0881/rom/` (reference fixture).

Git: the repository tracks code, docs, profiles, extracted data, wikis, run logs and chapter files. It **ignores** ROMs and patches (`*.gba`, `*.ips`, `*.ups`, `*.bps`), save states, battery saves (`*.sav`) and screenshots, which are large and binary. ROMs are never committed.

## 8. Milestones

| Milestone | Scope | Done when |
|---|---|---|
| **M0 Setup** | Node, uv project, folder layout, ROMs moved, git | `cli.py --help` works |
| **M1 Bridge + onboarding + state** | Lua bridge, client, `start.sh` / `stop.sh`, `onboard-rom` (feature survey), address discovery for Seaglass (checked against the vanilla Emerald fixture), party, position and mode decoding | `./start.sh` brings up a working bridge on 0.10.5 with no manual clicks; Seaglass feature survey confirmed by the user; `get_state` is correct on live Seaglass (party decrypted, position updates when walking) |
| **M2 Moving around** | Live grid read, A*, `walk_to`, dialogue handler, interrupts, following-Pokémon handling | Walks from the truck to Birch's lab and to Route 101 tall grass with zero screenshots |
| **M3 Battle + calc** | Calc service in expansion mechanics mode, battle decode, `battle_turn` / `preview`, catch | Wins the first rival fight; calc numbers match the Showdown website for the same sets |
| **M4 ROM extraction + wiki** | Expansion-format extractor and map-script scan, the llm-wiki for unstructured knowledge with the hack's docs ingested (D-093), level caps from trainer data (checked against Seaglass's own caps); `areas.json`, `bosses.json`, sprite export with manifest, `tables --json`, discovery progress file (§5.12) | Extracted data matches Seaglass's documentation and in-game checks on spot checks |
| **M5 Nuzlocke + log** | Rules engine (with level caps), event log, 5-chapter split, save-state policy, `ask_user`, `travel_to` across maps; `decision`/`narration`/goal events, `narrate` tool, `state.json`, `run.json` and stories, encounter verdicts (§5.12); `nickname(name)` naming-screen driver with the uniqueness check and the `rules.yaml` theme (D-073); lookup tools `area_info`, `species_info`, `boss_info`, `find_item`, `next_boss` over `extracted/` with run state applied: method availability, dupes-clause odds, caps (D-086, D-093) | Plays to badge 1 under Nuzlocke rules with a complete log split into 5 chapters |
| **M6 Generality** | Discovery for a FireRed-based CFRU hack (e.g. Unbound) | Onboarding plus M1–M2 checks pass |
| **M7 UI** | After the backend (§5.12): UI server and stream overlay, then tracker and memorial scenes, then the management app, then wiki/event-log views and the in-app video spike | A replayed run drives the overlay in OBS with no manual input |

Then a full Seaglass Nuzlocke run, and more hacks after that.

## 9. Decided by the user
- Goal-level control. Code does all stepping, state tracking and logging; Claude only sets goals and makes decisions.
- Programmatic memory and ROM data, not vision-first play.
- A per-ROM folder with a living llm-wiki; ROMs are reused across runs and challenges.
- The calc is part of the pipeline.
- Comic scripting and art belong to a separate writer; this project delivers the event log.
- Scope: English Gen 3 Pokémon hacks only.
- Puzzles go to the user.
- Level caps are on by default: the highest level on the next gym leader's team.
- 5 chapters per badge segment.
- Sessions are started by the user, through a startup script that launches mGBA 0.10.5 and loads the bridge with no manual steps.
- Every ROM wiki contains the six reference pages (gyms and caps, trainers, Pokédex, moves, type chart, items). Other documents are ingested later. **Superseded by D-093 (user, 2026-11-17):** reference data comes from lookup tools; the wiki holds docs, puzzle answers and learned knowledge.
- The project is a git repo.
- Comic, image and video generation will use the Higgsfield MCP later, from the scripts. Out of scope here except for exporting visual reference assets.
- Primary test ROM is Pokémon Emerald Seaglass 3.0, so hack support is built from the start.
- Run rules are per-run settings, with defaults: white-out ends the run; dupes and shiny clauses on; static and gift Pokémon count; Shedinja counts as a standard encounter; fishing and surf aren't separate; repel manipulation allowed; battle items allowed; Set style; wiki-fair hidden information; level caps on, over-cap Pokémon benched, grinding up to the cap.
- Built-in hack features such as level caps are found when a ROM is added (onboarding survey).

## 10. My calls (correct any of these)
- Python for the pipeline, a Lua bridge, Node only for the calc.
- Our own bridge rather than mcp-mgba, built for both 0.10.5 and the nightly.
- Bridge port 8888.
- Keeping vanilla Emerald as a reference fixture for checking decoders.
- In-game cheats and codes forbidden in challenge runs.
- Chapter cuts made after each badge, with code proposing cut points and Claude choosing among them.
- AppleScript automation of mGBA's menus to load the bridge on 0.10.5.
- Code policy for trivial battles; Claude decides risky ones.
- Save states for crash recovery only, with every use logged.
- ROMs, save states and screenshots stay out of git.

## 11. Left to the builder
- Exact RAM symbol list per base game, and the pattern-search signatures.
- The A* cost model (turn penalty, grass avoidance when not hunting encounters).
- How to tell modes apart (callback pointers compared with battle flags and text printer state).
- How the calc data is plugged in (per-call overrides or the `adaptable` layer).
- Event names for story flags, mapped from decompilation flag names.
