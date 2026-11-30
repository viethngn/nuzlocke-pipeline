# Audit 4: playing a battle turn and recording it

Area: the battle actor (one battle decision, the presses, the text it reads, the events it writes).

Read fully: `pipeline/battle/actor.py`, `screen.py`, `hits.py`, `learn.py`, `catch.py`, `use_item.py`, `switch.py` (from line 30).
Skimmed: `doubles.py` (every A/B press and every `except`), `pipeline/exec/items.py` 580-740 (field learn and the `slot` field), `pipeline/mcp_server.py` 717-730 (learn_move routing), the tides-04 event log (to confirm texts).
Not read: `hits_doubles.py` (it subclasses `HitTracker`, so findings 2 and 3 reach it as well), `orders.py`, `seats.py`, `choose_party.py`.
Live-run notes 113 to 306 read once in full.

## Findings

### 1. [must] The evolving Pokémon's name is taken from text glued to the page before it (`actor.py:1013-1016`)
- **What this is:** `_evolving_name` runs `(?:what\?\s*)?(.+?) is evolving` on `scr.all_text`, the battle text plus gStringVar4 joined together. A regex search starts at the leftmost match it can find. So on "Marin got ¥220 for winning! What? Bowline is evolving" it returns "Marin got ¥220 for winning! What? Bowline", and on "Breakwater grew to LV. 17! What? Breakwater is evolving" it returns "Breakwater grew to LV. 17! What? Breakwater".
- **Problem:** `_mon_named` finds no Pokémon by that name. So `_evolution_stop` (`actor.py:1056-1082`) returns `packet: null` and saves `_evo` with `from`, `to`, `to_species` and `personality` all null. Everything after that runs on the null `_evo`:
  - the `evolution` event is logged with null fields (`actor.py:1143`). The cast loses the Pokémon (check-log gaps, item 121).
  - the learn prompt that follows has no "is trying to learn" line in `call.lines`, because scene text is never observed outside battle mode (`actor.py:210`). So `_learn_prompt` falls back to `evo["personality"]`, which is null (`actor.py:995`). Result: "mon None", packet null.
  - `_pending_learn` gets `mon: None, moves: []`. So the `move_learned` event that `learn.py:278` writes has `mon: null` and `forgot: null`.
- **Worse case:** when the name is null, the fallback at `actor.py:997-999` picks "the only party member with 4 moves". After a battle that can be a different Pokémon from the learner. The player would then get a packet for the wrong Pokémon and choose a slot from it.
- **Root cause:** the name is parsed from joined pages, and the regex does not stop at a sentence end.
- **Fix (general rule):** pick the party nickname X for which "X is evolving" appears in the flat text, and take the longest when several match. This handles a "." inside a name (such as "Mr. Mime"), and the player's own party is the source of truth. Also drop the 4-move guess when `_evo` exists but its personality is unknown: reporting null is safer than reporting the wrong Pokémon.
- **Items covered:** 115, 121, 140, 174, 205, 215, 256, 273 (and the "mon None" half of 188).
- **Size:** S. Needs a test run? No: unit-test it with the two live strings.

### 2. [must] The hit log subtracts a berry heal from the hit, because the ROM's berry line is not recognised (`hits.py:29-30`)
- **What this is:** `HEAL_RE` knows "restored its hp a little" and "restored hp using its". The ROM prints "Foe Makuhita's Sitrus Berry restored health!" (the event log has it for Heracross, Flareon, Manectric, Vigoroth, Nosepass and Plusle).
- **Problem:** the line matches nothing. It reaches the `elif o is not None` branch and is dropped (`hits.py:241-242`). The move's hit stays open, and `after` keeps moving with each later page (`hits.py:179, 187`). So the hit is closed with the HP after the heal. Makuhita: Peck logged as 18 (the real hit was about 30). Magnitude: logged as 6 (the real hit was 24). Flareon: logged as 38 (the real hit was 56). Item 151 is the same: Headbutt with `hp_before` 7 and `hp_after` 8, damage null.
- **Root cause:** the hand-copied list of ROM heal texts is missing `<name>'s <item> restored health!`.
- **Fix:** add `^(.+?)'s (.+?) restored health` as an item heal with `d=None`. This makes the berry its own residual record and closes the move's hit at the berry page, which is printed before the HP changes. Longer term, see finding 9: build these patterns from the ROM's battle strings.
- **Items covered:** 144, 151, 194, 243.
- **Size:** S. Needs a test run? No: unit-test it with the logged pages.

### 3. [must] A forced switch (Whirlwind, Roar, Dragon Tail) is logged as damage: the old Pokémon's HP minus the new one's (`hits.py:315-323`)
- **Problem:** `_close` reads `hp_after` from `after[tside]`, which is whoever is in that seat now. The log has "Foe Tropius used Whirlwind!" on Sandpiper with `hp_before` 57, `hp_after` 10 and damage 47. The 10 was the HP of the Pokémon dragged in.
- **Root cause:** `o["tpid"]` (the target's personality at the hit) is saved but never compared when the hit closes.
- **Fix (general rule):** when `after[tside].personality != o["tpid"]`, set `hp_after` to None and add `unknown: ["hp"]` plus `target_left: true`. The same rule covers U-turn, Red Card, Eject Button and a voluntary switch. It reaches `FieldHitTracker` through the shared `_close`.
- **Items covered:** 303.
- **Size:** S. Needs a test run? No.

### 4. [must] A '?' line read while it is still printing is taken for a yes/no box (`screen.py:72-83`)
- **What this is:** `is_prompt` calls any line ending in "?" a prompt unless `paging is True`. The profile's evidence for `battle_text_wait` shows a line that is still printing reads `active 1, state 0`, which counts as "not waiting". gDisplayedStringBattle holds the whole string before the printer draws it. So the first read of "Have you no compassion or pity?" sees the final "?" with `paging=False`, and `_on_battle` stops at once with `interrupted/choice_prompt, prompt_kind yes_no` (`actor.py:837-841`).
- **Problem:** the player is told to answer a question that does not exist. `answer_prompt` then refuses it ("unknown_prompt"), and three hand A presses were needed. Item 99's fix (D-? at decision-log line 1951) covered only a line that is already waiting.
- **Root cause:** `printer_paging` collapses three printer states (printing, waiting for A, idle) into one boolean.
- **Fix:** return three states from the printer: printing (active, state not in 1-3), paging (active, state in 1-3), idle (not active). An unknown '?' line is a prompt only when the printer is idle. While it is printing, the phase is `busy` and the loop waits without pressing. Known prompts (PROMPT_KINDS) stay as they are. Supersede the item 99 decision with a new D entry.
- **Items covered:** 173, 223, 260, 273 (grunt line).
- **Size:** S. Needs a test run? Yes. Read the printer bytes at one trainer's closing line and at "Use next POKéMON?" to confirm idle means `active 0`.

### 5. [must] A while the turn is ending lands on the action menu: after a ball, the bag opens and the tool stops at unknown_screen (`actor.py:845-850`, `1084-1118`)
- **Problem:** `_on_battle` presses A on any busy text that is not "What will…". The code already knows this A can land on the next action menu: see the comment at `actor.py:843-844`, and `_move_not_taken` (`actor.py:771-775`) backs out of the move menu that a stray A opened. After `catch`, the action cursor stays on BAG, so the same stray A opens the battle bag. `_on_other` has no case for the bag. It returns `interrupted/unknown_screen` with mode "bag" (item 166: "the Balls pocket still open"). A second `catch` works because `_to_action_menu` backs out of the bag with B, which is exactly what the first call should have done.
- **Root cause:** A is pressed on text without proof that the text is waiting for A. The stray-A recovery covers only the move menu.
- **Fix (two parts, both small):**
  - (a) Root cause: when `battle_text_wait` is verified (it is on Seaglass), press A on busy text only when the printer reads paging (finding 4's states). Otherwise wait. A page that waits for A cannot turn into the action menu between the read and the press.
  - (b) Safety net: in `_on_other`, when `scr.mode == "bag" and self._battle_bag() and call.text_after_move`, call `_to_action_menu` and then `_turn_done`, the same as the move-menu case.
- **Items covered:** 166, 286. The project rule "never press blindly in battle" is also broken here (see the checks section).
- **Size:** S. Needs a test run? Yes. After a broken-free ball, read `gBagPosition` and the action cursor at the stop.

### 6. [must] A wild battle ended by the foe's Whirlwind or Roar is `outcome_unknown` (`actor.py:1157-1182`)
- **Problem:** `_outcome` falls through to "unknown" for a wild battle with no end text. The comment says so: "A wild battle … ended by Roar/Whirlwind … prints nothing". But the move line itself is in `_battle_lines` ("Wild Tropius used Whirlwind!"). The rules engine then cannot tell whether the area was used, and the player saw outcome_unknown.
- **Fix (general rule):** when nothing else matched and the last move line's effect, read from the ROM tables through `self._move_effect`, is the force-switch effect (`EFFECT_ROAR`, `EFFECT_HIT_SWITCH_TARGET`):
  - used by the foe side (by FOE_PREFIXES): `foe_fled`
  - used by our side: `ran`
  - add `ended_by: <move>` either way.
  
  Better long term: discover `gBattleOutcome` (it is not in the profile today) and read the game's own answer.
- **Controller decides:** confirm `foe_fled` for a wild Roar under the Nuzlocke rule (the area is spent).
- **Items covered:** 281 (the run-odds half is a preview gap, not this area).
- **Size:** S. Needs a test run? No.

### 7. [should] learn_move inside an evolution scene: routed to the field tool, and not allowed to finish the scene (`learn.py:121-123`, `actor.py:1022-1025`)
- **Problem:**
  - (a) Item 192: with "Delete a move to make room for Crush Claw?" on screen, `learn_move(1)` returned the field's "question is not open". `mcp_server.py:727` sends the call to the field tool unless `in_evolution_scene()` is true, which needs `cb2 == _evo["cb2"]`. The profile has no `evolution` mode signature. So the scene is known only by the callback2 value read at the "is evolving" stop. If the scene's callback2 differs at the question (init callback versus update callback), the actor loses it.
  - (b) After the hand A opened the forget screen, `learn_move` was called with `cb2 = move_forget`, so `call.evo_mode` stayed None (`learn.py:122`). After the forget A, `_drive` meets the scene's "Poof!" and "learned" pages and does not press. It stopped (unexpected_text, then script_lock), and 4 hand A presses were needed.
- **Fix:**
  - (b) Set `call.evo_mode = "allow"` whenever `_evo` has decision "allow" and either the scene's cb2 or the forget screen is open.
  - (a) Make `in_evolution_scene()` also true when `_pending_learn` came from `_evo` and the screen shows that learn's question text. Also log the callback2 value at the stop and at the question, to settle cb2 drift.
- **Items covered:** 188, 192.
- **Size:** S. Needs a test run? Yes for (a): log both callback2 values at one post-battle evolution with a learn.

### 8. [should] Trainer item use is logged as a "hit" by an unknown side, and the knowledge is lost (`hits.py:209-217`, `32`)
- **Problem:** "LEADER BRAWLY used Super Potion!" matches MOVE_RE. `ITEM_USERS` knows only "You" and "WALLY", so a hit record is written with `move: "Super Potion"`, `source: "move"` and `side: "unknown"`. Three such records are in the tides-04 log (Roxanne's Potion twice, Brawly's Super Potion). This is wrong data for the comic writer. It also throws away the fact that items 152, 231 and 268 ask for (trainers' potions are not foreseen).
- **Root cause:** a move is recognised by sentence shape, not by checking that the name is a move.
- **Fix (general rule):** when `tables.move_id(name)` is None and `tables.item_id(name)` is not None, emit a `trainer_item` event (`{user, item, turn}`) and no hit. This also removes the hack-specific "WALLY". Knowledge: see the Knowledge section.
- **Items covered:** 152, 231, 268 (the logging half).
- **Size:** S. Needs a test run? No.

### 9. [should] Battle text rules are hand-copied English strings, some marked as Seaglass ones (`screen.py:41-44`, `actor.py:58-62`, `hits.py:24-33`)
- **Problem:** `PROMPT_KINDS`, `MOVE_REFUSALS` ("Belch cannot be used! (Seaglass, live)"), `LOST_PATTERNS`, `HEAL_RE` ("ROM heal texts (Seaglass 3.0)"), `ITEM_USERS = ("You", "WALLY")` and `ITEMS` are fixed lists. Finding 2 shows one missing ROM string that quietly corrupted every berry turn. Any other hack's wording, or another language, breaks them the same way.
- **Fix (general rule):** read the battle string table (gBattleStringsTable, expansion STRINGID_*) at extraction. Write the few templates the actor needs into `roms/<id>/extracted` or the profile, with the placeholders turned into regexes. Keep today's lists only as the fallback when the table is not found.
- **Items covered:** the root of 144/194/243 recurring; makes 173-type matches safer.
- **Size:** M. Needs a test run? No.

### 10. [should] The `move_learned` `slot` field is the party slot counted from 1, not the move slot (`pipeline/exec/items.py:632`, `724`)
- **Problem:** the field TM/HM path writes `"slot": learner[0] + 1` (the party index). Dune is party 0 and the event said 1. Bollard is party 3 and the event said 4. The player read it as the move slot. The battle path's event has no slot at all (`actor.py:895`). The two paths write different shapes for one event type.
- **Fix:** rename the field to `party_slot`. Add `move_slot`, the index in `after` that holds the new move. Add the same `move_slot` and `personality` to the actor's `move_learned` (`actor.py:895`, `learn.py:278`). Then the cast also stops needing the nickname (it pairs with finding 1).
- **Items covered:** 257.
- **Size:** S. Needs a test run? No. (The file is outside this area's list. Tell the owner.)

### 11. [should] Each battle_turn returns the whole preview, including every bench member's switch-in rows (`actor.py:377-387`)
- **Problem:** `_turn_done` → `_turn_summary` → `_preview_of`, which returns the full `battle_preview`, so all five bench members' `switch_ins` come back every turn. That costs 8 to 15k tokens per turn. Item 292 says it led to a context cut that lost half a stretch's report.
- **Fix:** battle_turn returns the preview without `switch_ins` and `switch_in`, with a one-line `switch_ins: "battle_preview"` pointer. Alternatively, include them only when the active Pokémon is hurt below a set share, or when the foe changed since the last turn. The player can still decide, because `battle_preview` gives the full rows. This passes rule 1: nothing is hidden, it is one call away.
- **Controller decides:** drop them always, or keep them on foe change.
- **Items covered:** 263, 282, 292.
- **Size:** S. Needs a test run? No.

### 12. [should] A Rollout or Outrage lock that plays several turns hits the 3000-frame limit: failed/timeout (`actor.py:46`, `797-798`)
- **Problem:** `MAX_FRAMES` counts all frames in a call. A locked move plays turns without an action menu, so one call legitimately runs past 3000 frames. Item 184: `failed/timeout` though the battle ended and both foes fainted.
- **Fix:** count frames since the last new text page (reset `call.frames`, or keep a second counter, when `_observe` appends a line). A stuck screen still times out. A turn that is still playing does not.
- **Items covered:** 184.
- **Size:** S. Needs a test run? No.

### 13. [nice] The learn prompt looks for "is trying to learn" only in this call's lines (`actor.py:986`)
- **Problem:** if a call ends between "X is trying to learn Y." and the "Delete a move?" box (for example a bridge error, or a timeout as in finding 12), the next call has no name and the packet is null.
- **Fix:** search `self._battle_lines` after `call.lines`.
- **Items covered:** none observed directly. It makes finding 1's null packets less likely.
- **Size:** S.

### 14. [nice] The `pokedex` and `evolution` screen branches never run on a real ROM (`actor.py:1089`, `1095-1097`)
- **Problem:** no discoverer writes `mode_signatures.pokedex` or `.evolution`. The Seaglass and Emerald profiles have neither, and only `tests/helpers/fake_battle.py` uses them. On a real ROM:
  - a Pokédex registration page after the first catch of a species is unknown, and stops with `unknown_screen` after 120 frames.
  - an evolution is found only by its text.
- **Fix:** add both signatures to a discovery step (cheap: read cb2 at those screens on a test run), or delete the dead branches and say in the docstring that the text is the only test.
- **Items covered:** possibly 286, if that stop was a Dex page.
- **Size:** S. Needs a test run? Yes. Read cb2 at a first-catch Dex page.

### 15. [nice] A failed bench read gives a preview with no switch-in rows and no note (`actor.py:399-407`)
- **Problem:** `_bench` returns `[]` on any exception. The preview then shows no switch-in danger, and nothing says why. Item 246 was a death on a switch-in that the rows did not warn about. An empty list must not look like "nothing to fear".
- **Fix:** return `None` on failure, and have the preview write `switch_ins: {"unknown": "party unreadable"}`.
- **Size:** S.

## Checks the task asked for

**A or B pressed on a screen not positively identified:**
- `actor.py:849`: A on any busy text, not proven to be waiting for A. This is finding 5 (the stray A opens the bag or the move menu).
- `actor.py:1127`: in an evolution scene, A on anything that is not a learn or stop-learning question. The question is found by text and gStringVar4 holds the full string early, so the question is matched before the box appears. That is OK.
- `actor.py:1096`: A on the "pokedex" mode. This never fires on a real ROM (finding 14).
- `actor.py:1151` (cancel: up to 3 B, each after a check for "stopped evolving" or another Pokémon's scene), `use_item.py:183` and `switch.py:204` (A only while the refusal text is still read), and `doubles.py` (every A or B after a seat or phase read-back): all are identified. No other blind press was found.

**`except Exception` that hides a failed read:**
- Most degrade to a marked null: hits "unknown", `packet_note`, `preview_error`.
- Silent ones:
  - `_bench` (finding 15)
  - `_check_new_battle` (`actor.py:1222-1225`): a failed read keeps the last battle's trackers into a new battle, with no note
  - `doubles.py:390` `_dead`: an unreadable ledger means no one is dead, so it leans on the rules engine having checked first
  - `switch.py:53`: null personality, which only skips the "already on the field" check

  None of these is a confirmed fault in the notes.

**What a caller sees when a packet is null:**
- **Evolution:** the player can still choose allow or cancel safely, because the decision does not need the packet. But the event is logged with null fields (finding 1).
- **Learn prompt:** the player gets `move` and can still pick a slot from `team`, and `learn_move` presses by slot. The risk is the 4-move fallback, which can hand over a packet for the WRONG Pokémon (finding 1). Fix that, or the player may act on false data.

## Tools-stay-tools
None found in the actor. What I checked:
- It refuses only game or rule facts: run from a trainer, a move with 0 PP, catching in a trainer battle, an item on a dead Pokémon, unknown prompts.
- It never picks a move, switch-in or target for the player.
- `_name_unread_move` names a cause from evidence and says its source.
- The size cut in finding 11 must keep the rows one call away, not drop them.

## ROM independence
- Finding 9: English battle strings, including comments that mark Seaglass-only texts, and `ITEM_USERS` "WALLY".
- Finding 8: "WALLY".
- Effect names (`EFFECT_EXPLOSION` and others, in `hits.py:39`) are expansion names read from the ROM's move table. That is fine for expansion hacks, but a vanilla-engine hack names effects differently. Keep the lookup going through `tables.move(...).effect_name`, as it does now.
- No map numbers, species or addresses were found in these files.

## Knowledge and notes
- **What the actor sees and logs:** the hit snapshots log the foe's `item` and `ability` per hit (`actor.py:271-273`). The event log keeps them, but nothing writes them back to the per-ROM boss or trainer data, and `boss_info` does not read them.
- **Smallest addition:** a `trainer_item` event (finding 8). Then a small read in `boss_info` and `battle_preview` of the run's event log: "this trainer used: Super Potion x2 (tides-04)". Also "seen: ability X, held Y" from the hit snapshots of battles against the same trainer id.
- **Store:** use the event log the recorder already writes. No new store is needed.
- **Player notes:** not in this area (see `narrate`).

## Items in my area I could not explain
- **143** (KO event effectiveness "normal" after "It's super effective!", Double Kick). Maybe the faint page came before the effectiveness page for a multi-hit move, so the hit closed first. Experiment: log the page order of one multi-hit KO.
- **188/192 (a)**: why `in_evolution_scene()` was false. It needs the cb2 logging in finding 7.
- **240** (walking into a two-trainer double after a geyser): the cause is in the walk tools (`walk_to` stop and the two_trainers check), not the actor. The actor played those doubles fine.
- **132** (`run` right after a battle starts gives not_my_turn): this works as designed (action menu needed). It costs one `advance`. Optional: let `run` or `move` page intro text first.
- **260/273** "advance_dialog would not clear it": that is the field reader's stale `prompt_open`, another area.

## Lean
- `actor.py:1095-1097`: the pokedex branch, 3 lines (and `"evolution"` in line 1089). Unreachable on real profiles. Delete or discover (finding 14).
- `hits.py:32`: `ITEM_USERS`, about 4 lines with its check at 214-215. Replaced by the move-or-item test (finding 8).
- `actor.py:997-999`: the 4-move guess, 3 lines. Delete (finding 1).
- No duplicate helpers found in the files read. `doubles.py` `_bag_back` mirrors `_to_action_menu` for one seat. It is small and deliberate.
