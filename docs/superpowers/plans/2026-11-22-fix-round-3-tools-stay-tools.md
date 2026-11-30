# Fix Round 3: Tools Stay Tools, Notes and Recap, Hidden Knowledge Shown: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task (one Opus implementer per task, a task review after each). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** no tool picks a lead, a move, a switch, a Center or a shop for the player. The player sees every fact the ROM data already holds before and during a battle. A fresh player agent can read back what the run and the ROM have taught. Battle turns and the tool list cost a fraction of what they cost now.

**Architecture:** every change sits in code that already owns the behaviour. Grind and rules: `pipeline/exec/grind.py`, `pipeline/nuzlocke/engine.py`, `pipeline/exec/pc.py`. Battle: `pipeline/battle/preview.py`, `mechanics.py`, `actor.py`, `doubles.py`, `pipeline/calc/calc.mjs`. Walking and field: `pipeline/exec/executor.py`, `navigator.py`, `travel.py`, `field.py`, `mart.py`. Knowledge: `pipeline/nuzlocke/lookups.py`, `pipeline/run/ask.py`, `pipeline/run/recorder.py`. Three new small modules: `pipeline/run/recap.py`, `pipeline/battle/matchup.py`, `pipeline/world/grid.py`. Tool wiring, docstrings and the guide: `pipeline/mcp_server.py`, `pipeline/guide.py`. No new store, no new dependency.

**Tech Stack:** Python 3.12, `uv run pytest`, node for `calc.mjs`.

**Spec:** `docs/superpowers/specs/2026-11-22-fix-round-design.md` (round 3). Evidence: `docs/audits/2026-11-22/` report 1 (findings 13, 14, 17, 20, 22), 2 (5, 6, 7, 8, 9, 10, 14), 3 (10, 11, 12, 14, 16, 17, 18, 19, 20, 23, 24), 4 (11), 5 (8, 9, 10), 6 (1, 2, 3, 7, 8, 9, 10, 11, 12, 16, 18, 19, 20). Decisions D-175, D-176, D-179, D-180, D-182, D-183, D-188. Read your task's finding before you start. Line numbers in the audit have moved since rounds 1 and 2: each task names the place as it is now.

## Global Constraints
- **Tools stay tools:** no task picks a route, a move, a lead, a switch, a Center, a shop or when to run. A tool acts, informs, enforces a rule, or stops and hands back. Where a default stays, the choice is an argument and the result shows the options.
- **ROM independence:** nothing specific to Seaglass or any hack in `pipeline/`. Facts come from `extracted/`, the ROM tables, the profile or RAM. Per-ROM facts go under `roms/<rom-id>/`.
- **Never show less:** no change lowers a foe number (D-180). Compacting a result keeps every key the log's prediction and `check-log` read.
- Find code with `codegraph explore "<names>"` first. Before changing a function, grep every caller (each task names them).
- Every task: failing test first, then the fix, then `uv run pytest` green for the files named, then the full suite, then commit on branch `live-fixes` with trailer `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`. Never push, never merge.
- No implementer task presses a button or starts the game. Task 33 is the controller's, on a test run.
- **Docstrings and guide text:** a task in groups G, P, W or K that changes what a tool does writes the new docstring sentence and any guide line in its report, never into `mcp_server.py` or `guide.py`. Tasks 30 to 32 write them all.
- A ruling you make on the way goes to your report. The controller writes it to `docs/decision-log.md` (next free number at that time) in the commit of that task.

## Who can work at the same time
Groups touch disjoint files. Tasks inside one group share files and run in order, by one writer.
- **G (grind and rules):** Tasks 1 to 4. `grind.py`, `engine.py`, `pc.py`, `pipeline/rom/doctor.py`, `tests/test_grind.py`, `tests/test_nuzlocke_engine.py`, `tests/test_pc.py`. Starts at once.
- **P (battle):** Tasks 5 to 15. `preview.py`, `preview_doubles.py`, `mechanics.py`, `actor.py`, `doubles.py`, `calc.mjs`, their tests. Starts at once.
- **W (walking and field):** Tasks 16 to 23. `executor.py`, `navigator.py`, `travel.py`, `field.py`, `mart.py`, new `pipeline/world/grid.py`, their tests. Starts at once.
- **K (knowledge and notes):** Tasks 24 to 29. `lookups.py`, `ask.py`, `recorder.py`, new `pipeline/run/recap.py`, new `pipeline/battle/matchup.py`, their tests. Starts at once. Task 26 waits for Task 1 (it deletes grind's dead recorder path). Task 29 waits for Tasks 4 and 5.
- **D (server and guide):** Tasks 30 to 32. The only writer of `mcp_server.py`, `guide.py`, `tests/test_mcp_tools.py`, `tests/test_guide.py`, `tests/test_slot_names.py` and `roms/seaglass-3.0-b9f4d332/hack_features.yaml`. Starts when G, P, W and K are done.
- Between Task 1 and Task 30 the `grind` tool wrapper in `mcp_server.py` still passes the old arguments. Unit tests use fakes there, so the suite stays green. No live use happens before Task 30.
- Task 33 runs last.

**Dev cheats:** none new. Every check in Task 33 is reached with `warp`, `set-flag`, `set-badges`, `set-party-mon`, `add-party-mon`, `give-item`, `set-money` and `heal-party` (checked against `pipeline/dev.py`). An area is spent on the test run by playing one encounter and running, not by a cheat. Run odds count the run attempts the actor itself pressed, so no RAM address needs discovery.

## Review Focus
Inputs no single task's main test covers, most likely first. Each has its test in the task named.
1. **A grind stop with the battle still open:** `battle_turn` must accept the next call as it does after any turn. Test in Task 1.
2. **Doubles:** compact switch-in rows (Task 10) and the dead-by-rules bench (Task 6) apply to `doubles.py` too. Tests in Tasks 6 and 10.
3. **A switch-in row that failed to build** (`{"slot", "error"}`): compacting keeps it as it is. Test in Task 10.
4. **A note written while no area is known** (inside a building with no area): `rom=True` writes to the town page as `user_answer` does. Test in Task 26.
5. **Two trainers whose parties match the foe party** (rematches share teams): `trainer_items` is shown only when every match carries the same items. Test in Task 8.
6. **A detour stop on a walk that already moved** (a replan after a bump): the stop only happens before the first press. Test in Task 17.

---

## Group G: grind and the rules engine

### Task 1: `grind` is cut down to a tool (D-175, audit r2 #5 to #8, r6 #2)

**Files:**
- Modify: `pipeline/exec/grind.py`, `pipeline/rom/doctor.py` (line 158, the grind live note)
- Test: `tests/test_grind.py`

**What stays in `grind.py`:** `exp_gen`, `exp_bonus`, `exp_estimate` (the engine imports them, `engine.py:743`), `one_shot` (tests in `test_preview.py` and `test_preview_sturdy.py` import it), `GrindMixin._species`, `_mon_key` (also `PcMixin`), `_move_name`, `_move_category`, `_move_slot`, `_status_hint`, `_is_trainer`, `_would_pass`, `MAX_TURNS`, `BATTLE_END`, `RESULT_KEYS`.

**What is deleted:** the candy methods 1 and 2 (`_candy_plan`, the `candies` and `exp_ceiling` import, `items_used`, `item_events`), methods 3 and 4 (`strongest`, `trainee`, `no_lead`, `_capped_stop`, `_nearest_pc`), `restore`, `swaps`, `set_share`, `share_read`, every `party_order` call, `switch_to`, `can_take`, `_run_away`, `_damaging_pp`, `_frac`, `LOW_HP`, `DANGER_HP`, `HEALTHY_HP`, the `slots`, `allow_status` and `keep_capped` arguments and the module docstring's method list. Target: `grind.py` at most 300 lines (754 now), `tests/test_grind.py` at most 350 lines (951 now). Keep `ITEMS` in `tests/test_grind.py` (`tests/test_nuzlocke_engine.py:1333` imports it).

**Interfaces:**
- `GrindMixin.grind(self, move: int | str, target_level: int | None = None, cap: int | None = None, max_battles: int = 20, check=None) -> dict`. The lead is the game's lead (the first party member that is not an Egg). `move` is that lead's move slot counted from 0 or its name (resolved with `_move_slot`). It fights only with that move. The Exp. Share is read, never set.
- Refusals with nothing pressed: `failed/bad_move` (not one of the lead's moves, or a status move), `failed/bad_max_battles`, the engine's `grind_party` and `grind_battles` refusals as today.
- Stops between battles: `done/target_reached` (the lead reached `target_level`, default and maximum the cap), `done/max_battles`, `interrupted/fainted_member`, `interrupted/status` (the lead cannot act, or a member gained a status during this call), `interrupted/no_pp` (the chosen move has 0 PP), `interrupted/party_unreadable`, any `find_encounter` stop other than `step_budget`.
- Stops inside a battle, with the battle open and nothing more pressed, each with key `preview` (the preview that caused it): `interrupted/danger` (`one_shot(pv, lead)`: a foe hit or crit can KO the lead, or a damage is unknown, and the hint names the move or moves), `interrupted/cap_limit` (`_would_pass` says the next KO takes a member over the cap: the lead, plus the whole party while the Exp. Share is on or unread), `interrupted/cap_unknown`, `interrupted/move_blocked` (the chosen move's row is `blocked` or `fails`), `interrupted/trainer_battle`, `interrupted/turn_limit`. Any other `battle_turn` result (a learn prompt, an evolution, a loss) is returned as it is.
- A battle counts in `battles` when its result is a `BATTLE_END` reason or when its `new_events` hold a `battle_end` with outcome won, also when the call ends on a learn prompt (r2 #8).
- Result keys: `battles`, `turns`, `target`, `cap`, `lead` {name, before, after, gained_exp, exp_per_battle, battles_to_target}, `exp_share` (as read), `grind_event` {type: grind_session, battles, target, cap, lead, levels_before, levels_after, stopped}. Gone: `members`, `items_used`, `item_events`, `switches`, `restored`, `capped`, `levels`.
- Callers: `Executor` (mixin), `mcp_server.grind` (Task 30 rewires it), `recorder.py:688` (`grind_event` stays, `item_events` for grind becomes dead and Task 26 deletes it).
- Breaks: most of `tests/test_grind.py` (rewrite it to the new behaviour), `tests/test_run_recorder.py::test_grind_candies_are_logged_as_the_item_used_of_a_direct_use_item` still passes (it fakes grind's result) until Task 26 deletes it.

- [ ] **Step 1: Failing tests** in `tests/test_grind.py`, on its existing fake executor:
```python
def test_grind_never_reorders_and_never_switches():
    r = ex.grind(move=0, max_battles=3)
    assert not any(c[0] == "party_order" for c in ex.calls)
    assert not any("switch" in a for a in ex.turn_actions)

def test_a_foe_hit_that_can_ko_the_lead_hands_back_the_open_battle():
    # turn 1 preview: the foe's Water Gun maxPct 80 on a lead at 68/92 (item 271)
    r = ex.grind(move=0)
    assert (r["status"], r["reason"]) == ("interrupted", "danger")
    assert "Water Gun" in r["hint"] and r["preview"]["theirs"]
    assert {"run": True} not in ex.turn_actions and ex.turn_actions == [{"advance": True}]

def test_unknown_damage_is_danger_not_low_hp():          # items 234, 251: Magnitude at full HP
    assert ex.grind(move=0)["reason"] == "danger"

def test_cap_pass_hands_back_without_running():
    assert ex.grind(move=0)["reason"] == "cap_limit" and {"run": True} not in ex.turn_actions

def test_only_the_chosen_move_is_used():
    ex.grind(move="Tackle")
    assert all(a == {"move": 1} for a in ex.turn_actions if "move" in a)

def test_a_won_battle_that_ends_on_a_learn_prompt_counts():   # item 251
    assert ex.grind(move=0)["battles"] == 1

def test_bad_move_presses_nothing():
    assert ex.grind(move="Growl")["reason"] == "bad_move" and ex.presses == []
```
Keep the existing `fainted_member`, `party_unreadable`, `trainer_battle`, `status` and `rule_blocked` tests, rewritten to the new signature.
- [ ] **Step 2:** `uv run pytest tests/test_grind.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement. Update `doctor.py:158` to say what the cut grind was checked on (unit tests only until Task 33).
- [ ] **Step 4:** `wc -l pipeline/exec/grind.py tests/test_grind.py` within the targets, then the full suite. Expected: PASS.
- [ ] **Step 5:** Commit: `refactor(grind): fight with the player's lead and move, hand back on any danger, no candies, switches or runs (D-175)`

---

### Task 2: A map with no wild table is never "unused" (audit r2 #9)

**Files:**
- Modify: `pipeline/nuzlocke/engine.py` (`_grind_unused`, line 1029)
- Test: `tests/test_nuzlocke_engine.py`

**Interfaces:**
- `_grind_unused(map_, method)` returns None when the area's extracted tables (`self.areas[area]["encounters"]`, or the per-map tables `area_info` reads) have no table for `method` on that map. A map in no area with no table is the same.
- Callers: `check("grind_battles")` and `check("find_encounter", purpose="grind")` (line 353 and the find_encounter branch). Both then pass, and `find_encounter` says `no_encounter_tiles` honestly.

- [ ] **Step 1: Failing test:** `eng.check("grind_battles", {}, st(map=[4, 0]))` on a town area with no `land` table → None. The same area with a land table and unused → `rule_blocked` as today (`test_grind_and_fish_cannot_slip_past_the_unused_area_gate` unchanged).
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(rules): a map with no wild table for the method is never refused as unused`

---

### Task 3: `take_item` on the dead, and `bury` names a held item (audit r5 #8, r2 #14)

**Files:**
- Modify: `pipeline/nuzlocke/engine.py` (`check`, lines 329 to 334), `pipeline/exec/pc.py` (`bury`)
- Test: `tests/test_nuzlocke_engine.py`, `tests/test_pc.py`

**Interfaces:**
- The fallen-Pokémon refusal applies to `give_item` only. `take_item` on a dead member passes.
- `bury`'s result gains `held_item: str` when the member holds one, and its hint says `"<name> holds <item>: it goes to the graveyard box with it unless you take_item first"`. Nothing is taken by the tool.
- Callers: `engine.check` serves every play tool, only `take_item` changes. `bury` is called by `mcp_server.bury`.

- [ ] **Step 1: Failing tests:** a dead member holding a Potion → `eng.check("take_item", {"slot": 1}, st)` is None, `eng.check("give_item", {"slot": 1, "item": "Potion"}, st)` still starts with `rule_blocked`. `bury` on a member holding a Potion → `r["held_item"] == "Potion"`.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(rules): take_item works on the fallen, bury names what it holds`

---

### Task 4: The exp a boss's whole team can give, before the battle (audit r6 #1.3, r3 #15 boss part)

**Files:**
- Modify: `pipeline/nuzlocke/engine.py` (new `boss_exp`, beside `exp_cap_note`)
- Test: `tests/test_nuzlocke_engine.py`

**Interfaces:**
- `RulesEngine.boss_exp(self, state, foes: list, double: bool) -> dict | None`. `foes`: objects with `species` and `level` (the boss team). For each living, not dead, party member at or under the cap: `{name, level, cap, exp_to_next, gain_up_to, passes_cap}`, where `gain_up_to` is the sum of `_exp_up_to(m, f, state, cap, bag)` over every foe (as if it took every KO: an upper bound, said in `note`). Every member gets a row, because any one can be sent in, the Exp. Share feeds all, and in a double battle both seats gain. `double` only changes the `note` wording. None without a cap. Read-only.
- Caller: Task 29's `boss_matchup` through the server (Task 30).

- [ ] **Step 1: Failing test:** cap 33, a member at Lv 32 with 100 exp to the next level, a boss team of two Lv 33 foes whose bound is 900 each → its row has `gain_up_to == 1800` and `passes_cap is True`. No cap → None.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(rules): boss_exp bounds the exp a boss's whole team gives each member`

---

## Group P: the battle preview and the battle actor

### Task 5: The turn order for every foe move, no assumed move (audit r3 #14, r6 #10)

**Files:**
- Modify: `pipeline/battle/preview.py` (`battle_preview`: `assumed`, the order loop at lines 943 to 1042, `switch_ins` line 1156)
- Test: `tests/test_preview.py`, `tests/test_preview_priority.py`

**Interfaces:**
- Every row of `mine` and `theirs` gains `goes_first`: 1, 0 or the chance, from the `first_chance` value already computed in the loop (`fc`).
- `assumed_moves` is removed from the output. `assumed()` stays inside the function only for `turn_order`, the flinch worst case and `priority_facts`. `order` gains `basis: {"you": move, "foe": move}`, the two moves it was computed for, and the docstring (Task 31) says `goes_first` per row is the order for each move.
- A switch-in row's `first` is removed: its `theirs` rows carry `goes_first`.
- Callers of `assumed_moves`: none in `pipeline/` (grep). Of `switch_ins[].first`: none (grep `"first"` in `actor.py`, `grind.py`, `recorder.py`).
- Breaks: `tests/test_preview.py` lines 209, 519, 1029, 1031, 1095, 1103, 1108, 1111, 1232 and `tests/test_preview_priority.py:118` read `assumed_moves`. Rewrite each to `order["basis"]`.

- [ ] **Step 1: Failing tests:** a foe with Quick Attack and Bite, slower than us → its Quick Attack row `goes_first == 1`, its Bite row `goes_first == 0`, and `"assumed_moves" not in p`. Turn 1 Fake Out (item 145) → Fake Out row `goes_first == 1`, turn 2 → the row has `fails` and `order["basis"]["foe"] != "Fake Out"`. Every `switch_ins` row's `theirs` rows have `goes_first` and the row has no `first`.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(preview): goes_first on every row, the order names its basis, no assumed move in the result`

---

### Task 6: Members dead by the rules are not switch-in candidates (D-188 fault 5)

**Files:**
- Modify: `pipeline/battle/actor.py` (`_bench`, line 430), `pipeline/battle/doubles.py` (`_field_bench`, line 81)
- Test: `tests/test_actor.py`, `tests/test_doubles_entry.py` (or the doubles test that builds `_field_bench`)

**Interfaces:**
- Both drop a member whose `led.key(m)` is in `led.dead` (`led = self.run_ledger()`, read as `_partner_slots` does). An unreadable ledger keeps today's list.
- Callers: `_preview_of`, `_doubles_preview_of`. The engine already refuses a switch to such a member, so this only removes rows that invite a refused order.

- [ ] **Step 1: Failing tests:** a party where slot 2 is dead in the ledger but at 30/40 HP → no `switch_ins` row with `slot == 2`, in singles and in doubles. A ledger that raises → the row is there.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(preview): a member dead by the rules gets no switch-in row`

---

### Task 7: Both sides' types, ability and item are shown (audit r3 #11, items 169, 170, 204, 232, 242, 244, 268, 302)

**Files:**
- Modify: `pipeline/battle/preview.py` (`battle_preview` output, `switch_ins` row, new `item_notes`), `pipeline/battle/preview_doubles.py` (the same block per position)
- Test: `tests/test_preview.py`, `tests/test_preview_doubles.py`

**Interfaces:**
- Output gains `facts: {"you": {types, ability, item}, "foe": {types, ability, item}}` from the battlers the preview already holds (`me`, `foe`). Doubles: `facts` per position. A switch-in row gains `facts` for the incoming member.
- `item_notes(facts) -> list[str]`: one line for a held healing berry from the item's extracted hold effect (for example "Sitrus Berry: heals when its holder falls to half HP or less"), and one for an ability that turns stat drops (`Contrary: stat drops raise its stats`, `Simple: stat changes doubled`) or changes its type when hit (`Color Change`). The ability lines come from a small table keyed by ability name in `mechanics.py`, because these are game mechanics, not hack facts. Output key `item_notes` when not empty.
- `field` gains `source` (the value `field_source(state.field)` already gives), so a terrain that is up every battle says where it was read (item 244).
- Callers of the output: the recorder stores the preview as it is (more keys only), `grind.one_shot` reads `theirs` only.

- [ ] **Step 1: Failing tests:** a foe Carvanha with Rough Skin holding an Oran Berry → `p["facts"]["foe"] == {"types": ["Water", "Dark"], "ability": "Rough Skin", "item": "Oran Berry"}` and an `item_notes` line names Oran Berry. A foe with Contrary → a line starts "Contrary". The switch-in row of a Volbeat has `facts["types"] == ["Bug"]`. `p["field"]["source"]` is set.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(preview): both sides' types, ability and held item, with notes on heal berries and stat-turning abilities`

---

### Task 8: The foe trainer's healing items (audit r3 #12, r6 #1, items 152, 231, 268)

**Files:**
- Modify: `pipeline/battle/actor.py` (`_preview_of`, a per-battle `_items_used` list filled from `battle_item` events, cleared at battle start), `pipeline/battle/preview.py` (new `trainer_items`)
- Test: `tests/test_actor.py`, `tests/test_preview.py`

**Interfaces:**
- `trainer_items(enemy_party, trainers: list[dict], used: list[str]) -> dict | None` in `preview.py`: the trainers in `extracted/trainers.json` whose party is the foe party (species and level per slot, read from RAM `enemy_party`). One match, or several with the same `items`: `{"trainer": "Class Name", "items": [...] minus one per item in used}`. Several matches with different items: `{"items_unknown": ["Name A", "Name B"]}`. No match: None. The trainer is matched by the party because RAM holds no trainer id (checked: no such symbol in the profile).
- `_preview_of` adds the result as `trainer_items` in trainer battles only. `_items_used` gets the `item` of each `battle_item` event the actor emits whose user is not ours (round 2 Task 23 emits them).
- Callers: the actor already loads extracted data for the bench, reuse its loader.

- [ ] **Step 1: Failing tests:** an enemy party of Spinda Lv 27 and Slaking Lv 29 that matches one trainer with `items: ["Hyper Potion", "Hyper Potion"]`, after one "LEADER NORMAN used Hyper Potion!" event → `{"trainer": "Leader Norman", "items": ["Hyper Potion"]}`. Two matching trainers with different items → `items_unknown`. A wild battle → no `trainer_items` key.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(preview): the foe trainer's healing items, minus the ones it used`

---

### Task 9: Truant's phase is tracked (audit r3 #18)

**Files:**
- Modify: `pipeline/battle/mechanics.py` (`act_chance`, line 533)
- Test: `tests/test_mechanics.py`

**Interfaces:**
- `act_chance(mon, rules, mv, cond=None, side=None)`: with Truant, when `cond.last_move[side]` shows it used a move on the previous turn, `p = 0` and the reason is "Truant: loafs this turn". When its last turn was a loaf ("is loafing around" in the tracker's lines, or no move last turn after one before), `p` stays and the reason is "Truant: acts this turn, loafs next". Unknown only with no tracked turn (a switch-in with no log). Callers pass `cond` and `side` (grep `act_chance(`: `preview.py` three places).

- [ ] **Step 1: Failing tests:** Slaking that used Slack Off last turn → `act["foe"]["p"] == 0`. One that loafed last turn → `p > 0` and the reason says it loafs next. No tracker → "phase unknown" as today.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(preview): Truant's loafing turn is known from the last turn`

---

### Task 10: Compact switch-in rows in turn results (audit r3 #17, r4 #11, r6 #12, items 263, 282, 292)

**Files:**
- Modify: `pipeline/battle/preview.py` (new `PREDICTION_KEYS`, `compact_switch_ins`), `pipeline/battle/actor.py` (`_turn_summary`, line 408), `pipeline/battle/doubles.py` (its turn summary, line 669)
- Test: `tests/test_preview.py`, `tests/test_actor.py`

**Interfaces:**
- `PREDICTION_KEYS = ("move", "minPct", "maxPct", "critMaxPct", "ko", "could_be_up_to", "crit_could_be_up_to", "bound", "damage", "grows_to", "x2_if_you_move_first", "fullPct", "fullPct_x2_if_you_move_first", "goes_first", "no_effect", "blocked", "fails")`: every key the log's prediction and `check_log.py:81-90` read, plus what the player needs to judge a switch.
- `compact_switch_ins(rows: list[dict]) -> list[dict]`: each row keeps `slot`, `name`, `hp`, `entry`, `facts`, `warning`, and `theirs` rows reduced to `PREDICTION_KEYS`. A row with `error` is kept whole.
- `_turn_summary` and the doubles turn summary return `switch_ins` compacted and add `switch_ins_full: "battle_preview"` (one pointer string). `battle_preview()` itself is unchanged.
- The recorder reads `switch_ins[].name` and `theirs[].move` and the bound keys (`recorder.py:775-805`): all kept, so predictions are unchanged.
- **Target:** on a fixture with five bench members whose foe knows four damaging moves with secondary effects, `len(json.dumps(compact_switch_ins(rows))) <= 0.35 * len(json.dumps(rows))`, and the whole turn summary at most 60% of the full preview. The test prints both sizes, and the report states them.

- [ ] **Step 1: Failing tests:** `test_turn_summary_switch_ins_are_compact` (the two ratios above). `test_compact_rows_keep_the_prediction`: the recorder's `_shot_data` over a compact preview gives the same `prediction` row values as over the full one, for a foe hit on a member that switched in. An error row is unchanged. The same compaction in a doubles turn summary.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `perf(battle): turn results carry compact switch-in rows, battle_preview keeps the full ones`

---

### Task 11: Multi-hit KO odds weighted by the hit count (audit r3 #10, items 147, 150, 172, 183)

**Files:**
- Modify: `pipeline/calc/calc.mjs` (the rolled-hit branch, lines 181 to 217)
- Test: `tests/test_calc.py` (or the test that drives `calc.mjs`)

**Interfaces:**
- For a rolled hit count, run the calc for each count and weight the KO chance by the game's odds: 2 and 3 hits 35% each, 4 and 5 hits 15% each. Skill Link: 5 only. Loaded Dice: 4 and 5, half each. `maxPct`, `critMaxPct` stay at the most hits (warnings stay on the safe side). `koChance.text` becomes, for example, "OHKO on 4 or 5 hits (30%)", and `koChance.chance` the weighted value. The preview's `ko_text` passes the text through unchanged.

- [ ] **Step 1: Failing tests:** Arm Thrust whose 3 hits do not KO and 4 do → `koChance.chance == 0.3` and the text names "4 or 5 hits". With Skill Link and a 5-hit KO → chance 1. `maxPct` equals today's value.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(calc): a rolled hit count weights the KO chance by the game's hit odds`

---

### Task 12: How many rolls of 16 KO (audit r3 #20, items 203, 230)

**Files:**
- Modify: `pipeline/calc/calc.mjs` (return the 16 rolls of the most-hits result as `rolls`), `pipeline/battle/preview.py` (`one_row`)
- Test: `tests/test_preview.py`

**Interfaces:**
- A row whose `ko` is a chance (not "guaranteed", not empty) gains `kills_on_rolls: "n of 16"`, n the rolls at or above the target's current HP. Single-hit moves only (multi-hit has Task 11's text).

- [ ] **Step 1: Failing test:** rolls `[28] * 15 + [36]` against 30 HP → `kills_on_rolls == "1 of 16"` (item 230). A guaranteed OHKO row has no key.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(preview): a KO chance says how many of the 16 rolls KO`

---

### Task 13: Secondary effects have names, and Contrary or Simple turns them (audit r3 #23)

**Files:**
- Modify: `pipeline/battle/mechanics.py` (`MOVE_EFFECT_NAMES` line 21, `secondary_summary` near line 753)
- Test: `tests/test_mechanics.py`

**Interfaces:**
- `MOVE_EFFECT_NAMES` gains the stat-change MOVE_EFFECT ids of the engine version the existing entries come from, named "Attack -1", "Speed -1" and so on. Unknown ids still print as "effect N".
- `secondary_summary` appends "(Contrary: raises it)" or "(Simple: doubled)" when the target's ability is one of them.

- [ ] **Step 1: Failing tests:** Rock Smash's Defense drop prints "Defense -1", not "effect 24". Against a Contrary target the line has "Contrary: raises it".
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(preview): stat-change effects by name, and what Contrary or Simple does to them`

---

### Task 14: Counter's bound is tied to our own hit (audit r3 #24)

**Files:**
- Modify: `pipeline/battle/preview.py` (the order loop, our rows)
- Test: `tests/test_preview.py`

**Interfaces:**
- On our physical rows against a foe that knows a move with `EFFECT_COUNTER` (special rows and `EFFECT_MIRROR_COAT`, `EFFECT_METAL_BURST` for both), add `countered: {"move": name, "maxPct": x}`: 2 times (1.5 for Metal Burst) our row's max damage in HP, capped at the foe's current HP, as a percent of our max HP, rounded up.

- [ ] **Step 1: Failing test:** our Rock Smash max 38 HP on a foe at 50 HP with Counter, our max HP 90 → `countered == {"move": "Counter", "maxPct": 84.5}` (76 of 90, item 268). A special move → no key.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(preview): our rows show what a foe's Counter or Mirror Coat would return`

---

### Task 15: Run odds in wild battles (audit r3 #19, item 281)

**Files:**
- Modify: `pipeline/battle/mechanics.py` (new `run_odds`), `pipeline/battle/actor.py` (`_run_tries` counted per battle from its own `run` actions, passed to the preview), `pipeline/battle/preview.py` (output key `run`)
- Test: `tests/test_mechanics.py`, `tests/test_preview.py`

**Interfaces:**
- `run_odds(me, foe, tries: int, rules: dict) -> dict`: `{"chance", "tries", "next_chance"}` by the engine's escape formula (odds = our Speed x 128 / foe Speed + 30 x tries, mod 256, sure when ours is not lower), plus `blocked` (Shadow Tag, Arena Trap on a grounded target, Mean Look or a trap in `cond`) and `sure` (Run Away, Smoke Ball). The formula is the engine's, cited in a comment.
- The preview adds `run` in wild battles only.

- [ ] **Step 1: Failing tests:** our Speed 40, foe 80, tries 0 → `chance == 64 / 256`, tries 1 → `(64 + 30) / 256`. Our Speed 90 → 1.0. Foe with Arena Trap, we are grounded → `blocked`. A trainer battle → no `run`.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(preview): run odds in wild battles, with what blocks or ensures escape`

---

## Group W: walking and the field tools

### Task 16: Two-trainer tiles with `fight_trainers=True` (D-179, audit r1 #13, items 109, 148, 278, 289)

**Files:**
- Modify: `pipeline/exec/navigator.py` (delete `TWO_TRAINER_BATTLES_SUPPORTED`, `double_walls`), `pipeline/exec/executor.py` (`walk_to`, lines 644 to 720), `pipeline/exec/travel.py` (`_routes` line 533, `travel_to` line 485), `pipeline/exec/field.py` (line 280 and 304)
- Test: `tests/test_trainer_sight.py`, `tests/test_travel.py`, `tests/test_field.py`

**Interfaces:**
- `double_walls(watchers, fight: bool) -> set`: with `fight=False` the tiles two unbeaten trainers see (and a double trainer's tiles while `DOUBLE_BATTLES_SUPPORTED` is False) stay walls. With `fight=True` it returns only the double-trainer tiles that the doubles code cannot play (none today). The `TWO_TRAINER_BATTLES_SUPPORTED` switch is deleted.
- `walk_to` with `fight_trainers=False`, when the only way crosses such a tile: `interrupted/trainer_ahead`, `double: true`, `two_trainers: true`, `trainers: [both]` and a hint naming both and saying "call again with fight_trainers=True to start one double battle against both". With `fight_trainers=True` it walks in.
- `_routes` and `heal_at_center` keep `two_trainers` as a mark, not a wall.
- Callers of `double_walls`: `executor.walk_to`, `travel._routes`. Of `two_trainers`: `field.heal_at_center`, `mart._reach_clerk`, `pc._reach_pc`, `travel.travel_to` (read only, unchanged).
- Breaks: `tests/test_trainer_sight.py::test_a_tile_two_trainers_see_is_a_wall` (rewrite: wall only without `fight_trainers`), line 156 (`ask_user` in the hint becomes `fight_trainers=True`), `tests/test_travel.py:504-509`.

- [ ] **Step 1: Failing tests:** the two-trainer corridor fixture with `fight_trainers=True` → `done` and the press onto the shared tile happens. With False → the stop above, nothing pressed onto the tile, `r["trainers"]` has two entries.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(walk): a tile two trainers see is crossed with fight_trainers, else the stop names both (D-179)`

---

### Task 17: `fight_trainers` reaches the planner, and a detour is shown before it is walked (audit r1 #14, r6 #9, items 197, 290)

**Files:**
- Modify: `pipeline/exec/executor.py` (`walk_to`), `pipeline/exec/travel.py` (`travel_to`, `_walk` passes the new argument)
- Test: `tests/test_trainer_sight.py`, `tests/test_travel.py`

**Interfaces:**
- `walk_to(..., fight_trainers=False, detour_limit: float | None = 1.5)`. With `fight_trainers=True` the planner gets `sight=frozenset()` (the short way, fighting who sees it).
- With `fight_trainers=False`, at the first plan only (`steps == 0`): plan once more with `sight=frozenset()`. When the trainer-free path is longer, the result gains `trainers.detour_steps` (the difference) and `trainers.short_way: [trainer names]`. When `detour_limit` is not None and the trainer-free path is more than `detour_limit` times the short one: `interrupted/trainer_ahead` before any press, with `detour_steps`, `short_way` and a hint naming the two calls (`fight_trainers=True` for the short way, `detour_limit=None` to walk around). A replan after a press never stops for this.
- `travel_to(..., detour_limit=1.5)` passes it to each leg and sums `detour_steps` in `trainers`.
- The default 1.5 is the audit's number and an argument, so the choice stays the player's.
- While editing the two-trainer and double-trainer hint (line 712), drop "not checked on Seaglass" from it: the hint cites the engine version only.

- [ ] **Step 1: Failing tests:** a trainer whose sight covers the 6-step corridor and a 14-step way around → `fight_trainers=False` stops before any press with `detour_steps == 8`. With `detour_limit=None` → `done` around, `r["trainers"]["detour_steps"] == 8`. With `fight_trainers=True` → the 6-step way. A walk that bumps after 2 steps and replans into a long detour does not stop for it (Review Focus 6).
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(walk): fight_trainers takes the short way, a long detour stops before the first step`

---

### Task 18: `heal_at_center` takes a town and lists the Centers (audit r6 #8, items 176, 218, 228)

**Files:**
- Modify: `pipeline/exec/field.py` (`heal_at_center`, lines 243 to 310)
- Test: `tests/test_field.py`

**Interfaces:**
- `heal_at_center(self, fight_trainers=False, confirm=True, town: str | None = None) -> dict`. `town` names a town or a Center as `travel_to` targets do (matched against `centers[...]["town"]`). Unknown → `failed/bad_target` with the list, nothing pressed.
- Every result that travelled or could travel gains `centers: [{town, map, steps, trainers_on_path (names), two_trainers?}]`, every reachable Center from `_routes`, by steps, at most 6. Without `town` the pick is today's (no trainer first, then steps), and `center.why` says so.
- Callers: `mcp_server.heal_at_center` (Task 30 adds the argument).

- [ ] **Step 1: Failing tests:** two Centers, Lavaridge 20 steps with a trainer on the way, Fallarbor 300 steps without → today's pick is Fallarbor and `centers` lists both. `town="Lavaridge Town"` goes to Lavaridge (with `fight_trainers=True`). `town="Nowhere"` → `bad_target`, no press.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(heal): heal_at_center takes a town and lists the Centers it could go to`

---

### Task 19: `buy` goes to a shop that sells the item (audit r6 #7, r2 #10, items 237, 262)

**Files:**
- Modify: `pipeline/exec/mart.py` (`_reach_clerk`, `buy`)
- Test: `tests/test_mart.py`

**Interfaces:**
- `buy(self, item, qty=1, town: str | None = None)`. Outside a mart, the target is the nearest mart map (by `_routes`) that has a clerk whose shop event lists the item (`_clerks(key, iid)` per candidate), or the one in `town`. None sells it anywhere reachable → `failed/not_sold_here` before any travel.
- Every `not_sold_here` gains `sold_at: [{map, map_name, town}]` from the shop events (at most 5, nearest first). The regex part of r6 #7 and the B on failure were done in round 2 Task 11.
- Callers: `mcp_server.buy` (Task 30). `sell` keeps the nearest mart.

- [ ] **Step 1: Failing tests:** in Lavaridge with the Herb Shop nearer than the Mart, `buy("Super Potion")` travels to the Mart map. `buy("Full Heal")` where only a far mart sells it → travels there. Called inside a mart that does not sell it → `not_sold_here` with `sold_at`.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(mart): buy walks to a shop that sells the item and says where else it is sold`

---

### Task 20: A trainer_ahead stop shows the trainer's items (audit r6 #1, the `_trainer_info` part)

**Files:**
- Modify: `pipeline/exec/executor.py` (`_trainer_info`, line 463)
- Test: `tests/test_trainer_sight.py`

**Interfaces:**
- `_trainer_info(tid)` adds `items` (the trainer's bag from `trainers.json`, when any) and writes held items in `team` as `"Species Lv (Item)"`. Every caller (`_watchers`, the hints of `walk_to`, `travel_to`, `heal_at_center`) passes the dict through.

- [ ] **Step 1: Failing test:** a watcher whose trainer has `items: ["Hyper Potion"]` and a Sitrus Berry on its Vigoroth → the stop's `trainers.on_path[0]["items"] == ["Hyper Potion"]` and `"Vigoroth Lv23 (Sitrus Berry)"` in its team.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(walk): a trainer in the way shows its held items and bag`

---

### Task 21: A one-tile `step` (audit r1 #17, items 195, 224, 298)

**Files:**
- Modify: `pipeline/exec/executor.py` (new `step`)
- Test: `tests/test_executor.py`

**Interfaces:**
- `Executor.step(self, direction: str, count: int = 1) -> dict`. No planning. For each tile: press the direction with `_press`, retry once when the press only turned the player (facing changed, position not), then run the same `after_press` checks `walk_to` uses (battle, dialogue, map change, egg). Result: `done/stepped` with `steps` (tiles moved) and `presses`, or the stop `walk_to` would give, or `failed/blocked` with the tile that did not move. `count` is 1 to 20, else `bad_count` with nothing pressed.
- Measure: on the `Sim` fixture, facing left, `step("right", 3)` → `steps == 3`, `presses == 4`, position x + 3.

- [ ] **Step 1: Failing tests:** the measure above. A wall after one tile → `failed/blocked`, `steps == 1`. A wild battle on tile 2 → `interrupted/battle`, `steps == 2`.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(walk): step moves exactly count tiles, a turn is not a step`

---

### Task 22: The room's objects with their kind (audit r6 #11, r1 #20 fallback, items 161, 165, 190, 226)

**Files:**
- Modify: `pipeline/exec/executor.py` (new `room_objects`)
- Test: `tests/test_executor.py`

**Interfaces:**
- `Executor.room_objects(self, s: GameState) -> list[dict]`: every template of `world.map.objects` not hidden by its set flag, joined with the live objects by `local_id`. Row: `{id, at: [x, y], live: bool, kind}` plus, by kind, `trainer` (name from `_trainer_info`), `beaten`, `sight`, `facing` (trainers), `item` (item balls, from `script_events.json` by map and object id), `species` (gift or static). `kind` is `trainer`, `item`, `gift`, `static`, `sign` or `npc`, from the template's trainer type and `script_events.json`, never from graphics. A live object with no template is listed as `npc` with `live: true`. Followers are left out.
- **Target:** on the shipyard fixture (four templates, one live), all four rows are present, and each row's JSON is at most 160 characters.
- Caller: `mcp_server.get_state(detail=True)` replaces its plain `objects` list with these rows (Task 30).

- [ ] **Step 1: Failing tests:** the target above. A beaten trainer has `beaten: true`. A template hidden by its set flag is not listed.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(state): room objects from the map's templates, with kind, trainer and item`

---

### Task 23: A text grid of the room (audit r6 #11, item 296)

**Files:**
- Create: `pipeline/world/grid.py`
- Modify: `pipeline/exec/executor.py` (new `room_grid`)
- Test: `tests/test_grid.py`

**Interfaces:**
- `text_grid(world, at: tuple[int, int], objects: list[dict], sight: set, half_w: int = 7, half_h: int = 5) -> list[str]`: one string per row, 15 x 11 cells around `at`. Cells: `@` player, `#` not walkable, `.` floor, `"` tall grass, `~` water, `v ^ < >` ledges by jump direction, `D` warp, `T` unbeaten trainer, `t` beaten trainer, `i` item ball, `o` other object, `!` a tile an unbeaten trainer sees, ` ` off the map. Walkability from the same collision and behaviour reads `plan_path` uses.
- `Executor.room_grid(self, s) -> dict`: `{"origin": [x0, y0], "rows": [...], "legend": "..."}` built from `room_objects` (Task 22) and `_watchers`.
- **Target:** the result's JSON is at most 700 characters.

- [ ] **Step 1: Failing tests:** a 5 x 5 fixture with a wall column, a ledge south, grass, one trainer and its sight → the expected rows exactly. The target on a full 15 x 11 window.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(state): a text grid of the room around the player`

---

## Group K: knowledge, notes and recap

### Task 24: The boss view keeps what the ROM data has (audit r6 #1.1, #18, items 146, 152, 231, 268)

**Files:**
- Modify: `pipeline/nuzlocke/lookups.py` (`_boss_view`, line 460, new `ability_one_of`)
- Test: `tests/test_lookups.py` (where `boss_info` is tested)

**Interfaces:**
- `_boss_view` adds `items` (the trainer's bag, from `trainers.json` by `b["trainer"]`), per team member `ivs`, and for a null ability `ability_one_of: [names]` (the species' abilities from `species.json`) in place of `ability: null`. It adds `at: {map, map_name, x, y}` from the `trainer_battle` event in `script_events.json` whose `trainer` is the boss's.
- `ability_one_of(ex, species_id) -> list[str]` in `lookups.py`.
- Callers: `boss_info`, `next_boss`. Both pass the dict through.

- [ ] **Step 1: Failing test:** a boss whose trainer has `items: ["Hyper Potion", "Hyper Potion"]` and a Spinda with ability null → `v["items"]` is that list, the Spinda row has `ability_one_of == ["Own Tempo", "Tangled Feet", "Contrary"]` and no `ability`, and `v["at"]["x"]` is the event's x.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(lookups): boss_info shows the trainer's items, IVs, possible abilities and its tile`

---

### Task 25: `area_info` lists the area's trainers and whether they are beaten (audit r6 #16, item 222)

**Files:**
- Modify: `pipeline/nuzlocke/lookups.py` (`area_info`)
- Test: `tests/test_lookups.py`

**Interfaces:**
- `area_info` adds `trainers: [{name, map, at: [x, y], double, team: ["Species Lv"], beaten}]` from the `trainer_battle` events on the area's maps joined with `trainers.json`. `beaten` is `state.flag(TRAINER_FLAGS_START + id)` when the state's flags are read (the constant `navigator.py:30` already holds, imported, round 5 moves it to the profile), else absent.

- [ ] **Step 1: Failing test:** an area with two trainers, the state's flag set for one → that one `beaten: true`, the other `false`. Without a state → no `beaten` key.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(lookups): area_info lists the area's trainers and which are beaten`

---

### Task 26: `narrate` keeps notes, and a note can go to the ROM's wiki (D-176, audit r5 #10, r6 #3, r1 #22)

**Files:**
- Modify: `pipeline/run/recorder.py` (`narrate`, line 619, and the dead `("item_events", ("grind",))` entry at line 688 with its comment), `pipeline/run/ask.py` (factor the line writer out of `user_answer`)
- Test: `tests/test_run_recorder.py`, `tests/test_ask.py`

**Interfaces:**
- `Recorder.narrate(self, text: str, mood: str | None = None, kind: str = "story", topic: str | None = None, rom: bool = False) -> dict`. `kind` is `story` or `note`. A note is at most 400 characters. `topic` is a short key (`[a-z0-9-]`, at most 40 characters). The event stays `narration`. It carries `kind: "note"` and `topic` only for notes, so old logs read as story. Refusals with nothing written: `bad_kind`, `bad_text`, `bad_topic`, and `rom=True` with `kind="story"`.
- Where notes live: the run's `events.jsonl` (append-only, written under the existing file lock), so a restarted server and a fresh player agent read them back (Task 27). No new file.
- `rom=True` also appends `- <date> <run_id>/<eid> [<topic>]: <text>` to the current area's page `roms/<rom-id>/wiki/wiki/areas/<area>.md` through `ask.append_wiki_line(rec, ev, text, key) -> str` (the page and dedupe logic `user_answer` uses today, factored out). Result gains `wiki: <path>`.
- `user_answer` calls `append_wiki_line` and its result is unchanged.
- Delete `tests/test_run_recorder.py::test_grind_candies_are_logged_as_the_item_used_of_a_direct_use_item` with the recorder entry (grind has no candies after Task 1).

- [ ] **Step 1: Failing tests:** `narrate("Winona: stop Dragon Dance first", kind="note", topic="winona-plan")` → the event's data has `kind == "note"` and `topic`. `rom=True` in Route 119 → a line with `[winona-plan]` on `areas/route-119.md`, and a second identical call adds no second line. A 401-character note → `bad_text`. `user_answer` still writes its line (the existing `tests/test_ask.py` tests unchanged). A note inside a building with no area → the town page (Review Focus 4).
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(log): narrate keeps topic notes in the run log and, on request, on the ROM's wiki page (D-176)`

---

### Task 27: `recap`: the run so far for a fresh player (D-176, audit r5 #10, items 196, 292)

**Files:**
- Create: `pipeline/run/recap.py`
- Test: `tests/test_recap.py`

**Interfaces:**
- `recap(run_dir: Path, ex: Extracted, ledger: RunLedger, narrations: int = 5) -> dict`. Read-only. It reads `state.json`, `events.jsonl` (`EventLog.since(None)`) and the ledger. Keys:
  - `as_of`: the last event id. `where`: area name, map, position, mode (from `state.json`).
  - `party`: `[{slot, name, species, level, hp}]` and `pc`: box counts and the graveyard count (from `state.json`).
  - `badges`, `level_cap`, `next_boss` (name and id from `lookups.next_boss`).
  - `dead`: one line each from the `death` events, `"<name> (<species> Lv n): <attacker>'s <move>, <trainer or wild> at <area>"`.
  - `areas_used`: area names. `families_caught`: count.
  - `trainers_beaten`: count, and the names the log holds (names come with round 4).
  - `open_questions`: `user_help` events with no `user_answer`: `[{qid, kind, question}]`.
  - `notes`: the newest note per topic, newest topic first, at most 20 topics. `loose_notes`: the last 10 notes without a topic.
  - `narrations`: the last `narrations` story narrations, each cut at 300 characters with `cut: true` (the full text stays in the log).
- **Size bound:** on a fixture log with 30 deaths, 40 used areas, 60 notes over 25 topics, 100 story narrations and 10 open questions, `len(json.dumps(recap(...))) <= 10_000`.
- Caller: the `recap` tool (Task 30).

- [ ] **Step 1: Failing tests:** two notes on topic `winona-plan` → only the newer is in `notes`. An answered question is not in `open_questions`. A death event gives the line above. The size bound. A log with no `state.json` yet → `party` and `where` are null, the rest is filled.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(run): recap reads the run so far back from the log, the ledger and state.json`

---

### Task 28: The ROM wiki is read back (audit r5 #9b, r6 #3, item 149)

**Files:**
- Modify: `pipeline/nuzlocke/lookups.py` (`area_info`, `_boss_view`, new `wiki_lines`)
- Test: `tests/test_lookups.py`

**Interfaces:**
- `wiki_lines(ex, area_id: str) -> list[str]`: the `- ` lines of `<ex.dir>/../wiki/wiki/areas/<area_id>.md`, without the leading `- `, [] when absent.
- `area_info` adds `notes` (those lines, when any). `boss_info` adds `notes`: the lines of its maps' area pages that name the boss by name or id (case-insensitive).

- [ ] **Step 1: Failing tests:** a page with two lines → `area_info(...)["notes"]` has both. A page line naming "Norman" → `boss_info("Norman")["notes"]` has it, a line naming nobody does not. No page → no key.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(lookups): area_info and boss_info return the ROM wiki's lines for the area`

---

### Task 29: The numbers against a boss before the battle (audit r3 #16, r6 #1.2, items 134, 300, 306)

Waits for Tasks 4 and 5.

**Files:**
- Create: `pipeline/battle/matchup.py`
- Test: `tests/test_matchup.py`

**Interfaces:**
- `boss_matchup(boss: dict, party: list, tables, calc, rules: dict) -> list[dict]`. `boss` is `_boss_view`'s dict (Task 24). Each foe becomes a `BattleMon` from the ROM tables: base stats, its IVs, EVs 0, level, moves, held item. A null ability is each of `ability_one_of` in turn, and every number is the worst over them (the foe's highest, ours the lowest). For each foe and each living party member not dead by the rules, `battle_preview` runs on a built state with no weather, no conditions and turn 1. Row: `{foe, level, item, ability or ability_one_of, vs: [{name, foe_best: {move, maxPct, critMaxPct, ko, goes_first}, my_best: {move, maxPct, ko}, faster: "you"|"foe"|"tie"}]}`. Numbers only, no "who should lead".
- The exp block is the engine's `boss_exp` (Task 4), joined by the server (Task 30).
- **Target:** for a three-foe boss and a party of six, the result's JSON is at most 6,000 characters.

- [ ] **Step 1: Failing tests:** a fake calc and tables: Brawly's Makuhita against a Lv 15 Wingull → `vs[0]["foe_best"]["move"]` is the move with the highest `maxPct`, and `faster` follows the speeds. A Spinda with `ability_one_of` including Contrary → the worst numbers over its abilities. The size target.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(battle): boss_matchup gives each boss foe's best hit against each member and back, before the battle`

---

## Group D: the server, the docstrings and the guide

### Task 30: Wire the new code into the tools

**Files:**
- Modify: `pipeline/mcp_server.py`
- Test: `tests/test_mcp_tools.py`, `tests/test_slot_names.py`

**Interfaces (tool signatures after this task):**
- `grind(move: int | str, target_level: int | None = None, max_battles: int = 20, reason=None)`. `slots`, `allow_status`, `keep_capped` are gone. `move` as a name or slot counted from 0 goes to `GrindMixin.grind` (Task 1).
- `walk_to(..., detour_limit: float | None = 1.5)`, `travel_to(..., detour_limit: float | None = 1.5)` (Task 17).
- `heal_at_center(fight_trainers=False, confirm=False, town: str | None = None, reason=None)` (Task 18). `buy(item, qty=1, town: str | None = None, reason=None)` (Task 19).
- New `[act]` tool `step(direction: str, count: int = 1, reason=None)`, recorded through `_play` (Task 21).
- `get_state(detail: bool | str = False)`: `True` gives the object rows of Task 22 in place of the raw `objects`. `"grid"` gives the summary plus `grid` (Task 23).
- `narrate(text, mood=None, kind="story", topic=None, rom=False)` (Task 26).
- New `[look]` tool `recap(narrations: int = 5)`: `recap.recap(run.dir, ex, ledger, narrations)`, `{"error": "no active run"}` without a run (Task 27).
- `boss_info(name_or_id, vs_party: bool = False)`: with `vs_party` and a reachable emulator, adds `matchup` (`boss_matchup` over the live party with the actor's tables and calc) and `exp` (`engine.boss_exp`). Without the emulator, `matchup: {"error": ...}` and the plain view (Tasks 24, 29, 4).
- Breaks: `tests/test_slot_names.py` lines 112, 146, 204 to 212, 241 (`grind(slots=...)`: replace with a `grind(move=...)` case or delete), `tests/test_mcp_tools.py::test_grind_refuses_when_caps_on_but_cap_unknown` (new signature), `test_tools_registered` (add `step`, `recap`).

- [ ] **Step 1: Failing tests:** `test_tools_registered` lists `step` and `recap`. `recap()` on a tmp run with a note returns it. `grind(move="Tackle")` reaches the fake executor with `move="Tackle"`. `boss_info("x", vs_party=True)` without a bridge returns the view and `matchup.error`. `get_state(detail="grid")` on the fake state has `grid.rows`. Every new result serialises (`test_every_tool_result_serialises_without_a_bridge`).
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(tools): step and recap tools, notes, town choices, detour limit, boss matchup and room grid wired`

---

### Task 31: Docstrings shrink, details move to `help` topics, no hack wording (audit r6 #12, #19, items 263, 292)

**Files:**
- Modify: `pipeline/mcp_server.py` (every tool docstring), `pipeline/guide.py` (`TOPICS`)
- Test: `tests/test_guide.py`

**Interfaces:**
- Each docstring keeps its group tag, what the tool does, its arguments and its main results, and ends with `Details: help("<topic>")`. The lists of failure reasons and row keys move to new `TOPICS` entries with a `details: {tool: text}` map: `walking` (walk_to, travel_to, step, find_encounter, fish, heal_at_center), `battle` (battle_preview row keys, battle_turn forms and stops, catch, learn_move, answer_prompt), `field` (party, item, PC, mart, naming tools), `grind`, `notes` (narrate, recap, ask_user, user_answer). `help(topic)` returns them as today.
- The docstring sentences each code task reported (Tasks 1 to 29) are written here: the new keys `goes_first`, `order.basis`, `facts`, `item_notes`, `trainer_items`, `kills_on_rolls`, `countered`, `run`, `switch_ins_full`, `detour_steps`, `centers`, `sold_at`, `held_item`, the `danger` and `cap_limit` hand-backs, `assumed_moves` gone.
- No docstring names a hack, a hack's place or a hack's NPC: remove "(not checked on Seaglass)" (walk_to), "(Seaglass)" (use_item), "Seaglass has several shop variants" (buy), "the Mossdeep Space Center battle with Steven" (choose_party), "Seaglass: R" (set_running), "(Seaglass: a save-block flag)" (running). The walk hint at `executor.py:712` says "not checked on Seaglass" too. It belongs to group W, so Task 17 drops those words while it edits that part of `walk_to`.
- **Targets:** the sum of all tool docstrings at most 25,000 characters (64,459 now), each at most 1,500 except `battle_turn` and `battle_preview` at most 3,000. Measured by a test with `ast`, as this plan's author measured.
- Breaks: `tests/test_guide.py::test_new_refusals_documented` (line 53): it looks for reasons in docstrings, so it reads the docstring plus the `details` of the tool's topic.

- [ ] **Step 1: Failing tests:** `test_docstrings_fit_the_budget` (the targets). `test_no_hack_names_in_docstrings`: no docstring contains "Seaglass", "Mossdeep" or "Steven" (the cases found). `test_every_docstring_points_to_a_topic`. `test_new_refusals_documented` passes over docstring plus details.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `docs(tools): short docstrings, details in help topics, no hack names in tool text`

---

### Task 32: The guide gives a fresh player what it needs (audit r6 #19, #20, r5 #9a and c, D-188 fault 9)

**Files:**
- Modify: `pipeline/guide.py` (`GROUPS`, `HABITS`, `TOPICS["new_game"]`, `rules_briefing`, `help_info`), `roms/seaglass-3.0-b9f4d332/hack_features.yaml` (new `guide_notes`, and `tms_reusable: false` with its source, item 233)
- Test: `tests/test_guide.py`

**Interfaces:**
- `help_info(topic, rom_notes: dict | None = None)`: the topic plus `rom_notes` (the active ROM's `hack_features.yaml` `guide_notes[topic]`, read by the `help` tool). `observed_on_seaglass` moves out of `TOPICS["new_game"]` into `guide_notes.new_game`.
- `GROUPS` gains `step`, `recap` and the new grind line. `HABITS` loses the three grind lines (lines 88 to 91), and the two-trainer clause of line 77. It gains:
  1. Start or resume a stretch with `recap`, then `get_state` and `look`. Trust the screen, not a note.
  2. Before you stop, leave notes with `narrate(kind="note", topic=...)`. A lesson true for every run of this ROM gets `rom=True`.
  3. Every answer to a question, from the user or the controller, is recorded with `user_answer`. A battle ruling is asked as `kind="rules"`.
  4. Before a double battle or a boss, `boss_info(name, vs_party=True)`: in a double battle every Pokémon sent out gains exp, and bosses carry healing items.
  5. `step` moves exactly one tile per count. With `press_buttons`, the first tap in a new direction only turns.
  6. `find_encounter` without `purpose` is the only way into an unused area's encounter. `purpose="grind"` and `grind` battle only on used areas.
  7. `grind` fights with your lead and the move you name, and hands the battle back on any danger: then you switch, run or fight with `battle_turn`.
  8. A `two_trainers` stop: one double battle against both, with `fight_trainers=True`.
  9. A long detour stops with `detour_steps`: pick the short way (`fight_trainers=True`) or the long one (`detour_limit=None`).
- `rules_briefing`'s grind sentence names only "battles on used areas, never past the cap".
- **Target:** `len(instructions()) <= 12_000` (13,845 now).
- Breaks: `tests/test_guide.py::test_new_game_topic_names_the_scenes_without_a_tool` (the observed lines move), `test_topics_and_habits_name_real_tools` (new tools, still real).

- [ ] **Step 1: Failing tests:** `"observed_on_seaglass" not in TOPICS["new_game"]` and `help_info("new_game", {"new_game": ["x"]})["rom_notes"] == ["x"]`. Each of the nine habits above is present (by a key phrase). No habit names `slots`, `keep_capped` or `allow_status`. The instructions target.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `docs(guide): recap and notes habits, the cut grind, two-trainer tiles, ROM notes out of the guide`

---

## Task 33: Test-run checks (controller, with a player agent on a test run)

Not an implementer task. A fresh test run (story `pipeline-tests`). Each check goes to the real place where the fault happened in tides-04 (D-182). Cheats only bring the test run there (`warp`, `set-flag`, `set-badges`, `set-party-mon`, `add-party-mon`, `give-item`, `set-money`, `heal-party`). Nothing inside a battle is cheated. The report says which commit was under test (D-188 method).

- [ ] **Grind hands back (Task 1, items 234, 251, 271, 301):** spend Route 112's encounter (one wild battle, run). `warp` to its grass, `set-party-mon` the lead to 68 of its max HP as Breakwater was, `grind(move=...)`. Proof: a turn whose preview can KO the lead stops with `interrupted/danger`, the battle open, `battle_turn` plays the next turn, the party order unchanged. Then Mirage Tower: Magnitude gives `danger`, never `low_hp`.
- [ ] **No table, no refusal (Task 2, item 235):** `grind` in Lavaridge. Proof: no `rule_blocked`, the stop is `find_encounter`'s `no_encounter_tiles`.
- [ ] **Take from the dead (Task 3, item 247):** a member holding a Potion faints in a wild battle on a used route (`set-party-mon` HP 1). Proof: `take_item` done, then `bury` has no `held_item`.
- [ ] **Brawly (Tasks 5, 7, 8, 11, 12, items 145, 147, 150, 151, 152):** `warp` into the Dewford Gym with 1 badge and the party at the levels of tides-04 (`set-party-mon`). Proof: Makuhita's Fake Out row `goes_first == 1` on turn 1 and `fails` on turn 2, `facts.foe` names its ability and item, `item_notes` names the Sitrus Berry, `trainer_items` lists Brawly's Super Potions and drops one after he uses it, Arm Thrust's `ko` names the hit counts.
- [ ] **Norman and George (Tasks 9, 13, 14, item 268):** the Petalburg Gym with 4 badges. Proof: Spinda shows `Contrary` in `facts` and "Contrary: raises it" on Rock Smash, Slaking's `act` is 0 on its loafing turn, our physical rows against Vigoroth carry `countered`.
- [ ] **Dead switch-ins and compact turns (Tasks 6, 10, D-188 fault 5, items 263, 282):** a party of six (`add-party-mon`), one member dead by the rules then revived with `heal-party`, any trainer battle. Proof: no row for the dead member, and each `battle_turn` result's `state_summary` is at most 60% of the `battle_preview` result's characters (write both numbers in the notes).
- [ ] **Run odds (Task 15, item 281):** wild Tropius on Route 119 after Scary Face. Proof: `run.chance` falls after the drop and rises by 30/256 after a failed run.
- [ ] **Two trainers (Task 16, items 278, 289):** Route 118 (7,9). Proof: without `fight_trainers` the stop names both, with it the double battle starts.
- [ ] **Detour (Task 17, item 197):** `travel_to("Lavaridge Town")` from Route 111 south of Wilton (9,27). Proof: a stop before any press with `detour_steps`, and `fight_trainers=True` takes the short way.
- [ ] **Center and shop choice (Tasks 18, 19, items 176, 228, 237, 262):** `heal_at_center` at Route 112 (11,37): `centers` lists Lavaridge, `town="Lavaridge Town"` goes there. `buy("Super Potion")` in Lavaridge reaches the Mart (4.4). `buy("Full Heal")` in Mauville: `not_sold_here` with `sold_at`.
- [ ] **Room view (Tasks 20, 21, 22, 23, items 161, 165, 190, 226, 296, 298):** shipyard 1F (9.0): Dock is listed (`live` true or false). Mt. Chimney: the boss and trainers have their kind. The Fortree Gym: `get_state(detail="grid")` matches a `look` of the room, and `step("right", 2)` after facing left moves 2 tiles. Dump the 576 bytes of the object array at 9.0 for round 5's cause.
- [ ] **Boss before the battle (Tasks 4, 24, 29, items 134, 300, 306):** `boss_info("Brawly", vs_party=True)` before the gym, then the in-battle preview turn 1. Proof: the same `maxPct` for Makuhita's best move against the lead (within 0.1). `boss_info("Winona", vs_party=True)` with two members at Lv 32 and cap 33: both `passes_cap`. `at` names Brawly's tile (item 146).
- [ ] **Notes and recap (Tasks 25 to 28, items 149, 196, 222):** `area_info("route-113")` with one trainer flag set (`set-flag`): only that one `beaten`. `narrate(kind="note", topic="t", rom=True)`, restart the MCP server, a fresh player agent calls `recap`: the note is there, and `area_info` shows the wiki line.
- [ ] **Guide (Tasks 31, 32):** a fresh player agent with no hand-written prompt beyond the goal starts with `recap` and plays one grind and one boss check from the guide alone. Write what it asked for that the guide lacked.
- [ ] **Items with no cause found from code, in this round's areas:** 244 (in the Lavaridge Gym, Flannery's first turn: record `field.source` and the battle-start lines, to settle whether Misty Terrain comes from the map or the trainer). 161, 165, 190: the byte dump above (the cause is round 5).
- [ ] Add a section to `docs/live-run-notes.md` naming the items round 3 closed: 97, 109, 134, 139, 145, 146, 147, 148, 149, 150, 151, 152, 154, 169, 170, 172, 176, 183, 189, 195, 196, 204, 222, 224, 228, 231, 232, 234, 235, 242, 247, 251, 262, 263, 268, 271, 278, 281 (run odds), 282, 289, 290, 292, 298, 300, 301, 302, 306. In part: 161, 165, 190 (listed from templates, the live cause is round 5), 164 (no "reachable side" mark: round 4's solid objects), 197 (the detour is shown, the sandstorm is round 4), 218 (the choice is shown, the sandstorm is round 4), 226, 296 (the text grid, gate arms are round 5), 237 (shop choice, the menu part was round 2), 244 (the field source is shown, the cause is the check above), 233 (the stale fact corrected in `hack_features.yaml`). Add any new fault seen.

## Not planned, why
- **r3 #13** (0-PP and failing moves in the pick): done in round 1 (D-187 (7), `assumed` skips `no_pp` and `fails`). Task 5 removes the pick from the result.
- **r6 #20.7** (a call budget of about 250 calls in the guide): a limit on the controller's stretches, not a rule of play. It stays in the controller's prompt.
- **r6 #3.4** (the recorder writes facts the battle text revealed to the wiki by itself): the player writes them with `narrate(rom=True)`. An automatic writer needs the round 5 text tables to be safe on other hacks.
- **r6 #10's "label order as if the foe uses X"**: covered by `order.basis` and `goes_first` (Task 5).
- **r1 #22** (nothing the walk learns is kept): the player keeps it with notes (Task 26). Extracting the triggers is round 4.
- **r2 #6, #7** (false `low_hp`, `restore` in a battle): gone with the code Task 1 deletes.
- **`pc_deposit` picks the nearest Center** (r6 tool table, "minor"): no item shows harm. It takes the same `town` argument the day a test run shows a need.
