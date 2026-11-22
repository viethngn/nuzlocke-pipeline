# Audit 1: walking and travel

**Area:** walking, travel, world graph.

- Read fully: `pipeline/exec/navigator.py`, `pipeline/exec/executor.py`, `pipeline/exec/travel.py`, `pipeline/exec/field.py`,
  `pipeline/world/graph.py`, `pipeline/world/world.py`, `pipeline/world/mapdata.py`, `pipeline/world/behaviors.py`,
  `pipeline/rom/extract/world_graph.py`, `docs/live-run-notes.md` (all), the D-028, D-040, D-117, D-119, D-146 entries.
- Skimmed: `pipeline/exec/dialogue.py` (`interact`, `choose`), `pipeline/exec/pc.py` (`_reach_pc`), `pipeline/state/reader.py`
  (`decode_objects`), `pipeline/mcp_server.py` (`get_state`), `pipeline/rom/extract/scan.py` (coord events),
  `pipeline/world/reach.py` (head), `tests/test_executor.py` (warp tests), the Seaglass profile symbols.
- Not read: `pipeline/world/place_names.py`, `pipeline/world/rom_image.py`, `pipeline/rom/extract/maps.py`, `places.py`.

The 47 items in my area come down to about eight causes. The four worst (findings 1 to 4) each fit in under 50 lines
and together explain every "warp loop" and "reached but no progress" item.

---

## Findings

### 1. [must] After any press that leaves the player on an arrow-warp tile, the walk presses the arrow (`pipeline/exec/executor.py:557-566`)
- **What this is:** `after_press` runs after every walking press. If the player stands on a warp tile, it waits for the map
  to change. If the tile is an arrow warp (a building's doormat is `MB_SOUTH_ARROW_WARP`), it then **presses the arrow
  direction**.
- **Problem:** this also fires when the press did not move the player. A walk that starts on a doormat often starts with
  a turn: the first tap facing a new way only turns (D-040, item 224). The player is still on the doormat, so the code
  presses Down and the player walks out of the building. Then `goal_is_warp` or `map_changed` hides what happened.
  Concrete case: `bury` / `pc_deposit` / `buy` called on the Center's entry tile (7,8). The PC is up and to the side, so
  the first press is Left or Right. It only turns, so the code presses Down and the player leaves through the door
  (items 122, 182, 274, 285, 299: "map_changed, 0 steps"). In a building, `travel_to` from the arrival doormat loops the
  same way: out, back in, out (158, 266).
- **Root cause:** the arrow press is meant for "walked onto the goal arrow warp" (`arrived()` already does that at
  `executor.py:587-599`), but here it runs for any tile, including the start tile and tiles in the middle of the path.
- **Fix:** delete the arrow press in `after_press` (lines 560-566). Keep it only in `arrived()`, where the goal is the
  arrow warp. Rule: the walk presses an arrow-warp direction only when the caller's goal is that warp.
- **Items covered:** 122, 141, 158, 182, 266, 274, 285, 299; probably 127, 211, 236 too (see finding 2).
- **Size:** S (about 10 lines, plus one test: start on a doormat, first step sideways, no Down pressed).
- **Needs a test run?** No. The code path is plain. One live check after: `pc_deposit` from (7,8).

### 2. [must] The planner walks across warp tiles that are not the goal, and steps off arrow tiles in the arrow direction (`pipeline/exec/navigator.py:137-158`, `:200-215`)
- **What this is:** `plan_path` treats a warp tile with no collision bit as plain floor. `warp_tiles` is used only so a
  warp can be the goal (`goal_special`).
- **Problem:** in a cave, a door, ladder or hole is floor to the planner. A path that runs past it may step on it, and the
  game warps (`TryStartWarpEventScript`). Meteor Falls: `walk_to` from the arrival tile (27,17) stepped onto the door
  (27,18) and left for Route 114 (248, 211). The planner also lets a path leave an arrow tile in the arrow direction,
  which fires `TryArrowWarp` (227: one Down off Fiery Path's arrival warp went straight back out). The live test
  `test_non_goal_warp_tile_interrupts` (`tests/test_executor.py:590`) even pins "cross a non-goal warp, get map_changed".
- **Root cause:** no rule in `plan_path` for warp tiles that are not the goal. D-040 notes that Seaglass stairs with
  behaviour 0x00 still warp, so the behaviour alone cannot tell which warps fire.
- **Fix:** in `plan_path`, a tile in `warp_tiles` that is not the goal costs `WALL_COST` (crossed only when nothing else
  is left), and the edge (arrow tile with a warp, its arrow direction) is skipped unless that tile is the goal.
  Rule: never step on a warp event the caller did not ask for; a warp that would not fire only costs a short detour.
  Update the pinned test so the path goes around.
- **Items covered:** 127, 141, 211, 227, 236, 248, 266, and the hole falls in 238/240.
- **Size:** S (about 15 lines).
- **Needs a test run?** To confirm 127 exactly: read the behaviour of Granite Cave 1F (5,10) and the player's facing on
  arrival. Both findings 1 and 2 cover it either way.

### 3. [must] "Reached" on any map change near a door goal, and `travel_to` only detects a repeat of the leg just before (`pipeline/exec/executor.py:576-582`, `pipeline/exec/travel.py:470-472`)
- **What this is:** when the map changes, `after_press` returns `done/reached` if the goal is a warp, or a door within 2
  steps (`remaining <= 2`). It never checks that the new map is the one the goal warp leads to.
- **Problem:** with findings 1 and 2 the wrong warp fires, and the walk still says `done/reached`. `travel_to` re-plans
  from the new map, plans back through the same door, and does it again. Its stuck check compares only with the
  previous leg, so an A, B, A, B loop is never caught. Result: 50 legs, each "done/reached" (158, 211, 248), or
  "reached / map_changed" between Fallarbor and Route 113 (209, 249).
- **Root cause:** the destination is not checked, and the loop check has no memory.
- **Fix:** (a) when the goal is a warp, compare the new map with that warp's `dest_group/dest_num`; if different, return
  `interrupted/wrong_warp` and name the tile that fired. (b) In `travel_to`, keep the set of
  (node, tile) at each leg start; the second visit stops with `failed/loop` and the last two legs.
  Rule: a goal counts as reached only at its own destination.
- **Items covered:** 158, 209, 211, 221, 236, 248, 249, 265.
- **Size:** S (about 25 lines).
- **Needs a test run?** No.

### 4. [must] Paths cross the map seam through the next map's border strip (`pipeline/exec/navigator.py:95`, `:151`)
- **What this is:** the live grid holds 7 tiles of each connected map around the edge. `enter_elevation` and the surfing
  branch accept those off-map tiles whenever that side has a connection (`_offmap_ok`).
- **Problem:** the planner uses them as a short cut in the middle of a path. Route 113 east: the sleeping trainer on (7,6)
  blocks row 6, so the path goes round through Fallarbor's strip. Stepping there is a real map change, so the walk
  ends in Fallarbor (`map_changed`), and `travel_to` goes back and forth (249: "walked WEST into Fallarbor instead of
  unreachable"; 209, 221).
- **Root cause:** D-036 meant "off-map tiles only toward a connection", but the code allows them anywhere in the path.
- **Fix:** an off-map tile is enterable only when it is the goal (the connection step). Rule: a path stays on its own map
  until its last step.
- **Items covered:** 209, 221, 249.
- **Size:** S (2 lines and a test).
- **Needs a test run?** No.

### 5. [must] People and item balls are soft costs in the live planner, and the world graph ignores them (`pipeline/exec/navigator.py:137`, `:207-208`; `pipeline/world/graph.py:155-161`)
- **What this is:** in `plan_path` any live object costs `NPC_COST` 20 and can be walked through. In the graph,
  `_gate_cells` keeps only obstacle objects (Cut/Rock Smash/Strength) and flagged objects; an object with no flag, and
  every item ball, is open floor.
- **Problem:** a person who never moves on the only tile of a corridor makes the walk bump, retry, block that edge, replan
  a long way round, bump again, and give up after 20 to 60 steps (159: 63, 31, 28 steps then "unreachable"; 177;
  294). The graph says the way is open, so `travel_to` keeps choosing it (209, 221, 249: Sophie on (7,6)). The PC-front
  tile taken by an NPC (207) and an item ball on a ledge path (287) are the same.
- **Root cause:** one cost for wanderers and for people who never move. The movement type is in the template
  (`ObjectEvent.movement_type`), and the controller confirmed (b): a trainer who walked to the player stays on the new
  tile until the map reloads, so the live position is the truth for that map visit.
- **Fix:** (a) `plan_path`: a live object whose template movement type is not a wandering type (the same `_FACINGS`
  table the sight code uses, plus "look around") is a wall; wanderers keep the cost. An unpicked item ball is a wall.
  (b) Graph: an object with no hide flag and a non-wandering movement type is a solid cell; an item ball is a gate
  `item_ball:<flag>` (open when the flag is set). (c) When the goal tile itself holds an object, fail at once with
  `occupied` and name it. Rule: an object that cannot move blocks; read that from the ROM template.
- **Items covered:** 142, 159, 177, 207, 209, 221, 249, 287, 294 (part).
- **Size:** M (about 60 lines with tests; the world graph must be re-extracted).
- **Needs a test run?** No for the code; re-extract Seaglass and check Route 113 has two regions joined only on row 10.

### 6. [must] "Unreachable" comes after the walk has already moved, and its hint blames walls (`pipeline/exec/executor.py:610-611`, `:70-79`, `:701-704`)
- **What this is:** the walk re-plans after every bump. When no path is left it returns `failed/unreachable` with
  `_why_unreachable`, which only knows walls, water and ledges.
- **Problem:** "unreachable" after 7 to 23 steps, once back through a rotating gate, undoing hand-made progress (294).
  The hint says "walls, water or one-way ledges" when an object or an elevation blocks it (214, 159, 207).
- **Root cause:** the same reason is used before and after movement, and the hint does not test the other causes.
- **Fix:** (a) `unreachable` only when the first plan fails (nothing pressed). After any step, a failed replan is
  `failed/blocked`: it lists the bumped tiles (`blocked`) and says how far the player moved. (b) `_why_unreachable`
  re-plans once with no objects (then "object local id N at (x,y) is in the way") and names the nearest reachable tile
  to the goal (142).
- **Items covered:** 142, 159, 177, 207, 214, 294.
- **Size:** S.
- **Needs a test run?** No.

### 7. [must] Step-on scripts are unknown to the planner and the graph: sandstorm push-backs, floor switches, one-time scenes (`pipeline/exec/navigator.py:124`; `pipeline/world/graph.py:150-167`; `pipeline/rom/extract/scan.py:26`)
- **What this is:** coord events (a script that runs when the player steps on a tile while a var equals a value) are read
  only for scripted warps. The extractor does not even read their var and value (`CO_X, CO_Y, CO_SCRIPT = 0, 2, 12`).
- **Problem:** Route 111: every route south goes into the sandstorm tiles (12,44), (16,40)... and is pushed back,
  `repeated_stop` (197, 210, 220, 225). The Mauville Gym: the route to (8,9) steps on the switch at (4,12), flips the
  barriers and ends stuck (179). Scenes the player needs (Birch at (9,80), the Meteor Falls trigger at (14,18)) are not
  named in a closed-gate reason (178, 217).
- **Root cause:** the planner has no idea a tile runs a script.
- **Fix:** read coord events with var and value (`x@0, y@2, elevation@4, var@6, value@8, script@12`). Walk each script
  once at extract time and sort it: (a) **repeating** (it never sets its own var): a wall in the graph and in
  `plan_path`, except when the script's `checkitem` item is in the bag (the Go-Goggles open the sandstorm);
  (b) **map changer** (`setmetatile`): a tile `plan_path` avoids unless it is the goal, so the player chooses each switch;
  (c) **one-time scene** (sets its var or a flag): open, and listed as the setter in finding 9. Temp vars (0x4000 to
  0x400F) reset on every map load, so (a) needs no live var read. Rule: what a tile does is read from its coord event.
- **Items covered:** 178, 179, 193, 197, 210, 217, 220, 225 (part).
- **Size:** M (about 120 lines across scan, graph and navigator).
- **Needs a test run?** One: walk Route 111 north to south with and without the Go-Goggles.

### 8. [must] Rotating gates are not modelled (`pipeline/exec/navigator.py` has no gate state; nothing reads the gate tables)
- **What this is:** the gate puzzle is drawn as sprites, not tiles. The game checks gate arms in code. The planner sees
  open floor, the walk bumps arms, re-plans and wanders (294), or says unreachable.
- **Problem:** blocked the Fortree Gym (293). The controller solved it from the ROM tables with a BFS (297: confirmed
  live on both routes).
- **Root cause:** missing feature.
- **Fix:** a discovery or extract step `rotating_gates` that FINDS the tables: (1) the four engine tables (arm layout,
  push tables, two swept-tile tables) are engine constants, so find them by their byte content (store the 1.9.3 bytes
  as an engine fact, not a Seaglass address); (2) find the per-puzzle configs (8 bytes: s16 x, s16 y, u8 shape, u8
  orientation) through the code's literal pool that also points at those tables, and the map each belongs to from the
  map-number compares in the same function; check each entry lands on a floor tile of that map. Write
  `extracted/rotating_gates.json`. Then `walk_to` on such a map runs the BFS over (tile, gate orientations) that item 293
  describes (orientations reset on map load). Rule: gate data comes from the ROM; no address in code.
- **Items covered:** 293, 294 (part), 296 (part), 297.
- **Size:** L.
- **Needs a test run?** Yes: the Trick House or a fresh Fortree entry, route checked against the controller's.

### 9. [should] A closed gate names only its flag (`pipeline/exec/travel.py:70-72`)
- **What this is:** `GateView.check` says "story flag N not set yet (an NPC or object still blocks the way)".
- **Problem:** flag 882 cost a whole stretch (162); 837 (178), 819 (217), 890 and 969 (277) the same. The ROM knows
  who sets each flag: Dock's script for 882, a coord trigger for 819, and for 969 the hide flag of the object in front
  of the gym, set when a script runs `removeobject` on it.
- **Root cause:** nothing indexes `setflag` and `removeobject`.
- **Fix:** at graph build, walk every object, coord, bg and map script once (the walker already exists, `script_warps`
  does the same walk) and store per flag: `{set_by: [{map, kind, at, local_id}], hide_flag_of: {map, local_id, at},
  removed_by: [...]}` in the graph notes. `GateView.check` appends "set by the person at 9.0 (5,5)" or "a scene at
  (14,18) on map X sets it". This is a fact, not a hint about what to do (rule 1). Rule: read from the ROM's scripts.
- **Items covered:** 162, 178, 187, 217, 277.
- **Size:** M.
- **Needs a test run?** No.

### 10. [should] `travel_to` gives up when a script has changed the room's tiles (`pipeline/exec/travel.py:438-464`)
- **What this is:** regions and node ids come from the ROM grid (`_source_for`). Barriers, doors and switches change the
  live grid (`setmetatile`).
- **Problem:** inside the Mauville Gym after the badge, `heal_at_center` says no_path "even with every gate open", yet
  `walk_to(4,19)` works (179, 193). The Petalburg Gym rooms fail after one warp (265).
- **Root cause:** when the ROM grid's region has no route, nothing tries the live grid.
- **Fix:** on `no_path` (or `not_on_graph`), try each warp of the current map whose graph node does have a plan to the
  goal, nearest first; take the first one `plan_path` reaches on the live grid, walk there, and go on. Rule: the live grid
  decides the first leg; the graph decides the rest.
- **Items covered:** 179 (heal part), 193, 265.
- **Size:** M (about 40 lines).
- **Needs a test run?** No.

### 11. [should] Doors that open through a sign prompt are closed edges (`pipeline/exec/travel.py:63-64`; `pipeline/world/graph.py:599-605`)
- **What this is:** bg-event scripts with a warp become `script_warp` edges, and `GateView.check` closes every
  `script_warp`.
- **Problem:** Petalburg Gym doors open only through "Do you want to go through?" (264). `walk_to` says unreachable and
  `travel_to` cannot pass them (265).
- **Root cause:** a door you open with A plus Yes is treated like a ferry.
- **Fix:** mark a `script_warp` whose source is a bg event and whose script has a yes/no then a warp with no
  `checkitem`/`checkflag` as `kind: "prompt_door"`. `travel_to` does it as `interact(face)` then `choose(0)` only when the
  text is a yes/no (as `_field_move` does). Rule: read from the script, not from the hack.
- **Items covered:** 264, 265.
- **Size:** M.
- **Needs a test run?** Yes: confirm the Petalburg door script is a bg event with yesno and a warp (not setmetatile plus a
  walk).

### 12. [should] `interact` taps the direction even when already facing it, so it walks (`pipeline/exec/dialogue.py:199-203`)
- **What this is:** `interact(d)` taps d for 2 frames, then presses A.
- **Problem:** in Gen 3 a tap only turns when the player faces another way. Facing it already, any tap is a step if the
  tile is free. NPC moved away: the player walks into its old tile (119, 163). Below a door: walks through the warp
  (156). Facing Norman with a gap: one tile moved, no dialogue (270, 295).
- **Root cause:** `state.facing` is read but not used.
- **Fix:** skip the tap when `s.facing == direction`. After the tap, if the position changed, return `interrupted/moved`
  without pressing A. Rule: game movement rule, not hack data.
- **Items covered:** 119, 156, 163, 270, 295.
- **Size:** S.
- **Needs a test run?** No.

### 13. [should] Tiles seen by two trainers stay walls even with `fight_trainers=True` (`pipeline/exec/navigator.py:29`; `pipeline/exec/executor.py:650-655`)
- **What this is:** `TWO_TRAINER_BATTLES_SUPPORTED = False` makes such tiles `WALL_COST`, and the walk always stops with
  `two_trainers` there, whatever `fight_trainers` says.
- **Problem:** the live evidence says the wall hurts: a hand step in started the double battle and it was played fine
  (278); the same block on Route 118, the Weather Institute and Route 120 (289); and 175/261 show the player could also
  take them one by one. D-156 says double battles work.
- **Root cause:** a safety switch from before doubles worked, never flipped.
- **Fix:** set it True (delete the switch). With `fight_trainers=False` the stop stays, and says "one double battle
  against both". Keep the stop at a tile where the two would leave the player with fewer than two usable Pokémon.
  This is a user ruling (it was "spec issue 10"): log it.
- **Items covered:** 109, 148, 278, 289, 290 (part).
- **Size:** S.
- **Needs a test run?** It ran by hand in 278; a planned check on a test copy is cheap.

### 14. [should] `fight_trainers=True` still detours around every trainer's sight (`pipeline/exec/executor.py:605-609`)
- **What this is:** sight tiles cost 1000 each in `plan_path` always. `fight_trainers` only changes whether the walk stops.
- **Problem:** a player who chose to fight still gets long detours. On Route 111 one sight tile (Wilton at (9,27)) made the
  planner pick the whole desert instead (197). This is the tool choosing a route for strategy (rule 1).
- **Root cause:** the caller's choice does not reach the planner.
- **Fix:** with `fight_trainers=True`, pass `sight=frozenset()`. With False, keep avoiding, and add `detour_steps` to the
  result when avoiding lengthened the path, so the player sees the price.
- **Items covered:** 197 (part), 290 (part).
- **Size:** S.
- **Needs a test run?** No.

### 15. [should] The obstacle is looked for only beside the edge tile (`pipeline/exec/travel.py:677-698`; `pipeline/world/graph.py:477-497`)
- **What this is:** a gate edge stores one ring tile `at` (the first one, `_Edges.add`). `_obstacle_dir` looks for the
  obstacle object in the 4 tiles around `at`.
- **Problem:** at Mirage Tower the rock is at (19,100) but the edge says (19,102), so `no_obstacle_found` twice (250). This
  fits a gate cluster that mixes the rock with a flagged object at (19,101): the cluster's gate is `rock_smash`
  (priority) but `at` can be next to the other cell.
- **Root cause:** `at` is not tied to the obstacle cell.
- **Fix:** at build time store `obstacle: [x, y]` on field-move gate edges (a cell of the cluster with that gate, nearest
  to `at`). `_do_edge` walks to a reachable neighbour of that cell and faces it.
- **Items covered:** 250.
- **Size:** S.
- **Needs a test run?** No; check the extracted edge near (19,100) to confirm the mixed cluster.

### 16. [should] Holes, geysers and ledges: what is left after finding 2 (`pipeline/exec/executor.py:576-578`, `:476-495`)
- **What this is:** holes and geysers are warp events, so with finding 2 `walk_to` stays off them and `travel_to` uses
  them as warp edges. The graph already has those edges, and `travel_to` re-locates after each leg, so the geyser's
  "one tile further" landing (239) does not matter to the plan.
- **Problem left:** (a) after a map change with dialogue, the hint says "stopped at (2,14) on its way to (1,14)" as if the
  map were the same (240). (b) A geyser landed the player between two trainers with no stop (240): nothing checks sight
  at the arrival tile before a warp.
- **Fix:** (a) `_stop_hint` says "the map changed to g.n" when it did. (b) Before a warp leg, `travel_to` checks the
  destination's template trainers' sight at `_arrival`'s tile (plus one tile in the step direction for a geyser-type
  behaviour) and stops with `trainer_ahead` there. Note the offset is a game rule; confirm it from the code that lands
  the player, not from Seaglass coordinates.
- **Items covered:** 238, 239, 240.
- **Size:** S.
- **Needs a test run?** For (b), the geyser rule.

### 17. [should] No one-tile step primitive (`pipeline/exec/executor.py:178-185`)
- **What this is:** `_press` holds 6 frames; `walk_to` retries a turn once.
- **Problem:** `press_buttons` turns on the first tap of a new direction (298, 224). `walk_to` to the next tile reports
  2 to 4 "steps" (195).
- **Fix:** `step(direction, count=1)`: uses `_press` and the same turn retry and `after_press` checks, moves exactly
  `count` tiles or stops saying why; no planning. In results, `steps` counts tiles moved and `presses` counts presses.
- **Items covered:** 195, 224, 298.
- **Size:** S (about 30 lines).
- **Needs a test run?** No.

### 18. [should] Match Calls stop walks as an empty dialogue (`pipeline/exec/executor.py:572-584`)
- **What this is:** a PokéNav call locks the field with no text in `gStringVar4`. The walk returns `interrupted/dialogue`,
  "no text on screen yet", `prompt_open: true`.
- **Problem:** about 5 hand A presses per call, about 20 calls a stretch (259, 269, 279).
- **Root cause:** the call window is not a known screen; recognising it is the dialogue area's job (117, 124).
- **Fix (walking side):** once a `match_call` signature exists, the walk stop says `reason: match_call`, and
  `advance_dialog` closes it. No pressing on an unknown screen. Cross-area: the dialogue auditor owns the signature.
- **Items covered:** 259, 269, 279.
- **Size:** S here.
- **Needs a test run?** Yes, to record the signature.

### 19. [should] Surfing: the surf bit is never confirmed by actually surfing, and `walk_to` on water says only "needs Surf" (`pipeline/exec/travel.py:639-640`; `pipeline/exec/executor.py:76-77`)
- **Problem:** `find_encounter(method="water")` refuses with `not_discovered` on Route 119 although `travel_to` had surfed
  (276). The Seaglass profile still says `surf_bit_confirmed: false`.
- **Fix:** after a `done/surfed` leg, read `gPlayerAvatar` flags; if the bit is set, record `surf_bit_confirmed: true`
  through the profile writer the discovery steps use. `_why_unreachable` for a water target says
  `travel_to([g, n, x, y])` surfs there.
- **Items covered:** 276.
- **Size:** S.
- **Needs a test run?** No.

### 20. [should] Objects missing from the live object list (`pipeline/state/reader.py:41-60`; `pipeline/mcp_server.py:364-371`)
- **What this is:** `get_state(detail=True)` lists the live `gObjectEvents` slots only.
- **Problem:** shipyard 1F listed 1 of 4 objects; Dock at (5,5) was on screen and talked (161, 165). The gym listed 3
  trainers (190). The array address is right (16 x 0x24 bytes end exactly at `gPlayerAvatar`). The game only spawns
  objects near the camera, but Dock was on screen, so the cause is not clear from code.
- **Fix:** list the map's ROM templates too (`world.map.objects`, without hidden-flag ones), each with its live position
  when spawned, and mark `live: false` otherwise. That never misses an object and gives the player the trainer flag and
  script kind. Test run to find the real cause: at shipyard 1F, dump the 576 raw bytes and compare slot by slot with the
  4 templates.
- **Items covered:** 161, 165, 190, 207 (part).
- **Size:** S (the fallback).
- **Needs a test run?** Yes, for the cause.

### 21. [should] Field-move rules are hard-coded (`pipeline/exec/travel.py:75-88`; `pipeline/rom/extract/story.py:25`)
- **What this is:** `HM_BADGE` is the vanilla badge table. `GateView` treats "HM in the bag plus the badge" as enough.
- **Problem:** "HM in the bag, no move slot" is Seaglass's rule (wiki `hm-system-revamp`, D-085). On another hack the
  party must know the move. On Seaglass a party member that can learn it is needed, which `GateView` does not check
  (stretch 18/20: no Surf user in the party). The wiki says the badge table is not verified in the ROM.
- **Fix:** (a) a profile fact `mechanics.field_moves: {rule: party_knows | party_can_learn_and_hm_in_bag, badges: {...}}`;
  (b) the badges for Cut, Rock Smash and Strength already come out of the obstacle scripts' `checkflag`
  (`graph.py:107-114`): use those instead of rejecting a mismatch against `HM_BADGE`; (c) `GateView` checks the party
  against the rule. Rule: hack rules in the profile, facts from the ROM.
- **Items covered:** none directly; prevents a wrong Surf attempt.
- **Size:** M.
- **Needs a test run?** No.

### 22. [should] Nothing the walk learns is kept (`pipeline/exec/executor.py:538`, `:489-494`)
- **What this is:** bumped tiles (`blocked`) live for one call. A `repeated_stop` tile is forgotten after the next stop.
  Area wiki pages are written only by `user_answer` (`pipeline/run/ask.py:86`), and no tool reads them back.
- **Problem:** the next call, or a new agent, walks into the same push-back or the same sleeping trainer.
- **Fix:** see "Knowledge and notes" below.
- **Items covered:** 197, 209, 210, 220 (repeats), 264.
- **Size:** S.

### 23. [nice] `travel_to` estimates grass with its own plan, which can disagree with the walk (`pipeline/exec/travel.py:570-591`)
- **Problem:** `_grass_tiles` plans without sight or walls, so a leg can be marked "needed grass" when the real walk
  avoided it (69: "walked through the grass" while `grass.avoided` is true). `walk_to` already reports `grass.needed`,
  which `seen()` merges.
- **Fix:** delete `_grass_tiles` and its call in `_walk`.
- **Size:** S (about 20 lines removed).

### 24. [nice] Engine constants in code instead of the profile (`pipeline/exec/navigator.py:26-30`; `pipeline/world/behaviors.py`)
- `TRAINER_FLAGS_START = 0x500` (the comment cites Seaglass's flag signature); `DOUBLE_BATTLES_SUPPORTED = True` is a
  dead switch (its branch never runs). Behaviour numbers are expansion 1.9.3; a hack on another base would renumber.
- **Fix:** read trainer flags start from the profile (the flag-signature step already knows it); delete the dead switch;
  tag the behaviour table with its base so a profile on another base fails loudly.
- **Size:** S.

---

## Tools-stay-tools
- Finding 14: `fight_trainers=True` still makes the planner prefer a long detour. Expose `detour_steps` and plan shortest
  when the player chose to fight.
- Finding 13: a hard wall at two-trainer tiles refuses something no rule forbids, even when the player asked to fight.
- `heal_at_center`'s Center choice by fewest trainers is a D-146 user ruling; it reports `why`, so it informs. Not a finding.
- `_pace_pair` (`field.py:213-215`) prefers encounter tiles out of trainer sight; harmless and stated in code, but the
  result does not say so. Minor.
- `travel_to` uses Cut/Surf/Rock Smash on its own when the route needs them: that carries out the player's travel
  request. OK.
- Checked: grass avoidance (caller's parameter), the field-move prompt (answered only when the text names the move).

## ROM independence
- Finding 21: `HM_BADGE` and the HM-in-bag rule.
- Finding 24: `TRAINER_FLAGS_START`, behaviour constants.
- Finding 8: rotating-gate tables must be found by content and code reference, never by Seaglass address.
- Finding 16(b): the geyser offset must come from a game rule, not Seaglass coordinates.
- Checked and fine: obstacle scripts are found by script shape (D-117); place names and Centers from the ROM; sight from
  templates.

## Knowledge and notes
- **Exists:** event log and `narrate` (the comic writer reads them; nothing reads them back for play); area wiki pages
  written by `user_answer` only; extracted data, rebuilt only by `nuz extract`.
- **Missing:** (a) facts the walk learns: a tile that stopped a walk twice (`repeated_stop`), a door that needs a prompt,
  an object that blocks the only way; (b) a place where the player keeps its own notes that a fresh agent reads.
- **Smallest addition:** (1) `area_info` returns the area's wiki page lines (`notes`); (2) the walk tools append one line
  to that page, through `ask.py`'s existing page writer, on a `repeated_stop` ("(16,40) on 0.x: a script turned the
  player back twice") and on a `prompt_door` use; (3) `narrate(text, kind="note")` also appends the text to the current
  area's page, so the player's own learnings go in the same place. A new agent calls `area_info("here")` and sees them.
  No new store.

## Items in my area I could not explain
- 161, 165, 190: why on-screen objects are missing from `gObjectEvents` (finding 20 gives the test and a fallback).
- 127: whether the Granite Cave arrival is an arrow warp or a ladder (findings 1 and 2 cover both; read the behaviour).
- 210: `walk_to(11,40)` unreachable while one Up press moved freely: maybe the elevation-0 stair tiles; test with the
  player's elevation read at (11,44).
- 212: buried trainers in Route 113's ash are missing from the sight list; check their template `trainer_type` and
  `trainer_range` (the code skips range 0).
- 225: "reached" (17,37) while the screen did not move: maybe a trigger moved the player back after the read.
- 290: "no way around", then avoided next call: likely a turner's or wanderer's live position changing between calls.

## Lean
- `travel.py` `_grass_tiles` and its call in `_walk`: about 20 lines (finding 23).
- `navigator.py` `DOUBLE_BATTLES_SUPPORTED` and its branch: 3 lines; `TWO_TRAINER_BATTLES_SUPPORTED` and its branch
  after finding 13: 3 lines.
- `executor.py` arrow press in `after_press`: 7 lines (finding 1).
- The `remaining <= 2` door heuristic (`executor.py:580`) can go once finding 3 checks the destination: 1 line.
