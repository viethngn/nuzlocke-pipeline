# M2 Moving Around Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Claude sets movement and dialogue goals (`walk_to`, `interact`, `advance_dialog`, `choose`), and Python works out every button press, checks each step against RAM and stops on interrupts. No screenshots.

**Architecture:** The live map comes from RAM (`gBackupMapLayout` grid, `gMapHeader`, `gObjectEvents`). Tile behaviours, warps and connections are read from the ROM file through the pointers in `gMapHeader`. An A* navigator plans over the grid. An executor presses one step at a time, re-reads state, re-plans on failure and returns the spec 5.5 result contract. New RAM addresses are found by extending `nuz discover`. Most of the new steps are deterministic, so no user prompts are needed.

**Tech Stack:** Python 3.12 (uv), existing Lua bridge and `EmuClient`, `mcp` FastMCP server. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-11-14-nuzlocke-pipeline-design.md`, sections 5.3 (map data), 5.4 (state), 5.5 (executor and goal tools), 8 (M2 row) and 11 (A* cost model is the builder's call).

## Global Constraints

- Every RAM address comes from `roms/<id>/profile.json` with non-empty evidence (`require`). Never hardcode a hack address in code. Vanilla addresses are priors only.
- Struct layouts are pinned to pokeemerald-expansion `expansion/1.9.3` (`include/global.fieldmap.h`, `include/constants/metatile_behaviors.h`, `include/constants/event_objects.h`, `src/event_object_movement.c`, `src/metatile_behavior.c`). Record the tag in a module constant `LAYOUT_SOURCE` wherever a layout is encoded.
- Map grid constants: `MAP_OFFSET = 7`. The backup grid is `layout.width + 15` × `layout.height + 14`. A grid cell is a u16: metatile id `& 0x3FF`, collision `(v >> 10) & 3`, elevation `v >> 12`. `NUM_METATILES_IN_PRIMARY = 512`. The metatile attribute is a u16 and the behaviour is `attr & 0xFF`.
- Object ids: player `0xFF`, follower `0xFE` (`OBJ_EVENT_ID_FOLLOWER`). 16 object events of `0x24` bytes. Expansion layout: `graphicsId` u16 @0x04, `localId` @0x08, `mapNum` @0x09, `mapGroup` @0x0A, elevation nibble @0x0B (low = current), `currentCoords` s16×2 @0x10, `previousCoords` @0x14, facing nibble @0x18 (low 4 bits), flags u32 @0x00 (`active` bit 0, `isPlayer` bit 16). Object coordinates include the `+7` map offset.
- The LLM is never in the step loop. Goals return `{"status": "done|interrupted|failed", "goal", "reason", "steps", "state_summary", "new_events": [], "hint"}` (spec 5.5). `new_events` stays `[]` until M5.
- `read_state` keeps a limit of 2 bridge round trips. Map and ROM data per map is cached and keyed by `(map_group, map_num, layout_ptr)`.
- Python 3.12, `uv run pytest` green, live tests marked `live`. The ROM and saves are never committed.
- **Decision log:** every choice the plan leaves open, and every deviation from the plan, goes in the implementer's report under "Decisions". The main session appends each one to `docs/decision-log.md` (next `D-NNN`, same commit as the task's ledger entry). Rulings and live findings are logged the same way.

## Review Focus

1. **An NPC walks into the path mid-route.** The step fails, the executor re-plans around it and does not report `stuck` while another path exists. Test: Task 6 `test_replans_when_npc_blocks`.
2. **A wild battle starts while walking through grass.** `walk_to` returns `interrupted/battle` at once and presses no more keys. Test: Task 6 `test_battle_interrupt_stops_pressing`.
3. **The target is a wall, water or unreachable.** `walk_to` returns `failed/unreachable` before pressing anything. Test: Task 6 `test_unreachable_presses_nothing`.
4. **The target is a door, stairs or an arrow warp.** The warp is taken, the result reports the new map, and it is not counted as a failed step. Test: Task 6 `test_walk_onto_warp_reports_new_map`.
5. **The title screen, a fade or a garbage pointer.** `get_state` says `mode: "unknown"` without crashing, and goal tools refuse with `failed/not_in_overworld`. Tests: Task 1 `test_garbage_saveblock_pointer_unknown` and Task 6 `test_refuses_outside_overworld`.

---

### Task 1: M1 leftovers (reader guard, client reconnect)

**Files:**
- Modify: `pipeline/state/reader.py`, `pipeline/emu/client.py`
- Test: `tests/test_reader.py`, `tests/test_client.py`

**Interfaces:**
- Produces: `read_state` returns `mode="unknown"`, `party=[]`, pos/map `0` when the SaveBlock1 pointer is outside EWRAM `0x02000000–0x0203FFFF`, and skips round trip 2. `EmuClient` retries **once** on `ConnectionResetError`/`BrokenPipeError` with a fresh connection, for sync commands only (`ping`, `read_ranges`, `screenshot`, `save_state`, and batches made only of those). Deferred commands (`press`, `advance`, `run_until`) never retry.

- [ ] **Step 1:** Write failing tests:
  - `test_garbage_saveblock_pointer_unknown`: the fake client returns sb1 pointer `0x00000000`. Expect mode `unknown` and exactly 1 round trip.
  - `test_read_retries_once_after_reset`: the fake server closes the first connection without answering. `read()` succeeds on the second.
  - `test_press_never_retries`: the fake server resets on `press`. Expect `ConnectionResetError` (or `BridgeError`) to be raised, and the fake sees one press request.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `uv run pytest -q`. Expected: all pass.
- [ ] **Step 5:** Commit `fix: reader guard for garbage pointers; client reconnects once for reads`.

### Task 2: ROM map data decoder

**Files:**
- Create: `pipeline/world/__init__.py`, `pipeline/world/rom_image.py`, `pipeline/world/mapdata.py`, `pipeline/world/behaviors.py`, `tests/test_mapdata.py`

**Interfaces:**
- Produces:
  - `RomImage(path: Path)` with `u8/u16/u32/s16/s32(addr)` taking **bus addresses** (`0x08000000 + offset`) and `bytes_at(addr, n)`. It raises `RomError` outside the file.
  - `@dataclass Warp(x, y, elevation, warp_id, dest_group, dest_num)`, `Connection(direction: str, offset: int, group: int, num: int)`. Direction names: `"south","north","west","east","dive","emerge"` for 1..6.
  - `@dataclass MapData(layout_ptr, width, height, primary_attrs: bytes, secondary_attrs: bytes, warps: list[Warp], connections: list[Connection], map_layout_id: int)`, and `MapData.behavior(metatile_id: int) -> int`, which returns `0` when the attribute index is out of range.
  - `decode_map_header(rom: RomImage, header: bytes) -> MapData`, where `header` is the 0x1C-byte `MapHeader` (from RAM or ROM). Primary attributes cover 512 metatiles; secondary attributes cover the rest up to 1024. Read both tables as 512 u16 values each.
  - `map_header_from_groups(rom, groups_addr: int, group: int, num: int) -> bytes`: `gMapGroups` is an array of pointers to arrays of `MapHeader*`.
  - `behaviors.py`: the MB_* constants listed in Global Constraints and the source header, plus predicates `is_water(mb)`, `is_tall_grass(mb)` (TALL_GRASS, LONG_GRASS), `is_door(mb)` (NON_ANIMATED_DOOR, ANIMATED_DOOR, WATER_DOOR, LADDER), `arrow_warp_dir(mb) -> str|None`, `jump_dir(mb) -> str|None` (JUMP_EAST/WEST/NORTH/SOUTH), and `directionally_blocked(cur_mb, target_mb, direction) -> bool`, ported from `IsMetatileDirectionallyImpassable` and the `Is*Blocked` helpers in expansion 1.9.3 `src/metatile_behavior.c` and `src/event_object_movement.c`. Port the water predicate from `MetatileBehavior_IsSurfableWaterOrUnderwater`.
- [ ] **Step 1:** Write failing tests:
  - `test_decode_synthetic_header`: build a fake ROM byte image with a header, layout 10×8, two tilesets, two warps and one connection. Assert every field.
  - `test_behavior_primary_secondary_split`: metatile 3 reads primary[3] & 0xFF, and 515 reads secondary[3].
  - `test_directional_block_examples`: moving east into `MB_IMPASSABLE_WEST` is blocked, moving north from `MB_IMPASSABLE_NORTH` is blocked, and `MB_NORMAL` is never blocked.
  - `test_vanilla_littleroot` (skip if `roms/emerald-us-f3ae0881/rom/*.gba` is missing): `gMapGroups = 0x08486578`, group 0 num 9 decodes with `width > 0`, `height > 0`, ≥ 3 warps, and every warp's `dest_group == 1`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement the code. Read the struct layouts from expansion 1.9.3 `include/global.fieldmap.h`: MapHeader 0x1C bytes (`mapLayout`@0, `events`@4, `connections`@0xC, `mapLayoutId` u16 @0x12), MapLayout (`width`, `height` s32, `border`@8, `map`@0xC, `primaryTileset`@0x10, `secondaryTileset`@0x14), Tileset (`metatileAttributes`@0x10), MapEvents (counts u8×4, then `objectEvents`@4, `warps`@8 ptrs), WarpEvent 8 bytes, MapConnections (`count` s32, ptr), MapConnection 12 bytes (`direction` u8 @0, `offset` s32 @4, `mapGroup` @8, `mapNum` @9). A NULL connections pointer means none.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: ROM map data decoder and metatile behaviours`.

### Task 3: Discover map and object symbols

**Files:**
- Modify: `pipeline/rom/discover.py`, `pipeline/cli.py`, `tests/test_discover.py`

**Interfaces:**
- Consumes: `snapshot`, `Found`, `merge_profile`, `RomImage`, `decode_map_header`, and `read_state` for the player position.
- Produces: profile symbols `gBackupMapLayout` (IWRAM, size 12), `gMapHeader` (EWRAM, size 0x1C), `gObjectEvents` (EWRAM, size 0x240) and `gPlayerAvatar` (EWRAM, size 0x24), each with evidence. Also the CLI flag `nuz discover <rom-id> --only map,objects` (comma list, default all M1 steps). It runs only those steps against the existing profile and merges.
  - `find_backup_layout(iwram: bytes, ewram_range) -> list[int]`: aligned triples `(w, h, ptr)` with `16 <= w <= 300`, `15 <= h <= 300` and ptr in EWRAM.
  - `find_map_header(ewram: bytes, rom: RomImage, w: int, h: int) -> list[int]`: aligned addresses whose u32 @0 is a ROM pointer to a layout with `width == w - 15` and `height == h - 14`, and whose u32 @4 is a ROM pointer.
  - `find_player_object(ewram: bytes, px: int, py: int) -> list[int]`: addresses P (4-aligned) where the u32 flags @P have bit 0 (`active`) and bit 16 (`isPlayer`) set and `currentCoords` @P+0x10 == `(px+7, py+7)`.
  - `find_object_events(ewram: bytes, player_obj: int) -> tuple[int, int] | None`: the player's slot index `i` is unknown, so take the player's `spriteId` (byte @P+0x23) and search EWRAM for `gPlayerAvatar`, a 4-aligned address V with `byte[V+4] == spriteId` and `byte[V+5] == i` for some `i < 16`. The answer is `(A = P − i·0x24, V)` and it must be unique. That also yields the symbol `gPlayerAvatar` (size 0x24; vanilla prior `0x02037590`). Live evidence includes the follower slot (localId 0xFE) next to the player.
- [ ] **Step 1:** Write failing offline tests on synthetic snapshots: `test_find_backup_layout`, `test_find_map_header_matches_dims`, `test_find_player_object`, `test_find_object_events_player_slot_3` (the player is in slot 3 and the avatar says `objectEventId == 3`, so A = P − 3·0x24), and `test_find_object_events_ambiguous_none` (two avatar matches → `None`).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement the finders. Add `step_map(c, rom, out)` and `step_objects(c, out)`, which are deterministic with no `ask`. The player position comes from the profile's sb1. Pick the candidate nearest the vanilla prior. Evidence records the candidate count, dims and player slot. `step_map` also re-checks across one warp when the existing `ask` is available. The CLI `--only` path skips the warp check and notes that in the evidence.
- [ ] **Step 4:** Run offline. Expected: PASS. **Live (controller):** with Seaglass in the overworld, `uv run nuz discover seaglass-3.0-b9f4d332 --only map,objects`. The profile gains all three symbols, the report is regenerated, and the follower slot (localId 0xFE) is seen next to the player.
- [ ] **Step 5:** Commit `feat: discover map grid, map header and object events` (code plus the updated Seaglass profile and report).

### Task 4: World reader

**Files:**
- Create: `pipeline/world/world.py`, `tests/test_world.py`
- Modify: `pipeline/state/reader.py` (`GameState` gains fields; `summary()` unchanged except `elevation` and `facing`), `tests/test_reader.py`

**Interfaces:**
- Consumes: `decode_map_header`, profile symbols `gBackupMapLayout`, `gMapHeader`, `gObjectEvents`.
- Produces:
  - `GameState` new fields: `elevation: int`, `facing: str` (`"down","up","left","right"` for facing nibble 1..4), `objects: list[Obj]`. Here `@dataclass Obj(local_id, x, y, elevation, graphics_id, is_follower: bool)` holds active non-player objects in map coordinates (already −7). Read the object array in round trip 1.
  - `@dataclass World(map_group, map_num, width, height, grid: list[int], map: MapData)` (the grid is the full backup grid, row-major, `(width+15)*(height+14)`), with methods `tile(x, y) -> (metatile, collision, elevation)` and `behavior(x, y) -> int` taking **map coordinates** (−7..width+7, which covers the connected maps' edge tiles), and `in_bounds(x, y)`.
  - `class WorldCache` with `get(c, p, rom, state) -> World`: reads `gMapHeader` (0x1C) and the backup grid in one `read_many` after the header tells it the size, so at most 2 round trips on a cache miss and 1 on a hit (the grid is always re-read because doors and boulders change it). Keyed by `(map_group, map_num, layout_ptr)` for the decoded `MapData`.
  - `exits(world) -> dict`: `{"warps": [{"x","y","to":[g,n]}], "connections": [{"direction","to":[g,n]}]}`. `get_state(detail=True)` includes it.
- [ ] **Step 1:** Write failing tests: `test_object_decode_follower_flag`, `test_world_tile_offsets` (map (0,0) reads grid index `7*(w+15)+7`), `test_world_cache_hit_one_roundtrip`, and `test_facing_names`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run, plus live (controller): `get_state(detail=True)` in the player's house lists the stairs warp, and walking changes `facing`.
- [ ] **Step 5:** Commit `feat: world reader (grid, behaviours, objects, exits)`.

### Task 5: Navigator (A*)

**Files:**
- Create: `pipeline/exec/__init__.py`, `pipeline/exec/navigator.py`, `tests/test_navigator.py`

**Interfaces:**
- Consumes: `World`, `Obj`, `behaviors`.
- Produces: `plan_path(world: World, start: tuple[int,int], start_elev: int, goal: tuple[int,int], objects: list[Obj], *, avoid_grass: bool = True, blocked_edges: set = frozenset()) -> list[str] | None`, which returns directions (`"up","down","left","right"`) or `None` when unreachable.
  - Passable: collision 0, not water (no Surf in M2), not directionally blocked, and the elevation rule `cur in (0,) or tile_elev in (0, 15) or tile_elev == cur`. Entering a tile with an elevation outside {0, 15} sets `cur` to it.
  - Ledges: a jump tile whose `jump_dir` equals the move direction gives an edge from the tile before it to the tile after it, cost 2. Jump tiles are otherwise impassable.
  - A goal tile that is a door or warp may be impassable-looking. It is allowed as the final step.
  - Costs: step 1, turn +0.5, tall grass +3 when `avoid_grass` (0 otherwise), NPC tile +20 (soft obstacle). The follower is ignored. Each `blocked_edges` entry `((x,y),dir)` is removed.
- [ ] **Step 1:** Write failing tests on small hand-built `World`s: `test_straight_line`, `test_routes_around_wall`, `test_ledge_one_way` (down works, up is `None`), `test_elevation_mismatch_blocks`, `test_water_unreachable`, `test_npc_soft_obstacle_prefers_detour`, `test_follower_ignored`, `test_goal_door_tile_allowed`, `test_grass_avoided_unless_hunting`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement (heapq A*, Manhattan heuristic, state = (x, y, elev, last_dir)).
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit `feat: A* navigator over the live grid`.

### Task 6: Executor `walk_to` with interrupts and warps

**Files:**
- Create: `pipeline/exec/executor.py`, `pipeline/exec/result.py`, `tests/test_executor.py`

**Interfaces:**
- Consumes: `EmuClient`, `read_state`, `WorldCache`, `plan_path`, `RomImage`.
- Produces:
  - `goal_result(status, goal, reason, steps, state, hint=None) -> dict` (spec 5.5 shape).
  - `class Executor(client, profile, rom)` with `walk_to(x: int, y: int, *, avoid_grass=True, max_steps=200) -> dict`.
  - **Loop:** read state, refuse unless `mode == "overworld"` (`failed/not_in_overworld`), plan (`failed/unreachable` if `None`, before any press), then press one direction (`hold=16, release=2`) and read state:
    - Moved to the expected tile: continue. **Seaglass has auto-run (R toggles it), so one press can move more than one tile.** Any new position that lies further along the planned path counts as progress (skip those steps). A position off the path triggers a re-plan from where the player is, and is not a failure.
    - Same tile but facing changed: retry that step once (a turn ate the press).
    - Still the same tile: add the edge to `blocked_edges` and re-plan. After 3 re-plans without progress, return `failed/stuck`.
    - Map changed: if the goal was a warp or exit tile, return `done` with `hint` naming the new map. Otherwise return `interrupted/map_changed`.
    - `mode == "battle"`: return `interrupted/battle` at once.
    - `mode == "dialogue"` (Task 7 adds it; until then any lock reads as not overworld): return `interrupted/script_lock` with the on-screen text if known.
    - Any party HP dropped to 0: return `interrupted/fainted`.
    - Steps over `max_steps`: return `interrupted/step_budget`.
  - **Arrow warps:** standing on the goal tile with `arrow_warp_dir` set and no map change → press that direction once more. Door goal tiles are entered by the final step. After a map change, advance up to 120 frames until the mode is overworld again before returning.
- [ ] **Step 1:** Write failing tests with a scripted fake world plus fake client: `test_straight_walk_done`, `test_replans_when_npc_blocks`, `test_battle_interrupt_stops_pressing` (no press after the battle is read), `test_unreachable_presses_nothing`, `test_walk_onto_warp_reports_new_map`, `test_refuses_outside_overworld`, `test_turn_retry_counts_once`, `test_stuck_after_three_replans`, `test_autorun_two_tiles_counts_as_progress`, `test_overshoot_off_path_replans`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run offline. Expected: PASS. **Live (controller):** from the bedroom, walk to the stairs warp, then to the front door, using `walk_to` only.
- [ ] **Step 5:** Commit `feat: walk_to executor with re-planning, warps and interrupts`.

### Task 7: Dialogue: lock, text, prompts

**Files:**
- Create: `pipeline/exec/dialogue.py`, `tests/test_dialogue.py`
- Modify: `pipeline/rom/discover.py` (step `dialogue`), `pipeline/state/reader.py` (mode `dialogue`, `GameState.text`), `pipeline/exec/executor.py` (`interact`)

**Interfaces:**
- Produces profile symbols (live discovery at the bedroom PC, prompting the user only to stand facing the PC):
  - `sLockFieldControls` (u8; 0 when free, 1 while the PC message shows, 0 after closing; nearest to the vanilla prior `0x03000F2C`).
  - `gStringVar4` (EWRAM buffer containing `encode_text(player_name)` followed within 40 bytes by the encoded `"booted up the PC"`; size 0x3E8; vanilla prior `0x02021FC4`).
  - `sMenu` (struct with `cursorPos` @+2: the byte that goes +1 on Down and −1 on Up while the PC menu is open; symbol = that byte − 2; vanilla prior `0x0203CD90`).
  - `gWindows` (EWRAM array of 32 × 12-byte windows; the entry at index `sMenu.windowId` (@+5) has `bg != 0xFF` while the menu is open and `0xFF` after it closes). Verify both states.
- Mode rules: `battle` by `callback2`. Otherwise `dialogue` when `sLockFieldControls == 1`. Otherwise `overworld` when `callback2` matches. Otherwise `unknown`. `prompt_open` is true when `gWindows[sMenu.windowId].bg != 0xFF` and the lock is set. All of this is read in round trip 1, plus 12 bytes for the window in round trip 2.
- `GameState.text`: `decode_text(gStringVar4)` while in dialogue, else `""`.
- `Executor.interact(direction: str | None = None) -> dict`: face `direction` (a short tap, `hold=2`) if given, press A, then run `advance_dialog`.
- `Executor.advance_dialog(max_presses=40) -> dict`: while in dialogue and **not** `prompt_open`, press A (`hold=4, release=20`), log each distinct `text` into `hint`, and stop with `done` when the lock clears. If `prompt_open` → `interrupted/choice_prompt` with the text. A battle starting → `interrupted/battle`.
- `Executor.choose(option: int) -> dict`: requires `prompt_open`. Moves the cursor from `sMenu.cursorPos` to `option` with Up/Down, presses A, then continues `advance_dialog`.
- [ ] **Step 1:** Write failing tests: `test_mode_dialogue_when_locked`, `test_advance_stops_at_prompt_without_pressing_a`, `test_advance_done_when_unlocked`, `test_choose_moves_cursor_then_a`, plus discovery finders on synthetic data (`test_find_lock_byte`, `test_find_text_buffer`, `test_find_menu_cursor`).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run offline. Expected: PASS. **Live (controller + user):** `nuz discover seaglass-3.0-b9f4d332 --only dialogue` at the PC. Then `interact("up")` at the PC returns `interrupted/choice_prompt` with the menu text, and `choose(<TURN OFF index>)` closes it with mode `overworld`.
- [ ] **Step 5:** Commit `feat: dialogue handling (lock, text, prompts) and interact/choose`.

### Task 8: MCP goal tools and M2 exit check

**Files:**
- Modify: `pipeline/mcp_server.py`, `README.md`
- Create: `tests/test_mcp_tools.py`, `tests/live/test_walk_live.py`

**Interfaces:**
- MCP tools: `walk_to(x: int, y: int, avoid_grass: bool = True)`, `interact(direction: str | None = None)`, `advance_dialog()`, `choose(option: int)`, and `get_state(detail)` (detail adds `exits`, `objects`, `text`). Plus the existing `press_buttons`. The server builds one `Executor` (with `RomImage(find_rom(rom_id))`) after `check_rom`. Errors are returned as `{"error": ...}`.
- [ ] **Step 1:** Write failing tests: `test_tools_registered` (list the tools), `test_walk_to_error_without_bridge` (returns `{"error": ...}`).
- [ ] **Step 2:** Run, implement, run. Expected: PASS.
- [ ] **Step 3:** Write the live test `test_walk_live.py::test_walk_two_tiles`: in the overworld, `walk_to` a reachable tile two away returns `done`, and the position matches.
- [ ] **Step 4: M2 exit check (controller, fresh Claude Code session, zero screenshots):** starting from the saved bedroom, use only `get_state`/`walk_to`/`interact`/`advance_dialog` to (a) go downstairs and outside, (b) enter Professor Birch's lab (the warp listed in Littleroot's `exits`), (c) leave, and (d) stand on a Route 101 tall-grass tile (cross the north connection with `walk_to(x, -1)` and then a grass tile). Record the goal results in the commit message.
- [ ] **Step 5:** Commit `feat: MCP movement and dialogue tools (M2)`.

---

## Exit check vs. spec
Spec section 8's M2 exit is "truck to Birch's lab to Route 101 tall grass." The test save is already past the truck (the player has Torchic and is in the bedroom), so the check starts in the bedroom and covers the same skills: stairs warp, door warps, a map connection and reaching grass, with zero screenshots.

## ROM documentation
`roms/seaglass-3.0-b9f4d332/docs/` holds the developer's documentation PDF and the 3.0 patch notes. The survey is in `hack_features.yaml`, sources D1/D2. Facts that affect M2: auto-run on R (Task 6), the Shiny Charm in the bedroom PC (Task 7's PC probe opens that PC and must not withdraw anything), and the overworld follower.

## Notes carried from M1 (not in M2 scope)
- Shiny threshold for Seaglass is 16 (1/4096, expansion `SHINY_ODDS`), not the decoder default 8. Wire it from the profile when the shiny clause is enforced (M5).
- `gBattleTypeFlags` is discovered in M3 at the first trainer battle.
- Map names (region map section table) come with the M4 extractor; M2 reports map ids.
- `find_encounter` and `travel_to` across maps belong to M5. M2 crosses maps with `walk_to` onto warps and edges.
