# Live run notes: what went wrong, for later fixes

Kept by the controller while the game is played. One line per problem: what happened, where, how bad.
`[blocker]` stops the run, `[bug]` gives a wrong result, `[rough]` works but misleads or wastes turns.

## Test run `run-d141-test` (2026-11-19, live check of D-134..D-141)

Worked live: Rare Candy level-ups, a free-slot level-up learn, the four-moves learn prompt, field `learn_move`
replace (move_learned logged), `find_encounter`, `battle_preview` catch row, `catch` (new odds), dev cheats.

1. `[blocker]` **The nickname keyboard pointer does not survive an emulator restart.** `nickname` fails with
   `not_discovered: sNamingScreen holds no heap pointer` although the keyboard is open. The profile's
   `sNamingScreen` alias (EWRAM 0x02033718) held 0xEEEEEEEE after a fresh boot; re-running
   `nuz discover --only naming_screen` found a different handle (IWRAM 0x03005A54 -> 0x0202E6F0, the heap block
   header, 16 bytes before the struct at 0x0202E700). No RAM word points at the struct itself. The discovery step
   records an alias that is not the game's static variable.
2. `[rough]` **The MCP server caches the ROM profile.** After a discovery step rewrites `profile.json` the tools keep
   the old one until the server is restarted.
3. `[rough]` **`allow_over_cap` does nothing on Seaglass.** The game itself refuses a Rare Candy at its level cap;
   `use_item` returns `failed/no_effect` with the hint "the game's response: 'use on which pokémon?'", which is not
   the game's refusal and does not say why.
4. `[rough]` **A ball throw is logged as a move.** `catch` results carry a `hits` entry
   `{attacker: "You", move: "Poké Ball", side: unknown}` from the text "You used Poké Ball!".
5. `[rough]` **`press_buttons` with a wrong key name** (`START`) returns the raw Lua error
   `bridge.lua:50: unknown key: START`; the docstring does not list the key names (A, B, Select, Start, Right, Left,
   Up, Down, R, L). A release above 120 frames is refused without saying so in the docstring.
6. `[rough]` **After "yes" to the nickname prompt** `answer_prompt` returns `interrupted/unknown_screen`
   (`screen: naming_screen`) with no hint to call `nickname`.
7. `[rough]` **`nuz discover --only naming_screen` ended with a pending note** "page values by typed character:
   need lower, upper and symbols" and took about 5 minutes; the symbols page was not confirmed this time.
8. `[rough]` **No tool reaches the overworld from the title screen.** After `start.sh` the game sits at the intro;
   getting to CONTINUE or NEW GAME needs raw `press_buttons` and screenshots.
9. `[rough]` **`nuz dev` argument order** is `<rom-id> <item> <qty>`; giving the item first prints "the active run is
   for <rom>, not Rare Candy" instead of a usage error.

Not checked live yet: an evolution scene (no party member evolves under the cap), a stone, a shop purchase, a rod.

## Real run `tides-01` (story `tides`, started 2026-11-19; player: Sonnet 5.5 subagent, controller watching)

Setup by the controller (raw presses and screenshots): NEW GAME, model 1, player name Marin. The game's default
options are already Battle Style SET and Text Speed FAST, so nothing had to be changed.

10. `[rough]` **`nickname` on the player's own name** (intro keyboard) types it correctly but returns
    `done/named_unverified` "no party/PC Pokémon reads 'Marin' yet" and looks for a Pokémon; it works by accident.
11. `[rough]` **Until the new game's save block loads, `get_state` shows the old save's party and map** (title screen
    and the whole intro: mode `unknown`, party Hotwings/Poochyena, player Berlioz then Marin).
12. `[rough]` **The start menu reads as `mode: dialogue` with `text: "2:36"`** (the clock window) and `prompt_open: true`.
13. `[fixed, D-142]` The naming keyboard pointer (finding 1) is fixed and verified live with a 12-character name.

Still unverified live: an evolution scene, a stone, a rod, heal_at_center, the PC tools, held items, party order.

### Stretch 1 (Sonnet player, 149 tool uses, about 17 minutes): truck to Route 102
Result: starter Mudkip "Tidepool" lv 8, Pokédex, 5 Poké Balls, two trainers and the rival beaten, no deaths, **no catch**.
Routes 101, 102 and 103 are all marked used with nothing caught. 500 events logged; 19 raw button presses.

14. `[bug, rules]` **A scripted battle uses up the area's encounter.** The Birch rescue fight (Zigzagoon on Route 101,
    cannot be caught, no balls) was judged `counts: first encounter in the area` (e000192). Route 101 is spent.
15. `[bug, rules; user ruling 2026-11-19: the first encounter counts only after the first Poké Balls are received]`
    **Encounters before the first Poké Balls count.** Route 103's Wingull (e000269) was met while
    fetching the rival, with no balls in the bag; it spent the area. The usual Nuzlocke rule starts counting once
    the player can catch. Needs the user's ruling, then a rule (`encounters.count_from: first_balls`?).
16. `[bug, rules]` **Running from the first encounter spends the area** (Route 102 Bellsprout, e000429/e000437).
    This is the standard rule, but nothing warns the player: the preview and `find_encounter` do not say "this is
    the area's one encounter; running or fainting it loses it".
17. `[bug]` **The starter is not in the ledger or the cast.** No `gift` event was written for Mudkip;
    `nuz check-log` reports `cast_out_of_step: Tidepool is in state.json's party but not in the cast`.
18. `[bug]` **`get_state(detail=True)` always fails** in the MCP server ("Error executing tool get_state"): the
    result carries `flags` as raw `bytes`, which cannot be serialised. The player had no detailed view all stretch.
19. `[not a bug: user ruling 2026-11-19]` Avoiding grass is best effort; when the only way is through grass a wild
    battle is fine and the player decides to fight or run. Original note: **`travel_to(avoid_grass=True)` walks through grass anyway** when a leg needs it (Route 101 between
    Littleroot and Oldale), with no refusal or warning before it starts: three unplanned wild battles, and the
    Route 103 one above.
20. `[bug]` **Encounter method is `unknown`** for a battle that starts while walking (`travel_to`/`walk_to`):
    e000192..e000411 all say `method: unknown`; only `find_encounter` sets `land`.
21. `[bug, data]` **`area_info` gift list for Littleroot is wrong**: it lists Cyndaquil, Totodile, Chikorita; the
    game offered Treecko, Torchic, Mudkip.
22. `[bug]` **`find_encounter` / `walk_to` say `unreachable`** for Littleroot's grass although `area_info` lists
    land encounters there; no "no reachable grass tiles" message.
23. `[rough]` **No tool handles the starter bag, its yes/no, or the wall clock.** `choose(0)` returned `no_prompt`
    with "Do you choose this POKéMON?" YES/NO on screen; `interact`/`advance_dialog` reported `script_lock` /
    mode `unknown`. Raw presses were needed (6 by the player).
24. `[rough]` **`travel_to("Littleroot Town")` from the truck returns `no_path`**; the truck's exit tile is not a
    known warp. `walk_to(4,2)` worked.
25. `[rough]` **`heal_at_center` needed three calls** (interrupted by wild battles on the way and by a dialogue).
26. `[rough]` **Stale dialogue in hints**: a nearby trainer's old line ("We hope to see you again!") appeared in a
    result as if it were current text.
27. `[check]` **`battle_turn` returned `retried: true`** in the Sentret fight and the log shows Water Gun twice in
    one call: confirm that a "dropped press" retry cannot make two moves happen.
28. `[check]` **Preview said "guaranteed OHKO" for a foe at 1 HP where the hit did 5**: the `ko` line may be built
    from a different HP than the one shown.
29. `[rough]` **The player cannot see the screen** except by taking a `screenshot` event and opening the file:
    12 screenshots were used for that.
30. `[player]` **Sonnet looked for the Route 102 encounter at 15/27 HP with one Pokémon**, then ran because the
    foe 2HKOs it. It did not heal first and did not throw a ball on turn one. Model judgement, not a tool bug; the
    harness could refuse or warn when the only living Pokémon is hurt (see 16).

### Restart for attempt 2 (2026-11-19)
Verified live after the fix round: `get_state(detail=True)`, dialogue text while a box is open (and empty after),
the `look` tool.

31. `[bug, fixed]` **The old save's party was logged as gifts in the new run.** At the title screen the state still
    shows the previous save (mode `unknown`, party Hotwings and Poochyena). The new "a party Pokémon the ledger does
    not own is a gift" rule (D-143) wrote `gift` Hotwings (as the starter), `balls_received` and `gift` Poochyena
    into tides-02 (e000003..e000005) on the first button press. Fix: no gift detection while the mode is `unknown`.
    tides-02 is abandoned for it; the run restarts as tides-03.
32. `[rough]` **Every code fix needs the operator to reconnect the MCP server by hand** (the server reloads a changed
    profile now, but not changed code). Five reconnects so far in this session.

## Run `tides-03` (attempt 3 of `tides`), stretch 1 (Sonnet player, 98 tool uses, 13 minutes)
Result: goal met. Tide (Mudkip, lv 6) and Knot (Zigzagoon, lv 2, caught on Route 101 with the first ball), Pokédex,
4 balls, rival beaten, no deaths. Route 103 still unused. `nuz check-log`: "log is complete". 13 raw presses.

Worked live for the first time: `not_counted` before the first balls (e000123, e000179), the starter `gift`
(e000124, `why: starter`), `balls_received` (e000270), `encounter_at_risk` then `confirm`, the catch and its
nickname, walk-in battle method `land`, `look`, the `new_game` help topic (clock and starter bag sequences were right).

33. `[bug]` **`battle_turn` desyncs after a turn whose text ends on the next move menu** (rival fight, e000209:
    `failed/menu_desync` "back at the move menu after battle text (the turn may have played)"; then e000212
    `failed/not_my_turn` "needs the action menu (screen: battle/move_menu)"). The turn had played. The player
    had to press A with `press_buttons` in a battle to get out. The double press is gone (D-143) but the tool
    cannot recover, and the failed result carries no HP or hits.
34. `[rough]` **`encounter_at_risk` fires for "only one Pokémon alive" when the starter is the only Pokémon the
    run owns**: nothing can fix that on the first route, so the first catch always needs `confirm=True`.
35. `[bug]` **`travel_to("Littleroot Town")` from inside a house in that town says `already there`** (0 steps): a
    place name matches its interiors. The player had to pass the map `[0, 9]`.
36. `[rough]` **`walk_to(avoid_grass=True)` returns a bare `unreachable`** when the only way is through grass
    (e000173, Route 103); the player guessed `avoid_grass=False`. By the user's ruling grass avoidance is best effort.
37. `[rough]` **The starter's nickname is asked later, in Birch's lab**, not when it is chosen; nothing says so.
38. `[check]` The caught battle's `battle_end` is `late: true` and the `catch` event (e000293) has `nickname: None`
    although the `nickname` event (e000290) came first: check the event order and the catch event's nickname field.

### tides-03 stretch 2: started on OLD server code (2026-11-19)
The user is on Remote Control and the `nuz` MCP server cannot be reconnected from there (`/mcp reconnect nuz`:
"Reconnect, enable, and disable aren't available in this session"; the controller cannot re-dial a project server
either). The user chose to continue. The server process is running the code as of commit e7e3acc.

**Loaded:** D-143 fixes (first-balls rule, starter gift, walk-in method, at-risk warning, `look`, `get_state` detail,
stale-text rule, no double move press, title-screen gift guard).
**NOT loaded, so not tested by this stretch** (all on branch `live-fixes`, D-144 and D-145):
the built-in rules briefing and `help("rules")` briefing; battle tools returning to the Fight/Bag menu and the
"What will" page fix (items 33); `travel_to` town name = outdoor map (35); `walk_to` unreachable reasons (36);
lone-starter warning (34); catch nickname / `late` (38); the guide line on the starter nickname (37).
Workarounds given to the player by hand: the rules text; "if a battle tool fails at an open move menu, `look`,
then press B once (back) and go on".

39. `[rough]` **Code fixes cannot reach a running game when the operator is remote.** The MCP server reloads a changed
    profile but not changed code, and a project MCP server can only be reconnected from the desktop app. A way for
    the server to pick up new code (or for the controller to restart it) is needed for unattended fix-and-play loops.

### tides-03 stretch 2 result: RUN LOST (white-out on Route 102, 2026-11-19 11:36)
66 tool uses, 12 minutes, on the old server code. Healed in Oldale, bought 8 balls and 4 Potions, caught Gull
(Spearow, Route 103) and Kelp (Oddish, Route 102), both with one ball after weakening. Then, hurt, it called
`heal_at_center` from Route 102; the walk crossed two trainers' sight lines. It won the first fight with Tide at
3/27 HP, called `heal_at_center` again, was challenged by the second trainer (Wurmple, Ledyba) and lost all four.
The log has `whiteout` and `run_end: lost` (e000504, e000505); run.json status is `lost`.

40. `[blocker, missing feature]` **No tool can use an item in battle.** `use_item` is field-only (`not_in_overworld`,
    e000406) and `battle_turn` has no item action, although the rules allow items in battle. The player held 4
    Potions it could not use at 1 HP. The `use_item` docstring does not say it is field-only in its first words.
41. `[bug]` **`heal_at_center` walks a hurt team past unbeaten trainers.** From Route 102 it headed for a Center along
    the route and into two trainers' sight lines (e000379, e000425: `interrupted/dialogue`, then a trainer battle).
    It gives no warning that the path crosses a trainer, does not prefer a path that avoids sight lines, and may not
    have picked the Center the player expected (the player thought Oldale was behind it).
42. `[bug]` **No movement tool knows about trainer sight lines.** `walk_to` / `travel_to` path through an unbeaten
    trainer's line of sight as if it were empty floor; the player cannot ask for "a path with no trainer battle".
43. `[rough]` **Nothing tells a hurt player to heal with items before walking.** With Tide at 3/27 and 4 Potions in the
    bag the player chose the heal walk twice. Model judgement, but the result of `heal_at_center`, the guide and the
    rules block could say: the party is hurt and you carry Potions; use them here (`use_item` works in the field).
44. `[bug, old code]` **`battle_turn({"advance": true})` returned `menu_desync` at the start of both trainer battles**
    and once after a switch; the move menu was open each time and one B fixed it. Expected from the unloaded
    "What will" page fix (item 33); must be re-checked live after the reconnect.
45. `[rough]` **`advance_dialog` after a trainer's challenge returns `script_lock`** with the hint about unknown
    full-screen scenes and `help("new_game")`; the state was a trainer battle starting. The hint should say so.
46. `[bug, log]` **The last faint before a white-out has no `death` event** (Knot, e000502: `check-log`
    `faint_without_death`), and after the white-out the game revives the party, so `state.json` shows four living
    Pokémon the cast lists as dead (`cast_out_of_step` x3).
47. `[rough]` **A failed `heal_at_center` result carries `party_hp.before/after`** that look like a heal happened.
48. `[rough]` **The preview does not say that stat stages reset on a switch**, and its KO-chance lines read as
    survival guarantees ("0.1% chance to 4HKO") that the player over-trusted.
49. `[player]` **Sonnet's judgement cost the run**: it walked for a heal at 3/27 HP with Potions in the bag, twice,
    then kept switching fresh low-level Pokémon into a foe that out-sped them. The harness gave it no warning
    (items 41, 43), but a careful player would not have left the spot.

### After tides-03: fixed on `live-fixes`, waiting for a reconnect (D-146)
Items 40, 41, 42, 43, 45, 46, 47 are fixed in code (1613 tests pass). 44 is expected fixed by the unloaded D-145 batch.
48 (preview wording on stat stages and KO chances) and 49 (player judgement) are open.

**First things to check live after the `nuz` server is reconnected** (nothing from D-144, D-145 or D-146 has run):
1. `battle_turn({"advance": true})` at a battle start and after a turn: no `menu_desync`, no open move menu.
2. A Potion in battle: `battle_turn({"item": "Potion", "target": n})`: the battle bag's Items pocket, the party cursor, the waits.
3. `walk_to` / `travel_to` toward an unbeaten trainer: goes around, or stops one tile short with `trainer_ahead`.
4. `heal_at_center`: names the Center it chose; from Route 102 east it should be Oldale.
5. `help("rules")` and the server instructions carry the rules briefing.
6. `travel_to("<town>")` from inside a building walks outside.
7. An evolution scene (still never seen live).

## Run tides-04, stretch 1 (Opus player, server on `live-fixes` 6846051)
Truck to Route 102. Starter Mudkip (Bowline), Zigzagoon (Driftwood) on Route 101, Wingull (Spindrift) on Route 103,
May beaten. Spindrift died on Route 102 and the area was spent (the player ran). The player stopped there.

Live checks from the list above: 1 passed (39 turns, no `menu_desync`); 5 passed (`help("rules")` carries the
briefing; see item 55); 4 passed in part (`heal_at_center` from Littleroot and Route 101 chose Oldale). 2, 3, 6 and 7
did not come up. The D-143 gift guard held: the old save's party on the title screen was not logged.

50. `[player]` **Spindrift's death was a type mistake by the player.** It switched a Lv 2 Wingull (9/14) into
    Bellsprout's Vine Whip believing Water/Flying takes Grass at 1/4. It takes it at 1x (Water 2x, Flying 1/2), with
    Adaptability STAB on top. The log's `effectiveness: normal` is right; the player's report blamed the tool.
51. `[rough]` **Nothing shows what the foe does to a benched Pokémon before a switch.** `battle_preview` covers only
    the active one. The calc had every number needed to show "Vine Whip kills Spindrift" (item 50).
52. `[bug]` **`heal_at_center` reports a wild battle as `interrupted/script_lock`, mode `unknown`** (e000219, e000235,
    e000321, e000347; Route 101 grass). `find_encounter` reports the same thing as a battle.
53. `[rough]` **A heal walk took Route 101's one encounter without a word.** The only way from Littleroot to Oldale
    crosses grass; with balls received and the area unused, the walk started the counted encounter with the lead at
    10/26. `find_encounter` would have stopped with `encounter_at_risk`; the walking tools say nothing.
54. `[rough]` **`battle_preview` shows catch odds on an encounter `catch` will refuse** (`area_used`, Sentret e000346).
55. `[rough]` **The server instructions name the run the server started on** (`tides-03`) after the session moved to
    `tides-04`; `help("rules")` is right.
56. `[rough]` **`boss_info("May")` lists 16 teams** and does not say which one matches the player's starter.
57. `[rough]` **`step_budget` as a reason mid-dialogue** (`interact` e000093 after 28 steps, `advance_dialog` e000152
    after 33 of 200): both went on fine on the next call, but the reason reads like a limit was hit.
58. `[check]` `area_info` hidden slots show `chance: 0.0`, `odds_new: null`; DexNav is now on. Not looked into.

### After tides-04 stretch 1: fixed on `live-fixes`, waiting for a reconnect (D-147)
Items 51–56 are fixed in code (1626 tests pass). Item 52 turned out wider than noted: `walk_to` and `travel_to` had
the same fault. 57 and 58 are open. Game state left by the player: Route 102 (39,6), Bowline 14/26, Driftwood 14/14,
Spindrift dead and not yet buried, 8 Poké Balls, 5 Potions.

**To check live after the reconnect:** `switch_ins` in a real preview (real party fields into the calc); a walk that
meets a wild battle returns `interrupted/battle`; a walk toward unused grass with a hurt lead stops with
`encounter_at_risk`; `boss_info("May")` returns 6 entries; and the three still open from the earlier list (item in
battle, walk past a trainer, evolution).

## Run tides-04, stretch 2 (Opus player, server on `live-fixes` 36a0ec0)
Route 102 to Route 104 north. Poliwag (Whirlpool) caught on Route 104, Shroomish (Barnacle) in Petalburg Woods,
Spindrift buried, four trainers and the Aqua grunt beaten, Exp. Share received. No death. The stretch stopped at
e000884: the Twins on Route 104 north are a double battle and `battle_turn` refuses it
(`interrupted/double_battle_unsupported`, nothing pressed). Party: Barnacle Lv 9, Driftwood Lv 10, Whirlpool Lv 12,
Bowline Lv 15 (at the cap).

Seen working live for the first time: `trainer_ahead` stops (5), a wild battle met on a walk reported as a battle
(2), `bury`, `pc_deposit`/`pc_withdraw`, `party_order`, `buy`, `grind` (7 sessions), `use_item` Potion in the field,
`boss_info` by starter. Not seen: an item used in battle, `encounter_at_risk` on a walk, `switch_ins` acted on, an
evolution.

59. `[blocker]` **Double battles cannot be played.** `battle_turn` refuses them; Hoenn has unavoidable ones (the
    Mossdeep gym) and optional ones on routes. Needs its own design.
60. `[bug]` **Movement walks into a double-battle trainer without a word.** `travel_to(fight_trainers=True)` listed
    "Twins Gina & Mia" on the path like any trainer. Until 59 exists a double trainer must be a wall with a clear
    reason.
61. `[bug, rules]` **`heal_at_center` heals a dead Pokémon.** Spindrift (dead, still in the party) came back 14/14;
    the result showed it without a warning. The rule is that the dead are never healed: refuse until it is buried,
    as `grind` does (`fainted_member`).
62. `[bug]` **`grind` switched a Lv 2 bench Pokémon into the fight** (`slots=[1]`; Driftwood ended at 2/14). The
    danger switch took any "healthy" member. The new grind (D-148) switches only to a member the preview says the
    foe cannot one-shot; to check that this covers every method.
63. `[bug]` **`grind` goes on with no damaging PP left** (Bowline: Tackle 0, Water Gun 0) and **with a poisoned
    lead**; its stop hint speaks of HP only.
64. `[rough]` **The preview shows the calc's raw error for an immune or absorbed move**
    (`"error": "damage[damage.length - 1] === 0."`: Mud-Slap on Hoothoot, Water Gun into Water Absorb). The data is
    right; it should say no effect and why.
65. `[bug]` **`learn_move(None)` needs two calls to skip a move** (first: `failed/timeout` at "Stop learning
    Foresight?") and logs `move_skipped` twice.
66. `[rough]` **`travel_to("route-104")` from Petalburg loops on the gym-sign NPC**: the story gate (visit Norman
    first) is not in the graph, and the result does not say a script turned the player back.
67. `[bug]` **`travel_to` returned `trainer_ahead` while a wild battle was starting**; the next call failed with
    `not_in_overworld`.
68. `[rough]` **The heal hint ignores status.** A poisoned Pokémon is "hurt" and the hint offers Potions, not the
    Antidote; field poison was not checked for this ROM.
69. `[rough]` Small: `travel_to`'s hint says "walked through the grass" while `grass.avoided` is true;
    `trainers.on_path` keeps trainers the walk never met; the cap warning says "within one level of the cap" for a
    Pokémon at the cap.
70. `[gap]` No way to switch the Exp. Share off, so a capped lead keeps gaining. Built in D-148 (not live yet).
71. `[gap, from the grind agent]` A direct `use_item` of an Exp. Candy is not checked against the level cap by the
    rules engine (only Rare Candy is); candies used inside `grind` are not logged as `item_used` events.

### After tides-04 stretch 2: fixed on `live-fixes`, waiting for a reconnect (D-148, D-149)
Items 60–65, 70 and 71 are fixed in code (1674 tests pass). 59 (double battles) is open and blocks the run at the
Twins; 66–69 are open.

72. `[check]` `grind`'s `fainted_member` stop reads HP: a dead Pokémon the nurse already revived may not stop it.
73. `[rough]` The `switch_ins` warning treats a real calc `error` row as "no KO" instead of unknown.

**To check live after the reconnect:** `exp_share()` against what the game shows, `set_exp_share` through the bag;
`grind` with a target (candy count, order restored); a `no_effect` row in a real preview; `learn_move(None)` in one
call; `heal_at_center` refused with a dead member; plus the earlier open ones (item in battle, `encounter_at_risk` on
a walk, evolution).

### After the user's rulings on stretch 2 (D-150)
Items 66 (closed by ruling: `travel_to` is not story-aware; the stop explains itself), 67, 68, 69, 72 and 73 are fixed
in code (1702 tests pass). Open: 59 (double battles; the run is paused at the Twins).

74. `[rough]` `heal_at_center`'s step estimate for maps ahead plans with no objects and can route through a trainer's
    own tile; only the estimate, the walk reads live objects.
75. `[check]` `learn_move` with a slot given has the same dropped-press window on its first A; it fails honestly
    (`menu_desync`) but cannot retry safely without reading the yes/no cursor.

**Added to the live checks:** a walk ending on grass that starts a battle reports it; 8+ steps with a poisoned member
(HP must not drop); a `FACE_X_AND_Y` trainer passed from a side it cannot face; a repeated scripted stop says so.

### After D-151
68 reworked by ruling (status: inform, the player decides; `grind(allow_status=True)`). 74 fixed (kept; the user
said it was not needed). 75 closed by ruling. 1708 tests pass. Open: 59 (double battles; run paused at the Twins).

76. `[check]` The ability facts in the heal and grind hints are a hand-written table of ten abilities; Seaglass may
    have changed some of them. Replace with the ROM's ability descriptions once extracted.
77. `[check]` How the calc handles Seaglass-only moves, species and abilities is unchecked; the only calc failure
    ever logged was zero damage.

## Double battles build (D-152, D-154), 2026-11-20
Tasks 1 to 14 of `docs/superpowers/plans/2026-11-20-double-battles.md` are merged on `live-fixes` (1890 tests pass;
one unrelated failure, item 78). tides-04 is paused at the Twins and untouched; the `nuz` server still runs the old
code.

78. `[env]` `tests/test_wiki_layout.py::test_wikirc_loads_with_plugin_config` fails since 03:51 on 2026-11-20: it
    loads `config.py` from the user's other project `berlioz-claude-code-skill`, which no longer has
    `nano_banana_key`. Not caused by this repo.
79. `[limit]` An Encored Pokémon cannot be ordered to fight in a double battle: the game skips its move menu, the
    driver reports the order as possibly held and backs out. Encore, Disable, Taunt and Torment are not read from
    RAM (the game's refusal text stops the tool).
80. `[limit]` Spread moves are refused (`not_discovered`) until the show-targets screen has been seen once by the
    discovery step, which needs a party Pokémon that knows such a move.
81. `[limit]` Expanding Force by a grounded user is refused in doubles (terrain is not read there).

**Live task (Task 15), to run on a test copy of the Twins battle with the user at the desktop:** discovery step
`battle_doubles`; frame waits measured (each cap set to twice the largest of three runs; the 120-frame poll after a
move commit checked); the picker's direction and start; what B does on the right battler's menu with a left item
order; a refused move; a switch order; an item order; a forced replacement; hits and faints in the log against HP
changes; `check-log` on the test run. Then Task 16 lifts the wall and tides-04 resumes from its own stop state
(D-153).

### Live stage started, 2026-11-20 06:15
tides-04 was stopped with `./stop.sh` (state `stop-20261120-061527.ss0`, a spare copy in `saves/keep/`); the test run
`run-doubles-test` (story `pipeline-tests`) was created from a copy and loads it correctly: battle, format `double`,
the right party.

82. `[risk]` **The real run has never been saved in the game.** The battery save file next to the ROM was last
    written on 2026-11-17 and still holds the old test save; tides-04 exists only as the emulator's memory and its
    save states (the pipeline never uses the in-game SAVE). If the stop state could not be loaded the whole run
    would be gone, not just the progress since a save. The state did load on the test run. Worth a rule: save in
    the game at every Pokémon Center, or at least before `./stop.sh`.

### Live stage done on the test copy, 2026-11-20 (D-156)
`run-doubles-test` (abandoned afterwards) played the Twins battle through the pipeline, in-process: the driver, then
the same tool functions the MCP server exposes, with the recorder and the rules engine. Passed: reading, discovery,
orders with targets, refusals with nothing pressed, back-out, switch, item, spread and whole-field moves, forced
replacement, the refusal text paged with one A, the win, the event log (`battle_start` with `format`, one `turn`
per call with orders and `actives`, hits by position agreeing with HP, `ko` naming the right foe, `faint` then
`death` for ours, the dead refused as a switch-in), `save_game` (the "different game file" warning, "saved the
game", only the run's own battery file changed).

tides-04 was resumed from its own stop state at 07:03 (`recovery` e000885): battle, format `double`, the right party,
at "TWINS GINA & MIA would like to battle!". The `nuz` server attached to the session still runs old code: a
reconnect is needed before a player can use it.

83. `[bug, log]` A faint caused by the Pokémon's own move (Memento; Explosion would be the same, in singles too) is
    not tied to that move: `check-log` reports `moment_unattributed`.
84. `[rough, log]` A `death` event's cause names the first Pokémon of the foe's party, not the one that dealt the
    blow, in both formats.
85. `[rough]` The battle code's turn counter lives in memory: it restarts at 1 if the server restarts mid-battle.
86. `[rough]` The unknown-item hint in a doubles order says "nothing was pressed" twice.
87. `[check]` Not tried live: two empty positions at once; a battle against two trainers (those tiles stay walls);
    a learn-move or evolution prompt after a double battle; `heal_at_center`'s auto-save; partner battles.

## Run tides-04, stretch 3 (Opus player, server on `live-fixes` f171d8b), 2026-11-20
The first double battle of a real run: Twins Gina & Mia beaten in five `battle_turn` calls (one advance, four turns
of two orders), no faint. Then Rustboro City: Chingling (Buoybell) caught as the city's encounter, the team healed
and the game saved by `heal_at_center` (`saved: true`; the run's own battery file was written at 07:18, the first
in-game save of the run). Party: Barnacle Lv 10, Driftwood Lv 10, Whirlpool Lv 12, Bowline Lv 15 (cap, 445 exp to
the next level, Exp. Share on), Buoybell Lv 6. `check-log`: complete.

Seen working live for the first time on a real run: orders with targets; hits by position with rising turn numbers
(1 to 4); `ko` for the right foes; the preview's damage ranges (7 against a predicted 7 to 9; 9 and 9 against 9 to
12 and 8 to 10); the wall lift (the walk to Rustboro); the auto-save after a heal.

88. `[rough]` **The player could not find an example of the orders form** and guessed it (rightly). The
    `battle_turn` docstring has one, far into a long paragraph; the guide has none.
89. `[rough]` **Bide's "unknown: not known to be safe" warning on every row** (a Lv 6 Seedot), on the field and on
    each bench Pokémon. True, but noise: a bound (twice the damage it took, capped) would say more.
90. `[rough]` **A damage row with min equal to max and `ko: null`** at very low damage (Tackle at -1 and -4
    Attack: 9 to 9 and 4.5 to 4.5). Looks like rounding at one or two HP of damage; the KO line is missing.
91. `[rough]` **The cap warning does not say how much exp is left** before the capped Pokémon levels (the player
    had to call `team`: 445), and it is absent from `catch` results.
92. `[rough]` `find_encounter` inside a building says only that the map has no encounter tiles; it could say the
    town's outdoor map has grass.
93. `[check, log]` The `catch` event e000985 has `nickname: null` although the `nickname` event e000976 came before
    it (the catch was logged late, after the heal). The cast should still fold them; not looked into.
94. `[check]` Not seen: a second order aimed at a foe that the first order knocked out (the battle ended on it).

### After tides-04 stretch 3: fixed on `live-fixes`, waiting for a reconnect (D-158)
Fixed: 83, 84, 86, 88, 89, 90, 91, 92, 93, and 85 (D-159). Still open: 87 and 94 (not seen live).
None of the fixes has been seen live yet; the Roxanne stretch is the first chance.

## Run tides-04, stretch 4 (Opus player, server on `live-fixes` be5d2e5), 2026-11-20
Result: **Roxanne beaten, Stone Badge, nobody died.** Cap now 19. Healed and saved in the Rustboro Center. Team:
Bowline (Mudkip 15), Barnacle (Shroomish 14), Driftwood (Zigzagoon 12), Whirlpool (Poliwag 14), Buoybell (Chingling 11),
Harpoon (Nidoran♂ 13, caught on Route 116). `check-log`: 1 gap (e001025, a ko that names no move). The player used
`press_buttons` five times, for menu cursors and text only. During the stretch a whole-repo audit ran (20 findings,
reported to the user); the player was warned mid-stretch about grind's unguarded lead and the 3-hit multi-hit numbers.

95. `[bug]` `grind` and `party_order` fail with menu_desync inside the Rustboro Pokémon Center ("open the slot's
    submenu: pressed A 1x and the expected state never showed"); the same `party_order` call works outside and in the gym.
96. `[bug]` An Encore-locked lead: `grind` and then `battle_turn {"move":1}` say "the move menu did not open after A on
    FIGHT; nothing further was pressed", but the game used the locked move and a turn passed. The hint is false.
    (Known limit: Encore is not read from RAM.)
97. `[rough]` `grind` result: every member shows `skipped.exp_share: "lead_at_cap"` with a Lv 12 lead; one run said
    `restored.exp_share: false` while `exp_share.on` was true; one run left the Exp. Share off and the party order
    changed. 7 battles on Lv 5 wilds gave one level: slower than hand-fought battles with the Exp. Share on.
98. `[bug]` `learn_move` with a slot failed 4 of 4: slot 0 gives forget_refused ("an HM move?" for Absorb, Tackle);
    slots 1, 2 give menu_desync ("forget cursor is 0, expected 1 after Down"). The screen cursor had moved in one case
    while RAM read 0. Each `move_learned` event then says `forgot: null, reason: "free slot"`: wrong in the log.
99. `[bug]` A trainer's after-battle line ("I'm in shock--I lost?") read as `prompt_kind: yes_no`; `battle_turn advance`
    and `advance_dialog` refuse or loop; needed `press_buttons` A.
100. `[bug, preview]` Sturdy ignored: Water Gun on a full-HP Geodude shows "guaranteed OHKO"; it lived at 1 HP twice.
101. `[bug, preview]` Damage against Roxanne's Lileep overstated by 30 to 40% (Double Kick predicted 16-20, dealt 12;
    Confusion predicted 7-9, dealt 5). Other rows in the same fight matched. Cause unknown (its stats, an item, a
    Seaglass change?). Overstating our damage is the unsafe direction for planning a KO.
102. `[bug]` `battle_turn` item `target` is 0-based and the docstring does not say so: `target: 5` healed slot 6.
    `use_item` is 1-based. Cost a Potion and a turn with a Pokémon at 7 HP.
103. `[rough, preview]` Ingrain's heal in `end_of_turn` often did not happen.
104. `[bug, preview]` Leech Seed shown as "works" against a Grass type.
105. `[bug, preview]` Fake Out not flagged on turn 1 (order "you first", act 1.0); ours flinched.
106. `[rough]` The cap warning said "up to 61 exp" for a KO that gave 12.
107. `[rough]` The watchdog's `goals_since_progress` climbed to 38 through won battles and a catch.
108. `[rough]` `travel_to` knows no building names ("Rustboro City Gym": bad_target); `[11, 3]` works but the result
    says `map_name: "Rustboro City"` inside the gym.
109. `[rough]` Two trainers (Johnson, Clark) stood so that walking between them starts a two-trainer battle; the player
    went round and fought each alone. The wall worked as designed.

### After the third audit (D-161, D-162): fixed on `live-fixes`, waiting for a reconnect
Audit findings 1 to 5, 7 to 10, 12 to 20 fixed; 6 and 11 wait for the user's answer. From stretch 4: item 101 explained
and fixed (gender for Rivalry; the hit record read HP after Ingrain's heal), item 106 fixed (the exp bound is exact on
the logs). Still open from stretch 4: 95 to 100, 102 to 105, 107 to 109. Suite 2037 passed, 0 failed.

### Future work named by the user (D-163)
- **Fly (HM).** Not started. Needs: the Fly map screen discovered per ROM; `travel_to` fly edges (visited places only,
  outdoors only, badge held, a party member that knows the move); the rule that a tool never presses on an unknown
  screen applies to the Fly map too. Design before the run gets the HM.
- **Running** (Seaglass: auto-run toggled with R, D-026). Design in progress; off until checked live on a test run.

### After D-166: stretch-4 faults fixed on `live-fixes`, waiting for a reconnect
Fixed: 96, 97, 98 (needs discovery), 99, 100, 102, 104, 105, 107, 108, the KO with no move, the hatch scene.
103 was not a fault. 95 only narrowed (diagnostics added). Running: reworked, held on its branch until checked live.
Owed on a test run: running checks (spec), `party_order` in a Pokémon Center, `nuz discover --only learn_move`,
`--only run_state`, `--only egg_hatch`, an Encore turn.

### Live checks on `run-live-checks` (a copy of tides-04's state), 2026-11-20 (D-167)
110. `[bug]` A TM could not be used through `use_item` ("item menu: 0 candidate action lists for 4 entries"): fixed,
     confirmed live up to the learn question.
111. `[bug]` `use_item` reports the learn-move prompt while the screen is still one text page before the YES/NO box;
     the `learn_move` discovery pressed A on that page as if it were Yes. Being fixed with the cursor redesign.
112. `[rough]` The `run_state` discovery cannot single out the auto-run flag by itself (found by hand: sb2 + 0xF2C bit 0).
Item 95 fixed and confirmed live. Running merged after its live checks.

## Run tides-04, stretch 5 (Opus player, server on `live-fixes` 70ad874), 2026-11-20
97 tool uses, 16 minutes. Devon errand done: theft scene, Rusturf Tunnel (Aqua Grunt beaten, Devon Parts back), Letter
and PokéNav from Mr. Stone. Caught Snubbull "Bollard" (Rusturf Tunnel, to BOX1). Bowline evolved to Marshtomp (16).
Nobody died. Healed and saved in the Rustboro Pokémon Center. Next: Mr. Briney on Route 104, then Dewford.

113. `[bug]` `nickname` after a catch with a full party: returned interrupted/menu_desync ("the keyboard is still open
     after OK") though the name was taken and the game showed "Bollard was transferred to SOMEONE'S PC."; then
     `advance_dialog` refused with naming_keyboard. The player needed two `press_buttons` A (with `look`).
114. `[bug, risk]` `battle_preview` does not grow Rollout: shown 8.6 to 10.8% each turn, real hits 4, 8, 13 HP (about
     28% on the third). The preview showed LESS than the game dealt. Same class to check: Fury Cutter, Ice Ball, Echoed Voice.
115. `[bug]` Evolution after a trainer win: `packet: null`, `packet_note` "no party Pokémon named 'Marin got ¥220 for
     winning! What? Bowline'" (name parsed from joined pages). The learn prompt after it also had no packet, and the
     `move_learned` event has `mon: null`, `forgot: null`.
116. `[bug]` `pc(box="1")` returned BOX2; the docstring says the box counts from 1 (missed by the 0-based change, D-167).
117. `[rough]` The forced Match Call tutorial (start menu, POKéNAV, MATCH CALL, call Mr. Stone) has no goal tool: about
     18 calls, 8 of them `press_buttons` after a `look`.
118. `[rough]` `travel_to("Devon Corporation")`: unknown place, empty `did_you_mean`; `travel_to([0,3,30,10])` said not
     walkable, so the scene tile (30,9) was guessed.
119. `[rough]` `interact("right")` beside the grunt: no_dialogue and one tile moved; the object had moved after its
     line and the positions were stale. A second `interact` worked.
120. `[rough]` Learn-move packets show `upcoming.level_cap: null` while the cap is known (19).
121. `[bug]` `check-log` now shows 4 gaps (was 1): the evolution event e001677 has no personality, so the cast lost
     Bowline (cast_out_of_step at e000131 and e001819). Follows from 115; the comic writer's cast is wrong until fixed.

## Run tides-04, stretch 6 (Opus player, server on `live-fixes` 70ad874), 2026-11-21
About 200 tool calls. Rival May beaten on Route 104; Briney's boat to Dewford; Letter delivered to Steven (TM47);
caught Sandshrew "Dune" (Route 106) and Zubat "Squall" (Granite Cave), both to BOX1. Nobody died. Healed and saved in
the Dewford Pokémon Center. Faults 113 to 121 stayed open by the user's choice (D-170: play on, log everything).

122. `[bug]` `buy("Poké Ball", 6)` from the Rustboro Center: twice interrupted/map_changed at the Center's door with 0
     steps, no progress on a repeat; inside the Mart on the entrance warp (3,7) it walked back out. Worked only after a
     hand `walk_to(3,5)`.
123. `[bug]` Briney's boat ride: `get_state` / `advance_dialog` report `prompt_open: true` with empty text and no prompt
     on screen; `advance_dialog` returns choice_prompt, 0 steps.
124. `[rough]` A PokéNav Match Call box (Dad's call: icon plus text) is not recognised by `advance_dialog`: about 9
     single A presses with a `look` each (same family as 117).
125. `[bug]` `find_encounter` on Route 106 and Dewford Town: no_encounter_tiles, each hint pointing at the other map.
     Route 106's light sand patches do give encounters (a wild Sandshrew started there): the tile detection misses the
     sand behaviour. Dewford Town's own encounter is unused and may be reachable the same way.
126. `[bug]` `walk_to(55,14)` on Route 106 returned interrupted/trainer_ahead (Fisherman Elliot) while a wild battle
     had started (mode battle, rules.species 27). Expected reason battle.
127. `[bug, worst]` Ladder warp loop: arriving on Granite Cave 1F (24.7) at (5,10) from Steven's room (24.10) leaves the
     player on the warp tile; every `walk_to` / `travel_to` / `heal_at_center` leg re-entered the warp. `heal_at_center`
     and `travel_to` each burned 50 legs (leg_budget). One Right press by hand got out.
128. `[bug]` 113 again on both catches (Dune, Squall): `nickname` menu_desync, two hand A presses each.
129. `[rough]` Briney's cottage (17.0): `walk_to` took 7 to 11 steps for 1 to 3 tiles; object list stale (Briney shown
     at (6,3), was at (6,6)), `interact` no_dialogue. Same family as 119.
130. `[rough]` `area_info` puts Dewford, Route 106 and Granite Cave in segment 5 ("no path without Surf") with a
     segment_conflict; they are reached by Briney's boat at 1 badge.
131. `[rough]` `travel_to("Mr. Briney's Cottage")`: bad_target, suggests "marine cave" (same family as 108, 118).
132. `[rough]` `battle_turn({"run": true})` right after a battle started from `travel_to` returns not_my_turn: one
     extra advance each time.
133. `[check]` `pc` shows boxed Pokémon at their capture HP (Dune 18/28, Bollard 7/22): confirm against the game.

## Run tides-04, stretch 7 (Opus player, server on `live-fixes` 70ad874), 2026-11-21
102 tool uses. Caught Nincada "Sandpiper" (Dewford Town, to BOX1); Harpoon evolved to Nidorino; three gym trainers
beaten; Bowline at the cap (19). **Stopped inside the Brawly battle, turn 5, at the action menu** (`ask_user` q002
open): Makuhita down; Heracross 19 at 49/65 with +1 Atk/+1 Def and a Sitrus Berry, faster than all but Whirlpool, one
move away from a KO on every party member; Meditite 16 behind. Harpoon out at 33/50. The player judged the fight from
types before entering; the numbers exist only inside the battle. Waiting for the user's decision.

134. `[gap, cost the run this position]` No damage numbers against a boss before the battle starts: `boss_info` lists
     the team, `battle_preview` works only in battle. The player entered on a type estimate and underrated Heracross.
135. `[bug, risk]` Bulk Up: "works: unknown, EFFECT_BULK_UP is not modelled". Brawly's whole team carries it and uses it
     on turn 1; no warning that the next hit would jump (Knock Off on Harpoon 44-52% became 64-76%).
136. `[bug]` 125 again: `find_encounter` and `grind` return no_encounter_tiles in Dewford Town and on Route 106, hints
     pointing at each other (Center says Dewford, Dewford says Route 106, Route 106 says Dewford).
137. `[bug]` `walk_to(17,21)` returned done/reached while a wild battle had started; only `rules` showed it (see 126).
138. `[bug]` `species_info("Nidoran♂")`: unknown species, with "Nidoran♂" in its own did_you_mean; id 32 worked.
139. `[bug]` `grind(slots=["Harpoon"])` never put Harpoon in front with the Exp. Share off; it led with Bowline, about
     27 exp per battle, estimate 84 to 149 battles.
140. `[bug]` 115 again: the evolution event after `battle_turn({"evolution": "allow"})` has from, to, to_species and
     personality null.
141. `[bug]` 127 again at the gym entrance: `walk_to` off the arrival tile went back to Dewford Town.
142. `[rough]` `walk_to` unreachable 7 times on tiles beside gym trainers, with no reachable neighbour named.
143. `[bug]` Laura battle: the KO event says effectiveness "normal" while the text said "It's super effective!"
     (Double Kick on Sneasel).
144. `[bug]` Makuhita: the hits record shows Peck as 18 damage (36%), under the preview's 52-64%: it is net of the
     Sitrus heal (real hit about 30).
145. `[rough]` Makuhita preview: "speed: you first" beside order "foe first" (Fake Out), and Fake Out still assumed on
     later turns.
146. `[rough]` `boss_info` gives no tile for the leader; in the dark gym objects show only when near.
147. `[check]` Controller's read of the open battle: Bullet Seed on Harpoon (33/50) shows min 24%, max 80% and
     "approx. 95.7% chance to OHKO"; a KO needs 66%, so only 5 hits can do it. The KO chance looks overstated.
148. `[rough]` Two gym trainers (Lilith, Brenden) with overlapping sight were skipped: two-trainer battles unsupported.

## Run tides-04, stretch 8 (Opus player, server on `live-fixes` 70ad874), 2026-11-21
About 180 tool calls. The user's ruling (D-171): the player decides. **Brawly beaten, 2 badges, cap 24, but four died**
in the Heracross fight: Harpoon (crit Knock Off), Whirlpool (Hypnosis missed, Knock Off), Buoybell (Knock Off before
acting), Barnacle (crit Arm Thrust, after its Stun Spore and Leech Seed turned the fight). Driftwood (Sand Attack,
Headbutt) and Bowline finished it. All four buried (BOX14). Box Pokémon raised in Granite Cave; party now Bowline 23,
Driftwood 19, Sandpiper 15, Squall 15, Dune 16, Bollard 16. Boat to Slateport, healed and saved. **Stopped on a
puzzle (`ask_user` q003):** Aqua grunts queue at the Oceanic Museum door (story flag 882, object at 0.1 (28,28)); the
shipyard NPCs gave only generic lines. Devon Parts not delivered.

149. `[rough]` `user_answer` for q002 (a battle ruling) wrote its wiki line to the Dewford Town area page as a puzzle.
150. `[bug]` 147 confirmed: multi-hit KO chance overstated. Arm Thrust on Barnacle at +2: "guaranteed OHKO" with a
     minimum of 56.6%; real 3 hits, 45 damage, Barnacle left at 8/53. Overstating is the safe side, but it made a
     survivable switch look impossible.
151. `[bug]` Sitrus Berry not in `end_of_turn`: foe at 29/65 predicted 21 at turn end; the berry fired next turn before
     its move (to 42). The hit event on Driftwood's Headbutt has `hp_before` 7 / `hp_after` 8, damage null.
152. `[gap]` Trainer items are not foreseen: Brawly's two Super Potions came after "guaranteed OHKO" rows.
153. `[bug]` `assumed_moves` picks 0-PP moves; `battle_turn {"move": 2}` then fails illegal_action (0 PP).
154. `[bug]` `grind` drained Bowline's PP (never stops for no PP), asked for `party_order(0,1)` after a stop inside a
     battle, then reported `restored: true` against the changed order: the original lead was never put back.
155. `[rough]` `heal_at_center` / `travel_to` interrupted 5 times by wild battles on used areas (advance plus a move each).
156. `[bug]` `interact("up")` below the Dewford Center door pressed Up and walked through the warp.
157. `[bug]` 123 again on the boat to Slateport: `choose(1)` interrupted/choice_prompt mid-cutscene, stale
     `prompt_open`, once `mode: menu, menu: start` while the boat sailed; the stale prompt then blocked
     `advance_dialog` on Roxanne's Match Call (8 hand A presses).
158. `[bug]` 127 again: `travel_to 9.1` from the shipyard door warp (2,14) looped 50 legs, each "done/reached".
159. `[bug]` `walk_to` to the museum door tiles walked 63, 31, 28 steps away and said unreachable; the blocker (a queue
     NPC) was not named.
160. `[rough]` 108 again: `travel_to("Slateport City: Stern's Shipyard")` bad_target.

## Run tides-04, stretch 9 (Opus player, 52 tool uses), 2026-11-21: museum puzzle, hint not found
The player talked to every NPC it could see in the shipyard, the queue and nearby; nothing set flag 882. It saw ONE
object on shipyard 1F (local id 2 at (10,7)) and no Dock. The controller then read the ROM: the only `setflag 882` is in
Dock's script (0x082A12C4, text "Hi, I'm DOCK ... Are they DEVON GOODS?"), and the shipyard 1F object list has four
objects: Dock local id 1 at (5,5) with no hide flag, id 2 at (10,7), id 3 at (18,8), id 4 at (12,11) (flag 869).

161. `[bug, cost a whole stretch]` `get_state(detail=True)` on shipyard 1F listed one object of four; Dock at (5,5)
     (no hide flag) was not listed, so the player concluded he does not exist. To confirm live.
162. `[gap]` A closed story gate names only the flag ("flag_clear:882"); the ROM knows which script sets it and which
     object runs that script. `travel_to` could name it ("set by the NPC at 9.0 (5,5)").
163. `[bug]` 119 again: `interact("right")` toward a wandering NPC returned no_dialogue and walked one tile, twice.
164. `[rough]` An object behind a fence (shipyard 2F (10,7)) carries no mark that no tile beside it is walkable.

## Run tides-04, stretch 10 (Opus player, about 120 tool calls), 2026-11-21
Dock was at shipyard 1F (5,5) as the ROM said; talking to him opened the museum. Two Aqua grunts beaten, Devon Parts
delivered. Route 110: caught Ekans "Hawser" (to BOX1), rival May and five trainers beaten, Driftwood evolved to Linoone.
No deaths. Healed and saved in Mauville's Pokémon Center. Party: Bowline 24 (at the cap, Exp. Share on), Driftwood 21,
Dune 19, Bollard 19, Squall 18, Sandpiper 17. q003 was solved by the controller from the ROM, not answered by the user.

165. `[bug]` 161 confirmed live: `get_state(detail=True)` on 9.0 lists only object id 2 and the follower; Dock (id 1 at
     (5,5)) is on screen (`look`) and talks (`interact`). `walk_to(5,6)` there says not walkable.
166. `[bug]` `catch("Poké Ball")`: the ball was thrown and broke free, result interrupted/unknown_screen with mode
     "bag" (the Balls pocket still open). A second `catch` worked.
167. `[check]` Catch odds 33.7% at full HP, 78.5% at half HP for the same ball: the jump looks too large.
168. `[bug]` 113 again (Hawser).
169. `[gap, risk]` `battle_preview` gave no warning of Rough Skin (Carvanha) on contact moves; the hit's HP was logged
     unknown. Damage to OUR Pokémon that the preview did not show.
170. `[gap]` Held Oran Berries (Plusle, Minun) not warned (same family as 151).
171. `[gap]` Magnitude always "damage unknown", no range across its power roll.
172. `[bug]` 150 again: Pin Missile "guaranteed OHKO" with minPct 53.8%.
173. `[bug]` After a trainer's last Pokémon fainted, `battle_turn` returned prompt_kind yes_no on plain text ("Have you
     no compassion or pity?"); `advance_dialog` then said "battle started".
174. `[bug]` 115 again: Driftwood's evolution packet null, money line read as a name; the next learn prompt too.
175. `[rough]` two_trainers stop for Isabel/Kaleb and Edward/Alyssa: each was an ordinary single battle when talked to.
176. `[rough]` `heal_at_center` from Route 110 chose Slateport (116 steps); the way back cost 5 forced wild battles.
177. `[bug]` `walk_to(6,39)` on Route 110: 22 steps to (5,38), then "unreachable" (see 159).
178. `[gap]` 162 again: `travel_to` Mauville no_path on flag_clear:837 at (9,80); walking there fired the Birch scene
     that sets it. The hint could say a scene at that tile opens it.

## Run tides-04, stretch 11 (Opus player; cut once by the usage limit, resumed), 2026-11-22
Caught Volbeat "Beacon" (Route 117, to the PC); Dune evolved to Sandslash (22); Wally, Breeder Isaac and three gym
trainers beaten; Exp. Share off (Bowline at the cap). No deaths. **Stopped on the Mauville Gym barrier puzzle
(`ask_user` q004)**, standing in the gym (10.0) at (7,12), saved. Wattson not fought. Routes 111 and 118: grass out of
reach for now.

179. `[bug, blocks the gym]` `walk_to` in the Mauville Gym does not treat floor-switch tiles as special: the route to
     (8,9) steps on the switch at (4,12), flips the barriers and ends stuck at (7,12), three times; often 13 to 26
     steps of wandering, then unreachable. `heal_at_center` inside: no_path "even with every gate open" (the world
     graph does not know the barriers).
180. `[bug]` `find_encounter` contradicts itself: Route 111 no_encounter_tiles, then from Route 118 "Route 111 has land
     encounters 35 steps away".
181. `[bug]` `find_encounter` / `grind` on Route 117 from (47,5) keep choosing the fenced day-care grass at (52,1):
     unreachable. Worked after a hand walk to (31,14).
182. `[bug]` 127 again: `pc_deposit(Bowline)` failed twice with map_changed, 0 steps, from the Center's door warp.
183. `[bug]` 150 again, and worse: Fury Swipes "guaranteed OHKO" on a 22/35 Whismur (did 21; its min 34%); Double Kick
     shown 228 to 271% on Poochyena, hit once for 16.
184. `[bug]` `battle_turn` with Rollout returned failed/timeout though it played the whole lock, knocked out both foes
     and reached the battle's end.
185. `[bug]` 113 again (Beacon), 4 extra calls.
186. `[gap]` `boss_info("Wally")`: unknown boss; rival battles are not in the boss data.
187. `[gap]` 178 again: gym closed by flag_clear:804 until Wally and his uncle were talked to.
188. `[bug]` Evolution, then "Delete a move to make room for Crush Claw?": packet null; `learn_move(1)` refused
     not_my_turn with the prompt on screen; after a hand A it worked but stopped on unexpected_text; `advance_dialog`
     script_lock; 4 hand A presses.
189. `[bug]` 154 again: `grind` left the order changed (it named the fix).
190. `[bug]` 161 again: `get_state(detail=True)` listed 3 of the gym's visible trainers.
191. `[rough]` `advance_dialog` after Wally's battle stopped on step_budget mid-scene.

### Stretch 11, second part: Wattson beaten, 3 badges, cap 29, no deaths
The gym was passed by single-tile hops (controller's guidance; q004 never answered by the user): (3,9) switch, round to
(8,9) switch, then `walk_to(5,3)`. Switches at (4,12), (3,9), (8,9) and one near (0,15); each sets a configuration.
Dune (Sandslash) beat all four of Wattson's with Magnitude. Healed and saved in Mauville's Center. Exp. Share still off.

192. `[bug]` 188 detail: with "Delete a move to make room for Crush Claw?" (Yes/No) on screen, `learn_move(1)` says
     not_my_turn ("the field's question is not open") until one hand A opens the forget screen.
193. `[bug]` 179 again: `heal_at_center` no_path from Wattson's tile after the badge; `walk_to(4,19)` worked.
194. `[bug]` 144 again: the hit log shows the net HP change when a Sitrus Berry heals in the same turn (Magnitude 5:
     24 damage, logged 6).
195. `[rough]` `walk_to` to one adjacent tile reports 2 to 4 steps (turns counted as steps).
196. `[note]` The controller's resume note guessed the wrong screen (a nickname screen; it was a move-learn prompt):
     a resume message should tell the player to look, not say where it is.

## Run tides-04, stretch 12 (Opus player), 2026-11-22
HM06 Rock Smash got and used on Route 111 (through `interact`); caught Bonsly "Breakwater" (Route 112), Growlithe
"Lantern" (Fiery Path), Spinda "Eddy" (Route 113), all to the PC; Squall evolved to Golbat, Sandpiper to Ninjask; four
trainers beaten. No deaths. Healed and saved in Fallarbor's Pokémon Center. 3 badges, cap 29. Route 111's own
encounter (desert) waits for the Go-Goggles.

197. `[bug]` `travel_to` / `walk_to` do not know the Route 111 sandstorm: routes into "The sandstorm is vicious" at
     (0,28) and three times at (16,40) (repeated_stop). A trainer's sight line (Wilton at (9,27)) is treated as a
     wall, so the planner chose the desert instead of naming the trainer in the way. `travel_to("Lavaridge Town")`:
     no_path "even with every gate open".
198. `[bug]` `party_order` failed twice on the first try: menu_desync "open the slot's submenu: pressed A 1x and the
     expected state never showed" (sMenu ids [0,35,1,2,8,32,7]); the same swap with slots in the other order worked once.
199. `[bug]` 113 again, three times (Breakwater, Lantern, Eddy).
200. `[bug]` `nickname("Beacon Fire")`: unsupported_character, "the keyboard has no [' ']", while the printed grid
     shows spaces.
201. `[bug]` 125 again: `find_encounter` sees neither the desert sand nor Route 113's ash grass.
202. `[gap, risk]` Nature Power: "works: unknown", no damage, no unsafe mark on switch-ins, though it can be a 4x STAB hit.
203. `[bug]` At -2 Sp. Atk Bowline's Water Gun still showed 22.8 to 34.2%, the same as at -1 (real about 23%): a
     stat stage not applied to OUR damage (overstated). Check the same on the foe's side.
204. `[gap]` Choice lock / Gorilla Tactics (Mankey): nothing shown before the lock was inferred.
205. `[bug]` 115 again twice (Squall, Sandpiper): packet null, money text glued to the name, learn packets null.
206. `[bug]` 124 again (Wally's Match Call): stale prompt_open, four hand A presses.
207. `[bug]` `pc_deposit` in Fallarbor's Center: unreachable "no walkable way to (10,2): walls, water or one-way
     ledges"; an NPC stands on the PC-front tile. Misleading hint, and the PC could not be used.
208. `[bug]` `get_state` read mode "battle" (enemy [] once, a bad_checksum party slot once) for a moment after catches.

## Run tides-04, stretch 13 (Opus player, about 265 tool calls), 2026-11-22
Caught Nidorina "Cowrie" (Meteor Falls) and Lotad "Kelp" (Route 114), both to the PC; Bollard evolved to Granbull
(Fairy/Fighting here); six trainers beaten. No deaths. Healed and saved in Fallarbor, then **stopped on a route block
(`ask_user` q005)** on Route 113 (0,6): the cable car is closed by story flag 819 and no Magma scene fired in Meteor
Falls. The controller read the ROM: flag 819 is set by the Meteor Falls Magma/Aqua scene (script 0x082C6FD0), fired by
ONE coordinate trigger at (14,18), elevation 4, on the map whose Route 114 warp is at (27,18), while var 0x40BF is 0.

209. `[bug, major]` `travel_to` east over Route 113 from Fallarbor looped 50 legs between 0.13 (43,6) and 0.28 (0,6),
     about five times (leg_budget, no progress); `walk_to` from Route 113's west end walked back into Fallarbor. The
     beaten Picnicker Sophie stands on (7,6) and blocks row 6; the planner does not see her.
210. `[bug]` 197 again: every route south (`travel_to` Fiery Path, Mauville, `heal_at_center`) goes through the desert
     tile (12,44): repeated_stop. `walk_to(11,40)` unreachable though one Up press from (11,44) moved freely.
211. `[bug]` 127 again in Meteor Falls: `travel_to [0,30]` looped 50 legs Meteor Falls / Route 114 from the warp tile
     (27,18), every leg "done/reached"; after stepping off, `walk_to(6,39)` left through Route 114 and said "reached".
212. `[bug]` Trainers hidden in Route 113's ash (Sophie, Coby) are in no trainers / on_path list and not in the sight
     model; three beaten trainers (Lung, Wyatt, Lawrence) read as unbeaten ("three trainers see (71,3)").
213. `[bug]` 125 again: Route 114's brown fields and Route 113's ash start wild battles while results say grass
     avoided; `find_encounter` no_reachable_encounter_tiles.
214. `[rough]` Unreachable hints blame "walls, water or one-way ledges" when the cause is an object (item ball on
     (79,5)) or elevation (the smash rock at (22,69) is reached only from (22,68)).
215. `[bug]` 115 again (Bollard's evolution; Rage Fist learned with `forgot` null though Bite was forgotten).
216. `[bug]` 113 again twice (Cowrie, Kelp); `get_state` briefly "battle" after the catch (208).
217. `[gap]` 162 again: flag 819 named with no hint; the ROM names the scene and its trigger tile.
218. `[rough]` `heal_at_center` picks Centers behind the sandstorm, or says "Rustboro City is nearer (143 steps)" over
     a path the walk tools cannot take; `area_info` says Fiery Path needs Strength though the player walked through it.
219. `[rough]` `stats_note` "hp 88 vs 87" right after a level-up (stale read).

## Run tides-04, stretch 14 (Opus player, 109 tool uses), 2026-11-22
The Meteor Falls scene fired on (14,18) as the ROM said. On the way back `travel_to` to the cable car took the player
through Route 111 into the desert's north-west vestibule (about x 9 to 17, y 38 to 45), where the sandstorm triggers
push back; the player reported being trapped ("one-way ledges") and stopped unsaved at (17,38). No deaths, no catches.
The controller read the map: (12,39) and (13,39) are elevation-0 transition tiles (stairs) between the elevation-4
plateau (row 38) and the vestibule, and (17,37) is plain walkable ground: probably not ledges at all; a first tap in a
new direction only turns, which reads as "does not move". Sandstorm triggers (var 0x4003, script 0x082898BD) sit on
(12,44), (13,43), (14,42), (16,40), (17,39), (18,38). North and south Route 111 join only through the desert or
through Fiery Path.

220. `[bug, major]` 197/210 again: `travel_to` to the cable car (Route 112 (26,31)) from Route 112 north planned
     through Route 111's desert instead of Fiery Path, and stopped on the sandstorm trigger (12,44). The scripted
     push-back tiles are coordinate triggers in the ROM; the planner does not treat them as closed without the
     Go-Goggles. `walk_to` targets route across them too.
221. `[bug]` 209 detail: the Fallarbor / Route 113 seam works only on row 10 (Sophie sleeps on (7,6) for good; rows 5,
     7, 8 are cliff or solid). `travel_to [0,28,1,10]` still looped through (43,6).
222. `[note]` The controller's briefing was wrong twice: the three Route 113 trainers at (71,3) were NOT beaten (the
     tool was right; it was a real double battle, then a third trainer), and "cross on row 7 or 5" does not exist.
223. `[bug]` 173 again after the double battle: the losers' line returned as a yes_no prompt; `advance_dialog` said
     "battle started" with an empty action; three hand A presses, then the next trainer's battle opened.
224. `[rough]` A first direction tap that only turns the player looks like a blocked tile to the player; `walk_to`
     of one tile should be used, or `press_buttons` should say "turned, not moved".

## Run tides-04, stretch 15 (Opus player, 287 tool uses), 2026-11-22
Out of the sandy corner by the stairs at (13,39) (not ledges; the (17,37) way did not move in the live game though the
grid says walkable). Fiery Path, cable car (open), Mt. Chimney: Tabitha and Maxie beaten with no losses. Squall
evolved to Crobat. Caught Spoink "Spring" (Jagged Pass). Healed and saved in Lavaridge. **Stopped at the Lavaridge
Gym puzzle (`ask_user` q006)**: steam floor with hidden holes to the basement (4.2). The controller computed a route
from the ROM's warp table and tile behaviours (0x68 hole on 1F, 0x29 geyser on B1F, 0x3B south ledge).

225. `[bug]` `walk_to(17,37)` from (17,38) on Route 111 said "reached" in 2 steps; the screen did not move. Farther
     targets walked 43 and 181 steps across the sandstorm triggers (220).
226. `[rough]` Mt. Chimney: a dozen screen-picked targets came back "not walkable"; `get_state(detail)` gives no
     layout and does not say which object is a trainer or the boss (about 15 calls of probing).
227. `[bug]` 127 variant: on Fiery Path's arrival warp one Down press warps straight back out.
228. `[rough]` `heal_at_center` at Route 112 (11,37) chose Fallarbor (332 steps); Lavaridge is next door behind a ledge.
229. `[bug]` 113 again (Spring).
230. `[bug, risk]` `battle_preview` `ko` text against a damaged foe is wrong both ways: Camerupt at 30/82 with Water
     Gun 34.1 to 43.9%: "6.3% chance to OHKO" (most rolls KO); Gligar at 42/74 with max 51.3%: "guaranteed 2HKO"
     (true, but read as a finish). Check that `ko` uses current HP.
231. `[gap]` 152 again: Maxie's two Super Potions.
232. `[check]` Tyrogue's typing unclear from the preview ("TYPE/Poison" in the text; Mud Bomb neutral).
233. `[bug]` `use_item(TM39)` reported qty before 1 / after 1 though the TM was consumed (second use: not_in_bag).
234. `[bug]` `grind` on Route 112 stopped "low_hp: Dune is in danger" at 93/93, jumped a one-way ledge that cut the
     player off from Lavaridge, and its own `party_order` fix failed with menu_desync (198).
235. `[bug]` `grind` in Lavaridge: refused "area unused" though the town has no encounter method at all. Its estimates
     (36 to 200 battles per member to the cap) make grinding useless at this level.
236. `[bug]` `pc_deposit` from Route 112 routed away from Lavaridge; from Mt. Chimney's summit it looped 50 legs at
     the Jagged Pass mouth, each "reached" (127).
237. `[bug]` `buy("Super Potion")` in Lavaridge walked into the Herb shop: not_sold_here; `buy("Energy Root")`:
     no_clerk_menu and the BUY menu left open.
238. `[gap]` 179 family: the Lavaridge Gym's holes, geysers and ledges are all in the ROM (warp table plus tile
     behaviours); the walk tools could plan this room themselves.

## Run tides-04, stretch 16 (Opus player, about 100 tool calls), 2026-11-22
The computed gym route worked with one correction: a geyser lands the player one tile FURTHER in the step's direction
on 1F, not on its own tile. Four gym trainers beaten. **Flannery beaten, 4 badges, cap 31, but two died**: Driftwood
(Camerupt's sun Overheat, as a switch-in at 7 HP then a second one) and Bowline, the starter (Flareon's Trop Kick, 4x,
after Rock Slide did not flinch). Both buried (Driftwood with his held Potion). Go-Goggles got. Healed and saved in
Lavaridge. Party of four: Dune 28, Squall 27, Bollard 27, Sandpiper 23; eight wait in box 0. Six dead in the run.

239. `[note]` Controller's route data: a geyser's arrival tile on 1F is one tile on in the step direction ((1,14)
     left gives (2,14); (0,6) up gives (1,6); (7,2) right gives (8,2); (12,12) right gives (13,12)). A planner for this
     room must model that. Warp tiles without the hole/geyser behaviour are plain ((13,17), (4,16), (4,18), (3,6) on
     1F), but `get_state` lists them as warps.
240. `[bug]` `walk_to` to basement (1,14): interrupted/dialogue with pos (2,14) on map 4.1, hint "stopped at (2,14) on
     its way to (1,14)" though the map had changed; and no two_trainers stop: the geyser landed the player between
     two trainers, straight into a double battle.
241. `[bug]` 198 again: `party_order(Dune, Squall)` menu_desync; the other order worked.
242. `[gap]` Color Change (Kecleon) not accounted for: Double Kick shown 91 to 120%, 94% OHKO.
243. `[bug]` 144 again: Rock Slide on Flareon logged as 38 damage (net of the Sitrus heal; real 56). Preview said
     72 to 85% (61 to 72 of 85 HP?): check whether the preview overstated OUR damage here.
244. `[rough]` Misty Terrain was up every battle with no field source shown; Shell Armor made crit chance 0.0 but the
     ability is named nowhere in the preview.
245. `[bug]` Torkoal's Overheat at "pp: 0" still had damage rows and was still the `assumed_moves` pick (153, foe side).
246. `[gap, cost a death]` Switch-in rows do not say that the switch-in takes the move the foe picked against the
     Pokémon leaving the field (Torkoal's Overheat hit Bowline on the swap; Camerupt's hit Driftwood). Weather-boosted
     damage after Sunny Day should also be checked against the rows.
247. `[rough]` `bury` does not warn that the dead Pokémon holds an item; `take_item` refuses on the dead, so
     Driftwood's Potion was buried with him.

## Run tides-04, stretch 17 (Opus player, about 260 tool calls), 2026-11-22
Rebuild stretch, no deaths. Party back to six: Breakwater withdrawn (evolved to Sudowoodo at 17), **Buoy** (Baltoy,
Route 111 desert) caught; **Undertow** (Trapinch, Mirage Tower) caught and boxed. Exp. Share on. Dune learned Rock
Smash (HM06), Bollard Bulk Up (TM08). Travelled Lavaridge, Route 113, Meteor Falls, Route 115, Rustboro side to
**Petalburg**; healed and saved in its Center. Norman studied, not challenged. Party: Dune 30, Squall 28, Bollard 28,
Sandpiper 24, Buoy 23, Breakwater 20 (cap 31). About ¥13,800.

248. `[bug]` 127 family: in Meteor Falls `travel_to` Petalburg "reached" the Route 115 exit (6,39) 50 legs in a row,
     twice, while each leg walked out through the entrance door (27,18) onto Route 114. `walk_to` from the arrival
     tile (27,17) also stepped onto the door. Worked: press Left by hand off the arrival tile, then `walk_to`.
249. `[bug, cause of 209/221]` Route 113 eastbound: a beaten, sleeping trainer stands on the only eastbound tile
     (7,6). The graph treats the route as open, so `travel_to` Verdanturf and `walk_to` east ran 50 legs between
     Fallarbor and Route 113, each "reached" or "map_changed", and walked WEST into Fallarbor instead of `unreachable`.
250. `[bug]` `travel_to` Mirage Tower: failed/no_obstacle_found at (19,102), twice; the breakable rock was at (19,100)
     (`interact` up from (19,101) smashed it).
251. `[bug]` 154/234 again: `grind` at Mirage Tower stopped "low_hp: Dune is in danger (one foe hit can KO it)" at
     94/99 and 99/99 (Magnitude's unknown power), and ended the session instead of going on. It also reported
     `battles: 0` after a won battle that ended on a move-learn prompt. Desert: `no_encounter_tiles` (125).
252. `[bug]` 198/241 again, with a likely cause: `party_order` menu_desync on every pair once Dune knew Rock Smash
     (a field move adds a submenu entry; ids seen [0,35,1,2,8,32,7]). The party could not be reordered at all.
253. `[bug]` `battle_preview` turn 1 in the desert sandstorm: `weather: null`, speeds without Sand Rush, though the
     text said the sandstorm raged. Right from turn 2.
254. `[gap]` Semi-invulnerable foe (Dig): our moves kept normal hit chance and OHKO text; the move missed.
255. `[check]` Catch odds: Great Ball 1.0 at 34/58 HP (Baltoy) and 36/55 (Trapinch). Both caught, but check the formula.
256. `[bug]` 115 again: evolution packet null ("no party Pokémon named 'Breakwater grew to LV. 17! What?
     Breakwater'"); the next learn prompt: "mon None / move 'Slam' not resolved".
257. `[bug]` `move_learned` event slot field wrong: HM06 replaced Dune's slot 0, event said 1; TM08 replaced
     Bollard's slot 2, event said 4. The before/after `moves` arrays were right.
258. `[bug]` 113 again (`nickname` menu_desync after a full-party catch; name taken).
259. `[bug]` Match Calls again: `travel_to` stops with "dialogue", empty text, `prompt_open: true`; each call cost
     about 5 single A presses with a `look` before each (about 20 calls in the stretch).
260. `[bug]` A trainer's closing line came back as a `yes_no` choice_prompt though it was plain text.
261. `[note]` The `two_trainers` stop on Route 115 worked; `interact` on each trainer gave two single battles.
262. `[check]` `buy("Full Heal")` at the Mauville Mart: not_sold_here (may be right for this shop).
263. `[cost]` Every `battle_turn` repeats the full `switch_ins` for all five bench members, about 8 to 10k tokens a
     turn; hand-played wild battles are very dear in context.

## Run tides-04, stretch 18 (Opus player, about 230 tool calls), 2026-11-22
All seven Petalburg Gym trainers beaten, then **Norman beaten with no deaths: 5 badges, cap 33**. Bollard carried the
fight (Charm, Double Kick, Power-Up Punch; Slaking has Truant, Spinda has Contrary). Got TM42 Facade and HM03 Surf.
Healed and saved in Petalburg. Party: Dune 31, Bollard 31, Squall 30, Sandpiper 26, Buoy 26, Breakwater 24. Nobody
in the party suits Surf; Kelp (Lotad) waits in the box. About ¥22,100 (estimated).

264. `[gap]` Petalburg Gym doors: `walk_to` onto a door tile is `unreachable` and pressing Up does nothing; the doors
     open only through a sign prompt ("Do you want to go through?"). Worked: `interact("up")` below the door, then
     `choose(0)`. The walk tools do not know this kind of door.
265. `[bug]` `travel_to` and `heal_at_center` from the gym's deep rooms: failed/warp_did_not_fire at (6,20) or
     failed/unreachable after one room-to-room warp; 2 to 3 calls needed, each crossing one more warp (127 family).
266. `[bug]` 127 again: `walk_to` from an arrival doormat walked back out through the warp.
267. `[bug]` `interact` with the Gym Guide: interrupted/step_budget twice, text cut at "The door at the left lead".
268. `[gap]` Preview and abilities: Contrary (Spinda) not shown until a "why" line after a switch, so Rock Smash and
     Intimidate RAISED its stats; Truant stayed "phase unknown" all fight; Counter returned 76 to Dune (to 8 HP);
     the Sitrus Berry of George's Vigoroth not listed; trainers' Hyper Potions (one per gym trainer, two for Norman)
     not foreseen (152).
269. `[bug]` Match Call / empty dialogue interrupted `travel_to` and `buy` twice in Petalburg (259).
270. `[rough]` `interact("up")` facing Norman first moved the player one tile (no_dialogue); a second call was needed.

## Run tides-04, stretch 19 (Opus player, about 330 tool calls), 2026-11-22
Surf taught to Kelp (evolved to Lombre); `travel_to` surfs by itself. Route 103 swimmers, Route 118, the Weather
Institute (Admin Shelly) and the rival May beaten; HM02 Fly got. **Fortree reached**, healed and saved. Catches:
**Jellyfish** (Tentacool 34, Route 118 water, over the cap, boxed), **Monsoon** (Tropius 25, Route 119), **Doldrums**
(Castform, Weather Institute gift; kept boxed and unused, D-172). **Breakwater died** (Sudowoodo 30, Route 119: `grind`
started a battle with her at 68/92, could not run, a wild Masquerain's Bubble Beam). Seven dead in the run. Party:
Monsoon 26, Buoy 29, Kelp 26, Dune 33, Squall 33, Bollard 33 (cap 33); Exp. Share OFF. Fortree Gym is behind flag 969.

271. `[gap, cost a death]` `grind` led a battle with Breakwater at 68/92 against a route with a super-effective move,
     its run failed, she died. It should heal first, or refuse a lead that a likely foe can KO from the HP it has
     (the reverse of the false low_hp stops of 154/234/251).
272. `[bug]` 113 again, twice (`nickname` menu_desync, party full).
273. `[bug]` 115 again: Kelp's evolution packet null, text glued to "Marin got ¥600… Kelp". A grunt's closing line
     came back as yes_no and `advance_dialog` would not clear it (260). Castform's gift ran straight through
     `advance_dialog` to the nickname prompt with no stop before the gift was taken.
274. `[bug]` `bury` at the Fortree door: map_changed twice with 0 steps (warp tile, 127). Worked from inside the Center.
275. `[bug]` 252 again: `party_order` menu_desync; `grind` calls it and stops the same way. Reordering by PC deposit
     and withdraw worked.
276. `[gap]` `find_encounter(method="water")`: not_discovered ("surf bit prior not confirmed") from land on Route 119;
     `walk_to` cannot plan across water, only `travel_to` surfs (its leg returns done/surfed; the water encounter
     counted normally).
277. `[gap]` 162 again: `travel_to` Fortree no_path "flag_clear:890" (cleared by beating Shelly at the Weather
     Institute); Fortree Gym "flag_clear:969". 969 has no `setflag` in the ROM: it is the hide flag of the object in
     front of the gym (vanilla: the unseen Kecleon, removed after the Devon Scope from Steven on Route 120). A gate
     report should name the object and what removes it.
278. `[bug]` Two trainers watching one tile (Route 118 (7,9); the Weather Institute grunts) block `walk_to` even with
     fight_trainers=True; a hand step in started the double battle fine.
279. `[bug]` 259 again (Match Call: prompt_open, `advance_dialog` returns choice_prompt, `find_encounter` refuses).
280. `[gap]` Preview: no warning that confusion from Swagger also raises our Attack for self-hits, nor that Assurance
     doubles after one; bosses' potions not shown (152).
281. `[bug]` `battle_turn` run: "outcome_unknown" when a wild Tropius ended the battle with Whirlwind. Run odds
     (after Scary Face speed drops) are shown nowhere.
282. `[cost]` 263 again: 10 to 15k tokens per battle turn.

## Run tides-04, stretch 20 (Opus player, about 420 tool calls), 2026-11-22
Devon Scope got on Route 120. **Three died**: Undertow (Trapinch) and Kelp (Lombre, the Surf carrier) in a trainer
fight ("Cristin"; the player's context was cut, details are in the event log only), and Lighthouse (Miltank 28,
caught this stretch on Route 121) on Route 119, switched in to save Monsoon and one-shot by a wild Masquerain's
rain-boosted Bubble Beam (preview: 43 to 50%; real 73 of 73 HP). Ten dead in the run. Catches: **Seafoam** (Venomoth,
Route 120), **Lighthouse** (Miltank, Route 121), **Tidewrack** (Gyarados 22, Route 122). Stopped on the call budget,
healed and saved in Fortree; Winona not fought. Party: Buoy 33, Monsoon 33, Dune 33, Squall 33, Bollard 33,
Sandpiper 31. No healing potions in the bag; no Surf user in the party (Tidewrack can learn it).

283. `[bug, cost a death]` `battle_preview` switch-in rows left out rain (and maybe the foe's Water Power ability):
     Bubble Beam on the switch-in shown 42.8 to 50%, real 74.5% of max, about 1.5x the top roll. The preview for the
     Pokémon on the field after the switch did show the rain-boosted numbers. This breaks the rule that the preview
     never shows less than the game can deal. 253 again: turn 1 `weather: null` while "It is raining".
284. `[bug]` 252 again: `party_order(Monsoon, Seafoam)` menu_desync; the other slot order worked.
285. `[bug]` 274 again: `bury` from the Center's entry tile (7,8) walked out through the door three times
     (map_changed, nothing deposited). Worked after `walk_to(7,5)` first.
286. `[bug]` `catch` returned unknown_screen once; a second `catch` call finished it.
287. `[bug]` A Cut tree reported on Route 121 at (31,5) was walkable. An item ball blocked a ledge path until
     picked up with `interact`.
288. `[bug]` `take_item`: menu_desync; the item stayed held.
289. `[bug]` 278 again: double-battle trainers blocked `walk_to`.
290. `[rough]` `travel_to(fight_trainers=True)` said "no way around" a trainer, then avoided him on the next call.
291. `[note]` The graveyard box holds 11: Spindrift (level 2, Route 103, before the Poké Balls) is listed with the dead.
     Check whether the death count the tools report includes it.
292. `[process]` The player's context was cut mid-stretch and the final report lost the first half (the fight that
     killed Kelp and Undertow, the Devon Scope scene). 450 calls with 10 to 15k-token battle turns is too long for
     one agent: stretches from now on are capped at about 250 calls.

## Run tides-04, stretch 21 (Opus player, about 50 tool calls), 2026-11-22
Bought 6 Hyper Potions and 5 Super Potions (¥16,290 left). Devon Scope used in front of the gym: the Kecleon fled
with no battle (Fortree's encounter still unused). **Stopped on the gym's turnstile gates** (q007), saved inside the
gym at (14,18). No fights, no deaths.

293. `[gap, blocks play]` Rotating gates (Fortree Gym; the Trick House uses the same code): the pathfinder treats the
     room as plain walls and floor, so `walk_to`/`travel_to` return unreachable. The gates are fully in the ROM:
     puzzle table at 0x955D3C (8 bytes per gate: s16 x, s16 y, u8 shape, u8 orientation; 8 Fortree gates then 11
     Trick House ones, same as vanilla), arm layout at 0x959504, the four push tables at 0x959484 (indexed by the
     DESTINATION tile minus gate plus 2; high nibble 2 = clockwise, 1 = anticlockwise; low nibble arm*2+long), and
     the swept-tile tables at 0x9594C4 (clockwise) and 0x9594E4. A gate sits on the top-left corner of its tile;
     orientations reset on map load. A BFS over (tile, 8 orientations, trainer positions) finds a 99-step route from
     the door to the leader (controller's scratch script; the route is in the stretch 22 prompt).
294. `[bug]` `walk_to` returning failed/unreachable still walked 7 to 23 steps, once back through a gate, undoing
     hand-made progress. Unreachable should mean no movement.
295. `[rough]` `interact("down")` outside the gym moved the player one tile (no_dialogue) before the second call
     opened the prompt (270 again). `travel_to` to the tile of an unseen blocker says "not walkable" with no hint.
296. `[gap]` No way for the player to see wall and gate layout as text: it read arms from 240x160 screenshots and
     misplaced them. A text grid of the room (walls, gates and their arms, trainers with facing and range) is needed.

## Run tides-04, stretch 22 (Opus player), 2026-11-22: **the run is lost at Winona**
The computed gate routes worked: route A matched every checkpoint (three battles where predicted: two doubles, one
single), route B (all five beaten, fresh entry) matched to (15,3). Monsoon died in the second gym double (Wing
Attacks from Pidgeot and Aerodactyl). Shared exp in the doubles took Dune and Squall to 34, over the cap 33: both
benched. Winona was fought with four (Buoy, Seafoam, Bollard, Sandpiper): Fearow, Tropius, Skarmory and Pelipper
fell, then Altaria (Dragon Dance to +2 Speed, 43/115 HP left) took all four. White-out; 15 dead in the run; 5 badges.
The run ended after stretch 22; the user had already ordered a pause for a fix round (D-173).

297. `[note]` The rotating-gate model of item 293 is confirmed live: both routes matched every checkpoint.
298. `[gap]` `press_buttons`: the first tap of a new direction only turns the player, so a list of moves needs one
     more press at each change of direction, and longer releases (30 to 36 frames) on gate tiles. One step went
     off-route before the player found this. A "step" primitive that moves exactly one tile is missing.
299. `[bug]` 285 again: `bury` from inside the gym walked out of the gym (map_changed at (5,7) outside), twice.
300. `[gap, led to the loss]` Exp in double battles: every Pokémon sent out gains exp; nothing before the battle
     (`battle_preview`, the cap rule) warned that members at the cap would pass it. Dune and
     Squall, the two strongest, were benched before the leader. The warning came only after each KO.
301. `[bug]` `grind`: switched Sandpiper in, who took heavy damage (21/87), and left the party order changed (271, 275).
302. `[gap]` Preview: Gale Wings shown only as "priority +1" with no ability named; the Flying Gem not modelled (268).
303. `[bug]` Hit log: 47 damage credited to "Whirlwind" on Sandpiper (the HP gap of the Pokémon dragged in).
304. `[bug]` 252 again: `party_order(Monsoon, Buoy)` menu_desync; the other order worked.
305. `[check]` After the white-out `save_game` and `bury` refuse with run_over (right), so the four that fell to
     Altaria are not in the graveyard box. Check that the ledger and the event log record them as dead with cause.
306. `[process]` The run was lost with the two best Pokémon alive on the bench and the potions spent on gym
     trainers. The player chose to fight with four; that is its call (D-171), but the tools gave it no clear view of
     "exp this battle would put X over the cap" before the battle.

## Corrections after the audit of 2026-11-22 (docs/audits/2026-11-22/README.md)
Old entries are not edited; these supersede them.
- 283: the cause was the foe's Water Power ability, dropped silently by the preview (`preview.py:132`); the rain WAS in
  the switch-in row. The prompt advice "multiply by 1.5 in weather" given to stretches 21 and 22 was wrong.
- 203 and 230: not faults (re-run against the calc and the event log).
- 291: Spindrift was caught after the Poké Balls and counts as a death. tides-04 ended with 16 dead, not 15.
- 305: not a fault; the four that fell to Altaria are logged with cause and dead in the ledger.
- New, found by the audit in the tides-04 files: no trainer name recorded in any of 89 trainer battles; 17 of 27 cast
  members without a nickname; Castform's gift not logged; Wally's tutorial Zigzagoon counted as a gift, which spent
  Petalburg City's encounter.

## Fix rounds 1 to 3 after tides-04: what is closed (2026-11-23)
Old entries are not edited. The items each round owns are listed in `docs/superpowers/specs/2026-11-22-fix-round-design.md`;
the decisions are D-173 to D-198. "Proven live" means a check on a test run (`run-live-checks`, `-2`, `-3`) replayed
the real place with the code of that round; the reports are under `.superpowers/sdd/` (git-ignored working files).

**Round 1, preview safety and the cap warning.** Closed in code and tests: 114, 135, 145, 153, 169, 171, 202, 245, 251,
253, 254, 280, 283, 300, 306. Proven live: the unmodelled-ability bound (Water Power measured at x2.0, the bound holds),
turn-1 weather, a foe's setup move (Brawly's Bulk Up), a two-turn hidden move, growing and power-range moves, the
exp-over-cap note in a double battle, and `check-log` finding no hit above the preview.

**Round 2, walking, menus and packets.** Closed in code and tests: the door and warp loops (122, 127, 141, 158, 182, 209,
211, 221, 227, 236, 248, 249, 265, 266, 274, 285, 299), `unreachable` / `blocked` (142, 159, 177, 207, 214, 294), the
party submenu (198, 241, 252, 275, 284, 288, 304), `nickname` with a full party (113, 128, 168, 185, 199, 216, 229, 258,
272), evolutions and learns (115, 121, 140, 174, 188, 192, 205, 215, 256, 273), prompts and A presses (99, 117, 123,
124, 157, 166, 173, 206, 223, 259, 260, 269, 279, 286), the hit log (144, 152, 194, 231, 243, 281, 303), and the small
ones (119, 156, 163, 184, 200, 233, 237, 257, 267, 270, 295). Proven live: door loops, bump and tap timing, the
level-up boxes, naming with a full party (a space in a name, 10 and 11 characters), an evolution allowed and one
cancelled (B held through the scene), a first catch through the Pokédex page, a catch sent to the PC logged, a TM
taught and a TM cancelled, the berry heal order, a trainer's potion logged to its owner, Roar ending a wild battle,
a confusion self-hit, `interact` refused at a door, a gift's yes/no and a scripted multichoice. Not reached live:
Briney's boat prompt, "BOX X was full", a foe's Whirlwind, Fiery Path, the Petalburg Gym Guide's long dialogue.

**Round 3, tools stay tools; notes and recap.** Closed in code and tests: `grind` cut down (97, 139, 154, 189, 234, 235,
251, 271, 301), choices exposed (109, 145, 148, 176, 197 in part, 218, 228, 237, 262, 278, 289, 290), notes, recap and
the wiki (149, 196, 222, 292), what is extracted is shown (134, 146, 151, 152, 169, 170, 204, 231, 232, 242, 244 in
part, 268, 302), cost (164 in part, 195, 224, 226, 263, 282, 296 in part, 298), the small ones (147, 150, 172, 183,
247, 281). Proven live: `grind` handing back on danger (Route 112 at 68% HP, Mirage Tower), no table no refusal, taking
an item from the dead, Brawly (both sides' ability and item, the Sitrus note, his Super Potions counted down, the
multi-hit KO text), the Counter bound, no switch-in row for the dead, the compact turn results, the run chance rising
by 30/256 after a failed run, the two-trainer stop, the Center and shop choice, the room objects and grid, the boss's
tile and "never below", a note tagged on a test run and read back, a restart in the middle of a battle. Not reached
live: Norman (Truant, Contrary), the detour stop, a refused run, walks and PC tools across unused grass, a confusion
self-KO. In part only: 161, 165, 190 (objects listed from templates; the live cause is round 5), 197 (the detour is
shown; the sandstorm tiles are round 4's step triggers), 244 (Flannery's Misty field is read from the battle text; map
or trainer is not settled).

**New items met during the live checks** (numbering continues): the faults of the three live sessions are listed in
the reports and assigned in D-188, D-191, D-196 and D-198. Those still open after round 3 belong to round 4 (the record
and the world data: Leech Seed and binding damage in the hit log, slots counted from 0, trainer names, the cast, the
sand and ash encounter tiles, objects that never move, step triggers, boats and the cable car in the world graph) and
round 5 (the Match Call screen, battle text from the ROM's own tables).
307. `[process]` A scratch copy of older code made with `git archive` imports the LIVE package when run with
     `uv run python` (the package is installed editable). Without `PYTHONPATH=.` in the copy, a "this test fails
     without the fix" check tests the current code and proves nothing.

## Fix round 4 after tides-04: what is closed (2026-11-29)
Round 4 (the run record and the world data; plan `docs/superpowers/plans/2026-11-23-fix-round-4-record-and-world.md`, decisions D-197 to D-201) was built, reviewed three times as a whole, fixed in one wave and proven on the test run `run-live-checks-3` in three live sessions: a world session (17 of 22 checks passed), a record session (10 of 14), and a re-check of every fault those two found (24 fixed, none not fixed, 3 not reached). Closed: 108, 113, 118, 125, 128, 130, 131, 136, 138, 142, 159, 160, 162, 168, 177, 178, 179, 180, 185, 187, 193, 197, 199, 201, 207, 209, 210, 213, 216, 217, 218, 220, 221, 225, 229, 238, 239, 240, 249, 250, 258, 264, 265, 271, 272, 273 (the gift part), 276, 277, 287, 301; and the record faults found on the way (a loan, trainer names, a gift into the PC, a death inside `grind`, a multi-hit KO's effectiveness: item 143's cause). In part: 121 (the cast follows evolutions), 164 (solid objects), 212 (trainers listed). Not reached live: the prompt doors behind a variable (no variable cheat yet: round 5), a faint's prediction row, the berry and Leech Seed records in a fresh battle, a trade (none tried; the ROM has four, found by round 5's survey). The cable car became a ride in round 5 (Task 18).

**New items met during round 4's live checks** (the full list with calls and results is in the three live reports under `.superpowers/sdd/2026-11-23-fix-round-4-record-and-world/`; the worst are listed here):
308. `[world]` `travel_to` walked onto a rival-scene step tile on the river route and a three-Pokémon rival battle started with no stop; a Pokémon of the test run died. Fixed (D-201 1): battle-starting step tiles stop the walk like a trainer in sight.
309. `[record]` `grind` wrote each battle's KO one battle late and lost the finished battles when the server died mid-grind. Fixed (D-201 5).
310. `[battle]` The defeat pages of a two-trainer battle came back as a yes/no prompt with no box on screen (a blind A press risk). Fixed (D-201 5); the raw text showed the wait-for-A code the fix relies on.
311. `[world]` Trainer sight ignores an object standing in the line of sight: a double was predicted where the game started a single (re-check, fault 1). Open: round 5's fix wave.
312. `[world]` `grind` on the route with the day-care fence ended `failed/blocked` on an object twice; `find_encounter` from the next tile worked. Open: round 5's fix wave.
313. `[text]` A trigger stop on a same-map leg has no `resume`; `heal_at_center`'s trigger stop does not say "may start" or name the way through; the late area behind a variable-gated door answers "no route even with every gate open". Open: round 5 (variables are read there).

## Fix round 5 after tides-04: what is closed (2026-11-30)
Round 5 (rotating gates and ROM independence; plan `docs/superpowers/plans/2026-11-24-fix-round-5-gates-and-rom-independence.md`, decisions D-202 to D-205) was built in 28 tasks (Task 28, `choose_party` on real runs, is not built: no partner battle on this ROM), reviewed per task and as a whole in three areas, fixed in one wave plus one follow-up batch, and proven on the test run `run-live-checks-3` in three live sessions (18 PASS, 5 FAILED, 8 NOT REACHED; the re-check found all 8 fixed faults fixed). Closed: 186, 259, 264, 265, 269 (as far as the tools go: a call still stops a walk, the game locks the field), 279, 293, 294 (part), 296, 297, 311, 312; the live faults of round 5 below marked fixed. Not reached live: a turn-order-reversing field and a partner battle (neither is on this ROM), the whiteout texts, a full box, a real trade's OT id, the surf bit at the dismount, an Egg's nickname.

**New items met during round 5's live checks** (full lists in `task-27a-live-report.md`, `task-27b-live-report.md`, `task-27c-live-recheck-report.md` under `.superpowers/sdd/2026-11-24-fix-round-5-gates-and-rom-independence/`):
314. `[world]` Walks through rotating gates stopped as `interrupted/overshot` when a press only turned the player. Fixed (D-204 1).
315. `[world]` `travel_to("Dewford Town")` from Mr. Briney's cottage walked out and failed `no_path`: the planner took a ride that was not offered. Fixed (D-204 1, 4).
316. `[world]` Two trainers on the current routes and a two-trainer pair on Route 103 started battles with no stop: the trainers walk, and sight was read from their start tile only. Fixed (D-204 2).
317. `[world]` `travel_to` over a current reported reached while the player was still carried. Fixed; a current that crosses a map edge now ends `interrupted/script_lock` with no hint (the next call says reached). Open.
318. `[battle]` `battle_turn` run pressed RUN against Arena Trap (the game refused; no turn lost). Fixed (D-204 5).
319. `[world]` Sky Pillar: `travel_to` says `no_path` from the sea; the graph builds Route 131 from base layout 47, the game loads 319. Open (honest refusal).
320. `[battle]` A Truant battler that comes in after a faint loafs on its first turn; the preview says it acts (safe side). Open.
321. `[battle]` The doubles preview had no rows for our right seat on the first turn (the foe's rows against it were there). Open.
322. `[text]` The Briney ride stop keeps "may not be offered yet" while the ride is offered; the Groudon/Kyogre tile is listed as `unknown_effect` while the hint names the battle; the grid drew a trainer on Route 110 (10,19) where nobody stands. Open.

## Fix round 6: what is closed (2026-11-30)
Round 6 (the round 5 report's open items, Dive and the Mach Bike; spec `docs/superpowers/specs/2026-11-30-fix-round-6-design.md`, plan `docs/superpowers/plans/2026-11-30-fix-round-6.md`, decisions D-206 to D-211) was built in 9 tasks (Task 7c, falls, dropped by D-208), reviewed per task and as a whole in two areas, fixed in one wave, and proven on the test run `run-live-checks-3`: a live session (6 PASS, 3 FAILED) and a re-check of the live fixes (3 FIXED, 1 fixed in the guide only). Closed: 317, 319 (the planner reaches Sky Pillar from the sea; its climb is the user's, D-208), 321 (party fallback; the empty read did not come back live). Also: unusable gifts (D-206 2, D-209), cracked floors and holes, Dive both ways, straight Mach Bike rides.

**New items met during round 6's live checks** (`task-9-live-report.md`, `task-9b-live-recheck-report.md` under `.superpowers/sdd/2026-11-30-fix-round-6/`):
323. `[world]` Emerging from a dive needs B, not A; the tool pressed A. Fixed (D-211).
324. `[world]` While riding, the bike's bag entry reads WALK, so getting off failed and every walk after a ride failed. Fixed: the entry is found by USE's function in the ROM (D-211).
325. `[world]` A ride's walk to its start stepped on a ladder (Granite Cave B1F (8,5)) and the result said `ride_line_blocked`. Fixed (D-211).
326. `[text]` Inside Sky Pillar, the stop at the closed door 24.78 (14,5) (`MB_SKY_PILLAR_CLOSED_DOOR`) says "pick a tile next to it" and names neither the closed door nor `ask_user`; the guide's travel topic says to `ask_user` (D-208). Open.
327. `[text]` A `no_path` to a goal upstream of a current names a Slateport story gate. Open.
328. `[gap]` Not reached live: a hole as a path-through and as a goal (Granite Cave has none), flag 739 at a new game (the `reachable_now` note at 0 badges), a forced unusable-gift send-out (it would end the test run), the dash's `interrupted/map_changed` path.
329. `[minor]` Round 6 review minors left open: the "crosses a hole" text when the goal is a hole; `_yes_sends_gift` not gated on battle (a nickname yes refused out of battle when only unusable gifts are alive); the bike get-off before a walk's refusals; `_use_bike(True)` also uses the get-off alias (an Acro Bike); `nuz extract --only` rewrites the extraction report from the steps that ran only; the script walker misreads a `callnative`'s data on Route 117. Open.

## Run tides-05, stretch 1 (Opus player, about 270 tool calls), 2026-11-30
Played from the main checkout (D-213). The player played the intro itself: NEW GAME, Marin, Mudkip (Undertow).
Catches: Zigzagoon Driftwood (Route 101), Hoppip Seabreeze (Route 103), Wurmple Bowline (Route 102). May and
Youngster Calvin beaten. No deaths. Healed and saved in Petalburg's Center. 23 commentary lines (`narrate`), 2 notes.
`nuz check-log tides-05`: complete. A first dispatch from the worktree found no active run and pressed nothing.

330. `[check]` `heal_at_center` (Oldale) and `save_game` failed with `menu_desync` before the Pokédex: "choose SAVE:
     pressed A 1x ... entries ['POKéMON', 'BAG']". Saving worked once the Pokédex was received. 1.9.3's start menu
     always lists SAVE; Seaglass may hide it early, or the menu read was short. Not looked into.
331. `[rough]` The watchdog warned "no progress" for about 26-31 calls during the intro speech and naming.
332. `[check]` `heal_at_center(..., fight_trainers=True)` listed all four Route 102 trainers on the path, not only
     Calvin; `detour_limit=null` then went around the other three.
333. `[text]` `narrate(kind="note")` over 400 characters: `bad_text` hint "text is not empty; a note is at most 400
     characters" leads with the wrong half.
334. `[world]` `get_state(detail=True)` named an object at the house door (9,8) and Birch's bag on Route 101 kind
     "gift" (`taken: null`).
335. `[note]` Not faults: the player read two KO chances as wrong. Water Gun on a 15-HP Zigzagoon, 7-9 damage, "12.1% to
     2HKO" (e000293): after STAB rounding the rolls give only 7 or 9, so a 2HKO needs a 9. Tackle at most 7 on a
     Hoothoot with 11 HP: "99.6% to 2HKO" is right (2 x 7 > 11). Catch odds rising with lost HP is the normal formula.

## Run tides-05, stretch 2 (Opus player, about 200 tool calls), 2026-11-30
**Roxanne beaten, no deaths.** Wally's scene did NOT spend Petalburg City's encounter this time (it has only surf and
rod slots). Catches: Poliwag Whirlpool (Route 104), Shroomish Barnacle (Petalburg Woods), Nidoran♀ Urchin (Route 116,
taken for Roxanne's Lileep). Wurmple to Silcoon to Beautifly (Bowline). Driftwood boxed. Party: Undertow 15,
Seabreeze 13, Bowline 11, Whirlpool 13, Barnacle 13, Urchin 12; cap 19. Healed and saved in Rustboro. 42 commentary
lines in the log so far. `check-log`: complete. The player's lessons went to the git-ignored board (D-214).

336. `[bug]` `travel_to("Rustboro City")` from inside Petalburg Woods, twice: `failed/unreachable`, "nearest tile you
     can reach is (14,5): no way from there to (14, 4)". (14,5) is itself a warp; `walk_to(14,5)` left the woods.
337. `[bug]` `travel_to("Petalburg Woods", fight_trainers=True)` walked past Youngster Billy, Fisherman Darian and
     Lady Cindy without a battle, while its result listed Cindy under `on_path`.
338. `[record]` During Norman's `interact`, `state_summary.party` slot 0 read "Zigzagoon Lv7" (Wally's loan) until the
     scene ended. Display only; no gift was logged.
339. `[record]` The Wurmple to Silcoon evolution event (in battle) has `"to": null, "to_species": null`; Silcoon to
     Beautifly is filled in.
340. `[gap]` `grind` kept attacking with Urchin paralysed and at -6 Attack, down to 13 HP; its danger check fired later
     at 9 HP. (Grind's in-battle stops cover danger, not a lead that can no longer do anything.)
341. `[world]` `walk_to(34,20)` for the X Attack in Petalburg Woods went far west and was blocked by an NPC at (19,11).
342. `[note]` Not faults: the player said Lady Cindy and Youngster Tommy were missing from `trainers_beaten`; `recap`
     lists all seven. The preview's "SLP 1 turns" (wakes and acts this turn) is right but easy to misread.
343. `[check]` Causes of 336, 337 and 340, found read-only (no fix yet):
     - 336 `[bug]`: Petalburg Woods (24.11) has doubled north arrow warps: (14,4)/(15,4) behind (14,5)/(15,5). The
       region fill (`pipeline/world/graph.py` `_Regions`, ~220) joins (14,4) to (14,5), so the graph's first warp edge
       is at (14,4); `plan_path` never steps from an arrow warp in its arrow direction (`navigator.py` ~412), so (14,4)
       is unreachable. Fix idea: the region fill should not join an arrow-warp tile to its neighbour in the arrow
       direction. Other maps not checked.
     - 337 `[text]`: `fight_trainers=True` only ignores sight on the shortest path (`executor.py` ~1097); it never
       seeks trainers out, so Billy and Darian were off the way. `on_path` counts every tile a turner or walker could
       ever see (`executor.py` ~1136, `navigator.py` ~66): a superset (Cindy faced away). Docs should say so.
     - 340 `[gap]`: inside a battle `grind` stops only on `one_shot` (a max or crit roll reaches current HP,
       `grind.py` ~93-123, ~405); a status gained mid-battle waits for the battle's end (~344), stat stages are never
       read. The battle was Route 116 vs Pichu (e001492-e001504), not Route 104.

## Run tides-05, stretch 3 (Opus player, about 215 tool calls), 2026-11-30
Devon Goods and Parts, May (Wingull + Treecko) and the Route 116, Rusturf and Route 104 trainers beaten; Briney to
Dewford; Undertow evolved to Marshtomp. Catches: Whismur Foghorn (Rusturf Tunnel), Zubat Sonar (Granite Cave), both
boxed. No deaths. Stopped near the call budget in Granite Cave 24.9 (15,14), saved, full HP, before Steven and
Brawly. Party at 15-17, cap 19. 56 commentary lines so far. `check-log`: complete.

344. `[gap]` The forced PokéNav call after Devon Corp: `advance_dialog` returned a `choice_prompt` with empty text
     while the start menu was open; `buy` refused `not_in_overworld`; `choose(3)` opened the PokéNav with
     `script_lock`/mode unknown. No tool drives the PokéNav: about 7 `press_buttons` (Match Call, Mr. Stone, back,
     Switch Off).
345. `[world]` Briney's cottage: `get_state(detail="grid")` drew the NPCs at (7,3)/(9,4), then (8,3)/(9,4), while
     `detail=True` objects and the screen had them at (6,4)/(6,5). Several `interact` calls gave `no_dialogue`;
     about 10 calls lost. Seaglass's follower Pokémon also looks like an NPC.
346. `[world]` Rusturf: `walk_to(13,5)` failed `occupied` (the grunt); the grunt then moved to (14,5), so
     `interact(right)` from (12,5) gave `no_dialogue`.
347. `[text]` `travel_to("24.10")` with a learn-move prompt still open returned `battle` with a Zubat at 0/31 HP and
     "a battle is open: nothing walked". Nothing pressed, but the reason misnames the open prompt.
348. `[check]` `boss_info`/`travel_to` listed six May/Brendan variants; the real team (Wingull, Treecko for a Mudkip
     start) was not the one the player picked from them.

## Run tides-05, stretch 4 (Opus player, about 158 tool calls), 2026-11-30
Letter to Steven (TM47 Steel Wing). Catches: Psyduck Riptide (Route 106, boxed), Vulpix Beacon (Dewford Town, Fire/
Fairy here, in the party). Urchin to Nidorina, Seabreeze to Skiploom. Brawly beaten by Bowline (Beautifly 19) alone:
Gust on all three, one Knock Off taken; Heracross came second. Knuckle Badge, cap 24. No deaths. Healed and saved at
the Dewford Center (3.1, (7,4)). 76 commentary lines so far. `check-log`: complete.

349. `[text]` `heal_at_center(town="Dewford")` failed `bad_target` "no Pokémon Center in 'Dewford'"; it needs
     "Dewford Town". A partial name should match.
350. `[text]` `species_info("Vulpix")` gave "unknown species" with `did_you_mean: ["Vulpix","Vulpix"]` (ids 37 and
     961, two forms). The suggestions should name the form or id; `species_info("37")` worked.
351. `[gap]` `grind` and Bide: it stops with danger on any Bide user before anything is stored (a false alarm, calls
     lost), yet a wild Shuckle's Wrap then Encore ran inside the grind before it handed the battle over. Same family as
     340: in-battle stops read neither trapping nor Encore.
352. `[gap]` `battle_preview` listed Morning Sun as usable while Encore locked Bowline into Gust; `battle_turn`
     answered `forced: {move: Gust, asked: Morning Sun}` (right, but the preview should show the lock).
353. `[text]` A grind stopped in the overworld with `mode: unknown` on an evolution; `battle_turn({"evolution":
     "allow"})` worked there. The stop should name the evolution prompt and the tool to answer it.

## Run tides-05, stretch 5 (Opus player, about 220 tool calls), 2026-12-01
Briney to Slateport (Big Mushroom sold, balls and Super Potions bought), the museum (two Aqua grunts; Devon Parts to
Stern), Route 110 (Pokéfans double, Timmy, May: Wingull/Growlithe/Grovyle 20, the Abra + Pikachu double), Mauville,
Route 117 (Isaac, Maria), Wally at the gym door, Youngster Ben in the gym. Catches: Voltorb Buoy (Route 110), Volbeat
Lantern (Route 117), both boxed. No deaths. Stopped near the budget, healed and saved at the Mauville Center (10.5,
(7,4)), before Wattson; the gym switch at (4,12) was pressed. 2 badges, cap 24. Only 10 story lines this stretch (87
narrations in all). `check-log`: 1 gap (354).

354. `[record]` e003838: a KO in the Route 110 double (turn 5, Barnacle's side) has `side: unknown`, no attacker or
     move (`moment_unattributed`).
355. `[world]` `travel_to("Oceanic Museum")` gave bad_target: the museum is only "building (door at 30,26)" (maps
     9.7/9.8). Named buildings without a known name can't be reached by name.
356. `[world]` Shipyard: `get_state(detail=True)` listed Dock at (5,5) as `live: false`, though he stood there and
     talked from (4,5). Possibly the same object-slot reading as 345.
357. `[bug]` `choose(0)` at the museum's ¥50 fee prompt returned `choice_prompt` without choosing; a second
     `choose(0)` worked.
358. `[world]` `find_encounter` on Route 117 kept routing to the Day Care's fenced grass behind an NPC at (47,4):
     blocked/unreachable three times and one trainer_ahead; `walk_to(18,13)` then `find_encounter` worked. It should
     drop grass it can't reach and try the next.
359. `[gap]` `find_encounter` has no `fight_trainers`, so a trainer's sight across the way leaves only a manual walk.
360. `[world]` Mauville gym: Wattson read as unreachable until the floor switch at (4,12) was stepped on; `interact`
     facing the switch gave no_dialogue (it is a step-on switch). Switch-gated ways aren't shown.
361. `[check]` Double preview right after a switch showed one move for the right seat; full the next turn.
362. `[note]` Commentary dropped to 10 story lines in about 220 calls (stretch 4: 22 in 158). The prompt's lessons
     board went out as a placeholder by mistake and was sent in a follow-up; not likely the cause.

## Fix round after tides-05 stretch 5 (2026-12-01, branch claude/live-run-commentary-44664c)
Unit tests only (3633 passed); live checks pending.
- Fixed: 336 (D-216, needs the world graph re-extracted), 337 and 347 (D-218), 340/351/353 (D-222, D-223), 344
  (PokéNav D-217, needs `nuz discover <rom> --only pokenav` live; start menu D-221, D-223), 349 (D-215), 350
  (D-219), 352 (D-220).
- Not code: 348 (a lessons-board note: the rival's team follows the starter; listing every variant is right).
- 345, 356: live-checked (D-224): no reader bug; wandering NPCs and unspawned objects, now labelled (D-225). 322
  did not reproduce under tides-05's story state. PokéNav signature discovered live (D-224).
- Open, not in this round: 354-361.

## Run tides-05, stretch 6 (Opus player, about 120 tool calls), 2026-12-01
First stretch on the fix-round code. Title → CONTINUE by press_buttons; the gym switch had reset with the reload.
Wattson beaten by Undertow alone (Rock Tomb, Mud Shot, Mud Bomb); Dynamo Badge, cap 29. HM06 from the Rock Smash
Dude; Picnicker Irene beaten; Barnacle evolved to Breloom. Catch: Jigglypuff Seafoam (Route 112, boxed). No deaths.
Saved at the Mauville Center, then the bridge died in Camper Larry's battle on Route 112 (e004625 battle start,
last event e004632/e004633). 12 story lines + 2 notes in ~120 calls.

363. `[bug]` The bridge stopped answering mid-battle (`battle_turn` BridgeTimeout, then connection reset / broken
     pipe); mGBA kept running and listening on 8888 but closed every new connection, so `stop.sh` could not save a
     state. A second `pipeline.mcp_server` process (pid 96494, 8 days old, not this session's) also held a connection
     to the bridge: a second client is a likely cause, not proven. Restarted with `./start.sh` (battery save).
364. `[gap]` `get_state` on the title screen after the restart showed `mode: unknown` without `screen: "title"` for
     the player (only `look` named it), though the controller's `get_state` right after the reconnect did show
     `screen: "title"`. After CONTINUE it read `dialogue` with empty text while standing in the Center.
365. `[world]` Seaglass: field Rock Smash works with the badge and HM06 in the bag, no party member needs the move
     (`use_item(HM06)` said cannot_learn for Breloom and Poliwag); travel_to routed through the rock_smash gate.
366. `[check]` New tools seen working in play: `battle_preview.lock` under Disable (blocked Sleep Powder, turns 3);
     `spawned: false` / `wanders: true` in objects; Match Calls (`screen: "match_call"`) cleared by advance_dialog.
     Not exercised: menu_open, grind hand-overs.
367. `[check]` Follow-up to 363: the content session's nuz server (started ~1 h before) was never called and never
     opened a bridge connection. The two old servers (8 and 7 days old) were stopped. Only the live session's
     server talks to the bridge now.

## Run tides-05, stretch 7 (Opus player, about 225 tool calls), 2026-12-01
Recovered to Camper Larry's battle start (e004625, `nuz recover`). 21 trainer battles from Route 112 to Route 114;
Sonar → Golbat, Seabreeze → Jumpluff. Catches: Machop Anchor (Fiery Path), Sandshrew Dune (Route 113), Stantler Mast
(Route 114), Nidorino Harpoon (Meteor Falls), all boxed, all with a gender (D-226/D-227 working live). No deaths.
Healed and saved at the Fallarbor Center (5.4, (7,4)); Mt. Chimney/Lavaridge not reached (no Magma scene seen in
Meteor Falls 1F). 23 story lines + 4 notes. `check-log`: 2 gaps (354 and 368).

368. `[record]` e005024: another `moment_unattributed` KO (no move named), like 354; both in doubles.
369. `[bug]` `learn_move(forget=0)` (Whirlpool learning Rain Dance) returned `failed/menu_desync` "the forget
     screen's cursor could not be found" while `look` showed the cursor on Double Slap; one `press_buttons` A, then
     `battle_turn({advance: true})` logged move_learned.
370. `[gap]` `travel_to(fight_trainers=True)`: a trainer's talk began before the walk ended (interrupted/dialogue), and
     `party_order` was then refused not_in_overworld, so the lead could not be changed before that fight.
371. `[record]` Double vs Twins: Undertow's Mud Shot at the foe already KO'd that turn was logged as "missed"; it was
     not retargeted to the other foe (the game retargets in Gen 3? check: expansion's redirect rules).
372. `[bug]` Double vs Sophie + Coby, turn 1: Barnacle's move order refused, "moves read none (unread)"; a switch
     worked.
373. `[check]` `battle_preview` assumed Rollout's x16 when the streak was unknown (Omanyte, Marill): the shown damage
     far exceeded the first hit.
374. `[text]` `narrate(kind="note")` refuses over 400 characters (`bad_text`); players resent shorter. Fine, but the
     limit isn't in the docstring.

## Fix round after stretch 7 (2026-12-01)
Fixed on the branch (unit tests): 354/368, 371, 369, 370, 372, 374 (D-228), 373 (D-229); Codex review #2, #3, #5, #6
(D-230). Live checks still to do: 369 at an in-battle move learn, 372 at the first menu of a trainer double.

## Run tides-05, stretch 8 (Opus player, about 218 tool calls), 2026-12-01
Story trigger found through `travel_to`'s `no_path` gate (flag 819, Meteor Falls 1F (14,18)): the Magma/Archie scene,
then the Route 112 cable car. Mt. Chimney (grunt double, Tabitha, Maxie), Jagged Pass (catch: Mime Jr. Mirage,
boxed), Whirlpool → Poliwhirl. Lavaridge gym trainers, then Flannery beaten with no deaths: the gym has Misty Terrain
for the whole fight, so every status move failed; Undertow and Seabreeze drained Flareon's Overheat PP, Barnacle beat
Flareon, Undertow took Torkoal and Camerupt. Heat Badge, cap 31. Healed and saved at the Lavaridge Center (4.5,
(7,4)). Played on main before the D-228..D-231 fixes. 15 story lines + 2 notes. `check-log`: 3 gaps (354/368's old
ones and e005663, a KO in the Mt. Chimney grunt double: the same-personality case, fixed in D-228 for later play).

375. `[world]` `heal_at_center` on Jagged Pass failed `blocked` twice at a ledge (19,24) the walker did not hop;
     `step(right)` hopped it (overshot to 20). The planner should treat that ledge as a one-way step.
376. `[world]` `find_encounter(confirm=True)` on Jagged Pass first failed `blocked` ("step from (13,12) left into
     (12,12) did not move you"); a plain retry worked.
377. `[check]` Lavaridge Gym: Misty Terrain shown as "source: text (unconfirmed phrases)", lasting all 26 turns
     ("≈1-1" to the end). A permanent gym terrain (Seaglass) should read as such; `boss_info` doesn't mention it.
378. `[check]` Route 112 Hiker Brice was reported `trainer_ahead` by `travel_to(fight_trainers=True)` but no battle
     came (already beaten? a turning trainer not facing?).
379. `[note]` Not faults: the Torkoal KO took Undertow to Lv30 over the cap 29 inside the battle; the badge raised the
     cap to 31, nothing benched; the pre-battle exp-over-cap warning was right.

## Run tides-05, stretch 9 (Opus player, about 226 tool calls), 2026-12-01
Played on main with D-228..D-231. Lavaridge → Route 111 desert (catch: Phanpy Jetty, boxed; trainers incl. the
Bryan + Celia tag double) → Mauville → Route 117 / Rusturf / Route 104 trainers → Petalburg Gym. Norman beaten
(Balance Badge, cap 33, then HM03 Surf) at the cost of **three deaths**: Seabreeze (Jumpluff 30) and Bowline
(Beautifly 28) to Politoed (Quick Claw), Barnacle (Breloom 31, fought paralyzed, see 381) to Vigoroth. All buried.
Sonar → Crobat. Party left: Sonar, Whirlpool, Undertow; healed and saved at the Petalburg Center (8.4, (7,4)). 12
story lines + 3 notes. `check-log`: no new gaps (the 3 old ones). The D-228..D-231 fixes behaved live: in-battle
`learn_move` (3 times), turn 1 of a trainer double (372), Rollout `power_assumed`/`grows_to` rows, the grind's
`trapped` hand-over (Arena Trap Trapinch), two trainers in a row; Truant, Sitrus and `exp_over_cap` notes were right.

380. `[world]` Petalburg Gym's "Do you want to go through?" room doors: no tool passes them. `travel_to(..., 
     fight_trainers=True, try_doors=True)` gave `no_path` naming them closed ("opens only once trainer N is beaten")
     even after those trainers were beaten; `walk_to` said not walkable, `step up` blocked, `interact(up)` returned
     `door_ahead` with nothing pressed. The player used `press_buttons` [Up, A] + `advance_dialog` + `choose(0)` for
     each of the four doors.
381. `[world]` `heal_at_center(town="Petalburg City")` from the gym's Strength room failed `warp_did_not_fire` at
     (1,20): the same doors on the way back. Barnacle fought Norman paralyzed because of it (and died).
382. `[record]` Bryan + Celia double: the `hits` list logged Sonar's sandstorm damage twice in one turn, once with
     `hp_before` 92 over its max 87.
383. `[world]` `grind("Force Palm")` at Route 111 (13,139) returned `no_reachable_encounter_tiles` pointing to (30,101),
     though the desert grass was reachable (a `travel_to` got there).
384. `[note]` Not a fault: `grind`'s ~175 exp/battle and 41-battle estimate were right and stopped a slow grind.

## Run tides-05, stretch 10 (Opus player, about 215 tool calls), 2026-12-01
Rebuild after Norman: Mirage (Mime Jr.) and Jetty (Phanpy) withdrawn, Exp. Share on. Surf east over Routes 103/110
to Route 118 (trainers incl. two doubles; catch: Electrike Lightship), grinding there (Static/Nuzzle paralysis kept
handing battles back), then Route 119 (Chester; catch: Girafarig Crowsnest, boxed). Evolutions: Mirage → Mr. Mime,
Jetty → Donphan, Lightship → Manectric. No deaths. Stopped healed and saved at the Mauville Center (10.5, (7,4));
Winona not tried. Party: Jetty (Donphan 26), Undertow (Marshtomp 33, at the cap), Sonar (Crobat 31), Mirage (Mr. Mime
25), Whirlpool (Poliwhirl 31), Lightship (Manectric 26). 10 story lines + 2 notes. Surf in `travel_to` worked both
ways. `check-log`: 9 gaps, 6 new (385, 386).

385. `[record]` Two of the three evolutions are missing from the log: only Jetty's (e007842) is there. Mirage's
     (Mime Jr. → Mr. Mime, in the Route 118 catch battle; species 439 → 122 shows first in e007498) and Lightship's
     (Electrike → Manectric, right after the Route 119 catch) have no `evolution` event. Both were the
     after-catch scenes of 386. `check-log` also reports `cast_out_of_step`: Mirage and Lightship are in state.json's
     party but not in the cast (e007930), and the cast still has Mirage (e005877) and Lightship (e007454) wrongly.
386. `[gap]` An evolution right after a catch (out of battle, mode `unknown`) has no tool: `advance_dialog` gave
     `script_lock`, `battle_turn({"evolution": "allow"})` `not_my_turn` ("no evolution scene is waiting"),
     `learn_move(0)` `not_my_turn` with the Yes/No learn prompt on screen. The player used `press_buttons` A (about 5
     for Mirage incl. the move learn, 2 for Lightship), checking `look` before each.
387. `[record]` Two new `moment_unattributed` KOs: e007351 and e007358 (Route 118 doubles, early in the stretch).
388. `[check]` `pc` showed boxed Pokémon with stale HP and status (Jetty 59/75 asleep, Mirage asleep); `pc_withdraw`
     brought both out at full HP with no status (the box heals them). The view should show what comes out.
389. `[world]` `heal_at_center` (to Mauville) once failed `blocked` at Route 118 (39,13), "something not in the map
     data" (maybe the follower); a retry worked.
390. `[note]` Not faults: `grind` handed back paralysis (status) and Disable (move_locked) battles as designed.

## Run tides-05, stretch 11 (Opus player, about 200 tool calls), 2026-12-01
Exp. Share off, Undertow to the back; exp on Route 118/119. Weather Institute (four Aqua grunt battles incl. a tag
double, Admin Shelly; Castform gift Squall, area used: boxed, unfieldable), rival May beaten (HM02 Fly), Fortree.
The gym is blocked by the invisible Kecleon (flag 969): Route 120 (Clarissa; catch: Mightyena Seawolf, boxed), the
Devon Scope from Steven, ran from the Kecleon static. Sonar (Crobat) went to Lv34 over the cap 33 against Clarissa's
Wailmer (393) and is benched. No deaths. Stopped healed and saved at the Fortree Center (12.2, (7,4)); Winona not
tried. Party: Jetty (Donphan 28), Lightship (Manectric 29), Whirlpool (Poliwhirl 33), Mirage (Mr. Mime 26), Undertow
(Marshtomp 33), Crowsnest (Girafarig 26). 13 story lines + 4 notes. `check-log`: no new gaps.

391. `[bug]` Weather Institute tag double: right after Whirlpool switched in, the preview said its moves "read none
     (unread): battle_turn refuses its order" with an empty `mine.left` list and ability null (then "Damp" next turn);
     Sonar's list showed only Cross Poison for a turn. A full order with Whirlpool's move 3 still went through. Same
     family as 372, now after a mid-battle switch-in.
392. `[gap]` No way to find water from where you stand: `get_state(detail="grid")` showed a small window with no
     water and no pointer to the nearest water tile (as `tall_grass` gives for grass), so the player never found
     Fortree's pond and skipped its surf encounter.
393. `[check]` `exp_over_cap` says a Pokémon "sent out against this foe keeps its share". The player read that as a
     split by participant count and sent four in against Wailmer; Sonar got 187 of 374 (half), went to Lv34 over the
     cap and was benched. The preview should give each participant's expected share for the current field.
394. `[gap]` `area_info("Fortree City")` doesn't mention the gym's blocker; only `travel_to("12.1")`'s `no_path` named
     the gate (flag 969, item 735 = Devon Scope).
395. `[note]` A Match Call (Isabel) interrupted `bench`; `advance_dialog` cleared it and the retry worked. Fine.

## Run tides-05, stretch 12 (Opus player, about 178 tool calls), 2026-12-01: run over (lost to Winona)
Fortree pond surfed (catch: Remoraid Spindrift, Lv19). Whirlpool and Undertow boxed at the cap; Spindrift and Seawolf
out, Exp. Share on, Route 120 grinding with Jetty leading. Devon Scope on the Kecleon (it fled, no battle). Gym party
Lightship, Jetty, Mirage, Spindrift, Undertow, Whirlpool (Seawolf, with Roar, left in the box). Gym trainers
Flint + Edwardo (double) and Darius beaten. Winona: Lightship's Discharge took Fearow, Tropius, Skarmory, Pelipper;
Altaria (Dragon/Fairy, Sitrus, 2 Hyper Potions) Dragon Danced to +6 while Jetty chipped with Body Slam and Rollout
(down to 11 HP once), then one-shot the whole team; Sludge's poison left it at 19 HP. All six died (logged
e009321..e009387), white-out, `run_end` lost (e009389). 5 badges. 13 story lines + 2 notes. `check-log`: 1 new gap
(e009162).

396. `[bug]` `battle_turn({"move": 0})` with Rollout ran every locked turn in one call until Jetty fainted (Rollout
     11, 21; Earthquake to 23 HP; Rollout 41; Earthquake KO). The player had no turn boundary to react (e.g. a
     Super Potion before the KO, which items can't do mid-lock anyway, or a switch). A locked turn with no menu
     should still return after each turn with its hits.
397. `[gap]` `grind` with a move-learn prompt open after a KO returned `interrupted/battle` (wild foe at 0 HP) instead
     of naming the learn prompt; `learn_move` answered it.
398. `[world]` The Kecleon at Fortree 0.4: `travel_to` [0,4,24,8] and [0,4,26,8] gave `bad_target`, [0,4,25,9]
     `no_path` behind flag 969; only walking to (25,7) on the raised path and facing down worked. The Devon Scope
     use then made it flee (no battle).
399. `[record]` e009162: another `moment_unattributed` KO (Route 120 or the gym double). The `cast_out_of_step` for
     Mirage and Lightship (385) stayed to the end of the run.
400. `[note]` Not faults: the `illegal_action` refusal of an order for a Rollout-locked Jetty in a double was right
     and clear; a Match Call (Ethan) interrupted `heal_at_center` and `advance_dialog` cleared it.

## Live checks of the 380–400 fixes (2026-12-01, test runs run-live-checks-3 to -6, tides-05 states)
The test runs replay tides-05 save states. run-live-checks-4/5/6 are forks of tides-05's log, cut before the replayed
scene, so the ledger matches the party. Checked and working:
- turn-counter discovery (after the 401 fix; D-248);
- doubles recording: no repeated lines, a spread double KO credited to the mover (D-234), switch-in moves read at once
  (391);
- the in-battle learn prompt as `choice_prompt`/`learn_move`;
- `exp_over_cap.if_sent_in` (393): the preview said Sonar would gain up to 187 vs Wailmer; the game gave 187;
- Petalburg Gym prompt doors via `interact(up)` (380);
- the `pc` heal view (`stored_hp`/`stored_status`, 388);
- `area_info("Fortree City").gates` (394);
- `get_state(detail=True).water` (392);
- the Kecleon gate text in `travel_to`'s `no_path` (398).

Not checked: the Rollout stop per turn (396; it needs D-248 on main), evolution right after a catch (no state before
such a catch), grind's gate hint (383), the follower bump (389), 344, the item-watch fix.

401. `[bug]` Fixed (D-247). Turn-counter discovery took the rise of a candidate over the locked span mod 256. A byte
     that reset (3 → 0, a per-battler turn count) read +253 and won, so the profile got the wrong address
     (0x0201DBCF). The write was reverted; the re-run wrote 0x03002299 (D-248).
402. `[bug]` Right after a switch made on the in-battle party screen (by `press_buttons`), `battle_turn({"advance":
     true})` failed `not_my_turn`, "screen: None/None", with the switch-in text on screen. A retry worked. Reproduced
     twice. While on that party screen, `get_state` reads mode `unknown` with `enemy: null`.
403. `[bug]` `heal_at_center` from a Petalburg Gym room took the room's exit warp (1,98), which lands on the same map
     (8.1, the next room at (7,106)), then reported `failed/unreachable` ("no walkable way from here to (1, 97)"). A
     second call healed. A warp leg whose destination is on the same map is read as not taken.
404. `[rules]` In a single battle, `battle_turn({"move": 0})` let Jetty use Rollout although the ledger had it dead
     (test run). In a double, the same Jetty's order was refused ("dead by the rules: its only order is a switch").
     Singles should refuse it too.
405. `[record]` After `nuz recover` reloaded the same battle's start, the actor kept the old battle's turn count
     (turn 1 logged as turn 6), and `trainer_items.used_unknown` stayed set. Operator-only path, but the log is
     wrong.
406. `[record]` A spread move's second KO (Discharge on Aerodactyl, 28 HP known) logged `damage: null`,
     `hp_before: null`, `unknown: ["effectiveness", "hp"]`, with effectiveness "super" filled in anyway.
407. `[cli]` `nuz recover --state <relative path>` resolves the path against the run folder, not the current
     directory.

## Live check of the Rollout stop per turn (2026-12-01, run-live-checks-7, tides-05 battle-e009249)
D-237 with the D-248 counter: Jetty (Donphan) used Rollout on Fearow from turn 2.
- Turn 2: `battle_turn({"move": 0})` stopped after one game turn with `locked` (correct), and the preview showed only
  the forced move with `next_hit` doubled.
- `nuz recover --state` with a path relative to the repo root worked (407).

408. `[bug]` During the lock, `battle_turn({"move": 1})` (not the forced slot) was not refused. It played the locked
     turn and returned done/turn.
409. `[design]` The game plays locked turns on its own between calls. Battle text pages itself and a locked
     Pokémon gets no menu, so the game does not wait for the tool.
     - The `advance` for turn 4 returned with phase `printing`, and its Rollout hit was logged with
       `hp_after: null`, `damage: null` and `target_left: true`. Fearow stayed in, at 25/83.
     - By the next call, turn 5 had played unseen: a third Roost (to 66/83) and Rollout's end. The next `advance`
       logged no events, and nothing in the log records turn 5.
     - So a per-turn stop gives the player no real decision point (no switch or item is possible mid-lock) and
       loses log lines.
     - The counter (D-248) still helps: it can label the hits of a span played in one call with the right game
       turn.

## Live re-check of locked spans after D-259 (2026-12-01, run-live-checks-7, tides-05 battle-e009249)
- After `nuz recover` of the same battle's start, the battle began fresh: turn 1, no `used_unknown` (405, D-250).
- Jetty's Rollout played each locked span in one call, with every hit labelled by its game turn:
  - a short span (turns 2–3, ended by a miss);
  - a long span (turns 4–8): Rollout through three Roosts, Fearow's KO at turn 7, then Pelipper's KO at turn 8 with
    Rollout still rolling.
  - No turn went missing, and no hit was half-empty.
- Not a fault, but a gap: Roost heals are not logged as hits; the next hit's `hp_before` shows the healed HP.

### Live check: battle party screen after D-262 to D-267 (test run run-live-checks-8, Route 119)
- Discovery `battle_flag`, first try: 8 bits still fit after 8 snapshots. Most were bytes of callback words, a RAM
  pointer and a frame counter. With the pointer filter and repeated rounds (D-265), a second try recorded
  0x030018ED mask 0x02 over 7 snapshots. That is the same bit the first try had singled out (D-266).
- After merging to main and reconnecting nuz:
  - field party screen: `get_state` gives mode `unknown`, screen `party_menu` (as before, correct);
  - the battle's party screen (wild Linoone): mode `battle`, screen `party_menu`, the foe listed;
  - `learn_move(forget=0)` there: failed/not_my_turn, 0 steps (D-264);
  - `battle_turn({"advance": true})` there: failed/not_my_turn, nothing pressed. This is not new: B returns to the
    action menu, and `run` then worked.
- Seen on the way, not fixed:
  - after a `press_buttons` mid-battle, `battle_preview`'s `run` turned unknown ("a server restart lost the battle
    text"), although the server had not restarted;
  - Roost heal records (D-263) have not been seen live: no Roost user came up.

### Live check: walk_to same-map warp and Roost heal (test run run-live-checks-8, with dev cheats)
- `nuz dev warp` to Petalburg Gym 8.1 at (1,97), then `walk_to(1, 98)` (an arrow warp, the room's exit mat, into the
  same map). The player landed at (7,106) but the result was done/reached with hint "arrow warp press did not change
  map", which is false. The check ran before the fade wait ended. Fixed by D-268; live re-check pending.
- `nuz dev set-party-mon 0 --move ... --move Roost`, then a wild Exeggcute on Route 119: Lightship's Roost logged
  `{"move": "Roost", "target": "Lightship", "damage": -20, "hp_before": 67, "hp_after": 87, "heal": true}`,
  text "Lightship used Roost! Lightship regained health!". The foe's next hit had hp_before 87. D-263 confirmed live.
- Re-check after D-268: still the false hint. The real cause (D-269): the warp lands on event (7,105), and the game
  then steps the player out of the door to (7,106). After D-269, `walk_to(1, 98)` from (1,97) gives done/reached
  "warped within map 8.1 to (7,106)". D-261/D-267/D-268/D-269 confirmed live.

## Run odyssey-01, stretch 1 (Sonnet player at medium effort, about 190 tool calls), 2026-12-02
Fresh real run (D-270), played from the main checkout. The player played the intro: NEW GAME, Ulysses, Mudkip
(Odysseus). Catches: Wurmple Penelope (Route 101), Zigzagoon Telemachus (Route 103), Lotad Lotos (Route 102). May
beaten (her Treecko left at 1 HP, Odysseus at 6/25). Calvin, Rick, Allen and Tiana beaten. No deaths. Healed and saved
in Petalburg's Center. 11 `narrate` lines, all story lines in theme; fewer than asked (about one per 17 calls).
`nuz check-log odyssey-01`: complete.

410. `[check]` The new run's mGBA showed CONTINUE with an old save (Berlioz, Torchic Lv9), although
     `runs/odyssey-01/saves/` was new. The player chose NEW GAME, and the first save overwrote it. Where mGBA found
     that save is not known (start.sh's `savegamePath`, or a .sav next to the ROM). The title-screen `get_state`
     also showed that save's party.
411. `[world]` Route 103's object list names the rival "Pkmn Trainer Brendan" at (10,3) for a male player whose
     rival is May. `walk_to` (10,5) and (9,5) said not walkable; the player reached May by facing up from (10,4).
412. `[note]` Not a fault: `travel_to`/`heal_at_center` walked through tall grass before balls (free), and stopped
     with encounter_at_risk once balls were held and the lead was hurt.

## Run odyssey-01, stretch 2 (Sonnet player, about 222 tool calls), 2026-12-02
Petalburg (Wally's scene; Petalburg's encounter not spent; Exp. Share from the scout) → Route 104 → Petalburg Woods →
Rustboro. Catches: Marill Calypso (Huge Power, Route 104), Shroomish Circe (Poison Heal, Petalburg Woods, after dupe
Wurmples and Silcoons), Chingling Siren (Rustboro City, to the PC). Darian, Billy, Cindy, Lyle, the Aqua grunt and the
Twins beaten. No deaths. Roxanne not fought: the player judged the team too weak (Water Gun at most ~32% to
Nosepass) and stopped healed and saved in Rustboro's Center. 11 `narrate` lines again, below the asked rate.

413. `[bug]` `learn_move(forget=3)` for Calypso's Bubble: failed/menu_desync "forget cursor is -1, expected 3 after
     Down". `look` then `press_buttons A` on the forget screen worked. Same family as the tides-05 s7 note.
414. `[text]` Petalburg: Wally's push-back trigger at (8,11)/(8,12) blocked every westward `travel_to` until the gym
     scene ran. The hint named "talk to object 1 at 8.1 (4,2)" (unreachable); the scene started from the trainer
     object at (4,108).
415. `[rough]` `grind` hands the battle back on every Wrap (Chingling) or Shadow Tag (Wynaut) foe, which makes
     Rustboro's grass slow. Each result lists 30+ event ids and runs to several KB; double-battle results are ~12 KB.
416. `[rough]` `travel_to("Rustboro City")` crossed Petalburg Woods grass. The wild battle there was a dupe, so the
     result said "dupe/area_not_used" instead of stopping with encounter_at_risk first. Check whether the walk should
     have stopped before the woods' unused grass.
417. `[note]` `find_encounter` answers no_encounter_tiles inside a building; `party_order` swaps two slots. Not faults.

## Run odyssey-01, stretch 3 (Sonnet player, about 195 tool calls), 2026-12-02
Rustboro Gym juniors (Josh, Tommy, Marc), Route 104 trainers (Ivan, Haley, Winston), ~15 wild grind battles, then
**Roxanne beaten: badge 1, cap 19**. Deaths: **Odysseus** (Mudkip Lv15, gambled at 10 HP into Lileep's super-effective
Absorb) and **Circe** (Shroomish Lv13, Rock Tomb after a Potion went to the wrong Pokémon, item 418). Penelope evolved
to Beautifly, Lotos to Lombre. 14 `narrate` lines, much better placed (every trainer battle, the boss plan, the turns,
the verdict) after the prompt named the moments instead of a rate.

418. `[bug]` **Slot numbers mean different Pokémon in `battle_turn`'s switch and item.** Party at battle start
     (team order): 0 Odysseus, 1 Penelope, 2 Telemachus, 3 Lotos, 4 Calypso, 5 Circe. After Odysseus fainted
     (choose_switch), `{"switch": 4}` sent in **Circe**. Two turns later `{"item": "Potion", "target": 4}` healed
     **Calypso** (event e001781: personality 2429511291, HP 14→34). Circe, at 11 HP, then died to Rock Tomb. The item
     result named "Potion on Calypso (party slot 4)" but gave no warning. One of the two maps slots in another order
     (likely choose_switch's `party` list, or the battle's own party order after switches). It cost a Pokémon.
     Workaround given to the player: use nicknames for switches and item targets.
419. `[bug]` Evolution in battle (Silcoon→Beautifly), then the learn prompt "Delete a move to make room for Gust?":
     `get_state` mode unknown, `choose(0)` failed/no_prompt; `learn_move(forget=3)` worked but returned unknown_screen,
     and the "learned Gust" text needed manual A presses (hold 10, release 90).
420. `[bug]` `learn_move(forget=3)` menu_desync "forget cursor is -1" again (Calypso's Bubble Beam); `look` + one A.
421. `[rough]` `battle_preview` is about 8k tokens per turn; long boss fights get expensive.

## Run odyssey-01, stretch 4 (Sonnet player, about 250 tool calls), 2026-12-02
Route 116 → Rusturf Tunnel (Aqua grunt, Devon Parts) → Devon (PokéNav, Letter) → May beaten on Route 104 → Briney to
Dewford → Granite Cave → Route 106. Catches: Skitty Nausicaa (Route 116), Swinub Eumaeus (Rusturf), Wingull Aeolus
(Dewford), Geodude Polyphemus (Granite Cave), Sandshrew Argos (Route 106). Calypso evolved to Azumarill. No deaths.
Brawly not fought: Heracross (Guts, Sitrus) outspeeds and OHKOs half the team; stopped healed and saved in Dewford.
Steven's letter undelivered. 21 `narrate` lines, at the named moments. Nicknames used for every switch and item: no
slot mix-ups.

422. `[bug]` `sell("Big Mushroom")` from the Devon building walked to an NPC at map 11.1 (labelled "Mart"):
     `no_clerk_menu`; `buy` there said `not_sold_here`. Rustboro's real mart is 11.7.
423. `[world]` Briney's cottage: `get_state(detail=True)` listed two objects; the one at (9,4) was Peeko. Briney at
     (6,4) was found by `interact` down from (6,3). About 6 calls lost.
424. `[rough]` `grind` uses a fixed move slot (a low-PP move must be swapped by hand) and stops with `danger` on
     Rollout Geodudes and Fury Swipes Sableye, each with a large payload. `battle_turn` right after a
     `find_encounter`/`catch` needs `{"advance": true}` first (by design, but it caught the player twice).

## Run odyssey-01, stretch 5 (Sonnet player, about 130 tool calls), 2026-12-02
Granite Cave B1F training (Penelope 15→18), Steven found in 24.10 (Letter delivered, TM47 Steel Wing), then
**Brawly beaten with no losses: badge 2, cap 24**. Penelope (Beautifly Lv18, faster than Heracross) swept with Gust.
Exp. Share was turned off for the gym and back on after. 6 `narrate` lines (fewer again, though every key moment had one).

425. `[world]` `get_state(detail=True)` on 24.10 shows Steven (7,8) as kind "gift". `area_info` lists a static
     Mewtwo Lv80 on 24.10, never seen in play: likely a data artifact.
426. `[world]` Granite Cave B1F (24.9): items at (29,4) Rare Candy and (4,4) Repel show `taken: false`, but
     `walk_to(29,5)` is unreachable.
427. `[text]` `buy("Super Potion")` in Dewford: `not_sold_here` and "none of the 10 marts can be reached". True (Dewford
     is an island reached by Briney's boat), but it reads like a fault.
428. `[rough]` `heal_at_center("Dewford Town")` from B1F routed back through the cave and was stopped by 4 wild battles.
     Every `battle_turn`/`battle_preview` result carries the full `switch_ins` block (3-5k tokens) (see 421).
429. `[text]` `learn_move` answered one learn prompt and returned interrupted/choice_prompt for the next move (Take
     Heart); its `reason` read like the final state.

## Run odyssey-01, stretch 6 (Sonnet player, about 235 tool calls), 2026-12-02
Briney to Slateport → Stern's shipyard (Dock) → museum (two Aqua grunts, Archie) → Route 110 (Minun Hermes caught;
Pokéfan double, May, Edward + Alyssa double) → Mauville (Wally, gym trainers Kirk, Vivian, Ben). Telemachus evolved to
Linoone. Argos (Sandshrew) trained from 8 to 17 for Wattson. No deaths. Stopped at the budget in Mauville's Center,
healed and saved, Wattson not fought. 15 `narrate` lines.

430. `[bug]` Museum entrance fee prompt: `choose(0)` failed cursor_mismatch (reported cursor 1, the screen showed YES
     selected); `press_buttons` A worked.
431. `[world]` Slateport museum: `travel_to` no_path (flag 882) until Dock in Stern's Shipyard (9.0, stand at 5,4, face
     down) was talked to. Mauville gym: no_path (flag 804) until Wally at (8,7) on 0.2 (face up, `interact`,
     `choose(0)`). `walk_to` onto a gym trainer's row did not start the fight; `interact` from the next tile did.
432. `[rough]` `heal_at_center`/`pc_deposit` interrupted by Match Call with empty text (twice); `advance_dialog`
     cleared it. `get_state(detail=True)` ~10k tokens; doubles results 12-14k tokens per turn (see 421, 428).

## Run odyssey-01, stretch 7 (Sonnet player, about 55 tool calls), 2026-12-02
Angelo and Shawn beaten; Exp. Share off and Argos lead-grinded on Route 110 (18→22, Sandslash, Crush Claw); then
**Wattson beaten by Argos alone: badge 3, cap 29**. No deaths, no catches (Mauville City has no encounters). 5
`narrate` lines.

433. `[text]` `boss_info("Wattson")` gave his order as Volbeat, Flaaffy, Magneton, Manectric; the real order was
     Volbeat, Manectric, Magneton, Flaaffy.
434. `[note]` `grind` stops worked as designed: Match Call (empty text), danger, move_locked (Plusle's Encore), a
     learn prompt; evolution in a grind battle (`evolution: allow` then `learn_move`) worked first try.

## Run odyssey-01, stretch 8 (Sonnet player, about 250 tool calls), 2026-12-02
Route 117 (Anna & Meg, Isaac, Maria, Derek, Lydia; Tangela Scylla caught) → Verdanturf → Route 111 west (the four
Winstrates, Irene, Travis) → HM06 from Mauville's Rock Smash Guy → Route 112 (Jigglypuff Ino; Larry, Carol, Trent) →
Fiery Path (Koffing Lampetia; Bryant + Shayla double) → Route 111 north (Wilton). Calypso learned Play Rough. No
deaths. Out of budget before Fallarbor; walked back to Mauville to heal and save. **31 `narrate` lines**, the best
yet, after the prompt said narration is half the job and named a target.

435. `[note]` Controller error, not a tool fault: my brief said Rock Smash was usable after the Dynamo Badge; HM06 was
     not in the bag. `travel_to` named the gate (rock_smash at 0.26 (18,102)) and `find_item` showed where the HM is.
436. `[world]` Route 117's Brandi, Melina and Triathlete Dylan wander; `walk_to(fight_trainers=True)` and `travel_to`
     skipped or lost them. A status (sleep) stayed on Telemachus out of battle until a Center, as in the games.
437. `[rough]` Wild battles on used areas keep stopping `travel_to`/`heal_at_center` (2-3 calls each); `heal_at_center`
     without a town stops with choose_center when trainers stand on the way to the nearest one.

## Run odyssey-01, stretch 9 (Sonnet player, about 250 tool calls), 2026-12-02
Route 113 (Ponyta Helios; Jaylen, Twins, Madeline, Lao, Sophie + Coby) → Fallarbor → Route 114 (Swablu Athena; Lucas,
Lenny, Angelina, Nancy, Bernie) → Meteor Falls (Zubat Tiresias; Magma/Archie scene) → Route 112 cable car → Mt. Chimney
(Magma grunt double beaten). No deaths. Stopped at the budget on Mt. Chimney (24.12, 10,16), saved but not healed;
Tabitha and Maxie still ahead. 22 `narrate` lines.

438. `[rough]` `battle_turn({"run": true})` right after a wild battle starts fails not_my_turn: every run costs two
     calls (advance, then run). Constant wild battles on used caves (Fiery Path, Route 113) make crossings expensive.
439. `[text]` The Great Ball's catch preview showed 100% on a damaged Swablu (the catch worked; the odds may be
     overstated). The Meteor Falls scene did not open the cable car by itself; it was running anyway.
440. `[world]` Mt. Chimney: `travel_to("Jagged Pass")` is blocked by flag 926 until Maxie's scene (object at 24.12
     (13,6)); `travel_to([24,12,13,7])` routes to the grunts and Maxie.

## Run odyssey-01, stretch 10 (Sonnet player, about 190 tool calls), 2026-12-02
Potions on the mountain → **Tabitha and Maxie beaten** (Calypso swept Maxie) → Jagged Pass (Eric, Autumn, Ethan) →
Lavaridge (Super Potions, Burn Heals, Charcoal) → gym trainers (Jace + Eli double, Gerald) → **Flannery beaten: badge 4,
cap 31** → Go-Goggles from May. No deaths, no catches. 7 `narrate` lines (the player blamed the result sizes).

441. `[bug]` **`exp_over_cap` overstates exp about 2x at the soft cap.** Gerald's battle: it said Calypso could gain
     549 exp from the KO (past the cap); she gained 275 and stayed Lv29. Seaglass halves exp at the cap (lessons
     board); the preview counts full exp.
442. `[bug]` **`travel_to` crossed Jagged Pass's unused grass with only a note, no encounter_at_risk stop** (no wild
     battle came, so the area is still unused). Same family as 416 (Petalburg Woods). The rules say a walk across an
     unused area's encounter tiles stops once first.
443. `[world]` A beaten Hiker Eric in a 1-tile corridor made `travel_to` fail "object in the way"; a hand `step` down
     the ledge passed. May's Go-Goggles scene triggers only after the Heat Badge, near the gym door; it interrupted
     `heal_at_center` (dialogue).

## Run odyssey-01, stretch 11 (Sonnet player, about 285 tool calls), 2026-12-02
Mauville (Poke Balls) → Route 111 desert (Trapinch Charybdis) → Jagged Pass (Drowzee Phemius; Nausicaa poisoned to
10 HP, Argos tanked) → Route 115/116 trainers (Nob, Marlene, Collector Hector) → Petalburg Gym (Randall, Alexia, Berke;
Mary, George, Parker and Jody skipped by the "Gym Leader's Room" door) → **Norman beaten: badge 5, cap 33** (Argos on
Slaking's loaf turns, Calypso woke from Yawn to finish Politoed). TM42 Facade and HM03 Surf. No deaths. Stopped healed
and saved in Petalburg's Center. 10 `narrate` lines (the player spent its calls on the long Slaking and Politoed fights).
Played on the tools from main (c467f325): the fix batch D-271..D-286 was not live yet.

444. `[world]` Jagged Pass: `travel_to`/`heal_at_center` stopped "blocked" at (14,24)->(15,24); five hand `step` right
     crossed the ledge. Likely the ledge family of 443 (D-279 not live yet): recheck after the merge.
445. `[world]` `find_encounter(land)` on Route 111 said no_reachable_encounter_tiles, while `travel_to [0,26,30,101]`
     through the Rock Smash gate walked into the desert grass. On Jagged Pass it found the grass only after
     `walk_to(11,12, confirm=True, avoid_grass=False)`.
446. `[check]` `battle_preview` showed 200-1000% damage against Diglett and Trapinch, and "guaranteed OHKO" at 49-59%
     against a foe at 32% HP. The second is right (it is of max HP); check whether the first is overkill against
     current HP or a misread.
447. `[rough]` Petalburg Gym's doors open only with `press_buttons` [Up, A, A, A] from the tile below; `walk_to` and
     `interact` did not. Its Cooltrainers fight only on `interact`. `advance_dialog` stopped at its 77-press budget in
     the post-badge scene and needed a second call.
448. `[text]` Slaking's Truant phase read "unknown" in the preview the turn after Norman's Hyper Potion.

## Run odyssey-01, stretch 12 (Sonnet player, about 195 tool calls), 2026-12-02
First stretch on the D-271..D-286 tools. Surf taught (Lotos) → Petalburg shopping → Route 103 double (Isabelle, Pete) →
Route 118/110 trainers (Air Cutter cleared the Rose + Deandre double; Calypso's Play Rough killed Chester's birds) →
Doduo **Antinous** (Route 118) → Girafarig **Eurycleia** (Route 119) → Rangers Catherine, Jackson → Weather Institute
(Aqua grunts, **Shelly** beaten, gift Castform **Leucothea** to the PC) → rival May won, HM02 Fly. **Death: Nausicaa**
(Skitty Lv25), switched in as a sacrifice so Penelope could take a Super Potion. Stopped healed and saved in Fortree's
Center **without challenging Winona**: `boss_info` showed Skarmory (Gale Wings Aerial Ace, Flying Gem) OHKOing
Penelope or Lotos and Calypso pinned at the cap. 16 `narrate` lines.

449. `[rough]` `use_item("HM03 Surf")` failed unknown_item; only `hm03` worked. The bag shows the long name, so the
     lookup should accept it (or the error should name the accepted form).
450. `[bug]` `heal_at_center` from Route 118 failed "blocked" ("something not in the map data is there") at
     (39,13)->(38,13); from Fortree it worked. Same class as 443/444; recheck what object stands there.
451. `[rough]` `battle_turn` with a switch right after a trainer intro returned not_my_turn until
     `{"advance": true}`; it should advance the intro itself or say so in the refusal.
452. `[check]` Calypso reached the cap through Seaglass's split exp on Route 119 trainer fights (Play Rough KOs)
     earlier than `exp_over_cap` suggested to the player; confirm the preview's split-exp estimate is not short now
     (after 441's halving fix).
453. `[world]` `grind` stops with "danger" when a wild foe can KO the lead: working as designed. Route 119 grass gives
     600-800 exp per wild KO at Lv29-31.

## Run odyssey-01, stretch 13 (Sonnet player, about 300 tool calls), 2026-12-02
Fortree shopping (9 Super, 4 Hyper Potions), TM34 Shock Wave → Eurycleia, TM39 Rock Tomb → Argos → Route 119 rotation
grind (~14 fights) → Route 120: Parasol Lady Clarissa, Kecleon **Proteus** caught, Steven's Kecleon beaten, Devon Scope →
the Fortree Kecleon fled → gym: Flint + Edwardo double, Darius → **Winona beaten: badge 6, cap 42**, TM40 Aerial Ace.
**Deaths: Argos** (Sandslash Lv33, sacrificed into sun Solar Beam) and **Telemachus** (Linoone Lv32, Aerial Ace) in the
Winona fight; Calypso swept the last three. Stopped healed and saved in Fortree's Center with a 4-Pokémon party.
About 17 `narrate` lines.

454. `[check]` The two stretches disagree on exp: s12 said Calypso capped through Seaglass's split exp; s13 says every
     Pokémon sent out gets the full amount (and `exp_over_cap` says it is not split). The lessons board carries both
     claims (s11 "splits exp"); read the participation rule from the ROM/engine and correct the board and the preview.
455. `[rough]` `battle_turn` in doubles and gym fights returns state_summary blobs of about 6k tokens each; one boss
     fight ate a large part of the player's context. Trim the summary (deltas, or a compact field).
456. `[rough]` `grind` kept stopping with "danger" plus a full preview; the player fell back to `find_encounter` +
     `battle_turn` because it was cheaper. The danger stop should return a short reason, not the whole preview.
457. `[world]` Fortree Gym is gated by an invisible Kecleon: Devon Scope from Steven on Route 120 (bridge, 13,16).
     `travel_to` the gym said no_path until the scope was in the bag (correct, but `next_boss`/brief gave no hint).
458. `[text]` Wild Parasect here is Bug/Ghost (Seaglass change); Kecleon changes type to the move that hit it.

## Run odyssey-01, stretch 14 (Sonnet player, about 232 tool calls), 2026-12-02
Rebuilt to six: Antinous (Doduo → **Dodrio** Lv31, taught Fly) and Phemius out of the PC, later Proteus → Route 119
grind → Route 120: Bird Keeper Colin (**death: Eurycleia**, Girafarig Lv30, sacrificed to Xatu's boosted Stored Power so
Lotos could come in free), Bug Maniac Jeffrey → Route 121: Bug Maniac Cale, Chansey **Mentor** caught (boxed), Beauty
Jessica, Hex Maniac Tammy. **Stopped short of Lilycove**: a Cut tree on Route 121 (HM01 never picked up in Rustboro) and
`travel_to` had hopped a one-way ledge, so the player reports no way back on foot. Saved on Route 120 (0.35, 12,80),
not healed. 6 `narrate` lines.

459. `[bug]` **`travel_to("route-121")` hopped a one-way ledge on Route 120 (34,60) into a pocket whose only exit
     ahead is a Cut tree** (0.36 (31,5)); afterwards `travel_to`/`heal_at_center` to Fortree or any Center say
     no_path. A route that crosses a one-way ledge should check the goal (or a way back) is reachable past it, or
     stop and say the ledge is one-way. (Unverified whether Surf south via Route 122 is a way out.)
460. `[gap]` **No tool flies.** Fly works only through `press_buttons` (Start > POKéMON > the Fly user > Fly, then a
     map cursor); the player could not tell which cursor stop was Fortree (a blank label did nothing). `travel_to`
     does not use Fly either.
461. `[rough]` `travel_to`/`walk_to` with fight_trainers stopped at trainer_ahead; the player had to `step` up to the
     trainer and `advance_dialog`.
462. `[rough]` `battle_turn` state summaries still ~5-8k tokens per turn (455); `grind` stops "danger" almost every
     Route 119 battle (456). Together they cost this stretch its narration.
463. `[world]` Route 121's way to Lilycove is behind a Cut tree at 0.36 (31,5) in Seaglass; HM01 is in Rustboro,
     Cutter's House (7,5). `bury` needs a Center (walked ~140 steps back to Fortree).

## Run odyssey-01, stretch 15 (Sonnet player, about 205 tool calls), 2026-12-02
Fly (by hand through the party menu) to Rustboro → HM01 from the Cutter's House → Cut on Proteus → Fly to Fortree →
Route 119 grind and trainers (Ninja Boys Hideo, Yasu; Guitarist Fabian): **Drowzee → Hypno** (Phemius 24→30),
Proteus 25→28, Calypso learned Liquidation → down the ledge again → Route 121: cut the tree, Cooltrainers Marcel and
Cristin → **Lilycove City**, healed and saved. No deaths, no catches. 13 `narrate` lines.

464. `[rough]` `walk_to` a trainer's own tile says "not walkable" (true: it is occupied) with no hint; walking to a
     neighbour tile with fight_trainers=True worked. A hint naming the trainer and a free neighbour would save calls.
465. `[check]` `battle_turn` kept showing Calypso "asleep, 3 turns left" after a turn passed (the player switched out
     needlessly). Sleep counts down only when the sleeper tries to move, so it may be right; check whether the
     counter is read or assumed.
466. `[gap]` Fly by hand worked (Start > POKéMON > Antinous > Fly, cursor with `look`), but the Fly map leaves blank
     labels on unvisited stops and "Can't use that here" indoors; still no tool (460).
467. `[world]` HM moves cannot be forgotten in Seaglass: `learn_move` returns forget_refused on an HM slot, so Cut and
     Fly are permanent. Poison does not hurt outside battle in this ROM.

## Run odyssey-01, stretch 16 (Sonnet player, about 219 tool calls), 2026-12-02
Lilycove: rival **May** (Tropius, Sceptile, Ninetales, Pelipper) won → restock (5 Antidotes, 6 Hyper Potions, 10 Great
Balls) → Exp. Share turned **on** → Route 121 grind → Route 122: Slowpoke **Alcinous** Lv34 caught (boxed) → Mt. Pyre:
Shuppet **Elpenor** Lv29 caught (boxed); Pokéfan Vanessa, Mark + Leah (double), Zander, Kayla, Gabrielle, William,
Atsushi. Calypso reached the cap (42); the rest Lv34-38. Tate & Liza not reached. Healed and saved at the Lilycove
Center. No deaths. 7 `narrate` lines.

468. `[bug]` **`buy("Antidote")` with no town walked out to Route 121 grass** (and met a wild Shuppet) instead of the
     Lilycove Department Store; `buy(town="Lilycove City")` said no_path while rival May stood at (27,7). no_path
     should name the blocking NPC (as trainer_ahead does), and a buy with no town should not pick a Mart through
     wild grass when the player is in a town with one.
469. `[rough]` `travel_to([24,21])` / `travel_to([24,22])` on Mt. Pyre walked back down the mountain through wild
     floors to reach maps one warp away (24.15 (3,6) leads into 24.21); 24.20 is a dead end off the summit path.
470. `[rough]` `heal_at_center` from Mt. Pyre was cut by wilds three times, and each interruption returned a ~4k-token
     `centers` list. The list belongs on a no_path/ambiguous answer, not on every interruption.
471. `[rough]` `grind` stops on any status and refuses with a paralyzed lead when there is no Paralyze Heal (456);
     it also does not notice the lead's chosen move is out of PP (Pluck at 0 PP).
472. `[rough]` `learn_move` prompts each cost a call and ~4k tokens of option text; with the Exp. Share on they come
     several times a stretch.
473. `[world]` Exp. Share on gives every party member exp per kill (about 500-1,700 each on Route 121 / Mt. Pyre);
     at the cap it banks without a level (Calypso). Kecleon's Color Change makes it a poor grinder. Wild Miltank
     uses Bide; Sunflora/Weepinbell/Gloom/Shuppet/Jynx paralyze.

## Run odyssey-01, stretch 17 (Sonnet player, about 147 tool calls), 2026-12-02
Lilycove (5 Paralyze Heals) → Routes 121/122 → Mt. Pyre: Hex Maniacs Tasha and Valerie, Psychic Cedric, Young Couple
Dez & Luke (double), four Team Aqua grunts on the summit; Archie takes the Red Orb, the **Magma Emblem** received →
Lilycove's way east is closed (flags 112/852, set by beating Aqua Admin Matt in 24.25) → Aqua Hideout (24.23): a grunt
at (13,11) blocks the way north ("Are you a TEAM MAGMA grunt?"). **Stopped at a puzzle** (`ask_user` q001), healed and
saved. No deaths, no catches; Lilycove's water encounter still unused. Exp. Share turned off (Calypso 521 exp from
Lv43). Party Lv35-42. 11 `narrate` lines.

474. `[bug]` Cap-warning exp estimates (`exp_over_cap` / gain_up_to) overstate about 2x: "gain_up_to 1934" for
     Calypso was 385 and 422 for the two KOs.
475. `[world]` Exp. Share on used-area wild kills gave the bench only ~55-110 exp each; trainer fights give far more
     (~1,300 Phemius on a Gengar, ~2,000 each in a double). This contradicts s16's 500-1,700 per wild kill (473);
     levels or the level of the foes may explain it. Unverified.
476. `[rough]` `heal_at_center` / `travel_to` payloads with the full `centers` list ~5k tokens (470).
477. `[rough]` `walk_to` fight_trainers=True stopped one tile short of a double's sight line; `step` finished it (461).
478. `[check]` `get_state` grid in Aqua Hideout showed a wall between the water and an item-ball island that the
     screenshot shows adjacent. Unresolved.
479. `[rough]` A switch refused with `trapped` (Shadow Tag) left the party menu open; `press_buttons` [B,B] needed.
     Double-battle move indexes are 0-3; Surf as index 4 gave illegal_action (correct, but the error could say why).
480. `[puzzle]` Aqua Hideout grunt at (13,11) stays until flag 821, set by stepping on Slateport 9.9 (8,11)-(8,13)
     while var 0x40A0 == 1. Put to the user as q001.

## Run odyssey-01, stretch 18 (Sonnet player, about 135 tool calls), 2026-12-02
q001 answered from a walkthrough (Slateport: Stern's Shipyard, then the harbor scene) → Fly by hand to Slateport →
searched the Shipyard, the Museum and the Harbor (stood on 9.9 (8,12)): no Stern, no scene. **Stopped at a puzzle**
(`ask_user` q002), not saved since the last save (no fights). No battles, no deaths.

481. `[world]` **The harbor scene's var 0x40A0 = 1 is set only inside Maxie's battle script at the Magma Hideout**
     (24.91 (16,21), script 0x082D640C; `setvar 0x40A0, 1` at 0x082D6501, found by a byte search of the ROM). So in
     Seaglass the order is Mt. Pyre → Magma Hideout (Tabitha, Maxie Lv37-39) → Slateport harbor (sets flag 821) →
     Aqua Hideout → Matt. The walkthrough step was right but one step late.
482. `[gap]` The extractor did not record that setvar: `area_info`/`flag_setters` name var 0x40A0 == 1 as the need
     but nothing as its setter, so the player could not find the prior step. A var's setters should be extracted
     like a flag's (here a `setvar` inside a trainer battle's after-script).
483. `[rough]` Fly by hand: the map cursor moves ~16 px a press and blinks; Left x30 clamps it (Route 105), then
     count. `travel_to("9.2")` entered the Battle Tent with no warning; `help("walking")` is ~10k tokens.
484. `[correction]` Item 469 is not a mapping fault: Mt. Pyre's floors 24.15-24.20 are a dead-end tower and the
     summit (24.21 → 24.22) is reached only from 1F's back door (24.15 (3,6)), so walking down was the only way.

## Run odyssey-01, stretch 19 (Sonnet player, about 250 tool calls), 2026-12-02
q002 answered → Slateport → Route 110 → cable car → Jagged Pass (the Magma Emblem opens the hideout) → Magma Hideout
needs Strength: Fly to Rustboro, HM04 from Rusturf Tunnel (Hiker Mike beaten), Strength on Proteus → back to the
hideout, boulders pushed by hand → Torkoal **Atlas** Lv28 caught (boxed) → five grunts, a grunt double, **Tabitha**,
**Maxie** beaten. **Death: Lotos** (Lombre Lv42) to a crit U-turn from Maxie's Gliscor at exactly its HP (the preview's
crit max was above it). Calypso forced in, finished Ursaring and reached **Lv43, over the cap** (not yet benched).
Saved in Maxie's room, NOT healed, Lotos not yet buried. ~12 `narrate` lines.

485. `[bug]` **`bury` (and travel_to) say no_path out of the Magma Hideout** ("closed by strength at 24.86 (5,21),
     (5,23)") after the player pushed those boulders: the planner treats a Strength boulder as a fixed closed gate and
     does not read where the boulder now is. A pushed boulder's live position should open the way (D-?? strength
     puzzles "not supported yet").
486. `[rough]` `travel_to("24.90")` / `area_info("24.90")` do not resolve; 24.86 and 24.91 do. The entrance map id the
     player tried came from my brief, not a tool; check whether 24.90 is a real map.
487. `[rough]` `get_state(detail="grid")` origin shifts between calls, so column offsets are easy to misread; a
     `step` that says "blocked" may have pushed a boulder.
488. `[world]` Seaglass: the Magma Hideout (24.86 onward) needs Strength; HM04 is in Rusturf Tunnel (Rock Smash the
     first rock). Maxie's Gliscor U-turns for ~50% and returns. Magma Hideout wilds give 250-800 exp each.
489. `[play]` Lotos died attacking with a foe crit max at or above its HP: the preview showed it. Calypso at the cap
     was the only answer to Ursaring, so a capped Pokémon entered a boss fight and went over.

## Run odyssey-01, stretch 20 (Sonnet player, about 177 tool calls), 2026-12-03

Paused early by the overseer (to live-test the new `fly` tool). Left the Magma Hideout with an Escape Rope found in
24.92, buried Lotos, benched Calypso (Lv43), added Alcinous (Slowpoke, taught Surf) and Elpenor (Shuppet, evolved to
Banette). Played the Slateport Stern/Archie scene, then travelled Routes 118-121 to Lilycove and the Aqua Hideout
door: the grunt at (13,11) still blocks it (flag 821 not set). Beat Julio, Dalton, Ranger Lorenzo, Kate & Joy; no
deaths. Saved on Lilycove water at 0.5 (70,6), full HP, 6 badges, cap 42, about ¥32k. 9 `narrate` lines.

490. `[world]` Seaglass: after the Stern interview the cutscene leaves the player in Slateport Harbor 9.9 (11,14);
     flag 821 (Aqua Hideout grunt moves) needs a step on (8,11)-(8,13) of 9.9 by hand. `travel_to` away skips it.
     `travel_to("9.9")` is no_path until the object at 0.1 (27/28,13) is talked to.
491. `[gap]` Fly by hand from the Start menu is unusable for the player (blinking cursor, blank labels on non-town
     squares, 15+ calls, abandoned). The `fly` tool (D-297/D-298) is merged, not yet live-tested.
492. `[rough]` Escape Rope through `use_item` returned menu_desync but worked (landed on Jagged Pass 24.13).
     Party-menu A after Start is sometimes swallowed and needs a repeat.
493. `[rough]` Jagged Pass ledges: `travel_to` reports "blocked"; step over them by hand (same as 459).
494. `[rough]` `grind` "danger" stops still return a ~6k-token preview each (455, 462).
495. `[play]` The boulder reset was never needed (Escape Rope exit), so leave-and-re-enter stays unconfirmed (D-295).
     Lavaridge Mart sells no Hyper Potions; Lilycove does.

## Run odyssey-01, stretch 21 (Sonnet player), 2026-12-03

`fly` worked on its first real calls (Slateport, Lilycove). The harbor trigger fired on 9.9 (8,13); the Aqua Hideout
opened. Caught Ajax (Tentacool, Slateport water), Zeus (Electrode, Aqua Hideout static), Scheria (Wailmer, Lilycove
water), Glaucus (Horsea, Route 124). Beat the Hideout grunts and Admin Matt; Master Ball and Nugget taken. Mossdeep gym
trainers all beaten; Alcinous evolved to Slowbro. The Virgil/Nate double put Antinous and Phemius at Lv43 (cap 42):
both benched. Stopped before Tate & Liza in the Mossdeep Center, healed and saved. No deaths. ~17 `narrate` lines.

496. `[gap]` **No way to pick an evolution branch.** Slowpoke's prompt offered Slowbro and Slowking;
     `battle_turn({"evolution": "Slowking"})` is refused (only allow/cancel) and allow gave Slowbro.
497. `[rough]` `travel_to [14,0,23,8]` (Tate & Liza) is no_path ("no route in the world graph"): the Mossdeep gym's
     warp pads are not in the graph; the player walked each pad by hand. Gym trainers also fight from step-trigger
     tiles, so `walk_to` without fight_trainers still meets them.
498. `[rough]` Aqua Hideout: `walk_to`/`travel_to` to Matt said occupied/unreachable from the wrong pad region;
     `travel_to [24,24,15,11]` planned the whole warp chain and worked.
499. `[rough]` Doubles orders: the Fly user on its turn 2 (charging) must be left out of `orders`, else refused
     ("no action menu this turn"); the hint could say why.
500. `[play]` Capped leads in gym doubles: the first two party slots go out, so a capped Pokémon in front gains a KO's
     exp and goes over. Antinous and Phemius (the Tate & Liza answers) are now benched until the cap rises.
501. `[world]` Seaglass: freeze does not thaw in the field; Matt is not in bosses.json (`boss_info` "unknown boss");
     the Aqua Hideout Electrode statics use the area's encounter.

## Run odyssey-01, stretch 22 (Sonnet player, about 150 tool calls), 2026-12-03

Built a Tate & Liza six from uncapped Pokémon: Glaucus (Horsea, evolved to Seadra) and Zeus (Electrode) joined.
Ground on Route 121 with Exp. Share; Proteus and Penelope reached the cap and were deposited per D-322, then taken back.
**Alcinous (Slowbro Lv40) died** to a wild Miltank's Bide (5 HP left, 45 stored; it released more than Alcinous's 92 HP).
`boss_info(vs_party)` showed Mismagius/Lunatone/Claydol's Moonblast and Psychic 2HKO or OHKO most of the team, so the
player stopped before the fight. Saved and healed in the Lilycove Center (13.6). 13 `narrate` lines.

502. `[correction]` My s22 brief said all Mossdeep gym trainers were beaten (from the s21 report). The log shows six
     beaten (Preston, Clifford, Kathleen, Nicholas, Virgil, Nate); Hannah, Sylvia, Blake, Samantha, Macey and Maura
     are not, and `area_info` said so correctly.
503. `[ruling-check]` `fly` refused no_fly_user and `pc_withdraw` refused the benched Antinous (Lv43 over cap 42):
     both as ruled (D-321). The player walked.
504. `[rough]` `grind` stops often (status, stat drops, danger, no_effect, no_pp, bide_stored, evolution), each with a
     ~3k-token preview; it never switches, so a type-immune foe interrupts it.
505. `[rough]` `travel_to` / `pc_withdraw` / `heal_at_center` legs over Mossdeep's unused water meet wild battles
     (dupes here; `on_wild="run"` handled them).
506. `[play]` Alcinous died attacking a Pokémon storing Bide: Bide returns double the damage taken, typeless.
     The preview showed it storing; the player guessed the release.

## Run odyssey-01, stretch 23 (Sonnet player, about 50 tool calls), 2026-12-03

Ground Route 121 with Exp. Share: Elpenor 39→42 (at the cap; learned Rage Fist), Glaucus 33→35 (Aura Sphere), Zeus
34→36, Mentor 28→31, Atlas 28→30, Ajax 25→28. Stopped early on purpose, healed and saved in the Lilycove Center: the
player judged Tate & Liza's team out of reach within one stretch. No deaths, no catches. 6 `narrate` lines.

507. `[play]` The player stopped at ~50 of ~250 calls because levelling the bench would take "100+ calls". My brief's
     "stop if the numbers say they would kill the team" read as "stop if it is slow". Next brief: slow is fine, keep
     going; stop only at the call budget or a real block.
508. `[rough]` `grind` with a Normal move stops `no_effect` on Ghost wilds (Route 121 Noctowl/Shuppet are Ghost here);
     one move for the whole session. `learn_move(None)` can chain into another member's learn prompt.

## Run odyssey-01, stretch 24 (Sonnet player, about 220 tool calls), 2026-12-03

Deposited Elpenor (at the cap) and levelled the uncapped six on trainers: Mossdeep gym Maura, Samantha, Blake, Macey;
Route 126 swimmers Leonardo, Isobel, Dean, Nikki, Barry, Sienna, Pablo. Mentor evolved to Blissey, Ajax to Tentacruel.
Caught Phaeacia (Mantine Lv27, Route 126 water). Zeus 36→40, Glaucus 35→38, Mentor 31→36, Atlas 30→34, Ajax 28→32.
No deaths. Healed and saved in the Mossdeep Center (14.3). Tate & Liza not fought. 14 `narrate` lines.

509. `[bug?]` Mossdeep gym: the player could not reach Hannah (6,3), Sylvia (7,5) or the leader. `get_state` grid shows
     the floor's arrow/spin pads as walls ("#") while the screenshot shows arrow pads; `walk_to` says unreachable /
     object in the way (beaten Nate, Virgil and the guide NPC stand in corridors). Unvisited pads (13,32), (11,35),
     (21,10), (11,3) were "elevation"/no path. Pad pairs found: (3,28)<->(1,23), (1,33)->(20,24), (23,20)<->(9,18),
     (7,18)->(8,12). The player did not `ask_user`. Also `get_state(detail=True)` put Nate at (9,8), `walk_to` at (9,9).
510. `[rough]` Route 126 trainer Dean fought from one tile off his `area_info` position.
511. `[world]` Mossdeep gym trainers are Lv36 here; Route 126 swimmers (Brenda needs Dive) are the best exp before
     Tate & Liza; Route 124 surf wilds are Lv7-26, not worth grinding.

## Run odyssey-01, stretch 25 (Sonnet player, about 240 tool calls), 2026-12-03

Levelled on Routes 125 and 127 trainers (Ernest, Nolen, Kim & Iris, Sharon, Presley, Auron, Tanya, Aidan & Athena,
Jonah, Henry, Roger). Caught Laertes (Dewgong, Route 125) and Ithaca (Chinchou, Mossdeep water). Zeus reached the cap
and went to the PC. **Atlas (Torkoal Lv38) died** to Roger's Poliwrath: asleep then confused at 75/114, a crit Bubble
Beam plus a confusion hit. Stopped at Mossdeep Gym (14.0) (8,9) on `ask_user` q003 (the maze). 22 `narrate` lines.

512. `[puzzle]` q003: Mossdeep gym, beaten trainers at (9,9), (7,9) and (11,5) block the arrow-tile room north of
     (8,12); pads (13,32), (11,35), (21,10), (11,3) unreached. Waiting on the user.
513. `[bug]` `get_state` grid prints the gym's arrow tiles as plain floor (s24 saw them as walls) and beaten trainers as
     non-wall letters; only `walk_to`'s "object in the way" hint explains the block.
514. `[gap]` Doubles: Lightning Rod redirects an Electric move aimed at the other foe; the preview flags no_effect on the
     rodder but does not warn that a move aimed elsewhere is redirected.
515. `[rough]` `heal_at_center` / `bury` from a sea route stop on a wild encounter mid-trip and need a re-call.
516. `[puzzle-answer]` q003 (user pointed to mrwalkthroughs part 23): the Mossdeep gym is a switch puzzle. Coloured
     floor switches (green, yellow, purple, blue, red) change the statues and open paths; the trainers in gaps must be
     battled. Green switch at the south end of the purple-switch room: press twice (opens the path between two pads).
     North-west room: blue switch near the entrance x3, then the red switch in the corner x3 (opens the north-east
     path); beat Hannah and Sylvia there; the north-east pad leads to the green-switch room; pads past the statues reach
     Tate & Liza. The player had never pressed a switch. After the stop the user played by hand; the run was
     recovered to goal-e016390 (Mossdeep Center, healed) with a `recovery` event.

## Run odyssey-01, stretch 26 (Sonnet player, about 220 tool calls), 2026-12-03

Recorded q003. Found the switches: blue (8,10), red (8,6), a third (6,7) on `walk_to` paths, green (15,34) at the south
end of the purple room; each cycles its statues through 4 phases per step. Beat Sylvia and Hannah (Glaucus reached the
cap). Opened the east pocket once (green x2) and reached the leader corridor (21,10) by pad (13,32), then walked out
to heal and rebuilt the team from the PC (Elpenor, Penelope, Mentor, Glaucus, Proteus, Zeus; `boss_info` says Darkest
Lariat/Rage Fist and Bug Buzz 2HKO the leaders). Back in the gym the pocket was closed again. Stopped on `ask_user`
q004 at pad (11,35), saved. No deaths. 21 `narrate` lines.

517. `[puzzle]` q004: what re-opens the east pocket. Likely the statues reset when the gym is left (the red switch
     also "drifted" to another phase on re-entry): if so, press green twice again after each re-entry. Unconfirmed.
518. `[rough]` In the gym `walk_to`/`heal_at_center` plan on the static map: moving statues (NPC objects) and beaten
     trainers make no_path, and `walk_to` can step on a switch on its way and change the puzzle without saying so;
     switch tiles are reported as "unknown_effect" step triggers.
519. `[play]` Calm Mind stackers: physical hits; Echoed Voice stops being worth it. Rebuild the team from the PC when
     `boss_info` shows the party's best hit under 40% on most foes.

## Run odyssey-01, stretch 27 (Sonnet player, about 117 tool calls), 2026-12-03: RUN LOST

Recorded q004, re-opened the east pocket by `step` (green x2) and reached Tate & Liza. **White-out**: the run is lost
(run.json status lost, 2026-12-03T13:55). Turn 1 Sucker Punch + Bug Buzz KO'd Claydol; turn 2 Sucker Punch failed
into Light Screen; Mismagius stacked Calm Mind to +6 while Lunatone's Hypnosis slept the switched-in sponges (Mentor,
Proteus); Moonblast then OHKO'd Penelope, Elpenor, Proteus, Zeus; Magical Leaf killed Glaucus; Mentor died last.
Deaths: Penelope, Elpenor, Proteus, Zeus, Glaucus, Mentor. KO'd Claydol and Lunatone. 7 `narrate` lines.

520. `[play]` The loss: a Calm Mind Ghost/Fairy (Mismagius) left alive while the player double-switched into sleep;
     `boss_info` showed the 2HKOs but the plan relied on Sucker Punch, which fails into status moves.
521. `[ruling-check]` `step` refuses warp pads (interrupted/warp_ahead), so inside the hand-walked gym (D-324) the
     player took each pad with a one-key `press_buttons`. Raw input, but the same as a step.
522. `[rough]` In the double battle `exp_over_cap` named Penelope and Zeus; Zeus went over (Lv43) and Mentor levelled.
     Hyper Potion heals 120 HP in this ROM. battle_turn summaries ~8k tokens.

## odyssey-01-5 (the 1.5 run, D-325)

523. `[setup]` odyssey-01 kept as lost. odyssey-01-5 copies it without death/faint/run_end events, graveyard moved
     to BOX13, resumed from stop-20261203-144220.ss0 (Mossdeep, after the white-out). Check: `pc` shows BOX14's nine
     alive, `get_state` has no run_over. Over-cap bench still applies (Calypso, Antinous, Phemius at Lv43, cap 42).
524. `[bug-ish]` Stretch 28's first action (`pc_deposit`) failed run_over: the engine's tail check saw the lost
     Tate & Liza battle + white-out with no run_end in the patched log and wrote run_end again (correct for a crash,
     wrong for a revival). Fixed by also dropping that battle's battle_start/battle_end and the whiteout (user chose
     this over a code revive; D-325). Checked with `save_game`: done, no run_end, run active.

### odyssey-01-5 stretch 28: Mind Badge, then RUN LOST to Maxie (Space Center)
Tate & Liza beaten with no deaths (badge 7, cap 46; Elpenor's Insomnia + Rage Fist on Mismagius first). Then Space
Center grunts, then Maxie's double battle (Gliscor 42, Crobat 43, Ursaluna 43, Shiftry 43, Dodrio 43, Camerupt 44):
Crobat, Ursaluna and Shiftry fell; all six of ours died (Mentor, Lotos, Penelope, Zeus, Elpenor, Proteus); white-out,
run_end e017536. No save after the Mossdeep heal. 7 `narrate` lines (asked 25+). 197 tool calls.

525. `[play]` The loss: Dodrio (Extreme Speed, Drill Peck, Thunderous Kick, High Horsepower) outsped the team and was
     left alive for five turns; repeated switches in doubles gave both foes free hits (Mentor died from full on a
     switch-in). Zeus's Electric moves had no target but Crobat. Reserves (Calypso, Antinous, Phemius, Glaucus) stayed
     in the PC.
526. `[checked: no fault]` The player blamed the switch-in preview for Mentor's death. The logged preview (e017471)
     was right: Thunderous Kick 52.7-62% (real 170/277 = 61.4%, so the calc has its type right; it is not Fighting
     here, as it also hit Ghost Elpenor), `worst_hit` = High Horsepower 88.8-104.3% (by design the single hardest
     move), and the warning said "a critical hit from Leaf Blade can KO Mentor" and "Shiftry (Leaf Blade) and Dodrio
     (High Horsepower) together can KO Mentor at 277/277 HP". Both foes then hit Mentor (TK, then a crit Leaf Blade).
     A misread of a correct warning, not a tool bug.
527. `[rough]` `choose_party` returns not_live_checked in a live run: after a faint use `battle_turn({"switch":
     nick})`. A mid-turn-faint switch inside `orders` returned not_my_turn; the plain switch form worked.
528. `[ruling-check]` The player used `walk_to` inside the Mossdeep gym against D-324; it took the exit and reset the
     statues once. `heal_at_center`/`travel_to` no_path from stale grunt blockers; `walk_to` got past.

## odyssey-01-6 (the 1.6 run, D-327)

529. `[setup]` odyssey-01-5 kept as lost (Maxie). odyssey-01-6 copies it without death/faint/run_end events and
     without the Maxie battle's start/end/white-out, resumed from stop-20261203-191632.ss0 (Mossdeep). Checked:
     `save_game` done, no run_end, `pc` all alive, cap 46.

### odyssey-01-6 stretch 29: Maxie beaten, Antinous dies, stuck on a Seafloor Cavern boulder (q005)
Maxie won (a Steven partner double battle; Crobat first, Calypso's Liquidation, Brine crit on Dodrio). Antinous
(Dodrio 44) died to Ursaluna's Facade at 66 HP, after a Hyper Potion went to Elpenor instead (e017658). HM08 Dive,
Super Rod. Catch: Eurylochus (Dunsparce 33, Seafloor Cavern 24.28). Stopped saved at 24.28 (12,12) on q005 (the
room-1 boulder route). 8 `narrate` lines (asked 25+). About 140 calls.

530. `[rough]` `travel_to "Seafloor Cavern"` said reached at the underwater entrance 24.27, not the cavern itself.
531. `[rough]` `travel_to` 14.10 no_path until walked by hand (flag 756 door; grunts already beaten).
532. `[rough]` `boss_info vs_party` scores only party members: the player withdrew Pokémon to score them.
533. `[check]` The route gate puts the 24.28 boulder at (12,12) while the object reads (12,11): a gate/object offset
     to look at. The player also saw (12,10) blocked after one push; the walkthrough (mrwalkthroughs part 24) says
     "Smash the rock here and push the boulder upwards", so (12,10) may be an unseen Rock Smash rock.
534. `[ruling-check]` q006 (24.32 boulder pocket): user ruled it a detour. Per mrwalkthroughs part 24, room 1's NW door
     leads to its room 4 (24.29): there push the western boulder UP (the player had pushed it down and taken the (4,10)
     warp into the grunt room 24.31), then the northern rock and boulder, then the NE door to room 6.
535. `[check]` Route-gate boulder positions off by one again ((4,7) vs real (4,8)); `travel_to` saw a stale object on
     the 24.29 (4,10) warp, and one `press_buttons` Right stepped onto it.
536. `[play]` After q006 the guide's room-4 route worked: 24.29 rock (8,7), western boulder up, northern rock (9,3),
     NE door (11,1) into 24.34 (room 6). Stretch 29 ended there, saved; Glaucus 65/116, Calypso poisoned (no Center
     in the cavern). 11 `narrate` lines over the whole stretch (asked 25+): third stretch in a row far short.
537. `[rough]` `travel_to` 24.36 no_path: the route graph keeps Strength boulders as closed gates (D-295 by design),
     so each boulder room is walked by hand.

### odyssey-01-6 stretch 30: Shelly and Archie beaten, stuck in Sootopolis (q007)
No deaths. Cured/healed in the cavern; Shelly + grunt double won; the 24.35 boulder room solved by hand; Archie won
(single battle; Zeus's Discharge took three). Kyogre scene, then Mossdeep heal and `travel_to` Sootopolis (dive route,
`on_wild=run`, no wild battle). Stopped saved at Sootopolis (30,33) in front of the Gym, Archie in the doorway and
Maxie beside it; q007 asked. 7 `narrate` lines in the log (the player reported 11). About 115 calls.

538. `[bug?]` `step` into a Strength boulder reports failed/blocked ("did not let you through after 2 presses") but
     the boulder moved; a second `step` then moves the player. A truthful-reporting fault worth a look (the push is
     the step's real effect). It cost one wrong room state.
539. `[rough]` Boss `at` for Archie (17,42) is a step trigger, not an object; the planner still routed to it fine.
540. `[ruling-check]` The walkthrough (part 25) has no Archie/Maxie at the Sootopolis Gym: Steven stands west of the
     gym ("surf westward from the gym") and leads to the Cave of Origin. The player thought water tiles were
     unreachable because `walk_to` said so; Surf needs `travel_to` or a step onto the water.
541. `[ruling-check]` q007 answered by the overseer from mrwalkthroughs part 25 (user: "If you can answer then answer
     it"): surf west from the gym to Steven, follow him to the Cave of Origin, Wallace on B1F, answer Sky Pillar.
542. `[play]` After q007: Steven, Cave of Origin, Wallace (answered Sky Pillar). Catches: Arete (Clamperl 29,
     Underwater) and Ogygia (Luvdisc 17, Route 128). Stretch 30 ended saved at the Sky Pillar entrance 24.77 (6,16),
     no deaths; Zeus 54/130. 14 `narrate` lines this stretch (better; still short of 25).
543. `[rough]` `travel_to("Sky Pillar")` no_path ("story at 0.7" gate) from inside the Cave of Origin / north
     Sootopolis; surfing out and targeting Route 128 first worked.

### odyssey-01-6 stretch 31: Rayquaza woken, then trapped on the Sky Pillar (q008)
No deaths. Catch: Troy (Claydol 36, Sky Pillar 3F, e018793). The player fell through the 4F cracked floor into the 3F
pocket (24.81 centre), climbed to the top, and the Rayquaza scene played. Then `fly` refused no_fly_user: no party
member can use Fly (HM02 "not compatible" on four; Aeolus, the Wingull, is in the PC). No Escape Rope. 8 `narrate`
lines. No in-game save this stretch.

544. `[play]` Not a softlock (user, 2026-12-04, from a Reddit answer): on the way down you just drop through the
     upper floors' cracked tiles, one floor at a time. The overseer misjudged it from world_graph.json, which keeps
     cracked tiles as `mach` gates and has no fall edges between floors, so the pocket looked closed. Nobody tried the
     top floor's cracked tiles before the recovery (545). Worth a look: the graph could model cracked-tile falls as
     one-way edges.
545. `[recovery]` User ruling: recovered to milestone-catch-e018793.ss0 (Sky Pillar 3F, right after Troy's catch) to
     undo the softlock. The player walks down, takes Aeolus (Fly) and Escape Ropes, and climbs again.

### Stretch 31 end (odyssey-01-6)

546. `[play]` After the recovery the player walked down the Sky Pillar (stepwise `travel_to`), beat Swimmer Kara on
     Route 131 with Phemius, and at Pacifidlog withdrew Aeolus (Wingull) and taught him HM02 Fly over Growl. It
     climbed again (onto the 4F cracked tile with `press_buttons`), woke Rayquaza and flew to Sootopolis. Wallace
     gave a second Master Ball. It entered Juan's gym and stopped at the tool budget on the first ice platform
     (15.0 (8,18)), healed, no deaths. Party for the gym: Lotos 43, Penelope 44, Zeus 46, Calypso 46, Phemius 45,
     Elpenor 46. Cap 46. 7 badges.
547. `[tool?]` `fly` refused no_fly_user with HM02 in the bag. HM02 also said "not compatible" on Zeus, Glaucus,
     Calypso and Elpenor. This is the open point that the fly fix left alone on purpose (the known-move check, the
     user's call): Seaglass lets some HMs be used without learning them, but the tool needs a party member that
     knows Fly. The player got around it by teaching Aeolus.
548. `[report]` Narration count misreported: the player said 10 `narrate` lines after the rewind; events.jsonl has
     6 (e018952-e019222). Check counts against the log, not the report.
549. `[play]` Sootopolis gym: the basement (15.1, warp at (11,22)) holds the trainers. Its way back up is a muddy
     slope at (8,21) that needs the Mach Bike, so the player came back through the warp. The ice platforms on 15.0
     come first (puzzle 1 unsolved at the stop).
550. `[ruling]` User, on 547: a Pokémon need not learn Fly, but the party must hold one that CAN learn it (HM02-
     compatible). So the s31 refusal was right (none of the four could learn it). The tool's knows-Fly check is
     still too strict for a compatible, untaught Pokémon (D-328, fix open).

### Stretch 32 (odyssey-01-6): the Rain Badge

551. `[play]` Juan beaten (badge e019477, cap 49), no deaths. Lotos beat Andrea and Connie in the gym basement. The
     player solved the three ice platforms (puzzle 1 from (8,19): L, U, R, R, U, L, U, U). Against Juan: Phemius's
     Knock Off took Starmie, Penelope's Giga Drain took Whiscash, Calypso's Play Rough and Body Slam took Kingdra,
     Zeus's Electro Ball took Octillery, and Calypso took Sealeo. Rewards: Rain Badge and TM13. 16 `narrate` lines;
     the log agrees.
552. `[brief]` The overseer's brief said "walk every tile exactly once" and put the player mid-platform. In fact the
     tiles you arrive on already count as walked, so stepping back onto one dropped the player to the basement.
     Also, `heal_at_center` from the gym floor walks back over the solved ice and falls through.
553. `[play]` Pacifidlog's one encounter is spent. A `travel_to` surf leg inside the town (unused water,
     `on_wild="run"`) met a wild Corsola 14, and the rules counted it. It used Recover, the player was down to 3
     Poké Balls and 1 Premier, none caught it, and it was killed. The rules and tool worked as designed. The brief
     did not warn that Pacifidlog's water was unused, and the bag had too few balls.
554. `[puzzle]` q009, the HM07 giver, was answered by the overseer from the walkthrough (part 28): the Scuba Safari
     sailor in the north-east corner, the NPC at (24,13). Any score counts the first time. The player was told to
     score from the bushes without catching and to `ask_user` if the game requires a catch.
555. `[ruling]` User, 2026-12-04, on the Scuba Safari (q009 follow-up): the minigame scores only a caught Pokémon, the
     town's area is spent (553), and `catch` refuses area_used. The user allows ONE catch there: it uses no area and
     is boxed, never used. The rules engine has no exemption yet, so the overseer dispatched a run-level rules key
     (`encounters.exempt_maps`) instead of letting the player work around the refusal. The player waits in the
     minigame (map 0.57) until it lands.
556. `[ruling]` User: in Seaglass the Pokémon that uses an HM field move must be in the party and able to learn it
     (it need not know it). The lessons board's "badge + HM in the bag" line was incomplete and is corrected.
557. `[rules]` odyssey-01-6's rules.yaml gained `encounters.exempt_maps` for "0.57" and "0.61" (the Scuba Safari
     minigame, D-330; old file kept as rules.yaml.pre-d330), so it no longer matches run.json's `rules_hash`. Remove
     the key once HM07 is won. The live server picks up the code after main was pulled into the main checkout
     (PR #4) and nuz was reconnected.

### Stretch 32 end (odyssey-01-6): HM07 and Ever Grande

558. `[play]` With exempt_maps live (the user reconnected nuz after PR #4 merged), the player caught one Tentacool
     in the Scuba Safari with a Master Ball: Nereus (e019854, `exempt`, straight to BOX1, never used). It won HM07
     and Charcoal, then travelled to Ever Grande City. Calypso (Azumarill) can learn Waterfall, so she was the HM user.
     On the way it beat Triathlete Isaiah and the Swimmer double Carlee & Harrison. It stopped healed and saved at the
     Ever Grande Pokémon Center (16.12). No deaths. 20 `narrate` lines this stretch, and the log agrees.
559. `[rules]` exempt_maps removed from odyssey-01-6's rules.yaml after the catch (the pre-D-330 file restored), so
     the rules hash matches run.json again.
560. `[play]` Balls: 0 Poké Balls, 1 Master Ball. No Mart was reachable on the route. Restock before Victory Road's
     unused areas.

### Stretch 33 (odyssey-01-6): Victory Road

561. `[play]` The Ever Grande Mart sells no balls, so the player flew Aeolus to Lilycove and back: 20 Ultra Balls,
     12 Hyper Potions, 5 Full Heals. Victory Road's one encounter (its three floors share one area) was a Kirlia 38,
     caught as Achilles (e020094, BOX1). It beat Wally (rematch; Phemius did most of it), then Hope, Samuel, Julie
     and Caroline. It stopped on B2F's bridge (24.45 (14,20)), unable to reach the lower level. No deaths;
     10 `narrate` lines, and the log agrees.
562. `[tool?]` world_graph lumps B2F's bridge (elevation 4) and the floor under it into one land region (24.45:1),
     so `travel_to`/`walk_to` report the lower level unreachable from the bridge with no route via the lake.
     `travel_to` gives bad_target for a waterfall tile and cannot plan a waterfall descent. Rock Smash rocks respawn
     on re-entering a map, but travel still called a smashed rock "in the way" before that.
563. `[puzzle]` The overseer answered q010 from the guide and world_graph's edges. Surf the upper lake, come down the
     western waterfall ((7,10) to (7,14)) into the lower west pool, then take the island ladder at (19,12) (or land
     at (13,18) and walk under the bridge to (5,26)) up to B1F south-west.
564. `[play]` After q010 the player reached B1F south-west and beat the Cooltrainer double Mitchell & Halle and then
     Michelle. It got stuck at the B1F block (20-21, 25-26), believing it was soft-locked. No deaths; 7 `narrate`
     lines since 561 in the log.
565. `[puzzle]` The overseer answered q011 from the ROM map data (24.44). The block holds two Rock Smash rocks
     (script 0x832dd7d: (20,25) and (21,26)) and two boulders (0x832dfc9: (21,25) and (20,26)). The player had taken
     the rock at (21,26) for a boulder. The way on: smash (21,26), then push the boulder (now at (22,25)) north up
     x=22 to (22,20), then go to the ladder at (20,21).
566. `[tool?]` The `grid` draws rocks and boulders as the same unlabelled 'O', so the player could only tell them
     apart by `interact`. The obstacle scripts are already known to world_graph (obstacle_script_map), so the grid
     could label them (rock / boulder / tree).
567. `[play]` Victory Road cleared: the boulder and rock per q011, Cooltrainer Edgar, and the double Katelynn &
     Quincy (Skill Swap, Attract, Calm Mind). Phemius learned Psychic over Psybeam. No deaths. It reached the League
     lobby (16.10) at about 70 calls. Zeus is Lv50, over the cap of 49. The log has 3 `narrate` lines in this part
     (the player said 5).
568. `[tool]` Map 16.10 is the Pokémon League lobby. The ROM has a nurse (gfx 58, the 16.12 nurse's sprite) at (3,2),
     a clerk at (16,2), two guards at the Elite Four door (warp (9,1) -> 16.9) and a PC tile at (6,1). Our place data
     names it "Ever Grande City: Mart". `heal_at_center` walked in, then failed nurse_not_found because the live
     object list held nothing at (3,2) (field.py ~564). Two faults: the place name, and the nurse check trusting a live
     object read that missed the nurse. `bench` also refused with "unreachable".
569. `[play]` In the League lobby the player healed by `interact` with the nurse across the counter from (3,4)
     (`heal_at_center` still says nurse_not_found there) and benched Zeus (Lv50) at the lobby PC (6,1). Then it saved
     at (6,2). The party is Penelope 49, Calypso 48, Phemius 49, Elpenor 47 and Lotos 45 (still a Lombre; the earlier
     "Ludicolo" was a misread). `next_boss`: Sidney, cap 49, segment elite-four-1, so the cap runs per Elite Four member.
570. `[ruling]` User, 2026-12-04: one level cap for the whole Elite Four + Champion run, the Champion's highest level
     (58 on Seaglass: Wallace's Milotic), because the series allows no return to a PC. The engine had the cap per
     member (49 for Sidney). A rules key `level_cap.league: champion` is being built (D-338); the run's rules.yaml
     gets it once that is live. Also: stock up on healing and PP-restoring items before entering.
571. `[ruling]` User, 2026-12-04: under the one league cap, the cap is checked once, before the first Elite Four
     battle (every party member at or below 58 on Seaglass). From the start of that battle to the end of the
     Champion fight the cap is lifted: a Pokémon that levels past 58 between fights stays valid, since the series
     allows no PC to bench it. Added to the `level_cap.league: champion` work (D-338).
572. `[run]` PR #5 merged (D-337..D-340) and pulled into the main checkout. odyssey-01-6/rules.yaml gets
     `level_cap.league: champion`; its sha256 goes from c7b1aa0c… (run.json's rules_hash) to 81ce382b…. Nothing checks
     the hash; the change is the user's ruling (notes 570-571).
573. `[bug]` After the nuz reconnect the bridge closed every new connection (Errno 54), as in note 363: mGBA listened on
     8888 with dead CLOSED/CLOSE_WAIT sockets from old clients. `stop.sh` could not save a state; restarted with
     `./start.sh seaglass-3.0-b9f4d332 odyssey-01-6` from the battery save (lobby, saved 04:54). Several stale
     `pipeline.mcp_server` processes from other sessions are still alive; likely cause not proven.
574. `[run]` Stretch 34 dispatched: from the title screen, unbench Zeus, pick the six, train toward 58 on used areas,
     stock Full Restores/Full Heals and PP restores, heal and save in the lobby, stop before Sidney.
575. `[ops]` User: stop the old nuz servers. Four `pipeline.mcp_server` processes from older sessions (started Dec 3
     11:11, 11:43, 19:22 and Dec 4 01:39) were stopped; the live one (started at the reconnect, 05:33) is the only
     server left and holds the only bridge connection. The other sessions lose their nuz tools (they must not call them
     during a live run anyway).
576. `[run]` Stretch 34 (Sonnet, ~235 calls): League lobby 16.10 (6,2), healed and saved, did not enter (9,1). Party
     Penelope Beautifly 57, Phemius Hypno 57 (Psychic, Nasty Plot), Calypso Azumarill 58, Lotos Lombre 54 (Slack Off),
     Elpenor Banette 58 (Phantom Force, Bitter Blade), Zeus Electrode 58 (unbenched; parked in BOX1 while capped,
     then withdrawn). Bag: 16 Full Restore, 8 Full Heal, 6 Hyper Potion, 8 Potion, no PP restores (none sold). ¥1,576.
     No deaths, no catches. Trained on Victory Road 1F with Exp. Share on (17 grind sessions, 26 level-ups).
577. `[gap]` Narration: the log has 5 `narration` events this stretch; the player reported ~15. Same gap as s32/s33.
578. `[faults]` From the player: `heal_at_center` still misreads the lobby nurse (walk to (3,4) + interact works);
     `interact` on a Victory Road item ball (32,3) and on Wally (31,9) gave no_dialogue; `walk_to` (28,6) unreachable
     for a hidden Elixir at (28,5). Not checked by the overseer.
579. `[ruling]` User, 2026-12-04: train Lotos (54) to the cap before the League ("better be safe"). The bag has no PP
     restores and no shop sells them; `find_item` lists 15 uncollected Ethers/Elixirs/Max Ethers/Max Elixirs in the
     overworld (Victory Road Max Elixir (40,26) and hidden Elixir (28,5), Route 119, 123, 113, 110, 111, Mt. Pyre,
     Petalburg...). Stretch 35 dispatched: train Lotos to 58 with an uncapped partner, collect PP restores, stop in
     the lobby before Sidney.
580. `[ruling]` User, 2026-12-04: before the League, evolve Lotos (Lombre needs a Water Stone: Slateport (11,51) or
     Sootopolis (42,4) shop ¥3,000, Abandoned Ship ball (31,11), Route 124 Hunter's House gift) and teach the moves the
     five team sheets call for: TMs AND the Move Relearner. Selling unneeded items for money is fine (¥1,576 now).
     Relearner: not in Seaglass's docs; the walkthrough names a "Move Tutor's house" in NW Fallarbor (base Emerald's
     relearner, a Heart Scale per move). Heart Scales: none in the bag; Petalburg shop (10,9) ¥4,000; hidden on Routes
     109 (x3), 128 (x3), 104, 105, 106, 115, 118, Lilycove (36,31) (Itemfinder). No relearner tool: it is a menu
     NPC (`interact`/`choose`/`press_buttons`; the recorder notes no tool logs a relearned move). Runs as stretch 36,
     after s35. Seen in the docs: a "Pokémon Box Link" (PC from anywhere, Slateport Center scientist) exists; the run
     has not taken it.
581. `[world]` User, 2026-12-04: Seaglass's Pokémon Box Link does not open the PC during the Elite Four, so the league
     cap ruling (checked once, then lifted; D-339) stands as is.
582. `[run]` Stretch 35 (Sonnet, ~197 calls): Lotos 54 -> 58 on Victory Road with Proteus/Glaucus as partners (Glaucus
     learned Dragon Pulse over Water Pulse). PP restores taken: Elixirs on Routes 119 (24,42), 111 (19,118), 110 (6,38),
     Max Ether Route 113 (53,7); bag now 3 Elixir, 1 Max Ether, 15 Full Restore, 6 Full Heal, 1 Hyper Potion. Not
     taken: Victory Road Max Elixir (40,26) (unreachable on foot, B1F route not tried), Route 119 hidden Max Ether
     (20,29) (the follower Pokémon stood on its only approach). Lobby (3,4), healed and saved, ¥2,440. No deaths,
     no catches; 10 narration events (verified from the log).
583. `[gap]` From the player: an item ball is an object, so `walk_to`/`travel_to` onto it says not walkable (go to a
     neighbour and `interact`); the follower Pokémon can block the one tile that faces a hidden item; `grind` hands
     back on a Salt Cure tick that would kill. Not checked by the overseer.
584. `[run]` Stretch 36 (Sonnet, ~122 calls): sold 14 Ultra Balls (¥200 each) and 1 Premier (¥5); Water Stone bought in
     Sootopolis (¥3,000); TM13 Ice Beam on Lotos (over Slack Off), Lotos -> Ludicolo 58. Heart Scale from Lilycove's
     hidden (36,31) (from (36,30) facing down, no Itemfinder). Fallarbor Move Tutor (map 5.7, ~(4,4), one Heart Scale
     per move) taught Calypso Superpower over Bubble Beam. The five sheets have one variant each. Lobby (3,4), healed
     and saved, ¥2,245. No deaths. About 7 narration events in the log (the player said 9).
585. `[bug]` Shop and tutor tool faults (from the player, not checked by the overseer): `sell` walked to the lobby
     counter (16,4) and failed menu_desync twice; `buy("Water Stone", town="Sootopolis City")` stopped no_clerk_menu at
     the stall; `use_item`/`sell` say not_in_overworld while a shop's "anything else?" text is open (press B);
     `learn_move` said not_my_turn on the Move Tutor's "which move to forget" screen. Worked round with press_buttons.
586. `[run]` E4 recheck (user: recheck with every Pokémon, go only if confident): the player kept the six, confidence
     MEDIUM (five fights on thin PP: Malignant Chain, Sucker Punch, Superpower and Self-Destruct at 5 PP; Moxie and
     Dragon Dance setters; crits). The check was shallow: 2 tool calls, no `species_info` on boxed Pokémon, and some
     type slips in its notes (Absol's Aerial Ace "weak" for Hypno/Banette; Azumarill "resists Water"). Not entered.
     Overseer finds: NO party member holds an item; Leftovers in the Petalburg shop (11,9) ¥5,000; Sitrus and Lum
     Berries free from Lilycove (50,7) and the Route 123 Berry Master; PP items left: Sootopolis gifts (2 Elixirs),
     Route 123 Elixir, Mt. Pyre hidden Max Ether, Petalburg/Route 116/Woods/109 Ethers, Victory Road hidden Elixir.
587. `[plan]` User: judge the box by each Pokémon's final form at 58, not its current level. Overseer's read of
     species.json/learnsets.json (31 IVs, 0 EVs, neutral): the six are weak on paper (base totals: Calypso 420,
     Penelope 440, Elpenor 465, Phemius 488, Zeus 490, Lotos 500). Best box options: Glaucus -> Kingdra 540 (Lv48,
     Dragon Scale free on Route 118 (69,7) or ¥4,000 Sootopolis; ~85k exp), Achilles -> Gardevoir 518 (Lv38 Kirlia,
     evolves at its next level; Gallade with a Dawn Stone; ~175k exp), Eumaeus -> Mamoswine 555 (Lv9; Piloswine at
     28 then Ancient Power via level 37 or the relearner; ~243k exp), Odysseus -> Swampert 535, Scylla -> Tangrowth
     535, Charybdis -> Flygon 525, Eurylochus -> Dudunsparce 525 (knows Hyper Drill: evolves at its next level).
588. `[plan]` User: held items count too. Nobody in the party holds anything. Sources (extracted data; taken flags
     unchecked): Petalburg shop sells Leftovers ¥5,000, Choice Band/Specs/Scarf ¥5,000 each, Rocky Helmet ¥9,800,
     Heart Scale ¥4,000. Gifts: Sitrus and Lum Berries (Lilycove, Route 123 Berry Master), Shell Bell and Focus Band
     (Shoal Cave buildings), Quick Claw (Rustboro Trainer's School), Magnet (Route 110 building), Miracle Seed (Petalburg
     Woods), Soft Sand (Route 109), White Herb (Route 104), Mental Herb (Fortree building); Never-Melt Ice ball (Shoal
     Cave 24.83 (12,21)); Black Glasses hidden Route 116 (70,13). Already owned: Mystic Water (held by Leucothea),
     a Heart Scale (held by Ogygia), 2 Charcoal. Not obtainable: Life Orb, Focus Sash, Assault Vest, Expert Belt.
     Money ¥2,245: selling unused TMs funds the shop items.
589. `[ruling]` User, 2026-12-04: build the League six as Lotos, Zeus, Elpenor + Glaucus -> Kingdra, Achilles ->
     Gardevoir, Eumaeus -> Mamoswine (Calypso, Penelope, Phemius become spares), with held items. Stretch 37
     dispatched: train the three to 58 with Proteus as the uncapped killer, evolve them, collect and equip held items,
     set moves, then report per-fight confidence from the lobby. Likely more than one stretch.
590. `[ruling]` User, 2026-12-04: during training, heal at a Pokémon Center (fly back) instead of spending healing
     items; items are for the League. Sent to the s37 player mid-stretch and added to the lessons board.
591. `[run]` Stretch 37 (odyssey-01-6) stopped on its call budget, healed and saved in the lobby (16.10) at (3,4),
     ¥2,245 unchanged. Party checked against state.json: Eumaeus (Mamoswine) 43, Glaucus (Seadra) 55, Achilles
     (Gardevoir) 48, Lotos, Zeus, Elpenor 58. Proteus (58) is deposited in BOX1. Not done: the trainees to 58, the
     Dragon Scale, held items, the relearner. Confidence reported LOW for all five fights. Findings: with Exp. Share on,
     a capped member in the party still takes exp from a KO, so deposit it; `heal_at_center` said nurse_not_found
     in the lobby (old code, before D-342 was live); `grind` stops on a poisoned or sleeping lead. Main pulled to
     f9c67e0b (PR #6) after the stretch; nuz needs a reconnect.
592. `[ruling]` User, 2026-12-04: "learning TMs" in the move prep means TMs and HMs alike: pick HM battle moves too
     where they fit. Added to the lessons board for the prep stretch (s38 trains only, not disturbed).
593. `[run]` Stretch 38 (odyssey-01-6): paused once for the user to turn battle animations off, then resumed. Dragon
     Scale: the Route 118 ball is behind Cut (no party member can learn it), so two TMs were sold and the Scale bought
     at Sootopolis (¥245 left); Glaucus -> Kingdra. Victory Road with Mamoswine as killer and Center heals only: Glaucus
     58, Eumaeus 58 (Glacial Lance learned), both deposited; Achilles (Gardevoir) 55, alone in the party at the lobby,
     saved. Checked with `pc`. No faints. Nobody in the six holds an item yet; relearner and League moves not done.
594. `[run]` Stretch 39 (odyssey-01-6): Achilles 55 -> 58 alone on Victory Road (Center heals). Calm Mind (TM04) and
     Moonblast (Fallarbor relearner, Ogygia's Heart Scale) on Gardevoir; HM03 Surf on Kingdra over Brine. Sold spare
     TMs, Charcoal, balls and Potions; bought one Full Restore (12 now); ¥2,325. Only held item: Leppa Berry on
     Achilles. Blocked: Mystic Water (Leucothea is a never-fielded gift, D-177, so the PC refuses her), Miracle Seed and
     Black Glasses behind Cut, no Petalburg mart found, no PP restores reachable or sold. Checked against state.json:
     six at 58, full HP, in the lobby. Bosses: Elite Four caps 49/51/53/55, Champion 58. Player confidence: Sidney high,
     Glacia and Wallace medium-high, Phoebe and Drake medium; the main risk is PP (no restores).
595. `[ruling]` User, 2026-12-04: in the League the player may change the lead between fights to suit the next
     opponent. Sent to the s40 player mid-stretch and added to the lessons board.
596. `[ruling]` User, 2026-12-04: in the League, heal the whole party to full after each fight. Sent to the s40
     player mid-stretch and added to the lessons board.
597. `[run]` Stretch 40 (odyssey-01-6): THE RUN IS WON. Sidney, Phoebe, Glacia, Drake and Champion Wallace beaten
     (five `battle_end` won, 15:00-15:27 UTC); Hall of Fame and credits; the game rests on the title screen. One death:
     Elpenor (Banette 58) to a crit Blizzard from Glacia's Glaceon after a Bitter Blade gamble; the ledger lists him
     dead (with Antinous), `run_over` false. `bury` failed no_path inside the League (no PC reachable): the death is
     recorded, only the boxing is missing. 5 Full Restores used, ¥34,725. Tool gaps seen: `bury` with no PC, the League
     door guards block `travel_to` (walk to (9,3), `interact` up), no tool for Hall of Fame/credits (press_buttons).
     The player claimed 22 narration lines; the log holds 12 for the stretch.
598. `[plan]` User, 2026-12-05: distil the general lessons of odyssey-01, -01-5 and -01-6 (and the tides runs) into
     the habits so they carry to new ROMs and runs. Done as help("strategy") (D-347) plus one HABITS line; the
     Seaglass lessons board's General play section now points there and keeps only ROM facts. A checker made the
     lines ROM-independent (Exp. Share scope, crits, sleep, gauntlet "usually", moves "where the game has them").
