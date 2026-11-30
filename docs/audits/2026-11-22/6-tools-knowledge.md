# Audit 6: the tool layer and the game knowledge

**Area:** the `nuz` tool surface (every tool and its docstring), the playing guide, the lookups behind the look tools, the per-ROM knowledge (extracted data, wiki, hack_features) and how play feeds back into it.

**Read fully:** `pipeline/mcp_server.py`, `pipeline/guide.py`, `docs/live-run-notes.md` items 113 to 306, `pipeline/nuzlocke/lookups.py` lines 118-660 (find, species_info, boss_info, next_boss, find_item, item_info), `pipeline/exec/mart.py` lines 60-250, `pipeline/exec/grind.py` lines 533-752, `pipeline/battle/preview.py` lines 551-765, `pipeline/run/ask.py` (user_answer), decision log D-148 and D-170 to D-173.

**Skimmed:** `pipeline/cli.py`, `pipeline/dev.py` (test cheats, CLI only: fine), `pipeline/exec/travel.py` 20-140, `pipeline/exec/executor.py` 425-470, `pipeline/exec/field.py` 235-290, `pipeline/world/graph.py` 88-165, `pipeline/rom/extract/story.py` 15-30 and 230-260, `trainers.py` 1-40, `places.py` header, `scan.py` 30-50. Per ROM: `hack_features.yaml`, `stories.yaml`, `flag_signature.json`, the keys of `profile.json`, the wiki pages list and `wiki/wiki/areas/dewford-town.md`, and the content of `extracted/*.json` (species, trainers, bosses, items, areas, script_events, world_graph, places), checked by script.

**Not read:** `pipeline/rom/discover/*` beyond grep, `pipeline/rom/tables.py`, `onboard.py`, `doctor.py` beyond grep, the extract steps' internals beyond the lines cited, the ROM, saves and states.

---

## Findings

### 1. [must] No numbers before a battle: the boss and trainer views drop facts the ROM data already has (`pipeline/nuzlocke/lookups.py:460-469`, `pipeline/exec/executor.py:442-445`, `pipeline/mcp_server.py:692`)
- **What this is:** `boss_info` and `next_boss` show the boss team. A `trainer_ahead` stop from the walk tools shows the trainer's team.
- **Problem:** the player went into Brawly with only a guess from the types and underrated Heracross (134). It could not see the bosses' healing items (152, 231, 268, 280). It could not see George's Sitrus Berry (268). Nothing said that beating a double battle would push Dune and Squall over the cap. The run was lost with both of them on the bench (300, 306).
- **Root cause:**
  - `_boss_view` (lookups.py:465-466) keeps only species, level, moves, held item and ability. It drops `ivs`. It never reads the trainer's bag items: `trainers.json` has them (`"items": [Hyper Potion, Hyper Potion]` for Winona 270), but `bosses.json` does not copy them, and no file in `pipeline/` outside `rom/extract` reads `items` from a trainer.
  - `ability` is null for 1874 of the 1876 trainer Pokémon. That means "the game picks it", and the view shows a plain null. It does not show "one of [Own Tempo, Tangled Feet, Contrary]".
  - `_trainer_info` (executor.py:442-445) gives only `"Species Lv"`.
  - `battle_preview` refuses to run outside a battle.
- **Fix (general rule: everything comes from `extracted/` and the ROM tables, nothing per hack):**
  1. `_boss_view`, and the same view inside `_trainer_info`, adds `items` (the trainer's bag, from `trainers.json` by `b["trainer"]`), `ivs`, and for a null ability `ability_one_of` (the species' abilities from `species.json`).
  2. `boss_info(name, vs_party=True)` (or a small `matchup` look tool) builds a `BattleMon` for each foe from the ROM tables: base stats, trainer IVs, EVs 0, level, moves, held item. It runs `preview.battle_preview` for each foe against each party member, and treats an unknown ability as the worst case, as the preview already does for unknown damage. The output stays short: for each foe, its top move against each of ours (maxPct, ko), our top move against it, and who is faster.
  3. With an active run, add an `exp` block: the exp that beating each foe gives, against each member's exp left to the cap. In a double battle, every Pokémon sent out gains exp. The grind code already has `_would_pass` and `exp_estimate`: reuse them.
- **Items covered:** 134, 152, 170 (held berries before battle), 231, 268, 280, 300, 306, and partly 186.
- **Size:** M (view fields: S; matchup: M).
- **Needs a test run?** No for the view fields. Yes, to compare one matchup against the in-battle preview.

### 2. [must] `grind` makes play decisions, and the live evidence shows it costs lives (`pipeline/exec/grind.py:562, 597-607, 690-733`)
- **What this is:** `grind` picks the lead, the move, the switch-in and when to run.
- **Problem:**
  - It led with Breakwater at 68/92 into a route where a foe move could KO her. The run failed and she died (271).
  - It switched Sandpiper in, who dropped to 21/87 (301).
  - With `slots=["Harpoon"]` it never put Harpoon in front. Method 3 led with the strongest member, 84 to 149 battles estimated (139).
  - It stopped "low_hp" at full HP (234, 251). It left the party order changed many times (154, 189, 234, 275), each time through `party_order`, which fails often (198, 252).
- **Root cause:**
  - `strongest()` (600-607) and `trainee()` (597) choose the lead, and the player's `slots` only say who to train, not who leads.
  - `switch_to` (690-705) picks "the strongest safe member" by a fixed 30% rule.
  - Line 708 switches or runs whenever `one_shot(pv)` fires. Line 728 picks the move with the best `expected_pct`.
  - The 40% gate (562) is a fixed heal decision.
  - Every reorder goes through `party_order` (573).
  - D-148 chose this design. D-171 and D-173 came later: the player decides, and the loss traces partly to this.
- **Fix (rule 1):** `grind` only repeats what the player chose. Keep the candies, the cap projection, the used-area rule and every stop. Remove the auto switch, the auto run and the auto lead:
  - On danger (a foe hit or crit can KO the lead, or the damage is unknown), stop with `interrupted/danger` and the battle still open, with the preview attached. The player then switches, runs or fights with `battle_turn`.
  - The lead is party slot 0 as the player set it. If it is not one of `slots`, refuse with nothing pressed and name the `party_order` call to make. Never reorder inside grind.
  - Keep `best damaging move` only as an opt-in (`move="best"`), or take a move slot from the player.
  - This deletes about 80 lines (switch_to, can_take, restore swaps).
- **Items covered:** 139, 154, 189, 234, 251, 271, 275, 301.
- **Size:** M (mostly deletions).
- **Needs a test run?** No for the logic. One test grind to confirm the stop hands back an open battle that `battle_turn` can play.
- **Controller must decide:** this reverses part of D-148. It needs the user's ruling.

### 3. [must] Facts learned in play are never read back, and the player has no notes it can read in a later session (`pipeline/run/ask.py:82-95`, `roms/seaglass-3.0-b9f4d332/hack_features.yaml:36-39`)
- **What this is:** rule 3.
- **What exists:**
  - `user_answer` appends a line to `wiki/wiki/areas/<area>.md` or `rulings.md`. Only one page exists: Dewford Town, and it holds a battle ruling filed as a puzzle (149).
  - `narrate` writes events. `runs/<run>/run.md` exists, but it is a stub.
- **Problem:**
  - No tool reads any wiki page, any narrate event or run.md.
  - So everything the player learned (Contrary on Norman's Spinda, Misty Terrain, single-use TMs, the sign-prompt doors, the sandstorm triggers, the gate routes) lived only in the controller's prompts.
  - `hack_features.yaml` still says `tms_reusable: true` (taken from a web listing, unconfirmed). Play proved TMs are single use (233), and nothing corrected it. No code reads that key either.
  - A fresh player gets none of this.
- **Fix: the smallest loop, using the store that exists (the wiki pages `ask.py` already writes):**
  1. A speak tool `note(text, scope="area"|"run", about=None)`. `area` appends a dated line to the current area's wiki page with the same writer `user_answer` uses (factor out `_append_line(page, key, text)`). `run` appends to `runs/<run>/run.md`. Log a `note` event too, so the comic writer can see it.
  2. `area_info` returns that page's lines as `notes`. `boss_info` returns the lines whose `about` is that trainer id.
  3. A look tool `notes()` (or `help("notes")`) returns run.md's notes, open `ask_user` questions and the last 10 `narrate` lines. A new agent calls it first.
  4. Optional, auto: on battle end the recorder appends facts the battle text revealed and the extracted data lacks or leaves open: an ability shown in a "why" line, a held item used, the healing items a trainer used. Write them to the area page with the trainer id. The hack's facts stay under `roms/<id>/`, never in code.
- **Items covered:** 149, 233 (stale fact), the rule-3 ask from D-173. It also replaces the controller's hand-written facts in prompts.
- **Size:** S to M.
- **Needs a test run?** No.

### 4. [must] A closed story gate names only a flag, but the ROM knows who sets it (`pipeline/exec/travel.py:70-72`, `pipeline/world/graph.py:160-161`)
- **Problem:**
  - "flag_clear:882" sent the player round the shipyard for a whole stretch. Only Dock's script sets it (162).
  - The 837 and 804 hints did not say that a scene at a tile or two NPCs open the way (178, 187).
  - Flag 819 is set by one coordinate trigger at (14,18), elevation 4, while var 0x40BF is 0 (217).
  - Flag 969 has no `setflag`: it is the hide flag of the Kecleon object, removed by its own script after the Devon Scope (277).
- **Root cause:**
  - `_gate_cells` keeps only `flag_clear:{o.flag_id}` and throws away which object it is (local id, script).
  - `GateView.check` then says "story flag n not set yet".
  - The script decoder already walks `setflag` (scan.py:271-277), and the graph edges already carry `checks` (items and flags) for script warps. Nobody indexes "who sets flag n".
- **Fix (general):**
  - At extraction, build `flag_setters`: `{flag: [{map, x, y, kind: object|coord|bg|trainer|map_script, local_id, script, needs: {items, flags, var}}]}` from every decoded script that `setflag`s it. A hide flag with no setter gets the blocking object's own script with its `checkitem`/`checkflag` needs.
  - Keep the object in the gate (`flag_clear:<flag>@<map>:<local_id>`).
  - `travel_to`'s `closed` and `area_info`'s `opens` then say, for example: "the NPC at 9.0 (5,5) blocks this; flag 882 is set by talking to object 1 at 9.0 (5,5)" or "step on (14,18) on 24.0 while var 0x40BF is 0".
- **Items covered:** 162, 178, 187, 217, 277. It also helps with 159 and 295 (an unseen blocker named).
- **Size:** M.
- **Needs a test run?** No. Check it against the four cases above from the ROM.

### 5. [must] Bosses and rivals are found by Hoenn names written in the code (`pipeline/rom/extract/story.py:18-21, 235-249`, `pipeline/rom/extract/trainers.py:29-33, 289`)
- **Problem:**
  - `boss_info("Wally")` says unknown boss (186).
  - On any hack with other names (another rival, other team names, a translated class name), boss detection, caps and rival variants all break silently.
- **Root cause:** `_kind` matches English class strings ("Leader", "Elite Four", "Champion", "Pkmn Trainer") and the name sets `RIVAL_NAMES = {"May","Brendan"}` and `TEAM_BOSS_NAMES = {"Archie","Maxie",...}`. The rival starter lines are hard-coded as Treecko/Torchic/Mudkip, with `RIVAL_GENDER` may/brendan. The extraction check expects "Roxanne is a Leader".
- **Fix (general):**
  - A gym boss is a trainer whose battle script also gives a badge. `script_events` already has a `badge` event on the same script as the `trainer_battle` (Norman: script 0x0829DD75, badge 5).
  - Other bosses: trainers whose defeat sets a flag that clears a gate (from finding 4), or whose class is listed in a per-ROM profile field (`boss_classes`, `rival_names`). Seed the profile from the base profile `BPEE_vanilla.json`, not from code.
  - Rival lines come from the ROM's starter table (scan.py:132 already finds `sStarterMon`) plus the evolution families.
  - `boss_info` falls back to any trainer in `trainers.json` by name (with the same view), so Wally works.
- **Items covered:** 186. This is rule 2.
- **Size:** M.
- **Needs a test run?** No. Re-extract and diff `bosses.json`.

### 6. [should] HM badges, badge flags and trainer flags are base-game constants in code (`pipeline/rom/extract/story.py:25`, `pipeline/rom/extract/scan.py:33-35`, `pipeline/exec/navigator.py:30`, `pipeline/world/graph.py:96-113`, `pipeline/exec/travel.py:78`)
- **Problem:**
  - `HM_BADGE = {"Cut": 1, ..., "Waterfall": 8}` is the Gen 3 Hoenn rule. The extraction report itself says "not verified in the ROM".
  - `graph.py:113` drops any field-move obstacle script whose badge flag does not match `HM_BADGE`. On a hack with other badges, Cut trees and smash rocks would not be recognised at all.
  - `FLAG_BADGE01_GET = 0x867`, `FLAG_SYS_POKEMON_GET = 0x860` and `TRAINER_FLAGS_START = 0x500` are expansion constants. Yet `profile.mechanics.badge_flags` exists, and `flag_signature.json` already measures 0x500.
- **Fix:** take each move's badge from the script itself. graph.py already decodes the `checkflag` in each obstacle script: map that flag to a badge through `profile.mechanics.badge_flags`, and use it instead of comparing to `HM_BADGE`. Surf and Waterfall come from their field scripts the same way. Badge flags, the system flag and the trainer-flag base go into the profile (discovery: the flag_signature step).
- **Items covered:** none directly. This is rule 2.
- **Size:** S.
- **Needs a test run?** No. Re-extract: Seaglass must come out the same.

### 7. [should] `buy` goes to the nearest shop, not one that sells the item, and finds the clerk menu by English text (`pipeline/exec/mart.py:213-214, 224-227, 246-247`)
- **Problem:**
  - `buy("Super Potion")` in Lavaridge walked into the Herb Shop (4.0) and said not_sold_here, though the Lavaridge Mart (4.4) sells it.
  - `buy("Energy Root")` in the Herb Shop said no_clerk_menu and left the BUY menu open (237).
  - `buy("Full Heal")` in Mauville said not_sold_here without saying where it is sold (262: right, `find_item` lists Lilycove and later).
- **Root cause:**
  - `travel_to("mart")` picks the nearest map of kind mart. The item check (`_clerks`) runs only after arrival.
  - `re.search(r"serve|help you", text)` is the clerk-menu test. The Herb Shop greeting has neither phrase. The RAM test `mart_screen() == "clerk_menu"` (line 80) already exists.
  - The failure path does not back out of the open menu.
  - All 141 shop variants have `condition: None`, so the knowledge cannot say which stock shows at which badge.
- **Fix (general):**
  - Rank only the mart maps whose shop events list the item (reuse the `_routes` ranking `travel_to` uses).
  - Replace the regex with `mart_screen() == "clerk_menu"`.
  - Press B back to the overworld on any failure after the menu opened.
  - On not_sold_here, add the nearest shops from `find_item`.
  - At extraction, attach the badge or flag checks that branch before each `pokemart` call as the variant's `condition`.
- **Items covered:** 237, 262. Partly 122 (the door issue belongs to the walk tools).
- **Size:** S.
- **Needs a test run?** One buy at Lavaridge.

### 8. [should] `heal_at_center` chooses the Center for the player (`pipeline/exec/field.py:272`)
- **Problem:**
  - From Route 110 it chose Slateport, 116 steps away, and the way back cost 5 forced battles (176).
  - It chose Centers behind the sandstorm (218).
  - From Route 112 it chose Fallarbor, 332 steps away, while Lavaridge is next door (228).
- **Root cause:** `min(routes, key=(two_trainers, len(trainers_on_path), steps))` picks one Center. There is no parameter. The steps come from a graph that does not know the sandstorm triggers or the sleeping trainer.
- **Fix (rule 1):** add `town: str | None`. The result lists the candidate Centers with steps and the trainers on each way, so the player picks. The default stays the nearest.
- **Items covered:** 176, 218, 228. The planner errors belong to the walk tools.
- **Size:** S.
- **Needs a test run?** No.

### 9. [should] `travel_to` silently trades a trainer for a long or hazardous detour, and refuses two-trainer tiles even with `fight_trainers=True` (`pipeline/exec/navigator.py` `double_walls`, used at `pipeline/exec/executor.py:11`; docstring at `pipeline/mcp_server.py:432`)
- **Problem:**
  - It avoided Wilton's sight line and routed into the desert sandstorm without saying that a trainer stood on the short way (197).
  - A tile two trainers watch is a wall even when the player says fight. A hand step started the double battle fine (278, 289).
  - "no way around" a trainer on one call, then a detour on the next (290).
- **Root cause:** avoiding sight lines is a route preference the tool applies without showing the trade-off. The `two_trainers` wall dates from before double battles were supported (D-149). D-157 lifted it for one double trainer, but not for two trainers.
- **Fix (rule 1):** when the trainer-free way is much longer (for example 1.5x or more) than the way past a trainer, stop with `trainer_ahead` plus `detour_steps` and let the player pick. With `fight_trainers=True`, cross a two-trainer tile like any double battle.
- **Items covered:** 197, 278, 289, 290.
- **Size:** S here. The planner itself belongs to the walk-tools audit.
- **Needs a test run?** Yes, for one two-trainer tile.

### 10. [should] `battle_preview` guesses one foe move and shows the turn order from that guess as a fact (`pipeline/battle/preview.py:624-634, 679`)
- **Problem:**
  - The order said "foe first" (Fake Out) beside "speed: you first", and Fake Out was still assumed on later turns (145).
  - It picked moves with 0 PP: Torkoal's Overheat at pp 0 still had damage rows and was still the pick (153, 245).
- **Root cause:** `assumed(side)` takes the row with the best `expected_pct`, filters only `blocked` rows, and ignores `pp == 0`. `order` is then computed from that guess.
- **Fix:**
  - Skip 0-PP rows (and moves a Fake Out rule blocks) in the pick.
  - Label `order` as "if the foe uses X".
  - Each `theirs` row already gets a per-move first chance (line 647). Expose it as `first` on the row, so the player sees the order for every foe move. Our own `assumed_moves.you` is a tool pick: show it only as the basis of `order`.
- **Items covered:** 145, 153, 245.
- **Size:** S.
- **Needs a test run?** No.

### 11. [should] The player cannot see the room: objects have no kind, unspawned ones are missing, and there is no text map (`pipeline/mcp_server.py:364-371`, `pipeline/state/reader.py:32-38`)
- **Problem:**
  - Dock was not in the object list, so the player concluded he did not exist (161, 165).
  - Only 3 of the gym's trainers were listed (190).
  - On Mt. Chimney nothing said which object is a trainer or the boss, which cost about 15 calls (226).
  - An object behind a fence carries no mark (164).
  - The player read gate arms from screenshots and misplaced them (296).
- **Root cause:** `get_state(detail=True)` lists only live RAM objects, as `Obj(local_id, x, y, elevation, graphics_id)`. The map's object templates (trainer type, range, script, hide flag) are already loaded in the world cache (`world.map.objects`, used at executor.py:451). `script_events` names each object's trainer, item or gift.
- **Fix (general, all from the ROM):**
  - Join templates and live objects by local_id: `{id, at, live, kind: trainer|item|gift|sign|npc, trainer name and beaten, facing, sight range, hidden_by_flag, reachable_side}`.
  - Add `get_state(detail="grid")`: an ASCII window of about 15x11 around the player, with walls, grass, water, ledges with their direction, warps, objects and unbeaten sight tiles, about 200 tokens. Gate arms can be added once the rotating-gate model exists.
- **Items covered:** 161, 164, 165, 190, 226, 296. It also helps 222 (see finding 16).
- **Size:** M.
- **Needs a test run?** Yes, to confirm the template positions match live on the shipyard (9.0).

### 12. [should] Results and docstrings cost too many tokens (`pipeline/battle/preview.py:745`, `pipeline/mcp_server.py` docstrings)
- **Problem:** every `battle_turn` repeats the full `switch_ins`, 8k to 15k tokens a turn (263, 282). The player's context was cut and half a stretch's report was lost (292).
- **Root cause:**
  - Each `switch_ins` row carries the whole `theirs` list of the inner preview, and `battle_turn` returns the full next preview as `state_summary`.
  - The 51 tool docstrings are about 61k characters (about 15k tokens: `battle_turn` 9.5k characters, `battle_preview` 5.1k, `grind` 4.7k). The `instructions` string adds about 3.4k tokens. Every player agent pays this up front.
- **Fix:**
  - `battle_turn`'s `state_summary` becomes compact: `mine` rows as they are, `theirs` as move plus maxPct plus ko, and `switch_ins` as `{slot, name, hp, worst_move, worst_maxPct, warning}`. The full rows stay in `battle_preview`.
  - Move the long lists of failure reasons out of the docstrings into `help` topics (one per tool group), and keep each docstring to what the tool does, its arguments and its main results.
- **Items covered:** 263, 282, 292.
- **Size:** S (summary) plus M (docstrings).
- **Needs a test run?** No.

### 13. [should] Name lookup loses the gender sign: "Nidoran♂" is "unknown" (`pipeline/nuzlocke/lookups.py:121-134`)
- **Problem:** `species_info("Nidoran♂")` says unknown species and lists "Nidoran♂" in its own did_you_mean (138).
- **Root cause:** `_norm` keeps only alphanumeric characters, so ♂ and ♀ vanish. Both Nidorans become "nidoran", and two keys under one name return "ambiguous".
- **Fix:** in `_norm`, map ♂ to "m" and ♀ to "f" before stripping. Better, use one normaliser: `travel.py:46` has a second `_norm` with NFKD.
- **Items covered:** 138.
- **Size:** S.
- **Needs a test run?** No. Add a unit test.

### 14. [should] English game text used as logic (rule 2), with each site's risk
- **General rule:** match the game's own signal (a callback, a window or menu state, a string id, or a text pointer compared with an address in the ROM's string table found at discovery). If text must be matched, take the reference string from this ROM at discovery and keep it in the profile, never as a literal in code.

| Site | What is matched | Risk on a hack that rewords it |
|---|---|---|
| `exec/mart.py:246` | clerk greeting `serve\|help you` | HIGH: already broke (237); a RAM test exists |
| `battle/actor.py:887, 987` | `grew to lv`, `is trying to learn` | HIGH: the evolution and learn packets break (115, 140, 174, 205, 256, 273); the name gets parsed from joined pages |
| `battle/field.py`, `battle/condition_phrases.py` (about 100 phrases) | weather, terrain and status texts | HIGH: a lost phrase means no weather in the preview, which shows LESS damage than the game deals (safety rule) |
| `battle/hits.py:227` | `super effective` | medium (143: wrong already) |
| `run/recorder.py:407`, `exec/grind.py:652` | `would like to battle` | medium: a missed trainer battle in grind |
| `battle/actor.py:1170` | `got away safely` | medium |
| `battle/switch.py:26`, `battle/actor.py:58` | refusal texts | medium; fails safe |
| `exec/field.py:22` | nurse question `rest\|restore\|heal` | medium; fails safe (heal stops) |
| `exec/travel.py:31` | field-move prompt words | medium; fails safe (stops) |
| `exec/hatch.py` | "Oh?" | medium |
| `battle/learn.py` | "delete a move", "stop learning" | medium |
| `exec/pc.py:403`, `exec/items.py:481, 814`, `battle/catch.py:27` | "pc", "not compatible", "turned on", "have any effect" | low; RAM checks back them up |
| `rom/discover/*`, `rom/extract/maps.py:110` ("LITTLEROOT TOWN"), `rom/tables.py:667` ("POKé BALL") | anchors at onboarding | low: fails loudly at onboarding; belongs in the base profile |

- **Fix:** for battle text, build the phrase table at discovery by decoding the ROM's own battle strings (the expansion string table), keyed by string id. For the field sites, use the RAM state that already exists (mart, items). Each site is S.
- **Items covered:** 115-family, 143, 237. This is rule 2.
- **Size:** L overall.
- **Needs a test run?** No.

### 15. [should] Buildings have no names the player can use (`pipeline/world/place_names.py`)
- **Problem:** `travel_to("Devon Corporation")`, `"Mr. Briney's Cottage"` and `"Stern's Shipyard"` all failed with an empty `did_you_mean` (118, 131, 160).
- **Root cause:** an indoor map is named "<town>: building (door at x,y)". The ROM's sign bg_event beside a door holds the building's name as text (the data, not matching logic), and the `did_you_mean` list does not offer the town's buildings.
- **Fix:** at extraction, name a building from the text of the sign next to its door warp when there is one. On bad_target, list the buildings of the named town with their names or door tiles.
- **Items covered:** 118, 131, 160.
- **Size:** S to M.
- **Needs a test run?** Check against the ROM that the signs exist for Devon and the shipyard.

### 16. [should] `area_info` does not list the area's trainers and whether they are beaten, so the controller briefed from memory (`pipeline/nuzlocke/lookups.py:275`)
- **Problem:**
  - The controller's briefing said three Route 113 trainers were beaten. The tool was right that they were not, and the briefing caused the mistake (222).
  - A resume note named the wrong screen (196).
- **Root cause:** no look tool lists a map's trainers with their beaten flags. The walk tools show only unbeaten trainers that are on the path.
- **Fix:**
  - `area_info` adds `trainers: [{name, map, at, beaten, double, team summary}]`. Beaten comes from the trainer flag base in the profile (finding 6).
  - The guide's first habit becomes: at the start of a stretch, call `get_state`, `look` and `notes()`, and never act on a resume note's claim about the screen.
  - With that, the controller's prompt carries only the goal.
- **Items covered:** 196, 222.
- **Size:** S.
- **Needs a test run?** No.

### 17. [should] `area_info` segment and access are wrong for areas reached by boat, and for walkable ways that have a Strength gate (`pipeline/rom/extract/reach.py`, `areas.json`)
- **Problem:**
  - Dewford, Route 106 and Granite Cave show "no path without Surf", segment 5, with a segment_conflict. The boat takes you there at 1 badge (130).
  - Fiery Path "needs Strength", yet the player walked through it (218).
- **Root cause:** the free pass treats `script_warp` (story) edges as closed, so a scripted transport is invisible. The "opens" text unions every gate on the cheapest graph path, even when the path does not need that gate.
- **Fix:** count a script warp as open from the segment of the flags its script checks (the edges already have `checks.flags`). Report only the gates on the cheapest path that is open now.
- **Items covered:** 130, 218.
- **Size:** M.
- **Needs a test run?** No. Re-extract and diff `areas.json`.

### 18. [nice] `boss_info` gives no tile for the leader (`pipeline/nuzlocke/lookups.py:464`)
- **Problem:** in the dark gym the player could not find Brawly (146).
- **Fix:** add `at: {map, x, y}` from the `trainer_battle` event in `script_events` (it has x and y, for example Norman 8.1 (4,2)).
- **Items covered:** 146.
- **Size:** S.

### 19. [nice] Hack-specific text sits in tool docstrings and the guide (`pipeline/mcp_server.py:422, 500, 533, 654, 741, 862`; `pipeline/guide.py:142-147`)
- **Problem:** docstrings say "(Seaglass)", "Seaglass has several shop variants", "the Mossdeep Space Center battle with Steven" and "expansion 1.9.3, not checked on Seaglass". `help("new_game")` carries `observed_on_seaglass` key presses. A player on another hack reads Seaglass facts as tool facts.
- **Fix:** keep docstrings general. Put per-ROM play notes in `roms/<id>/` (the wiki, or a `guide_notes` list in the profile), and have `help(topic)` append the active ROM's notes.
- **Size:** S.

### 20. [should] The guide lacks a few standard play instructions, so prompts carry them by hand (`pipeline/guide.py:66-101`)
- **What is there:** rules, tools by group and habits. This covers most of what a fresh player needs.
- **Missing, and belongs in the guide (general play, not faults):**
  1. How to start or resume: `get_state`, `look`, `notes()`; trust the screen, not a note.
  2. How to keep notes for the next agent (`note`, finding 3).
  3. In a double battle every Pokémon sent out gains exp: check the cap before a double battle (`boss_info` exp block).
  4. Trainers and bosses carry healing items (`boss_info` items).
  5. With `press_buttons`, the first tap in a new direction only turns the player; one more tap moves (224, 298). This also belongs in the `press_buttons` docstring.
  6. A door that asks "go through?" opens with `interact` toward it, then `choose` (264).
  7. A call budget: about 250 calls a stretch (292).
- **Hand-written "known tool faults" that need nothing once fixed:** weather on switch-ins (283), stepping off door tiles (127 family), trying `party_order` in the other order (198/252), growing moves understated (114). These are bugs. After the fixes they belong neither in the guide nor in a docstring.
- **Facts the docstrings already state, so the prompts need not repeat them:** "the foe hits the incoming Pokemon this turn" (battle_turn), boxes counted from 0, nickname by name.
- **Size:** S.

### 21. [nice] `choose_party` refuses on real runs for a reason no rule gives (`pipeline/mcp_server.py:741`)
- **Problem:** `not_live_checked` blocks a real run. It is a tool-maturity gate (D-155), not a Nuzlocke rule. It is right while unchecked, but it must be lifted after one test run.
- **Fix:** keep it, and add it to the test-run checklist.
- **Size:** S.

---

## Tools-stay-tools: verdict for every tool

| Tool | Verdict |
|---|---|
| get_state | informs |
| press_buttons | acts |
| walk_to | acts. Avoiding sight lines and grass is a default preference the player can override; the two-trainer wall refuses something no rule forbids (finding 9) |
| travel_to | acts, and partly **DECIDES**: it silently takes a detour instead of facing a trainer (197), and refuses two-trainer tiles even with fight_trainers (finding 9) |
| find_encounter | acts plus enforces a rule (used area). `encounter_at_risk` is a guard the player can override with confirm=True: fine |
| fish | acts plus enforces a rule |
| heal_at_center | acts, and **DECIDES which Center** with no way to choose (finding 8). Saving after a heal is reported (`saved`): fine |
| party_order | acts plus enforces a rule (no dead lead) |
| give_item | acts plus enforces a rule |
| take_item | acts plus enforces a rule (247: no take from the dead, which buries a held item: tell the player in `bury`) |
| use_item | acts plus enforces a rule (cap) |
| use_repel | acts, refuses only by rule: fine |
| save_game | acts |
| set_exp_share | acts |
| set_running | acts |
| pc_deposit | acts plus enforces a rule (picks the nearest Center by itself: minor) |
| pc_withdraw | acts plus enforces a rule |
| pc_move | acts plus enforces a rule |
| bury | acts plus enforces a rule |
| bench | enforces a rule |
| unbench | enforces a rule |
| grind | **DECIDES**: the lead (strongest), the switch-in, when to run, the move, and a 40% heal gate (finding 2) |
| buy | acts, but **picks the shop** without checking that it sells the item (finding 7) |
| sell | acts |
| nickname | acts plus enforces a rule (unique names; the theme is guidance) |
| interact | acts |
| advance_dialog | acts |
| choose | acts |
| battle_preview | informs. `assumed_moves` guesses one foe move and shows the order from that guess as a fact (finding 10) |
| battle_turn | acts plus enforces the game's rule (no run from a trainer) |
| catch | acts plus enforces a rule |
| learn_move | acts |
| answer_prompt | acts |
| choose_party | acts. The `not_live_checked` refusal is a maturity gate (finding 21) |
| bag, team, exp_share, running, pc | inform |
| area_info, species_info, find_item, item_info | inform (gaps: findings 13, 16, 17) |
| boss_info, next_boss | inform, but leave out the facts that matter (finding 1) |
| look, screenshot, help | inform |
| narrate, ask_user | speak |
| user_answer | speaks, and writes a wiki line nobody reads (finding 3) |

- **What the player should get instead of a decision:** grind stops with the open battle and the preview (2). heal_at_center lists the Centers and takes `town` (8). travel_to shows the trainer-versus-detour choice (9). buy picks a shop that has the item and names other shops (7). The preview shows the order for every foe move (10).
- **Safety rule (never show less damage than the game deals):** broken by weather on switch-ins (283) and by the English battle-phrase tables (finding 14). The fix belongs to the battle audit, and the text risk is listed in finding 14.

## ROM independence

Findings 5, 6, 14 and 19 cover it. Also checked:
- **Map group and number literals:** none used in logic (grep on `"g.n"` and `map_group ==` found only a sort key).
- **Town and NPC names:** in logic only in story.py (finding 5). Everywhere else they appear in comments and docstrings only.
- **RAM and ROM addresses:** come from the profile (`profile.symbols`, `rom_tables`). `identify.py` maps the ROM's SHA-1 to its rom id: fine.
- **Pokémon Center and Mart:** found from ROM scripts (`places.py`: the nurse's heal sequence, `pokemart`). That is general. The Herb Shop counting as a Mart is right; the item-blind pick is the bug (finding 7).
- **Ball rules** (`lookups._ball_rule`): general game mechanics, fine.
- **Gym count:** 8 is assumed in `BADGE_FLAGS = range(8)` (scan.py:34) and in `HM_BADGE`.
- **Extraction anchors** on Emerald names ("LITTLEROOT TOWN", "Littleroot Town"/"Route 101", the Torchic sprite entry, the Roxanne check): acceptable for an Emerald base, but they belong in `pipeline/rom/profiles/BPEE_vanilla.json`.

## Knowledge and notes

**What the live run learned the hard way, and where the fact was:**

| Fact learned in play | Already in `extracted/`? | Why the player missed it |
|---|---|---|
| Granbull Fairy/Fighting, Volbeat Bug/Electric | yes (species.json) | shown by species_info and team; no gap |
| Contrary Spinda, Gale Wings Skarmory, Truant Slaking, Water Power Masquerain, Rough Skin Carvanha, Color Change Kecleon | the species' ability lists are there; the trainer Pokémon's own ability is null (the game picks) | boss_info shows a plain null; the preview names no foe ability (244, 302) although RAM has it. The pick for null may be computable from the trainer personality (to check: see "could not explain") |
| Trainers' held items (Sitrus, Flying Gem, Normal Gem, Quick Claw, Oran Berries) | yes (trainers.json, bosses.json) | shown for bosses; regular trainers' hints show species and level only (finding 1) |
| Trainers' healing items (Hyper Potion per gym trainer, 2 for Norman, Super Potions for Brawly and Maxie) | yes (trainers.json `items`) | dropped from bosses.json; no tool shows them (finding 1) |
| Misty Terrain every battle | not extracted | likely set from the ROM (a map or trainer setting) or learnable only by play. The preview should at least name the field source |
| Single-use TMs | `hack_features.yaml` says reusable (wrong, from a web listing) | learnable by play (the bag count); nothing writes it back (finding 3) |
| Sign-prompt doors (Petalburg Gym) | in the ROM (a bg sign script with yes/no, then a warp or metatile change); the graph has 176 `script_warp` story edges | the walk tools treat them as closed |
| A beaten trainer asleep on the only tile (Route 113) | in the ROM (object template) and RAM (live position) | the planner ignores the body (walk-tools audit) |
| Gate rooms (Fortree, Trick House) | in the ROM (puzzle tables found by the controller), not extracted | walk-tools audit |
| Sandstorm push-back tiles | in the ROM (coordinate triggers with a var), not modelled | walk-tools audit |
| Lavaridge holes and geysers | in the ROM (warp table plus tile behaviours) | walk-tools audit |
| Who sets a story flag | in the ROM (decoded scripts); not indexed | finding 4 |
| Building names | in the ROM (sign text), not extracted | finding 15 |
| Shop stock per badge | in the ROM (branches before `pokemart`); variants extracted with no condition | finding 7 |
| Boat-reached areas | in the ROM (script warps); treated as closed | finding 17 |

- **Write-back today:** only `user_answer`, to the wiki, and nothing reads it. `narrate` and `run.md` exist, but no read tool covers them.
- **Smallest loop (finding 3):** a `note` tool writing to the wiki area page or `run.md`, with `area_info`, `boss_info` and `notes()` reading them back. Optionally, the recorder auto-appends facts revealed in battle. No hack fact goes into tool code, and no new store is needed.

## Items in my area I could not explain
- **244 (Misty Terrain every battle):** the source is not found in the extracted data. To settle it: read the battle-start var (expansion `B_VAR_STARTING_STATUS`) and the gym's map script in the ROM, or the first battle text of a Lavaridge Gym battle.
- **268 (Contrary on Norman's Spinda while trainers.json says ability null):** either the expansion picks abilities for null-ability trainer Pokémon by a rule the extractor does not model, or the party struct's ability field sits at another offset in Seaglass. To settle it: read Norman's party (trainer 269, `party_ptr` 0x08511FCC; Spinda is the first Pokémon) at offset +24, and read the battler's ability slot in RAM during one battle.
- **262:** probably correct behaviour (Mauville does not sell Full Heal). Only the missing "sold at" hint is a gap.

## Lean
- **`grind.py`:** about 80 lines go with finding 2 (`switch_to`, `can_take`, the auto-run branches, `restore`'s swap logic, the 4th method's danger switch).
- **Duplicates:** `GATE_MOVE` is defined twice (`world/reach.py:20`, `exec/travel.py:27`). There are two `_norm` helpers with different rules (`nuzlocke/lookups.py:121`, `exec/travel.py:46`): merge them into one (it also fixes 138).
- **`exec/mart.py:246`:** the regex check is redundant with `mart_screen()`; delete it (1 line).
- **`mcp_server.py` docstrings:** about 61k characters. Move the failure lists to `help` topics, which should roughly halve them (finding 12).
- **`guide.py:142-147`:** `observed_on_seaglass` moves to the per-ROM notes.
- **`hack_features.yaml` `tms_reusable`:** no code reads it, and it is wrong. Correct it via a note, or drop it.
