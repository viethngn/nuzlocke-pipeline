# M3 Battle + Calc Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Claude fights battles with goal tools: `battle_preview()` shows a damage-calc matrix from the local @smogon/calc fed with Seaglass's own data, `battle_turn(action)` drives the menus and reports the outcome, and `catch(ball)` throws a ball. Exit: win the first rival fight with zero screenshots, with calc numbers matching the Showdown website for the same sets.

**Architecture:**
- **Seaglass data:** species, moves, abilities and items come from ROM tables. They are found by their name strings, with no symbol file, and recorded in the profile with evidence.
- **Live battle state:** `gBattleMons`, the menu cursors, the controller state and the battle text come from RAM. They are found by a guided discovery step in a wild battle.
- **Calc service:** a Node process running `@smogon/calc`, with Gen 9 mechanics and per-call overrides built from the ROM data.
- **Battle executor:** navigates the action and move menus by cursor values, waits for the next decision point, and returns the result contract from spec 5.5.

**Tech Stack:** Python 3.12 (uv), the Lua bridge, Node 26 (Homebrew) with `@smogon/calc` 0.12.0 pinned in `pipeline/calc/package.json`, and the mcp FastMCP server.

**Spec:** `docs/superpowers/specs/2026-11-14-nuzlocke-pipeline-design.md`, sections 5.5 (`battle_turn`, `battle_preview`, `catch`), 5.6 (battle actor and calc service), 8 (the M3 row) and 11 (how the calc data is plugged in is left to the builder). Decision model: `docs/superpowers/specs/2026-11-15-agent-decisions.md`. Decision log: `docs/decision-log.md`.

## Global Constraints

- Every RAM address and ROM table offset goes in `roms/<id>/profile.json` with evidence. ROM tables go under a new `rom_tables` key: `{name: {addr, stride, count, evidence}}`. Vanilla addresses are priors only.
- Struct layouts come from pokeemerald-expansion `expansion/1.9.3` (`include/pokemon.h`: `SpeciesInfo`, `MoveInfo`, `BattlePokemon`; `include/constants/pokemon.h`). **The offset comments in those headers are unreliable** (`BattlePokemon.hp` is commented 0x29 but is u16-aligned). Compute offsets with C alignment rules, and confirm them against live or ROM values before trusting them.
- Expansion constants:
  - Types: NONE 0, NORMAL 1, FIGHTING 2, FLYING 3, POISON 4, GROUND 5, ROCK 6, BUG 7, GHOST 8, STEEL 9, MYSTERY 10, FIRE 11, WATER 12, GRASS 13, ELECTRIC 14, PSYCHIC 15, ICE 16, DRAGON 17, DARK 18, FAIRY 19, STELLAR 20.
  - Damage category: PHYSICAL 0, SPECIAL 1, STATUS 2.
  - `POKEMON_NAME_LENGTH = 12`.
  - `BATTLE_TYPE_DOUBLE = 1<<0`, `BATTLE_TYPE_TRAINER = 1<<3`.
- `MoveInfo` (1.9.3) starts with `const u8 *name` @0, `const u8 *description` @4, `u16 effect` @8, then the u16 bitfield @0xA (`type:5, category:2, power:9`), the u16 @0xC (`accuracy:7, target:9`), and `u8 pp` @0xE. The stride is discovered.
- `SpeciesInfo` (1.9.3) has base stats as u8 @0..5 (HP, Atk, Def, Spe, SpA, SpD), `types[2]` @6, `catchRate` @8, `abilities[3]` u16 @0x18, `categoryName[13]` @0x1F and `speciesName[13]` @0x2C. The stride is discovered and depends on build flags.
- Calc: Node runs `pipeline/calc/calc.mjs`, JSON lines over stdio, with `@smogon/calc` pinned to exactly `0.12.0` and `package-lock.json` committed (`node_modules/` git-ignored). Generation 9 mechanics.
- The LLM is never in the menu loop. Battle goals return the spec 5.5 shape `{status, goal, reason, steps, state_summary, new_events: [], hint}`.
- Never press A on an unknown prompt in battle (learn-move, nickname, switch-in). Stop with `interrupted/choice_prompt` and the text.
- Python 3.12, `uv run pytest` green, live tests marked `live`. ROMs and saves are never committed.
- **Decision log:** implementers list every open choice and deviation under "Decisions" in their report. The main session appends them to `docs/decision-log.md` (next `D-NNN`). Rulings and live findings are logged the same way.

## Review Focus

1. **A species, move or ability name unknown to @smogon/calc** (a Seaglass custom, a form like Spiky-Eared Pichu). The calc still returns numbers through a fallback species or move with full overrides, and the preview says the fallback was used. Test: Task 5 `test_unknown_species_uses_override_fallback`.
2. **A move with 0 PP chosen, or a "run" in a trainer battle.** `battle_turn` refuses with `failed/illegal_action` and presses nothing. Test: Task 6 `test_zero_pp_refused_no_press`.
3. **A level-up "learn a new move?" prompt after the battle.** `battle_turn` stops at the prompt (`interrupted/choice_prompt`, text included) and never answers it. Test: Task 6 `test_learn_move_prompt_interrupts`.
4. **The battle ends while waiting (KO, run, catch).** The result is `done/battle_won`, `battle_lost`, `ran` or `caught`, with the EXP and level text collected, and mode back to the overworld. Test: Task 6 `test_battle_end_reports_outcome`.
6. **STAB follows the Pokémon's actual types** (D-052): a Fire move from Torchic gets 1.5×, and the same move from a non-Fire Pokémon doesn't. Types come from `gBattleMons`, so Seaglass's retyped species get STAB on their new types. Tests: Task 1 `test_stab_applied`, Task 5 `test_overrides_take_rom_types`.
5. **Seaglass changed a Pokémon's types or stats** (Blastoise is Water/Steel, Butterfree is Bug/Psychic). The calc uses ROM data, not Showdown's. Test: Task 2 `test_seaglass_type_changes` (skip if the ROM is missing) and Task 5 `test_overrides_take_rom_types`.

---

### Task 1: Calc service (Node + @smogon/calc)

**Files:**
- Create: `pipeline/calc/package.json`, `pipeline/calc/package-lock.json`, `pipeline/calc/calc.mjs`, `pipeline/calc/service.py`, `tests/test_calc.py`
- Modify: `.gitignore` (`pipeline/calc/node_modules/`), `README.md` (`npm ci --prefix pipeline/calc` setup line), `start.sh` (runs `npm ci` once if `node_modules` is missing)

**Interfaces:**
- `calc.mjs` reads one JSON request per line: `{"id", "attacker": PokemonSpec, "defender": PokemonSpec, "move": MoveSpec, "field": {}}`. Here `PokemonSpec = {"species", "level", "ability"?, "item"?, "nature"?, "ivs"?, "evs"?, "boosts"?, "status"?, "curHP"?, "overrides"?: {"types"?, "baseStats"?}}` and `MoveSpec = {"name", "overrides"?: {"basePower"?, "type"?, "category"?}}`. It writes `{"id", "ok": true, "damage": [16 rolls], "min", "max", "minPct", "maxPct", "desc", "koChance"}` or `{"id", "ok": false, "error"}`. It must never crash on bad input. Generation 9.
- `class CalcService` with `calc(attacker: dict, defender: dict, move: dict) -> dict` and `close()`. It lazily starts `node pipeline/calc/calc.mjs`, restarts once if the process died, and raises `CalcError` with the message when `ok` is false.
- [ ] **Step 1:** Write failing tests:
  - `test_known_calc`: Gen 9, level 100 Garchomp (Jolly, 252 Atk) Earthquake into level 100 Heatran (252 HP, 0 Def). Assert `minPct`/`maxPct` equal the values the controller fetched from calc.pokemonshowdown.com, stored in `tests/fixtures/calc_parity.json`. Write the test now against that file; the controller fills in the numbers.
  - `test_overrides_change_damage` (a basePower override changes the result).
  - `test_stab_applied` (D-052): the same attacker, defender and move, with only the attacker's `overrides.types` changed to include or exclude the move's type, gives a max damage ratio of about 1.5 (within roll rounding). No Tera type is ever set.
  - `test_bad_species_error` (`CalcError`, and the service still works afterwards).
  - Skip all three if `node` isn't on PATH.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Run `npm init`, then `npm install --save-exact @smogon/calc@0.12.0`.
- [ ] **Step 4:** Run. Expected: PASS (once the fixture is filled).
- [ ] **Step 5:** Commit `feat: local @smogon/calc service`.
- [ ] **Controller (live):** in the built-in browser, enter 3 sets on calc.pokemonshowdown.com (the fixture case, plus two Gen 3-ish cases at level 5–15), record their % ranges in `tests/fixtures/calc_parity.json`, and confirm the service matches.

### Task 2: ROM tables (species, moves, abilities, items) found by name

**Files:**
- Create: `pipeline/rom/tables.py`, `tests/test_tables.py`
- Modify: `pipeline/rom/profile.py` (a `rom_tables` field, round-tripped), `pipeline/cli.py` (`nuz tables <rom-id>` finds the tables and writes them into the profile)

**Interfaces:**
- `find_name_table(rom, first: str, second: str, name_len: int) -> (addr, stride) | None` for tables whose entries hold the name inline: find `encode_text(first)` and `encode_text(second)` padded name fields. Stride is the distance between them, and it must be a multiple of 4 and between 0x10 and 0x200.
- `find_pointer_table(rom, first: str, second: str) -> (addr, stride) | None` for tables whose entries start with a name pointer (`MoveInfo`): find each name string, then the u32 pointers to it. Pick the pair whose distance repeats (`entry2 − entry1 == stride`, with a third check on entry 3).
- `@dataclass Species(id, name, base: dict, types: tuple[int,int], abilities: tuple[int,int,int], catch_rate)`, `Move(id, name, type, category, power, accuracy, pp)`, plus `Ability(id, name)` and `Item(id, name)`.
- `class RomTables(rom, profile)` with `species(id)`, `move(id)`, `ability(id)`, `item(id)` and `item_id(name)`, cached. `TYPE_NAMES` maps the expansion ids to calc type names ("Normal"… "Fairy"). Names are decoded with `decode_text` and title-cased for display.
- Anchors:
  - species: entry 1 "BULBASAUR", entry 2 "IVYSAUR"; `speciesName` @0x2C, so the entry is the name address − 0x2C.
  - moves: 1 "POUND", 2 "KARATE CHOP", 3 "DOUBLE SLAP" (entry = the slot holding the name pointer).
  - abilities: 1 "STENCH", 2 "DRIZZLE" (`AbilityInfo.name` inline @0; find it, then verify the stride on 3 "SPEED BOOST").
  - items: find the name of "POKé BALL" and the one after it. The item id order isn't pinned, so record the id of each anchor.
  - Each table is verified: Pound has type 1, category 0, power 40, pp 35. Bulbasaur has types (13, 4). Stench and Drizzle names decode.
- [ ] **Step 1:** Write failing tests:
  - synthetic ROM images: `test_find_name_table_stride`, `test_find_pointer_table`, `test_move_bitfields_decode` (type/category/power from the u16 at +0xA)
  - Seaglass (skip if the ROM is missing): `test_seaglass_tables_anchor` (Pound and Bulbasaur as above, and Torchic is id 255 with a Fire type) and `test_seaglass_type_changes` (Blastoise is Water/Steel and Butterfree is Bug/Psychic, per the official doc pp. 4–5)
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Name strings are 0xFF-terminated. A name match must also check the byte after the terminator is in range, so "POUND" doesn't match inside a longer name.
- [ ] **Step 4:** Run. Expected: PASS. **Controller:** run `uv run nuz tables seaglass-3.0-b9f4d332`, then commit the profile and log the table addresses.
- [ ] **Step 5:** Commit `feat: find species/move/ability/item tables by name`.

### Task 3: Split discovery, and discover battle RAM

**Files:**
- Move: `pipeline/rom/discover.py` → package `pipeline/rom/discover/` (`__init__.py` re-exports the public API; `core.py` snapshots, finders, Found, merge and report; `m1.py`, `map.py` and `dialogue.py` hold the existing steps; `battle.py` is new). There is no behaviour change. The existing tests keep their imports via the re-exports.
- Test: `tests/test_discover_battle.py`

**Interfaces:**
- New symbols (discovery step `battle`, run in a wild battle; it prompts only "Walk into tall grass until a wild battle starts and the FIGHT menu shows, then press Enter"):
  - `gBattleMons`: EWRAM array of `BattlePokemon`. Find it as the address where u16 `species` equals the player's lead species, `level` equals its level, `hp` equals its current HP, and the nickname bytes match. The stride is the distance to entry 1, whose species equals `gEnemyParty[0]` species. Record the confirmed field offsets (`species`, `stats`, `moves`, `statStages`, `ability`, `types`, `pp`, `hp`, `level`, `maxHP`, `status1`) in the symbol's evidence and in a profile `layouts.BattlePokemon` dict.
  - `gDisplayedStringBattle`: EWRAM buffer containing `encode_text("appeared")` (from "Wild X appeared!") in the first battle snapshot.
  - `gActionSelectionCursor` (u8: Right increments it by 1 from 0 in the action menu, Left restores it) and `gMoveSelectionCursor` (u8: after A on FIGHT, Down increments it by 2 in the move menu, Up restores it).
  - `gBattlerControllerFuncs`: array of u32 ROM pointers. Entry 0 holds value X in the action menu and Y≠X in the move menu, and is constant across 30 frames of each. Profile `battle_signatures = {"action_menu": X, "move_menu": Y}`.
  - Leave the move menu with B, then pick RUN (cursor to 3, then A) to end the wild battle. Never pick FIGHT → move.
- `bag` sub-step (`--only bag`). It runs once the player has Poké Balls, which in Emerald is after the rival fight, in a wild battle:
  - `gBagPosition`: EWRAM struct; in the battle bag, Right changes the pocket byte by 1 and Down changes that pocket's cursor byte by 1.
  - The SaveBlock1 offset of the Poké Balls pocket (`sb1.bagPokeBalls`): u16 item-id slots whose first entry is the "POKé BALL" id from `RomTables`. Quantities are XORed with the low 16 bits of `sb2.encryptionKey`. That offset is found by the same search, as the key that makes the quantity match the in-game count the user confirms.

  It exits the bag with B. Until `bag` runs, `catch` returns `failed/not_discovered`.
- `gBattleTypeFlags` is still deferred: a `trainer` sub-step runs at the first trainer battle (`--only trainer`). It finds the EWRAM u32 that is 0 in the overworld, 0 in a wild battle (prior snapshot) and has bit 3 set in the trainer battle.
- [ ] **Step 1:** Write failing tests on synthetic snapshots: `test_find_battle_mons`, `test_find_cursor_byte`, `test_find_controller_signature`, `test_find_battle_text`, and `test_discover_split_reexports` (old imports still work).
- [ ] **Step 2:** Run, implement, run. Expected: PASS.
- [ ] **Live (controller):** in Route 101 grass, `uv run nuz discover seaglass-3.0-b9f4d332 --only battle`. Then commit the profile.
- [ ] **Step 3:** Commit `refactor: split discovery package; feat: discover battle RAM`.

### Task 4: Battle state reader

**Files:**
- Create: `pipeline/battle/__init__.py`, `pipeline/battle/state.py`, `tests/test_battle_state.py`

**Interfaces:**
- `@dataclass BattleMon(species_id, name, level, hp, max_hp, status, types: list[str], ability: str, stats: dict, boosts: dict, moves: list[dict])`. Each move is `{id, name, pp, type, category, power, accuracy}`, with move data from `RomTables`. `boosts` maps the stat stages (stored 6 = neutral) to −6..+6 with keys `atk def spa spd spe acc eva`.
- `@dataclass BattleState(phase: Literal["action_menu","move_menu","busy","prompt","ended"], is_trainer: bool | None, player: BattleMon, foe: BattleMon, action_cursor: int, move_cursor: int, text: str)`:
  - phase from `gBattlerControllerFuncs[0]` versus `battle_signatures`
  - `ended` when `gMain.callback2` is the overworld signature
  - `prompt` when the dialogue prompt rule (window open) holds during battle
- `read_battle(c, p, tables) -> BattleState | None` returns `None` outside battle. It takes at most 2 round trips, with `gBattleMons` entries 0 and 1 in round trip 1.
- [ ] **Step 1:** Write failing tests with a fake client and synthetic `gBattleMons` bytes: `test_battle_mon_decode`, `test_phase_from_signatures`, `test_boosts_centered`, `test_none_outside_battle`.
- [ ] **Step 2:** Run, implement, run. Expected: PASS. **Live (controller):** in a wild battle, `read_battle` names both Pokémon correctly and the HP matches the screen.
- [ ] **Step 3:** Commit `feat: battle state reader`.

### Task 5: Calc bridge and `battle_preview`

**Files:**
- Create: `pipeline/battle/preview.py`, `tests/test_preview.py`

**Interfaces:**
- `to_calc_pokemon(mon: BattleMon, tables, *, ivs=None, evs=None, nature=None) -> dict`:
  - species name maps to the calc name (title-case; "Nidoran♀" → "Nidoran-F"; a small alias table for forms)
  - `overrides` always carry the ROM base stats, and the **current battle types read from `gBattleMons`** (`BattleMon.types`), not the species-table types, so STAB and type matchups follow in-battle type changes (D-052). The species-table types are only a fallback when the battle types can't be read.
  - the player's IVs, EVs and nature come from the decoded party Mon
  - the foe's IVs come from `gBattleMons` (EVs 0, nature from its personality); real stats are reproduced, so the result is checked against the RAM stats
  - species unknown to calc: use `"Mew"` with full overrides and add `fallback: true`
- `to_calc_move(move) -> dict`: the name maps to the calc name, with overrides for basePower, type and category from the ROM. A move unknown to calc becomes `"Tackle"` with overrides plus `fallback: true`.
- `battle_preview(state, tables, calc) -> dict`:
  - `{"mine": [{move, pp, minPct, maxPct, ko, fallback?}], "theirs": [...]}` (the foe's moves as known in RAM, see D-047)
  - `"speed": "you first" | "foe first" | "tie"`, from the stats and boosts
  - `"hp": {"you": "x/y", "foe": "x/y"}`
  - Status moves are listed with `"status": true` and no damage.
- [ ] **Step 1:** Write failing tests with a fake calc: `test_unknown_species_uses_override_fallback`, `test_overrides_take_rom_types` (asserts the battle types from `BattleMon.types` are what reach the calc, even when they differ from the species table), `test_status_move_no_calc`, `test_speed_order_with_boosts`, `test_player_stats_reproduced` (computed level-5 stats equal the RAM stats, given base, IV, EV and nature).
- [ ] **Step 2:** Run, implement, run. Expected: PASS.
- [ ] **Step 3:** Commit `feat: calc bridge and battle_preview`.

### Task 6: Battle executor (`battle_turn`, `catch`)

**Files:**
- Create: `pipeline/battle/actor.py`, `tests/test_actor.py`
- Modify: `pipeline/exec/executor.py` (delegates battle goals; `walk_to` is unchanged)

**Interfaces:**
- `battle_turn(action: dict) -> dict`, where `action` is `{"move": slot 0-3}` | `{"switch": party slot 1-5}` | `{"run": true}`:
  - Requires phase `action_menu`, otherwise `failed/not_my_turn`.
  - Refuses with `failed/illegal_action` before any press for: PP 0, empty slot, a switch to a fainted or active Pokémon, or `run` when `is_trainer` is true.
  - Menu moves come from cursor values: from the current value, press Up/Down/Left/Right on the 2×2 grids (action: FIGHT 0, BAG 1, POKéMON 2, RUN 3; moves: slot 0 top-left, 1 top-right, 2 bottom-left, 3 bottom-right), then A. After every press the cursor is re-read, and if it doesn't match, `failed/menu_desync` is returned.
  - Then press A only while phase is `busy` and text is showing (B is also safe for advancing battle text). Stop at the next `action_menu`, `prompt` or `ended`. It gives up after 3000 frames (`failed/timeout`).
  - Collects distinct `text` lines into `hint` (the battle log).
  - Returns `done/turn` with `state_summary` holding the preview of the new state, `done/battle_won` / `battle_lost` / `ran` when the battle ends, and `interrupted/choice_prompt` on a prompt (learn move, switch-in, nickname).
- `catch(ball: str)` (for example "Poké Ball"): BAG → the ball pocket → the ball (by item name via `RomTables`; the bag cursor and pocket are discovered as `gBagPosition` in the `battle` discovery step, by pressing Right in the bag) → USE. It then follows the `battle_turn` wait rules and returns `done/caught` or `done/turn` (broke free). It refuses if the ball isn't in the bag, or in a trainer battle. Rule checks (encounter already used) come in M5. M3 only logs a `hint` saying "rules check pending (M5)".
- [ ] **Step 1:** Write failing tests with a scripted fake battle: `test_move_navigates_by_cursor`, `test_zero_pp_refused_no_press`, `test_run_refused_in_trainer_battle`, `test_learn_move_prompt_interrupts`, `test_battle_end_reports_outcome`, `test_menu_desync_detected`, `test_catch_refused_without_ball`.
- [ ] **Step 2:** Run, implement, run. Expected: PASS. **Live (controller):** a wild battle on Route 101, played to a win with `battle_turn({"move": 0})` turns only.
- [ ] **Step 3:** Commit `feat: battle_turn and catch`.

### Task 7: MCP battle tools and the M3 exit check

**Files:**
- Modify: `pipeline/mcp_server.py`, `README.md`
- Create: `tests/test_mcp_battle_tools.py`, `tests/live/test_battle_live.py`

**Interfaces:**
- MCP tools: `battle_preview()`, `battle_turn(action: dict)`, `catch(ball: str)`. `get_state()` in battle adds `battle: {phase, you, foe}` (compact). Docstrings say when each tool stops and what it returns. One `CalcService` and one `RomTables` live in the server context.
- [ ] **Step 1:** Write failing tests: `test_battle_tools_registered`, `test_battle_preview_error_outside_battle`. Run, implement, run. Expected: PASS.
- [ ] **Step 2: M3 exit check (controller, zero screenshots, MCP goal tools only):**
  1. Walk Route 101 → Oldale Town → Route 103 with `walk_to` across the connections.
  2. Trigger the rival (the trainer step runs `nuz discover --only trainer` once the battle starts).
  3. Win using `battle_preview` and `battle_turn`, with every move chosen from the preview.
  4. Record each turn's preview numbers. For one turn, check the calc % against calc.pokemonshowdown.com in the built-in browser for the same sets (species with ROM overrides entered as custom stats).
- [ ] **Step 3:** Commit `feat: MCP battle tools (M3)`, and log the exit-check result in the decision log.
- [ ] **Step 4 (controller, after the rival, once the player has Poké Balls):** run `nuz discover --only bag` in a wild battle, then `catch("Poké Ball")` live on a Route 101/103 wild Pokémon. This is a test save, so the catch isn't a Nuzlocke encounter. Log the result.

---

## Notes
- **Hidden information (wiki-fair):** the foe's moves, read from RAM during battle, are shown in the preview. Trainer movesets are public in the hack's docs and wild movesets follow from the learnset, so this is information the player could look up. Logged as D-047 when the plan is approved.
- **Calc generation:** Gen 9 mechanics (crits ×1.5, modern type chart with Fairy), with the physical/special split taken from each ROM move. Revisit if Seaglass's battle config uses an older generation's rules (D-048).
- **Not in M3:** the code autopilot for trivial battles, the decision packet and critic pass (spec 5.6 / agent-decisions §3), double battles, held-item and terrain effects beyond what the calc infers, Nuzlocke rule checks (M5), and full wiki extraction (M4 builds on Task 2's tables).
