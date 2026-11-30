# Fix Round 1: Preview Safety and the Cap Warning: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task (one Opus implementer per task, a task review after each). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** the battle preview never shows less damage against our Pokémon than the game can deal, and the player sees before and during any battle whose exp would push a member past the level cap.

**Architecture:** all changes sit in the existing preview path (`pipeline/battle/preview.py` builds rows, `mechanics.py` holds chances, `conditions.py` tracks battle state, `calc/calc.mjs` is the damage calculator). One new small module, `pipeline/battle/power_rules.py`, holds move-power rules keyed by the ROM's `effect_name`. Each fix either models the effect or puts an upper bound and a reason on the row (D-180). The exp note generalises the engine's existing wild-only helper.

**Tech Stack:** Python 3.12, `uv run pytest`, Node (`pipeline/calc/calc.mjs`, `@smogon/calc`).

**Spec:** `docs/superpowers/specs/2026-11-22-fix-round-design.md` (round 1). Evidence: `docs/audits/2026-11-22/3-preview.md` (findings 1 to 9, 13, 15, 22) and `5-rules-log.md` (finding 4). Read your task's finding there before you start.

## Global Constraints
- **ROM independence:** nothing specific to Seaglass or any hack in `pipeline/`. Rules are keyed by the ROM's own `effect_name` / flags / tables, or read from `profile.mechanics`. An effect name a ROM does not have simply never matches.
- **Never show less:** a foe row's numbers may only go up or gain a bound. When unsure, bound and say why. Our own rows are never raised.
- **Tools inform:** no fix picks a move, a lead or a switch. Rows, bounds, warnings only.
- Find code with `codegraph explore "<names>"` first. Before changing a function, grep every caller (singles AND `preview_doubles.py`).
- Every task: failing test first, then the fix, then `uv run pytest` green for the files named, then commit on branch `live-fixes` with trailer `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`. Never push, never merge.
- No implementer task presses a button or starts the game (Task 13 is the controller's). ROMs, saves and states are never committed.
- Live checks replay a battle that exists in the game, reached with as few `nuz dev` cheats as possible, on a test run (D-181, D-182).
- A ruling you make on the way goes to your report; the controller writes it to `docs/decision-log.md` (next free: D-183).
- Test helpers already exist in `tests/test_preview.py`: `bmon(...)`, `state(player, foe, field)`, `fld(...)`, `FakeCalc`, `FakeTables` (`T`). Reuse them; extend `FakeCalc` only where a task says so.

## Review Focus
The inputs no single task's main test covers, most likely first. Each has its test in the task named.
1. **Double battles:** every new row key and bound must also appear in `doubles_preview` rows (it shares `to_calc_pokemon`, `switch_warning`, `_kills`). Test in Task 1.
2. **An ability that was not read (`""`/`None`)** is not "unknown to the calc": no flag, no bound. Test in Task 1.
3. **A profile with no `mechanics`** (or no `ability_effects`, no weather symbol): every new read falls back without raising. Tests in Tasks 1 and 2.
4. **A calc error on a row** (`row["error"]`): bounds and `if_used` must not raise or hide the row. Test in Task 8.
5. **A foe at 0 PP on every move, or with no moves read:** the preview still returns, with Struggle named or "moves unread". Test in Task 10.

---

### Task 0: The dev cheats round 1's checks need

Live checks reuse battles that exist in the game and replicate the battle in which each fault happened, with as few cheats as possible (D-182). So the cheats are only for getting a test run to that battle with the right party; none changes a battler, the weather or anything else inside a battle.

**Files:**
- Modify: `pipeline/dev.py`, `pipeline/cli.py` (the `nuz dev` subcommands)
- Test: `tests/test_dev.py`

**Interfaces:**
- Consumes: `require_test_run(rom_id)`, `log_cheat(run, what, data)`, and the existing cheats as the pattern: every cheat refuses outside a test run, logs itself, reads its addresses and layouts from the profile, and returns `{"before": ..., "after": ...}` read back from the game.
- Produces (each a function in `dev.py` and a `nuz dev <name>` subcommand):
  - `warp(client, profile, map_group: int, map_num: int, x: int, y: int) -> dict`: put the player on a tile through the game's own warp path, not by poking coordinates, so the map loads properly. The most important one: it is how a test run reaches a real battle.
  - `set_party_mon(client, profile, tables, slot: int, *, level: int | None, exp: int | None, exp_to_next: int | None, hp: int | None, status: str | None, moves: list[str] | None, held_item: str | None) -> dict`: a party member, with the stats and checksum the game expects rewritten. No species change.
  - `set_flag(client, profile, flag: int, on: bool) -> dict` and `set_badges(client, profile, count: int) -> dict`.
- No Seaglass value in the code: names resolve through `tables`, addresses through the profile.

- [ ] **Step 1: Failing tests** in `tests/test_dev.py`, on the fake client the file already uses: each cheat refuses on a non-test run; writes the expected bytes at the profile's address; logs one cheat event; `set_party_mon` leaves a checksum the reader accepts (read the member back with the state reader and compare).
- [ ] **Step 2:** `uv run pytest tests/test_dev.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement. If a write cannot be made safe from the profile (for example no known warp entry point), stop and report it; do not guess an address.
- [ ] **Step 4:** Full suite. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(dev): cheats to reach a real battle: warp, party member, flags and badges`

---

### Task 1: An ability the calc does not know is flagged, bounded, and can be described per ROM

**Files:**
- Modify: `pipeline/battle/preview.py` (`to_calc_pokemon`, the row loop of `battle_preview`, `_kills`, `switch_warning`)
- Modify: `pipeline/battle/preview_doubles.py` (rows built there)
- Test: `tests/test_preview.py`, `tests/test_preview_doubles.py`

**Interfaces:**
- Produces: `ability_effect(name: str, tables) -> dict | None` in `preview.py`: the entry of `tables.profile.mechanics["ability_effects"][name]`, else None. Two entry shapes: `{"as": "<calc ability name>"}` (send that ability to the calc) and `{"type_boost": {"<Type>": <float>}}` (multiply that side's damaging rows of that move type).
- Produces: row keys on the rows of the side whose user has an unmodelled ability: `ability_unmodelled: "<name>"`; on FOE rows also `could_be_up_to` = `round(maxPct * 1.5, 1)` and `crit_could_be_up_to` = `round(critMaxPct * 1.5, 1)`. Constant `UNMODELLED_ABILITY_BOUND = 1.5` with a `shortcut:` comment (D-180).
- Produces: `_kills(r, key, hp, max_hp)` uses `could_be_up_to` for key `maxPct` and `crit_could_be_up_to` for `critMaxPct` when present. Later tasks rely on this.

- [ ] **Step 1: Write the failing tests**

```python
def test_unknown_foe_ability_is_flagged_and_bounded():
    p = battle_preview(state(bmon(), bmon(ability="Water Power")), T, FakeCalc())
    row = next(r for r in p["theirs"] if "maxPct" in r)
    assert row["ability_unmodelled"] == "Water Power"
    assert row["could_be_up_to"] == round(row["maxPct"] * 1.5, 1)
    assert row["crit_could_be_up_to"] == round(row["critMaxPct"] * 1.5, 1)

def test_unread_ability_is_not_flagged():
    p = battle_preview(state(bmon(), bmon(ability="")), T, FakeCalc())
    assert all("ability_unmodelled" not in r for r in p["theirs"])

def test_kills_and_switch_warning_use_the_bound():
    r = {"move": "Bubble Beam", "maxPct": 70.0, "critMaxPct": 80.0, "could_be_up_to": 105.0}
    assert _kills(r, "maxPct", 100, 100)
    assert "can KO" in switch_warning([r], "Lighthouse", 100, 100)

def test_profile_type_boost_replaces_the_flag(monkeypatch):
    # tables whose profile.mechanics has ability_effects {"Water Power": {"type_boost": {"Water": 1.5}}}
    # a Water row's maxPct is 1.5x the plain run; no ability_unmodelled, no could_be_up_to; row["ability_applied"] == "Water Power"
    ...

def test_profile_without_mechanics_does_not_raise():
    # tables.profile = None and tables with no profile attribute: same result as today plus the flag
    ...
```
In `tests/test_preview_doubles.py`: one test that a foe seat with an unknown ability puts `ability_unmodelled` and `could_be_up_to` on its rows against each of our seats.

- [ ] **Step 2:** Run `uv run pytest tests/test_preview.py tests/test_preview_doubles.py -q`. Expected: the new tests FAIL (KeyError / missing key).
- [ ] **Step 3:** Implement. In `to_calc_pokemon`: when `mon.ability` is non-empty and `calc_name("abilities", ...)` is None, use the profile's `{"as": ...}` if present, else send no ability and set `spec["ability_unmodelled"] = mon.ability`. Apply flags, bounds and `type_boost` in one helper called for every row in singles and doubles (do not copy it).
- [ ] **Step 4:** Per-ROM data: read `roms/seaglass-3.0-b9f4d332/docs/` for the four abilities the calc lacks (Water Power, Athletic, Last Survivor, Nasty Surprise). Add to `profile.json` `mechanics.ability_effects` ONLY what the document states as a number; say in your report which stay flagged. No Seaglass name goes into `pipeline/`.
- [ ] **Step 5:** Run the two test files, then `uv run pytest -q`. Expected: PASS.
- [ ] **Step 6:** Commit: `fix(preview): flag and bound abilities the calc does not know`

---

### Task 2: Weather is known on turn 1

**Files:**
- Modify: `pipeline/battle/field.py` (`PHRASES`; a RAM read)
- Modify: `pipeline/battle/condition_discovery.py` (`gBattleWeather` leaves `PENDING_TIMERS` once it has a finder)
- Test: `tests/test_field_tracker.py`, `tests/test_field_phrases_rom.py`

**Interfaces:**
- Produces: `weather_from_ram(client, profile) -> str | None` in `field.py`: the weather name the tracker already uses (`rain`, `sun`, `sand`, `hail`, `snow`, `heavy_rain`, `harsh_sun`, `strong_winds`), or None when the profile has no `gBattleWeather` symbol or the word is 0. The bit-to-name map is read from `profile.mechanics["weather_bits"]`; when absent, the expansion's layout is the default, kept in ONE constant next to the other expansion facts in `mechanics.py`.
- Rule: when the RAM read gives a value it wins over text; text stays the fallback.

- [ ] **Step 1: Failing tests.** (a) Feeding the tracker the battle-start lines `"It is raining."`, `"A sandstorm is raging."`, `"It is hailing."`, `"It is snowing."` sets that weather on turn 1 (use the tracker entry point `tests/test_field_tracker.py` already uses). (b) `weather_from_ram` with a fake client: symbol absent → None; word 0 → None; the rain bit → `"rain"`; a profile `weather_bits` override is honoured. (c) the field the preview gets has RAM weather even when no text line was seen.
- [ ] **Step 2:** Run `uv run pytest tests/test_field_tracker.py -q`. Expected: FAIL.
- [ ] **Step 3:** Add the four `weather_continue` phrases, each with its ROM fragment (5th field) so `test_field_phrases_rom.py` checks them against the ROM; drop the unverified `"the sandstorm is raging"` entry they replace. Implement `weather_from_ram` and call it where the battle state's field is read. Add the finder for `gBattleWeather` the way `condition_discovery.py` finds its other symbols (it is listed there as pending); the address is confirmed live in Task 13.
- [ ] **Step 4:** `uv run pytest tests/test_field_tracker.py tests/test_field_phrases_rom.py tests/test_field.py -q`, then the full suite. Expected: PASS.
- [ ] **Step 5:** Commit: `fix(preview): weather on turn 1 from RAM, with the battle-start lines as fallback`

---

### Task 3: Switch-in rows count entry hazards

**Files:**
- Modify: `pipeline/battle/preview.py` (`switch_ins`, `battle_preview`'s `switch_in` key)
- Modify: `pipeline/battle/preview_conditions.py` (delete `bench_options` if it has no other caller), `pipeline/battle/preview_doubles.py` (`_switch_ins`), `pipeline/guide.py` (text that names `switch_in`)
- Test: `tests/test_conditions_preview.py`

**Interfaces:**
- Consumes: `hazard_entry(mon, hazards, chart, *, terrain, gravity) -> {"damage", "pct", "lines", "status", "speed", "absorbs"}` (`condition_rules.py:263`).
- Produces: each `switch_ins` row gains `entry: {"damage": int, "lines": [...], "status": ..., "speed": ...}` when hazards are up; `hp` is the HP after entry; the foe's rows and the warning are computed at that HP (and with the entry status and speed drop applied). A member whose entry damage reaches its HP gets `warning: "<name> faints on entry: ..."`. The top-level `switch_in` key is removed.

- [ ] **Step 1: Failing test:** bench member at 10/40 HP, Stealth Rock on our side (neutral: 5 HP), a foe move whose top roll is 6 HP. Assert `row["entry"]["damage"] == 5`, `row["hp"] == "5/40"`, and `"can KO"` in `row["warning"]`; with no hazards the same member has no warning. A second test: entry damage 10 on a 10 HP member gives the "faints on entry" warning. Update `test_switch_in_options_and_notes` to the new shape.
- [ ] **Step 2:** Run `uv run pytest tests/test_conditions_preview.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement; grep for `switch_in"` and `bench_options` across `pipeline/` and `tests/` and remove what is dead.
- [ ] **Step 4:** Full suite. Expected: PASS.
- [ ] **Step 5:** Commit: `fix(preview): switch-in rows start from the HP after entry hazards`

---

### Task 4: Moves whose power grows or doubles are shown at the power the game can use

**Files:**
- Create: `pipeline/battle/power_rules.py`
- Modify: `pipeline/battle/preview.py` (`to_calc_move` or the row loop), `pipeline/battle/conditions.py` (a consecutive-use count next to `last_move`)
- Test: `tests/test_power_rules.py` (new), `tests/test_preview.py`

**Interfaces:**
- Produces in `conditions.py`: `streak: dict[side, tuple[str, int] | None]`: the move a side used last and how many turns in a row it has landed it; reset on a miss, a different move or a switch; `None` when unknown (a tracker restart). Copied wherever `last_move` is copied.
- Produces in `power_rules.py`:
  - `CHAIN: dict[effect_name, tuple[int, ...]]` (power multipliers by consecutive hit, e.g. Rollout/Ice Ball `(1, 2, 4, 8, 16)`, Fury Cutter `(1, 2, 4)`, Echoed Voice `(1, 2, 3, 4, 5)`), `DOUBLES: dict[effect_name, str]` (effect → the condition in words, for Assurance, Avalanche/Revenge, Payback, Stomping Tantrum, Lash Out, Retaliate).
  - `shown_power(mv: dict, side: str, streak: tuple[str, int] | None) -> tuple[int, dict] | None`: for a FOE move, the power to send to the calc and the keys to put on the row; None when no rule applies. Chain: the next step when the streak is known, the top step when it is not; row keys `power_assumed: "<words>"` and `grows_to: <pct at the top step>` (filled by the caller with one more calc). Doubling group: the doubled power, `power_assumed: "x2: <condition>"`. For OUR moves: base power, row key `grows: "<words>"` only.
- Effect names must be checked against the repo's expansion effect list (the json `mechanics.py` cites). Do not match on move names.

- [ ] **Step 1: Failing tests** in `tests/test_power_rules.py`:
```python
def test_foe_chain_uses_the_next_step_when_the_streak_is_known():
    mv = {"name": "Rollout", "effect_name": "EFFECT_ROLLOUT", "power": 30}
    assert shown_power(mv, "foe", ("Rollout", 2))[0] == 120      # third hit in a row
    assert shown_power(mv, "foe", None)[0] == 480                # unknown: the top step
    assert shown_power(mv, "foe", ("Tackle", 1))[0] == 30

def test_foe_doubling_move_is_shown_doubled_and_says_why():
    mv = {"name": "Assurance", "effect_name": "EFFECT_ASSURANCE", "power": 60}
    power, keys = shown_power(mv, "foe", None)
    assert power == 120 and keys["power_assumed"].startswith("x2")

def test_our_moves_keep_base_power():
    mv = {"name": "Rollout", "effect_name": "EFFECT_ROLLOUT", "power": 30}
    assert shown_power(mv, "you", ("Rollout", 2)) == (30, {"grows": ANY_STR})
```
In `tests/test_preview.py`: a foe Rollout with streak 2 sends `basePower == 120` to `FakeCalc` (read `calc.calls`) and the row has `power_assumed` and `grows_to`.
- [ ] **Step 2:** Run. Expected: FAIL (module missing).
- [ ] **Step 3:** Implement; a Defense Curl doubling for Rollout/Ice Ball is included when the tracker has that volatile, else covered by the top step.
- [ ] **Step 4:** Full suite. Expected: PASS.
- [ ] **Step 5:** Commit: `fix(preview): growing and doubling moves at the power the game can use`

---

### Task 5: Damage our Pokémon does to itself is shown

**Files:**
- Modify: `pipeline/calc/calc.mjs` (return recoil), `pipeline/calc/service.py` (pass it through)
- Modify: `pipeline/battle/preview.py` (our rows; a confusion row)
- Test: `tests/test_calc.py` (real calc), `tests/test_preview.py`

**Interfaces:**
- Produces from `calc.mjs`: `recoil: [min, max]` in HP of the attacker (0s when none), from the library's `result.recoil()`.
- Produces on OUR damaging rows: `self_damage_pct` (the larger of recoil and contact chip, as % of OUR max HP, rounded up to 0.1) and `self_damage_why` (words). Contact chip: when the move's ROM `contact` flag is set and the target's read ability or item punishes contact (1/8 or 1/6 of our max HP; the three engine cases are named in one table with their fractions). Moves that hurt the user on a miss get `self_damage_on_miss_pct`.
- Produces at top level when our active Pokémon is confused: `confusion_self_hit: {"chance": <from rules>, "minPct", "maxPct"}`: a 40-power typeless physical hit of our own Attack on our own Defense at current stages, through the same calc.

- [ ] **Step 1: Failing tests.** `tests/test_calc.py`: a recoil move returns `recoil[1] > 0`; a plain move returns `[0, 0]`. `tests/test_preview.py` (extend `FakeCalc` to return `recoil`): our recoil row has `self_damage_pct`; a contact move into a contact-punishing ability adds the chip; a confused active Pokémon gives `confusion_self_hit` with a max above 0; a FOE row never gets `self_damage_pct`.
- [ ] **Step 2:** Run both files. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Full suite. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(preview): recoil, contact chip and the confusion self-hit on our rows`

---

### Task 6: Moves with a known power range get numbers; unknown foe damage against the active Pokémon is warned

**Files:**
- Modify: `pipeline/battle/power_rules.py`, `pipeline/battle/preview.py` (row loop, `NOT_MODELLED`, `switch_warning`, top-level warnings)
- Test: `tests/test_preview.py`

**Interfaces:**
- Produces: `POWER_RANGE: dict[effect_name, tuple[int, int]]` in `power_rules.py` (Magnitude 10 to 150, Present 40 to 120, Trump Card 40 to 200, Spit Up 100 to 300). The row gets `minPct` from a calc at the low power, `maxPct`/`critMaxPct` from the high power, `why: "power rolls <lo>-<hi>"`.
- Produces: `unknown_damage_line(theirs: list[dict], name: str) -> str | None`: the "damage of the foe's X against NAME is unknown: not known to be safe" sentence, factored out of `switch_warning` and also appended to the preview's `warnings` for the active Pokémon.

- [ ] **Step 1: Failing tests:** a foe Magnitude row has `minPct`/`maxPct` (two calc calls, base powers 10 and 150) and no `damage: "unknown"`; a foe move that stays unknown (Beat Up) puts its line into `p["warnings"]`; `switch_warning` output is unchanged for existing tests.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS). Delete the `NOT_MODELLED` entries that now have numbers.
- [ ] **Step 5:** Commit: `fix(preview): numbers for moves with a known power range; warn on unknown foe damage`

---

### Task 7: Moves that call another move are not treated as harmless

**Files:**
- Modify: `pipeline/battle/power_rules.py`, `pipeline/battle/preview.py:585` (the status test)
- Test: `tests/test_preview.py`

**Interfaces:**
- Produces: `CALLS_A_MOVE: frozenset[str]` of effect names (Nature Power, Metronome, Assist, Copycat, Mirror Move, Me First, Sleep Talk, as the ROM's effect list names them). Such a row is not `status`: it gets `damage: "unknown"` and `why: "calls another move"`.

- [ ] **Step 1: Failing test:** a foe row with a calling effect and category Status has `damage == "unknown"`, no `status` key, and `switch_warning` names the move.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(preview): moves that call another move count as unknown damage`

(Reading the ROM's Nature Power table to show the exact move is round 4, with the other extraction work.)

---

### Task 8: A foe setup move shows what the foe can do after it

**Files:**
- Modify: `pipeline/battle/mechanics.py` (`EFFECT_MAP` gains the multi-stat raises), `pipeline/battle/preview.py` (row loop)
- Test: `tests/test_preview.py`, `tests/test_mechanics.py`

**Interfaces:**
- Produces: `SETUP_STAGES: dict[effect_name, dict[stat, int]]` in `mechanics.py` for every raise effect in the ROM's effect list (single-stat ones included), and `raised(boosts: dict, effect: str, ability: str) -> dict`: the stages after the move, clamped to ±6, inverted for Contrary and doubled for Simple.
- Produces on each FOE row whose effect is in `SETUP_STAGES`: `works: True` and `if_used: {"boosts": {...}, "best": {"move", "maxPct", "critMaxPct"}, "speed": "<you first|foe first|tie>"}`: the foe's strongest damaging row against our active Pokémon at the raised stages, and the speed order then. One extra calc per damaging foe move. `if_used.best` also feeds a warning: `"after <Move>, the foe's <best move> can KO <name>"` when it kills at current HP.

- [ ] **Step 1: Failing tests:** `raised({"atk": 0, "spe": 0}, "EFFECT_DRAGON_DANCE", "")` is `atk 1, spe 1`; with Contrary both are -1; a foe with Dragon Dance and a damaging move gets `if_used`, and `FakeCalc.calls` holds a request whose attacker boosts have `atk == 1`; a calc error on the boosted run leaves `if_used: {"error": ...}` and does not drop the row.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(preview): next-turn numbers after a foe setup move`

---

### Task 9: A Pokémon underground, in the air or underwater cannot be hit, and its move is announced

**Files:**
- Modify: `pipeline/battle/condition_phrases.py` (phrases with ROM fragments), `pipeline/battle/conditions.py` (a volatile), `pipeline/battle/mechanics.py` (`hit_chance`), `pipeline/battle/preview.py` (warning)
- Test: `tests/test_conditions.py`, `tests/test_mechanics.py`, `tests/test_preview.py`

**Interfaces:**
- Produces: volatile `semi_invulnerable: "underground" | "air" | "underwater" | "vanished"` on the side that used the move, set by the battle text, cleared when that side's next move lands or it leaves the field.
- Produces: `hit_chance(...)` returns 0.0 against a defender with that volatile, except for moves the ROM flags as reaching that state (use the move-info flags if `tables` has them; else no exception, and say so in your report). The row gets `misses: "the target is <state>"`.
- Produces: a preview warning when the FOE is in that state: `"the foe's <Move> lands this turn: <min>-<max>% (it goes <first|second>)"`, from the foe's own row.

- [ ] **Step 1: Failing tests:** the text line sets and clears the volatile; `hit_chance` is 0.0 against it; our rows carry `misses`; the warning names the move and its numbers.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(preview): semi-invulnerable turns`

---

### Task 10: Moves with no PP, and moves that will fail, are marked

**Files:**
- Modify: `pipeline/battle/preview.py` (row loop, `assumed`)
- Test: `tests/test_preview.py`, `tests/test_preview_priority.py`

**Interfaces:**
- Produces: OUR row with `pp == 0` gets `blocked: "no PP left"`. A FOE row with `pp == 0` gets `no_pp: True` and keeps its numbers. `assumed()` skips rows that are blocked, `no_pp`, or already marked as failing by `priority_facts` (first-turn-only moves past their turn; run that check before the pick). When every foe move has 0 PP, or no foe move is read, the preview adds `foe_struggle: True` or keeps the "moves unread" path, and returns.

- [ ] **Step 1: Failing tests:** each of the four cases above; the all-0-PP foe and the no-moves foe do not raise.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `fix(preview): 0-PP and failing moves are marked and never assumed`

---

### Task 11: The exp-over-cap note works in every battle

**Files:**
- Modify: `pipeline/nuzlocke/engine.py` (`catch_cap_note` at 741, the `over_cap` list at 663 to 731, the duplicate exp setup at 677 to 707)
- Modify: `pipeline/mcp_server.py:160`, `pipeline/battle/actor.py:366`, `pipeline/battle/catch.py:91`, `pipeline/exec/executor.py:96`
- Test: `tests/test_nuzlocke_engine.py`, `tests/test_actor.py`

**Interfaces:**
- Produces: `RulesEngine.exp_cap_note(state, battlers: list[int] | None = None, cap: int | None = None) -> dict | None`, replacing `catch_cap_note` (rename every caller; no alias). It works in wild AND trainer battles. Foes: every living member of `enemy_party`. Who gains: every living member when the Exp. Share is on or unread; else `battlers` (the personalities on the field: one in singles, both in doubles; None means everyone). Result: `{"members": [{"name", "level", "cap", "exp_to_next", "gain_up_to", "from": "<foe species>", "passes_cap": bool}], "note": "<one sentence per member that would pass>"}`; None when no member can pass.
- Produces: `battle_preview` output key `exp_over_cap` (the dict above) in every battle where it is not None. `catch_level_cap` stays as it is.
- Produces: the result of the call in which a battle STARTS carries the note in its `warnings`.
- Fix on the way: the `over_cap` list leaves out dead members and is not computed after `run_end`. Merge the two copies of the exp-bound setup into one helper.

- [ ] **Step 1: Failing tests** (model them on the existing `catch_cap_note` tests near `tests/test_nuzlocke_engine.py:790`): a trainer battle with the share off, a member at the cap in front and a foe whose KO exceeds its exp to next → the member is listed with `passes_cap True`; a double battle lists both battlers; the share on lists the bench too; a dead member is in neither the note nor `over_cap`; outside a battle → None. In `tests/test_actor.py`: the preview has `exp_over_cap` in a trainer battle.
- [ ] **Step 2:** `uv run pytest tests/test_nuzlocke_engine.py tests/test_actor.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement. `exp_estimate` is an upper bound for one KO; keep it an upper bound for trainer battles (state the assumption in the docstring; the double-battle split is checked live in Task 13).
- [ ] **Step 4:** Full suite. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(rules): exp-over-cap note in trainer and double battles`

---

### Task 12: The log records what the preview said about the hit that killed, and `check-log` reports a miss

**Files:**
- Modify: `pipeline/run/recorder.py` (`_shot_data` at 751), `pipeline/run/check_log.py`
- Test: `tests/test_run_recorder.py`, `tests/test_check_log.py`

**Interfaces:**
- Produces: `_shot_data` finds the preview row for a hit on OUR Pokémon in `theirs` (and, when the target came in this turn, in its `switch_ins` row), so a `faint`/`ko` event of ours carries `prediction`.
- Produces: `check_log` gap kind `hit_above_preview`: a ko/faint event whose `hit.damage` (HP) is more than `prediction["could_be_up_to"]` if present, else `prediction["maxPct"]` (and above `critMaxPct` when the hit was a crit), times the target's max HP / 100, by more than 1 HP. Detail names the move, the shown top and the real hit. `# shortcut: only fatal hits carry a prediction; record it on every hit if a non-fatal miss ever matters.`

- [ ] **Step 1: Failing tests:** a foe hit that faints our Pokémon records the `theirs` row; a switch-in death records the `switch_ins` row; `check_log` on a small log with a 73 HP hit against a shown top of 50% of 98 HP returns one `hit_above_preview` gap, and none when the hit is inside the range.
- [ ] **Step 2 to 4:** run (FAIL), implement, full suite (PASS).
- [ ] **Step 5:** Commit: `feat(log): record the prediction for hits on our Pokémon; check-log reports hits above it`

---

### Task 13: Test-run checks (controller, with a player agent on a test run)

Not an implementer task. Run on a fresh test run (story `pipeline-tests`). **Each check replays a battle that exists in the game, the one where the fault happened in tides-04 where there is one, changed as little as possible (D-182).** Cheats (Task 0) only bring the test run there: `warp` to the place, `set-badges`/`set-flag` so the game lets the battle happen, `set-party-mon` so the party is as it was (levels, HP, moves). Nothing inside the battle is cheated. For each check: read the original battle in `roms/<rom>/runs/tides-04/events.jsonl` (read-only; never copy or load that run's state), note the place, the foe and our Pokémon's state, bring the test run there, read the preview, play the same turns, compare with the log.

- [ ] **Unknown ability, weather on turn 1, switch-in (item 283):** Route 119 in its own rain, a wild Masquerain (walk the grass until one appears), our switch-in at about three quarters HP as Lighthouse was. Turn 1 shows the rain with `source` RAM; the rows show `ability_unmodelled` and `could_be_up_to`; the real Bubble Beam stays under the bound. Write the measured multiplier to `profile.json` `mechanics.ability_effects` if Task 1 found no number in the document.
- [ ] **Weather on turn 1, sandstorm (item 253):** a wild battle in the Route 111 desert.
- [ ] **Setup move (items 135 and the Winona loss):** Brawly's gym battle (Bulk Up) and Winona's Altaria (Dragon Dance), with a party at the levels tides-04 had. `if_used.best` holds the next real hit; the speed order after the dance is right.
- [ ] **Two-turn move (item 254):** a wild Trapinch at Mirage Tower using Dig. Our rows say `misses`; the warning's numbers hold when it lands.
- [ ] **Growing move, power range, calling move, Assurance after confusion (items 114, 171, 202, 280):** the battles those items came from, found in the tides-04 log by the move name (Rollout; Magnitude; Nature Power; Shelly's Mightyena with Swagger and Assurance at the Weather Institute). Each row matches the real hits.
- [ ] **Recoil and confusion self-hit:** in any of the battles above where our Pokémon has a recoil move or gets confused (Norman's Spinda with Teeter Dance is a sure one).
- [ ] **Entry hazards:** a trainer whose team sets a hazard, found in `extracted/trainers.json`; a switch-in row's `hp` matches the HP after the real switch.
- [ ] **Exp over the cap (items 300, 306):** the Fortree Gym's double battles with two members at the cap, as Dune and Squall were. `exp_over_cap` lists both before the first KO; compare `gain_up_to` with the exp really gained.
- [ ] `nuz check-log` on the test run reports no `hit_above_preview`.
- [ ] Add a section to `docs/live-run-notes.md` naming the items round 1 closed (114, 135, 145, 153, 171, 202, 245, 251 part, 253, 254, 280, 283, 300, 306) and any new fault seen.
