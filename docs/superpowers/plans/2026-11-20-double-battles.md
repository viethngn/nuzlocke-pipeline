# Double Battles Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The player agent plays trainer double battles (and, once live-checked, battles beside an NPC partner) through `get_state`, `battle_preview` and `battle_turn({"orders": [...]})`, with the single-battle guarantees: no blind press, every cursor read back, every faint of ours a death, a complete log.

**Architecture:** A doubles path beside the singles path (spec approach A). New pure modules hold the seat and target rules (`seats.py`) and the order checks (`orders.py`). New readers cover all four battlers (`read_field` in `state.py`) and the per-battler controller state (`field_screen.py`). A `DoublesMixin` (`doubles.py`) on `BattleActor` enters orders seat by seat, reusing the singles primitives through small refactors (`_pick_switch`, `_choose_item`). `preview_doubles.py` composes the existing `battle_preview` per pair. `hits_doubles.py` attributes hits by position and HP change. The singles functions keep their shape. Each doubles branch is taken only when `gBattleTypeFlags` has the double bit.

**Tech Stack:** Python 3.12 (uv), pytest (`uv run pytest -q`, about 1700 tests; live: `uv run pytest -m live`), the Node calc service (`@smogon/calc`), the mGBA bridge, the `nuz` CLI and MCP server.

**Spec:** `docs/superpowers/specs/2026-11-20-double-battles-design.md` (approved; owner's answers in D-152 at the end of `docs/decision-log.md`). Read both before any task.

## Spec issues (found in the code or the game; what the plan assumes)

1. **"Every result says `format`" vs "single battles must not change: same inputs, same outputs".** The plan adds `format` only in double and partner battles. Its absence means a single battle, so the singles outputs stay byte-identical.
2. **Battler-to-party-slot table and absent-battler flags are not needed.** A battler's party slot is the index of its personality in the live `gPlayerParty`, the same rule `_check_switch` already uses ("on the field is by personality"). A position is empty when its `gBattleMons` species is 0 or its HP is 0. Neither needs a new RAM symbol.
3. **B on the right battler's action menu "gives back an item".** As I recall expansion 1.9.3's `HandleInputChooseAction`, only a ball is given back. When the left order is any other item, B is ignored and the left order stays held. The plan never assumes either outcome: after that B it reads the screen back, then reports `held` exactly. The live check (Task 15) settles which one Seaglass does.
4. **B in the target picker goes back to the move menu, not to the action menu** (1.9.3 `HandleInputChooseTarget`). A back-out from the picker is therefore two Bs, read back after each.
5. **The show-targets screen comes in two variants in 1.9.3.** One shows the targets of a two- or three-battler move; the other shows the whole field for all-battler moves such as Haze. Opponents'-field moves may open the first. Each screen's signature is discovered live only if the test party knows such a move. Until it is discovered, any move that would open that screen is refused with `not_discovered` (nothing pressed).
6. **"Dead lead becomes the first two living" has no trainer-battle use in the code today.** `_dead_lead` serves only wild encounters, and wild doubles are a non-goal. The plan applies the notion where it can bite in a trainer double: a Pokémon on the field that is dead by the rules may only be ordered to switch (Task 8). The walking tools get no new rule.
7. **No `stop-*.ss0` exists in `roms/seaglass-3.0-b9f4d332/runs/tides-04/saves/` today.** `./stop.sh` writes one when the paused game is stopped. Resuming tides-04 at the Twins afterwards means the owner runs `./start.sh … tides-04 --recover --reason …`, which loads the real run's own state. That needs the owner's explicit OK and is an owner step, never a tool step. Fallback state: `goal-e000881.ss0`, the start of the Twins `advance` call.
8. **One Pokémon and a double trainer.** In 1.9.3 `GetMonsStateToDoubles` counts party members that are not eggs and have HP > 0. With fewer than two, a sighted double trainer does not approach, and one you talk to says its line and does not battle. That count lives in C code the existing decoders cannot read, so the hint cites 1.9.3 and says it is not checked on Seaglass. A mon that is dead by the rules but was healed counts as usable to the game.
9. **"How the party menu marks Pokémon that are out or already ordered" is not read.** All orders are validated before any press. A game refusal text ("already in battle", "already been selected") stops the tool like any other refusal.
10. **Tiles that two trainers see at once also start a double battle**, against two opponents (`double_walls` already treats them as walls). The Twins check does not cover that case. Lifting the wall lifts only `doubleBattle` trainers; tiles seen by two trainers stay walls until a two-opponent battle passes on a test run (plan's call, Task 16).

## Global Constraints

- From the spec, verbatim: "The standing play rules apply: tools never load a save state or write game memory on a real run; `press_buttons` stays a last resort; the rules engine refuses what breaks a rule before any press."
- From the spec, verbatim: "Everything the tools read from RAM must come from the profile (discovered or decoded from the ROM), never from a hard-coded address."
- From the spec, verbatim: "Single battles must not change: same inputs, same outputs, same tests." "No press on a screen the tool has not identified." "No development or testing on the real run."
- Never press A or B on a screen the tool has not identified. A or B is pressed only after reading RAM and seeing the expected screen, the expected seat (whose controller) and the expected cursor value. On an unexpected screen, stop with nothing more pressed.
- No tool loads a save state on a real run. Only the operator loads a test-run state, through `start.sh --recover` or `nuz recover`, with a reason.
- Nothing read from RAM uses a hard-coded address. Game constants (battle type bits, MOVE_TARGET bits, partner party slots 3 to 5) are not addresses. They are named constants taken from expansion 1.9.3 and checked live.
- ROMs, saves, save states, patches and screenshots are never committed (`git status` before every commit; `saves/` and `shots/` are ignored).
- Decision log (CLAUDE.md): "Every decision is appended to `docs/decision-log.md` as it is made … Log it in the same commit as the change it explains. Never edit old entries." Decision log entries are written by the controller, not by implementers. Implementers list their choices under "Decisions" in their report. The controller adds the entry (next free D-153 onward) and amends it into that task's commit before the next task starts.
- Use `codegraph explore "<symbols>"` (run in the repo) before grep or reading files. Every implementer prompt says so.
- Subagents (implementers, reviewers) run on model opus.
- Test cheats (`nuz dev`) only on an active `pipeline-tests` run, never on a real run.
- The live game (tides-04, paused at the Twins) and every `mcp__nuz__` tool are off limits to implementers. Only Tasks 15, 16 and 20 touch the emulator, and only the controller or an agent the owner has allowed to use it.
- Function ownership: each production function is changed by exactly one task. The exceptions are listed data (`guide.HABITS`, `doctor` dicts) and the deferred Task 20.

## Review Focus

1. **The game skips a seat's action menu** (recharge, a locked or charging move, Bide), **or opens the right battler's menu while the tool expects the left.** Expected: an order for a seat that will not get a menu is refused before any press. Before every press the tool checks that the open menu belongs to the seat it is ordering. On a mismatch nothing is pressed and the result is `failed/menu_desync` with `entered`. Tests: Task 8 `test_locked_seat_order_refused`; Task 11 `test_enter_refuses_wrong_chooser`.
2. **The second order fails after the first is held by the game.** Expected: the tool backs out only through screens it has identified (B, read back each time). The result names what the game still holds, including a left item order the game keeps when it ignores B. On an unidentified screen there is no B. Tests: Task 12 `test_second_order_fails_backs_out_to_left_menu`, `test_left_item_held_when_b_is_ignored`, `test_unidentified_screen_gets_no_b`.
3. **Two empty positions, or one Pokémon left for two empty positions.** Expected: each `{"switch": n}` fills the position whose party menu is open, read from that seat's controller. It never fills it with the Pokémon already sent to the other position. The result names `position` and the positions that stay `empty`. Tests: Task 12 `test_two_replacements_in_order`, `test_one_left_for_two_empty`.
4. **Two foes of one species, two of ours of one species, or a retarget after the ordered target fainted.** Expected: hits and faints are attributed by position and HP change. The fainted personality is the one whose HP reached 0, so we never log a death for the wrong Pokémon. Tests: Task 13 `test_same_species_foes`, `test_our_same_species_faint_personality`, `test_retarget_logged_as_actual_target`.
5. **A Pokémon dead by the rules on the field** (healed after it fell, then sent out as one of the first two living). Expected: the only order it may take is a switch. Move and item orders for it are refused before any press. Test: Task 8 `test_dead_on_field_only_switch`.

---

## File map

| File | Task(s) | Responsibility |
|---|---|---|
| `pipeline/battle/seats.py` (new) | 1 (20 flips a constant) | Positions, seats, formats, battle-type bits, MOVE_TARGET bits, the target-screen rules |
| `pipeline/battle/state.py` | 2 | `FieldState`, `read_field` (new); `read_battle` untouched |
| `pipeline/state/reader.py` | 2 | `GameState.battle_format` |
| `pipeline/battle/field_screen.py` (new) | 3 | `FieldScreen`, `read_field_screen` (per-battler controllers and cursors) |
| `tests/helpers/fake_battle.py` | 3 | Four battlers, per-battler controllers and cursors, target cursor, partner bits, choose-half party menu |
| `pipeline/rom/extract/battle_facts.py` (new), `pipeline/rom/extract/__init__.py` | 4 | Static check of MOVE_TARGET bits → `mechanics.move_targets` |
| `pipeline/battle/preview.py`, `pipeline/calc/calc.mjs`, `pipeline/battle/preview_doubles.py` (new) | 5 | Doubles preview; `game_type` passthrough |
| `pipeline/battle/doubles.py` (new) | 6, 11, 12 | `DoublesMixin`: views (6), seat primitives (11), turn and loop (12) |
| `pipeline/battle/actor.py` | 6, 12, 13, 17 | Routing into the mixin; log; partner outcome |
| `pipeline/rom/discover/doubles.py` (new), `pipeline/rom/discover/runner.py`, `pipeline/rom/doctor.py` | 7 | `--only battle_doubles` |
| `pipeline/battle/orders.py` (new) | 8 | Parse and validate orders |
| `pipeline/battle/switch.py`, `pipeline/battle/use_item.py` | 9 | Split pick from confirm (reuse by call) |
| `pipeline/nuzlocke/engine.py` | 10, 18 | Order checks (`check`); partner exclusion (`after`) |
| `pipeline/battle/hits_doubles.py` (new), `pipeline/run/recorder.py`, `pipeline/run/cast.py` | 13, 17 | Hits by position; turn/battle data; partner win |
| `pipeline/mcp_server.py`, `pipeline/guide.py` | 6, 14, 16, 19 | Docstrings and guide |
| `pipeline/exec/navigator.py`, `pipeline/exec/executor.py` | 16 | Lift the wall; one-Pokémon hint |
| `pipeline/battle/choose_party.py` (new) | 19 | `choose_party` |

## Execution order and parallelism

- Stage 1: Task 1 → (Tasks 2, 3, 4 in parallel: different files) → Task 5 → Task 6.
- Stage 2: (Tasks 7, 8, 9, 10 in parallel: different files) → Task 11 → Task 12 → Task 13 → Task 14 → Task 15 (live, controller) → Task 16.
- Stage 3: (Tasks 17, 18, 19 in parallel: 17 = `actor.py` + `recorder.py`, 18 = `engine.py`, 19 = new files + `executor.py`/`mcp_server.py`/`guide.py`/`doctor.py`) → Task 20 (deferred live).
- Tasks 6, 11, 12 and 13 all edit `doubles.py` and/or `actor.py`: strictly in sequence.

## How the new game facts are obtained

| Fact (spec "What must be learned") | How | Stored in the profile |
|---|---|---|
| Which battler is choosing | Static: `gBattlerControllerFuncs` already has 4 entries (size 16); entry b == `battle_signatures.action_menu`/`move_menu` | nothing new |
| Per-battler action and move cursors | Discovered (Task 7): the symbols are u8[4] in 1.9.3. The step widens their size to 4 with evidence. Every use reads the cursor back, so a wrong entry stops before A | `symbols.gActionSelectionCursor.size = 4`, `symbols.gMoveSelectionCursor.size = 4` |
| Target cursor and target picker signature | Discovered (Task 7): FIGHT → a single-target move → A opens the picker. Then Right twice, B, B. Never A in the picker | `symbols.gMultiUsePlayerCursor`, `battle_signatures.target_picker` |
| Show-targets / show-field signatures | Discovered (Task 7) when the left battler knows such a move; else pending (those moves refused) | `battle_signatures.show_targets`, `battle_signatures.show_field` |
| Which seat a party menu is for | Discovered (Task 7): POKéMON → party menu → read the controllers → B | `battle_signatures.party_select` |
| Empty positions, battler → party slot | Derived (spec issue 2) | nothing |
| Battle type bits (double, two opponents, in-game partner, multi) | Constants from 1.9.3 in `seats.py`. The double bit is already confirmed live (the Twins stop); partner and multi are confirmed in Task 20 | nothing (evidence in the decision log) |
| Which moves open the picker | Static (Task 4): the target field of the ROM's move table (`tables.move(i).target`) is checked against anchor moves. The rule itself is in `seats.screen_for` | `mechanics.move_targets` |
| How the party menu marks out/ordered Pokémon | Not read (spec issue 9) | nothing |
| Partner Pokémon's slots | Constant `PARTNER_SLOTS = (3, 4, 5)` (1.9.3) plus ledger identity; confirmed in Task 20 | nothing |
| Party-choice screen | Existing party-menu symbols: the cursor ring contains CONFIRM (6), and the submenu shows `ENTER` | nothing |

---

# Stage 1: read a double battle

Ends with: `get_state` and `battle_preview` correct in a double battle, unit-tested, while `battle_turn` still returns `double_battle_unsupported` in every double battle.

### Task 1: Seats, formats and target rules (pure)

**Files:** Create `pipeline/battle/seats.py`, `tests/test_seats.py`.

**Interfaces — Produces:**
- `POSITIONS = ("left", "foe_left", "right", "foe_right")` (index = battler id); `BATTLER: dict[str, int]`.
- `BATTLE_TYPE_MULTI = 1 << 6`, `BATTLE_TYPE_TWO_OPPONENTS = 1 << 15`, `BATTLE_TYPE_INGAME_PARTNER = 1 << 22` (1.9.3). `BATTLE_TYPE_DOUBLE` is imported from `screen.py`.
- `PARTNER_SLOTS = (3, 4, 5)`; `PARTNER_BATTLES_SUPPORTED = False`.
- `MOVE_TARGET = {"selected": 0, "depends": 1, "user_or_selected": 2, "random": 4, "both": 8, "user": 16, "foes_and_ally": 32, "opponents_field": 64, "ally": 128, "all_battlers": 256}` (1.9.3).
- `battle_format(flags: int | None) -> str | None`: `None` if flags are unknown; `"partner"` if the partner bit is set; `"double"` if the double bit is set; else `"single"`.
- `seat(battler: int, fmt: str) -> str`: `"you"`, `"partner"` (battler 2 in `partner`) or `"foe"`.
- `you_battlers(fmt: str) -> tuple[int, ...]`: `(0, 2)` for double, `(0,)` for partner.
- `target_battler(target: str, user: int) -> int`: `foe_left`→1, `foe_right`→3, `ally`→`user ^ 2`, `self`→`user`. `target_name(battler: int, user: int) -> str` is its inverse.
- `screen_for(bits: int, user: int, alive: set[int]) -> str | None`: `"picker"`, `"show_targets"`, `"show_field"` or `None`. This is the 1.9.3 `HandleInputChooseMove` rule as the spec states it:
  - The picker opens for selected-target and user-or-selected moves.
  - The show screens open for both / foes_and_ally / opponents_field, and all_battlers respectively.
  - Neither opens when at most one other battler is alive.
- `reachable(bits: int, user: int, alive: set[int]) -> set[int]`: the battlers the picker can land on (foes, the ally, and self only for user_or_selected).
- `hits(bits: int, user: int, alive: set[int]) -> list[int]`: the battlers a move with no picker hits now. Spread moves give every target. When only one other battler is alive, it is the one battler. A random move gives the alive foes.
- `can_back_out(fmt: str, left_alive: bool) -> bool`: True only for `"double"` with the left alive.

- [ ] **Step 1: Failing tests** in `tests/test_seats.py`:
  - `test_format_from_flags`: `battle_format(None) is None`; `battle_format(0x8) == "single"`; `battle_format(0x9) == "double"`; `battle_format(0x9 | 1 << 6 | 1 << 22) == "partner"`.
  - `test_seats_per_format`: `seat(2, "double") == "you"`; `seat(2, "partner") == "partner"`; `seat(3, "double") == "foe"`; `you_battlers("partner") == (0,)`.
  - `test_picker_for_single_target_with_three_others`: Tackle bits 0 with `alive={0,1,2,3}` → `"picker"`; `reachable(0, 0, {0,1,2,3}) == {1, 2, 3}`.
  - `test_no_picker_when_one_other_alive`: `screen_for(0, 0, {0, 3}) is None` and `hits(0, 0, {0, 3}) == [3]`.
  - `test_spread_moves`: `screen_for(8, 0, {0,1,2,3}) == "show_targets"` and `hits(8, 0, {0,1,2,3}) == [1, 3]`; `hits(32, 0, {0,1,2,3}) == [1, 2, 3]`; `screen_for(256, 0, {0,1,2,3}) == "show_field"`.
  - `test_self_and_ally_moves`: `screen_for(16, 0, …) is None`; `hits(128, 0, {0,1,2,3}) == [2]`; `2 in reachable(2, 0, {0,1,2,3})` and `0 in reachable(2, 0, {0,1,2,3})`.
  - `test_back_out_rule`: `can_back_out("double", True)`; `not can_back_out("double", False)`; `not can_back_out("partner", True)`.
- [ ] **Step 2–4:** Run (`uv run pytest tests/test_seats.py -q`: FAIL), implement, run (PASS).
- [ ] **Step 5:** Commit `feat(battle): seats, formats and target rules for double battles`.

### Task 2: Read four battlers; battle format in the game state

**Files:** Modify `pipeline/battle/state.py` (new code only), `pipeline/state/reader.py` (`GameState`, `read_state`'s second batch). Test: `tests/test_battle_state.py`, `tests/test_reader.py`.

**Interfaces — Consumes:** Task 1 `battle_format`, `seat`. **Produces:**
- `FieldState` dataclass with these fields:
  - `format: str`, `is_trainer: bool | None`
  - `battlers: list[BattleMon | None]` (4 entries, index = battler id)
  - `party_slots: list[int | None]`: the live `gPlayerParty` index of battlers 0 and 2, matched by personality; None for foes or when unmatched
  - `two_opponents: bool`
  - `field: dict`, `conditions: object | None`
- `FieldState` methods:
  - `alive() -> set[int]` (species ≠ 0 and HP > 0)
  - `empty(b: int) -> bool`
  - `pair(you: int, foe: int) -> BattleState` (`is_trainer`, the two mons, `field`, `conditions=None`)
  - `rows() -> list[dict]`: one per position, `{pos, seat, name, species, level, hp: "x/y", status, party_slot}` plus `empty: true`; the foes have no `party_slot`
- `read_field(c, p, tables, *, was_in_battle=False) -> FieldState | None`: `None` outside battle, in a single battle, or when the flags are unread. One `read_many`: gMain, `gBattleMons` 4×stride, `gBattleTypeFlags`, `gPlayerPartyCount` + `gPlayerParty`.
- `GameState.battle_format: str | None = None`: set by `read_state` from `gBattleTypeFlags`, read in the existing second batch only when `mode == "battle"` and the symbol has evidence. `summary()` is unchanged.

**Single battles kept:** `read_battle` and `BattleState` are not touched. `read_field` returns `None` for single. `read_state` adds a range only in battle mode, so overworld reads are unchanged. Proof: all of `tests/test_battle_state.py`, `tests/test_reader.py` and `tests/test_run_recorder.py` pass unchanged.

- [ ] **Step 1: Failing tests:**
  - `test_read_field_four_battlers` (`test_battle_state.py`, fake memory with 4 strides, flags 0x9): the battlers' names in order; `party_slots == [1, None, 0, None]` when the party lists the right battler first; `rows()[2]["seat"] == "you"`.
  - `test_read_field_marks_empty`: battler 3 HP 0 → `rows()[3]["empty"] is True` and `3 not in alive()`.
  - `test_read_field_none_in_single`: flags 0x8 → `None`.
  - `test_read_field_partner_seat`: flags with the partner bits → `format == "partner"` and `rows()[2]["seat"] == "partner"`.
  - `test_game_state_battle_format` (`test_reader.py`): in battle with double flags → `"double"`. In the overworld, no flags range is read (the fake asserts the ranges).
- [ ] **Step 2–4:** Run, implement, run. Then `uv run pytest -q` (all green).
- [ ] **Step 5:** Commit `feat(battle): read all four battlers and the battle format`.

### Task 3: Per-battler screen reader and the doubles fake

**Files:** Create `pipeline/battle/field_screen.py`, `tests/test_field_screen.py`. Modify `tests/helpers/fake_battle.py` (this is its only task).

**Interfaces — Consumes:** Task 1. **Produces:**
- `FieldScreen` dataclass with these fields:
  - `cb2`, `mode`, `format`, `flags`
  - `ctrls: tuple[int, int, int, int]`
  - `phase: str | None`: one of `action_menu`, `move_menu`, `target_picker`, `show_targets`, `show_field`, `prompt` or `busy`; battle mode only
  - `chooser: int | None`: the battler whose controller is a choosing function
  - `selecting: int | None`: the battler whose controller equals `battle_signatures.party_select`
  - `action_cursors: tuple`, `move_cursors: tuple`: 4 entries each, None where the symbol is narrower
  - `target_cursor: int | None`
  - `text`, `vartext`, plus the property `all_text`
- `read_field_screen(c, p) -> FieldScreen`: one `read_many`. Cursors are read over `max(1, sym.size)` bytes. `gMultiUsePlayerCursor` is read only when present. The prompt rule is `screen.is_prompt` (imported, unchanged). A choosing controller wins over the text.
- Fake (`fake_battle.py`), all additive with defaults so singles fakes are unchanged:
  - `make_profile(..., doubles=False, show=False, partner_menu=False)`: with `doubles=True` it adds cursor sizes 4, `gMultiUsePlayerCursor` (`TCUR`), and `battle_signatures` `target_picker`/`party_select` (and `show_targets`/`show_field` with `show=True`).
  - `FakeBattle(..., ally=None, foe2=None, partner=False)`. Memory serves 4 strides. Node key `ctrls: {battler: kind}` sets the controller entries; kinds gain `"tgt"`, `"show"`, `"showf"`, `"psel"`.
  - New cursor names `act2`, `move2`, `tgt`. The new cursor kind `"battler"` cycles over a node's `ring` of battler ids.
  - The flags gain the partner bits.
  - `SUB_TEXTS` gains `ENTER`/`NO ENTRY`. The `"ring"` cursor accepts CONFIRM 6.

**Single battles kept:** `screen.py` is not touched. Proof: `tests/test_actor*.py`, `tests/test_use_item.py`, `tests/test_discover_battle.py` pass unchanged.

- [ ] **Step 1: Failing tests** (`tests/test_field_screen.py`, on the extended fake):
  - `test_right_battler_choosing`: `ctrls={0: "busy", 2: "act"}` → `phase == "action_menu"` and `chooser == 2`.
  - `test_target_picker_phase_and_cursor`: `ctrls={0: "tgt"}`, `tgt=3` → `phase == "target_picker"` and `target_cursor == 3`.
  - `test_unknown_controller_is_busy`: a controller value no signature names, with plain text → `"busy"`.
  - `test_party_select_seat`: party-menu callback with `ctrls={2: "psel"}` → `mode == "party_menu"` and `selecting == 2`.
  - `test_narrow_cursor_symbols`: size-1 profile → `action_cursors[2] is None`.
  - `test_singles_fake_unchanged`: `FakeBattle` without the new arguments reads the same bytes as before (`read_screen` of a singles node is equal before and after).
- [ ] **Step 2–4:** Run, implement, run; `uv run pytest -q`.
- [ ] **Step 5:** Commit `feat(battle): per-battler screen reader; doubles in the battle fake`.

### Task 4: Static MOVE_TARGET check from the ROM

**Files:** Create `pipeline/rom/extract/battle_facts.py`, `tests/test_extract_battle_facts.py`. Modify `pipeline/rom/extract/__init__.py` (register `STEPS["battle_facts"] = Step(step_battle_facts, deps=[])`).

**Interfaces — Produces:**
- `find_move_target_bits(tables) -> dict` → `{"kind": "expansion" | "unknown", "checked": {name: bits}, "evidence": [...]}`. It is `"expansion"` when at least 6 anchor moves are found and every one found matches `seats.MOVE_TARGET`. The anchors are Tackle 0, Counter 1, Acupressure 2, Outrage 4, Rock Slide 8, Swords Dance 16, Earthquake 32, Spikes 64, Helping Hand 128 and Haze 256.
- `step_battle_facts(ctx)` writes `profile.mechanics["move_targets"]` and a report check, following `step_items` → `find_exp_share`.

- [ ] **Step 1: Failing tests:**
  - `test_anchors_match` (fake tables): → `kind == "expansion"`.
  - `test_mismatch_unknown`: Earthquake 8 → `kind == "unknown"`, with "Earthquake" in the evidence.
  - `test_too_few_anchors_unknown`.
  - `test_seaglass_move_targets_rom`: skipped without the ROM, as in `tests/test_condition_phrases_rom.py`; `kind == "expansion"`.
- [ ] **Step 2–4:** Run, implement, run. Then `uv run nuz extract seaglass-3.0-b9f4d332 --only battle_facts` (offline, reads the ROM file only) writes the profile key. Paste the report line.
- [ ] **Step 5:** Commit `feat(extract): MOVE_TARGET bits checked from the ROM` (`profile.json` included; no ROM bytes).

### Task 5: The doubles preview

**Files:** Create `pipeline/battle/preview_doubles.py`, `tests/test_preview_doubles.py`. Modify `pipeline/battle/preview.py` (`battle_preview` only) and `pipeline/calc/calc.mjs` (`buildField`). Test also: `tests/test_calc.py`.

**Interfaces — Consumes:** Tasks 1 and 2. **Produces:**
- `battle_preview(..., game_type: str = "Singles")`: when it is not `"Singles"`, it sets `cfield["gameType"] = game_type` on every calc field it builds. `buildField` passes `gameType` through to `new Field`.
- `doubles_preview(fs: FieldState, tables, calc, *, screens: set[str], bench: list | None = None, evs: dict[int, dict] | None = None, partner_slots: set[int] = frozenset(), rules: dict | None = None) -> dict` (plan's call on the shape):
  - `format`.
  - `seats`: `fs.rows()`.
  - `mine`: `{pos: [{"move", "pp", "screen": "picker"|"show_targets"|"show_field"|None, "needs_target": bool, "spread": bool, "vs": {target_pos: <singles row>}, "refused"?: "not_discovered: …"}]}`, one entry per `you` seat. `vs` holds every target the move can take or will hit, including `ally` rows at spread damage for a foes_and_ally move.
  - `theirs`: `{foe_pos: [{"move", "pp", "vs": {pos: <singles row>}}]}`. The `vs` covers both of our positions, the partner included.
  - `partner`: only in `partner`. Its moves vs each foe, plus `"not_ours": true`.
  - `order`: `[{pos, name, speed}]`, using `mechanics.effective_speed`, reversed under Trick Room; priority is not included, as a note says.
  - `switch_ins`: `[{slot, name, hp, theirs: {foe_pos: rows}, warning?}]`. The bench excludes `partner_slots`.
  - `warnings`: the singles warnings per pair, plus "the foe's X and Y together can KO Z" when the best maxPct of each foe against Z sums to ≥ Z's HP%.
  - `notes`: includes "per-battler conditions in a double battle are read from RAM only" (plan's call: the text-fed `ConditionsTracker` is side-level).
- Each pair is `battle_preview(fs.pair(u, f), …, game_type="Doubles")`. Ally rows use a field whose defender side is ours.

**Single battles kept:** `game_type` defaults to Singles and adds no key. `calc.mjs` changes only when `gameType` is given. Proof: `tests/test_preview.py`, `tests/test_conditions_preview.py`, `tests/test_preview_catch_rules.py` and `tests/test_calc.py` pass unchanged.

- [ ] **Step 1: Failing tests:**
  - `test_calc_spread_in_doubles` (`test_calc.py`, needs node like its neighbours): Earthquake's `maxPct` with `gameType: "Doubles"` ≈ 0.75 × Singles (±1).
  - `test_mine_per_seat_vs_both_foes`: `set(out["mine"]) == {"left", "right"}`; Tackle's `vs` keys are `{"foe_left", "foe_right", "ally"}` and `needs_target is True`.
  - `test_spread_row_hits_ally`: Earthquake has `spread is True`, `needs_target is False`, `"ally" in vs`.
  - `test_screen_not_discovered_marked`: with `screens={"picker"}`, Rock Slide has `refused` starting with `not_discovered`.
  - `test_theirs_cover_both_of_ours`.
  - `test_double_ko_warning`: two foe moves at 60% each vs a 100%-HP mon → a warning naming both.
  - `test_order_lists_four`.
  - `test_partner_block_marked_not_ours`: in partner format, `"right" not in out["mine"]` and `out["partner"]["not_ours"] is True`.
  - `test_switch_ins_exclude_partner_slots`.
  - `test_empty_position_has_no_rows`.
- [ ] **Step 2–4:** Run, implement, run; `uv run pytest -q`.
- [ ] **Step 5:** Commit `feat(battle): double-battle preview (pairs, spread damage, combined KO warning)`.

### Task 6: `get_state` and `battle_preview` in a double battle

**Files:** Create `pipeline/battle/doubles.py` (view methods only). Modify `pipeline/battle/actor.py`: the class bases add `DoublesMixin`, plus the `battle_block` and `preview` doubles branches. Modify `pipeline/mcp_server.py`: the `get_state` and `battle_preview` docstrings. Test: `tests/test_actor_doubles_views.py`.

**Interfaces — Consumes:** Tasks 2, 3 and 5. **Produces (`DoublesMixin`):**
- `_format = None` (class attribute: the format of the battle in progress; Task 12 sets it and Task 13 resets it).
- `_field() -> FieldState | None`, `_fscreen() -> FieldScreen`.
- `_screens() -> set[str]`: `"picker"` when `target_picker` and `gMultiUsePlayerCursor` are both present and the cursor symbols have size ≥ 4; `"show_targets"`/`"show_field"` when their signatures exist.
- `_partner_slots(fs) -> set[int]`: in `partner`, the slots in `PARTNER_SLOTS` whose mon is not owned by `run_ledger()` (identity; when no ledger is available, the slots alone).
- `_field_bench(fs) -> list[tuple[int, Mon]]`: living, not an egg, not on the field, not a partner slot.
- `_doubles_block(scr) -> dict` → `{phase, format, chooser: pos | None, battlers: fs.rows(), prompt_kind?}`.
- `_doubles_preview_of(fs, fscr) -> dict`: `doubles_preview` plus `phase`, with EVs per personality from the party.
- `battle_block()` and `preview()` call these when `read_screen(...).double` is true. Otherwise they run the existing code.

**Single battles kept:** the doubles branch is taken only when `scr.double` is true. Proof: `tests/test_actor.py`, `tests/test_mcp_battle_tools.py` and `tests/test_mcp_tools.py` pass unchanged, including `test_double_battle_stops_every_entry_point_without_a_press` (orders are still refused in stage 1).

- [ ] **Step 1: Failing tests:**
  - `test_battle_block_double`: `block["format"] == "double"`, four `battlers`, `chooser == "right"` when `ctrls={2: "act"}`.
  - `test_preview_double_shape`: has `mine.left`, `mine.right`, `order`.
  - `test_preview_single_unchanged`: the singles preview has no `format` key.
  - `test_orders_still_refused_in_stage_one`: `battle_turn({"orders": [...]})` → `interrupted/double_battle_unsupported`, with `f.presses == []`.
- [ ] **Step 2–4:** Run, implement, run. Docstrings:
  - `get_state`: "In a double battle `battle` has `format` (double|partner), `chooser` and `battlers` [{pos, seat, name, species, level, hp, status, party_slot, empty?}]."
  - `battle_preview`: the doubles shape in two sentences.
- [ ] **Step 5:** `uv run pytest -q`; commit `feat(battle): get_state and battle_preview read double battles`.

---

# Stage 2: play ordinary doubles

Ends with: trainer doubles played through `battle_turn({"orders": …})` on the test copy of the Twins battle, then `DOUBLE_BATTLES_SUPPORTED` lifted.

### Task 7: Discovery step `battle_doubles`

**Files:** Create `pipeline/rom/discover/doubles.py`, `tests/test_discover_doubles.py`. Modify `pipeline/rom/discover/runner.py` (register `s_battle_doubles`; `--only` only, never in `ALL_STEPS`, like `battle_ram`) and `pipeline/rom/doctor.py`:
- `battle_turn` optional needs gain `symbol:gMultiUsePlayerCursor`, `battle_sig:target_picker` and `battle_sig:party_select`.
- `PRODUCERS` gains `battle_doubles`: "in a trainer double battle at the left Pokémon's action menu, on a test run; the step opens FIGHT, a move's target picker and the party menu and backs out with B; it never confirms a move or an item".

**Interfaces — Consumes:** Task 3 `read_field_screen`, Task 1 `screen_for`. **Produces:**
- `step_battle_doubles(c, ask, out, tables) -> bool`.
- `find_target_cursor(snaps: list[Snapshot], values: list[int]) -> list[int]`: addresses whose byte equals `values[i]` in `snaps[i]`.

Behaviour:
- Preconditions: battle callback, the double bit, `ctrls[0] == action_menu`. If any fails, write pending with the reason and press nothing.
- Picker: from the left action menu, go to FIGHT (read back), A, wait for the move menu, cursor to a move that has PP and `screen_for == "picker"`, A. Wait for a new stable controller value (≠ move and action menu, constant for 30 frames). Then snapshot, Right, snapshot, Right, snapshot. The cursor candidates are the bytes that follow the `reachable` cycle. Then B: the move menu must read back. B again: the action menu must read back.
- Show screens: the same with a show-targets or show-field move when one exists; otherwise pending "the left battler knows no such move".
- `party_select`: POKéMON → party menu callback → `ctrls[0]` → B → the action menu must read back.
- Widen the cursor symbols to size 4 with evidence ("1.9.3 u8[MAX_BATTLERS_COUNT]; entry 0 discovered earlier; every use is read back").
- A is never pressed in the picker, in a show screen or on a party slot. A is pressed only on FIGHT and on a move (which opens the next screen).

- [ ] **Step 1: Failing tests** (scripted fake):
  - `test_records_picker_signature_and_cursor`.
  - `test_records_party_select_and_returns`.
  - `test_no_spread_move_leaves_show_pending`.
  - `test_preconditions_block_without_press`: single battle, or the right's menu up → `presses == []`.
  - `test_never_a_in_picker_or_party` (the fake counts A per node: zero at picker and party nodes).
  - `test_b_not_read_back_stops`.
  - `test_doctor_names_new_needs`.
- [ ] **Step 2–4:** Run, implement, run.
- [ ] **Step 5:** Commit `feat(discover): battle_doubles step (target picker, party select, cursor arrays)`.

### Task 8: Orders: parse and validate

**Files:** Create `pipeline/battle/orders.py`, `tests/test_orders.py`.

**Interfaces — Consumes:** Tasks 1 and 2. **Produces:**
- `Order` (frozen dataclass): `pos: str`, `kind: "move"|"switch"|"item"`, `move: int | None`, `target: str | None`, `switch: int | None`, `item: str | None`, `item_target: int | None`.
- `parse_orders(action: dict, fmt: str) -> tuple[list[Order] | None, tuple[str, str] | None]`:
  - `{"orders": [...]}` in `single` → `("bad_action", hint with the singles form)`.
  - The singles form in `double`/`partner` → `("bad_action", hint with the orders form)`.
  - Each order needs exactly one of `move`/`switch`/`item`. `target` is optional for a move. For an item, `target` is its party slot.
  - `run` → `illegal_action`.
- `acting_battlers(fs: FieldState) -> list[int]`: the `you` battlers that will get an action menu: alive, and their `volatile` has no `recharge`, `multiple_turns`, `bide_turns`, `uproar_turns` or `lock_confuse_turns`.
- `check_orders(orders, fs, party, *, screens: set[str], dead: set[int], partner_slots: set[int], tables) -> list[dict]`: every refusal `{pos, reason, hint}`, or `[]` when all orders are valid. The checks (spec list plus plan's calls):
  - The orders are exactly `acting_battlers` (missing / extra / partner / empty position).
  - Move: slot empty, 0 PP (unless all are 0 PP → Struggle), disabled.
  - Target:
    - When `screen_for(...) == "picker"`, the target is required and must be in `reachable`.
    - When no picker opens, a given target must equal `hits(...)` (a single battler) or is refused.
    - A target that names an empty position is refused.
  - A screen not in `screens` → `not_discovered`.
  - Switch: out of range, empty slot, 0 HP, egg, already on the field, the same slot twice, a partner slot.
  - Item: the target slot is dead or 0 HP, an egg, or a partner slot.
  - A battler on the field whose personality is in `dead` takes only a switch.

- [ ] **Step 1: Failing tests:**
  - `test_singles_form_in_double_refused`; `test_orders_form_in_single_refused`.
  - `test_missing_order_for_acting_seat`; `test_order_for_empty_position`; `test_order_for_partner_refused`.
  - `test_locked_seat_order_refused`: right has `recharge` → an order for right is refused, and orders without right are valid.
  - `test_target_required_when_picker_opens`; `test_target_unreachable`; `test_given_target_must_match_auto_target`; `test_target_empty_position_refused`.
  - `test_spread_needs_discovered_screen`.
  - `test_two_switches_same_slot`; `test_switch_to_field_mon`; `test_switch_to_partner_slot`.
  - `test_dead_on_field_only_switch`.
  - `test_all_refusals_listed` (two bad orders → two entries).
  - `test_struggle_allowed_at_zero_pp`.
- [ ] **Step 2–4:** Run, implement, run.
- [ ] **Step 5:** Commit `feat(battle): parse and validate double-battle orders`.

### Task 9: Split pick from confirm in the switch and item paths

**Files:** Modify `pipeline/battle/switch.py` (`_switch_in`, `_active_personality`, `REFUSAL_TEXTS`) and `pipeline/battle/use_item.py` (`_use_item`). Test: `tests/test_actor_switch.py`, `tests/test_actor_items.py`.

**Interfaces — Produces:**
- `_pick_switch(call, pers) -> dict | None`: everything in today's `_switch_in` up to and including the menu closing after A on SHIFT/SEND OUT, or a handled refusal. `None` means the menu closed.
- `_confirm_switched(call, pers, battler: int = 0) -> dict | None`: today's polling loop, watching `battler`.
- `_switch_in` = `_pick_switch` then `_confirm_switched` (same presses, same results).
- `_active_personality(battler: int = 0)`.
- `REFUSAL_TEXTS` gains `"already in battle"` and `"already been selected"`.
- `_choose_item(call, action, st, scr) -> tuple[dict | None, dict | None]`: check, bag, target pick → `(fail, info)`.
- `_item_event(info, action) -> dict | None`: the `item_used` event when the quantity dropped.
- `_use_item` = `_choose_item` + commit + `_drive` + `_item_event` (same results).

**Single battles kept:** this is a pure extraction with no change in presses or results. Proof: `tests/test_actor_switch.py`, `tests/test_actor_items.py`, `tests/test_use_item.py`, `tests/test_actor.py` and `tests/test_actor_learn.py` pass unchanged.

- [ ] **Step 1: Failing tests:**
  - `test_pick_switch_stops_when_menu_closes` (`test_actor_switch.py`): `_pick_switch` returns None with the same key list as today's first half.
  - `test_confirm_switched_watches_battler_2`.
  - `test_choose_item_then_event` (`test_actor_items.py`).
- [ ] **Step 2–4:** Run, implement, run; the whole suite stays green.
- [ ] **Step 5:** Commit `refactor(battle): split switch and item picks from their confirmation (no behaviour change)`.

### Task 10: Rules engine: checks per order, partner slots, `choose_party`

**Files:** Modify `pipeline/nuzlocke/engine.py`: `PLAY_TOOLS` gains `choose_party`; the battle-order part of `check`; new helpers. Test: `tests/test_nuzlocke_engine.py`.

**Interfaces — Consumes:** Task 2 `GameState.battle_format`, Task 1 `PARTNER_SLOTS`. **Produces:**
- `_battle_orders_check(orders: list, state) -> str | None`. Per order:
  - item → `_battle_item_check(order)` (the order dict has `item`/`target` like the singles action);
  - switch → `_dead_slot(order["switch"], state, …)`, then `_partner_slot`.
  - The first refusal is returned with `" (order for <pos>)"` appended.
- `_partner_slot(slot, state) -> str | None`: `rule_blocked` when `state.battle_format == "partner"`, the slot is in `PARTNER_SLOTS` and the mon is not owned in the ledger. It is applied to the singles-form `switch` and `item` too (a forced replacement in a partner battle).
- `_choose_party_check(args, state) -> str | None`: `slots` are 1-based like the field tools. A dead slot → `rule_blocked … cannot fight`; an unread party → `UNREAD`.

**Single battles kept:** the new branch runs only for `"orders"` in the action, and `_partner_slot` passes when the format is not `partner`. Proof: every existing test in `tests/test_nuzlocke_engine.py`, `tests/test_rules_wiring.py` and `tests/test_run_recorder.py` passes unchanged.

- [ ] **Step 1: Failing tests:**
  - `test_orders_dead_switch_refused`; `test_orders_banned_item_refused`; `test_orders_item_on_dead_target_refused`.
  - `test_orders_unread_party_fails_closed`.
  - `test_partner_slot_refused_in_partner_battle`; `test_partner_slot_allowed_in_double`.
  - `test_choose_party_dead_slot_refused`.
  - `test_singles_switch_check_unchanged`.
- [ ] **Step 2–4:** Run, implement, run.
- [ ] **Step 5:** Commit `feat(rules): battle order checks per order; partner slots; choose_party`.

### Task 11: Doubles driver, seat primitives (enter one order, back out)

**Files:** Modify `pipeline/battle/doubles.py` (new methods only). Test: `tests/test_doubles_entry.py`.

**Interfaces — Consumes:** Tasks 1, 3, 8, 9 and 6 (`_fscreen`, `_screens`). **Produces (`DoublesMixin`):**
- `_await_seat(call, battler, phases: tuple[str, ...], max_frames: int) -> FieldScreen | None`: polls, never presses.
- `_grid_to_seat(call, which: "action"|"move", battler, target, valid) -> str | None`: `_grid_to`'s logic on `action_cursors[battler]` / `move_cursors[battler]`, read back after each key.
- `_aim(call, battler, want: int) -> str | None`: Right one key at a time, at most 4. `target_cursor` is read back after each. It returns `None` only with the cursor on `want`; else `"menu_desync"`.
- `_commit_a(call, battler, phase, cursor_ok) -> str | None`: A, then wait for `ctrls[battler]` to leave `phase`. When it does not leave and `cursor_ok()` still holds with no battle text paged, one more A (the singles dropped-press rule); then stop.
- `_enter_move(call, order, battler, fs) -> tuple[str, str] | None`:
  - Every `_enter_*` first checks `chooser == battler` and `phase == "action_menu"`; otherwise it returns `("menu_desync", …)` with nothing pressed.
  - FIGHT → move menu (`_await_seat`) → move cursor → A.
  - Then either the picker (`_aim` + `_commit_a`), a show screen (identified, one `_commit_a`), or no screen (the A on the move was the commit).
  - Struggle: FIGHT only.
- `_enter_switch(call, order, battler, fs) -> tuple[str, str] | None`: POKéMON → party menu, with `selecting == battler` read back → `_pick_switch` (Task 9).
- `_enter_item(call, order, battler, fs) -> tuple[tuple[str, str] | None, dict | None]`: `_choose_item` on `fs.pair(battler, …)`.
- `_back_out(call, entered: list[Order], fscr) -> dict` → `{"backed_out": bool, "held": [pos, …], "at": {"pos", "phase"}}`:
  - From a picker or show screen: B → the move menu (read back) → B → the action menu (read back).
  - At the right's action menu with a left order held and `can_back_out`: B, then read whether the left's action menu came back (`held=[]`) or the right's is still up (`held=["left"]`, spec issue 3).
  - On any other screen nothing is pressed.
- Frame caps (plan's call): `PICKER_FRAMES = 120`, `SEAT_FRAMES = 240`, `BACK_FRAMES_D = 300`. They are polling caps only, and Task 15 replaces them with measured values.

- [ ] **Step 1: Failing tests:**
  - `test_enter_move_with_picker`: keys `A`, …, `Right`, `A`; A is pressed in the picker only with `tgt == 3`.
  - `test_enter_move_no_picker_one_foe_left`.
  - `test_enter_spread_confirms_show_screen_once`.
  - `test_enter_refuses_wrong_chooser` (`presses == []`).
  - `test_aim_stops_when_cursor_does_not_follow` (no A).
  - `test_dropped_commit_a_retried_once`.
  - `test_enter_switch_for_right_seat`.
  - `test_enter_item_for_right_seat`.
  - `test_back_out_from_picker_two_bs_read_back`.
  - `test_back_out_from_right_menu_cancels_left`; `test_back_out_b_ignored_reports_held_left`.
  - `test_back_out_unidentified_screen_no_press`.
- [ ] **Step 2–4:** Run, implement, run; `uv run pytest -q`.
- [ ] **Step 5:** Commit `feat(battle): double-battle seat primitives (enter an order, back out)`.

### Task 12: Doubles driver, the turn, the loop, forced replacements

**Files:** Modify `pipeline/battle/doubles.py` (new methods). Modify `pipeline/battle/actor.py`:
- `battle_turn`: route `scr.double` to `_doubles_turn` before the party-menu branch.
- `_double_stop`: from now on it stops only a double battle that is not a trainer battle (wild), and a partner battle while `PARTNER_BATTLES_SUPPORTED` is False. The hint names which.
- `_on_battle`: after the evolution check, `scr.double` → `_on_double`.
- `_on_other`: the party-menu branch in a double battle → `_choose_switch_stop`.

Tests: `tests/test_doubles_turn.py`, and `tests/test_actor.py` (rewrite only the three double tests at lines 765 to 787, as below).

**Interfaces — Consumes:** Task 11, Task 8 and Task 6. **Produces:**
- `_doubles_turn(call, action, scr) -> dict`:
  - `advance` → `_drive`.
  - Party menu + `{"switch": n}` → `_doubles_replacement`.
  - A switch outside the party menu with no action menu → `not_my_turn`.
  - At the right's action menu with nothing ordered for left by this call: back out first (Task 11), then enter all orders.
  - Validation: `parse_orders` + `check_orders` with `dead` built from `run_ledger()` and `party`, then `_check_item` per item order. Any refusal gives `failed/illegal_action` with `refused: [...]` and nothing pressed.
  - Entry: seat by seat in `you_battlers` order. On a failure: `_back_out` → `failed/<reason>` with `entered`, `held`, `at`.
  - Afterwards: `_drive`. The result adds `format`, `entered`, `switched_in: {pos: …}` and `item_events` (one per item whose quantity dropped).
  - Sets `self._format`.
- `_on_double(call, scr) -> dict | None`:
  - `you` seat at the action menu → `_doubles_turn_done`, with the leave polls after a commit.
  - A move menu, picker or show screen left open → the dropped-A rule, else `failed/menu_desync`.
  - prompt → `_prompt_stop`.
  - busy → A on text pages; wait on "What will …" and on blank text.
- `_doubles_turn_done(call, fscr) -> dict` → `done/turn` with `state_summary = _doubles_preview_of(...)`.
- `_choose_switch_stop(call, scr) -> dict` → `interrupted/choose_switch` with `position` (from `selecting`, read through `read_field_screen`), `empty` (the positions left with no living bench) and `party` (partner slots marked `partner: true`).
- `_doubles_replacement(call, slot, scr) -> dict`: requires `selecting` (else `not_discovered`). It refuses a slot that is already on the field, already sent to the other position this turn, dead, or a partner slot. Then `_pick_switch` + `_confirm_switched(..., battler=selecting)`.

**Single battles kept:** every new branch needs `scr.double`. Proof: all singles tests in `tests/test_actor*.py`, `tests/test_use_item.py`, `tests/test_mcp_battle_tools.py` and `tests/test_grind.py` pass unchanged.

The three double tests in `test_actor.py` are double-battle tests and are rewritten:
- In a wild double, every entry point still gives `double_battle_unsupported` with no press.
- In a trainer double, the singles form gives `failed/bad_action` with no press.
- The mid-loop stop holds for a wild double.

- [ ] **Step 1: Failing tests:**
  - `test_full_turn_two_moves`: done/turn; `entered` has both; hits paged.
  - `test_refusals_press_nothing`.
  - `test_second_order_fails_backs_out_to_left_menu` (`held == []`).
  - `test_left_item_held_when_b_is_ignored` (`held == ["left"]`; the hint says the game kept it).
  - `test_unidentified_screen_gets_no_b`.
  - `test_right_menu_at_call_start_backs_out_then_enters`.
  - `test_turn_done_at_either_seat_menu`.
  - `test_two_replacements_in_order` (positions left then right).
  - `test_one_left_for_two_empty` (`empty == ["right"]`).
  - `test_second_replacement_cannot_reuse_first`.
  - `test_switch_order_switched_in_per_pos`.
  - `test_item_order_event`.
  - `test_partner_refused_while_unsupported`.
  - `test_wild_double_still_unsupported`.
  - `test_learn_prompt_after_double_battle` (`learn_move` works).
- [ ] **Step 2–4:** Run, implement, run; `uv run pytest -q`.
- [ ] **Step 5:** Commit `feat(battle): play trainer double battles: orders, back-out, forced replacements`.

### Task 13: Hits, faints and the log in a double battle

**Files:** Create `pipeline/battle/hits_doubles.py`, `tests/test_hits_doubles.py`. Modify:
- `pipeline/battle/actor.py`: `__init__`, `_observe`, `_res`, `_reset_battle`, plus the new `_field_snap`.
- `pipeline/run/recorder.py`: `_derive`, `_decision`, `_shot_data`, `_ensure_battle`.
- `pipeline/run/cast.py`: the turn branch.

Tests also: `tests/test_run_recorder.py`, `tests/test_cast.py`, `tests/test_check_log.py`.

**Interfaces — Produces:**
- `FieldHitTracker(sides)` with the `HitTracker` surface (`feed`, `take_hits`, `reset`, `turn`). Snap = `{"left", "right", "foe_left", "foe_right"}`, each with the singles snap fields + `battler` + `seat`.
- Hit record = the singles fields + `attacker_pos`, `target_pos`. A move that dropped several battlers' HP before the next move page gives one record per battler (spread). With no HP change, the record has `target_pos` from the text (miss / immune line) or unknown, plus `unknown: ["target"]`.
- Position from a name: the side by prefix (`FOE_PREFIXES` / `YOU_PREFIXES`), then nickname/species within the side. A tie is broken by HP (the battler at 0 HP for a faint) or left unknown.
- Faint events keep the singles keys (`type` `ko`/`faint`/`faint_unknown`, `personality`, `target`, `attacker`, `hit`, `turn`) + `pos`. The partner's Pokémon gives `type: "partner_faint"`.
- `position_of(name: str, snap: dict, side: str, *, fainted: bool = False) -> str | None`.
- Actor:
  - `self.field_hits = FieldHitTracker(self._field_snap)`.
  - `_observe` feeds `field_hits` when `self._format` is double/partner, else `hits` (unchanged).
  - `_res` takes from the matching tracker. In doubles it adds `actives: {pos: personality}` and keeps `active` = the left battler's personality (int, cast compatibility).
  - `_reset_battle` also resets `field_hits` and `_format`.
- Recorder:
  - The `turn` data carries `action` (the orders) and `actives`. `partner_faint` is logged like `faint` (shot, milestone `partner_faint`).
  - `_derive` emits no `party_change` while `before` or `after` has `battle_format == "partner"` (plan's call: the game's rearrangement is not ours).
  - The key list gains `("party_event", ("choose_party",))` (used by Task 19).
  - `_ensure_battle` adds `format` to `battle_start` data (from `after.battle_format`).
  - `_decision` and `_shot_data` read the doubles `mine` shape (the rows of the acting seat).
- `cast.py`: `turn` marks the first battle for every personality in `actives`.

**Single battles kept:** in singles, `self._format` is None, so `_observe`/`_res` take the old path and add no keys. The recorder branches need `actives`/`format`/partner. Proof: `tests/test_hits.py`, `tests/test_actor*.py`, `tests/test_run_recorder.py`, `tests/test_cast.py` and `tests/test_check_log.py` pass unchanged.

- [ ] **Step 1: Failing tests:**
  - `test_hit_by_position`.
  - `test_spread_one_hit_per_target`.
  - `test_same_species_foes` (two Lotad: the hit goes to the one whose HP dropped, the faint to the one at 0).
  - `test_our_same_species_faint_personality`.
  - `test_retarget_logged_as_actual_target` (ordered foe_left had fainted; foe_right's HP dropped → `target_pos == "foe_right"`).
  - `test_partner_faint_not_a_faint`.
  - Recorder: `test_turn_carries_orders_and_actives`; `test_no_party_change_in_partner_battle`; `test_battle_start_has_format`; `test_engine_death_from_double_faint` (a `faint` in doubles gives a `death` with `cause_event`).
  - Cast: `test_cast_first_battle_for_both_actives`.
- [ ] **Step 2–4:** Run, implement, run; `uv run pytest -q`.
- [ ] **Step 5:** Commit `feat(log): hits and faints by position in double battles`.

### Task 14: Tool docstrings and the playing guide for doubles

**Files:** Modify `pipeline/mcp_server.py` (the `battle_turn`, `catch`, `answer_prompt` and `learn_move` docstrings) and `pipeline/guide.py` (`HABITS`). Test: `tests/test_guide.py`, `tests/test_mcp_battle_tools.py`.

Content:
- `battle_turn`:
  - The orders form with an example.
  - When a target is required (`needs_target` in the preview).
  - The refusal list (`refused`), `entered` / `held` / `at` on a failure.
  - `choose_switch` with `position` and `empty`; the singles form refused in a double battle and the reverse.
  - `double_battle_unsupported` now only for a wild double battle or a battle beside a partner (until it is live-checked).
- `catch`: in a trainer double it refuses like any trainer battle.
- `answer_prompt`, `learn_move`: they work in trainer doubles.
- `HABITS`:
  - Replace the `double_battle_unsupported` line with one that keeps "`ask_user`" for wild and partner battles.
  - Add: "In a double battle call `battle_preview` first; one `battle_turn` carries an order for each of your Pokémon that can act; a refused order presses nothing."

- [ ] **Step 1: Failing tests:** `test_orders_form_documented` (the `battle_turn` docstring contains `"orders"`, `"needs_target"`, `"held"`, `"position"`); `test_doubles_habit_present`. The existing `test_new_refusals_documented` still passes.
- [ ] **Step 2–4:** Run, implement, run.
- [ ] **Step 5:** Commit `docs(tools): double battles in battle_turn and the playing guide`.

### Task 15: Live work on the test run (controller only; emulator allowed; test run only)

**Files:** Create `tests/live/test_doubles_live.py` (`pytestmark = pytest.mark.live`). Modify the frame caps in `pipeline/battle/doubles.py` with the measured values. The run folder `roms/seaglass-3.0-b9f4d332/runs/run-doubles-test/` is tracked except for `saves/` and `shots/`.

- [ ] **Step 1: Create and start the test run** (the owner's OK is in D-152; only the test run loads the state). No new CLI: the existing commands are enough, and the copy lands in an ignored `saves/` folder.
  ```bash
  ./stop.sh            # writes roms/seaglass-3.0-b9f4d332/runs/tides-04/saves/stop-<ts>.ss0 (tides-04 paused at the Twins)
  uv run nuz new-run seaglass-3.0-b9f4d332 run-doubles-test --story pipeline-tests
  cp "$(ls -t roms/seaglass-3.0-b9f4d332/runs/tides-04/saves/stop-*.ss0 | head -1)" roms/seaglass-3.0-b9f4d332/runs/run-doubles-test/saves/
  ./start.sh seaglass-3.0-b9f4d332 run-doubles-test --recover --reason "doubles live check: copy of tides-04 at the Twins (D-152)"
  cat .nuz/session.json   # run_id must be run-doubles-test before any play call
  ```
  Reconnect the `nuz` MCP server (`/mcp`) so it loads the new code and session.
  - If no `stop-*.ss0` was written, copy `goal-e000881.ss0` instead and say so.
  - To repeat the battle: `uv run nuz recover seaglass-3.0-b9f4d332 run-doubles-test --state <copied file> --reason "repeat the Twins battle"`.
  - A failure in any step below becomes a new fix task (`superpowers:systematic-debugging`). Do not lift the wall.
- [ ] **Step 2: Discovery.**
  - `battle_turn({"advance": true})` → `done/turn` with `format: "double"` at the left's action menu.
  - Then (no MCP calls meanwhile) `uv run nuz discover seaglass-3.0-b9f4d332 --only battle_doubles`. Expected: `gMultiUsePlayerCursor`, `target_picker`, `party_select`, cursor sizes 4; `show_*` either recorded or pending with the reason.
  - `uv run nuz doctor seaglass-3.0-b9f4d332` lists the `battle_turn` doubles needs as met.
  - Commit `profile.json` + `profile_report.md`.
- [ ] **Step 3: Measure frame waits.** Run `NUZ_ROM_ID=seaglass-3.0-b9f4d332 uv run pytest -m live tests/live/test_doubles_live.py -k measure -s`. The test drives the Task 11 primitives in-process and prints the frames from each press to the controller change:
  - FIGHT→move menu, move A→picker, picker B→move menu, move B→action menu;
  - POKéMON→party menu input-ready;
  - left order committed→right's action menu, and B there→left's action menu (it enters a left order and backs it out; that is the tool's own flow on a test run).
  Set each cap to twice the largest of 3 runs. Commit `fix(battle): measured frame waits for double battles`.
- [ ] **Step 4: Live checks in the Twins battle** (call → expected):
  - `get_state()` → `battle.format == "double"`; 4 `battlers`; `party_slot` values match `team()`.
  - `battle_preview()` → `mine.left` and `mine.right` rows vs `foe_left`/`foe_right`; `needs_target` true for single-target moves; `order` lists 4.
  - `battle_turn({"move": 0})` → `failed/bad_action`, `steps == 0`.
  - `battle_turn({"orders": [{"pos": "left", "move": 0}]})` (missing right / missing target) → `failed/illegal_action` with `refused`, `steps == 0`.
  - `battle_turn({"orders": [{"pos": "left", "move": i, "target": "foe_right"}, {"pos": "right", "move": j, "target": "foe_left"}]})` → `done/turn`. The events show `turn` with orders and `actives`, and `hits` with `attacker_pos`/`target_pos` that agree with the HP changes.
  - `uv run pytest -m live tests/live/test_doubles_live.py -k back_out` → the left order entered, B at the right's menu, then either the left's action menu with nothing held, or `held == ["left"]` for an item. Record which (spec issue 3).
  - A switch order (`{"pos": "left", "switch": k}` + a right move) → `switched_in.left` is the chosen Pokémon.
  - An item order: `uv run nuz dev give-item seaglass-3.0-b9f4d332 Potion 2` (test run only), then `{"pos": "right", "item": "Potion", "target": s}` on a hurt member → `item_events` has one `item_used`.
  - When a Pokémon of ours faints (play on; repeat from the copy if needed) → `interrupted/choose_switch` with `position`, then `battle_turn({"switch": n})` → `done`.
  - A spread move, if the party knows one → one hit per target.
  - The battle ends → `done/battle_won`. Then `uv run nuz check-log seaglass-3.0-b9f4d332 run-doubles-test` → complete, or each gap explained.
- [ ] **Step 5: Close.**
  - `./stop.sh`.
  - Mark the run abandoned: `uv run python -c "from pipeline.run.context import set_status; from pipeline.paths import rom_dir; set_status(rom_dir('seaglass-3.0-b9f4d332')/'runs'/'run-doubles-test','abandoned','<now>')"` (purpose: "pipeline live tests (doubles)").
  - `git status` shows no state files. Commit `test(live): double battles on the Twins test copy`.
  - The controller logs the findings (spec issues 3, 4, 5, the frame waits) as decision entries.

### Task 16: Lift the wall; one-Pokémon hint; hand back to the owner

**Files:** Modify:
- `pipeline/exec/navigator.py`: `DOUBLE_BATTLES_SUPPORTED = True`; `double_walls`: when supported, only tiles seen by two unbeaten trainers stay (spec issue 10).
- `pipeline/exec/executor.py`: the `trainer_ahead` hint for a `double: true` trainer, from the existing trainer list (no new reads), when the party has fewer than two living non-egg members: "the game does not start a double battle with fewer than two usable Pokémon (expansion 1.9.3 GetMonsStateToDoubles; not checked on Seaglass)". This is a warning, never a wall.
- `pipeline/mcp_server.py`: the `walk_to`, `travel_to` and `heal_at_center` docstrings. A doubleBattle trainer is fought like any trainer with `fight_trainers=True`. `double: true` still marks it. A tile two trainers see at once is still avoided.

Test: `tests/test_trainer_sight.py` (rewrite the two double-wall tests: a doubleBattle trainer on the only way stops with `trainer_ahead`, `double: true`, and walks on with `fight_trainers=True`; a two-trainer tile is still a wall), `tests/test_navigator.py`, `tests/test_travel.py`.

- [ ] **Step 1: Failing tests:** `test_double_trainer_fought_when_supported`; `test_two_trainer_tile_still_wall`; `test_one_living_pokemon_double_hint`.
- [ ] **Step 2–4:** Run, implement, run; `uv run pytest -q`.
- [ ] **Step 5:** Commit `feat(walk): double-battle trainers are no longer walls`.
- [ ] **Step 6 (owner):** the owner resumes tides-04 with `./start.sh seaglass-3.0-b9f4d332 tides-04 --recover --reason "resume at the Twins after doubles (D-152)"`. That is the real run's own stop state, an operator load (spec issue 7), and needs the owner's explicit OK. No tool does it.

---

# Stage 3: partner battles

Already in place from stages 1 and 2, with their own tests: the `partner` format and seats (Tasks 1 and 2), the partner block and partner-free bench in the preview (Tasks 5 and 6), partner orders and slots refused (Tasks 8 and 10), one order with no back-out (Task 11 `can_back_out`), `partner_faint` and no `party_change` (Task 13).

Stage 3 adds identity-based exclusion in the rules engine, the win ruling and `choose_party`. It ends unit-tested; partner battles stay refused (`PARTNER_BATTLES_SUPPORTED = False`) until Task 20.

### Task 17: The win ruling, plus a whole partner turn in the fakes

**Files:** Modify `pipeline/battle/actor.py` (`_outcome`, `_ended`) and `pipeline/run/recorder.py` (`_close_unfinished_battle`). Test: `tests/test_partner_battle.py`.

**Interfaces — Produces:**
- `_outcome` when `self._format == "partner"`:
  - `won` on "defeated" / "for winning" text, or when the trainer kind is known and the party is readable (as in singles);
  - never `lost` from party HP;
  - loss text (`LOST_PATTERNS`) → `unknown` (plan's call: the owner asked that a reported loss be raised, not logged).
- `_ended` adds `partner_loss_text: true` and the hint "the game printed a loss in a partner battle: call ask_user".
- The recorder's late close: when `_battle_data["format"] == "partner"`, there is no `lost` from all-HP-0 and loss text gives `unknown`.

**Single battles kept:** both branches need the partner format. Proof: `tests/test_actor.py` outcome tests and `tests/test_run_recorder.py` pass unchanged.

- [ ] **Step 1: Failing tests** (`PARTNER_BATTLES_SUPPORTED` monkeypatched True):
  - `test_partner_turn_one_order_no_back_out` (the right's failure stops with `held` and no B).
  - `test_partner_win_with_all_ours_fainted_is_won`.
  - `test_partner_loss_text_is_unknown_and_asks`.
  - `test_late_close_partner_not_lost`.
  - `test_ally_target_is_partner_mon` (the preview `vs.ally` names the partner's Pokémon).
- [ ] **Step 2–4:** Run, implement, run.
- [ ] **Step 5:** Commit `feat(battle): partner battles: the win ruling`.

### Task 18: Rules engine: the partner's Pokémon are not ours

**Files:** Modify `pipeline/nuzlocke/engine.py`: new `_ours`; `after`; `_on_gifts`. Test: `tests/test_nuzlocke_engine.py`.

**Interfaces — Produces:**
- `_ours(state) -> list`: `_mons(state)` without the partner's Pokémon. That is, in a `partner` battle, any party index in `PARTNER_SLOTS` whose key is not owned in the ledger.
- `after` uses `_ours` for gifts, deaths, `alive`/`all_hp0`, the level cap over-list and warnings. `_on_gifts` iterates `_ours`.
- No white-out from all-HP-0 during a partner battle or after one won, until one of ours has HP > 0. Plan's call: `self._after_partner_win`, set by a won partner `battle_end`. Whiteout is then decided by a lost `battle_end` only.

**Single battles kept:** with `battle_format` not `partner`, `_ours == _mons`. Proof: all existing engine tests pass unchanged.

- [ ] **Step 1: Failing tests:**
  - `test_partner_mons_no_gift_at_battle_start`.
  - `test_partner_mon_faint_no_death`.
  - `test_our_faint_in_partner_battle_is_death`.
  - `test_partner_win_all_ours_fainted_no_whiteout` (deaths logged; the run goes on while another living Pokémon is owned).
  - `test_restore_after_battle_no_gift_no_release`.
  - `test_level_cap_ignores_partner_mons`.
- [ ] **Step 2–4:** Run, implement, run.
- [ ] **Step 5:** Commit `feat(rules): a partner's Pokémon is never ours`.

### Task 19: `choose_party`

**Files:** Create `pipeline/battle/choose_party.py`, `tests/test_choose_party.py`. Modify:
- `pipeline/exec/executor.py`: new `choose_party(slots, reason="")` → `choose_party(self.battle, slots, reason)`.
- `pipeline/mcp_server.py`: new tool `choose_party(slots: list[int], reason: str | None = None)` via `_play`, group `[act]`.
- `pipeline/guide.py`: `GROUPS` and one `HABITS` line.
- `pipeline/rom/doctor.py`: the `choose_party` needs = the switch symbols; `LIVE_UNVERIFIED`.

**Interfaces — Consumes:** `SwitchMixin._pm_view`, `_sub_cursor_to`, `_cursor_is` (unchanged); Task 10's engine check. **Produces:**
- `choose_party(actor, slots: list[int], reason: str = "") -> dict`. `slots` are 1-based party slots in pick order; the first leads.
- Refusals before any press:
  - not exactly 3 distinct slots (plan's call: the 1.9.3 pick-three screen);
  - out of range, an egg, 0 HP;
  - a screen other than `party_menu`;
  - `PARTNER_BATTLES_SUPPORTED` False and the active run's story is not `pipeline-tests` (`not_live_checked`; plan's call, so the real run cannot enter a partner battle the tools would then refuse).
- Screen identification: move the cursor to the last party slot and press Down. It must read 6 (CONFIRM); a 7 means some other party menu → Up and stop (`failed/not_choose_screen`).
- Per slot: cursor (read back, `_cursor_is` by personality) → A → a submenu whose texts include `ENTER` (else stop with the submenu open, reported) → sub-cursor to `ENTER` → A → the submenu closed (read back).
- Then cursor to 6 → A → wait for the callback to leave the party menu.
- Result: `done/chosen` with `chosen: [{slot, nickname, personality}]` and `party_event: {"type": "party_chosen", "slots", "personalities"}`. Never B; never CANCEL.

- [ ] **Step 1: Failing tests:** `test_picks_three_in_order_and_confirms`; `test_not_choose_screen_detected_by_ring`; `test_submenu_without_enter_stops`; `test_dropped_enter_a_stops`; `test_dead_slot_refused_by_engine` (through `_play`); `test_refused_on_real_run_until_live_checked`; `test_guide_lists_choose_party`; `test_doctor_choose_party_unverified`.
- [ ] **Step 2–4:** Run, implement, run; `uv run pytest -q`.
- [ ] **Step 5:** Commit `feat(tools): choose_party for partner battles`.

### Task 20 (DEFERRED: not run now): live partner check near the Space Center

Run this only when a save near the Mossdeep Space Center exists, and before the real run reaches that event. The controller does it on a test run only (story `pipeline-tests`; dev cheats allowed).

- [ ] Create the test run from a copy of that state, as in Task 15 Step 1.
- [ ] `choose_party([a, b, c])` at the pick-three screen → `done/chosen`. In battle, party slots 0 to 2 are the picks in order.
- [ ] `get_state()` → `format: "partner"`; the right seat is `partner`; the partner's Pokémon are in slots 3 to 5. The battle type bits include the partner and multi bits; log the value.
- [ ] One-order turns. An `ally` target hits the partner's Pokémon. A switch to a partner slot is refused.
- [ ] Partner faints log `partner_faint` and no `death`. The restore after the battle logs no `gift` and no `party_change` release.
- [ ] If it can be arranged on the test run: all of ours faint and the partner wins → `battle_won`, and our fainted are dead.
- [ ] Then set `PARTNER_BATTLES_SUPPORTED = True`, remove `choose_party` from `LIVE_UNVERIFIED`, update the `battle_turn` docstring and the `HABITS` line (the listed exception to function ownership). Commit `feat(battle): partner battles live-checked`.

---

## Self-review notes

- Spec coverage: every spec section is covered by a task:
  - goals 1 to 5 → Tasks 11, 12, 17 to 19, 5, 8, 10, 13, 18, 16;
  - "What the player sees and sends" → 6, 8, 12, 14;
  - entering a turn → 11, 12;
  - preview → 5;
  - log and rules → 10, 13, 18;
  - partner battles → 1, 5, 8, 17 to 20;
  - game facts → 4, 7, 15;
  - staging → the three stages.
- Wild doubles, `grind` and link battles stay refused (Task 12 `test_wild_double_still_unsupported`).
- Names used across tasks were checked: `FieldState.pair/rows/alive/empty`, `read_field_screen`, `screen_for/reachable/hits`, `_pick_switch/_confirm_switched`, `_choose_item/_item_event`, `_screens`, `_partner_slots`, `_format`, `field_hits`, `PARTNER_SLOTS`, `PARTNER_BATTLES_SUPPORTED`.
