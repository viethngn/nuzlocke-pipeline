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
- **MoveInfo beyond 0xE (D-054), computed with C bitfield rules, which don't let a u32 field straddle a word. The header's "end of word" comments are wrong.** Expected: `pp` @0xE, `zMove` u8 @0xF. u32 @0x10: `priority` s4 bits 0–3, `recoil` 4–10, `strikeCount` 11–14, `criticalHitStage` 15–16, `alwaysCriticalHit` 17, `numAdditionalEffects` 18–19, then the flags `makesContact` 20, `ignoresProtect` 21, `magicCoatAffected` 22, `snatchAffected` 23, `ignoresKingsRock` 24, `punchingMove` 25, `bitingMove` 26, `pulseMove` 27, `soundMove` 28, `ballisticMove` 29, `powderMove` 30, `danceMove` 31. u32 @0x14: `windMove` 0, `slicingMove` 1, `healingMove` 2, … `ignoresSubstitute` 12 … the ban flags. `padding:5` spills into u32 @0x18. `argument` u32 @0x1C, `additionalEffects` pointer @0x20. `struct AdditionalEffect` is 4 bytes: u16 `moveEffect`, u8 bits (`self` 0, `onlyIfTargetRaisedStats` 1, `onChargeTurnOnly` 2), u8 `chance` (0 = certain/primary). **Verify against anchors before trusting** (Task 2 lists them), and if the anchors disagree, derive the offsets from the anchors and record that.
- `MOVE_EFFECT_*` (secondary effects): SLEEP 1, POISON 2, BURN 3, PARALYSIS 5, TOXIC 6, FREEZE 7 (frostbite off in Seaglass), CONFUSION 8, FLINCH 9. Move `effect` ids (`EFFECT_*`) are the enum order of `include/constants/battle_move_effects.h` at tag `expansion/1.9.3`. Vendor them as JSON generated from that pinned file.
- Battle status bits (`include/constants/battle.h`): `status1` sleep turns bits 0–2, POISON 1<<3, BURN 1<<4, FREEZE 1<<5, PARALYSIS 1<<6, TOXIC 1<<7, toxic counter bits 8–11, FROSTBITE 1<<12. `status2` confusion turns bits 0–2, FLINCHED 1<<3, INFATUATION bits 16–19, RECHARGE 1<<22, SUBSTITUTE 1<<24, FOCUS_ENERGY 1<<31 (DRAGON_CHEER 1<<30).
- `gTypeEffectivenessTable`: `uq4_12_t` (u16) [21][21], indexed [attacker][defender] with the type ids above. 0x1000 = ×1, 0x2000 = ×2, 0x0800 = ×0.5, 0 = immune.
- **Mechanics generation:** expansion 1.9.3 sets every `B_*` battle config to `GEN_LATEST` = Gen 9, and Seaglass documents no overrides. So the profile gets `mechanics: {"gen": 9, "overrides": {}, "evidence": [...]}`. The gen numbers live in one table in `pipeline/battle/mechanics.py`.
- `SpeciesInfo` (1.9.3) has base stats as u8 @0..5 (HP, Atk, Def, Spe, SpA, SpD), `types[2]` @6, `catchRate` @8, `abilities[3]` u16 @0x18, `categoryName[13]` @0x1F and `speciesName[13]` @0x2C. The stride is discovered and depends on build flags.
- Calc: Node runs `pipeline/calc/calc.mjs`, JSON lines over stdio, with `@smogon/calc` pinned to exactly `0.12.0` and `package-lock.json` committed (`node_modules/` git-ignored). Generation 9 mechanics.
- The LLM is never in the menu loop. Battle goals return the spec 5.5 shape `{status, goal, reason, steps, state_summary, new_events: [], hint}`.
- Never press A on an unknown prompt in battle (learn-move, nickname, switch-in). Stop with `interrupted/choice_prompt` and the text.
- Python 3.12, `uv run pytest` green, live tests marked `live`. ROMs and saves are never committed.
- **Decision log:** implementers list every open choice and deviation under "Decisions" in their report. The main session appends them to `docs/decision-log.md` (next `D-NNN`). Rulings and live findings are logged the same way.

## Review Focus

1. **A species, move or ability name unknown to @smogon/calc** (a Seaglass custom, a form like Spiky-Eared Pichu). The calc still returns numbers through a fallback species or move with full overrides, and the preview says the fallback was used. Test: Task 6 `test_unknown_species_uses_override_fallback`.
2. **A move with 0 PP chosen, or a "run" in a trainer battle.** `battle_turn` refuses with `failed/illegal_action` and presses nothing. Test: Task 7 `test_zero_pp_refused_no_press`.
3. **A level-up "learn a new move?" prompt after the battle.** `battle_turn` stops at the prompt (`interrupted/choice_prompt`, text included) and never answers it. Test: Task 7 `test_learn_move_prompt_interrupts`.
4. **The battle ends while waiting (KO, run, catch).** The result is `done/battle_won`, `battle_lost`, `ran` or `caught`, with the EXP and level text collected, and mode back to the overworld. Test: Task 7 `test_battle_end_reports_outcome`.
5. **Seaglass changed a Pokémon's types or stats** (Blastoise is Water/Steel, Butterfree is Bug/Psychic). The calc uses ROM data, not Showdown's. Test: Task 2 `test_seaglass_type_changes` (skip if the ROM is missing) and Task 6 `test_overrides_take_rom_types`.
6. **STAB follows the Pokémon's actual types** (D-052): a Fire move from Torchic gets 1.5×, and the same move from a non-Fire Pokémon doesn't. Types come from `gBattleMons`, so Seaglass's retyped species get STAB on their new types. Tests: Task 1 `test_stab_applied`, Task 6 `test_overrides_take_rom_types`.
7. **Turn order, accuracy and status are in the preview** (D-054): who moves first (priority, then speed with paralysis, stages, items, abilities, Tailwind, Trick Room), hit %, chance to act (sleep, freeze, paralysis, confusion, infatuation, flinch, recharge), and whether a status move works and why not. Gen-dependent numbers come from the ROM's mechanics setting (Seaglass: Gen 9). Tests: Task 5.
8. **The type chart comes from the ROM** (D-054): Task 2 extracts it and diffs it against Gen 9. Any difference reaches the calc and the immunity checks. Test: Task 2 `test_seaglass_type_chart`.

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
- **Amendment (D-054): more move and species fields, plus the type chart.** These are the same fields the M4 Moves and Type chart wiki pages need, so they're extracted once.
  - `Move` also has `effect` (id and name), `priority`, `target`, `strike_count`, `crit_stage`, `flags` (a set of names: contact, sound, powder, punching, biting, pulse, ballistic, dance, wind, slicing, healing, ignores_protect, ignores_substitute, magic_coat), and `secondary: list[{effect, chance, self}]`, read through the `additionalEffects` pointer.
  - `Species` also has `gender_ratio` (u8 @0x12: 0 = always male, 254 = always female, 255 = genderless).
  - `find_type_chart(rom)`: search for the 21×21 u16 block whose rows match the Gen 9 chart in at least 18 of 21 rows (allowing hack edits), and verify Normal→Ghost = 0 and Fighting→Normal = 0x2000. `RomTables.type_chart()` returns a nested dict of multipliers, and `type_chart_diff_vs_gen9()` lists the cells that differ. Record it in `rom_tables.type_chart`.
  - Anchors that check the bitfield layout: Quick Attack priority +1 with contact; Ember has 1 secondary {BURN, 10%}; Sleep Powder has the powder flag; Growl has the sound flag; Tackle has the contact flag; Thunder Wave's effect is EFFECT_PARALYZE; Bulbasaur's gender ratio is 31 (12.5% female).
  - Extra tests: `test_move_flags_and_priority` (synthetic), `test_additional_effects_decode` (synthetic), `test_find_type_chart` (synthetic), `test_seaglass_move_extras` (the anchors above, skip if no ROM) and `test_seaglass_type_chart` (found; the diff vs Gen 9 is written to the report and logged by the controller).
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
  - `gBattleMons`: EWRAM array of `BattlePokemon`. Find it as the address where u16 `species` equals the player's lead species, `level` equals its level, `hp` equals its current HP, and the nickname bytes match. The stride is the distance to entry 1, whose species equals `gEnemyParty[0]` species. Record the confirmed field offsets (`species`, `stats`, `moves`, `statStages`, `ability`, `types`, `pp`, `hp`, `level`, `maxHP`, `status1`) in the symbol's evidence and in a profile `layouts.BattlePokemon` dict. **Also (D-054, ledger R2):** `personality`, the IV bitfield, `item`, `status1`, `status2` and `types` (3 bytes; the third type is normally TYPE_MYSTERY/NONE). The header comments put these at 0x14 IVs, 0x20 ability, 0x22 types[3], 0x25 pp, 0x29 hp… but `hp` is u16 and gets aligned. Compute all of them with C alignment, then confirm live: Torchic types read FIRE; status1 = 0 at full health.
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
- **Amendment (D-054):** `BattleMon` also has `status` decoded to `{"name": "slp|psn|tox|brn|frz|par|frb"|None, "sleep_turns": int, "toxic_counter": int}`, `volatile = {"confusion_turns", "infatuated": bool, "flinched", "recharge", "substitute", "focus_energy"}` from `status2`, `item` (a name from `RomTables`), `gender` ("M"/"F"/None, from the personality's low byte against the species `gender_ratio`), `nature` (personality % 25), and `ivs`. `BattleState` gets `field = {"weather": None, "side": {"you": {}, "foe": {}}, "terrain": None, "trick_room": None, "known": False}`. Weather, side and field RAM are found later by a `field` discovery step (parked), and until then `known` is False and the preview says so.
- `@dataclass BattleState(phase: Literal["action_menu","move_menu","busy","prompt","ended"], is_trainer: bool | None, player: BattleMon, foe: BattleMon, action_cursor: int, move_cursor: int, text: str)`:
  - phase from `gBattlerControllerFuncs[0]` versus `battle_signatures`
  - `ended` when `gMain.callback2` is the overworld signature
  - `prompt` when the dialogue prompt rule (window open) holds during battle
- `read_battle(c, p, tables) -> BattleState | None` returns `None` outside battle. It takes at most 2 round trips, with `gBattleMons` entries 0 and 1 in round trip 1.
- [ ] **Step 1:** Write failing tests with a fake client and synthetic `gBattleMons` bytes: `test_battle_mon_decode`, `test_phase_from_signatures`, `test_boosts_centered`, `test_none_outside_battle`.
- [ ] **Step 2:** Run, implement, run. Expected: PASS. **Live (controller):** in a wild battle, `read_battle` names both Pokémon correctly and the HP matches the screen.
- [ ] **Step 3:** Commit `feat: battle state reader`.

### Task 5: Battle mechanics rules (turn order, accuracy, chance to act, status-move checks)

**Files:**
- Create: `pipeline/battle/mechanics.py`, `tests/test_mechanics.py`
- Modify: `pipeline/rom/profile.py` (a `mechanics` field, round-tripped; Seaglass gets `{"gen": 9, "overrides": {}, "evidence": ["expansion 1.9.3 GEN_LATEST=GEN_9; Seaglass docs list no B_* overrides"]}`)

**Interfaces (pure functions, no RAM, no calc):**
- `GEN_RULES: dict[int, dict]`: one table of gen-dependent numbers, which `rules_for(profile)` reads (gen plus overrides). Keys and values:
  - `para_speed`: 0.25 for Gen ≤ 6, 0.5 for Gen 7+
  - `full_para`: 0.25
  - `confusion_self_hit`: 0.5 for Gen ≤ 6, 1/3 for Gen 7+
  - `sleep_turns`: (2, 5) for Gen 3–4, (1, 3) for Gen 5+
  - `freeze_thaw`: 0.2
  - `infatuation`: 0.5
  - `crit_stage_chances`: Gen 3–5 [1/16, 1/8, 1/4, 1/3, 1/2]; Gen 6 [1/16, 1/8, 1/2, 1, 1]; Gen 7+ [1/24, 1/8, 1/2, 1, 1]
  - `crit_mult`: 2.0 for Gen ≤ 5, 1.5 for Gen 6+
  - `paralyze_electric_immune`: Gen 6+
  - `powder_grass_immune`: Gen 6+
  - `prankster_dark_immune`: Gen 7+
  - `toxic_poison_user_never_misses`: Gen 6+
  - `burn_halves_facade`: False for Gen 6+
- `stage_mult(stage)` = (2+s)/2 or 2/(2−s). `acc_stage_mult(stage)` = (3+s)/3 or 3/(3−s), with s clamped to ±6.
- `effective_speed(mon, side, field, rules) -> float`:
  - stat stages
  - paralysis × `para_speed`, unless the ability is Quick Feet (then ×1.5 with any status)
  - items: Choice Scarf ×1.5, Iron Ball ×0.5, Macho Brace / Power items ×0.5, Quick Powder ×2 for Ditto
  - abilities: Swift Swim (rain), Chlorophyll (sun), Sand Rush (sand), Slush Rush (hail/snow) and Surge Surfer (electric terrain) ×2; Unburden ×2 once the item is gone (flag only); Slow Start ×0.5
  - Tailwind ×2
- `turn_order(me, my_move, foe, foe_move, field, rules) -> {"first": "you"|"foe"|"tie", "why": str, "uncertain": [str]}`:
  - priority first, with +1 for Prankster on a status move, Gale Wings (Flying move at full HP, Gen 7+) and +3 for Triage on a healing move
  - then speed, reversed under Trick Room
  - Quick Claw, Quick Draw, Custap Berry, Stall, Lagging Tail and Full Incense are listed under `uncertain`
  - an unknown foe move gives "foe: unknown move"
- `hit_chance(attacker, defender, move, field, rules) -> float (0..1)`:
  - Accuracy 0 in the ROM data means it never misses. No Guard on either side, a Poison-type user of Toxic (Gen 6+), Blizzard in hail or snow, and Thunder or Hurricane in rain also never miss.
  - Thunder and Hurricane drop to 50% in sun.
  - Otherwise the stage is attacker acc − defender eva, clamped. The defender's evasion is ignored when the attacker has Keen Eye, Mind's Eye or Illuminate (Gen 9), or Unaware, or the defender is behind Foresight.
  - Then: Compound Eyes ×1.3, Victory Star ×1.1, Hustle ×0.8 on physical moves, Wide Lens ×1.1, Zoom Lens ×1.2 when moving second, BrightPowder or Lax Incense on the defender ×0.9, Sand Veil (sand) or Snow Cloak (hail/snow) ×0.8, Tangled Feet when confused ×0.5, Wonder Skin capping status moves at 50%.
  - The result is capped at 1.0.
- `act_chance(mon, rules) -> {"p": float, "reasons": [str]}`: the probability the Pokémon uses its chosen move this turn.
  - Sleep: p = 0 while `sleep_turns` > 0, with Early Bird counting down twice as fast. Sleep Talk and Snore are exceptions.
  - Freeze: p = `freeze_thaw`, or 1 for a thawing move (`thawsUser`).
  - Paralysis: × (1 − `full_para`).
  - Confusion: × (1 − `confusion_self_hit`) while turns > 0.
  - Infatuation: × (1 − `infatuation`). Oblivious makes it impossible.
  - Flinch (only when moving second, so it's reported as "can flinch: X%" on the attacker's move instead), recharge (p = 0) and Truant (alternate turns, flag) also count.
  - Each reason is a readable string, such as "PAR: 25% can't move".
- `status_move_check(user, target, move, field, rules) -> {"works": bool, "why": str}`, for moves whose category is STATUS or that only apply an effect. It checks, in order:
  - Substitute (non-sound moves), Magic Bounce or Magic Coat (reflected), and Good as Gold
  - powder moves against Grass (Gen 6+), Overcoat or Safety Goggles
  - Prankster against Dark (Gen 7+)
  - Soundproof against sound moves
  - type immunity through the move's own type (Thunder Wave on Ground) via the ROM type chart
  - the target already has a primary status (sleep/poison/burn/paralysis/freeze moves)
  - status immunities. By type: Electric for paralysis (Gen 6+), Fire for burn, Poison or Steel for poison (Corrosion bypasses), Ice for freeze. By ability: Limber, Insomnia, Vital Spirit, Sweet Veil, Immunity, Pastel Veil, Water Veil, Water Bubble, Magma Armor, Comatose, Purifying Salt, Leaf Guard in sun, Shields Down. Also Safeguard (from field, if known), Misty Terrain for a grounded target, and Electric Terrain against sleep.
  - confusion: already confused, Own Tempo
  - infatuation (EFFECT_ATTRACT): needs opposite genders (neither genderless) and not already infatuated; Oblivious and Aroma Veil block it
  - stat-lowering effects: the stat is already at −6, Mist, Clear Body, White Smoke, Full Metal Body; Hyper Cutter (Atk), Keen Eye or Illuminate (accuracy), Big Pecks (Def); Mirror Armor reflects; Contrary and Simple are noted
  - stat-raising effects: the stat is already at +6
  - Where the outcome depends on something unknown (field not discovered), `works` is True and `why` starts with "probably". Synchronize is noted as a warning.
- `secondary_summary(user, target, move, rules) -> list[str]`, e.g. ["10% burn"]:
  - Serene Grace doubles the chance; Sheer Force removes it (and boosts power, which the calc already handles); Shield Dust and Covert Cloak block it
  - the target's status immunities above remove a status secondary
  - a flinch secondary only matters if the user moves first
- [ ] **Step 1:** Write failing tests, at least one per bullet: `test_para_speed_gen9_vs_gen6`, `test_quick_feet_ignores_para`, `test_priority_beats_speed`, `test_prankster_vs_dark`, `test_trick_room_reverses`, `test_hit_chance_stages` (acc +1 vs eva +1 = base; −1 acc = ×0.75), `test_never_miss_moves`, `test_compound_eyes_and_hustle`, `test_act_chance_sleep_para_confusion_infatuation` (combined product), `test_thunder_wave_vs_ground_and_electric`, `test_powder_vs_grass_and_overcoat`, `test_already_statused_fails`, `test_attract_gender_rules`, `test_stat_drop_at_minus_six_and_clear_body`, `test_substitute_blocks_non_sound`, `test_secondary_serene_grace_shield_dust`, `test_unknown_field_says_probably`, `test_rules_for_profile_overrides`.
- [ ] **Step 2:** Run, implement, run. Expected: PASS.
- [ ] **Step 3:** Commit `feat: battle mechanics rules`.

### Task 6: Calc bridge and `battle_preview`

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
  - **Amendment (D-054):**
    - Every calc request carries the attacker's and defender's status (so burn halves physical damage, with the Guts and Facade rules the calc already knows), ability, item, and boosts. It carries the field (weather, screens) when `field.known` is true.
    - Each move row adds `hit` (from `hit_chance`), `effects` (from `secondary_summary`) and, for status moves, `works`/`why` (from `status_move_check`). It also adds `expected_pct` = mid damage % × hit × the user's `act_chance`.
    - Top level: `"order"` (from `turn_order`, using the move with the highest expected damage as each side's assumed choice, plus `uncertain`), `"act": {"you": {p, reasons}, "foe": {p, reasons}}`, `"status": {"you": "...", "foe": "..."}` (readable, e.g. "PAR", "SLP 2 turns", "confused (1–4 turns)", "infatuated"), and `"field_known": bool`.
    - If the ROM type chart differs from Gen 9, the calc gets the ROM chart (calc.mjs accepts a `typeChart` patch on startup), and `hit`/`works` use the same chart.
  - **Move-learn and evolution packets (D-059):**
    - `RomTables.learnset(species_id) -> list[(level, move_id)]` and `RomTables.evolutions(species_id) -> list[{method, param, target}]`, read through the SpeciesInfo `levelUpLearnset` and `evolutions` pointers. Seaglass's SpeciesInfo is 0xD0 bytes, not 0xC4, so the pointer offsets are found by anchor, not from the header. Anchors: Torchic's learnset starts with Scratch and Growl at level 1 and has Ember at 6 (seen live); Torchic evolves into Combusken by level at 16; Bulbasaur learns Vine Whip. Same for Combusken and Blaziken. Record the offsets in `rom_tables.species.fields`. This pulls only the level-up learnset and evolution parts of M4's extraction forward. TM, tutor and egg learnsets stay in M4.
    - `move_learn_packet(mon: BattleMon | party Mon, new_move_id, tables, rules) -> dict`:
      - `new` and `current` (4 moves). Each has type, category, power, accuracy, PP (current/max), priority, effect name, secondary chances, flags, `stab: bool`, and `uses_stat: "atk"|"spa"|None` alongside the mon's atk and spa.
      - `options`: 5 entries, "forget slot 0–3" or "skip". For each, the resulting move set's `coverage` (super-effective, neutral, resisted and immune type lists, using the ROM type chart and the best damaging move per defending type), what the option `gains` and `loses` against the current set, `redundant_with` (same type and category, weaker), and whether it keeps a status, setup or priority move.
      - `upcoming`: the mon's next level-up moves (from `learnset`) with their levels, plus its evolution level or method, with the level cap noted when M5 provides it.
      - `notes`: from the wiki or profile (for example, a Move Relearner in this ROM, if known; otherwise "relearner: unknown").
      - The code doesn't recommend. Claude reasons over the packet and gives a 1–3 sentence reason, which goes to the event log as `move_learned` / `move_skipped` (spec agent-decisions §2 and the row on learning a move).
    - `evolution_packet(mon, from_species, to_species, tables)`: the stats before and after, the types before and after, and the move lists before and after (pre-evo moves the evolution learns later or never, and moves the evolution gets on evolving), so Claude can weigh `allow` against `cancel`.
    - Tests: `test_learnset_and_evolution_anchors` (Seaglass, skip without the ROM), `test_move_learn_packet_coverage_delta`, `test_move_learn_packet_stab_and_stat_fit`, `test_move_learn_packet_upcoming`, `test_evolution_packet_moves_before_after`.
  - Extra tests: `test_burn_passed_to_calc`, `test_preview_rows_have_hit_and_effects`, `test_status_move_row_reports_why`, `test_order_and_act_in_preview`.
- [ ] **Step 1:** Write failing tests with a fake calc: `test_unknown_species_uses_override_fallback`, `test_overrides_take_rom_types` (asserts the battle types from `BattleMon.types` are what reach the calc, even when they differ from the species table), `test_status_move_no_calc`, `test_speed_order_with_boosts`, `test_player_stats_reproduced` (computed level-5 stats equal the RAM stats, given base, IV, EV and nature).
- [ ] **Step 2:** Run, implement, run. Expected: PASS.
- [ ] **Step 3:** Commit `feat: calc bridge and battle_preview`.

### Task 7: Battle executor (`battle_turn`, `catch`)

**Files:**
- Create: `pipeline/battle/actor.py`, `tests/test_actor.py`
- Modify: `pipeline/exec/executor.py` (delegates battle goals; `walk_to` is unchanged)

**Interfaces:**
- `battle_turn(action: dict) -> dict`, where `action` is `{"move": slot 0-3}` | `{"switch": party slot 1-5}` | `{"run": true}`:
  - Requires phase `action_menu`, otherwise `failed/not_my_turn`.
  - Refuses with `failed/illegal_action` before any press for: PP 0, empty slot, a switch to a fainted or active Pokémon, or `run` when `is_trainer` is true.
  - Menu moves come from cursor values: from the current value, press Up/Down/Left/Right on the 2×2 grids (action: FIGHT 0, BAG 1, POKéMON 2, RUN 3; moves: slot 0 top-left, 1 top-right, 2 bottom-left, 3 bottom-right), then A. After every press the cursor is re-read, and if it doesn't match, `failed/menu_desync` is returned.
  - Then press A only while phase is `busy` and battle text is showing. **Never press B after the first KO of the turn** (D-058: B cancels an evolution). Stop at the next `action_menu`, `prompt` or `ended`. It gives up after 3000 frames (`failed/timeout`).
  - **Post-battle sequence (D-058).** Any number of these can happen, in any order, so it's a loop over what is on screen, never a fixed count of A presses:
    - EXP lines for one or more party members (Exp. Share), several level-ups in a row, and each level-up's stats box (2 extra A presses in Seaglass, D-057).
    - New moves learned:
      - with a free slot: text only, so press A
      - with 4 moves: "…trying to learn X… Delete a move to make room?" → stop with `interrupted/choice_prompt` (`prompt_kind: "learn_move"`), with `packet` = `move_learn_packet(...)`. That one can repeat for each move.
  - **`learn_move(forget: int | None, reason: str)` (D-059):**
    - `forget` 0–3: Yes → the forget-move screen. Its callback2 and move cursor are learned the first time (see the discovery note below). Move the cursor to the slot by cursor value, confirm with A, then press A through "1, 2, and… Poof!… learned X!".
    - `forget = None`: No → "Stop trying to teach X?" → Yes → "did not learn X."
    - Every cursor move is re-read and checked (`failed/menu_desync`). The game's own fifth option (the new move) is never used; `None` covers skipping.
    - It then resumes the post-battle loop, since more prompts or an evolution can follow, and returns like `battle_turn`. The event log gets `move_learned {forgot, learned, reason}` or `move_skipped {move, reason}`.
    - The same tool serves learn-move prompts outside battle (evolution scene, Rare Candy, TMs later), because it works from the prompt text and the callback, not from battle state.
  - **Discovery (controller, live, first time it happens):** `nuz discover <rom> --only learn_move` at the first real 4-move learn prompt. It records the forget screen's callback2 in `mode_signatures["move_forget"]`, its cursor byte (Down +1, Up −1), and the yes/no controller signature (`battle_signatures["yes_no"]`, D-057). Until then, `learn_move` returns `failed/not_discovered`, and the prompt stays open for the controller to drive by hand once.
    - Evolution after the battle ("What? X is evolving!"): the game changes `gMain.callback2` to the evolution scene. Stop **before** the evolution animation ends with `interrupted/evolution` (from, to). The next call is `battle_turn({"evolution": "allow"})`, which presses only A for text, or `{"evolution": "cancel"}`, which presses B once during the animation, then A for the "stopped evolving" text. Evolution can also be followed by a learn-move prompt, which is handled the same way.
    - Catch: "Gotcha! X was caught!", then the Pokédex registration page for a new species (its own callback2, so A only), then "Give a nickname to X?" → `interrupted/choice_prompt` (`prompt_kind: "nickname"`), plus "sent to the PC" if the party is full.
    - Trainer win: the defeat text, then the money line, then an overworld script dialogue (rival or trainer speech) → `done/battle_won` with `hint: "dialogue open"`, left to `advance_dialog`.
    - Wild battle, own Pokémon fainted: "Use next Pokémon?" → `interrupted/choice_prompt` (`prompt_kind: "use_next"`). Trainer battle, own Pokémon fainted: the party menu opens (its own callback2) → `interrupted/choose_switch`.
    - Loss, or whiteout ("…is out of usable Pokémon!", "blacked out"): `done/battle_lost`. The Nuzlocke run-over handling is M5.
  - **Unknown screen rule:** if `gMain.callback2` is neither the battle nor the overworld signature, nor a known signature in `profile.mode_signatures` (`evolution`, `pokedex`, `naming`, `party_menu`, …, learned and recorded the first time each is seen), press nothing. Stop with `interrupted/unknown_screen`, with the callback2 value and the text, so the controller can record it. Never press blindly.
  - **`ended` only on a stable overworld** (30 consecutive frames, R9/D-056), and **no presses after `ended`** (D-057).
  - Collects distinct `text` lines into `hint` (the battle log).
  - **Field tracking from battle text (D-061),** until the RAM `field` discovery step exists. A `FieldTracker` (`pipeline/battle/field.py`) updates `BattleState.field` (`source: "text"`) from every battle line it sees:
    - **Weather:** start ("It started to rain!", "The sunlight turned harsh!", "A sandstorm kicked up!", "It started to snow!", "It started to hail!", and the heavy-rain / extremely-harsh-sun / mysterious-air-current variants), continuing at battle start ("Rain continues to fall.", "The sunlight is strong.", "The sandstorm is raging.", "Snow continues to fall."), and end ("The rain stopped.", "The harsh sunlight faded.", "The sandstorm subsided.", "The snow stopped.").
    - **Terrain:** "An electric current ran across the battlefield!", "Grass grew to cover…", "Mist swirled around…", "The battlefield got weird!", and the matching "…disappeared" lines.
    - **Screens and side effects** for each side (Reflect, Light Screen, Aurora Veil, Tailwind, Safeguard, Mist, by "your team" / "the opposing team" or a Pokémon's name): start and "wore off".
    - **Trick Room:** it twists the dimensions, and "the twisted dimensions returned to normal".
    - Turn counters: weather and terrain last 5 turns (8 with the matching rock or Terrain Extender, flagged "5 or 8") and screens 5 (8 with Light Clay). Ability weather (Drizzle and similar) also lasts 5 turns in Gen 6+.
    - The exact Seaglass strings are confirmed against the ROM's battle string table, which can be searched by encoded text; any phrase not found is logged and kept as a fallback.
    - Tests: `test_field_tracker_weather_start_end`, `test_field_tracker_screens_per_side`, `test_field_tracker_battle_start_weather`, `test_field_tracker_turn_counts`.
  - Returns `done/turn` with `state_summary` holding the preview of the new state, `done/battle_won` / `battle_lost` / `ran` when the battle ends, and `interrupted/choice_prompt` on a prompt (learn move, switch-in, nickname).
- `catch(ball: str)` (for example "Poké Ball"): BAG → the ball pocket → the ball (by item name via `RomTables`; the bag cursor and pocket are discovered as `gBagPosition` in the `battle` discovery step, by pressing Right in the bag) → USE. It then follows the `battle_turn` wait rules and returns `done/caught` or `done/turn` (broke free). It refuses if the ball isn't in the bag, or in a trainer battle. Rule checks (encounter already used) come in M5. M3 only logs a `hint` saying "rules check pending (M5)".
- [ ] **Step 1:** Write failing tests with a scripted fake battle. **D-058 additions:** `test_post_battle_multi_level_and_moves` (2 level-ups, 2 moves learned into free slots, all by A), `test_learn_move_full_moveset_interrupts`, `test_evolution_interrupts_then_allow`, `test_evolution_cancel_presses_b_once`, `test_no_b_after_ko`, `test_unknown_callback_stops_without_press`, `test_trainer_win_dialogue_hint`, `test_use_next_pokemon_prompt`, `test_no_press_after_ended`, `test_catch_nickname_prompt_after_dex_page`, `test_learn_move_forget_slot_navigates`, `test_learn_move_skip_says_no_then_yes`, `test_learn_move_not_discovered`, `test_learn_move_packet_in_interrupt`. Also: `test_move_navigates_by_cursor`, `test_zero_pp_refused_no_press`, `test_run_refused_in_trainer_battle`, `test_learn_move_prompt_interrupts`, `test_battle_end_reports_outcome`, `test_menu_desync_detected`, `test_catch_refused_without_ball`.
- [ ] **Step 2:** Run, implement, run. Expected: PASS. **Live (controller):** a wild battle on Route 101, played to a win with `battle_turn({"move": 0})` turns only.
- [ ] **Step 3:** Commit `feat: battle_turn and catch`.

### Task 8: Battle conditions tracker (every ROM, no reliance on a hack's info screen)

**Why (D-063):** in a Nuzlocke, the pipeline needs the full battle state that a good hack shows on an info screen (SoulGold v1.2.1's Battle Status Info is the reference list), and most ROMs don't have one. So the pipeline builds it from memory and battle text for every ROM. Research notes: `.superpowers/sdd/2026-11-16-m3-battle-calc/battle-conditions-research.md`.

**Files:**
- Create: `pipeline/battle/conditions.py` (the tracker and the `Conditions` model), `tests/test_conditions.py`
- Modify: `pipeline/battle/state.py` (full `status2` decode; `BattleState.conditions`), `pipeline/battle/field.py` (Task 7's FieldTracker becomes part of the conditions tracker, or feeds it), `pipeline/battle/mechanics.py` and `pipeline/battle/preview.py` (they consume the conditions), `pipeline/battle/actor.py` (it feeds every battle line to the tracker and counts turns)

**Interfaces:**
- **The tracked set is the target list in the research notes, for each side or battler:**
  - **Hazards:** Spikes (layers 1–3), Toxic Spikes (1–2), Stealth Rock, Sticky Web, Steelsurge.
  - **Side effects with turns left:** Reflect, Light Screen, Aurora Veil, Tailwind, Safeguard, Mist, Lucky Chant, and the Pledge effects (Rainbow, Sea of Fire, Swamp).
  - **Field with turns left:** weather, terrain, Trick Room, Gravity, Wonder Room, Magic Room, Ion Deluge, Fairy Lock, Water Sport, Mud Sport.
  - **Volatiles per battler:**
    - with turns or counts: Confusion, Taunt, Encore (and the move), Disable (and the move), Perish count, Drowsy (Yawn), Uproar, Bound (and turns), Heal Block, Embargo, Magnet Rise, Telekinesis, Charge, Throat Chop, Laser Focus, Syrup Bomb
    - without counts: Infatuation, Leech Seed, Torment, Curse, Nightmare, Can't escape, Substitute (and its HP when known), Ingrain, Aqua Ring, Salt Cure, Octolock, Gastro Acid, Smack Down, Focus Energy, Dragon Cheer, Tar Shot, Power Trick, No Retreat, Imprison, Bide, Recharging, Transformed, Destiny Bond, Minimize, Defense Curl, Foresight/Miracle Eye
  - **Also:** the turn number, each side's last move used (for choice lock and Encore), and a choice lock (Choice item plus the first move used since switching in).
- **Sources, in order of trust:**
  1. **RAM that's already decoded:** `status1` and **all** `status2` bits (D-054 constants: confusion turns, flinch, uproar turns, torment, bide, lock-confuse, multiple turns, wrapped, powder, infatuation, defense curl, transformed, recharge, rage, substitute, destiny bond, escape prevention, nightmare, cursed, foresight, dragon cheer, focus energy). This is free, because `gBattleMons` is already read.
  2. **Discovered RAM, when the profile has it:** `gStatuses3`, `gStatuses4`, `gDisableStructs`, `gSideStatuses`/`gSideTimers`, `gFieldStatuses`/`gFieldTimers`, `gBattleWeather`, and the turn counter. These are found later (point 3 below). Until then, this tier is skipped.
  3. **Battle text:** every start, end and count line for the set above ("…was seeded!", "…fell for the taunt!", "…received an encore!", "…'s X was disabled!", "Pointed stones float…", "Spikes were scattered…", "…perish count fell to 2.", "…grew drowsy!", "…was squeezed by…", "…can no longer escape!", "…is being sapped by Leech Seed!", the "wore off" and "is no longer…" lines, "…can't use X after the taunt!", and so on). Every phrase is confirmed against the ROM's battle string table, and unconfirmed ones are kept as fallbacks. Turn counts are kept by the tracker from the known durations, flagged "≈" when an item or ability could change them.
  - Each tracked item carries `source: "ram"|"text"`. A switch-out clears the battler's volatiles (except Baton Pass, which the text shows), and a new battle resets everything.
- **What the conditions change:**
  - **Legal moves** (mechanics and preview): Taunt blocks status moves, Encore allows only its move, Disable bans its move, Torment bans repeating the last move, Imprison blocks shared moves, Heal Block blocks healing moves, Throat Chop blocks sound moves, Gravity blocks flying moves, and a choice lock allows only its move. Blocked rows say why.
  - **Immunities and accuracy:** Magnet Rise and Telekinesis give Ground immunity; Smack Down, Gravity and Ingrain take it away. Gravity multiplies accuracy by 5/3, Telekinesis makes moves always hit, Foresight and Miracle Eye drop the immunities, and Minimize affects moves that double damage against it.
  - **Calc field:** Gravity, Wonder Room, Magic Room, Ion Deluge and the sports go to @smogon/calc where its `Field` supports them; anything else is noted in `notes`.
  - **End-of-turn line for each side:** the predicted HP change from weather chip, burn, poison or bad poison (with its counter), Leech Seed (the drain and the heal), Curse, Nightmare, Bound, Salt Cure, Aqua Ring, Ingrain, Leftovers or Black Sludge, and Grassy Terrain. It shows "HP after this turn" and countdown warnings (Perish 1 → faints at the end of the turn; Drowsy → falls asleep at the end of the turn; Encore or Taunt ending).
  - **Switch options:** hazard damage on entry (Stealth Rock through the ROM type chart; Spikes by layers for grounded Pokémon; Toxic Spikes poisons, and a grounded Poison type absorbs them; Sticky Web lowers Speed).
- **Discovery hook (opportunistic, live):** when the tracker sees a start line whose RAM home isn't known yet, it records a snapshot pair (before and after that text) in the run's `discovery_queue.jsonl`. `nuz discover <rom> --only conditions` later diffs the queued pairs against expansion priors (declaration order next to `gBattleMons`), and records `gStatuses3`, `gDisableStructs`, `gSideStatuses`, `gSideTimers`, `gFieldStatuses`, `gFieldTimers` and `gBattleWeather` when one candidate fits the bit or timer the text implies. RAM then takes over from text for that item.
- [ ] **Step 1:** Write failing tests:
  - `test_status2_full_decode`
  - `test_text_hazards_layers`, `test_text_volatiles_start_end_counts`, `test_switch_clears_volatiles`, `test_turn_counter`
  - `test_taunt_encore_disable_torment_legal_moves`, `test_choice_lock`, `test_magnet_rise_smack_down_gravity_ground`
  - `test_end_of_turn_line` (Leech Seed plus toxic counter plus sand), `test_perish_and_yawn_warnings`
  - `test_switch_in_hazard_damage` (Stealth Rock ×4 weakness = 50%)
  - `test_ram_beats_text`, `test_discovery_queue_written`
- [ ] **Step 2:** Run, implement, run. Expected: PASS. **Live (controller):** in the M3 exit check, the rival's Growl (stages) and any condition seen show up in `battle_preview`'s conditions block.
- [ ] **Step 3:** Commit `feat: battle conditions tracker`.

### Task 9: MCP battle tools and the M3 exit check

**Files:**
- Modify: `pipeline/mcp_server.py`, `README.md`
- Create: `tests/test_mcp_battle_tools.py`, `tests/live/test_battle_live.py`

**Interfaces:**
- MCP tools: `battle_preview()`, `battle_turn(action: dict)`, `catch(ball: str)`, `learn_move(forget: int | None, reason: str)` (D-059; its docstring tells Claude to read the packet's coverage, STAB, stat fit and upcoming moves before choosing). `get_state()` in battle adds `battle: {phase, you, foe}` (compact). Docstrings say when each tool stops and what it returns. One `CalcService` and one `RomTables` live in the server context.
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

## Correction after Task 2 (D-055)
Seaglass's real layouts override the Global Constraints above: MoveInfo flags are at u32 @0x14 and u32 @0x18 (with an extra bit at 26), `additionalEffects` is @0x24, the type chart is u32 [21][21], and ItemInfo names are 44 bytes. Seaglass's structs are newer than 1.9.3, so every BattlePokemon offset in Task 3 must be confirmed live.
