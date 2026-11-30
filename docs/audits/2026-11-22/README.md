# Audit, 2026-11-22: the whole pipeline, read against live-run items 113 to 306

Ordered by the user after tides-04 was lost (D-173). Six read-only auditors, one per area; their full reports sit beside this file. This page merges them by root cause. No code was changed.

| Report | Area | Findings |
|---|---|---|
| [1-walking.md](1-walking.md) | walking, travel, world graph | 24 |
| [2-menus.md](2-menus.md) | field menus, items, PC, `grind` | 21 |
| [3-preview.md](3-preview.md) | battle preview and calc | 24 |
| [4-actor.md](4-actor.md) | playing and recording a battle turn | 15 |
| [5-rules-log.md](5-rules-log.md) | rules engine, event log, cast | 13 |
| [6-tools-knowledge.md](6-tools-knowledge.md) | the `nuz` tools, guide, per-ROM knowledge | 21 |

**What this repo does:** an LLM player agent plays Pokémon GBA ROM hacks under Nuzlocke rules. It calls `nuz` tools; the tools read the emulator's memory, press the buttons, enforce the rules and write an event log that a comic writer reads later. Load assumed: one player, one emulator, one run at a time. A wrong number or a wrong step can end a run, so correctness comes first.

**In short:** 194 open items come down to about 60 causes. Most are small. Twenty merged findings follow; about 60 smaller ones are only in the area reports.

## Must fix

1. **The damage preview drops an ability it does not know, with no warning** (`pipeline/battle/preview.py:132`)
   - **What this is:** the preview asks a damage calculator what each move can do.
   - **Problem:** when the foe's ability is one the calculator has no name for, it is left out silently. Masquerain's Water Power was dropped; the preview said 43 to 50%, the hit did 74.5% and killed Lighthouse (item 283; the cause was this, not missing rain).
   - **Fix:** never drop it silently: show "ability X not modelled, damage may be higher", and let per-ROM data give the multiplier when known.
   - **If we skip it:** the preview can show less damage than the game deals, which is the one thing it must never do.

2. **Several kinds of move are shown weaker than they hit** (`pipeline/battle/preview.py:292-321`, `pipeline/calc/calc.mjs`)
   - **What this is:** the rows for what the foe can do to us this turn and next.
   - **Problem:** moves that grow or double (Rollout, Fury Cutter, Assurance, Payback) show base power; a foe's setup move (Dragon Dance, Bulk Up) gives no next-turn numbers; Magnitude and Present show "unknown" though their range is known; Nature Power counts as a harmless status move; a foe underground or in the air is not tracked; switch-in rows ignore entry hazards; damage we do to ourselves (recoil, confusion) is never shown. Items 114, 135, 171, 202, 251, 254, 280, and the Winona loss.
   - **Fix:** model each where the rule is fixed; where it cannot be modelled, print an upper bound.
   - **If we skip it:** every one of these is a way to lose a Pokémon to a number the tool got wrong.

3. **Weather on turn 1 is missing** (`pipeline/battle/field.py` PHRASES)
   - **What this is:** the preview learns the weather from battle text.
   - **Problem:** "It is raining." and "A sandstorm is raging." at battle start are not in the phrase list, so turn 1 has no weather. Items 253, 283.
   - **Fix:** read the weather from the game's memory, not from text.
   - **If we skip it:** turn-1 damage and speed are wrong in every weather battle.

4. **No warning before a battle that its exp will push a member over the level cap** (`pipeline/nuzlocke/engine.py:754`, `pipeline/battle/actor.py:366`)
   - **What this is:** the cap rule benches any Pokémon above the next leader's top level.
   - **Problem:** the exp estimate runs only in wild battles. In the Fortree doubles, Dune and Squall passed the cap and were benched; Winona was fought with four and the run was lost. Items 300, 306.
   - **Fix:** the same estimate for every battle, each active battler against each foe left.
   - **If we skip it:** the strongest members get benched right before each leader.

5. **The player gets no numbers before a fight, though the data is there** (`pipeline/mcp_server.py` `boss_info`; `preview.py`)
   - **What this is:** `boss_info` and the preview describe the foe.
   - **Problem:** `boss_info` drops the trainer's healing items (they are in `trainers.json`); the preview shows neither side's types, ability or held item; there is no matchup view before a battle starts. Contrary, Gale Wings, the Sitrus Berries and every Hyper Potion were surprises. Items 134, 151, 152, 169, 170, 231, 242, 244, 268, 302.
   - **Fix:** show what is already extracted; add a pre-battle preview built from the trainer data.
   - **If we skip it:** the player plans every boss blind.

6. **`grind` plays the game for the player** (`pipeline/exec/grind.py`, 752 lines)
   - **What this is:** a tool that trains the team with wild battles.
   - **Problem:** it picks the lead, the switch-in, the move, when to run and when to heal. It led a hurt Breakwater into a battle and she died; it leaves the party order changed; it stops on false alarms. Items 139, 154, 189, 234, 235, 251, 271, 301.
   - **Fix:** cut it down to a tool: find a battle on a used area, fight with the current lead, enforce the cap, report, hand back on any danger. About 500 lines go. This replaces D-148 and needs the user's word.
   - **If we skip it:** it keeps deciding, and each repair adds more logic.

7. **Walks loop through doors and report "reached"** (`pipeline/exec/executor.py:557-582`, `navigator.py:95-215`, `travel.py:470`)
   - **What this is:** `walk_to` and `travel_to` move the player.
   - **Problem:** four small causes: after any press on a door mat the code presses the mat's direction again; the planner routes over warp tiles that are not the goal; any map change near a door counts as arrived; paths cut through the next map's border strip. Result: 50-leg loops, `bury` walking out of the Center. About 25 items (127, 141, 158, 182, 209, 211, 221, 236, 248, 265, 266, 274, 285, 299).
   - **Fix:** four changes, each under 50 lines, none needs a test run.
   - **If we skip it:** every building visit costs hand presses and tool calls.

8. **People and item balls are not solid; "unreachable" comes after the player has moved** (`navigator.py`, world graph extraction)
   - **What this is:** the planner's idea of what blocks a tile.
   - **Problem:** a person who never moves is only a small cost; the graph ignores objects without a hide flag. A sleeping trainer on the only tile made a route impassable while the graph said open. A walk that fails still moves the player up to 23 steps. Items 142, 159, 177, 207, 249, 287, 294.
   - **Fix:** read each object's movement type from the ROM; unmoving ones are walls. Answer `unreachable` only before any press, `blocked` after, and name what is in the way. Re-extract the world graph.
   - **If we skip it:** routes that do not exist, and progress undone by a failed walk.

9. **The party menu is not recognised once a Pokémon knows a field move** (`pipeline/exec/menus.py:113-134`)
   - **What this is:** `party_order`, `take_item` and others open a Pokémon's submenu.
   - **Problem:** a field move adds an entry id the code does not know (35 for Rock Smash), so the menu is never recognised. Items 198, 241, 252, 275, 284, 288, 304.
   - **Fix:** read field-move entries from the ROM's own table (base id plus move index).
   - **If we skip it:** the party cannot be reordered for most of a run.

10. **`nickname` fails after a catch with a full party** (`pipeline/exec/naming.py:266`)
    - **What this is:** naming a new catch.
    - **Problem:** the game shows "sent to PC" inside the naming screen and waits for A; the tool thinks the keyboard is still open. Nine items (113 and repeats).
    - **Fix:** recognise that message and press through it.
    - **If we skip it:** every late-game catch needs hand presses.

11. **An evolving Pokémon's name is read from the wrong text** (`pipeline/battle/actor.py:1013`, `pipeline/run/recorder.py:706`)
    - **What this is:** the evolution and learn-move packets and their log events.
    - **Problem:** the name is cut from pages joined together ("Marin got ¥220 for winning! What? Bowline"). All 11 evolutions in tides-04 have no identity; the cast still lists Bowline as a Mudkip. About ten items (115, 121, 140, 174, 205, 215, 256, 273).
    - **Fix:** match a party nickname; confirm by comparing party species before and after.
    - **If we skip it:** the comic writer's cast is wrong for every evolved Pokémon.

12. **The run record misses names, trainers and gifts** (`pipeline/nuzlocke/engine.py:561, 1141`, `pipeline/run/recorder.py:407`)
    - **What this is:** the event log and cast the comic writer reads.
    - **Problem:** 17 of 27 cast members have no nickname (catches sent to the PC); no trainer name was recorded in any of 89 trainer battles, so every death says "trainer: null"; a gift sent to the PC is not logged at all; Wally's borrowed Zigzagoon was counted as a gift and spent Petalburg's encounter.
    - **Fix:** four small changes in the engine and recorder, plus a test that fails on each.
    - **If we skip it:** the log cannot tell who died to whom.

13. **Prompts are seen where there are none, and A can land on the next menu** (`pipeline/state/reader.py:257`, `pipeline/battle/screen.py:72-83`, `actor.py:849`)
    - **What this is:** deciding whether the game waits for a yes/no answer or for A.
    - **Problem:** a stale window id reads as an open prompt (Match Calls, trainers' closing lines); text still printing is treated like text waiting, so an A can open the bag on the next turn (`catch` unknown_screen). About 15 items (259, 260, 269, 273, 279, 286).
    - **Fix:** check the window is really drawn; press A only when the printer waits. Needs a test run.
    - **If we skip it:** stuck dialogues and stray presses in battle.

14. **The hit log records wrong damage** (`pipeline/battle/hits.py:29, 315`, `actor.py:1157`)
    - **What this is:** the per-hit record used for death causes.
    - **Problem:** a berry heal is subtracted from the hit; a forced switch (Whirlwind) is logged as damage across two Pokémon; a trainer's potion is logged as a hit by an unknown side; a wild battle ended by the foe's Whirlwind is "outcome unknown". Items 144, 194, 243, 281, 303.
    - **Fix:** four small pattern and identity checks.
    - **If we skip it:** wrong numbers in the story and no way to catch preview misses.

## Should fix

15. **Nothing the run learns can be read back** (no read tool for `narrate`, the wiki or the log)
    - **What this is:** the player's memory across stretches.
    - **Problem:** a new player agent starts blind. The log has the facts and the wiki has answered questions, but no tool returns them; `hack_features.yaml` still says TMs are reusable.
    - **Fix:** see "Knowledge and notes" below.
    - **If we skip it:** the controller keeps hand-writing facts into prompts, with errors (items 196, 222).

16. **The world graph does not know script tiles, flag setters or prompt doors** (`pipeline/rom/extract/`)
    - **What this is:** the map knowledge behind `travel_to`.
    - **Problem:** a closed gate names only a flag number though the ROM says which script sets it; sandstorm push-back tiles, floor switches and doors behind a "go through?" prompt are unknown. Items 162, 178, 179, 197, 210, 217, 220, 264, 277.
    - **Fix:** at extraction, record who sets each flag, each step-trigger's condition, and prompt doors as their own edge kind.
    - **If we skip it:** every story gate becomes a puzzle for the controller.

17. **Rotating gates are not modelled** (new code; tables are in the ROM)
    - **What this is:** turnstile rooms (Fortree Gym, the Trick House).
    - **Problem:** the walk tools see plain walls. The controller's hand search over gate positions worked live (item 297).
    - **Fix:** find the gate tables by their content, then plan over tile plus gate positions. Large; needs a test run.
    - **If we skip it:** such rooms need a route computed outside the tools.

18. **`find_encounter` uses a hand list of grass tiles** (`pipeline/exec/field.py:18`)
    - **What this is:** finding where wild battles happen.
    - **Problem:** sand, ash and desert tiles are missing though the ROM's own table marks them; water is refused because the surf bit is unconfirmed. Items 125, 136, 201, 213, 276.
    - **Fix:** read the ROM's table into the profile; confirm the surf bit when `travel_to` surfs.
    - **If we skip it:** encounters in such areas are hand-walked.

19. **Base-game and English assumptions sit in tool code** (`story.py:18`, `trainers.py:29`, `graph.py:113`, battle phrase tables, `candies.py`)
    - **What this is:** the ROM-independence rule.
    - **Problem:** bosses and rivals are found by Hoenn names (Wally was missing); the badge per HM and three flag numbers are the original game's; about 13 places match English game text; the candy exp table is one engine version's.
    - **Fix:** a boss is a trainer whose script gives a badge; constants move to the profile; text rules are built from the ROM's string tables.
    - **If we skip it:** the next ROM breaks in ways that look like new bugs.

20. **Smaller places where a tool chooses, and results that cost too much** (`mcp_server.py`, `travel.py`, `mart.py`, `preview.py:617`)
    - **What this is:** the rest of the tools-stay-tools list.
    - **Problem:** `heal_at_center` and `buy` pick the place; `travel_to` avoids trainers even when told to fight and treats two-trainer tiles as walls; the preview picks one foe move for the turn order (it can pick a 0-PP move); `interact` can step instead of talk; there is no one-tile step; every battle turn repeats 10k tokens of switch-in rows; tool docstrings are 15k tokens.
    - **Fix:** expose the choice (a target argument, the per-move order chance), compact rows in turn results, a `step` tool.
    - **If we skip it:** stretches stay short and costly, and the player works around its own tools.

## The user's three rules

**Tools stay tools.** Of about 60 tools, four decide for the player (`grind`, `heal_at_center`, `travel_to`, `buy`) and one softly (`battle_preview`'s assumed move). The battle actor and the rules engine are clean, except that `take_item` is refused on a dead Pokémon though no rule forbids it. The per-tool table is in report 6.

**ROM independence.** No map numbers or addresses are hard-coded in logic. The breaches are finding 19, plus Seaglass wording in some docstrings and guide notes, and the HM rule "in the bag is enough". Every fix proposed in the six reports is stated as a general rule read from the ROM or the profile.

**Knowledge and notes.** Most of what the run learned the hard way was already extracted and a tool hid it (typings, abilities, held items, trainer potions). Some is in the ROM but not extracted (finding 16). A little can only be learned by play (single-use TMs, Misty Terrain each battle). No scratch board exists. Smallest loop, with no new store:
- `narrate` gains a "note" kind with a topic; a newer note on a topic replaces the older one when read back.
- One new read tool, `recap`, for the start of a stretch: party and box, the dead with cause, used areas, badges and cap, beaten trainers, open questions, the newest note per topic, the last few narrations.
- Per-ROM lessons go on the ROM wiki's pages; `area_info` and `boss_info` return them.

## Corrections to the live-run notes
- 283: the cause was the dropped Water Power ability; rain was already in the switch-in row.
- 203 and 230 are not faults (checked against the calc and the log).
- 291: Spindrift was caught after the Poké Balls and counts; tides-04 ended with 16 dead, not 15.
- 305: the four that fell to Altaria are logged with their cause.
- The tides-04 ledger wrongly marks Petalburg City as used and does not know Doldrums (finding 12).

**Verdict:** not healthy for a real run yet. Fix findings 1 to 4 first (they cost Pokémon and the run), then 7, 9, 10 and 11 (small, and they remove most of the hand work).

**Lean:** about -650 lines possible: `grind.py` -500, dead branches and duplicate helpers about -100, hand lists replaced by ROM tables about -50. No dependency to drop.

**Not checked:** `hits_doubles.py`, `orders.py`, `seats.py`, `choose_party.py`, `state/bag.py`, `storage.py`, discovery internals, `tables.py`, `lookups.py` line by line. No test or game was run; findings 8, 13 and 17 need a test run to confirm. Items with no cause found from code: 143, 161/165/190 (objects missing from the list), 181, 210, 212, 225, 244.
