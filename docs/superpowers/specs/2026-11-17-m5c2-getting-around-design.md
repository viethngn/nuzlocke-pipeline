# M5c-2: getting around — design

Status: approved by the user 2026-11-17 (chat: 5c split, D-113; design shown before the 5c-1 detour, corrected for the
bag: HMs in TM/HM, rods in Key Items). Parent: spec §5.5 (`travel_to`), D-089 (area reachability from the world graph),
D-085 (HM rules), D-086 (the agent picks the encounter method).

## Intent
The agent moves between maps with one goal call instead of chaining `walk_to` by hand, and knows which areas and
encounter methods it can reach now. Area order and method availability come from the real map graph, not from level
guesses (D-089).

## Goals
- A cross-map world graph built from the ROM alone (warps, connections, walkable regions, obstacles).
- `travel_to(target)`: plans over the graph with the live state and executes leg by leg.
- `areas.json` gains reachability-based `first_segment` and per-method opening segments; `area_info` uses them.
- `find_encounter(method)` for land (grass, cave) and surfing; `heal_at_center()`.

## Non-goals / anti-goals
- No bag/menu driving: fishing needs a rod used from the bag and is 5c-3; so are repels. `find_encounter` refuses
  rod methods with a pointer to 5c-3.
- `travel_to` is a goal tool the agent calls, not an autopilot: it stops on battles, scripts, dialogue and anything
  unknown, like `walk_to` (D-040), and never presses A on an unknown prompt.
- No hard-coded map ids or addresses; obstacle graphics ids and script anchors are found from ROM evidence.
- Never walks through tall grass unless the route needs it (then the result says so).

## Approaches
1. **Static graph from the ROM, live gates at plan time (chosen).** Build once per ROM (cached JSON under
   `extracted/world_graph.json`); edges carry their gate (`surf`, `cut`, `rock_smash`, `strength`, `waterfall`,
   `flag:<n>`, `ledge`); `travel_to` filters edges by badges, TM/HM pocket and RAM flags at plan time.
2. Explore live, map by map — slow, needs the emulator for every query, can't recompute area order offline.
3. Hand-written route tables per ROM — rejected (per-ROM work, D-055 spirit).

## Design

### World graph (`pipeline/world/graph.py`, extract step `world_graph`)
- **Nodes:** walkable regions of a map: flood fill over the map's tiles using the navigator's walkability and
  elevation rules (`pipeline/exec/navigator.py`), split by obstacles. Water regions are separate nodes (enter = surf).
- **Edges:** warps (tile → destination map's warp by `warp_id`), map connections (edge tiles of the region that reach
  the side, with the connection offset), and intra-map gates between regions: surfable water (behaviour), waterfall
  (behaviour), ledges (one-way), and **object obstacles** from the map's object event templates (events struct:
  object count/pointer), identified by their script: cut tree, breakable rock and strength boulder objects run the
  shared field-move scripts; find those script addresses by anchors (e.g. the object script the most objects on
  Route 116/Rustboro share, confirmed by the script's text/`special` calls; builder decides and records evidence).
  Objects with a non-zero `flagId` are present only while the flag is clear: an NPC/object blocking a region boundary
  makes the edge gated `flag_clear:<n>` (it disappears when flag n is set).
- `extracted/world_graph.json`: nodes `{id, map, tiles_count, kind: land|water, sample_tile}`, edges `{from, to,
  kind: warp|connection|gate, gate: null|surf|cut|rock_smash|strength|waterfall|ledge|flag_clear:<n>, at: [x, y],
  map}`; plus `extraction_report.md` counts and anchors.
- HM gates need the HM item in the **TM/HM** pocket (5c-1 `read_bag`) and its badge (`story.py` `HM_BADGE`,
  D-085: Seaglass uses HMs from the bag). Story events the map data can't show (boats, scripted blockers without a
  flag) are unknown: the graph doesn't invent them.

### Reachability and area order (extract step `reach`)
- For segment s (badges owned = s), the open gates are the HMs whose badge number ≤ s and whose HM item is obtainable in a
  segment ≤ s (item sources' segments, as D-085), plus all `flag_clear` edges treated as open (story flags are set as the
  story moves; unknown → open, noted). Reachable nodes from the start map (the player's house map = the save's start;
  take the map of the first warp in the new-game script or the lowest-segment town, with evidence) give each area's
  `first_segment_reach` and each method's `opens_segment_reach` (water: first segment a reachable water node touches
  the area's maps; rods: segment the rod becomes obtainable).
- `areas.json` keeps the level-based fields and adds the reach-based ones with `segment_basis: "reach"|"levels"`;
  where reach is unknown (no path even with all gates open — a story-only route), the level estimate stays and the
  area is listed in the report. `area_info` prefers reach-based values; its `open`/`opens` uses the live bag (TM/HM
  pocket for HMs, Key Items for rods) and badges.

### `travel_to(target, avoid_grass=True, reason=None)` (`pipeline/exec/travel.py`, MCP act tool)
- `target`: map name, area id/name, `[group, num]`, or `[group, num, x, y]`.
- Plan: Dijkstra over the graph from the player's current node with live gates (badges, TM/HM pocket, RAM flags);
  cost = tiles walked (grass costs more when `avoid_grass`), surf legs cost more than land.
- Execute leg by leg with the existing `walk_to` (it already handles warps late, re-plans and stops on interrupts).
  Field-move gates: face the obstacle, `interact`, and answer the game's "use <move>?" yes/no only when the prompt
  text names the expected move (read via the dialogue reader); otherwise stop `interrupted/unexpected_prompt`.
- Result: `done` with the final map/position and legs walked; `interrupted/<reason>` with where it stopped (battle,
  dialogue, map changed unexpectedly, stuck, unexpected prompt); `failed/no_path` with the nearest reachable node to
  the target and which gates block (e.g. "needs Surf: Hm03 not in bag", "flag 0x4B0 not set").
- Recorded like other play tools (goal events; map_enter via 5a).

### `find_encounter(method="land", max_steps=200, reason=None)` (MCP act tool)
- `land`: walk back and forth on the nearest grass/cave encounter tiles of the current map (behaviour) until a wild
  battle starts; `water`: same on water while surfing (refuses if not surfing). Rod methods: `failed/not_supported`
  ("fishing needs 5c-3").
- Refuses (`failed/rule_blocked`) when the area's encounter is already used and the call does not pass
  `purpose="grind"`. Leaves an active repel as it is; never uses one.
- Ends `done` when a battle starts (the rules engine writes the `encounter`), `interrupted` on anything else.

### `heal_at_center()` (MCP act tool)
- `travel_to` the nearest reachable Pokémon Center interior (map name contains "Pokémon Center" / mapsec of a town
  with the center's interior map, from `maps.json`), walk to the nurse (object event in that map whose script is the
  shared nurse script — anchored by the most common script among center maps), `interact`, answer the heal prompt
  "Yes" only when its text matches, `advance_dialog` to the end; writes a `heal` event (source tracker) with party HP
  before/after. Stops on anything unexpected.

## Left to the builder
Region flood-fill details, script anchors for obstacle objects and the nurse, start-map evidence, cost weights,
how connection edge tiles map to the neighbour's coordinates. Each choice goes under "Decisions".

## Checks
Unit: graph on synthetic maps (warp edge, connection edge with offset, surf gate, ledge one-way, flag gate), planner
filtering by gates, `no_path` names blocking gates. ROM: Littleroot → Route 101 → Oldale reachable at segment 0;
Dewford Town not reachable on foot at segment 0 (water); a cut tree gate exists on the way it should. Live: `travel_to`
from the current town to the next town's Pokémon Center; `heal_at_center()` there; `find_encounter("land")` on a route
starts a wild battle (verdict from 5b).
