# M5b: rules engine, lookups and items — design

Status: approved by the user 2026-11-17 (short design shown in chat). Parent: spec §5.7; D-007, D-070, D-086, D-093,
D-101; builds on 5a (`pipeline/run/`, D-103..D-108).

## Intent
The run's Nuzlocke rules are enforced by code, not by the agent's memory, and the agent can look up ROM facts with the
run's state applied (what is still new to catch here, which method is open, what the next boss has, where to buy an
item, what a ball does). Every verdict is an event in the 5a log, so the comic writer and UI see the rules at work.

## Goals
- `rules.yaml` (the run's copy, D-103) drives every rule; changing a setting changes behaviour without code changes.
- Encounter verdicts, catches, gifts, deaths, white-outs and the run's end are written as events by the engine.
- A move that breaks a rule is refused before anything is pressed, with the reason in the tool result.
- Lookup tools answer from `extracted/` + run state. `extracted/items.json` adds structured item data.

## Non-goals / anti-goals
- No PC box or graveyard moves, no nickname typing, no `find_encounter` (5c). 5b only decides and records.
- No hard-coded addresses (D-050/D-055). Item struct fields are found by anchors, like the other tables.
- Lookup results never go to the stream overlay (hidden info / spoilers); lookups are read-only and unrecorded.
- The engine never edits or deletes events; its state is always a fold over `events.jsonl` (restart-safe).

## Approaches
1. **Fold over events (chosen).** A `RunLedger` rebuilds the run's Nuzlocke state (areas used, families caught, dead
   Pokémon, nicknames) from `events.jsonl`; the engine hooks into the recorder after each tool call. Restart-safe for
   free, one source of truth, matches D-071 ("deaths and catches are derived from events, never stored").
2. Separate `nuzlocke.json` state file — faster reads, but two sources of truth that can disagree after a crash.
3. Rules checked by the agent from a prompt — rejected: the user wants rules enforced, and the log needs verdicts.

## Design

### Package `pipeline/nuzlocke/`
- **`rules.py`** — `load_rules(run_dir) -> Rules` (dataclass over the run's `rules.yaml`, defaults from the template
  for missing keys).
- **`families.py`** — `families(learnsets) -> dict[species_id, family_id]`. Family = connected component of the
  evolution graph in `extracted/learnsets.json` (`evolutions[].target`), id = the lowest species id in it (the base
  form for Gen-ordered dexes). Branching lines (Eevee, Wurmple) are one family. Shedinja is its own family when
  `encounters.shedinja == standard_encounter` (D-007).
- **`ledger.py`** — `RunLedger.from_events(events, areas, families) -> RunLedger` with `areas_used: dict[area_id,
  event_id]`, `families_caught: set`, `party_mons` known by personality value, `dead: dict[personality, event_id]`,
  `nicknames: set`, `run_over: bool`, `open_encounter` (the encounter of the battle in progress, if any).
  `ledger.apply(event)` folds one event; the engine keeps one ledger and applies each event it or the recorder writes.
- **`engine.py`** — `RulesEngine(run, rules, extracted, tables)`:
  - `check(tool, args, state) -> str | None` before the tool runs: a reason string refuses the call
    (`failed/rule_blocked`, nothing pressed). Refusals: `catch` when the open encounter's verdict is not catchable
    (`area_used`, a dupe that the rules forbid catching, a trainer battle); any play tool when the run is over
    (`run_over`).
  - `after(tool, args, result, before, after, emitted_events) -> list[event]` after the recorder's derived events:
    writes the rule events below through the same `EventLog`, asks `SavePolicy.milestone` for catch/death/badge/
    evolution and the screenshot hook for catch/death/badge/evolution (D-102), and returns `rules` notes to add to
    the result (e.g. level-cap warnings).
- The recorder calls `engine.check` before `goal_start` (a refusal still writes `goal_start`/`goal_end` with status
  `failed`, reason `rule_blocked`) and `engine.after` before `goal_end`. Without a run, nothing changes (5a's
  `no_run`).

### Rule events (source `rules`)
- **`encounter`** on a wild or static `battle_start`: `{area_id, area_name, method, species, species_name, family,
  level, shiny, verdict, why}`. `method` is the encounter table the map uses for that terrain (land / water /
  rod from the last `use_item`/fishing, `static` for script battles; `unknown` when it can't be told — the verdict
  does not depend on it unless `separate_fishing_surf` is true). Verdicts:
  - `counts` — the area's first encounter (or first of that method when `separate_fishing_surf`); catchable.
  - `dupe` — family already caught and `dupes_clause` on; the area's encounter is not used; catching is refused.
  - `shiny` — `shiny_clause` on; catchable and does not use the area if the area was already used.
  - `area_used` — the area's encounter is used; catching is refused (fighting/running is fine).
  - `no_area` — the map belongs to no area in `areas.json`; treated as `counts` with `why` saying so.
- **`encounter_end`** on that battle's `battle_end`: `{encounter: <event id>, outcome: caught|fled|fainted|ran}`.
  An encounter with verdict `counts` uses the area whatever the outcome (standard Nuzlocke).
- **`catch`** `{encounter, species, family, personality, nickname (null until 5c), level}` with milestone save + shot.
- **`gift`** when the party (or PC count, if readable) gains a Pokémon outside a battle: `{area_id, species, family,
  personality, counts: bool}`. `counts` follows `static_and_gift_count`; the **starter** (the gift that takes the
  party from 0 to 1) never counts. A gift in an area whose encounter is used is still received (games give gifts)
  and logged with `counts: false, why: "area already used"`.
- **`death`** when a party Pokémon's HP becomes 0 (per personality, once): `{personality, species, nickname, level,
  cause: {opponent, move?} from the battle turn when known}` + milestone save + shot. It stays dead after revives
  (any later use is a `rule_note` violation; the box move is 5c's).
- **`whiteout`** (all party HP 0, or the game's white-out text / warp) → if `whiteout == run_ends`: `run_end
  {status: lost, why}` and `run.json` status `lost` (`set_status`). All party dead also ends the run.
- **`rule_note`** — things that are logged, not blocked: an over-cap level from a mandatory battle, a dead Pokémon
  used, a nickname missing after a catch (until 5c drives the naming screen).
- **`badge`** when the badge count rises: `{badge, new_cap}` + milestone save + shot.
- `evolution` already comes from 5a's battle `new_events`; the engine only adds the milestone save + shot.

### Level cap
- Cap = `bosses.json` segment cap for the current badge count (as 5a's `state.json`).
- After every battle-related tool: party members above the cap are listed in the result's `rules.over_cap` and in
  `state.json` `over_cap`; `battle_turn` results add a warning when a party member is within one level of the cap
  (EXP could push it over). Nothing is blocked in 5b; 5c benches.

### `state.json` additions
`nuzlocke: {areas_used: n, families_caught: n, dead: [names], over_cap: [names], open_encounter: {verdict, species}
| null, run_over: bool}`.

### Lookup tools (MCP, read-only, not recorded, work without an active run but then skip run-state fields)
- **`area_info(area="here")`** — area by id, name or `"here"` (current map). Returns its maps, whether its encounter
  is used (and by what), and per method: `open` (now) or `opens` (requirement: badge + HM item for Surf/Rock Smash,
  rod item in bag for rods, from `story.py`'s `HM_BADGE`/`METHOD_HM`/`METHOD_ROD`), the slot list grouped by family
  with each family's total chance, `new` (family not caught) and **`odds_new`**: chances renormalised over the
  families still new when `dupes_clause` is on (D-086), plus level range. Also gifts/static Pokémon in the area from
  `script_events.json`.
- **`species_info(name)`** — types, base stats, abilities, catch rate, family and family members' evolution
  methods, level-up moves up to the cap, TM/tutor names, where it can be found (areas + methods, gifts, statics),
  and whether its family is caught/dead in this run.
- **`boss_info(name_or_id)`** / **`next_boss()`** — team with levels, moves, items and abilities from
  `trainers.json` + `bosses.json`, the segment cap, and the boss's map.
- **`find_item(name)`** — where to get it: shops (with the badge/flag condition of each shop variant when known),
  item balls, hidden items, gifts, with area names and segments; whether an item ball's flag is already set (taken)
  when a run is active.
- **`item_info(name)`** — the `items.json` entry plus, for balls, the modifier rule; for a run, how many are in the
  bag.

### `extracted/items.json` (new extractor `pipeline/rom/extract/items.py`, part of `nuz extract`)
Per named item: `{id, name, pocket, price, description, hold_effect, hold_param, battle_usage, field_use,
effect: {...}, tm_move?, sources: [...]}`.
- Struct fields after the name (expansion 1.9.3 `struct Item`: price, secondaryId, fieldUseFunc, description, effect
  pointer, name, holdEffect, holdEffectParam, importance, pocket, type, battleUsage, flingPower …) are located by
  anchors, like D-084: Poké Ball price 200 and pocket = balls, Potion heals 20 HP, Leftovers' hold effect non-zero
  and equal to its known enum value, X Attack's battle usage = stat boost. Names of hold effects come from a
  per-generation enum table in the repo (expansion 1.9.3 `HOLD_EFFECT_*` order), checked on a few anchors.
- `effect` decodes the item-effect byte array (expansion `gItemEffect_*` layout: stat boosts, status cures, HP
  amount/percent/full, PP restore, revive, EV/level/evolution) into named fields, e.g. `{heal_hp: 20}`,
  `{cure: ["poison"]}`, `{stat_stage: {atk: 2}}`, `{revive: "half"}`.
- `sources` merges `script_events.json` (`shop`, `item_ball`, `hidden_item`, `gift_item`) with area ids.
- `extraction_report.md` gets an Items section with the anchors used and counts of decoded effects.

### Balls and catch chance (`pipeline/battle/catching.py`)
- A per-generation table of ball modifiers (Net ×3.5 Bug/Water, Dusk ×3 night/caves, Quick ×5 turn 1, Timer,
  Repeat ×3.5 if family caught, Nest, Dive, Level, Lure, Heavy, Love, Moon, Fast, Dream, Beast, Master; Gen 3/4
  vs Gen 7+ values) keyed by the ROM's battle mechanics generation (the calc gen already used, D-054 era).
- `catch_chance(species catch rate, max_hp, hp, status, ball, context) -> float` with the Gen 5+ formula (four shake
  checks) and critical capture left out (noted). The wild battle preview adds `catch: [{ball, count, chance}]` for
  balls in the bag; `item_info` shows the modifier rule.

## Left to the builder
How each method is told apart at encounter time (terrain under the player, fishing state); the exact `struct Item`
offsets (found by anchors); the hold-effect enum table source; how a white-out is detected most reliably (prefer RAM
state over text). Each choice goes under "Decisions" in the implementer's report.

## Checks
Unit tests: families (Eevee, Wurmple, Shedinja), ledger fold and restart, each verdict, catch refusal, starter
exemption, death once per Pokémon, run end on white-out, odds renormalisation, ball formula against known values.
ROM tests (`needs_rom`): Potion/Super Potion/Antidote/X Attack/Leftovers/Poké Ball entries; Route 102 odds.
Live: a wild battle produces `encounter` with the right area and verdict; a second one on the same route is
`area_used` and `catch` is refused; `area_info here` and `item_info "Net Ball"` answer.

## Builder check (settled by Claude, 2026-11-17)
None of the questions needed the user; each answer below is Claude's call.
- **Items extractor:** `pipeline/rom/extract/items.py` already exists (TM/HM, D-084). Extend it to write
  `items.json`; don't add a second module. Effects are a separate plan task from price/pocket/description/sources.
- **Species data:** new `extracted/species.json` (types, base stats, abilities, catch rate, family id, evolutions with
  method names from an expansion 1.9.3 `EVO_*` table in the repo) so every lookup answers from `extracted/` alone.
- **Family id** = the species in the component with no incoming evolution edge (lowest id if several), not simply the
  lowest id (Seaglass ids are not dex-ordered).
- **Map → area:** through `areas.json` `maps` (interiors belong to their area); otherwise `no_area`.
- **Method:** ship `unknown` except where cheaply known (`static` for a wild battle started by `interact`, rods from a
  rod-use event). Only matters when `separate_fishing_surf` is true.
- **Enemy identity** (species, level, personality, shiny) comes from the after-state's enemy party at `battle_start`;
  a `battle_start` with kind None is resolved from that state (trainer flag / enemy party).
- **Writing events:** the recorder gets a public `emit(type, data, *, source, state, shot, save)` that keeps its
  last-seen id in step; the engine writes only through it. The refusal check runs after `goal_start` and before the
  tool call; the goal ends `failed/rule_blocked`.
- **Outcome vocabulary:** map the battle layer's `battle_end.outcome` onto caught|fled|fainted|ran (builder lists the
  mapping in the report).
- **Gifts:** any party gain outside a battle (gift, trade, egg, fossil) is a `gift` event; `counts` follows
  `static_and_gift_count`; starter exempt.
- **White-out:** RAM first (all party HP 0, then a warp); `continue_with_penalty` logs `whiteout` without ending the run.
- **Deaths:** from snapshots plus battle `fainted` new_events; a faint-and-revive inside one call without either is
  accepted as missed.
- **Bag counts:** reuse the existing bag reading from `pipeline/battle/catch.py`; omit counts when the bag isn't
  discovered.
- **Shiny** overrides the dupes clause and never uses the area. **Statics** in a used area: catchable only when
  `static_and_gift_count` is false.
- **Level cap:** warnings only in 5b; `grinding: up_to_cap` is enforced by 5c's grind helper.
