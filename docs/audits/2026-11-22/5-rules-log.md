# Audit 5: the rules engine and the run record

**Area:** `pipeline/nuzlocke/` and `pipeline/run/`, plus the run files of `roms/seaglass-3.0-b9f4d332/runs/tides-04/`.

- **Read in full:** engine.py, ledger.py, rules.py, candies.py, recorder.py, events.py, cast.py, check_log.py, ask.py, saves.py, state.py. I also read the parts of context.py and of mcp_server.py that cover `narrate`, `ask_user`, `user_answer` and `help`.
- **Skimmed:** lookups.py (its function list, `area_info`'s used-area part, `team_block`, `pc_block`), families.py.
- **Read outside my area, because the root causes are there:** `pipeline/battle/actor.py` 1013-1075 and 1131-1145 (the evolution scene), and the result keys of `pipeline/exec/grind.py`.
- **tides-04 files:** `events.jsonl` (11,226 events, 18.8 MB), `cast.json`, `state.json`, `run.json`, `run.md`, `rules.yaml`, `saves/` (358 milestone, 89 battle, 4 goal, 2 stop and 1 keep states, plus the .sav), `shots/` (about 950 files), and an empty `events.jsonl.lock`. I read them only. I moved and copied nothing.
- I also ran `nuz check-log seaglass-3.0-b9f4d332 tides-04`. It reports 15 gaps: 12 evolutions with no personality, 2 KOs that name no move, and 2 `cast_out_of_step` (Bollard and Sandpiper).

Event counts in tides-04: goal_start/goal_end 2975 each, turn 1184, decision 1015, dialogue 388, ko 286, battle_start 249, encounter 159, catch 25, gift 2, narration 20, death 16, faint 15, evolution 11, nickname 10, user_help 7, user_answer 1, rule_note 3.

---

## Findings

### 1. [must] Evolution events have no identity, so the cast never evolves (`pipeline/battle/actor.py:1015`, `pipeline/run/recorder.py:706`)
- **What this is:** the `evolution` event and the `move_learned` event that follows it.
- **Problem:** all 11 evolution events in tides-04 are `{"decision":"allow","from":null,"to":null,"to_species":null,"personality":null}`. Examples: e001677, e002365, e003461, e004126, e004758, e004763, e004910, e006154, e007162, e008388, e009781. Because of this, `cast.json` keeps every member at its first species: `species_history` has one entry for all 27 members. Bowline died as Marshtomp but is listed as Mudkip (258). The comic writer's cast is wrong for every evolved Pokémon. check-log shows 12 `missing_personality` gaps.
- **Root cause, part 1:** `_evolving_name` uses `re.search(r"(?:what\?\s*)?(.+?) is evolving", " ".join(all_text))`. The `What?` group is optional, so the match starts at the first character of the joined pages. The name it reads is "Marin got ¥220 for winning! What? Bowline". `_mon_named` finds no Pokémon by that name, so `info` keeps every field None (actor.py:1059-1063). `_evolution_decision` copies those None values into the event (actor.py:1143).
- **Root cause, part 2:** recorder.py:706 resolves the name only `if "personality" not in data`. The actor always sends the key (with the value None), so this fallback never runs.
- **Fix (general rule: identity comes from RAM, not from text):**
  - (a) In the recorder: when an `evolution` event has `personality` None, compare `before.party` with `after.party` by personality. The member whose species changed is the one that evolved. Fill in `personality`, `from`, `to_species` and `to` from the tables. Do the same for a `move_learned` event in the same call that has `mon` None. Also change line 706 to `if data.get("personality") is None`.
  - (b) In the actor: take the last sentence before "is evolving", for example `re.findall(r"(?:^|[!?.]\s+)(?:What\?\s*)?([^!?.]+?) is evolving", flat)[-1]`. Fix (a) alone covers the log. Fix (b) also gives the player its evolution packet back.
- **Items covered:** 115, 121, 140, 174, 188 (packet null), 205, 215, 256, 273 (first part). The cast side of 121.
- **Size:** S.
- **Needs a test run to confirm?** No. The pages in the log (e001677 and the notes' texts) are enough for a unit test.

### 2. [must] Catches sent to the PC never get their nickname into the log, and the safety net is dead code (`pipeline/nuzlocke/engine.py:561`, `engine.py:1118-1120`)
- **Problem:**
  - 17 of the 27 cast members have `nickname: null`: Bollard, Dune, Squall, Sandpiper, Breakwater, Kelp, Monsoon, Seafoam, Lighthouse, Undertow, and others.
  - `state.json` `nuzlocke.dead` shows personality numbers ("742800654" is Breakwater, then "3852296300", and so on), because `ledger.summary` falls back to `str(p)`.
  - check-log's `cast_out_of_step` for Bollard and Sandpiper comes from this.
  - Only 10 `nickname` events exist for 27 Pokémon.
- **Root cause, part 1:** after a full-party catch, `nickname` returns interrupted/menu_desync even though the game took the name (item 113, an exec fault). Without a success there is no `nickname_event`, so no `nickname` event is written.
- **Root cause, part 2:** the `catch` event (engine.py:1118-1121) looks for the name only in this call's events or in the party, never in the PC, so a boxed catch gets `nickname: null`.
- **Root cause, part 3:** the rule that should flag the missing name (engine.py:561-564: a `nickname_missing` note when a `catch` has no nickname) looks at `events`, which holds the recorder's derived events. The `catch` event is written by the engine itself in `_on_battle_end` (`put`), so it is never in `events`. The note has never fired live: tides-04 has 0 `nickname_missing` notes and `ledger.unnamed` is always empty. The test `tests/test_naming.py:363` passes a `catch` inside `events`, which production never does, so the test hides the bug.
- **Fix:**
  - (a) Move the note into `_on_battle_end`, right after `put("catch", ...)`, when `name` is None.
  - (b) Add a repair step. While `ledger.unnamed` is not empty, after any `nickname` call (whatever its status) and after PC tools, read the PC through `pc_reader` by personality. If the nickname there is not the species name, write a `nickname` event (source "rules", `where: box`). This fixes the log even while item 113 stays open.
  - (c) In `ledger.summary`, show the species name instead of a raw number.
- **Items covered:** 113, 128, 168, 185, 199, 216, 229, 258 and 272 (their log side), 121 (cast), the `cast_out_of_step` lines after 305, 291 (why the box view looked odd).
- **Size:** S.
- **Needs a test run to confirm?** No for (a) and (c). For (b), one live boxed catch.

### 3. [must] No trainer name is ever recorded (`pipeline/run/recorder.py:407`)
- **Problem:**
  - 0 of 89 trainer `battle_start` events have `trainer`. Every death in a trainer battle says `"trainer": null, "unknown": ["trainer"]`. Bowline "died to Flareon", but whose Flareon is not recorded. The Winona deaths do not name Winona.
  - `ledger.trainer_battles` holds only None names. `segment_index` (rules.py:94-119) needs those names to move the level cap through the Elite Four. With None, `_maybe` falls back to matching the lead species, so after badge 8 the cap can become None (cap_unknown) or skip a step.
  - The cast says "First battle: a fight".
- **Root cause:** `_battle_kind` looks for "X would like to battle" in the text of the call that started the battle (interact or walk_to). That text only appears in the next `battle_turn(advance)` (e000267: "TRAINER MAY would like to battle!"). Nothing fills in the name later.
- **Fix:**
  - (a) In `_derive`: when a `turn` text in an open trainer battle has "would like to battle" and `_battle_data` has no trainer, set it and write a `battle_info {battle_start, trainer}` event. The ledger applies it to `_trainer` and `last_battle`, and `_shot_data` and `_cause` pick it up.
  - (b) Better and text-free (general rule): read the opponent trainer id from RAM (`gTrainerBattleOpponent_A`, found by discovery and kept in the profile) and take the name and class from the ROM's trainer table.
- **Items covered:** the cause half of 305. A new item (not in the notes); it affects every death cause and the Elite Four cap.
- **Size:** S for (a), M for (b).
- **Needs a test run to confirm?** No for (a).

### 4. [must] No exp-over-cap number in trainer or double battles (`pipeline/nuzlocke/engine.py:675-711`, `engine.py:754`)
- **Problem:** in the Fortree Gym doubles, Dune and Squall were at the cap (33) with the Exp. Share off. Both were on the field, both gained exp from each KO, both reached 34, and both were benched before Winona. The run was lost with them on the bench. During the battle the result only said "X is at the level cap (33): it must not gain a level". `catch_cap_note`, the one function that computes "this KO gives up to N exp", returns None unless `ledger.battle_kind == "wild"`. The `upto` clause in `after` needs `share` on and a wild foe. So in a trainer battle, single or double, no number appears. The `over_cap` rule_note (e010760, e010800) comes after the fact.
- **Root cause:** the exp bound was written for wild catches only.
- **Fix (general rule):** make `catch_cap_note` work for any battle. Foes: every foe of `enemy_party` still alive. Who gains: the active battlers (both of ours in a double; with the Exp. Share on, everyone). Rows: "Dune (Lv. 33, cap 33, 120 exp to the next) gains up to N from KO-ing Pidgeot: it would pass the cap". Return it in the result of the call that starts a battle and in `battle_preview`. This only informs, so it respects rule 1. A pre-battle view in `boss_info` would use the same helper (another auditor's area).
  - While you are there: the `over_cap` list (engine.py:663) counts dead members and still runs after `run_end` (e011222 lists dead Buoy and Bollard). Leave out the dead and stop after `run_over`.
- **Items covered:** 300, 306 (and 106's family).
- **Size:** M.
- **Needs a test run to confirm?** Yes, one: check the split of double-battle exp against the logged Fortree battle (levels at e010760).

### 5. [must] A gift that goes to the PC is not logged at all (`pipeline/nuzlocke/engine.py:1141`)
- **Problem:** Castform "Doldrums" (the Weather Institute gift) went to BOX1 with the party full. The log has only `nickname` e008914 with `where: box`, and no `gift` event. As a result:
  - the ledger does not own it, and Castform's family is not in `families_caught` (a later wild Castform would be judged "counts" instead of a dupe);
  - no area verdict was written;
  - no rule stops a `pc_withdraw` and its use. D-172's choice (keep it boxed) is enforced only by the player's memory.
- **Root cause:** `_on_gifts` scans `self._ours(after)`, the party only.
- **Fix:** in `after`, treat a `nickname` event in `events` whose personality the ledger does not own as a gift received into the box. The event carries species and personality; take the level from the PC read. Then judge it like a party gift.
  - **Controller must decide:** a gift whose area is already used is logged `counts: false, why: "area already used"`, but it stays usable. D-172 chose the strict reading for this run. If that is the rule, the gift event should carry `usable: false`, and `pc_withdraw`, `unbench` and `choose_party` should refuse it (rule enforcement, allowed under rule 1). This needs a general ruling, logged in the decision log.
  - The game's script gives Castform with no Yes/No, so "a stop before it is taken" cannot exist there. The tool's result should at least name the gift and its verdict.
- **Items covered:** 273 (gift part), D-172.
- **Size:** S, plus S for the `usable` rule if ruled.
- **Needs a test run to confirm?** No.

### 6. [must] A scripted loan was logged as a gift and spent Petalburg's encounter (`pipeline/nuzlocke/engine.py:1132-1162`)
- **Problem:** in Wally's catching scene the game puts a lent Zigzagoon (Lv 7, "Zigzagoon") in place of the party: e000587 `party_change` added Zigzagoon and removed Bowline in the same `interact`. e000588 wrote `gift ... "counts": true, "why": "gift uses the area's encounter"` for petalburg-city. At e000594 the party came back. The ledger has had Petalburg City's encounter marked used ever since, and a phantom "Zigzagoon" sits in the cast as "benched".
- **Root cause:** every party Pokémon the ledger does not own counts as a gift. The check ignores that owned members vanished in the same call.
- **Fix (general rule: a gift adds to the party, a loan swaps it):** when an owned party member from `before` is missing from `after` with no PC tool and no death, the new Pokémon are a temporary party. Write a `rule_note temporary_party` instead of a gift. Write gifts only when no owned member left.
- **Items covered:** a new item. Also check whether Petalburg's water or rod encounter was then refused in tides-04.
- **Size:** S.
- **Needs a test run to confirm?** No. The log shows it.

### 7. [should] Deaths inside `grind` lose their cause (`pipeline/exec/grind.py`, interrupted path; seen through `recorder.py:685,697`)
- **Problem:** Breakwater's death e009231 has `cause: {battle: wild, unknown: [opponent, move]}, cause_event: null`. The grind result e009198 (interrupted/run_failed) carried "Wild Masquerain used Bubble Beam! ... Breakwater fainted!" in its hint, but no `faint` event. The engine waited (engine.py:612-614) and wrote the death only at the battle's end, with no evidence. The comic writer knows the cause only from the player's narration.
- **Root cause:** grind's stop inside a battle does not hand back the battle actor's `new_events` (hits, faint) the way `battle_turn` does. The recorder reads only `out["new_events"]`.
- **Fix:** grind's stop paths return the actor's `new_events` from the last battle step, so the recorder logs the `faint` with its hit. This is the exec auditor's code; I flag it here for its effect on the log.
- **Items covered:** 271 (log side), 301.
- **Size:** S.
- **Needs a test run to confirm?** Check in code which grind exits drop them.

### 8. [should] `take_item` is refused on the dead, so held items are buried (`pipeline/nuzlocke/engine.py:329-334`)
- **Problem:** Driftwood's Potion was buried with him. The engine refuses give/take with "items are not given to or taken from a fallen Pokémon". `rules.yaml` and the decision log have no such rule (it came with the menu driver, deda8e3), and the bury check (engine.py:863-894) says nothing about the item.
- **Root cause:** a refusal that no rule backs. This breaks rule 1 ("refusing something no rule forbids").
- **Fix:** allow `take_item` on a dead Pokémon (nothing in the rules forbids it). `bury`'s check or result says "Driftwood holds a Potion: take_item first" before it moves the Pokémon. If the user wants "the dead keep their items", that becomes a rules.yaml key.
- **Items covered:** 247.
- **Size:** S.
- **Needs a test run to confirm?** No.

### 9. [should] What the run learns from questions is lost; the ROM wiki is never read (`pipeline/run/ask.py:63-98`)
- **Problem:**
  - q003 to q007 (the Dock NPC at shipyard 1F (5,5), the Mauville switch order, the Meteor Falls trigger tile (14,18), the Lavaridge geyser offset of item 239, the Fortree gate routes) were solved by the controller and never recorded with `user_answer`. The log has 7 `user_help` events and 1 `user_answer` (q002, a battle ruling filed as a puzzle on the Dewford page: item 149). Those questions stay open in the log for good.
  - Nothing in `pipeline/` reads `wiki/wiki/areas/*.md` back (grep: no reader). A later run of this ROM meets the same walls with no hint.
- **Root cause:** answers are recorded only when the player calls `user_answer` with the user's words. The wiki is write-only.
- **Fix:**
  - (a) The guide says every answer to a qid, from the user or the controller, is recorded with `user_answer` (the controller hands the text to the player).
  - (b) `area_info` returns the bullet lines of that area's wiki page as `notes`.
  - (c) The `ask_user` kind (puzzle, rules, other) already decides the page. Item 149 was the player's default kind; the guide could say "a battle ruling is `rules`".
- **Items covered:** q003 to q007, 149, the knowledge side of 161/162/178/217/239/293.
- **Size:** S.
- **Needs a test run to confirm?** No.

### 10. [should] The player cannot read back what happened (rule 3; full design below)
- **Problem:** no `nuz` tool returns the run's history or notes the player left. A fresh agent sees only `get_state`, `team`, `pc`, and the area-by-area `area_info`. tides-04 stretch 20 lost the fight that killed Kelp and Undertow from the player's own report (item 292). The facts were in the log (e010028-e010050), but no tool showed them to the next player or to the controller. Item 196 (the controller guessed the resume screen wrong) is the same gap.
- **Fix:** a `recap` read tool plus `narrate(kind="note", topic=...)`. See "Knowledge and notes" below.
- **Items covered:** 292, 196, and the user's third rule.
- **Size:** M.

### 11. [nice] check-log is blind to the gaps that hurt the comic writer most (`pipeline/run/check_log.py:63-81`)
- **Problem:** tides-04 shows "15 gaps", but 17 unnamed members, 89 nameless trainer battles and one death with no cause event (e009231) are not flagged. The KO and faint events mark the trainer as `unknown`, which `_present` accepts.
- **Fix:** add three gap kinds:
  - `missing_nickname`: a catch or gift whose cast member has no name at the end of the log;
  - `missing_trainer`: a trainer `battle_start` with no name by its `battle_end`;
  - `death_without_cause`: `cause_event` null.
- **Items covered:** 121's family.
- **Size:** S.

### 12. [nice] The cast's death line is a Python dict (`pipeline/run/cast.py:153`)
- **Problem:** `f"Died: {d.get('cause')}"` writes "Died: {'battle': 'trainer', 'trainer': None, ...}" into the comic writer's moments.
- **Fix:** format it from the cause, for example "Fell to Foe Altaria's Dragon Breath (Winona)".
- **Size:** S.

### 13. [nice] Hack-version constants in the rules code (`pipeline/nuzlocke/candies.py:7`, `pipeline/run/recorder.py:407,804-809`, `pipeline/battle/actor.py:1015`)
- **Problem:**
  - `CANDY_EXP` is copied from expansion 1.9.3's `sExpCandyExperienceTable`. Another expansion version or another hack with changed candies would get wrong refusals.
  - The battle texts "would like to battle", "got away safely", "defeated", "for winning" and "is evolving" are English vanilla strings.
- **Fix (general rule):** read the candy table from the ROM (extraction, like items.json), or store it in the profile. Keep the strings in the profile's text set, so a hack that changes them is fixed in data, not code.
- **Size:** S.

---

## Tools stay tools
- **Finding 8:** `take_item` on the dead is refused with no rule behind it. That is the only refusal in my area that no rule backs.
- **Checked and fine** (each enforces a rule, or warns and lets the player confirm):
  - `heal_at_center` with a dead member (the nurse would revive it), dead leads, the graveyard box rules;
  - bench only over the cap, with `force=True` plus a reason as the way out;
  - Rare and Exp. Candy over the cap, with `allow_over_cap`;
  - `encounter_at_risk` (a warning, confirm=True);
  - `catch_cap_note` ("Your call: catching is still allowed");
  - the watchdog hint (advice only).
- **Finding 4** is the opposite problem: a missing fact the player needed in order to decide, not a decision taken for it.
- No code in my area picks a move, a lead, a route or a fight.

## ROM independence
- **Finding 13:** the candy exp table and English battle strings live in code.
- **Finding 3(b)** and **finding 1(a)** move identity from text to RAM and tables, which is general.
- **Checked, no hack-specific values found:** map ids, species, flags and trainer names in `pipeline/nuzlocke` and `pipeline/run`. `TEMP_FLAGS = 0x20` and the Shedinja copy rule are Gen 3 engine facts. Pocket names come from the bag reader. Areas, segments and caps come from `extracted/`.

## Knowledge and notes (the user's third rule, in depth)

**What the event log already holds that a new player could use at the start of a stretch:**
- **Party now and its history:** `party_change`, `pc_deposit`/`pc_withdraw`, `catch`/`gift` (species, level, nature, moves), and `state.json` (party, `team` block, `pc` counts, graveyard). Nicknames are missing for boxed catches (finding 2) and species after evolutions (finding 1).
- **Deaths with cause:** `death` events with `cause` {battle, attacker species, move, lost_battle} and `cause_event` pointing at the `faint` with the hit and its text. All 16 tides-04 deaths are there, the 4 after the white-out included (305 is fine). Trainer names are missing (finding 3), and one grind death has no cause (finding 7).
- **Beaten trainers:** `battle_start` kind trainer plus `battle_end` outcome won (and the ledger's `trainer_battles`). They cannot be named today (finding 3); only map and position tell them apart.
- **Areas used:** the `encounter` events with `uses_area`, and gifts with `counts`. The ledger folds them into `areas_used` (area key -> event id). `area_info` shows used/unused for one area at a time; no tool lists them all. `state.json` holds only the count (27).
- **Badges, cap, money, bag:** `badge` events with `new_cap`, and `state.json`.
- **Lessons and plans:** only in `narration` (20 in tides-04) and in the free-text `reason` of `decision` events (1015). The narration does carry lessons: e009233 "My mistake: grinding a hurt lead against a field with a Water move in it", e006769 the Flannery plan, e009354 the Winona plan ("Altaria's Dragon Dance must be stopped before it starts"; that is exactly what lost the run, written two stretches before).

**Which tools let the player read it:** none for history. `get_state` gives position and party, with no ledger summary. `team`, `pc` and `bag` give the present. `area_info(area)` gives one area's used flag and `used_by` event id. `help("rules")` gives the rules. No tool returns "what happened so far", the dead with their causes, a list of used areas, the beaten trainers, or the player's own past narration.

**`narrate`:**
- `[speak]`, mcp_server.py:937, recorder.py:603. It writes a `narration` event {text, mood} with the position. It is for "the comic writer and the UI": story moments, plans, reactions.
- It goes only to `events.jsonl`. The player cannot read its past narration through any tool. A fresh agent starts blind, and the controller writes a resume note by hand (item 196 shows that going wrong).

**Is there a per-run notes or lessons file?** No. `run.md` holds 4 lines of metadata. Per ROM, `wiki/wiki/areas/<area>.md` gets `user_answer` lines (one page so far, Dewford, with a battle ruling), and nothing reads it (finding 9).

**The smallest addition, with no new store.** The log, the ledger and `narrate` already exist.
1. **`narrate(text, mood=None, kind="story", topic=None)`.** `kind` is "story" (today's use) or "note" (a note to self: a plan, a lesson, a warning for later). `topic` is an optional short key, such as "winona-plan" or "grind-rule". A later note with the same topic replaces the earlier one in the read-back, while the log keeps both. That gives the player a scratch board it can update, on an append-only log. About 5 lines in recorder.py and mcp_server.py.
2. **One read tool, `recap(notes=20)`** in the `[look]` group, built on the engine's ledger, which is already folded, plus one pass over the log. It returns:
   - the party and the PC by name;
   - the dead, each with one line from its cause ("Bowline, Lv 29, Foe Flareon's Trop Kick, Lavaridge Gym");
   - the used areas by name, and the families caught;
   - badges, cap, and the next boss;
   - the beaten trainers by name (needs finding 3);
   - open `ask_user` questions with no `user_answer`;
   - the newest note per topic, then the last N untopiced notes and story narrations;
   - the last event id, so the next `recap` can ask "since".

   About 60-80 lines in lookups.py (like `team` or `pc`) plus a tool stub. The guide says "a new stretch starts with `recap`; before you stop, leave notes with `narrate(kind="note")`".

**Why this is smaller than a notes file:** a separate `notes.md` per run needs a write tool, a read tool, atomic writes and a new file format, and still needs a recap of the log's facts (dead, areas, trainers), because notes alone do not show them. The log route adds one parameter and one read tool, reuses the ledger fold the engine keeps anyway, and stays in time order with the events the notes talk about.

**Where knowledge goes:**
- **Per run** (true only for this run: "Doldrums stays boxed", "Exp. Share off while Dune is at the cap", plans): `narrate(kind="note")` in the run's log, read back by `recap`.
- **Per ROM** (true for every run of this ROM: a gate's script tile, a door that needs a prompt, the geyser offset, an NPC's place, a trainer's held items): the ROM wiki `roms/<rom-id>/wiki/wiki/areas/<area>.md`, the same page `user_answer` writes, read back by `area_info` as `notes` (finding 9). The smallest writer: `narrate(kind="note", topic=..., rom=True)` also appends the line to the area page through `ask._area_page`. Or the controller promotes run notes after a stretch; the auto-memory "per-ROM lessons tagged" points that way. Facts the tools can compute from the ROM (gates, holes, triggers) belong in extraction, not in notes. Notes are for what nobody has extracted yet.

**Would player notes pollute the comic writer's log?** Untagged, yes. Working notes such as "walk_to (13,39) works, (17,37) does not" or "q006 route: ..." are not story. Tagged with `kind: "note"`, they help: the writer filters by `kind`. Lessons and plans are good inner-voice material (Breakwater's "my mistake"; the Winona plan that named the danger and then lost to it). Keep `narration` as the one event type with `kind` inside, so old logs read as "story".

---

## Items in my area, explained without a fault
- **291:** Spindrift was not caught before the Poké Balls. `balls_received` is e000319, and the Route 103 encounter e000376 is `verdict: counts` (catch e000398). The death count the tools hold is 16 (`state.json` `nuzlocke.dead`, 16 `death` events) and is right: 12 in the graveyard box plus the 4 who fell at the white-out. The notes' "15 dead" is the miscount. (The box view looked odd because 4 of the names are personality numbers; that is finding 2.)
- **305:** the four who fell to Altaria are in the log with cause (e011178, e011194, e011206, e011219, the last with `lost_battle: true`). They are in the ledger's dead list and are `dead` in the cast. Missing: the trainer name (finding 3), and Bollard's and Sandpiper's names in the cast (finding 2).
- **Static encounters:** they count under `static_and_gift_count: true`. The method is "static" only from `interact`. A static battle started by `advance_dialog`, `choose` or `answer_prompt` gets "unknown", which does no harm while `separate_fishing_surf` is false (with true, "unknown" blocks every slot: it fails closed). The Kecleon that fled from the Devon Scope with no battle correctly left Fortree unused. No fault.
- **Benching:** `bench` refuses below the cap unless `force` is given, and `unbench` refuses while over the cap. The rule worked. The loss came from the missing exp number (finding 4), not from the bench.

## Items in my area I could not explain
- **257** (`move_learned` slot field wrong) and **98** (`forgot: null`): the event content comes from the learn_move actor, which I did not read. The log side would be fixed the same way as finding 1(a) (compare `moves` before and after).
- Whether Petalburg City's `area_used` (finding 6) ever refused an encounter in tides-04. I did not search the log for it.

## Lean
- **engine.py:561-564** (4 lines): the `catch` branch of the `nickname_missing` note never runs live. Move it into `_on_battle_end` (finding 2) rather than keeping two places. `ledger.unnamed` (ledger.py:34, 109-110) then starts working; today it is always empty.
- **recorder.py:706-710** (5 lines): the name-resolve fallback is dead for actor events, because the key is always present. Replace it with the party diff (finding 1).
- **engine.py:677-707 and engine.py:748-776** (about 30 lines): two copies of the exp-bound setup (bag read, `exp_gen`, `exp_bonus`, `exp_estimate`). Merge them into one helper when doing finding 4.
- **events.py:31-42** (`open`, `close`, `__enter__`, `__exit__`, 12 lines): they do nothing but `mkdir`. Kept, as `recover` uses the `with` form. Not worth touching.

What I did not check: lookups.py line by line (only its rules-related blocks), and grind.py's exits beyond the result keys. Risk: findings 2 and 6 mean the tides-04 ledger counts one area too many (Petalburg) and does not know Doldrums. Any tool reading that ledger in a resumed run inherits both.
