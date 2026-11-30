# Audit 2: field menus and field actions

Area: field menus and field actions.
- Read fully: `pipeline/exec/menus.py`, `items.py`, `naming.py`, `pc.py`, `mart.py`, `grind.py`, `dialogue.py`, `save.py`, `fishing.py`, `hatch.py`, `status.py`, `result.py`, `pipeline/battle/catch.py`.
- Read in part: `pipeline/exec/field.py` (find_encounter, `_pace_pair`), `pipeline/state/reader.py` (mode, `prompt_open`, text), `pipeline/nuzlocke/engine.py` (grind, PC and item checks, `area_key`, `_grind_unused`), `pipeline/battle/actor.py` 1085-1117, `pipeline/world/behaviors.py` constants.
- Not read: `pipeline/state/bag.py`, `storage.py`, `pokemon.py`, `slots.py` (no item points at them), `travel.py`, `navigator.py` (another auditor's area).
- ROM checks (read-only, from the ROM file): the party submenu table at 0x0869ECF0, and the tile attribute table at 0x086994FC.
- `docs/live-run-notes.md` items 113 to 306 read in full. Decisions D-148 (grind order, line 1714), D-171, D-173 read.

## Findings

### 1. [must] The party submenu is not recognised when the Pokémon knows a field move (`pipeline/exec/menus.py:113-134`, used at `:155`)
- **What this is:** `party_order`, `take_item`, `give_item` open a slot's submenu and wait for `screen() == "party_submenu"`.
- **Problem:** the wait fails for any Pokémon that knows a field move (Rock Smash, Cut, ...). It fails with menu_desync "open the slot's submenu: pressed A 1x". The swap works only "the other way round", because then slot A is a Pokémon without a field move. `grind` calls `party_order` and stops the same way. Its `restore()` then leaves the party order changed.
- **Root cause, proven from the ROM:** the live ids were `[0,35,1,2,8,32,7]`. The ROM table at 0x0869ECF0 has 33 real `{text, func}` entries (ids 0 to 32). From index 33 on it holds other data (`0x70100, 0x7000f`, ...). Id 35 is `MENU_FIELD_MOVES (33) + FIELD_MOVE_ROCK_SMASH (2)`. In expansion the game draws a field move's label from the move name, not from this table. So `text_at(35)` returns None, and `entries()` raises "action ids do not index the ROM table". Then `_lists_as` is False, `screen()` says `party_menu`, and the wait times out. The facts in the live hint print `ids` instead of `entries`, which proves the decode failed.
- **Fix (general rule):** in `entries("party_submenu")`, take an id at or past the table's end (the first index whose entry is not a valid `{ROM text, Thumb func}`) as a field-move entry with the label `"<field move>"`. Then the menu is still recognised, and SWITCH, ITEM and CANCEL are still picked by their text. The CANCEL-last check and the window-height check stay as they are. Optional: decode the real name from the ROM's field-move table. Add one test with a 7-entry submenu that has a field-move id.
- **Items:** 198, 241, 252, 275, 284, 304. Likely also 288 (take_item, same submenu path: check that its Pokémon knew a field move). Also part of 234 (grind's own party_order fix failed), 189 and 301 (order left changed).
- **Size:** S (about 15 lines plus a test). **Test run:** one `party_order` with a Rock Smash user as slot A.

### 2. [must] `nickname` after a catch with a full party stops on the game's "sent to PC" message (`pipeline/exec/naming.py:266-268`)
- **Problem:** with six in the party, the name is taken and the game shows "X was transferred to SOMEONE'S PC.". The tool returns interrupted/menu_desync "the keyboard is still open after OK". `advance_dialog` then refuses with naming_keyboard. It costs two hand A presses every time.
- **Root cause:** in the vanilla and expansion `naming_screen.c` (`MainState_PressedOKButton`), when the template is the caught-Pokémon one and the party is full, the game shows the sent-to-PC message INSIDE the naming screen. It then waits for A (`MainState_WaitSentToPCMessage`), and only after that does it fade out. While it waits, callback2 is still the naming screen, so `on_keyboard()` stays true. `dialogue.py:117` reads the same thing as "keyboard open".
- **Fix (general rule, game code not hack data):** after `confirm`, if the keyboard is still open and the party count is 6 and the keyboard names a Pokémon: wait for the text printer to finish, then press A (up to 2 times) until callback2 leaves the naming screen. The readback (`_find_named` already searches the PC) stays.
- **Items:** 113, 128, 168, 185, 199, 216, 229, 258, 272 (nine reports, about 20 hand presses).
- **Size:** S. **Test run:** one catch with a full party.

### 3. [must] `prompt_open` is true with no prompt on screen: Match Calls, boat scenes and trainers' closing lines (`pipeline/state/reader.py:231-236, 257`)
- **Problem:** `prompt_open` only checks that the window at `sMenu.windowId` is allocated. `sMenu` is never cleared, so the id stays from the last menu. Any later window that gets the same id makes the check true: a Match Call box, the boat cutscene, a battle's message window. Then `advance_dialog` returns choice_prompt (it never presses A on a "prompt"), `choose` and `answer_prompt` see a yes/no that is not there, and `travel_to` and `find_encounter` refuse.
- **Root cause:** reader.py:257 `prompt_open = bool(win_idx >= 0 and res2[win_idx][0] != 0xFF)`. It does not check the window's shape against the menu.
- **Fix (general rule):** prompt_open also needs the window's height to equal 2 tiles per sMenu entry (`height == 2 * (max - min + 1)`), as `MenuDriver.screen()` and `hatch.scene()` already require. It also needs the window to be narrower than the message box (width < 20 tiles; the bytes are already in `res2[win_idx]`). With prompt_open false, `advance_dialog` presses A through a Match Call by itself: no text means no new lines, and well under the 20-press stall limit.
- **Items:** 99, 117, 123, 124, 157, 173, 206, 223, 259, 260, 269, 273 (the grunt's line), 279.
- **Size:** S. **Test run:** dump `sMenu` and `gWindows[windowId]` once during a Match Call and once on a trainer's closing line, to confirm the shape check rejects both.

### 4. [must] `find_encounter` does not know sand, ash or footprint tiles; walking "avoids grass" over them (`pipeline/exec/field.py:18`, `pipeline/world/behaviors.py:141`)
- **Problem:** "no_encounter_tiles" on Route 106 (sand), Dewford, the Route 111 desert and Route 113's ash. Then the hints point from map to map and back. The walk tools also say "grass avoided" while ash and brown-field tiles start battles.
- **Root cause, proven from the ROM:** `LAND_ENCOUNTER` is a hand list: tall grass, long grass, cave, indoor. The game decides with `sTileBitAttributes[behavior] & TILE_FLAG_HAS_ENCOUNTERS`. Seaglass's table (0x086994FC, one byte per behaviour, bit 0 = encounters, bit 1 = surfable) sets bit 0 for 0x02, 0x03, 0x05, 0x06 (DEEP_SAND), 0x08, 0x0B, 0x22, 0x24 (ASHGRASS), 0x25 (FOOTPRINTS, desert sand), 0x2A, and for the water tiles. Three land kinds that give encounters are missing from the code. `is_tall_grass` (used to avoid grass) has the same gap.
- **Fix (general rule):** add a discovery or extract step that finds `sTileBitAttributes` in the ROM (a pattern search or the literal used by `MetatileBehavior_IsEncounterTile`). Store the byte table in the profile. Then land encounter = bit0 and not bit1, water = bit0 and bit1. Use it in `find_encounter`, `_pace_pair` and the avoid-grass cost. Remove the hand lists.
- **Items:** 125, 136, 180, 201, 213, the desert part of 251. It also fixes `grind` in those areas.
- **Size:** M (discovery about 60 lines, use sites about 10). **Test run:** none for the table (it is in the ROM). One `find_encounter` on Route 106 sand to check.

### 5. [must, user decision] `grind` plays the game for the player; cut it down to a tool (`pipeline/exec/grind.py`, whole file, 752 lines)
- **What it does now:** it picks a "method" (Exp. Share on with the strongest member in front, then off with the weakest in front). It turns the Exp. Share on and off. It reorders the party (`:571-577`). It picks the move (`:728`). It decides when to switch and to whom (`:690-719`). It decides when to run (`:708-715`), when HP is "low" (40%, `:562`) and when to stop. Then it tries to put everything back (`:381-407`).
- **Problem (live cases):** it led a battle with Breakwater at 68/92 into a route with a super-effective move. The run failed and she died (271). It switched Sandpiper in, who took heavy damage (301). It stopped with "low_hp" at 93/93 and 99/99 (234, 251). It left the party order changed (154, 189, 301). It ignored `slots` with the share off and led with Bowline (139). It drained the lead's PP (154). Each of these is a play choice made in tool code, which breaks rule 1, and each has gone wrong at least once. D-173 names "`grind` leading with a hurt Pokémon" as one cause of the loss.
- **Tool part (keep):** loop `find_encounter("land", purpose="grind")` on a used area (the rule check stays). Fight each wild battle with the active Pokémon. Enforce the level cap: run before a KO that would take anyone over it (the projection in `_would_pass`, `exp_estimate`, `exp_bonus`). Report per battle: exp gained, HP and PP left, exp_per_battle, battles_to_target.
- **Play part (move to the player):** who leads (the player sets the order with `party_order` before the call). The Exp. Share setting (the player sets it). Switching (never inside grind). When to heal (the player's call). The choice of candies (`use_item` already has the engine's cap check).
- **The smallest safe loop:** `grind(max_battles, min_hp_pct, move=None)`.
  - Before each battle, stop and hand back if the active lead is under the player's `min_hp_pct`. This carries out the player's own threshold.
  - In battle, stop at once and hand back (no run, no switch) when the preview shows a foe hit can KO the active Pokémon or its damage is unknown. The player then plays that turn. Give the reason as `lead_in_danger` with the move named.
  - Use `move` if the player named one. Otherwise use the strongest damaging move with PP from the preview. This is a mechanical default, and the parameter lets the player override it.
  - Stop on any status, prompt, trainer, cap or no-PP. The order is never changed, so nothing needs restoring.
- **Deletes:** method 3 and method 4, `strongest`, `trainee`, `no_lead`, `_capped_stop` and its long hint, `switch_to` and `can_take`, `restore`, `swaps`, `set_share`, the candy planner use (keep `_candy_plan` only if you want it as a "candy_plan" fact in the result). Rough size: 752 lines down to about 250. `tests/test_grind.py` (929 lines, 73 tests) shrinks with it.
- **Decision needed:** D-148 (decision-log line 1714) is the user's ruling on the four-method order. Cutting grind supersedes it, so the user must say yes. Log it as a new D-entry.
- **Items:** 139, 154, 189, 234, 251, 271, 301, and 97 (old). Findings 6 to 8 are only needed if grind is NOT cut.
- **Size:** L as a diff, but mostly deletion. **Test run:** one grind on a used route.

### 6. [should; gone if 5 is done] grind calls a full-HP lead "low_hp" when a foe move's damage is unknown (`pipeline/exec/grind.py:137-138, 714`)
- **Problem:** Magnitude (damage "unknown") makes `one_shot` True. No switch-in qualifies, so grind runs and reports `interrupted/low_hp: Dune is in danger` at 93/93 and 99/99.
- **Root cause:** an unknown damage row counts as a KO. That is the safe side, but the stop reason says low HP.
- **Fix:** report `lead_in_danger` (or `damage_unknown`) and name the move and the foe. Do not call it low_hp.
- **Items:** 234, 251. **Size:** S.

### 7. [should; gone if 5 is done] grind's `restore` reads the party order while a battle is still open (`pipeline/exec/grind.py:381-407`)
- **Problem:** grind stopped inside a battle and reported `restored.party_order: true`. Its `fix` named party_order(0,1), but the order was changed after the battle (154).
- **Root cause:** the order read inside a battle (`pers_now()`) is not the order after the battle. The game rewrites `gPlayerParty` order when the battle ends and puts the switched-in battler in front. So "restored" is judged on a stale order. When restore runs in the overworld, it calls party_order, which fails on field-move Pokémon (finding 1).
- **Fix:** when not in the overworld, report `party_order: "unknown until the battle ends"`, never true.
- **Items:** 154, 189, 301 (with finding 1). **Size:** S. **Test run:** confirm the end-of-battle reorder once (switch in a wild battle, read the party before and after).

### 8. [should; also applies to a cut-down grind] grind does not count a won battle that ends on a prompt (`pipeline/exec/grind.py:660-661, 594`)
- **Problem:** "battles: 0 after a won battle that ended on a move-learn prompt" (251).
- **Root cause:** `_grind_battle` returns early on any non-`turn` result (learn_move, evolution) before `state["battles"] += 1`.
- **Fix:** count the battle when the foe's HP is 0 or the result carries a win, then return the hand-over.
- **Items:** 251. **Size:** S.

### 9. [must] grind and `find_encounter(purpose="grind")` refuse a map with no wild encounters as "unused" (`pipeline/nuzlocke/engine.py:1009-1014`, `area_key` at `:100-106`)
- **Problem:** grind in Lavaridge (no encounter method at all) gave rule_blocked "area unused" (235).
- **Root cause:** `area_key` returns a key (the area, or `map:g.n`) whether or not the map has a wild table for the method. `_grind_unused` then sees "not used" and refuses. That refuses something no rule forbids (rule 1).
- **Fix (general rule):** `_grind_unused` returns None when the area's extracted tables (`by_map`) have no table for that method. A map with no encounters cannot be spent. `find_encounter` then says no_encounter_tiles honestly.
- **Items:** 235. **Size:** S.

### 10. [should] `buy` goes to the nearest mart, not one that sells the item (`pipeline/exec/mart.py:213-214`)
- **Problem:** `buy("Super Potion")` in Lavaridge walked into the Herb Shop, then not_sold_here (237).
- **Root cause:** `travel_to("mart")` ignores `iid`. The item check (`_clerks`) runs only after arriving.
- **Fix (general rule):** when not in a mart, build the target list from `script_events.json` shops whose items include `iid` (`_clerks` already does this per map) and travel to the nearest of those maps. If none, refuse before walking with not_sold_anywhere.
- **Items:** 237 (first half). 262 is probably right (that shop may not sell it). **Size:** S.

### 11. [must] A reach step that opened a menu or prompt and then failed leaves it open (`pipeline/exec/mart.py:246-247`, `pipeline/exec/pc.py:403-404`, runner `items.py:96-98`)
- **Problem:** `buy("Energy Root")` returned no_clerk_menu with the BUY menu left open (237).
- **Root cause:** `_reach_clerk` and `_reach_pc` find the menu by an English regex on the text (`serve|help you`, `\bpc\b`). The Herb Shop clerk's greeting does not match, so they return a failure result. `_goal_run` backs out with B only on a MenuError, not when `reach` returns a result. So the open menu stays. The regex is also text-specific (rule 2).
- **Fix (general rule):** recognise the menus by their own reads: `mart_screen() == "clerk_menu"` (entry count equals the discovered table and the texts match) and `pc_screen() == "pc_menu"`. Whenever reach fails after a press, call `back_to_overworld()` (B only).
- **Items:** 237 (second half). **Size:** S.

### 12. [should] `use_item(TM)` reports the TM count before the game spends it (`pipeline/exec/items.py:459-465, 474`; `field_learn_move` `:516-667`)
- **Problem:** TM39: qty before 1, after 1, though the TM was used up. The next use said not_in_bag (233).
- **Root cause:** when the Pokémon knows four moves, `use_item` hands over at the learn question and reads the bag then. The game removes the TM only after the move is learned, inside the later `learn_move` call. `field_learn_move` reports no item count and no item event.
- **Fix:** keep the TM record on the executor (as `_learn_allow_evo` is kept) and re-read its bag count in `field_learn_move`'s `finish`. Add `qty` and the `tm_taught` or item event there.
- **Items:** 233. **Size:** S.

### 13. [should] The field `move_learned` event's `slot` is the party slot, and no move slot is given (`pipeline/exec/items.py:632`, also `:724`)
- **Problem:** "HM06 replaced Dune's slot 0, event said 1. TM08 replaced Bollard's slot 2, event said 4" (257). Dune is party slot 0 (logged 1-based as 1) and Bollard party slot 3 (logged as 4). The event has no move-slot field, so readers took `slot` as the move slot.
- **Fix:** add `move_slot` (the index in `after` of the new move) to the event. Keep `slot` and document it as the party slot, or rename it `party_slot` as the PC events do.
- **Items:** 257. **Size:** S.

### 14. [should] `take_item` is refused on a dead Pokémon, and `bury` buries its held item without a word (`pipeline/nuzlocke/engine.py:329-334`, `pipeline/exec/pc.py:578-588`)
- **Problem:** Driftwood's Potion was buried with him (247). The engine refuses `take_item` on the fallen, which no Nuzlocke rule forbids (rule 1).
- **Fix:** allow `take_item` on the dead (keep the `give_item` refusal if you like). Make `bury`'s result (and refusal text) state the held item: "Driftwood holds Potion: take_item first or it goes to the graveyard box with him". Do not take it automatically: that is the player's call.
- **Items:** 247. **Size:** S.

### 15. [should] `bury` / `pc_deposit` walk out through the door they stand on (`pipeline/exec/pc.py:376-397`; cause in the walk tools)
- **Problem:** from a Center's entry tile, `walk_to(stand)` steps back out through the door warp (285). From a gym, `travel_to("pokemon_center")` stops with map_changed at each warp and the PC tool returns that as a failure (274, 299, 182, 236).
- **Root cause:** the same arrival-warp fault as item 127 (walk_to's first step from a warp tile), which is outside my files. `_reach_pc` adds one gap: it returns the first map_changed instead of going on.
- **Fix:** fix 127 in the navigator (other auditor). In `_reach_pc` (and `_reach_clerk`), call `travel_to` again while the result is map_changed and the map actually changed (at most 3 legs). The player's workaround ("walk_to(7,5) first") shows the right first step: off the doormat, away from the warp.
- **Items:** 274, 285, 299, 182, 236; 122 (buy, same shape). **Size:** S here, plus the navigator fix.

### 16. [should] Long dialogue is cut short (`pipeline/state/reader.py:27`, `pipeline/exec/dialogue.py:95-110`)
- **Problem:** the Gym Guide's text stopped with step_budget twice, cut at "The door at the left lead" (267).
- **Root cause (two parts, the first certain from code):**
  - `TEXT_BYTES = 0x100` reads only 256 bytes of `gStringVar4` (the game's buffer is 1000), so a long speech is cut in the result.
  - One multi-page message is a single `gStringVar4` string. Every A press on a later page shows "no new text", so `stalled` climbs to `STALL_PRESSES` (20) on a long speech.
- **Fix:** read 1000 bytes. Count a press as progress when window 0's pixels changed (the reader already reads that buffer, `box_idx`), not only when the string changed.
- **Items:** 267. **Size:** S. **Test run:** that NPC once, to confirm the page count.

### 17. [should] `nickname` refuses a space (`pipeline/exec/naming.py:37`)
- **Problem:** `nickname("Beacon Fire")` gave unsupported_character `[' ']` (200).
- **Root cause:** `char_cells` drops every blank cell (`if ch.strip()`). On the Gen 3 keyboard a blank cell types a space.
- **Fix:** keep the `" "` cells as typeable for the character " ". The buffer check after each A already proves it.
- **Items:** 200. **Size:** S. **Test run:** one name with a space.

### 18. [should] `find_encounter("water")` is refused while the surf bit is unconfirmed (`pipeline/exec/field.py:83-87`)
- **Problem:** not_discovered "surf bit prior not confirmed" on Route 119, though `travel_to` surfs fine (276).
- **Root cause:** `layouts.PlayerAvatar.surf_bit_confirmed` is still false for Seaglass. This is a discovery gap, not a code fault. Walking onto water is a navigator matter (other auditor).
- **Fix:** on a test run, confirm the bit while surfing (`travel_to` already surfs). Or have `travel_to`'s done/surfed leg set the confirmation as evidence: the game is surfing then by its own act.
- **Items:** 276. **Size:** S.

### 19. [nice] `catch` returns unknown_screen when the bag opens again (`pipeline/battle/actor.py:1097-1117`; battle auditor's file)
- **Problem:** after a ball broke free, the result was unknown_screen in mode "bag" with the Balls pocket open (166, 286). A second `catch` worked.
- **Hypothesis:** the action menu's cursor stays on BAG after a throw. An A press meant for a text page landed on the next turn's action menu and opened the bag. `_unknown` handles only mode None with a wait. Mode "bag" goes straight to unknown_screen.
- **Fix:** in `_unknown`, treat mode "bag" during a battle as "the bag is open": back out with B to the action menu and return done/turn. Or find the stray A.
- **Items:** 166, 286. **Test run:** log callback2 and the action cursor around a failed throw.

### 20. [nice] Hard-coded English game text decides menu flow (rule 2) (`mart.py:246`, `pc.py:185, 403`, `items.py:18-21`, `save.py:20-26`, `fishing.py:17-18`)
- **Problem:** a hack with changed wording (or another language) breaks these tools without any error. Finding 11 is one live case.
- **Fix:** where a read of the screen already exists (finding 11), use it. For the rest, read the strings from the ROM at discovery (the `gText_*` pointers the discovery already finds for the PC and the mart) instead of literals. Do this only where a tool breaks, not as a sweep.
- **Size:** S each.

### 21. [nice] Unused `reader` parameter (`pipeline/exec/menus.py:74-76`)
- `MenuDriver.__init__(..., reader=None)` stores `self._reader`, and nothing reads it (grep over `pipeline/` and `tests/`). Delete 2 lines.

## Tools-stay-tools:
- **grind** (finding 5): who leads, the Exp. Share setting, switching, the move choice, when HP is "low", and when to run are all decided in tool code. It should expose the facts (exp per battle, the cap projection, HP and PP, the preview's danger) and stop. The player sets the lead, the share and the threshold.
- **The engine refuses `take_item` on the dead** (finding 14): no rule forbids it. Instead, `bury` should name the held item.
- **The engine refuses grind on a map with no encounters** (finding 9): there is nothing to protect.
- **The `capped_in_party` stop** (grind.py:245-275): it refuses to battle and tells the player to deposit a member. That carries out the cap rule, but the hint writes a whole plan. Gone with finding 5. A cut-down grind just enforces the cap per KO.
- **Checked and fine:** party_order, give_item, take_item, use_item, pc_*, buy and sell carry out the player's choice, and their refusals are rule or safety checks. `status.py` states facts and leaves curing to the player (D-151 ruling). `heal_hint` names cures, not decisions.

## ROM independence:
- No Seaglass map numbers, species, flags or addresses in the files of my area. Addresses come from the profile, and heap structs are found again live (naming `struct_ptr`, bag `context_entries`, `party_actions_addr`).
- **Hand lists that should be read from the ROM:** `LAND_ENCOUNTER` and `WATER_ENCOUNTER` (finding 4; read `sTileBitAttributes`), and the field-move submenu entries (finding 1; read the table's length from the ROM).
- **English text literals** (finding 20): mart and PC menu regexes, the swap and learn words, save texts, fishing texts. These are expansion's texts, not Seaglass's, but a hack can change them.
- `RODS` names "Old Rod", "Good Rod", "Super Rod" (`fishing.py:15`): fine for every Gen 3 base. Could come from items.json by hold or field function. Low priority.

## Knowledge and notes:
- **In my area, runtime facts are not written back, and most do not need to be:**
  - Shop lists come from `script_events.json`.
  - Heap addresses are found again on every call.
  - The facts that would help a later session are profile facts fixed by code or discovery (field-move ids, the tile attribute table, the surf bit), not run learnings.
- **One gap:** `buy`'s live `not_sold_here` (`live_list()` reads what this clerk sells at this badge count) is thrown away. A one-line wiki or area note, "the Lavaridge Herb Shop clerk sells X, Y", would stop the next session's wrong trip. The smallest addition is to put the live list in the result (`sells_now: [...]`) so the player can note it with `narrate`. No new store.
- I did not audit the player's own notes store (`narrate`, wiki). Another auditor covers it.

## Items in my area I could not explain:
- 181: `find_encounter` keeps picking the fenced day-care grass (52,1) on Route 117. `_pace_pair` skips candidates `plan_path` cannot reach, so either `plan_path` finds a path the game does not allow (an elevation or fence tile), or the walk fails after planning. Test: `plan_path` from (47,5) to (52,1) on that map.
- 166 and 286 (catch unknown_screen): hypothesis only (finding 19).
- 267: two candidate causes (finding 16). The page count is not checked.
- 262 (Full Heal not sold at Mauville): probably correct. Check the mart's `script_events` list.
- 97 and 235 (poor estimates): the numbers are honest arithmetic, not a fault.

## Lean:
- `grind.py`: about 500 of 752 lines go if finding 5 is accepted (the methods 3 and 4 machinery, restore, switching, `_capped_stop` and its hint). `tests/test_grind.py` shrinks by about half.
- `menus.py:74-76`: the unused `reader` and `_reader` (2 lines).
- `field.py:18-19` and `behaviors.is_tall_grass`: replaced by the ROM table (finding 4). This removes the hand lists.
- `mart.py:246` and `pc.py:403` regexes: replaced by the existing screen reads (finding 11).
