# Decision Log

Every decision about this pipeline goes here: design choices, rulings during implementation, fixes that changed an approach, and per-ROM findings that change behaviour. Append only, newest at the bottom. To reverse a decision, add a new entry that names the one it supersedes. Don't edit old entries.

**Entry format**

```
### D-NNN · YYYY-MM-DD · short title
- **By:** user | claude (and whether the user approved)
- **Scope:** general | milestone Mx | rom:<rom-id>
- **Decision:** what was decided
- **Why:** the reason or evidence
- **Alternatives:** what was rejected (optional)
- **Cost if wrong / revisit when:** what breaks and what would trigger a rethink
- **Refs:** commits, files, docs
```

Scope `rom:<id>` marks lessons for that ROM. When onboarding a new ROM, read every `general` entry and every `rom:*` entry for the same base (pokeemerald, pokeemerald-expansion, CFRU…): they show what tends to differ.

---

## Design (2026-11-14 to 2026-11-15)

### D-001 · 2026-11-14 · Goal-level control; code does the stepping
- **By:** user
- **Scope:** general
- **Decision:** Claude only sets goals and makes game decisions. Scripts plan the button presses, track state from RAM and the ROM, write the event log, and report back when a goal is met or interrupted.
- **Why:** Visual, per-button play (Claude/Gemini Plays Pokémon) is slow and uses a lot of tokens.
- **Alternatives:** vision-first play; the LLM tracking state in its context.
- **Cost if wrong / revisit when:** if a hack's RAM can't be decoded, fall back to screenshots only for that screen.
- **Refs:** spec §1–2, §9

### D-002 · 2026-11-14 · Scope: English Gen 3 GBA hacks only
- **By:** user
- **Scope:** general
- **Decision:** Support English Gen 3 Pokémon ROM hacks (RS/E/FRLG bases, including decomp and binary hacks).
- **Why:** One charset, one engine family, one RAM/ROM model.
- **Refs:** spec §2

### D-003 · 2026-11-14 · Per-ROM folder with a living wiki, reused across runs
- **By:** user
- **Scope:** general
- **Decision:** `roms/<rom-id>/` holds the ROM (git-ignored), profile, feature survey, docs, extracted data, wiki and runs. The wiki always has six reference pages: gyms and caps, trainers, Pokédex, moves, type chart, items.
- **Refs:** spec §5.9, §7

### D-004 · 2026-11-14 · Local @smogon/calc is part of the pipeline
- **By:** user (local copy rather than the website, Claude's call)
- **Scope:** general
- **Decision:** Run @smogon/calc locally in Node, fed with overrides from ROM data.
- **Why:** Hack data (types, stats, moves) differs from Showdown's; the local copy is scriptable, offline and reproducible.
- **Alternatives:** driving the calc.pokemonshowdown.com website.
- **Refs:** spec §5.6

### D-005 · 2026-11-14 · Own Lua bridge instead of mcp-mgba / mgba-mcp
- **By:** claude (user approved the design)
- **Scope:** general
- **Decision:** Write a small Lua bridge (JSON lines over TCP, batches, deferred press/advance/run_until) and our own MCP server on top.
- **Why:** dmang-dev/mcp-mgba is too low-level for goal tools, and struktured-labs/mgba-mcp has no input. We still borrowed ideas from both.
- **Refs:** spec §4, §5.1; commit 48eb908

### D-006 · 2026-11-14 · Comics are downstream; this project delivers the event log
- **By:** user
- **Scope:** general
- **Decision:** A separate script writer turns `events.jsonl` into 4-page comics, 5 chapters per badge. Higgsfield MCP does art and video later. This pipeline only exports visual reference assets.
- **Refs:** spec §6

### D-007 · 2026-11-14 · Default run rules (configurable per run)
- **By:** user
- **Scope:** general
- **Decision:** White-out ends the run; dupes and shiny clauses on; static and gift Pokémon count; Shedinja counts as a standard encounter; fishing and surf aren't separate; repel manipulation allowed; battle items allowed; Set style; wiki-fair hidden information; level caps on (next gym leader's highest), over-cap Pokémon benched, grinding up to the cap; cheats forbidden.
- **Refs:** spec §5.7; `pipeline/rom/templates/rules.yaml`

### D-008 · 2026-11-15 · Four-tier decision model
- **By:** claude (user approved)
- **Scope:** general
- **Decision:** Rules → code autopilot → tactical Claude with a decision packet → strategic planner → escalate to the user. A critic pass checks boss battles.
- **Refs:** `docs/superpowers/specs/2026-11-15-agent-decisions.md`

### D-009 · 2026-11-16 · Primary test ROM is Seaglass 3.0; vanilla Emerald is the reference fixture
- **By:** user
- **Scope:** general, rom:seaglass-3.0-b9f4d332
- **Decision:** Build and test against Pokémon Emerald Seaglass 3.0 (pokeemerald-expansion). Keep vanilla Emerald only for checking decoders.
- **Why:** Vanilla Gen 3 has no physical/special split. Starting with a hack forces hack support from day one.
- **Refs:** spec §9

## M0–M1 implementation (2026-11-16)

### D-010 · 2026-11-16 · Implement on a branch in place, not in a worktree
- **By:** claude
- **Scope:** milestone M1
- **Decision:** Work on branch `m1-bridge-state` in the main checkout.
- **Why:** The ROMs are git-ignored, so a fresh worktree wouldn't have them, and the live tests need them.
- **Cost if wrong / revisit when:** none while only one writer works at a time.

### D-011 · 2026-11-16 · Subagents write code; the main session reviews and runs live steps
- **By:** user (reviews in the main session); claude (live steps with the user)
- **Scope:** general (process)
- **Decision:** Sonnet subagents implement each task with offline tests. The main session reviews every task and runs every step that needs mGBA or the user.
- **Why:** Subagents can't drive the user's emulator or answer prompts.
- **Cost if wrong / revisit when:** live bugs show up later. Three did, and all were fixed (D-016, D-017, D-018).

### D-012 · 2026-11-16 · `onboard` merges into an existing profile and never overwrites it
- **By:** claude
- **Scope:** general
- **Decision:** Re-onboarding refreshes the SHA1 and fingerprint only. Symbols, mode signatures and verified state are kept.
- **Why:** Discovered addresses carry evidence that was costly to gather.
- **Refs:** `pipeline/rom/onboard.py`

### D-013 · 2026-11-16 · mGBA 0.11 nightly with `--script`; AppleScript menu automation dropped
- **By:** user (installed 0.11-9180); claude (dropped AppleScript)
- **Scope:** general
- **Decision:** `start.sh` launches mGBA with `--script bridge.lua`. On 0.10.x it prints the steps to load the bridge by hand.
- **Why:** Clicking mGBA's menus needs macOS Accessibility for the app that runs the script. In Claude Code that's a helper app at a versioned path, so the permission can't stick across updates.
- **Alternatives:** AppleScript UI automation (built, then removed).
- **Supersedes:** spec §10 "AppleScript automation of mGBA's menus".
- **Refs:** commit 9ccc27e

### D-014 · 2026-11-16 · Gen 3 checksum is a u16-word sum
- **By:** claude
- **Scope:** general
- **Decision:** The party-struct checksum sums the 24 decrypted u16 words mod 65536. The plan said "sum of 48 bytes", which was wrong.
- **Refs:** `pipeline/state/pokemon.py`

### D-015 · 2026-11-16 · Expansion struct layout pinned to pokeemerald-expansion 1.9.3
- **By:** claude
- **Scope:** rom:seaglass-3.0-b9f4d332, general for expansion hacks
- **Decision:** Decode party Pokémon and map/object structs with the 1.9.3 layouts. That release is closest to Seaglass 3.0 (Oct 2024).
- **Why:** Verified live: the Torchic decoded correctly (species 255, level 5, valid checksum).
- **Cost if wrong / revisit when:** another expansion hack built on 1.10+ may change bitfields (for example `ObjectEvent.graphicsId` became u16 in 1.9). Check the struct per hack.
- **Refs:** `EXPANSION_LAYOUT_SOURCE`

### D-016 · 2026-11-16 · Bridge buffers partial socket sends
- **By:** claude
- **Scope:** general
- **Decision:** The bridge keeps any part of a reply that one non-blocking `send` didn't write and flushes it on each frame.
- **Why:** Replies over about 128 KB of hex (a full RAM snapshot) were cut off, and the client timed out. Found live during discovery.
- **Refs:** commit 3886b3c

### D-017 · 2026-11-16 · gMain is found by its frame counter, not by pointer shape alone
- **By:** claude
- **Scope:** general
- **Decision:** `pick_gmain` requires `vblankCallback` at +0xC to be a ROM pointer and `vblankCounter2` at +0x24 to advance between snapshots.
- **Why:** On Seaglass, discovery first picked the address 4 bytes too high (gMain+4), so it read `savedCallback` as `callback2` and the overworld looked like a battle. The real gMain is 0x030014B4. Found and verified live.
- **Refs:** commit 690b823

### D-018 · 2026-11-16 · Emerald moves the save blocks on every warp
- **By:** claude
- **Scope:** general (Emerald bases)
- **Decision:** Always dereference `gSaveBlock1Ptr`/`gSaveBlock2Ptr` on each read, and never cache the base address.
- **Why:** Confirmed live: SaveBlock1 moved from 0x0200C9A0 to 0x0200C978 across one door.
- **Refs:** `pipeline/rom/discover.py` `step_location`

### D-019 · 2026-11-16 · gBattleTypeFlags found at the first trainer battle
- **By:** claude
- **Scope:** general
- **Decision:** Don't discover `gBattleTypeFlags` from wild battles.
- **Why:** It is 0 in a plain wild battle. Battle mode comes from `gMain.callback2` signatures instead.
- **Cost if wrong / revisit when:** M3 needs it to tell trainer, double and wild battles apart.

### D-020 · 2026-11-16 · Mode detection by `gMain.callback2` signatures
- **By:** claude
- **Scope:** general
- **Decision:** Each profile stores the overworld and battle `callback2` values. Seaglass: overworld 0x08179791, battle 0x08080549.
- **Refs:** `roms/seaglass-3.0-b9f4d332/profile.json`

### D-021 · 2026-11-16 · Per-ROM wiki moved to M4
- **By:** claude
- **Scope:** milestone M1 → M4
- **Decision:** Don't scaffold the llm-wiki in M1.
- **Why:** The `create-wiki` skill runs `git init`, which would make a nested repo inside this one. The wiki's content comes from M4 extraction anyway.
- **Cost if wrong / revisit when:** decide in M4 how to host the wiki (a subfolder without its own git, or a submodule).

### D-022 · 2026-11-16 · Parked: title-screen guard and the first-call connection reset
- **By:** claude
- **Scope:** milestone M2
- **Decision:** Defer to M2 Task 1: `read_state` reads junk when the SaveBlock pointer is garbage, and the MCP server's first bridge call is occasionally reset (2 times, then 0 of 40 in a stress test).

### D-023 · 2026-11-16 · Repo moved to `~/Documents/pet_projects/nuzlocke-pipeline`
- **By:** user
- **Scope:** general
- **Decision:** Moved. No tracked file had an absolute path. The venv was rebuilt and the Claude project memory copied to the new path key.

## Seaglass 3.0 findings (rom:seaglass-3.0-b9f4d332)

### D-024 · 2026-11-16 · Seaglass RAM profile (live discovery)
- **By:** claude + user (the user ran `nuz discover`)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** The addresses below are verified, with evidence in `profile_report.md`:
  - gPlayerParty 0x02019C20 and count 0x02019C1D
  - gEnemyParty 0x02019E78
  - gSaveBlock1Ptr 0x030051B8 and gSaveBlock2Ptr 0x030051BC
  - gMain 0x030014B4
  - SaveBlock offsets the same as vanilla

  Main RAM moved −0xA8CC from vanilla; IWRAM moved by about −0xBD4 to −0xE0C.
- **Cost if wrong / revisit when:** re-run discovery if a Seaglass patch version changes the ROM SHA1.

### D-025 · 2026-11-16 · Seaglass game settings for run-001
- **By:** user (desk book)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** Level caps ON, Hard Mode OFF, battle background ON, K.O. animation ON. The battle style option is still to check in START → OPTION; the pipeline sets Set.

### D-026 · 2026-11-16 · Seaglass documentation is the primary feature source
- **By:** user (supplied the docs)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** `docs/` holds the developer's PDF and the patch notes (D1/D2 in `hack_features.yaml`). Corrections from them:
  - EXP Share comes from Scott in Petalburg; it isn't on from the start.
  - Soft cap: you can reach the leader's max level, then EXP is halved, then cut further.
  - Shiny odds are 1 in 4096, so the shiny threshold is 16, not 8.
  - Auto-run is toggled with R.
  - IVs and EVs show on the Summary screen.
  - Many Pokémon have new types and movesets, so always use ROM data.

## M2 planning (2026-11-16)

### D-027 · 2026-11-16 · M2 exit check starts from the bedroom
- **By:** claude
- **Scope:** milestone M2
- **Decision:** The spec's "truck → lab → Route 101 grass" check becomes "bedroom → lab → Route 101 grass".
- **Why:** The test save is already past the truck. The route still covers stairs, doors, a map connection and grass.

### D-028 · 2026-11-16 · Walking never assumes one tile per press
- **By:** claude
- **Scope:** general
- **Decision:** After each press the executor accepts any position further along the planned path as progress, and re-plans if the player ends up off the path.
- **Why:** Seaglass has auto-run on R (D-026). Other hacks have running shoes or bikes.

### D-029 · 2026-11-16 · Find gObjectEvents through gPlayerAvatar
- **By:** claude
- **Scope:** general
- **Decision:** Find the player's object by `isPlayer` plus its coordinates. Then find `gPlayerAvatar` by `spriteId` and `objectEventId` to get the slot index and the array start.
- **Why:** The player can be in any of the 16 slots, so the coordinates alone don't fix where the array starts.

### D-030 · 2026-11-16 · Keep this decision log
- **By:** user
- **Scope:** general (process)
- **Decision:** Every decision is appended here as it is made: design choices, rulings, approach-changing fixes and per-ROM findings. Plans tell implementers to report decisions so the main session can log them.
- **Why:** It's a record for future improvements and for onboarding new ROMs.

## M2 implementation (2026-11-16)

### D-031 · 2026-11-16 · M2 modes are overworld, dialogue, battle and unknown
- **By:** claude
- **Scope:** milestone M2
- **Decision:** M2 detects only overworld, dialogue (script lock), battle and unknown. The spec's `menu` and `transition` modes come later.
- **Why:** Walking and dialogue only need these four. Fades and menus read as `unknown`, and goal tools refuse to run there.
- **Cost if wrong / revisit when:** if a start-menu flow or the bag (M3/M5) needs its own mode.

### D-032 · 2026-11-16 · Reconnect once, and only for idempotent bridge commands
- **By:** claude (Task 1 implementer, reviewed)
- **Scope:** general
- **Decision:** `EmuClient` resends once on a fresh connection after a reset, a broken pipe or the connection closing before any reply. This applies only when every command in the request is `ping`, `read_ranges`, `screenshot` or `save_state`. `press`, `advance`, `run_until`, `write_range` and `load_state` never retry.
- **Why:** Repeating a key press or a state load would change the game. Reads are safe to repeat. This fixes the first-call reset parked in D-022.
- **Refs:** commit e0b6ff9

### D-033 · 2026-11-16 · A garbage SaveBlock1 pointer reads as mode unknown
- **By:** claude
- **Scope:** general
- **Decision:** If the SaveBlock1 pointer isn't inside EWRAM (title screen, mid-load), `read_state` returns `mode="unknown"`, an empty party and zeroed position and frame, and skips the second round trip.
- **Refs:** commit e0b6ff9

### D-034 · 2026-11-16 · Tile rules ported from expansion 1.9.3
- **By:** claude (Task 2 implementer, reviewed)
- **Scope:** general
- **Decision:**
  - Moving in direction D from tile A to tile B is blocked if A blocks leaving in D, or B blocks entering from the opposite of D (`IsMetatileDirectionallyImpassable`).
  - "Water" is exactly the set of behaviours with `TILE_FLAG_SURFABLE`, which includes currents, water doors and waterfalls.
  - Arrow warps include the Abandoned Ship stairs (north) and the Shoal Cave entrance (south).
  - Both metatile-attribute tables are read as 512 u16 values each.
- **Why:** These are ported from the game source rather than guessed. Checked on vanilla Littleroot: 20×20, 3 warps, north connection to Route 101 (0,16).
- **Cost if wrong / revisit when:** later expansion versions may store metatile attributes as u32. Check per hack (Seaglass is confirmed live in Task 3).
- **Refs:** commit 5a354e1

### D-035 · 2026-11-16 · Find gObjectEvents by slot shape (supersedes D-029)
- **By:** claude
- **Scope:** general
- **Decision:** Find the player's object (flags bit 0 `active` and bit 16 `isPlayer`, little-endian u32, at the player's coordinates + 7). Then accept the array start `A = P − i·0x24` only if all 16 slots are well formed: either active with plausible coordinates, or cleared (flags 0 and localId, mapNum, mapGroup all 0xFF, as `ClearObjectEvent` leaves them). `gPlayerAvatar` is not discovered in M2.
- **Why:** Live on Seaglass, the player's `spriteId` is 0, so the avatar pattern matched 54,222 zero words. The slot-shape rule gives exactly one answer.
- **Cost if wrong / revisit when:** a hack that clears object slots differently would need its own "cleared" pattern.
- **Refs:** commits 4d6dba7, c837bd6, aa8555a

### D-036 · 2026-11-16 · Off-map cells are walkable only toward a map connection
- **By:** claude
- **Scope:** general (navigator, M2 Task 5)
- **Decision:** Treat backup-grid cells outside `[0,width) × [0,height)` as passable only on a side that has a map connection.
- **Why:** Live, the 7-tile margin around the Seaglass bedroom has collision 0 even though nothing is there.

### D-037 · 2026-11-16 · Seaglass map and object addresses
- **By:** claude (live discovery)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** gMapHeader 0x0200B04C, gBackupMapLayout 0x03002464 and gObjectEvents 0x0200564C, one candidate each. The ROM map decoder works on Seaglass: the bedroom is 9×8, and its stairs warp at (7,1) leads to map (1,0). The follower uses localId 0xFE.
- **Refs:** `roms/seaglass-3.0-b9f4d332/profile_report.md`

### D-038 · 2026-11-16 · World reader: grid re-read every time, map data cached, exits only in the overworld
- **By:** claude (Task 4 implementer, reviewed)
- **Scope:** general
- **Decision:**
  - The decoded ROM map data is cached per (group, num, layout pointer).
  - The live grid is re-read on every call, because doors and boulders change it.
  - `get_state(detail=True)` adds `exits` only in overworld mode; in battle or on the title screen the header and grid are garbage.
  - Profiles without `gObjectEvents` still load, with elevation 0, facing down and no objects.
- **Cost if wrong / revisit when:** a read in the middle of a warp can pair the old header with the new grid. The executor re-reads after a map change (Task 6), and this is parked otherwise.
- **Refs:** commit 3dda44a; verified live: bedroom 9×8, follower detected, facing updates

### D-039 · 2026-11-16 · A* cost model and ledge rules
- **By:** claude (Task 5 implementer, reviewed)
- **Scope:** general
- **Decision:**
  - Costs: a step is 1, a turn +0.5 (from the second step on, since the starting facing isn't used), tall grass +3 when avoiding grass, an NPC tile +20. The follower is ignored.
  - Ties break deterministically in the order up, down, left, right.
  - A jump tile can only be entered in its own direction and lands on the next tile, at cost 2.
  - Tiles at elevation 0 or 15 keep the current elevation.
  - A warp, door or arrow-warp goal may be entered despite its collision bit.
- **Why:** This is spec §11, left to the builder. Live check: bedroom (1,3) → stairs (7,1) gives right×6, up×2, and a wall target gives None.
- **Cost if wrong / revisit when:** diagonal ledges (JUMP_NORTHEAST etc.) aren't modelled yet; add them if a route needs them.
- **Refs:** commit 6bfe83b

### D-040 · 2026-11-16 · `walk_to` executor rules, and warps fire late
- **By:** claude (Task 6 implementer, reviewed and fixed live)
- **Scope:** general
- **Decision:**
  - After each press, interrupts are checked in this order: fainted, battle, map change, script lock.
  - A map change counts as `done` when the goal was a warp, door, arrow or off-map tile. Otherwise it is `interrupted/map_changed`.
  - **After stepping onto any warp tile, poll up to 180 frames for the map to change.** The map id only updates after the fade. Then wait until the mode is overworld and the same map has been read twice in a row.
  - Blocked edges last for the whole `walk_to` call. Three re-plans without progress means `stuck`, and any progress resets the count.
  - A turn that eats a press is retried once per tile and direction.
- **Why:** Live, the first version returned "reached" on the stairs tile before the warp fired. Seaglass's house stairs have behaviour 0x00, so only the warp list identifies them.
- **Cost if wrong / revisit when:** an NPC that moves away stays avoided until the next `walk_to`.
- **Refs:** commits fd07e97, a7f9049. Live: bedroom → stairs (8 steps), 1F → front door (6 steps, entered Littleroot 0.9 at (5,8)).

### D-041 · 2026-11-16 · Dialogue detection: lock byte, text buffer, menu cursor, window
- **By:** claude (Task 7 implementer, reviewed)
- **Scope:** general
- **Decision:**
  - Mode is `dialogue` when the field-controls lock byte is 1 (in the overworld).
  - A choice prompt is open when `gWindows[sMenu.windowId].bg != 0xFF` while locked.
  - On-screen text is `gStringVar4`.
  - `advance_dialog` presses A only when no prompt is open. `choose(n)` moves the cursor from `sMenu.cursorPos`, then presses A.
  - Discovery never presses A while a menu is open, and closes the menu with B.
  - With several candidates, discovery writes the one nearest the prior only if it is within 0x400 of it and clearly nearest. Otherwise nothing is written and the candidates go to `pending`.
- **Why:** Pressing A blindly at a Yes/No would accept offers and nicknames we didn't intend. The PC holds a Shiny Charm, so the probe must not withdraw anything.
- **Refs:** commit 2cf3f0a

### D-042 · 2026-11-16 · Seaglass dialogue symbols; lock byte chosen by ruling
- **By:** claude (live discovery, with the user correcting the PC location)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** gStringVar4 0x0203B124, sMenu 0x02018AD4 and gWindows 0x0203B9C0, one candidate each. For `sLockFieldControls`, four bytes behaved the same across two scripts (PC, TV). I excluded 0x02005671 (the follower object's frozen flag) and chose 0x03005644 (IWRAM, where vanilla keeps this flag). 0x0201F3D0 and 0x0201F510 are recorded as alternates.
- **Why:** For "is a script running", all four are equivalent signals. Revisit if a case appears where they disagree, such as the start menu or a cutscene.
- **Also learned:**
  - In Seaglass, the PC is at (0,1) in the bedroom, top-left (the user corrected me: (4,1) is the TV).
  - The PC tile doesn't use the vanilla PC behaviour 0x83.
  - The PC menu has 4 options: ITEM STORAGE, MAILBOX, DECORATION, TURN OFF.
- **Live result:** `interact("up")` returned `interrupted/choice_prompt` with "Berlioz booted up the PC. / What would you like to do?". `choose(3)` returned `done/closed`, back to the overworld.

### D-043 · 2026-11-16 · Don't locate objects from a screenshot
- **By:** claude (after a user correction)
- **Scope:** general (process)
- **Decision:** Find things to interact with from ROM and RAM data (`bgEvents`, object events, tile behaviours, text checks), not by eyeballing a screenshot. Discovery steps confirm the target by its text (for example "booted up the PC") and stop if the text doesn't match.
- **Why:** I mistook the TV for the PC from a screenshot. The text check would have caught that, and it fits D-001's no-vision principle.
- **Cost if wrong / revisit when:** M4 should expose a map's bg events (signs, PCs, TVs) so `interact` targets can be named.

### D-044 · 2026-11-16 · `get_state(detail=True)` lists the nearest tall grass
- **By:** claude
- **Scope:** general
- **Decision:** Detail state adds `tall_grass`: up to 8 walkable tall-grass tiles on the current map, nearest first (ties by row, then column).
- **Why:** The exit check needs "stand on Route 101 grass", and nothing else gave Claude grass positions without a screenshot. `find_encounter` (M5) will build on this.
- **Refs:** commits 9050e77, 12e15ed

### D-045 · 2026-11-16 · M2 exit check passed
- **By:** claude
- **Scope:** milestone M2, rom:seaglass-3.0-b9f4d332
- **Decision:** M2 is done. A fresh MCP server process was driven with only `get_state` and `walk_to`, zero screenshots:
  - bedroom stairs (1.1 → 1.0): 5 steps
  - front door (→ Littleroot 0.9): 6 steps
  - Birch's lab warp at (7,16) (→ 1.4): 17 steps
  - lab exit mat (→ 0.9): 1 step
  - north connection `walk_to(10,-1)` (→ Route 101 0.16 at (11,19)): 21 steps
  - tall grass (11,12): 15 steps

  Every goal returned `done` with the new map in `hint`. Interact and choose were verified at the PC (D-042).
- **Also learned (Seaglass):** Littleroot has tall grass (the Applin location). Littleroot's warps are the player's house (5,8) → 1.0, the rival's house (14,8) → 1.2 and the lab (7,16) → 1.4.

### D-046 · 2026-11-16 · Parked after M2
- **By:** claude
- **Scope:** milestone M3+
- **Decision:** Carried forward:
  - Split `pipeline/rom/discover.py` (864 lines) by step group before M3 adds battle discovery.
  - A read in the middle of a warp can pair the old header with the new grid (D-038).
  - Diagonal ledges are not modelled (D-039).
  - An NPC that moves away stays avoided for the rest of one `walk_to` (D-040).
  - The secondary metatile-attribute read could pass the ROM end (D-034, unlikely).
  - `gBattleTypeFlags` is still for M3 (D-019).

## M3 planning (2026-11-16)

### D-047 · 2026-11-16 · Battle preview shows the foe's moves from RAM (wiki-fair)
- **By:** claude (part of the M3 plan, pending user approval)
- **Scope:** general
- **Decision:** `battle_preview` lists the foe's moves and their damage, read from `gBattleMons` during battle.
- **Why:** Under the wiki-fair hidden-information rule (D-007), trainer movesets are public in the hack's docs, and wild movesets follow from the learnset. Showing them in the preview gives no knowledge the player couldn't look up.
- **Cost if wrong / revisit when:** if the user wants a stricter policy, hide foe moves until each has been used once.

### D-048 · 2026-11-16 · Calc runs Gen 9 mechanics, with per-move data from the ROM
- **By:** claude (pending user approval)
- **Scope:** general, rom:seaglass-3.0-b9f4d332
- **Decision:** `@smogon/calc` 0.12.0, pinned, generation 9.
  - Species types and base stats, and move power, type and category, are always overridden with ROM data.
  - Names unknown to calc fall back to Mew or Tackle with full overrides, and the preview flags `fallback`.
- **Why:** pokeemerald-expansion 1.9 defaults to the latest generation's battle config, and Seaglass changes many types, stats and moves (D-026).
- **Cost if wrong / revisit when:** if Seaglass's battle config uses an older generation's rules (crit multiplier, type chart), results drift. Check against an in-battle damage roll during the exit check.

### D-049 · 2026-11-16 · Node installed with Homebrew
- **By:** user ("install node")
- **Scope:** general (environment)
- **Decision:** Node 26.13.1 and npm 11.20.0 via `brew install node`. The calc's npm dependencies are pinned in `pipeline/calc/package-lock.json`.

### D-050 · 2026-11-16 · ROM tables found by their name strings
- **By:** claude (pending user approval)
- **Scope:** general
- **Decision:**
  - Inline-name tables (species, abilities, items) are found from two consecutive names, which also give the stride.
  - The move table is found from the u32 pointers to its name strings.
  - The struct layout comes from expansion 1.9.3, with offsets computed by C alignment rules, because the header comments are wrong.
  - Every table is verified against known values: Pound is Normal/Physical, 40 power, 35 PP; Bulbasaur is Grass/Poison.
- **Why:** Seaglass ships no symbol file. Name strings survive hacks better than code patterns do.

## M3 battle + calc (2026-11-16)

### D-051 · 2026-11-16 · User approves the M3 plan and D-047, D-048, D-050
- **By:** user
- **Scope:** milestone M3
- **Decision:** the M3 plan (`docs/superpowers/plans/2026-11-16-m3-battle-calc.md`) is approved as amended by D-052. D-047, D-048 and D-050 are approved.
  - D-047 stays as written: the preview shows the foe's moves. The user's reason: knowing the opponent is part of Nuzlocke skill ("understanding the game"), so it isn't cheating.
  - Process: the main session supervises and does every review itself (no reviewer subagents); implementers are Sonnet subagents; the main session runs all live steps with the user.
- **Why:** user review on 2026-11-16, after a session handover.
- **Refs:** D-047, D-048, D-050

### D-052 · 2026-11-16 · STAB is checked, and uses the Pokémon's in-battle types
- **By:** user raised STAB; claude chose the fix (user approved D-048 earlier, this refines it)
- **Scope:** milestone M3
- **Decision:**
  - @smogon/calc applies STAB (1.5×, 2× with Adaptability) itself from the attacker's types and the move's type. Gen 3-era hacks have no Tera, so no Tera type is ever passed.
  - The types sent to the calc are the current battle types from `gBattleMons`, not the species table's, so Seaglass retypes and in-battle type changes get the right STAB and matchups. The species-table types are only a fallback.
  - New tests: Task 1 `test_stab_applied` (about 1.5× when only the attacker's type changes); Task 5 `test_overrides_take_rom_types` now asserts the battle types are used. Added as Review Focus item 6.
- **Why:** D-048 overrode types from the species table, which is right for Seaglass retypes, but would miss in-battle changes. And nothing tested STAB.
- **Cost if wrong / revisit when:** if the `types` field in `gBattleMons` is found at the wrong offset, STAB breaks quietly. Task 3 confirms the offset live: Torchic must read FIRE.
- **Refs:** plan Task 1, Task 5, Review Focus 6

### D-053 · 2026-11-16 · Calc service details (Task 1)
- **By:** claude (implementer findings, controller review)
- **Scope:** milestone M3
- **Decision:**
  - @smogon/calc deep-merges `overrides` arrays by index and clones inputs through the same merge, so a one-type override on a two-type species kept the second type (the STAB test caught it). `calc.mjs` sets `types` directly and re-pins them on every clone.
  - Percentages are floored to one decimal, as Showdown does (`floor(dmg*1000/hp)/10`).
  - Parity: all 3 fixture cases (Garchomp EQ → Heatran, Torchic Ember → Zigzagoon L5, Marshtomp Water Gun → Geodude L15) match calc.pokemonshowdown.com exactly on raw damage and %. The site's numbers were taken from the page's own `calc` engine rather than by typing the sets into the form.
  - `start.sh` is a one-line exec, so the `npm ci` bootstrap lives in `launch.py` (`ensure_calc_deps`). It only warns if npm fails.
- **Cost if wrong / revisit when:** if a later @smogon/calc changes how `clone` works, type pinning breaks. The STAB test guards it.
- **Refs:** cb4c3a8, c3b2ee7, `tests/fixtures/calc_parity.json`

### D-054 · 2026-11-16 · The battle preview covers turn order, accuracy, status and status moves; the type chart comes from the ROM
- **By:** user (asked for it, and approved the design); claude (design and research)
- **Scope:** milestone M3, general
- **Decision:**
  - New plan Task 5, `pipeline/battle/mechanics.py`, with pure rules: who moves first (priority, then speed with stat stages, paralysis, items, abilities, Tailwind and Trick Room); hit chance (accuracy and evasion stages, accuracy abilities and items, never-miss cases); chance to act (sleep turns, freeze, paralysis, confusion, infatuation, recharge); whether a status move works and why not (type, ability, Substitute, Safeguard and terrain immunities, already statused, gender rule for Attract, stat at ±6); and secondary-effect chances (Serene Grace, Shield Dust, Sheer Force).
  - The gen-dependent numbers live in one table, selected per ROM by `profile.mechanics.gen` plus overrides. Seaglass is Gen 9: expansion 1.9.3 sets every `B_*` config to `GEN_LATEST` = Gen 9, frostbite is off, and the Seaglass docs and patch notes mention no mechanics overrides.
  - Task 2 also reads priority, effect, target, hit count, crit stage, flags and secondary effects for moves, gender ratio for species, and the type chart (`gTypeEffectivenessTable`, u16 [21][21]). These are the same fields the M4 Moves and Type chart wiki pages need, so they're extracted once (spec 5.3, 5.9). The ROM chart is diffed against Gen 9, and if they differ it's fed to the calc and to the immunity checks.
  - The MoveInfo bitfield offsets past 0xE are computed with C rules (a u32 field never straddles a word; the header's "end of word" comments are wrong) and verified with anchors: Quick Attack +1, Ember 10% burn, Sleep Powder powder, Growl sound.
  - Tasks 3 and 4 also decode `status1`, `status2`, item, personality (nature and gender), IVs and the 3 types. Weather, screens and field RAM are parked until a `field` discovery step, and the preview says when they're unknown.
  - Tasks 5–7 are renumbered 6–8.
- **Why:** In a Nuzlocke, these decide fights more often than raw damage does (a full paralysis, a 70%-accuracy move, a Thunder Wave into a Ground type). The rules are shared across games, but the numbers change by gen (paralysis speed ×0.25 → ×0.5 in Gen 7, confusion self-hit 50% → 33%, sleep 2–5 → 1–3 turns).
- **Alternatives:** leave it to the LLM's general knowledge (gets gen-specific numbers wrong, and costs tokens every turn).
- **Cost if wrong / revisit when:** if Seaglass changed a `B_*` config, a number drifts. Revisit when a live observation disagrees, for example sleep lasting more than 3 turns or paralysis speed not halving. Record it as a `mechanics.overrides` entry with evidence.
- **Sources:** pokeemerald-expansion `expansion/1.9.3`: `include/config/battle.h`, `include/config/general.h` (GEN_LATEST = GEN_9), `include/constants/battle.h`, `include/pokemon.h`, `src/data/types_info.h`.
- **Refs:** plan Tasks 2–6, Review Focus 7–8

### D-055 · 2026-11-16 · Seaglass ROM tables found; Seaglass's structs are not exactly expansion 1.9.3
- **By:** claude (implementer findings, controller verified)
- **Scope:** rom:seaglass-3.0-b9f4d332, general
- **Decision:**
  - Tables (entry 0 / stride / count): species 0x088F0780 / 0xD0 / 387, moves 0x086D29E0 / 0x38 / 867, abilities 0x086E15B0 / 0x1C / 312, items 0x0867E77C / 0x54 / 717, type chart 0x084C2E0C. Recorded in `profile.json → rom_tables`.
  - Names are stored in Title Case ("Bulbasaur"), so the finders try upper case and then Title Case.
  - **The struct layouts differ from the 1.9.3 headers. Anchors are authoritative:**
    - MoveInfo has an extra u32 @0x10 (argument-like).
    - The priority/flags word is @0x14, with an extra bit at 26 that shifts biting through powder by +1.
    - The second flag word is @0x18 (dance 0 … ignoresSubstitute 13).
    - `additionalEffects` is @0x24.
    - ItemInfo names are 44 bytes.
    - The type chart is u32 [21][21] (uq4_12_t is 4 bytes).
    - Verified against 17 moves: Quick Attack +1, Extreme Speed +2, Protect +4, Ember 10% burn, Fire Fang 10% burn + 10% flinch, Sleep Powder powder, Growl sound, and others.
  - Seaglass type chart = Gen 9, with no differences. A second, older-style chart (Ghost/Dark → Steel 0.5) sits at 0x084BA090, but nothing in the ROM points to it, while 3 code pointers reference 0x084C2E0C. So the engine uses the Gen 9 one.
  - **Seaglass hack change:** every starter has a 50/50 gender ratio (127), e.g. Bulbasaur, Charmander, Squirtle, Pikachu. Other species keep vanilla values (Chansey 254, Magnemite 255, Tauros 0, Clefairy 191).
  - The EFFECT_* names come from the 1.9.3 enum (`pipeline/rom/data/expansion_1_9_3_move_effects.json`). They're confirmed for SLEEP, PARALYZE, ATTACK_DOWN, PROTECT and HIT.
- **Why:** The anchors decide, and the headers are only priors (D-050). The extra MoveInfo field suggests Seaglass's expansion is a later version than 1.9.3.
- **Cost if wrong / revisit when:** if Seaglass is on a later expansion, the EFFECT_* ids for later-added effects and the BattlePokemon layout may shift too. Task 3 must confirm every BattlePokemon offset live, not from the 1.9.3 header. If a status-move effect name looks wrong for a move, re-derive the enum.
- **Refs:** a5a2f1e, `pipeline/rom/tables.py`, task-2 report

### D-056 · 2026-11-16 · Seaglass battle RAM discovered (Task 3)
- **By:** claude (live discovery; one rule from the user)
- **Scope:** rom:seaglass-3.0-b9f4d332, milestone M3
- **Decision:**
  - `gBattleMons` 0x02000360, stride 0x60. Each field was found by value, and the result equals the 1.9.3 BattlePokemon with C alignment: moves 0xC, IVs 0x14, stat stages 0x18, ability 0x20, types[3] 0x22, pp 0x25, hp 0x2A, level 0x2C, maxHP 0x2E, item 0x30, nickname 0x32, personality 0x4C, status1 0x50, status2 0x54, otId 0x58. Item, status1 and status2 are `inferred` (they were zero at discovery) until a non-zero value is seen.
  - `gActionSelectionCursor` 0x02000834, `gMoveSelectionCursor` 0x02000838 (u8). `gDisplayedStringBattle` 0x020000CC.
  - `gBattlerControllerFuncs` 0x03002244. `battle_signatures`: action_menu 0x0805CD35, move_menu 0x0805D5CD.
  - Rules learned while finding the controller: a battle controller pointer is a Thumb function pointer, so it's odd, which ruled out 2 data-pointer look-alikes. Entry 0 must also return to the action-menu value after B.
  - **Seaglass:** "Wild X appeared!" waits for A before the FIGHT menu shows, so the text anchor is "What will" (the action prompt). "Got away safely!" also waits for A.
  - **User rule (ledger R9):** every path that ends a battle (discovery RUN, `battle_turn`, `catch`) advances the end text until `gMain.callback2` equals the overworld signature for 30 consecutive frames. During the fade, the reader briefly reports mode "dialogue" with stale text, so the first non-battle reading isn't enough.
  - The discovery move-cursor check uses Right/Left (+1) when the lead knows fewer than 3 moves, so it never steps onto an empty slot.
  - Discovery now merges `rom_tables`, `layouts`, `battle_signatures` and `mechanics` (they were dropped before).
- **Why:** 3 live runs on Route 101: Wurmple Lv2, Sentret Lv3 and Zigzagoon Lv2, each ended by RUN, with no move selected.
- **Cost if wrong / revisit when:** if `gBattleMons` turns out to be a copy, HP won't update after damage. Task 4's live check confirms it.
- **Refs:** 850701b, df795a4, 2179f73, f63d6d2

### D-057 · 2026-11-16 · Battle reader checked live; Seaglass battle text flow
- **By:** claude (live checks; a controller fix)
- **Scope:** rom:seaglass-3.0-b9f4d332, milestone M3
- **Decision:**
  - `read_battle` was checked live against a wild Hoothoot Lv3. Names, HP, PP, stats, IVs, nature, gender, abilities, moves and stat stages are all correct: Growl showed as atk −1. `gBattleMons` is live data, not a copy: PP went 32→31 and HP 17→10→4→0 as the turns played.
  - In battle, `prompt` comes from the controller (`battle_signatures.yes_no`, to be learned at the first real prompt) or from the prompt-text patterns (delete a move, stop learning, use next Pokémon, nickname). The overworld sMenu rule gave false prompts during battle text because sMenu is stale in battle.
  - `read_battle(..., was_in_battle=True)` returns `ended` on the overworld callback. A plain read outside battle returns None.
  - **Seaglass text flow:** almost every battle message waits for A ("Wild X appeared!", "Got away safely!", "fainted!", EXP, "grew to LV."). The level-up stats box takes 2 more A presses. "learned X!" is followed by the overworld. A learned move with a free slot asks nothing.
  - **Seaglass ability changes seen:** Hoothoot Analytic/Keen Eye/Tinted Lens; Torchic Blaze/Defiant/Speed Boost; Sentret Run Away/Keen Eye/Fur Coat.
  - **Lesson:** a polling loop of mine pressed A 3 times after the battle had ended (it was harmless here, since the player faced empty grass). Every A-advancing loop must stop as soon as the phase is `ended`, then wait for a stable overworld (R9). Task 7 tests this.
- **Refs:** e67ff99, f4da2b0

### D-058 · 2026-11-16 · Post-battle handling is a screen-driven loop; evolution is Claude's decision
- **By:** user (raised the cases: several level-ups, several moves, evolution, other endings); claude (design)
- **Scope:** milestone M3 (plan Task 7), general
- **Decision:**
  - After a battle, `battle_turn` reacts to what is on screen in a loop, never with a fixed number of A presses:
    - EXP for one or more Pokémon, several level-ups and their stats boxes, moves learned into free slots: press A.
    - A learn-move prompt with 4 moves known, "use next Pokémon?" and a nickname prompt: stop with `interrupted/choice_prompt` and a `prompt_kind`.
    - The trainer-battle party menu: `interrupted/choose_switch`.
    - A trainer win followed by overworld dialogue: `done/battle_won` with "dialogue open".
    - Whiteout: `done/battle_lost`.
  - **Evolution** stops with `interrupted/evolution` (from → to), and Claude chooses `allow` or `cancel` in the next call. Cancelling is a Nuzlocke strategy choice (for example, to learn moves earlier), so it isn't the code's to make. B is never pressed after the first KO of a turn, except as that explicit cancel.
  - **Unknown screens:** if `gMain.callback2` is not a known signature, nothing is pressed and the result is `interrupted/unknown_screen`. Each new screen (evolution, Pokédex page, naming, party menu) is recorded in `mode_signatures` the first time it's seen.
- **Why:** pressing A or B through unknown screens can cancel an evolution, skip a nickname, or answer a learn-move prompt. These are rare but permanent mistakes in a Nuzlocke.
- **Cost if wrong / revisit when:** a screen that has no known signature stops the run until it's recorded. That's intentional: the first time costs a stop, never a wrong press.
- **Refs:** plan Task 7

### D-059 · 2026-11-16 · Learning a move over 4 is Claude's reasoned choice, from a decision packet
- **By:** user (Claude must decide which move to replace, or skip, and reason about it); claude (design)
- **Scope:** milestone M3 (plan Tasks 6–8), general
- **Decision:**
  - At a learn-move prompt, the executor stops and attaches `move_learn_packet`. Each of the 5 options (forget slot 0–3, or skip) gets: the new and current moves' data, STAB and physical/special fit against the mon's Attack and Sp. Atk, the type coverage of the resulting set by the ROM type chart (gains and losses), redundancy, whether a status, setup or priority move is kept, and upcoming level-up moves and evolution.
  - The code never recommends. Claude reasons over the packet and calls `learn_move(forget, reason)`, and the reason goes to the event log. That follows spec agent-decisions §2, which says Claude picks from a code-built packet.
  - `learn_move` drives the yes/no box and the forget-move screen by RAM cursors. The screen's callback2 and cursor are discovered live at the first real prompt (`--only learn_move`).
  - Level-up learnsets and evolutions are read in M3, found by anchor because Seaglass's SpeciesInfo is 0xD0 bytes. That's the part of M4 extraction the packet needs. TM, tutor and egg learnsets stay in M4.
  - The evolution stop (D-058) gets `evolution_packet`: stats, types and moves before and after.
- **Why:** In a Nuzlocke, a moveset is hard to undo (a relearner may not exist, and TMs are single-use in Gen 3-style hacks). Losing coverage or the only status move can cost a run.
- **Cost if wrong / revisit when:** if the packet lacks relearner or TM availability, Claude may undervalue a move it can't get back. Revisit when the M4 wiki adds TM and tutor locations.
- **Refs:** plan Tasks 6, 7, 8

### D-060 · 2026-11-16 · Battle mechanics module (Task 5)
- **By:** claude (implementer choices, controller review)
- **Scope:** milestone M3
- **Decision:**
  - `pipeline/battle/mechanics.py`: one table of gen numbers (Gen 3, 6 and 9 checked: paralysis speed 0.25/0.25/0.5, confusion self-hit 0.5/0.5/0.33, sleep 2–5/1–3/1–3, crit 2×/1.5×/1.5×). Seaglass's profile has `mechanics.gen = 9`.
  - Sleep follows expansion's turn-start logic: the counter decrements before the move and the Pokémon acts on the turn it wakes. So it acts when `sleep_turns` ≤ 1, or ≤ 2 with Early Bird. This was checked against the expansion code and supersedes the plan's "p = 0 while turns > 0".
  - The type-chart immunity check for status moves applies only to Electric paralysis moves (Thunder Wave on Ground). Applying it to every status move would wrongly stop Glare on Ghost (Gen 4+). Status immunities by type (Electric, Fire, Poison/Steel, Ice, and Grass to powder) are separate checks.
  - Moves are accepted as the `Move` dataclass or a dict. Task 6 must enrich BattleMon move dicts with priority, effect, flags and secondaries from `RomTables`, and add a `thaws_user` flag to `Move` (until then, a short list of thawing move names is the fallback).
  - The field side keys are `tailwind`, `mist`, `safeguard`, `reflect`, `light_screen` and `aurora_veil`, for the future `field` discovery step.
- **Cost if wrong / revisit when:** speed ties use unrounded floats, which can differ from the game's integer maths by one point near a tie. The preview flags ties within 1 point as "tie".
- **Refs:** 64085f6

### D-061 · 2026-11-16 · Weather, terrain and screens reach the calc, tracked from battle text until RAM is found
- **By:** user (asked whether weather and terrain are in the calc); claude (design)
- **Scope:** milestone M3 (plan Tasks 6, 7)
- **Decision:**
  - The preview passes the battle field (weather, terrain, Reflect, Light Screen, Aurora Veil and Tailwind per side, Trick Room) to @smogon/calc's `Field` and to the mechanics rules on every calc. That replaces D-054's "only when known".
  - The field RAM (`gBattleWeather`, `gFieldStatuses`, `gSideStatuses`) stays parked. Until it's discovered, a `FieldTracker` in the executor reads the battle text that announces every start and end, with turn counters. That covers weather already up at battle start ("Rain continues to fall."). The source is marked `text`, and RAM replaces it once discovered.
  - The phrases are confirmed against the ROM's battle string table.
- **Why:** rain or sun changes Fire and Water damage by ×1.5 or ×0.5, and screens halve damage. A preview without them is wrong exactly in gym and weather-team fights. The player reads the same text, so tracking it is fair.
- **Cost if wrong / revisit when:** a missed or reworded line leaves the field stale. Each new phrase is logged. Discover the field RAM in the first weather battle (`--only field`), and the RAM then wins.
- **Refs:** plan Tasks 6, 7

### D-062 · 2026-11-16 · Preview and decision packets (Task 6)
- **By:** claude (implementer choices, controller review)
- **Scope:** milestone M3, rom:seaglass-3.0-b9f4d332
- **Decision:**
  - **Each damage row in `battle_preview`:** min/max %, KO chance, hit %, `expected_pct` (mid % × hit × act chance), `critMaxPct` and `crit_chance`. The crit columns are the worst case the agent-decisions spec requires.
  - **Top level:** turn order with the assumed moves, chance to act, status, and the field (weather, terrain, screens) with its source.
  - **Foe EVs:** inferred per stat when the RAM stats don't reproduce at EV 0 (trainer mons); `stats_note` says so.
  - **Learnsets and evolutions (Seaglass):** the SpeciesInfo `levelUpLearnset` pointer is @0x8C and `evolutions` @0x98, with stride 0xD0, verified on Torchic (Ember 6, evolves 16), Combusken (36) and Wurmple (Silcoon/Cascoon). Level 0 in a learnset means the move is learned on evolution (e.g. Combusken's Double Kick), and it's shown as `on_evolution`. EVO_* names are vendored from expansion 1.9.3.
  - **Seaglass learnset changes seen:** Torchic gets Flame Burst at 28 and Flamethrower at 46, and Combusken gets Spirit Break at 27.
  - The ROM type-chart patch path exists but is empty for Seaglass, whose chart is Gen 9.
  - Dragon Cheer doesn't count toward crit stage (doubles only), parked.
- **Refs:** 01033bf, 48e4926, 37aa9c6, a0b0625

### D-063 · 2026-11-16 · The pipeline tracks the full battle-condition set itself, for every ROM
- **By:** user (track what SoulGold's Battle Status Info shows, in the pipeline, because most ROMs lack that screen); claude (design)
- **Scope:** general, milestone M3 (new plan Task 8; MCP tools and the exit check are now Task 9)
- **Decision:**
  - The pipeline keeps its own battle-condition model: hazards with layers; side effects, field effects and weather/terrain with turns left; about 40 per-battler volatiles with counts where they exist; the turn number; last moves; and a choice lock. The target list is SoulGold v1.2.1's Battle Status Info screen, read from that ROM's label strings, plus the Smogon battle-conditions article and the user's snapshot list.
  - The model is built from what every Gen 3-engine ROM has: (1) the already-read `status1`/`status2` bits, decoded fully; (2) discovered expansion arrays (`gStatuses3`/`gStatuses4`, `gDisableStructs`, side and field statuses and timers, `gBattleWeather`, the turn counter) once found; (3) battle text with confirmed phrases. Each item records its source.
  - It never relies on a hack's own info screen. Seaglass has only expansion's debug-menu strings, and most ROMs have neither.
  - The conditions feed legal moves (Taunt, Encore, Disable, Torment, Imprison, Heal Block, Throat Chop, Gravity, choice lock), immunities and accuracy, the calc field, an end-of-turn HP line, countdown warnings (Perish, Yawn), and hazard damage on switch-in.
  - The RAM homes are discovered opportunistically: the tracker queues before-and-after snapshots when it sees a condition start, and `--only conditions` resolves them later.
- **Why:** end-of-turn chip, hazards, move locks and countdowns are where Nuzlocke deaths come from, and a text-only player would track them too.
- **Cost if wrong / revisit when:** a condition announced by unfamiliar wording goes untracked until its phrase is added. Each unknown battle line is logged, so missing phrases show up. For non-expansion bases (vanilla, CFRU), the RAM tier uses that base's priors.
- **Refs:** plan Task 8, `.superpowers/sdd/2026-11-16-m3-battle-calc/battle-conditions-research.md` (workspace, git-ignored; the source list is above)

### D-064 · 2026-11-16 · Battle executor checked live (Task 7)
- **By:** claude (live checks, two fix rounds)
- **Scope:** milestone M3, rom:seaglass-3.0-b9f4d332
- **Decision:**
  - `battle_turn` won wild battles live, played only through `battle_turn` (Sentret Lv3, Zigzagoon and Sentret, all with Ember). Damage matched the preview: Ember did 9 against a predicted 7–10.
  - **New `{"advance": true}` action (ledger R10).** Battle intros wait for A in Seaglass, so `advance` presses A through battle text up to the next decision point. A move, run or switch requested during text is refused with a hint, and nothing is pressed.
  - **Transient callbacks.** After the last battle text, `gMain.callback2` passes through a transition callback (0x8179b31 on Seaglass) before the overworld. An unknown callback now counts as `unknown_screen` only after it stays unchanged for 120 frames, with no presses in the meantime. Every value seen is returned in `transient_callback2`.
  - Text read while callback2 isn't the battle signature is kept out of the battle log, which drops stale overworld text.
  - **Not live yet:** `switch` (needs the party-menu discovery), `catch` (needs the `bag` discovery to record `mode_signatures.bag` and the balls pocket, after the rival), `learn_move` and its discovery (at the first real 4-move prompt; discovery stops on the forget screen without pressing), and the A = Yes / B = No yes/no assumption. No tool answers the use_next, nickname or shift prompts yet; Task 9 adds a generic `answer_prompt(yes|no)`. Results carry `new_events`, which nothing persists yet (event log: M5).
  - **Seaglass text** is Gen 3 style. About a dozen modern field phrases aren't in the ROM; they're kept as fallbacks, and the ROM's own wording was added.
- **Refs:** 502db36, a416732, 72323c7, f3a3e29, 3c66810

### D-065 · 2026-11-16 · Battle conditions tracker (Task 8)
- **By:** claude (implementer choices, controller review with CodeGraph)
- **Scope:** milestone M3, rom:seaglass-3.0-b9f4d332
- **Decision:**
  - `pipeline/battle/conditions.py` is a `ConditionsTracker` that wraps Task 7's FieldTracker. It covers hazards with layers, side and field effects with turns, about 40 volatiles, the turn number, last and first move, and the choice lock. `condition_rules.py` turns them into legal-move blocks, ground and immunity changes, accuracy, an end-of-turn HP line, countdown warnings and switch-in hazard damage. `preview_conditions.py` passes Gravity, Magic Room, Wonder Room and the hazards to @smogon/calc and notes anything it can't model (Ion Deluge, the Sports, the Pledges, G-Max).
  - All 121 condition phrases were found in Seaglass's battle strings. Steelsurge, the Pledges and G-Max are tracked too, because their phrases exist.
  - `status2` is fully decoded (22 fields). **The RAM tier is gated on confirmation:** the Seaglass `status2` offset is still inferred, so RAM may add conditions but never delete text-tracked ones, and any disagreement is noted. When text starts a condition that the RAM bit also shows, a `confirm_status2` event is queued. Once one is seen live, the controller marks the offset confirmed in the profile.
  - The discovery queue and the `--only conditions` resolver handle the clear cases. The bit priors for `gStatuses3` and the rest come from the expansion headers as recalled; a wrong prior only leaves the item pending.
  - Still unconfirmed live: how the ROM renders its name and side placeholders ("Foe X", "your team"). That gets checked in the exit check.
- **Refs:** ca693fd, 35d7d91

### D-066 · 2026-11-16 · MCP battle tools (Task 9, code)
- **By:** claude (implementer choices, controller review)
- **Scope:** milestone M3
- **Decision:**
  - New MCP tools: `battle_preview`, `battle_turn` (move, switch, run, advance, evolution), `catch`, `learn_move(forget, reason)`, and `answer_prompt(yes|no, reason)` for the use-next, nickname and shift prompts. `answer_prompt` refuses learn-move and stop-learning prompts and points to `learn_move` instead. One BattleActor, CalcService and RomTables per server context; the calc closes on exit.
  - `get_state` in battle adds a compact `battle` block. `walk_to`, `interact`, `advance_dialog` and `choose` add "battle started: call battle_turn({'advance': true})" when a battle stops them, and press nothing more.
  - `--only bag` records `mode_signatures.bag` and `layouts.Bag.balls_pocket`. The pocket index can't be found from RAM alone, so the step asks a third question ("is the Poké Balls pocket showing?").
  - README isn't updated yet. Do it with the exit-check commit.
- **Refs:** fdf7d4e

### D-067 · 2026-11-16 · M3 exit check: rival won with preview + battle_turn only
- **By:** claude (controller, live)
- **Scope:** milestone M3, rom:seaglass-3.0-b9f4d332
- **Decision:** The battle part of the M3 exit check passes. Four findings were fixed in 5072c36 (D-068).
- **Why (evidence, live on run-001):**
  - **Route.** Route 101 → Oldale (healed) → Route 103 with `walk_to` across connections. On the way there were two wild battles, with Zigzagoon Lv3 and Hoppip Lv4, and then the rival, MAY with Mudkip Lv5. All three were won with `battle_turn`, every move chosen from the preview.
  - **Rolls.** Every damage roll fell inside the preview's range:
    - Ember on Zigzagoon: 10/16, preview 9–12.
    - Tackle: 3, preview 3–4.
    - Ember on Hoppip: 14, preview 14–18.
    - Absorb: 1.
    - Scratch on Mudkip: 5, 5 and 6, preview 5–6.
    - Mudkip's Tackle: 4 each, preview 4–5.
  - **Blaze** at exactly 1/3 HP lifted Ember's preview from 15–20% to 25–30%.
  - **Showdown parity.** The calc.pokemonshowdown.com page's own `calc` engine (gen 9, IVs, EVs and nature from RAM) matched exactly on rival turn 1:
    - Scratch 5–6, guaranteed 4HKO.
    - Ember 3–4, possible 5HKO.
    - Tackle 4–5, 0.1% to 4HKO.
  - **Growl** stages fed the calc: Scratch went from 31–44% to 25–31% after the foe's Growl.
  - **Battle ends.** Each one waited for the stable overworld. The rival's post-battle dialogue stopped as dialogue and was not pressed through. Transient callback2 0x08179B31 was seen again after the battle, and 0x081E294D on leaving the bag after USE.
  - **Text rendering.** The ROM writes the foe side as "Foe Mudkip" and the wild one as "Wild X". The trainer intro decodes as "�� TRAINER MAY": two undecoded bytes come before the trainer class. This is cosmetic and only shows in hints.
- **Findings (fixed in D-068):**
  - F1: stat stages were not shown anywhere.
  - F2: the doc said % of current HP, but the numbers are % of max HP.
  - F3: the trainer-flags rule was wrong.
  - F4: the bag pocket and cursor rule was too loose.
- **Not covered:**
  - A = Yes / B = No at a battle prompt and `answer_prompt`: no prompt has appeared yet.
  - `learn_move` live: no 4-move prompt yet.
  - A `confirm_status2` event: none seen.
  - `walk_to(avoid_grass=True)` crossed grass twice. The grass cost (3 per tile) is soft by design (M2), so this is not a bug.
- **Cost if wrong / revisit when:** if a later battle rolls outside the preview, re-run the parity case for it.
- **Refs:** 5072c36, `.superpowers/sdd/2026-11-16-m3-battle-calc/progress.md`

### D-068 · 2026-11-16 · Trainer-flag and bag discovery rules fixed; Seaglass values recorded
- **By:** claude (controller ruling, implementer fix, controller review)
- **Scope:** milestone M3, general, rom:seaglass-3.0-b9f4d332
- **Decision:**
  - **`gBattleTypeFlags`.** A candidate is a u32 with bit 3 set in the trainer battle and the same value minus bit 3 in a wild battle. Two snapshots, wild then trainer; the overworld snapshot is dropped. On a tie, take the single candidate below `gBattleMons` within 0x1000 bytes.
  - **Bag position.** The pocket byte must survive both Right/Left and Left/Right cycles. Cursor = pocket + 3 + 2 × pocket value: vanilla `struct BagPosition`, `cursorPosition[pocket]`. The pocket is read as a u8.
  - **Preview.** Gets a `boosts` key with the non-zero stages. The doc says % of max HP.
- **Why:**
  - **Flags.** Live, the flags read 0x4 in a wild battle; bit 2 is set in every local battle. They read 0xC in the trainer battle, and the value persists into the overworld after a battle. The old rule (0 in the overworld and in the wild) gave 109 candidates. The new rule gives 3: 0x020002C0, 0x0201ACD0 and 0x03007C78. 0x020002C0 sits below gBattleMons (0x02000360), and live it reads 0x4 in a later wild battle.
  - **Bag.** The bag graphics buffers (0x0202E000–0x02031FFF) cycle with the keys too. That gave 2 pocket and 53 cursor candidates; the structural pair leaves one.
- **Seaglass values (all recorded live by `nuz discover --only trainer|bag`):**

  | Symbol / value | Seaglass |
  |---|---|
  | `gBattleTypeFlags` | 0x020002C0 |
  | `gBagPosition` | 0x0200B0EC |
  | pocket byte | +5 = 0x0200B0F1 |
  | cursor | 0x0200B0F6 |
  | Poké Balls pocket | index 1 |
  | `sb1.bagPokeBalls` | SaveBlock1+0x740 |
  | `sb2.encryptionKey` | SaveBlock2+0xAC (vanilla offset) |
  | bag callback2 | 0x0814E8D9 |

  The trainer step ran on saved snapshots of the rival battle, through the real step code. The live run had been taken before the rule fix, in the wrong order.
- **Cost if wrong / revisit when:** a hack with a different `BagPosition` layout leaves the bag pending; the counts are in the evidence. A hack whose wild flags differ in more than bit 3 leaves the flags pending.
- **Refs:** 5072c36

### D-069 · 2026-11-16 · catch waits and verifies its bag presses; battle outcome spans calls
- **By:** claude (controller ruling from live runs, implementer fixes, controller review and guard)
- **Scope:** milestone M3, general, rom:seaglass-3.0-b9f4d332
- **Decision:**
  - **`catch` waits for the bag to settle.** After the bag opens it waits 30 frames before any press. After selecting the ball it polls for the item menu ("<ball> is selected.", still the bag callback2) before pressing USE. Each select or USE A is retried up to 3 times, but only when RAM shows the screen unchanged: the bag callback2, and the pocket and cursor still on the ball. Retries are named in the hint. Any other screen is a `menu_desync` with nothing more pressed. If a late-opening menu takes a retry as USE, the call stops on "left the bag" without pressing into the battle text.
  - **The outcome spans calls.** `BattleActor` keeps the battle's text across calls, and `_outcome` reads all of it, so catch → nickname prompt → `answer_prompt` reports "caught". The lines are cleared where the conditions reset (`_ended`).
- **Why (live, Seaglass):**
  - **Dropped presses.** The old 24-frame wait dropped the USE press on the first try and the select press on the second, leaving the bag on screen and returning `unknown_screen` or `menu_desync`. A later A on the same screen worked.
  - **Fixed path, live.** Bag callback2 → 0x081E294D (transient) → battle. Ball 1 broke free (a normal turn). Then Scratch took Poochyena from 14 to 4 HP (preview 10–12).
  - **Ball 2:** "Gotcha!". The Pokédex registration is only a text line on this ROM, with no page. Then came the nickname prompt.
  - **`answer_prompt("no")`:** one B press, battle over, Poochyena in the party with no nickname. This confirms B = No at a battle yes/no prompt. Transient callback2 0x081797FD came after.
  - The event said "won", because the old `_outcome` read only that call's lines; fixed above.
  - This is a test save, so it is not a Nuzlocke encounter, and the M5 rules check is still pending.
- **Cost if wrong / revisit when:**
  - A hack whose item menu text differs from "is selected" makes `catch` desync safely; it needs a ROM phrase then.
  - If a battle ends outside `_ended` (manual play), its lines carry into the next battle's outcome. Revisit if that shows up.
  - The running MCP server still has the old code and profile, so the catch path was run through the same Executor in a script. Re-check through MCP after a server reconnect.
- **Refs:** e6a8697, 4666590, b5be6de, 64e55c2

### D-070 · 2026-11-16 · Nuzlocke runs always nickname, uniquely, by a configured theme
- **By:** user
- **Scope:** general
- **Decision:** In a Nuzlocke run every Pokémon caught or received is nicknamed, and each nickname is unique within the run. If a naming theme was given at the start of the run (a plain-text string or paragraph), names follow it; otherwise Claude chooses the names. The theme lives in the run configuration: `rules.yaml` → `nicknames: {required, unique, theme}`, added to the run template.
- **Why:** The user's instruction after the M3 test catch, where Poochyena was left unnamed through `answer_prompt("no")`. That was allowed once, for testing only.
- **Not done yet:** answering Yes at the nickname prompt and typing the name needs a naming-screen discovery (`mode_signatures.naming`, the keyboard layout and cursor) and a `nickname` tool or `answer_prompt` extension. Until then, `answer_prompt("no")` on a nickname prompt goes against this rule in a real run. M5's rule checks should refuse it there.
- **Cost if wrong / revisit when:** if the game's name length limit (10 characters in Gen 3) clips a themed name, the agent has to shorten it before typing.
- **Refs:** pipeline/rom/templates/rules.yaml

### D-071 · 2026-11-16 · UI direction: stream overlay layout, video path, stories, Svelte with ROM sprites
- **By:** user (answers to the UI research proposal)
- **Scope:** general, milestone M7 (UI, built after the backend)
- **Decision:**
  - **Main stream scene:** layout B modified. mGBA at 6× (1440×960, top-left), captured by OBS. A right column 480 px wide and full height holds a run header (story, attempt, deaths, caught, badges, goal, level cap), then an extended decision card (battle preview numbers, the choice, the reason), then the reasoning feed. Under the game, a 1440×120 team bar. No boss tracker on the overlay.
  - **No spoilers on the overlay.** Boss teams and encounter tables stay in the management app; the overlay doesn't spend screen area on them.
  - **Tracker scene** (the auto-filled Nuzlocke list with box and graveyard) and the memorial card on death stay as separate OBS scenes.
  - **Agent chat source:** structured `decision` events plus a `narrate` MCP tool. Claude Code's session transcript is not shown.
  - **Video:** OBS window capture of mGBA first. Live frames inside the app (mGBA 0.11 `screenshotToImage`) are a later spike.
  - **Story = a lineage of attempts** sharing the same rules and nickname theme. The attempt number counts runs within the story.
  - **Frontend: Svelte** (Vite, TypeScript), served by a FastAPI UI server that tails run files and pushes over WebSocket. The UI uses sprites extracted from the ROM, not external sprite sets.
- **Why:** The user prefers layout A's game size with B's reasoning focus. ROM sprites match hacks that change or add species, and they avoid fetching third-party art.
- **Alternatives:** layout A (classic sidebar), layout B with a 5× game and a boss panel, React, showing the raw transcript.
- **Cost if wrong / revisit when:** if the 480 px column is too narrow for a four-move preview with ranges, shorten the per-move row or move speed and boosts into a second line.
- **Refs:** UI proposal https://claude.ai/artifact/LAWGGgZ6WBqpd7JwM2efzW; spec §5.12

### D-072 · 2026-11-16 · Backend contracts built UI-ready in M4/M5
- **By:** claude, approved by the user
- **Scope:** general, milestones M4 and M5
- **Decision:** M4 and M5 deliver these, so the UI (M7) needs no backend rework:
  - A structured `decision` event: `{kind, context, options[{label, numbers}], chosen, reason}`. Battle turns embed the preview they were made on. `battle_turn` and `catch` get an optional `reason`.
  - A `narrate(text, mood?)` MCP tool writing `narration` events.
  - `runs/<run>/state.json`, rewritten atomically after every tool call: party with moves and PP, location and area, mode, badges, money, goal, level cap, last event id.
  - `goal_start` / `goal_end` events from the executor.
  - `runs/<run>/run.json` `{story, attempt, status, started, ended, rules_hash, nickname_theme}` and `roms/<id>/stories.yaml`. Deaths and catches are derived from events, never stored.
  - M4 writes `extracted/areas.json` (areas in story order with encounter tables) and `extracted/bosses.json` (ordered, with class, location, level cap and team). The wiki pages are generated from the same files.
  - M4's sprite export writes `extracted/sprites/` as PNG with a `sprites.json` manifest: front (all animation frames), back, shiny palettes, party-menu icons (both frames), trainer sprites, item icons.
  - `encounter` events carry `area_id`, method, shiny and the rules verdict; outcomes are `caught | fled | fainted | ran`.
  - Discovery reports progress to `roms/<id>/discovery.json` and can take answers from a callback other than `input()`. `nuz tables --json`.
  - Event ids stay monotonic and the log append-only (resumable WebSocket by `?since=`). Event fields that shouldn't go on stream are marked `stream_safe: false`.
- **Why:** These are cheap while the event log and extractor are being written, and expensive to retrofit. Each one also serves the comic writer or the agent.
- **Cost if wrong / revisit when:** if M5 finds `state.json` rewrites slow the tool loop, write it only on changes.
- **Refs:** spec §5.12; D-071

### D-073 · 2026-11-16 · Naming-screen support goes into M5, not now and not M7
- **By:** claude, approved by the user
- **Scope:** general, milestone M5
- **Decision:** The `nickname(name)` tool (drive the naming screen, check the name is unique, follow `rules.yaml` `nicknames.theme`) is built in M5 next to the rules engine and `run.json`, not as a side branch before M4 and not in the UI build (M7). Starting point for M5's design: type the name on the in-game keyboard like a player, checking each letter in RAM after every press, rather than writing the nickname into memory. Uniqueness is checked against the party and PC nicknames read from RAM.
- **Why:** It's a game-driving tool, not UI; the UI only shows names already in the game. M5's exit check (badge 1 under Nuzlocke rules) needs every catch nicknamed (D-070), and M5 brings the run context (`run.json` `nickname_theme`).
- **Alternatives:** build it now before M4; leave it to M7 (runs before then would break D-070); answer No and write the nickname straight into the party data (simpler, but edits memory instead of playing).
- **Cost if wrong / revisit when:** until M5, test catches may decline the nickname (as in D-070's test exception). Revisit the keyboard approach if naming-screen discovery proves unreliable on a ROM.
- **Refs:** spec milestone table (M5); D-070; D-072

## M4 ROM extraction + wiki (2026-11-16)

### D-074 · 2026-11-16 · M4 split in three; part 1 data extraction design approved
- **By:** user (split, boss list, approval); claude (the calls marked as such in the design)
- **Scope:** general, milestone M4
- **Decision:**
  - M4 is built in three parts: 1 data (trainers, encounters, map-script scan incl. NPC item gifts, item balls, hidden items, shops, TMs, gift/static Pokémon, badges; TM/tutor learnsets; `areas.json`, `bosses.json`, level caps), 2 wiki pages + `tables --json` + `discovery.json`, 3 sprites.
  - Part 1 finds tables by ROM anchors like M3 (D-050); the Seaglass PDF is a check, not a source.
  - Area = map section (the shown location name). Story order estimated from the lowest wild level, `confirmed: false` until the user confirms.
  - Bosses: gym leaders, Elite Four, Champion, every rival fight, Team Aqua/Magma leaders and admins. Segments one per badge, then per E4 member and Champion; only gym/E4/Champion set caps, other bosses take their segment's cap.
  - Extraction is per ROM; starter and difficulty variants are all written and tagged; M5 picks per run. `nuz extract` never prompts. Expansion layout only until M6. Unknown script commands and natives are reported, never guessed.
- **Why:** M5 and the UI read areas, bosses and segments, so their shape is fixed now (D-072). The boss list is the user's choice.
- **Alternatives:** bosses = gyms + E4 only; parse the hack's docs as data; hand-written per-ROM data.
- **Cost if wrong / revisit when:** if the level-based story order misplaces many areas, derive order from badge/HM gating in the map graph instead.
- **Refs:** docs/superpowers/specs/2026-11-16-m4-part1-rom-data-design.md

### D-075 · 2026-11-17 · Show table size and named count for species and items
- **By:** user
- **Scope:** rom:seaglass-3.0-b9f4d332 (applies to any expansion ROM with blank ids)
- **Decision:** `discover_tables` records `named` (ids 1..count-1 with a valid name; id 0 is a placeholder) beside `count` for species and items. `nuz tables` prints `count N (M named)` and the extraction report's Tables section lists `table size` and `named`.
- **Why:** Seaglass has 1489 species ids but only 502 named; users read 1489 as a Pokédex size. Items: 828 / 827.
- **Cost if wrong / revisit when:** `count` is still the table size (highest id + 1) that code indexes by; only display changed.
- **Refs:** pipeline/rom/tables.py, pipeline/cli.py, pipeline/rom/extract/__init__.py, tests/test_species_count.py

### D-076 · 2026-11-17 · `nuz extract` runs steps by dependency; parallel tasks built in worktrees
- **By:** claude (controller rulings R1, R4, R5 during M4 part 1; the user asked for parallel agents)
- **Scope:** general, milestone M4
- **Decision:** Each extraction step declares its dependencies, and `--only X` also runs X's dependencies. A step that raises is recorded as a failed check (exit 1) without hiding the other steps' results. Independent plan tasks ran in parallel git worktrees; they committed code and tests only, and the controller merged them one at a time and regenerated `profile.json` and `extracted/` after each merge.
- **Why:** Every step can run alone. Generated files would conflict on every merge.
- **Cost if wrong / revisit when:** if `--only` gets slow, cache earlier steps' outputs instead of re-running them.
- **Refs:** `pipeline/rom/extract/__init__.py`; `.superpowers/sdd/2026-11-16-m4-part1-rom-data/progress.md`

### D-077 · 2026-11-17 · Species and item tables have blank gaps; counts fixed (supersedes the counts in D-055)
- **By:** claude (rulings R6, R7; found by Tasks 3 and 5)
- **Scope:** general (any expansion ROM), rom:seaglass-3.0-b9f4d332
- **Decision:** A table's count runs to the last valid name. All-zero names are gaps (unused expansion ids), not the end. The table ends at the first garbage name or after 512 blanks in a row (the longest real gap on Seaglass is 288). Names may contain the Gen 3 PK/MN/POKéBLOCK glyphs 0x53–0x59, which the charmap lacks, so they count as text. Seaglass: species 387 → 1489 (502 named), items 717 → 828 (827 named, matching the item-ball code's own bound of 828). The display of both numbers is D-075.
- **Why:** Species after the gap (Budew 406, Weavile 461, Dudunsparce 1373) were rejected by `RomTables.species()`, so the battle tools (M3) and the trainer/encounter decoding would have failed on them. The items count stopped at "PKMN Box Link".
- **Cost if wrong / revisit when:** a ROM with a blank run longer than 512 inside the real table would be cut short. Watch the `named` number against the hack's docs.
- **Refs:** `pipeline/rom/tables.py` (`count_gapped`, `_decode_name`); f29cd22, a2ef18e

### D-078 · 2026-11-17 · Seaglass trainer and wild-encounter layouts
- **By:** claude (Tasks 2 and 3, controller verified)
- **Scope:** rom:seaglass-3.0-b9f4d332, general for expansion hacks
- **Decision:**
  - **Trainers:** 855 entries of 36 bytes at the ROXANNE/BRAWLY anchor. aiFlags is u32 @0, party @4, items u16[4] @8, class @0x10, name @0x13 (11 bytes), doubleBattle bit0 @0x1E, partySize @0x20. Party mons are 32 bytes. 66 class names, 16 bytes each. There are no separate Hard Mode parties (855 is Emerald's count), so there's no difficulty variant. Every nickname/EV pointer is 0.
  - **Rival variants:** `variant: {starter: <player's starter>, player_gender}`. The player's starter is read from the rival's starter line (Mudkip line = Torchic player), and rival May = male player, Brendan = female (30 trainers).
  - **Wild headers:** 137 entries of 24 bytes at 0x08A4E8B8: `{group, num, pad, land, water, rock_smash, hidden, fishing}`. "hidden" is the DexNav 3-slot table, with chance null because its odds aren't stored. Altering Cave (24.106) has 9 headers; all are kept under `variants`.
  - Rematch trainers have `maps: []`, because their ids are chosen at runtime.
- **Why:** Anchors decide over 1.9.3 headers (D-050, D-055).
- **Cost if wrong / revisit when:** default movesets (`computed_moves`) follow the engine rule from memory (skip level 0, drop the oldest move), not checked live. Check them against a trainer whose party has no explicit moves.
- **Refs:** `pipeline/rom/extract/trainers.py`, `encounters.py`

### D-079 · 2026-11-17 · Map-script scan: how gifts, items and statics are read on Seaglass
- **By:** claude (Tasks 4 and 5, controller verified; follow-up from the docs check)
- **Scope:** general, rom:seaglass-3.0-b9f4d332
- **Decision:**
  - The opcode table is generated from expansion 1.9.3 `asm/macros/event.inc`. Unknown opcodes stop the path and are reported.
  - `givemon` = `callnative ScrCmd_createmon` + inline data. The native's address is found as the pointer shared by the `0x23 <ptr> 00 06` sequences.
  - Seaglass item balls all share one script whose native reads the item from the object template (item u16 @0xE, quantity = low nibble @0xA), confirmed by disassembly.
  - Scripted legendaries use `setvar 0x8004 species / 0x8005 level / 0x8006 item; special <id>`, then the battle special. That special is found by shape (`rom_tables.static_mon_special`). 21 legendaries are found; Latias/Latios roaming is not decoded (static encounter only).
  - Variables are resolved backwards along the same path (setvar/copyvar/addvar/`random n` → each outcome with `choice: true`). Anything else is reported as undecoded with its map, address and var.
  - A path whose next commands after an unknown native fail to decode stops at the native (fires 0 times on Seaglass).
  - The GameCube cheat-code dispatcher is recognised structurally: naming special + code-compare special + 8 or more compare/branch pairs. Its gifts are tagged `forbidden: "cheat_code"` (34 Pokémon, 8 items) and left out of areas.
- **Why:** These are the ways Seaglass gives Pokémon and items. The run must never count a cheat-code gift as an encounter.
- **Cost if wrong / revisit when:** about 19 code-chosen gifts per map in the dispatcher and the Rustboro wishing well stay undecoded, which is fine because they're forbidden or random. A hack with another gift mechanism shows up as undecoded natives in the report.
- **Refs:** `pipeline/rom/extract/script.py`, `scan.py`, `items.py`; e136514, a39cae1, a2ef18e, d61ead7

### D-080 · 2026-11-17 · Areas, bosses and caps on Seaglass
- **By:** claude (Task 7, controller verified); boss list by the user (D-074)
- **Scope:** rom:seaglass-3.0-b9f4d332, general
- **Decision:**
  - 99 areas, one per map section.
  - The story order sorts on `order_level`: the lowest level of the first of land, rock smash, water or super rod. Old/good rod and hidden slots never count, because rod slots are low-level everywhere. It is `confirmed: false` until the user confirms it.
  - 13 segments; segment k's cap is the k-th gym leader's highest level, which is the "next gym leader" rule. Caps: 15, 19, 24, 29, 31, 33, 42, 46 (gyms), 49, 51, 53, 55 (E4), 58 (Champion).
  - The ROM's own cap table (u32 flag/level pairs, 0x08690D08, found from the badge flags the gym scripts set) equals all 8 badge caps.
  - Bosses with no map are `placed: false`. `rematch: true` is set only when a placed boss of the same name and class has a lower level.
- **Why:** The design (D-074); Seaglass's cap table confirms the computed caps.
- **Cost if wrong / revisit when:** the level heuristic still puts water-only towns early (surf slots are low-level in Seaglass). If confirming the order takes long, derive it from badge/HM gating in the map graph (D-074's revisit trigger).
- **Refs:** `pipeline/rom/extract/story.py`; 18382cd, fb3dd0e

### D-081 · 2026-11-17 · TM/HM and tutor moves are one list in Seaglass
- **By:** claude (Task 6)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** `teachableLearnset` is at SpeciesInfo +0x90 and is one u16 list. `tm` = the list ∩ the 67 moves the TM/HM items teach (item pocket @45, move @68); `tutor` = the rest.
- **Why:** Found on Torchic by decoded values.
- **Refs:** `pipeline/rom/extract/learnsets.py`

### D-082 · 2026-11-17 · M4 part 1 checks pass (docs cross-check and live)
- **By:** claude (controller)
- **Scope:** milestone M4, rom:seaglass-3.0-b9f4d332
- **Decision:** Part 1's checks pass:
  - **Wild locations:** the Seaglass PDF lists them for 247 species, and the extracted route sets agree for all 247. The 5 first-pass misses were PDF spellings (NidoranF/M, Mime_Jr, "Mt", "Dundunsparce").
  - **Event Pokémon:** all of the PDF's event Pokémon are found after D-079's fix, except Latias/Latios roaming.
  - **Live, run-001:** the Route 102 item ball at (11,15) gave "found one Potion", as extracted. Youngster Calvin, Bug Catcher Rick, Youngster Allen and Lass Tiana fought with exactly the extracted species, levels and moves (ids 318, 615, 333, 603).
  - **Rival:** the M3 rival, May with Mudkip Lv5, is trainer 535 with variant Torchic/male.
- **Why:** These are the design's §6 done bar.
- **Refs:** `extraction_report.md`; scratch script `doccheck.py` (not committed)

### D-083 · 2026-11-17 · Extraction report gets a Notes section
- **By:** claude (final-review fix)
- **Scope:** milestone M4
- **Decision:** `Report.note()` adds a "## Notes" section between Checks and Tables. Unplaced bosses move there (rematch copies grouped per name+class with ids and levels, other unplaced bosses one line each), as do "wild variants" entries. The area-order confirmation text now names `order_level` (lowest slot level of the first of land, rock smash, water, super rod).
- **Why:** About 35 always-PASS lines buried the real checks, and the old order text was out of date.
- **Refs:** `pipeline/rom/extract/output.py`, `story.py`, `encounters.py`

### D-084 · 2026-11-17 · Item move is read from the item's own struct (name-0x10), not name+0x44
- **By:** claude (controller-checked bug fix)
- **Scope:** general (pokeemerald-expansion ItemInfo), rom:seaglass-3.0-b9f4d332
- **Decision:** `profile.json` `items` is anchored on the NAME field, and the ItemInfo struct starts 0x14 before it (price u32 @-0x14, secondaryId u16 @-0x10). The TM/HM move is now read at name-0x10. The pocket byte (name+45) is after the 44-byte name, so it is inside the item's own struct and stays. Supersedes the item-move offset (+68) in D-081.
- **Why:** name+0x44 holds the NEXT item's secondaryId: Poké Ball read 600 (Great Ball's price word), Ultra Ball 0 (Master Ball's), Master Ball 20 (Premier Ball's). Every TM/HM was off by one: Hm07 (Pacifidlog Scuba Safari) decoded as Dive though the Seaglass doc says Waterfall. Now Hm01 Cut, Hm02 Fly, Hm03 Surf, Hm04 Strength, Hm05 Flash, Hm06 Rock Smash, Hm07 Waterfall, Hm08 Dive; Tm01 Focus Punch.
- **Cost if wrong / revisit when:** another ItemInfo field read from a name-anchored entry must use the same -0x14 shift. Any new reader of item fields before the name must go through `ITEM_NAME_ANCHOR_TO_STRUCT`.
- **Refs:** `pipeline/rom/extract/items.py`, `tests/test_extract_learnsets.py`; regenerated `extracted/script_events.json`, `learnsets.json`

### D-085 · 2026-11-17 · Areas say when each encounter method opens; order by first reach (supersedes the order rule in D-080)
- **By:** user (approved 2026-11-17), claude (details)
- **Scope:** general, milestone M4 (`areas.json`)
- **Decision:**
  - Each area records `first_segment`: the badge segment in which it is first reached. It is estimated from the highest trainer level on the area's maps and, when there are no trainers, from the lowest walking (land/cave) level: the first segment whose cap is at least that level.
  - Areas are ordered by `first_segment`, then by that level, then by map-section id. Water and rod slots never affect the order. The order stays `confirmed: false` until the user confirms it.
  - Each method in an area gets `requires` and `available_from_segment`:
    - land/cave: nothing, from `first_segment`
    - water: HM Surf plus its badge
    - rock_smash: HM Rock Smash plus its badge
    - old/good/super rod: that rod
    - hidden: nothing extra
  - The segment in which an item becomes available is the `first_segment` of the area where the scripts give it. Badge n makes a field move usable from segment n+1.
  - The HM → badge rule is the Gen 3 one, recorded as a prior in code and marked unverified in the report: Cut 1, Flash 2, Rock Smash 3, Strength 4, Surf 5, Fly 6, Dive 7, Waterfall 8. Seaglass: HMs are usable from the bag with the badge (D1).
- **Why:** The user pointed out that water encounters need Surf or a rod. Sorting by the lowest slot level put sea towns too early (D-080).
- **Cost if wrong / revisit when:** if Seaglass changed which badge enables which HM, the availability segments shift. Check it in game when Surf is first used (badge 5 + HM03).
- **Refs:** `pipeline/rom/extract/story.py`

### D-086 · 2026-11-17 · M5 requirement: the agent chooses the encounter method and when to take it
- **By:** user
- **Scope:** milestone M5 (rules engine, agent decisions)
- **Decision:**
  - The extraction never picks the method for an area's one encounter. The playing agent chooses land or water, and which rod, based on what the team needs.
  - It may delay an area's encounter (repel, avoid grass) until a better method opens, e.g. Surf.
  - It uses the dupes clause deliberately: species lines already caught are rerolled, which raises the odds of the needed species.
  - M5's rules engine must give the agent, per area and per method that is open now or later: the odds of each species line still new to the run after the dupes clause, and when that method opens (from `areas.json`).
- **Why:** This is how human Nuzlocke players plan encounters. The user said so when reviewing the area order.
- **Cost if wrong / revisit when:** if the run's rules say each method is a separate encounter (spec default: fishing and surf are not separate), the odds shown per method stay the same, but the agent may take more than one encounter per area.
- **Refs:** spec §5.7; D-085

### D-087 · 2026-11-17 · Areas implementation of D-085: data shape and conventions
- **By:** claude
- **Scope:** general, milestone M4 (`areas.json`)
- **Decision:**
  - Segments are 0-based (bosses.json `index`). Segment k runs until badge k+1 is earned, so badge n is usable from segment n (the segment that starts after badge n). This is D-085's "segment n+1" counted 1-based.
  - `encounters[method]` and `by_map[map][method]` are now `{slots, requires, available_from_segment}` instead of a bare slot list. `requires` lists `{item, item_name[, move]}` and `{badge}`. A method's segment is the max of the area's `first_segment`, the item's segment and the badge's segment.
  - An item's segment is the earliest `first_segment` of an area whose maps give it (gift_item, item_ball, shop; forbidden events ignored). HMs are located by the move name the scripts decoded (`tm_move_name`), rods by item name. When none gives the item, `available_from_segment` is null and the report notes it.
  - `first_segment_basis` is `trainers`, `land` (land/cave slots) or `none` (last segment, sorted after the others in that segment). Replaces `order_level` / `order_method` from D-080.
  - The HM to badge table is a module constant (Gen 3 prior), and the report says it's unverified.
- **Why:** D-086: the playing agent chooses methods, so the data must say what each needs and from when, without choosing.
- **Cost if wrong / revisit when:** a hack that gives a rod or HM in a shop only by id would read as unlocated; the report note shows it.
- **Refs:** `pipeline/rom/extract/story.py`, `tests/test_extract_story.py`; D-080, D-085, D-086

### D-088 · 2026-11-17 · first_segment basis: no gym/boss maps, highest land level, gym fallback (supersedes the basis in D-085/D-087)
- **By:** user's controller review, claude (details)
- **Scope:** general, milestone M4 (`areas.json`)
- **Decision:**
  - The trainer basis ignores maps that have a `badge` event or a boss trainer (gym interiors, boss rooms). Their trainers still belong to the area.
  - The land basis uses the highest land/cave slot max level, the band the area is tuned to, not the lowest.
  - New basis `gym`: when an area has no other trainers and no land/cave slots, its gym/boss-room trainers set `first_segment`. Without it, an area such as Petalburg City (only Norman's gym, and Surf is given there) fell to the last segment and pushed every Surf-dependent method to segment 12.
- **Why:** gym trainers put Petalburg and Rustboro too late, and the lowest land level put late areas (Pacifidlog, Fiery Path) in segment 0.
- **Cost if wrong / revisit when:** Petalburg City is still segment 4 (basis `gym`, Norman). If the story order puts it earlier, confirm the order in profile.json.
- **Refs:** `pipeline/rom/extract/story.py`, `tests/test_extract_story.py`; D-085, D-087

### D-089 · 2026-11-17 · Area reachability moves to M5's world graph; level estimates stay a draft until then
- **By:** claude
- **Scope:** milestones M4 and M5
- **Decision:** `first_segment` and the area order from levels (D-085, D-088) stay a draft for the user to confirm. M5's `travel_to` builds the cross-map world graph with HM gating (water needs Surf, cut trees, rock smash rocks, boulders, waterfalls). From that graph, M5 recomputes each area's first-reachable segment and the segment each method opens. Levels are only the fallback.
- **Why:** Levels under the first cap (15) can't tell the segments apart. On Seaglass, Pacifidlog (needs Surf) and Dewford (needs Mr. Briney after badge 1) land in segment 0, and the Super Rod lands in segment 5. The world graph has to be built for `travel_to` anyway.
- **Cost if wrong / revisit when:** until M5, the agent would read early availability for some areas. Nothing consumes `areas.json` before M5.
- **Refs:** D-074, D-085, D-088; spec §5.5 (`travel_to`)

### D-090 · 2026-11-17 · ROMs and saves are never tracked, enforced by a test
- **By:** user
- **Scope:** general
- **Decision:** ROM files, patches, battery saves and save states are never committed, in any branch or worktree, because tracking them would break the law. `.gitignore` covers them (`*.srm` and `*.nds` added now). `tests/test_no_rom_tracked.py` fails if `git ls-files` lists one. Checked on 2026-11-17: no such file in any commit in history.
- **Why:** Redistributing a ROM is a copyright violation.
- **Cost if wrong / revisit when:** a new emulator save format needs adding to the `.gitignore` and the test pattern.
- **Refs:** `.gitignore`, `tests/test_no_rom_tracked.py`

### D-091 · 2026-11-17 · The hack's docs are tracked; sprites stay local
- **By:** user
- **Scope:** general, milestones M4 parts 2–3
- **Decision:**
  - The hack's official documents (`roms/<id>/docs/`) and their wiki `raw/` conversions stay tracked.
  - Sprites and other art exported from the ROM (part 3) are git-ignored and rebuilt by a command, never committed.
  - Extracted facts (levels, moves, locations, tables) stay tracked.
- **Why:** Sprites are copies of the ROM's art (D-090's reasoning). The user chose to keep the docs tracked.
- **Cost if wrong / revisit when:** if a doc's licence forbids redistribution, untrack it and keep it local.
- **Refs:** D-090; docs/superpowers/specs/2026-11-17-m4-part2-wiki-design.md

### D-092 · 2026-11-17 · Only ROMs, saves and patches stay out of git (supersedes the sprite part of D-091)
- **By:** user
- **Scope:** general
- **Decision:** Only ROM files (`.gba` and other cartridge images), battery saves (`.sav`, `.srm`), save states and patch files (`.ips`, `.ups`, `.bps`) are never tracked (D-090). The following are tracked:
  - the hack's docs and their wiki `raw/` copies
  - the generated wiki reference pages, including move and item descriptions
  - extracted data
  - sprites exported in part 3

  Save states stay ignored as saves.
- **Why:** The user said the game's data and the hack's changes are public. Only the ROM and saves raise the legal problem.
- **Refs:** D-090, D-091; docs/superpowers/specs/2026-11-17-m4-part2-wiki-design.md §11

### D-093 · 2026-11-17 · No generated wiki reference pages; the agent uses lookup tools (supersedes the six-page rule in spec §5.9/§9 and D-074's part 2 scope)
- **By:** user (agreed 2026-11-17), claude (proposal)
- **Scope:** general, milestones M4 part 2, M5, M7
- **Decision:**
  - The six generated reference sections (gyms/caps, trainers, Pokédex, moves, type chart, items) are dropped.
  - The playing agent gets reference data from M5 lookup tools over `extracted/`: `area_info`, `species_info`, `boss_info`, `find_item`, `next_boss`. They apply the run's state (badges, caught species lines, level cap), so they can answer method availability and dupes-clause odds (D-086).
  - The UI (M7) renders the extracted JSON directly.
  - The per-ROM llm-wiki keeps only knowledge that isn't in the ROM: ingested docs, puzzle answers, area tips, boss strategies, lessons, and `conflicts.md`.
  - M4 part 2 now builds the wiki layout (`nuz wiki`), the docs ingest, `tables --json` (with move/item descriptions) and `discovery.json`.
- **Why:** The pages would repeat the JSON as about 3,000 Markdown files. Reading them costs the agent several thousand tokens per question, and they can't see the run, while the agent's real questions depend on it. Keeping them in sync (rebuilds, lint, overwrite protection) is maintenance a query avoids.
- **Alternatives:** generated pages per entry (the approved part 2 design before this); six large pages.
- **Cost if wrong / revisit when:** if the user wants to browse reference data outside the UI before M7, add a single generated overview page or a `nuz lookup` CLI over the same functions as the tools.
- **Refs:** spec §5.9, §8 (M4, M5 rows), §9; docs/superpowers/specs/2026-11-17-m4-part2-wiki-design.md §0; D-086

### D-094 · 2026-11-17 · M4 part 2 implementation choices (tables --json, nuz wiki, discovery.json)
- **By:** claude (implementation rulings from the three task reports; user approved the part 2 scope in D-093)
- **Scope:** milestone M4
- **Decision:**
  - `tables --json`: item description offset is name - 0x08. Descriptions keep the ROM's hard line breaks as `\n`, stripped at the ends, read up to 400 bytes. Only named ids are listed (id 0 and blank names skipped): 866 moves, 827 items, 311 abilities, 502 species. `pocket` is a label string (Items, Poké Balls, TM/HM, Berries, Key Items), move `type`/`category` and species `types` are names, `tm_move` is a move name or null, species `abilities` are raw ids. Item names are the ROM's ("Tm01"). New `description` fields default to "" so old constructors still work. `tables_json` imports the item extractor lazily to avoid a circular import.
  - `nuz wiki`: wiki root is `roms/<id>/wiki/`, pages at `wiki/wiki/*.md`. `.wikirc.json` keys: `wiki_root ".", raw_dir "raw", wiki_dir "wiki", auto_commit true, auto_push false`; the plugin's config fills the rest, so no credentials are needed for local files. The title comes from the rom id minus the hash. The wiki's CLAUDE.md is the plugin's text plus a "ROM rules" section. `conflicts.md` is new and `index.md` has the categories Sources, Areas, Bosses, Puzzles, Mechanics, Lessons. `ensure_layout` also writes `.wikirc.example.json`.
  - `discovery.json`: steps whose precondition fails are recorded `skipped` instead of silently dropped. `found` is the symbols added or changed in that step, with evidence prefixed `<symbol>: `. Writes go through a temp file and `os.replace`. All wanted steps are listed `pending` up front, and `failed` clears the open question. It is written on every discover run, `--only` runs included, and overwritten each time. Times are UTC ISO seconds.
- **Why:** These were the open points the three implementers had to settle; recording them keeps the format stable for M5 and M7.
- **Alternatives:** none were weighed beyond the brief.
- **Cost if wrong / revisit when:** changing the JSON labels breaks the M5 tools and UI; `discovery.json` consumers (M7) should treat unknown statuses as pending.
- **Refs:** commits 444918d, 0c81cb5, 43d853f; `.superpowers/sdd/2026-11-17-m4-part2-wiki/task-{1,2,3}-report.md`

### D-095 · 2026-11-17 · rom:seaglass-3.0-b9f4d332 · First docs ingest works from the repo subfolder; the plugin's git ignores are added to the repo
- **By:** claude
- **Scope:** rom:seaglass-3.0-b9f4d332, general (any ROM wiki)
- **Decision:**
  - `ingest.py` runs fine with `--wiki-root roms/<id>/wiki` inside the pipeline repo. Its source path must be absolute: a relative path was rejected ("could not interpret ... as an existing file path"). `--no-commit` then `--commit-only --slug <slug> --message ...` made one commit that staged only `raw` and `wiki` under the wiki root, so no plain git commit was needed. It does not add the attribution line, so the message passed through `--message` includes it.
  - The plugin expects a wiki-level `.gitignore` for `.wiki-state/` and image bytes, which this wiki lacks. The first commit tracked a 1 MB `raw/images/.../0.png`. Fixed by amending (unpushed) and adding `**/wiki/.wiki-state/` and `**/wiki/raw/images/**/*.{png,jpg,jpeg}` to the repo `.gitignore`.
  - The ingest copies the PDF into `wiki/raw/` (1 MB, a duplicate of `docs/`). Kept, because the plugin's diff gate hashes that copy.
  - The PDF text extraction drops all spaces in prose and in much of the encounter table. Pages therefore cite docs sections and page numbers, not the table. The cover image was skipped (no vision endpoint); its manifest is committed.
  - Fifteen pages were written (two source summaries and 13 topic pages). The docs' encounter table, item lists and credits were deliberately not copied. Cheat codes are listed by name only and marked forbidden for challenge runs.
- **Why:** The wiki's own rule is that ROM facts live in `extracted/`; the docs are worth ingesting for the parts the ROM cannot say (quests, minigame rules, unlock conditions, cheat codes).
- **Alternatives:** plain git commits (not needed); keeping the image bytes (large, re-downloadable).
- **Cost if wrong / revisit when:** if a vision endpoint is added, re-run ingest with `--force` to describe the image; a second ROM's wiki gets the same ignores from the repo `.gitignore`.
- **Refs:** commit a81b0c8; `roms/seaglass-3.0-b9f4d332/wiki/wiki/log.md`

### D-096 · 2026-11-17 · rom:seaglass-3.0-b9f4d332 · Docs vs extracted data: four differences, none ruled
- **By:** claude
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** `wiki/wiki/conflicts.md` records: (1) the docs give the Eon Ticket only from the Mossdeep Sailor after the Mossdeep Gym, but `script_events.json` also has an Eon Ticket gift (script 0x08315057, flag 2227) in 17 town maps; (2) Wishing Star gifts in Verdanturf (3) and a ground item in Slateport are not in the docs; (3) the Tinkatink egg gift on Route 115 is not in the extracted gifts (possibly a script type the extractor does not read); (4) Beldum is also wild on Route 130. Consistent with the docs: Exp. Share (Petalburg), HM07 Waterfall (Pacifidlog map script; the high-score condition is not visible), Shiny Charm (Fortree), Box Link (Slateport), Castform, Spiky-Eared Pichu, the static legendaries and their places. Extracted data wins until ruled.
- **Why:** The brief asks for cross-checks and the wiki rule is to log, not silently resolve.
- **Alternatives:** none.
- **Cost if wrong / revisit when:** if the Eon Ticket NPCs are a real ticket source, the Latias/Latios quest timing in `legendary-quests` is wrong; check live at a Pokémon Center before the Mossdeep Gym.
- **Refs:** `roms/seaglass-3.0-b9f4d332/wiki/wiki/conflicts.md`, `extracted/script_events.json`

### D-097 · 2026-11-17 · rom:seaglass-3.0-b9f4d332 · Lint clean; `discover --only objects` live run found and fixed a profile data loss
- **By:** claude
- **Scope:** rom:seaglass-3.0-b9f4d332, milestone M4
- **Decision:**
  - The plugin's `lint.py` reported nothing on 18 pages (no orphans, broken links, format violations, empty pages, missing sources or empty raw files). The semantic pass found no contradictions between pages; one internal doc inconsistency (Latias/Latios roaming after the Elite Four vs Southern Island) is stated on the `legendary-quests` page.
  - Live (mGBA bridge up, player in the overworld): `uv run nuz discover seaglass-3.0-b9f4d332 --only objects` finished at once and wrote `discovery.json` with the step `objects`, status `done`, `found: []`, `evidence: []`, UTC start and end times, `question: null`. The step only noted `pending gObjectEvents: player-object candidates for (10,15) ['0x200564c', '0x200d4dc']`, so `found` is empty by design (nothing newly added).
  - That run rewrote `profile.json` without its `area_order` block (104 lines, the confirmed-or-not area order used by extraction). Cause: `merge_profile` did not carry `area_order` over from the existing profile. Backup restored, the one-line fix `area_order=existing.area_order` and a test added, and the live run repeated: `profile.json` unchanged.
  - `discovery.json` is committed.
- **Why:** `merge_profile` was written before `area_order` existed on `Profile` and its docstring says all fields discovery does not produce are kept.
- **Alternatives:** restoring only, and leaving the bug for a later run to hit.
- **Cost if wrong / revisit when:** any new `Profile` field needs adding to `merge_profile`; a test that compares the field lists would catch that.
- **Refs:** `pipeline/rom/discover/core.py`, `tests/test_discover.py`, `roms/seaglass-3.0-b9f4d332/discovery.json`

### D-098 · 2026-11-17 · rom:seaglass-3.0-b9f4d332 · Pokemon sprite fields in SpeciesInfo; the icon palette index is NOT at 0x50
- **By:** claude
- **Scope:** rom:seaglass-3.0-b9f4d332, milestone M4
- **Decision:**
  - `SpeciesInfo` (stride 0xD0) sprite pointers, found on Torchic by `find_sprite_fields`: frontPic +0x58, frontPicFemale +0x5c, backPic +0x60, backPicFemale +0x64, palette +0x68, paletteFemale +0x6c, shinyPalette +0x70, shinyPaletteFemale +0x74 (all LZ77), iconSprite +0x78, iconSpriteFemale +0x7c (uncompressed 4bpp, 32x64 = two 32x32 frames). Front pics hold 2 stacked 64x64 frames (4096 bytes), back pics one (2048), palettes 32 bytes.
  - `iconPalIndex` is the low 3 bits of the byte at +0x86. Anchored by code: six Thumb functions index the icon palette table with `ldrb [&gSpeciesInfo[0]+0x84 +2]` then `lsls 29`; the literal pool holds `0x088F0804` (table + 0x84) next to the palette table address. Values are 0..5 on all 502 named species.
  - The icon palette table is `SpritePalette {ptr, tag}` x6 at 0x0893F0B8 (tags 0xDAC0..0xDAC5), each ptr a raw 32-byte palette (0x0847C6FC, 71C, 73C, 75C, 77C, 79C).
  - Rejected: +0x50 (byte 0 is `bodyColor`, 0..9 plus a no-flip bit: it fitted the Bulbasaur/Charmander/Squirtle family test but has values up to 9, which cannot index 6 palettes). A pure evolution-agreement search over bit fields also did not find the icon index; only the code anchor did.
  - Female icon uses the normal icon palette index (no separate female index found).
- **Why:** pointers confirmed by decompression (whole 64x64 frames, 32-byte palettes, shiny differs); the index confirmed by the code that uses it.
- **Alternatives:** picking the field by statistics (wrong: it chose bodyColor / unrelated fields).
- **Cost if wrong / revisit when:** icon colours look wrong on a species (compare an mGBA party screenshot); then re-derive from the code.
- **Refs:** `pipeline/rom/sprites/pokemon.py`, `tests/test_sprites_pokemon.py`

### D-099 · 2026-11-17 · rom:seaglass-3.0-b9f4d332 · `nuz sprites` export: layout, manifest, TM/HM icons left undecoded
- **By:** claude
- **Scope:** rom:seaglass-3.0-b9f4d332, milestone M4
- **Decision:**
  - `nuz sprites <rom-id>` (`export_sprites`) wipes and rewrites `extracted/sprites/{pokemon,icons,trainers,items,sheets}` and `sprites.json`, then saves `profile.json` with the offsets the finders found (species sprite fields, icon palettes, trainer pic table at 0x083CCBC4, item icon offsets) and their evidence. Two runs in a row leave `git status` unchanged (PNG writer and manifest are deterministic: sorted keys, zlib level 9).
  - Manifest keys: `pokemon`, `trainers`, `items`, `undecoded`, `counts`; all paths relative to the sprites folder. The exporters' `_undecoded` keys are moved out of the maps into the top-level `undecoded` list, each entry tagged with `kind`.
  - Seaglass result: 502 Pokemon (all with front and icon), 93 trainer pics, 719 item icons, 5101 files, 21 MB; one undecoded entry: the 108 TM/HM items (ids 582-689), whose icon pointers are zero in the item struct (shared disc icon tinted by move type in code). Not synthesised.
  - Sheets: 24 columns of 64x64 first front frames, 32 columns of 32x32 first icon frames, 12 columns of trainer pics, 32 columns of item icons; transparent background.
- **Why:** reproducible exports that diff cleanly; a single manifest for the comic writer and the wiki.
- **Alternatives:** faking TM icons from a generic disc (would be invented art); leaving `_undecoded` inside the maps (consumers would have to skip it).
- **Cost if wrong / revisit when:** if the TM disc palette per move type is wanted, find the code that tints it.
- **Refs:** `pipeline/rom/sprites/__init__.py`, `tests/test_sprites_export.py`

### D-100 · 2026-11-17 · rom:seaglass-3.0-b9f4d332 · Live check: exported party icons match the mGBA screen pixel for pixel
- **By:** claude
- **Scope:** rom:seaglass-3.0-b9f4d332, milestone M4
- **Decision:**
  - mGBA bridge up, overworld, party Hotwings (Torchic, icon palette 0) and Poochyena (icon palette 2). Opened START -> POKéMON, took two screenshots (240x160), pressed B twice and left the game in the overworld at the same position.
  - Pixel compare of every opaque pixel of the exported icon frames against the screenshot, searching offsets over the slot region: Torchic icon-0 100.0% exact (105 px) when its frame was showing, icon-1 100.0% (98 px) in the other shot; Poochyena icon-0 100.0% and icon-1 100.0% (139 px each) likewise. The frame not on screen scored 54-88% (the icon bobs vertically, so the best offset differs by a row). Colour tolerance 0: palettes and the icon palette index (+0x86) are right for two different palettes.
  - Not done: battle front/back sprite comparison (no battle available; not forced).
- **Why:** confirms D-098's icon pointer, tile layout and palette index against what the game renders.
- **Alternatives:** none.
- **Cost if wrong / revisit when:** front/back sprites and trainer pics are checked only by decode sanity; compare in a battle when one is available.
- **Refs:** `roms/seaglass-3.0-b9f4d332/extracted/sprites/icons/torchic/`

## M5 Nuzlocke + log (2026-11-17)

### D-101 · 2026-11-17 · M5 is built in four parts; items get structured effects in 5b
- **By:** user (approved), claude (proposal)
- **Scope:** milestone M5
- **Decision:** M5 is built in four parts, each with its own design and plan:
  - **5a run log:** `run.json`/stories, the event log, `state.json`, save-state policy and recovery, `decision`/`narration` events and `narrate`, goal events, event screenshots.
  - **5b rules and lookups:** the `rules.yaml` engine (encounters, dupes, shiny, gifts, faint = dead, white-out, level caps, verdicts); lookup tools `area_info`, `species_info`, `boss_info`, `find_item`, `next_boss`, `item_info`; `extracted/items.json` with price, use effects decoded from the ROM's item-effect tables, hold effect and parameter, usability and sources; ball catch modifiers from a per-generation mechanics table.
  - **5c field drivers:** `travel_to` with an HM-gated world graph that recomputes the area order (D-089), `find_encounter`, `nickname` (D-073), PC box driver (graveyard, benching), `heal_at_center`, mart.
  - **5d story output and exit:** 5-chapter split, chapter summaries, `cast.json`, location shots, `ask_user`, progress watchdog, then the badge-1 exit run.
- **Why:** Each later part writes events into 5a. The rules need the lookups. The badge-1 exit needs movement and upkeep. The chapter split needs a played segment. The user asked for structured item information (ball modifiers, X items, shop sources).
- **Refs:** spec §5.7, §5.8, §5.10, §6, §8 (M5); D-073, D-086, D-089, D-093

### D-102 · 2026-11-17 · Screenshots stay local; a later export bundles them with chapters
- **By:** user
- **Scope:** general, milestone M5
- **Decision:** Run screenshots (`runs/*/shots/`) stay git-ignored. A later export (5d or M7) bundles the ones a chapter uses. Event logs, `state.json`, `run.json` and `stories.yaml` are tracked.
- **Why:** About 2,000 shots per run would add 20–40 MB to git history per run. The comic writer and the UI only need the shots a chapter cites.
- **Refs:** D-092 (this is a size choice, not a legal one); docs/superpowers/specs/2026-11-17-m5a-run-log-design.md

### D-103 · 2026-11-17 · run.json, stories.yaml and attempt counting
- **By:** claude (plan task M5a-1)
- **Scope:** milestone M5
- **Decision:**
  - `nuz new-run <rom> <run> [--story <id>] [--adopt]` writes `run.json` `{story, attempt, status, started, ended, rules_hash, nickname_theme}`. The story defaults to the run id. `attempt` = other runs of that ROM with a `run.json` in the same story, plus 1.
  - `rules_hash` is the sha256 of the run's `rules.yaml` bytes. `nickname_theme` is `nicknames.theme` from it.
  - `roms/<id>/stories.yaml` is `stories: [{id, title}]`; a story is appended when first used (title = id). `rules_template` and `nickname_theme` stay optional keys, not yet written.
  - `--adopt` only adds `run.json` to an existing folder (never overwrites files, errors if `run.json` exists; copies the default `rules.yaml` only if missing).
  - `active_run()` reads `.nuz/session.json` and returns None without a session or run id.
- **Why:** gives the recorder one place to learn the active run, and lets a lost run restart a story as a new attempt.
- **Refs:** pipeline/run/context.py, pipeline/rom/onboard.py, roms/seaglass-3.0-b9f4d332/runs/run-001/run.json

### D-104 · 2026-11-17 · Save-state policy and operator-only recovery
- **By:** claude (plan task M5a-4)
- **Scope:** milestone M5
- **Decision:**
  - `pipeline/run/saves.py` `SavePolicy(client, run_dir)` is the recorder's `saves` hook: `goal_start` saves `saves/goal-<eid>.ss0` and keeps the newest 5 (names sort by event id); `battle_start` with kind `trainer` saves `saves/battle-<eid>.ss0` once (never for wild or unknown); `milestone(event_id, kind)` saves `saves/milestone-<kind>-<eid>.ss0` and is never rolled (5b calls it). The event's `save` is the path relative to the run dir. A failed save yields `save: null` and never breaks play. The MCP server builds one per active run.
  - `nuz recover <rom> <run> [--state FILE] --reason TEXT` loads a state (default: newest `*.ss[0-9]` in `saves/` by mtime, including `stop-*`) and appends a `recovery` event, source `user`, data `{reason, state}`. `--reason` is required (argparse; the function also rejects blank). `./start.sh <rom> <run> --recover --reason "..."` calls the same function once the bridge is up.
  - No MCP tool may load a state: a test greps `pipeline/mcp_server.py` for `load_state`/`recover`.
- **Why:** a load is an undo, so only the operator can do it, and it leaves a logged reason; a trainer-battle save is the only point where a bad fight can be retried without redoing a long goal.
- **Cost if wrong / revisit when:** the trainer save is taken just after the battle starts (the recorder detects it after the goal returns), so it is the intro screen, not before the walk; revisit if that loses too much.
- **Refs:** pipeline/run/saves.py, pipeline/cli.py, pipeline/launch/launch.py, tests/test_run_saves.py

### D-105 · 2026-11-17 · Badges, money and flags come from SaveBlock1 anchors (`--only flags`)
- **By:** claude (plan task M5a-2b)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:**
  - New discovery step `flags` (EXTRA_STEPS, `--only flags`) records `sb1.flags` and `sb1.money`. `sb1.flags` is found by a bit signature: flags known set or clear on the save (`roms/<id>/flag_signature.json`: trainer flags = 0x500 + trainer id, the Route 102 Potion flag, badge flags) must match at exactly one byte offset of SaveBlock1, else it is left pending. Seaglass: `sb1.flags` = SaveBlock1+0x13C0 (vanilla Emerald 0x1270), the only match in the first 0x3000 bytes. `TRAINER_FLAGS_START` is 0x500, as in pokeemerald.
  - `sb1.money` = SaveBlock1+0x490 (the vanilla offset), a u32 XOR the full u32 `sb2.encryptionKey` (not only its low 16 bits). The step asks the money shown on the trainer card and takes the one aligned u32 that decrypts to it. Confirmed live: trainer card showed 3556 and the decrypted value is 3556.
  - The badge flag numbers (2151..2158) are stored in `profile.mechanics.badge_flags` so `read_state` has no hard-coded numbers. `GameState` gains `badges` (badge numbers owned, None without the symbols), `money`, `flags` and `flag(n)`; all are read in the existing second round trip.
  - `state.json` keeps `badges` as the count (the level cap indexes by it) and adds `badge_numbers`.
- **Why:** the level cap depends on badges, and later rules need arbitrary flags (trainers beaten, items taken).
- **Cost if wrong / revisit when:** the encryption key and the SaveBlock addresses change between sessions (key was 0x9827B342, later 0x56FB5BBB; SaveBlock1 moved 0x0200C9A8 -> 0x0200C984), so never cache them; `sb1.flags` size 300 is vanilla `FLAGS_COUNT`, only bytes up to flag 2158 were verified.
- **Refs:** pipeline/rom/discover/flags.py, pipeline/state/reader.py, roms/seaglass-3.0-b9f4d332/flag_signature.json

### D-106 · 2026-11-17 · M5a live check of the run log: works, two gaps found
- **By:** claude (plan task M5a-5)
- **Scope:** milestone M5
- **Decision:** the live run on run-001 (Route 102 to Oldale Town and back, two wild battles, `run` out of both, one `narrate`) showed: `map_enter` with `first_visit` and a shot on a new map; the goal rolling buffer holds 5 `goal-*` saves; `decision` embeds the preview (battle tools) with `options`; `turn`, `battle_end` + shot, `narration`, `recovery` (segment 0); ids are monotonic; `state.json` has badges 0, money 3556, level_cap 15, area route-102. Two findings, left unfixed for a follow-up:
  - A wild battle that starts during `walk_to` returns `interrupted/script_lock` with mode `unknown` (the battle intro), so the recorder's `battle_start` test (`before.mode != battle and after.mode == battle`, or reason `battle`) never fires: no `battle_start` event and no start shot, yet `battle_end` is written. Fix idea: in `_derive`, emit `battle_start` on the first battle tool call when no battle is open (before.mode battle, or the `script_lock`/unknown case).
  - A failed `walk_to` (`unreachable`, 0 steps) still takes a `goal-*` save, so a few failed calls roll every useful save out of the 5-slot buffer. Fix idea: take the save only when the goal moved something, or delete a save whose goal made no progress.
  - Minor: `first_visit` for the map the run starts on is true (the visited set starts from the log, not the current map); recorder state (`_visited`, preview) is per process, so one-shot scripts see `preview: null` on the first battle call.
- **Why:** these were seen live, not in tests.
- **Cost if wrong / revisit when:** 5b (battle-based rules) needs `battle_start`; fix before it.
- **Refs:** roms/seaglass-3.0-b9f4d332/runs/run-001/events.jsonl, pipeline/run/recorder.py, pipeline/run/saves.py

### D-107 · 2026-11-17 · M5a recorder fixes for the D-106 findings
- **By:** claude (plan task M5a fix wave)
- **Scope:** milestone M5
- **Decision:** all four D-106 findings are fixed in `pipeline/run/recorder.py` and `pipeline/run/saves.py` (supersedes the "left unfixed" part of D-106):
  - `battle_start` for a wild battle that begins inside `walk_to`: the recorder keeps an open-battle id. Any wrapped call that shows a battle with none open writes `battle_start` (kind from `read_screen(...).is_trainer`, opponent, shot) before its own turn/decision events. "Shows a battle" = after-mode battle, reason `battle`, a `battle started:` hint, a battle already on screen before a call (written with `"late": true`), or, when the after-mode is `unknown`, a polled `read_screen` (up to 20 reads, 0.4 s apart; the intro transition lasts several seconds) reporting mode battle. `battle_end` closes it and never appears without a matching start (a missing one is written first, `late: true`). The trainer-battle save still follows `battle_start`.
  - Failed goals that changed nothing (status not `done`, same map/xy/mode/party, no events beyond goal_start/decision) delete their own `goal-<id>.ss0` (`SavePolicy.drop_goal`, goal saves only) and record `save_dropped: true` in goal_end data; the goal_start event is untouched (append-only).
  - `first_visit`: the visited set is seeded from `map_enter` events plus the map of the first recorded `goal_start`.
  - Restart: visited maps, the open battle and the last preview are rebuilt from events.jsonl on first use; `turn` events now also carry `preview_after` (the preview the call returned) so a new process can offer it to the next battle call.
- **Why:** 5b battle-based rules need `battle_start`, and failing calls must not evict useful saves.
- **Cost if wrong / revisit when:** the poll adds up to 8 s to a call that ends in an unknown mode with no battle; the screen's `is_trainer` is the only source of battle kind. Old events lack `preview_after`, so a restart mid-battle on pre-D-107 logs has no preview.
- **Refs:** pipeline/run/recorder.py, pipeline/run/saves.py, tests/test_run_recorder.py

### D-108 · 2026-11-17 · M5a follow-ups: per-append event-log lock, run-001 abandoned, poll detail
- **By:** claude (user-requested follow-ups to M5a)
- **Scope:** milestone M5
- **Decision:**
  - The event-log lock is now per append (supersedes the process-lifetime lock part of D-104 and the README "stop the server first" line). `EventLog.append` takes a blocking `flock(LOCK_EX)` on `events.jsonl.lock`, reads the last id from the file's tail (not the whole file), repairs a torn last line, writes and fsyncs, then unlocks. `EventLog.open()`/`close()` are kept as no-ops; `RunLocked` and the recorder's `run_locked` results are removed. `nuz recover` therefore works while the MCP server runs. The recorder compares the log's last id with the last one it has seen and rebuilds its visited maps, open battle and preview when another writer appended.
  - run-001 (ROM seaglass-3.0-b9f4d332) was the pipeline's test run (M3-M5a live checks, ~200 events). Its events stay untouched (append-only); `run.json` is set to `status: abandoned`, `ended` now, `purpose: "pipeline live tests (M3–M5a)"` (new `set_purpose` in `pipeline/run/context.py`). Real play starts in a new run.
  - The transition poll in D-107 is 24 emulator frames between up to 20 reads (`Recorder.TRANSITION_POLL`), not 0.4 s apart (supersedes that detail of D-107; D-107's text is kept as written).
- **Why:** recovery is the operator's escape hatch and must not need the server stopped; test events must not pollute a real run's story.
- **Cost if wrong / revisit when:** `next_id()` (used to name a shot before its event) can differ from the final id if another process appends in between; a blocking lock waits if a writer hangs while holding it (the hold is one short write).
- **Refs:** pipeline/run/events.py, pipeline/run/recorder.py, pipeline/run/context.py, tests/test_run_events.py

### D-109 · 2026-11-17 · M5b design: rules as a fold over the event log; lookups over extracted data
- **By:** user (approved), claude (proposal and builder-check rulings)
- **Scope:** milestone M5 (5b)
- **Decision:**
  - The Nuzlocke rules live in `pipeline/nuzlocke/`: `rules.py` (the run's `rules.yaml` over the template's defaults), `families.py`, `ledger.py` (`RunLedger`, a fold over `events.jsonl`, never stored separately) and `engine.py` (`RulesEngine.check` before a play tool, `.after` after it). The engine writes only through `Recorder.emit` with source `rules`.
  - Rule events: `encounter` (verdict `counts|dupe|shiny|area_used|no_area`), `encounter_end` (outcome `caught|fled|fainted|ran|lost`), `catch`, `gift`, `death`, `whiteout`, `run_end`, `badge`, `rule_note`. Catch, death, badge and evolution events get a milestone save state and a screenshot.
  - Refusals happen before anything is pressed: `catch` on a verdict that is not catchable (`rule_blocked`), any play tool after `run_end` (`run_over`). An exception inside `check` is logged as `record_error` and does not block play.
  - Claude's calls (builder check): the starter never uses an area; every non-battle party gain (gift, trade, egg, fossil) is a `gift` that counts per `static_and_gift_count`; a shiny overrides the dupes clause and never uses the area; statics in a used area are catchable only when `static_and_gift_count` is false; the encounter method is `unknown` unless cheaply known (`static` from `interact`); level caps only warn in 5b (5c's grind helper enforces `grinding: up_to_cap`).
  - Lookups (`area_info`, `species_info`, `boss_info`, `next_boss`, `find_item`, `item_info`) are read-only MCP tools, not recorded, and work without an active run. They read only `extracted/`, plus the run's ledger and the live state when available.
- **Why:** one source of truth that survives restarts (D-071: deaths and catches are derived from events); the user wants rules enforced in code and visible in the log; D-086 and D-093 need state-aware lookups.
- **Cost if wrong / revisit when:** a missed `battle_start` means a missed verdict (see D-112); if a run needs the method per encounter (`separate_fishing_surf: true`), method detection has to be built.
- **Refs:** docs/superpowers/specs/2026-11-17-m5b-rules-lookups-design.md, docs/superpowers/plans/2026-11-17-m5b-rules-lookups.md

### D-110 · 2026-11-17 · Species families and `species.json`
- **By:** claude (with a review fix)
- **Scope:** milestone M5 (5b); rom:seaglass-3.0-b9f4d332
- **Decision:**
  - `extracted/species.json` (types, base stats, abilities, catch rate, family, evolutions with `EVO_*` names from an expansion 1.9.3 table in `pipeline/rom/evo_methods.py`) is a new `nuz extract` step, so lookups never need the ROM.
  - A family is a connected component of the evolution graph, joined with every species of the same name (case-insensitive). Without the name join, Seaglass's form species (958 Raichu, 1009–1022 and 1487 Pikachu, 1023 Pichu, 1488 Eevee) had no evolution links and were families of their own, so the dupes clause would have treated them as new. The family id is the member with no incoming evolution edge (lowest such id), not the lowest id: Seaglass ids are not dex-ordered.
  - `species.json` keeps Shedinja in Nincada's family; the engine recomputes with Shedinja separate when `shedinja: standard_encounter`.
- **Why:** the dupes clause is by evolution line, and a form of a species is the same line.
- **Cost if wrong / revisit when:** a regional form with a different name (e.g. a hack renaming forms) would not join its family; if a run wants regional forms treated as new lines, drop the name join for those names.
- **Refs:** pipeline/nuzlocke/families.py, pipeline/rom/extract/species.py, tests/test_families.py

### D-111 · 2026-11-17 · `items.json`: struct fields by anchors, effects from usage + param + description; catch chance
- **By:** claude
- **Scope:** milestone M5 (5b); rom:seaglass-3.0-b9f4d332 (offsets), general (method)
- **Decision:**
  - `pipeline/rom/extract/items.py` (extended, not a new module) writes `extracted/items.json` for 827 named items: price, pocket, description, hold effect (+name from `pipeline/rom/hold_effects.py`) and param, battle usage, field use, importance, fling power, TM move, and sources (shop, item ball, hidden item, gift, with area, segment and flag).
  - Fields are found by anchor items and stored name-relative in `profile.rom_tables.items.fields`. On Seaglass: field-use function pointer −0x0c (named `field_use_func`; first labelled `effect_ptr`, wrong), description −0x08, hold effect u8 +0x2a (inside the name field's padding), hold param +0x2b, importance +0x2c, pocket +0x2d, field use +0x2e, battle usage +0x2f, fling power +0x30. The u8 at +0x3c is a price tier.
  - This ROM has no per-item effect byte array. `effect` is derived from `battle_usage` + `hold_param` (heal amounts, stat stages) + the item's description for which status, which stat, half/full revive, each anchored (Potion 20 HP, Antidote poison, Full Heal all, Revive half, X Attack +2). `effect_source` records each key's origin; EV amounts and Dire Hit's crit stage are game constants and marked so. 105 items have an effect; the rest are `{}`, never guessed.
  - `pipeline/battle/catching.py`: per-generation ball modifiers (Quick ×5 from Gen 5, Dusk ×3 from Gen 7 and ×3.5 before, Lure ×5 from Gen 7, Net ×3.5 from Gen 7…) and the Gen 5+ four-shake catch chance without critical capture. Wild previews add `catch: [{ball, count, chance}]` with `catch_assumes`.
- **Why:** the user asked for structured item information (ball modifiers, X items, where to buy).
- **Cost if wrong / revisit when:** the preview assumes turn 1, daytime, no cave and family not caught, so Quick, Timer, Dusk and Repeat Ball odds can be wrong until 5c passes the turn, time, location and ledger; the ROM's mechanics gen is not in the profile, so ball rules assume Gen 9 (`gen_assumed: true`).
- **Refs:** pipeline/rom/extract/items.py, pipeline/battle/catching.py, roms/seaglass-3.0-b9f4d332/extracted/extraction_report.md

### D-112 · 2026-11-17 · M5b reviews and live check: findings
- **By:** claude
- **Scope:** milestone M5 (5b)
- **Decision:**
  - Review fixes: the run ends when no owned Pokémon (party plus the ledger's caught/gifted) is alive, under either white-out rule; under `continue_with_penalty` a white-out is only logged. A map in no area is its own area (`map:<g>.<n>`), so it allows one encounter. `area_info` returns odds per map (`by_map`), not averaged over an area's maps. `find_item` marks item balls `taken` from the live flags.
  - Live check (run-m5b-test, abandoned, purpose "pipeline live tests (M5b)"): Route 102 Wurmple `counts`, then Lotad `area_used` with `catch` refused (`rule_blocked`, nothing pressed); lookups answered; `state.json` has `nuzlocke`.
  - Live bug fixed: when a battle starts during `walk_to`, the state read after the call has no enemy party yet; the engine now gets the settled state that `_ensure_battle` reads, so the `encounter` is written. The result's `rules` block always carries the open encounter's verdict.
  - Parked (minor): `no_area` skips the shiny and dupes checks; rods' availability is shown as `opens` only (key items aren't read); HMs are judged by badge only.
- **Why:** each was found by a task review or the live check.
- **Cost if wrong / revisit when:** 5c should read key items for rods/HMs and feed battle context into the catch preview.
- **Refs:** pipeline/nuzlocke/engine.py, pipeline/nuzlocke/lookups.py, pipeline/run/recorder.py, roms/seaglass-3.0-b9f4d332/runs/run-m5b-test/

### D-113 · 2026-11-17 · M5c is split in three; 5c-1 gives the agent read access to bag, team and PC first
- **By:** user (approved), claude (proposal)
- **Scope:** milestone M5 (supersedes the 5c line of D-101)
- **Decision:** 5c-1 is read-only lookups: `bag(pocket?)`, `team()`, `pc(box?)`, a full bag for `item_info`/`find_item`, and `bag`/`team`/`pc` blocks in `state.json`. 5c-2 is travel (world graph with HM gating, `travel_to`, recomputed area order, `find_encounter`, `heal_at_center`). 5c-3 is menu drivers played like a player, checking RAM after each press (PC deposit/withdraw/move, graveyard and benching, never release; give/take held items; use items and TMs/HMs; reorder the party; naming screen; mart; grind helper to the cap), each change an event checked by the rules engine.
- **Why:** the user pointed out the agent could not see its bag, team details or PC, and did not know which lookups existed; every later decision depends on reading these.
- **Refs:** docs/superpowers/specs/2026-11-17-m5c1-know-your-stuff-design.md

### D-114 · 2026-11-17 · Bag pockets come from the game's own pocket table
- **By:** claude (review fix), user (warning about pockets)
- **Scope:** general; rom:seaglass-3.0-b9f4d332 (values)
- **Decision:**
  - The three pocket numberings (the item's `pocket` field, SaveBlock1 array order, bag-screen tab order) are kept apart and never converted by arithmetic. HMs are in TM/HM, rods in Key Items.
  - Discovery step `bag` (pure RAM, now in the default run) finds `gBagPockets` (EWRAM, 5 × {SaveBlock1 pointer, capacity}) by requiring two entries to point at pockets confirmed by their contents. Seaglass: index 0 Items +0x560 ×80, 1 Poké Balls +0x740 ×20, 2 TM/HM +0x790 ×70, 3 Berries +0x8A8 ×60, 4 Key Items +0x6A0 ×40; the regions tile SaveBlock1+0x560..0x998 exactly, physically ordered Items, Key Items, Balls, TM/HM, Berries (the vanilla order). Pockets named only by the enum order are `unverified` until an item of that pocket is seen there. A first version that sized pockets by the gap to the next one gave upper bounds and was replaced.
  - The old interactive step `bag` is renamed `battle_bag`.
  - `read_bag` re-reads SaveBlock1, the table pointers and the encryption key on every call.
- **Cost if wrong / revisit when:** re-run `nuz discover <rom> --only bag` once the save holds a TM/HM, a Berry and a Key Item to verify those names.
- **Refs:** pipeline/rom/discover/bag.py, pipeline/state/bag.py

### D-115 · 2026-11-17 · PC storage and boxed Pokémon levels/stats
- **By:** claude
- **Scope:** general; rom:seaglass-3.0-b9f4d332 (values)
- **Decision:** Discovery step `storage` (pure RAM, default run) finds `gPokemonStoragePtr` (Seaglass IWRAM 0x030051C0, right after gSaveBlock2Ptr, confirmed by structure): 14 boxes × 30 × 80 bytes from +4, names at +0x8344 ("BOX1".."BOX14"). Boxed Pokémon get a level from EXP and the species' `growth_rate` (new in species.json, SpeciesInfo +0x15, anchored on 10 species, enum MEDIUM_FAST 0 … SLOW 5) and stats from the standard formula; both matched the live party exactly. `Mon` gains `pp_bonuses` (PP Ups) for max PP. The graveyard is `rules.yaml` `pc.graveyard_box` (default the last box).
- **Cost if wrong / revisit when:** with no boxed Pokémon, 30×80 and 24×100 fit the same name offset; 80 is the prior. Re-run `--only storage` after boxing a Pokémon to confirm by checksum.
- **Refs:** pipeline/rom/discover/storage.py, pipeline/state/storage.py

### D-116 · 2026-11-17 · Playing guide, and `nuz doctor` for onboarding
- **By:** user (asked that the agent know its lookups, and whether all addresses belong in onboarding), claude
- **Scope:** general
- **Decision:**
  - `pipeline/guide.py` is the one source for the MCP server `instructions` and the `help(topic)` tool: tools in groups look / act / speak, habits (check `team`/`bag` before decisions, `area_info` before an encounter, `boss_info` before a boss, `item_info` for unknown items, `reason` on act tools). Every tool docstring starts with its group; a test fails if a registered tool is missing from the guide.
  - RAM addresses belong in discovery (they exist only in the running game), not in `nuz extract`. Pure-RAM steps that never press or ask run by default; steps needing a game moment stay `--only`.
  - `nuz doctor <rom> [--json]` lists, per MCP tool, the profile symbols/layouts/signatures it needs, which are present or unverified, and which `nuz discover --only <step>` to run and when. Seaglass now: 20/22 tools ready; `learn_move` and `answer_prompt` need `--only learn_move` at a learn-move prompt.
- **Refs:** pipeline/guide.py, pipeline/rom/doctor.py, README onboarding

### D-117 · 2026-11-17 · World graph from the ROM, built in `nuz extract`
- **By:** claude (user confirmed it belongs to onboarding)
- **Scope:** general; rom:seaglass-3.0-b9f4d332 (values)
- **Decision:**
  - `extracted/world_graph.json` (extract step `world_graph`) holds walkable regions per map (land/water, flood fill with the navigator's tile rules) and edges: warps, map connections, gates (`surf`, `cut`, `rock_smash`, `strength`, `waterfall`, `dive`, one-way `ledge`, `flag_clear:<n>` for flagged objects blocking a region boundary, `null` = water→land) and `script_warp` (gate `story`) from warp-family script commands. It is ROM-only, so it belongs to `nuz extract`; live gates (badges, TM/HM pocket, flags) are applied at plan time. Seaglass: 3238 nodes, 1214 warps, 326 connections, 1802 gates, 257 script warps.
  - Obstacles are recognised by their shared script (≥2 objects, one badge-flag check, one TM/HM item check whose move is Cut/Rock Smash/Strength, a field-effect argument), never by graphics id: Seaglass cut 0x0832DC72 (34), rock smash 0x0832DD7D (44), strength 0x0832DFC9 (59).
  - Dropped: warps to an out-of-range warp id (the Pokémon Center 2F stairs; Seaglass removed the 1F stair warp) and off-map warp tiles; 45 dynamic warps skipped.
  - `extracted/places.json` (step `places`): 18 Pokémon Centers (nurse anchored on the shared call target 0x0830DC85 confirmed by the heal special — the most common object script was not the nurse) and 36 mart clerks.
- **Refs:** pipeline/world/graph.py, pipeline/rom/extract/places.py

### D-118 · 2026-11-17 · Reach-based area order is two-pass and flags conflicts with levels (supersedes the level-only order of D-085 as the preferred source; `order` itself is unchanged)
- **By:** claude (review rulings)
- **Scope:** general, milestone M5
- **Decision:**
  - Two passes over the graph per segment: free (story and flag edges closed) and story (open). `first_segment_reach` = min(free segment, max(story segment, level estimate)); basis `reach`, `reach+levels` or `levels` (unreachable). Same per method (`opens_segment_reach`). HM gates need the HM's badge ≤ s and its item obtainable by s; a land→water gate also needs Surf.
  - Mr. Briney's boat is not a warp command the walker sees, so Dewford, Slateport, Mauville, Granite Cave and the Old Rod come out at segment 5 by reach vs 0–1 by levels. Instead of guessing, an area/method whose reach segment is ≥2 later than its level segment behind a gate gets `segment_conflict {level, reach, why}`; `area_info` shows it. 54 conflicts (21 areas, 33 methods) on Seaglass.
  - `order` and the profile's confirmed `area_order` are untouched; `order_reach` is added for the user to review before it replaces `order`.
- **Cost if wrong / revisit when:** if the boat's mechanism is found (a special or native), add it as a `story` edge and the conflicts resolve.
- **Refs:** pipeline/world/reach.py, roms/seaglass-3.0-b9f4d332/extracted/extraction_report.md

### D-119 · 2026-11-17 · `travel_to`, `find_encounter`, `heal_at_center`
- **By:** claude
- **Scope:** general, milestone M5
- **Decision:**
  - `travel_to(target)` (map name, area, `[g,n]`, `[g,n,x,y]`, `pokemon_center`/`mart` nearest, `<Town> Pokémon Center`/`Mart`) plans with Dijkstra over the graph with live gates and walks each leg with `walk_to` (gaining `swim=True` for water legs). Field moves are used only after the yes/no text names the move. Strength puzzles and Dive are closed edges for now; `script_warp` edges are closed for walking (they appear as `story` gates in `no_path`). HMs unknown when the TM/HM pocket is unverified/undiscovered.
  - `find_encounter(method, purpose)`: land (grass/cave behaviours) until a battle; waits up to 120 frames through the battle intro's script lock (found live); water needs the surfing flag (`gPlayerAvatar` not yet discovered → `failed/not_discovered`); rods are 5c-3. The rules engine refuses it in a used area unless `purpose="grind"`.
  - `heal_at_center()`: travels to the nearest Center, talks to the nurse, answers Yes only to the heal question, writes a `heal` event with HP before/after.
  - Live (run-m5c2-test, abandoned): Route 102 → Petalburg Center in one call, healed 17/28 → 28/28; Seedot encounter `counts`, second `find_encounter` `rule_blocked`, grind allowed (`area_used`).
- **Cost if wrong / revisit when:** encounter `method` is still `unknown` from `find_encounter`; pass it to the rules engine when `separate_fishing_surf` matters.
- **Refs:** pipeline/exec/travel.py, pipeline/exec/field.py, README "Getting around"

### D-120 · 2026-11-17 · Field menus: discovered screens, text from the game's action tables
- **By:** claude
- **Scope:** general; rom:seaglass-3.0-b9f4d332 (values)
- **Decision:**
  - Discovery step `field_menus` (default run, self-driving: START, Up/Down, B, and A only on an entry whose decoded text matches) records the start menu, party menu, party submenu and field bag. Three share a callback2 with another screen, so each has a discriminator: start menu = overworld cb2 + `sLockFieldControls` + an open `sMenu` window; party submenu = party cb2 + the `sMenu` window whose height is 2 × entries and whose list ends in CANCEL (the window id stays "open" as the message box); field bag = bag cb2 + `BagPosition.bagCallback`. Cursors: `sMenu.cursorPos` (start menu and submenu), `gPartyMenuCursor` (+1 = the SWITCH target), `gBagPosition` pocket/cursor (shared with the battle bag), scroll position from the struct shape.
  - Menu text is not in RAM: each menu keeps a u8 action-id array indexing a ROM table of {text, func}; entries are decoded from it, never indexed by position. Seaglass adds DEXNAV (start menu) and FOLLOWER (submenu); the item menu is a 2×2 grid (USE, GIVE, TOSS, CANCEL).
  - `gPlayerAvatar` follows `gObjectEvents`; surf bit 0x08 is the expansion prior, `surf_bit_confirmed: false` until seen surfing, so water encounters refuse until then.
- **Refs:** pipeline/rom/discover/field_menus.py, pipeline/exec/menus.py

### D-121 · 2026-11-17 · Field act tools and their rules
- **By:** user (holdability, rod testing), claude
- **Scope:** general, milestone M5
- **Decision:**
  - `party_order`, `give_item`, `take_item`, `use_item`, `use_repel`, `fish` are played through the menus, each press checked in RAM; unexpected screens stop the tool; `back_to_overworld` presses only B and never on an unrecognised screen. Events `party_reorder`, `item_given`, `item_taken`, `item_used`, `repel_used`, `tm_taught`, `level_up`, `evolution`.
  - Holdable = the ItemInfo `importance` is 0 (the game's own give check): all Items, Berries, Poké Balls and TMs; not HMs and Key Items; Exp. Share and Dynamax Band (Key Items with importance 0) are `unverified`; Mail is refused until 5c-3b. The game's response stays final.
  - The swap prompt is answered only when it names the held item and asks to switch the two items (the game names only one item).
  - A learn-move prompt is handed to `learn_move`, never answered by `use_item`; evolutions are never cancelled unless `allow_evolution=False`.
  - Rules: refuse items, give and take on dead/0-HP/egg targets (revives included); `banned_items` (new key); `repel_manipulation: forbidden` refuses `use_repel`; Rare Candy over the cap refused unless `allow_over_cap=True` (then `rule_note`). Encounter `method` now comes from the tool (land, water, rod).
  - Fishing was built and unit-tested without a rod (the Old Rod is a Dewford gift behind the story); `nuz doctor` carries `live_verified` per tool. Live-verified: party_order, give/take, use_item medicine (Potion 24→28). Not yet: fish, rod/water encounters, use_repel, Rare Candy, stones, TMs, PP items.
  - Live run run-m5c3a-test (abandoned) used the save's only Potion.
- **Refs:** pipeline/exec/items.py, pipeline/exec/fishing.py, pipeline/rom/doctor.py, README "Field menus"

### D-122 · 2026-11-17 · Dev cheats are allowed on test runs only
- **By:** user
- **Scope:** general
- **Decision:** For pipeline development and testing, RAM cheats (money, balls, any item) are fine to save time; real runs never cheat (`cheats_and_codes: forbidden`). `nuz dev give-item | set-money | heal-party` is CLI-only (never an MCP tool), refuses unless the active run's story is `pipeline-tests` and its status is active, writes through the bridge (bag slot from the live `gBagPockets`, quantity XOR key16, money XOR the full key), re-reads to verify, and logs a `cheat` event (source user).
- **Why:** the user did not want time spent playing the story to obtain test items (e.g. the Old Rod in Dewford).
- **Refs:** pipeline/cli.py (`nuz dev`), README

### D-123 · 2026-11-17 · PC, naming screen, mart, grind helper
- **By:** user (keyboard grid approach), claude
- **Scope:** general; rom:seaglass-3.0-b9f4d332 (values)
- **Decision:**
  - PC: the Center PC is a map tile (behaviour MB_PC), not an object; `places.json` lists 18. Discovery `pc_storage` finds the box screen, cursor, menus (Seaglass order MOVE, DEPOSIT, WITHDRAW…) and the box chooser; heap-held addresses are re-verified on every use and stop with `not_discovered` when they no longer check out. Tools `pc_deposit`, `pc_withdraw`, `pc_move`, `bury`, `bench`, `unbench`; RELEASE is never selectable. Rules refuse withdrawing the dead, moving out of the graveyard, depositing the last living member, a living Pokémon into the graveyard, a dead one anywhere but the graveyard, and unbench while over the cap. The PC slot geometry (30 × 80) is now confirmed by a boxed Pokémon's checksum (D-115's prior).
  - Naming: keyboard pages are 2D grids decoded from ROM tables; discovery explores the real cursor graph (97 cells, wrap-around, the button column, page-switch landings) and `nickname` plans the shortest key path by BFS, reads the cursor after every press, re-plans on a dropped press, presses A only on the target cell and checks the buffer gained exactly that letter. Names are unique across the run (case-insensitive); the theme is guidance in `help("nicknames")`.
  - Mart: `buy`/`sell` confirm only when the game's price prompt names the expected item, quantity and total; the live stock list (`sMartInfo`) is the truth for badge-dependent variants; Seaglass pays a quarter of the price when selling (`sell_divisor` 4, discovered).
  - Grind: `grind(target_level)` to the level cap at most, stopping before a KO whose EXP (from the new `exp_yield` in species.json) would pass the cap, under 40% HP, on a trainer battle or anything unexpected.
  - Finding: only the battling Pokémon gained EXP in this save; party-wide EXP needs Seaglass's Exp. Share key item (corrects the "always-on EXP Share" assumption in spec §5.7 for this save).
- **Refs:** pipeline/exec/pc.py, naming.py, mart.py, grind.py; README

### D-124 · 2026-11-17 · 5c-3a leftovers verified live with test cheats
- **By:** claude
- **Scope:** general; rom:seaglass-3.0-b9f4d332 (values)
- **Decision:** With cheated items on a test run: `fish("old_rod")` caught a bite into a Magikarp battle (`method: rod`); fishing text lives only in the text printers, so `gTextPrinters` was recorded in the profile by hand with evidence (no discovery step yet — a new ROM needs one); the Key Items and TM menus are 2×2 grids. `use_repel`, Rare Candy (Lv 11→12) and TM teaching worked; the field "delete a move?" prompt needed a new `field_learn_move`; `nuz discover --only learn_move` now also works on field prompts and recorded `move_forget`, `gMoveForgetCursor` and the yes/no signature. With a TM and the Old Rod in the bag, re-running `--only bag` verified the TM/HM and Key Items pocket names (D-114). `nuz doctor`: 41/41 tools ready.
- **Cost if wrong / revisit when:** onboarding a new ROM: add a discovery step for `gTextPrinters`. Still unit-only: Good/Super Rod, stones/evolution, PP items, water encounters.
- **Refs:** pipeline/exec/fishing.py, pipeline/rom/discover/learn_move.py

### D-125 · 2026-11-18 · Chapter split leaves the pipeline; a writer agent owns it
- **By:** user
- **Scope:** general; milestone M5
- **Decision:** A separate writer agent reads the run log and does the chapter cuts, chapter summaries, highlights, script and storytelling. This pipeline delivers only the complete log (events, `cast.json`, screenshots). The event field `chapter` stays `null` here. M5's exit becomes: badge 1 under Nuzlocke rules with a complete log (`nuz check-log` clean).
- **Why:** the playing agent should focus on playing; story work is a different job.
- **Supersedes:** the "5-chapter split" in spec §8 (M5 row), §6's chapter bullets and §10 "Chapter cuts made after each badge"; cost-per-chapter in §5.10.
- **Refs:** docs/superpowers/specs/2026-11-18-m5d-run-log-and-exit-design.md

### D-126 · 2026-11-18 · Key moments logged per hit, by code, inside the battle actor
- **By:** user (per hit, by code), claude (field details)
- **Scope:** general; milestone M5d
- **Decision:** The battle actor records every hit (move, damage, crit, effectiveness, miss, residual source, HP of both sides) into the `turn` event, and writes detailed `ko` (foe fainted) and `faint` (ours fainted) events with shots, the full state of attacker and target, the preview's prediction and the agent's existing `reason` for that turn. No extra agent call; the agent is never asked to log. Unreadable fields are `null` and listed in `unknown`. `death` keeps its `cause` string and gains `cause_event`.
- **Why:** the user wants detailed key moments for the cast list and the story, without slowing play or depending on the agent.
- **Alternatives:** per-turn state diff (misattributes when both sides hit or residual damage finishes a Pokémon); the agent logging moments (slow, gaps).
- **Refs:** docs/superpowers/specs/2026-11-18-m5d-run-log-and-exit-design.md

### D-127 · 2026-11-18 · Hit tracker: text opens a hit, a settled RAM read closes it
- **By:** claude
- **Scope:** general; milestone M5d
- **Decision:** `pipeline/battle/hits.py` splits each new text page into sentences. "X used Y!" or a residual line ("hurt by poison/burn", sandstorm/hail, recoil, items, Leech Seed) opens a hit with the target's HP from that page's snapshot. Crit, effectiveness, miss and "Hit N time(s)!" pages attach to the open hit. The hit closes on the next move or residual line, on "fainted!", or at the end of the call, using the HP seen on the last attached page (end of call: a fresh read). Damage is the target's HP drop, `0` for a miss or immune, else `null` with `unknown: ["hp"]`. Side comes from text prefixes (Wild/Foe/The opposing) then nickname/species, else `unknown`. A multi-hit volley is one record with `unknown: ["multi_hit_split"]` (the pages show no per-hit HP). Residual hits have `side: "unknown"`, `attacker: null`; the target says who was hurt. A "fainted!" with no hit aimed at that side makes a hit with `source: "other"` and `unknown: ["cause"]`. The same page seen again on the next call is ignored. `BattleMon` gains `personality`; `ko`/`faint` carry it. `death.cause_event` is the id of the matching `faint` in the same call.
- **Why:** text is the record of what happened; RAM HP is best effort.
- **Cost if wrong / revisit when:** a ROM prints damage text after the HP drop (residual hp_before would be low, damage null); Seaglass not yet checked live.
- **Refs:** pipeline/battle/hits.py, pipeline/battle/actor.py, pipeline/run/recorder.py, pipeline/nuzlocke/engine.py

### D-128 · 2026-11-18 · Live check of M5d (run-m5d-test): per-hit attribution and cast do not hold on the real game
- **By:** claude
- **Scope:** rom:seaglass-3.0-b9f4d332; milestone M5d
- **Decision:** Recorded as findings, no code change in this task. Live on Route 102: (1) `battle_turn` stops with `interrupted/choice_prompt` (prompt_kind `yes_no`) on almost every battle text page, because the controller signature `battle_signatures.yes_no` is also the wait-for-text state; each stop closes the call, so the "X used Y!" page and the "fainted!" page land in different calls and every `ko`/`faint` has `attacker: null`, `side: "unknown"`, `damage: null`, `prediction: null`, `reason: null`. (2) Pages that need A ("X fainted!", "Can't escape!") never advance through `battle_turn`: it stalls until the operator presses A. (3) `death` is written when the engine sees HP 0, before the `faint` event, so `cause_event` is `null`. (4) No `battle_end`/`encounter_end` was logged when the end came in a stop that returned `not_my_turn` from the overworld, and no `battle_start`/`encounter` for a battle that began inside `travel_to`. (5) `cast.json` stays empty in a run started from a save (nothing creates entries without catch/gift), so `check-log` flags the party. (6) After "Use next?" yes, no tool selects the next Pokémon (`choose_switch`).
- **Why:** evidence in roms/seaglass-3.0-b9f4d332/runs/run-m5d-test/events.jsonl (kos e000015, e000090, e000171, e000678; faints e000341, e000812; deaths e000325, e000805).
- **Cost if wrong / revisit when:** the exit run's log would lack hit detail for key moments; fix before the exit run.
- **Refs:** pipeline/battle/actor.py (_on_battle, _prompt_stop), pipeline/battle/screen.py, pipeline/battle/hits.py, pipeline/nuzlocke/engine.py

### D-129 · 2026-11-18 · M5d run log: cast, shots, ask_user, watchdog, check-log
- **By:** claude (builder calls from the approved M5d design)
- **Scope:** general; milestone M5d
- **Decision:**
  - `cast.json` is a pure fold of `events.jsonl`, keyed by personality, rebuilt after each cast-touching call. Gender comes from the species `gender_ratio` and the personality value. Shiny comes from the party Mon. `first_battle` is credited only to the lead and to switch-ins.
  - An evolution carries `to_species`, read from the party after evolving when the text alone doesn't name it.
  - Personality is carried on catch, gift, nickname, level_up, move_learned, evolution, ko and faint. Unresolvable → null + `unknown`.
  - A shot failure keeps the event (`shot: null`, `shot_error`). First-visit map shots are taken per run.
  - `ask_user` writes a `user_help` event with qid `qNNN` and a shot, and sends a desktop notification through `osascript` with the question as an argv item (never parsed as script). `user_answer` appends to `wiki/wiki/areas/<area>.md` or `rulings.md`.
  - Watchdog progress means: the first map entry, a badge (the engine emits it), a catch or gift, or `flag_set`. `flag_set` is a diff of `state.flags`, skipping temp flags below 0x20. Every goal counts. The default budget is 25 (`watchdog.goals_without_progress`), and one event is written per crossing.
  - `nuz check-log` gap kinds:
    - `battle_without_hits`
    - `moment_missing_field` (a field is present when it has a value or is listed in `unknown`; `trainer` is required in trainer battles)
    - `moment_unattributed`
    - `faint_without_death`
    - `cast_out_of_step` (party only; state.json has no PC)
    - `missing_shot_file`
    - `map_without_first_shot`
    - `missing_personality`
    - `unreadable_state`
    - `unreadable_event_line`
- **Cost if wrong / revisit when:** trainer/NPC flags at or above 0x20 also count as progress, which can delay the watchdog. A save-started test run always shows `cast_out_of_step`, because it has no catch events.
- **Refs:** pipeline/run/cast.py, ask.py, check_log.py, recorder.py

### D-130 · 2026-11-18 · Battle flow fixes from the M5d live check
- **By:** claude
- **Scope:** general; rom:seaglass-3.0-b9f4d332 (values)
- **Decision:**
  - **Prompts:** `battle_signatures.yes_no` (0x0805CC2D in Seaglass) is the battle controller's idle function, not a yes/no box. It matches plain text pages too. Phase `prompt` is now decided by the question text alone: the known prompt patterns, or a trailing "?". A non-question line never gets an A as a prompt answer, and "X fainted!" and "Can't escape!" advance as busy text. `learn_move` keeps its controller check as a "printing finished" gate.
  - **Switching:** `battle_turn({"switch": slot})` works at the in-battle party menu ("Use next?" and voluntary).
    - Field discovery now records `sPartyMenuInternal` (in Seaglass, 13 bytes before `gPartyMenuCursor`) and `layouts.PartyMenuInternal.actions` = 15, with evidence.
    - The cursor is read back after every press, and SHIFT/SEND OUT is chosen by decoded text.
    - The switch is confirmed by the battler's personality changing, polled for up to 1500 frames with nothing pressed. A refusal gives `failed/trapped`, after one A that is gated on the exact refusal text. No change gives `failed/switch_unconfirmed`.
  - **Events:** `death` waits for its `faint`, unless the call ends the battle, whites out or empties the party.
  - **Battle start/end:** `battle_start` and `encounter` are logged even when the battle starts inside travel/find_encounter. A late `battle_end` says `won` only for a wild battle, kos ≥ the opponent count, or win text; otherwise `ran` (from "Got away safely!") or `unknown`.
  - **Move press:** a move A that gets no refusal text is retried once while the cursor is still on the move (`retried: true` on the result and the `turn` event). A refusal text gives `failed/move_refused` and is never retried. The root cause of the dropped press is unproven: it could not be reproduced in ~100 live move calls.
- **Cost if wrong / revisit when:** an unknown hack yes/no prompt that doesn't end in "?" would get an A (YES). The trapped path has not been seen live. A 90-frame wait after the party menu opens is a shortcut, since no input-ready signal was found.
- **Refs:** pipeline/battle/state.py, screen.py, switch.py, actor.py; pipeline/rom/discover/field_menus.py; pipeline/nuzlocke/engine.py

### D-131 · 2026-11-18 · Whole-repo audit fixes (18 findings + review wave)
- **By:** user (asked for findings 1–18 fixed; subagents on Opus from the review wave on), claude (rulings below)
- **Scope:** general
- **Decision:**
  - **Battle:**
    - An allowed evolution stops at a learn-move question instead of pressing A.
    - `learn_move` refuses on an already-open move-forget screen and never resumes it.
    - A bridge error returns `failed/bridge_error` carrying the events and hits gathered so far. A failed call with hits writes one `turn`.
    - Battle pages are deduped per battle, so a retry never logs a level-up or a learned move twice.
    - Names with a period ("Mr. Mime") are protected from the sentence splitter.
    - A turn counts once per committed action, at the next action menu.
  - **Rules and log:**
    - Party loops use readable Pokémon only. An unreadable slot blocks every whole-party decision (white-out, all-dead run end, the "party at 0 HP" death trigger) for that read, and is logged as a `party_unreadable` rule_note.
    - A crashed rules check refuses (`rule_check_failed`): the rules fail closed.
    - Event logs are read tolerantly, bytes per line, so a torn character can't make a run unreadable.
    - There is one level-cap function, in nuzlocke/rules.py. Unreadable badges give an unknown cap everywhere. With caps on and the cap unknown, `grind`, Rare Candy and unbench refuse with `cap_unknown`; `allow_over_cap` still overrides Rare Candy and is logged.
    - The catch event carries `in_party` for the cast list.
    - The cast fold is incremental, and `EventLog.tail`/`since` read from the end of the file.
    - run.json, stories.yaml and profile.json are written atomically.
  - **Tools:**
    - `help` is registered: the main block is now last in mcp_server.py.
    - `field_learn_move` credits the Pokémon whose moves changed, and presses A only on known post-forget lines.
  - **ROM setup:**
    - `discover` saves what succeeded on a failure or Ctrl-C.
    - `layouts` merge one level deeper and never downgrade a pocket confirmed by its contents.
    - `--layout` defaults to the existing profile's layout.
    - `verified` is kept unless discovered data, layout, sha1 or fingerprint changed.
    - `nuz tables` keeps fields and evidence that a fresh read lacks.
    - `reach` runs whenever `story` runs.
- **Cost if wrong / revisit when:** a party slot that stays unreadable for many calls also blocks a real white-out; the rule_note shows it. `LEARN_TEXTS` matching "forgot" also matches the stale "Which move should be forgotten?" page (see the re-review). Not yet seen live: the evolution learn-move stop and the post-forget text list.
- **Refs:** pipeline/battle/actor.py, learn.py, hits.py; pipeline/nuzlocke/engine.py, rules.py, lookups.py; pipeline/run/events.py, recorder.py, cast.py; pipeline/exec/items.py; pipeline/mcp_server.py; pipeline/rom/discover/core.py, runner.py; pipeline/rom/profile.py

### D-132 · 2026-11-18 · Second whole-repo audit: fixes for findings 1–18 and their review wave
- **By:** user (asked for findings 1–18 fixed, on Opus agents), claude (rulings below)
- **Scope:** general; rom:seaglass-3.0-b9f4d332 (values)
- **Decision:**
  - **Battle outcome:** an unreadable party slot never decides "lost" or "caught", in the actor (`_outcome`), in the recorder's late battle close and in the engine. Without deciding battle text, the outcome is `unknown` (`reason: outcome_unknown`, `unknown: ["outcome"]`). That closes the encounter and blocks nothing.
  - **Damage calc:**
    - Multi-hit moves show the sum of all hits. 2–5-hit moves count 3 hits, 5 with Skill Link and 4–5 with Loaded Dice (ability and item now reach the calc's Move).
    - Entry hazards are never sent to the damage calc; they show only in the switch-in block.
    - The player's EVs reach the preview.
    - MOVE_EFFECT ids in this ROM: FREEZE = 4, FROSTBITE = 7. This supersedes the "FREEZE 7" in the M3 plan.
  - **Learn-move:** `learn_move(None)` answers an open "Stop learning X?" with one A, gated on its text and the yes/no controller. An HM that can't be forgotten returns `forget_refused` with a working hint.
  - **Rules and lookups:**
    - Past the last badge, the boss segment and level cap advance by the run's own won battles against the league bosses, matched by the trainer text. Only evidence about those bosses moves or blocks the segment. Unknown gives an unknown cap, never a wrong boss.
    - The badge count catches up from the latest readable state.
    - `catch` with no encounter verdict judges the encounter at check time through the normal path. Trainer versus wild is decided first, an unknown method never opens a second encounter slot, and anything unreadable fails closed.
    - The cast list resolves move ids to names and folds `tm_taught`.
  - **Travel:**
    - A surfer can get off the water only onto elevation-3 land, and 0/15 tiles keep them surfing.
    - Elevation 0 sets the player's current elevation to 0; only 15 keeps the old one. The navigator now matches graph.py and the game. An earlier ruling of mine set this finding aside from memory and was wrong.
    - Current tiles are one-way: each is its own graph node, joined by `current` edges, and travel rides a run of them in one walk.
    - Surf and dismount edges exist only at player elevation 3. Land→water gates that would need Surf after an obstacle are closed in travel.
    - travel locates the player on the ROM grid, the same one the graph was built from.
  - **Bridge:** an in-flight job is never re-run. Only its own client's disconnect cancels it. A failed reply send no longer wipes the next client's job.
  - **ROM setup:**
    - Discovery steps `learn_move`, `naming_screen`, `pc_storage` and `mart` press only on live proof of the right screen (and facing the PC or clerk); otherwise they return `pending` with nothing pressed. A recorded signature is never replaced; a different live value is reported as a conflict.
    - Evolution method names come from the vendored expansion 1.9.3 table, and EVO_NONE rows are dropped.
    - Extract steps declare the files they write, so `nuz doctor` prints real commands.
    - The reach fallback ignores a level estimate that has no evidence.
- **Cost if wrong / revisit when:**
  - Event-only islands (Battle Frontier, Southern Island, Faraway, Birth, Navel Rock) now show reach segment 5, because their ferry and ticket warps carry no gate in the data. They need an event-only tag.
  - League boss matching assumes the "X would like to battle!" intro shows for the Elite Four and Champion. If it doesn't, the cap says unknown.
  - Nothing here was run live: the surf, current and elevation rules, the discovery proofs, and the Lua guard (there is no Lua runtime on this machine).
  - With `separate_fishing_surf: true`, grind and find_encounter still look up `<area>:unknown`. This is an old bug, and the setting is off by default.
- **Refs:** pipeline/battle/actor.py, learn.py, preview.py; pipeline/calc/calc.mjs; pipeline/run/recorder.py, cast.py; pipeline/nuzlocke/engine.py, rules.py, lookups.py; pipeline/exec/navigator.py, travel.py, items.py; pipeline/world/graph.py, reach.py; pipeline/bridge/bridge.lua; pipeline/rom/discover/learn_move.py, naming_screen.py, pc_storage.py, mart.py; pipeline/rom/extract/evo_methods.py; pipeline/rom/doctor.py

### D-133 · 2026-11-18 · Leftover audit findings fixed (the smaller items from both audits)
- **By:** user (asked for the leftovers fixed), claude (rulings below)
- **Scope:** general; rom:seaglass-3.0-b9f4d332 (values)
- **Decision:**
  - **Badges:** a new badge is accepted only on a plausible read. A gapped or multi-badge rise waits for one more read, and a real badge is caught up on the next call. Rule checks (Rare Candy, bench, unbench, cap) use the same guarded count.
  - **Battle:**
    - `catch` is refused while wild-versus-trainer is unknown. `run` is refused only in a known trainer battle, because the game itself refuses RUN against trainers. This supersedes the first version of this round, which refused both.
    - With all PP at 0, `battle_turn` can make the FIGHT press that becomes Struggle.
    - The catch preview uses the real turn number.
    - The evolution summary lists moves the evolved form can no longer learn.
    - The bench block leaves out Eggs and shows status.
    - Primal weather is counted at end of turn.
    - Switch lines ("Go! X!", "Do it! X!") are matched only at the start of a page.
    - The calc service has a read timeout and restarts on the next call.
  - **Run log and lookups:**
    - `user_answer` is idempotent per question.
    - `boss_info` no longer cuts its matches silently.
    - Balls are found from the item data, not the name.
    - Events carry a null `segment` plus `unknown` when badges can't be read.
    - `hidden` encounter odds are computed or marked unknown.
    - With split encounter slots, grind and find_encounter check the real method's slot, and a used `<area>:unknown` blocks every slot of that area.
  - **Ticket islands:**
    - A script warp carries its script's item and flag checks. An area reached only by such a warp gets `access` (what it needs and where that comes from) and a reach segment of the later of the port and the gift. `event: true` is kept only when the data shows no source.
    - In Seaglass, the Battle Frontier needs the S.S. Ticket from the Mossdeep NPC.
    - Southern, Birth and Faraway Islands and Navel Rock need "a ticket from the Mossdeep NPC (which ticket: unknown)". The Lilycove sailor picks the island in code, so the data can't tie a ticket to an island.
    - An earlier ruling of mine in this round marked all five event-only. That was wrong for Seaglass.
  - **Game actions:**
    - `give_item` reads the yes/no cursor before each A on the swap prompt.
    - The PC, mart, item and fish tools catch bridge errors and back out with B, only on known screens.
    - `press_buttons` refuses the soft-reset combo and caps hold length.
    - `field_learn_move` refuses an HM before any press.
    - `walk_to` stops with a reason on a current, and `travel_to` names the closed gate.
  - **ROM setup:**
    - Elite Four maps sort numerically.
    - The trainer walk skips empty entries.
    - Hard-coded offsets are marked as priors.
    - A failed species anchor check keeps the old file and exits non-zero.
    - A bad map pointer skips that map.
    - The sprite TM range comes from the item data.
    - The Mega Ring is no longer an evolution item.
  - **Scripts:** `stop.sh` kills only the mGBA this project started. `.gitignore` covers more patch and archive forms and `roms/*/rom/`.
  - **Lean:** dead code is deleted and duplicate helpers are merged (`_in_rom`, `_addr`, the text decoders 3 → 2, one `back_to_overworld`), with behaviour unchanged.
- **Cost if wrong / revisit when:** a false badge can still get through if the bad read repeats across calls. Not seen live: Struggle, the pid-based stop, the island trips, the HM guard's cursor assumption.
- **Refs:** pipeline/nuzlocke/engine.py, lookups.py; pipeline/battle/actor.py, catch.py, preview.py; pipeline/calc/service.py; pipeline/run/ask.py; pipeline/exec/items.py, pc.py, mart.py, travel.py; pipeline/world/reach.py; pipeline/rom/extract/; pipeline/launch/launch.py; .gitignore

### D-134 · 2026-11-18 · Third audit, round 1: fail-closed and verify-before-press fixes (findings 1, 2, 4, 8, 10, 11, 12, 16–19)
- **By:** claude (the user asked: "fix all 20", one agent per finding, I review)
- **Scope:** general
- **Decision:**
  - **Double battles are refused, not played.** `read_screen` carries the double bit of `gBattleTypeFlags`. In a double battle `battle_turn`, `catch`, `answer_prompt` and the battle loop stop with `double_battle_unsupported` and press nothing. The bit is checked only while the game is in battle (it can keep its old value after one). Unknown flags keep the old behaviour.
  - **Rule checks fail closed on an unreadable party or box slot.** The PC tools, `use_item`, `give_item` and `take_item` return `rule_check_failed` when the state is unread or the named slot failed its checksum. An unreadable box mon gets its own message. Empty and out-of-range slots still go to the executor, which refuses them itself.
  - **PP items verify the move list.** `use_item` refuses `no_such_move` before any press. In the menu it waits for the game's move list (an sMenu, 8 tiles high, one entry per known move; from party_menu.c of expansion 1.9.3), moves with the verified cursor helper, and confirms only when the cursor reads the move.
  - **The discovery `dialogue` step presses A at the PC only on proof.** No text after the first A: wait without pressing, then B only, and `pending["dialogue"]`. The "is the menu open?" question to the operator is gone; an answer is not RAM proof.
  - **`grind` uses the guarded badge count** for its cap, like Rare Candy and bench.
  - **Surf from a bridge tile:** an elevation-15 tile offers Surf only if its run of 15 tiles touches elevation-3 land (a walker keeps the elevation he came with). The Seaglass graph is regenerated: 8704 edges, the 10 false surf edges are gone.
  - **A catch sent to the PC is `caught`.** The recorder remembers that a logged turn of the open battle showed "was caught"; the late close then says `caught` even with no new party member. My ruling in review: the agent's second source, the leftover text "transferred to", was removed; it was untested, its wording was from memory, and a stale buffer must not make a catch.
  - **`walk_to` swims when the player is surfing.** Unknown surfing state keeps the caller's value.
  - **`heal_at_center` checks the heal.** Any readable non-egg member not at full HP or with a status: `failed/not_healed`. An unreadable slot: `done/healed_unverified` with no `healed` flag, so no heal event is logged.
  - **The bag cursor loop is bounded by distance**, not 64 presses.
  - **A boxed Pokémon of unknown species has level, HP and max HP `None`**, never 0. `unbench` with a cap set refuses it with `cap_unknown`.
- **Why:** third whole-repo audit (four auditors). Each item had a concrete wrong result: blind presses in a double battle, a living Pokémon buried on a failed read, a PP item on the wrong move, a false Surf plan.
- **Cost if wrong / revisit when:** none of this was run live. Double battles (78 trainers in Seaglass, one gym) now need support before that gym. The dialogue step can still take stale PC text in `gStringVar4` as proof on a quick re-run. Lookups (`species_info`, the state snapshot) still show the cap from the raw badge read; display only.
- **Refs:** pipeline/battle/screen.py, actor.py, catch.py; pipeline/nuzlocke/engine.py; pipeline/exec/items.py, menus.py, field.py, executor.py; pipeline/rom/discover/dialogue.py; pipeline/mcp_server.py; pipeline/world/graph.py; pipeline/run/recorder.py; pipeline/state/storage.py

### D-135 · 2026-11-18 · Third audit, round 2: evolution, battle kind, bag rows, log reading (findings 3, 5, 7, 9, 13, 14)
- **By:** claude (the user asked for all 20; one agent per finding, I review)
- **Scope:** general, with one pokeemerald-expansion fact
- **Decision:**
  - **Each evolution gets its own decision.** `_evo` keeps the name from "X is evolving". A scene naming another Pokémon stops and asks; A and the cancel B are never pressed into it. Scenes are told apart by that name, because both use the same callback.
  - **A battle of unread kind is never guessed wild.** `_judge_encounter` judges only `kind == "wild"`. New `_judge_late` judges an open, unjudged battle on any later call that reads the kind from `gBattleTypeFlags`, at the latest just before its `battle_end` is handled. A kind that never reads leaves the area unused and `catch` refused. The ledger gets `battle_open`, and `battle_start` is applied before the encounter is judged, so memory and a re-fold agree. Supersedes the guess left in place by D-132.
  - **Bag rows are found after the bag opens.** Fact checked in expansion 1.9.3 `item_menu.c`/`item.c`: every bag open (field, shop sell, give) runs `UpdatePocketItemLists`, which sorts the TM/HM and Berries pockets by id and compacts the others, in the save-block bag itself. New `MenuDriver.bag_to_item` re-reads the pocket with the bag open, moves, and checks the row at scroll + cursor is the item before any A. `use_item`, `use_repel`, `fish`, `give_item` and `sell` use it.
  - **A TM is taught only when the question names its move** (`tm_move_name`); otherwise B and `menu_desync`. A ROM whose item data lacks that name cannot teach TMs through `use_item`.
  - **`catch` uses the shared bag helper.** It counts the pocket's scroll, reads the ball's row after the bag opens, and presses USE only when the text says "<ball> is selected". `bag_discovered` now needs `gBagPosition`, `sMenu` and `sLockFieldControls`.
  - **One way to split the log.** The ledger loads through `EventLog._events()`; `check-log` splits on `"\n"` only. `splitlines()` broke events at U+2028, U+0085 and similar, which the log writes raw.
  - **The rules run even when logging fails part way.** `_derive` has its own `except`; `engine.after` still judges the events already written and the result carries `record_error`. A `_stale` flag, cleared only by `_rebuild`, forces a re-fold after an engine failure or another writer's append (the old marker was undone by the next write). A typeless actor event is skipped with a `record_error` event.
- **Why:** each had a concrete wrong result: a Pokémon evolved unasked, a route's encounter burnt by a one-Pokémon trainer, the wrong TM taught, the wrong ball thrown, a death lost on reload, a loss never judged.
- **Cost if wrong / revisit when:** nothing was run live. When the kind is read only at `battle_end`, the log holds `battle_end` before `encounter`. The in-battle bag's pocket wrap and the "is selected" wording are from the shared field code and memory, not seen live; a mismatch fails closed (`menu_desync`), it does not press wrong. `record_error` is a new event type.
- **Refs:** pipeline/battle/actor.py, catch.py; pipeline/nuzlocke/engine.py, ledger.py; pipeline/exec/items.py, mart.py, menus.py; pipeline/run/recorder.py, check_log.py

### D-136 · 2026-11-18 · Third audit, rounds 3 and 4: Shedinja's own id, late-close gifts, duplicates (findings 6, 15, 20)
- **By:** claude (the user asked for all 20; one agent per finding, I review)
- **Scope:** general, with one pokeemerald-expansion fact
- **Decision:**
  - **An owned Pokémon's id is `mon_key`, not the bare personality.** Fact checked in expansion 1.9.3 `evolution_scene.c`: `CreateShedinja` is a `CopyMon` of the evolving Nincada and never changes the personality, so Ninjask and Shedinja share it. `mon_key` is the personality, plus bit 32 when the species is an `EVO_LEVEL_SHEDINJA` target in the extracted species data (no hard-coded species). It is worked out at fold time from fields the events already have, so old logs fold unchanged and a normal evolution keeps its id. The ledger, the engine's dead/owned checks, the lookups, the cast and `check-log` use it. Shedinja's arrival is logged through the gift path (D-007: it counts as a standard encounter).
  - **Faint and ko snapshots carry `species_id`** next to the species name, so a faint keys by `mon_key` too and each of the two gets its own `death.cause_event`. My review sent the first version back: it keyed faints by a numeric species that real events did not carry.
  - **A battle closed late by a call that began out of battle** is judged from the party at the start of that call. A Pokémon gained during the call is a gift, and is logged as one.
  - **Events with unread badges get `segment: null` plus `unknown: ["segment"]`** from `EventLog.append` itself (recovery and cheat events used to say 0).
  - **Lean, behaviour unchanged:** one prompt list; one page de-dupe (the hit tracker's copy is gone); one bag-quantity helper; one `items.json` and one `species.json` loader in exec; one `flat`; one accent-folding `slug` in `pipeline.rom.extract.story` (no tracked id or file name changes on Seaglass); `preview.calc_stats` is an adapter over `storage.calc_stats`, which gives a foe Shedinja HP 1; the evolution-method table is loaded once; doctor's catch needs come from `catch.BAG_SYMBOLS`. `set_purpose` and `RunLedger.unnamed` are deleted.
- **Why:** third audit findings 6, 15 and 20, and two follow-ups the fixes turned up (check-log's cast, doctor's stale symbol).
- **Cost if wrong / revisit when:** nothing was run live. Battle and exec code still find a party slot by the first matching personality; with Ninjask and Shedinja both in the party, `items._held`, `_mon_by` and `switch.py` could look at the wrong one. Cast moments from events with no species id (ko attacker, level-up in battle, move learned) go to the personality's first member. A Shedinja faint logged before this change replays under the plain personality.
- **Refs:** pipeline/nuzlocke/ledger.py, engine.py, families.py, lookups.py; pipeline/run/cast.py, check_log.py, recorder.py, events.py, context.py; pipeline/battle/actor.py, hits.py, screen.py, state.py, preview.py, catch.py; pipeline/exec/mart.py, travel.py, grind.py, pc.py, menus.py; pipeline/rom/extract/story.py, onboard.py, sprites/, doctor.py, evo_methods.py, tables.py

### D-137 · 2026-11-18 · Re-audit after the third audit: 23 more fixes
- **By:** claude (the user asked: re-audit until nothing more needs fixing; one agent per finding, I review)
- **Scope:** general, with pokeemerald-expansion facts
- **Decision:** the re-audit found no breakage from D-134..D-136 in three of four areas, and 22 things to fix plus one follow-up. All are fixed.
  - **Battle outcome needs evidence.** A wild battle (or one of unread kind) is `won` only on the KO text or the stale foe at 0 HP; otherwise `unknown`. "Wild X fled from battle!" (Teleport) is `foe_fled`; the player's "fled from" / "fled using" (Teleport, Smoke Ball, Run Away) is `ran`. Roar, Whirlwind, Dragon Tail and Circle Throw end a wild battle with no text (`BattleScript_RoarSuccessEndBattle`), so they come out `unknown`. Trainer battles are unchanged. An Egg never blocks `lost`.
  - **A catch is only "Gotcha! X was caught!"** (`ball_caught`, used by the actor and the recorder). "X was caught in a Sticky Web!" matched the old test.
  - **Evolution:** a learn-move question inside the scene names the evolving Pokémon from `_evo["personality"]`. An `allow` decision carries into the `learn_move` call that answers it, so the scene finishes with no second "evolution" stop; a cancel never carries.
  - **A voluntary switch opens its turn only when committed** (or on `switch_unconfirmed`, where A was pressed). A trapped or desynced switch counts no turn.
  - **Shedinja:** its arrival is logged when the evolution ends in the same call as `battle_end` (the gift path runs for `shed` species only in that case). The cast keys a faint by `target.species_id` and a KO by `attacker.species_id`. The recorder's `party_change` keys by `mon_key`.
  - **Late judging:** at a `battle_end`, `_judge_late` runs only when the game is no longer in a battle; otherwise the live kind and foe are the next battle's. A gift tests its area through `_slot_used`, so a used `<area>:unknown` blocks it.
  - **Events carry the guarded badge count as `segment`.** A `badge` event carries its own badge number; events before it in that call carry the old count.
  - **PC deposit follows the game's rule** (`IsRemovingLastPartyMon`): another living, non-egg member must remain, whatever the stored one's HP. So `bury` is refused when every other member is dead or an Egg. The box chooser is proven open (its index follows an arrow) before A.
  - **Discovery:** the mart step presses its second A only when the first did not already open the YES/NO price prompt (one held item on SELL, an important item on BUY skip the quantity window). A non-numeric Trainer ID answer counts as blank.
  - **A badge flag past the bytes read makes `badges` unknown**, and the flags step records a size that covers the badge flags.
  - **`nuz check-log [rom_id] run_id`:** a run id shared by several ROMs is refused without the ROM id.
  - **`nuz dev`:** a cheat that fails after a write is still logged, with `verified: false` and `maybe_written: true`.
  - **`nuz extract --only trainers` also runs `scripts`**, so trainers.json keeps its maps.
  - **One status decoder:** `status_name` uses the battle decoder; frostbite shows as "frostbite".
  - **The launcher terminates the mGBA it started** when its bridge never answers.
  - **Lean:** one `DELTA`/`OPP` table, `_regions` loses two unused parameters, `HitTracker._pre` is gone. A test now fails when `bag_to_item`'s row check is removed.
- **Why:** each had a concrete wrong result; the two serious ones were a discovery step that could sell or buy an item and a Shedinja that never reached the ledger.
- **Cost if wrong / revisit when:** nothing was run live. A wild KO whose text is missed and whose stale foe HP cannot be read now ends `unknown`, and `grind` stops on it. Seaglass's catch text is assumed to start with "Gotcha!" as in expansion 1.9.3; if it differs, a catch ends `unknown` (no false catch). A mon holding Mail is refused by the game at STORE; the tool then fails safely with `not_discovered`, not the exact reason.
- **Refs:** pipeline/battle/actor.py, learn.py, switch.py, hits.py; pipeline/nuzlocke/engine.py, ledger.py, lookups.py; pipeline/run/recorder.py, cast.py; pipeline/exec/pc.py, navigator.py; pipeline/rom/discover/mart.py, m1.py, flags.py; pipeline/rom/extract/__init__.py; pipeline/state/reader.py; pipeline/cli.py; pipeline/launch/launch.py

### D-138 · 2026-11-19 · Second re-audit pass: 8 more fixes
- **By:** claude (the user asked: re-audit until nothing more needs fixing; one agent per finding, I review)
- **Scope:** general, with pokeemerald-expansion facts
- **Decision:** the second pass found one regression from D-137 and seven older problems. All are fixed.
  - **`_outcome` (supersedes the "stale foe at 0 HP" rule of D-137).** The game clears `gBattleMons` (`HandleEndTurn_FinishBattle`) before the overworld returns, so that read never worked. Now: a wild KO is a page "Wild <name> fainted!" (matched per page, so "Mr. Mime" works). The actor remembers that a battle screen of this battle read the trainer bit; a trainer battle so known, ending in the overworld with no loss text and a readable, living party, is `won`. Unknown kind or wild with no KO page: `unknown`. "Foe X fainted!" and "X fainted!" are not a win.
  - **The MCP `learn_move` tool goes to the battle actor when its evolution scene is on screen** (`BattleActor.in_evolution_scene()`), not only in battle mode; that scene reads as mode "unknown". Without this the scene's learn-move question could not be answered.
  - **`grind`:** a RUN that does not end the battle returns `interrupted/run_failed` and grind presses nothing more. A party member at 0 HP stops it before walking (`fainted_member`); an unreadable slot stops it too (`party_unreadable`). The in-battle lead is the active battler (`gBattleMons[0]`'s personality), not party slot 1.
  - **`Mon.nature` is the effective nature, and shininess honours the modifier** (expansion layout: byte 0x12 bits 3–7 `hiddenNatureModifier`, u16 0x1E bit 14 `shinyModifier`). The player's battle nature comes from the party mon; catch and gift events carry `nature`. Seaglass sells Mints at the first shop.
  - **A boxed Pokémon keeps its damage and status** (expansion layout: `hpLost` in u16 0x1E bits 0–13, `compressedStatus` in byte 0x1B bits 4–7; checked against live Torchic bytes). `pc` shows HP and status. A boxed Pokémon at 0 HP counts as dead for withdraw, unbench and move, like one in the party.
  - **The agent is told about the new refusals** in the tool docstrings, and the guide has one line for `double_battle_unsupported`: nothing was pressed, never `press_buttons`, call `ask_user`.
  - **README and CLI help match the code.** The `discover --only` help is built from the step tuples. An unmapped battle outcome ends the encounter as `unknown`, not `ran`.
  - My review caught one slip: the nature fix put a comment in front of the cast member's `gender` and `shiny` fields, dropping them. Restored, with a test.
- **Why:** each had a concrete wrong result; the serious ones were an unanswerable learn-move question after an evolution and `grind` reporting "ran" with the battle still open.
- **Cost if wrong / revisit when:** nothing was run live. A trainer battle whose trainer bit was never read in any call ends `unknown` (then the cap after the last badge is unknown: fail closed). cast.json shows the nature at catch time, not after a later Mint. Seaglass's `OW_PC_HEAL` setting is not known; reading `hpLost` is right either way.
- **Refs:** pipeline/battle/actor.py; pipeline/mcp_server.py, guide.py; pipeline/exec/grind.py; pipeline/state/pokemon.py, storage.py; pipeline/nuzlocke/engine.py, lookups.py; pipeline/run/cast.py, recorder.py; pipeline/cli.py; README.md

### D-139 · 2026-11-19 · Third re-audit pass: catch odds follow the game, field evolution learn is answerable, 20 fixes
- **By:** claude (user asked: one agent per finding, I review, re-audit until clean)
- **Scope:** general; rom:seaglass-3.0-b9f4d332 (expansion 1.9.3 facts)
- **Decision:** the third re-audit pass found 17 findings plus 3 follow-ups; each was fixed by its own Opus agent and reviewed by me. The choices made:
  - **Catch odds use the game's own formula** (expansion 1.9.3 `Cmd_handleballthrow`: integer odds, about odds/255, four shake checks, no low-level bonus), with ball multipliers per that source. This supersedes D-111's "Gen 5+ formula" and its low-level bonus. Critical capture is not modelled.
  - **The catch preview fills in what it can read and says what it cannot.** Fishing/surfing come from the open encounter's method (species must match the foe); `static`/`unknown`/no encounter is "unknown". The Repeat Ball follows the game: the Pokédex caught flag of this exact species, so it counts only when the run's ledger holds this species; a caught family member alone gives a note. Fast, Moon, Love and Dream Balls read the battle and the tables. Dusk (no clock or map type), Heavy (weight) and Beast Ball always carry `note: "bonus not counted: ..."`. An unknown turn keeps the "first turn" assumption. The ledger reaches the actor through a `run_ledger` hook the MCP server sets.
  - **A field evolution's learn-move question is answered by `learn_move`.** `use_item` never presses A on it; it hands the scene to the battle actor (`adopt_field_evolution`, always a fresh `_evo`), and returns `interrupted/evolution_learn_move` with the packet. `learn_move` answers inside the scene, then the items code closes the menus (`done/replaced|skipped`, or `failed/not_closed` keeping the events). No `battle_end` is written for a field scene. If the scene cannot be adopted: `interrupted/evolution_learn_refused`, call `ask_user`. The `evolution` and `item_event` events stay on use_item's result only. Reaching the overworld through a menu tool clears a stale battle `_evo`.
  - **Variable-power moves never reach the calc at placeholder power 1.** Return/Frustration use friendship (ours from the party mon matched by personality; unreadable gives `damage: "unknown"`; a foe's is assumed max, 102, with a note). Hidden Power's type comes from the IVs. Other unmodelled placeholder-power moves show `damage: "unknown"` with a note.
  - **Crit chance** uses the ROM move's crit stage and always-crit flag. **Download, Wind Rider, Embody Aspect** are not re-applied on top of RAM stat stages.
  - **Mart** waits for the quantity window or the price question before any Up or A and reads the quantity back (`quantity_unavailable` otherwise). **Fishing** answers every bite of a Good/Super Rod. **Field learn_move** turns the question's two remaining pages before YES/NO.
  - **Rules:** `pc_withdraw` honours the level cap like `unbench` (unknown level or unread cap refuses). A catch the rules forbade or never judged logs an `illegal_catch` rule_note (verdict or `unjudged`).
  - **Grind:** a run whose outcome was not read is `outcome_unknown`, not "still open". A switch to party slot 0 that is off the field is legal (on-field is decided by personality).
  - **Nicknames** of 11–12 characters are read and typed on the expansion layout. **Doctor** lists the real needs of fish, learn_move, surf and switch. **ask** keys the wiki line by `<run_id>/<event id>`. Docstrings match what the tools return.
- **Why:** each had a concrete wrong result checked against the code, and the game claims against the 1.9.3 source.
- **Cost if wrong / revisit when:** nothing was run live. Seaglass config values (ball modifiers' generation, text speed, fishing minigame) are assumed to be 1.9.3 defaults. After a field evolution the scene is assumed to return to the party menu or bag. A stale `_evo` can still capture a field scene reached only with `press_buttons` after a battle that also ended under `press_buttons`. If the MCP server restarts mid-battle, catch rows show notes until the next play tool. An unjudged illegal catch leaves the Pokémon out of the ledger and cast.
- **Refs:** 3926932..HEAD on `audit3-fixes`; pipeline/battle/catching.py, preview.py, actor.py; pipeline/exec/items.py, mart.py, fishing.py, grind.py; pipeline/state/pokemon.py; pipeline/nuzlocke/engine.py, lookups.py; pipeline/mcp_server.py; pipeline/rom/doctor.py; pipeline/calc/calc.mjs

### D-140 · 2026-11-19 · Fourth re-audit pass: a learn that runs into an evolution, a stopped evolution, 4 fixes
- **By:** claude (same standing instruction as D-139)
- **Scope:** general; rom:seaglass-3.0-b9f4d332 (expansion 1.9.3 facts)
- **Decision:** pass 4 found 4 things (battle and calc came back clean); each got its own agent and my review.
  - **A level-up learn that goes on into an evolution is played and logged.** After a Rare Candy's learn-move question is answered, the game can start the evolution (`Task_TryLearningNextMove` → `PartyMenuTryEvolution`). Field `learn_move` now closes through the same scene handling as `use_item` (`_scenes_handed`): it lets the evolution through (learn_move has no `allow_evolution` input; this matches use_item's default), adds an `evolution` event from a species diff by personality, and hands an evolution's own learn question to the battle actor (`interrupted/evolution_learn_move`, or `evolution_learn_refused`). A learn word in gStringVar4 no longer counts in the unlocked overworld, where that buffer is stale.
  - **`allow_evolution=False` is reported as the game decided it.** A Rare Candy's evolution can be stopped: B at "is evolving", then A on "stopped evolving", result `done/used` with `item_used` and `level_up`, and the "cancelled" note only once that page was seen. A stone's evolution cannot be stopped (the game starts it with canStopEvo FALSE): it evolves, and the result says so with an `evolution` event and a "could not be stopped" note.
  - **`Executor.learn_move` deleted** (dead since D-139). **README** matches the catch preview rows and the new use_item / learn_move outcomes.
- **Why:** both item bugs lost events from the run's record (an evolution; a candy's level-up) in normal Rare Candy use.
- **Cost if wrong / revisit when:** not run live. The cancel needs B held when the game samples it (`heldKeys`); whether a 40-frame tap is enough is unchecked on the real game. The loop may press A twice on the "stopped evolving" page during the fade, as it already can on the congratulations page.
- **Refs:** 234b0f7-pick..HEAD on `audit3-fixes`; pipeline/exec/items.py, executor.py; pipeline/mcp_server.py; README.md; tests/test_use_item.py

### D-141 · 2026-11-19 · Fifth and last re-audit pass: 6 fixes; the audit loop ends here
- **By:** user ("This will be the last pass"); fixes by claude, one agent per finding, reviewed
- **Scope:** general; rom:seaglass-3.0-b9f4d332 (expansion 1.9.3 facts)
- **Decision:** pass 5 covered the whole repo (the two changed areas plus everything earlier passes only skimmed) and found 6 things, all fixed. No further audit pass is run; what is left is found by a live test run.
  - **Discovery never answers a battle question.** After RUN in `discover --only battle_ram`, `_finish_battle` presses A only on a plain battle text page. A question (shared `screen.is_prompt`, e.g. "Use next POKéMON?"), a battle menu coming back (failed escape; RUN is not pressed again), or an unresolved controller or text all stop with nothing pressed and "finish the battle by hand" in the step's pending note.
  - **`nuz recover` only loads into the run being played.** `cmd_recover` refuses (exit 2, nothing loaded, no event) unless `.nuz/session.json` names the same rom and run. The check is in the CLI, not `saves.recover`, because `launch.start --recover` writes the session before it recovers.
  - **Party diffs in the item code are keyed by slot plus personality** (`ItemsMixin._at`), never by personality alone: a Ninjask and its Shedinja share one (D-136). This removes a false `evolution` event on every field learn with that pair in the party, a wrong learner in `learned()`, and a wrong read-back in `use_item` on the Shedinja. It rests on party order not changing during a use, a learn or an evolution.
  - **A field replace reads the new move after the game wrote it.** The game writes the move only after the "1, 2, and… Poof!" pages on the party menu are pressed, so the move diff is read after the menus close. A replace that shows no changed move is `failed/not_verified`, not done.
  - **Field `learn_move` follows the `allow_evolution` of the `use_item` that raised its question** (kept across a further level-up question, reset by any other menu goal; a TM learn uses True). This supersedes D-140's "learn_move lets the evolution through". Its result now carries `notes`.
  - **Events survive a failed close.** When closing the menus raises (menus stuck, bridge error) after the item was used, `use_item` and field `learn_move` return `failed/not_closed` or `failed/bridge_error` with their `item_used` / `level_up` / `move_learned` / `evolution` events, and press nothing more (a B could cancel an evolution). If the state cannot be read, the old error handling applies and no event is invented.
  - README: `battle_turn` switch takes slots 0–5.
- **Why:** findings 3 and 4 were regressions of the pass-4 fix; all six had a concrete wrong result. Five passes found 23, 8, about 20, 4 and 6 issues; the newest ones are all in paths the tests' fake game did not model, which more reading will not settle.
- **Cost if wrong / revisit when:** nothing in D-134..D-141 was run in the live game; do that on a test run (story `pipeline-tests`) before the real run: Rare Candy with a learn and an evolution, a stone, `allow_evolution=False`, a TM on four moves, a shop purchase, a Good Rod, a catch with the new odds. `BattleActor._mon_by_pers` still returns the first personality match (safe today: the Pokémon that evolves is never one of a Ninjask/Shedinja pair). A bridge failure in the last state read of a failed close still escapes as a plain error.
- **Refs:** eb9dad4..HEAD on `audit3-fixes`; pipeline/rom/discover/battle.py; pipeline/battle/screen.py; pipeline/cli.py; pipeline/exec/items.py; pipeline/mcp_server.py; README.md

### D-142 · 2026-11-19 · The naming keyboard is found by walking the game's heap, not by a recorded pointer
- **By:** claude (found in the first live check after D-141; fix by one agent, reviewed and checked against live memory)
- **Scope:** general; rom:seaglass-3.0-b9f4d332
- **Decision:** `nickname` no longer reads `layouts.NamingScreen.aliases`. On each call it walks the game's malloc block list in EWRAM and takes the one allocated block whose data holds a valid ROM naming-screen template pointer at `template_off`; none or more than one is `not_discovered` with nothing pressed. Profile offsets are measured from the block's data start, and the old profile shape is not supported. Discovery picks the struct among such blocks, keeps `sNamingScreen` as evidence only, and keeps an earlier complete `pages` map when every typed page agrees with it. The doctor no longer needs `symbol:sNamingScreen`. Seaglass was re-discovered: struct at the block data start, name buffer +0x1800, page byte +0x1E22, template +0x1E28 (the 1.9.3 field order).
- **Why:** after a fresh emulator boot `nickname` failed with the keyboard open. The recorded alias (0x02033718) lies inside the heap (the heap runs 0x0201D810–0x02039810 on Seaglass) and held a stale copy that pointed 0x1000 into the struct, so the old offsets were short by 0x1000; it worked only within the emulator session that discovered it. Nicknames are required, so the real run would have stopped at its first catch.
- **Cost if wrong / revisit when:** `heap_headers` accepts a block header only when its flag word is 0 or 1; the heap's first block on Seaglass has flag 0x1D and is skipped (harmless for the keyboard). Each nickname reads all of EWRAM once. The MCP server caches the ROM profile, so it must be restarted after a discovery step. Other discovered addresses may have the same weakness (an alias inside the heap): check each tool once after a fresh boot. See docs/live-run-notes.md.
- **Refs:** pipeline/exec/naming.py; pipeline/rom/discover/naming_screen.py; pipeline/rom/doctor.py; roms/seaglass-3.0-b9f4d332/profile.json; docs/live-run-notes.md

### D-143 · 2026-11-19 · First real run (tides-01, Sonnet player): user rulings and 15 fixes before attempt 2
- **By:** user (two rulings, "fix also other things, then restart"); fixes by claude, one agent per finding, reviewed
- **Scope:** general; rom:seaglass-3.0-b9f4d332
- **Decision:**
  - **User ruling: the first encounter counts only after the first Poké Balls are received.** New rule `encounters.count_from: first_balls` (default; `start` keeps the old behaviour). Before balls a wild encounter is logged with verdict `not_counted`, the area stays unused and the dupes clause does not apply. The fact is a `balls_received` event, written the first time the Balls pocket reads non-empty while an encounter is judged (a `catch` also proves it); once set it holds even with zero balls later. If the bag cannot be read the encounter counts, with `unknown: ["balls"]`. Gifts before the first balls follow the same rule.
  - **User ruling: `travel_to` avoids grass as best effort.** When the only way is through grass a wild battle is fine and the player decides to fight or run. Not a bug.
  - **The starter is a gift.** Any party Pokémon the ledger does not own (no catch or gift on record) is recorded as a `gift` the first time the engine sees it, also in the call where a battle starts. The first Pokémon a run owns is `why: starter` and never uses an area.
  - **A walk-started wild battle has a method:** `land`, or `water` when the surf bit reads set, `unknown` when it cannot be read (walk_to, travel_to, heal_at_center, buy, sell, PC tools; grind is `land`). `press_buttons` stays `unknown`.
  - **The one encounter is announced.** `find_encounter` on an unused area stops once with `interrupted/encounter_at_risk` (nothing pressed) when the bag has no balls, the lead is below half HP or only one Pokémon is alive; `confirm=True` goes ahead. A counting battle's rules block says this is the area's only chance; ending it any way but a catch says the area is spent. No new refusals.
  - **A move is never pressed twice.** In tides-01 (e000418) one `battle_turn` played two turns: after the turn's text an A reopened the move menu and the "dropped press" retry pressed the move again. A retry now needs proof the first press did nothing: no battle text paged since the press. That case ends `menu_desync` instead.
  - **The player can see the screen.** New `look` tool returns the screen image and records nothing; `screenshot` keeps its event and also returns the image. The start menu reads as `mode: menu` in `get_state`.
  - **`get_state(detail=True)` works** (it carried raw `flags` bytes that could not be serialised; every tool result is now checked through the server's single exit in a test).
  - **Dialogue text is current only while the message box shows glyphs** (window 0 holds a pixel of colour 2 or more); a closed box gives `text: ""`. `advance_dialog` runs on while the text keeps changing (stops after 20 presses with no new text, hard cap 200).
  - **Smaller:** `find_encounter` checks reachability before walking (`no_reachable_encounter_tiles`, naming the gate, e.g. Littleroot's grass behind a Cut tree); `travel_to` says when a map has no exit in the world graph (the moving truck). The Hoenn starter choice is extracted (Route 101, from `sStarterMon`); object gifts carry their hide flag. `use_item` quotes the game's own refusal (read from the text printer); Seaglass itself refuses a Rare Candy at its level cap, so `allow_over_cap` only lifts the pipeline's refusal. The naming keyboard is a known screen (`interrupted/naming_keyboard`: call `nickname`), and `nickname` tells a player, box or Pokémon keyboard apart by the template. `press_buttons` accepts key names in any case and refuses unknown ones before sending. `nuz dev` says "unknown ROM id". The MCP server reloads `profile.json` when it changes (not mid-battle). A bag item use is no longer logged as a move hit. A `new_game` guide topic covers the scenes with no goal tool (title, intro, wall clock, starter bag).
- **Why:** in its first stretch the Sonnet player lost Routes 101, 102 and 103 with nothing caught: two to the rule gaps above, one to its own choice to take the encounter hurt and then run. The rest are things that misled it or cost turns. Notes: docs/live-run-notes.md.
- **Cost if wrong / revisit when:** none of the 15 fixes has run live yet. The stale-text rule assumes window 0 is Seaglass's message window, 12-byte window entries and glyph colours 2 and 3 on fill 1: if wrong, dialogue text reads empty, so it is the first thing to check after the restart. The surf bit is still an unconfirmed prior on Seaglass. If the player gets balls and tosses all of them before the next wild battle, that battle is wrongly `not_counted`. Why the move menu reopened after the turn text is not found (needs live reads). The truck's dynamic-warp exit is still not an edge in the world graph. tides-01 is abandoned; attempt 2 of story `tides` starts from a new game.
- **Refs:** branch `live-fixes` 00bf81b-pick..HEAD; pipeline/nuzlocke/engine.py, ledger.py, rules.py; pipeline/battle/actor.py, hits.py; pipeline/exec/items.py, dialogue.py, field.py, travel.py, naming.py; pipeline/state/reader.py; pipeline/emu/client.py; pipeline/rom/extract/scan.py; pipeline/mcp_server.py, guide.py, cli.py; docs/live-run-notes.md

### D-144 · 2026-11-19 · The playing agent's rules briefing comes from the pipeline by default
- **By:** user ("this is standard across all nuzlocke games so better to include in the pipeline to give this instruction as default when starting the playing agent")
- **Scope:** general
- **Decision:** the MCP server's instructions and `help("rules")` carry a briefing "How this Nuzlocke run works and how to play it", generated by `guide.rules_briefing` from the active run's rules.yaml merged over the template: one plain line per rule that is on, worded from its value (permadeath and the graveyard, white-out, when encounters start counting, the one chance per area and how to take it, dupes, shiny, gifts, nicknames and theme, level cap, banned items, repels, battle style, cheats, and that a tool refusal is a rule). An operator's prompt for a player then needs only the goal. Rule-like habits were moved out of the habits list into it. The instructions string is built once at server start, so `help("rules")` (computed per call) is the copy that is always current, and the instructions say to call it first.
- **Why:** in the first real run the player lost three areas for not knowing how encounters count, and the controller then hand-wrote the rule into the next player's prompt. Standard rules should not depend on who writes the prompt.
- **Cost if wrong / revisit when:** if the session changes without a server restart the copy in the instructions is stale (the header says so). `hidden_info` and `shedinja` have no line. Other `level_cap.source` values print raw.
- **Refs:** pipeline/guide.py; pipeline/mcp_server.py (`help`); README.md; tests/test_guide.py

### D-145 · 2026-11-19 · Battle tools return to the Fight/Bag menu themselves; six fixes from tides-03 stretch 1
- **By:** user (the generic rule: "the turn always need to start at the Fight Bag menu ... click back (B) until that fight bag menu then start the turn as usual"); bounded and implemented by claude, one agent per finding
- **Scope:** general; rom:seaglass-3.0-b9f4d332
- **Decision:**
  - **One shared step, `_to_action_menu`, runs at the start of `battle_turn` and `catch`.** On a RECOGNISED sub-menu it presses B, reads the screen after each press, and then does the action as usual: the move menu (1 B) and the battle bag (up to 2: its item menu, then the bag). B is never pressed anywhere else: a yes/no prompt, an evolution scene, a text page, an unknown screen and the party menu keep their old handling, because there B is an answer, not "back". The party menu gets no B: the voluntary one and the forced one (after a faint) read the same today. If B does not lead to the action menu the call fails `menu_desync`, nothing more pressed. This supersedes D-143's "that case ends menu_desync" and the per-tool copies; `{move: n}` at an open move menu now backs out and goes FIGHT → move like any other turn.
  - **The stray A is stopped at its source.** After a turn the game prints "What will X do?" a few frames before the action menu takes input; the tool read that as a text page and pressed A, which landed on FIGHT and opened the move menu (tides-01 e000418, tides-03 e000209). A "What will" page is never paged. A failed battle result now keeps the turn's hits and HP.
  - **A town or route name in `travel_to` means its outdoor map** (the maps on a map connection); a place with none (a cave) keeps all its maps; centers and marts are unchanged. `walk_to` says why a tile is unreachable (a wall, water, off the map) and says so when its path crosses tall grass.
  - **The lone-Pokémon warning needs a spare.** `encounter_at_risk` lists "only one Pokémon alive" only when the run owns another living Pokémon outside the party (ledger, then the PC); an unread PC means no warning.
  - **A catch carries its nickname, in either event order.** New `catch` events take the name from the same call's `nickname` event; the cast and the rebuilt ledger also keep a name whose `nickname` event came first (tides-03: Knot). `late` on a recorder-closed `battle_end` now means the battle ended before this call, so a catch closed by the nickname keyboard is not late.
- **Why:** in tides-03 the player had to press A by hand inside the rival fight to get out of a stuck move menu, which the rules forbid; the rest cost it turns or left the log wrong for the comic writer.
- **Cost if wrong / revisit when:** not run live. Telling a voluntary party menu from a forced one needs the party menu's action byte, undiscovered. The battle-bag test relies on gBattleMons being cleared outside battle (true on the expansion). Wait after a B is up to 300 frames, from source.
- **Refs:** pipeline/battle/actor.py, catch.py; pipeline/exec/travel.py, executor.py; pipeline/nuzlocke/engine.py, ledger.py; pipeline/run/recorder.py, cast.py; pipeline/guide.py; docs/live-run-notes.md items 33–38

### D-146 · 2026-11-19 · Run tides-03 lost to a white-out: items in battle, trainer sight lines, a safe heal walk
- **By:** claude (the user said to keep playing and keep notes; fixes one agent per finding, reviewed)
- **Scope:** general; rom:seaglass-3.0-b9f4d332
- **Decision:** tides-03 (attempt 3 of `tides`, Sonnet player) ended at e000505: a hurt party walked for a heal on Route 102, was challenged by two trainers in a row and lost all four Pokémon. Four fixes:
  - **Items can be used in battle:** `battle_turn({"item": name, "target": 0-5})`. Party-menu items (potions, cures) need `target` (party slot as for `switch`, found in the menu by personality, cursor read back, A only on the verified slot); bag-menu items (X items) take none; Ether-type items and balls are refused (`not_usable`; balls point to `catch`). A game refusal is `failed/no_effect` with its text, the turn not spent. The rules engine refuses when `battle.items_allowed` is false, the item is banned or the target is dead. An `item_used` event is recorded once. `use_item` now says "Field only" first.
  - **Movement knows where unbeaten trainers look.** Sight tiles come from the ROM object templates (trainer type, range, movement type; a turning trainer counts as seeing all four ways) with the live position; beaten is flag 0x500 + trainer id, unreadable counts as unbeaten. The planner charges 1000 per seen tile, so it goes around when it can. When it cannot, `walk_to` / `travel_to` / `heal_at_center` stop one tile short with `interrupted/trainer_ahead`, naming the trainer and its team; `fight_trainers=True` walks on. `buy`, `sell` and the PC tools stop the same way and say to walk there first.
  - **`heal_at_center` picks the Center with the safest, then shortest walk** (it used graph edge counts, so from Route 102 a tie sent the player west past the trainers instead of 30 steps east to Oldale). It refuses at once, with nothing pressed, when every way crosses a trainer's sight; a result that is not a heal says `healed: false` with only the current HP; and when the party is hurt and the bag holds potions or cures, the hint says which and that `use_item` works where you stand.
  - **The record of a wipe is complete.** Every faint of ours in a call is a death whatever HP reads afterwards (the game revives the party after a white-out); under `whiteout: run_ends` a lost battle kills the whole party. `get_state` and `team` say `run_over`. `check-log` accepts a dead cast member the game still shows in the party. After trainer dialogue `advance_dialog` waits up to 600 frames for the battle before calling it an unknown scene.
- **Why:** two pipeline gaps (no item use in battle; movement blind to trainers) and two of the player's own choices (walking for a heal at 3/27 HP with four Potions in the bag, twice; switching weak Pokémon into a faster foe). Notes items 40–49.
- **Cost if wrong / revisit when:** none of this has run live, and neither have D-144 and D-145: the MCP server could not be reconnected while the user was remote. First live checks, in order: `battle_turn` at a battle start (no `menu_desync`), a Potion in battle (Items pocket index in the battle bag, the party cursor ring, the frame waits), `walk_to` past a trainer (`trainer_ahead` one tile short), `heal_at_center`'s Center choice. Sight ignores other objects and elevation (can only over-warn). Step counts on maps ahead are estimates. Whether Sonnet stays the player is the user's call.
- **Refs:** pipeline/battle/use_item.py, actor.py, catch.py; pipeline/exec/navigator.py, executor.py, travel.py, field.py, mart.py, pc.py, dialogue.py; pipeline/world/mapdata.py; pipeline/nuzlocke/engine.py, ledger.py, rules.py, lookups.py; pipeline/run/recorder.py, check_log.py; docs/live-run-notes.md

### D-147 · 2026-11-20 · Run tides-04 stretch 1 (Opus player): switch-in preview, a stop before an unused area's grass, four smaller fixes
- **By:** claude (the user chose Opus as the player for attempt 4; fixes one agent per finding, reviewed)
- **Scope:** general; rom:seaglass-3.0-b9f4d332
- **Decision:** tides-04 (attempt 4 of `tides`) is played by an Opus subagent. Stretch 1 went from the truck to Route 102 with one death (Spindrift, a Lv 2 Wingull switched into Bellsprout's Vine Whip: the player took Water/Flying to resist Grass at 1/4; it is 1x, and the tool's `effectiveness: normal` was right). Six fixes:
  - **The preview covers the bench.** `switch_ins`: per living bench Pokémon the foe's moves against it as it comes in (stat stages zero, the `theirs` rows from the same calc call), who moves first the turn after, and a `warning` when one hit, or a crit, can KO it at its current HP. The bench is now found by personality, not "every slot but 0". HP is before entry hazards (shortcut noted in code).
  - **The walking tools stop before an unused area's tall grass when the encounter is at risk.** `walk_to`, `travel_to` and `heal_at_center` ask the engine's own `find_encounter` check; at risk they stop on the tile before the grass with `interrupted/encounter_at_risk` and go on with `confirm=True`; when nothing is at risk `grass.note` says a wild battle there will count. Used areas, runs before the first balls and internal walks (Mart, PC tools) are unchanged. This narrows the user's ruling of D-143 ("grass on the way is fine, best effort") only for the counted, unused, at-risk case.
  - **A wild battle met on a walk is reported as a battle.** `walk_to` waited 60 frames for a locked screen and called the battle intro `script_lock`; only `find_encounter` waited longer. The wait (120 more frames, nothing pressed) now sits in `walk_to`, so `travel_to` and `heal_at_center` get it too. A real script lock is reported after 180 frames.
  - **The preview's catch block shows the engine's refusal** (`{"refused": ...}`) instead of ball odds when `catch` would be refused. With no verdict logged yet the odds stay, since `catch` judges the encounter itself then.
  - **`boss_info` on a rival leaves out the fights for another starter** once the run has a starter (`RunLedger.starter` from the `why: starter` gift; the extractor's existing `variant` tag), with `variants_left_out`; untagged fights come back as `variant: unknown`.
  - **The server-start instructions name no run id**; the briefing there is labelled "the rules as of server start".
- **Why:** notes items 50–58. The death was the player's type mistake, but the calc had the number that would have stopped it and showed nothing for the bench. The heal walk from Littleroot spent Route 101's encounter with the lead at 10/26 and no warning.
- **Cost if wrong / revisit when:** none of the six has run live (the server needs a reconnect). A heal walk by a hurt party now stops at unused grass, which costs one more call (`confirm=True`, or a Potion first). Rival tags past Route 103 rest on the vanilla starter-line rule, confirmed live only for Mudkip and Torchic players at Route 103; the player's gender is not used, so both rivals' fights are listed. Still open: `step_budget` as a reason mid-dialogue (57), DexNav hidden slots (58), preview wording (48). Still never seen live: an item in battle, a walk past a trainer's sight, an evolution.
- **Refs:** pipeline/battle/preview.py, actor.py; pipeline/exec/executor.py, travel.py, field.py; pipeline/nuzlocke/engine.py, ledger.py, lookups.py; pipeline/guide.py; pipeline/mcp_server.py; docs/live-run-notes.md

### D-148 · 2026-11-20 · Grinding follows a fixed order of methods; the Exp. Share can be read and toggled
- **By:** user (the order); claude (the details the ruling left open, listed below)
- **Scope:** general; rom:seaglass-3.0-b9f4d332
- **Decision:** `grind` trains in this order, the user's ruling: (1) Exp. Candies, when the ROM has them and the bag holds any (cheaper, no death risk); (2) Rare Candies in the bag (no death risk); (3) Exp. Share on with the strongest Pokémon in front (the weak ones level without taking a hit; the lead reaches the cap first, and the method then stops); (4) Exp. Share off with the target in slot 1 (the most precise, the only way once the lead is at the cap, the riskiest: only when the preview says the wild Pokémon cannot knock the target out in one hit; when it can, lead the target and switch to a strong member on the first turn). The order is in the default playing guide.
  - Details decided by claude: candies are counted before use so nobody passes the cap, and stop at the target level; the largest candy that does not overshoot goes first; "strongest" is highest level, then current HP; with no `slots`, every living member under the target is trained, lowest first, and the grind ends when the lowest reaches it; the one-hit check runs on every turn the target is on the field and an unreadable preview counts as a possible KO; with no safe switch-in it runs and stops (`target_can_be_one_shot`); party order and the Exp. Share are put back as found; candy methods work anywhere, battles only on a used area (new engine check `grind_battles`).
  - Exp. Share: Seaglass has the party-wide key item, toggled by using it from the bag; its state is flag 0x20 (found by decoding the item's field-use function at 0x08152D4D: FlagGet then FlagToggle on 0x20), stored as `mechanics.exp_share` in the profile. New tools `exp_share()` (read-only) and `set_exp_share(on)` (bag path, flag read back; the game's on/off text decides only when the flag cannot be read). A held-item Exp. Share is `not_toggleable`; a ROM with none skips method 3.
- **Why:** the user's ruling of 2026-11-20. Both deaths of tides-03 and tides-04 were low-level bench members sent into a fight; the order puts the methods with no exposure first.
- **Cost if wrong / revisit when:** none of it has run live. Exp per candy comes from the expansion 1.9.3 source table, not from Seaglass's own data. To check live: the flag matches what the game shows once the item is held; the bag path and its message; that with the flag set non-participants gain exp; that a turn-one switch keeps the party order restorable.
- **Refs:** pipeline/exec/grind.py, items.py; pipeline/rom/extract/items.py; pipeline/nuzlocke/engine.py; pipeline/guide.py; pipeline/mcp_server.py; roms/seaglass-3.0-b9f4d332/profile.json; docs/live-run-notes.md items 62, 63, 70, 71

### D-149 · 2026-11-20 · Run tides-04 stretch 2: double trainers are walls, the dead are not healed, grind safety, four smaller fixes
- **By:** claude (fixes one agent per finding, reviewed; the three grind stops went to one agent because they are stop conditions of one loop)
- **Scope:** general; rom:seaglass-3.0-b9f4d332
- **Decision:** stretch 2 (Opus player) went from Route 102 to Route 104 north with two catches and no death, and stopped at a double battle (Twins Gina & Mia, trainer 483) that `battle_turn` refuses. How to get past that battle is the user's call (asked). Fixes:
  - **A double-battle trainer is a wall for the walking tools** while doubles are unsupported (`DOUBLE_BATTLES_SUPPORTED = False` in `pipeline/exec/navigator.py`, the one switch to lift). "Double" is the trainer's `doubleBattle` bit, already in `extracted/trainers.json` (78 trainers in Seaglass); a tile two unbeaten trainers see is a wall too. `fight_trainers=True` does not pass it: `interrupted/trainer_ahead` with `double: true`. A player with one living Pokémon is not modelled (the wall stays).
  - **`heal_at_center` is refused while a dead Pokémon is in the party** (`rule_blocked`, nothing pressed, "bury first"); also refused for a 0-HP member the ledger has not recorded. Every tool's `rules.warnings` names a dead Pokémon that shows HP. An unreadable party slot does not block the heal. Scripted heals (Mom, a bed) cannot be known in advance and stay open.
  - **Grind safety.** A danger switch, in every method, goes only to a member whose `switch_ins` row has no warning, error or unknown damage, whom the foe's strongest hit leaves at 30% HP or more, at 60% HP or more, without a harmful status, with damaging PP, and not one being trained; else it runs. `interrupted/no_pp` before a battle or mid-battle (never Struggle). `interrupted/status` for a member that fought (poison, burn, frostbite, sleep, freeze, paralysis), after the current battle ends, with the narrowest cure in the bag or the Center in the hint; Poison Heal and Magic Guard spare it, other abilities are not modelled.
  - **A move that does nothing is a zero row with `no_effect`** and the reason from the calc itself (its type chart, then a re-run without the ability), not a raw calc error; `grind` never picks one; a real calc error keeps `error` and counts as unknown in the one-hit check.
  - **`learn_move(None)` finishes the skip in one call.** The "Stop learning X?" box takes input a few frames after its text, so the first A was dropped; a press is repeated (3 at most) only while the identical question is re-read. `move_skipped` is logged once, on the game's "did not learn". Yes into the forget screen is never repeated.
  - **Exp. Candies are cap-checked by the engine** on a direct `use_item` (refused with what still fits; `cap_unknown` when growth data is missing; shared code with `grind` in `pipeline/nuzlocke/candies.py`), and candies `grind` uses are logged as `item_used`.
- **Why:** notes items 59–71. The stretch showed the walking tools sending the player into a battle the battle tools cannot play, a dead Pokémon revived by the nurse, and `grind` exposing a Lv 2 bench member.
- **Cost if wrong / revisit when:** none of it has run live. Double-battle support itself (item 59) is not built and is needed before the Mossdeep gym at the latest. Open: `grind`'s `fainted_member` stop reads HP, so a dead Pokémon the nurse already revived may not stop it; the `switch_ins` warning treats a real calc error as no KO; `travel_to` and the Petalburg story gate (66); a wild battle starting as a walk stops (67); the heal hint and status (68); wording (69).
- **Refs:** pipeline/exec/navigator.py, executor.py, travel.py, field.py, grind.py, items.py; pipeline/battle/learn.py, preview.py, preview_conditions.py; pipeline/calc/calc.mjs; pipeline/nuzlocke/engine.py, candies.py; pipeline/run/recorder.py; docs/live-run-notes.md

### D-150 · 2026-11-20 · The user's rulings on the open items of stretch 2; seven fixes
- **By:** user (three rulings, quoted); claude (the rest; fixes one agent per finding, reviewed)
- **Scope:** general; rom:seaglass-3.0-b9f4d332
- **Decision:**
  - **Ruling, a dead Pokémon and grind:** "If there's a dead mon, bury first then continue. Basically, grind -> bury -> grind." `grind` asks the engine (`grind_party`) at the start and before every battle and stops with `interrupted/fainted_member` for a member dead by the rules whatever its HP reads; the hint names the slot to `bury`. Read as the player's sequence: grind does not bury by itself.
  - **Ruling, `travel_to` and the story:** "travel_to should not be story awared. it's ok if it's being interrupted, as long as the reason of interruption is in the response... the decision to continue or do something is up to the player agent reasoning." So no story gates in the graph. A dialogue or script-lock stop now carries the text on screen (or says none is drawn yet), where the walk stopped and what it was heading for, and a note when a script moved the player off the path; a second stop at the same map and tile in a row says that repeating the call will repeat it (`repeated_stop: true`, no resume advice), without saying what the story needs. This closes notes item 66 as by design.
  - **Ruling, the heal hint "need to be poison aware":** the hint names each harmful status and the narrowest cure in the bag (else the Center and a Mart item), leaves out Poison Heal / Magic Guard, and offers HP items only under half HP; `party_hp` rows carry `status`. Field poison is decoded from the ROM (`mechanics.field_poison`): Seaglass compiles the field-poison step out (no code references `EventScript_FieldPoison`), so walking does not hurt a poisoned Pokémon here and no walk stop was built; a ROM that has it gets a "costs HP per step" line.
  - **The dead are never led or switched in.** `party_order` refuses a swap that puts a dead-by-rules Pokémon in the lead; `battle_turn({"switch": n})` refuses a dead target before any press (the slot is read from the same live party the actor uses); a dead lead is named in `encounter_at_risk`, and `find_encounter` and `fish` refuse outright while the lead is dead.
  - **Unknown damage is never "safe" in `switch_ins`:** a calc error, `damage: "unknown"` or unread foe moves give a warning; a KO warning comes first when both apply.
  - **A walk's last step is settled before it reports.** A stop on an encounter tile waits up to 20 frames (reasoned from the source: the wild check runs on the frame the step lands, up to about 16 frames after the press returns) and reports `interrupted/battle` when one started; a walking tool called during or just before a battle returns `interrupted/battle`; `not_in_overworld` names the screen.
  - **Trainer sight follows the movement type.** `FACE_X_AND_Y` turners see only their listed ways (Lass Tiana on Route 102 was predicted four ways and sees two); a sight line stops at an elevation mismatch. A turner still counts for every way it can face, so one on `on_path` may let the player pass (Cindy, James: predicted right, facing elsewhere at that step). Objects in the line are still ignored (cautious).
  - **Wording:** `travel_to` has one grass block for the trip and names the leg that needed grass; at the cap the warning says "at the level cap: it must not gain a level" and names the Exp. Share when a party-wide one is on.
- **Why:** the user's answers of 2026-11-20 to the open list of D-149; notes items 66–69, 72, 73.
- **Cost if wrong / revisit when:** none of it has run live. The 20-frame settle and the 180-frame battle wait are reasoned, not measured. Field poison "none" is decoded from the ROM, not seen in play (check: 8+ steps with a poisoned member, HP unchanged). Sight rules assume Seaglass kept expansion 1.9.3's turning code. Open: `heal_at_center`'s step estimate for maps ahead can route through a trainer's own tile (`_routes` plans with no objects); the forget-slot path of `learn_move` has the dropped-press window on its first A; double battles (item 59).
- **Refs:** pipeline/exec/grind.py, executor.py, travel.py, field.py, navigator.py, status.py, result.py; pipeline/battle/preview.py; pipeline/nuzlocke/engine.py; pipeline/rom/extract/items.py; roms/seaglass-3.0-b9f4d332/profile.json, hack_features.yaml; docs/live-run-notes.md

### D-151 · 2026-11-20 · Status conditions: the tools inform, the player decides; two items closed by the user
- **By:** user (rulings, quoted); claude (details)
- **Scope:** general
- **Decision:**
  - **Ruling:** "some abilities are benefit from status, like Poison Heal or Guts, etc. But still, it should be up to the player agent to reason whether to heal or not." Supersedes the Poison Heal / Magic Guard exception of D-149 and D-150. The heal hint lists every living member that has a status, with the status in words, the field-poison note, one factual clause on what its ability does with that status, and the cure in the bag (else the Center / a Mart item); it never says whether to cure. `grind` stops for any status on a member that fought (the default: a status is news), and `allow_status=True` lets it go on with the statuses the party had when the call started; a status gained during the call still stops it, and an asleep or frozen lead always does (it cannot act). A statused member is a danger switch-in only with `allow_status=True`, never when asleep or frozen.
  - **Ability facts are a hand-written table** of ten abilities in `pipeline/exec/status.py` (Poison Heal, Magic Guard, Guts, Quick Feet, Marvel Scale, Toxic Boost, Flare Boost, Shed Skin, Natural Cure, Early Bird), marked as a shortcut: the ROM's ability descriptions are not extracted.
  - **`learn_move` with a move slot** keeps its single Yes press; a dropped press costs one more call. User: "extra call is fine, no worry." Notes item 75 closed.
  - **The heal step estimate** (notes item 74): the user answered "then it's fine. no need to correct this behavior" after the fix (268ae9d: ROM object templates as obstacles on maps ahead; a route through a trainer's own tile counts as meeting it) was already merged. It is kept unless the user asks for a revert.
  - **Why the damage calc failed:** the only failure in any run log (18 times) was zero damage, where the calc library's description throws; fixed in D-149 (`no_effect` rows). No other cause has been seen; unknown names for hack-specific moves or species are possible and not checked.
- **Why:** the user's answers of 2026-11-20.
- **Cost if wrong / revisit when:** the ability lines are written from standard mechanics, not checked against expansion 1.9.3 or against changes Seaglass may have made to those abilities; replace the table when ability descriptions are extracted. Nothing here has run live.
- **Refs:** pipeline/exec/status.py, field.py, grind.py, travel.py; pipeline/mcp_server.py; pipeline/guide.py; docs/live-run-notes.md items 68, 74, 75

### D-152 · 2026-11-20 · Double battles get built before the run goes on; the design and the owner's answers
- **By:** user (choices and rulings, quoted); claude (the design)
- **Scope:** general; rom:seaglass-3.0-b9f4d332
- **Decision:** the user chose "Build doubles first" over playing the Twins battle by hand; tides-04 stays paused there. Design: `docs/superpowers/specs/2026-11-20-double-battles-design.md`.
  - User: "One battle_turn call per turn, carrying both orders". All orders are checked before any press.
  - User: wild double battles are "not required yet".
  - User: battles beside an NPC partner must be designed in ("you can only control 1 pokemon... Consider this case, too"). Designed as the same driver with seats (`you`, `partner`, `foe`): one order per seat the player controls; the partner's Pokémon are never ours for the rules or the log; a `choose_party` tool for the pick-three screen.
  - User: a partner battle the partner finishes after all of ours fainted "count as won".
  - User: starting a test run from a copy of tides-04's save state at the Twins is "ok" (only the test run loads it).
  - User: with one Pokémon and a double trainer the tool "can warn, but can proceed as the game won't block it... a double battle won't trigger if you only have 1 pokemon in the party". Never a wall for that reason.
  - Built beside the singles path (the singles code and its tests keep their shape), in three stages: read a double battle; play ordinary doubles (live on the test copy, then lift `DOUBLE_BATTLES_SUPPORTED` and resume the run); partner battles (unit-tested now, live-checked on a test run near the Space Center before the real run gets there; until then a partner battle keeps the refusal).
- **Why:** 78 double trainers in Seaglass; Tate & Liza (badge 7) and the Maxie fight beside Steven (badge 8) are on the main path.
- **Cost if wrong / revisit when:** the game facts in the design were checked against expansion 1.9.3, not against Seaglass's own code (the show-targets setting, the Space Center script). The doubles path duplicates some single-battle logic; fold them together only after doubles have run live.
- **Refs:** docs/superpowers/specs/2026-11-20-double-battles-design.md

### D-153 · 2026-11-20 · The real run may be stopped and resumed from its own save state for the doubles work
- **By:** user ("Yes, allowed")
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** tides-04 may be stopped (`./stop.sh` writes its state at the Twins battle) so a test run can be started from a copy, and later resumed with `./start.sh seaglass-3.0-b9f4d332 tides-04 --recover --reason ...` from that same state. This is the operator command, used once, to continue exactly where the run stopped; no tool loads a state, and no other state of the real run is ever loaded.
- **Why:** the emulator runs one session; the test copy for double battles (D-152) cannot be made without stopping the real run mid-battle, and the game cannot be saved in a battle.
- **Cost if wrong / revisit when:** if the stop state fails to load, the run falls back to the last in-game save, which is before the Twins; that would be a loss of progress, not an advantage. The implementation plan is `docs/superpowers/plans/2026-11-20-double-battles.md`; the build is paused until 04:52 at the user's request.
- **Refs:** docs/superpowers/plans/2026-11-20-double-battles.md (Tasks 15, 16)

### D-154 · 2026-11-20 · Double battles, stages 1 and 2 built (Tasks 1 to 14): what the game source changed in the plan, and the review fixes
- **By:** claude (one agent per task, a reviewer on the preview and on the order-entry code; the user set the pause and the 04:52 resume)
- **Scope:** general; rom:seaglass-3.0-b9f4d332
- **Decision:** `battle_turn({"orders": [...]})` plays a trainer double battle in code; `get_state` and `battle_preview` describe one. Nothing has run live; the walking tools still treat double trainers as walls; wild doubles and partner battles are still refused. Where the build departed from the plan or the design, each checked against pokeemerald-expansion 1.9.3:
  - **Move targets.** An all-battlers move is `256 | 16` (Haze and Perish Song read 272 in the Seaglass ROM); Acupressure is user|ally (144) and has its own picker case; the show-targets and show-field screens open even with one other battler alive. The ROM's target data matches 1.9.3 on ten anchor moves (`mechanics.move_targets`). The game overrides a move's target in three cases (Curse by a non-Ghost is the user; Expanding Force under Psychic Terrain and Tera Starstorm by Terapagos hit both foes): one function, `seats.move_target`, serves the order checks, the preview and the driver; where the condition cannot be read the order is refused before any press.
  - **Menus.** The target cursor goes our left, our right, foe right, foe left on Right/Down and starts on the foe's left; the driver assumes no direction and reads the cursor back after every press. B in the picker and in both show screens goes to the move menu; B on the right battler's action menu always cancels the left order and returns a non-flute item to the bag (the plan's spec issue 3 was wrong); the action menu is skipped for an absent battler and for recharge or a multi-turn move.
  - **The preview never understates damage against us.** Rows against our side are the full number with the reduced spread number as `spreadPct`; our spread moves show the reduced number with `fullPct`. The spread reduction is counted as the move runs (a Pokémon that fainted earlier in the turn does not count; an immune one does); screens are 2/3 in any double battle. Every calc run is in Doubles mode with the move's target pinned from the ROM's bits (the calc's own move data is not trusted for that). Both foes can hit one Pokémon in a turn: a together-warning, with unknown damage and unread moves said plainly, a crit-only wording, and speed ties marked. A double preview takes EVs, a Mint's nature and friendship from the party data, as the single preview does (shared helper).
  - **What the game holds is reported truthfully.** After the A on a move the driver polls: the move menu coming back is `move_refused` (not held); an unpredicted target screen is `menu_desync` (not held); a skipped move menu (Encore, every move unusable) or a late menu is `unknown: [pos]`. A failed second order backs out through identified screens only and the result lists `held`.
  - **The log.** Hits and faints are attributed by position and HP change; a tie is logged as unknown, never guessed; a Pokémon's faint is matched once; a partner's faint is `partner_faint`. `format` appears on results and on `battle_start` only in double and partner battles, so single-battle outputs are unchanged. Slots in orders are 0-based, as in single battles; `choose_party` slots are 1-based, as the field party tools are.
  - **Rules.** Each order is checked by the engine before any press (dead switch-in, banned item, item on a dead target, a partner's slot); an unreadable party fails closed. A Pokémon dead by the rules that is on the field may only be ordered to switch.
- **Why:** D-152 and the plan `docs/superpowers/plans/2026-11-20-double-battles.md`. The two reviews found no path that presses on an unidentified screen; they found understated damage and false reports of what the game holds, all fixed.
- **Cost if wrong / revisit when:** none of it has run in the game; Seaglass may differ from 1.9.3 on any menu fact (the live task on the test copy of the Twins battle checks them and measures the frame waits; each move order now polls 120 frames after its commit). Known limits: Disable, Encore, Taunt and Torment are not read from RAM, so an order they forbid is stopped by the game's own refusal, and an Encored seat cannot be ordered to fight (its move menu is skipped and the order is reported as possibly held, then backed out); Expanding Force by a grounded user is refused in doubles because terrain is not read there; spread moves are refused until their target screen has been seen once on a test run. An unrelated test, `tests/test_wiki_layout.py::test_wikirc_loads_with_plugin_config`, fails since 03:51 because a file in another project it reads (`berlioz-claude-code-skill`) lost a method; left alone.
- **Refs:** pipeline/battle/seats.py, state.py, field_screen.py, preview_doubles.py, doubles.py, orders.py, hits_doubles.py, switch.py, use_item.py, actor.py; pipeline/calc/calc.mjs; pipeline/rom/extract/battle_facts.py; pipeline/rom/discover/doubles.py; pipeline/nuzlocke/engine.py; pipeline/run/recorder.py, cast.py; pipeline/mcp_server.py; pipeline/guide.py

### D-155 · 2026-11-20 · Double battles stage 3 (partner battles, unit-tested) and a test-run cheat for moves
- **By:** user (the cheat: "How about cheating and adding a spread move to existing pokemon?"; the win ruling of D-152); claude (the rest)
- **Scope:** general
- **Decision:**
  - **Partner battles are built and stay refused** (`PARTNER_BATTLES_SUPPORTED = False`) until the deferred live check near the Space Center (plan Task 20). A battle the partner finishes after all of ours fainted is `won`; a loss text in a partner battle is `unknown` with `partner_loss_text` and a hint to `ask_user`, never logged as lost by the tool; the recorder's late close does not take our Pokémon returning to the party for catches.
  - **The partner's Pokémon are not ours** in the rules engine: `_ours(state)` drops party members in the partner's slots that are not in the ledger, for gifts, deaths, the white-out rule, the cap and the dead-with-HP warnings. Their keys are remembered until the party is restored (in memory only: an engine restart in that gap could log them as gifts; marked as a shortcut). Our faints there are deaths at once; all of ours at 0 HP is not a white-out while the partner fights on; a lost partner battle is.
  - **`choose_party`** drives the pick-your-party screen (cursor ring: slots, CONFIRM, CANCEL; ENTER / NO ENTRY in the submenu, per expansion 1.9.3 `party_menu.c`). It takes one to three different slots, 1-based, the first leads: the plan said exactly three, but the game accepts one to three and a Nuzlocke party may have fewer able to fight. Refused on a real run until the live check.
  - **Every failed or interrupted doubles result after an order was entered carries `held` and/or `unknown`** (one helper, one extra screen read): a reopened menu of ours leaves that seat and later ones unknown; anything else leaves the entered orders held; paged turn text means nothing is held.
  - **`nuz dev set-battle-move <rom> <left|right> <slot> <move>`**: a test-run cheat (gated by `require_test_run`, logged) that writes a move and its base PP into the battle copy of one of our battlers, so the spread-move target screens can be discovered and tested on the test copy of the Twins battle. It does not touch the party data and lasts for that battle.
- **Why:** plan stage 3; the user's suggestion removes the limit that spread moves stayed refused for want of a Pokémon that knows one (notes item 80).
- **Cost if wrong / revisit when:** nothing here has run live. The partner facts (slots 3 to 5, the flags, the pick screen, what the game prints when the partner finishes the battle) rest on 1.9.3 and are for Task 20. Whether the move menu reads the changed battle copy at once is checked when the cheat is first used.
- **Refs:** pipeline/battle/choose_party.py, doubles.py, actor.py; pipeline/run/recorder.py; pipeline/nuzlocke/engine.py; pipeline/dev.py; pipeline/cli.py; pipeline/mcp_server.py; pipeline/guide.py

### D-156 · 2026-11-20 · Double battles checked live on the test copy; a refusal text is paged with one A; the game is saved at every Center
- **By:** user (the save rule: asked "I'd add a rule that the player saves in the game at every Pokémon Center", answered "yes"); claude (the rest)
- **Scope:** general; rom:seaglass-3.0-b9f4d332
- **Decision:**
  - **Live result (plan Task 15, in-process on `run-doubles-test`, a copy of tides-04's state at the Twins):** the state and preview read the double battle correctly; the discovery step found `gMultiUsePlayerCursor` (0x030022E4), the target-picker, show-targets, show-field and party-select signatures and widened the two cursor symbols to four entries (profile committed, a3512a1); a normal turn, the refusals that press nothing, a back-out, a switch, an item, a spread move, a whole-field move, a forced replacement and the win all went through `battle_turn`. The menu facts of D-154 hold in Seaglass: the target cursor starts on the foe's left and goes to our right, then the foe's right; B in the picker and the show screens goes to the move menu; B on the right battler's menu takes back the left order and returns an item (Potion count 3, 2, 3).
  - **Measured waits (frames):** FIGHT to the move menu 5; move A to the picker 4; B back 4 to 5; POKéMON to the party menu 18; left commit to the right's menu 5; party or bag B to the action menu 30; a refusal text after 4; first turn text after 6 to 7; a replacement in battle after 50. Caps: `PICKER_FRAMES` 60 (the unit fakes need it), `SEAT_FRAMES` 100, `BACK_FRAMES_D` 60. The poll after a move commit needs about 7 frames, not 120.
  - **Seaglass words a refusal "X cannot be used!"** (Belch); it was not recognised and a refused move was reported as a played turn. Fixed (c84734f).
  - **Ruling (claude): an identified move-refusal text is paged with one A.** In the game the refusal waits for a press; the move menu does not reopen by itself. The text is one the driver has read and matched, and the controllers show nothing choosing, so one A is the same act as paging recognised turn text; never a second A, never on a text that does not match. After it the seat's menu must be open; the refused order is not held; a held left order is backed out; the result is `failed/move_refused` with `held: []` at the left's action menu. An `advance` that starts on a waiting refusal text does the same and never reports a turn. This narrows "never press A on unknown prompts" in no way: the text is known. The single-battle path pages such a text as turn text already and misreports more mildly (`menu_desync`); left as is until seen live.
  - **The game is saved at every Pokémon Center.** `heal_at_center` saves after `done/healed` and reports `saved`; `save_game` exists for other moments; success needs the game's "saved" text and the run's own battery file changing on disk. Each run has its own battery save: mGBA is started with `-C savegamePath=<run>/saves`, seeded once from the shared file next to the ROM, which no run writes again. A save is a safety copy; nothing loads it to undo play.
  - **The cheat `set-battle-move` works as intended**: the game reads the changed battle copy at once.
- **Why:** plan Task 15; notes items 80 and 82.
- **Cost if wrong / revisit when:** the in-process checks bypass the recorder, so the event log of a double battle, turn numbering and `check-log` are still unchecked (they need the `nuz` server on the new code). Two empty positions at once and a battle against two trainers were not tried. The save feature has not run live: whether mGBA honours `savegamePath`, Seaglass's save texts, and which question the first save asks (probably the "different game file" warning). `tests/live/test_doubles_live.py` was not written; the measurements were taken with scratch scripts.
- **Refs:** pipeline/battle/doubles.py; pipeline/exec/save.py, field.py; pipeline/launch/launch.py; pipeline/dev.py; roms/seaglass-3.0-b9f4d332/profile.json; docs/live-run-notes.md

### D-157 · 2026-11-20 · Double-battle trainers are no longer walls; tides-04 resumed at the Twins
- **By:** claude (plan Task 16, after the live checks of D-156); the resume under the user's permission of D-153
- **Scope:** general; rom:seaglass-3.0-b9f4d332
- **Decision:**
  - `DOUBLE_BATTLES_SUPPORTED = True`: a trainer with the ROM's `doubleBattle` flag is treated like any unbeaten trainer by `walk_to`, `travel_to` and `heal_at_center` (avoided when there is a way around; `trainer_ahead` before its sight; walked into with `fight_trainers=True`). The stop and `trainers.on_path` keep `double: true` and the hint names `battle_turn({"orders": [...]})`. Supersedes the wall of D-149.
  - A tile two unbeaten trainers see at once stays a wall (`TWO_TRAINER_BATTLES_SUPPORTED = False`; result key `two_trainers: true`): a battle against two trainers was not part of the live check.
  - With fewer than two usable Pokémon the hint says the game does not start a double battle (expansion 1.9.3 `GetMonsStateToDoubles`; unchecked on Seaglass). The walk still stops before the trainer's sight like before any unbeaten trainer and goes on with `fight_trainers=True`: never a wall for that reason (the user's ruling in D-152).
  - The live check through the recorder (the MCP tool functions called in-process on the test run) passed: `battle_start` with `format`, one `turn` per call with orders and `actives`, hits by position agreeing with HP, `ko` for the right foe, `faint` then `death` for ours, the dead refused as a switch-in, `battle_end` won, `check-log` with one gap (a faint by the Pokémon's own move has no cause). `save_game` passed live: the "different game file" warning, "saved the game", only the run's own battery file changed (mGBA honours `savegamePath`).
  - The test run `run-doubles-test` is abandoned. tides-04 was restarted with `--recover` from `stop-20261120-061527.ss0`, its own stop state (`recovery` e000885): battle, format `double`, the party as it was.
- **Why:** plan Task 16; D-153.
- **Cost if wrong / revisit when:** the `nuz` server attached to the session still runs the code from before the doubles work until it is reconnected; the first live double battle of the real run is the Twins. Open: notes items 83 to 87.
- **Refs:** pipeline/exec/navigator.py, executor.py, travel.py, field.py, pc.py, mart.py; pipeline/mcp_server.py; pipeline/guide.py; docs/live-run-notes.md

### D-158 · 2026-11-20 · Stretch 3 findings fixed before Roxanne (notes items 83, 84, 86, 88 to 93)
- **By:** claude, on the user's instruction "Fix findings first"; one Opus agent per finding, reviewed and cherry-picked by the controller
- **Scope:** general
- **Decision:**
  - 83: a faint with no hit after the Pokémon's own move that can faint its user (Explosion, Memento, Healing Wish, Final Gambit, Mind Blown, Steel Beam, Struggle recoil, crash, Curse) gets a `source: "self"` hit; the faint carries `self: true` and `self_kind`. An unexplained faint stays unknown.
  - 84: a `death` cause is read from the faint's own hit (attacker, move, wild or trainer, `self`, `lost_battle`); what is not known is listed under `unknown`. It never names the foe party's lead by default. Old `{"opponent": id}` causes still load.
  - 89: moves the calc cannot compute get numbers when the game's rule fixes or bounds them. Exact: one-hit KO, Super Fang, Psywave. Bound (`bound: true`, `maxPct` only, with `why`): Counter, Mirror Coat, Metal Burst, Bide, Endeavor. Controller's corrections on review, both because a row must never understate: Endeavor is a bound (the user may be hurt before it moves), and Sturdy does not stop a one-hit KO from a Mold Breaker user. Other such moves stay "unknown: not known to be safe".
  - 90: the KO text past nine hits is computed from the rolls. 91: cap warnings say the exp left and follow every battle. 92: `find_encounter` on a map without encounters names the nearest reachable map that has them. 88 and 86: order examples lead the `battle_turn` docstring, `help("doubles")` exists, the unknown-item hint is said once.
  - 93: a catch is logged by the call that brings it in, even if the battle screen is still fading; a catch closed late reads its nickname from the party.
- **Why:** each was seen in tides-04 stretch 3 or the doubles live stage; the player must trust the preview and the log must be right for the comic writer.
- **Cost if wrong / revisit when:** none of these was checked against the live game after the fix. The Bide bound is too low if the foe heals while storing (marked shortcut in code). Type immunity is not applied to the new rows (they overstate, never understate). Open: items 85, 87, 94. Suite: 1971 passed, 1 failed (the known unrelated wiki test, item 78). The `nuz` server needs a reconnect.
- **Refs:** pipeline/battle/hits.py, hits_doubles.py, preview.py; pipeline/nuzlocke/engine.py, ledger.py; pipeline/run/recorder.py; pipeline/calc/calc.mjs; pipeline/exec/field.py; pipeline/guide.py; docs/live-run-notes.md

### D-159 · 2026-11-20 · The battle turn count is rebuilt from the run's log after a server restart (notes item 85)
- **By:** claude, on the user's "ok do it"; one Opus agent, reviewed and cherry-picked by the controller
- **Scope:** general
- **Decision:** a new battle actor reads the run's event log once (`recorder.open_battle_turn`): if a battle is open there, its turn count resumes. A turn is counted at a `turn` event with reason `turn` only when something was committed since the last one (a non-advance `battle_turn`, a catch, or hits), because every battle tool call logs a `turn` event; the highest logged hit turn is a floor. This departs from the first idea (count `turn` events), which would overcount.
- **Why:** the count lived only in `ConditionsTracker.turn`. Beyond the log's turn numbers it feeds the catch odds shown in the preview (Timer Ball, Quick Ball on turn 1), so a restart made a Quick Ball look good mid-battle.
- **Cost if wrong / revisit when:** not tried with a live restart; the wiring in `mcp_server._log_turn` has no test. Still lost on a restart: volatiles, effect durations, last move, choice lock. A battle left open in the log but ended outside the tools gives a stale count until the actor sees a new foe. The rule matched all 108 hit-bearing turn events of tides-01..04.
- **Refs:** pipeline/run/recorder.py, pipeline/battle/actor.py, pipeline/exec/executor.py, pipeline/mcp_server.py

### D-160 · 2026-11-20 · A server restart mid-battle replays the open battle's logged text into the conditions tracker
- **By:** claude, after the user asked what would be done about the state D-159 left lost; one Opus agent, reviewed and cherry-picked by the controller
- **Scope:** general
- **Decision:** `recorder.open_battle_log(events)` returns the open battle's pages per call, its turn ends and whether the log is complete. A new battle actor replays them once into `ConditionsTracker` (weather, terrain, Trick Room, screens, hazards, text-tier volatiles, last and first move, the turn). The turn still comes from the D-159 rule; the RAM tier runs after and wins as before. When a battle call may have shown text the log lacks (it failed after pressing, raised, never ended, or a hit's turn is above the count), the preview's `conditions.notes` says conditions from before the restart may be missing, until the battle ends.
- **Why:** a forgotten rain, screen or hazard makes the preview understate damage against us, which it must never do. Silence must not read as "no weather, no hazards".
- **Cost if wrong / revisit when:** not run live. Checked on tides-01..04: the replay equals the live tracker at all 114 logged checkpoints; those logs have no weather or hazards (tested with made-up turns only). The note is conservative: it would show at 14 of the 114, from 6 failed calls. Not rebuilt: hit-tracker memory for a recoil or self-faint line right after the restart, the doubles `_fainted` and `_replaced` sets. No guard if the logged battle ended while the server was down and the game is now in another battle (the game does not move without the server unless someone plays by hand).
- **Refs:** pipeline/run/recorder.py, pipeline/battle/actor.py, pipeline/battle/conditions.py, pipeline/exec/executor.py, pipeline/mcp_server.py

### D-161 · 2026-11-20 · Third whole-repo audit: the user's rulings on findings 1 to 20
- **By:** user (rulings, quoted where they change the fix), claude (the audit: five read-only Opus auditors; the must-fix claims checked by the controller)
- **Scope:** general
- **Decision:** all 20 findings are to be fixed, one Opus agent per finding. Rulings that shape a fix:
  - 2 (multi-hit moves): "Show the range from min to max. If not possible then show max only. We are risk averse." Supersedes the "count 3 hits" choice of D-132.
  - 3 (doubles never get the field): "This is VERY important. Reuse if possible as the field tracker is common for all battles. A change here should be applicable to everywhere this is used." One shared path for every battle format, no doubles-only copy.
  - 4 (walk gate): caves count; "Cave is like water tile where everywhere can be an encounter".
  - 6 (gates pass when the state is unread): "The tool should not be directly dependent on the state. The state check is the player agent responsibility ... the player agent should be the one to reason when and how to use the tool ... The player agent can send the state as input to tool is fine." Not acted on yet: the reach of this (only the unread-state case, or the engine's state-based gates in general) is to be settled with the user before any code changes.
  - 8 (identity): "Personality is not unique per pokemon ... Use personality + species (since in a nuzlocke, we can't have dupes)". The existing `mon_key(personality, species, shed)` is that key.
  - 10 (boosts that need a flag): "Instead of track text, check the foes ability and the last turn move used that hit that foe and track that. Same for our pokemon with those abilities."
  - 11 (an Egg in slot 1): "Egg should be hatched as soon as possible by traveling back and forth constantly." Read by the controller as a playing habit for the guide; whether `_lead` should also skip Eggs is asked back.
- **Why:** the audit report of 2026-11-20 (in the session; findings 1 to 7 must-fix).
- **Cost if wrong / revisit when:** fixes land in waves on `live-fixes`; none is live until the `nuz` server is reconnected. Findings 3, 4, 9, 10, 12, 13 were traced by reading, not reproduced.
- **Refs:** docs/live-run-notes.md (stretch 4), the fix commits that follow

### D-162 · 2026-11-20 · Third audit: findings 1 to 5, 7 to 10, 12 to 20 fixed (6 and 11 wait for the user)
- **By:** claude (one Opus agent per finding, each diff reviewed and cherry-picked by the controller), under the user's rulings of D-161
- **Scope:** general; rom:seaglass-3.0-b9f4d332 (profile values)
- **Decision:**
  - 1: `grind` asks for a preview every turn for every lead; a lead one foe hit can KO is switched out (or grind runs). The 30% rule is gone.
  - 2: a 2-to-5-hit move shows min from 2 hits and max from 5 (`hit_count` on the row); every KO check reads the 5-hit number; `expected_pct` uses the average 3.1 hits. Supersedes D-132's "count 3 hits".
  - 3: one hook, `BattleActor._tracked`, attaches the text-tracked field and conditions to every battle read; doubles read each pair through `FieldState.pair` (the ally and the partner seat are our side).
  - 4: the walking tools' `encounter_at_risk` stop uses `find_encounter`'s own tile set (grass, cave floor, indoor; surfed water as "water"), does not depend on `avoid_grass`, stops once.
  - 5: a padded item name is an unknown item. Added: `catch` with a banned ball is refused.
  - 7: `find_encounter(purpose="grind")` on an unused area is refused as `grind` is; `fish` has the same gates and `confirm`.
  - 8: `grind` and the PC code identify a Pokémon by `mon_key` (personality and species); the lead is re-read each battle; the test Sim returns copies.
  - 9: solved foe EVs are kept; an unsolved stat takes the higher value (the safe side for every stat).
  - 10: the calc is told ability facts from the ability read from RAM and the hits a battler took since it came in (hit memory in the tracker), not from battle text: Flash Fire, Stakeout (foe only; switch-in rows doubled), partner abilities, Supreme Overlord, gender (Rivalry). Uncertain: the foe's boost on, ours off. Tar Shot doubles Fire rows.
  - 12: a logged `battle_end` whose judgement is missing is judged when the log is next folded (`judge_tail`, reusing `after`).
  - 13: one `rules.badge_count(state, ledger)` everywhere.
  - 14: the exp bound follows the game's order of operations and its multipliers. Checked against 83 logged gains of tides-01, 03, 04 (exp decoded from the runs' save-state files, read-only, and the "gained N EXP" lines): exact in all, never below. Proven for Seaglass: a benched Exp. Share holder gets half; exp is halved at the cap, proven at cap 15 only (`mechanics.exp_cap.proven_caps`), so later caps get no halving until a log proves it; no catch-up boost; no trainer bonus. Lucky Egg, traded, Exp. Charm rest on the source only.
  - 15: `_get_ctx` is the one place that wires the executor, so no tool gets a half-wired one.
  - 16: extraction checks 12 anchor moves and fails on a mismatch (`mechanics.move_fields`); the preview shows no numbers for a ROM without the mark. Seaglass is marked by hand (12 of 12 read from the ROM file; no extract run, the emulator was live). The emerald-us profile has no mark until its `battle_facts` step is re-run.
  - 17: `plan()` adds every step downstream of a wanted step.
  - 18, 20: the test of another project's file and the dead code are deleted; the suite has no known failure.
  - 19: one hit tracker (`FieldHitTracker` subclasses `HitTracker`); "unaffected" and "protected itself" read the same in both formats. One goal runner (`_goal_run`) and one `box_index`. Found and fixed on the way: a refused menu call reset `allow_evolution`, so `learn_move` could evolve a Pokémon against the player's choice; and a hit's damage was read after an end-of-turn heal (Ingrain): heals are their own records now, an inferred split is marked `unknown: ["damage"]`.
- **Why:** D-161. Two causes of the Roxanne-fight numbers (notes item 101) were found this way: gender never reached the calc (Rivalry), and the hit record, not the preview, was 2 HP low.
- **Cost if wrong / revisit when:** none of this ran in the live game; the `nuz` server needs a reconnect. Open from the fixes: catching gives exp at gen 9 and no check covers a catch by a Pokémon at the cap (asked back to the user); a crash between `encounter_end` and `catch` is still missed; Tar Shot in doubles; abilities with no readable fact (Electromorphosis, Wind Power, a spent Booster Energy); the multi-hit odds (35/35/15/15) were not checked against the source. Not fixed: the audit's smaller findings (recover accepts a state from another run's folder, extract takes the first .gba, discover's "test run only" is not checked) and notes items 95 to 109 except 101. Suite: 2037 passed, 0 failed.
- **Refs:** pipeline/exec/grind.py, executor.py, travel.py, items.py, mart.py, pc.py; pipeline/battle/actor.py, state.py, hits.py, hits_doubles.py, preview.py, preview_conditions.py, preview_doubles.py; pipeline/calc/calc.mjs; pipeline/nuzlocke/engine.py, ledger.py, rules.py, lookups.py; pipeline/run/recorder.py, state.py; pipeline/rom/extract/; pipeline/mcp_server.py; roms/seaglass-3.0-b9f4d332/profile.json

### D-163 · 2026-11-20 · The user's rulings on findings 6 and 11, catch exp, running and Fly
- **By:** user
- **Scope:** general
- **Decision:**
  - Finding 6: "Narrow". The existing rule gates stay. When the state before a call cannot be read, `heal_at_center`, `find_encounter`, `fish` and the grind checks do not refuse and do not pass silently: the call goes ahead and its result says which rule checks could not run. This narrows the principle quoted in D-161 to the unread-state case.
  - Finding 11: the lead check skips Eggs, and the guide tells the player to hatch an Egg as soon as possible by walking back and forth.
  - A catch gives exp in this game (D-162): it is added to the cap warning and to the preview's catch block. It informs; a catch is never refused for it.
  - Running: "there's a run mechanic to go faster. Consider to use it, too?" To be designed first (a spec under docs/superpowers/specs/), behind a per-ROM profile mechanic that stays off until checked live on a test run.
  - Fly: "you will need to add a flying mechanic (HM Fly) later." Future work, not started: the run has no Fly yet.
- **Why:** answers to the questions left open by D-161 and D-162.
- **Cost if wrong / revisit when:** Fly needs its own design before the run obtains the HM: the Fly map menu is an undiscovered screen, `travel_to` needs fly edges (only to places already visited, only outdoors, only with the badge), and a field-move user in the party.
- **Refs:** docs/live-run-notes.md

### D-164 · 2026-11-20 · Findings 6 and 11 fixed, catch exp counted for the cap, running built (off)
- **By:** claude (one Opus agent per item, reviewed and cherry-picked by the controller), under the user's rulings of D-163
- **Scope:** general; rom:seaglass-3.0-b9f4d332 (running facts)
- **Decision:**
  - Finding 6: with an unread state, `heal_at_center`, `find_encounter`, `fish`, `grind_party`, `grind_battles` go ahead; the result's `rules.warnings` carries `checks_not_run` naming the skipped checks and a `rule_note` is logged. Still refusing on an unread state (UNREAD): the PC tools (`pc_deposit`, `pc_withdraw`, `pc_move`, `bury`, `bench`, `unbench`) and `use_item`, `give_item`, `take_item`, because what they do on an unknown state cannot be undone. Inside `grind` the state read raises on failure, so its inner checks still refuse: left so, an automatic loop should stop.
  - Finding 11: `_lead` skips Eggs. Also: `party_order` checks who a swap really makes the lead; a white-out is noticed with an Egg in the party; `grind` never trains or leads an Egg; a switch to an Egg is refused; `team` shows "egg, about N steps to hatch" (an estimate: 255 steps per cycle assumed, not read from the ROM). The guide tells the player to hatch an Egg as soon as possible by walking back and forth where no encounter is at stake.
  - Catch exp: `RulesEngine.catch_cap_note` (the KO bound, exact on the 9 logged catches of tides-03/04). `battle_preview` gains `catch_level_cap`, `catch` gains `level_cap`, the battle warnings count a catch. Never a refusal. Switching out does not avoid the exp (seen in the logs), so the note does not suggest it.
  - Running: built behind `mechanics.run` ({kind: hold_b | auto_run_toggle | none, key}), unset for Seaglass, so off. One press per tile with a hold shorter than one run step (6 frames, release 3), so a press starts at most one step and every stop stays exact; holding over a stretch was rejected (it can overshoot into a sight tile). Spec with six live checks: docs/superpowers/specs/2026-11-20-running-design.md.
- **Why:** D-163.
- **Cost if wrong / revisit when:** nothing here ran in the live game. Open: (1) if auto-run is ON while `mechanics.run` is unset, one normal press moves two tiles and the second skips the sight and encounter checks; `press_buttons` accepts R (a guard was proposed to the user). (2) The hatch scene and its yes/no nickname prompt are not handled by `advance_dialog` / `answer_prompt`; a gift without a nickname gets no `nickname_missing` note. (3) The game-side running facts (16 vs 8 frames, no change to encounters or sight) are from knowledge of the base, not confirmed on the ROM. Suite: 2054 passed, 0 failed.
- **Refs:** pipeline/nuzlocke/engine.py, lookups.py; pipeline/run/recorder.py; pipeline/exec/executor.py, grind.py; pipeline/battle/actor.py, catch.py; pipeline/guide.py; pipeline/mcp_server.py

### D-165 · 2026-11-20 · Running is the player's choice, not a profile switch; the stretch-4 faults are to be fixed
- **By:** user
- **Scope:** general
- **Decision:** "running shouldn't be a hard config. It should be the player agent to decide to toggle or hold run or not. Just need to keep track whether auto run is on or off for move tracking." Supersedes the on/off meaning of `mechanics.run` in D-164: the profile keeps only facts about the ROM's running (kind, key). `press_buttons` keeps accepting R (the proposed refusal is declined). The walker must be exact whatever the run state is, and the tools track and show that state. Also: "yes, fix the roxanne-stretch faults" (notes items 95 to 108).
- **Why:** the owner's standing principle (D-151, D-161): the tool informs and stays correct, the player decides.
- **Cost if wrong / revisit when:** the reworked walker needs live checks on a test run before the real run relies on it; until it is merged and checked, auto-run switched on by a raw R press makes one press move two tiles.
- **Refs:** docs/superpowers/specs/2026-11-20-running-design.md

### D-166 · 2026-11-20 · Stretch-4 faults fixed (notes items 95 to 108); running reworked but held back
- **By:** claude (one Opus agent per fault, each diff reviewed and cherry-picked by the controller), on the user's "yes, fix the roxanne-stretch faults" and running ruling (D-165)
- **Scope:** general; rom:seaglass-3.0-b9f4d332 (profile marks, evidence)
- **Decision:**
  - 95 (party menu in a Pokémon Center): cause narrowed, not proven. A menu did open after A on the slot and was not recognised as the slot submenu (likely an `EDIT STATS` entry that discovery never saw). No fix guessed: a press that misses its screen now reports what was read (`menu` in the result, kept in `goal_end`). Needs one `party_order` call in a Center on a test run.
  - 96 (Encore): under Encore the game treats FIGHT as the whole order, no move menu. The driver waits for the menu or the turn's text; a turn that plays is reported as a normal turn with `forced`; the preview warns of the lock. Encore is still known from text only.
  - 97 (`grind`): with the Exp. Share on, the lead is the strongest member UNDER the cap (controller's note: a reading of the owner's "strongest in front" of D-148, put to the user); a capped member stays and grind stops before a KO would pass it. Skip reasons are sentences; `restored` is read back from the game with the exact fix call; grind never restores later by itself.
  - 98 (`learn_move` with a slot): the forget screen is the summary screen's move page; its cursor is read through `sMonSummaryScreen`, after the fade-in, and A is pressed only when the highlighted move is the one asked for. Seaglass has no `sMonSummaryScreen` in its profile yet, so `learn_move(slot)` returns not_discovered with the hand steps until `nuz discover --only learn_move` runs on a test run. `move_learned` records the forgotten move from the party data, whoever pressed.
  - 99 (false yes/no): a "?" line is plain text only when the message window's printer is active and waiting, and only when the profile carries `mechanics.battle_text_wait` verified. First version sent back by the controller (it pressed A on unverified offsets, and it read the wrong printer: 0x0203B51C is the scratch printer; window 0's is 0x0203B540). Seaglass is marked from save-state evidence (read-only): waiting on a paging line, not waiting with "Use next POKéMON?" open. Not observed: wait state 1.
  - 100 (Sturdy): a full-HP target with Sturdy or a Focus Sash, hit once, by a non-breaker, with every fact read: `survives_at_1` and no "OHKO"; otherwise `may_survive_at_1` and still counted as a KO. Controller's correction: a one-hit-KO move from a foe whose ability is unread may break our Sturdy.
  - 102 (slot numbers): no renumbering. Every slot argument also takes the nickname (one resolver, `pipeline/state/slots.py`); a number is named back in `resolved`; docstrings state the base. The table (battle slots, moves and `choose` from 0; field, party and box slots from 1) is put to the user for a decision on unifying.
  - 103: the preview's Ingrain line was right on all 20 logged turns; nothing changed. 104: Leech Seed fails on Grass and a seeded target; a status move with no check is "unknown", not "probably works"; self-targeted moves skip the target's defences.
  - 105 (Fake Out): order per move (`order.priority`), `act` as the worst case over foe moves that go first and flinch, warnings for a foe priority move that flinches or KOs (also on `switch_ins`), doubles order with priority.
  - 107 (watchdog): progress is read from the log's facts (battle won, level, move, heal, save, purchase...); the old counter peaked at 38 in stretch 4, the new one at 11; walls climb as before.
  - 108 (place names): indoor maps get derived names from extracted facts (gym leader, nurse or mart script, entry door), marked derived; `travel_to` takes them with word matching and lists candidates; `map_name` is the specific place and `town` is kept beside it. Area keys unchanged.
  - Log: every battle page the driver reads reaches the trackers and the log, also from a failed call; a KO with no move takes it from PP that dropped, a lock, or the last move (`move_source`). The existing gap e001025 stays in the log.
  - Eggs: walk tools stop with `egg_hatching`; `advance_dialog` and `answer_prompt` drive the hatch question once `egg_hatch` is discovered, else stop with the hand steps; `hatch` event; `nickname_missing` for gifts too.
  - Running (D-165): reworked on branch `worktree-agent-ada0561b783dc9557` (commit ffd7e61): `running()` / `set_running(on)`, a short press per tile in every state, `interrupted/overshot`, the state read from RAM or judged from step timing. NOT merged: it changes every walk and rests on base-game timings not confirmed on Seaglass. It waits for its eight live checks on a test run.
- **Why:** D-165; notes items 95 to 109.
- **Cost if wrong / revisit when:** nothing here ran in the live game; the `nuz` server needs a reconnect. Live checks owed on a test run: the running checks, `party_order` in a Center, `discover --only learn_move`, `--only run_state`, `--only egg_hatch`, the Encore wait. Until running is merged, an R press makes one press move two tiles (D-164 open item 1). Folding tides-04's log read-only with the new code: run not over, 1 badge, no unnamed Pokémon. Suite: 2203 passed, 0 failed.
- **Refs:** pipeline/battle/ (actor, doubles, learn, screen, field_screen, preview, mechanics, hits), pipeline/exec/ (grind, menus, items, executor, travel, hatch), pipeline/run/recorder.py, pipeline/nuzlocke/engine.py, ledger.py, lookups.py, pipeline/world/place_names.py, pipeline/state/slots.py, pipeline/rom/discover/, pipeline/mcp_server.py, pipeline/guide.py, roms/seaglass-3.0-b9f4d332/profile.json

### D-167 · 2026-11-20 · Rulings on numbering and grind; live checks on a test run; running merged
- **By:** user (rulings, permission for the test run), claude (the live checks, one Opus agent per fix)
- **Scope:** general; rom:seaglass-3.0-b9f4d332 (measured facts)
- **Decision:**
  - User: "Unified to count from 0 to make it code consistent like an array index." Every index the player sends or reads counts from 0 (party slots, box slots, box numbers, moves, options), converted once at the MCP boundary (`_by_name`, `resolve_slot`, `_box_in`, `_shown`); the executor, the menus, the PC driver and the event data keep the game's 1-based numbers. An index equal to the list length is refused with the list. Nicknames stay accepted and recommended. tides-04's ledger folds byte-identically.
  - User: "Grind should be aware of cap. If there's a pokemon in the party at the cap, then it's better to leave them in the pc box first then continue to grind." `grind` stops before any battle with interrupted/capped_in_party when a living member at the cap would gain exp, naming it and the calls (`pc_deposit`, later `pc_withdraw`); `keep_capped=True` gives the D-166 behaviour. Grind does not walk to a PC or deposit by itself (controller's reading: a tool does not move the player's Pokémon unasked; put to the user).
  - User: "1. Ok": tides-04 was stopped (`stop-20261120-222052.ss0`), and a test run `run-live-checks` (story `pipeline-tests`) was started from a copy of that state. tides-04 is resumed from its own stop state after the checks; no other state of it is loaded.
  - Live, on the test run:
    - A press of hold 6 / release 3 moves exactly one tile with auto-run off and on, indoors and outdoors; a tap in a new direction only turns. With auto-run on, the old hold-16 press moved two tiles, and so does any hold of 10 or 12 frames. About 400 walked steps (`travel_to`, `heal_at_center`, `walk_to`) with auto-run on and off: no overshoot.
    - R is not silent: it opens "Auto Run Enabled." / "Auto Run Disabled." and blocks movement until closed. `set_running` reads that text as its proof and closes it (an A pressed while the text prints only finishes the text). The flag is saveblock2 + 0xF2C bit 0 (Seaglass appended it after the vanilla SaveBlock2), read through `gSaveBlock2Ptr`; the block was seen at two addresses in one session. Found by hand: the discovery step could not single it out (it also flagged the message's own text buffer).
    - Notes item 95, root cause: `sPartySubmenuActions` was stored as a fixed address but is a field of a heap block (`*sPartyMenuInternal + 15`); in a Pokémon Center the block was at 0x0201DA9C, not 0x0201D820. Fixed and confirmed live (`party_order` twice in the Center). The audit of the other symbols found `sStorage.menuItems` and `sChooseBoxMenu.curBox` in the heap with no pointer known; their readers check what they read and refuse otherwise. `pc_deposit` / `pc_withdraw` by nickname worked live in the Rustboro Center.
    - New item 110: a TM could never be used through `use_item`: the TM/HM, Poké Ball and Berry pockets take their item menu from a ROM list (the EWRAM buffer stays zero) and the list has a blank cell. Fixed; live it reaches the learn question and stops.
    - The learn-move question in the field pages three texts before the YES/NO box opens; `use_item` reports the prompt from the text buffer one page early. The forget-screen cursor is one byte (0x020218EA in the field), inside the heap's first block, with no block or proven pointer of its own. The cursor read is being redesigned to calibrate itself with one Down and one Up on the forget screen.
    - Place names, 0-based numbers, the battle preview (catch refusal for a dupe), `heal_at_center` with its save: as designed.
  - Running is merged on `live-fixes` (D-165's design): `running()`, `set_running(on)`, the short press in every state, `interrupted/overshot`.
- **Why:** D-165, D-166; the user's answers of 2026-11-20.
- **Cost if wrong / revisit when:** not checked live: the trainer-sight stop with auto-run on (no unbeaten trainer was reachable in sight), a ledge hop, an Encore turn, an Egg hatch, whether auto-run survives a save and reload. Suite: 2269 passed, 0 failed.
- **Refs:** pipeline/mcp_server.py, pipeline/state/slots.py, pipeline/exec/ (executor, grind, menus, items, dialogue), pipeline/rom/discover/run_state.py, roms/seaglass-3.0-b9f4d332/profile.json, docs/superpowers/specs/2026-11-20-running-design.md

### D-168 · 2026-11-20 · learn_move's forget cursor calibrates itself; tides-04 resumed after the live checks
- **By:** claude (one Opus agent, live checks by the controller on the test run `run-live-checks`)
- **Scope:** general; rom:seaglass-3.0-b9f4d332
- **Decision:**
  - `learn_move` with a slot no longer needs a discovered address. On the forget screen it presses Down, Down, Up, Up (or Up, Up, Down, Down from the lower rows) between EWRAM snapshots and takes the one byte that reads v, v+1, v+2, v+1, v and is steady while idle; exactly one, or it stops with no A on a move. Rows are the learner's moves in party order, then the new move; the party's moves before and after are the proof. Supersedes the `sMonSummaryScreen` pointer path of D-166 item 98 (removed). Measured live: one step each way leaves 96 bytes (screen buffers that redraw with the row), two steps leave one (0x020218EA in the field).
  - Live on the test run: `use_item("Tm39", Bowline)` reached the question, `learn_move(2)` replaced Water Gun with Rock Tomb, and `move_learned` logged move 317, forgot 55. TMs are single-use in Seaglass (the TM left the bag).
  - The field question's YES/NO is answered only when its two-option window is open; a paging question earns no press (notes item 111).
  - The test run was stopped. tides-04 was restarted with `--recover` from `stop-20261120-222052.ss0`, its own stop state (`recovery` e001559): Rustboro Pokémon Center (7,4), the party as it was, auto-run off, its battery save untouched.
- **Why:** D-167; the user's permission for the test run.
- **Cost if wrong / revisit when:** the battle path of `learn_move` uses the same calibration but was not run live (no level-up prompt could be staged). The result of `learn_move` shows `forgot: null` although the event has the move. `run-live-checks` is left with status active in its run.json. The `nuz` server must be reconnected before the real run plays on the new code. Suite: 2273 passed, 0 failed.
- **Refs:** pipeline/battle/learn.py, pipeline/exec/items.py, pipeline/rom/discover/learn_move.py, docs/live-run-notes.md

### D-169 · 2026-11-20 · Discovery steps that press keys are refused while a real run is active
- **By:** user ("Do 3 only. 1 is ok to not do."), claude (one Opus agent)
- **Scope:** general
- **Decision:** `discover()` refuses every step that presses keys or walks (position, dialogue, field_menus, battle_ram, battle_bag, battle_doubles, learn_move, pc_storage, naming_screen, mart, run_state) and a full discover run while the active run is a real run, or a run of another ROM; they run on a test run or with no run at all (first onboarding of a ROM). One gate: `require_test_run(rom_id, allow_no_run=True)`. Read-only steps stay open. Not fixed, by the user's choice: `nuz recover` accepting a state file outside the run's own saves folder, and extract taking the first `.gba` in the folder.
- **Why:** nothing presses buttons on a real run outside the tools, which log and check every press.
- **Cost if wrong / revisit when:** not tried against the live real run on purpose (if the gate failed, the step would press keys in it); covered by tests with a fake client. One existing test read this machine's live session file and failed once tides-04 was active: its fixture now points the session at a temp file. The operator must still not pass a foreign state to `nuz recover`.
- **Refs:** pipeline/rom/discover/core.py, pipeline/dev.py, tests/test_discover_gate.py, tests/test_rom_audit_fixes.py

### D-170 · 2026-11-21 · tides-04 plays on to Dewford with the stretch-5 faults open
- **By:** user ("Play on")
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** the real run continues (Mr. Briney, Dewford, Brawly's area) before items 113 to 121 are fixed. The player is told the run-specific facts it needs to stay safe: the preview understates moves that grow each turn (Rollout, Fury Cutter, Ice Ball, Echoed Voice), and boxes count from 0.
- **Why:** the user's choice; the faults are noted and none blocks play.
- **Cost if wrong / revisit when:** a growing move can deal more than the preview shows (item 114); each evolution adds log gaps and puts the cast out of step (115, 121) until fixed.
- **Refs:** docs/live-run-notes.md (stretch 5)

### D-171 · 2026-11-21 · The player agent takes every gameplay decision; the user is asked only on puzzles
- **By:** user ("Let the player agent take decision. Only need me on the puzzle stuffs")
- **Scope:** general
- **Decision:** the player agent decides all play itself, a boss battle with no safe line included (tides-04, Brawly, turn 5: Heracross +1/+1 with a one-hit KO on every party member). The controller does not pause a run for such decisions. `ask_user` is for puzzles (how to get on where the tools cannot work it out); the rules stay as they are (no save reload, no cheats). q002 was answered with the user's words.
- **Why:** the user's choice; it matches the standing principle that the tool informs and the player decides.
- **Cost if wrong / revisit when:** deaths, or a wipe that ends a run, happen without the user being asked first.
- **Refs:** docs/live-run-notes.md (stretch 7)

### D-172 · 2026-11-22 · tides-04: the Castform gift stays boxed and unused
- **By:** claude (the player's call in play, confirmed by the controller; not yet seen by the user)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** Doldrums (Castform), handed over inside the Weather Institute dialogue with no way to refuse, is named and kept in the box and never fights. Route 119's one encounter was already used on Monsoon (Tropius), and gifts use the area's encounter.
- **Why:** the strict reading of the rule; the gift could not be declined, so boxing it for good is the only way to keep the rule.
- **Alternatives:** count the Weather Institute as its own area and use Castform (rejected without the user's say).
- **Cost if wrong / revisit when:** the run plays without a Pokémon the user would have allowed; the user can release it for use at any time.
- **Refs:** docs/live-run-notes.md (stretch 19, item 273)

### D-173 · 2026-11-22 · tides-04 is lost; live play pauses for an audit and a fix round
- **By:** user ("after this stretch, let's pause and plan our fix for the issues"; "do and pony tail audit, with the known issues, then think about the plan to address all issues")
- **Scope:** general
- **Decision:** no new stretch or run is started. tides-04 ended in a white-out against Winona (stretch 22, 5 badges, 15 dead). Next: a whole-repo audit read against live-run items 113 to 306, then a plan for all open issues, made with the user. The audit also checks three things the user named: the `nuz` tools stay tools (act and inform; the player agent reasons and decides) and stay ROM independent (nothing Seaglass-specific in tool code); the game knowledge is kept up to date; and the player agent has a place for its own lasting notes, unless the log already serves. Player agents' own learnings count as input.
- **Why:** 190-odd open items; three deaths and the loss trace to tool gaps (switch-in damage without weather, exp over the cap in doubles, `grind` leading with a hurt Pokémon).
- **Cost if wrong / revisit when:** no live evidence is gathered while fixing; fixes are proven on test runs first.
- **Refs:** docs/live-run-notes.md (stretches 5 to 22)

### D-174 · 2026-11-22 · The fix round goes by harm, in five rounds, each proven on a test run
- **By:** user (chose approach A of three and "Yes, write the plan")
- **Scope:** general
- **Decision:** the open live-run items (113 to 306) are fixed in five rounds: (1) preview safety and the cap warning; (2) the small walking, menu and packet fixes; (3) tools stay tools, notes and recap, hidden knowledge shown; (4) the run record and the world-graph extraction; (5) rotating gates and ROM independence. Each round has its own plan, written when its turn comes, and ends with checks on a test run before the next starts. No real run starts before round 2 is proven.
- **Why:** rounds 1 and 2 remove what killed Pokémon and most of the hand work; small rounds can be reviewed.
- **Alternatives:** all areas at once with six implementers (nothing proven until the end); rounds 1 and 2 only (leaves `grind`, the record and the notes as they are).
- **Cost if wrong / revisit when:** later rounds wait; reorder if a test run shows a later item blocks play.
- **Refs:** docs/audits/2026-11-22/README.md, docs/superpowers/specs/2026-11-22-fix-round-design.md

### D-175 · 2026-11-22 · `grind` is cut down to a tool (supersedes D-148's fixed order and auto switching)
- **By:** user (accepted the audit's recommendation)
- **Scope:** general
- **Decision:** `grind` keeps only: find a wild battle on a used area, fight with the current lead, enforce the level cap, report, and hand back on any danger. Who leads, the Exp. Share, switching, HP thresholds, when to run and when to heal are the player's. The Exp. Share read and toggle tools of D-148 stay.
- **Why:** it led a hurt Pokémon into a battle that killed it (item 271), leaves the party order changed, and each repair added more play logic to a tool.
- **Cost if wrong / revisit when:** training costs the player more calls; revisit if a compact battle result (round 3) does not make hand training affordable.
- **Refs:** audit findings 6; docs/audits/2026-11-22/2-menus.md finding 5

### D-176 · 2026-11-22 · The player's scratch board: notes in the log, one recap tool, lessons on the ROM wiki
- **By:** user (accepted the audit's recommendation)
- **Scope:** general
- **Decision:** no new store. `narrate` gains a "note" kind with a topic; reading back shows the newest note per topic. One read tool, `recap`, gives a fresh player the run so far (party and box, the dead with cause, used areas, badges and cap, beaten trainers, open questions, notes, the last narrations). Lessons true for every run of a ROM go on that ROM's wiki pages, and `area_info` and `boss_info` return them.
- **Why:** the log already holds the facts; nothing read them back, so the controller hand-wrote them into prompts, with errors (items 196, 222).
- **Alternatives:** a separate notes file with its own write and read tools (a second store that still would not show the log's facts).
- **Cost if wrong / revisit when:** notes mixed into the comic writer's input; they carry a kind tag so it can filter them.
- **Refs:** audit finding 15

### D-177 · 2026-11-22 · A gift whose area is already used is unusable, in every run (generalises D-172)
- **By:** user (accepted the recommendation)
- **Scope:** general
- **Decision:** a gift or static Pokémon that arrives after its area's encounter was used is logged, named, marked unusable, and the tools refuse to field it (PC withdraw into the party for battle, unbench, choose_party). This is a rule the engine enforces, not a choice per run.
- **Why:** a gift that cannot be declined must not become a second encounter for its area.
- **Cost if wrong / revisit when:** a hack that hands over a story Pokémon the game then requires in battle; the refusal names the rule so the user can override per run in rules.yaml.
- **Refs:** D-172; audit finding 12

### D-178 · 2026-11-22 · A wild foe that ends the battle with Roar or Whirlwind spends the area
- **By:** user (accepted the recommendation)
- **Scope:** general
- **Decision:** a wild battle ended by a forced-out move counts as the foe fleeing (`foe_fled`) when the foe used it and as running (`ran`) when we did. Either way the area's encounter is spent, as for any other flee or run.
- **Why:** the first wild battle is the area's one chance however it ends; today the outcome is "unknown" (item 281).
- **Cost if wrong / revisit when:** none seen.
- **Refs:** docs/audits/2026-11-22/4-actor.md finding 6

### D-179 · 2026-11-22 · Tiles watched by two trainers are no longer walls
- **By:** user (accepted the recommendation; replaces "spec issue 10")
- **Scope:** general
- **Decision:** with `fight_trainers=True` the walk tools may enter a tile that two trainers watch; the stop names both trainers before the step so the player can decide. Without it the tile stays avoided.
- **Why:** the live run showed the double battle starts and plays normally (items 278, 289).
- **Cost if wrong / revisit when:** a two-trainer battle the doubles code cannot play; it then stops as any unknown screen does.
- **Refs:** docs/audits/2026-11-22/1-walking.md finding 13

### D-180 · 2026-11-22 · An effect the preview cannot model is shown as an upper bound, never left out
- **By:** claude (controller's call inside the approved plan; the user has not seen the detail)
- **Scope:** general
- **Decision:** when the calculator does not know a battler's ability, the foe's rows carry `ability_unmodelled` and `could_be_up_to` (1.5 times the top roll and the top crit), and the KO warnings use that bound. The real effect, once known, is written per ROM in `profile.json` under `mechanics.ability_effects` and the preview applies it; `hack_features.yaml` keeps the source note. The same pattern (model it, else show a bound and say why) holds for every effect in round 1.
- **Why:** Water Power was dropped silently and killed Lighthouse (item 283). 1.5 is the largest single-ability damage boost in the engine's own abilities of this kind; a hack could exceed it, so the row says "not modelled", not "safe".
- **Cost if wrong / revisit when:** more warnings than needed against unknown abilities; a hack ability stronger than 1.5 times still gets past the number, though not past the flag.
- **Refs:** docs/audits/2026-11-22/3-preview.md finding 1

### D-181 · 2026-11-22 · Every live check builds its scenario with dev cheats
- **By:** user ("for all tests, use cheat to create the necessary scenarios for tests. applicable to all rounds and also moving forward")
- **Scope:** general
- **Decision:** a live check is never reached by playing, and never by copying a real run's state. Its scenario is set up on a test run (story `pipeline-tests`) with `nuz dev` cheats: party, levels and exp, moves, abilities, items, battle weather, position, flags. A cheat a check needs and `nuz dev` lacks is built as part of that round. The limits of the first cheats ruling stay: test runs only (`require_test_run`), each cheat logged as an event, never an MCP tool the player can call, and written from profile layouts so they work on any ROM. Real runs never cheat.
- **Why:** playing to a scenario wastes hours and tokens, and a real run's state cannot be loaded for tests without the user's OK each time.
- **Cost if wrong / revisit when:** a cheat-built state the game would never produce can hide or invent a fault; a check that looks odd is repeated once on a played state.
- **Refs:** pipeline/dev.py; docs/superpowers/specs/2026-11-22-fix-round-design.md

### D-182 · 2026-11-22 · Live checks replay battles that exist in the game, with as few cheats as possible (refines D-181)
- **By:** user ("for tests, ideally reusing the battle that exists in the game, and change with minmal cheats so we can replicate the exact battle that it occurs")
- **Scope:** general
- **Decision:** a live check does not build an artificial battle. It replays a battle the game really has, the one where the fault happened when there is one (the wild Masquerain in Route 119's rain, Brawly, Winona, the Fortree Gym doubles), changed as little as possible. Cheats only bring a test run to that battle with the party as it was: position, badges and flags, a party member's level, HP and moves. Nothing inside a battle is cheated (no battler's ability, item or stages, no weather). The cheats `set_battler` and `set_weather` planned under D-181 are not built.
- **Why:** an invented battle can pass while the real one still fails; the exact battle is the proof.
- **Cost if wrong / revisit when:** a fault with no battle in the game that shows it cannot be checked live; it is then covered by unit tests only, and the round's notes say so.
- **Refs:** docs/superpowers/plans/2026-11-22-fix-round-1-preview-safety.md (Tasks 0 and 13)

### D-183 · 2026-11-22 · How the dev cheats reach a real battle (round 1, Task 0)
- **By:** claude (implementer's rulings, accepted by the controller after review; the user has not seen the detail)
- **Scope:** general
- **Decision:** (1) `nuz dev warp` writes the destination into SaveBlock1 the way the game's own `WarpIntoMap` does and then makes the game run its own map load (callback2 = CB2_LoadMap), with every refusal before the first write; it never pokes coordinates on a loaded map. (2) The address of CB2_LoadMap comes from a new discovery step, `nuz discover <rom> --only load_map`, which presses nothing: it watches callback2 while the user walks through a door and records the value only when the ROM's own literal pool confirms it. The plan said "stop and report if no warp entry point is known"; building the step instead is accepted, because it guesses nothing and without it no test run can reach a battle (D-182). (3) `set-party-mon` takes the ROM's extracted species data for growth rate and base stats, never changes the species, and refuses during a battle (the battle's own copy would overwrite it). (4) `set_battler` and `set_weather` were not built (D-182).
- **Why:** live checks must replay real battles; position, party state, flags and badges are the least that gets a test run there.
- **Cost if wrong / revisit when:** `warp` and the discovery step are proven on fakes only until Task 13 runs them live. Parked from the review (minor): the warp's three writes should go in one bridge batch; refuse `set-party-mon` when the profile has no battle signature; offer the frostbite status only on the expansion layout; two untested argument paths.
- **Refs:** commit d4dc202; pipeline/dev.py; pipeline/rom/discover/load_map.py

### D-184 · 2026-11-22 · Battle weather: text first until the memory layout is proven (round 1, Tasks 1 and 2)
- **By:** claude (controller's rulings after the task reviews; the user has not seen the detail)
- **Scope:** general
- **Decision:** (1) The engine's weather word is read from memory when the profile has its address, but while the profile has no verified `mechanics.weather_bits`, the memory read only fills in a weather the battle text did not give; if the two disagree, the text wins. Once a live check has written the verified bits to the profile, memory wins. This changes the round 1 plan's "RAM wins" rule. (2) The address finder records `gBattleWeather` only when exactly one word fits every weather snapshot pair AND stayed unchanged in every other pair; otherwise it stays pending. It presses and reads nothing new. (3) "The effects of weather disappeared." (Cloud Nine, Air Lock) sets a `weather_suppressed` flag and keeps the weather; the preview (a task added to round 1) then shows foe rows at the larger of with-weather and without, and our rows at the smaller. (4) The hail and snow battle-start lines stay as fallbacks without a ROM fragment where the ROM does not hold them. (5) For abilities (Task 1): on foe rows the bound and a profile boost round up to 0.1, our rows round to nearest; a profile `as` name the calculator does not know keeps the flag and the bound.
- **Why:** an unverified bit map or a coincidental address would show a wrong weather, and a wrong weather can halve a foe move's shown damage. Text is what the game printed.
- **Cost if wrong / revisit when:** turn-1 weather from memory helps only where text gave nothing, until Task 13 proves address and bits; then the profile gets `weather_bits`.
- **Refs:** commits cb85786, deb986d, e81a360; docs/audits/2026-11-22/3-preview.md findings 1 and 2

### D-185 · 2026-11-22 · Round 1 rulings: switch-in rows after entry, and the "hit above the preview" check (Tasks 3, 4, 12)
- **By:** claude (implementers' and controller's rulings after the task reviews; the user has not seen the detail)
- **Scope:** general
- **Decision:** (1) Switch-in rows: entry hazards are applied to the incoming Pokémon before the preview runs, so every KO judgement uses the HP, status and Speed after entry; a member that faints on entry gets only the "faints on entry" warning and no preview; the `entry` block is shown whenever a hazard has something to say, even at 0 damage; poison from Toxic Spikes starts at toxic counter 0. The separate top-level `switch_in` block is removed. (2) The log records a prediction for a hit on our Pokémon from the foe's rows of the preview the player saw before the turn; for a Pokémon that came in during that turn, from its switch-in row, matched by its displayed name. When the row cannot be identified with certainty (unknown side, a switch-in row that failed to build) no prediction is recorded. (3) `check-log` reports `hit_above_preview` for any fatal hit, ours or the foe's, more than 1 HP above the shown top (the bound when there is one, the crit top for a crit); the detail says whose move it was. Our own hits count because a move of ours that out-damages its row can KO a Pokémon we meant to catch. (4) For that reason our own growing moves keep base power in their row (our rows are never raised) but also show `grows_to` and, when the chain count is known, `next_hit`.
- **Why:** these were open in the plan; each keeps "never show less" or keeps the safety net from reporting a wrong row.
- **Cost if wrong / revisit when:** only fatal hits carry a prediction; a non-fatal hit above the preview is not caught (a `shortcut:` comment marks it). Two bench members with the same displayed name can collide in the switch-in match.
- **Refs:** commits 0c169c7, 711328b; docs/audits/2026-11-22/3-preview.md findings 3 and 22

### D-186 · 2026-11-22 · All five fix rounds run without a plan review between them
- **By:** user ("do all 5 rounds of fixes until finish. do not need to consult me for review the plan each round (you still do the planning), only need to show me a report when all is completed")
- **Scope:** general
- **Decision:** rounds 1 to 5 of the fix design run one after the other. Each round still gets its own written plan, task reviews, a whole-branch review and live checks on a test run, but the user is not asked to approve a plan or a round. One report is shown when round 5 is done. Unchanged: work stays on `live-fixes`, nothing is merged or pushed, no real run starts, test runs only use `nuz dev` cheats as in D-182.
- **Why:** the user's choice; the per-round stop cost their time and the rounds are already agreed in the design.
- **Cost if wrong / revisit when:** a wrong ruling is found only in the final report; every ruling is in this log so it can be undone.
- **Refs:** docs/superpowers/specs/2026-11-22-fix-round-design.md

### D-187 · 2026-11-22 · Round 1 rulings: growing moves, self-damage, setup, hidden targets, the cap note (Tasks 4 to 11 and 2b)
- **By:** claude (implementers' and controller's rulings after the task reviews; the user has not seen the detail)
- **Scope:** general
- **Decision:** (1) Growing moves: a foe's chain whose count is unknown is shown at its top step; a chain shared by the whole side (Echoed Voice kind) is always at its top step for the foe; Fury Cutter uses the longest table of any generation; the "times hit" move tops at 7 times. (2) Self-damage: recoil and contact chip are added, not the larger of the two (the game takes both); the confusion self-hit is computed against a neutral defender; the crash rule follows the profile's generation. (3) Moves with a power range show the range; a move that calls another move has unknown damage, and unknown damage always gets a warning. (4) Foe setup: 52 raise effects get an `if_used` pass with the stages raised; where the raise depends on a condition the larger raise is used; Acupressure is the worst single stat; the pass also warns for unknown damage and for bench members. (5) Exp over the cap: two KOs in one doubles turn are counted, an unread battle format counts as a double, a trainer's exp gets ×1.5 when the generation is unknown or below 7. (6) Hidden targets (Dig, Fly, Dive kind): which moves reach comes from the ROM's move flags; the foe's reaching rows double whatever the order; our reaching rows double only when we move first, with a separate `x2_if_you_move_first` range when the order is uncertain. (7) At 0 PP the foe gets a Struggle row, typeless; the foe's 0-PP rows keep their numbers (the PP read may be stale), ours are blocked. (8) Suppressed weather: each row is the worse of with and without it, also for secondary effects, speed and landing order; a row whose second run failed keeps its numbers, carries the error, and feeds both the KO checks and the unknown-damage warning.
- **Why:** each was open in the plan; each keeps "never show less" for the foe and "never raise" for us.
- **Cost if wrong / revisit when:** foe numbers can be higher than the game in these cases (a chain at its top, the longest table), which costs caution, not a Pokémon. Stage values and the power tables are from the engine's source, not yet seen live; Task 13 checks the ones a real battle shows.
- **Refs:** commits ad0f4df..c3aae51; docs/audits/2026-11-22/3-preview.md findings 4 to 9, 13, 15

### D-188 · 2026-11-22 · Round 1 live checks, first session: what was proven and what is still owed
- **By:** claude (controller, from the live-check agent's report; the user has not seen the detail)
- **Scope:** rom:seaglass-3.0-b9f4d332 (finding), general (method)
- **Decision:** (1) `nuz discover --only load_map` found the map-load callback (0x08179991) and `nuz dev warp` loaded Route 119 correctly; the profile now carries `mechanics.load_map`. (2) Seven foe hits were recorded against the preview on a test run; none was above the shown top, and the two from a Masquerain with the hack ability Water Power carried `ability_unmodelled` and the 1.5 bound. `check-log` reports no `hit_above_preview`. (3) Not proven yet and owed to a second session: the weather word in memory (the finder cannot work today because the executor builds the battle actor without the run folder, so its snapshot pairs are never written: to be fixed in round 2's walking group), Water Power's real multiplier (no non-fatal Water hit was taken), the after-setup rows, the exp-over-cap note, the hidden-target rows, the growing-move rows and the preview's timing. (4) Method: this session's MCP server was started before round 1's code, so live checks run the tools from a `git archive` snapshot of HEAD in a separate process; the report must say which commit was under test. (5) The bound on every move of a foe with an unmodelled ability stays (D-180) until the ability's effect is measured and written to the profile.
- **Why:** round 1 is "done" only with live proof; the first session ran out of time hunting one wild Pokémon.
- **Cost if wrong / revisit when:** round 1's rows for setup, hidden targets and growing moves rest on unit tests until the second session; it runs together with round 2's measurement task.
- **Refs:** roms/seaglass-3.0-b9f4d332/profile.json (`mechanics.load_map`); nine tool faults listed in the live report go to rounds 2 to 5 (2: executor `run_dir`; 5 and 9: round 3; 7: round 4; 1 and 8: round 5)

### D-189 · 2026-11-22 · Round 2 rulings: walking, menus, naming, evolution, the battle log (Tasks 0 to 23)
- **By:** claude (implementers' and controller's rulings after the task reviews; the user has not seen the detail)
- **Scope:** general
- **Decision:** (1) Walking: only the goal tile's arrow-warp direction is ever pressed; a warp goal counts as reached only on its own destination map (a script-set destination, or warp id 0xFF, counts on any map); the planner prices a warp tile that is not the goal as a wall cost and never plans a step that leaves an arrow warp its way; a map connection's border strip is entered only on the last step, and a current that pushes into it ends that state; `unreachable` is returned only when nothing was pressed, `blocked` after a press, naming the last refused step first and what stood there at that moment; `travel_to` stops with `failed/loop` when a leg starts where an earlier one did. (2) `interact` never walks. (3) Dialogue: a redraw of the text box counts as a new page only as often as the message has breaks, so a screen A does not advance still stops. (4) `prompt_open` rules out only a window as wide as a message box (20 tiles or more); narrower stale windows stay prompts, because a false prompt stops the tool while a missed one presses A (measured on a test run; the rest goes to round 5). (5) Menus: the party submenu's action table length is found by entry shape; a failed "reach the clerk / PC" step closes with B only a menu it positively identifies as its own and never answers someone else's prompt. (6) Naming: after the keyboard, the "sent to the PC" message is finished with at most two A presses, each only while the keyboard is still open with the cursor on OK; `sent_to_pc` is reported only when the Pokémon is found in a box. (7) Evolution: the evolving Pokémon is named from the party; a decision covers only that Pokémon's scene (judged by its sentence, whichever text buffer holds it); another or an unreadable name stops and asks; two party members with exactly the same displayed name cannot be told apart by text (test runs only, a `shortcut` comment marks it); cancel presses stop when the scene is over; the log's party diff keeps Ninjask and Shedinja apart and never fills a cancelled evolution; evolution events log `from` / `to` as names and `to_species` as id. (8) Battle: a call times out after 3000 frames WITHOUT new text and at a hard cap of 30000 frames in all (the plan's "no hard cap" is overruled); a bag opened by a stray A after a move is closed with B (singles, only after text was paged); a wild battle ended by a forced-switch move gets an outcome from the last move line's effect (a `shortcut` until the engine's own outcome value is in the profile). (9) Log: one item event per TM, written when the move is learned; a berry heal is its own record and the hit keeps its real damage; a seat whose Pokémon was forced out gets no damage from the HP difference (a seat refilled after a faint is not such a target); a trainer's item is a `battle_item` event, and whose item it is comes from the user named in the line. (10) Test cheat: `nuz dev add-party-mon` copies a party member with a new personality that keeps the nature. (11) Test-run discovery snapshots may feed `nuz discover --only conditions`.
- **Why:** each was open in the plan or found in review; each keeps "no blind presses", an honest result, or the log true.
- **Cost if wrong / revisit when:** several rest on unit tests until round 2's live checks (the full-party catch, a real evolution allowed and cancelled, the boat and a Match Call for `prompt_open`, a berry heal's read timing, the bag's fade frame). Parked small findings are in the round's ledger and go into its one fix wave.
- **Refs:** commits e3b2691..b99529d on live-fixes; docs/superpowers/plans/2026-11-22-fix-round-2-walking-menus-packets.md; .superpowers measurement of 2026-11-22 (Task 1)

### D-190 · 2026-11-22 · Round 3 rulings so far: tools expose the choice (Tasks 1 to 4, 16 to 21)
- **By:** claude (implementers' and controller's rulings after the task reviews; the user has not seen the detail)
- **Scope:** general
- **Decision:** (1) `grind` (D-175) takes a required move, fights with the game's lead on a used area and hands the battle back, still open, before any turn in which the lead could faint: it adds recoil, crash, end-of-turn and confusion damage to the foe's upper hit, judges by the live battle HP, and stops for unknown damage on either side, a perish count, the foe's Destiny Bond, an immune foe, 0 PP, a shiny, a cap pass, and three empty searches in a row. (2) With no areas data loaded the unused-area gate refuses (missing data is not "no wild table"); a map with no wild table for the method is never "unused". (3) The only thing newly allowed on a dead Pokémon is taking its item; `bury` refuses when the Pokémon holds an item unless `keep_item=True`. (4) The boss exp bound always counts the trainer factor, never hides an unknown yield, and a member ending exactly at the cap does not pass it. (5) A tile two trainers see is planned as a wall and crossed only with `fight_trainers=True` and no other way; the stop shows both trainers, the party and what each trainer carries. (6) Before the first step a way around a trainer longer than `detour_limit` (default 1.5) times the short way stops and shows both ways. (7) `heal_at_center` and `buy` take the place as an argument, list the alternatives with their distance, and without one walk only when their pick is the nearest; `buy` and `sell` stop for an encounter at risk like every other walk. (8) A `step` tool moves exactly the tiles asked through the same stops as `walk_to`.
- **Why:** round 3's anti-goal: no tool decides for the player; each choice is an argument or a number.
- **Cost if wrong / revisit when:** more stops and one more call in some cases; the player-facing wrappers for the new arguments are added by the round's wiring task.
- **Refs:** commits b13f00e..be5b13b on live-fixes; docs/superpowers/plans/2026-11-22-fix-round-3-tools-stay-tools.md

### D-191 · 2026-11-22 · Round 1 live checks, second session: one FAIL (the ability bound), the weather word found
- **By:** claude (controller, from the live-check agent's report; the user has not seen the detail)
- **Scope:** rom:seaglass-3.0-b9f4d332 (findings), general (the bound)
- **Decision:** (1) FAIL: the hack ability Water Power multiplies Water moves by 2.0 on this ROM (two Bubble Beams did 58 and 60 HP against a plain top of 33), so the 1.5 bound of D-180 was too low and both hits were above `could_be_up_to`. The bound for an ability the calculator does not model is raised to ×2.0 for every ROM (this supersedes the number in D-180; the rest of D-180 stands), and this ROM's profile gets Water Power as a Water boost of 2.0 so its rows show real numbers on Water moves only. (2) PASS on real battles: the after-setup rows (9 stages), the exp-over-cap note (bound 2444 against a real 1554), the hidden-target rows (Dig), the growing and power-range moves, and the preview's timing (0.22 to 0.25 s with a party of six). (3) `gBattleWeather` is at 0x0200074C on this ROM; rain, sandstorm and sun were seen with the engine's bit layout, so these three are written to the profile as verified `weather_bits` and memory wins for them (D-184); hail and snow stay text-first. Only weather started by a move produced snapshot pairs; a map's own weather at battle start did not. (4) The measurement for round 2 picked variant A for both the field prompt and the battle printer (D-189). (5) Nine more tool faults (10 to 18 in the live report) are assigned: 10 (the exp note names the wrong pair in a two-trainer double) and 11 (the bound) to a round 1 follow-up now; 14 (hit-log sides for Leech Seed, a KO listed twice, confusion blamed on the move) to round 2's fix wave; 15 (desert encounter tiles) to round 4; 16 and 18 (test cheats) and 17 (`bury` walks to a far PC without saying so) to round 3.
- **Why:** a hit above the shown top is the fault that lost the real run; the safety net of round 1 (measure real hits against the preview) found the next one, as designed.
- **Cost if wrong / revisit when:** ×2.0 is still a guess for the next unknown ability; a hack ability stronger than ×2 is caught only by `check-log`'s `hit_above_preview` and a live measurement. Each new hack ability should be measured and written to the ROM's profile.
- **Refs:** roms/seaglass-3.0-b9f4d332/profile.json (`gBattleWeather`, `gStatuses3`); .superpowers live report, "Session 2"

### D-192 · 2026-11-22 · Round 1 follow-up rulings: the bound, the weather bits, the exp note
- **By:** claude (implementer's and controller's rulings after the review; the user has not seen the detail)
- **Scope:** general, and rom:seaglass-3.0-b9f4d332 for the profile entries
- **Decision:** (1) The x2.0 bound of D-191 goes through one constant, so singles, doubles, the ally-hit bound, `grind`'s danger check and `check-log` all use it. A foe row shows the doubled FINAL damage, rounded up, which is at least what a doubled base power or attack stat would give. (2) With Water Power in this ROM's profile, its Water rows show the boosted numbers and its other rows are plain with no bound; only Water moves were measured, and the source is noted in `hack_features.yaml`. (3) The profile lists every bit of the engine's rain, sandstorm and sun groups as verified, also the three the live run did not see set (bits 1, 2 and 7): the four measured words match the expansion layout and rule out the vanilla one, and those bits are variants inside the same groups. (4) Once a profile has `weather_bits`, a weather that is NOT listed (on this ROM: heavy rain, harsh sun, hail, snow, strong winds) is no longer filled in from memory when the text gave nothing; the text line still sets it. (5) In a double battle the exp-over-cap note counts and names the foes on the field (at most two can faint in one turn, replacements come in at the end of the turn); it falls back to every living foe when the field pair cannot be read; `boss_exp` and the after-battle warning keep the whole team. One line in `pipeline/battle/doubles.py` passes the four battlers.
- **Why:** the live failure of D-191 and what its fix needed; each choice keeps the foe's shown damage at or above the game's.
- **Cost if wrong / revisit when:** if Water Power does more than boost Water moves, its other rows are too low: measure a second kind of move when one is seen. If heavy rain or harsh sun starts with its text missed, foe Water or Fire rows are 1.5 too low until the next text line: verify those bits on a test run and add them.
- **Refs:** commits 9da738c, ec19a87, d9084e4; roms/seaglass-3.0-b9f4d332/hack_features.yaml

### D-193 · 2026-11-23 · Round 3 rulings: the preview shows the worst case and says what it does not know (Tasks 5 to 15, 29)
- **By:** claude (under D-186: rulings made without asking; the user sees them in the final report)
- **Scope:** general
- **Decision:**
  1. A row's `goes_first` is the worst case for us over the other side's usable moves: our row the lowest chance, a foe row the highest; `goes_first_range` when the ends differ; a foe move shown at 0 PP still counts (its PP read can be stale); with the foe's moves unread our rows say `goes_first_unknown` and 0. Doubles rows drop these keys (doubles has its own order list).
  2. The "goes first and can KO" warning compares a foe priority move against our slowest-priority usable move, and a foe move of priority 0 or less against our fastest.
  3. A dead member is told apart by party slot, never by personality; an unread or ambiguous slot counts as dead for the "a dead Pokémon may only switch" check.
  4. Truant: a foe is shown as loafing only on firm evidence (its move read on the previous turn, plain turns, a complete replay); otherwise it is assumed to act. Our own Truant is assumed to act only on turn 1 of a battle; after a mid-battle switch-in its phase is unknown. A suppressed ability and a dragged-out switch are handled.
  5. Multi-hit moves: only the one-hit-KO chance is weighted by the hit count odds (35/35/15/15, Loaded Dice 4 or 5, Skill Link 5); a slower KO names both ends. `kills_on_rolls` is shown for single-hit moves only and removed whenever the row's numbers were adjusted after the calc.
  6. `countered` (what a foe's Counter-type move could return) counts our critical hit, uses the foe's whole HP when our own hit is unknown, unmodelled or was lowered on purpose, and is skipped only when our lowest hit surely KOs a foe that cannot survive.
  7. `trainer_items`: in a trainer battle whose trainer cannot be matched the key says unknown with a reason; the per-battle list resets by the ledger's count of closed trainer battles, never by the ledger object.
  8. The compact switch-in row in turn results keeps every key that states a danger to us or an unknown (effects on us, a foe's own stat raise, `fallback`, a high `crit_chance`, bounds, warnings) and drops `facts` and `minPct`. The plan's size targets (35% / 60%) are replaced by the measured 60% / 74%.
  9. `run` in wild battles follows the engine's order of checks, reads traps from memory where the profile has the symbol, counts a try only when a turn was played, and prints no chance when the tries or a trap cannot be known.
  10. `boss_matchup`: an unknown foe nature is run under five natures and an unknown ability under each possible one, worst for us per number; a foe's Intimidate puts our member at Attack -1; a foe's entry weather or terrain is run with and without it (this replaces the plan's "no weather"); Counter-type bounds are listed apart from real hits; a growing move is ranked by its peak; a survive-at-1 caveat from any run is kept.
- **Why:** each came from a review finding with a concrete case where the earlier form showed less danger, hid an unknown, or contradicted itself (ledger `.superpowers/sdd/2026-11-22-fix-round-3-tools-stay-tools/progress.md`, lines "Ruling:").
- **Cost if wrong / revisit when:** the preview and the boss numbers read more pessimistic than the battle (our rows slower, bounds higher), and a turn result is about 1,000 characters longer than planned. Revisit the five-nature worst case when a trainer Pokémon's nature can be extracted (round 4), and the hit-count odds if a live multi-hit battle disagrees.
- **Refs:** commits 78636be..3ad428e, 685c088, 318b792; plan `docs/superpowers/plans/2026-11-22-fix-round-3-tools-stay-tools.md`.

### D-194 · 2026-11-23 · Round 3 rulings: notes, the shared wiki and the recap (Tasks 22 to 28)
- **By:** claude (under D-186)
- **Scope:** general
- **Decision:**
  1. A wiki line written by a test run (`narrate(rom=True)` and `user_answer`) is tagged `(test run)`, not refused, and every reader keeps the mark; the wiki page is written under a file lock. This replaces the first ruling that left `user_answer` untagged.
  2. A note that reached the log is `done` even when the wiki write fails (`wiki_error`); a duplicate says `wiki_skipped`.
  3. `recap` is bounded at 10,000 characters: the newest notes by whole topics within 4,000 characters, the newest five open questions, stories cut at 150, the last ten trainer names; every cut is said. The dead are marked in the party; a self-inflicted death is said as such.
  4. Wiki notes read back by `area_info` / `boss_info` are whole lines, newest first, within 4,000 characters; a boss is matched on word boundaries.
  5. `area_info` trainers: grouped by map, a shared map name keyed "Name (group.num)", a beaten trainer's team left out, a rival variant dropped only when this run's row stands on the same tile, unknown states said.
  6. The room grid's size bound is 880 characters.
- **Why:** real and test runs share one wiki, and a fresh player trusts what `recap` and `area_info` say; review findings showed each gap with a case.
- **Cost if wrong / revisit when:** a true answer given on a test run reads as less sure; an old note or question is only a count in the recap (the log keeps it). Revisit the boss-name matching in round 4.
- **Refs:** commits 933330e..922c137, 1c73e17, d50dc8a, 638a43e.

### D-195 · 2026-11-23 · Round 3 rulings: the server, the texts and the PC tools (Tasks 30 to 32, the fix wave)
- **By:** claude (under D-186)
- **Scope:** general
- **Decision:**
  1. `step` is a play and walk tool for the rules engine and the recorder.
  2. The PC tools (`bury`, deposit, withdraw, move, bench, unbench) stop with `encounter_at_risk` on the way to a Center like `travel_to` and take `confirm`. The executor's walking methods default to `confirm=False`; a surfer's way over land is checked; a rule check that raises stops the walk.
  3. `interact` never presses a direction that can start a step: it refuses at a door (`door_ahead`) and with an unread facing (`facing_unknown`).
  4. Tool docstrings total at most 25,000 characters (63,671 before), the instructions at most 12,000 with a real rules file; details live in `help` topics and `help(<tool>)` answers for one tool.
  5. The rules briefing keeps the standard Nuzlocke play lines ("be healed and carry Poke Balls", "hatch it as soon as possible"), per the user's standing wish that standard play instructions live in the default guide; a tool-group line does not advise.
  6. One-ROM notes for the guide live in the ROM's `hack_features.yaml` `guide_notes` (new-game scene notes, "TMs are used up when taught").
- **Why:** review and live findings: `bury` could spend an area's encounter right after a death; `step` skipped the rules engine; the size limit did not hold with a real rules file.
- **Cost if wrong / revisit when:** one extra call (`confirm=True`) on a PC trip through unused grass. Both text budgets are nearly full: a later text change must trim elsewhere.
- **Refs:** commits 726e31b, b8052d2, cfb2d4e, 085269d, 7172f28, 59f5638, 1fb23fe, d890959, 59a3a85, 50820f6, 7f82ed3, 66a0ae2.

### D-196 · 2026-11-23 · Round 2 live checks: what passed, the four faults fixed, where the rest go
- **By:** claude (under D-186)
- **Scope:** rom:seaglass-3.0-b9f4d332 (the measurements); general (the assignment)
- **Decision:** Round 2's live session (test run `run-live-checks-3`, snapshot 7f4cf9e) passed walking loops, door loops, the bump and tap timing checks, the prompt checks it could reach, level-up boxes (the end-of-battle fade lasted 169 frames), naming with a full party, an allowed evolution, TMs, the hit log's berry / potion / Roar / confusion cases, the battle bag, long dialogue, and the Water Power bound (round 1). Four faults were fixed at once and need a live re-check: an evolution cancel did not stop the evolution; `catch` timed out on the Pokédex page; a catch sent to the PC was never logged; `interact` stepped through a door. Twenty more faults are assigned: hints and small results to round 3's fix wave; the hit-log and record faults (Leech Seed heal, Sand Tomb side, slots 1-based in the log, the cast not following evolutions) and the ash-grass encounter tiles to round 4; the Match Call text and the Pokédex page's English text match to round 5. Not reached live and still open: Briney's boat, a gift's yes/no, scripted multichoices, "BOX X was full".
- **Why:** the design requires each round to be proven on a test run; the full evidence is in `.superpowers/sdd/2026-11-22-fix-round-2-walking-menus-packets/task-24-live-report.md`.
- **Cost if wrong / revisit when:** the four fixes rest on one live scene each until the re-check; the unreached prompt cases can still show a false or missed prompt in a real run.
- **Refs:** commits 381e357, 89ee572, 9d5c8a0, 66a0ae2.

### D-197 · 2026-11-23 · Round 3's last fixes, and the round 4 plan accepted
- **By:** claude (under D-186)
- **Scope:** general
- **Decision:**
  1. `step` checks water encounter tiles also when the surf state is unread (unknown is not safe); this replaces the fix wave's first reading. `heal_at_center` passes `interact`'s refusals and `interrupted/moved` through. Every PC and Mart result after a walk carries the steps walked and `moved`. Two instruction lines were trimmed to fit the budget (", never past the cap" from the rules line, which the cap line and the grind habit still state; "through the hatch scene" from the Egg line).
  2. The round 4 plan (`docs/superpowers/plans/2026-11-23-fix-round-4-record-and-world.md`, 30 tasks in six groups) is accepted with its twelve proposed rulings: trainer battles named from the extracted party when exactly one trainer matches, else from the intro text; the log counts slots from 0 from now on (`slots_from: 0`); objects that never move are walls for the planner; step triggers are a cost, never a wall; a gift into the PC is judged like a party gift and D-177 is enforced; a party swapped by a script is a loan, not a gift; the surf bit is confirmed by surfing; a boss name matches a wiki line in any case except English function words; an unbeaten trainer who sees the arrival tile stops a warp or edge step; a PC front tile held by a still object refuses at once; the cast renames an un-nicknamed member on evolution; `grind` returns every battle's events.
- **Why:** 1 from the fix wave's re-review and its reports; 2 after the controller's reading of the plan against the design, the audit and D-177.
- **Cost if wrong / revisit when:** each of the twelve rulings has its cost stated at the end of the plan; the two most likely to bite are the still-object walls (a still NPC a script on another map moves looks solid until the map reloads) and the two slot conventions in one long-lived log.
- **Refs:** commits 1ffd63b, 3c082bd, b5ec918, 004a318; the round 4 plan.

### D-198 · 2026-11-23 · Round 3 proven live; round 4's rulings so far (the record)
- **By:** claude (under D-186)
- **Scope:** general; rom:seaglass-3.0-b9f4d332 for the measurements
- **Decision:**
  1. Round 3's live session (test run `run-live-checks-3`, snapshot 3c082bd) re-checked round 2's four fixes (all pass) and passed round 3's checks except two: a failed run was not counted in a battle `grind` handed back, and `boss_info` read 33% and 102% above the in-battle number for two boss Pokémon (the worst case over unknown abilities, by design, but unsaid). Both are fixed: the handed-back battle keeps its run count, and a boss row names what was unknown and which ability drives its top number. Norman's gym, the detour stop and a refused run were not reached live.
  2. `grind` with a lead at or over the cap answers `failed/at_cap` with nothing pressed (it used to answer `done/target_reached`).
  3. The player's gender byte was measured (SaveBlock2 + 8, 0 for the boy); the profile symbol is added when the data is re-extracted.
  4. Round 4, the record: a binding move is told by the engine's wrap secondary effect; Leech Seed's heal is its own record (source `leech_seed`), unknown where it cannot be known (a capped heal, Heal Block, an unknown seeder seat); a move that targets the user, a side or the field has no Pokémon target; the log counts slots from 0 (`slots_from: 0`) with the conversion at the recorder; a loss with only borrowed Pokémon is not a white-out; a borrowed Pokémon that faints is never fielded again; a forced switch is judged by who is on the bench, and when only unusable gifts are left it goes through with the note `unusable_fielded_forced` (the tool does not end the run on that ground: the user decides whether such a battle is a loss); an unread catch is matched to a named Pokémon by species and level in the first judging call only; a newcomer seen on a partial party read stays a gift with `unknown: ["loan_or_gift"]` (the later settling is not built); for the boss-name rule a colon also starts a sentence; a trainer battle's name comes from the matched party or the intro text read line by line.
  5. Round 4, the world: the ROM survey (no game) overrides the plan where they differ: boats move the player by animation and need a new edge rule; step triggers are sorted by what each branch of their script does; prompt doors are background events gated by a variable or a trainer flag; the encounter-tile table is recognised by "the normal tile has bits 0 and 1 clear". A stored world graph older than the code's region rules is refused (`world_graph_stale`), never routed over. An unread bag does not open an item gate. A step trigger is a cost, never a wall; a trainer stop says "no way around" only when there is none.
- **Why:** each from a review or live finding with a concrete case (ledgers and reports under `.superpowers/sdd/2026-11-22-fix-round-3-tools-stay-tools/` and `.superpowers/sdd/2026-11-23-fix-round-4-record-and-world/`).
- **Cost if wrong / revisit when:** the trip tools refuse on this ROM until the data is re-extracted (round 4's Task 26); the unusable-gift forced switch and the unsettled `loan_or_gift` are choices the user may want to change.
- **Refs:** commits f47ec7a, b5cf6ab, 0dfd743, 114c109, ae762ee, c544b63; round 4 commits 864abdd to 5cf9902.

### D-199 · 2026-11-23 · Round 4's rulings on the world: doors, water, rides, trainer abilities
- **By:** claude (under D-186)
- **Scope:** general; rom:seaglass-3.0-b9f4d332 for the measurements
- **Decision:**
  1. **Doors.** A door whose destination a game variable picks is closed for planning and says so. A door locked by a variable the tools can not read stops the trip once, before any press (`door_condition_unknown`). Trying such a door is its own consent, `try_doors=True` on `travel_to`; `confirm` means only the at-risk encounter. The tools that walk for the player (the PC and Mart tools, `heal_at_center`) do not try doors: they name `travel_to(<target>, try_doors=True)`.
  2. **Water and grass.** With the ROM's tile table, a water encounter tile needs both the encounter bit and the surfable bit (the engine's rule). A bridge over water counts as water for a surfing player. `is_grass` (the avoid-grass cost and the grass report) leaves out cave and indoor floor, which keep the at-risk stop. While the surf bit is unconfirmed, `walk_to` and `step` stop for a player on a water-crossing tile in an at-risk area, and an encounter read then is keyed `unknown`.
  3. **Rides** (boats: the player is hidden on one map and shown on another by one script). They are graph edges of their own. A ride offered by an object with a hide flag opens only from the segment at which something that clears the flag, with no condition of its own, is reachable; a ride behind a variable check, or with no known clearer, lowers no area's segment and is named in `segment_conflict`. Two gated rides on one edge keep a gate. An area with no level evidence takes no bare lower bound from the story pass. `travel_to` never takes a ride: a way over a ride stops at the ride's start and names it, with its condition in plain words when it is not known to be open.
  4. **The cable car is not built.** Its destination is picked by game code after a state variable and two specials; a general rule gave 337 candidate pairs on this ROM, nearly all false. Moved to round 5.
  5. **Trainer Pokémon** (measured live, test run `run-live-checks-3`, on 0b4d4ca; checked against the engine's 1.9.3 source). The nature is the TrainerMon nature field (byte 29, bits 0 to 4) and is fixed per party slot, so it is extracted and the boss matchup drops its five-nature worst case when a nature is stored. When the ability field is 0 the engine picks the ability slot by a CRC-32 of the 32 TrainerMon bytes modulo 3, stepping down one slot while the slot is empty. This rule is a mechanic of the engine build: it lives behind the profile key `mechanics.trainer_ability` set per ROM, never as default code; a ROM without the key keeps the ability unknown.
  6. **Sign names.** A building is named from the sign at its door only when every text the sign's script can reach starts with the same line; a direction line names nothing. A building and its own inner rooms are one travel target.
  7. Three check values of the plan's Task 26 were wrong and were replaced by what the ROM shows (Route 113's regions; the sandstorm tiles are push-back triggers that need an item; the gym switches are `unknown_effect`, never guessed).
- **Why:** each from a review or a measurement with a concrete case; the common rule is that an area or a way marked open earlier than it truly is, is the unsafe direction, and unknown is never open.
- **Alternatives:** a variable-chain solver for the first boat (not built: the areas behind it read segment 5 with a conflict note while the game opens them at 1, which errs the safe way); applying the hidden-object rule to every object-born script warp (rejected: it wrongly closed four ticket areas).
- **Cost if wrong / revisit when:** areas behind rides read later than true until a variable chain is read; a hash on an empty third ability slot was never seen live; every trainer nature on this ROM is 0, so a non-zero nature is tested only with made-up bytes; the town behind the cable car has no path for `travel_to` from outside.
- **Refs:** commits a8d0437, a5d0b6b, 38be368, e848e73, 7eef2e7, 31e66d7, 0b4d4ca, f21e9c5, 99693c6, 90943c2, c440803, 6171bad, c8eafdf, 00f23b0, 7ad909e, e414ef1, fc7d5e9, b53fe18; `.superpowers/sdd/2026-11-23-fix-round-4-record-and-world/task-2-live-report.md`.

### D-200 · 2026-11-23 · Round 4's whole-branch review and its fix wave
- **By:** claude (under D-186)
- **Scope:** general; rom:seaglass-3.0-b9f4d332 for the area segments
- **Decision:**
  1. **Consents.** The door consent (`try_doors`) is asked on every plan of a call, also after a live-grid start or a replan. The tools that walk for the player (`heal_at_center`, the PC tools, buy, sell) pass a travel stop through whole (its own `resume`, none where travel gives none, with `ride`, `door`, `trigger`, `arrival`). The PC tools and buy / sell take no `fight_trainers` or `try_doors`: at a trainer or an unread door they name `travel_to` with that argument. A consent belongs to the tool that owns the walk.
  2. **Rides.** A ride's own checked flags and items are its `condition`; a ride with a doubt never wins over a way that walks.
  3. **Reach floor.** An area whose every way is behind a gate whose opening can not be placed takes the later of its level estimate and the segment at which that closed way is first reached, with a `segment_conflict` naming the gate. Level evidence alone never makes an area earlier. On this ROM no area reads earlier than before the round; 23 read later (the underwater areas and three others now read the last segment).
  4. **The record.** A battle whose start was not logged is judged once. The forced-switch note is cleared on `battle_turn` checks only (a catch check runs mid-call). After a restart the closed battle's foes are rebuilt by the reviewer's rule (a map entry or the end of a tool outside the battle tools empties them). A gift is `unknown: [loan_or_gift]` only when a loan is possible, judged from the log's PC facts. `check_log` flags `surf_bit_unconfirmed` on encounters only and `moment_outside_battle` for a ko or faint with no open battle. The enemy party is read past an empty slot, each Pokémon with its true slot (an attribute, not a logged key); a two-trainer double then matches no single trainer, so its name comes from the intro text and its items read unknown. Recap matches a dead name by key, and a name shared by more than one Pokémon reads `dead: "ambiguous"`.
  5. **Not built: a trade is still judged as a loan.** The candidate rule (a loan only when the newcomer's original-trainer id equals the player's) has no evidence: no log carries either id, and the only swap in the 21 logs is the early catching-lesson loan. It needs two live reads (the lent Pokémon's id; a traded-in Pokémon's id).
  6. **Not done:** `pipeline/dev.py` still binds the active run at import (12 tests rely on it; one test imports it at collection instead); the wrong mode read right after a dev warp needs the emulator.
- **Why:** three whole-branch reviews (world, record, tools and data) and one scoped re-review, each finding with a concrete case; the re-review found the code clean.
- **Cost if wrong / revisit when:** an in-game trade's Pokémon can not die on the record and spends no area until item 5 is measured; areas behind unplaced gates read late (safe) rather than true; a battle path that does not zero the enemy party would show leftover Pokémon (more danger shown, never less).
- **Refs:** commits 08b0b45, 1ffcced, 32dc2d3, 0f6f45f, 581dc26, d4c52f6, feb8e50, 75219bd, 99b8585, 253b316, 075a514, d91679a, 3bf97f6, c4484c9, 2c7ad5c, cde9923, 37aac9c, 6db03b6, 2de7f47; reviews under `.superpowers/sdd/2026-11-23-fix-round-4-record-and-world/` (`final-review-*.md`, `fix-wave-review.md`).

### D-201 · 2026-11-29 · Round 4's live checks and the fixes they led to
- **By:** claude (under D-186)
- **Scope:** general; rom:seaglass-3.0-b9f4d332 for the findings
- **Decision:**
  1. **Battle tiles.** A step trigger whose script can start a trainer battle with an unbeaten trainer stops every walk before the tile, like a trainer in sight; a trigger behind a variable the tools can not read says it "may start a battle". The player's own `walk_to` onto exactly that tile is the narrow way through (`onto_trigger`, set only by the player's tool call); `fight_trainers` is not widened for it, and no internal walk (pacing, travel legs, the Center, PC and Mart walks) ever crosses such a tile. A wild-battle trigger is spent when the flag its map script arms it under reads spent; that flag is trusted only for the engine's temporary variables or when no other script sets the value.
  2. **Warps.** A warp event is a walk-on warp only when its tile's behaviour makes it one, in the base layout or in a layout a map script swaps in (then the edge carries the swap's condition); otherwise it is only a landing point. D-040's claim that house stairs read 0x00 was wrong (they read a warp behaviour); this supersedes it.
  3. **Walls the game has.** Slope tiles are crossed only downhill; bike-only tiles are walls on foot behind a `bike` gate that is named to the player; an invisible object that is there is a wall; an object hidden by a story flag stays closed on the live grid until the map reloads, and a bump names the flag.
  4. **Texts.** A field yes/no is answered with `choose`, never `answer_prompt`. A ride whose giver reads hidden is closed and nothing is walked.
  5. **The record.** Every battle `grind` plays is written to the log when it ends (a crash mid-grind keeps the finished battles; `check-log` reports `call_without_end`). A question line whose page waits for A is never a yes/no prompt. A two-trainer double names both trainers. A multi-hit move's effectiveness page after the faint belongs to that move; a delayed hit's page never to the turn's previous move. A faint's prediction row is matched by personality.
  6. **Tests from real logs.** Some tests replay events of a real run's log (built on purpose under D-182). They are left as they are: the user's legal rule keeps ROMs, saves, states and patches out of git. New fixtures use made-up data.
  7. **Not built:** a variable reader (round 5); Dive; bike use; a solver for the first boat's variable chain.
- **Why:** two live sessions on the test run (`task-30-live-world-report.md`, `task-30-live-record-report.md`) found 12 world and 8 record faults; the worst cost a Pokémon (a rival scene walked into with no stop). Two reviews checked the fixes against the engine source.
- **Cost if wrong / revisit when:** a battle trigger behind a variable stops every crossing until round 5 reads variables; areas behind unplaced gates read late (safe).
- **Refs:** commits 31fce28 … e908042, 5235aa0 … d5ebbde, 58aeaf3 … 3764d04, 9e503fd, 3abc5e5, e90d61a, be43b1a; reports under `.superpowers/sdd/2026-11-23-fix-round-4-record-and-world/`.

### D-202 · 2026-11-29 · Round 5's plan and the ROM survey's corrections
- **By:** claude (under D-186)
- **Scope:** general; rom:seaglass-3.0-b9f4d332 for the measurements
- **Decision:**
  1. Round 5's plan (`docs/superpowers/plans/2026-11-24-fix-round-5-gates-and-rom-independence.md`, 29 tasks) is accepted with its 16 proposed rulings; the ROM survey (Task 1) overrides it where they differ.
  2. The game's variables are found from the ROM's own code (the constant shared by the variable functions next to the special-variable table); the finder refuses when the structure is not unique; the public engine's offset is never a fallback (it is wrong for this hack). A variable that can not be read is `None`, never 0.
  3. A graph edge that exists only behind a variable stores its condition as paths of variable, flag and item checks (`var_when`); any condition the extractor can not carry (a special's result, another kind of check, a variable changed before its compare) makes the edge's state unknown.
  4. Bosses: gym leaders by the script that gives a badge; the Elite Four and the Champion by the hall-of-fame map's script facts; team bosses by trainer class ids in the per-ROM profile (no script fact exists); rivals by the starter compare in their script. No Trick Room trainer and no story partner battle exist on this ROM: those live checks are dropped, and `choose_party` stays gated.
  5. Field moves on this ROM need the badge and the HM in the bag (no party check in the game); the rule is named `hm_in_bag`.
  6. A trade is not a loan: the ROM's in-game trade table gives each traded Pokémon's fixed original-trainer id (all differ from the player's; own catches and gifts carry the player's id, measured live). A newcomer that matches a trade entry is judged as a gift; built in the round's fix wave.
  7. Engine constants kept in code name their engine version (`pipeline/rom/engine.py`); `nuz doctor` flags a profile on another engine; no tool refuses for it.
  8. A place name matches by whole words, the last word may be cut; several matches give the choice list.
- **Why:** the survey read the ROM and the engine source for each question the plan's writer had assumed from memory.
- **Cost if wrong / revisit when:** a hack whose code does not match the variable finder's structure gets no variable reads (today's careful behaviour stays).
- **Refs:** commits a0acde4, f14954f, de8690e, 20c6a82, 24d63cd, a05a26c, 09362d6, 4a12802; `.superpowers/sdd/2026-11-24-fix-round-5-gates-and-rom-independence/task-1-rom-survey.md`.

### D-203 · 2026-11-30 · Round 5's build: the rulings made while the tasks were built
- **By:** claude (under D-186)
- **Scope:** general; rom:seaglass-3.0-b9f4d332 for the per-ROM data
- **Decision:**
  1. **Bosses.** Team-boss trainer class ids are seeded by hand in the per-ROM profile with an evidence line (found by class name on this ROM); the plan's automatic seeding from vanilla class names is not built (the vanilla profile has no trainer data). Two rival entries with no map drop out of `bosses.json`.
  2. **Battle text.** Rules are built from the ROM's battle string table; English literals are the fallback, and a name containing "!" or "?" falls back too. Strings outside the table (evolution scene, party-menu switch refusals, "prevents switching") stay on fallback literals: finding them by English text is not allowed. The fled lines are matched page by page. A faint of one of our nicknames never counts as a foe's faint.
  3. **Unconfirmed phrases.** A weather, terrain or loaf phrase the ROM does not confirm leaves the field in every state it may be in: a foe row shows the largest numbers, ours the smallest; a foe move fails only if it fails in every state, ours if in any; on a loaf doubt the foe is assumed to act and ours to loaf. A terrain doubt reuses the row key `weather_uncertain`. A RAM weather counts only for the read right after it (`ram_read`); a read with no verified weather leaves the doubt open.
  4. **Battle prompts.** A yes/no is open when the battle script's current instruction is one of the ROM's four prompt commands (found from its command table) and its state byte reads 1; text is the fallback. The forfeit box (`endselectionscript`) is judged by text, so an A never answers yes to forfeiting. With an unread text printer, a box the script does not name waits; it is never pressed. A plain yes/no keeps the text's kind (`use_next`, `shift`), anything else stays `yes_no` and `answer_prompt` refuses it.
  5. **Screens.** The title and main menu are `screen: "title" | "main_menu"` while `mode` stays `unknown` (a new mode would bypass six guards).
  6. **Bench and field.** Pokémon are compared by personality and species; a switch to one that shares its personality with a fielded one (Shedinja beside Ninjask) is refused honestly ("not supported yet"). The actor's `began_in` reader stays (the recorder still writes it for `grind` starts).
  7. **Rotating gates.** Planned only with orientations read live; a plan difference after a press stops the walk (`gate_mismatch`), it does not replan; the search has a bound (`gates_search_limit`); unread orientations or a refused puzzle refuse (`gates_unread`). With no gate file at all, walks behave as before (refusing every walk on every map would be worse).
  8. **Place names.** A cut last word that fits exactly one place resolves.
  9. **Help.** The title is documented as a screen; the unknown-exp Exp. Candy refusal is documented on `use_item` only; the Seaglass cable-car line is left out of `pipeline/` help.
- **Why:** each was a choice the plan left open or got wrong; the task reports and reviews under the round's workspace give the evidence.
- **Cost if wrong / revisit when:** a hack that adds its own battle prompt command is read by text; a hack whose team bosses are unseeded has none until its profile is seeded; a hack that redraws strings outside the table falls back to English for those readers.
- **Refs:** commits f14954f … d5fb8bf (tasks 3 to 26 and 29); reports `task-*-report.md` under `.superpowers/sdd/2026-11-24-fix-round-5-gates-and-rom-independence/`.

### D-204 · 2026-11-30 · Round 5's whole-round review, fix wave and follow-up
- **By:** claude (under D-186)
- **Scope:** general; rom:seaglass-3.0-b9f4d332 for the data
- **Decision:**
  1. **Walks.** A press that only turns the player in place is retried, never called `overshot`. The planner never walks legs toward a ride the game is not offering now; an unread condition stays a doubt. A walk that ends on a current waits until the ride ends (`interrupted/carried`).
  2. **Trainer sight.** A trainer whose movement type has a range sees from every tile of that range, and `walk_to` re-reads trainers after each press. Sight stops at an object only on the player's own map: a live object whose template never moves, on a known compatible elevation (0 matches any; 15 is not treated as a wildcard). A map ahead's templates never block. Every doubt keeps the trainer. A single-trainer stop names a two-trainer tile further on; D-179 is unchanged.
  3. **Rules.** Old area ids are remapped once in `RulesEngine.ledger`, so the engine, the recap and `area_info` agree; a key that is itself a current area id is never renamed. A Pokémon whose OT id and species match an entry of the ROM's in-game trade table, given for the species the table asks, is a trade (judged by the gift rules), never a loan; the table is extracted (`trades.json`).
  4. **Extraction.** `world_graph` runs before `story`; when obstacle scripts disagree on a field move's badge, the latest badge wins. Mr. Briney's cottage ride is per-ROM data with `var_when [[flag 739 clear]]`: without the condition 22 areas read earlier (Slateport 5 to 0), which is unsafe.
  5. **Battle.** `answer_prompt("yes")` with the cursor read on NO presses nothing (`cursor_on_no`); "no" presses B. `battle_turn` run is refused when the odds read `blocked` (unknown odds still press RUN: the game's refusal costs no turn).
  6. **Data and dev.** `gTextPrinters` is 0x0203B540; `nuz dev heal-party` never heals a Pokémon dead by the rules.
  7. **Process.** The fix wave started before the second live session ended; its findings went to one follow-up batch under its own re-review. The last sight fix (9ca2e63) was checked by the controller, not by a reviewer.
- **Why:** three area reviews of the whole round (`final-review-*.md`), two live sessions and two re-reviews; each fix has a test that fails without it.
- **Cost if wrong / revisit when:** range-wide sight errs large (more stops on routes with walking trainers); the trade rule judges a trade only if the table was extracted (ROM `x` has none: trades read as loans).
- **Refs:** commits 4c168d5 … dea3b49 (fix wave), 3117d98 … 9ca2e63 (follow-up); `fix-wave-report.md`, `followup-report.md` and their re-reviews.

### D-205 · 2026-11-30 · Round 5's live checks; `choose_party` stays gated; the five rounds end
- **By:** claude (under D-186)
- **Scope:** general; rom:seaglass-3.0-b9f4d332
- **Decision:**
  1. Three live sessions on `run-live-checks-3`: this round's tools (9 PASS, 3 FAILED, 1 NOT REACHED), the items earlier rounds could not reach (9 PASS, 2 FAILED, 7 NOT REACHED), and a re-check of every fault fixed since (8 FIXED, 0 not fixed). Stand-ins accepted: the Fortree two-trainer double for the Weather Institute's; Wally's step-count call for a random Match Call (this save lacked flag 0x12F, which the game's call roll needs); Norman reached by marking the gym's trainers beaten.
  2. Task 28 is not built: this ROM has no story partner battle, so `choose_party` keeps its `not_live_checked` refusal on real runs.
  3. Left open (named in the live-run notes): a current crossing a map edge ends `interrupted/script_lock`; the Sky Pillar trip says `no_path` from the sea (the graph builds Route 131 from base layout 47, the game loads 319); a replacement Truant battler's first turn (safe side); the doubles preview's missing first-turn rows for our right seat; and the review Minors in the round's reports.
  4. With this round the five fix rounds after tides-04 (D-186) are complete; a real run starts again only when the user says so.
- **Why:** D-174, D-181, D-182: each round ends proven on a test run.
- **Cost if wrong / revisit when:** the not-reached checks (Trick Room, a full box, a real trade's OT id, the surf-bit poll) wait for a run that meets them.
- **Refs:** commit 67da041; `task-27a-live-report.md`, `task-27b-live-report.md`, `task-27c-live-recheck-report.md`.

### D-206 · 2026-11-30 · Fix round 6: scope and the user's rulings
- **By:** user (scope, the gift rule, no bike riding, design approved); claude (the plan)
- **Scope:** general; rom:seaglass-3.0-b9f4d332
- **Decision:**
  1. Round 6 fixes: our doubles seat with no moves read (item 321), unusable gifts, a current crossing a map edge (317), a live check of the sight fix 9ca2e63, Dive and cracked floors, a layout swapped on every path (319, Sky Pillar), and a live "reachable now" note for the first boat in `area_info`.
  2. **Unusable gifts (supersedes D-202 4's `unusable_fielded_forced`):** a gift marked unusable (D-177) that lands in the party gets a note to box it now, repeated by `team` and `get_state` while it stays; if the game still forces one out because only unusable gifts are left, the run ends as a white-out.
  3. **Bike riding is not built.** Cracked floors become a `bike` gate so walks never step on one. On this ROM nothing the story needs is behind a bike gate (research: only two Safari Zone rooms are lost).
  4. The first boat's static segment stays the safe late value; no variable-chain solver.
- **Why:** the round 5 report's open items; research `.superpowers/sdd/2026-11-30-fix-round-6/research.md` showed Dive blocks the 8th gym (Juan), Shelly and Archie, and that a static open of the first boat would read 42 areas too early.
- **Alternatives:** keep today's gift rule (the user decides each forced case); build Mach and Acro riding (large, for TM22 and a Calcium).
- **Cost if wrong / revisit when:** a hack whose story needs the bike needs riding built; a player who keeps an unusable gift in the party risks the run by the rule.
- **Refs:** `docs/superpowers/specs/2026-11-30-fix-round-6-design.md`, `docs/superpowers/plans/2026-11-30-fix-round-6.md`.

### D-207 · 2026-11-30 · The Mach Bike is a story need on Seaglass: ride it (supersedes D-206 3 in part)
- **By:** user ("Mach Bike only"); claude (the task)
- **Scope:** general; rom:seaglass-3.0-b9f4d332
- **Decision:** round 6 gains Task 7b: `travel_to` rides the Mach Bike over cracked floors and muddy slopes, with the `bike` gate split into `mach` and `acro`. The Acro Bike stays not built. Cracked floors stay a gate on foot (D-206 3).
- **Why:** Task 5's re-extract (commit ae0fb1e): Juan's gym door needs var 0x405E = 5, set only by the coord trigger at Sky Pillar's top (24.85 (14,9)); the climb crosses cracked floors on 24.80, 24.82 and 24.85, and the clean layouts the game swaps in still have 5 cracked tiles on 24.82. Without riding, a real run stalls before the 8th gym. D-206's research missed it because cracked floors were not modelled then.
- **Alternatives:** full Mach and Acro riding (Acro opens only optional areas here); no riding (the run stalls).
- **Cost if wrong / revisit when:** a hack whose story needs the Acro Bike needs it built.
- **Refs:** `docs/superpowers/plans/2026-11-30-fix-round-6.md` Task 7b; `.superpowers/sdd/2026-11-30-fix-round-6/task-5-report.md`.

### D-208 · 2026-11-30 · Sky Pillar's climb is the user's, by hand; the tools ride straight lines only
- **By:** user ("You climb it by hand"); claude (the ruling on Task 7c)
- **Scope:** general; rom:seaglass-3.0-b9f4d332
- **Decision:** `travel_to` rides the Mach Bike on straight lines only (Task 7b: a two-step run-up, the line ends against a wall or a map side with no connection, never on a door or warp). Sky Pillar's climb is handed to the user like a puzzle: the player calls `ask_user` when `travel_to` stops at a `mach` gate with no ride line, the user rides it in mGBA, and the agent carries on. Task 7c (falls) is dropped.
- **Why:** Task 7b's fix round counted ride lines on the 114 `mach` edges: 16 usable. Sky Pillar's floors are one-tile islands between cracked strips; crossing them needs full-speed turns pressed inside a 4-frame window at a tile centre (1.9.3 `bike.c`, `CrackedFloorPerStepCallback`), plus a deliberate fall on 24.82. The Python bridge cannot promise that timing.
- **Alternatives:** a frame-exact riding routine in the Lua script with a turn planner and falls (large, timing unproven); leaving the climb open.
- **Cost if wrong / revisit when:** each run needs the user once at Sky Pillar; build the Lua routine if that becomes a burden or another hack needs turns.
- **Refs:** `.superpowers/sdd/2026-11-30-fix-round-6/task-7b-report.md` (fix section); commits 91e54d9, be2441e.

### D-209 · 2026-11-30 · An unusable gift sent out at a battle's start fights; it is boxed right after
- **By:** user ("Continue the battle to the end, can use the gift. But after that need to box it immediately"); claude (how the tools carry it out)
- **Scope:** general
- **Decision:**
  1. When an unusable gift (D-177) is on the field at a battle's start (a doubles right seat, or the lead after the others were deposited), the battle goes on and the gift may act. A rule note records it; the run does not end.
  2. After that battle, every result says to box it now, and the tools that start a battle on purpose (`find_encounter`, `fish`, `grind`, `travel_to`/`walk_to` with `fight_trainers`) are refused until it is deposited. Walking to a PC and `pc_deposit` stay allowed.
  3. D-206 2 stands for the forced case: when only unusable gifts are left and the game demands one, the run ends, as a white-out under the run's own white-out rule. At a wild battle's "Use next Pokémon?" with only unusable gifts left, `answer_prompt("yes")` is refused and the player is told to answer no and flee.
- **Why:** the whole-round review of round 6 found the battle-start case unhandled (the gift fought unnoticed) and the forced run end not gated on the white-out rule.
- **Cost if wrong / revisit when:** a player who keeps an unusable gift in the party gets battle tools refused until it is boxed.
- **Refs:** `.superpowers/sdd/2026-11-30-fix-round-6/final-review-battle-rules.md`.

### D-210 · 2026-11-30 · Round 6 build rulings
- **By:** claude (controller and implementers, under the plan the user approved)
- **Scope:** general; rom:seaglass-3.0-b9f4d332
- **Decision:**
  1. **Doubles:** our battler with no moves read takes moves and PP from the party mon matched by personality, in one shared place used by the preview and `battle_turn`; the ability is not filled.
  2. **Currents:** a silent lock read right after a carried step is part of the ride (bounded by `CARRY_READS`); a real silent lock there now reads `still_moving` with a hint, not `script_lock`.
  3. **Cracked floors and holes:** a cracked floor (0xD2) is a wall on foot everywhere; a hole (0x66) is a wall for any path through it, but a hole named as `walk_to`'s own goal may still be stepped on (round 5's deliberate drop); `step` is as in round 5.
  4. **Layouts:** a map whose every map-script path runs `setmaplayoutindex L` is built from L, stored once in `graph.notes["layouts"]` for graph and travel. `nuz extract --only` rewrites the extraction report from the steps that ran only; until fixed, a full extract is run before committing data.
  5. **Dive:** dive and emerge edges follow 1.9.3's tile rule (diveable surface tile on a map with a dive connection; any underwater tile that allows surfacing). `setdivewarp` is counted from every map-script type (the ROM uses ON_RESUME; the engine keeps the target until the next warp). An underwater map is one floor kind. Four underwater areas over ocean water lose their reach (nothing in them). A Dive or other field-move "yes" is given only when the open prompt's own text names the move. A battle started on seaweed is logged as a water encounter.
  6. **Mach Bike:** the `bike` gate is split into `mach` and `acro`. A ride is a straight dash with a two-step run-up (1.9.3 `bike.c`, `CrackedFloorPerStepCallback`) ending against a wall or an unconnected map side, never on a door or warp; trainers' sight, triggers and objects are kept off the line. Until the bike bits are measured, every ride stops with `bike_state_unverified`. `walk_to` gets off the bike before walking.
  7. **Unusable gifts:** the forced run end follows `rules.whiteout` and the partner rule, gated on the switch having happened; otherwise the `unusable_fielded_forced` note. D-209's refusals cover `step` with `fight_trainers` too. Warnings follow `static_and_gift_count`.
  8. **`area_info` `reachable_now`:** shown only when a var-gated way holding now makes the difference by the current segment; it says "may be offered" while the ride's check flags are not known set; not on event-only or used areas.
- **Why:** the per-task reviews, the two whole-round reviews and the fix wave of round 6.
- **Cost if wrong / revisit when:** each is checked in the round 6 live session; the dash rules and the underwater and bike bits are unmeasured until then.
- **Refs:** commits 85e71bf … 86e7359; `.superpowers/sdd/2026-11-30-fix-round-6/` reports and reviews.

### D-211 · 2026-11-30 · Round 6's live checks and live fixes; measured bits
- **By:** claude (live agents on `run-live-checks-3`, controller rulings)
- **Scope:** general; rom:seaglass-3.0-b9f4d332
- **Decision:**
  1. Measured on this ROM (`gPlayerAvatar` 0x0200588C, commit 164aad8): underwater bit 0x10, Mach Bike bit 0x02, bike frame counter at +0x0A (bike speed seen at +0x0B, not stored).
  2. Live fixes (d9de2de): emerging presses B on an underwater map (1.9.3 `ProcessPlayerFieldInput`), still answering yes only to the Dive prompt; getting off the bike picks the bag entry whose ROM function is USE's (WALK while riding; no game text in code); a ride's start never sits on a warp, and a map change on the walk there ends `interrupted/map_changed`; the guide says a building's floors the tools cannot reach are an `ask_user` puzzle (D-208).
  3. Live results: doubles opener, unusable-gift warnings, currents over a map edge, the round 5 sight fix, cracked floors, the first-boat note, dives both ways (Sootopolis and Seafloor Cavern by `travel_to` alone), straight Mach rides with the two-step run-up (Route 115 slope, Granite Cave slope and cracked floor) and getting off: all pass. Open: the Sky Pillar door stop's text (live-run note 326).
- **Why:** D-174, D-181, D-182: each round ends proven on a test run.
- **Cost if wrong / revisit when:** the not-reached checks (live-run note 328) wait for a run that meets them.
- **Refs:** `task-9-live-report.md`, `task-9b-live-recheck-report.md`, `live-fix-report.md`; commits 164aad8, d9de2de.

### D-212 · 2026-11-30 · live-fixes merged into main; live-play handover
- **By:** user (merge asked after the ROM-independence check), claude (the handover's content)
- **Scope:** general
- **Decision:**
  1. `live-fixes` (fix rounds 1 to 6 after tides-04, D-142 to D-211) is merged into `main` locally with a merge commit (8a509c4). Suite on the merged tree: 3585 passed. Not pushed.
  2. Checked before the merge: `pipeline/` holds no Seaglass maps, flags, variables, trainers or story logic; per-ROM facts are read from `roms/<rom-id>/`. The tools do assume the pokeemerald-expansion 1.9.3 engine and English game text (menu word "USE", move names in prompts, a Route 101 sanity check in the encounter extract).
  3. `docs/handover-live-play.md` holds the method, guardrails, lessons and open items for the next real run (tides-05), so a fresh session can start from it; CLAUDE.md points to it.
- **Why:** the user wants to start live play in a fresh session.
- **Cost if wrong / revisit when:** the handover goes stale as play goes on: update it at the end of each play session or fix round.
- **Refs:** `docs/handover-live-play.md`; merge 8a509c4.

### D-213 · 2026-11-30 · tides-05 setup: main checkout, player intro, live commentary
- **By:** user (fresh real run, the player agent plays the intro, a commentator voice), claude (the setup)
- **Scope:** general
- **Decision:**
  1. tides-05 (story `tides`, attempt 5) is played from the main checkout, like tides-01 to tides-04: the `nuz` MCP server runs there and reads that checkout's `.nuz/session.json` and `roms/`. A first try from the worktree failed (the server saw no active run; no button pressed). Fixes and notes go on the branch `claude/live-run-commentary-44664c` (cut from `main` at 5dda18c); the live server only runs them after a merge into the main checkout and a reconnect.
  2. The Opus player plays the intro (NEW GAME, Model 1, name Marin, the starter) through `look` and `press_buttons`, as `help("new_game")` describes.
  3. The player is also a live-stream commentator: it explains its decisions as it makes them with `narrate` (story lines, `mood`), for the log and the comic writer. This is a per-run request, so it goes in the stretch prompt, not `pipeline/guide.py`; the guide already asks for narrated story moments.
- **Why:** the user asked for a fresh run played as a real run, with commentary on the decisions.
- **Cost if wrong / revisit when:** if every run should be commented, move the habit into the guide. A code fix made mid-run does not reach play until the user merges it and reconnects `nuz`.
- **Refs:** main checkout `roms/seaglass-3.0-b9f4d332/runs/tides-05/`.

### D-214 · 2026-11-30 · The player's lessons board: one git-ignored file per ROM
- **By:** user
- **Scope:** general
- **Decision:** The player's lessons from its mistakes, carried from run to run, live in `roms/<rom-id>/player-lessons.md`, git-ignored (`roms/*/player-lessons.md`). The controller pastes it into each stretch prompt and appends the lessons each player reports. The tools, the guide and the wiki do not read it; players do not write these lessons to the wiki (`narrate(rom=True)`).
- **Why:** the user wants the player to learn across runs, but the board is the agent's scratch board, not pipeline data.
- **Cost if wrong / revisit when:** the file is in no git history; losing it loses the lessons.
- **Refs:** `.gitignore`.

### D-215 · 2026-12-01 · Town names match by a unique prefix
- **By:** claude (user approved the fix round)
- **Scope:** general
- **Decision:** `heal_at_center(town=)`, `buy(town=)` and `travel_to("<town> pokemon center"/"mart")` resolve a town through one helper, `match_towns`: an exact name wins, else a unique case-insensitive prefix ("Dewford" → "Dewford Town"); several matches are refused with `candidates`, never guessed.
- **Why:** live-run note 349: "Dewford" failed `bad_target` and cost the player calls.
- **Cost if wrong / revisit when:** a prefix shared by two towns now refuses where it used to fail anyway; revisit if word matches (not only prefixes) are wanted.
- **Refs:** `pipeline/exec/travel.py` `match_towns`, `tests/test_town_match.py`, note 349

### D-216 · 2026-12-01 · Doubled arrow warps: drop the unreachable back warp's edge
- **By:** claude (user approved the fix round)
- **Scope:** general
- **Decision:** `build_graph_from_sources` skips an arrow warp whose tile one step against its arrow is a warp with the same arrow and the same destination map (counted as a graph note). The region fill is unchanged, so node ids and `REGION_RULES` stay.
- **Why:** live-run note 336: Petalburg Woods (24.11) has (14,4)/(15,4) behind (14,5)/(15,5); the graph's first edge was the back warp, which `plan_path` can never reach (pressing the arrow on the front warp fires it), so `travel_to` failed `unreachable`. Splitting the region instead would strand arrivals on the back tile.
- **Cost if wrong / revisit when:** looks one tile back only (a third stacked warp, or a back tile reachable from the side, is not handled). Seaglass: only 24.11 affected (2 edges). Needs `uv run python -m pipeline.cli extract <rom> --only world_graph` to reach a stored graph.
- **Refs:** `pipeline/world/graph.py`, `tests/test_world_graph.py`, note 336

### D-217 · 2026-12-01 · An open PokéNav is reported, not driven
- **By:** user (ruling: report it and point to press_buttons; no tool drives the PokéNav)
- **Scope:** general
- **Decision:** a callback2 matching `profile.mode_signatures["pokenav"]` gives `screen: "pokenav"`; `Recorder.around` refuses every act tool but `press_buttons` with `failed/pokenav_open` and a hint (nothing pressed). The signature comes from a new extra-only discovery step, `nuz discover <rom> --only pokenav`, run with the PokéNav held open (no address is guessed). Until a profile has it, the PokéNav reads as before (mode unknown).
- **Why:** live-run note 344: after Devon Corp the forced Match Call cost ~7 calls of misleading results (`choice_prompt` with no text, `not_in_overworld`, `script_lock`). The PokéNav is a special case: reporting it gives the player clarity without game logic in the tools.
- **Cost if wrong / revisit when:** needs a live discovery per ROM; if the forced post-Devon call runs under a different callback2 than START → POKéNAV, it needs a second signature. The start-menu misreads (`advance_dialog` empty choice_prompt, `buy` not_in_overworld) are not changed.
- **Refs:** `pipeline/rom/discover/pokenav.py`, `pipeline/state/reader.py`, `pipeline/run/recorder.py`, tests `test_discover_pokenav.py`, note 344

### D-218 · 2026-12-01 · Walk refusals name the open post-battle prompt; fight_trainers seeks no one
- **By:** claude (user approved the fix round)
- **Scope:** general
- **Decision:** `Executor._not_walkable` (behind walk_to, travel_to, step, the field, PC, mart and fishing tools) names an open learn-move prompt (with mon and move when known; answered by `learn_move`) or an evolution scene (answered by `battle_turn({"evolution": ...})`) instead of "a battle is open"; an evolution scene outside battle mode is now `interrupted/battle`, not `failed/not_in_overworld`. Docs: `fight_trainers=True` never goes looking for trainers (walk_to a tile one sees to fight it), and `on_path` lists every trainer that could see the way (a superset).
- **Why:** live-run notes 347 (travel_to misnamed an open learn-move prompt) and 337 (the player expected fight_trainers to seek trainers out).
- **Cost if wrong / revisit when:** the evolution-scene check outside battle mode is not yet seen live.
- **Refs:** `pipeline/exec/executor.py`, `pipeline/guide.py`, `pipeline/mcp_server.py`, `tests/test_executor.py`, notes 337, 347

### D-219 · 2026-12-01 · A name shared by several species, areas, items or boxes is refused, with ids
- **By:** claude (user approved the fix round)
- **Scope:** general
- **Decision:** the shared lookup (`pipeline/nuzlocke/lookups.py` `_find`/`_unknown`) refuses a name (or a prefix hitting only such a name) that belongs to several keys: "'X' names more than one <kind>; pass an id", listing every match as "Name (label)": species "id, T1/T2" (mono-type once), areas their id, items their id, boxes their index. Suggestions for shared names are labelled so none repeat. No form is picked as a default.
- **Why:** live-run note 350: `species_info("Vulpix")` said "unknown species" and suggested "Vulpix" twice (ids 37 and 961). A default form would be a guess, wrong when the player means the regional one.
- **Cost if wrong / revisit when:** one extra call when the player means the common form; forms with the same name and types (Seaglass's ~10 Pikachu) differ only by id.
- **Refs:** `pipeline/nuzlocke/lookups.py`, `tests/test_lookups_shared_names.py`, note 350

### D-220 · 2026-12-01 · battle_preview shows move locks; Encore and Disable held until the game's end line
- **By:** user (ruling: the preview must show a locked-in status for the player to decide)
- **Scope:** general
- **Decision:** a shared helper `move_lock(mon, cond, side, opp_mon)` (`pipeline/battle/condition_rules.py`) names what limits our active Pokémon's moves: forced (two-turn move, Bide, rampage, Uproar, Encore, Choice lock, with the move and turns left when known), recharging, or blocked moves (Disable, Taunt, Torment, Imprison, Heal Block, Throat Chop, Gravity). `battle_preview` adds it as a top-level `lock` and marks our other rows `blocked`. The conditions tracker keeps Encore and Disable (Gen 3: 3-6 and 2-5 turns) at "≈1" past their countdown until the game prints their end line, a switch or a faint.
- **Why:** live-run note 352: Encore was detected but dropped one turn early (Gen 9 length 3), so the preview offered Morning Sun while the game forced Gust.
- **Cost if wrong / revisit when:** a missed end line leaves the lock shown as "≈1" (in doubles `orders.py` would refuse a legal move until a switch). Charging turns (Solar Beam) are not tracked.
- **Refs:** `pipeline/battle/conditions.py`, `condition_rules.py`, `preview.py`, `tests/test_move_lock.py`, note 352

### D-221 · 2026-12-01 · An open start menu is reported as a menu; act tools refuse with menu_open
- **By:** user (ruling: every tool must report the game's state correctly; investigate and fix the start-menu misreads)
- **Scope:** general
- **Decision:** `mark_start_menu` (`pipeline/exec/menus.py`) marks a read as the start menu when it shows dialogue with a prompt open and `menus.screen()` says start_menu; every state summary shows `mode: "menu", menu: "start"`. `Recorder.around` refuses every act tool but `press_buttons` with `failed/menu_open` (hint: press B, then call again), as for the PokéNav (D-217); a dialogue loop that meets it stops `interrupted/menu_open`. The tools refuse rather than press B themselves: one check covers all tools and no press happens that the call didn't ask for.
- **Why:** live-run note 344: with the start menu open, `advance_dialog` said `choice_prompt` with no text, walks and `buy` said `not_in_overworld`, and `choose` moved the menu cursor and pressed A (opening a menu entry).
- **Cost if wrong / revisit when:** one extra `press_buttons` call for the player; reads that show a field prompt pay 2-3 more bridge reads. Not yet seen live. Known gap: the menu's clock text can join the hint's pages (xfail test, fix pending).
- **Refs:** `pipeline/exec/menus.py`, `pipeline/state/reader.py`, `pipeline/run/recorder.py`, `pipeline/exec/dialogue.py`, `tests/test_start_menu.py`, note 344

### D-222 · 2026-12-01 · grind hands the open battle to the player when the lead is crippled
- **By:** user (rulings 2026-12-01: stop on stored Bide only; can't escape → hand over; any status or a stat at -4 or lower → hand over; any move lock, by the foe or a Choice item → hand over; the player finishes the battle and calls grind again)
- **Scope:** general
- **Decision:** inside a battle `grind` stops (`interrupted/<reason>`, the battle left open, nothing more pressed) on: `bide_stored` (the foe's Bide has stored damage; a foe that only knows Bide is no longer a danger row), `trapped` (`preview.run.blocked`), `move_locked` (`preview.lock`, D-220, including the lead's own Choice/rampage/recharge), `status` (any major status on the lead), `stat_drop` (any stage of the lead ≤ -4). Between battles a lead with any status is refused before a battle. An evolution stop names the prompt and `battle_turn({"evolution": ...})`. The existing one_shot/danger stop stays and wins on the same turn.
- **Why:** live-run notes 340 (grind kept attacking with a paralysed, -6 Attack lead), 351 (a Bide false alarm, yet Shuckle's Wrap and Encore ran inside a grind) and 353 (an evolution stop read as mode unknown).
- **Cost if wrong / revisit when:** stored Bide damage is approximated by the HP the foe lost (gBideDmg is not read); errs toward stopping. Grinding with Thrash/Outrage/Hyper Beam or a Choice item stops after one use. Not yet seen live.
- **Refs:** `pipeline/exec/grind.py`, `pipeline/guide.py`, `tests/test_grind.py`, notes 340, 351, 353

### D-223 · 2026-12-01 · Review fixes: the start menu by its full list; screen evidence for learn prompts; Bide baseline at first sight
- **By:** claude (from the batch review; user approved the fix round)
- **Scope:** general
- **Decision:** (1) `MenuDriver.screen()` calls a locked field the start menu only when the decoded `sStartMenuActions` list also ends with the profile's last `start_menu_entries` (OPTION on Seaglass); without that data it never says start menu. Supersedes the start-menu test inside D-221. (2) `_not_walkable` names a learn-move prompt only when its text is on screen; `_pending_learn` adds the detail only. (3) grind's `bide_stored` baseline is the foe HP on the first turn Bide is seen, not the turn before (refines D-222).
- **Why:** `sStartMenuActions` is static and never cleared, so any later multichoice with ≥3 entries (and a yes/no before the Pokédex) read as the start menu and D-221 would refuse `choose` there; a stale `_pending_learn` misnamed a new battle; a faster lead's hit on Bide's first turn read as stored damage (the false alarm the user ruled out).
- **Cost if wrong / revisit when:** a multichoice exactly as long as the start menu whose stale list ends in its last entry would still match (closing that needs the start menu's window id, a new discovery field). Live checks pending.
- **Refs:** `pipeline/exec/menus.py`, `executor.py`, `grind.py`; tests in `test_menus.py`, `test_executor.py`, `test_grind.py`

### D-224 · 2026-12-01 · rom:seaglass-3.0-b9f4d332: PokéNav callback2 discovered live; the object reader is right
- **By:** claude (live checks on run-live-checks-3, user approved the fix round)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** `mode_signatures.pokenav = 0x081CE291` (CB2 of the PokéNav), stable over 60 reads; the same value on the main menu, the Match Call list and a live call to Mr. Stone, so one signature covers the forced post-Devon call (D-217). No object-reader change for notes 345/356/322: the 16 gObjectEvents slots in Briney's cottage, the Shipyard and Route 110 had the right map, no duplicate ids and no stale slots (only the invisible follower, id 254, already filtered). 345 was two wandering NPCs (movement types 50/51) moving between calls; 356's `live: false` meant "not spawned yet" (outside the camera's spawn window), not a ghost.
- **Why:** live-run notes 344, 345, 356; the 345 fix waited for this check (user ruling).
- **Cost if wrong / revisit when:** 322 (tides-04) did not reproduce under tides-05's story state. `live: false` still reads as "absent"; a clearer label is a separate fix.
- **Refs:** `roms/seaglass-3.0-b9f4d332/profile.json`, `profile_report.md`, `discovery.json`; driver in the session scratchpad

### D-225 · 2026-12-01 · press_buttons reports the start menu; objects say when they are not spawned yet or wander
- **By:** claude (from the live checks; user ruling: every tool reports state correctly)
- **Scope:** general
- **Decision:** `press_buttons` returns its state through `mark_start_menu`, like get_state (D-221). `get_state(detail=True)` objects add `spawned: false` to every `live: false` object (the game has not spawned it yet: shown at its map spot) and `wanders: true` for ROM movement types in `RANGED_TYPES` (its `at` is a snapshot). Existing keys stay.
- **Why:** live checks (D-224): `press_buttons` said dialogue while get_state said start menu; notes 345 (wandering NPCs read as misplaced) and 356 (`live: false` read as a ghost).
- **Cost if wrong / revisit when:** an object a script removes without its flag would read as "not spawned yet" (the old text allowed "removed"); none seen.
- **Refs:** `pipeline/mcp_server.py`, `pipeline/exec/executor.py`, `pipeline/guide.py`, tests in `test_mcp_tools.py`, `test_executor.py`

### D-226 · 2026-12-01 · Story-log fixes from the content session: PC catches' gender, item effects, branched evolutions
- **By:** claude (requested by the content session; user approved the backfill)
- **Scope:** general
- **Decision:** (1) `Recorder._look_of` gives a catch or gift sent straight to the PC its gender from its personality and species (`_gender`, the species' gender ratio); shiny stays unknown (needs the trainer id). (2) A battle item's `effect` is read from the first page where the target's HP or status changed after "You used X!" (`ItemMixin._watch_items`), not at the end of the call, which included the foe's move. (3) Every non-cancel `evolution` event names the species reached (`to` from `to_species`); a branched evolution (Wurmple) used to leave `to` null. tides-05's existing `cast.json` gets its PC catches' genders backfilled once at a stretch boundary (the event log stays append-only).
- **Why:** the content session read tides-05: Urchin (Nidoran♀) and other box catches had `gender: null`; e001694's Potion logged hp [17, 17] (healed to 35, hit back to 17 the same turn); e000988 Wurmple → Silcoon had `to: null`.
- **Cost if wrong / revisit when:** the item watch needs a page between the item and the foe's move (an unread page leaves the end-of-call values); live check pending for benched targets, status cures and doubles.
- **Refs:** `pipeline/run/recorder.py`, `pipeline/battle/use_item.py`, `actor.py`, `doubles.py`; tests `test_cast.py`, `test_run_recorder.py`, `test_battle_item_watch.py`

### D-227 · 2026-12-01 · cast.json fills a catch's missing gender at fold time (replaces the hand backfill in D-226)
- **By:** claude (user approved backfilling tides-05's genders)
- **Scope:** general
- **Decision:** `fold_cast`/`build_cast`/`write_cast` take `gender_of(personality, species)`; a catch or gift member with no gender gets it from its personality and the species' gender ratio, and "gender" leaves `unknown` (genderless stays null, known). The recorder passes it, so any run's cast.json is repaired on its next write; tides-05's is rewritten once offline from its full log. Supersedes D-226's one-off cast.json backfill.
- **Why:** cast.json is rebuilt from the whole log after a restart (`_cast_members` None), and the append-only log keeps `gender: null` for old PC catches, so a hand edit would be overwritten.
- **Refs:** `pipeline/run/cast.py`, `pipeline/run/recorder.py`, `tests/test_cast.py`

### D-228 · 2026-12-01 · Stretch 7 faults: doubles KOs and misses, the battle forget screen, two trainers in a row, turn-1 moves, narrate's limit
- **By:** claude (user asked to investigate and fix the new faults)
- **Scope:** general
- **Decision:** (354, 368) the doubles hit tracker records a faint by seat + personality, so a trainer's second same-personality copy (two Minuns, two Spindas) gets its KO attributed. (371) a move record with no target from HP or text takes the order's pick for that turn, redirected to the partner when the pick fainted (expansion 1.9.3 `HandleAction_UseMove`), so a redirected miss names its target. (369) `calibrate_cursor` accepts several bytes that follow the forget cursor (the battle forget screen has two) by keeping those that start on the opening row, then an exact copy; otherwise it refuses as before. (370) no walk change: the stop already came before the trainers' sight; the two-trainer hint now says a trainer facing away gives two battles in a row with no turn on the field between (party_order can't run there; a switch in battle can). (372) at a doubles action menu a seat that reads no moves (party fallback included) is re-read every 10 frames, up to 120, pressing nothing. (374) the `bad_text` refusal names the 400-character note limit and the text's length.
- **Why:** tides-05 stretch 7 notes 368-374 and stretch 5's 354, with causes read from the log.
- **Cost if wrong / revisit when:** 369's second byte and 372's race window (120 frames) are inferred, not measured: live check at the next in-battle move learn and trainer double.
- **Refs:** `pipeline/battle/hits_doubles.py`, `doubles.py`, `learn.py`, `pipeline/exec/items.py`, `executor.py`, `guide.py`, `pipeline/run/recorder.py`; tests `test_hits_doubles_copies.py`, `test_hits_doubles_aims.py`, `test_actor_learn.py`, `test_field_learn_move.py`, `test_trainer_sight.py`, `test_doubles_settle.py`, `test_ask.py`

### D-229 · 2026-12-01 · Rollout-style chains: assume the max only for a known reason
- **By:** user (ruling: assuming max damage when the hit count is unknown is fine for safety, but only when the tool knows why it is unknown)
- **Scope:** general
- **Decision:** the conditions tracker keeps each battler's chain (side + name) as well as the side's; `FieldState.pair()` reads it, so doubles know each foe's streak (a battler with no use yet starts at x1). An unknown streak keeps the top step (x16) and the row says why (`streak_why`): no battle text read, a restart with no log, an incomplete replayed log, two battlers sharing a name, an unread name. Boss matchups start each fight at x1 + `grows_to`.
- **Why:** live-run note 373: every doubles preview showed x16 for foe Rollout from turn 1 (the streak was per side and `pair()` dropped it).
- **Refs:** `pipeline/battle/conditions.py`, `state.py`, `preview.py`, `power_rules.py`, `matchup.py`, `actor.py`, `tests/test_preview_rollout_streak.py`, note 373

### D-230 · 2026-12-01 · Codex repo review (920b7e9): what was taken
- **By:** user (rulings on each finding)
- **Scope:** general
- **Decision:** fixed: #2 a refused or no-progress call never evicts a kept checkpoint (prune to five before saving; up to six on disk); #3 `nuz discover` refuses when the emulator's game (header, then ROM bytes) is not the requested ROM, and the MCP server rebuilds its context when `.nuz/session.json` changes (run or emulator switch), except while a battle is open; #5 `start` refuses a run id without run.json before creating anything, suggesting close run ids and `nuz new-run`; #6 README slots and boxes count from 0, nickname examples. Not fixed by user ruling: #1 recovery leaving the rules ledger ahead (restores are rare and checked by hand against the ledger); #4 the Gen 9 damage calculator (the calc supports all generations; Gen 9 is the documented, correct choice for Seaglass).
- **Refs:** `pipeline/run/saves.py`, `pipeline/rom/discover/runner.py`, `pipeline/mcp_server.py`, `pipeline/launch/launch.py`, `README.md`; tests `test_run_saves.py`, `test_recorder_checkpoints.py`, `test_discover_rom_check.py`, `test_mcp_session_switch.py`, `test_launch.py`

### D-231 · 2026-12-01 · Review fixes for D-228/D-229: twins stay unknown, every cursor byte must agree, no stale or redirected aim
- **By:** claude (from the batch review; user approved the fix round)
- **Scope:** general
- **Decision:** (1) a name seen on both seats of one side stays a twin for the rest of the battle (`Conditions.twins`, recorded by the actor's `_tracked`): its chain stays unknown with the shared-name reason after one twin faints, never x1 (refines D-229). (2) `calibrate_cursor` returns every surviving candidate byte; the battle forget screen and the TM path require all of them to read the target slot before A, else `menu_desync` with no A (refines D-228's 369). (3) `_enter_move` clears a seat's aim before a new order; `_aimed` leaves a miss's target unknown when Follow Me / Rage Powder was used this turn or a Lightning Rod / Storm Drain holder meets an Electric / Water move (refines D-228's 371). Not changed: a mid-battle mGBA restart keeps the old battle state until that battle closes (not a regression; recoveries restart outside battles).
- **Why:** the batch review found a regression (a twin's faint reset the survivor's Rollout to x1, understating damage) and two risks (an unchecked lower-address byte could forget the wrong move; a stale or redirected pick could name the wrong miss target).
- **Refs:** `pipeline/battle/conditions.py`, `actor.py`, `learn.py`, `doubles.py`, `hits_doubles.py`, `pipeline/exec/items.py`; tests `test_preview_rollout_streak.py`, `test_actor_learn.py`, `test_field_learn_move.py`, `test_hits_doubles_aims.py`

### D-232 · 2026-12-01 · Seaglass's soft level cap is player knowledge, not code
- **By:** user (ruling relayed by the content session)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** Seaglass 3.0's level cap is soft (`hack_features.yaml` `level_caps.kind: soft`): at the next leader's
  top level the game halves exp (then cuts it more) but never stops a level-up; only Rare Candy is refused. This goes
  in the player's notes (the lessons board), not the tools: a Pokémon at the cap must not take part in a KO or hold
  the Exp. Share unless the player accepts it going over the cap and being benched.
- **Why:** tides-05: Sonar at Lv33 (cap), ~100 exp short, took 187 halved exp from a Wailmer and reached 34 (e008504,
  e008528, over_cap e008532), was benched and missed Winona, where the run was lost; Undertow the same at Flannery
  (e006185). The player blamed an exp split; there is none (exp is never split between battlers).
- **Cost if wrong / revisit when:** a ROM whose cap is hard; the preview's `exp_over_cap` already names who one KO
  pushes over (its at-cap halving needs the cap in `proven_caps`, see the 393 fix).
- **Refs:** docs/live-run-notes.md 393; roms/seaglass-3.0-b9f4d332/player-lessons.md (git-ignored)

### D-233 · 2026-12-01 · Doubles observe each text page once, from forward-only reads (382/387)
- **By:** claude (user approved the fix round)
- **Scope:** general
- **Decision:** `_on_battle` no longer observes its own screen read in a double. `_double_stop`/`_on_double` read
  newer pages through `_fscreen`, and the older read was observed after them, so pages ran A B A B past the re-read
  check and were fed twice. `_fscreen` now also observes prompt pages and the "What will" page (the two things that
  observe did for doubles).
- **Why:** 25 of 72 doubles turns in tides-05 had it (0 singles): KOs with no attacker (e007351, e007358, and e005663,
  which D-228 had put down to shared personalities), duplicate level_ups, phantom hits, a sandstorm hit with hp_before
  92 over max 87 (e006498).
- **Cost if wrong / revisit when:** a doubles prompt or turn page missing from the logged lines.
- **Refs:** pipeline/battle/actor.py, pipeline/battle/doubles.py; live-run-notes 382, 387

### D-234 · 2026-12-01 · A spread move's second KO keeps its attacker (399)
- **By:** claude (user approved the fix round)
- **Scope:** general
- **Decision:** `FieldHitTracker` keeps the turn's last closed move hit. A faint with no open record for its position
  uses it when the move's ROM target bits (both foes / all others) reach that position and the attacker isn't that
  position; HP before and effectiveness stay unknown, not guessed.
- **Why:** e009162: Discharge KO'd Pidgeot and Pelipper; the per-target pages closed and cleared the volley before
  Pelipper fainted, so its KO had no move.
- **Refs:** pipeline/battle/hits_doubles.py; live-run-notes 399

### D-235 · 2026-12-01 · Battle moves stop at the first empty slot; the doubles settle waits for party-equal moves (391)
- **By:** claude (user approved the fix round)
- **Scope:** general
- **Decision:** moves are packed in-game, so an empty slot before a filled one is a torn read: `decode_battle_mon` now
  cuts at the gap (index = slot) instead of skipping it, which could shift `moves[order.move]` to the wrong move.
  `_settled_field` waits (up to 240 frames, was 120, no presses) until our seats' battle move ids equal the party
  mon's when that reads (Transformed excluded). The empty-moves warning says they are re-read on the next call.
- **Why:** Weather Institute tag double (stretch 11): a switched-in Whirlpool read no moves/ability after 120 frames;
  a partial list (Sonar: only Cross Poison) passed every check.
- **Cost if wrong / revisit when:** a Mimic user (moves legitimately differ from the party) idles the full window on
  every doubles call (`shortcut:` comment in `_whole`); ability/item still reading null after a switch-in is not
  addressed.
- **Refs:** pipeline/battle/state.py, pipeline/battle/doubles.py, pipeline/battle/preview_doubles.py; notes 391

### D-236 · 2026-12-01 · An evolution after a catch's nickname is driven and logged (385/386)
- **By:** claude (user approved the fix round)
- **Scope:** general
- **Decision:** the battle actor remembers it stopped at a catch's naming keyboard (`naming_open`); `nickname` then
  hands back to the actor (`after_naming`), which drives on like `answer_prompt` to `interrupted/evolution` (packet,
  allow/cancel, `learn_move` in the scene) or the battle's end. `battle_turn`'s evolution decision also identifies an
  "is evolving" scene no call stopped at. The recorder logs any party species change no tool logged as an
  `evolution` with `decision: None` (unknown: decision), and keeps the battle open while a post-catch evolution scene
  is held, so there is one battle_end.
- **Why:** tides-05: Mime Jr. → Mr. Mime and Electrike → Manectric after catches had no tool (press_buttons), no
  evolution or move_learned event, and cast.json kept the old species (`cast_out_of_step`).
- **Cost if wrong / revisit when:** a catch keyboard left by press_buttons keeps `naming_open` until the next actor
  call (a later gift/Egg naming could hand over); the net's memory of logged evolutions is in-memory only (a restart
  mid-evolution could log twice).
- **Refs:** pipeline/battle/actor.py, pipeline/exec/naming.py, pipeline/run/recorder.py, pipeline/guide.py; notes 385, 386

### D-237 · 2026-12-01 · battle_turn stops after every game turn; the game's turn counter is the turn clock (396)
- **By:** user (option A, with the discovery step)
- **Scope:** general
- **Decision:** a new discovery step (`nuz discover <rom> --only battle_turn`, test runs only, presses nothing: the
  turns are played while it reads) finds `gBattleResults.battleTurnCounter`: a byte outside gHeap that reads 0..3 at
  the action menus of turns 1-4 (the lowest candidate, all listed in the evidence; a conflict with a recorded address
  writes nothing). With it the drive loop runs `end_turn` at each counter change (not at the action menu) and stops
  with `done/turn` plus `locked` when our side holds a LOCKED status2 bit; `{"advance": true}` or `{"move": forced
  slot}` plays exactly one turn (a wrong slot is refused, nothing pressed). Doubles stop when no seat of ours can act.
  Without the symbol the old behaviour stays, and `turns_note` says so when one call played two or more of our moves.
- **Why:** tides-05 Winona: Rollout ran 3 game turns in one call until Jetty fainted; every hit carried turn 15 and
  countdowns (Encore, screens, weather) lost two turns.
- **Alternatives:** keep one call per lock and count turns right (option B); text-based turn boundaries (fragile).
- **Cost if wrong / revisit when:** a lock that sets none of the LOCKED bits still runs on; the gHeap bound assumes
  HEAP_SIZE 0x1C000. Not yet seen live.
- **Refs:** pipeline/rom/discover/battle_turn.py, pipeline/battle/actor.py, doubles.py, state.py, guide.py; notes 396

### D-238 · 2026-12-01 · A warp event is a door only if a step takes it (380)
- **By:** claude (user approved the fix round)
- **Scope:** general
- **Decision:** `_warp_ahead` and travel's live planning use `warps(world)` (`B.fires_warp` on the live grid): a warp
  event on a plain tile is only a landing point, so `interact` presses A on it (the Petalburg Gym's "Do you want to go
  through?" tiles). The unworkable "Face d, then interact()" hint in `_prompt_door` is gone.
- **Why:** tides-05: `interact(up)` refused `door_ahead` at every gym room door; the player used press_buttons 4 times.
- **Refs:** pipeline/exec/dialogue.py, pipeline/exec/travel.py; notes 380

### D-239 · 2026-12-01 · A door a script places after a trainer opens only once that trainer is beaten (381)
- **By:** claude (user approved the fix round)
- **Scope:** general
- **Decision:** `retiled_tiles` gives a door `setmetatile` the need of the nearest `trainerbattle` or
  `checktrainerflag` branch before it on each script path (shared `_trainer_flag_cond`, also used by `prompt_warps`);
  different trainers join as `{"any": ...}`. Also, while planning on the player's map, a warp whose tile doesn't fire
  on the live grid is shut. Re-extract: 21 Petalburg Gym doors now need their room trainer or Norman; the Champion
  room's Hall of Fame door needs Wallace.
- **Why:** tides-05: `heal_at_center` planned through the Strength room's (1,20) door, shut while Parker was
  unbeaten (`warp_did_not_fire`); Barnacle fought Norman paralyzed and died.
- **Alternatives:** travel_to walking partway toward a trainer-gated door with `fight_trainers=True`: deferred (needs
  plan/no_path changes); the `no_path` text names the trainer and tile instead.
- **Cost if wrong / revisit when:** past `script_paths`' 1024-path limit the paths read stand for the rest (the gym's
  "all doors open" var branch is never reached); only the nearest trainer check counts (`shortcut:` comments).
- **Refs:** pipeline/world/graph.py, pipeline/exec/travel.py, extracted/world_graph.json; notes 381

### D-240 · 2026-12-01 · Travel hints name trainers, items, the gate tile and the follower (380, 398, 389)
- **By:** claude (user approved the fix round)
- **Scope:** general
- **Decision:** trainer needs give class, name, id and the object's tile; flag setters give item names and, for an
  adjacent object, the gate tile and facing ("from the gate tile (25,7), facing down"); a bump on the following
  Pokémon says so, and `blocked` results list the blockers in `blocked_by` (`follower: True`).
- **Why:** tides-05: "item 735" for the Devon Scope, no tile to stand on for the Kecleon, and a "not in the map data"
  block on Route 118 that was likely the follower (hypothesis).
- **Refs:** pipeline/exec/travel.py, pipeline/exec/executor.py; notes 380, 389, 398

### D-241 · 2026-12-01 · Overworld hints: grind names the gate on the way, area_info lists gates, get_state points to water (383, 394, 392)
- **By:** claude (user approved the fix round)
- **Scope:** general
- **Decision:** when no encounter tile is reachable on foot, `find_encounter`/`grind` name the closed gates on the way
  with the fewest of them (this map's gate edges) and say to travel_to past them first (walking still opens no
  field-move gate). `area_info` lists `gates`: each `flag_clear:`/`item:` gate on the area's maps that reads closed,
  with travel's text and item names (unread flags left out). `get_state(detail=True)` gives the nearest `water`
  encounter tiles next to `tall_grass`.
- **Why:** tides-05: grind refused Route 111's desert behind the Rock Smash rock and pointed elsewhere; Fortree's gym
  blocker showed only in travel_to's no_path; the player never found Fortree's pond.
- **Cost if wrong / revisit when:** the hint can name a gate whose obstacle is already gone, and adds the "travel uses
  field moves" advice even for a flag gate.
- **Refs:** pipeline/exec/field.py, pipeline/nuzlocke/lookups.py, pipeline/mcp_server.py, pipeline/guide.py

### D-242 · 2026-12-01 · Walking tools read an in-battle learn question from the battle screen (397)
- **By:** claude (user approved the fix round)
- **Scope:** general
- **Decision:** in battle mode `_not_walkable` reads `read_screen` + `prompt_kind` (GameState.text is read only in
  dialogue) and returns `interrupted/choice_prompt` with the learn_move hint; a read error falls back to the plain
  battle hint. The unit tests that set `sim.s.text` in battle mode (which hid this) now patch the screen read.
- **Why:** tides-05 e008914, e009040: grind returned `interrupted/battle` with a learn prompt open.
- **Refs:** pipeline/exec/executor.py, tests/test_executor.py

### D-243 · 2026-12-01 · The exp-cap note says exp is not split; others' gains listed "if sent in" (393)
- **By:** claude (user approved the fix round)
- **Scope:** general
- **Decision:** `exp_cap_note` says every Pokémon sent out gets the full amount (no split between battlers, Gen 6+),
  so sending more in lowers no one's gain. With the Exp. Share off, other living members' possible gains are listed
  under `if_sent_in` (they never set the note off).
- **Why:** tides-05: "keeps its share" read as a split; four were sent in to dilute Sonar's share and Sonar went over
  the cap (see D-232).
- **Refs:** pipeline/nuzlocke/engine.py

### D-244 · 2026-12-01 · Seaglass: cap 33 proven; the PC heals on withdrawal (393, 388)
- **By:** claude (user approved the fix round)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** `mechanics.exp_cap.proven_caps` is [15, 33] (tides-05 e008504, e008528: the at-cap halving at Lv33
  matched exactly). New profile field `mechanics.pc_heals_on_withdraw.heals: true` (e007123, e007129; the in-game
  mechanism not traced): `pc` shows a hurt or statused boxed Pokémon at full HP, no status, with `stored_hp` and
  `stored_status`; one at 0 HP stays as stored (the death rule reads stored HP). ROMs without the field are unchanged.
- **Why:** the preview over-estimated at-cap exp 2x; `pc` showed Jetty 59/75 asleep and Mirage asleep, both came out
  full.
- **Cost if wrong / revisit when:** a ROM path that doesn't heal (a box move, a trade) would show a hurt Pokémon as
  healthy until withdrawn.
- **Refs:** roms/seaglass-3.0-b9f4d332/profile.json, pipeline/nuzlocke/lookups.py

### D-245 · 2026-12-01 · The turn counter syncs before a page is observed; discovery needs a locked span to choose (396 review)
- **By:** claude (review round of D-237; supersedes its parts named here)
- **Scope:** general
- **Decision:** `_observe` syncs the game's turn counter first; a page read after the counter moved is held back
  (`call.turn_passed`) until `_on_battle`/`_on_double` make the locked stop (nothing more observed) or observe it
  under the new turn. The last synced counter lives on the actor (reset with the battle) and `_begin` syncs from it,
  so turns played with press_buttons between calls run their `end_turn`. Without the counter, `turns_note` doesn't
  count the move a calling move (ROM effect in `CALLS_A_MOVE`) uses right after it. Discovery no longer takes the
  lowest of several candidates: it asks for one more span with Hyper Beam (or Rollout/Outrage/Thrash) and keeps the
  candidates that rose by the most (more than 1) while one action menu passed; still several → nothing written, listed
  in `pending`.
- **Why:** with D-237 the next turn's first page still landed in the stopped call (`_screen`/`_fscreen` observe before
  the sync); a per-call counter lost press_buttons turns; Metronome-style moves set off the two-turns note; four
  ordinary turns can't tell the turn counter from a count of action menus (which doesn't step on locked turns).
- **Cost if wrong / revisit when:** a `_screen` read outside the drive loop that presses on while a page is held back
  drops that page; a Hyper Beam that KOs leaves the candidates unseparated.
- **Refs:** pipeline/battle/actor.py, doubles.py, pipeline/rom/discover/battle_turn.py, tests/test_locked_turns.py

### D-246 · 2026-12-01 · Review fixes: exp-note wording by exp gen, the evolution net logs targets only, catch-only hand-over, spread-hit guards
- **By:** claude (review round of D-234, D-236, D-243; supersedes their parts named here)
- **Scope:** general
- **Decision:**
  - `exp_cap_note` says exp is not split (and lists `if_sent_in`) only when `exp_gen(profile)` is 6+; Gen 3-5 says
    "keeps its share (exp is split between the Pokémon sent in)"; an unknown gen adds ", if this ROM splits it".
    Below Gen 6 or unknown, `if_sent_in` is left out (the unsplit bound would overstate a share).
  - The recorder logs an untracked species change as an `evolution` only when the new species is one of
    `tables.evolutions(old)`'s targets, so in-battle form changes (Mega, Castform, Aegislash, Zen Mode, Minior) and
    their reverts aren't logged as evolutions.
  - `nickname` hands over to the actor only when the named Pokémon's personality is in `gEnemyParty` (a catch stays
    there until the next battle); unread name or party → `naming_open` alone decides. A stale flag can no longer take
    over an Egg's nickname.
  - `_spread_hit` also needs the seat alive as the move began and no "doesn't affect"/"avoided"/"unaffected"/
    "protected itself" page from that move naming it.
- **Why:** the batch review: D-243's wording was false on split-exp ROMs; form changes would be logged twice as
  evolutions; a press_buttons'd catch keyboard left `naming_open` for a later hatch; a spread move could take a
  faint it didn't cause.
- **Cost if wrong / revisit when:** a ROM that clears `gEnemyParty` before the naming screen closes stops the hand-over
  (the net still logs the evolution, decision unknown): live check pending; an evolution method stored as EVO_NONE
  misses the net.
- **Refs:** pipeline/nuzlocke/engine.py, pipeline/run/recorder.py, pipeline/exec/naming.py, pipeline/battle/hits_doubles.py

### D-247 · 2026-12-01 · Turn-counter discovery: a candidate's rise over the locked span is not taken mod 256
- **By:** claude (live check of D-237/D-245; supersedes D-245's rise arithmetic)
- **Scope:** general
- **Decision:** `step_battle_turn` measures each candidate's rise over the locked span as a plain difference. A byte
  that fell (reset) has a negative rise and can't win.
- **Why:** live (tides-05 Winona replay on run-live-checks-3): two candidates counted turns 1–4 alike. Over a span with
  a switch, Rollout ×5 and a faint, 0x03002299 rose 3 → 10 (the true count), but 0x0201DBCF reset 3 → 0. Mod 256 that
  read +253, so the step wrote the wrong byte. The write was reverted before any commit.
- **Cost if wrong / revisit when:** a real counter that wraps at 255 within one discovery battle (it can't: it caps at
  0xFF).
- **Refs:** pipeline/rom/discover/battle_turn.py, tests/test_locked_turns.py

### D-248 · 2026-12-01 · Seaglass 3.0: the battle turn counter is 0x03002299
- **By:** claude (live discovery, `nuz discover seaglass-3.0-b9f4d332 --only battle_turn`, run-live-checks-3)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** profile symbol `gBattleResults.battleTurnCounter` = 0x03002299 (u8, IWRAM).
- **Why:** turns 1–4 of the Winona replay read 0..3 in two bytes, 0x03002299 and 0x0201DBCF. Over a span with a KO, a
  switch and a two-turn Rollout, 0x03002299 rose by 4. In the first attempt, over a switch, Rollout ×5 and a faint, it
  read exactly 10 at turn 11's action menu. 0x0201DBCF resets on a switch-in, so it counts turns on the field and isn't
  the battle's clock (it is what D-247 guards against).
- **Cost if wrong / revisit when:** turn labels would drift in long battles; check against the game's turn after a
  locked move on the next run.
- **Refs:** roms/seaglass-3.0-b9f4d332/profile.json, roms/seaglass-3.0-b9f4d332/discovery.json

### D-249 · 2026-12-01 · `nuz recover --state`: a relative path is read from the current directory first
- **By:** claude (issue 407)
- **Scope:** general
- **Decision:** a relative `--state` resolves to the first that exists:
  1. the path from the current directory;
  2. `<run>/saves/<name>`, for a bare name;
  3. `<run>/<path>`.

  The error names the path as typed.
- **Why:** a path typed from the repo root was joined to the run folder and not found.
- **Cost if wrong / revisit when:** a bare name that also exists in the current directory loads that file.
- **Refs:** pipeline/run/saves.py, pipeline/cli.py, tests/test_recover_state_path.py

### D-250 · 2026-12-01 · A `nuz recover` load ends the actor's open battle
- **By:** claude (issue 405)
- **Scope:** general
- **Decision:**
  - `RunLedger` counts `recovery` events (`recoveries`).
  - The actor keys its open battle on `(battle_starts, recoveries)`. A change in the recovery count resets the battle
    memory (turn counter, trainer items, conditions), even after a late battle_start.
- **Why:** reloading the same battle's start state kept the old battle in the server: turn 1 was logged as turn 6 and
  `trainer_items.used_unknown` stayed set.
- **Cost if wrong / revisit when:** the reset happens on the first play call after a recovery, whatever the tool.
- **Refs:** pipeline/nuzlocke/ledger.py, pipeline/battle/actor.py

### D-251 · 2026-12-01 · Single battles refuse a move or item for an active Pokémon dead by the rules
- **By:** claude (issue 404)
- **Scope:** general
- **Decision:** `BattleActor._check_action` gives the singles the doubles' rule (`check_orders`):
  - A move or item order for an active Pokémon that the ledger has dead (matched by personality) is `rule_blocked`,
    and nothing is pressed.
  - A switch or a run still goes through.
- **Why:** a dead-by-the-rules Jetty (state reloaded with HP) used Rollout in a single. The same order in a double was
  refused.
- **Cost if wrong / revisit when:** with an unreadable ledger nothing is refused, as in doubles.
- **Refs:** pipeline/battle/actor.py, tests/test_singles_dead_refusal.py

### D-252 · 2026-12-01 · A spread move's later KO keeps the target's known HP; effectiveness and crit stay unknown
- **By:** claude (issue 406; supersedes D-234's "HP before and effectiveness stay unknown")
- **Scope:** general
- **Decision:** the record `_spread_hit` builds for a spread move's second (or later) target:
  - takes `hp_before` from the seat's HP at the move's start (`_move_before`), so damage follows;
  - has `effectiveness: None` and `crit: None`, both listed in `unknown`. Before, it copied the first target's
    effectiveness and `crit: false`.
- **Why:** live doubles check: Aerodactyl's KO by Discharge logged `hp_before: null` though its 28 HP was known, and
  "super" while `unknown` listed effectiveness. That record contradicted itself.
- **Cost if wrong / revisit when:** a seat whose HP at the move's start was not read stays `hp_before: null` with "hp"
  in `unknown`.
- **Refs:** pipeline/battle/hits_doubles.py, tests/test_doubles_recording.py

### D-253 · 2026-12-01 · `advance` waits out the battle redraw after a party-screen switch; get_state names the party menu
- **By:** claude (issue 402)
- **Scope:** general
- **Decision:**
  - `_advance` on a screen with no known mode (a callback2 no signature names) records it in `transient_callback2`.
    It then waits up to BACK_FRAMES for a known screen, pressing nothing, before it refuses `not_my_turn`.
  - get_state's `screen` is `party_menu` while the party menu's callback2 runs.
- **Why:** after a SHIFT by hand on the in-battle party menu, `advance` refused once ("screen: None/None") while the
  battle screen was redrawn; a second call worked.
- **Cost if wrong / revisit when:**
  - The party menu's callback2 is the same in and out of battle, so get_state's mode stays `unknown` there (`enemy`
    null). Reading "battle" needs a discovered in-battle flag such as gMain.inBattle; that is open.
  - The in-battle bag has the same gap.
- **Refs:** pipeline/battle/actor.py, pipeline/state/reader.py

### D-254 · 2026-12-01 · Correction to D-252: a seat with unread HP gets no spread-move KO record
- **By:** claude (tester finding while adding D-252's tests)
- **Scope:** general
- **Decision:** D-252's "Cost if wrong" line is wrong. `_spread_hit` builds no record unless the seat's HP at the
  move's start was read and above 0 (D-246's alive-at-move-start guard). So `hp_before` is never null in its records.
  The behaviour is kept.
- **Refs:** pipeline/battle/hits_doubles.py

### D-255 · 2026-12-01 · A warp leg into its own map counts as taken when the player stands at its far side
- **By:** claude (issue 403)
- **Scope:** general
- **Decision:** `_do_edge` (travel_to, heal_at_center) reports a warp leg `done/warped` when the player is still on
  the leg's map and stands on the warp's destination tile, or `_locate` puts him in the edge's `to` node. The warp
  must lead into that same map. This check runs:
  - before `_nudge_warp`;
  - after a walk that ended blocked, stuck or unreachable.

  The trip goes on with the next leg in the same call.
- **Why:** Petalburg Gym's rooms are one map joined by warps. `heal_at_center` took the room's exit warp, then failed
  `unreachable`, still walking toward the warp tile from the next room.
- **Cost if wrong / revisit when:** `walk_to` alone still reports such a warp as reached / "warp did not trigger".
  Only travel legs read it (open).
- **Refs:** pipeline/exec/travel.py

### D-256 · 2026-12-01 · The singles dead check matches personality and species (review of D-251)
- **By:** claude (batch review finding 3)
- **Scope:** general
- **Decision:** D-251's singles check refuses only when a dead slot has both the active Pokémon's personality and its
  species.
- **Why:** Ninjask and Shedinja share a personality. A living Shedinja would be refused while Ninjask is dead.
- **Refs:** pipeline/battle/actor.py

### D-257 · 2026-12-01 · The post-switch redraw wait runs before the singles/doubles dispatch (review of D-253)
- **By:** claude (batch review finding 1)
- **Scope:** general
- **Decision:** D-253's wait for a known screen moves from the singles `_advance` into `battle_turn`, before
  `_double_stop` and the doubles dispatch. It runs for `{"advance": true}` when the first read has no mode.
- **Why:** after a hand switch in a double, an `advance` during the redraw read no mode, skipped the doubles path, and
  ran the singles bookkeeping on doubles text (doubles observe only through `_fscreen`).
- **Refs:** pipeline/battle/actor.py

### D-258 · 2026-12-01 · A recovery inside an open battle restarts the battle's replay log (review of D-250)
- **By:** claude (batch review finding 2)
- **Scope:** general
- **Decision:** `open_battle_log` treats a `recovery` event in an open battle like a battle start: turn 1, no steps.
  Outside a battle a recovery changes nothing.
- **Why:** D-250's reset lives in the running server. After `nuz recover` and a server restart, `_restore_turn`
  replayed the steps from before the recovery, which is issue 405 again.
- **Refs:** pipeline/run/recorder.py

### D-259 · 2026-12-01 · A locked move plays its whole span in one call; the turn counter labels each hit (supersedes D-237's per-turn stop)
- **By:** user choice after the live check (items 408, 409), claude implementing
- **Scope:** general
- **Decision:**
  - `battle_turn` again plays a locked span (Rollout, Outrage, Thrash, a recharge) through to the next real decision
    in one call: an action menu, a switch, a prompt or the battle's end. There is no `locked` note and no per-turn
    stop.
  - Each rise of the battle turn counter (D-248) during the span ends a turn in the trackers, so every hit carries
    its game turn. This holds in singles and doubles.
  - A call that starts mid-span accepts only `advance` or the forced slot. The forced move is from the lock, else the
    last move we used. Any other slot is `illegal_action` and nothing is pressed (408).
- **Why:** battle text pages itself and a locked Pokémon gets no menu, so the game played the next locked turn between
  calls. Turn 5 went unlogged and turn 4's hit was half-empty. A mid-lock stop gives the player no decision anyway.
- **Cost if wrong / revisit when:** without a counter, a span's hits share one turn label. After a restart mid-span the
  forced move is unknown and any valid slot is accepted.
- **Refs:** pipeline/battle/actor.py, pipeline/battle/doubles.py, pipeline/guide.py, pipeline/mcp_server.py,
  tests/test_locked_turns.py

### D-260 · 2026-12-01 · Mid-lock in doubles: the locked seat is left out of the orders (corrects D-259's scope)
- **By:** claude (doubles test for D-259)
- **Scope:** general
- **Decision:** D-259's "a call that starts mid-span accepts only `advance` or the forced slot" holds for singles
  only. In doubles a locked seat gets no action menu, so the orders leave it out. Any order that names it is refused
  (`illegal_action` with a `bad_action` entry for that seat, "no action menu"), the forced move included, and nothing
  is pressed. The free seat is ordered alone. No code changed; tests now pin this.
- **Why:** `acting_battlers` already leaves out a seat with a lock volatile. There is no forced-slot check to run there.
- **Cost if wrong / revisit when:** a ROM where a locked doubles seat does get a menu.
- **Refs:** pipeline/battle/orders.py, pipeline/battle/doubles.py, tests/test_locked_turns_doubles.py

### D-261 · 2026-12-01 · walk_to counts a goal warp into its own map as taken (closes D-255's open walk_to case)
- **By:** claude (issue 403 follow-up)
- **Scope:** general
- **Decision:** when `walk_to`'s goal is a warp leading into the current map, it returns `done/reached` once the
  player stands on that warp's landing tile on the same map, in overworld, after a press from the goal tile or next
  to it. The hint is "warped within map G.N to (x,y)". It does not report "warp did not trigger" and does not walk
  back. `warp_landing(world, wp)` in world.py is shared with travel's `_warped_within`.
- **Why:** rooms of one map joined by warps (Petalburg Gym) never change the map id, so walk_to read the warp as not
  taken.
- **Cost if wrong / revisit when:** the check runs after the 180-frame warp poll, because the map id never changes.
  A same-map warp slower than that still reads "warp did not trigger".
- **Refs:** pipeline/exec/executor.py, pipeline/exec/travel.py, pipeline/world/world.py

### D-262 · 2026-12-01 · A discovered in-battle bit makes the battle's party screen read mode "battle"
- **By:** claude (open item after D-253: get_state read "unknown" on the battle's party screen)
- **Scope:** general
- **Decision:**
  - A new discovery step, `battle_flag` (`--only`, test runs only, presses nothing), snapshots the gMain struct in four
    states: overworld, the field party screen, a battle's action menu and the battle's party screen. Optional rounds
    narrow it further. It records the one bit set in every battle snapshot and clear in every other as the symbol
    `gMain.inBattle`, with a `mask`. If zero or several bits fit, it records nothing and lists them.
  - `Symbol` gains an optional `mask`. Profiles without it are unchanged.
  - The reader reports mode "battle" (screen "party_menu") when the mode would be "unknown", callback2 is the party
    menu's and the bit is set. No other screen changes. Without the symbol, it still reads unknown.
  - The battle actor keeps its own screen reader, so D-253's wait is unchanged. Field tools now say interrupted/battle
    there instead of not_in_overworld, and `learn_move` goes to the battle scene.
- **Why:** the party menu's callback is the same in and out of battle, so mode was "unknown" while a battle ran. That
  is a misread.
- **Cost if wrong / revisit when:** a bit that tracks the screen rather than the battle. Re-run the step across a
  second battle. The step overwrites an earlier record without comparing them.
- **Refs:** pipeline/rom/discover/battle_flag.py, pipeline/rom/profile.py, pipeline/state/reader.py

### D-263 · 2026-12-01 · A move that heals its own user writes a heal record
- **By:** claude (gap found in the D-259 live re-check: Fearow's Roosts were not logged)
- **Scope:** general
- **Decision:**
  - When a move with no Pokémon target closes and the same battler on the user's seat has more HP than at its "used"
    page, the trackers write a heal record: source "move", the move, target = the user, `heal: true`, negative
    damage, hp_before and hp_after. This covers Roost, Recover and Rest; singles and doubles (doubles adds
    `attacker_pos` = `target_pos`).
  - The HP change decides the record. The "regained health" and Rest texts (`heal_move`, `heal_rest`, from the ROM's
    battle strings) only join its text. A move that heals nothing writes nothing.
  - battle_text extraction now keeps both strings; Seaglass's extracted file is regenerated.
- **Why:** the comic and the log saw only the next hit's higher hp_before, never the heal.
- **Cost if wrong / revisit when:** in singles, if a call ends with no page after the move, the end-of-call HP is used.
  An end-of-turn heal with no page of its own (Leftovers) can then fold into the move's heal. Wish is not covered.
- **Refs:** pipeline/battle/hits.py, pipeline/battle/hits_doubles.py, pipeline/battle/texts.py,
  pipeline/rom/extract/battle_text.py

### D-264 · 2026-12-01 · The actor's learn path never answers a learn question on the party screen
- **By:** claude (bug the D-262 tests found)
- **Scope:** general
- **Decision:** `LearnMixin._on_yes_no` returns False when the actor's screen is the party menu. So `learn_move` on a
  battle's party screen refuses (`failed/not_my_turn`) and presses nothing, even when gStringVar4 still holds an old
  "Delete a move…?" question. The field TM and Rare Candy path (`field_learn_move`) is unchanged.
- **Why:** after D-262, get_state calls that screen a battle, so `learn_move` goes to the battle actor. That path
  trusted the leftover text there and pressed A or B, which ended in menu_desync.
- **Cost if wrong / revisit when:** a ROM that asks a learn question on top of the party menu inside a battle.
- **Refs:** pipeline/battle/learn.py, tests/test_battle_flag.py

### D-265 · 2026-12-01 · battle_flag drops pointer words and repeats its narrowing round
- **By:** claude (first live run of D-262's step)
- **Scope:** general
- **Decision:**
  - `flag_candidates` skips every byte of a 4-byte-aligned word whose top byte is 0x02, 0x03, 0x08 or 0x09 in any
    snapshot. These are EWRAM, IWRAM and ROM pointers on the GBA memory map; a flag byte is never part of a pointer.
  - The optional narrowing round (battle turn → battle party screen → overworld → field party screen) repeats up to
    3 times while more than one bit fits. "skip" ends it.
- **Why:** on Seaglass all 8 snapshots still left 8 bits. Six were bytes of the callback words and of a RAM pointer,
  which differ between battle and field by design. One was a frame counter. The real flag was 0x030018ED mask 0x02.
- **Cost if wrong / revisit when:** a flag byte that shares an aligned word with a byte that looks like a pointer's
  top byte would be dropped. The step then records nothing and says so.
- **Refs:** pipeline/rom/discover/battle_flag.py, tests/test_battle_flag.py

### D-266 · 2026-12-01 · Seaglass: the in-battle flag is gMain+0x439 mask 0x02 (0x030018ED)
- **By:** claude (battle_flag discovery on test run run-live-checks-8)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** the profile records `gMain.inBattle` at 0x030018ED, size 1, mask 0x02. With the pointer filter
  (D-265), two wild battles narrowed 12 candidate bits to this one over 7 snapshots. It is the same bit the first
  run singled out from its 8.
- **Why:** the D-262 reader needs it to read the battle's party screen as mode "battle".
- **Cost if wrong / revisit when:** get_state calls a non-battle party screen "battle", or the reverse. Re-run
  `nuz discover <rom> --only battle_flag` on a test run.
- **Refs:** roms/seaglass-3.0-b9f4d332/profile.json, roms/seaglass-3.0-b9f4d332/profile_report.md

### D-267 · 2026-12-02 · walk_to's same-map warp check also needs the player to have moved (corrects D-261)
- **By:** claude (review of the batch)
- **Scope:** general
- **Decision:** D-261's "warped within map" result now also needs the press to have changed the player's position.
  A press blocked while standing on a landing tile next to the goal warp is no longer reported as a warp.
- **Why:** without it, a blocked press read as a warp that never happened.
- **Cost if wrong / revisit when:** none known. The blocked case falls through to walk_to's ordinary handling.
- **Refs:** pipeline/exec/executor.py, tests/test_walk_to_same_map_warp.py

### D-268 · 2026-12-02 · walk_to checks the same-map landing after the fade wait (covers arrow warps; extends D-261)
- **By:** claude (live check at Petalburg Gym 8.1)
- **Scope:** general
- **Decision:** in `after_press`, the D-261/D-267 landing check now runs after the lock and battle wait, not
  before it. It is the same check, shared by plain and arrow warps. An arrow warp into its own map now gives
  done/reached "warped within map G.N to (x,y)". "arrow warp press did not change map" stays for a press that went
  nowhere.
- **Why:** live, `walk_to(1, 98)` on the gym's exit mat took the player to (7,106) but said "arrow warp press did not
  change map". The map id never changes, so the press's own wait ended mid-fade, with the field locked and mode
  unknown, and the check missed.
- **Cost if wrong / revisit when:** a fade longer than both waits (60 frames, then 120) ends as interrupted, not
  reached.
- **Refs:** pipeline/exec/executor.py, tests/test_walk_to_same_map_warp.py

### D-269 · 2026-12-02 · A same-map warp counts when the player stands on its landing tile or next to it (corrects D-268's cause)
- **By:** claude (live re-check at Petalburg Gym 8.1 after D-268)
- **Scope:** general
- **Decision:** walk_to's same-map warp check accepts the landing tile or a tile next to it (Manhattan distance 1 or
  less). The other conditions stay: same map, overworld, the player moved on this press, and the press was from the
  goal or next to it. The hint names the tile the player stands on.
- **Why:** D-268's timing fix did not change the live result. The real cause: exit mat (1,98) lands on warp event
  (7,105), and the game then steps the player out of the doorway to (7,106). The exact-tile check never matched.
  travel's `_warped_within` already falls back to the room the player is in, so it is unchanged.
- **Cost if wrong / revisit when:** a map whose warp lands within two tiles of the warp itself. A plain step there
  could read as a warp.
- **Refs:** pipeline/exec/executor.py, tests/test_walk_to_same_map_warp.py

### D-270 · 2026-12-02 · odyssey-01: a fresh real run with a Sonnet player and an Odyssey naming theme
- **By:** user (new real run, Sonnet at medium effort as the player, theme The Odyssey, narrated, go as far as it
  can), claude (the setup)
- **Scope:** general
- **Decision:**
  - odyssey-01 (story `odyssey`, attempt 1) is played from the main checkout, set up like tides-05 (D-213). The player
    plays the intro and narrates its decisions with `narrate`. The controller sends one stretch at a time, monitors,
    and logs findings in docs/live-run-notes.md.
  - The player subagent runs on Sonnet at medium effort, not Opus.
  - `nicknames.theme`: "The Odyssey: its heroes, gods, monsters, nymphs, islands and ships (Odysseus, Penelope,
    Telemachus, Athena, Poseidon, Circe, Calypso, Scylla, Charybdis, Polyphemus, Ithaca, the Sirens)".
- **Why:** the user wants to see how a smaller player model does on the same pipeline, and to check its narration in
  the log.
- **Cost if wrong / revisit when:** if Sonnet's play or narration falls short, compare its stretch notes with
  tides-05's before changing the guide.
- **Refs:** main checkout `roms/seaglass-3.0-b9f4d332/runs/odyssey-01/`

### D-271 · 2026-12-02 · general: catch odds never round to a certainty or to zero
- **Context:** odyssey-01 item 439: a Great Ball on a damaged Swablu showed 100% (true chance ~0.99994).
- **Decision:** `catch_options` reports exact 0 and exact 1 unchanged and clamps every other chance to 0.001-0.999
  after rounding to 3 places.
- **Why:** tools report state truthfully; a rounded 100% reads as a sure catch, a rounded 0% as a hopeless one.
- **Cost if wrong / revisit when:** none expected; revisit if the player wants more digits near the ends.
- **Refs:** pipeline/battle/catching.py `catch_options`, tests/test_catching.py

### D-272 · 2026-12-02 · general: gift items are not gift Pokemon; statics carry their hide flag
- **By:** claude
- **Scope:** general
- **Context:** odyssey-01 item 425: Steven (gives TM47) showed as kind "gift"; `area_info` listed a static Mewtwo Lv80 on
  Granite Cave 24.10 that never appears.
- **Decision:**
  - `room_objects` gives an item-giving NPC kind `gift_item` with `item` and `taken`; "gift" means a gift Pokemon only.
  - The scanner carries the object's hide flag on `setwildbattle` and special statics as it did on gift Pokemon;
    `area_info` statics report `flag`, `note` and `shown` like gifts. The Mewtwo carries flag 621 (checked in memory).
- **Why:** tools report state truthfully: the player could not tell a TM giver from a gift Pokemon, or a hidden static
  from a live one.
- **Cost if wrong / revisit when:** `area_info` shows the flag only after a re-extract of the ROM's `extracted/`
  (not done during the live run).
- **Refs:** pipeline/exec/executor.py `room_objects`, pipeline/rom/extract/scan.py `_hide`, pipeline/nuzlocke/lookups.py

### D-273 · 2026-12-02 · general: an unreadable party slot during an allowed evolution is the same scene
- **By:** claude
- **Scope:** general
- **Context:** odyssey-01 item 419: after an allowed in-battle evolution, `learn_move` answered the learn question but
  returned unknown_screen. Mid-evolution the slot is rewritten and reads None (bad checksum), so "<nick> is evolving"
  could not be named, `_other_evolving` took it for another Pokemon, and a second `_evolution_stop` dropped the
  scene's decision.
- **Decision:** with `_evo` set and "is evolving" on screen, an unresolved name while a party slot reads None waits and
  re-reads (bounded by the drive loop's frame limit) instead of stopping as another evolution. `get_state` adds an
  `evolution_scene` line while the battle actor owns the scene (mode stays "unknown").
- **Why:** the decision must survive to `learn_move`; the player must see what the screen is.
- **Cost if wrong / revisit when:** a slot that never reads again waits until the call's frame limit.
- **Refs:** pipeline/battle/actor.py `_on_other`, pipeline/mcp_server.py `_add_evo_scene`, tests/test_actor_learn.py

### D-274 · 2026-12-02 · general: flag hints follow scripted object moves; unreachable sellers are no_path
- **By:** claude
- **Scope:** general
- **Context:** odyssey-01 items 414 and 427. Petalburg's blocker hint said "talk to object 1 at 8.1 (4,2)", but a map
  script moves that object (`setobjectxyperm`) to (4,107). In Dewford, `buy("Super Potion")` said not_sold_here when
  the sellers exist but no walking path reaches them (an island reached by boat).
- **Decision:**
  - flag_setters records `moved_to` for object rows from `setobjectxyperm` (any script) and `setobjectxy` (map scripts
    only; object/coord-script moves are mid-cutscene and ignored; variable arguments skipped). Hints name the moved
    tile, and the gate-facing check tries it.
  - Several sellers with no walking path: `buy` returns failed/no_path with `sold_at`, and the hint says a boat or
    other scripted ride, or a closed gate, is needed first.
- **Why:** hints must point where the player can act; "not sold" was false.
- **Cost if wrong / revisit when:** live hints change only after `nuz extract --only flag_setters` (not run during the
  live run). A single unreachable seller still returns travel_to's own no_path without `sold_at`.
- **Refs:** pipeline/rom/extract/flags.py, pipeline/exec/travel.py `_moved_text`, pipeline/exec/mart.py `_reach_clerk`

### D-275 · 2026-12-02 · general: travel_to keeps every leg's unused-encounter note and shows it
- **By:** claude
- **Scope:** general
- **Context:** odyssey-01 items 416 and 442 read as "travel_to crossed an unused area without encounter_at_risk".
  Every leg already runs walk_to's check: with balls and a healthy lead the rule is to walk on with a note, not stop
  (help("rules"): the stop is for no balls, a dead lead or one below half HP, or one alive while another waits). The
  real fault: each leg's note overwrote the last, so only the final leg's survived and it never named its leg.
- **Decision:** `grass.note` holds one "leg N: <area>'s encounter is still unused..." line per leg, without repeats;
  when the trip has no other hint, the note is also the hint. No rule change.
- **Why:** the player must see every unused area the trip crossed.
- **Cost if wrong / revisit when:** if the user wants a stop before every unused area whatever the party, that is a
  rule change for a new entry.
- **Refs:** pipeline/exec/travel.py `_leg_note`, tests/test_travel.py

### D-276 · 2026-12-02 · general: forget-cursor candidates that stop tracking are dropped, not fatal
- **By:** claude
- **Scope:** general
- **Context:** odyssey-01 items 413 and 420: `learn_move(forget=3)` failed menu_desync "forget cursor is -1". Calibration
  kept an extra byte that follows the forget cursor on rows 0-2 only, so at row 3 the candidates disagreed.
- **Decision:** after each cursor press the battle path (`learn.py` `read(want)`) and the field/TM path
  (`MenuDriver.move_cursor` with a candidate list) keep only the bytes that show the wanted row; if none does, all are
  kept and the press is retried or fails as before. The check before A (every kept byte reads the chosen slot) stays.
  This relaxes the "a copy that parts during navigation stops" guard from the note-369 review.
- **Why:** a byte that stops tracking is noise, not evidence the real cursor is wrong; refusing cost a manual fix each
  time.
- **Cost if wrong / revisit when:** if the stray byte shows the wanted row while the real one missed a press, the real
  one is dropped; the check before A is then the only guard. Revisit on any wrong move forgotten.
- **Refs:** pipeline/battle/learn.py, pipeline/exec/menus.py `move_cursor`, pipeline/exec/items.py,
  tests/test_actor_learn.py, tests/test_field_learn_move.py

### D-277 · 2026-12-02 · general: a shop clerk behind a story gate is not a mart until the gate opens
- **By:** claude
- **Scope:** general
- **Context:** odyssey-01 item 422: `sell` walked to Rustboro 11.1's clerk, whose script reaches `pokemart` only once
  flag 272 is set (otherwise "come back later"), and failed no_clerk_menu.
- **Decision:** the scanner gives each shop event `when` (the checks every script path to its `pokemart` passes, shaped
  like the world graph's `var_when`); a mart place carries it, merged over the clerk's variants, unless one variant is
  free. buy/sell skip clerks whose `when` reads False (unreadable checks never shut one), `sell` routes to the nearest
  open mart, and results name `closed_marts` with what opens them.
- **Why:** tools report state truthfully and must not walk to a shop that cannot open.
- **Cost if wrong / revisit when:** a plain `travel_to("mart")` still resolves among all marts (Nav has no state).
  Gates on variables cleared at map load read unknown and never shut. The repo's seaglass extracted data was
  regenerated for places/script_events; emerald-us needs a re-extract.
- **Refs:** pipeline/rom/extract/scan.py, pipeline/rom/extract/places.py, pipeline/exec/mart.py `_open_clerks`

### D-278 · 2026-12-02 · general: trainer data lists every team sheet; a team list is not send-out order
- **By:** user (the ruling: list all possible team sheets every time and let the player decide; report the team sheet
  only, no AI-order knowledge in tools), claude (the change)
- **Scope:** general
- **Context:** odyssey-01 items 411 and 433. The Route 103 rival object was labelled "Brendan" for a male player (the
  first trainer_battle row of a branching script). `boss_info("Wattson")` listed his party in party order, read as
  send-out order; the game's AI picks replacements. Supersedes the rival filtering in D-147 (`variants_left_out`).
- **Decision:**
  - `room_objects` labels an object whose script can fight several trainers with all of them joined by " / "; `beaten`
    is true once any is beaten.
  - `boss_info`, `next_boss` and `area_info` list every rival variant, none filtered; each sheet carries the raw ROM
    tags `for_starter` and `player_gender` only. No comparison with the run's starter or gender.
  - Every boss view carries `team_note`: the list is the trainer's party (team sheet), not the order it sends them out,
    and in doubles the first two are not necessarily the leads.
- **Why:** tools hold no game logic; the player decides which sheet applies and how the AI will play.
- **Cost if wrong / revisit when:** rival results are larger (route-110 trainers ~104 chars each).
- **Refs:** pipeline/exec/executor.py `room_objects`, pipeline/nuzlocke/lookups.py `_variant_tags`, `TEAM_NOTE`

### D-279 · 2026-12-02 · general: a ledge leg hops from any open tile of the ledge
- **By:** claude
- **Scope:** general
- **Context:** odyssey-01 item 443: a beaten Hiker in a 1-tile corridor blocked the way to the ledge edge's recorded
  `at` tile; travel_to failed "object in the way" though another hop of the same ledge was open.
- **Decision:** `_do_edge` no longer walks to the ledge's `at` first; it goes straight to `_cross`, whose walk_to picks
  any hop (a bumped object's tile is blocked and replanned). `_cross` skips a far-side tile an object stands on.
  "object in the way" (naming the object and tile) stays for when no route exists.
- **Why:** a graph edge's sample tile is not the only way over a ledge.
- **Cost if wrong / revisit when:** a ledge leg may take a different hop than before.
- **Refs:** pipeline/exec/travel.py `_do_edge`, `_cross`; tests/test_travel.py

### D-280 · 2026-12-02 · general: compact JSON results, a slim switch-in block per turn, a lean get_state detail
- **By:** claude
- **Scope:** general
- **Context:** odyssey-01 items 421, 428, 432: battle_preview ~8k tokens a turn, a 3-5k token `switch_ins` block in
  every turn result, doubles 12-14k a turn, `get_state(detail=True)` ~10k; the Sonnet player cut narration for it.
- **Decision:**
  - Every tool registers through the SDK's public `tool(structured_output=False)` behind `_compact_tool`, and a dict
    result goes out as compact JSON text (no indent; the SDK indented by 2).
  - battle_turn's `switch_ins` rows keep slot, name, hp, entry, warning and `worst_hit` (a KO first, then the highest
    max %); battle_preview keeps the full rows. The event log still gets the full rows (`turn_switch_ins`, the
    recorder's `_full_summary`), so no prediction is lost.
  - `get_state(detail=True)` leaves out keys at their default; HP, moves, PP, stats, IVs, level, exp, nature and
    ability always stay.
- **Why:** measured offline: turn summary -60%, its switch_ins -77%, battle_preview -43%, get_state detail -62%.
- **Cost if wrong / revisit when:** a guard test fails if an SDK change breaks the wrapper or a tool stops registering.
- **Refs:** pipeline/mcp_server.py `_compact_tool`, `_lean`; pipeline/battle/preview.py `compact_switch_ins`;
  pipeline/run/recorder.py `_full_summary`

### D-281 · 2026-12-02 · general: a run order pages the battle's text first
- **By:** claude
- **Scope:** general
- **Context:** odyssey-01 item 438: `battle_turn({"run": true})` right after a wild battle started failed not_my_turn
  while the intro text paged; every run cost two calls.
- **Decision:** for exactly `{"run": true}` in a single battle on a busy or printing screen, battle_turn first pages the
  text through the same path as `{"advance": true}` (A only; never a prompt answer or a move), then runs as before.
  A stop met while paging (prompt, evolution, timeout) is returned and nothing is run. The result carries `intro`.
- **Why:** one call per run; no new decision is made for the player.
- **Cost if wrong / revisit when:** paging fires on any battle text, not only the intro (as advance would).
- **Refs:** pipeline/battle/actor.py `battle_turn`, tests/test_actor.py

### D-282 · 2026-12-02 · general: battle slot numbers are team order; unknown order refuses numbers
- **By:** claude
- **Scope:** general
- **Context:** odyssey-01 item 418 (cost Circe): with the in-battle party menu open the game holds gPlayerParty in
  battle order (active first). Switch at the menu, `_check_switch`, choose_switch's `party`, the engine's
  `_switch_slot` and name resolution read that order, while items used team order: `switch 4` sent Circe and
  `target 4` healed Calypso. Every menu open/close also logged a spurious party_change.
- **Decision:**
  - No new RAM symbol: the reader caches team order (personality + species) from any party read with the menu
    closed, and with the menu open maps the party back to it (`team_order`; species breaks Ninjask/Shedinja ties).
    `read_state` and the actor's `_party()` return team order; cursor moves use `_party(menu_order=True)`.
  - The actor reads the party at the start of every call (`_begin`), so the cache is set before a faint opens the
    menu.
  - When the menu is open and the party cannot be mapped, `GameState.party_order` is "menu", choose_switch rows carry
    `order: "menu"`, and a numeric switch or item target (singles or doubles) is refused `slot_order_unknown`;
    nicknames still work. Never a silent fallback.
- **Why:** one slot number must mean one Pokemon everywhere; a wrong one is irreversible in a Nuzlocke.
- **Cost if wrong / revisit when:** after a server restart with the menu already open, numbers are refused until the
  menu closes once. Partner battles (partner in slots 3-5) are not checked.
- **Refs:** pipeline/state/reader.py `team_order`, pipeline/battle/actor.py `_begin`/`_party`, pipeline/mcp_server.py
  `_battle_names`, tests/test_team_order.py

### D-283 · 2026-12-02 · general: grind results drop per-KO noise; an empty move falls back to the next damaging one
- **By:** claude
- **Scope:** general
- **Context:** odyssey-01 items 415 and 424: each grind result listed 30+ event ids and every KO (several KB); grind
  stopped when its chosen move ran out of PP, and the player swapped moves by hand.
- **Decision:**
  - The grind view also drops `ko` events and won `battle_end`s (the `battles` field covers them), adds a `kos` count,
    and keeps only the last event id (the goal_end). Faints, deaths, level-ups, learns, evolutions, rule notes,
    non-win battle ends and the stop's preview stay.
  - When the chosen move has no PP, grind uses the first other slot whose move is damaging and has PP (unreadable PP
    counts as none), applies every check to that move, and says so in `move_fallback`; `no_pp` only when every
    damaging move is empty.
- **Why:** smaller results; the fallback is a mechanical rule (slot order), not a battle choice.
- **Cost if wrong / revisit when:** if the next damaging slot is a poor choice, the player passes another `move`.
- **Refs:** pipeline/mcp_server.py `_without_hits`, pipeline/exec/grind.py `_fallback`

### D-284 · 2026-12-02 · general: opt-in on_wild="run" flees wild battles on used areas during a trip
- **By:** claude
- **Scope:** general
- **Context:** odyssey-01 items 428 and 437: wild battles on used areas stopped travel_to/heal_at_center about 48 times
  in one run, each costing 2-3 calls.
- **Decision:** travel_to, heal_at_center, buy and sell take `on_wild` ("stop" default, today's behaviour; "run").
  With "run", a wild battle met on the way is run from only when the rules engine's verdict is `area_used`, `dupe` or
  `not_counted`, the foe's shiny flag reads False, and the battle is single; the trip then goes on and lists
  `wild_runs`. Anything else (a counted encounter, no verdict, a possible shiny, a double, a failed run) stops as
  before with `wild_not_run` saying why. The guide also points at `use_repel` for used areas.
- **Why:** fewer calls without ever spending an area's encounter or a shiny; the player opts in.
- **Cost if wrong / revisit when:** trainer battles stop only because they get no wild verdict; a failed run leaves the
  battle open (reported). PC tools do not take `on_wild` yet.
- **Refs:** pipeline/exec/travel.py `_run_wild`, `wild_kw`; pipeline/exec/field.py, mart.py

### D-285 · 2026-12-02 · general: the team-order cache takes only readable parties and no mid-battle reorder
- **By:** claude
- **Scope:** general
- **Context:** review of D-282. A party read with an unreadable slot (mid-evolution, D-273) was cached and made the
  next open-menu read raise TypeError. And while the in-battle party menu opens, the party is already in battle order
  before the menu reads as open, so a read in those frames could cache battle order as team order.
- **Decision:** `team_order` caches only a fully readable party. While the in-battle flag is set, a closed-menu read
  never replaces a non-empty cache with a different order of the same Pokemon; it replaces it when the set of Pokemon
  changes or the cache is empty. Outside battle it always replaces (D-282).
- **Why:** team order cannot change mid-battle except inside the party menu; an unmapped party is reported as "menu"
  order (numbers refused), never a crash or a silent wrong slot.
- **Cost if wrong / revisit when:** an empty cache at battle start whose first read lands in the menu-opening frames
  can still cache battle order (needs a RAM symbol to rule out).
- **Refs:** pipeline/state/reader.py `team_order`, `battle_flag_on`; tests/test_team_order.py

### D-286 · 2026-12-02 · general: the recorder's part() returns its rules block, so on_wild sees the verdict
- **By:** claude
- **Scope:** general
- **Context:** review of D-284: `_run_wild` read the verdict from `_part(...)`, but the recorder's inner `part()` threw
  the rules block away and `GrindMixin._part` returned None, so in the real server every wild battle stopped as
  "unjudged". The tests stubbed `_part` and missed it.
- **Decision:** `part()` returns the rules block and `_part` returns it; `_run_wild` makes one `{"run": true}` call
  (D-281 pages the intro). A test drives the real recorder and RulesEngine end to end.
- **Why:** the feature must work outside a stub, and its reason must be true.
- **Cost if wrong / revisit when:** none expected; grind ignores the return value.
- **Refs:** pipeline/run/recorder.py `part`, pipeline/exec/grind.py `_part`, pipeline/exec/travel.py `_run_wild`,
  tests/test_wild_run_recorded.py

### D-287 · 2026-12-02 · general: player guidance — level the team to the cap before bosses; plan the Elite Four on all five sheets
- **By:** user
- **Scope:** general
- **Decision:** Two standing play practices go to the player through the lessons board and every stretch brief, with no code change: (1) before any boss fight, bring every team member up to the level cap on used areas; (2) before entering the Elite Four, build the team and the bag against all five team sheets (four members and the Champion), since there is no team change or shopping once inside.
- **Why:** Game knowledge and good practice. Odyssey-01 s13 lost two under-levelled members at Winona; the Elite Four runs as one gauntlet.
- **Alternatives:** encoding either in tool logic (rejected: tools carry no play logic, D-style rule "tools ROM-independent, no play logic").
- **Cost if wrong / revisit when:** if players keep skipping them, move them into the default guide text.
- **Refs:** roms/<rom-id>/player-lessons.md (git-ignored), stretch briefs from s14 on.

### D-288 · 2026-12-02 · general: Elite Four planning covers every variant sheet, not one per member (extends D-287)
- **By:** user
- **Scope:** general
- **Decision:** D-287's Elite Four practice reads "every team sheet of all five": where an E4 member or the Champion has several sheets (variants by starter, gender or story), the player plans against all of them. The lessons board and briefs tell the player to open every id `boss_info` returns in `other_ids`, `did_you_mean` or `matches`. No code change.
- **Why:** So the player never plans on the first sheet only. Checked on Seaglass 3.0's extraction: Sidney, Phoebe, Glacia, Drake and Wallace each have one sheet; gym leaders have four extra rematch sheets each and rivals several by starter. `boss_info` by name returns the segment's sheet in full and the others only as `other_ids`; with no segment sheet it returns all as `matches`.
- **Cost if wrong / revisit when:** if a player misses an `other_ids` sheet, make `boss_info` inline every sheet.
- **Refs:** pipeline/nuzlocke/lookups.py `boss_info`; roms/seaglass-3.0-b9f4d332/extracted/bosses.json; D-287.

### D-289 · 2026-12-02 · Boss lookups give every team sheet of the upcoming fight, and only that fight's
- **By:** user
- **Scope:** general
- **Decision:** A fight is the boss entries with the same normalised name, the same non-null `segment` and the same
  `maps` (as a sorted tuple; name and segment alone when `maps` is empty). An entry with no segment (a rematch,
  unplaced) is never an upcoming fight. `boss_info(name)` returns the name's upcoming fight: the earliest in
  `ex.segments` order, and within a segment in bosses.json entry order (the extractor's order, which follows trainer
  ids: Seaglass May's Route 103 fight, trainers 529/532/535, comes before her Rustboro fight, 600/768/769). With a
  run's battle log (the ledger's `trainer_battles`) wins alone decide: k = the won battles naming the boss at any
  badge count, and the upcoming fight is the (k+1)-th in that order. Without a log, the earliest fight not behind
  the current segment (`segment_index` of the read badge count); no badges either: the earliest. The badge count is
  not used with a log because a rival's extracted segment need not match the badge count it is fought at
  (odyssey-01: May won at 0, 1, 2 and 5 badges against segments badge-1, badge-1, badge-3, badge-5). One sheet stays flat as before; several come as `{name, segment, sheets: [each _boss_view in
  full], note}` and the note says the variant is the player's call (no pick by the run's starter or gender, as
  D-287/D-288 keep). The name's other entries are `other_ids: [{id, segment}]` (was a bare id list). All fights
  behind the run: `{name, note, other_ids}`. A name whose entries have no segment at all keeps the old {error,
  did_you_mean, matches}. `boss_info(id)` is unchanged, and a query that normalises to one boss's id ("MAY-529",
  "may 529") counts as that id. `next_boss` gives every sheet of the segment boss's fight
  (same key); `vs_party=True` adds `matchup`/`exp` to each sheet. recap's `next_boss.id` becomes the id list for a
  multi-sheet fight.
- **Why:** a name used to return either one sheet or an error listing every fight, so the player had to guess the id
  of the current fight and could miss a variant of it. The maps are part of the key because one segment can hold two
  separate fights of one name (Seaglass May: Route 103 and Rustboro, both badge-1).
- **Cost if wrong / revisit when:** the entry order within a segment is the extractor's, not proven story order; a
  hack whose same-segment fights are listed out of story order would show the later one first. Two fights at the
  same maps in one segment would merge. Order by a story/flag field if extraction ever gives one.
- **Refs:** pipeline/nuzlocke/lookups.py (`_fight_key`, `_fight_view`, `_upcoming_fight`, `next_boss`),
  pipeline/mcp_server.py, pipeline/guide.py, pipeline/run/recap.py, tests/test_lookups.py, tests/test_mcp_tools.py;
  D-287, D-288.

### D-290 · 2026-12-02 · general: travel_to's no_path names a still object standing on the only way (`blocked_by`)
- **By:** claude (task from the user's live-run session)
- **Scope:** general
- **Context:** odyssey-01 (Seaglass), Lilycove City: `buy("Antidote", town="Lilycove City")` gave failed/no_path while
  rival May stood on (27,7), the only way to the Department Store door (she is talked to from (27,8) facing up). Objects
  that never move are walls for the planner (round-4 ruling accepted in D-197), so the tool said nothing about her.
- **Decision:** on travel_to's live-grid no_path (the open warps the live grid cannot reach, `tried_warps`), re-plan to
  each such warp, nearest first, with the still objects lifted (moving objects and the closed story-gate cells kept). If
  that finds a way, every still object on it goes into `blocked_by` [{local_id, name, kind, at, talk_from, facing}]
  (`beaten` is copied from room_objects for trainers; an unbeaten or unknown trainer's hint says talking may start a
  battle; name: the trainer name from room_objects, else "object local id N (kind)"; `talk_from`: the tile before it on that
  way; `facing`: the step into it) and the hint says "the way is blocked by <who> at (x,y): talk to them (interact
  facing <dir> from (x,y)) or they may move after a story event". `trip_stop` passes `blocked_by` on, so buy, sell,
  heal_at_center and the PC tools carry it. Nothing new is walked, talked to or pressed; the player decides.
- **Why:** tools report state truthfully; a silent no_path left the player with no lead.
- **Alternatives:** walking up and talking automatically (rejected: play logic belongs to the player); lifting every
  object (rejected: a moving NPC is no wall, only a cost).
- **Cost if wrong / revisit when:** a goal on the player's own map reports walk_to's unreachable hint (which already
  names objects), not `blocked_by`; extend if a live case shows a no_path that is not on the live-grid branch.
- **Refs:** pipeline/exec/travel.py `_still_blockers`, `trip_stop`; pipeline/guide.py (walking); pipeline/mcp_server.py
  travel_to docstring.

### D-291 · 2026-12-02 · general: heal_at_center lists `centers` only when the player must pick a Center
- **By:** user
- **Scope:** general
- **Decision:** `heal_at_center` attaches `centers` (and `steps_note`) only on the stops where the player has to choose a Center: interrupted/choose_center (the pick is not the nearest), interrupted/trainer_ahead (the hint offers another Center with `town=`) and failed/no_path. Every other result (done, a wild battle, encounter_at_risk, dialogue, ...) keeps `center` only (which one and why). The `center.why` no longer points at `centers`. `buy`/`sell` already attach their list (`sold_at`) only on not_sold_here and no_path, so they are unchanged.
- **Why:** The full list was about 4k tokens on every result in live play, including a stop for a wild battle on the way, where it is no use.
- **Cost if wrong / revisit when:** trainer_ahead pays the list (about 4k tokens) even when the player just fights through; drop it from `CENTERS_STOPS` if players never pick another Center there.
- **Refs:** pipeline/exec/field.py `CENTERS_STOPS`, pipeline/mcp_server.py, pipeline/guide.py

### D-292 · 2026-12-02 · general: grind never falls back to another move at 0 PP; it stops so the player heals (supersedes D-283's fallback, refines D-175)
- **By:** user
- **Scope:** general
- **Decision:** `grind` (D-175) fights only with the chosen move. D-283's out-of-PP fallback (the next damaging slot with PP, `move_fallback`) is removed. Before the first battle, or between battles, the chosen move at 0 PP stops with interrupted/no_pp, nothing pressed, hint: heal at a Pokémon Center, or restore PP with an item the bag holds (named only from the bag, by items.json `effect.pp`), then call grind again. Inside a battle the open battle goes back to the player with interrupted/no_pp as before: never another move, never Struggle.
- **Why:** user ruling: "When moves are out of PP during grind, it causes higher faint possibility. It's better to get healed first then continue to grind."
- **Alternatives:** keep the slot-order fallback (rejected by the user).
- **Cost if wrong / revisit when:** more grind calls when a move runs dry; revisit if the player keeps passing another move by hand anyway.
- **Refs:** pipeline/exec/grind.py `_pp_hint`, `_grind`, `_grind_battle`; pipeline/mcp_server.py `grind`; pipeline/guide.py help("grind"); D-175, D-283.

### D-293 · 2026-12-02 · rom:seaglass-3.0: the Magma Hideout comes before the Slateport harbor scene
- **By:** overseer (ROM finding, answering the player's q002)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** In Seaglass 3.0 the Slateport Harbor scene (9.9 (8,11)-(8,14), needs var 0x40A0 == 1; sets flag 821, which moves the Aqua Hideout grunt) is unlocked only by Maxie's battle in the Magma Hideout (24.91 (16,21), script 0x082D640C, `setvar 0x40A0, 1` at 0x082D6501, the only such setvar in the ROM). The run is sent to the Magma Hideout (Tabitha, Maxie Lv37-39) before Slateport and the Aqua Hideout. Numbers D-290..D-292 are taken by unmerged fix branches.
- **Why:** The player followed a walkthrough's Slateport step, found no scene, and the extracted data named var 0x40A0 as the need but no setter (the extractor records flag setters, not var setters).
- **Cost if wrong / revisit when:** if the harbor scene still does not fire after Maxie, read the var live. Extracting var setters is a separate fix (run notes 482).
- **Refs:** docs/live-run-notes.md items 481-482; roms/seaglass-3.0-b9f4d332/extracted/triggers.json 9.9, bosses.json maxie-601.

### D-294 · 2026-12-02 · general: battle_turn / learn_move previews stay as they are
- **By:** user ("Leave it. Don't change")
- **Scope:** general
- **Decision:** No trimming of the per-turn `state_summary` returned by `battle_turn` and in-battle `learn_move`. A read-only study of 953 singles and 62 doubles turns from odyssey-01 measured about 4 KB (~1.2k tokens) per singles turn and ~9.5 KB (~2.7k tokens) per doubles turn; ~85% is decision data (`mine`, `theirs`, `switch_ins`). Pure-redundancy cuts would save only ~13% (singles) / ~16% (doubles).
- **Why:** The cost is moderate, not severe, and any change to what the player decides from risks a death; the saving does not justify it.
- **Cost if wrong / revisit when:** if long boss fights (Norman 37 turns ≈ 51k tokens) start exhausting the player's context, revisit with the study's no-risk list (doubles `vs` rows repeating the move name, fixed doubles `notes`, empty/null fields).
- **Refs:** run notes 455, 462, 472; study scripts were kept in the session scratchpad only.

### D-295 · 2026-12-02 · general: Strength boulder no_path text tells the truth
- **By:** user (chose to keep boulder solving with the player and only fix the message)
- **Scope:** general
- **Decision:** The `strength` hint in `CLOSED_ALWAYS` (travel_to / bury no_path) now says the route planner treats a Strength boulder as a wall at its starting tile even after it is pushed, and tells the player to push or walk past it by hand (look, walk_to), to leave the map and come back to reset a boulder that blocks the way, then ask_user if still stuck. No pushed-boulder tracking.
- **Why:** Live run odyssey-01 stretch 19 (run notes item 485): bury/travel_to said no_path out of the Magma Hideout after the player had pushed the boulders; the old text "strength puzzles not supported yet" misled. Tracking pushed boulders was rejected: a wrongly pushed boulder can block the way anyway, and puzzle solving is play logic that stays with the player.
- **Cost if wrong / revisit when:** if players keep stalling at boulder maps, revisit tracking boulder positions from RAM.
- **Refs:** pipeline/exec/travel.py CLOSED_ALWAYS; tests/test_travel.py; docs/live-run-notes.md item 485.

### D-296 · 2026-12-02 · general: GitHub main changes only through pull requests
- **By:** user
- **Scope:** general
- **Decision:** Changes reach `main` on GitHub only through a pull request: no direct `git push origin main`, even though the account can bypass branch protection. The working branch is pushed and a PR opened (on request; the PR is never merged by Claude). The local main checkout is still fast-forwarded so the nuz server runs merged code.
- **Why:** A direct push of 2ad09a62 bypassed the repo's "Changes must be made through a pull request" rule.
- **Cost if wrong / revisit when:** local main can drift from origin main until the PR merges; if a PR is squash-merged, reset local main to origin main afterwards.
- **Refs:** push of main c467f325..2ad09a62.

### D-297 · 2026-12-03 · general: a `fly` tool, driven blind and judged by the arrival
- **By:** claude (task from the controller, live run notes 460, 466, 483)
- **Scope:** general; rom:seaglass-3.0-b9f4d332 (fly.json values)
- **Decision:** New `[act]` tool `fly(destination, reason)` (pipeline/exec/fly.py, FlyMixin). The player names a town; the tool refuses with nothing pressed when it is off the overworld, the town is unknown or not visited (`flyable` lists the visited ones), the player is on its map already, the map type does not allow Fly (expansion 1.9.3 overworld.c Overworld_MapTypeAllowsTeleportAndFly: town, city, route, ocean route), no party member with HP left knows Fly, or the Fly badge is missing (only when profile mechanics.field_moves read that badge from this ROM; Seaglass's is the base reference's, so the game answers). Then Start > POKéMON > the first such member > its Fly entry (by text, or for expansion's move-named field-move entries the k-th one in the Pokémon's move-slot order, sFieldMoves names) > the Fly map. The cursor is pushed into the grid's top-left corner (Up+Left x28: region_map.c stops it at the edges), then moved Right/Down to the town's first square (gRegionMapEntries x, y) at 2-frame presses, then A. done/flew only when the player is on the town's map; otherwise failed/wrong_destination or failed/not_flown (the Fly map closed with B, then the menus). The arrival is logged by the recorder's usual before/after map_enter (the call spans the landing, unlike a press_buttons Fly). New extract step `fly` (deps maps, flag_setters) writes extracted/fly.json: sMapHealLocations found by content (the one run of u8[3] {group, num, heal} entries whose map has mapsec i; towns = heal location != 0), the visited flags (the one base F with F + i set only on town i's map), each town's square and size.
- **Why:** No tool flew; by hand it took 12-29 press_buttons calls, blank labels hid unvisited stops, a long press moved two squares, and the Fly arrival in Rustboro had no map_enter.
- **Alternatives:** read the cursor from RAM (sRegionMap is a heap block with no profile symbol: not invented); start from the player's own square (InitMapBasedOnPlayerLocation scales inside a route: more to get wrong than the corner); travel_to choosing Fly (out of scope).
- **Cost if wrong / revisit when:** unverified live: one square per 2-frame press, the Fly map identified only by what A on Fly opened (no `mode_signatures.fly_map`; the tool honours it when present), no yes/no after A in this ROM, the Fly entry order in Seaglass's party submenu, the arrival wait (900 frames). A miss lands elsewhere and says so (wrong_destination). Run `tests/live/test_fly_live.py` on a test run and record the printed `fly_map.cb2` as `mode_signatures.fly_map`. Read-only check of the Seaglass ROM: sMapHealLocations at 0x08955848 (50 entries, 16 towns = vanilla), visited flags 0x86F..0x87E, and the section layout (0x08954294) agrees with gRegionMapEntries for all 16 towns.
- **Refs:** pipeline/exec/fly.py, pipeline/rom/extract/fly.py, pipeline/mcp_server.py `fly`, pipeline/guide.py (walking details), pipeline/rom/doctor.py, pipeline/nuzlocke/engine.py PLAY_TOOLS; tests/test_fly.py, tests/live/test_fly_live.py; roms/seaglass-3.0-b9f4d332/extracted/fly.json.

### D-298 · 2026-12-03 · general: fly review fixes (no cached miss, no blind B, truthful screen)
- **By:** claude (review of feat/fly-tool, via the controller)
- **Scope:** general
- **Decision:** (1) A missing extracted/fly.json is not cached: the next call reads it again, so `nuz extract` works without a server restart. (2) After A on the Fly map, when the Fly map has closed but the map did not change, nothing more is pressed (the field may be locked or a text open): failed/not_flown says so with the frames waited. B is pressed only while the Fly map's own callback2 is still up. (3) When the screen A on Fly opened does not match the profile's `mode_signatures.fly_map`, the result (interrupted/menu_desync) names that screen as left open and presses nothing on it, instead of the runner's "could not close the party menu" text. Amends D-297.
- **Why:** Review findings: a stale cache, a B press on an unknown field state reported as "closed it with B", and a hint naming the wrong screen.
- **Cost if wrong / revisit when:** a not_flown with the Fly map closed leaves the player to check get_state by hand.
- **Refs:** pipeline/exec/fly.py; tests/test_fly.py.

### D-299 · 2026-12-03 · general: fly live-test fixes (field moves named from the ROM, no stale refusal text)
- **By:** claude (task from the controller after live test run-live-checks-4; the user ruled that "HM moves usable without learning them" is player knowledge, not tool code)
- **Scope:** general; rom:seaglass-3.0-b9f4d332 (mode_signatures.fly_map)
- **Decision:** (1) The party submenu's field-move entries are named from the ROM: entry id MENU_FIELD_MOVES + k (MENU_FIELD_MOVES = the item table's length, as before) names sFieldMoves[k], the table found by content (expansion 1.9.3's 14 move ids then FIELD_MOVES_COUNT, exactly once, 2-aligned), its move names from the profile's move table. No new RAM address. When the table is not found (a hack that changed it) the entries stay `<field move>` and fly falls back to the known moves' entries coming first in move-slot order: Fly's rank among the mon's known field moves, valid when the field entries are at least as many as its known field moves (entry_not_found when fewer). (2) fly_refused quotes the message only when it differs from the one read before A on Fly; otherwise "the game refused Fly (text unread)": Seaglass draws its refusal ("can't be used until a new BADGE") without gStringVar4, so the buffer still held "Do what with this PKMN?". (3) Seaglass `mode_signatures.fly_map` = 0x081E1845. (4) `fly_map.unverified` now only when the profile has no fly_map id; the cursor step (one square per 2-frame press) and no yes/no after A are verified. Amends D-297, D-298.
- **Why:** run-live-checks-4: 8/8 flights landed; cb2 0x081E1845 on every flight (init 0x081E15E1 during the fade-in); with HM01 in the bag a Fly user's submenu showed Fly then Cut (Seaglass lists bag HMs the mon has not learned), which read as two `<field move>` entries and failed entry_not_found; the refusal hint quoted the old prompt. Read-only check of the Seaglass ROM: sFieldMoves at 0x0869EEAC, unique, names Cut..Sweet Scent; the submenu table length is 33.
- **Alternatives:** learnset or HM-in-bag checks in fly (ruled out by the user: player knowledge); waiting for gStringVar4 to change (the refusal never goes through it).
- **Cost if wrong / revisit when:** a hack that reorders sFieldMoves but keeps the same ids would not be found (fallback applies). If the init callback ever holds 60 frames, the fly_map check reports menu_desync; widen STABLE_POLLS then.
- **Refs:** pipeline/exec/menus.py (FIELD_MOVES, _field_move), pipeline/exec/fly.py, pipeline/guide.py; roms/seaglass-3.0-b9f4d332/profile.json, profile_report.md; tests/test_fly.py.

### D-300 · 2026-12-02 · general: Nuzlocke story-writing skills, our own small set, brief + run log as inputs
- **By:** user (chose Option B, set the scope, approved design v3)
- **Scope:** general
- **Decision:** build five skills in `.claude/skills/story-*` (beats, shape, draft, review, continuity) plus a
  shared `story-craft.md`, as a general Nuzlocke storyteller. They know the genre and the pipeline's event-log
  format, and nothing about any one story: the teller, cast, tone, format and reader come from an author's
  `brief.md`, and the facts from one or more run logs (several tries per story, citations `<run-id>:eNNNNNN` when
  more than one). The log is true and the rest is invented; the bar is writing that never reads as machine-made.
- **Why:** turning a run into a story by hand-filtering ~10k events was slow and drifted from the facts; the user
  wants reusable craft for any run, not a tool tied to one story.
- **Alternatives:** install haowjy/creative-writing-skills and add run-log skills (prose-first, author-as-only-truth,
  14 skills and 17 agents mostly overridden); a per-story mapping file for the log (dropped: the format is the
  pipeline's own).
- **Cost if wrong / revisit when:** if pages still read as machine-made, or a second kind of log appears that the
  script can't read.
- **Refs:** docs/superpowers/specs/2026-12-02-story-writing-skills-design.md,
  docs/superpowers/specs/2026-12-02-story-writing-skills-options.md

### D-301 · 2026-12-02 · general: record.py `--about` and event keys
- **By:** claude (task 1 of the story-writing plan)
- **Scope:** general
- **Decision:** `load_runs` adds `run`, `qid` and `run_dir` to each event (`run_dir` lets `select` look up species
  names per ROM without a names argument). `--about` matches any name a mon (run + personality) has had, and species
  names only where the event itself names that species: asking for a species does not pull in every later event of a
  mon that once was that species. Only string fields count as names (`map_enter.from/to` are coordinate lists).
- **Why:** `select` has no names parameter in the plan's interface; the real log's `map_enter` crashed a naive match.
- **Cost if wrong / revisit when:** if writers want "everything about the mon that started as X", follow personality
  for species too.
- **Refs:** .claude/skills/story-beats/scripts/record.py, tests/test_story_record.py

### D-302 · 2026-12-02 · general: record.py `--about` with a species name can follow a mon (corrects D-301)
- **By:** claude (task 2 of the story-writing plan, from task 1's review)
- **Scope:** general
- **Decision:** D-301 says asking `--about` for a species does not pull in a mon's later events. That is not always
  true: a mon's first nickname is often its species name (a gift or catch logged before it is renamed), and that
  name lands in the mon's name history, so `--about pebblet` follows that mon through every later event, under any
  later name. A species name that was never a nickname still matches only events that name the species. Behaviour
  unchanged; this entry only describes it accurately.
- **Why:** the name history is keyed by run + personality and holds every nickname, including a default one.
- **Cost if wrong / revisit when:** if writers get unwanted events when asking for a species, drop nicknames that
  equal the species name from the history.
- **Refs:** .claude/skills/story-beats/scripts/record.py (`select`), D-301

### D-303 · 2026-12-02 · general: record.py `--state-at` / `--graveyard` rulings and CLI errors
- **By:** claude (task 2 of the story-writing plan)
- **Scope:** general
- **Decision:**
  - Mons are replayed only from own-mon event types (gift, catch, nickname, evolution, level_up, party_change,
    death). `ko`, `encounter`, `item_used` and others also carry `data.personality`, often a foe's; counting them
    made hundreds of nameless "mons" on a real run.
  - A mon with no nickname is named by its species. A null-personality `level_up` matches the living mon whose
    current name (or species, when unnamed) equals `data.mon`.
  - `inferred` accumulates: a later direct value (e.g. a party_change level) overwrites the value but keeps the
    flag, so a reader knows the log once had a gap there.
  - An evolution whose personality is also null cannot be attached to a mon and is skipped; the species is fixed by
    the next party_change/death that names it.
  - `badges` counts `badge` events; `deaths` counts `death` events, both up to the ref in the ref's run.
  - `reused`: the death's name is in the name history of any other mon in the listed runs (same run included).
  - `--graveyard` uses the first run dir's species names (one story = one ROM).
  - The death line's killer falls back from `cause.attacker.species` to `cause.attacker.species_id`, then
    `cause.opponent` (older logs record only that), looked up in the names; with none of them it shows `?`.
  - CLI errors (missing `events.jsonl`, a bad JSON line, an unknown `--kinds` value, a bad id) print `error: ...` to
    stderr and exit 2. A `--kinds` value is known if it is a group, a grouped type, or a type in the loaded log.
    A broken pipe (piped into `head`) exits 0 quietly.
- **Why:** the brief's inference rules plus what the real logs hold (seaglass tides-01..05, odyssey-01: death
  counts match, no "unknown" species after the type filter).
- **Cost if wrong / revisit when:** a new own-mon event type with a personality must join `MON_TYPES`.
- **Refs:** .claude/skills/story-beats/scripts/record.py, tests/test_story_record.py

### D-304 · 2026-12-03 · general: graveyard `reused` counts only chosen nicknames; one `_killer` helper (refines D-303)
- **By:** claude (task 2 review follow-up from the coordinator)
- **Scope:** general
- **Decision:** a death's name counts as reused only if it is not a species-default name. A default name is any
  species name in the ROM's species list, compared case-insensitively. That covers a gift logged as "Pebblet", and
  it also covers that mon after it evolves, when the name no longer matches its current species. One test covers both
  sides of the rule: the dead mon's name and the other mon's name. `graveyard.cause` and the death line now share
  `_killer(cause, names)` instead of splitting the formatted line on " died to ".
- **Why:** default names are not choices, so matching them made "reused" noisy. Splitting the formatted line broke
  on any nickname containing the separator.
- **Cost if wrong / revisit when:** a nickname chosen to equal some species name is no longer flagged. Track each
  mon's species history if that matters.
- **Refs:** .claude/skills/story-beats/scripts/record.py, tests/test_story_record.py, D-303

### D-305 · 2026-12-03 · general: story craft file, brief template and the leak test
- **By:** claude (task 3 of the story-writing skills plan; rulings from the coordinator noted)
- **Scope:** general
- **Decision:**
  - `.claude/skills/story-craft.md` is editor's guidance in plain prose with made-up weak/stronger examples, about
    180 lines, with the headings the skills cite. Its upstream material (the ten failure modes, the machine
    signals, the reader reward channels) is adapted from haowjy/creative-writing-skills at commit 7dbbe3c, credited
    in `.claude/skills/NOTICE` (Apache-2.0). A test keeps em dashes out of it.
  - `## Formats` fixes the draft layout `metrics.py` parses: `## Page N` with panels `1.` to `4.` for panel-4,
    `## <scene title>` with paragraphs for prose.
  - `brief-example.md` lists both fixture runs (try-1, try-2), oldest first, with Moss as teller (coordinator
    ruling), so a dry run sees the first Flint as an earlier try.
  - The leak test scans every file under `.claude/skills/` (not only `story-*`) for: proper nouns from
    `docs/stories/*/brief.md` and `invented.md`, every run id under `roms/*/runs/`, and every `run.json` `"story"`.
    A proper noun is a capitalised word not at a line or sentence start (after `.!?`, an opening quote or a
    bracket), minus words the same file also uses in lower case and a small set of genre words (Pokémon, Gym,
    Route...). It does not scan `tests/fixtures`, and passes with no stories.
- **Why:** the user's top bar is stories that never read as machine-made, so the shared file must read like an
  editor, not a template; the leak test keeps any one story's names out of the general skills.
- **Cost if wrong / revisit when:** a real name that is also a common word used in lower case in its own brief slips
  through; a genre word missing from the allowlist makes the test fail on a harmless skill line (add it there).
- **Refs:** .claude/skills/story-craft.md, .claude/skills/NOTICE, .claude/skills/story-beats/resources/,
  docs/stories/README.md, tests/test_story_skills.py

### D-306 · 2026-12-03 · general: leak test catches cast-list names and the teller; craft examples vary register (refines D-305)
- **By:** claude (task 3 review fix round 1 from the coordinator)
- **Scope:** general
- **Decision:**
  - The leak test's proper nouns now include the first word of a heading, bullet, numbered or bold line (cast lists
    in `invented.md` use these) and words after quotes or brackets; only a plain paragraph's first word and words
    after `.!?` count as sentence starts. Each brief's front-matter `teller` is added as a name unless it is "none".
  - To keep that wider net quiet, a candidate is dropped if its own file or the skill text uses it in lower case:
    a word the skills use as ordinary vocabulary is not a leaked name.
  - `story-craft.md` says its examples show a move, not a register (the brief and `voice_samples` set the
    register), and adds two loud/comic stronger examples next to the quiet ones.
- **Why:** review found `## Name`, `- Name: trait` and a quoted YAML teller all slipped through D-305's heuristic;
  and every stronger example was the same deadpan prop beat, which would teach one house style.
- **Cost if wrong / revisit when:** a real name that is also a common word the skills use in lower case is not
  checked; switch to an explicit cast list in the brief if that matters.
- **Refs:** tests/test_story_skills.py, .claude/skills/story-craft.md, D-305

### D-307 · 2026-12-03 · general: story-beats skill writes material in five fixed sections
- **By:** claude (task 4; rulings from the coordinator)
- **Scope:** general
- **Decision:**
  - `.claude/skills/story-beats/SKILL.md` first checks the brief's `runs`, `teller` and `format` and that each run
    folder has an `events.jsonl`; anything missing, or a brief id `record.py` rejects, stops the skill to ask the
    author.
  - It always passes every run in the brief to `record.py`, oldest first, so ids are qualified the same way in all
    calls. With several runs it also reads `--graveyard`, `--kinds run_end,whiteout` and `--state-at <span.from>`.
  - Material goes to `<story folder>/material/<span-name>.md` with `## Candidate beats`, `## Scene openings`,
    `## What the player felt`, `## Earlier tries` (only with more than one run) and `## What the log can't tell`.
    No plan, no coverage list; narration only as paraphrased fact and feeling ("no narration" in one line if
    none); NPC dialogue, being the game's own text, may be quoted.
  - The step-5 dry run was done by the implementer, following the skill as written, because subagents were not
    allowed in this task; an independent dry run happens in task 8. It added the run-end read and the
    no-narration line.
- **Why:** the spec's story-beats section and intent: material, not a plan; two required inputs; output that
  never reads as machine-made.
- **Cost if wrong / revisit when:** the implementer's own dry run can't show what a fresh reader of the skill
  misses; revisit after task 8's independent run.
- **Refs:** .claude/skills/story-beats/SKILL.md, tests/test_story_skills.py, docs/superpowers/specs/2026-12-02-story-writing-skills-design.md

### D-308 · 2026-12-03 · general: record.py lines name the place; story-beats example made up from scratch (fixes D-307)
- **By:** claude (task 4 review fix round 1; ruling from the coordinator)
- **Scope:** general
- **Decision:**
  - Every `record.py` story line carries the event's `map_name` when it has one, as `<id> · <type> @ <place> ·
    <text>` (`try-2:e000011 · death @ Route 2 · ...`); with no `map_name` the `@ <place>` part is left out.
  - `story-beats/SKILL.md` drops "weather" from scene openings (it is no pipeline event, and the fixture uses it as
    an unknown type) and says the place comes from the line, or is not named.
  - The skill's example is now made up from scratch, sharing no name, species or id with the fixtures, so task 8's
    dry run on `brief-example.md` can't pass by copying it.
- **Why:** review found scene openings promised places the tool never printed, and the old example asserted
  routes and "the same way" deaths that `record.py` didn't show (one Flint died to a trainer's Gustling, one to a
  wild one).
- **Cost if wrong / revisit when:** lines get longer; if the place makes them hard to scan, move it to the end.
- **Refs:** .claude/skills/story-beats/scripts/record.py, .claude/skills/story-beats/SKILL.md, tests/test_story_record.py, D-307

### D-309 · 2026-12-03 · general: record.py turn lines show our mon left on low HP (refines D-308)
- **By:** claude (task 4 review fix round 2; ruling from the coordinator)
- **Scope:** general
- **Decision:** a `turn` line adds `<target> left at <hp_after> HP` for each hit in `data.hits` with
  `side: "foe"` that our mon survives (`hp_after` > 0), after `used <move>`, joined with `; `. The fixture's try-2
  turn (e000004) now carries a foe hit leaving the Sproutling at 3 HP. The story-beats example cites a turn id for
  its 3 HP clause, and the candidate list points at the "left at N HP" line.
- **Why:** close calls on low HP are a core beat in the spec, and before this the tool could not show a mon's own
  HP after a hit it survived (ko lines show only the KO'd foe, `--state-at` has no HP). Real turn events carry
  `data.hits` (checked read-only in a real run's events.jsonl).
- **Cost if wrong / revisit when:** every surviving hit is listed, so a long fight's lines grow; filter to low HP
  only if lines get noisy. Hits our side takes from something other than a foe move (poison, recoil) are not shown.
- **Refs:** .claude/skills/story-beats/scripts/record.py, tests/test_story_record.py, tests/fixtures/story/roms/fixture-rom-a/runs/try-2/events.jsonl, .claude/skills/story-beats/SKILL.md, D-308

### D-310 · 2026-12-03 · general: battle lines name mons by nickname; status hits skipped (refines D-309)
- **By:** claude (task 4 review fix round 3; ruling from the coordinator)
- **Scope:** general
- **Decision:**
  - The fixture now names our mon by nickname in battle data, as real runs do: try-2 e000004's foe hit targets
    "Moss", and e000005's ko attacker is "Moss". The turn line reads `used Vine Lash; Moss left at 3 HP`.
  - A "left at N HP" note appears only for a hit with a truthy `damage`. Status moves (no damage, `hp_after` equal
    to `hp_before`) add nothing.
  - `--about` now also matches the attacker and target names in a turn's `data.hits`, so `--about Moss` finds the
    close call. Because battle data uses nicknames, `--about <species>` no longer finds battle lines for a named
    mon, only outcome lines. The test now expects that.
- **Why:** real hits name a mon by nickname once it has one. In real runs, status moves turned every turn line into
  "X left at 19 HP" noise.
- **Cost if wrong / revisit when:** follow a mon by its nickname. If species search over battles is wanted, resolve
  it through the personality history.
- **Refs:** .claude/skills/story-beats/scripts/record.py, tests/test_story_record.py,
  tests/fixtures/story/roms/fixture-rom-a/runs/try-2/events.jsonl, D-309

### D-311 · 2026-12-03 · general: story-shape and story-draft skills
- **By:** claude (task 5 of the story-writing skills plan)
- **Scope:** general
- **Decision:**
  - `story-shape` starts from the teller (premise, the previous episode's ending, open setups in `invented.md` and
    earlier shapes' `## Setups`), then asks the author 2–3 open questions before proposing. It writes
    `<story folder>/shapes/<episode>.md` with front matter `status: proposed`, and sets `status: agreed` only on the
    author's word. Without material for the span it stops and offers `story-beats` rather than reading the log raw.
  - Agreement is recorded in that front matter. `story-draft` refuses unless the shape says `status: agreed`; if the
    author says they agreed in chat, it asks them to confirm and sets the field.
  - `story-draft` runs `record.py --state-at` on each id under `## Log beats it needs` before writing, so outcomes on
    the page match the log. Alternate takes go to `<story folder>/episodes/<episode>-takes.md`, headed
    `## Page N, take B: <variable>`, one variable each, only on the pivotal pages the shape names.
  - Inventions the draft leans on are listed for the author and reach `invented.md` only once confirmed, as in
    `story-shape`.
- **Why:** the spec makes the shape the step that protects the writing and says nothing is drafted until it is
  agreed; a field in the file makes that checkable by the next skill instead of a memory of the chat.
- **Cost if wrong / revisit when:** an author who edits a shape by hand must also set the status. If takes in a
  separate file get lost, move them under the episode.
- **Refs:** .claude/skills/story-shape/SKILL.md, .claude/skills/story-draft/SKILL.md, tests/test_story_skills.py

### D-312 · 2026-12-03 · general: alternate takes live in takes/, not episodes/ (supersedes part of D-311)
- **By:** claude (task 5 review fix round 1; ruling from the coordinator)
- **Scope:** general
- **Decision:** `story-draft` writes alternate takes to `<story folder>/takes/<episode>.md`, never into `episodes/`.
  `episodes/` holds only episode files. `docs/stories/README.md` now lists `material/`, `shapes/`, `episodes/` and
  `takes/`.
- **Why:** review found `ep-03-takes.md` sorts after `ep-03.md` and is usually newer, so `story-shape` ("the latest
  file in episodes/") and `story-draft` ("the previous episode's last page") would open the next episode from a
  take the author never picked, and later smell metrics would count takes as episodes.
- **Cost if wrong / revisit when:** one more folder per story. Revisit if takes need to sit beside the page they vary.
- **Refs:** .claude/skills/story-draft/SKILL.md, docs/stories/README.md, tests/test_story_skills.py, D-311

### D-313 · 2026-12-03 · general: story-review skill and smell metrics
- **By:** claude (task 6; rulings from the coordinator)
- **Scope:** general
- **Decision:**
  - `story-review/scripts/metrics.py` reads a draft in the craft file's layout and prints `pages`,
    `digits_per_page`, `cited_share`, `log_order_share` and `top_template_share`, rounded to 3 places. Text before
    the first `## ` heading (a title) and front matter are not pages; a draft with no `## ` heading is one page.
    Units are numbered panels when a page has them, otherwise paragraphs.
  - `digits_per_page` counts numbers (runs of digits), not digit characters, outside citations and panel markers:
    "12 HP" is one number in the reader's eye.
  - Log order: bare ids are run 0; qualified ids follow `--runs`, then any run id not in it, sorted. A pair counts
    only when it strictly rises, so the same id cited twice is not "in order".
  - "Has quoted speech" means a straight or curly double quote in the unit. Unquoted bubble labels are not seen.
  - `story-review` runs four lanes (editor, the brief's `reader` as a first-time reader, voice, machine signals),
    writes every finding as quote, loss, suggestion, prints the metrics as numbers with no target, never revises,
    and hands what is open to the author after two rounds.
  - Test text is made up and shares no names with the story fixtures (the brief's sketch used a fixture name).
- **Why:** the spec asks for numbers for the author, not pass/fail; a target would turn them into a template to
  write toward, which is itself a machine signal.
- **Cost if wrong / revisit when:** a brief whose conventions write speech without quotes gets no speech signal in
  `top_template_share`; teach it the conventions' labels if that matters. The skill was checked by structure test
  only, not by pressure scenarios with subagents.
- **Refs:** .claude/skills/story-review/SKILL.md, .claude/skills/story-review/scripts/metrics.py,
  tests/test_story_metrics.py, tests/test_story_skills.py

### D-314 · 2026-12-03 · general: story-continuity skill and the seeded error
- **By:** claude (rulings from the plan's controller)
- **Scope:** general
- **Decision:**
  - `story-continuity` checks a draft, `invented.md`, the brief and any sibling files the author names against
    `record.py --state-at` for every cited id: names, species, alive or dead, badges, deaths. Each line takes the
    state at the nearest citation at or above it on its page. It reports (page, quoted line, claim, log fact with
    qid, evidence) and never fixes. It appends only to `issues.md`: log self-contradictions with both ids (the later
    entry counts, nothing blocks) and stale brief facts (the log beats the brief; the brief is never edited).
  - An `inferred` or `unknown` value is reported as such, never as a contradiction. But a recorded evolution event
    is a fact even when its new species is inferred: a page showing the old form after it is a contradiction.
    Found in the dry run: Moss's species at `try-2:e000009` is inferred, so the bare rule would have hidden the
    seeded error.
  - Seeded-error fixture `tests/fixtures/story/seeded-error-draft.md` (panel-4, Moss drawn as a Sproutling on the
    page cited `[try-2:e000009]`).
  - The `## Formats` example in `story-craft.md` no longer uses fixture names (Moss, Flint, Route 2, try-2); it uses
    made-up ones, so a dry run on the fixtures cannot copy it (carried from Task 6's review).
  - The skill's examples are made up and share nothing with the fixtures.
- **Why:** spec story-continuity; calls 3, 4 and 8.
- **Cost if wrong / revisit when:** the dry run was done by the implementer following the skill, not by a fresh
  subagent, so it shows the skill can reach the seeded error, not that a new reader will. Rerun it with a fresh
  agent. The other examples in `story-craft.md` still use fixture names (by design, its line 7 says so).
- **Refs:** .claude/skills/story-continuity/SKILL.md, .claude/skills/story-craft.md,
  tests/fixtures/story/seeded-error-draft.md, tests/test_story_skills.py, tests/test_story_record.py

### D-315 · 2026-12-03 · general: inferred clears once the log records the value (supersedes part of D-314)
- **By:** claude (controller ruling after Task 7 review)
- **Scope:** general
- **Decision:**
  - `record.py --state-at`: a field leaves `inferred` as soon as an event in the walk records it directly (a
    snapshot giving species or level). At `try-2:e000009` Moss is Sprouthorn, level 7, `inferred: []`, because the
    party_change at `try-2:e000008` records both. Between the evolution and that snapshot (`try-2:e000006`,
    `try-2:e000007`) the flags stay.
  - Supersedes the part of D-314 that said the seeded error depends on the recorded-evolution rule. The seeded
    error is now a plain contradiction. The rule stays in `story-continuity`, scoped precisely: between an
    evolution and the mon's next snapshot, the new species is inferred or unknown, but the old form after the
    evolution event is still a contradiction.
  - The seeded-error draft no longer says where its error is; the explanation moved to the test's docstring, and
    the test asserts the draft has no comment and never names the error.
- **Why:** a stale `inferred` flag made the skill treat recorded facts as soft, so it would under-flag
  contradictions for any mon ever inferred. A draft that names its own error makes a fresh-agent dry run worthless.
- **Cost if wrong / revisit when:** `level` inferred from a personality-less `level_up` and then contradicted by a
  later snapshot takes the snapshot (last write wins), same as before.
- **Refs:** .claude/skills/story-beats/scripts/record.py, .claude/skills/story-continuity/SKILL.md,
  tests/fixtures/story/seeded-error-draft.md, tests/test_story_record.py, tests/test_story_skills.py

### D-316 · 2026-12-03 · general: record.py notes a missing species file; back-to-back evolutions stay unknown
- **By:** claude (final-review fix wave, findings I3 and M12)
- **Scope:** general
- **Decision:**
  - When a run's `extracted/species.json` is missing, `record.py` prints one `note:` line per missing file on
    stderr and goes on: exit 0, stdout unchanged, species print as `#N`.
  - A species-less evolution looks ahead for the mon's next snapshot, but stops at that mon's next evolution. Two
    evolutions in a row give the first one `unknown`; before, it took the final form from the later snapshot, which
    is a guess.
  - A recorded species followed by a species-less evolution is inferred again (already true; now tested).
  - `fixture-rom-b` deliberately has no `species.json`, though the spec said the second ROM would have its own. It
    is the fixture that tests the `#N` path, and the skills now say a `#N` species never goes on a page.
- **Why:** final review I3 (nothing said what `#N` means or that names were missing) and M12 (the look-ahead
  skipped past a second evolution).
- **Cost if wrong / revisit when:** a hack that logs every evolution species-less and evolves twice between
  snapshots will show `unknown` more often; that is the honest answer. Add a species.json to fixture-rom-b only with
  a second fixture ROM that keeps the `#N` path covered.
- **Refs:** .claude/skills/story-beats/scripts/record.py, tests/test_story_record.py

### D-317 · 2026-12-03 · general: story-craft gets a Range section; citations follow the shape's log beats
- **By:** claude (final-review fix wave, findings I2, I5a and M1)
- **Scope:** general
- **Decision:**
  - New `## Range` in `story-craft.md`, between "Nuzlocke as a source of story" and "Failure modes": the place that
    hurts and the place that breathes are told at different distances and speeds, one moment plays out in real time
    while the rest compresses, each episode takes one risk the brief allows, and one image does the work instead of
    a simile habit. Short guidance, not a checklist. `story-shape`, `story-draft` and `story-review` read it.
  - Citations: cite the ids the shape lists under `## Log beats it needs`; cite a battle turn or an NPC line only
    when the page quotes it or turns on it. A citation goes at the end of the panel or paragraph, not "a line".
- **Why:** the end-to-end draft read "competent but too even", and cited 10 of 17 paragraphs because "cite only log
  beats" read as "cite every log fact".
- **Cost if wrong / revisit when:** if drafts start forcing a "risk" into every episode as a set piece, cut that
  line back to a mention under Failure modes.
- **Refs:** .claude/skills/story-craft.md, tests/test_story_skills.py

### D-318 · 2026-12-03 · general: story skills fix wave after the final review (supersedes part of D-314)
- **By:** claude (final-review fix wave, findings I1, I2, I3, I4, I5b-f, M2-M11, M13, M14)
- **Scope:** general
- **Decision:**
  - **Continuity state (supersedes D-314's "nearest citation at or above it on its page"):** a line takes the state
    at the nearest citation in its own page or scene, above or below it; never one borrowed from the page before,
    since pages do not run in log order. A page with no citation is checked only against what holds for the whole
    span: who is dead at `span.from`, who is alive at `span.until`. With no span, the run's first and last printed
    ids, or ask the author.
  - **Levels (goes beyond D-314):** a `--state-at` level is the lowest the mon can be there. A higher page level is
    not a finding; a lower one is. In `story-continuity` and `story-draft`.
  - **`#N` species:** beats, draft and continuity say a `#N` species is one the ROM's data does not name; neither
    it nor an invented name goes on a page. It goes under "What the log can't tell" or is reported as unknown.
  - **No span:** beats reads the whole log and names the material file from the first and last printed ids; shape
    takes the only file in `material/`, or asks which when several fit.
  - **Register:** draft reads "The log is a skeleton", "Nuzlocke as a source of story" and "Range"; the breathe and
    hurt places must read differently; with empty `voice_samples` it asks for a few lines or a three-line voice
    sketch first; the reread names the flattest page and the most used sentence build. Beats drops "an evolution, a
    badge" from good candidates. Draft does not run metrics.py.
  - **Smaller rulings:** every skill asks for the story folder and never guesses one under `docs/stories`; each run
    path is its own argument (zsh does not split a variable); shape's example questions only show the kind, and the
    death question is gone; editing an agreed shape resets it to `proposed`; review findings suggest what to try
    except in the reader lane; continuity says when `invented.md` is missing, creates `issues.md` only to append an
    entry, and gives a log line id for recorded events and the `--state-at` field for state; beats writes the
    author's answers under each question and shape reads them, and confirmed inventions go to `invented.md`;
    "previous episode" means the one before this one, ask if unclear.
  - The beats example file name no longer uses a fixture run id (`try-2`).
- **Why:** final whole-branch review of the story skills (I1 to I5, M1 to M14).
- **Cost if wrong / revisit when:** a page set at two moments with one citation will be checked at that citation
  for both; if that misfires, ask drafts to cite per scene. Deferred on purpose: M15 to M22.
- **Refs:** .claude/skills/story-{beats,shape,draft,review,continuity}/SKILL.md, tests/test_story_skills.py

### D-319 · 2026-12-03 · general: story-craft Range leaves the direction of hurt and breathe open (refines D-317)
- **By:** claude (re-review of the final fix wave; user approved the fix)
- **Scope:** general
- **Decision:** `## Range` no longer says where it hurts the telling gets close, slow and short. It says the hurt and
  breathe places must differ and that how is a choice that changes between episodes (close and slow, far off in
  one plain sentence, one long run-on). "Play one moment in real time" and "one risk per episode" become "often"
  and "most episodes", not quotas. story-draft points at Range instead of listing the levers.
- **Why:** a fixed direction gave every peak the same clipped register, itself a machine signal.
- **Cost if wrong / revisit when:** if drafts lose contrast again, tighten with examples, not a rule.
- **Refs:** .claude/skills/story-craft.md, .claude/skills/story-draft/SKILL.md

### D-320 · 2026-12-04 · general: `fly` picks its user from the learnsets; discovery records whether HMs work unlearned
- **By:** user (design), claude (implementation)
- **Scope:** general
- **Decision:** Supersedes D-328's "until then a Fly user must know Fly". (1) `fly`'s candidates are healthy, non-egg party members that know Fly or can learn it (Fly among the species' `tm` moves in extracted/learnsets.json, matched by name); knowers first, then the rest in party order; only the first candidate is tried. None: no_fly_user, nothing pressed. Without learnsets.json only knowers count, and the hint says so. (2) The first candidate's party submenu is read. Fly listed: fly as before. An untaught candidate whose menu has no Fly and no unnamed `<field move>` entry: failed/fly_not_learned, menus closed with B, nothing flown. The D-299 fallback for unnamed entries applies to knowers only; an untaught candidate with unnamed entries is entry_not_found. (3) New profile fact `mechanics.field_moves.unlearned_hm_use` (true/false; absent = unknown) with an evidence line, set by the new discovery step `hm_unlearned` (`nuz discover <rom> --only hm_unlearned`, a pressing step, test runs only): from the overworld, with an item teaching a field move in the bag and a party member that can learn that move but does not know it, it opens that member's submenu, reads it and backs out with B. `world_graph` extraction keeps the fact when it rewrites field_moves. `fly` uses it for an untaught candidate: false → fly_not_learned up front; true → hm_not_in_bag up front when no item teaching Fly (items.json `tm_move_name`) is in the bag; absent → the menu check decides. A candidate with an unread move name (it might be Fly) gets none of the "not learned" refusals: the menu decides, and a menu without Fly is entry_not_found with "a move unread" in the hint.
- **Why:** D-328: in Seaglass a Fly-compatible Pokémon flies without learning Fly; base Emerald needs the move learned. The data (learnsets) picks who could fly and the game's own menu or the discovered fact says whether it may; nothing is hard-coded per ROM.
- **Alternatives:** trying the next candidate when the first one's menu lacks Fly (rejected: more presses through menus for an unlikely case; the hint names who and what to teach).
- **Cost if wrong / revisit when:** `hm_unlearned` is untested live: run it on a Seaglass test run (expect true) and on vanilla Emerald (expect false). A game listing Fly only with the HM in the bag but with `unlearned_hm_use` unknown is answered by the menu check (fly_not_learned names the HM).
- **Refs:** pipeline/exec/fly.py, pipeline/rom/discover/hm_unlearned.py, pipeline/rom/discover/core.py, runner.py, pipeline/rom/extract/world_graph.py, pipeline/guide.py; tests/test_fly.py, tests/test_discover_gate.py; D-297, D-299, D-328.

### D-321 · 2026-12-03 · general: HM users may be borrowed from the bench or the graveyard (soft rule)
- **By:** user
- **Scope:** general
- **Decision:** When no party Pokémon can use a needed HM field move, the player may take a benched (over-cap) Pokémon into the party only to use the HM, then bench it again at once; if no living Pokémon can, a dead one may be taken out only for that use and put back in the graveyard box. It is a soft rule and game knowledge for the player (lessons board, briefs), not code. `fly` keeps refusing with no_fly_user when no party member knows Fly.
- **Why:** Stretch 21 benched Antinous (the run's only Fly user) over the cap; Seaglass HM moves otherwise need a party member that can use them.
- **Cost if wrong / revisit when:** the rules engine still refuses `pc_withdraw` of a Pokémon over the cap ("stays in the box until the cap rises") and anything in the graveyard box or dead ("not withdrawn"), and the user ruled to keep those refusals: when they block, the player relies on future encounters for an HM user. The aim is that the player plans Pokémon usage and levels (keep an uncapped HM user in reach) so it never gets there.
- **Refs:** docs/live-run-notes.md items 496-501; pipeline/nuzlocke/engine.py PC rules (pc_withdraw/unbench).

### D-322 · 2026-12-03 · general: train to the level cap last, right before the leader; keep a buffer into gyms (refines D-287)
- **By:** user
- **Scope:** general
- **Decision:** D-287's "bring every member to the cap before a boss" is timed: first clear (or avoid) every other trainer in the gym, then train to the cap right before the leader. Going into a gym, the team keeps a level buffer under the cap, since gym trainers' exp fills it. Swapping the lead does not protect a Pokémon at the cap: with Exp. Share on every party member gains exp, so a Pokémon at the cap leaves the party (PC deposit) before more exp battles, or Exp. Share goes off and it stays out of battle, and it rejoins for the boss. Player guidance only (lessons board and stretch briefs), no code change.
- **Why:** Odyssey-01 s21: training to the cap before the Mossdeep gym, then its trainers' exp, put Antinous and Phemius over the cap and benched them before Tate & Liza.
- **Cost if wrong / revisit when:** if players keep over-levelling, move the habit into the default guide text.
- **Refs:** D-287; docs/live-run-notes.md item 500.

### D-323 · 2026-12-03 · general: exp_over_cap stays a safe upper bound; an object in the way stays the player's call
- **By:** user
- **Scope:** general
- **Decision:** (1) `exp_over_cap` / the cap-exp warning is not a fault: it is meant as a conservative upper bound (about 2x the real gain on Seaglass), since not every ROM has a soft cap and exp management should err on the safe side. Run notes 474 is closed as intended behaviour. (2) `heal_at_center` / `travel_to` stopping because an object stands in the only way is not a fault either: a tool cannot fix it, and the stop hands the decision back to the player (D-290's `blocked_by` names the object).
- **Why:** User review of the "known tool bugs" list in the stretch briefs, 2026-12-03.
- **Cost if wrong / revisit when:** if players bench or under-level because the warning overstates, revisit with a tighter estimate.
- **Refs:** docs/live-run-notes.md 474; D-290.

### D-324 · 2026-12-03 · rom:seaglass: Mossdeep gym is walked by hand; statues reset when the gym is left
- **By:** user
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** Inside the Mossdeep gym the player moves with `step` (and `look`/`screenshot`), not `walk_to`/`travel_to`/`heal_at_center`: the switch-driven statues are too complex for the travel tools. Leaving the gym resets the statues, so after each re-entry the switches (green x2 for the east pocket, blue/red for the north-west) are set again. No tool change.
- **Why:** q004 (stretch 26): the east pocket closed again after the player left to heal; `walk_to` plans on the static map and stepped on switches unseen (run notes 517, 518).
- **Cost if wrong / revisit when:** if another ROM's gyms need the same, consider making the travel tools aware of moving statue objects.
- **Refs:** docs/live-run-notes.md 512-519; q003, q004.

### D-325 · 2026-12-03 · rom:seaglass: odyssey-01-5, a "1.5 run" that resumes the lost run with every Pokémon alive
- **By:** user (claude did the setup)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** odyssey-01 stays as it ended (status lost), as the archive. A new run `odyssey-01-5` (story odyssey) is a copy of it that resumes from the state saved right after the Tate & Liza white-out (Mossdeep City, party healed by the game). In the copy: (1) events.jsonl drops its 15 `death`, 15 `faint` and 1 `run_end` events, so the ledger sees every Pokémon alive and the run active, and also the lost Tate & Liza battle's `battle_start`/`battle_end` and the `whiteout` (otherwise the engine's tail check, which judges a log that ends in an unjudged lost battle, ends the run again on the first action: it did, once, in stretch 28); (2) rules.yaml moves `pc.graveyard_box` from `last` (BOX14, which holds the nine earlier dead) to `BOX13` (empty), so they can be withdrawn; (3) run.json is active again, with `continues: odyssey-01`. Every other rule stays, including the level cap: Calypso, Antinous and Phemius (Lv43, cap 42) stay benched until the cap rises. Deaths from here on count as normal. Data only: no code change, no cheats (the game had already healed everyone; the boxed dead read full HP).
- **Why:** The user wants to see the agent play the end game after it reached the 7th gym with Sonnet; they asked to keep the run log and give back every teammate, the dead included.
- **Alternatives:** a code-level revive (a `nuz recover --revive` event that clears deaths, run_over and the tail, keeping the full history): offered after the tail check fired; the user chose the log patch.
- **Cost if wrong / revisit when:** odyssey-01-5's events are not a faithful history of deaths before e017011. Use odyssey-01 for that. If 1.5 runs become common, add a proper revive mechanism.
- **Refs:** roms/seaglass-3.0-b9f4d332/runs/odyssey-01 (archive), runs/odyssey-01-5 (its recovery event names the state); docs/live-run-notes.md 523.

### D-326 · 2026-12-03 · rom:seaglass: story frame of the 1.5 run: Odysseus wakes after seven years on Calypso's island
- **By:** user
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** The story line of odyssey-01-5 (D-325) is Odysseus waking after seven years on Calypso's island (Ogygia). The Mossdeep defeat is the long exile, and the fallen crew return to his side. The player narrates in that frame from the resume on. The motifs are the return, the lost years, the crew regathered, Calypso (the benched Azumarill) left behind, and Ithaca as the goal. It is recorded as `story_frame` in the run's run.json for the comic writer. Narration only: no rule or code change.
- **Why:** The user wants the revival told inside the Odyssey theme, not as a reset.
- **Cost if wrong / revisit when:** if a story bible (story.yaml) is added, move the frame there.
- **Refs:** runs/odyssey-01-5/run.json; D-325.

### D-327 · 2026-12-03 · rom:seaglass: odyssey-01-6, a "1.6 run" after the Maxie loss, made the D-325 way
- **By:** user (claude did the setup)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** odyssey-01-5 stays as it ended (lost to Maxie at the Space Center, 7 badges), as the archive. `odyssey-01-6` is a copy that resumes from the state saved right after that white-out (stop-20261203-191632.ss0, Mossdeep City, the party healed by the game). The copy's events.jsonl drops all `death`, `faint` and `run_end` events, plus the lost Maxie battle's `battle_start`/`battle_end` and the `whiteout` (16 events). run.json is active with `continues: odyssey-01-5`. The graveyard stays BOX13 (nothing was buried). Every other rule stays. Checked with `save_game` (done, no run_end, run active) and `pc` (all alive, cap 46, nobody over). Story frame: after Calypso, Poseidon's storm wrecks the raft (the Maxie wipe) and Odysseus washes ashore on Scheria, the Phaeacians' island, with the crew restored. Narration only.
- **Why:** The user asked to continue the same way as 1.5 after the Maxie loss.
- **Cost if wrong / revisit when:** each revival repeats a hand log patch; if more follow, the code-level revive offered under D-325 would be cheaper and keep the history whole.
- **Refs:** runs/odyssey-01-5 (archive), runs/odyssey-01-6; D-325, D-326; docs/live-run-notes.md 529.

### D-328 · 2026-12-04 · rom:seaglass: Fly needs a party Pokémon that CAN learn Fly, not one that knows it
- **By:** user
- **Scope:** rom:seaglass-3.0-b9f4d332 (the `fly` tool's check is general)
- **Decision:** In Seaglass a Pokémon does not need to learn Fly to use it, but the party must hold a Pokémon that can learn Fly (HM02-compatible), with HM02 in the bag. `fly`'s no_fly_user check (D-297/D-299: a healthy party member that KNOWS Fly) is too strict here: it refuses a party whose Fly user is compatible but has not learned it. The s31 refusal itself was right (the four tried were not compatible). The tool fix is open: it must read what the game shows (the party submenu's Fly entry, or the ROM's own compatibility data), with no hack-specific code. Until then a Fly user must know Fly (Aeolus does).
- **Why:** The user stated the mechanic after the overseer called the knows-Fly check an open point (notes 547).
- **Cost if wrong / revisit when:** with the check unchanged, a Fly-compatible but untaught Pokémon is refused and a move slot is spent on Fly; fix it when the tool is next touched.
- **Refs:** pipeline/exec/fly.py (no_fly_user); D-297, D-299; docs/live-run-notes.md 547, 550.

### D-329 · 2026-12-04 · general: live-run entries renumbered D-321 to D-328 on merging main
- **By:** claude (the user asked to push main)
- **Scope:** general (bookkeeping)
- **Decision:** The live-run branch had numbered its entries D-300 to D-307 while main took D-300 to D-319 for the story skills. On merging main they became D-321 to D-328 in the same order (D-300 → D-321 … D-307 → D-328); none had been pushed. D-320 (the fly learnset user) kept its number. References in docs/live-run-notes.md were updated; commit messages before the merge still say the old numbers.
- **Why:** Two branches picked the next free number at the same time.
- **Cost if wrong / revisit when:** an old commit message cites D-30x for a live-run decision: read it as D-32x (+21).
- **Refs:** D-320 to D-328.

### D-330 · 2026-12-04 · general: rules key `encounters.exempt_maps`: a catch there uses no area and is never used
- **By:** user (the ruling); claude (the design)
- **Scope:** general (first use: rom:seaglass, Pacifidlog "Scuba Safari", maps 0.57 and 0.61)
- **Decision:** Ruling: Seaglass's Scuba Safari minigame needs a caught Pokémon to score and its prize (HM07 Waterfall) is needed to finish; Pacifidlog's encounter is already spent. The user allows one catch there that uses no area, is no catch for the dupes clause, and is boxed and never used. Design, ROM-independent: (1) `encounters.exempt_maps` in rules.yaml maps quoted "group.num" map ids to a reason (default `{}`; an unquoted id, a YAML float, or a non-mapping is a load error). (2) The encounter verdict on an exempt map is `exempt` ("<reason> (rules.yaml exempt_maps): uses no area; the catch is benched for good"), checked after shiny and not_counted and before everything else (area used, dupes, first_per_area): uses_area false, catchable (CATCHABLE), and travel's on_wild="run" may run from it. A shiny keeps the shiny verdict there (a normal, usable catch under the shiny clause). (3) The catch event carries `exempt: <reason>`; the ledger fold keeps the family out of families_caught and puts the mon in `exempt` and `unusable`, so the D-177 never-fielded machinery covers it (switch, lead, choose_party, D-209/D-206 checks). `_unusable` answers it first, whatever static_and_gift_count, with `rule_blocked: exempt_catch: …`, so pc_withdraw and unbench refuse it. While it is in the party every result's `warnings` (and get_state/team) say to deposit it with pc_deposit. It is still nicknamed and its name counts for uniqueness. (4) help("rules") lists the exempt maps in one line when any are set.
- **Tester fixes:** map ids with a leading zero ("0.057", "00.57") are a load error. On an exempt map, `find_encounter`/`fish` skip the area checks (no "already used", no "one encounter"); with an empty Balls pocket they stop with encounter_at_risk "nothing can be caught" (confirm=True goes ahead; walks are not stopped), and `walk_encounter` gives no one-chance note.
- **Why:** The minigame's prize is mandatory and its catch gains the run nothing; boxing it for good keeps the Nuzlocke honest. Reusing D-177 keeps one never-fielded path.
- **Alternatives:** a one-off manual override per catch (not re-foldable); enforcing "one catch" in the tool (not built: the overseer removes the key from the run's rules.yaml once the HM is won).
- **Cost if wrong / revisit when:** a second catch on an exempt map is also allowed and boxed (harmless to the run, but more than the ruling's one); an exempt map with its area still unused gives exempt catches, never the area's real one.
- **Refs:** pipeline/nuzlocke/rules.py, engine.py (_verdict, _unusable, catch event, warnings), ledger.py (exempt, EXEMPT_CATCH), lookups.py (unusable_warnings), pipeline/exec/travel.py, pipeline/guide.py, pipeline/rom/templates/rules.yaml; tests/test_nuzlocke_engine.py, tests/test_guide.py; D-177, D-206, D-209.

### D-337 · 2026-12-04 · general: world-graph land regions per elevation level; waterfalls carry a surfer down; the "can learn" HM rule
- **By:** claude (the overseer's brief; item 3 is the user's D-328 ruling)
- **Scope:** general (found on rom:seaglass-3.0-b9f4d332, Victory Road B2F 24.45)
- **Decision:**
  1. **Regions per level.** `_Regions._flood` unions states (tile, elevation carried there) with `enter_elevation` itself (the old `_linked` copy, which let a 15 tile join every level, is gone; underwater maps use the same function). A 15 tile belongs to the region of each level that reaches it: `Labels.levels` {tile: {elevation: region}}; the plain value is the lowest. `regions_of` (every region of a tile), `region_at` (a player's own tile at his elevation) and `label_states` take any label dict. Consumers: the player's tile (`_locate`, `_live_nodes`, field's `_foot_regions`) resolves by `state.elevation`; a `travel_to` target tile, ride/door fronts, obstacle sides, Mach and `_cross` candidates use every region of the tile. In the build, connections carry the elevation to the next map, ledges land at the hop's elevation, surf and the free water-to-land step judge each state, gate-cluster rings take every region of a bridge tile (shortcut, commented). Warps, script warps and dives keep the tile's lowest region. `REGION_RULES` = 8. Seaglass changes on six maps only (0.34, 0.35, 24.43, 24.44, 24.45, 24.47; +7 nodes).
  2. **Waterfall down.** A waterfall is in the game's ForcedMovement table and pushes south (`ForcedMovement_PushedSouthByCurrent`, checked in pokeemerald field_player_avatar.c), so `behaviors.current_dir` gives it "south": the navigator plans down a waterfall and never up it. A `waterfall` edge from the pool above to the one below carries `down: true`; travel's gate check opens it with no badge or HM, and the executor surfs onto it (`_cross`) instead of the Waterfall prompt (only a surfer facing north gets that). Up stays the field move. A `travel_to` target off every region (a waterfall, an obstacle, a wall) stays bad_target, now naming the nearest tile one can stand or surf on (`nearest`).
  3. **"hm_can_learn".** `field_move_rule` returns it when the profile's `mechanics.field_moves.unlearned_hm_use` is true (D-320); absent or false keeps the scripts' rule. Travel's gate check then needs the HM in the bag and a party member that knows the move or has it among its species' `tm` moves (extracted/learnsets.json, read through fly's loader); unread party or no learnsets.json: closed as unknown. The refusal says none in the party can; boxed candidates are not named (the PC is not read for a plan).
- **Why:** odyssey-01-6 on Victory Road B2F: the bridge at (14,20) and the floor under it were one region (349 tiles), so travel handed the walk to walk_to, which refused correctly, and no route over the lake was planned. The real way: Surf at the west shore, down the western waterfall, the lower pool, ashore at (13,17).
  4. **Tester fixes:** `REGION_RULES` was left at 7 (only its comment said 8), so a rules-7 graph was taken and a new node id raised KeyError: now 8. Seaglass's world_graph.json is regenerated in this commit (extraction_report.md not: a one-step run rewrites it without the other steps). Field's closed-gates hint picks, of a two-level tile's regions, the one the fewest closed gates reach. Learnsets are read once per file version (path + mtime), not on every leg.
- **Cost if wrong / revisit when:** other ROMs' stored graphs must be regenerated (`uv run nuz extract <rom-id> --only world_graph`); until then travel refuses with world_graph_stale. Seaglass's profile has no `unlearned_hm_use` yet, so the new rule waits for `nuz discover <rom> --only hm_unlearned` (or a hand-set fact). A down edge whose region touches the waterfall's top and the other its bottom is assumed to land there; a sideways entry is not modelled. Not run live.
- **Refs:** pipeline/world/graph.py (Labels, regions_of, region_at, label_states, _flood, states), pipeline/world/behaviors.py (current_dir), pipeline/exec/travel.py (_region_at, GateView.check / party_can, _do_edge, travel_to), pipeline/exec/field.py (_foot_regions), pipeline/rom/field_moves.py (field_move_rule); tests/test_world_graph.py, tests/test_navigator.py, tests/test_travel.py; D-134 (surf from a bridge), D-320, D-328.

### D-338 · 2026-12-04 · general: rules key `level_cap.league`: one cap for the whole Elite Four + Champion run
- **By:** user (the ruling); claude (the design)
- **Scope:** general (first use: rom:seaglass, cap 58)
- **Decision:** Ruling: the Elite Four and the Champion are fought in one series with no way back to a PC, so the cap for that whole run is one cap, the Champion's highest level, from the moment the last badge is won (the player must be able to train to it before entering). Design, ROM-independent: `level_cap.league` in rules.yaml, `"per_boss"` (default, today's per-segment caps, unchanged) or `"champion"` (anything else is a load error). With "champion", `rules.level_cap` (the one computation shared by the engine, state.json and the look-ups) returns the last segment's cap once the badge count reaches the number of badge segments, before `segment_index` is asked, so an unnamed or unfinished league battle never makes the cap unknown. Before the last badge nothing changes. `next_boss` still names the next league boss when it can, and gives the cap even when the segment is unknown (`unknown: ["segment"]`). grind, candies, bench/unbench, previews and team/get_state over-cap marks follow, as they all read that function. help("rules") says the league cap is the Champion's highest.
- **Why:** per-member caps (49, 51, …) would bench mons mid-series with no PC to swap in; the ruling makes the league one segment for capping.
- **Alternatives:** merging the league segments in bosses.json (ROM data, not a rule); the Elite Four's first member's cap (not the ruling).
- **Cost if wrong / revisit when:** a hack whose league has a PC between members, or a post-game segment after the Champion (the last segment would no longer be the Champion's).
- **Refs:** pipeline/nuzlocke/rules.py (Rules.league_cap, level_cap), pipeline/nuzlocke/lookups.py (next_boss), pipeline/guide.py, pipeline/rom/templates/rules.yaml; tests/test_league_segments.py.

### D-339 · 2026-12-04 · general: `level_cap.league: champion`: the cap is checked once, then lifted for the league run; the Champion's segment by kind
- **By:** user (the ruling); claude (the design); tester (the segment bug)
- **Scope:** general (first use: rom:seaglass, cap 58)
- **Decision:** Ruling: under `league: champion` the cap is checked once, before the first Elite Four battle: every party member must be at or under the Champion's cap to enter. From the start of the first Elite Four battle the cap is lifted (no PC visit is possible to bench anyone), so a Pokémon that grows past it mid-league stays valid. Design: (1) the league cap is the cap of the segment with `kind == "champion"`, falling back to the last segment (a post-game segment after the Champion no longer moves it; supersedes D-338's `segments[-1]`). (2) `rules.cap_lifted` is true under "champion" past the last badge once the ledger has a trainer battle (ended, or open: the new `RunLedger.trainer_begun` = trainer_battles plus the open one) at that badge count whose trainer text names an `elite_four`/`champion` segment's boss, or whose lead species is such a boss's lead with no text or with a text naming the boss's class but a misread name ("ELITE FOUR SIONEY"); a text naming another trainer never lifts. An unnamed battle with no lead read does not lift it (the cap stays enforced). Each battle carries its own badge count, so the lift holds through an unread badge read (no cap_unknown; next_boss says cap_lifted with badges unknown). It is derived from logged events, so a re-fold keeps it. recap carries `level_cap_lifted` too. (3) `level_cap` returns None while lifted, so every consumer drops the cap: bench/unbench, battle-start and switch-in checks, exp_over_cap/catch_level_cap, team over_cap marks, grind and the candies. (4) Lifted is not unknown: `RulesEngine.cap_unread` (and grind's check) excludes it, so no cap_unknown refusal; `team`/`species_info` give `level_cap_lifted`, `next_boss` `cap_lifted`, state.json `level_cap_lifted`, all the same text; bench's refusal says the cap is lifted. help("rules") says it is checked once, then lifted for the rest of the league. (5) Choice: the lift lasts to the end of the run (losing ends the run; post-game is out of scope). `per_boss` never lifts.
- **Why:** the series allows no PC, so a cap that rises past a member mid-series could only bench by refusal with no way to comply.
- **Alternatives:** lifting at the last badge (would allow over-cap entry, against the ruling); lifting only after Sidney's end (the ruling says from the start of the battle).
- **Cost if wrong / revisit when:** a hack with a PC inside the league, a post-game segment where the cap should apply again, or a Victory Road trainer sharing an Elite Four member's lead species with its name unread (lifts early).
- **Refs:** pipeline/nuzlocke/rules.py (cap_lifted, LIFTED, level_cap), ledger.py (trainer_begun), engine.py (cap, cap_unread), lookups.py (_put_cap, lifted, next_boss), run/state.py, mcp_server.py (grind), guide.py; tests/test_league_cap_consumers.py; D-338.

### D-340 · 2026-12-04 · rom:seaglass: profile fact `unlearned_hm_use: true` set from the user's ruling
- **By:** user (the ruling, D-328); claude (recording it)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** `mechanics.field_moves.unlearned_hm_use` is set to true in Seaglass's profile.json, with an evidence line naming the ruling and saying the `hm_unlearned` discovery step has not confirmed it yet. With it, travel's gate check uses D-337's "hm_can_learn" rule (the HM in the bag and a party member that knows or can learn the move) instead of "hm_in_bag" alone, and `fly` takes the true path (D-320).
- **Why:** the user ruled that in Seaglass an HM works unlearned but a Pokémon that can learn it must be in the party ("hm_in_bag" alone would plan a Surf or Waterfall leg with nobody able to use it). The discovery step presses buttons and runs only on a test run, and a real run is playing.
- **Alternatives:** wait for `nuz discover seaglass-3.0-b9f4d332 --only hm_unlearned` on a test run (kept as the check: its result overwrites this).
- **Cost if wrong / revisit when:** if the game in fact lists an HM move only once learned, travel would plan field moves the menu does not offer; the discovery run settles it.
- **Refs:** roms/seaglass-3.0-b9f4d332/profile.json; D-320, D-328, D-337.

### D-341 · 2026-12-04 · general: shop fixes: SELL's quantity read as the offer, a stray BUY backed out with one B, a shop left open closed before a goal
- **By:** claude (fix from the live run odyssey-01-6, Seaglass)
- **Scope:** general (found on rom:seaglass-3.0-b9f4d332)
- **Decision:** (1) SELL's quantity window is read back by the offer, not "×N": each Up must make gStringVar4's last "¥<amount>" equal the one-unit offer × N; opening is seen as any "¥" amount (the money box). BUY is unchanged. (2) When the interact at a clerk lands in the buy list or the sell bag (not the clerk menu), one B is pressed and, if the clerk menu shows, the goal goes on; else B out as before (no_clerk_menu). (3) Every field-menu goal (`_goal_run`: buy, sell, use_item, PC, ...) called off the overworld first closes a shop left open by hand with B: the buy list, the sell bag, or the clerk menu while the player faces a places.json clerk one or two tiles ahead (across a counter); the result says `closed_shop`. Any other screen is refused as before, but the hint now says what is open (the message text, advance_dialog or choose), from `_not_walkable`.
- **Why:** (1) expansion 1.9.3 item_menu.c: PrintItemSoldAmount writes "×N" then the offer to gStringVar4, and InitSellHowManyInput then prints the money box, so "×N" is never there at rest; every sell of more than a stack of one failed with menu_desync (06:54 '…¥2440' was the player's money, 06:57 too). Only one-item stacks ever sold. (2) The Sootopolis stall's script is msgbox (waits for A), message, waitmessage, pokemart: with instant text the A that closes the msgbox is still new in the frame the menu task first runs, so it chooses BUY (07:00, both the tool's and the player's interact landed in the list). (3) A hand sale left "anything else?" and the clerk menu open; sell and use_item refused with a hint that did not say what to press (06:56, 07:01).
- **Alternatives:** reading the quantity from the bag task's data (no symbol for it); fixing interact not to press A before a menu (the double use of one A is the game's, a player sees it too); closing any 3-entry menu (could cancel someone else's question).
- **Cost if wrong / revisit when:** a sell price whose unit offer is 0 cannot step (refused as menu_desync); a clerk standing three tiles away behind a wider counter is not recognised (refused with the hint instead). Revisit if a ROM's sell window prints the count last again.
- **Refs:** pipeline/exec/mart.py (shown_yen, pick_quantity, _reach_clerk, _close_shop), pipeline/exec/items.py (_goal_run); tests/test_mart.py.

### D-342 · 2026-12-04 · League lobby: heal_at_center finds an off-camera nurse; a map with a nurse and a clerk names both
- **By:** claude (fix round during odyssey-01-6)
- **Scope:** general (first seen: rom:seaglass-3.0-b9f4d332, map 16.10)
- **Decision:** (1) `heal_at_center` matches the nurse by her local id, not by an object on her tile. Not live (the game has not spawned her: too far from the camera, as D-224's `spawned: false`) means walk to her template tile as usual; `nurse_not_found` only when her object is live somewhere else (the hint says where). (2) `place_names.derive` joins every places.json kind on a map in PLACE_KINDS order: a map with a nurse and a clerk is "<town>: Pokémon Center and Mart" (before, the places sort put the mart first and it won alone). (3) Fault 3, `bench` failed/unreachable on Victory Road 1F at (31,15): a misread, already fixed by D-337. The rules-7 graph made 24.43's upper and lower floors one 644-tile region, so travel planned the south door (15,40), which walk_to rightly refused; the rules-8 graph puts (31,15) at elevation 3 in 24.43:0 with the north exit (39,5). The refusal text is unchanged.
- **Why:** odyssey-01-6, 2026-12-03T20:49:42: in the League lobby (16.10) the player entered at (9,11) with the nurse at (3,2) nine rows away, so only the clerk was live and the tile check failed; walking to (3,4) and talking healed at once. The same map read "Ever Grande City: Mart".
- **Alternatives:** a camera spawn-window check (more code, needs the window per ROM); naming the lobby "Pokémon League" (no source says so).
- **Cost if wrong / revisit when:** a Center whose nurse is hidden by a flag is walked to and fails as no_heal_prompt instead of nurse_not_found.
- **Refs:** pipeline/exec/field.py (heal_at_center), pipeline/world/place_names.py (derive), pipeline/guide.py; tests/test_field.py, tests/test_place_names.py; D-224, D-337.

### D-343 · 2026-12-04 · learn_move answers a move tutor's or relearner's forget question; a script's party screen is named
- **By:** claude
- **Scope:** general (first seen: rom:seaglass-3.0-b9f4d332, odyssey-01-6 e023375..e023427)
- **Decision:** (1) `field_learn_move` takes the question by either wording ("Should a move be deleted and replaced with X?", or the relearner's "...make room for X?"), on the party menu or on another screen (the relearner's own, "other"), turning its pages as before; and it takes the "Which move should be forgotten?" page (which waits for an A) by pressing that one A and going on to the forget screen. After the forget A it waits (bounded) while a stale "which move..." text is still up (the relearner's fade back), and stops its A loop when the field's dialogue returns (the relearner's script line); `_scenes` then closes it. Skipping (`forget=None`) off the party menu is refused with nothing pressed (`not_supported`): the relearner's No leads to "Give up trying to teach?", which goes back to its move list, not "did not learn". (2) A finished learn logs `move_learned` from the party diff as before; a learn finished by hand was and is caught by the recorder's `moves_read` (it was logged at e023426), so the cast holds the move either way. (3) When a script leaves the party screen open (mode unknown, `screen` party_menu), advance_dialog's and choose's script_lock hint says the party screen is open instead of the generic unknown-screen advice; the recorder keeps that hint out of dialogue lines.
- **Why:** the live call stopped at "Which move should be forgotten?" (after the player's YES) with not_my_turn: the field path required the text "should a move be deleted" and a YES/NO, and knew neither the relearner's wording nor the "which move" page. The choose before it was not a misread: the YES was taken and the party screen opened, but its hint called it a full-screen scene like a title screen.
- **Alternatives:** a full relearner tool (choose the Pokémon and the move): not asked; the lists stay by hand with press_buttons.
- **Cost if wrong / revisit when:** a hack whose tutor writes the move only after more pages, or whose forget screen has another callback2 (then learn_move still says not_my_turn); a stale "make room for" in gStringVar4 on an unrelated "other" screen would be read as the question.
- **Refs:** pipeline/exec/items.py (field_learn_move, ASK_WORDS), pipeline/exec/dialogue.py (PARTY_SCREEN_HINT), pipeline/run/recorder.py; tests/test_field_learn_move.py, tests/test_dialogue.py.

### D-344 · 2026-12-04 · The grid tells rocks, boulders and trees apart; a refused target on or next to an item names where to stand and the facing
- **By:** claude
- **Scope:** general (first seen: rom:seaglass-3.0-b9f4d332, odyssey-01-6 q011 on 24.44, e023091 on 0.34, e023200..e023202 on 0.25)
- **Decision:** (1) `room_objects` gives an object whose script is one of the world graph's obstacle scripts (graph notes "obstacle scripts", read by `Nav.obstacles`) the kind `rock` (Rock Smash), `boulder` (Strength) or `tree` (Cut); `text_grid` draws them `R`, `S`, `C` (lower case when not live). The legend entry for each is added only when its mark is in the rows (as GATE_LEGEND is), so the plain worst case stays inside D-194's 880 characters; a window that draws all three marks adds at most 60. (2) `travel_to`'s bad_target for a tile one can not stand on, and `walk_to`'s occupied / unreachable, now say what the ROM puts on the tile (an item ball or hidden item from script_events by x, y; else an obstacle by its script; else the object's local id), or an item ball / hidden item orthogonally next to it, and name the orthogonal tile to stand on with the `interact` facing: a tile of the map's regions, on foot unless the thing is on water, at its elevation (0 and 15 match any), the player's own region first, then the nearest, and a plain tile before one with a one-way edge (MB_IMPASSABLE_*; kept when it is the only one). An item whose flag is set in the state (as `find_item`'s `taken`) is not named as there: on the target it says "the <item> once here is already taken" with no tile; next to a wall it is not named. travel_to's `nearest` is that tile and `face` the facing. Without ROM map data the refusal says what it said before.
- **Why:** the grid drew rocks and boulders as the same `O`, so the player took a rock for a boulder at Victory Road B1F. The bad_target hint took the nearest tile in the region label, which counts surfable water: on Route 119 it named (23,42), a water tile from which interacting did nothing; on Route 110 the player aimed at walls next to the ball and got tiles diagonal to it.
- **Alternatives:** the obstacle legend always in the base LEGEND: breaks the 880-character worst case (902).
- **Cost if wrong / revisit when:** a hack whose item ball needs a facing across a ledge or a counter (the orthogonal rule names none or the wrong one); a tile with both an item event and another object names the item.
- **Refs:** pipeline/world/grid.py (OBSTACLE_KIND, OBSTACLE_LEGEND), pipeline/exec/executor.py (room_objects, room_grid, walk_to), pipeline/exec/travel.py (_events, _obstacle_scripts, _what_is_on, _pickup_hint, travel_to); tests/test_grid_ball_hint.py.

### D-345 · 2026-12-04 · bury with no route to a PC says the death is recorded and to bury at the next PC; a singles switch refuses one dead by the rules
- **By:** claude
- **Scope:** general (first seen: rom:seaglass-3.0-b9f4d332, odyssey-01-6, Glacia's room 16.2)
- **Decision:** (1) When `bury`'s walk to a Center ends failed/no_path (travel_to's "no route" reason; `_reach_pc` now also passes on travel's `closed`, `tried_warps`, `live_nodes`, `blocked_by` and `no_exit`), `bury` returns failed/`no_pc_reachable` with the hint "<nick>'s death is recorded; no Pokémon Center PC can be reached from here; it stays in the party and must not be sent out; call bury again at the next PC", plus "nothing was pressed" when no step was walked. The route detail leaves the hint and stays in those fields. Where travel's no_path still leaves a way (someone to talk to, `blocked_by`; a map whose exits are scripted, now marked `no_exit` by travel) the reason stays `no_path` and the hint keeps the death sentence without the "no PC" claim, then "The way to a PC: " and travel's hint. `not_on_graph` keeps its own reason: it says where the player is not, not that no PC is reachable. (2) Checked: `team` and the state's `nuzlocke.dead` mark the dead; the battle actor refuses moves and items for a dead active one and doubles refuse switching one in (rule_blocked); a later `bury` at a PC works. Missing: the singles switch (`_check_switch`) refused only by HP, so a dead one revived by a scripted heal could be switched in. It now uses `orders._check_slot`, the doubles' shared check (rule_blocked for one dead by the rules), with no "switch:" prefix, as its other messages.
- **Why:** after Elpenor fainted in the Elite Four, `bury` said "no route in the world graph, even with every gate open..." which is about route planning and not what the player needs: the death is recorded, the League rooms lead only on, and the burial waits for the next PC.
- **Alternatives:** keeping the route hint after the sentence (too long to help here).
- **Cost if wrong / revisit when:** a no_path from a bug in the graph (not a true dead end) now reads as "no PC reachable"; the route detail is still in the result's fields.
- **Refs:** pipeline/exec/pc.py (bury, _reach_pc), pipeline/exec/travel.py (travel_to: no_exit), pipeline/battle/actor.py (_check_switch), pipeline/guide.py; tests/test_pc.py, tests/test_singles_dead_refusal.py, tests/test_bury_no_pc.py, tests/test_singles_switch_check.py.

### D-346 · 2026-12-04 · general: a shop stall on a street map is a mart; a shop variant shut now does not sell; not_sold_here names the asked town's shut marts only
- **By:** claude (fix from the live run odyssey-01-6, Seaglass)
- **Scope:** general (first seen: rom:seaglass-3.0-b9f4d332, Petalburg City 0.0 objects 10 and 11)
- **Decision:** (1) `find_places` keeps a shop object on a map with connections as a mart with `outdoor: true` and its `when` (supersedes the interior-only rule of D-117's places step); a map whose header can not be read is still skipped. Seaglass gains six: Petalburg 0.0 objects 10 and 11 (10 badge variants each), Slateport 0.1 objects 24, 25, 36 (the market), Pacifidlog 0.15 object 4. (2) The clerk is reached by the existing `_nurse_spot` rule (A works across one MB_COUNTER tile): Petalburg's stall stands at y=9 behind counters at y=10, so the stand tile is (x, 11) facing up; the walk to the clerk now takes the caller's `confirm` (a street can hold encounter tiles; indoors nothing changes). (3) `travel_to("mart")` / "<town> mart" leaves out `outdoor` marts (arriving on a street is not arriving at a mart), and so does sell's own nearest-open-mart route when a clerk is shut; buy and sell on a street with a stall use it, but a street with a stall is never "inside a Mart": buy's seller search still runs there (it keeps the street when the stall sells the item, else walks to the Mart that does). (4) `_clerks` with the state drops a shop variant whose own `when` reads failing (a badge or story flag unset), so `_sellers`/`sold_at` see what is on sale now. (5) not_sold_here's `closed_marts` names, in the asked town (or this Mart, or anywhere with no town), only clerks with a shop variant listing the item that is shut now (the clerk, or every such variant), with what opens them; an item no shop ever lists names none.
- **Why:** `buy("Choice Band", town="Petalburg City")` was refused not_sold_here with eight badges though the stall sold it: places.py dropped every shop object on an outdoor map since its first version (7fb37873, "marts skipped (shop object on an outdoor map)"), with no logged reason: it guarded only the assumption that a mart is a building one warps into (travel_to "<town> mart" ending inside), which (3) keeps. The hint said "`closed_marts`: shut until a story step" whenever any mart anywhere was shut. Leftovers needs flag 2175 (set at the Hall of Fame): that refusal was right, and now says so.
- **Alternatives:** routing travel_to("<town> mart") to the stall's stand tile (one target per call; buy already does it); naming every shut mart (noise unrelated to the town asked).
- **Cost if wrong / revisit when:** a hack whose stall clerk is talked to from a tile the counter rule does not give (refused no_access_to_clerk); a non-shop script that reaches `pokemart` on a route would now be a mart. The world data must be regenerated: `nuz extract <rom> --only places`.
- **Refs:** pipeline/rom/extract/places.py (find_places), pipeline/exec/mart.py (_shut_now, _clerks, _shut_for, _reach_clerk), pipeline/exec/travel.py (_resolve_place), pipeline/guide.py; roms/seaglass-3.0-b9f4d332/extracted/places.json; tests/test_mart.py, tests/test_places.py, tests/test_outdoor_marts_rom.py, tests/test_outdoor_marts_independent.py (an independent tester's checks; its two strict xfails, a street counted as inside a Mart and no-town `closed_marts` naming marts that never sell the item, are fixed), tests/test_league_lobby.py.

### D-347 · 2026-12-05 · general: the play lessons that carry between ROMs live in help("strategy"); the per-ROM lessons board keeps only ROM facts
- **By:** user asked to distill the Seaglass runs' general learnings into the playing habits; claude wrote it
- **Scope:** general
- **Decision:** A `strategy` help topic (`practices`: team, levels and exp, encounters, boss fights, gauntlets, habits) holds the general play lessons of runs odyssey-01, -01-5, -01-6 and tides-03..05, with no hack-specific names. One HABITS line points to it. The per-ROM `player-lessons.md` keeps only ROM facts.
- **Why:** every player on every ROM and run gets the lessons through `instructions()`; a git-ignored per-ROM board does not carry to a new ROM.
- **Alternatives:** more HABITS lines (the instructions cap is 12,000 characters).
- **Cost if wrong / revisit when:** a lesson that turns out hack-specific: move it to that ROM's `guide_notes`.
- **Refs:** pipeline/guide.py (TOPICS["strategy"], HABITS), tests/test_guide.py.

### D-348 · 2026-12-05 · Verify League admission and record a completed run

- **Scope:** ROMs with extracted League bosses and progression segments.
- **Decision:** For Champion-cap rules, check the ready party before input in the first Elite Four room. Lift the cap only on a recorded admission with the first trainer and eligible party verified. Record a single win after the ordered League sequence is confirmed. Verified earlier logs can reconcile an active run's metadata.
- **Why:** A lead Pokémon's level alone did not prove eligibility. League completion could leave the run active and still name the Champion as its next boss.
- **Refs:** `pipeline/nuzlocke/{engine,ledger,lookups,rules}.py`, `tests/test_league_admission_and_finish.py`.

### D-349 · 2026-12-05 · Keep recovery and operator handoff aligned with the active run

- **Decision:** Serialize goals, handoff and recovery through the session lock. Certify goal-start and clean-stop checkpoints against their event IDs and file digests. Recover only when the checkpoint preserves the recorded game progress. Rules are read once per goal and context resets on a session change, handoff or recovery.
- **Why:** Loading an older state can leave the emulator behind the rules ledger. Cached rules and battle context also need to follow file edits and session changes.
- **Refs:** `pipeline/run/{control,saves}.py`, `pipeline/mcp_server.py`, `tests/test_{mcp_session_switch,operator_control,run_saves}.py`.

### D-350 · 2026-12-05 · Diagnose runs with recorded outcomes, route observations and opt-in replay

- **Decision:** Build the report and route view from run events. Record only observed navigation tiles and transitions, with bounded history. Capture one selected goal on demand with bounded bridge timing evidence and an anchor. Verify replay against the matching ROM and mGBA in a temporary session.
- **Why:** Operators need to see where a goal stops, how often it repeats, and whether the recorded inputs reproduce the behavior in isolation.
- **Refs:** `pipeline/run/{report,route,replay}.py`, `tests/test_{run_visibility,goal_replay}.py`.

### D-351 · 2026-12-06 · Remove goal capture and replay (supersedes that part of D-350)

- **Decision:** Drop `nuz capture`, `nuz replay` and the bridge trace code before merge; `bridge.lua` is back to its earlier state. The run report and route view of D-350 stay.
- **Why:** User choice. About 750 lines on the path all live play uses, replaying button presses only; no bug yet needs it.
- **Cost if wrong / revisit when:** a failure that the save state and event log cannot reproduce.
- **Refs:** PR 9.

### D-352 · 2026-12-06 · Story replay treats a canceled evolution as not happened

- **Decision:** `story-beats` skips `evolution` events with `decision: "cancel"` when working out species, and words the beat as a stopped evolution.
- **Why:** Cancel events carry `to_species`, so a canceled Torchic read as Combusken.
- **Refs:** `.claude/skills/story-beats/scripts/record.py`, `tests/test_story_record.py`.

### D-353 · 2026-12-06 · Recovery and stop work as before (supersedes the checkpoint certification in D-349)

- **Decision:** No checkpoint digests and no "would rewind the ledger" refusal. `recover` loads the named or newest state; `stop` always saves before closing mGBA. The operation lock, operator control and context reset of D-349 stay.
- **Why:** User choice: D-230 stands. The certification also rejected goal saves once their goal ended and every older save, and `stop` could close mGBA without saving.
- **Refs:** `pipeline/run/saves.py`, `pipeline/launch/launch.py`.

### D-354 · 2026-12-06 · League entry warns, a win does not lock, order is not assumed (supersedes D-348)

- **Decision:** An over-cap party in an Elite Four room before the first League battle gets a warning, and a `league_entry` rule_note when the battle starts; nothing is refused. The cap lifts on any League boss battle, matched by trainer id, trainer name or D-339's lead evidence. Champion beaten after every Elite Four boss, in any order, records `run_end won` once; play tools keep working, and a later loss is a `post_game_loss` note.
- **Why:** User choices: warn only, because Emerald-style room doors lock behind the party; keep playing after a win. A fixed order and trainer ids only do not hold across ROMs.
- **Alternatives:** refuse in the room (strands); refuse at the doorway (needs warp data per ROM).
- **Cost if wrong / revisit when:** the player ignores the warning; or a nameless trainer sharing a boss's lead lifts the cap after the last badge.
- **Refs:** `pipeline/nuzlocke/{rules,engine,ledger}.py`, `tests/test_league_admission_and_finish.py`.

### D-355 · 2026-12-06 · Read-only tools skip the operation lock; operator resume can be forced

- **Decision:** `[look]` tools (except `screenshot`, which logs an event) do not take the machine-wide lock. `nuz operator resume --force` skips the screen check; a reason is still required and logged.
- **Why:** A look could wait minutes behind `start.sh`; a ROM whose screen reads `unknown` could never resume.
- **Refs:** `pipeline/mcp_server.py`, `pipeline/run/control.py`, `tests/test_operator_control.py`.

### D-356 · 2026-12-06 · Damage calc follows the ROM's mechanics generation (supersedes D-230 #4)

- **Decision:** The calc uses `rules_for(profile)["gen"]`; unknown stays Gen 9. Vanilla Emerald records `gen: 3`. Names the generation lacks go through the preview's fallbacks, and a missing item is flagged `item_unmodelled`.
- **Why:** Generic pipeline: Gen 9 numbers are wrong on older-mechanics ROMs. Seaglass records gen 9, so its numbers do not change.
- **Refs:** `pipeline/calc/`, `pipeline/battle/{preview,matchup}.py`, `tests/test_{calc,preview}.py`.

### D-357 · 2026-12-06 · The shared emulator and calc connections are locked per request

- **Decision:** `EmuClient` and `CalcService` serialise their own requests; `battle_preview` also takes the operation lock; the League entry note only names a battle begun with the last badge.
- **Why:** MCP tools run in threads, so a lock-free look beside a play tool caused timeouts. An early trainer with a boss's lead could be named in the note.
- **Refs:** `pipeline/emu/client.py`, `pipeline/calc/service.py`, `pipeline/mcp_server.py`, `pipeline/nuzlocke/engine.py`.

### D-358 · 2026-12-06 · A known other trainer ID rules out the League lead fallback

- **Decision:** When the battle's trainer ID and the boss's are both known and differ, a matching lead species no longer counts as that boss. A name match still counts. Live check of PR 9 at 7cdf4c9b passed in a second mGBA on test runs.
- **Why:** User choice: an unread name should not let a known other trainer lift the cap early.
- **Cost if wrong / revisit when:** a variant row with its own ID and an unread name no longer lifts the cap.
- **Refs:** `pipeline/nuzlocke/rules.py` (`league_match`), `tests/test_league_admission_and_finish.py`.

## M6 Generality (2026-12-06)

### D-359 · 2026-12-06 · M6 scope: any vanilla ROM onboards fully; latest expansion; CFRU the same; decision log and handover kept current
- **By:** user
- **Scope:** milestone M6, general
- **Decision:**
  - Any vanilla base ROM (Ruby, Sapphire, Emerald, FireRed, LeafGreen) must onboard fully to ready to play: extraction, tables and play tools, not only the profile. Today `nuz extract` refuses non-expansion layouts (`pipeline/rom/extract/__init__.py`, D-074).
  - Expansion support covers the latest pokeemerald-expansion release (1.16.3 by the 2026-12-06 web search; to be confirmed against the repo), not only the 1.9.3 Seaglass pins (D-015).
  - CFRU (FireRed with Dynamic Pokemon Expansion) gets the same standard: onboard fully, latest version.
  - The user supplies the ROMs, from `~/Documents/Games/GBA`; ROMs are never committed. Docs come from the web, not from memory.
  - Decision log and handover stay current through all of this work, as in the earlier development.
- **Why:** The pipeline was meant to be generic; only the expansion layout was ever built (D-074 deferred the rest to M6).
- **Cost if wrong / revisit when:** the "latest" versions move; re-check at the start of each ROM's onboarding.
- **Refs:** docs/superpowers/specs/2026-11-14-nuzlocke-pipeline-design.md §5.6, §8.

### D-360 · 2026-12-06 · M6 order: vanilla Emerald, FireRed, Ruby/Sapphire, latest expansion, CFRU; ARM toolchain from Homebrew; missing items sourced by Claude, never ROMs
- **By:** user (order, toolchain, sourcing); claude (toolchain choice)
- **Scope:** milestone M6, general
- **Decision:**
  - Build order: vanilla Emerald, then FireRed (CFRU hacks sit on it), then Ruby/Sapphire, then the latest pokeemerald-expansion, then CFRU. Each is brainstormed and built as its own slice.
  - Missing docs, symbols and source (pret repos, expansion, CFRU, DPE) are fetched by Claude from public repos. Game ROMs are never downloaded: LeafGreen is not in the user's folder, so it is checked against pret symbols only.
  - The user approved installing the ARM toolchain; Homebrew `arm-none-eabi-gcc` 16.2.0 and `arm-none-eabi-binutils` were installed instead of devkitARM (devkitARM needs sudo). Use it to build expansion from source for a ground-truth ROM and `.map`.
  - Agent routing is on for M6 coding work (overseer plans; sub-agents implement, test and review).
- **Why:** the user chose the recommended order; a source build gives exact symbols.
- **Cost if wrong / revisit when:** if the Homebrew GCC cannot build expansion (it normally targets devkitARM or an arm-none-eabi toolchain), install devkitARM with the user's help.
- **Refs:** D-359.

### D-361 · 2026-12-06 · Vanilla slice answers: symbols for known SHA-1, fallback proven now, full play tool set
- **By:** user (go to all three recommendations)
- **Scope:** milestone M6, general
- **Decision:** For the vanilla slice: (1) a known SHA-1 takes RAM symbols and mode/battle signatures from pret's symbols, and the remaining live discover steps are run by Claude with minimal test cheats on test runs; (2) the no-symbols fallback is built and proven in this slice by a test that hides symbols; (3) "ready to play" means every play tool works on vanilla Emerald, checked live through the nuz MCP tools.
- **Why:** The user asked for any vanilla ROM to onboard fully, with discovery where anything differs (D-359).
- **Cost if wrong / revisit when:** if pret symbols disagree with the ROM, the fallback decides and the entry is logged per ROM.
- **Refs:** docs/superpowers/specs/2026-12-06-m6-vanilla-onboarding-design.md

### D-362 · 2026-12-06 · Vanilla Emerald symbols and struct facts come from pret, checked against the ROM twice
- **By:** claude
- **Scope:** rom:emerald-us-f3ae0881, general for pokeemerald (vanilla)
- **Decision:** The vanilla symbols file (pret `symbols` branch, `pokeemerald.sym`) is tracked at `pipeline/rom/data/symbols/<sha1>.sym`; the verified struct facts are in `pipeline/rom/data/vanilla_pokeemerald_facts.md`. pret source is cloned into git-ignored `.scratch/`.
- **Why:** M6 vanilla slice (D-361). Findings that change behaviour: agbcc pads every struct to a multiple of 4 (evolution entry is 8 bytes in the ROM, species info 28, move 12); `gBaseStats` is named `gSpeciesInfo` in current pret and `sInGameTrades` is `sIngameTrades`; species ids run 0..411 (412 is out of range).
- **Cost if wrong / revisit when:** tutor learnset bits are not decoded yet; a ROM revision other than rev 0 needs its own `.sym`.
- **Refs:** docs/superpowers/plans/2026-12-06-m6-vanilla-onboarding.md Task 1.

### D-363 · 2026-12-06 · LayoutSpec: struct layouts as data per base; engine check accepts vanilla pokeemerald
- **By:** claude
- **Scope:** milestone M6, general
- **Decision:** `pipeline/rom/layout.py` (`load_layout(profile)`) returns a `LayoutSpec` from `pipeline/rom/data/layout_expansion_1_9_3.json` or `layout_pokeemerald.json`, with the same 11 struct keys. The expansion file holds today's constants and measured Seaglass strides; readers are switched over in later tasks. `engine_mismatch` accepts engine "pokeemerald" for a vanilla-layout profile.
- **Why:** D-361 approach 1: readers shared, offsets as data. Seaglass output must not change.
- **Cost if wrong / revisit when:** strides the code discovers per ROM (species 208, ability 28, wild header 24) are Seaglass's measured values, not universal for expansion hacks; revisit at the expansion-latest slice. The Emerald profile still lacks `mechanics.engine`, so doctor says "not recorded" until Task 4/11 sets it.
- **Refs:** pipeline/rom/layout.py, tests/test_layout.py.

### D-364 · 2026-12-06 · Symbols import: known SHA-1 fills the profile from pret, never overwrites, skips repeated names
- **By:** claude
- **Scope:** milestone M6, general
- **Decision:** `pipeline/rom/symbols.py` (`parse_sym`, `sym_file_for`, `apply_symbols`, `load_and_apply`) fills the profile's own symbols and the doctor's `TOOL_NEEDS` symbols from the tracked pret `.sym` of the ROM's SHA-1, with evidence "pret symbols <sha1>". An existing symbol with another address is kept and reported. A name defined at several addresses (e.g. `sMenu`) is skipped and left to discovery. `onboard` says "no symbols for this ROM: discovery will decide" when none exists.
- **Why:** D-361: symbols for a known ROM, discovery wherever they are missing or in doubt.
- **Cost if wrong / revisit when:** local symbols with one definition (sLockFieldControls, sPartyMenuInternal) are trusted; confirm them in the live check (Task 11).
- **Refs:** pipeline/rom/symbols.py, tests/test_symbols.py.

### D-365 · 2026-12-06 · Vanilla RomTables: symbols first, value-checked, anchor finders as fallback; type ids kept as stored
- **By:** claude
- **Scope:** milestone M6, rom:emerald-us-f3ae0881 / general for pokeemerald
- **Decision:** `discover_tables(rom, layout, symbols)` looks each vanilla table up by its pret symbol, checks it on known values (BULBASAUR/IVYSAUR, POUND/KARATE CHOP, MASTER BALL, evolutions, learnset pointers, the chart's first triples), and falls back to anchor finders on a missing symbol or a failed check, recording both in `evidence`. `RomTables` reads vanilla species (gSpeciesInfo, 28 bytes, names in gSpeciesNames), moves (gBattleMoves, 12 bytes, category by type, power 0 shown as Status), abilities, items (44 bytes), learnsets, evolutions and the chart; ids 412+ are out of range. Type ids stay as stored (Normal = 0); `RomTables.type_names` gives the vanilla names. `nuz tables` records `mechanics.engine = "pokeemerald"` for a vanilla profile.
- **Why:** D-361. Known-value checks stop a wrong symbol reading as plausible data.
- **Cost if wrong / revisit when:** counts are fixed at Emerald's (shortcut comments): FireRed and Ruby/Sapphire need their own. Move effect names, descriptions and TM moves are not read yet (Task 5). Other callers of the expansion `TYPE_NAMES` need the vanilla names (Task 9). `named` counts are 0 on vanilla (cosmetic).
- **Refs:** pipeline/rom/tables.py, pipeline/cli.py, tests/test_tables_vanilla.py.

### D-366 · 2026-12-06 · Vanilla extract part 1: species, items, learnsets, evolutions; vanilla engine data files by layout
- **By:** claude
- **Scope:** milestone M6, rom:emerald-us-f3ae0881 / general for pokeemerald
- **Decision:** `run_extract` no longer refuses a vanilla profile (other layouts still refused). On vanilla, species, items and learnsets are read through the layout spec and `RomTables`; the EVO_*, HOLD_EFFECT_* and EFFECT_* names come from pret-generated `pipeline/rom/data/pokeemerald_{evolution_methods,hold_effects,move_effects}.json`, picked by layout (`engine_data(name, layout)`). `RomTables` also finds gTMHMLearnsets, sTutorLearnsets, gTutorMoves, sTMHMMoves and gMoveDescriptionPointers. Tutor bits decoded against pret (order recorded in the facts file). On vanilla a missing expansion-only finder table is reported but does not stop steps that do not need it.
- **Why:** D-361; Task 5 of the M6 vanilla plan.
- **Cost if wrong / revisit when:** item `effect` is `{}` (gItemEffectTable unread); secondary id and egg groups are not written; species 252-276 are pret's unused placeholders and appear as "?"; the "Exp. Candy exp table known" check fails on vanilla (no Exp. Candy in Gen 3) and must be skipped, not failed.
- **Refs:** pipeline/rom/extract/{__init__,species,items,learnsets}.py, pipeline/rom/tables.py, tests/test_extract_vanilla_basic.py.

### D-367 · 2026-12-06 · Vanilla extract part 2: trainers, encounters, trades; placeholder species dropped; no Exp. Candy check on vanilla
- **By:** claude
- **Scope:** milestone M6, rom:emerald-us-f3ae0881 / general for pokeemerald
- **Decision:** On a vanilla profile `trainers`, `encounters` and `trades` read gTrainers (40-byte struct, four party-mon variants, 855 trainers), gTrainerClassNames (66), gWildMonHeaders (124 headers; slot rates are code constants, per the facts file) and sIngameTrades (4 x 60) by pret symbol with a value check, and by anchor search otherwise; both routes are recorded in `evidence`. Same json keys as Seaglass; nature and ability are null (vanilla derives them from the personality). Species ids 252-276 (pret's "?" placeholders) are not written (386 species). The "Exp. Candy exp table known" check is not recorded on vanilla (Gen 3 has no Exp. Candy).
- **Why:** D-361; Task 6 and the Task 5 follow-ups. All 855 trainers and 124 headers were cross-checked against pret source.
- **Cost if wrong / revisit when:** trainer, class-name and header counts are fixed at Emerald's (shortcut comments): FireRed and Ruby/Sapphire need their own. Altering Cave's 9 headers are kept as `variants`. Rival and Steven decode to the class "Pkmn Trainer" (pret's own name for TRAINER_CLASS_RIVAL). A vanilla boss's nature and ability stay unknown to the calc (it already takes the worst case).
- **Refs:** pipeline/rom/extract/{trainers,encounters,trades,species,items}.py, tests/test_extract_vanilla_world.py.

### D-368 · 2026-12-06 · Vanilla extract part 3a: script decoding, scan, battle text and script facts by layout
- **By:** claude
- **Scope:** milestone M6, rom:emerald-us-f3ae0881 / general for pokeemerald
- **Decision:** Script command tables, battle string ids and battle script command order are data files by layout (`pipeline/rom/data/pokeemerald_{script_cmds,battle_string_ids,battle_script_cmds}.json`, generated from pret); `cmds_for(profile)` picks the table (vanilla differs at 0x79 givemon, 0xAA, 0xB6 setwildbattle, no 0xE3/0xE4). Scan, story, triggers, places, flags and graph use it. Vanilla `givemon` yields gift_mon events. Expansion-only natives (createmon, item-ball) are not searched on vanilla. A full `run_extract` on vanilla finishes (returns 0); Seaglass output is byte-identical.
- **Why:** D-361; Task 7a.
- **Cost if wrong / revisit when:** known failing checks on vanilla are strict xfails naming their owner: HM gate names are upper case (7b), no level-cap table (7b: caps from trainer data), rotating gates not found (7b; Emerald has them in Fortree Gym), `sb1.vars`/`sb1.flags` from discovery (Task 8), obstacle scripts, field-move rule. `giveegg` (Wynaut, Pichu) produces no event and Sudowoodo at the Battle Frontier is not extracted (7b). The battle-text `trainer_intro` rules fall back.
- **Refs:** pipeline/rom/extract/{script,scan,story,triggers,places,flags,graph,battle_text,battle_script,battle_facts}.py, tests/test_extract_vanilla_scan.py.

### D-369 · 2026-12-06 · Vanilla extract part 3b: world graph, caps from trainer data, rotating gates, gift eggs, boss classes
- **By:** claude
- **Scope:** milestone M6, rom:emerald-us-f3ae0881 / general for pokeemerald
- **Decision:** Names are matched ignoring case where HM gates, rods and moves are looked up (data unchanged, Seaglass identical). On vanilla the level-cap table check is replaced by "caps vs ROM trainer data (no level-cap table in vanilla)": each segment's cap is its boss's highest level in `trainers.json` (Roxanne 15, Brawly 19, Wattson 24, Flannery 29, Norman 31, Winona 33, Tate&Liza 42, Juan 46, Sidney 49, Phoebe 51, Glacia 53, Drake 55, Champion Wallace 58). `BPEE_vanilla.json` gains `boss_classes` (Team Aqua/Magma: Archie, Maxie, Matt, Shelly, Tabitha). `gates.py` reads pret's rotating_gate.c layout (Fortree Gym 12.1: 8 gates; Trick House puzzle 6: 11). `giveegg` yields a gift_mon with `egg: true` at level 5 (Wynaut, Lavaridge Town). The report lists `static_missing` for a static encounter no map script reaches (the Battle Frontier Sudowoodo Lv40).
- **Why:** D-361; Task 7b. Every cap, boss, map, Fly spot, nurse and mart was checked against pret.
- **Cost if wrong / revisit when:** Pichu (Mystery Gift) has no event; the Sudowoodo encounter is not extracted (a player must treat it by hand); the Fly list has 16 destinations (the Battle Frontier is not listed); Ever Grande Pokémon League 1F and Trainer Hill Entrance have nurses/centers beside the 16 Pokémon Centers. The `sb1.vars` check still needs discovery (Task 8). `ENGINE_FACTS` text for gates is not updated yet.
- **Refs:** pipeline/rom/extract/{story,gates,scan}.py, pipeline/world/{graph,reach}.py, pipeline/rom/profiles/BPEE_vanilla.json, tests/test_extract_vanilla_{scan,story,maps}.py.

### D-370 · 2026-12-06 · Discovery reads the profile's layout; vanilla mechanics recorded from pret; steps can be skipped as not applicable
- **By:** claude
- **Scope:** milestone M6, general
- **Decision:** `nuz discover` takes layout and base from the profile and refuses a missing or layout-less profile ("run `nuz onboard` first"); it no longer defaults to expansion. A step may return `("skipped", why)`; `cmd_discover`, `Progress` and `Found` show it as skipped. On vanilla: `step_battle_ram` reads the ability as u8 (BattlePokemon in pret `include/pokemon.h`: ability 0x20, types 0x21, size 0x58) and the ??? type id from the type names (9); doubles skips show-targets/show-field (a press of A there uses the move); `run_state` is skipped when the run kind is hold B (Emerald has no run toggle). `nuz tables` records the vanilla mechanics from `pipeline/rom/profiles/BPEE_vanilla.json` (gen 3, badge flags 0x867-0x86E, flag bases, weather bits rain 0-2/sand 3-4/sun 5-6/hail 7, run hold B), each with evidence, keeping values already recorded.
- **Why:** D-361; Task 8. The previous default would have run expansion readers on a vanilla ROM and given plausible wrong data.
- **Cost if wrong / revisit when:** `move_targets` stays kind "expansion" on vanilla because `preview_doubles` expects it (Task 9). The live steps (battle, flags, battle_bag, dialogue, bag, field_menus, battle_ram, mart, naming_screen, storage, pc_storage, egg_hatch, battle_doubles, learn_move, title, pokenav, load_map, battle_text_wait, battle_turn, battle_flag, hm_unlearned; gTextPrinters and the fly_map mode) are not run yet: Task 11. The `step_battle_ram` tests use synthetic RAM.
- **Refs:** pipeline/rom/discover/{runner,core,progress,battle,doubles,run_state}.py, pipeline/cli.py, pipeline/rom/profiles/BPEE_vanilla.json, tests/test_discover_vanilla.py.

### D-371 · 2026-12-06 · Play-side engine constants follow the profile's layout (status bits, battler read, type names, move targets)
- **By:** claude
- **Scope:** milestone M6, general for pokeemerald vanilla
- **Decision:** Vanilla gets its own `VANILLA_STATUS2_FIELDS` (focus energy 20, defense curl 30, torment 31, wrapped 3 bits; pret `include/constants/battle.h:129-155`), STATUS3 priors (Mud/Water Sport bits 16/17, no gFieldStatuses), the BattlePokemon read (ability u8 at 0x20, two type slots from 0x21; byte 0x23 unused), types named by the ROM's own ids (`type_name`/`type_list`; Normal = 0, 17 types incl. ???), `VANILLA_SECONDARY` (Gen 3 EFFECT_*_HIT to MOVE_EFFECT secondaries, so side-effect odds, flinch and Wrap work) and `MOVE_TARGET_KINDS` with kind "vanilla" (bits equal expansion's, pret `include/battle.h:46-53`); `preview_doubles` accepts both. Same as expansion, checked against pret: metatile behaviours (105 ids), rotating-gate storage, SURFING flag, screen, Match Call, choose_party, trainerbattle byte.
- **Why:** D-361; Task 9. Every constant came from the ENGINE_FACTS inventory.
- **Cost if wrong / revisit when:** doubles target-cursor behaviour on Gen 3 is unverified beyond the bits; `SETUP_STAGES` overstates Minimize (eva 2 vs Gen 3 eva 1), Stockpile and Charge (Gen 3: no stat change) - tracked as strict xfails; `type_chart_diff_vs_gen9` still assumes the 441-entry expansion chart (only the gen 9 path calls it). The worktree has no `node_modules` for the calc: link the main checkout's before live play.
- **Refs:** pipeline/battle/{state,mechanics,condition_discovery,seats,preview_doubles,battle_facts}.py, pipeline/rom/tables.py, tests/test_play_vanilla.py.

### D-372 · 2026-12-06 · Gen 3 setup stages; no-symbols fallback proven on vanilla Emerald
- **By:** claude
- **Scope:** milestone M6, general / rom:emerald-us-f3ae0881
- **Decision:** (1) `setup_stages(gen)` in `pipeline/battle/mechanics.py` returns the Gen 3 table for a Gen 3 profile (Minimize eva +1; Stockpile and Charge change no stat; pret `battle_scripts_1.s`, `battle_script_commands.c`) and the same `SETUP_STAGES` for gen 4+; `raised()`, `status_move_check` and preview pass `rules["gen"]`. (2) The spec's fallback is proven by `tests/test_vanilla_fallback.py`: with no symbols file the rom_tables and extracted json (species, items, learnsets, trainers, encounters, trades) equal the with-symbols run (evidence ignored); a wrong symbol (gTrainers +4) is rejected by its value check and replaced; an unknown-SHA copy of the ROM onboards and extracts the same.
- **Why:** D-361 (any difference is settled by discovery); the three moves were found in the Task 9 review.
- **Cost if wrong / revisit when:** without symbols the anchor finder returns `sUnusedData` (0x08615B94), a byte-identical copy, for `tmhm_moves` instead of `sTMHMMoves` (0x08616040): the moves read are the same, so nothing differs (strict xfail `test_tmhm_moves_same_address_without_symbols`). A hack of vanilla with different data would not have this twin; revisit if it shows up.
- **Refs:** pipeline/battle/mechanics.py, pipeline/battle/preview.py, tests/test_play_vanilla.py, tests/test_vanilla_fallback.py.

### D-373 · 2026-12-06 · Live discovery on vanilla Emerald: pret addresses break ties; seven step fixes
- **By:** claude (the user approved the live onboarding; playing agents run on Sonnet, the user's call)
- **Scope:** milestone M6, general / rom:emerald-us-f3ae0881
- **Decision:** (1) `pret_tiebreak(sha1, name, cands)` in `pipeline/rom/symbols.py`: when a live step has two or more candidates and exactly one is a pret address for that name, it is taken, with evidence `pret symbols <sha1>: <name>`; unknown ROMs (no .sym) are unchanged. Used by `battle_ram` (gBattleMons 0x02024084 over 0x02023868 in gBattleBufferB), `field_menus` (sStartMenuActions 0x02037610 over sStartMenuCursorPos 0x0203760E) and `dialogue`. `PRET_ALIASES` maps profile names to pret names (gTextPrinters = sTextPrinters, sStartMenuActions = sCurrentStartMenuActions); `apply_symbols` seeds them, and live steps re-check them. (2) `dialogue` waits until the message stops printing before the menu A, stops the B loop only on a stable candidate set (sGlobalScriptContext 0x03000E40 showed for one press), and closes the menu. (3) `pc_storage` accepts either storage-menu order (vanilla WITHDRAW, DEPOSIT, MOVE; expansion MOVE, DEPOSIT, WITHDRAW) and stores the one the ROM table has. (4) `naming_screen` re-plans its page-typing route after a dropped press instead of losing the page. (5) `extract vars` reads vanilla's folded `base + 2*id + K` constant (K 0xFFFF939C, gSpecialVars pointer 0x18 before gSaveBlock1Ptr): sb1.vars 0x139C, checked against the flags' end. (6) `learn_move` records `battle_signatures.yes_no` only while the battle script shows the box open (state 1); the value itself is the controller's idle routine on both bases (D-130), vanilla 0x08057505 PlayerBufferRunCommand. (7) Doctor hints: `flags` needs a hand-written `flag_signature.json`; `battle_bag`/`bag`/`mart` need Poké Balls in the bag first (on a new game nothing gives them earlier, and `nuz dev give-item` needs sb2.encryptionKey from battle_bag).
- **Why:** D-361 says live steps confirm pret's symbols on a known SHA-1; the first live run searched from scratch and left three symbols wrong or pending. Each fix comes from a failure seen live on `vanilla-live-1` (test run).
- **Alternatives:** seeding every RAM symbol from pret with no live check (rejected: D-361 wants the live confirmation); hard-coding the vanilla menu order or 0x139C (rejected: read from the ROM).
- **Cost if wrong / revisit when:** the naming-screen cause is likely, not proven; the dialogue print wait reads 256 KiB EWRAM per poll over the bridge. Four profile values (sLockFieldControls, sMenu, gWindows, gBattleMons) came from patched runs: the steps are re-run live with this code before the profile is committed. A ROM where the right candidate is the only one found but a wrong one is the pret address is not covered (the tie-break only acts on ties).
- **Refs:** pipeline/rom/symbols.py, pipeline/rom/discover/{core,runner,battle,field_menus,dialogue,pc_storage,naming_screen,learn_move}.py, pipeline/rom/extract/vars.py, pipeline/rom/doctor.py, tests/test_pret_tiebreak.py, tests/test_{dialogue,discover_learn_move,discover_pc_storage,naming,extract_vars,extract_vanilla_scan,symbols,mcp_tools}.py.

### D-374 · 2026-12-06 · Second live round on vanilla Emerald: real heap bounds, party submenu by pointer, pret symbols applied at discover
- **By:** claude
- **Scope:** milestone M6, general / rom:emerald-us-f3ae0881
- **Decision:** (1) `pc_storage` no longer uses the fixed `HEAP = 0x02020000` (a rough line inside Seaglass's heap, D-142): with the box screen open it reads the heap range from the malloc block headers (`naming_screen.heap_headers`, pret MemBlock layout); cursor statics must lie outside it, `sChooseBoxMenu.curBox` inside; ties go to pret (`PRET_ALIASES` sBoxCursorPosition = sCursorPosition, sBoxCursorArea = sCursorArea). (2) `field_menus`: when the party submenu's actions array has several candidates, the one a `PartyMenuInternal` pointer lands 0..64 bytes before is taken (on a ROM with pret symbols only pret's `sPartyMenuInternal` word; actions at +15 in both bases); a failed submenu step backs out with B (bounded, START once if it closed the start menu) and still tries the bag; the avatar turn key differs from facing and movement direction (a key equal to `movementDirection` is a step and bumps a wall). (3) `discover()` applies the pret symbols a profile lacks (`load_and_apply`, never overwriting) before any step, so a profile onboarded before an alias existed still gets `gTextPrinters`; live steps re-check them. (4) A step that returns False after adding a pending entry is recorded as pending, not skipped. (5) `naming_screen` prints progress and asks for a fresh keyboard (upper page, first key) when started dirty; its ~13 min runtime is unchanged (a shorter wait drops presses during page animations).
- **Why:** the live re-run after D-373: doctor 29 -> 18 missing, but pc_storage dropped the real cursor (0x02039D79 above the old bound), field_menus could not pick the submenu actions (8 candidates) and left the menu open, which blocked field_bag and mart; gTextPrinters never reached the profile.
- **Cost if wrong / revisit when:** a kill (SIGTERM) still leaves a step "running" in discovery.json until re-run; seeding pret symbols at discover means a symbol pret names is in the profile before its live step confirms it (the step overwrites it when it finds one; D-361 accepts pret's symbols on a known SHA-1).
- **Refs:** pipeline/rom/discover/{pc_storage,field_menus,naming_screen,runner}.py, pipeline/rom/symbols.py, tests/test_discover_{pc_storage,field_menus,pret_symbols}.py.

### D-375 · 2026-12-07 · Third live round on vanilla Emerald: mart clerk across a counter, script-state yes/no proof for text wait, trainer tie-break
- **By:** claude
- **Scope:** milestone M6, general / rom:emerald-us-f3ae0881
- **Decision:** (1) `faced_place` (mart) also accepts the clerk one tile further along the facing when the faced tile holds no object (pret `GetInteractedObjectEventId`: a counter tile passes the talk on). shortcut: the counter behaviour itself is not read (no World in the step); the play tools' `_nurse_spot` already reads MB_COUNTER. (2) `battle_text_wait` proves the yes/no box from the battle script state (any box at state 1, `_script_box` shared with learn_move) when the profile has `battle_prompts`; profiles without it keep the printer-text proof. On vanilla the YES/NO print has finished, so no printer shows it. The runner now passes the profile to the step. (3) `step_trainer` breaks a gBattleTypeFlags tie with pret (0x02022FEC among 0x02022FEC, 0x02024B2C, 0x0203C7B8, 0x03001594).
- **Why:** the third live round (after D-374) brought the doctor to 52/54 tools ready; mart, battle_text_wait and trainer were the steps left failing.
- **Cost if wrong / revisit when:** the mart shortcut would accept a clerk two tiles away across an empty non-counter tile; the check only gates the step before it presses A.
- **Refs:** pipeline/rom/discover/{pc_storage,text_wait,battle,runner}.py, tests/test_discover_{pc_storage,text_wait,battle}.py.

### D-376 · 2026-12-07 · Play tools checked live on vanilla Emerald; fixes from that check
- **By:** claude
- **Scope:** milestone M6, general / rom:emerald-us-f3ae0881
- **Decision:** The live check (round 4, test run `vanilla-live-1`, tools called from Python with `NUZ_ROM_ID`, `.mcp.json` untouched) brought the doctor to 54/54 and every play tool tried worked except the bugs fixed here: (1) **Phantom weather:** on a vanilla layout the battle-text extraction compares phrase fragments case-insensitively and writes a `field.*` phrase the ROM's own `gBattleStringsTable` lacks as `null` (never printed) instead of False (may be worded unseen); `field._may_be` skips null, so a clear-weather preview no longer offers sand/snow/primal weathers/terrains. `conditions.*` keys stay False (some vanilla text comes from outside the table). `gBattleWeather` joins the pret-seeded names (0x020243CC). (2) **Mart sell divisor:** the step prices the item at scroll + cursor of the pocket shown (`gBagPosition` +5 pocket, +8 cursor[5], +18 scroll[5], pret `struct BagPosition`), moves Right past empty pockets, never presses A on CLOSE BAG, and leaves the divisor pending when the cursor can't be read (before, a cursor below row 0 could give a wrong divisor silently). (3) **Doctor:** buy/sell need every `layouts.Mart` key `MartDriver.check` needs. (4) **Unread foe slot:** an enemy-party slot that fails its checksum is the dict `{"bad_checksum": True}` (deliberate); `RulesEngine._judge_encounter` and `preview.match_trainers`/`trainer_items` now skip it instead of reading `.species` (the live `record_error` on a grind); `record_error` names the failing file:line. (5) **`move_learned.forgot`:** when the pending learn is gone (the tools were called from separate processes in the check; also after a server restart) the learner is rebuilt from the party before the forget step.
- **Why:** each is a misread seen live (tools report state truthfully).
- **Cost if wrong / revisit when:** the `forgot` fallback stays null when several party members have four moves; Fly, egg hatch, doubles, the TM/Berries/Key Items pockets and box slot size are still unverified live on vanilla (no Fly user, no egg, Route 104 doubles past the Wally scene not reached).
- **Refs:** pipeline/rom/extract/battle_text.py, pipeline/battle/{field,preview,learn}.py, pipeline/rom/discover/mart.py, pipeline/rom/{doctor,symbols}.py, pipeline/nuzlocke/engine.py, pipeline/run/recorder.py, tests/test_vanilla_phrase_null.py, tests/test_{discover_mart,doctor,preview,rules_wiring,actor_learn}.py.

### D-377 · 2026-12-07 · Vanilla Emerald onboarded end to end; its profile, extraction and test run are tracked
- **By:** claude
- **Scope:** milestone M6, rom:emerald-us-f3ae0881
- **Decision:** `roms/emerald-us-f3ae0881` is committed like Seaglass's folder: `profile.json`, `profile_report.md`, `discovery.json`, `flag_signature.json` (hand-written for vanilla: the doctor hint says so), `stories.yaml`, `extracted/` (a full `nuz extract`: 39 PASS, 0 FAIL) and the test run `vanilla-live-1` (events, rules, run.json, run.md, state, cast). The ROM, saves and shots stay git-ignored. The last live round (5) passed with no workaround: mart found `sell_divisor` 2 from the item at the cursor, a clear-weather preview shows no weather, `move_learned.forgot` is set. Doctor 54/54; left: egg_hatch, battle_doubles and 8 unverified items (handover section 7). The four profile values first found by patched runs were removed and found again by the shipped code.
- **Why:** spec "done when" 1-3: no manual step beyond the documented flag signature, known-value anchors pass, the live check passes.
- **Cost if wrong / revisit when:** the test run's party is cheated (D-361 allows it on test runs only); a real vanilla run starts a new run id.
- **Refs:** roms/emerald-us-f3ae0881/, docs/handover.md.

### D-378 · 2026-12-07 · Fixes from the M6 slice 1 review
- **By:** claude
- **Scope:** milestone M6, general
- **Decision:** (1) `nuz extract` on a vanilla layout still runs every step when a required table is missing, but it prints `NOT FOUND: ...` and exits 1 (it exited 0). Expansion still stops early. (2) Vanilla `std_scripts` is found with the profile's script command table (`find_std(rom, profile)` uses `cmds_for(profile)`), not the expansion one. (3) `battle_preview` item notes name hold effects and methods with the ROM's own layout ids. (4) The species "?"-name filter applies only to vanilla tables. (5) `static_missing` finds `setwildbattle` with a lookahead, so a false 0xB6 byte just before a real command no longer hides it. The opcode comes from the command table.
- **Why:** the one review cycle after the slice (ponytail-review) found these. Each fix has a test.
- **Cost if wrong / revisit when:** a clean extract of both ROMs gives the same JSON as before. Seaglass's `extraction_report.md` is refreshed: it dated from 2026-12-04, before the fly section and the D-328/D-340 unlearned-HM ruling went in. This is not a data change.
- **Refs:** pipeline/rom/extract/{__init__,scan,species}.py, pipeline/battle/preview.py, tests/test_extract_{script,species,vanilla_basic}.py, tests/test_preview.py, roms/seaglass-3.0-b9f4d332/extracted/extraction_report.md.

### D-379 · 2026-12-07 · Vanilla Emerald gaps checked live with test cheats; vanilla hatch text "Huh?"; Egg name "Egg"
- **By:** user asked to cheat into the unchecked situations; claude ran it
- **Scope:** milestone M6, general / rom:emerald-us-f3ae0881
- **Decision:** (1) New test cheat `nuz dev set-party-mon --friendship N` (0..255; the Growth substruct byte 9, `FRIENDSHIP_OFF`, both layouts). For an Egg it holds the egg cycles left, so an Egg hatches within one cycle. (2) The live check on test run `vanilla-live-1` (Sonnet player, shipped code only) passed all six: the TM/HM, Berries and Key Items pockets (`--only bag`, named by contents); box slot size 80 (`--only storage`, a boxed Pokémon's checksum); the battle's "Delete a move?" path (`grind` then `learn_move(forget=3)`, `forgot` GROWL); Fly Oldale to Littleroot to Oldale, plus `tests/live/test_fly_live.py` (fly_map cb2 0x081248D5); Route 104 Twins double battle (`--only battle_doubles`: HandleInputChooseTarget, WaitForMonSelection); and the Lavaridge Wynaut Egg hatch (`--only egg_hatch`: CB2_EggHatch; also `load_map`: CB2_LoadMap). All four signatures match pret names. (3) `looks_like_hatch` accepts "Huh?" (pret pokeemerald; the ROM holds a standalone "Huh?" and no standalone "Oh?") as well as "Oh?" (expansion), still only while an Egg is due or just hatched. Before, a vanilla walk stopped `interrupted/dialogue`. (4) A decoded Egg's nickname reads "Egg": pret names an Egg the Japanese タマゴ, which the western charmap decodes to junk. (5) The doctor marks `fly` and the battle learn_move path as live-verified.
- **Why:** the user asked to reach the unverified items with cheats instead of leaving them open.
- **Cost if wrong / revisit when:** still open: the heap fields `gMoveForgetCursor`, `sStorage.menuItems` and `sChooseBoxMenu.curBox` (no step finds a pointer + offset); `mode:fly_map` and the title mode are not discovered; the doctor does not say `nuz dev warp` needs `load_map`. Another hack with a different hatch line would need its text added.
- **Refs:** pipeline/dev.py, pipeline/cli.py, pipeline/state/pokemon.py, pipeline/exec/{hatch,executor,dialogue}.py, pipeline/rom/discover/egg_hatch.py, pipeline/rom/doctor.py, pipeline/guide.py, tests/test_{dev,egg_hatch,pokemon,doctor}.py, roms/emerald-us-f3ae0881/{profile.json,discovery.json,profile_report.md,runs/vanilla-live-1/}, docs/handover.md.

### D-380 · 2026-12-01 · Content: hand-draft one comic before designing the writer
- **By:** user (chose "draft chapter 1 by hand first"), claude (the draft and the gap list)
- **Scope:** general
- **Decision:**
  1. Before designing the comic writer, one chapter is written by hand from a live log (tides-05, Littleroot to the Stone Badge) to find what the log lacks. Drafts and findings live in `docs/content/`.
  2. Badge 1 fits one 4-page comic: the 60+ grind battles collapse to nothing. So chapter cuts should follow drama, not a fixed 5 per badge (the writer owns cuts, D-125).
  3. Real outcomes, made-up everything else (user ruling). The writer relies on the battle log (`turn`, `ko`, battle items: most of the drama) and on outcomes (catches, evolutions, deaths, badges, team, `cast.json`). Narration is a scratch pad for mood and fears, rewritten freely; dialogue is optional; screenshots are not needed per panel, since the art is drawn.
  4. Run history is read from the story's earlier runs (`run_end`, `death` with cause, `cast.json`), so the writer reads every run of a story. The only log gap worth fixing for content is gender on PC catches (computable from personality and gender ratio, both already logged). Screenshot timing, dialogue speakers and narration notes are dropped.
  5. Workflow (user ruling): code fixes found while making content go to the live-run session; content and decisions stay in the content session's branch and are merged later. The gender fix and two log bugs (`item_used.effect.hp` read before the heal, `evolution.to` null for Wurmple → Silcoon) were sent there on 2026-12-01.
- **Why:** cheaper to learn the writer's input needs from one real draft than to design the writer blind. A Nuzlocke's appeal is that the stakes really happened; the rest is storytelling, like a human jotting notes during play.
- **Cost if wrong / revisit when:** one chapter may not be typical; redo with a chapter that has deaths.
- **Refs:** `docs/content/tides-05/ch01-stone-badge.md`, `docs/content/log-gaps.md`.

### D-381 · 2026-12-01 · Content: Young Yong Tales look, first-person isekai told by Brito
- **By:** user (style, theme, the narrator: Brito, a British Shorthair cat), claude (the pitch)
- **Scope:** general
- **Decision:** Comics take the look of Young Yong Tales (mostly white, loose thick outlines, flat colour, a simple self-insert narrator with a big expressive face) with our own narrator design, not the channel's mascot. The story is told in the first person by Brito, isekai-ed into the game. Lost runs of a story are his nine lives: he wakes in the moving truck again, remembering; the Pokémon don't. He arrives by Truck-kun (hit walking home), so every life starts with a truck. Tone (user): about 70% dry cat comedy; aloof like a cat, but he deeply cares for his companions and shows it in actions, not words; deaths are played quiet, with no jokes. Format (user, corrected): every page is a 4-panel strip and an episode has as many pages as it needs; the story is paced in beats of four. Art must look sketch-drawn like Young Yong Tales, so image prompts attach reference frames (kept locally in `docs/content/style-refs/`, git-ignored as third-party art); a cast sheet per character comes before any page. Final art style (user): a pencil/pen sketchbook look, drawn as photos of sketchbook pages; Gemini only got there when asked for "a photo of a sketchbook page", not when told to be imperfect. The style reference is the user's own ChatGPT pencil sheet of Brito (light graphite hatching). Pokémon (user): each one stays true to its official design and sprite (anatomy, proportions, posture); only the pencil technique is shared, never Brito's round mascot body. Prompts that said "drawn the same round, chunky way as Brito" turned every Pokémon into a Brito-shaped mascot. Avatar (user): Brito is drawn as a British Shorthair cat, as Young Yong Tales draws himself as a tofu. Story (user): Brito is isekai-ed into Marin, whom everyone knows as the boy who dreams of being a sea captain; he wants to get home, and he learns the League Champion can get Devon's teleport technology. NPCs talk to him in speech bubbles (Mom, May, Birch, the Devon researcher, gym leaders); dialogue is invented around real events. Pitch in `docs/content/story-salaryman-isekai.md`, awaiting the user's review.
- **Why:** the user found the first draft machine-like; a narrator character gives the run a human voice, and the five tides runs give real loops to build on.
- **Cost if wrong / revisit when:** the user changes the narrator or the format (pages vs narrated video).
- **Refs:** `docs/content/story-salaryman-isekai.md`; reference video youtube.com/watch?v=AMBjeqHNnLY.

### D-382 · 2026-12-03 · rom:seaglass: odyssey comic canon and frame (supersedes the story frames of D-326, D-327 for the comic)
- **By:** user (claude proposed the angle and the Lotos reading)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** A four-panel comic modelled on the 2026 film The Odyssey. The Maxie wipe in odyssey-01-5 is the only wipe; the Tate & Liza wipe is ignored. This volume ends with Maxie, which is what lands the trainer on Ogygia; finding home is a later volume. Canon and premise are in docs/stories/odyssey/brief.md.
- **Why:** The user wants the film's shape, with one true defeat.
- **Cost if wrong / revisit when:** record.py reads whole runs, so story-beats must apply the brief's canon by hand.
- **Refs:** docs/stories/odyssey/brief.md

### D-383 · 2026-12-03 · rom:seaglass: odyssey comic keeps the trainer unnamed; they take the Mudkip's name from grief
- **By:** user
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** The castaway answering to "Odysseus" stays as an invented hook showing how severely they take the Mudkip's death. The trainer is never named, including the in-game name.
- **Why:** The user prefers the hook over the shared in-game name.
- **Refs:** docs/stories/odyssey/brief.md; D-382

### D-384 · 2026-12-03 · rom:seaglass: odyssey comic is a light-hearted parody
- **By:** user
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** The overall tone is light-hearted comedy and parody, replacing the serious mythic tone in the brief. Canon and frame (D-382, D-383) are unchanged.
- **Why:** The user found the story too gloomy.
- **Refs:** docs/stories/odyssey/brief.md

### D-385 · 2026-12-04 · rom:seaglass: odyssey comic art is full colour; the castaway is a British Shorthair cat
- **By:** user
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** The odyssey comic is drawn in full colour, and the unnamed castaway is a British Shorthair cat. This drops the brief's earlier "no cat narrator" line (claude's call, never chosen by the user).
- **Why:** The user's choice before generating episode one.
- **Refs:** docs/stories/odyssey/brief.md

### D-386 · 2026-12-04 · rom:seaglass: the odyssey castaway looks like the Brito avatar (clarifies D-385)
- **By:** user (the option they picked said so; claude had relayed it as a generic cat)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** The castaway is drawn as the author's Brito-style British Shorthair avatar plus a seaweed cape. The character stays unnamed in the story (D-383).
- **Refs:** docs/stories/odyssey/brief.md; D-385

### D-387 · 2026-12-04 · rom:seaglass: odyssey art style follows Young Yong Tales in full colour
- **By:** user (relayed by the "Nuzlocke comic creation" session)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** The overall art follows Young Yong Tales, as the tides story does, in full colour. The Brito reference sets only Brito's look. Per-page colour grades (cool blue for Ogygia, warm faded for memories) stay on top.
- **Refs:** docs/stories/odyssey/brief.md; docs/stories/odyssey/gemini-prompts.md

### D-388 · 2026-12-05 · rom:seaglass: odyssey comic needs bridged pages and natural conversation
- **By:** user (claude proposed the approach, user approved a two-page sample)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** Each page ends on something that leads into the next, the first pages establish who the castaway is and where, and dialogue is fuller conversation, not setup and punchline. Episode one goes from 6 to 8 pages, drawn as 2×2 grids; nothing is drawn until the script is approved.
- **Why:** The user could not follow the drawn six pages and found the text short, abrupt and AI-sounding.
- **Refs:** docs/stories/odyssey/episodes/ep-01.md

### D-389 · 2026-12-06 · Odyssey art: one page is the style reference, with a locked style block
- **By:** user (page 1 is the style), claude (method)
- **Scope:** general
- **Decision:** Odyssey ep-01 pages are redrawn in a new Gemini chat with the blank-bubble page 1 attached as "style only" and the cast sheets as "character design only". Every page prompt repeats one style block word for word, taking its line and fill description from page 1.
- **Why:** the user found the style inconsistent. The prompts said only "same flat style", in one long chat that held sheets from an older style.
- **Alternatives:** page 6 as the reference; a community image skill (the one read needs a paid API key).
- **Cost if wrong / revisit when:** if the first night test page still drifts.
- **Refs:** `docs/stories/odyssey/gemini-prompts.md`.

### D-390 · 2026-12-06 · Odyssey art: pages drawn in Google Flow, with no Gemini pages as references
- **By:** user (redo from page 1; keep the first page 1; use Flow; redraw the Gemini pages in Flow, none brought across), claude (method)
- **Scope:** general
- **Decision:** (supersedes the "new Gemini chat" part of D-389.) The user found Brito's eyes wrong on the first redraw, so all pages restarted from page 1. They then ruled the first page 1 attempt the style anchor and that small-detail edits to a page are not wanted. Google Flow (Nano Banana 2.1, free, about 400 images a day, accepts uploaded references) replaced Gemini after Gemini's daily image limit; pages 5-8 were drawn there. Then the user ruled that the Gemini pages 1-4 are redrawn in Flow too, and no Gemini page is used as a reference. The style anchor for pages 1, 3 and 4 is the Flow page 2; the references are the character sheets only. The story session also required page 2 to be redrawn: the cat sits far from the fire with his back to it (the script's fire-avoidance sets up page 8).
- **Why:** one generator and one style anchor keep the pages consistent; Flow has the quota; the story needs the fire-avoidance panel.
- **Cost if wrong / revisit when:** the redrawn pages 1-4 drift from pages 5-8, or the character sheets (made in Gemini) pull the style.
- **Refs:** `docs/stories/odyssey/gemini-prompts.md`.

### D-391 · 2026-12-07 · rom:seaglass: odyssey ep-01 dialogue tightened to short spoken balloons
- **By:** user (claude accepted the comic session's line edits)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** After lettering, the user found the dialogue too wordy and AI-sounding. The balloons are shortened to one sentence or two with spoken rhythm, beats unchanged. The final text is the letter.py PAGES in the comic session's worktree; ep-01.md matches it, except P8 keeps present tense ("She eats those") so it does not hint she is gone.
- **Supersedes:** the fuller dialogue asked for in D-388, on length only.
- **Refs:** docs/stories/odyssey/episodes/ep-01.md

### D-392 · 2026-12-07 · rom:seaglass: odyssey comic restarted as the plain Seaglass run told as comedy, with Brito as the cat
- **By:** user
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** The Ogygia frame, the flashbacks, the castaway teller, the unnamed trainer and the secret of the Mudkip's name are dropped. The story is the run as it happened, as comedy. Brito is a house cat brought to Hoenn with Brendan's family who has just seen the film The Odyssey and wants an epic saga; the film only inspires the names. Brito takes the player's place (no human Brendan on the page). Each teammate gets their own character and world building, one episode each, in the order they join. The character sheets and art style stay. Canon stays as D-382 set it (only the Maxie wipe).
- **Supersedes:** D-383 (unnamed trainer takes the Mudkip's name), D-386 (castaway with seaweed cape) and the Ogygia frame of D-382 and D-388; the old drafts are kept under docs/stories/odyssey/archive/ogygia-frame/.
- **Refs:** docs/stories/odyssey/brief.md

### D-393 · 2026-12-07 · rom:seaglass: odyssey ep-01 (Odysseus the Mudkip) shape agreed
- **By:** user
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** Episode one covers the arrival in Littleroot to the walk back after May's fight, no death. Brito talks (reason to be told later), picks a random ball so as not to dirty a paw, saw the film on the TV in Brendan's room, and names the Docile female Mudkip Odysseus. Teammates take their character from their nature. The span ends before the first gym; the Mudkip's death is a later episode.
- **Refs:** docs/stories/odyssey/shapes/ep-01.md

### D-394 · 2026-12-07 · rom:seaglass: odyssey ep-01 drafted; voices built from cast profiles; Birch's attacker is a Zigzagoon
- **By:** user (voices), agent (Zigzagoon ruling)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** Every character's lines are built from a researched personality profile in docs/stories/odyssey/cast.md (user approved the sample voices). Ep-01 is drafted in eight panel-4 pages. On Route 101 Birch's attacker is drawn as a Zigzagoon, because the log's KO says Zigzagoon [odyssey-01:e000141]; the player's narration and the material said Poochyena, and on outcomes the log wins.
- **Refs:** docs/stories/odyssey/cast.md, docs/stories/odyssey/episodes/ep-01.md, docs/stories/odyssey/issues.md

### D-395 · 2026-12-07 · rom:seaglass: odyssey ep-01 approved as the voice sample
- **By:** user
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** The rewritten ep-01 is the story's voice sample (brief voice_samples), and later episodes are measured against it. Odysseus eating things she should not is canon.
- **Refs:** docs/stories/odyssey/brief.md, docs/stories/odyssey/invented.md

### D-396 · 2026-12-07 · Odyssey ep-01: lettering done by script, with dialogue tightened for speech
- **By:** user (pages picked 1B, 2B, 3A, 4A; "text too small", dialogue sounds AI), claude (method), story session (accepted the rewritten lines; page 8 balloon 2 in present tense so it does not hint she is gone)
- **Scope:** general
- **Decision:** The final Flow pages are saved by the user (the built-in browser cannot save files; Claude in Chrome was not connected) into `docs/stories/odyssey/art/`. `docs/stories/odyssey/letter.py` letters them with Pillow (Comic Sans MS, font fitted to each blank bubble or caption box, tail rows skipped) into `lettered/`. Dialogue was rewritten after reading comic-writing guides: one short sentence per balloon, no echoing the art, no hedging, read aloud. The tightened lines in `letter.py` PAGES are the source; the story session aligns `ep-01.md` to them.
- **Why:** the script text read as machine-made once in balloons; fitted fonts came out too small until the size cap was raised.
- **Cost if wrong / revisit when:** page 1's bubbles are small, so its text is smallest; redraw page 1 with bigger blank bubbles if that is not enough.
- **Refs:** `docs/stories/odyssey/letter.py`, `docs/stories/odyssey/gemini-prompts.md`.

### D-397 · 2026-12-07 · Odyssey ep-01 reset: new comedy pages drawn in Flow and lettered verbatim; old Ogygia pages archived
- **By:** story session (D-392 reset, ep-01 approved), user (picked the final Flow tiles, saved them to ~/Downloads/odyssey run), claude (method)
- **Scope:** general
- **Decision:** (supersedes the page text and art of D-396; its method stays.) The 8 new ep-01 pages were drawn in Flow from the character sheets (no-cape Brito, cast sheet) and page 2 as style anchor, then lettered by `letter.py` with the text of `episodes/ep-01.md` verbatim (tags stripped). The old Ogygia `art/` and `lettered/` moved to `docs/stories/odyssey/archive-ogygia/` and are not reused. Page 3 took four Flow attempts (double bags, Birch far away); the fix was to state that Birch carries no bag and only one satchel exists, on the path.
- **Why:** the story was reset to a Seaglass comedy; the script text is fixed, so the bubbles were not resized to fit it.
- **Cost if wrong / revisit when:** page 1 (panels 3-4), page 2 panel 1 and page 5 panel 2 have small blank bubbles, so their text is 9-11 px; page 1 panel 4's large bubble sits by Brito, whose line is short, while Mum's long line is in the small one. Redraw those pages with bigger bubbles if the text reads too small.
- **Refs:** `docs/stories/odyssey/letter.py`, `docs/stories/odyssey/episodes/ep-01.md` (in the odyssey-story worktree).

### D-398 · 2026-12-07 · Odyssey ep-01: pages 1, 2 and 5 redrawn with bubbles sized to the script
- **By:** user ("Yes, redraw"; downloaded the new tiles), claude (method)
- **Scope:** general
- **Decision:** (supersedes the small-bubble limitation in D-397.) Pages 1, 2 and 5 were redrawn in Flow with the previous version of the page attached and bubble sizes stated as shares of the panel. Page 1 panel 4 is mirrored (Brito left, Mum right) so Mum's long line gets the large bubble and Brito speaks first. The smallest lettering on any page is now 12 px on a 1024 px page.
- **Why:** the script text is fixed, so the art has to give it room; 9-11 px did not read.
- **Cost if wrong / revisit when:** for future pages, state each bubble's size from its line length in the first prompt.
- **Refs:** `docs/stories/odyssey/letter.py`.

### D-399 · 2026-12-07 · Odyssey ep-01 page 5: a wrong bubble tail is fixed by script, not by a redraw
- **By:** user (reported: panel 3, Brito's bubble points at Birch), claude (method)
- **Scope:** general
- **Decision:** `docs/stories/odyssey/fix_p5_tail.py` erases the tail and draws a new one down to Brito on `art/p5.jpg` (run once on a fresh Flow download, then `letter.py`). Check every bubble's tail against its speaker before calling a page done.
- **Why:** a Flow redraw can change anything else on the page; the local edit touches only the tail.
- **Cost if wrong / revisit when:** the page is redrawn; the script's coordinates then no longer apply.
- **Refs:** `docs/stories/odyssey/fix_p5_tail.py`.

### D-400 · 2026-12-07 · Odyssey ep-01: all bubble tails checked; page 7 panel 3 tail lengthened
- **By:** user ("Yes, check all"), claude (check and fix)
- **Scope:** general
- **Decision:** Every tail on the 8 pages was checked against its speaker at full size. Apart from page 5 (D-399), only page 7 panel 3 was unclear: Brito's tail stopped short of him. `docs/stories/odyssey/fix_p7_tail.py` lengthens it (run once on a fresh Flow download, then `letter.py`).
- **Why:** a tail that reaches nobody leaves the speaker to guess.
- **Cost if wrong / revisit when:** the page is redrawn; the script's coordinates then no longer apply.
- **Refs:** `docs/stories/odyssey/fix_p7_tail.py`.

### D-401 · 2026-12-07 · The Odyssey comic folder is local only: gitignored, with a copy in the main checkout
- **By:** user
- **Scope:** general
- **Decision:** `docs/stories/odyssey/` and everything under it is gitignored. A combined copy of the story worktree's files and the art worktree's files is in the main checkout at `docs/stories/odyssey/`, so it can be browsed in Finder (`.claude/worktrees` is hidden there). The entries of the comic branches were renumbered to follow main when this was merged.
- **Why:** the user wants to see the files in Finder and not track them.
- **Cost if wrong / revisit when:** an ignored folder has no history or backup in git; `comic/odyssey-canon` still tracks some story files and must not be merged as it is.
- **Refs:** `.gitignore`.

### D-500 · 2026-12-07 · FireRed (M6 slice 2) paused; automatic onboarding comes first
- **By:** user
- **Scope:** milestone M6, general
- **Decision:** FireRed is paused: no FireRed ROM is planned for a story now. Next is a way to onboard a new ROM with no human input, so anyone using the pipeline can let it run until the ROM is ready to play. The FireRed scouting stays useful later: the ROM in the user's folder is FireRed (U) rev 0, SHA-1 `41cb23d8…`, which pret's `pokefirered.sym` matches (gSpeciesNames 0x08245EE0 decodes BULBASAUR); about 45 places in `pipeline/` treat "vanilla" as Emerald (anchors, flags, script ids, seeds), and the TM Case, Berry Pouch, Fly map and region-name table need new code.
- **Why:** the user's goal is hands-off onboarding; a new base only helps ROMs they will play.
- **Cost if wrong / revisit when:** when a FireRed or CFRU hack is chosen for a story; start from this entry and pret pokefirered (cloned in `.scratch/pret/`).
- **Refs:** D-360.

### D-501 · 2026-12-07 · Automatic onboarding: Python driver with any AI agent as a command; test ROMs Emerald and Heart & Soul
- **By:** user (approach A, any AI not only Claude, test ROMs); claude (builder-check calls)
- **Scope:** milestone M6, general
- **Decision:** `nuz onboard --auto` owns the order, retries and the doctor loop; only judgement steps (the intro, getting the game into the state a discover step asks for, the story order) go to an AI agent set as one command (presets for Claude Code and Codex), driving the game through the `nuz` MCP tools. Claude's calls: "ready" means every doctor tool's status, never `profile.verified`; the needed test cheats become MCP tools gated to test runs (no shell for the agent); before the profile reads RAM the agent may use `screenshot` and raw `press_buttons` (no rule is in play yet); the agent writes a confirmed story order to `profile.json -> area_order` with its evidence in the report (the user did not pick between confirm and propose). Test ROMs: vanilla Emerald and Pokémon Heart & Soul v1.2.1 (SHA-1 `a4be81f8…`), which a scratch probe shows is built on vanilla pokeemerald with relocated tables and no pret symbols; every vanilla table finder locates its table except `species`.
- **Why:** the user wants no human control and no tie to one AI provider; Heart & Soul is new for the next play and exercises AI-answered discovery.
- **Cost if wrong / revisit when:** if the AI's confirmed story order is wrong, level-cap stages and area unlocks are wrong until a person fixes `area_order`; switch to "propose only" if that happens often.
- **Refs:** docs/superpowers/specs/2026-12-07-auto-onboarding-design.md

### D-502 · 2026-12-07 · Heart & Soul v2.0.6 replaces v1.2.1 as the test and next-play ROM; it is on expansion 1.15.2; its docs are kept per ROM
- **By:** user (the ROM, the docs); claude (what is kept and how)
- **Scope:** rom:pokemon-hns-79ee6df0, general
- **Decision:** The Heart & Soul test ROM is v2.0.6 (SHA-1 `79ee6df0869c1773c8c6a5f764afc1f8d833d8bb`, header "POKEMON HNS" BPEE, rom id `pokemon-hns-79ee6df0`), superseding v1.2.1 in D-501. Its source (github.com/PokemonHnS-Development/pokehns-expansion, tag `Release-v2.0.6`, commit `167aa6d5`) is pokeemerald-expansion **1.15.2**; a scratch probe found Pokémon entries of 268 bytes (1.9.3: 208) and moves of 68 (56), and no items table, so the pipeline's 1.9.3 constants must not be used on it. Its official docs site is saved as text per page in `roms/<id>/docs/*.md` (raw HTML in git-ignored `docs/html/`, about 28 MB), with the release notes, the repo README and FEATURES, and `SOURCES.md`. `hack_features.yaml` is filled from the docs and the source (all `confirmed: false`); where they disagree the source wins (caps after badge 8: flat 56 on Easy until the Johto league, then 70, per `src/caps.c`; the FAQ says Lance's party).
- **Why:** the user's next play is Heart & Soul v2.0.6; docs per ROM feed the player and the story order.
- **Cost if wrong / revisit when:** H&S's own Nuzlocke mode, hard level caps and challenge settings are New Game options: the run must choose and record them at New Game. Keeping docs as text loses the JS-loaded moves and Pokédex lists (the ROM extraction has them).
- **Refs:** roms/pokemon-hns-79ee6df0/{docs/,hack_features.yaml}, .gitignore, docs/superpowers/specs/2026-12-07-auto-onboarding-design.md

### D-503 · 2026-12-07 · The onboarding agent runs on Sonnet; expansion 1.15.2 support runs as its own session in parallel
- **By:** user
- **Scope:** milestone M6, general
- **Decision:** (1) The AI agent that `nuz onboard --auto` drives (the intro and discover's questions) defaults to Sonnet in the Claude Code preset; the model is part of the agent command, so a user can change it. (2) Expansion 1.15.2 support for Heart & Soul is built at the same time, in a separate session on its own branch cut from `claude/auto-onboarding`. The final automatic-onboarding test on Heart & Soul waits for both. Decision numbers: this branch uses D-503..D-519, the 1.15.2 branch D-400 and up, so the logs merge without clashes.
- **Why:** the user's choices; playing agents are always Sonnet (their earlier rule); running both at once is the quickest path to the next play.
- **Cost if wrong / revisit when:** if Sonnet cannot get through a hack's intro, the report says so and a user can set a stronger model in the command.
- **Refs:** docs/superpowers/specs/2026-12-07-auto-onboarding-design.md, D-501, D-502

### D-504 · 2026-12-07 · Agent runner: one command template, Claude and Codex presets, an ANSWER: line
- **By:** claude (implementing the approved auto-onboarding plan, task 1)
- **Scope:** milestone M6, general
- **Decision:** `pipeline/autoboard/agent.py` runs the onboarding agent as a subprocess (prompt on stdin, cwd the repo root, 1800 s default timeout). The setting is a preset name or a full command template, read from `NUZ_AGENT`, else git-ignored `.nuz/agent.json` (`{"command": ...}`), else preset `claude` = `claude -p --model sonnet --mcp-config {mcp_config} --strict-mcp-config --allowedTools mcp__nuz__*`. A string template is split with `shlex.split`, then `{mcp_config}`, `{rom_id}`, `{model}` and `{repo}` are replaced per argument (plain replace, so TOML braces survive). The per-call MCP config is a copy of `.mcp.json`'s `nuz` server with `NUZ_ROM_ID` set and an absolute `--directory`, written to `roms/<id>/onboarding/calls/mcp.json`; `.mcp.json` is never edited. The answer is the text after the last line starting `ANSWER:`; a reply without one is retried once with a format reminder, then fails ("no ANSWER line"). Timeouts and non-zero exits are failed replies. Every call's transcript (command, prompts, stdout, stderr, exit) goes to `roms/<id>/onboarding/calls/<n>-<kind>.txt` (git-ignored).
- **Why:** one template keeps the agent swappable (spec "The agent setting", D-503); a fixed last-line marker is the simplest answer format any CLI can produce.
- **Alternatives:** parsing JSON output (CLI-specific); editing `.mcp.json` per ROM (tracked file).
- **Cost if wrong / revisit when:** the `codex` preset is unverified (Codex not installed; written from its docs, `{model}` fixed to `gpt-5-codex`): check it against `codex exec --help` when installed. The claude preset's flags were checked against Claude Code 2.1.x `--help` and parse; a real answer is proven later by the live template check.
- **Refs:** pipeline/autoboard/agent.py, tests/test_autoboard_agent.py, .gitignore, docs/superpowers/specs/2026-12-07-auto-onboarding-design.md

### D-505 · 2026-12-07 · Test-run cheats as `dev_*` MCP tools; press_buttons works before the profile reads RAM
- **By:** claude (implementing the approved auto-onboarding plan, task 2; the spec's call that the cheats become MCP tools is in the D-501 design)
- **Scope:** milestone M6, general
- **Decision:** (1) Every `nuz dev` cheat is also an MCP tool `dev_<subcommand>` (`dev_give_item`, `dev_remove_item`, `dev_set_money`, `dev_heal_party`, `dev_set_party_mon`, `dev_add_party_mon`, `dev_set_flag`, `dev_set_var`, `dev_set_badges`, `dev_warp`), group `[dev]`, "test runs only". Each calls `require_test_run` first (a refusal reads and writes nothing: `{"result": "refused", "reason"}`), then the shared `pipeline.dev.cheat` (dispatch, verification, `cheat` event; moved out of `cmd_dev`, which now calls it too), and returns `{"result": "done", ...}` or `{"result": "failed", "reason"}` (a bridge/profile error; a write that may have landed is logged, as the CLI did). This supersedes the "never an MCP tool" part of D-122 and D-181; their test-runs-only gate is unchanged. (2) The `dev` group stays out of the server `instructions` (every player's context; it was 98 characters under its 12,000 target): the tools are in `help()` groups and `help("dev")`. The tool-docstring budget rises from 25,000 to 26,000 for them. (3) `press_buttons` on a profile with no RAM symbols (as `nuz onboard` writes it) returns `{"frame", "state_unread"}` instead of an error after the keys were already pressed; `screenshot` already worked there (the recorder logs it without a state). (4) `nuz doctor` lists each `dev_*` tool with what its cheat reads (`TOOL_NEEDS`); `mode:load_map` gets its producer (`--only load_map`), `symbol:sb1.vars` is named only (filled by `nuz extract --only vars`).
- **Why:** the onboarding agent has no shell (spec "Discover"); an error after a real press would make an agent press again.
- **Alternatives:** registering the dev tools only when an env var is set (keeps them out of a real run's tool list entirely; not needed while the gate refuses, and the agent runner does not set one).
- **Cost if wrong / revisit when:** a player on a real run sees the dev tools in its tool list (they refuse there); if a player ever tries them, register them only for the onboarding agent's MCP config.
- **Refs:** pipeline/dev.py (`cheat`, `CHEAT_ARGS`), pipeline/cli.py (`_cmd_dev`), pipeline/mcp_server.py (`_dev`, `dev_*`, `_press_buttons`), pipeline/guide.py, pipeline/rom/doctor.py, tests/test_mcp_dev_tools.py, tests/test_guide.py, tests/test_dev.py

### D-506 · 2026-12-07 · Auto onboarding driver: layout picked by table strides on an Emerald base, resumable phase state
- **By:** claude (implementing the approved auto-onboarding plan, task 3; the Emerald-base check first is the controller's ruling)
- **Scope:** milestone M6, general
- **Decision:** `nuz onboard --auto <rom> [--agent ...]` calls `pipeline.autoboard.driver.run`, which runs `PHASES` (static, launch, intro, discover, story_order, doctor, report) in order, each `phase_<name>(ctx) -> bool`. `roms/<id>/onboarding/state.json` keeps `done`, `attempts`, `notes` and `agent`; a phase in `done` is never redone, False stops with `roms/<id>/onboarding_report.md` (exit 1), and a phase not written yet stops as "not implemented yet". Before anything is read or written, a run in `.nuz/session.json` whose `run.json` story is not `pipeline-tests` (or that has no readable run.json) refuses (exit 2). The static phase: (1) the header base must be Emerald (`identify().base_guess == "E"`), else "base not supported yet: <base>"; (2) `pick_layout` runs `discover_tables` read-only with each `LAYOUT_FILES` entry and takes the first whose found `species`/`moves`/`items` strides equal the file's `structs` sizes (`species`/`move`/`item`), else "engine not supported: no layout matches" with the measured strides; (3) `onboard(layout=picked)`, `nuz tables`, `nuz extract` (their output goes to the notes on a non-zero exit). `onboard.rom_id_for` now gives the rom id without onboarding.
- **Why:** spec step 1 (layout from which finders succeed, not a default). FireRed has vanilla Emerald's struct sizes (measured: species 28, moves 12, items 44 under the vanilla finders, nothing under the expansion finders), so strides alone would pick vanilla for it; the base check goes first. No version is hard-coded, so a new layout file (expansion 1.15.2) is just another entry.
- **Alternatives:** picking by header code alone (cannot tell vanilla from expansion hacks, which keep BPEE).
- **Cost if wrong / revisit when:** two layouts with equal species/move/item sizes would both match and the first wins; add another stride (abilities, learnsets) then. A FireRed/CFRU reader would replace the base check.
- **Refs:** pipeline/autoboard/{driver,state}.py, pipeline/cli.py (`cmd_onboard`), pipeline/rom/onboard.py, tests/test_autoboard_static.py, docs/handover.md

### D-511 · 2026-12-07 · Auto onboarding: the picked layout wins over a skeleton profile; a step's exception is a stop
- **By:** claude (controller ruling in the task 3 review; numbered D-511 because the plan reserves D-507..D-510 for tasks 4 to 7)
- **Scope:** milestone M6, general
- **Decision:** Adds to D-506. (1) `onboard` keeps an existing profile's layout, so the static phase sets `layout` to the pick after it. An existing profile that already has `rom_tables` or `symbols` under a different layout stops the phase before anything is written: "profile layout <X> differs from the picked <Y>: remove roms/<id>/profile.json or fix the layout". The check runs before `onboard`, because `onboard` applies pret symbols on a known SHA-1 (vanilla Emerald), which would make every skeleton look like it has data. (2) An exception in onboard, `nuz tables` or `nuz extract` is a non-zero exit: what it printed and its traceback go to the notes, the state is saved and the report written.
- **Why:** a ROM first onboarded by hand (plain `nuz onboard` defaults to vanilla) would otherwise be read with the wrong layout; a crash would otherwise lose the output and the state.
- **Cost if wrong / revisit when:** a profile with data under the wrong layout needs a person; revisit if that happens often.
- **Refs:** pipeline/autoboard/driver.py (`_onboard`, `_quiet`, `phase_static`), tests/test_autoboard_static.py

### D-507 · 2026-12-07 · Auto onboarding live phases: launch, intro and discover with the agent answering; flag signature from the profile
- **By:** claude (implementing the approved auto-onboarding plan, task 4; the brief's values are the controller's)
- **Scope:** milestone M6, general
- **Decision:** (1) `phase_launch` refuses on a real run (the driver's guard), creates run `autoboard-1` (story `pipeline-tests`) or reuses it when it is an active test run (else stops), and calls the launcher's `start`, which returns once the bridge answers; a resumed run whose session and port are still up is not started again. (2) `phase_intro` sends the brief plus the intro task (kind `intro`); the answer must start with `ready` (the agent may list its New Game choices after it) or the phase stops with the answer; when the profile can already read the party, an empty party from RAM also stops it. (3) `agent_ask(ctx, step)` sends the brief, the step name and the question verbatim (kind `discover`); `enter` becomes `""`; a failed reply or a `stuck:` answer raises `AgentFailed`. The discover phase finds the asking step in `discovery.json` (`question.step`, written by discover's `Progress` before it asks), runs a full `discover(rom_id, ask=...)`, and on any exception counts `attempts["discover:<failed step>"]` (the step `Progress` marked failed) and retries once (discover saved what the earlier steps found). (4) `flag_signature(rom_id)` writes `roms/<id>/flag_signature.json` when absent: set `[mechanics.flag_bases.system_flags]` (SYSTEM_FLAGS + 0 is the "Pokémon received" flag, as `extract/scan.py` already reads it), clear and `badge_flags` = `mechanics.badge_flags`; None when the profile has either missing (step_flags needs a set flag). (5) `pipeline/autoboard/brief.md` is the shared brief. (6) `ask_agent`: a missing binary or a broken `.nuz/agent.json` is a failed reply `cannot start agent: ...` with a transcript; an empty `ANSWER:` counts as missing; `**ANSWER:** x` is accepted.
- **Why:** spec steps 2-5; discover's `ask` callback cannot see the step otherwise, and `Progress` already writes it.
- **Alternatives:** a module global set by a patched `run_discovery` (changes discover); a Poké Ball check from RAM in the intro (needs bag symbols the profile may not have yet: a `shortcut:` comment marks it).
- **Cost if wrong / revisit when:** a signature of one set flag and eight clear ones may match several offsets in SaveBlock1 (the hand-written Emerald one added FLAG_SYS_POKEDEX_GET, the running shoes and an unused clear flag); then `sb1.flags` stays pending with the candidates and the doctor loop (task 6) must add set flags from extracted intro setters (spec step 5). Not yet checked against a live save.
- **Refs:** pipeline/autoboard/{live,agent,driver}.py, pipeline/autoboard/brief.md, tests/test_autoboard_live.py, tests/test_autoboard_agent.py, docs/handover.md

### D-512 · 2026-12-07 · Auto onboarding: the launch phase runs again on every resume
- **By:** claude (controller ruling in the task 4 review)
- **Scope:** milestone M6, general
- **Decision:** Adds to D-506/D-507. While any phase after `launch` is not done, the driver runs `phase_launch` again even when `launch` is in `state.done`; it is a no-op when `.nuz/session.json` names this run and its bridge port answers, else it starts mGBA. `done` never holds a phase twice.
- **Why:** after `./stop.sh`, a reboot or a crash, a resumed `--auto` would otherwise run `intro`/`discover` against no emulator and stop there on every re-run.
- **Cost if wrong / revisit when:** a port answered by something other than this run's mGBA counts as up; discover's ROM check then refuses with a clear message.
- **Refs:** pipeline/autoboard/driver.py (`run`), tests/test_autoboard_live.py

### D-508 · 2026-12-08 · Auto onboarding: the agent orders the areas from the docs; the driver checks and confirms it
- **By:** claude (auto-onboarding plan, task 5)
- **Scope:** milestone M6, general
- **Decision:** New phase `story_order` (`pipeline/autoboard/story_order.py`). The agent (kind `story_order`) gets every area's id, name and maps from `extracted/areas.json` and the paths (not contents) of `roms/<id>/docs/` ("none" when missing or empty, noted as "no docs"); it gives its evidence in the reply and answers a JSON list of area **ids** (not display names: `area_order.order` and `build_areas` key on ids, and names can repeat across map sections). The driver accepts a non-empty list of known ids without repeats; areas left out are appended in extracted (map) order and noted. It writes `profile.area_order = {"order", "confirmed": true, "by": "agent", "evidence": <transcript path>}` (`Profile.area_order` is kept as a dict, so the extra keys survive) and re-runs `run_extract(rom_id, None)`. A rejected list (or a failed agent call) gets one retry naming what was wrong, then the phase is skipped with a note (the order stays unconfirmed; not a stop). An extract failure is a stop, with its output in the notes.
- **Why:** design step 6; the AI only writes `area_order`; an unconfirmed order still plays, stale extracted files do not.
- **Alternatives:** an answer of display names mapped to ids (ambiguous when two sections share a name).
- **Cost if wrong / revisit when:** a wrong but valid order is confirmed: the user re-orders `profile.json -> area_order` by hand and re-extracts; the transcript holds the agent's evidence.
- **Refs:** pipeline/autoboard/story_order.py, pipeline/autoboard/driver.py, tests/test_autoboard_story.py, docs/handover.md

### D-509 · 2026-12-08 · Auto onboarding: the doctor loop and the onboarding report
- **By:** claude (auto-onboarding plan, task 6; controller rulings on the `dev_` gate, unverified, early-stop report, fixes and attempts)
- **Scope:** milestone M6, general
- **Decision:** New phase `doctor` (`phase_doctor` in `pipeline/autoboard/driver.py`). It runs `doctor.diagnose`; done when every tool not named `dev_*` is `ready` (`dev_*` tools are test cheats: listed in the report when not ready, never waited on; `unverified` items never block, they are listed). Otherwise each `steps_to_run` step with fewer than 2 attempts runs `discover(rom_id, ask=agent_ask(ctx, step, when), only={step})`: `agent_ask` got an optional `when`, put in the prompt as the state the step needs. Attempts are counted in `State.attempts["doctor:<step>"]` (saved before the call, so a resume continues the count). The `nuz extract <id> [--only <step>]` and `nuz tables <id>` fixes the doctor rows name run once each, mapped to the same `run_extract` / `cmd_tables` calls the static phase uses. The loop stops (False) when a pass runs nothing. New `pipeline/autoboard/report.py`: `write_report(ctx, stopped=None)` writes the tracked `roms/<id>/onboarding_report.md`: each phase's result, the doctor summary line and every tool not ready with its missing needs and fixes, every unverified item, every cheat (`cheat` events of `runs/autoboard-1/events.jsonl`), every agent call (kind, the answer read from the transcript's last stdout, transcript path), the story order and its evidence, the agent setting, command and model (read from `--model`/`-m`; "unread" when absent), and the notes. A part that cannot be read says "unread" with the error. The `report` phase calls it; `run()` calls it on every stop (replacing `_report`), and a phase that raises is now a stop with its traceback in the notes. If `write_report` itself fails, the error goes to the notes and the run still returns 1.
- **Why:** design steps 7 and 8; a stopped run always leaves a report; the doctor rows already name what to run and when.
- **Alternatives:** waiting on `dev_*` tools (they are not play tools); new commands for the fixes (the static phase's calls already exist).
- **Cost if wrong / revisit when:** a step that succeeds but leaves its row missing spends both attempts, then the loop stops with the doctor line in the report; the user runs `nuz discover --only <step>` by hand.
- **Refs:** pipeline/autoboard/driver.py, pipeline/autoboard/report.py, pipeline/autoboard/live.py, tests/test_autoboard_doctor.py, docs/handover.md

### D-510 · 2026-12-08 · Auto onboarding docs; the command template is checked with another Claude model, not Codex
- **By:** user (the Codex choice, 2026-12-07) and claude (auto-onboarding plan, task 7: the doc rules)
- **Scope:** milestone M6, general
- **Decision:** (1) README "Adding a ROM" shows `nuz onboard --auto` first and keeps the manual path after it. It documents the phases, the resume from `roms/<id>/onboarding/state.json`, the test run `autoboard-1` (story `pipeline-tests`, cheats only there, refused while a real run is active), what "ready" means (every play tool ready, `dev_*` excluded, unverified never blocks), the stop on an unsupported base, exit codes 0 done / 1 stopped / 2 refused, where the report and transcripts land, the agent setting order (`--agent`, env `NUZ_AGENT`, `.nuz/agent.json` `{"command": ...}`, preset `claude`), the presets, the placeholders, the `ANSWER:` line, and an Opus example. `docs/handover.md` sections 1, 10, 11 and 12 and the `onboard --help` text say the same in short. (2) Docs say the `codex` preset is written from Codex's docs and not tested live. (3) The model is part of the agent command: there is no separate model setting; another model is another command. (4) What a person still does after `--auto`: review `area_order` (the agent's confirmed order and its evidence) and set `profile.verified`. (5) The user chose (2026-12-07) to check spec Done #2, "the agent setting works as a full command template", with a different Claude model on the intro and one discover step, instead of installing Codex.
- **Why:** one place for a new user (README), short pointers for the next session (handover); the user did not want to install Codex for one check, and a different Claude model goes through the same template path.
- **Alternatives:** a `--model` flag (more surface for one value; the template already holds it); installing Codex to test its preset.
- **Cost if wrong / revisit when:** the `codex` preset may fail on first real use (flags or MCP config form): fix it then and say tested. A resume without `--agent` keeps an earlier run's `--agent` (`state.agent`), so a changed `NUZ_AGENT` does not win then; change it if that surprises users.
- **Refs:** README.md, docs/handover.md, pipeline/cli.py, pipeline/autoboard/agent.py, pipeline/autoboard/driver.py, docs/superpowers/specs/2026-12-07-auto-onboarding-design.md (Done when #2), D-503, D-504

### D-513 · 2026-12-08 · Auto onboarding: final-review fixes (doctor gate, restarts, ANSWER parsing, tracked ROM dirs)
- **By:** claude (controller rulings on the whole-branch review of `nuz onboard --auto`)
- **Scope:** milestone M6, general
- **Decision:** (1) The doctor ready gate skips a play tool whose missing needs are all in `doctor.NO_STEP` minus `mechanics:engine` (no discover step fills them: `symbol:gTextPrinters`, `mode:fly_map`, `symbol:sb1.vars`); the report lists it under "Needs a person" as "needs a person: no discover step fills <key>". `mechanics:engine` still blocks. (2) The intro ends with an in-game save; the brief says to choose CONTINUE on the title screen; a relaunch on resume (launch already done) with a save state in `runs/autoboard-1/saves/` starts mGBA with `recover=True`, reason "autoboard resume" (the newest state, as `--recover` loads). (3) `_answer` strips leading `` ` ``, `*`, `>` and spaces before `ANSWER:` and `` ` ``/`*` around the value. (4) `run()` refuses (exit 2, before any phase) a ROM dir whose profile has data (`rom_tables` or `symbols`) and no `onboarding/state.json`; it saves the state right after that check, so a crash mid-static resumes instead of refusing. (5) A `SystemExit` in a phase or in `_quiet` is a stop with its message in the notes (`_quiet` returns its int code, else 1); KeyboardInterrupt is not caught. (6) The agent runs with `Popen(start_new_session=True)`; on timeout its process group is killed (its MCP server stops pressing keys) and the partial stdout/stderr go to the transcript. (7) `onboarding_report.md` paths are written relative to the repo root. (8) `--layout` with `--auto` is refused (exit 2). (9) `story_order` keeps an `area_order` a person confirmed (`confirmed` and `by` not `agent`), with a note, and asks no agent. (10) Docs say `{model}` is always `gpt-5-codex`, name the "engine not supported: no layout matches" stop, and drop the stale "next free D-213" note.
- **Why:** spec §7 (items no step can fill are listed, never waited on): without (1) a ROM without pret symbols could never pass the doctor phase. Without (2) `./stop.sh`, a crash or a reboot left the game on the title screen with no save while `intro` was done. Agents copy the brief's inline-code `` `ANSWER: ...` ``. `rom_id_for` maps vanilla Emerald to the tracked `roms/emerald-us-f3ae0881/`, which `--auto` would rewrite. An agent killed alone left its MCP child running.
- **Alternatives:** waiting on NO_STEP items until a person fills them (the run never ends); a `--force` flag to onboard over a tracked dir (not needed: move the dir away); recovering on every relaunch (the first launch has no state).
- **Cost if wrong / revisit when:** a NO_STEP item that a later step learns to fill must leave `NO_STEP`, or the gate stops waiting on it. The recover loads the newest state of the run, which may be a recorder checkpoint rather than the stop state; fine for a test run.
- **Refs:** pipeline/autoboard/{driver,agent,live,report,story_order}.py, pipeline/autoboard/brief.md, pipeline/cli.py, README.md, docs/handover.md, tests/test_autoboard_*.py, D-509, D-512

### D-514 · 2026-12-08 · general: auto-onboarding entries renumbered D-380..D-393 to D-500..D-513
- **By:** claude (asked by the expansion-1.15 session, which did the same on its branch as D-531)
- **Scope:** general (bookkeeping)
- **Decision:** Main merged the comic entries as D-380..D-401, so this branch's D-380..D-393 became D-500..D-513 (+120, same order), in the log and in every reference (README, handover, spec, plan, code comments, tests). New entries on this branch use D-514..D-519, then D-540 and up; the expansion-1.15 branch uses D-520..D-539; main counts from D-402.
- **Why:** Two branches picked the next free number at the same time (as D-329).
- **Cost if wrong / revisit when:** a commit message before this one cites D-38x/D-39x for an auto-onboarding decision: read it as +120.
- **Refs:** D-329, D-500..D-513.

### D-515 · 2026-12-08 · Auto onboarding: fixes from the first live Emerald run (doctor notes, load_map walks, brief, timeout)
- **By:** claude (controller rulings on the first live `nuz onboard --auto` run, vanilla Emerald `pokemon-emer-5ee1eb09`)
- **Scope:** milestone M6, general
- **Decision:** (1) `phase_doctor` reads the step's entry in `discovery.json` (this run's steps only) after `discover(only={step})` returns: status `done` is noted "done (attempt N)" as before; `pending`, `skipped` or no entry is noted "attempt N found nothing: <reason>" (the attempt still counts). (2) `load_map` asks the player to stand one step in front of a warp, facing it, and to name its direction (up, down, left or right); the step holds that key 16 frames, then watches `gMain.callback2` as before (same checks, `MAX_BATCHES`, pending messages). Any other answer is pending "answer <x> is not up/down/left/right; pressed nothing". `load_map` joins `PRESSING_STEPS`, so `discover()` refuses it on a real run; doctor's `mode:load_map` text says "on the overworld, facing a warp one step away; name its direction when asked". (3) `brief.md`: rule refusals (`rule_blocked`, `not_counted`, `encounter_at_risk`, `cap_unknown`) are never worked around with `press_buttons`; a `not_discovered` refusal (a screen or value the profile cannot read yet) is not a rule, so on this test run `screenshot` + `press_buttons` may get through or close that screen; before answering, leave no unrelated prompt or menu open. (4) `ask_agent`'s default timeout is 3600 s (was 1800).
- **Why:** The live run stopped in the doctor phase at 29/64 tools. (1) The notes said "done" for steps that found nothing, so the report hid why. (2) An agent's call ends at its answer, so nobody walked through the door after "press Enter, then walk": `load_map` could never pass with an agent; it was the only "answer, then act" step. (3) A leftover "Delete a move to make room for EMBER?" prompt (`learn_move` refused it as `not_discovered`) blocked seven later steps, because the brief forbade `press_buttons` around any refusal. (4) The intro and `battle_doubles` calls timed out at 1800 s.
- **Alternatives:** (2) keeping the wait and having the driver walk after the answer (the step knows the warp check, the driver does not); guessing the direction from the map (play logic in a tool, against the ROM-independence rule).
- **Cost if wrong / revisit when:** (2) a warp entered by a direction key that is not "into" it (a ledge, a hole, a door that needs A) does not trigger with a held direction: the step stays pending with "no warp seen". A player not yet facing the warp turns first and may not take the step in 16 frames.
- **Refs:** pipeline/autoboard/{driver,agent}.py, pipeline/autoboard/brief.md, pipeline/rom/discover/{load_map,core}.py, pipeline/rom/doctor.py, README.md, docs/handover.md, tests/test_autoboard_doctor.py, tests/test_discover_load_map.py, tests/test_discover_gate.py, D-505, D-509

### D-516 · 2026-12-08 · Discover runner passes each step's result on; doctor notes keep where an exception broke
- **By:** claude (second live Emerald run under `nuz onboard --auto`, after D-515)
- **Scope:** milestone M6, general
- **Decision:** The `run_discovery` wrappers for map, objects, dialogue, battle_ram, battle_bag (`step_bag`), trainer and learn_move now `return` their step's result, so a step that returns False after recording `out.pending` shows as pending with its reason in `discovery.json`, not done. The doctor phase's note for a discover step that raised now ends with the last two stack frames.
- **Why:** live run 2 showed `trainer` "done" twice while `gBattleTypeFlags` stayed missing, `dialogue` "done" while `gWindows` stayed missing, and `dialogue` failing with a bare `IndexError: index out of range`: the wrappers dropped the False (D-515's check could not see it) and the note had no location.
- **Alternatives:** reading `out.pending` in the driver (the runner already maps False + pending to "pending"; the wrappers were the gap).
- **Cost if wrong / revisit when:** a full `nuz discover` now marks those steps pending/skipped in discovery.json where it said done; nothing reads that status but the UI and the autoboard doctor.
- **Refs:** pipeline/rom/discover/runner.py, pipeline/autoboard/driver.py, tests/test_discovery_progress.py, D-515.

### D-517 · 2026-12-08 · The flags step reads the money again after the amount is typed
- **By:** claude (second live Emerald run under `nuz onboard --auto`)
- **Scope:** milestone M6, general
- **Decision:** `step_flags` reads SaveBlock1 (pointer and bytes) a second time after the trainer-card money is typed and matches the money against that read, not the one taken before the question.
- **Why:** live, the agent typed ₽5324 and `u32 ^ key == 5324` matched nothing: between the flags read and the answer the player may play (earn money) and Emerald moves SaveBlock1 (its pointer read 0x02025A40 at discovery and 0x02025A1C later).
- **Cost if wrong / revisit when:** none known: the second read is the moment the amount was seen.
- **Refs:** pipeline/rom/discover/flags.py, tests/test_discover_flags.py, D-516.

### D-518 · 2026-12-08 · The flags step breaks a signature tie by one item-ball pickup
- **By:** user (picked the before-and-after check over guessing set flags from intro scripts), claude (the build)
- **Scope:** milestone M6, general
- **Decision:** When the flag signature matches several offsets in SaveBlock1 and the ROM's item-ball flags are known (`extracted/script_events.json`, type `item_ball`), `step_flags` asks the player to pick up one item ball not taken yet (or type skip), reads SaveBlock1 again (through its pointer) and keeps the one signature match where an item-ball flag turned from 0 to 1. Several or none stay pending, naming what turned on where. With a unique signature match nothing more is asked. `discover()` passes the item-ball flags to the step; doctor's flags hint and the handover say so.
- **Why:** live run 2: `--auto`'s signature (one set flag, the eight badge flags clear) matched 107 offsets. Flags set by the intro's scripts were the other option, but those scripts often run under conditions, so the set list would be a guess (D-074).
- **Alternatives:** guessing set flags from flag_setters (rejected by the user); more clear flags from late-story item balls (weaker: zeroed regions still match).
- **Cost if wrong / revisit when:** the step needs an item ball the player can reach; the agent finds one with `find_item`/`walk_to`. A pickup that also flips another item flag elsewhere in a signature match would leave two candidates (pending, never a wrong pick).
- **Refs:** pipeline/rom/discover/{flags,runner}.py, pipeline/rom/doctor.py, docs/handover.md, tests/test_discover_flags.py, tests/test_discovery_progress.py, tests/test_discover_pret_symbols.py, D-517.

### D-519 · 2026-12-08 · The pickup tie-break checks the named item, the map and that nothing else turned on (supersedes D-518's check)
- **By:** claude (review of D-518: a look-alike offset could be kept)
- **Scope:** milestone M6, general
- **Decision:** The flags step now asks the player to pick up one item ball and type the item's name. A signature match is kept only when, across the pickup, the signature still holds there, the only bit in its flag bytes that turned 0->1 is one item ball's flag (bits that cleared are allowed: temporary flags reset at a map change), that ball holds the named item (case, spaces, punctuation and accents ignored) and, when `sb1.location` is known, lies on the current map. One such match is recorded; none or several stay pending, naming what matched where. `discover()` passes the item balls as flag -> {map, item_name} from `extracted/script_events.json`.
- **Why:** with D-518's "any item-ball flag turned on" a press of Enter without a real pickup, while a look-alike region in changing SaveBlock1 data flipped a bit, recorded the wrong offset (reproduced with the test fakes); and walking to a ball changes many bytes, so most live runs would have stayed pending. D-074: never guess.
- **Cost if wrong / revisit when:** a hack whose item-ball script sets more than the ball's flag in the same flag bytes (another flag on pickup) never matches: pending, not a wrong pick. The agent must type the item name the game shows.
- **Refs:** pipeline/rom/discover/{flags,runner}.py, tests/test_discover_flags.py, tests/test_discovery_progress.py, D-518.
### D-520 · 2026-12-07 · Expansion 1.15.2 slice: base plus per-ROM patch, a kept generator, two PRs, day and night encounters
- **By:** user (all four, the recommended options)
- **Scope:** milestone M6, general / rom:pokemon-hns-79ee6df0
- **Decision:** (1) `pipeline/rom/data/` holds plain upstream pokeemerald-expansion 1.15.2 engine files; what a hack changes goes in `roms/<rom-id>/engine_patch.json`, merged by the loader. (2) A kept script, `scripts/gen_engine_data.py`, makes the files from an expansion source tree (struct offsets by compiling its headers), and the patch as the difference from the base. (3) Two PRs: PR 1 static (engine check, data, tables, extract on Heart & Soul), PR 2 play side. (4) Wild Pokémon are extracted per time of day (morning, day, evening, night); an area stays one Nuzlocke encounter at any time; an empty slot falls back to Day (hns `src/wild_encounter.c:417-451`).
- **Why:** a source inventory found Heart & Soul changes upstream 1.15.2 (16 script commands, two string ids appended, SpeciesInfo 268 bytes, badge flags from 0x880, 6 bag pockets): those must not reach the next plain 1.15.2 hack. PR 1 lets the auto-onboarding session start its static steps sooner.
- **Alternatives:** one file set generated from H&S (rejected: the next 1.15.2 hack would read shifted ids); full engine files per ROM (rejected: copies); files made by hand once; one PR; day-only encounters (night-only Pokémon would be missing).
- **Cost if wrong / revisit when:** if most hacks change their engine heavily, the patch grows toward a full set; revisit then.
- **Refs:** docs/superpowers/specs/2026-12-07-m6-expansion-1-15-design.md, docs/superpowers/plans/2026-12-07-m6-expansion-1-15.md

### D-521 · 2026-12-07 · Expansion 1.15.2 builder calls: engine read from the ROM header, one resolver, engine-level finder anchors, per-ROM anchors file
- **By:** claude (the user may overrule at plan review)
- **Scope:** milestone M6, general
- **Decision:** The engine version is read from the RHH ROM header (`src/rom_header_rhh.c`) and recorded as `mechanics.engine`; `profile.layout` stays "expansion" and the version picks the files; a version with no files is refused by name. `engine_data(name, profile)` replaces the module-level loads (no profile keeps 1.9.3, so Seaglass is unchanged). Table finders anchor on facts every expansion ROM has; a table with none (trainers, wild headers) takes its anchor from `roms/<rom-id>/anchors.json`. Trainers: the Normal difficulty row, plus Easy/Hard parties where filled. New JSON keys only on 1.15.2 (time, difficulty, evolution conditions), so Seaglass's files stay byte-identical.
- **Why:** the 1.9.3 finders anchor on Hoenn names (ROXANNE, Route 101) that Heart & Soul lacks; hack names must stay out of `pipeline/`. A source build is not byte-identical to the shipped ROM, so there is no symbols file.
- **Cost if wrong / revisit when:** a hack that strips the RHH header needs the version set by hand; revisit if one shows up.
- **Refs:** D-520, .superpowers/sdd/expansion-1-15/inventory.md (git-ignored)

### D-522 · 2026-12-07 · Expansion 1.15.2 engine data: generator, base files, Heart & Soul patch
- **By:** claude (executing the plan's Task 1)
- **Scope:** milestone M6, general / rom:pokemon-hns-79ee6df0
- **Decision:** `scripts/gen_engine_data.py <src> [--game G] [--base <src> --out <dir>]` writes `layout_expansion_1_15_2.json` and 8 `expansion_1_15_2_*.json` files (the 1.9.3 shapes, plus `evolution_conditions` and `hold_effects`) from upstream `expansion/1.15.2`. It also writes `roms/pokemon-hns-79ee6df0/engine_patch.json` from H&S `Release-v2.0.6` with `--base` upstream.
  - **How values are read.** Offsets come from compiling the tree's headers with the Makefile's release flags (`-DMODERN=1 -DTESTING=0 -D<GAME_VERSION> -DRELEASE`). A whole field is read with `__builtin_offsetof`. A bitfield is read by setting it to -1 and reading .rodata, and is written as `[byte, bit, width]`. Enum and `#define` values come from `const long long`. Member and enum names come from the preprocessed headers. Build-generated headers (map groups, region map sections, libc) are empty stubs; none is read in an `#if`.
  - **Layout file.** It gains a `mechanics` part (badge-01 flag, badge count, time-of-day encounters and fallback, `I_COMBINE_BAG_POCKETS` when the tree has it). It also gains `move.flags` (every 1-bit MoveInfo field), `move.targets`, `item.pockets`, `tm_moves`, `evolution_param`, `wild_header.times/time_stride/time_names`, `trainer.difficulty_rows/count`, `save_block1` with `bag_pockets`, `battle_pokemon` and `volatiles`.
  - **Patch shape.** `{"source", "data": {<name>: changed keys}, "structs": ..., "mechanics": ...}`, key by key. The generator refuses a hack that drops a key, because a merge can only add or replace.
  - **Script commands.** Every `.if/.else` path of a macro is sized. A map variant is named `<macro>_map`, as in 1.9.3. trainerbattle is now fixed size (41 bytes), with its text and script pointers typed `ptr`. A table slot that no macro emits (0x79 `ScrCmd_nop1`) is left out, as 1.9.3 left it out.
- **Why:** the plan (D-520) asks for no hand-copied offsets. The upstream output reproduces the inventory's measured values. The 225 script commands that 1.15.2 shares with 1.9.3 come out identical to the 1.9.3 file. The patch holds what the inventory predicted: cmds 0xE7-0xF6, STRINGID 696/697, B_TXT 72, species 268 with its pointers at 152/156/164, 6 pockets, badge flag 0x880 with 16 badges, the SaveBlock1 `saveVersion` shift, time-of-day encounters on with Day fallback, TRAINERS_COUNT 653, MAX_LEVEL_UP_MOVES 40 and the move flag `randomizerInvalid`. The merged files decode the H&S ROM correctly for Bulbasaur, Pound, Karate Chop (crit 1), Master Ball, Leftovers (hold 41), TM01 to Focus Punch through gTMHMItemMoveIds row 1, and Falkner (`pipeline/rom/data/expansion_1_15_2_facts.md`).
- **Alternatives:** hand-copying the inventory's probe dumps was rejected, because it is not reproducible. Keeping 1.9.3's hand-sized trainerbattle "special" was rejected, because 1.15.2's macro is fixed size. Bit masks in the layout were rejected; `[byte, bit, width]` reads the same for any bitfield.
- **Cost if wrong / revisit when:** if a hack sets a config switch that changes a struct and is read only in a `.c` file, the probe would not see it; that would show as a failed ROM value check. Revisit if the next expansion hack needs a header outside `HEADERS`.
- **Refs:** scripts/gen_engine_data.py, pipeline/rom/data/{layout_expansion_1_15_2.json, expansion_1_15_2_*.json, expansion_1_15_2_facts.md}, roms/pokemon-hns-79ee6df0/engine_patch.json, tests/test_gen_engine_data.py

### D-523 · 2026-12-07 · Engine version from the ROM's RHH header; engine data and layout by version, plus the ROM's patch
- **By:** claude (plan task 2, D-520)
- **Scope:** general; rom:seaglass-3.0-b9f4d332; rom:pokemon-hns-79ee6df0
- **Decision:**
  - `identify` reads the RHH header (`src/rom_header_rhh.c`: magic "RHHEXP", then major, minor, patch bytes). It is linked right after the GF header and found by its magic in the first 0x1000 bytes; both ROMs have it at 0x204. It gives `"pokeemerald-expansion X.Y.Z"`; vanilla has none. `nuz identify` prints it.
  - `nuz tables` (expansion layout) records it in `mechanics.engine` when nothing is recorded. A different recorded value is kept and reported on stderr, never overwritten. Vanilla keeps "pokeemerald".
  - `engine_data(name, x)` keeps its old behaviour for a layout string or None (ENGINE, 1.9.3). Given a profile, it picks the files of the profile's `mechanics.engine` (unrecorded: ENGINE). `load_engine_data(name, profile)` merges `roms/<rom_id>/engine_patch.json` `data[name]` into it: a dict merges key by key, recursively; any other value, a list too, replaces.
  - `load_layout(profile)` picks `layout_expansion_<version>.json` and merges the patch's `structs` and `mechanics`. `LayoutSpec` gains `mechanics` (default {}), so `LayoutSpec(name, structs)` still works.
  - An expansion version with no files is refused with "no engine data for pokeemerald-expansion X.Y.Z" (`EngineError`, `LayoutError`, `engine_mismatch`), never the nearest version. `engine_mismatch` accepts any version with files.
- **Why:** the plan (D-520) reads the engine from the ROM, and H&S needs the 1.15.2 files plus its patch. Per-ROM files are found by the rom id, as `flag_signature.json` is.
- **Finding:** Seaglass's header reads **1.9.2**, flags 0 (untagged: a dev build after 1.9.1), not 1.9.3. Its profile records 1.9.3 from the anchors (D-015, D-055), so `nuz tables` keeps 1.9.3 and reports the difference. H&S reads 1.15.2, also untagged (its `expansion.h` says "Last version: 1.15.1").
- **Alternatives:** resolving by the header at load time was rejected, because Seaglass would switch to a version without files. Changing the return type of `engine_data` was rejected, because current callers read its Path (they move in later tasks).
- **Cost if wrong / revisit when:** an untagged header names the next release, not the code it holds. If a hack sits between releases whose data differ, the version alone picks the wrong files; the ROM value checks would show it. Revisit if `nuz tables` should refuse instead of warn on a mismatch.
- **Refs:** pipeline/rom/{engine.py, layout.py, identify.py, doctor.py}, pipeline/cli.py, tests/test_engine_version.py, tests/test_doctor.py

### D-524 · 2026-12-08 · LAYOUT_FILES stays a registry of files; engine_of for the auto-onboarding driver
- **By:** claude (controller ruling on the Task 2 review)
- **Scope:** general; rom:pokemon-hns-79ee6df0
- **Decision:**
  - `LAYOUT_FILES` again names one concrete file per family, as before D-523 (`layout_expansion_1_9_3.json`, `layout_pokeemerald.json`). The onboarding driver's `pick_layout` opens each of them.
  - `EXPANSION_LAYOUTS` (in `pipeline/rom/engine.py`, re-exported by `layout.py`) maps "1.9.3" and "1.15.2" to their layout files. `load_layout` picks from it by the profile's engine and keeps the named refusal.
  - `layout.engine_of(rom_bytes)` gives ("expansion", "pokeemerald-expansion X.Y.Z") when the RHH header names a version in `EXPANSION_LAYOUTS`. Otherwise it gives None, so Seaglass's 1.9.2 header returns None.
  - The version logic lives in engine.py only: `engine_version`, `profile_engine` and `EXPANSION_LAYOUTS`.
  - A missing data file raises `EngineError("no <name> data for <engine>")`.
  - `engine_patch.json` now carries `"engine"`, the base version written by the generator. A patch whose engine differs from the profile's is refused, naming both.
  - `rhh_engine` returns None on a slice cut off before the version bytes.
- **Why:** it is an interface shared across branches (the auto-onboarding driver). The review asked that a patch never apply to another base, and that a missing file read as an engine error rather than an OS error.
- **Supersedes:** D-523's `LAYOUT_FILES` template and the rule that the patch applies whatever the base.
- **Cost if wrong / revisit when:** a new expansion version needs its line in `EXPANSION_LAYOUTS` as well as its files.
- **Refs:** pipeline/rom/{engine.py, layout.py, identify.py}, scripts/gen_engine_data.py, roms/pokemon-hns-79ee6df0/engine_patch.json, tests/test_engine_version.py

### D-525 · 2026-12-08 · RomTables on 1.15.2: offsets from the LayoutSpec, finders that work on Heart & Soul
- **By:** claude (plan Task 3)
- **Scope:** milestone M6; rom:pokemon-hns-79ee6df0
- **Decision:**
  - `tables.from_layout(profile)` is true for an expansion profile whose engine is a version in `EXPANSION_LAYOUTS` other than `ENGINE` (today 1.15.2). RomTables then reads species, moves, abilities, items and evolutions with offsets from `load_layout(profile)`, and EFFECT_* names, EVO_NONE and IF_* condition names from `load_engine_data(name, profile)`. 1.9.3, an unrecorded engine and a version without files keep today's constants, so Seaglass reads exactly as before.
  - Move flags are read with the layout's bit table and given the pipeline's names (`LAYOUT_MOVE_FLAGS`). `Move.target` keeps the raw 1.15.2 enum value; the new `Move.target_name` carries its name from the layout's `move.targets`. seats.py is untouched (Task 9). Additional effects are read in the 1.15.2 form: u8 move effect, self bit in byte 1, chance in byte 3.
  - Items: found by name pointer (`find_pointer_table` POKé BALL, GREAT BALL, ULTRA BALL at the layout's `name_ptr` +0x14), stride equal to the layout size, id 0 "????????". The table address is the struct start (not the name, as on Seaglass). The pocket is read as stored (byte 0x1E bits 3-7), so H&S's 6-pocket numbers come through.
  - TM moves: a new `tm_moves` table (gTMHMItemMoveIds): found as the {0, 0} failsafe followed by TM01's item id with a valid move and TM02's item id. It runs while the item is in the TM/HM pocket (from the layout) and the move is valid. `extract.items.tm_moves` reads it.
  - Species fields: the layout's levelUpLearnset and evolutions offsets are checked on structure, not on Torchic's Ember level. Every named species needs a learnset pointer ending with 0xFFFF within the layout's max and null or valid layout-sized evolutions ended by end_method. Bulbasaur must evolve by EVO_LEVEL (from the data file) at 16 into species 2. A failed check is recorded as a FAILED evidence line, and then no `fields` are recorded.
  - Evolutions return `conditions` [{condition: IF_* name, args}] from the EvolutionParam list. The read cap is 128 entries, because Milcery has 72 (Alcremie forms).
  - `nuz tables` records the engine before it searches. A `from_layout` profile is then searched with its layout, and each stride must equal the layout's struct size.
- **Why:** on the H&S ROM the 1.9.3 readers decode wrong (flags, targets, item names, pockets, TM moves, 12-byte evolutions). `_find_species_fields` fails because Ember is learned at 5. Every value was checked against inventory section A: tables at 0x087E6544/268/1524 (1427 named), 0x087B5C68/68/867, 0x08D35734/28/311, items 0x0878EFC0/44/901, type chart 0x08475D1C (0 cells differ from Gen 9), tm_moves 0x0878EE2C (100 machines, TM01 = Focus Punch); Bulbasaur, Pound, Karate Chop, Leftovers 41/10, Master Ball battleUsage 8, pockets 2/1/4/5.
- **Alternatives:** a `MOVE_TARGET_KINDS` kind for 1.15.2 (the brief's wording). This was deferred to Task 9 by ruling, so seats.py and preview_doubles.py are unchanged.
- **Cost if wrong / revisit when:** `is_tm`, `pocket_off`, `find_item_fields` and pocket names in `extract/items.py` still assume Seaglass's name-anchored items (Task 4). `Move.secondary` effect ids and evolution method ids are in the 1.15.2 id space, and the battle code that maps them comes in later tasks.
- **Refs:** pipeline/rom/tables.py, pipeline/rom/extract/items.py (`tm_moves`), pipeline/cli.py (`cmd_tables`), tests/test_tables_1_15.py

### D-526 · 2026-12-08 · `nuz extract` part 1 on 1.15.2: species, items, learnsets and evolutions in Seaglass's keys
- **By:** claude (plan Task 4)
- **Scope:** milestone M6; rom:pokemon-hns-79ee6df0
- **Decision:**
  - `run_extract` lets a `from_layout` profile (1.15.2 on) run every step past a missing required table, as vanilla does (D-378): the table is reported `NOT FOUND` and the exit status is 1. On H&S the tables not found yet are region_map_names, trainers, trainer_class_names and std_scripts (Tasks 5 and 6).
  - species.json: growth rate and exp yield (u16, hns include/pokemon.h:406) at the layout's offsets. Evolution method names come from the profile's engine data (`evo_methods.method_names`). Each evolution carries `conditions` [{condition: IF_*, args}] only on 1.15.2. Unnamed ids are skipped and forms kept, as on Seaglass.
  - items.json: on 1.15.2 the item fields come from `RomTables.item` (layout offsets), not from `find_item_fields`, and fling power is read too. Hold-effect names come from the engine data (`hold_effects.hold_effect_names`). `is_tm` and the Exp. Share check use the pocket as RomTables reads it.
  - Pocket names: `RomTables.pocket_names` = `tables.layout_pocket_names(layout item.pockets)` on 1.15.2. The five shared POCKET_* enums keep Seaglass's names, and any other pocket gets its enum name in title case (H&S: 0 Items, 1 Medicine, 2 Poké Balls, 3 TM/HM, 4 Berries, 5 Key Items). There is no hack list in pipeline/. `tables_json` uses it too.
  - learnsets.json: the teachable-list finder is unchanged. On 1.15.2 a check confirms that the offset it finds is the layout's (0x9c on H&S).
  - The Poké Ball item check on 1.15.2 is "priced, in the balls pocket, Master Ball free" instead of "price 200": H&S prices it 100 (hns src/data/items.h).
- **Why:** H&S stopped at the missing tables, and the 1.9.3 item finder could not read its 44-byte ItemInfo. Values checked on the ROM: Bulbasaur 45/49/49/45/65/65, EVO_LEVEL 16 into Ivysaur; Cyndaquil, Totodile and Chikorita present; 1427 species; Pound 40/100/35 EFFECT_HIT TARGET_SELECTED; Tm01 (582) Focus Punch; Leftovers LEFTOVERS 41/10; Potion in Medicine with heal_hp 20; Wurmple's conditions IF_PID_UPPER_MODULO_10_GT/LT.
- **Alternatives:** the ROM's own pocket strings (bag menu) were rejected because they would give names other than Seaglass's for the same pockets.
- **Cost if wrong / revisit when:** battle_facts still fails on H&S: its move-target anchors are 1.9.3 bits (Task 9). `battle/use_item.py` still names pockets with `POCKET_NAMES` (play side, Task 10). A re-extract of Seaglass and vanilla gives the same extracted/ files.
- **Refs:** pipeline/rom/extract/{__init__,species,items,learnsets}.py, pipeline/rom/{tables,evo_methods,hold_effects}.py, tests/test_extract_1_15_basic.py, roms/pokemon-hns-79ee6df0/profile.json

### D-527 · 2026-12-08 · `nuz extract` part 2 on 1.15.2: trainers by difficulty row, encounters by time of day, anchors.json
- **By:** claude (plan Task 5)
- **Scope:** milestone M6; rom:pokemon-hns-79ee6df0
- **Decision:**
  - Per-ROM anchors live in `roms/<id>/anchors.json` (`profile.load_anchors`, {} when absent). Without the file every finder and check keeps its default (ROXANNE/BRAWLY, Littleroot/Oldale, Route 101 with Zigzagoon and Wurmple), so Seaglass and vanilla read as before. H&S: `region_map_names` {names NEW BARK TOWN, CHERRYGROVE CITY, index 63}, `trainer` {FALKNER, id 402, class LEADER}, `wild` {map ROUTE 29, land PIDGEY, SENTRET}.
  - Trainers on 1.15.2 (`find_trainers_layout`): the anchor name gives the Normal row = entry - id x 52. All rows of gTrainers[DIFFICULTY_COUNT][TRAINERS_COUNT] (layout + patch: 3 x 653) must pass the shape check (party size 0..6, party pointer 0 or in ROM), and id 0 is empty. `rom_tables.trainers.addr` is the Normal row, so ids index it as before. Decoding uses the layout: 36-byte party mons (the first 32 read as on 1.9.3, `tags` not read), u64 aiFlags, gender and battleType from their bitfields (battleType 1 = doubles).
  - Difficulty: trainers.json is the Normal row (DIFFICULTY_NORMAL = 1, hns include/constants/difficulty.h:7). A `difficulty` key {easy|hard: {party}} is added only to a trainer whose Easy or Hard row has a party pointer. The rule from hns: `GetTrainerDifficultyLevel` (src/difficulty.c:42-53) returns Normal when the current level is Normal or when `gTrainers[difficulty][id].party == NULL`, so an empty row falls back to Normal. `GetCurrentDifficultyLevel` (src/difficulty.c:7-13) is always Normal on H&S, because `B_VAR_DIFFICULTY` is 0 (include/config/battle.h:284). On the ROM rows 0 and 2 have no party pointer at all, so no H&S trainer gets the key.
  - Trainer classes on 1.15.2 (`find_trainer_class_names_layout`): `TrainerClass` {name[13], money, ball} is now in the generated layout (scripts/gen_engine_data.py; 16 bytes, TRAINER_CLASS_COUNT 116 upstream, 172 in the H&S patch). Anchor: the anchor trainer's class id (FALKNER: 142) names the anchor class; all 172 names must be clean.
  - Region-map names: an anchors.json pair, and of several tables holding the pair the longest. H&S has two such tables, 49 and 124 named entries. With `index` the table starts that many entries before the first name: under IS_HNS the mapsec ids start at 1 (hns src/data/region_map/region_map_sections.constants.json.txt), entry 0 has a NULL name, and New Bark Town is MAPSEC 63. `list_maps` gives a NULL name the empty string.
  - Encounters on 1.15.2 (`find_wild_headers_layout`): 84-byte headers with 4 time sets of land, water, rock_smash, fishing, hidden (layout order), anchored on the wild map's land pointer in any set. `rom_tables.wild_headers.times` = morning, day, evening, night (enum TimeOfDay). Each method is {rates: {time: rate}, slots: [... "time"]}; there is no "rate" key on 1.15.2, and nothing reads it. A null time set is not copied: the game falls back to Day (hns src/wild_encounter.c:417-451 `GetTimeOfDayForEncounters`; include/config/overworld.h:97-98 OW_TIME_OF_DAY_DISABLE_FALLBACK FALSE, OW_TIME_OF_DAY_FALLBACK TIME_DAY; the profile's mechanics.time_of_day_fallback 1). `GenConfigTimeOfDay` is the identity on H&S (OW_TIMES_OF_DAY GEN_LATEST, src/rtc.c:463). Slot rates and rod groups in hns src/data/wild_encounters.json equal the 1.9.3 constants, so they are unchanged.
  - Trades: the H&S InGameTrade table at 0x0912FA18 matches the layout (60 bytes, species +0x0E, otId +0x18, requestedSpecies +0x38) on all 25 entries (DOTS/Seedot/38726/Ralts first). Entries 12-15 (RUSTY the Steelix, three TORY Tauros) request SPECIES_NONE, so on 1.15.2 the entry walk accepts requested species 0. The finder itself still needs gSaveBlock1Ptr (later task).
- **Why:** the 1.9.3 finders returned None on H&S (Johto roster, 52-byte trainers, 3-row table, 84-byte headers, a mapsec table starting at 1). Checked on the ROM: Falkner (402) Leader, Pidgey Lv 8 and Noctowl Lv 11 with Sitrus Berry; Route 29 day land Pidgey 50, Sentret 25, Hoppip 16, Rattata 5, Hoothoot 4, Lv 2-3; day and night land sum to 100; no trainer uses poolSize or overrideTrainer.
- **Alternatives:** the first table holding the name pair (it is the 49-entry one on H&S); copying the Day set into empty times (it would hide which sets the ROM has); one `rate` number per method (rates differ by time).
- **Cost if wrong / revisit when:** on 1.15.2 a method's slots hold every time, so `lookups` family chances add up across times (up to 400). Which time applies now is Task 10's. The trade finder on H&S waits for gSaveBlock1Ptr.
- **Refs:** pipeline/rom/extract/{__init__,trainers,encounters,maps,trades}.py, pipeline/rom/profile.py, scripts/gen_engine_data.py, pipeline/rom/data/layout_expansion_1_15_2.json, roms/pokemon-hns-79ee6df0/{anchors.json,engine_patch.json,profile.json}, tests/test_extract_1_15_world.py

### D-528 · 2026-12-08 · `nuz extract` part 3 on 1.15.2: script commands, battle text, prompts, starters, badges; N/A for live-discovery checks
- **By:** claude (plan Task 6; rulings from the dispatch)
- **Scope:** milestone M6; rom:pokemon-hns-79ee6df0
- **Decision:**
  - Script commands: `cmds_for(profile)` reads `load_engine_data("script_cmds", profile)` (base + engine_patch); before, H&S got the 1.9.3 table. 1.15.2 `trainerbattle` (0x5C) is a fixed 41 bytes, 14 args (hns asm/macros/event.inc); `tb_trainers` gives trainer A and B (when nonzero), `script_ptrs` eventA/eventB. Every trainerbattle reader (scan, triggers, story, world graph) uses `tb_trainers`.
  - `+ROM_SIZE` tag: `.4byte \func + ROM_SIZE` (callnative/gotonative, hns event.inc:273,283) is a new arg kind `tptr`, untagged on decode (`untag`). Only 1.15.2's command data has it, so 1.9.3 pointers are read as before. No reader reads gSpecials or the command table, so nothing else is untagged.
  - createmon inline data counts bit 24 (dmaxLevel) on 1.15.2. Ext ctrl codes FC 19-1C take 0/1/1/3 args (hns src/string_util.c:709).
  - Std scripts on 1.15.2: 13 entries, Std_MsgboxSign has setflag/clearflag around the 1.9.3 body (`STD_1_15`).
  - Battle strings on 1.15.2: gBattleStringsTable is indexed by the id directly (hns src/battle_message.c:2858). `find_battle_strings_direct` takes the only table read as `ldr rT,=table; lsl #2; ldr [rY,rT]` with exactly STRINGID_COUNT (max profile id + 1) string-or-NULL slots: 0x08477838, 698. The 1.9.3 `sub #1` shape picks a 675-slot sound-effect name table at 0x084EE334; it is never taken on 1.15.2 (test pins it).
  - String ids gone in 1.15.2 map by name to a cited successor, else null (as D-376): ATTACKERFAINTED and TARGETFAINTED -> BATTLERFAINTED (exp193 battle_scripts_1.s:5427,5441; hns :4012), PLAYERWHITEOUT2 -> PLAYERWHITEOUT2_WILD (hns :4207), PLAYERPAIDPRIZEMONEY -> PLAYERWHITEOUT2_TRAINER (hns :4213), PLAYERLOSTTOENEMYTRAINER -> null. Never a neighbour id.
  - Battle prompts read with the profile's engine data: yesnobox 0x66, learn 0x59, stop 0x5A, nick 0xD5, endselection 0x43.
  - battle_facts on 1.15.2 checks anchor moves' `target_name` against the TARGET_* enum (Haze TARGET_FIELD, Helping Hand TARGET_ALLY) and writes kind `enum`. seats.py/preview_doubles do not accept that kind yet (Task 9).
  - Starters: the brief's cite (LittlerootTown_ProfessorBirchsLab) is a stripped postgame map (group 32 has NULL headers). The real choice is NewBarkTown_Lab (map 1.0): VAR_STARTER_MON, then givemon VAR_TEMP_2, 5. The existing sStarterMon path finds it once the window rule allows newer GCC's rodata order: the only run of three u16 species within 0x40 of the ball/label coordinate tables that a literal word references (0x08D695CC: 152, 155, 158). Three gift_mon events, Lv 5, starter.
  - Flag bases and badge flags: profile, then the layout's mechanics (TRAINER_FLAGS_START, FLAG_SYS_POKEMON_GET, BADGE01..num_badges; patch: system flags 0x890, 16 badges 0x880-0x88F), then the reference.
  - `output.not_applicable(name, owner, why)` writes an `N/A` line. sb1.vars and trades are N/A on 1.15.2 until live discovery writes gSaveBlock1Ptr (D-368 pattern); the line names the `nuz discover` steps.
  - Gates: a key whose map group is absent from the map table is evidence, not a refusal; an unread load inside a picked config's span belongs to that puzzle.
- **Why:** H&S extract stopped at std_scripts and read battle strings from the wrong table. Every value above is checked on the ROM (tests/test_extract_1_15_scan.py, red at HEAD, green now). Seaglass and vanilla re-extract to the same extracted/.
- **Alternatives:** a hack-named starter map in pipeline/ (rejected: no hack names); taking the string next to a removed id (rejected, D-376).
- **Cost if wrong / revisit when:** five H&S checks stay FAIL, each a model gap, not hack code here:
  1. badge 0x887 is set in Dragon's Den (24.32) after a non-battle script (hns DragonsDen_Shrine_hns/scripts.inc:263), not in Clair's battle: the badge-from-battle rule needs a gym-order source.
  2. field-move rule is per move: Cut/Rock Smash checkpartymove, Strength checkitem+checkpartymove (hns field_move_scripts_hns.inc): play side, Task 10.
  3. caps: H&S caps are tables by badge count (src/caps.c:19-41, B_LEVEL_CAP_TYPE NONE), not the flag map the finder anchors on: needs a new cap model.
  4. HM gates without an HM item: Dive (H&S HM08 is Whirlpool) and Mach Bike (one "Bike" item).
  5. fly: sMapHealLocations is mapsec-indexed with entries pointing at stripped maps; the content finder finds no run.
- **Refs:** pipeline/rom/extract/{__init__,script,scan,story,triggers,battle_text,battle_script,battle_facts,output,vars,trades,gates}.py, pipeline/rom/charmap.py, pipeline/world/graph.py, scripts/gen_engine_data.py, pipeline/rom/data/{expansion_1_15_2_script_cmds,layout_expansion_1_15_2}.json, roms/pokemon-hns-79ee6df0/{engine_patch,profile}.json, tests/test_extract_1_15_scan.py, tests/test_gen_engine_data.py

### D-529 · 2026-12-08 · Per-ROM story facts in anchors.json `story`; the league is read by a rule first
- **By:** claude (controller ruling, Task 6 review)
- **Scope:** general; rom:pokemon-hns-79ee6df0
- **Decision:**
  - Hand facts about a ROM's story go in `roms/<rom-id>/anchors.json` under `"story"`. pipeline/ reads a key only when it is present, so ROMs without it read as before. Keys: `badge_boss` {badge: trainer id} for a badge no battle sets, `league_after_badge` N when the league is not after the last badge, and `league_map` only when no rule picks the Hall of Fame.
  - Generic rule first: of several maps that call `special GameClear`, the Hall of Fame is the one a battle script warps to (the Champion's). With several such maps and no `league_map` fact, no league is picked and "league from scripts" FAILs. It never passes on a guess.
  - Elite Four: a trainer in the Champion's map group whose battle script sets a flag the Hall of Fame clears, or a non-temp var it sets (a league progress var). Each room gets one segment, its first fight (the lowest highest level); rematches share the room.
  - H&S: `{"badge_boss": {"8": 422}, "league_after_badge": 8}`. Badge 8 is set after the Dragon's Den shrine quiz (hns data/maps/DragonsDen_Shrine_hns/scripts.inc:263), and Clair 422 is its boss. The rule picks Hall of Fame 21.6 out of GameClear maps 21.6, 24.79 and 24.80 (Mt. Silver). The Elite Four are Will 433, Koga 439, Bruno 435 and Karen 437, whose rooms set VAR_LEAGUE_STATE. Segments: badges 1-8, the Elite Four, Lance 441, then badges 9-16.
- **Why:** both GameClear maps were taken, so Blue and Red were read as the Elite Four, and badge 8 had no segment.
- **Alternatives:** hack-named rules in pipeline/ (rejected).
- **Cost if wrong / revisit when:**
  - Caps after the league are not monotone (badges 9-16 at 60-69 after Lance 56). How caps work then is Task 10's; level_cap is unchanged.
  - Red (Mt. Silver) is not read as a boss: no rule marks him.
  - Gyms 5-7 fight three trainers each (418/420/421 and so on), so their gym order still needs confirmation.
- **Refs:** pipeline/rom/extract/{story,scan}.py, roms/pokemon-hns-79ee6df0/anchors.json, tests/test_extract_1_15_scan.py

### D-530 · 2026-12-08 · PR 1 close: final review fixes; play tools gated by PLAY_ENGINES until PR 2
- **By:** claude (controller rulings, final whole-branch review)
- **Scope:** milestone M6; rom:pokemon-hns-79ee6df0
- **Decision:**
  - `engine_mismatch` still accepts 1.15.2 (extraction and `nuz tables` need it). New `PLAY_ENGINES` in pipeline/rom/engine.py = {"pokeemerald-expansion 1.9.3", "pokeemerald"}: the engines whose play constants (ENGINE_FACTS modules) are ported. The doctor's `mechanics:engine` row (the play tools) uses `play_mismatch`: on another engine it says "play constants not yet ported to <engine>". PR 2 adds 1.15.2.
  - Dive's gate is closed by design only when items.json has TM data (some item has `tm_move_name`) and none teaches Dive. Unread items leave Dive missing, so the HM-gate check FAILs.
  - The HM-gate check text shows the closed-gate reasons after the missing list too (precedence fix). Seaglass and vanilla text is unchanged.
  - Region-map `index` anchor (anchors.json): entries 0..index-1 must lie on the 28x15 region map (exp1152 src/region_map.c:42-43) with a NULL or valid name, and a map header must have mapsec `index`; else the table is refused with the reason.
  - Cleanups: one bitfield reader (`tables._bf`); public `has_engine_files` replaces three copies and the private `_PREFIX` imports; trainer mons read the layout's `party_mon` offsets; `find_wild_headers_layout` returns a reason instead of asserting; `load_layout` wraps an `engine_patch` EngineError as LayoutError; base 1.15.2 facts cite exp1152, not the hns tree.
- **Why:** final review of PR 1. A green doctor on H&S would send the player into 1.9.3 play constants. Dive closed on unread data passed a check on nothing.
- **Cost if wrong / revisit when:** PR 2 must add 1.15.2 to PLAY_ENGINES once the play constants are ported. The 28x15 bound is the expansion's; a hack with a bigger region map would be refused (the reason names it).
- **Refs:** pipeline/rom/{engine,doctor,layout,tables,charmap}.py, pipeline/rom/extract/{reach,maps,trainers,encounters,items,battle_script,battle_text,battle_facts,species}.py, tests/test_{doctor,extract_1_15_scan,extract_maps,item_effects}.py, docs/handover.md

### D-531 · 2026-12-08 · Branch decision ids shift by 120 after main took D-380..D-401
- **By:** claude (controller ruling while merging main into PR 1)
- **Scope:** general
- **Decision:** Main merged the comic decisions as D-380..D-401. The auto-onboarding branch (D-380..D-399) and this branch (D-400..D-410) clashed with them. Every id from those two branches moves up by 120: auto-onboarding D-380..D-399 becomes D-500..D-519, and this branch's D-400..D-410 becomes D-520..D-530. References in code, tests, docs and the H&S extraction report moved with them. Main's comic work keeps counting up from D-402. This slice's PR 2 uses D-532 and up.
- **Why:** one rule, the same for both branches, keeps their merges with each other clean and leaves room on main. Commit messages written before the shift still say the old ids.
- **Cost if wrong / revisit when:** the auto-onboarding branch must apply the same +120 shift before it merges, or its D-383..D-399 clash with main again. If main's content work passes D-499, ids clash again.
- **Refs:** merge of origin/main into claude/expansion-1-15-c0bcb1.

### D-532 · 2026-12-08 · Battle RAM on expansion 1.15.2: Volatiles, weather and side bits by engine
- **By:** claude (M6 expansion 1.15.2 Task 8, with the controller's rulings)
- **Scope:** milestone M6; rom:pokemon-hns-79ee6df0
- **Decision:**
  - BattlePokemon is 136 bytes on 1.15.2; status2 is replaced by `struct Volatiles` (44 bytes) at 0x54, otId at 0x80 (compiled offsets already in layout_expansion_1_15_2.json). The discovered `status2` offset holds the Volatiles start; `decode_battle_mon` reads the whole block when the tables are from-layout and decodes it by the layout's `volatiles` bitfields through `state.VOLATILES_FIELDS` (our names to Volatiles members). recharge and charge are timers there and read as on when > 0 (hns src/battle_util.c:396, 6635).
  - The 1.9.3 gStatuses3 facts (every STATUS3 prior: leech seed, minimize, charge, ingrain, imprison, gastro acid, embargo, smack down, telekinesis, miracle eye, magnet rise, heal block, aqua ring, laser focus) are Volatiles members on 1.15.2, so they come from the same read. `resolve_pairs` reports gStatuses3 as "not on this engine". Every STATUS3 prior has a member; nothing is left unread.
  - Side statuses: SIDE_STATUS bit 4 is TAILWIND on 1.15.2 and Spikes left the side statuses (enum Hazards). `condition_discovery.ENGINE_PRIORS` holds the per-engine groups: a Spikes pair no longer yields gSideStatuses there.
  - Weather bits were renumbered (rain 0, primal rain 1, downpour 2, sun 3, primal sun 4, sand 5, hail 6, snow 7, fog 8 unnamed, strong winds 9). `mechanics.ENGINE_WEATHER_BITS` / `weather_bits(profile)` pick them by the profile's engine for the RAM read and weather discovery; the profile's own `weather_bits` still wins on the read.
  - Discovery takes its BattlePokemon window from the engine layout's `battle_pokemon.size` when it has one (136; otId at 0x80 was outside the 0x80 window). The status1 + 4 inference is unchanged: Volatiles start at status1 + 4.
  - Carry item: `mechanics._ID` stays the 1.9.3 module load for no profile, 1.9.3 and vanilla. For a from-layout engine `rules_for(profile)` adds `effect_names` from the profile's engine data, and `secondary_summary` names secondaries with it. FLINCH, CONFUSION and the status ids are the same numbers on 1.15.2 (test), so they stay module-level.
  - Fix round 1: Sky Drop on 1.15.2 is the battler's own `volatiles.semiInvulnerable == STATE_SKY_DROP` (5; hns include/constants/battle.h:315-322, set on the target at src/battle_move_resolution.c:1552, checked by CanBattlerEscape src/battle_util.c:5109), decoded as `sky_dropped`. The actor's `_ram_traps` never writes None over a value the BattlePokemon read gave, and on an engine without gStatuses3 (ENGINE_PRIORS, `condition_discovery.gone`) discovery snapshots stop once gBattleWeather is found. gDisableStructs is "not on this engine" on 1.15.2.
- **Why:** 1.15.2 moved status2 and status3 into one struct and renumbered weather and side bits; reading them with 1.9.3 constants gives wrong facts.
- **Alternatives:** a new layout key `volatiles` in discovery (rejected: doctor, conditions and the evidence checks key on `status2`); widening the discovery window for every engine (rejected: Seaglass and vanilla must discover as now).
- **Cost if wrong / revisit when:** all of it is proven on synthetic RAM from the compiled offsets only; the first live H&S battle (auto-onboarding) must confirm discovery places status2 at 0x54 and otId at 0x80, and the weather read. `preview._sec_text` (the move summary) still names ids with the 1.9.3 table: Task 9's. The actor still reads gStatuses3 for ingrain and Sky Drop and keeps snapshotting while gStatuses3 is unfound (actor.py, outside this task).
- **Refs:** pipeline/battle/{state,mechanics,field,condition_discovery}.py, pipeline/rom/discover/battle.py, pipeline/rom/engine.py, tests/test_play_1_15.py; .superpowers/sdd/expansion-1-15/inventory.md section D
- **Note (Task 11, D-535):** the "Fix round 1" bullet holds. The actor (`_ram_traps`) no longer writes None over a value the BattlePokemon read gave, and snapshots stop once gBattleWeather is found; the "Cost if wrong" sentence about the actor describes the state before that fix.

### D-533 · 2026-12-08 · Moves and items in play on expansion 1.15.2: target names, effect ids, hold effects, evolution conditions, gen configs
- **By:** claude (M6 expansion 1.15.2 Task 9, with the controller's rulings)
- **Scope:** milestone M6; rom:pokemon-hns-79ee6df0
- **Decision:**
  - Move targets: on 1.15.2 `.target` is enum MoveTarget. The play side reads a move's target through `mechanics.target_of` (its `target_name` when it has one, else the 1.9.3 bits), and `seats.screen_for` / `reachable` / `hits` / `move_target` / `spread` take the name by 1.15.2's HandleInputChooseMove, CanSelectBattler and GetBattleMoveTarget (exp1152 src/battle_controller_player.c, the same in hns). One difference from 1.9.3 is real: only a user-or-ally move skips the picker with one other battler left, so a single-target move keeps the picker. USER_AND_ALLY opens show_targets on the user and ally; FIELD and ALL_BATTLERS open show_field; OPPONENT (Me First) stops on foes only. `move_targets` kind "enum" joins `MOVE_TARGET_KINDS`. preview_doubles, hits_doubles, discover/doubles and hits.NO_TARGET read the name.
  - `move_target` on 1.15.2: Curse by a non-Ghost is TARGET_USER; an EFFECT_TERRAIN_BOOST move (Expanding Force's 1.15.2 form) is unknown under any terrain or an unread field, because MoveInfo.argument.terrainBoost (hitsBothFoes) is not read.
  - MOVE_EFFECT_WRAP is 13 on 1.15.2 (hns include/constants/battle.h:477). `hits.wrap_id(profile)` gives it per engine and the actor sets it on both hit trackers. The learn-move summary (`preview._sec_text`) names secondaries with `mechanics.effect_names(profile)`.
  - Hold effects and evolution methods: preview's item notes and evolution lines use `hold_effect_names` / `method_names` of the profile's engine on a from-layout ROM. An evolution's IF_* conditions are listed in the learn-move packet (an IF_HOLD_ITEM item and an IF_KNOWS_MOVE move by name) and in `species_info`. A 1.15.2 EVO_LEVEL 0 with conditions (friendship and the like) gets no `level`.
  - The Shedinja edge is read by method name: LEVEL_SHEDINJA (1.9.3, pret) or SPLIT_FROM_EVO (1.15.2), so `shedinja_separate` and `shedinja_species` work on 1.15.2.
  - Generator fix: `scripts/gen_engine_data.py` dropped every enum member ending in COUNT, so IF_BAG_ITEM_COUNT (36, Shedinja's condition) was missing. It now drops a *COUNT member only when it is the last non-alias member. Only expansion_1_15_2_evolution_conditions.json changes.
  - Gen rules from the config: the generator writes `expansion_1_15_2_battle_config.json` (GEN_LATEST and the B_* configs the pipeline already models, as generation numbers), and the H&S patch carries what H&S changes. On a from-layout engine with no recorded `mechanics.gen`, `rules_for` takes gen = GEN_LATEST (9, `assumed` false), sets each `GEN_CONFIGS` rule at its config's gen, and adds `ball_gens` (each Poké Ball's B_*_BALL_MODIFIER) for `catch_options`. On H&S: crit x2, paralysis speed x0.25, confusion 50%, Electric types can be paralysed, Toxic can miss, and Nest, Timer, Dusk, Quick, Lure, Heavy, Sport and Safari Balls at their Gen 3 values. 1.9.3, vanilla and no-profile rules are unchanged.
  - Fix round 1 (review: crit, balls, burn, spread). The crit multiplier, burn and spread are now in the numbers, which supersedes the "not modelled" crit, burn and spread clause below.
    - `critMaxPct` is the calc's crit scaled by `mechanics.crit_ratio` (rules crit_mult over the calc gen's own) and rounded up, in both writes (preview.py and preview_conditions.row_adjust). On H&S that is x2/1.5. The switch-in crit-KO warning and `grind.one_shot` read it.
    - `item_info` takes each ball's `ball_gens` gen, the same as `catch_options` (mcp_server `_lookup_env`).
    - B_BURN_DAMAGE and B_MULTIPLE_TARGETS_DMG join the generator's configs. `burn_divisor` (hns src/battle_end_turn.c:525, :550: 16 at GEN_7+, else 8; frostbite too) drives `end_of_turn`. `spread_mult` (src/battle_util.c:7406-7411: Gen 4+ x0.75; Gen 3 x0.5 for two targets, x1.0 for three or more) drives doubles_preview. A modifier the calc lacks is the full run scaled and rounded up, with the KO judged again.
    - A config at GEN_1 or GEN_2 keeps the default gen's rule and is listed in `rules["not_modelled"]` and in the battle_preview notes, instead of a KeyError.
    - A move target value outside the layout's enum reads as `UNREAD_TARGET`. `move_target` is then unknown and the row is refused.
    - Correction: trainer exp is not under-counted. `exp_gen` reads `profile.mechanics.gen` (None on H&S), so engine.py applies the x1.5 trainer multiplier and `exp_estimate` takes the larger formula. The cap numbers are safe upper bounds, so the exp configs stay "not modelled" without a defect.
  - Fix round 2 (re-review):
    - Scaling alone is not an upper bound. The game rounds every non-whole modifier half down (hns include/fpmath.h:70), at the crit (src/battle_util.c:7474, :7772), STAB (:7422), type, and the other-modifier chain (:7714). So each scaled number now gets an HP slack, taken as a percent of the target's max HP:
      - CRIT_SLACK_HP 9. This is the (2/3)P + (7/3)R bound with STAB ≤ 2, type ≤ 4 and no other-chain modifier: 8.67 HP.
      - SPREAD_SLACK_HP 3. That is 1.5R, added to the upper numbers only.
      - Both carry a `shortcut:` comment in preview_conditions. Life Orb raises the crit bound to 12.4 HP.
    - `burn_divisor` and `spread_mult` now live only in `mechanics.CONFIG_RULES`, which applies only on an engine with battle_config data (1.15.2 on). Vanilla and 1.9.3 keep burn 1/16 and spread x0.75 exactly as before this task. crit_ratio is 1 on both.
    - An unread move target counts as aimed (`_off_target` False), which is the safe side for `misses_hidden`.
  - Known pre-existing gap, scope rom:emerald-us-f3ae0881, a follow-up outside this task: vanilla burn should be 1/8. Vanilla spread should follow pret's rule (src/pokemon.c CalculateBaseDamage): only a both-foes move is halved, only with both foes alive, and a foes-and-ally move is never reduced. The preview still shows burn 1/16 and spread x0.75 there.
  - Fix round 3 (re-review A2): the 9 HP / 3 HP slack holds only when no other-modifier multiplier can apply on the attacker's side. The set comes from the hns source and a test parses it there (src/battle_util.c):
    - GetAttackerAbilitiesModifier :7558-7578: Neuroforce, Sniper, Tinted Lens.
    - GetCollisionCourseElectroDriftModifier :7551: EFFECT_COLLISION_COURSE.
    - GetAttackerItemsModifier :7656-7680: any held item.
    - Glaive Rush on the target, the pre-roll x2 at :7773 (`glaive_rush` is now decoded from Volatiles).
    - An unread item or ability also counts. Such a row keeps its narrow number but also gets `crit_could_be_up_to` (and, for x0.5 spread rows, `could_be_up_to`) at 19 HP / 7 HP. That is the same derivation with the chain at most x2, the Metronome item's top. `_kills` and `grind.one_shot` judge by these bounds. Chained multipliers past x2 (Sniper with Life Orb) are outside even that, as the shortcut comment says. Seaglass and vanilla are untouched, because the scale there is 1.
  - Fix round 4 (re-review round 3): every later whole x2 on a row (hidden_x2 for Dig / Dive / Fly, row_adjust's Minimize and Tar Shot, the `x2_if_you_move_first` copy, its x0.5 spread copy) and ability_rows' type_boost now scale `could_be_up_to` / `crit_could_be_up_to` with the row (`DOUBLED_KEYS`), so `upper_pct` never reads a stale half-size bound; an unmodelled ability's x2 bound is taken on the wide number; and the defender's side joins the wide path: Fluffy (hns src/battle_util.c:7604-7609, x2 against a non-contact Fire move, the only defender-side raiser in GetOtherModifiers: Friend Guard :7640, resist berries :7682 and screens :7527 are <= x1, a test parses this) or an unread defender ability. The residue example is now the Metronome item with Sniper.
- **Why:** with the 1.9.3 constants, 1.15.2 target enums read as wrong bits, WRAP and hold-effect ids name other things, the new evolution form hides its conditions, and H&S's Gen 3 configs differ from the Gen 9 the rules assumed.
- **Alternatives:** translating the enum to the nearest 1.9.3 bits (rejected: the picker rule, USER_AND_ALLY, OPPONENT and FIELD have no bit equivalent); hand-writing the config data (rejected: tests/test_gen_engine_data.py keeps every 1.15.2 file equal to a fresh generator run).
- **Cost if wrong / revisit when:**
  - Not modelled: the damage calc runs @smogon/calc at gen 9, so H&S's crit x2, burn 1/8 (B_BURN_DAMAGE), spread x0.5 / x1 (B_MULTIPLE_TARGETS_DMG GEN_3; the doubles preview pins x0.75) and the other config switches the calc cannot take are not in the numbers.
  - Not modelled: H&S's fork ball bonuses (`#if IS_HNS` in Cmd_handleballthrow: x4 for some types on the Apricorn balls), the exp configs (B_SCALED_EXP, B_TRAINER_EXP_MULTIPLIER, B_UNEVOLVED_EXP_MULTIPLIER at GEN_3, B_AFFECTION_MECHANICS off), B_SLEEP_TURNS (the `sleep_turns` rule is not read anywhere), and the AdditionalEffect flags sheerForceOverride and preAttackEffect.
  - Unproven live: the 1.15.2 target screens (discover/doubles must confirm the picker with one foe left), Expanding Force under Psychic Terrain (always refused there), the WRAP id on a binding move, the condition lines.
  - The generator writes the patch from scratch, so the battle_config patch entry is safe across regeneration.
- **Refs:** pipeline/battle/{seats,preview_doubles,hits,hits_doubles,mechanics,preview,catching,actor}.py, pipeline/nuzlocke/{families,lookups}.py, pipeline/rom/discover/doubles.py, pipeline/rom/extract/battle_facts.py, pipeline/rom/engine.py, scripts/gen_engine_data.py, pipeline/rom/data/expansion_1_15_2_{battle_config,evolution_conditions}.json, roms/pokemon-hns-79ee6df0/engine_patch.json, tests/test_play_1_15.py; hns/exp1152 include/config/battle.h, src/battle_controller_player.c, src/battle_util.c:9545

### D-534 · 2026-12-08 · Field and state constants on expansion 1.15.2: trainerbattle id, bag pockets, badge flags, timed encounters, caps after the league, field-move unlocks, SaveBlock1 priors
- **By:** claude (M6 expansion 1.15.2 Task 10, with the controller's rulings)
- **Scope:** milestone M6; rom:pokemon-hns-79ee6df0
- **Decision:**
  - trainerbattle: the executor reads trainer A's id at +3 when the profile's `trainerbattle` is 1.15.2's fixed 14-arg form (op, flags, localIdA, trainerA; hns asm/macros/event.inc:812), else at +2. Play-time script decoding already goes through `cmds_for` / `untag`, so nothing else strips the +ROM_SIZE tag.
  - Bag: `bag.pocket_order(profile)` is gBagPockets' order in items.json names: on 1.15.2 the layout's enum Pocket with the ROM's patch (H&S, I_COMBINE_BAG_POCKETS TRUE: Items, Medicine, Poké Balls, TM/HM, Berries, Key Items; hns include/constants/item.h:7-17), else ENUM_ORDER. `find_pockets`, `name_pockets`, `read_bag` and the `bag` discovery step use it. use_item names a pocket with `RomTables.pocket_names`. The Exp. Share key-pocket check compares the pocket id with POCKET_KEY_ITEMS of the engine, not names. `pocket_off` returns None (unread) on a from-layout engine unless extract anchored the field; it is never the 1.9.3 prior 45 there.
  - Badge flags: the state reader and the dev badge cheat fall back to `scan.badge_flags` (engine FLAG_BADGE01_GET .. NUM_BADGES with the patch: 0x880-0x88F, 16) on a from-layout engine when the profile has no discovered `badge_flags`. Other engines are unchanged (None without discovery).
  - Timed encounters: the generator writes MORNING/DAY/EVENING/NIGHT_HOUR_BEGIN/END (include/constants/rtc.h by OW_TIMES_OF_DAY) into the layout mechanics; the H&S patch carries its own (GEN_LATEST = GEN_9 branch, customised: morning 6-10, day 10-18, evening 18-19, night 19-6; upstream day ends 19, night 20). `lookups.Extracted.time_of_day` gives the times (enum TimeOfDay), the fallback (OW_TIME_OF_DAY_FALLBACK, Day on H&S) and the hours. `_time_tables` gives each time the table the game uses: its own, else the fallback's, else none (hns src/wild_encounter.c:417-451). `area_info` lists a timed method `by_time` (times sharing one table grouped), each with its own families, chance % (100 per time), levels and odds_new; there is no method-level `families`; `time_now` is None with `unknown: ["time_now"]`, because the clock (gLocalTime / gTimeOfDay, RAM) is not discovered. `species_info` locations give `chance_by_time`. `find_encounter` adds `time_of_day` {now None, note, by_time species}. The areas.json union keeps `times` per species. One area is still one encounter whatever the time (D-520).
  - Caps: `rules.segment_index` places the league after the badge segments before it (`_league_at`) and lets badge segments after it (`_league_end`) go on by the badge count: past the league's badge the segment is the next badge after the league, with no battle evidence and never a league rematch; when the league is beaten at that badge count, the next segment is the first badge after it. Under level_cap.league "champion" the Champion's cap and the lift hold only up to the league's badge count. H&S: badges 0-7 give gyms 1-8 (Clair 422 by anchors.json for badge 8), then Will 433, Koga 439, Bruno 435, Karen 437, Lance 441, then badges 9-16 (caps 66, 63, 60, 62, 66, 64, 67, 69: not monotone, a cap can drop and bench). Vanilla and Seaglass segments (league last) give the same results as before.
  - Field moves on 1.15.2: `find_field_move_unlocks` reads gFieldMoveInfo (include/field_move.h; new layout struct `field_move_info` 12 bytes, isUnlockedFunc +4, moveID +8) from the ROM: the one run of entries holding each base field move once, and each isUnlockedFunc decoded to FlagGet(badge flag) (`_r0_calls` now follows `push`, `lsls r0, r0, #n` and `adds r0, #imm`: GCC builds 0x880 as 0x88 << 4). It gives a move no obstacle script checks its badge. H&S (hns src/field_move.c IS_HNS): Flash 1, Surf 4, Fly 5, Dive 7, Waterfall 8 (was the base reference's 2/5/6/7/8). A new extract check "field-move badges from gFieldMoveInfo" runs on from-layout engines.
  - Field-move rule: when the obstacle scripts make different checks, `field_moves.rules` gives each scripted move its one check (H&S: Cut and Rock Smash party_knows, Strength HM and party_knows); GateView takes `rules[move]`, else the single rule (None = both). The "field-move rule" check passes on that. Surf, Fly, Dive and Waterfall keep the None rule (both the HM and a party member that knows it): their game-code checks are not read.
  - SaveBlock1: `m1.save_block1_priors(profile)` gives the layout's SaveBlock1 offsets (H&S patch: pos 4, location 8 after the u16 saveVersion; hns include/global.h:1198) as discovery's expected values: `step_saveblock1` prefers the pointer that gives pos 4, `step_location` prefers location 8 among the changed offsets (the vanilla prior 4 is a changed byte too on H&S, since pos moves across a warp). Offsets stay discovered (`sb1.*`).
  - Fix round 1 (review): under "champion" the league counts as behind the run once `league_victory` is found and badge segments follow it, so the cap after Lance at 8 badges is badge 9's (66), as in per_boss mode (Seaglass and vanilla, league last, unchanged); an obstacle script that also requires another flag (`checkflag` then `goto_if FALSE`: H&S FLAG_RECEIVED_HM_CUT 0x1F5 / ROCK_SMASH 0x1F7, field_move_scripts_hns.inc:4, :71; a `goto_if_set` bypass is not one) keeps rule None (the HM and a party member that knows it), so H&S Cut, Rock Smash and Strength all need both; find_encounter's time basis reads the rod tables (old_rod, good_rod, super_rod; `by_rod`); `Extracted.time_of_day` raises on a broken profile instead of reading untimed; the reader's engine badge flags are cached per ROM, layout and engine.
  - Bike: no change. H&S's ITEM_BICYCLE (706, "Bike") is ACRO_BIKE with B masked (hns src/data/items.h, src/bike.c:169, :1143); no event gives the Mach Bike (707), so reach leaves `mach` gates closed (no Mach Bike source) and GateView finds no Mach Bike in the bag; `acro` gates are always closed.
- **Why:** with 1.9.3 constants the executor read the wrong byte as the trainer id, the bag had no Medicine pocket, badges read None without discovery, encounter chances summed across times (up to 400%), caps after the league read Elite Four caps for Kanto badges, and Surf/Fly were placed one badge late. Synthetic tests in tests/test_field_state_1_15.py; gFieldMoveInfo checked on the H&S ROM (0x085F6C5C).
- **Alternatives:** reading the host clock for "now" (rejected: the game adds the saved offset); a hack-named Kanto rule in pipeline/ (rejected); taking gFieldMoveInfo over an obstacle script's badge (rejected: the scripts gate the obstacles; a disagreement is noted in the evidence).
- **Cost if wrong / revisit when:** live checks for the auto-onboarding session: the clock symbol (gTimeOfDay / gLocalTime) so `time_now` can be read; the bag's live layout (gBagPockets with 6 entries, the bag screen's tab order and `balls_pocket`); sb1.pos 4 / sb1.location 8 on the first discovery; badge flags 0x880+ read on a save with badges; the trainerbattle id at +3 on a real trainer object; riding the H&S Bike (acro, no tricks) with walk_to. The gyms 5-7 order is not fixed by the game: segments 5-7 are Chuck 418 (31), Jasmine 414 (36), Pryce 410 (33) by badge-flag order, so a count-based cap assumes that order; likewise Kanto's badges 9-16 by flag order. Under "champion", the cap is lifted from the first league battle until badge 9 (the way to the first Kanto gym has no cap).
- **Refs:** pipeline/exec/{executor,field,travel}.py, pipeline/state/{bag,reader}.py, pipeline/nuzlocke/{lookups,rules}.py, pipeline/rom/field_moves.py, pipeline/rom/extract/{items,story,world_graph}.py, pipeline/rom/discover/{bag,m1,runner}.py, pipeline/battle/use_item.py, pipeline/dev.py, scripts/gen_engine_data.py, pipeline/rom/data/layout_expansion_1_15_2.json, roms/pokemon-hns-79ee6df0/{engine_patch.json,profile.json,extracted/}, tests/test_field_state_1_15.py

### D-535 · 2026-12-08 · Engine-facts sweep on expansion 1.15.2 and play tools on for it
- **By:** claude (M6 expansion 1.15.2 Task 11, with the controller's rulings)
- **Scope:** milestone M6; rom:pokemon-hns-79ee6df0
- **Decision:**
  - Play is on: `PLAY_ENGINES` holds "pokeemerald-expansion 1.15.2". `nuz doctor` on H&S lists only live discovery (SaveBlock, flags, bag, battle RAM and the rest), no "play constants not yet ported".
  - Sweep: every ENGINE_FACTS module and the play modules outside it were checked against hns/exp1152. Two more 1.9.3 facts were still used on H&S and are fixed:
    - Text-only volatiles: Taunt, Encore, Disable, Yawn, Perish Song, Salt Cure, Syrup Bomb, Octolock, Throat Chop, Power Trick, Tar Shot and No Retreat are Volatiles members (timers > 0 or flags; hns src/battle_end_turn.c, src/battle_util.c:1704). `state.VOLATILES_FIELDS` decodes them, and `ConditionsTracker.apply_ram` reads every `DISCOVERABLE_VOL` name the decoded dict has: presence only, the text keeps its counts and moves; a RAM-created Perish entry takes perishSongTimer + 1. A key the decode lacks (1.9.3, vanilla) leaves the text entry alone. Every DISCOVERABLE_VOL name has a member, so none stays text-only on 1.15.2.
    - Catch odds: 1.15.2 ComputeCaptureOdds (hns src/battle_script_commands.c:10862-10933) takes the HP term before the ball and adds B_MISSING_BADGE_CATCH_MALUS (sBadgeLevel 25..60 by badge count, x0.8 each), B_LOW_LEVEL_CATCH_BONUS (GEN_9: Lv13 or lower x(36-2L)/10) and B_INCAPACITATED_CATCH_BONUS (GEN_5+: sleep or freeze x2.5). The generator writes the three configs (H&S: all GEN_9, so no patch change); `rules_for` gives `catch_configs` and `catching.catch_odds_115` applies them with the run's badge count (RunLedger.badges). With no ledger the count is unread: the chance is shown with no badges (the lowest) and a note says so. 1.9.3 and vanilla keep the old odds.
  - Discovery: `condition_discovery.wanted` drops a start event whose symbol the engine lacks: a volatile where gStatuses3 is gone, a side status outside the engine's gSideStatuses priors (Spikes on 1.15.2). The actor queues no such pair.
  - `rules_for`'s engine JSON (battle_config, move_effect_ids) is cached per (ROM, layout, engine), like the reader's badge flags.
  - The `ko` text of a row whose bound (crit_could_be_up_to or could_be_up_to from the other-modifier chain or a wide spread) reaches a KO its plain numbers do not now adds the bound's judgement (`preview.bound_ko`), as `_kills` does. Unmodelled-ability bounds keep their own tail.
  - areas.json `times` per species now includes the times that fall back to the fallback time's table (`story._time_tables`, moved from lookups with `time_of_day`).
  - Checked and the same on H&S (a source-parse test pins the battle ones): STATUS1, BATTLE_TYPE (FIRST_BATTLE included), B_POSITION, STATUS_FIELD bits; SPECIAL_GAME_CLEAR 275; VAR_STARTER_MON 0x4023; OBJ_EVENT_ID_FOLLOWER 0xFE; the match call window; struct Window and Menu; GetMaxBattleEntries; InGameTrade; sCompressedStatuses; region map width 28; MOVEMENT_TYPE ids (H&S adds WANDER_AROUND_SLOWER 0x52, which has no range: a wanderer seen from its tile); STRINGID successors (PR 1 SUCCESSOR).
- **Why:** with play on, every engine fact the play tools read must be 1.15.2's or named as unread; text-only volatiles kept queueing pairs for symbols that do not exist, and the 1.9.3 catch formula over-stated the chance on a high-level target before the 8th badge.
- **Alternatives:** filling turn counts from the Volatiles timers (rejected: the game's timer and the tracker's count differ by when the end-of-turn print happens; presence is exact); assuming 8 badges when unread (rejected: it shows a higher chance than the game's).
- **Cost if wrong / revisit when:**
  - Not ported, named: metatile behaviours. H&S maps use behaviour ids 1.9.3 calls unused: upstream FAST_WATER 0x2C and CYCLING_ROAD_WATER 0x2D (surfable), sideways stairs 0x49-0x4E, ROCK_STAIRS 0x4F, SPIN tiles 0x55-0x58, stair warps 0xEB-0xEE, ROCK_CLIMB 0xEF, CYCLING_ROAD_PULL_DOWN 0xC8-0xC9; fork TALL_GRASS_IMPASSABLE_NORTH 0xD7 and CAVE_IMPASSABLE_NORTH 0xD8 (north-blocked), WATER_NORTH_ARROW_WARP 0xF1, BRIDGE_OVER_ICE 0xF2. Encounter tiles come from the ROM's sTileBitAttributes (0xC9, 0xD7, 0xD8 included), but `behaviors.is_water`, the directional blocks, the step warps and the arrow warps are 1.9.3's, so walk_to and the world graph can plan into a north-blocked tile, miss a stair warp or treat fast water as land. Seaglass uses 0x2C-0x2F for its own tiles, so the ids must be per engine. A world task must port them (base ids from the generator, the fork's in the patch) and check them live.
  - Unproven live: the Volatiles decode of the text-only conditions; the catch odds on a real throw; the badge count from the ledger.
- **Refs:** pipeline/battle/{state,conditions,condition_discovery,actor,mechanics,catching,preview,preview_doubles}.py, pipeline/rom/extract/story.py, pipeline/nuzlocke/lookups.py, pipeline/rom/engine.py, scripts/gen_engine_data.py, pipeline/rom/data/expansion_1_15_2_battle_config.json, roms/pokemon-hns-79ee6df0/extracted/areas.json, tests/test_play_1_15.py, tests/test_doctor.py
- **Part 2 (metatile behaviours, supersedes the "Not ported, named: metatile behaviours" bullet above):** the behaviours 1.9.3 lacks are read per engine. `scripts/gen_engine_data.py` writes data/expansion_1_15_2_metatile_behaviors.json from include/constants/metatile_behaviors.h (MB_UNUSED_* left out); the H&S patch adds the fork's (TALL_GRASS / CAVE_IMPASSABLE_NORTH 0xD7 / 0xD8, HEADBUTT_TREE 0xF0, WATER_NORTH_ARROW_WARP 0xF1, BRIDGE_OVER_ICE 0xF2, two shelves and a bookshelf). `behaviors.behavior_map(profile)` maps those ids to EXT | id (0x100 up) and `MapData.behavior` returns them so; an engine with no behaviour file (1.9.3, Seaglass's own 0x2C-0x2F, vanilla) reads exactly as before, and an engine that moves a known id raises. Fast water, cycling-road water and the water north arrow warp are surfable (no Surf onto fast water from land: EventScript_CurrentTooFast); the stair warps are pressed east (up/down right) or west (up/down left) like arrow warps; 0xD7 / 0xD8 are north-blocked. Unmodelled movement is never planned onto (`behaviors.UNMODELLED` in `directionally_blocked`): sideways stairs 0x49-0x4E (and a horizontal step off them), spin tiles 0x54-0x57, cycling-road pull-down 0xC8 / 0xC9, Rock Climb 0xEF, bridge over ice 0xF2. Rock stairs 0x4F (slower walk only) and stop-spinning 0x58 stay walkable. Cost: H&S routes across sideways stairs or the cycling road are cut in the world graph until their movement is modelled (travel_to says no route, it never mis-walks).

### D-536 · 2026-12-08 · Map layouts by version (640 primary metatiles on H&S), sideways stairs modelled, corrected tile counts
- **By:** claude (M6 expansion 1.15.2 Task 11 fix round 1, the controller's rulings from the review)
- **Scope:** milestone M6; rom:pokemon-hns-79ee6df0
- **Decision:**
  - The primary tileset's metatile count is per layout. struct MapLayout carries a version byte at +0x18 on 1.15.2 (upstream `bool8 isFrlg`, exp1152 include/global.fieldmap.h:119; H&S `u8 layoutVersion`, hns include/global.fieldmap.h:119-131, enum EMERALD 0 / FRLG 1 / HNS 2 at :59-63), and GetNumMetatilesInPrimary picks the count from it (exp1152 src/fieldmap.c:433-436: FRLG 640, else 512; hns src/fieldmap.c:438-446: FRLG and HNS 640, else 512). `scripts/gen_engine_data.py` writes structs.map_layout (offsets, `primary_metatiles` per version and the default, and `u32_attributes_version`, the version ExtractMetatileAttribute reads as u32 FRLG attributes) from the tree's header and fieldmap.c; the H&S patch adds version 2 = 640. `mapdata.map_format(profile)` (with the behaviour remap) gives every decode the layout; `num_primary` reads the version byte only where the engine layout declares it, and refuses an FRLG-format layout (none on H&S). Seaglass and vanilla have no map_layout: 512, as before. Every decode passes it: the live WorldCache, the world graph build, retiled_tiles, travel `_source_for`, places.py and dev.py.
  - Sideways stairs are modelled, not refused: `behaviors.stairs_blocked` holds GetCollisionAtCoords' seven rules (hns src/event_object_movement.c:6900-6916, also in `directionally_blocked`) and `stairs_diagonal` GetSidewaysStairsCollision's diagonal (:6796-6838, Get{Left,Right}SideStairsDirection hns src/field_player_avatar.c:2265-2293), which ignores the collision of the tile pressed towards. The graph flood, the navigator (`navigator.stairs_landing`) and the executor's expected positions (`_path_positions`) take the diagonal landing; a landing off the map or on a collision tile is refused (the game does not check it).
  - The cycling-road pull-down stays impassable for planning: H&S forces the bike there (hns data/maps/Gate_CeladonCity_Route16_hns/scripts.inc:4-18, no bike: "too dangerous to walk", pushed back), the pull acts on a bike rider only (hns src/bike.c:164, 225), and the tools model no forced bike ride. It is all on Route 17 (1,361 tiles, one map); no story route crosses it: every gym and the league are reached without it.
  - `field.water_under` looks the ROM's surfable table up by `mb & 0xFF`, as encounter_kind; with the badge flags unread (`reader.badges_readable`), the catch preview gets an unread badge count (None), not the ledger's 0.
  - Corrected H&S counts (game read; supersedes the counts in D-535 Part 2): 459 of 544 layouts are LAYOUT_VERSION_HNS, 85 Emerald, no FRLG. Encounter tiles that change kind: 60,368 none to land, 7,804 land to none, 7,266 none to water, 3,987 water to none, 2,082 water to land, 242 land to water. New behaviour classes on H&S maps: sideways stairs 322 (32 maps), rock stairs 1,053, stop-spinning 2, cycling-road pull-down 1,361 (Route 17), TALL_GRASS_IMPASSABLE_NORTH 74, CAVE_IMPASSABLE_NORTH 458, WATER_NORTH_ARROW_WARP 18, HEADBUTT_TREE 1,492; none of fast water, cycling-road water, spin 0x54-0x57, pull-down grass, stair warps, Rock Climb or bridge over ice. Reachable from New Bark with all gates open but the bike ones: 13 maps before (the committed 512 graph), 483 of 538 now, with all 16 gyms, the Elite Four, the Champion and the Hall of Fame.
- **Why:** with play on for H&S, 132k map tiles read the wrong behaviour (61k land-encounter tiles read as none: a walk would burn an unused area), and refusing sideways stairs cut every gym off from New Bark.
- **Alternatives:** a pipeline constant 640 for H&S (rejected: hand-copied; the count is per layout, and 85 H&S layouts are Emerald ones); reading FRLG layouts' u32 attributes now (rejected: none on H&S; refused loudly until a ROM has one).
- **Cost if wrong / revisit when:** PR 1's H&S extraction (world_graph, areas, places) was built on the 512 read; all three are re-extracted here: world_graph and areas change (the 512 read's 22 acro and 18 mach gate edges, 1,626 current and most waterfall edges were misread tiles, and the report's Mach Bike gate line goes with them), places.json comes out byte-identical (its centers and marts come from object scripts, and the PC tiles it finds read MB_PC under both counts). The stairs model is proven on Route 31's real tiles and the graph, not live: the first live H&S walk over stairs must confirm the diagonal landings (the executor stops on an unexpected position, it never presses blind). The `step` tool still expects straight steps on stairs.
- **Refs:** scripts/gen_engine_data.py (map_layout), pipeline/rom/data/layout_expansion_1_15_2.json, roms/pokemon-hns-79ee6df0/engine_patch.json, pipeline/world/{mapdata,behaviors,graph,world}.py, pipeline/exec/{navigator,executor,travel,field}.py, pipeline/rom/extract/places.py, pipeline/dev.py, pipeline/state/reader.py, pipeline/battle/actor.py, tests/test_behaviors_1_15.py, roms/pokemon-hns-79ee6df0/extracted/

### D-537 · 2026-12-08 · step judges and expects the sideways-stairs landing
- **By:** claude (M6 expansion 1.15.2 Task 11 fix round 2, from the re-review)
- **Scope:** milestone M6; rom:pokemon-hns-79ee6df0
- **Decision:** `Executor.step` starts its chain at `navigator.stairs_landing` when sideways stairs turn the press diagonal (hns src/event_object_movement.c:6796-6838), as `_path_positions` does: the encounter, trainer-sight and warp checks run on the landing, and the landing is the position expected after the press. A diagonal the planner refuses (off the map or a collision tile) is refused by step too (blocked, nothing pressed). Not while surfing, as plan_path.
- **Why:** step judged the tile pressed towards; on H&S 503 presses land diagonally, and on 4 the landing is an encounter tile where the pressed tile is not (0.6 (47,47) east, Route 42 0.24 (58,7) east, Route 49 28.2 (67,31) east, Route 50 28.3 (50,8) west).
- **Alternatives:** refusing step on stairs (rejected: the walk already models the diagonal; one shared landing function).
- **Cost if wrong / revisit when:** two of the four landings (0.6, Route 42) are ocean water (0x15) at elevation 1. The game does not check the diagonal tile, and a water tile rolls water encounters without the surf flag (hns src/wild_encounter.c:878; the flag gates only bridges), so on a stairs press step judges the landing as water too, whatever the surf bit reads. Whether plan_path should ever plan a walker onto such a water landing is open; the first live H&S walk over those stairs settles it.
- **Refs:** pipeline/exec/executor.py (step), pipeline/exec/navigator.py (stairs_landing), tests/test_behaviors_1_15.py (test_step_judges_and_expects_the_stairs_landing) and test_a_stairs_landing_on_water_is_refused_on_route_42
- **Ruling (fix round 3, settles the open line above):** `navigator.stairs_landing` refuses a landing where `B.is_water` holds, as it refuses off-map and collision landings. plan_path never presses such a diagonal (walk_to and travel_to judge only land for a confirmed walker, so a planned water landing would cross a water-encounter tile unjudged), step returns blocked there, and the planner now agrees with the world graph, which already kept land landings only. On H&S this refuses the two ocean landings (0.6 (47,47) east, Route 42 (58,7) east). step keeps its water judgement on stairs presses: the encounter kind comes from the ROM's tile table, which `is_water` does not read, so it is not provably dead. step counts a diagonal press as 1 in `steps` (tiles moved).

### D-538 · 2026-12-08 · PR 2 final fix wave: badge stat boosts, promptless field moves, merged effect names, a clock step stub; the cap order stays open
- **By:** claude (M6 expansion 1.15.2 PR 2 final fix wave, from the whole-branch review); the cap question is the user's, open
- **Scope:** milestone M6; rom:pokemon-hns-79ee6df0
- **Decision:**
  - **Badge stat boosts (C1).** H&S sets `B_BADGE_BOOST GEN_3` (hns include/config/battle.h:30; upstream GEN_LATEST). The game raises the player's Attack x1.1 with badge 1 and Sp. Atk with badge 7 inside the damage calc (`ApplyOffensiveBadgeBoost`, src/battle_util.c:6894, :6984, :7189; `UQ_4_12(1.1)` = 4506, `ShouldGetStatBadgeBoost` :9143). `scripts/gen_engine_data.py` now writes `B_BADGE_BOOST` into `battle_config.configs` and the five `B_FLAG_BADGE_BOOST_*` flag ids into `battle_config.badge_boost_flags` (upstream in the base file, H&S's GEN_3 and badge-6 Defense in the patch). `rules_for` gives `badge_boost` {mod, atk, spa: badge numbers} at GEN_3 or lower. The actor reads the owned badges (`reader.read_badges`) into `BattleState.badges`; the preview sends `stat_mods` to the calc, which raises the raw stat with the game's rounding (`uq4_12_multiply_by_int_half_down`, include/fpmath.h:70) and keeps it through the calc's clones. Badges unread: the shown numbers stay plain and our rows' `could_be_up_to` / `crit_could_be_up_to` carry the boosted hit, which `bound_ko` and `_kills` judge by. Defense, Sp. Def and Speed boosts are not modelled (`rules.not_modelled`): they only over-state the foe's damage and under-state our speed.
  - **Promptless field moves (I2).** H&S's Cut, Rock Smash, Strength and Waterfall run on A with no YES/NO (data/scripts/field_move_scripts_hns.inc:11, :77, :334, :393). `travel._field_move`: with no prompt, the move is done when the faced object is gone (Waterfall: the player moved), polled up to 120 frames; a battle that starts is reported as one. Otherwise `field_move_refused` as before. Before a rock_smash gate's press, a map with a rock_smash table runs `_encounter_why(s, confirm, "rock_smash")`, so an unused area stops with `encounter_at_risk`. Per ROM, `anchors.json` gets a generic `method_notes` key (method -> text); `area_info` shows it as `rom_note`. H&S's says the rock_smash table is also Headbutt trees' (both call RockSmashWildEncounter, :96, :127).
  - **Merged effect names (I3).** 1.15.2 merged 1.9.3 effects the play code keys on. `tables._x_move` names them by `MoveInfo.argument` (include/move.h:159-193, checked on the H&S ROM): NON_VOLATILE_STATUS by its MOVE_EFFECT id -> SLEEP / POISON / TOXIC / PARALYZE / WILL_O_WISP; FIXED_PERCENT_DAMAGE 50 -> SUPER_FANG; REFLECT_DAMAGE (200, physical) -> COUNTER, (200, special) -> MIRROR_COAT, (150, both) -> METAL_BURST; EFFECT_HIT with the `explosion` bit -> EXPLOSION; STRUGGLE -> RECOIL_HP_25. Mind Blown (MAX_HP_50_RECOIL), Howl (ATTACK_UP) and Expanding Force (TERRAIN_BOOST) were already covered. Any other argument keeps the 1.15.2 name.
  - **Clock (I4).** A `clock` discover step is declared (`--only clock`); it is a stub that records pending. The doctor lists `symbol:gLocalTime` as optional for area_info, find_encounter, battle_preview and catch on a ROM with timed encounters, with that step as the fix. This is a deviation from D-520 choice 4 ("PR 2 reads the game clock"): time_now stays unread on H&S until the step is built (follow-up owner: the H&S live-discover session).
  - **Open, for the user: the level cap when the gym order is free.** Today (D-534) the cap goes by badge count in badge-flag order (option A). Options: A badge-flag order (current); B the lowest unowned badge's gym; C the lowest unbeaten cap; D the highest unbeaten cap. After badge 16 the cap stays at 69 (Blue's) for good; after badge 9 it drops to Misty's 63, below Brock's 66. H&S's own in-game caps also go by badge count (hack_features.yaml:31-32, src/caps.c: Easy 11..56 for badges 0-8, 70 after the Johto champion, none after the Kanto champion). Every consumer reads `rules.level_cap` / `segment_index`, so a later answer changes one place.
- **Why:** the whole-branch review (C1, I1-I4): a preview could show "no KO" for a hit that kills the catch target; every H&S Cut and Rock Smash was misreported as refused, and a smashed rock could spend an unused area unjudged; Thunder Wave, Sleep Powder, Toxic and Will-O-Wisp read "works: unknown" and Super Fang had no damage.
- **Alternatives:** scaling our rows by 1.1 instead of raising the stat (rejected: floors make the game's number up to 1 HP higher); renaming effects in each consumer (rejected: one decoder reaches preview, mechanics, hits and seats); adding vanilla's badge boost (out of scope: pret pokeemerald likely applies the same Gen 3 boosts in `CalculateBaseDamage`, a pre-existing vanilla gap like burn and spread; not checked here, no pret tree in .scratch). Seaglass (1.9.3, GEN_LATEST default) gets no boost; its config was not re-read.
- **Cost if wrong / revisit when:** the boost is applied to the raw stat before the calc's stage multiplier, the game applies it after; the result can differ by 1 stat point (rarely 1 HP). `read_badges` is live-unchecked (it uses the same sb1.flags read as read_state). Misty Explosion (TERRAIN_BOOST + explosion) is not named as a sacrifice by the hit log. `interact` on a headbutt tree is not judged as an encounter (the note tells the player). Waterfall with no prompt is judged by the player moving: the first live H&S Waterfall confirms it. The clock stays unread until `clock` is built.
- **Refs:** scripts/gen_engine_data.py, pipeline/rom/data/expansion_1_15_2_battle_config.json, roms/pokemon-hns-79ee6df0/{engine_patch,anchors}.json, pipeline/battle/{mechanics,preview,state,actor}.py, pipeline/calc/calc.mjs, pipeline/state/reader.py, pipeline/rom/tables.py, pipeline/exec/travel.py, pipeline/nuzlocke/lookups.py, pipeline/guide.py, pipeline/rom/discover/{core,runner}.py, pipeline/rom/doctor.py, pipeline/rom/engine.py, tests/test_{play_1_15,tables_1_15,calc,travel,lookups,doctor}.py

### D-539 · 2026-12-08 · Level cap with a free gym order: the lowest unbeaten cap (option C)
- **By:** user (option C of D-538's open question); implemented by claude
- **Scope:** milestone M6; general; rom:pokemon-hns-79ee6df0
- **Decision:** at a badge segment, the cap is the lowest cap among the badge segments of the same run of badges (those before the league, or those after it) whose badge is not owned. Owned badges come from the state's badge flags (`state.badges`, the badge numbers). `rules.unbeaten_low` does it from the segments and badge numbers alone; `level_cap(..., owned=)` and `next_boss` use it. Callers pass the owned list: run/state.py `snapshot_from`, `RulesEngine.state_cap` (every engine cap with a state, the badge event's `new_cap`, mcp_server), and lookups (`level_cap`, species_info, `_cap`, `next_boss`). Fallback (a `shortcut:` comment): a count alone, unread badges, an owned list shorter than the guarded count, or segments with no badge numbers keep the count's segment in badge-flag order. An owned list longer than the guarded count (a rise not yet confirmed, or a stale read the ledger capped) gives the lower of the count's cap and C's cap over that list, so it is never above the old value and an all-flags read gives the count's cap. The league part is unchanged: the Champion's cap from the league's badge under "champion", lifted in the league; after the league the badge segments after it, now by C. When every badge of the run is owned the count's segment stays: after badge 16 on H&S the cap stays 69 (Blue's). Supersedes D-538's "today (D-534) the cap goes by badge count in badge-flag order" note.
- **Why:** by count, a gym won out of flag order made a beaten leader the cap (Pryce 5th, then Chuck: the cap at 6 badges was Pryce's 33). C never uses a beaten leader. Seaglass and vanilla caps rise with the badge order (15..46), so for every in-order set C equals the count (test over their bosses.json, both league modes). On H&S in-order play changes where a later cap is lower: 5 badges 36 -> 33 (Pryce, was Jasmine), 8 badges after the league 66 -> 60 (Lt. Surge, was Brock), 9 badges 63 -> 60 (Lt. Surge, was Misty), 12 badges 66 -> 64 (Janine, was Sabrina); every other count is the same, 16 badges 69.
- **Alternatives:** A badge-flag order (old), B the lowest unowned badge's gym, D the highest unbeaten cap (D-538).
- **Cost if wrong / revisit when:** still open, for the user: the cap after badge 16 (today 69 for good). `read_badges` / state.badges are live-unchecked on H&S. A cap can still drop when a low gym is left for later (that is the rule).
- **Refs:** pipeline/nuzlocke/{rules,engine,lookups}.py, pipeline/run/state.py, pipeline/mcp_server.py, tests/test_field_state_1_15.py, tests/test_{nuzlocke_engine,pc}.py (cap stubs take `owned`), pipeline/guide.py (next_boss help line), docs/handover.md
### D-540 · 2026-12-08 · The flags pickup reads "before" at the ball, not before the question (refines D-519)
- **By:** claude (live run 3 finding; part of option 1, user approved)
- **Scope:** milestone M6, general
- **Decision:** On a signature tie the flags step now asks twice. First: stand next to an unpicked item ball, facing it, on the overworld with nothing open, and type ready (or skip). The step reads SaveBlock1 then. Second: pick that ball up with nothing in between and type the item's name. D-519's match runs on those two reads. Skip at either question leaves the flags pending.
- **Why:** live run 3 (Emerald copy, `--auto`): the step read SaveBlock1 when it asked, while the agent was still in a trainer battle. Winning it set a second flag, so D-519 (correctly) refused. An agent's answer ends its turn, so whatever it does before the pickup must happen before the "before" read.
- **Cost if wrong / revisit when:** one more question per tie. A ball whose pickup starts a script that sets other flags still never matches (pending, as D-519).
- **Refs:** pipeline/rom/discover/flags.py, tests/test_discover_flags.py, D-519.
### D-541 · 2026-12-08 · A lone discovery candidate must be in the vanilla prior's memory region
- **By:** claude (live run 3 finding; part of option 1, user approved)
- **Scope:** milestone M6, general
- **Decision:** `dialogue._pick` (used by the dialogue and battle steps) keeps a lone candidate only when it is in the same memory region (top address byte: EWRAM 0x02, IWRAM 0x03) as the symbol's vanilla prior. Otherwise the symbol stays pending with its candidate listed. The nearest-to-prior rule for several candidates is unchanged.
- **Why:** live run 3 kept a lone sMenu candidate at IWRAM 0x03000B7C (vanilla: EWRAM 0x0203CD90). Every later dialogue run crashed on it (IndexError reading the window id from EWRAM), and mart, PC, egg hatch and naming waited on dialogue. "Far from the prior" alone cannot be the rule: Seaglass's real sMenu is at 0x02018AD4, far but in EWRAM. A hack moves a variable within its region (EWRAM_DATA stays EWRAM), never across.
- **Cost if wrong / revisit when:** a hack that moves a variable to the other region (e.g. EWRAM_DATA made IWRAM) gets it pending, to be settled by hand or by symbols.
- **Refs:** pipeline/rom/discover/dialogue.py, tests/test_dialogue.py, profile roms/pokemon-emer-5ee1eb09 (sMenu 0x03000B7C, untracked).
### D-542 · 2026-12-08 · PRs #12 and #13 merged on the user's word; #12 with admin rights
- **By:** user ("Merge those 2 PRs"; chose `--admin` for #12)
- **Scope:** general
- **Decision:** #13 (expansion 1.15.2 play) was merged into #12's branch, then #12 into main with `gh pr merge --merge --admin`, because main's rule needs an approving review and the PRs' author cannot approve them. `claude/auto-onboarding` merged main (7716d036): the decision log and handover kept both sides; the next free id on this branch stays D-540 and up. D-539 (the cap order) had not landed in #13 before the merge; its session was told to raise it as a new PR.
- **Why:** the user asked to merge both, and to merge #12 only together with #13 (H&S map data needs #13's 640-metatile fix, D-536).
- **Refs:** https://github.com/viethngn/nuzlocke-pipeline/pull/12, https://github.com/viethngn/nuzlocke-pipeline/pull/13, D-536.
### D-543 · 2026-12-08 · No Heart & Soul symbols built from source for now
- **By:** user (chose "Skip H&S symbols")
- **Scope:** milestone M6, rom:pokemon-hns-79ee6df0
- **Decision:** Heart & Soul's memory map is not built from its source (tag Release-v2.0.6). This Mac's ARM compiler (Homebrew arm-none-eabi-gcc) has no C library (`string.h` missing), and the host C++ headers are missing (`cstdlib`, so `tools/jsonproc` fails). Both fixes need a download: a Docker devkitARM image, or ARM's toolchain plus reinstalled Command Line Tools. Heart & Soul's `--auto` relies on discovery alone.
- **Why:** the user's call.
- **Cost if wrong / revisit when:** steps that tie without symbols (trainer, battle_ram, field_menus on the Emerald copy, D-540/D-541 context) may stay pending on Heart & Soul. Revisit with a toolchain, or with per-step tie-breaks (option 2 of the live-run-3 report).
- **Refs:** .scratch/pokehns-expansion (git-ignored clone), D-541.
### D-544 · 2026-12-08 · `--auto` static takes the expansion version from the ROM header
- **By:** claude (Task 9 integration after D-542; option 1 approved by the user)
- **Scope:** milestone M6, general
- **Decision:** `phase_static` reads the RHH header first (`layout.engine_of`). A version with files in `pipeline/rom/data` picks layout "expansion" with that version's layout file, and the note says "engine <version> from the ROM header". Without a header it keeps the stride pick (`pick_layout`). When a static command fails on a header-named engine and `roms/<id>/engine_patch.json` is absent, the note adds that a hack changing the version's structs needs that file first (`scripts/gen_engine_data.py --base`). `nuz tables` still records `mechanics.engine` from the header (`_record_engine`).
- **Why:** the stride pick only knows one expansion layout (1.9.3). 1.15.2's SpeciesInfo differs, so Heart & Soul matched no layout. Checked on Heart & Soul v2.0.6: header gives 1.15.2. With its `engine_patch.json` the static phase passes (extract stubbed in the test). Without it `nuz tables` finds no species (268-byte SpeciesInfo is a hack change, D-520), and the stop says why.
- **Cost if wrong / revisit when:** a hack with no source cannot get an engine patch. Then its changed tables need hand work. A header naming a version without files falls back to the stride pick.
- **Refs:** pipeline/autoboard/driver.py, tests/test_autoboard_static.py, README "Adding a ROM", D-520, D-536.
### D-545 · 2026-12-08 · Heart & Soul guide addresses from a source build break discovery ties (supersedes D-543 in part)
- **By:** user (approved "add the built addresses as guide addresses"; Docker started by the user)
- **Scope:** milestone M6, general / rom:pokemon-hns-79ee6df0
- **Decision:** `roms/<rom-id>/guide.sym` (pret .sym format, RAM lines only) holds symbols built from a hack's source. `pret_tiebreak` uses it when no pret symbol matches exactly: of several candidates, the one within GUIDE_NEAR (0x100) of the guide address is taken when every other candidate is farther than that by more than 0x100. The evidence says "built from source, not exact". It is never applied as a symbol at onboarding and never settles a lone candidate. Heart & Soul's file comes from tag Release-v2.0.6 (commit 167aa6d5) built in the devkitpro/devkitarm image: `make release BUILD=hns USE_LTO_ON_RELEASE=0` (with `.histignore` for the history check), 1118 RAM lines.
- **Why:** the build is not the release ROM (most bytes differ; another compiler). The LTO release build reorders RAM (12 of 203 referenced addresses agree). Without LTO the variable order matches and the addresses sit a few bytes off: gBattlescriptCurrInstr 0x0200012C vs 0x02000128 found live, gBattleCommunication 0x020001C0 vs 0x020001BC. Live ties seen so far are about 0x800 apart (battle_ram 0x02023868/0x02024084), so a guide off by tens of bytes separates them, and vanilla priors (thousands off on a hack) cannot.
- **Cost if wrong / revisit when:** the drift is measured only in the first part of EWRAM. If it grows past 0x100 somewhere, ties there stay pending (no wrong pick unless a wrong candidate sits nearer than the right one by over 0x100). Rebuild with the hack's own compiler if one is named.
- **Refs:** pipeline/rom/symbols.py (guide_tiebreak), tests/test_pret_tiebreak.py, roms/pokemon-hns-79ee6df0/guide.sym, README "Adding a ROM", D-541, D-543.
### D-546 · 2026-12-08 · The onboarding test run plays on relaxed rules
- **By:** Claude (ruling while fixing the vanilla Emerald `--auto` run)
- **Scope:** milestone M6, general
- **Decision:** `phase_launch` writes `RELAXED` into `runs/autoboard-1/rules.yaml` at every launch (`relax_rules`) and refreshes run.json's `rules_hash`: `whiteout: continue_with_penalty`, `encounters.first_per_area`, `dupes_clause` and `static_and_gift_count` false, `level_cap.enabled` false, `nicknames.required` false. Other keys keep the template's values. Real runs are untouched.
- **Why:** on vanilla Emerald (pret symbols) the doctor stopped at 32/64. A second TORCHIC gift came on Route 101 after the area was used, so it was unusable (D-177), and every battle tool was then rule_blocked until it was boxed (D-209). The agent had no PC tool yet, so learn_move, load_map, flags, dialogue attempt 2 and battle_doubles all ended "stuck". Onboarding checks that tools read and press right; Nuzlocke refusals only get in its way.
- **Cost if wrong / revisit when:** rule refusals (encounter_at_risk, rule_blocked on unusable mons, cap_unknown) are not exercised by `--auto`; the live checks on rules-on test runs still cover them. If a step must see a refusal, give that step its own run.
- **Refs:** pipeline/autoboard/live.py (RELAXED, relax_rules), tests/test_autoboard_live.py, README "Test run only", D-177, D-209.
### D-547 · 2026-12-08 · A repeated pret local is taken by its struct size (sMenu)
- **By:** Claude (ruling while fixing the vanilla Emerald `--auto` run)
- **Scope:** milestone M6, general / rom:emerald-us-f3ae0881
- **Decision:** `symbols.PRET_SIZES` maps a local name pret repeats across files to the size of the struct the tools read (`sMenu`: 12, struct Menu in menu.c). When exactly one copy has that size, `_parse` takes it and the name is no longer "repeated", so onboarding applies it. Two or more copies of that size stay repeated: discovery decides, as before.
- **Why:** pret Emerald has three `sMenu` (0x0203A124 and 0x0203BCAC are 4-byte pointers in other files; 0x0203CD90 is the 12-byte struct). All were skipped, and the dialogue step found no cursor candidate on vanilla twice. The second `--auto` run (D-546 rules) then stopped at 36/64 with sMenu blocking 26 tools.
- **Cost if wrong / revisit when:** the dialogue step's cursor miss on vanilla is still not explained; hacks without symbols still depend on it (it worked on Seaglass). A hack built with a different struct Menu size has no pret file anyway.
- **Refs:** pipeline/rom/symbols.py (PRET_SIZES, _parse), tests/test_symbols.py, D-361, D-546.
### D-548 · 2026-12-08 · learn_move waits for the field forget question to print before its A
- **By:** Claude (fix from the third vanilla Emerald `--auto` run)
- **Scope:** milestone M6, general / rom:emerald-us-f3ae0881
- **Decision:** in the field path of `_forget_screen`, once the YES/NO box has closed the step waits for "Which move should be forgotten?" to finish printing (`dialogue._wait_printed`), then presses its one A. Still one A only.
- **Why:** both learn_move attempts stopped with "callback2 did not leave the prompt's screen after Yes". Live, the game sat on the printed question in the party menu (callback2 0x081B01B1). The step's A came about 60 frames after Yes, while the text still printed, and only finished the text. One A on the printed question opened the forget screen (callback2 0x081BFAB5), checked live on the same save.
- **Cost if wrong / revisit when:** `_wait_printed` gives up after 300 frames; a slower text speed than the default could need more.
- **Refs:** pipeline/rom/discover/learn_move.py, tests/test_discover_learn_move.py (PrintingSim), D-057.
### D-549 · 2026-12-08 · A doctor step that asks nothing gets its state set up by the agent
- **By:** Claude (fix from the third vanilla Emerald `--auto` run)
- **Scope:** milestone M6, general
- **Decision:** `phase_doctor` notes whether a step called `ask`. If it asked nothing, found nothing, and its doctor row has a `when`, the agent gets `SETUP_ASK` (reach the row's state, stop, answer ready) and the step runs once more in the same attempt. A step that asked is not run again: the agent already reached its state for the question.
- **Why:** mart, pc_storage and naming_screen check the state in RAM and return without a question. In the third run no agent call was made for them, so both attempts ran wherever the game happened to be (a route, after a double battle) and stopped with "not a mart / not a pc / keyboard not open". 53/64 tools were ready; these three blocked 10 of the 11 left.
- **Cost if wrong / revisit when:** one extra agent call per silent step that misses. A silent step that fails for another reason (not the state) also costs that call.
- **Refs:** pipeline/autoboard/driver.py (SETUP_ASK, phase_doctor), tests/test_autoboard_doctor.py, README `--auto`.
### D-550 · 2026-12-08 · The onboarding agent reaches states with cheats first
- **By:** user (Claude wrote it)
- **Scope:** milestone M6, general
- **Decision:** the onboarding brief (`pipeline/autoboard/brief.md`) tells the agent to reach the state a question or a silent step needs with the `dev_*` cheats first (warp to a Mart, Center or Day Care; give items and money; set a level, moves or HP; copy a party member; set flags, vars and badges) and to play only what no cheat does, kept short. A cheat refused because something is not discovered yet: play there, and name the refused cheat in the answer.
- **Why:** live `--auto` runs spend most of their time with the agent walking and battling to a state. The user asked for cheats to cut that time. The onboarding run is a test run (D-546), so cheats are allowed there.
- **Cost if wrong / revisit when:** a state set by cheats can differ from the played one (e.g. a warp skips a map script), so a step could pass on a cheated state and still fail in a real run. `dev_warp` needs map numbers, which the agent must find itself. Revisit if a step passes in onboarding and fails in play.
- **Refs:** pipeline/autoboard/brief.md, docs/handover.md, D-546, D-549.
### D-551 · 2026-12-08 · The Mart step presses its quantity A only once the quantity window is up
- **By:** Claude (fix from the fourth vanilla Emerald `--auto` run, reproduced with cheats)
- **Scope:** milestone M6, general / rom:emerald-us-f3ae0881
- **Decision:** before the second A on the buy side and the sell side, `mart._quantity_a` waits (up to 200 frames) until gStringVar4 no longer holds the printed "How many" question, which the quantity window overwrites (buy: `×01`, sell: its price), then presses its one A.
- **Why:** both mart attempts stopped with "the price prompt reads '×01'". Reproduced live (`dev warp` to the Oldale Mart clerk, the step run with its messages logged): the A came while "POKé BALL? Certainly. How many would you like?" still printed, only finished the text, and the step then waited for a price prompt that never came. With the wait, live: buy reads "That will be ¥200", sell "I can pay ¥100" (divisor 2). Same cause as D-548.
- **Cost if wrong / revisit when:** a hack whose quantity window writes nothing to gStringVar4 waits the full 200 frames, then presses as before.
- **Refs:** pipeline/rom/discover/mart.py, tests/test_discover_mart.py (Shop `window`), D-548.
### D-552 · 2026-12-08 · The bag step reads a known gBagPockets table when only one pocket holds items
- **By:** Claude (found while checking D-551 live)
- **Scope:** milestone M6, general / rom:emerald-us-f3ae0881
- **Decision:** when the RAM search does not find exactly one pocket table and the profile already has `gBagPockets` (e.g. from the pret symbol file), the `bag` step reads the table at that address. It takes it when the entries point into SaveBlock1, tile one block and hold every pocket confirmed by contents, one being enough. The other pockets are named by enum order as before (unverified).
- **Why:** after the intro the bag held only Poké Balls, so `find_pocket_table` (which needs two confirmed pockets) found nothing, the pockets got no index, and the Mart step's sell side could not name any bag row ("no pocket of the sell bag has a sellable item"). The pret address held the right table live (Items 0x560, Balls 0x650, TM/HM 0x690, Berries 0x790, Key Items 0x5D8). With the fix: all five pockets indexed, then mart done, doctor 63/64 ready.
- **Cost if wrong / revisit when:** a wrong symbol address that still passes the checks would name pockets wrongly; the checks (pointers into SaveBlock1, tiling, the seen pocket's offset) make that unlikely.
- **Refs:** pipeline/rom/discover/bag.py, tests/test_bag.py, README Pockets, D-547.
### D-553 · 2026-12-08 · The doctor asks for a battle prompt when the battle YES/NO signature is missing
- **By:** Claude (fix from the fifth vanilla Emerald `--auto` run)
- **Scope:** milestone M6, general
- **Decision:** the doctor's state for `battle_sig:yes_no` (made by `learn_move`) now says: in a battle, at its YES/NO prompt "Delete a move to make room for X?" or "Give a nickname to the captured X?", not the field prompt of a TM or Rare Candy.
- **Why:** run 5 reached 62/64 tools from scratch; `learn_move` stayed blocked on `battle_sig:yes_no`. Both attempts the agent opened the field prompt (the old text, "at a learn-move prompt", allowed it), the step finished done on the field path and recorded no battle controller.
- **Cost if wrong / revisit when:** the agent must set up a battle (a cheat-set level plus one wild battle), slower than a Rare Candy. Fine: only this row asks for it.
- **Refs:** pipeline/rom/doctor.py (PRODUCERS), tests/test_doctor.py, D-057, D-550.

### D-554 · 2026-12-09 · The dialogue step waits for the PC's second message before its menu keys
- **By:** Claude (fix, user asked to fix the dialogue miss after PR 15)
- **Scope:** milestone M6, rom:emerald (vanilla Emerald base)
- **Decision:** `step_dialogue` waits for printing to finish (`_wait_printed`) after the A that closes "X booted up the PC.", then takes the menu-open snapshot and presses Down/Up.
- **Why:** reproduced live on vanilla Emerald (bedroom PC, run autoboard-1). That A prints "What would you like to do?", and the menu opens only after it (about 60 frames). The step snapshotted 30 frames after the A and pressed Down/Up before the menu existed: no sMenu cursor candidate, so no gWindows, and Mart, PC, egg hatch and naming waited (D-547 hid it on vanilla by taking sMenu from pret). With the wait, run live without pret help, the step found sLockFieldControls, gStringVar4, sMenu and gWindows, each at pret's address.
- **Cost if wrong / revisit when:** a hack whose menu animates for longer than `_wait_printed`'s 300 frames still misses it; the step then stays pending as before.
- **Refs:** pipeline/rom/discover/dialogue.py, tests/test_dialogue.py, D-361, D-547.

### D-555 · 2026-12-09 · rom:seaglass: odyssey-02, a fresh attempt with a Sonnet (high effort) player, keeping the odyssey-01 cast where it can
- **By:** user (restart the Odyssey run from a new game on the latest code, Sonnet at high effort, members and names kept as close as possible), claude (the setup)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** New real run `odyssey-02` (story `odyssey`, attempt 4 as counted by `new-run`), from NEW GAME. Rules are the defaults plus the Odyssey naming theme of D-270 and `level_cap.league: champion` (D-338, D-339); the graveyard is the default last box. The player is a Sonnet subagent at high effort (D-270 used medium), sent one stretch at a time by the controller as in handover section 3. Each stretch prompt carries odyssey-01's roster (area, species, nickname); where an area still offers the same species the player is asked to take it and reuse the name, otherwise it picks a fitting Odyssey name. That is a preference, never a reason to bend an encounter rule.
- **Why:** the user counts the Odyssey run as lost (odyssey-01 lost at Tate & Liza; -01-5 and -01-6 were revived continuations) and wants a clean attempt with the latest tools, telling the same story with the same cast.
- **Cost if wrong / revisit when:** Seaglass encounters are random, so the cast will drift; if Sonnet-high plays no better than odyssey-01's Sonnet-medium, compare stretch notes before changing the guide.
- **Refs:** roms/seaglass-3.0-b9f4d332/runs/odyssey-02/ (git-ignored run folder), D-270, D-304, D-327.

### D-556 · 2026-12-09 · rom:seaglass: odyssey-02 plays with text speed fastest, battle scene off, battle style Set
- **By:** user
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** In odyssey-02 the player sets the game options at the start: text speed at the fastest, battle animations (Battle Scene) off, battle style Set. Relayed to the stretch 1 player mid-stretch; later stretch prompts check they still hold.
- **Why:** faster text and no animations cut waiting per tool call; Set matches the rules (no free switch when a foe faints).
- **Cost if wrong / revisit when:** if a tool misreads battle text at the fastest speed or without animations, note it as a bug (tools must read state truthfully), not a reason to slow the game. If every run should do this, move it into the pipeline's guide.
- **Refs:** docs/live-run-notes.md (odyssey-02 stretch 1), D-555.

### D-557 · 2026-12-09 · rom:seaglass: odyssey-02 is a continuation (retry) of odyssey-01 for the story
- **By:** user (treat the second run as a continuation/retry of the first so the story can be aligned), claude (the frame)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** odyssey-02's run.json carries `continues: odyssey-01-6`, a `note` and a `story_frame`, as odyssey-01-5 and -01-6 did (D-304, D-305, D-327). Unlike those, the retry starts from NEW GAME, so nothing carries over in play: rules, encounters and deaths are counted afresh. Story frame (claude's pick, the user may change it): Odysseus retells his voyage at the Phaeacian court (Odyssey books 9-12), the same journey from the start with the same crew where the encounters allow. The player narrates in that frame. Metadata and narration only: no rule or code change.
- **Why:** the comic writer must read odyssey-01 → -01-5 → -01-6 → -02 as one story, and the retry needs a reason in the story for starting over.
- **Cost if wrong / revisit when:** if the user picks another frame, add an entry and change `story_frame`; the narration already logged stays as it was.
- **Refs:** roms/seaglass-3.0-b9f4d332/runs/odyssey-02/run.json (git-ignored), D-555, D-305.

### D-558 · 2026-12-09 · rom:seaglass: odyssey-02 is volume 2, "second draft" told by Brito (supersedes D-557's frame)
- **By:** user (D-557's Phaeacian frame is off; ask the comic writer), comic session (the frame and the voice, a proposal for the user to confirm)
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** Supersedes D-557's story frame and its `continues`. odyssey-02's run.json now has `continues: odyssey-01-5`: the comic's canon is odyssey-01 to Tate & Liza plus odyssey-01-5 to the Maxie wipe (volume 1); odyssey-01-6 is not canon. Frame "second draft": Brito refuses the wipe as the ending, calls it a first draft and starts again as the same cat in the same Littleroot house with the same cast list; only he remembers the first edition, so each returning name is a fresh Pokémon he names the same anyway. The player narrates as Brito (first person, posh understatement, epic captions undercut in the same line, at most one "the first one" callback per scene, no trainer name, no myth plot, no rules talk, no despair). Narration only: no rule or code change.
- **Why:** the Phaeacian frame made Odysseus the teller and laid a myth over the run, against the comic brief (Brito tells the run as it happened).
- **Cost if wrong / revisit when:** the comic session marked it a proposal; if the user changes it, add an entry and update `story_frame`. Narration logged before the change (plain, and a few lines in the D-557 frame) stays.
- **Refs:** roms/seaglass-3.0-b9f4d332/runs/odyssey-02/run.json (git-ignored), D-557, D-305.

### D-559 · 2026-12-09 · rom:seaglass: odyssey-02 names follow the species; the log stays exact for the story
- **By:** user
- **Scope:** rom:seaglass-3.0-b9f4d332
- **Decision:** Supersedes D-555's area-based name preference. In odyssey-02 a catch of a species (family) the first Odyssey attempt had reuses that Pokémon's name, whatever the area; a new species gets a new Odyssey name, unique in the run. Never a reason to bend an encounter rule. And the run log must be as exact as possible: every `narrate` line true to what happened (species, nickname, move, level, place, outcome, order), nothing invented, guessed or told ahead; a wrong line gets a short correction line.
- **Why:** the log is the comic writer's source; the "second draft" frame (D-558) needs the same names on the same Pokémon.
- **Cost if wrong / revisit when:** a species caught twice (Tentacool had Ajax and Nereus) takes the first name, then the second.
- **Refs:** D-555, D-558.

### D-560 · 2026-12-09 · Every stretch prompt carries all play knowledge: the guide plus the whole lessons board
- **By:** user
- **Scope:** general
- **Decision:** The player always starts from all play knowledge: it reads help("rules") and help("strategy") (the pipeline's guide of best practices and folded-in lessons, D-347) at the start of every stretch, and the stretch prompt carries the ROM's whole `player-lessons.md`, never a subset picked by the controller for the stretch's areas.
- **Why:** odyssey-02 stretch 1's prompt carried only the board lines up to Petalburg; the controller's trimming risks dropping a general lesson that sits on the ROM board. Repeats are pruned in the board itself, not per prompt.
- **Cost if wrong / revisit when:** the board grows long (~300 lines); when it does, fold its general lines into help("strategy") instead of trimming prompts.
- **Refs:** docs/handover.md section 3, D-347, D-214, docs/live-run-notes.md (odyssey-02 stretch 1).

### D-561 · 2026-12-09 · A catch's nickname checks the foe party read before typing (604, 608)
- **By:** claude (fix asked for by the user through the run's supervising session)
- **Scope:** general
- **Decision:** `nickname` reads gEnemyParty's personalities once, before typing, and `_battle_goes_on` hands over
  to the battle actor when the named Pokémon was among them (supersedes the read after naming in D-236's review
  round, `_a_foe`). The rest of D-236 stands: an evolution scene then stops at `interrupted/evolution`, and with no
  scene the actor drives to the battle's end, so the result's state is read on the field.
- **Why:** odyssey-02: with a full party the game shows the sent-to-PC message, `finish_sent_to_pc` presses through
  it and the box read-back polls; by then the battle had ended and gEnemyParty read empty (608's "battle" state with
  an empty enemy). The check took the catch for a stale flag and returned done/named: no handover, the evolution
  went unlogged (604) and the result's state was the battle's last frame (608).
- **Cost if wrong / revisit when:** an Egg or gift keyboard left open with a stale flag while gEnemyParty still holds
  the same personality would hand over (as before). Live check: a wild catch with a full party, with an Exp. Share
  holder due to evolve, then `nickname`.
- **Refs:** pipeline/exec/naming.py, tests/test_evolution_after_catch.py; notes 604, 608

### D-562 · 2026-12-09 · The evolution net judges back on the field, from the last field state (604)
- **By:** claude (fix asked for by the user through the run's supervising session)
- **Scope:** general
- **Decision:** the recorder's safety net (D-236: a party species change no tool logged is an `evolution` with
  `decision: None`) runs only on a call that ends on the field (overworld or dialogue) and compares with the last
  field state it judged, not with the call's own state before. Until then the tools' own evolution events land
  first, so the net never doubles one.
- **Why:** odyssey-02: the emulator runs between calls, so the evolution scene changed Penelope's species between
  two calls; no call's before/after spanned it and nothing was logged (cast.json kept Cascoon, `cast_out_of_step`).
- **Cost if wrong / revisit when:** an evolution logged only once the player is back on the field (its event comes
  later than the scene). A run that ends inside a scene logs it at the next session's first field call.
- **Refs:** pipeline/run/recorder.py, tests/test_evolution_after_catch.py; note 604

### D-563 · 2026-12-09 · A two-trainer battle's battle_start names both trainers from the party
- **By:** claude (fix asked for by the user through the run's supervising session)
- **Scope:** general
- **Decision:** when no one trainer's party matches the foe party, the recorder matches each half (enemy slots 0-2
  and 3-5, as `trainer_items(two=True)` splits it). When each half has one name, battle_start carries `trainer`
  ("Class A and Class B", as the text basis joins them), `trainers` (both), `trainer_ids` (both; None for a
  rematch row) and `trainer_basis: "party"`. If a half has no match or more than one, nothing changes: the intro text
  names them in a later `battle_info`, as before.
- **Why:** odyssey-02 e003482, e003635: battle_start had only `format: double`; the names came only in a later
  battle_info from the intro text, which the story writer missed. Single trainers already get `trainer` from the party.
- **Cost if wrong / revisit when:** a hack that builds a two-trainer party in another slot layout gets no party
  names (the text still names them).
- **Refs:** pipeline/run/recorder.py, tests/test_run_recorder.py; note 618

### D-564 · 2026-12-09 · A catch closed by a later call takes its nickname from the ledger (633)
- **By:** claude (fix asked for by the user through the run's supervising session)
- **Scope:** general
- **Decision:** when the engine writes a `catch` event (`_on_battle_end`), its nickname comes from the current
  call's `nickname` event for that personality, else from the name the ledger already folded for that personality
  (`party_mons[key].nickname`, set by an earlier call's `nickname` event), else from the party Pokémon (as before).
  The D-561 hand-over and the D-562 evolution net are unchanged.
- **Why:** run-live-checks-9 (PR 17 live check): a full party sent the catch to the PC, `nickname` logged
  "Tiresias" and handed over to the evolution (D-561), and the battle_end came two calls later with `learn_move`.
  The engine looked only in that call's events and in the party, so the catch event had `nickname: null`, a
  `nickname_missing` rule_note followed, and the cast kept the catch unnamed (live-run note 633 on
  claude/odyssey-02-start). The ledger is rebuilt by folding events.jsonl in order, and the nickname event comes
  before the catch there too, so a replay gives the same name. A catch into a non-full party gets the same name
  from the ledger as from the party. The test's setup now starts with the full party before the battle (as live);
  with a one-mon battle_start party the recorder closed the battle at `answer_prompt`, before the name existed.
- **Cost if wrong / revisit when:** a nickname event for a personality the ledger already owns under another name
  (never for a fresh catch) would name the catch with it.
- **Refs:** pipeline/nuzlocke/engine.py, tests/test_evolution_after_catch.py; note 633

### D-565 · 2026-12-09 · `fish` answers a bite it could not read with one A after the cast window
- **By:** Claude (fix; user asked for it: "the bite timing varies, wait the max time, then press A")
- **Scope:** general
- **Decision:** when the cast window (CAST_FRAMES) ends with no battle and no end text while a message still holds the controls (`screen() != "overworld"`, the check `_end_cast` uses), `fish` presses A once and waits for the battle; a battle returns done/battle with `bite=True`. With the controls free it presses nothing (an A facing water opens the Surf question); with no battle it stays an honest timeout.
- **Why:** in odyssey-02 (Seaglass) `fish` timed out twice with "Oh! A bite!" on screen; `_cast_text` (gTextPrinters diff, gStringVar4 fallback) did not read it, and the bite was still answerable long after the window (live notes 622, 629). The battle then came from `advance_dialog`, so the engine logged the encounter's method "unknown" (`_method` credits the rod only to `fish`/`find_encounter`).
- **Cost if wrong / revisit when:** a locked message that is not a bite gets one A and `fish` still says timeout. Why `_cast_text` misses this ROM's bite text is not fixed: revisit if a rod hack shows a short bite window.
- **Refs:** pipeline/exec/fishing.py, tests/test_fishing.py, tests/test_nuzlocke_engine.py.

### D-566 · 2026-12-09 · `travel_to` plans the player's own map on the live grid
- **By:** Claude (fix; user's rule: every movement tool uses the latest map whenever it is used)
- **Scope:** general
- **Decision:** on the player's map, `travel_to` checks the target, picks the goal region and decides the in-map leg on the live grid (`_live_label`, the reader `walk_to` uses, split out of `_live_nodes`). A tile a script opened maps to the stored nodes its live region shares tiles with. When the stored graph already has a way to the goal (a gated one included) that way goes first; a live split the ROM graph does not have returns `no_path` with no presses. Maps not loaded on a cross-map route and the graph between maps stay ROM-based.
- **Why:** Mauville Gym's floor switch (setmetatile) opens x=6, y=8..11; walk_to and step passed, but travel_to refused (6,9) bad_target and later gave no_path / not_on_graph inside the gym (live notes 623, 630, 638). heal_at_center, buy/sell and Pokémon Center walks reach the same code.
- **Cost if wrong / revisit when:** with no stored way at all, a direct live walk could pass a script gate the ROM graph does not model; a live-only split now fails without trying walk_to. Revisit on the first puzzle room that misplans.
- **Refs:** pipeline/exec/travel.py, tests/test_travel.py.

### D-567 · 2026-12-09 · A trapped-switch refusal closes the party menu itself
- **By:** Claude (fix; user approved)
- **Scope:** general
- **Decision:** after the A on "can't be switched out!", `_trapped` presses B while the screen reads party_menu (at most 3, re-reading each time), then reports the screen it lands on; the press-B hint is gone (an honest hint stays if the menu is still open). Singles and doubles both reach `_trapped`.
- **Why:** the game drops back to the party list after the refusal; the tool returned with it open and a "press B" hint, and the next read was mode unknown (Wattson's Volbeat Infestation, live notes 627, 637).
- **Cost if wrong / revisit when:** a misread party menu costs up to 3 B presses. Not yet checked live whether one B with a 30-frame wait closes it on every ROM.
- **Refs:** pipeline/battle/switch.py, tests/test_actor_switch.py.

### D-568 · 2026-12-09 · The trapped refusal waits for the action menu, not just for the party menu to go
- **By:** Claude (fix from the PR 18 live check)
- **Scope:** general
- **Decision:** after each B, `_trapped` waits (up to 300 frames, never pressing) for the action menu `battle_turn` takes: singles mode battle / phase action_menu; doubles the field screen's action menu, for the battler whose party menu was open at the refusal. Another B follows only if the screen still reads party_menu; a null or fading screen is no reason to press. If the menu never comes, the screen is reported as it is. Supersedes D-567's "wait out the fade".
- **Why:** run-live-checks-11 (Seaglass): Wynaut Shadow Tag x2 and Chingling Wrap each left state_summary mode null and an immediate battle_turn refused not_my_turn; the wait ended on the fade (mode None / phase None) and the action menu came 1-2 s later.
- **Cost if wrong / revisit when:** a trapped refusal that lands somewhere other than the action menu waits the full 300 frames before reporting. Revisit if a ROM's fade runs longer than that.
- **Refs:** pipeline/battle/switch.py, tests/test_actor_switch.py, D-567.

### D-569 · 2026-12-10 · The level cap applies before a boss battle, not during it
- **By:** user
- **Scope:** general
- **Decision:** the level cap is checked before the boss battle starts. A Pokémon that goes over the cap during that boss battle (from its own KOs or shares) is fine: it fights on, and nothing is benched for it. Outside the capped boss battle the rule is unchanged: over the cap means `bench`.
- **Why:** odyssey-02 stretch 16: Aeolus went 42 → 43 mid-battle against Tate & Liza (cap 42) and the rules did not say whether that counted (note 696). The user ruled it allowed.
- **Cost if wrong / revisit when:** none for the tools as they are (they never stopped it). A future hard stop on over-cap levels (note 668) must exempt the capped boss battle itself.
- **Refs:** docs/live-run-notes.md notes 696 and 717.

### D-570 · 2026-12-10 · Trainer names that arrive one call late are left as they are
- **By:** user
- **Scope:** general
- **Decision:** no fix for note 654. When two trainers share a party, battle_start may carry no name; battle_info names the trainer one call later from the battle text, and that is enough.
- **Why:** the name always arrives (six cases in odyssey-02, every one named by battle_info); the user ruled the gap harmless.
- **Cost if wrong / revisit when:** a reader that uses battle_start alone (a story skill, check-log) shows an unnamed trainer; revisit if one of them needs the name there.
- **Refs:** docs/live-run-notes.md notes 654, 664, 686, 692, 702, 724; pipeline/run/recorder.py `_trainer_by_party`.

### D-571 · 2026-12-10 · Over the cap is a warning on every tool result, never a refusal
- **By:** user (soft enforcement, 2026-12-10)
- **Scope:** general
- **Decision:** while a living party member is over the level cap, every action tool result carries one warning per such member ("<Name> is over the level cap (<lvl> > <cap>): `bench` it until the cap rises" when Rules.over_cap is "bench", else "...: rule: <over_cap>"). Look tools never pass through `after`, so they carry none. No tool is refused. No warning when the cap is unknown, for the dead, once the run is over, or while the capped boss battle is open: the open trainer battle verified (league_match) as the boss of the segment the current cap comes from. The same exemption covers the boss win before the badge: the last trainer battle, won, still matching that boss (the badge can come a call after battle_end); that call writes no rule_note over_cap either. Once the badge is read the segment moves on and the warning returns for anyone over the new cap.
- **Why:** odyssey-02 note 668: Argus stayed in the party at 34 > 33 for a stretch; the over_cap list alone went unnoticed.
- **Alternatives:** a hard refusal of every tool until the member is benched: rejected by the user.
- **Cost if wrong / revisit when:** a player that ignores warnings can still play on over the cap. Revisit if warnings keep being ignored in live runs, or if a boss battle matched only by D-339's lead evidence warns wrongly.
- **Refs:** pipeline/nuzlocke/engine.py (`_capped_boss_battle`, the level-cap section of `after`), tests/test_over_cap_alert.py, D-569 (the boss-battle exemption).

### D-572 · 2026-12-10 · Nuz tools refuse an argument they do not declare
- **By:** user (approved the fix, 2026-12-10)
- **Scope:** general
- **Decision:** at registration (`_compact_tool`), every nuz MCP tool's SDK argument model is replaced by a subclass with a before-validator that refuses any key not in the tool function's signature, naming the unknown key(s) and the real parameters (e.g. `buy(quantity=8)`: "unknown argument(s) quantity; buy takes: item, qty, ..."). The SDK turns it into a ToolError before the body runs. Known-argument calls are unchanged.
- **Why:** odyssey-02 note 674: `buy(item=..., quantity=8)` bought 1, because the SDK's arg model leaves pydantic `extra` at "ignore" and dropped `quantity` silently.
- **Alternatives:** `extra="forbid"` on the model (its error does not list the real parameter names); a check in the compact wrapper (it only sees already-validated arguments).
- **Cost if wrong / revisit when:** relies on SDK internals (`_tool_manager.get_tool`, `fn_metadata.arg_model`, present in both `mcp.server.fastmcp` and `mcp.server.mcpserver`); an SDK upgrade that changes them fails at import rather than skipping the check. Revisit on such an upgrade.
- **Refs:** pipeline/mcp_server.py (`_refuse_unknown_args`), tests/test_mcp_unknown_args.py, live-run note 674.

### D-573 · 2026-12-10 · KO labels do not hedge for a trainer's healing items
- **By:** user
- **Scope:** general
- **Decision:** battle_preview's `ko` labels stay pure damage numbers. They do not hedge for a trainer that may heal first; `trainer_items` already lists the items, and weighing them is the player's judgement (play and game knowledge), not tool logic.
- **Why:** odyssey-02 note 725: Archie's Super Potion went before a "guaranteed OHKO" Discharge on a 33 HP Breloom. Whether a trainer heals is known only in hindsight.
- **Alternatives:** a "unless the trainer heals first" hedge on KO labels while trainer_items lists healing (rejected by the user).
- **Cost if wrong / revisit when:** players keep committing to a KO a trainer heals out of; the answer is a board lesson, not code.
- **Refs:** docs/live-run-notes.md notes 715, 725, 726; tools-rom-independent-no-logic.

### D-581 · 2026-12-12 · Story and run material stays out of git
- **By:** user (relayed by the comic-posting session: "nothing story- or run-specific on git, the repo is public"); claude (the exact list)
- **Scope:** general
- **Decision:** `.gitignore` adds `roms/*/runs/`, `roms/*/stories.yaml`, `docs/stories/*/` and `docs/live-run-notes.md`. The 74 tracked paths under them (run-001, the run-m5* and vanilla-live-1 test runs, both `stories.yaml`) leave the index with `git rm --cached` and stay on disk. Tracked: code, tests (`tests/fixtures/story/` is fixture data, matched only from the root), the story skills, `docs/stories/README.md`, ROM profiles, extracted data and the ROM wikis.
- **Why:** run logs and stories are personal play material, not pipeline data. No code or test reads the tracked runs or `stories.yaml` from the repo (tests build their own in tmp dirs).
- **Alternatives:** keep the test runs tracked as examples: rejected, they are runs like any other.
- **Cost if wrong / revisit when:** a fresh clone has no run or `stories.yaml` until one is made (`nuz new-run` writes both). User, same day: `docs/live-run-notes.md` is untracked too (ignored), and the odyssey comic rulings D-574 to D-580 moved out of this log into the local-only `docs/stories/odyssey/decisions.md`, where the comic's decisions are kept from now on (the ids D-574 to D-580 stay taken). The files leave the index going forward; they stay in git history.
- **Refs:** .gitignore, docs/stories/README.md.

### D-582 · 2026-12-15 · Stream on Twitch first; the overlay only shows, it does not talk to Twitch
- **By:** user
- **Scope:** milestone M7
- **Decision:** M7 P1 targets Twitch. YouTube comes later as a second OBS output (a multistream plugin or Restream), with the same overlay. P1 has no Twitch integration: no chat bot, no title updates, no clips, no Twitch keys.
- **Why:** the audience for AI-plays-Pokémon streams is on Twitch; Twitch allows simulcasting, so YouTube costs no rework. Chat commands wait until real streams show what viewers ask for.
- **Alternatives:** YouTube first (better discovery and archive); simulcast from day one; chat commands and title updates in P1.
- **Cost if wrong / revisit when:** adding YouTube is an OBS setting; a chat bot is a separate step.
- **Refs:** docs/superpowers/specs/2026-12-15-m7-p1-twitch-overlay-design.md

### D-583 · 2026-12-15 · M7 P1 overlay: server builds the view, Svelte only draws
- **By:** claude (user approved the design)
- **Scope:** milestone M7
- **Decision:** `uv run nuz ui <rom> <run> [--auto-stop] [--replay [--speed]]`: a FastAPI server reads the run's `events.jsonl`, `state.json` and `run.json`, reduces them to a small view (run header, team bar, decision card, reasoning feed, end card) and pushes the whole view over one WebSocket; a Svelte page draws it over the OBS capture of mGBA. Replay builds the team from the log's party snapshots, since `state.json` holds only the latest state. The decision card shows only the foe now out, never a trainer's listed team. The feed keeps narration, reasoned decisions except battle turns (they go on the card) and the busy kinds (step, interact, party_order, press_buttons, advance_dialog, answer_prompt), and catch, evolution, badge, death and run_end lines. Events with `stream_safe: false` never reach the page.
- **Why:** event logic stays in Python and is tested with pytest; the view is small, so no diffs; a reconnect gets the full view. A full run has ~1,450 reasoned decisions, too many to read on stream.
- **Alternatives:** forward raw events to the page (logic untested in TypeScript); plain HTML without a build (D-071 chose Svelte).
- **Cost if wrong / revisit when:** a feed too quiet or too busy on real streams: change the kept kinds.
- **Refs:** docs/superpowers/specs/2026-12-15-m7-p1-twitch-overlay-design.md

### D-584 · 2026-12-15 · One stream per badge, ended with a goodbye and an automatic stop
- **By:** user (one stream per gym; a proper goodbye; auto stop); claude (the end card, 60 s fallback, 45 s hold)
- **Scope:** milestone M7, general
- **Decision:** a stream covers one badge segment. A `badge` or `run_end` event ends the episode: the play guide asks the agent to narrate a sign-off (the episode, who carried it, who fell, what is next, see you next stream) and stop for the episode; the overlay shows a full-screen end card once that narration arrives (or 60 s after the trigger); with `--auto-stop` the server stops the OBS stream 45 s later through obs-websocket, with the password from `OBS_WS_PASSWORD` (never stored). Live mode shows the card only for a trigger that arrives while it runs; replay shows each card for 10 s and never stops a stream.
- **Why:** the agent plays for hours unattended; a stream must not end abruptly or run on idle. The last won Seaglass run's segments took 0.9-4.0 h of play each, a good stream length and under YouTube's 12 h archive limit.
- **Alternatives:** manual stop only; one stream per play session; the overlay following the story's next run.
- **Cost if wrong / revisit when:** a misread badge would stop a stream early (badge events come from the rules engine's flag reads); short segments may be paired later.
- **Refs:** docs/superpowers/specs/2026-12-15-m7-p1-twitch-overlay-design.md

### D-585 · 2026-12-15 · M7 P1 build rulings
- **By:** claude (while executing the plan)
- **Scope:** milestone M7
- **Decision:** (1) While an episode trigger waits for its goodbye, a `goal_start` of any tool but `advance_dialog` shows the end card at once with no goodbye (play moved on); the next `goal_start` hides it. (2) The area card keys the current area on the event's top-level `town` (map_enter names inside caves, e.g. "<cave>: building (door at x,y)", miss the encounter's area name; 11 of 439 encounters on the last won run). (3) The goal line shows a target only when it is a string with a letter, never a map id. (4) The reducers keep private memory under `_pids` / `_keep`; the server strips every `_` key before sending. (5) `websockets` is a dependency: plain uvicorn answers WebSocket upgrades with 404 without it (TestClient does not show this). (6) A failed OBS stop is not retried for the same card (one log line). (7) The goodbye habit fits the guide's 12,000-character budget by trimming wording in six other habit lines; each still says what its tool's result holds.
- **Why:** (1)-(3) found by replaying real logs: old runs have no goodbye, so "the next narration" could be the next episode's. (5) found by a real socket in the server check.
- **Cost if wrong / revisit when:** a player that narrates after a heal would get a card without its goodbye; doubles show one action line and no damage rows (a `shortcut:` in card.py).
- **Refs:** pipeline/ui/, pipeline/guide.py

### D-586 · 2026-12-17 · Overlay header shows no area before a map loads; streaming setup rules
- **By:** claude (from a real OBS test on macOS)
- **Scope:** general
- **Decision:** (1) The header takes an event's `town`/`map_name`, or `state.json`'s `area_name`, only when the map is loaded: map `[0, 0]` at tile `[0, 0]` means none (memory reads zero before a save loads, and map 0.0 is a real town, so the map alone is no test). (2) Streaming setup: capture the mGBA game window with macOS Screen Capture method Window (not the app: it shows the Scripting console), crop the title bar (56 px Retina, 28 otherwise) to leave 3:2 and scale it into the 1440×960 game area, keep the window uncovered while live (a covered window stops redrawing and OBS freezes), pick the window again after each mGBA restart, canvas and output 1920×1080, and test with Start Recording.
- **Why:** title screen and new-game intro showed a town name before any game was loaded; the other rules were found in the OBS test.
- **Cost if wrong / revisit when:** a hack that lets the player stand on tile 0,0 of map 0.0 would hide the area there (a `shortcut:` in view.py).
- **Refs:** pipeline/ui/view.py, docs/streaming.md

### D-587 · 2026-12-24 · rom:pokemon-hns-79ee6df0: live onboarding with `--auto`; the hand-made profile is moved aside
- **By:** user (go-ahead to onboard live), claude (how)
- **Scope:** rom:pokemon-hns-79ee6df0
- **Decision:** `roms/pokemon-hns-79ee6df0/profile.json` (made by hand in the 1.15.2 slice) was removed so that `nuz onboard --auto` accepts the ROM; its static phase wrote it again from the ROM. `engine_patch.json`, `anchors.json` and `guide.sym` stay in place, the static phase needs them.
- **Why:** `--auto` refuses a ROM dir whose profile it did not write (D-513), and its message names this way out.
- **Cost if wrong / revisit when:** a hand-set fact that lived only in the old profile would be lost; compare with git before the new profile is committed.
- **Refs:** pipeline/autoboard/driver.py, D-513, D-520.

### D-588 · 2026-12-24 · The onboarding intro needs a Pokémon and a save, not Poké Balls
- **By:** claude (from the first live Heart & Soul `--auto` run)
- **Scope:** milestone M6, general
- **Decision:** the intro prompt no longer asks for a Poké Ball. The brief says `stuck` is only for what cannot be done, and that a question needing balls means playing on until the game gives or sells some.
- **Why:** the intro runs before anything is discovered, so `dev_give_item` is always refused there. On Heart & Soul the first balls come after a long errand (two routes and a rival battle), and the agent stopped as stuck. No first-pass discover step (position to dialogue, field menus) needs balls; `battle_bag`, `bag` and `mart` do, and they run from the doctor loop, when the walk tools can read the game.
- **Cost if wrong / revisit when:** on a ROM that gives balls at once this only moves the pickup later. If the agent still stops at the ball question, give the errand its own phase.
- **Refs:** pipeline/autoboard/live.py (INTRO), pipeline/autoboard/brief.md, D-507, D-550.

### D-589 · 2026-12-24 · `nuz sprites` on expansion 1.15.2: smol pics, plain palettes, offsets from the layout
- **By:** claude
- **Scope:** engine expansion 1.15.x, rom:pokemon-hns-79ee6df0
- **Decision:** `decompress_at` picks LZ77 or smol by the header's mode nibble, as the engine's `DecompressDataWithHeaderWram` does. On a `from_layout` ROM, palettes are 16 plain colours, and the species, item and trainer pic offsets come from the layout plus the ROM's engine patch. The trainer pic table is still found by structure; its recorded address is the first entry's `frontPic`. A smol bitstream may end before the last symbol's state bits. 1.9.3 ROMs keep their finders and output.
- **Why:** 1.15.2 stores pics as `.4bpp.smol` and palettes as raw `.gbapal`. Heart & Soul adds a field to `SpeciesInfo` that moves the icon and female fields by 4, and 11 of its 210 trainer pics end without the last state bits.
- **Cost if wrong / revisit when:** a hack that changes these structs without an engine patch gets wrong sprites; an expansion version between 1.9.3 and 1.15.2 needs its palette format checked.
- **Refs:** pipeline/rom/sprites/, scripts/gen_engine_data.py, roms/pokemon-hns-79ee6df0/engine_patch.json.

### D-590 · 2026-12-24 · Guide text for a run with no items in battle
- **By:** user (the rule: no item in battle; held items, and items before or after a fight, are fine; prepare more carefully and collect items), claude (wording)
- **Scope:** general
- **Decision:** with `battle.items_allowed: false` the briefing says what is still fine (`catch`, held items, items outside battle), that only moves, abilities and held items heal mid-fight, and to prepare before each trainer and collect items. The strategy lines are worded to hold under both settings. To stay inside the 12,000-character instructions budget, a few lines said elsewhere were trimmed; "Set is the game's own option" is now a first-time setup step only.
- **Why:** the engine already refused the item, but the guide still told the player to keep potions for a boss fight.
- **Alternatives:** a separate strategy topic per rule set (more text to keep in step).
- **Cost if wrong / revisit when:** such a run has about 90 characters of budget left for a longer naming theme.
- **Refs:** pipeline/guide.py.

### D-591 · 2026-12-24 · Discovery finds the save pointer, party count and enemy party by what the ROM's code names
- **By:** claude (from the live Heart & Soul onboarding)
- **Scope:** general, engine expansion 1.15.x
- **Decision:** (1) `gSaveBlock2Ptr` is tried at `gSaveBlock1Ptr` +4, then -4; the one whose name matches is kept. (2) With no count at party-3, the party is the valid struct with the most ROM literals (at least 1.5 times the next), and the count is a byte that a ROM function writes while naming only it and the party. (3) `gEnemyParty` also goes by ROM literals, no longer by distance from the party. Without a clear winner the step stays pending.
- **Why:** 1.15.2 links these variables apart. +4 is `gPokemonStoragePtr` there, and the distance rule had recorded a stale struct as the enemy party.
- **Alternatives:** any byte that shares a literal pool with the party (other battle variables share more pools than the count does); `guide.sym` (8 bytes off here, and a hint only, D-545).
- **Cost if wrong / revisit when:** a build that inlines the counting function stays pending; `gEnemyParty` needs `gPlayerParty` first.
- **Refs:** pipeline/rom/discover/m1.py, core.py, D-545.

### D-592 · 2026-12-24 · Onboarding: nothing found is pending, a failed prerequisite ends the pass, flag ids come from engine data
- **By:** claude (from the live Heart & Soul onboarding)
- **Scope:** milestone M6, general
- **Decision:** `party`, `saveblock2` and `battle` report pending with a reason when they find nothing. A doctor pass ends when `party` or `saveblock2` fails, and no agent call is spent on the steps after it. `flag_signature` takes the "Pokémon received" and badge flags from the engine data plus the ROM's patch on ROMs with their own engine files.
- **Why:** "done" hid the failure, and about 15 agent calls went to steps that could not work. Only the vanilla seed filled the profile keys the signature read.
- **Cost if wrong / revisit when:** a step that needs neither prerequisite waits too. One set flag is a weak signature (800 matches on Heart & Soul), so the agent still has to pick up an item ball.
- **Refs:** pipeline/autoboard/driver.py, live.py, pipeline/rom/discover/runner.py.

### D-593 · 2026-12-24 · Discovery ranks look-alike RAM structs by how often the ROM's code names them
- **By:** claude (from the live Heart & Soul onboarding)
- **Scope:** general
- **Decision:** `gMain` is the match with a clear lead in ROM literals, otherwise pending, and a match with fewer literals than the recorded address never replaces it. Without a ROM the closest-to-vanilla rule stays. A `gPlayerAvatar` tie uses the same count, then the old position rule. Several player-object candidates are settled by the one that has a well-formed 16-slot array around it.
- **Why:** a second `battle` run replaced the right `gMain` with a struct the code never names, and with it the overworld and battle signatures. The player's own object read 4 bytes late also passed as a player.
- **Cost if wrong / revisit when:** a tie now needs a re-run instead of giving a guess.
- **Refs:** pipeline/rom/discover/m1.py, map.py, field_menus.py, D-591.

### D-594 · 2026-12-24 · Discovery takes engine-dependent sizes and formats from the profile's engine layout
- **By:** claude
- **Scope:** engine expansion 1.15.x
- **Decision:** the packed heap header (allocated bit, 18-bit size), the `BagPosition` size (8 + 4 x pockets), and the flags array's size and offset come from the engine layout. The flags offset is taken only when it is among the signature matches; then no item pickup is asked.
- **Why:** 1.15.2 packs a source location into the heap header; Heart & Soul has 6 pockets and 304 flag bytes, and its early-save signature fits 172 places.
- **Cost if wrong / revisit when:** a wrong layout or engine patch would mislead these steps; an older engine that adopts the packed header is still read the old way.
- **Refs:** pipeline/rom/discover/naming_screen.py, battle.py, mart.py, flags.py, D-592.

### D-595 · 2026-12-24 · Discovery accepts what 1.15.2 changes in memory order, leftovers and wording
- **By:** claude
- **Scope:** engine expansion 1.15.x, rom:pokemon-hns-79ee6df0
- **Decision:** a removed object (inactive, graphicsId 0, leftover id and coordinates) is a valid slot. The start-menu list falls back to "ends with EXIT" when no literal names it. The PC area byte is found by what it does (0 in the box, 2 on the title, 1 in the party list), with the byte before the position preferred. The learn-move and nickname prompts are matched by the ROM's extracted strings, Emerald's as fallback.
- **Why:** the linker moves statics and drops their literals, 1.15.2 clears only part of a removed object, and Heart & Soul rewords its prompts.
- **Cost if wrong / revisit when:** the slot check is slightly looser on every ROM (the array must still be unique); the PC step takes four more memory snapshots.
- **Refs:** pipeline/rom/discover/map.py, field_menus.py, pc_storage.py, learn_move.py.

### D-596 · 2026-12-24 · The onboarding brief: the screen a question is about stays open
- **By:** claude (from the live Heart & Soul onboarding)
- **Scope:** milestone M6, general
- **Decision:** the brief says that a step asks several questions in a row, each to a fresh agent, and that the screen a question is about must still be open when it is answered.
- **Why:** at "Is the bag showing the POKé BALLS pocket right now?" the agent looked, answered yes and closed the bag, following the rule to leave no menu open. The step then read an empty screen and found nothing.
- **Cost if wrong / revisit when:** an agent may now leave a menu open that a question did not mean; the step then refuses and says so.
- **Refs:** pipeline/autoboard/brief.md, pipeline/rom/discover/battle.py (step_bag).

### D-597 · 2026-12-24 · Learn prompts are matched by the ROM's own strings, and a skip may have no stop question
- **By:** claude (from the tests of the second discovery batch)
- **Scope:** general, rom:pokemon-hns-79ee6df0
- **Decision:** the learn code in battle, in the evolution scene and in the `battle_text_wait` discover step uses `texts.py` keys, with the old literals as fallback. After No it accepts either the stop question or "did not learn" at once. A is pressed only when the question it answers is open.
- **Why:** Heart & Soul rewords the prompts and is built with `P_ASK_MOVE_CONFIRMATION FALSE`: declining a move ends there. The tools would have waited for a question that never comes. YES keeps its vanilla meaning.
- **Cost if wrong / revisit when:** "did not learn" is still a fixed phrase; a hack that rewords it stops the skip with an error and no wrong press.
- **Refs:** pipeline/battle/learn.py, actor.py, texts.py, pipeline/exec/items.py, pipeline/rom/discover/text_wait.py.

### D-598 · 2026-12-24 · Battle and nurse texts outside the extracted strings accept a second wording
- **By:** claude
- **Scope:** general, rom:pokemon-hns-79ee6df0
- **Decision:** extra rows for reworded weather, terrain, screen, hazard and Dig lines, a "You are challenged by" intro, and wider nurse wording. A nurse that asks nothing counts as a heal only when a hurt party is now healthy.
- **Why:** the smallest change that leaves other ROMs' rules in place.
- **Cost if wrong / revisit when:** the rows come from the hack's source, not from ROM bytes. Aurora Veil still reads as Safeguard: the text alone cannot tell them apart.
- **Refs:** pipeline/battle/field.py, hits.py, condition_phrases.py, pipeline/exec/field.py.

### D-599 · 2026-12-24 · `phrase_check` compares a phrase the way the live trackers read a line
- **By:** claude
- **Scope:** general
- **Decision:** ignore case and read every line, scroll or page break as one space. A phrase is confirmed when its stored fragment, or the words the tracker searches for, are in a battle string.
- **Why:** 1.15.2 stores its strings mostly unwrapped, so fragments with Seaglass's line breaks gave 71 false "missing" results on Heart & Soul.
- **Cost if wrong / revisit when:** a ROM whose string table is not found still gets the byte-for-byte search.
- **Refs:** pipeline/rom/extract/battle_text.py.

### D-600 · 2026-12-24 · Naming buffer and party menu searches use the heap block and the party size
- **By:** claude (from the live Heart & Soul onboarding)
- **Scope:** general
- **Decision:** the name buffer is the typed byte inside a live keyboard heap block, and field searches stop at that block's size. With one Pokémon the party cursor is the byte that moves by 7 (CANCEL) and SWITCH is not required; several hits for the submenu are settled by an allocated heap block plus the entry count after the 8 action ids.
- **Why:** a second byte outside the keyboard changed with it. A one-Pokémon run had recorded a sprite's animation number as the party cursor and looked for an entry the menu does not have.
- **Cost if wrong / revisit when:** a hack that resizes `actions[8]` stays pending on a tie.
- **Refs:** pipeline/rom/discover/naming_screen.py, field_menus.py.

### D-601 · 2026-12-24 · Prompt matching: names with "!" or "?", a silent nurse with an unread party, and rejected lines
- **By:** claude (faults found by the tests of D-597 to D-599)
- **Scope:** general; adds to D-597, D-598 and D-599
- **Decision:** (1) a name placeholder accepts "!" or "?" inside a name or at its end, but not one followed by a space and more words. (2) After a nurse that asks nothing, a party that reads empty or shorter than before is `healed_unverified`, and nothing is saved. (3) A line that holds one of a phrase's `not_` words does not confirm that phrase.
- **Why:** a Pokémon named "ZAP!" could not decline a move; an empty party read as "nobody is hurt"; "was identified!" confirmed another Foresight line. Heart & Soul has 44 of 183 phrases truly missing (113 before D-599).
- **Cost if wrong / revisit when:** a nickname with "!" and a space in the middle is read as its last part.
- **Refs:** pipeline/battle/texts.py, pipeline/exec/field.py, pipeline/rom/extract/battle_text.py.

### D-602 · 2026-12-24 · The shop step compares the item name without case
- **By:** claude (from the live Heart & Soul onboarding)
- **Scope:** general, rom:pokemon-hns-79ee6df0
- **Decision:** the `mart` discover step ignores case when it compares the price prompt's item with items.json, as `buy` already did. Quantity and price stay exact.
- **Why:** Heart & Soul prints "POKé BALL" where its item table reads "Poké Ball" after decoding.
- **Cost if wrong / revisit when:** none known; a name that differs by more than case is still refused.
- **Refs:** pipeline/rom/discover/mart.py.

### D-603 · 2026-12-24 · A tie for the doubles target cursor is settled by the picker's own code
- **By:** claude (from the live Heart & Soul onboarding)
- **Scope:** general
- **Decision:** when several bytes follow the target picker, `battle_doubles` keeps the one that the picker controller's function loads as a ROM literal. If not exactly one is named, it stays pending.
- **Why:** on expansion 1.15.2 a second byte moves with the cursor. The rule also picks the recorded address on Emerald and Seaglass.
- **Cost if wrong / revisit when:** a build that reaches the cursor through a base address plus an offset would not name it and stays pending.
- **Refs:** pipeline/rom/discover/doubles.py.

### D-604 · 2026-12-24 · Heart & Soul live data committed; what stays unread
- **By:** claude
- **Scope:** rom:pokemon-hns-79ee6df0
- **Decision:** the profile found by the live onboarding is committed with the extracted data and sprites. 62 of 64 tools are ready. Left open: the clock (no step, D-538), the run toggle (no `mechanics.run`), the egg hatch screen (no Egg early in the game).
- **Why:** none of the three stops a run: encounters list day and night together, auto-run is a game option, and an Egg can be checked when one exists.
- **Cost if wrong / revisit when:** at the first Egg of a run, look at the hatch screen by hand. `profile.verified` is still false: a person sets it.
- **Refs:** roms/pokemon-hns-79ee6df0/.

### D-605 · 2026-12-24 · Fishing on engines without `gTextPrinters` reads the fishing task and the live printers
- **By:** claude (from the live Heart & Soul onboarding)
- **Scope:** general, rom:pokemon-hns-79ee6df0
- **Decision:** on an engine with listed text printers (expansion 1.15.2 on), `fish` reads the bite from the fishing task's step and the other messages from the printers in `sFirstTextPrinter`. `nuz tables` finds both in the ROM, all or nothing. Offsets and step numbers come from the generated engine layout. The cast window is 1500 polls (900 before).
- **Why:** 1.15.2 has no printer array, and "Oh! A bite!" is drawn from the stack, so no printer ever holds it. A six-round Super Rod cast can show its last bite near frame 1390. Checked live with the Old Rod in both reel modes.
- **Cost if wrong / revisit when:** a hack that rewords the four fishing texts or changes the steps leaves the entries pending; `fish` stays missing and onboarding stops at its doctor phase.
- **Refs:** pipeline/exec/fishing.py, pipeline/rom/fishing_task.py, pipeline/cli.py, scripts/gen_engine_data.py.

### D-606 · 2026-12-24 · The overlay header shows the story's title
- **By:** claude
- **Scope:** general
- **Decision:** the header shows the `title` from the ROM's `stories.yaml`, else the story id. Its first line is 17 px (22 before), and a longer title ends in "…".
- **Why:** viewers should read the story's name, not its id. A 23-character title was cut at 22 px and fits at 17 px (measured in the browser).
- **Cost if wrong / revisit when:** titles over about 25 characters are cut.
- **Refs:** pipeline/run/context.py, pipeline/ui/, ui/src/panels/Header.svelte.

### D-607 · 2026-12-24 · Trainer settings chosen at New Game live in the run's rules
- **By:** claude; user wanted the game's own settings supported without changing other games
- **Scope:** general
- **Decision:** two optional keys in `rules.yaml`, off by default. `battle.trainer_evs_by_badges` gives boss foes in `boss_info(vs_party=True)` the EV for the badges owned: HP, Speed, the higher attack and the higher defense, a tie going to the special side; with badges unread, the highest value. `battle.trainer_items: false` makes `boss_info`, `next_boss`, `battle_preview`, the trainer rows of a walk and the rules briefing say trainers use no bag items. A bad value in either key is refused.
- **Why:** these are choices of a run, not of a ROM, and the ROM's trainer data does not hold them. Without them the matchup made bosses look weaker than they are. In battle the preview already works out a foe's EVs from its real stats.
- **Cost if wrong / revisit when:** the EV follows the badges owned now, so a boss several badges ahead is still understated. Scaled trainer IVs and EVs on a trainer's own team sheet are not modelled.
- **Refs:** pipeline/nuzlocke/rules.py, pipeline/battle/matchup.py, pipeline/nuzlocke/lookups.py.

### D-608 · 2026-12-24 · A fallen Pokémon the game itself boxes is one death and needs no bury
- **By:** claude (read from the source of a game with its own Nuzlocke mode)
- **Scope:** general
- **Decision:** a member that leaves the party as a battle ends, on a walk or while poisoned, and lies at 0 HP in a PC box, is logged dead once. A PC tool never makes a death. A party emptied this way is a white-out, and a Pokémon the game then puts in the party is neither a catch nor a casualty. `grind` stops when a member was removed. With no original member left, a battle is never read as won or, without the ball text, as a catch.
- **Why:** the tools assumed the dead stay in the party until `bury`. That could miss a death, log a living boxed Pokémon as dead, and read a loss as a win or a catch. It is decided from the party, the boxes and the log, never from a ROM name, so runs without such a mode are unchanged.
- **Cost if wrong / revisit when:** a box's HP is computed and can read low, so it counts only in those three cases. Not checked live yet. If the faint text is missed and the PC cannot be read when the whole party falls, the white-out is not logged.
- **Refs:** pipeline/nuzlocke/engine.py, pipeline/run/recorder.py, pipeline/exec/grind.py, pipeline/battle/actor.py.

### D-609 · 2026-12-24 · A weather wording the ROM replaced is absent, not a change that may go unseen
- **By:** claude (Heart & Soul live test: every preview counted a sandstorm that was not there)
- **Scope:** general
- **Decision:** `phrase_check` writes null for a weather or terrain wording when the tracker reads every line the ROM prints for that event (by string id) and the old bytes are nowhere in the ROM; otherwise it stays false and the preview says it is uncertain. The tracker also reads the 1.15 lines for sun and terrain already up at battle start.
- **Why:** false means "may happen unseen". Expansion 1.15 rewords eleven lines we already read, so every preview doubted the weather, KO texts counted hail and `grind` refused to begin.
- **Cost if wrong / revisit when:** a hack prints weather from outside the string table. An event line whose id the engine lacks is skipped without a word.
- **Refs:** pipeline/rom/extract/battle_text.py, pipeline/battle/field.py.

### D-610 · 2026-12-24 · "The wild X" is a foe, byte 0x39 is a space, and a KO never starts at 0 HP
- **By:** claude (same live test)
- **Scope:** general; expansion 1.15
- **Decision:** "the wild " is a foe prefix, but one of our nicknames that only reads like a prefix stays ours, and a name that fits both sides is unknown in the hit records. 0x39 (the non-breaking space 1.15 puts in names in battle text) decodes to a space and is never encoded; the sign arrows decode too. A KO first read at 0 HP takes the HP last read alive, marked inferred, or null. In a single battle that was lost, the unread faint of our last member is logged when a hit or move we read explains it (`basis: "hp"`).
- **Why:** wild wins were logged as unknown, wild hits had no side, two-word moves and thrown balls were read as hits, and the last death had no cause.
- **Cost if wrong / revisit when:** doubles losses with a skipped faint page stay as before.
- **Refs:** pipeline/battle/conditions.py, hits.py, hits_doubles.py, actor.py, pipeline/rom/charmap.py.

### D-611 · 2026-12-24 · `use_item` takes the need for a party slot from the ROM's item type
- **By:** claude (same live test: the Rarecandy Box asked for a slot, then read as a desync)
- **Scope:** general
- **Decision:** an item with no party target needs no slot and reports the bag before and after; an unchanged bag is `used_unverified`. Rods are refused and point to `fish`. An item that starts a wild battle (Honey, found by its item data) goes through `find_encounter`'s check, with `confirm` as its way out. `nickname` waits for the field to unlock before it reports the state. A game that forces nicknames opens the keyboard with no question; only the tool texts changed.
- **Why:** a tool must say what really happened, and a new way to start a battle must not skip the encounter rules.
- **Cost if wrong / revisit when:** Honey is known by its description, so a hack that rewords it is missed. The Black and White Flutes still ask for a slot.
- **Refs:** pipeline/exec/items.py, pipeline/exec/naming.py, pipeline/nuzlocke/engine.py.

### D-612 · 2026-12-24 · A game's own refusal of a ball or battle item is reported in its words
- **By:** claude (Heart & Soul live test: the game's Nuzlocke mode refused a ball and `catch` read a desync)
- **Scope:** general
- **Decision:** a bag still open 90 frames after USE with a new text that is no question is a refusal: `failed/refused_by_game` with the game's words, back at the action menu, nothing logged as thrown. It is never judged from the text alone. The rules engine is unchanged: where a game's own encounter list is stricter than ours (Eggs and shinies on Heart & Soul), the player's notes say so.
- **Why:** 1.15 leaves "won't have any effect" in the buffer for items that work too, and a game's own rules can refuse what ours allow.
- **Cost if wrong / revisit when:** at MID or SLOW text the refusal can still be printing, and the answer is then menu_desync with the bag open. A ball whose bag needs over about 130 frames to close would be called not used.
- **Refs:** pipeline/battle/catch.py, use_item.py, doubles.py.

### D-613 · 2026-12-24 · A sure critical hit is the row's own number, and a move that can kill its user warns
- **By:** claude (same live test)
- **Scope:** general
- **Decision:** with a crit chance of 1 the min, max, expected and KO text are the crit's, for both sides; when a crit cannot happen `critMaxPct` equals `maxPct`. `self_damage_pct` is the most a use can cost its user (crit recoil, HP costs, sacrifice moves, a crash), `battle_preview` warns when it can faint the user, and `grind` stops on the same field.
- **Why:** a foe's sure crit was understated, and a member at 3 HP got no warning for a 5 HP recoil.
- **Cost if wrong / revisit when:** where the ROM's crit multiplier is not the calc's (Heart & Soul), `maxPct` is a loose upper bound, so our own KOs read too likely; percent moves (Super Fang) and Final Gambit are overstated on a crit.
- **Refs:** pipeline/battle/preview.py, preview_conditions.py, pipeline/calc/calc.mjs.

### D-614 · 2026-12-24 · A battler that moves or is hurt again survived the last hit
- **By:** claude (same live test: Explosion's damage was given to the foe's Tackle)
- **Scope:** general
- **Decision:** such a hit never ends at 0 HP. A drop that cannot be split is null; one split by a page in between or by a known residual amount is marked inferred. The move menu's own text is not a battle page.
- **Why:** with instant text a page is often read after the next drop. In 6000 simulated battles, wrong damage stated as fact fell from 1195 to 189 with late reads, and no KO or faint was lost.
- **Cost if wrong / revisit when:** a recoil read late can still take a later KO's damage.
- **Refs:** pipeline/battle/hits.py, hits_doubles.py, actor.py.

### D-620 · 2026-12-24 · YouTube videos from recordings replace streaming
- **By:** user (no streaming; long overlay recorded live; Shorts made after recording from the game area; edits in HyperFrames; one-command option); claude (the rest, user approved)
- **Scope:** milestone M7. Supersedes D-582 and the stream part of D-584.
- **Decision:** OBS records play with a redesigned 1920×1080 overlay in the picture; the recording is the long video's source. `uv run nuz short` cuts a moment out of a recording (game area only) and builds a HyperFrames project around it, with the run log replayed through the overlay's own reducers. The end card and the goodbye drop "next stream"; `--auto-stop` stops the OBS recording. Picking moments, voice-over, long edits and uploads stay outside this repo.
- **Why:** the user makes YouTube videos, not streams. The old overlay's 12-18 px text cannot be read on a phone, and it had no vertical form.
- **Alternatives:** draw the long overlay after recording too (re-render on a layout change, but slow for hours of video); export only a data file for Shorts (each layout rebuilt by hand).
- **Cost if wrong / revisit when:** the long overlay is baked in, so a layout fix does not reach old recordings. Rendering 1-4 hour videos in HyperFrames is untested.
- **Refs:** docs/superpowers/specs/2026-12-24-youtube-video-design.md, docs/superpowers/specs/2026-12-24-youtube-layouts.md. Ids D-609 to D-619 are left for a branch in progress that ends at D-608.

### D-621 · 2026-12-24 · Overlay icons are trimmed to their art; only real evolutions show
- **By:** claude
- **Scope:** general
- **Decision:** (1) The overlay serves each menu icon cropped to its non-transparent box, and the page draws it at the largest whole-number scale that fits. (2) A cancelled evolution (`decision: "cancel"`), or one with no `from` or `to`, makes no feed line. (3) Feed items carry `mon` (nickname, species, icon) for deaths, catches and evolutions. (4) The live server and the Shorts builder share `pipeline/ui/reduce.py`.
- **Why:** (1) Seaglass icons are 32×32 with small art; the designer's fixed 16×16 centre crop would have cut the feet of most (art ends at row 27 on 415 of 502; 77 are over 16 px). Trimming needs no per-ROM setting. (2) The feed said "evolved" for evolutions the player cancelled.
- **Cost if wrong / revisit when:** trimmed icons are cached until the server restarts, so re-extracted sprites need a restart.
- **Refs:** pipeline/ui/icons.py, pipeline/ui/reduce.py, pipeline/ui/view.py

### D-622 · 2026-12-24 · Shorts timeline rules
- **By:** claude
- **Scope:** milestone M7
- **Decision:** a Short's frames come from replaying the whole log through the overlay's reducers at the events' own times, with one frame per visible change. A death or badge banner holds 8 s and wins over the end card. A clock that steps back is clamped, so frames never reorder. The recording's start is its `creation_time` (or OBS's file name); `--offset` corrects drift.
- **Why:** state at a mid-battle start is only right when everything before it was replayed (3-5 s for a 17-27 thousand event log). On a real log a badge banner and the end card came 2.5 s apart and the card left 2 s later, a flicker in a short clip. On the 12-minute December recording the overlay lines sat 0.2-0.4 s from their logged times at five points.
- **Cost if wrong / revisit when:** drift over hours is unmeasured. Benched HP comes from the log's party snapshots and can lag (the live page also reads `state.json`).
- **Refs:** pipeline/shorts/timeline.py

### D-623 · 2026-12-24 · `nuz short` builds an editable project, not a video
- **By:** user (one command that builds a HyperFrames project), claude (details)
- **Scope:** milestone M7
- **Decision:** the command writes a HyperFrames project into the video folder (cropped clip with sound, timed overlay, fonts, trimmed icons) and never renders or publishes; the generated project has no "share" script. It is built in a temporary folder and renamed, never overwrites a project, and only reads the recording. A state shorter than 0.1 s is merged into the next. The run line keeps the finished episode's number until play moves on; a long story name shortens so the counts always show. A silent recording gets a silent track.
- **Why:** moments are picked and edited in HyperFrames, so parts must stay editable. One turn logs several events within milliseconds, which flashed for one or two frames. HyperFrames refuses to render a video marked as having sound without a track.
- **Cost if wrong / revisit when:** a recording with a wrong `creation_time` that still overlaps the run gives a shifted overlay with no warning; `--offset` corrects it. Pages are pinned to HyperFrames 0.10.63 and GSAP 3.15.0.
- **Refs:** pipeline/shorts/build.py, pipeline/shorts/page.py

### D-624 · 2026-12-24 · The overlay shows only numbers that belong to the mon on screen
- **By:** claude
- **Scope:** general
- **Decision:** from replays of a finished 9,392-event run:
  - A switch turn shows the incoming mon with the HP its own preview entry gives (`switch_ins`, matched by nickname), or "HP ?"; the old mon's moves and HP are never shown under the new name.
  - A death sets HP to 0 at once and holds it through later snapshots, until a `recovery`.
  - KO text becomes a label: "OHKO" when certain, "2HKO?" when not, nothing from 5HKO up.
  - The end card fits y 72-1008 with goodbyes of 82-651 characters: smaller type past 230, cut at a sentence or word end.
- **Why:** made-up sample data hid all of these, and every unit test passed. Real KO texts are sentences that pushed the move name out; the preview before a switch belongs to the mon that leaves; no log event sets a fallen mon's HP; a Center can heal a fallen mon that is not boxed yet. After a faint the game reorders the party, so a slot number can point at the wrong mon.
- **Cost if wrong / revisit when:** unnamed fallen mons are not held at 0, as they share a name with others of their species. Replay a finished run after any change to the reducers or the page.
- **Refs:** pipeline/ui/card.py, pipeline/ui/view.py, ui/src/panels/EndCard.svelte

### D-625 · 2026-12-24 · Story titles on the YouTube overlay and Shorts
- **By:** claude
- **Scope:** milestone M7
- **Decision:** the story title (D-606) shows on the new overlay header and on a Short's run line. A name over 11 characters uses the narrow text font there, and an ellipsis when it still does not fit; the counts beside it always show whole.
- **Why:** the pixel font fits about 12 letters in the header and 9 on a Short's run line.
- **Cost if wrong / revisit when:** a title of about 30 characters or more is still cut.
- **Refs:** ui/src/panels/Header.svelte, pipeline/shorts/page.py, pipeline/shorts/build.py

### D-626 · 2026-12-24 · Auto stop checks which recording is running
- **By:** claude
- **Scope:** milestone M7
- **Decision:** before stopping, auto stop reads OBS's record status. It stops only a recording that is active and at least as old as the 45 s delay; otherwise, or when the status cannot be read, it leaves OBS alone and prints one line. The guide says never to pause a recording.
- **Why:** a person can stop by hand while the end card is up and start the next file before the 45 s are over; that file would have been cut. A recording that runs too long can be trimmed, a cut one cannot be recovered. A pause shifts file time against the run log, so every later Short would be out of step.
- **Cost if wrong / revisit when:** only tried with a fake client; check once in a real OBS.
- **Refs:** pipeline/ui/obs.py

### D-627 · 2026-12-24 · The battle card works out which two mons a turn is about
- **By:** claude
- **Scope:** general
- **Decision:** the card names a foe by matching the end of the logged name with the opponent list's species, whatever the ROM puts before it and in any case. A turn's preview belongs to the two who were out when the last turn ended, so the foe is taken from the hit at the preview's HP, then from who was out, then from the hits; fallen mons and mons seen with another max HP are ruled out, and no match shows no foe. In doubles the preview's seats decide. After our mon faints the preview is still the old one, so the foe's HP comes from our last hit, or is hidden.
- **Why:** Heart & Soul writes "The opposing HOOTHOOT" where Seaglass writes "Foe Hoothoot", so no trainer's mon was shown there. The preview holds HP but not the foe's name. Over all local logs, forked runs included, 61 trainer turns showed a wrong foe and 245 a wrong own name; now none by the logs' own data. A separate check by another method: 0 wrong foes in 6,127 singles and 841 doubles trainer turns.
- **Cost if wrong / revisit when:** a switch logged as failed that did happen shows the old mon (1 turn found); Roar right after a switch names the mon it dragged in. A field in the turn event naming both mons would replace this inference.
- **Refs:** pipeline/ui/card.py

### D-628 · 2026-12-24 · A foe's HP after an unreadable hit is hidden
- **By:** claude
- **Scope:** general
- **Decision:** when our mon faints and the same foe stays in, a last hit with no `hp_after` hides the foe's HP on the next card. With no hit on it, the preview's HP stays.
- **Why:** the hit log leaves `hp_after` empty when a drop cannot be split between hits; the old value would have looked current.
- **Cost if wrong / revisit when:** a voluntary switch where both sides are back at exactly the HP of the last preview is read as one after a faint; never seen in 22,636 logged turns. Tying it to the `death` event would settle it.
- **Refs:** pipeline/ui/card.py

### D-629 · 2026-12-24 · The battle card shows a turn when it is decided, not when it is over
- **By:** claude (first test recording in a real OBS)
- **Scope:** general
- **Decision:**
  - A `decision` for a battle turn or a catch shows the card at once: moves, chosen action, reason, both mons. The `turn` then computes the card as before, from the card that stood before the decision.
  - The opening turn's `preview_after` gives both mons' HP before the first move.
  - Nicknames also come from `gift`, `catch` and `nickname` events.
  - An encounter with verdict `area_used` never replaces the one recorded for its area.
- **Why:** the `turn` event is logged when the turn has played, a median of 16 s after the decision, so the numbers came late and a battle's last turn showed for about 0.1 s. In 4,529 of 4,529 logged pairs both events hold the same preview. A starter was named by its species until the party first changed. Most logged encounters are `area_used` and each one hid the area's catch.
- **Cost if wrong / revisit when:** between turns the HP is that of the last decision until the next one. In doubles the decision can show the other of the two foes than its turn does, or our mon that is about to leave. After our faint, our mon is hidden until the replacement's turn. Over 79 local logs no singles decision showed another foe than its turn.
- **Refs:** pipeline/ui/card.py

### D-630 · 2026-12-26 · Two diagrams explain the project, in the README
- **By:** user (asked for both diagrams and for them in the README)
- **Scope:** general
- **Decision:** `docs/diagrams/` holds a concept loop for non-tech readers and a nine-box architecture diagram, each as an HTML source and a PNG. The README opens with both PNGs.
- **Why:** GitHub does not render an HTML file inside a README, so the README shows PNG exports. The concept is a loop at the user's choice.
- **Alternatives:** SVG in the README (GitHub blocks the web fonts, so the text would change); a numbered-steps concept diagram.
- **Cost if wrong / revisit when:** the PNGs go stale when the HTML or the system changes: export again. The architecture diagram merges parts to stay at nine boxes (the controller and operator are not drawn).
- **Refs:** docs/diagrams/, README.md

### D-615 · 2026-12-24 · A faint page the text skipped is read from HP, for both sides
- **By:** claude (first stretch of a real Heart & Soul run: three clean wild KOs ended `outcome_unknown`)
- **Scope:** general
- **Decision:** when a single battle ends and the last page's RAM shows a battler at 0 HP after a hit this turn (or by its own move), its missing `ko` / `faint` event is logged with `basis: "hp"`; a wild foe that fell so makes the outcome `won`. Off in doubles and with an unreadable party slot. The tracker keeps the last closed hit per target side, so our recoil or Life Orb page no longer hides the KO.
- **Why:** fast battles with instant text go straight from the hit to the exp page. An unlogged faint of ours would be an unlogged death. The exp text is no evidence: a catch prints it too.
- **Cost if wrong / revisit when:** with no page read after the hit the outcome stays unknown. When both faints are unread, ours is logged first whatever the game's order. Our unread faint is not added when the battle ends as ran, fled or caught.
- **Refs:** pipeline/battle/hits.py, actor.py, tests/test_actor.py, tests/test_rules_wiring.py

### D-616 · 2026-12-24 · Numbers sent as text, empty encounter slots and a badge note the player cannot need
- **By:** claude (first two stretches of a real Heart & Soul run)
- **Scope:** general
- **Decision:**
  - A digits-only text (0-9) that is nobody's nickname is the index it writes, wherever a tool takes an index or a name.
  - A species 0 slot is no encounter. The tools drop such slots when they load the tables; the extracted files keep them. Where a map has no table for a method, no encounter is at stake: no `encounter_at_risk` stop. A method the rules do not know keeps the stop, and every rod name counts as `rod`.
  - The note on unmodelled Gen 3 badge boosts is hidden when the badges are read and none is owned.
- **Why:** `use_item(slot=0)` was refused twice because the number came as "0". Towns listed "??????????" as an open encounter. The filter is not in the extraction, since areas are ordered by wild levels, these fake ones included.
- **Cost if wrong / revisit when:** a wrongly missing table would drop the stop that protects an area's one encounter; a test checks every real table of three ROMs. With 1 or 2 badges the badge note still shows, though it covers only later badges.
- **Refs:** pipeline/state/slots.py, pipeline/nuzlocke/engine.py, pipeline/rom/extract/encounters.py, pipeline/battle/preview.py

### D-617 · 2026-12-24 · What a hit's missing page leaves open, held item swaps, and shops stocked by badge count
- **By:** claude (third stretch of the real Heart & Soul run)
- **Scope:** general; the shop part is for ROMs whose clerks run `pokemart NULL` (rom:pokemon-hns-79ee6df0)
- **Decision:**
  - When no effectiveness page was read, "normal" is logged only where the ROM's type chart says 1x too. Otherwise the chart's word, or null, with "effectiveness" in `unknown`.
  - `give_item` to a holder turns the "already holding" page and answers the swap question yes; the old item goes to the bag.
  - The extraction finds the stock tables by badge count by their shape and lists one shop per badge count, with only the items every found table sells.
  - A `not_sold_here` answer says that the known stock lists do not have the item, and that stock can change with the story.
- **Why:** two super effective hits were logged as normal, a swap ended in `menu_desync`, and Cherrygrove's clerk was said not to sell Poké Balls while he did.
- **Cost if wrong / revisit when:** a type changed in battle can be inferred wrong. A save setting picks the shop table and is not read, so four items are left out. The swap is not checked live.
- **Refs:** pipeline/battle/hits.py, pipeline/exec/items.py, pipeline/exec/mart.py, pipeline/rom/extract/scan.py

### D-618 · 2026-12-24 · Badge-count shops count the badges held, and a doubtful table claims nothing
- **By:** claude (tests of D-617; supersedes its flag-based shop conditions)
- **Scope:** general
- **Decision:** a shop event of a badge-count table carries `badges: n` (8 means 8 or more), compared with the number of badges held; `when` keeps only the script's own checks. A pointer row longer than nine is a table only when the ROM points to exactly one possible start, else no table is claimed. `find_item` shows `badges_needed`.
- **Why:** the game counts badges in any order; written as flag checks, a run that skips a gym got too small a stock. One more pointer in front would have shifted every level.
- **Cost if wrong / revisit when:** a row of exactly nine is accepted without checking that code points to it.
- **Refs:** pipeline/rom/extract/scan.py, items.py, pipeline/exec/mart.py, pipeline/nuzlocke/lookups.py

### D-619 · 2026-12-24 · What the battle tools do not know is null, and a move they cannot use is no threat
- **By:** claude (first gym of the real Heart & Soul run, then a separate tester's ten bugs)
- **Scope:** general
- **Decision:**
  - A move that took no HP with no page that says why has `missed: null`. In singles, a move whose "used" page was lost is recorded from the one move whose PP dropped since the menu (`move_source: "pp"`), and the result tells it in `unread`. After a Spite nothing is named.
  - A damage number that may hold another change (a berry's heal, the target's own HP cost, Life Orb, end of turn) is null, not a net number. A hit above its preview row's non-crit maximum with no crit page has `crit: null`.
  - Our Rollout / Ice Ball / Fury Cutter rows show the very next use. RAM's lock decides the chain over the text; a foe that is locked in with no known count is shown at the chain's top.
  - A foe move at a known 0 PP is `blocked`. A foe with no move left to use gets a Struggle row and `foe_struggle`, in doubles too. `goes_first_why` names the priority move behind it.
  - The level cap warning comes once per result. It stops for members at the cap once the game was read to give such a member 0 EXP (rule_note `exp_stops_at_cap`, folded back after a restart); a later EXP gain there withdraws it. A soft cap is never evidence.
- **Why:** misses were logged as hits, a berry's heal was hidden in a net damage, the preview understated Rollout, and a warning the ROM makes pointless came every turn.
- **Cost if wrong / revisit when:** more nulls than needed: a harmless foe status move also hides our lost move's damage. In doubles a move whose "used" page is lost is still not reported.
- **Refs:** pipeline/battle/actor.py, hits.py, preview.py, preview_doubles.py, power_rules.py, condition_rules.py, pipeline/nuzlocke/engine.py

### D-630 · 2026-12-24 · Script lists, full-party catches, PP-only heals and phone calls are read as what they are
- **By:** claude (first gym of the real Heart & Soul run)
- **Scope:** general; the list and phone reads are for engines with `sFirstTextPrinter` (expansion 1.15)
- **Decision:**
  - A script's list is told from the START menu by its window height (2 tiles an entry; the START menu has 2 more). Dynamic lists are read from `gTasks` with their names. A list whose names cannot be read says so.
  - "Add X to your party?" is the prompt `add_to_party`. After yes the player picks who goes to the PC with `press_buttons`; no tool does it, since one A sends that Pokémon at once.
  - A catch that is only seen in the party does not end the battle in the log: the battle ends with the actor's own end or on the field. This replaces the earlier rule from the tides-04 case, which stays for a finished `nickname`.
  - `heal_at_center` counts a PP rise as healed, and says "unknown" where nothing could show a heal.
  - A phone call's text is read on 1.15's linked-list printers. `dialogue` with no message carries a note.
- **Why:** a choice was reported as the START menu with the advice to press B, a catch lost its nickname in the log, a real heal was called a failure, and calls had no text.
- **Cost if wrong / revisit when:** "Add X" is a fixed English pattern until the extraction carries that string. The offsets come from source and save states and are not checked live.
- **Refs:** pipeline/exec/menus.py, field.py, naming.py, dialogue.py, pipeline/state/reader.py, pipeline/battle/screen.py, texts.py, pipeline/run/recorder.py

### D-631 · 2026-12-24 · Shorter menu waits, and a second press only after the first can no longer land
- **By:** claude (candies took 13 minutes of the first recording; a separate tester found the late-screen cases)
- **Scope:** general
- **Decision:**
  - A menu press ends its wait as soon as the screen shows its effect, instead of a fixed number of frames. A text page is turned as soon as its printer waits.
  - A press is repeated only after the whole wait; after a repeat, the same time passes again before the cursor is read (`press_once`). `pipeline/battle/learn.py` follows the same rule inline, since its presses are counted per call.
  - `use_item(count=n)` is n single uses in one call: each is checked against the rules and logged on its own, and the first that is not a plain `used` stops it (`used`, `stopped`).
- **Why:** a screen about a second late took a second press: a candy went to the wrong Pokémon, a No became a Yes, and in battle the wrong move could be forgotten.
- **Cost if wrong / revisit when:** a menu that is late on every press now fails instead of guessing. `field_learn_move(None)` on an open forget screen can still press B twice, about 180 frames apart; nothing is lost there. The palette settles stay fixed waits.
- **Refs:** pipeline/exec/menus.py, items.py, pc.py, naming.py, pipeline/battle/learn.py, pipeline/mcp_server.py

### D-632 · 2026-12-25 · RAM says whether a turn was played, whether Rollout is locked, and what a status move did
- **By:** claude (live check of D-615 to D-631 on a Heart & Soul test run, then a separate tester)
- **Scope:** general; `status2` confirmed by layout and `rolloutTimer` are for engines with their own layout file (expansion 1.15.2)
- **Decision:**
  - A turn counts as played when a "used" page was read, or when PP fell or HP or a battler changed since the action menu. An open move menu is then closed with B; its text is never battle text and never gets an A.
  - An inferred `status2` offset is confirmed when personality, status1, status2 and otId all sit where the engine's struct has them. Seaglass and Emerald stay unconfirmed.
  - `rolloutTimer` gives the chain count. Without it a foe's locked Rollout counts one more use, and ours shows its lowest power.
  - Status moves carry `result` landed / failed. It is left out when anything else in that turn can explain the change; in doubles RAM alone gives none. A "But it failed!" that two moves could own goes to neither.
  - Evidence for `exp_stops_at_cap` is also a KO with the team Exp. Share on, where a member at the cap kept its EXP and one that never fought gained some. The ledger tracks who may have fought; unknown means no evidence.
- **Why:** a played turn came back as `menu_desync` with no hits, and the preview promised a sure KO with Rollout at x8 when the hit was x2.
- **Cost if wrong / revisit when:** no save had confusion, wrap, Substitute or a Rollout lock active; those bits rest on compiling the header. Page checks for abilities and items are English only.
- **Refs:** pipeline/battle/actor.py, hits.py, state.py, conditions.py, preview.py, pipeline/nuzlocke/engine.py, ledger.py

### D-633 · 2026-12-25 · Item names are made canonical at the tool boundary, and a party in motion says so
- **By:** claude (same live check)
- **Scope:** general
- **Decision:**
  - A typed item becomes the ROM's own name before the rules, the log and the tool see it: accents, case and spaces are ignored, and two possible items are never guessed between. Bans compare the same way. Nickname uniqueness stays exact.
  - Filled party slots past the game's count belong to the party when their trainer id is the player's. A gap, or a member that cannot be told from a partner's, gives `party_note`.
  - A living member the game itself puts in a box is logged as `pc_deposit`, with a `why`.
  - The learn packet is built from the read at the question, and carries the level cap.
  - The PokéNav / Pokégear and a shop's BUY list are named screens with a note. No tool reads a call made from the Pokégear: its window stays open after the call.
  - D-177: the help text was wrong, not the code. `find_encounter` and `fish` refuse only when the unusable gift leads.
- **Why:** "Poke Ball" was unknown, half the party vanished for a moment in a swap, and the one sent away was never logged as boxed.
- **Cost if wrong / revisit when:** 6478 save states read the same party as before; a swap in progress is only tested with fakes. With a count of 3 or less a traded member and a partner's Pokémon look the same, and nothing is said.
- **Refs:** pipeline/names.py, pipeline/mcp_server.py, pipeline/state/reader.py, pipeline/run/recorder.py, pipeline/nuzlocke/rules.py, pipeline/guide.py

### D-634 · 2026-12-25 · A second sleep in one turn counts as landed, and a failed escape is counted where it is shown
- **By:** claude (second live check on a Heart & Soul test run, then separate testers)
- **Scope:** general; `exp_gen`, `exp_cap.setting_max` and `playerTrainerId` are recorded for rom:pokemon-hns-79ee6df0
- **Decision:**
  - The sleep count only falls while a Pokémon sleeps. A higher count after a sleep move means it woke and was put to sleep again: `landed`. A changed item or a curing ability makes an unchanged status unknown, never `failed`.
  - A read "But it failed!" page is judged against the target as it was at that page, not at the end of the turn. A lone "woke up" or "fast asleep" page is no result page.
  - A RUN counts as played with more than one page, the game's own "couldn't get away", or PP or HP that changed. It is counted before the preview of the same result.
  - Without evidence the cap warning says it is not known whether the game stops exp at the cap. The first evidence is told once, also when it was read inside `grind` or `travel_to`. A first reading that exp does not stop is logged too.
  - The over-cap bound uses the ROM's own exp facts from its profile. A foe that can transform counts as the highest yield it can copy; unread battlers count the whole team. An exp setting we do not read counts at its highest.
- **Why:** a Hypnosis that landed was logged as failed (2 of 2), escape tries stayed at 0, and a bound of 5748 exp stood against a real gain of 144.
- **Cost if wrong / revisit when:** the second sleep was replayed from logged turns, the escape count was seen live. `boss_exp` does not count a boss's Ditto as transformed. The "Less Escapes" setting has other odds and is not read. Older engines print one text for a refused and a failed escape.
- **Refs:** pipeline/battle/hits.py, actor.py, state.py, pipeline/nuzlocke/engine.py, pipeline/exec/grind.py, pipeline/run/recorder.py, roms/pokemon-hns-79ee6df0/profile.json

### D-635 · 2026-12-25 · A goal that closes an open shop reads the field again, and the PC menu is named from the ROM's code
- **By:** claude (same live check)
- **Scope:** general; `pc_menu` question and entries for rom:pokemon-hns-79ee6df0
- **Decision:**
  - After closing a shop left open by hand, a goal waits for the field, reads the state again and goes on. `steps` counts those presses, results carry `closed_shop`, and hints say the shop was closed first. A bridge failure during the closing is backed out with the shop's driver.
  - The PC menu's question and entries come from the profile (`PCStorage.pc_menu`), read from the ROM's code. An unknown entry count or another ROM says the names cannot be read.
  - "<name>'s PC" as the last string built tells the PC menu from the storage main menu, since with HALL OF FAME both have 5 entries.
  - A locked field gives the same texts as `get_state` for the START menu, a call, or a lock without a message.
- **Why:** `buy` with the list open refused on its own stale read and said "nothing pressed" after pressing B; the PC tools would stop working once HALL OF FAME is listed.
- **Cost if wrong / revisit when:** seen live with 4 entries, both the names and the storage menu's own text. The 5-entry menu comes from the ROM's code only. After two bridge failures in a row a hint can still say too little about the B presses.
- **Refs:** pipeline/exec/items.py, menus.py, mart.py, pc.py, executor.py, pipeline/state/reader.py, pipeline/rom/discover/pc_storage.py

### D-636 · 2026-12-25 · A counted item use keeps the menu open only on a ROM known to support it
- **By:** user (one by one is the right universal behaviour), claude (the gated path; a separate tester, two rounds)
- **Scope:** general; the fact is per ROM and set for none yet
- **Decision:**
  - `use_item(count=n)` closes and reopens the menus for every use, as in D-631. A ROM whose profile has `mechanics.item_use_row` ({screen: "party_menu", texts, evidence}) stays on the party screen between uses.
  - Before each next use it reads the screen, its question, the item under the bag cursor and the Pokémon. Anything else: close and reopen. Rules are checked and events logged for each use as before.
  - A row that stops closes the menu, or says that it could not. A battle and a learn question get no B.
- **Why:** each Rare Candy took about 25 s, most of it closing and reopening menus, but not every game stays on that screen after a use.
- **Cost if wrong / revisit when:** run only on fakes so far; the fact is set for a ROM after a live check. A gift or newcomer seen in a row that ends early is judged at the next tool call. A profile edited during a row stops it.
- **Refs:** pipeline/exec/items.py (`row_texts`, `_row_open`, `end_row`), pipeline/mcp_server.py, pipeline/run/recorder.py, tests/test_use_item.py

### D-637 · 2026-12-25 · Under pytest there is no real active run
- **By:** claude
- **Scope:** general
- **Decision:** `active_run()` returns None for the real `.nuz/session.json` while pytest's environment variables are set. Tests that patch the session file work as before.
- **Why:** a scratch test outside `tests/` missed the throwaway run of `tests/conftest.py` and wrote 19 fake events into the run being played.
- **Cost if wrong / revisit when:** a plain Python script that imports the server still sees the real run, and a test that opens a run folder by path can still write there.
- **Refs:** pipeline/run/context.py, tests/test_run_context.py

### D-638 · 2026-12-25 · Heart & Soul keeps the party screen open between counted uses
- **By:** claude (live check on a test run, after the user's ruling in D-636)
- **Scope:** rom:pokemon-hns-79ee6df0
- **Decision:** `mechanics.item_use_row` is set for this ROM: after a use the party screen asks "Choose a POKéMON." or "Choose POKéMON or CANCEL." while the item is left.
- **Why:** read in the engine source at the ROM's version and seen live: the second candy took about 500 frames, against about 1,470 one by one. A learn question stopped the row with the prompt open, the level cap stopped it in the overworld.
- **Cost if wrong / revisit when:** seen with Rare Candy only. Using up the last one without a learn question, and healing items in a row, were not seen live; an unknown screen falls back to closing and reopening.
- **Refs:** roms/pokemon-hns-79ee6df0/profile.json

### D-639 · 2026-12-25 · The Bug-Catching Contest uses the National Park's encounter, first wild Pokémon only
- **By:** user
- **Scope:** rom:pokemon-hns-79ee6df0
- **Decision:** in the contest the first wild Pokémon met is the National Park's one chance, as in any area. No searching on for a better one, although the game suspends its own one-catch rule there (`IsNuzlockeCaptureSuspended`, src/nuzlocke.c).
- **Why:** the user keeps the strict rule. "Meet several, keep one" was offered (10% for Scyther or Pinsir at each meeting) and turned down.
- **Cost if wrong / revisit when:** the tools' area rule should already say this, but it was not checked that the contest map counts as the same area as the park. The Safari Zone, where the game suspends its rule too, is still to be ruled.
- **Refs:** none

### D-640 · 2026-12-26 · Walks hold the direction over safe straight stretches
- **By:** user (asked for smoother, faster walking and agreed to the approach), claude (design, live check on a test run)
- **Scope:** general; rom:pokemon-hns-79ee6df0 (the landing byte)
- **Decision:** `walk_to`, and every trip built on it, holds the direction once over up to 12 straight plain tiles: (n - 1) x 8 + 6 frames, 8 being a run step, the fastest a player on foot moves. A runner lands on the last tile, a walker short of it, nobody past it. Anything a check could stop for keeps one tap per tile: encounter tiles, tiles unbeaten trainers can see (also with `fight_trainers`), step triggers, doors, forced movement, other elevation, tiles next to a moving object, gate rooms, bikes, surfing, a poisoned party. Floor is judged by a list of allowed behaviours. Only a tap may record a bump. `step` stays one tap per tile. Heart & Soul gets `PlayerAvatar.tile_transition_off` = 3, so a press is followed by the wait it needs instead of a fixed one.
- **Why:** taps with a check between them took 27 frames a tile in the real run and looked jerky in the video. The rule needs no knowledge of the running state, so D-165's "exact whatever the run state is" still holds.
- **Cost if wrong / revisit when:** live, running, on foot: holds for 1 to 5 tiles moved exactly that many; a town route took 12 frames a tile against 15 with taps and the new byte (22 before); about 380 tiles between Ecruteak and Goldenrod without an overshoot or a bump; a phone call in mid-stretch and a trainer's view stopped it as before. A held press that lands further than its tiles is reported as `overshot`, on the plan or off it. `steps` counts 1 for a press in which the map changed. Not seen live: walking pace, an Egg hatching in mid-stretch, Seaglass and Emerald. An `overshot` result would mean a step faster than 8 frames.
- **Refs:** pipeline/exec/executor.py, pipeline/exec/field.py, pipeline/world/behaviors.py, roms/pokemon-hns-79ee6df0/profile.json, tests/test_running.py

### D-641 · 2026-12-26 · The preview tells a Ghost's Curse and a Pursuit on our switch; a hit on the one that left is read from the party
- **By:** claude (seen live in Morty's gym on Heart & Soul)
- **Scope:** general
- **Decision:** (1) Curse by a user that is a Ghost now (its current types) is no stat move anywhere: the row says it costs half the user's max HP and takes 1/4 of the target's every turn until it switches out, and a foe's gives a warning before it lands. (2) A foe's usable Pursuit gets `if_you_switch` (its doubled numbers) and a warning; left out for a partner's Pokémon, which we cannot switch, and in `switch_ins`. (3) A damaging move after which our Pokémon left the seat takes `hp_after` and damage from that Pokémon's own party slot; later pages about the seat never touch that record. It stays null for a foe, the partner's, a shared personality (Ninjask and Shedinja), 0 HP and Regenerator; with an unread ability the damage is marked unknown. (4) A Pokémon that faints right after coming in, with the page of its cause unread, gets "cause unknown", not the move that hit the one before it.
- **Why:** the preview showed Curse as +1 Attack and Defense, so nothing warned of the drain, and Pursuit's double hit on a switch (34 and 28 damage) was reported as null. An independent tester found the wrong numbers and causes in (3) and (4) before the commit; a wrong number is worse than null.
- **Cost if wrong / revisit when:** not seen live yet. That the party slot holds the HP before the "Go! X!" page is read from the game's source (hns src/battle_script_commands.c:1831, src/battle_controllers.c:2308), not measured. Known gap: a move without a Pokémon target (Swords Dance) whose page was read can still be named for a faint with an unread cause in the same turn. In a partner battle the Curse warning says "your X" for the partner's Pokémon, as other warnings do.
- **Refs:** pipeline/battle/mechanics.py, preview.py, preview_doubles.py, hits.py, hits_doubles.py, actor.py, pipeline/run/check_log.py, tests/test_preview.py, tests/test_hits.py, tests/test_hits_doubles.py, tests/test_ko_attribution.py

### D-642 · 2026-12-26 · The overlay's text box carries the story's narrator
- **By:** user (seen on the first public stream)
- **Scope:** general
- **Decision:** a story's entry in `roms/<id>/stories.yaml` may have `narrator:`; the overlay's text box and the end card's goodbye show that name, "Claude" without it. The episode number stays badges + 1: one episode per badge, however many recordings it takes.
- **Why:** the label was hard-coded, so a story told by a character was signed "Claude". The file is git-ignored, so no story's names reach tracked files.
- **Cost if wrong / revisit when:** the server reads the file only at its start. Shorts still say "Claude" (`SPEAKER` in pipeline/shorts/page.py); give them the same key when a Short is made for such a story.
- **Refs:** pipeline/run/context.py, pipeline/ui/view.py, pipeline/ui/server.py, ui/src/panels/VoiceBox.svelte, ui/src/panels/EndCard.svelte, tests/test_ui_view.py

### D-643 · 2026-12-26 · A remembered screen ends by its own length, and in doubt the preview takes the worse case
- **By:** claude (reported by a player agent, fix agreed by the user)
- **Scope:** general
- **Decision:** screens, Tailwind, Safeguard, Mist and Trick Room are remembered from battle text. They now end when their longest length has passed, without waiting for the end line. Between the shortest and the longest length (5 and 8 for a screen) the preview takes our side's as over and the foe's as still up, and says so in `screens_may_be_over`. Weather and terrain are never ended by the count, since an ability's weather may have no end; past their shortest length they may also be none, unless that turn's upkeep line was read. Turns left that cannot be known read "unknown".
- **Why:** on Heart & Soul the page "Reflect wore off" was not read, so Reflect of turn 5 was still counted on turn 17 and foe physical damage showed at about half: a likely KO read as 60 to 72%.
- **Cost if wrong / revisit when:** our own Light Clay screen counts as over for its last 3 turns. While a foe's screen is in doubt our damage shows low, which matters when a wild Pokemon must not be KO'd; the note says so. The missed pages remain: reading the side timers from RAM would be the lasting cure, but their addresses need live verification. No live check yet.
- **Refs:** pipeline/battle/field.py, pipeline/battle/conditions.py, pipeline/battle/preview.py, pipeline/battle/actor.py, tests/test_field_tracker.py, tests/test_conditions_preview.py, tests/test_preview_doubles.py

### D-644 · 2026-12-27 · The party submenu's field moves are named from gFieldMoveInfo on 1.15.2
- **By:** claude (seen live on Heart & Soul, fix agreed by the user)
- **Scope:** general; expansion 1.15.2 on
- **Decision:** when the old sFieldMoves list is not in the ROM once, unchanged, the menu reader names field-move entries from gFieldMoveInfo, by the entry's index. The run found must start with Cut and hold at least the layout's `count` entries; otherwise the entries stay `<field move>`. `fly` needed no change: it already takes an entry named Fly.
- **Why:** this game lists an HM move for a Pokémon that can learn it, with the HM in the bag. `fly` could match entries only to moves the Pokémon knows, so it failed `entry_not_found` with FLY on the screen.
- **Cost if wrong / revisit when:** checked against the ROM file, not live yet. A hack that puts a new move before Cut with a NULL function pointer would shift every name by one (none seen); requiring the table's address as a literal in the ROM would close that. `unlearned_hm_use` is still undiscovered for Heart & Soul: `nuz discover --only hm_unlearned` on a test run can now decide it.
- **Refs:** pipeline/exec/menus.py, pipeline/rom/field_moves.py, tests/test_menus.py, tests/test_field_moves.py, tests/test_fly.py

### D-645 · 2026-12-27 · recap and boss_info show the level cap in force
- **By:** claude (seen live on Heart & Soul, fix agreed by the user)
- **Scope:** general
- **Decision:** `recap` takes the owned badge numbers from state.json when the list is as long as the log's confirmed badge count, so its cap and next boss follow D-539 as `next_boss` does. `boss_info` keeps `cap` (the boss's own segment cap) and adds `level_cap`, the one in force, once at the top.
- **Why:** with badges won in a free order, `recap` named another leader and a cap of 36 while the other tools said 33, and `boss_info` showed only the boss's own 36.
- **Cost if wrong / revisit when:** without a reachable emulator `boss_info`, `species_info` and `next_boss` still know only the badge count and fall back to badge-flag order. Passing state.json's `badge_numbers` in `_lookup_env` would cure that; not needed in live play. The tool docstrings are now at their size limit.
- **Refs:** pipeline/run/recap.py, pipeline/nuzlocke/lookups.py, pipeline/mcp_server.py, pipeline/guide.py, tests/test_recap.py, tests/test_lookups.py

### D-646 · 2026-12-27 · Battles beside a partner are unlocked after a live check; a loss there is logged as a loss
- **By:** claude (the live check and the unlock agreed by the user; the loss ruling is claude's, put to the user)
- **Scope:** general; rom:pokemon-hns-79ee6df0 (live-checked there, expansion 1.15.2)
- **Decision:** (1) `PARTNER_BATTLES_SUPPORTED` and its refusals are gone; wild double battles stay refused. (2) `gMain.inBattle` (0x03006011, mask 0x02) is in the Heart & Soul profile: without it the open party menu of any battle was read in the menu's order, so slot numbers were wrong. (3) The partner's Pokémon are told by one rule, `seats.partner_slots`: slots 3 to 5 less what the run owns, and by the ledger alone when the order is the menu's. They carry `partner: true`, have no standing, are refused as the partner's and never as dead, and are left out of the overlay. (4) Beside a partner all six slots are read: with fewer than three picked the party count stops at the first empty slot. (5) The byte before the menu cursor (`menuType`) names the pick-who-fights screen and the line-up, which closes by itself. (6) The game's loss text beside a partner is `lost` and ends the run. This supersedes the `unknown` / `partner_loss_text` part of D-155; that all of ours fainted is no loss while the partner fights on, and that the partner's win counts as won, stay as ruled in D-152.
- **Why:** played on a separate copy of the game with one, two and three picked, to wins and to a loss. The loss text is printed only once the partner has none left either, and a white-out follows; `outcome_unknown` left a lost run open.
- **Cost if wrong / revisit when:** on such a loss the healthy members that were not picked are logged as deaths too, as in any lost battle under `run_ends`; the run is over either way. In that loss this game's own Nuzlocke mode put a boxed Pokémon in the place of an un-picked member. Predicted exp is up to twice the paid one there, as the partner takes a share. `check-log` during a partner battle reports the partner's Pokémon as out of step with the cast. An order with a bad `pos` still gets a hint that names "right". emerald-us has no `gMain.inBattle`: `nuz discover emerald-us --only battle_flag`.
- **Refs:** pipeline/battle/seats.py, actor.py, doubles.py, choose_party.py, orders.py, pipeline/state/reader.py, pipeline/nuzlocke/engine.py, pipeline/run/recorder.py, roms/pokemon-hns-79ee6df0/profile.json, tests/test_team_order.py, tests/test_partner_battle.py

### D-647 · 2026-12-27 · Battle text is watched every 2 frames while a key is pressed or a wait runs
- **By:** claude (found in the live check of D-646)
- **Scope:** general
- **Decision:** `BattleActor` presses and waits through `EmuClient.watch`: one bridge batch that also reads the battle's memory every 2 frames. Each page is judged with the memory of its own frame. What proves that a turn was played is a page read since the order or a moved turn counter, so a very short turn is no longer "not taken". Where a page is still missed, a battler read alive and now at 0 HP gives its KO or faint once, with `basis: "hp"`; a change on the attacker's ally counts only when the move can reach it. Text of at most 16 characters without end punctuation is dropped as a drawing label.
- **Why:** with instant text a page lives 4 to 20 frames, and one A with its release was 24 frames without a read: 7 of 50 pages were lost, against 0 of 151 now, at the same turn time. In the real run's log 66 of 699 single-battle moves had been named from PP because their page was never read.
- **Cost if wrong / revisit when:** a page that lives 4 frames could still fall between two batches (gaps of 0 to 4 frames, none seen). If the buffer kept the text from before the order through more than one press, that text would count as the turn (strict xfail tests; the action menu overwrites it in this game). Turns played with `press_buttons` are not watched. The label rule could drop a short trainer line that ends in "♪" or a quote on another ROM; none of Heart & Soul's 3,250 texts does.
- **Refs:** pipeline/emu/client.py, pipeline/battle/watch.py, actor.py, doubles.py, hits.py, hits_doubles.py, tests/test_battle_watch.py

### D-648 · 2026-12-27 · The game's exp setting is read, not taken at its highest
- **By:** claude (seen live on Heart & Soul, the look at it agreed by the user)
- **Scope:** general; rom:pokemon-hns-79ee6df0
- **Decision:** a profile may have `gSaveblock3.expSetting` with `mechanics.exp_cap.setting_factors`; the exp estimates use the factor read now, and `setting_max` (D-634) only when it cannot be read.
- **Why:** this run plays at x1 and every prediction was double, with cap warnings for Pokémon that would not pass it. 153 of the 157 gains above 0 in the run's log fit the formula exactly and the other 4 were lower; a live KO was predicted 114 and paid 114.
- **Cost if wrong / revisit when:** x1.5, x2 and x0 rest on the ROM's code, not on a save state. At x0 a "gained 0 Exp." page is taken as proof that exp stops at the cap, and that note stays after the setting goes back: `_exp_stop_seen` should ignore x0 if anyone plays so.
- **Refs:** pipeline/state/reader.py, pipeline/exec/grind.py, pipeline/nuzlocke/engine.py, roms/pokemon-hns-79ee6df0/profile.json, tests/test_grind.py, tests/test_reader.py

### D-649 · 2026-12-27 · A tap while surfing is held 3 frames
- **By:** claude (seen live on Heart & Soul, the look at it agreed by the user)
- **Scope:** general
- **Decision:** while the avatar's surfing flag is set, a one-tile tap is 3 frames held and 6 released, not 6 and 3. On foot, on a bike and with the flag unread nothing changes; surfing still goes one tap per tile (D-640).
- **Why:** this game surfs at 4 frames a tile (upstream 8), so a 6-frame hold moved two tiles and nearly every press ended `overshot`. Three frames is one tile at either speed. Live: 67 steps on water with corners without an overshoot.
- **Cost if wrong / revisit when:** a bike faster than 6 frames a tile would overshoot in the same way.
- **Refs:** pipeline/exec/executor.py, tests/test_running.py

### D-650 · 2026-12-27 · Hidden items are unpacked from 1.15's bit fields
- **By:** claude (found through a "hidden None" in a walk result)
- **Scope:** general; expansion 1.15 on; rom:pokemon-hns-79ee6df0
- **Decision:** a hidden item event whose top byte is set is read as item (11 bits), id (13), quantity (7), underfoot (1); otherwise as the two old 16-bit fields. The hidden items in Heart & Soul's `script_events.json`, `areas.json` and `items.json` are re-extracted.
- **Why:** 141 of its 144 hidden items had no name, the other 3 a wrong one, and every flag was wrong, so a taken one could not be told.
- **Cost if wrong / revisit when:** an old-layout ROM with hidden-item ids of 256 or more would be misread (highest seen: 111).
- **Refs:** pipeline/rom/extract/scan.py, pipeline/exec/travel.py, tests/test_extract_scan.py

### D-651 · 2026-12-27 · Code is tested on a second copy of the game while a real run stays open
- **By:** claude (agreed by the user)
- **Scope:** general
- **Decision:** a separate git worktree with a copy of the ROM folder, its own `NUZ_BRIDGE_PORT` and a test run started from a copy of the real run's battery save. The session file, the emulator that `stop.sh` ends and the battery save are all per checkout, so the real game, its window and its log are not touched. Live results: `fly` works (closes the open check of D-644); the item, `learn_move` and static-Pokémon fixes made on the way were seen there too.
- **Why:** restarting the real emulator breaks the recording and needs the user at the machine.
- **Cost if wrong / revisit when:** the `nuz` MCP server always drives the real game: a test copy must be driven by a script that checks the run id and the port first.
- **Refs:** pipeline/launch/launch.py

### D-652 · 2026-12-27 · A loss beside a partner ends the run
- **By:** user
- **Scope:** general
- **Decision:** when the game reports a loss in a battle beside a partner, the run is logged as lost at once, like any other lost battle. Confirms that part of D-646; no code change.
- **Why:** the user: "a loss beside a partner would still count as run ending". Replaces the older plan's rule that such a loss is raised with the user and not logged.
- **Cost if wrong / revisit when:** a game that scripts a partner battle to be lost and lets the story go on would end the run wrongly.
- **Refs:** D-646, docs/superpowers/plans/2026-11-20-double-battles.md, tests/test_partner_battle.py

### D-653 · 2026-12-28 · Every team of a boss is shown in full, in every lookup
- **By:** user (the ruling of D-278 and D-288, repeated after a live miss; the fix approved), claude (the change)
- **Scope:** general; rom:pokemon-hns-79ee6df0
- **Decision:** `boss_info` (by name and by id), `next_boss` and the "several match" answers give every team of the name in full. The upcoming fight's teams come in `sheets`, each with `when` (the condition the script picks it by) and `applies` (that read now, null when unread); all others in `other_teams`, labelled (same fight, rematch, earlier / later fight, not known), instead of the bare `other_ids`. No team is left out because of `applies`. The extractor gives every team a leader's script can pick before that badge to that badge's segment (`teams`); one that only the later game brings is `rematch: true`; one that cannot be told is `rematch: null` and listed in `maybe_teams`. The guide's boss and strategy topics now say to read every team. Supersedes in D-289: "an entry with no segment is never an upcoming fight", the `other_ids` list, and "`boss_info(id)` is unchanged".
- **Why:** Heart & Soul gives Chuck, Jasmine and Pryce three teams each on one script, by which of the other two are beaten. The extractor tagged only the lowest, so the real one was a bare id that looked like a rematch: the player prepared for a top level of 33 and met 38, and three Pokémon died. D-288 kept the "open every id" rule in one ROM's lessons and briefs only, and it was not carried to this ROM; D-288's own revisit condition ("if a player misses an `other_ids` sheet, make `boss_info` inline every sheet") is now met.
- **Cost if wrong / revisit when:** answers are longer (Pryce 1.7k -> 6.6k characters; the nameless rival's 18 teams about 10k). A leader's team fought by another script is called a rematch by its level alone, and the label says so.
- **Refs:** pipeline/rom/extract/{story,triggers}.py, pipeline/nuzlocke/lookups.py, pipeline/guide.py, roms/pokemon-hns-79ee6df0/extracted/bosses.json, tests/test_boss_teams.py

### D-654 · 2026-12-28 · The level cap follows the team the game will really use
- **By:** user (approved), claude (the change)
- **Scope:** general; rom:pokemon-hns-79ee6df0
- **Decision:** where a script picks one of several teams, the segment's cap is the highest level of the team that applies now, by the live flags or variables (`rules.live_segments`). Every reader of a cap uses it. The rule itself stays D-539 (the lowest cap among unbeaten leaders). When it cannot be read, the lowest cap counts and `level_cap_unsure` lists the cap per team. A read that claims more badges than the guarded count is not trusted for the flags either (D-133).
- **Why:** on Heart & Soul the caps were 33 and 33 after the 5th and 6th badge; the teams really met give 35 and 38, and the game's own cap at 6 badges is 38 too.
- **Cost if wrong / revisit when:** the badge event's `new_cap` and the overlay show the lowest cap without the unsure mark. `maybe_teams` is proven on made-up scripts only: no ROM here has one.
- **Refs:** pipeline/nuzlocke/{rules,engine,lookups}.py, pipeline/run/{state,recap}.py, tests/test_boss_teams.py

### D-655 · 2026-12-28 · The Speed badge boost counts in who goes first, and Speed is a whole number at every step
- **By:** claude (seen live twice; the fix agreed by the user)
- **Scope:** general; Gen 3 badge boosts (rom:pokemon-hns-79ee6df0)
- **Decision:** where the config has Gen 3 badge boosts, the player's side (an NPC partner's Pokémon too, as in the game) gets x1.1 Speed with the owned badge, in every order the preview states, and in Gyro Ball and Electro Ball. Badges unread: the order worse for us, marked `speed_uncertain` / `faster_uncertain`. Doubles now read the badges, so the Attack and Sp. Atk boosts count there. No boost in link, Frontier and secret-base battles. `effective_speed` cuts to an integer after each step, in the engine's own order (from 1.15.2 the stat stage comes before the ability).
- **Why:** the preview said "foe first" at 80 against 82 and 67 against 68, and ours moved first (88 and 74 with the boost). Kept fractions also showed "you first" where the game has a tie.
- **Cost if wrong / revisit when:** Defense and Sp. Def boosts are still only noted. Vanilla Emerald has the same Speed boost in its code and it is not modelled there yet.
- **Refs:** pipeline/battle/{mechanics,preview,preview_doubles,matchup,actor,doubles,state}.py, tests/test_badge_speed_boost.py

### D-656 · 2026-12-28 · In battle the overlay's box gives what the player says before the turn's reason
- **By:** user (seen on the stream)
- **Scope:** general
- **Decision:** a narration in battle shows in the text box at once and stays through the turn it was said before; the turn's reason shows only for a turn with no narration of its own. The reducer decides it (`said` on the battle card), the page only reads it. A switch's headline still shows above the narration. The Shorts do not get the field and are unchanged.
- **Why:** the reason always won, so in one real log 104 of 156 battle narrations were said while an older reason held the box, and 103 were followed by the next reason within 2 seconds. "The newest wins" would have shown those for a moment only.
- **Cost if wrong / revisit when:** a reason is not shown on a turn with a narration; it stays in the log.
- **Refs:** pipeline/ui/card.py, ui/src/view.ts, pipeline/shorts/timeline.py

### D-657 · 2026-12-28 · Status badges on the overlay have the game's colours
- **By:** user
- **Scope:** general
- **Decision:** the background of each status badge is the colour of the game's own icon (`graphics/interface/status_icons.png`); bad poison shares poison's, frostbite shares freeze's. The letters stay dark.
- **Why:** every status had the same yellow. White letters, as in the game, have a contrast of only 2:1 to 3.5:1 on these colours.
- **Refs:** ui/src/panels/TeamBar.svelte

### D-658 · 2026-12-29 · An explosion that Damp stops is shown as failing
- **By:** user (approved), claude (the change)
- **Scope:** general; the `dampBanned` flag is read on 1.15.2 only
- **Decision:** where a living battler on the field has Damp, the preview gives an explosion 0 damage, no KO, no self-damage, and `fails` with the holder's name, in singles and doubles and for both sides. An unread ability on the field keeps the full numbers. In the matchup a foe's move that fails no longer outranks one that lands, and our move that fails in one of the possible cases is not our best.
- **Why:** seen live: Explosion was shown with its damage beside a Damp holder. The check was only made for the user's own faint.
- **Cost if wrong / revisit when:** a Mold Breaker user under Gastro Acid is still taken as breaking a few abilities in `mechanics.py`. With two Damp holders of ours, a bench row still shows the explosion.
- **Refs:** pipeline/battle/{preview,preview_doubles,matchup,state}.py, pipeline/rom/tables.py, tests/test_preview_damp.py

### D-659 · 2026-12-29 · Slides on ice are planned as one move
- **By:** user (approved), claude (the change)
- **Scope:** general
- **Decision:** a step onto ice is one press that ends where the engine stops the player; every tile crossed is judged for sight, encounters, warps and triggers. Still objects not loaded yet are taken from the ROM's templates, for what ends a slide only. Trainers that only turn (movement types 0x17, 0x18) are walls in live walks on every ROM. A slide cut short is planned again.
- **Why:** `walk_to` stepped onto ice as floor and stopped with "overshot"; an ice gym was walked by hand.
- **Cost if wrong / revisit when:** the world graph still treats ice as floor, so `travel_to` can pick a leg that `walk_to` calls unreachable. A slide that pushes a Strength boulder is not modelled. About 11% slower plans on ordinary maps.
- **Refs:** pipeline/exec/{navigator,executor,travel}.py, tests/test_ice.py

### D-660 · 2026-12-29 · The game's own level cap is read, and warnings about passing the cap go where it holds
- **By:** user (approved), claude (the change)
- **Scope:** general code; rom:pokemon-hns-79ee6df0 data
- **Decision:** `GameState.game_level_cap` comes from the player's Level Cap setting (`mechanics.exp_cap.game_cap`). Where it is read and not above the run's cap, no "can pass the cap" warning is given; boss notes say exp past it is lost. Candies are refused at the game's cap only; an Exp. Candy below it is allowed and its excess exp is lost. Unread or higher: as before.
- **Why:** the game cuts the exp exactly at the cap; the tools kept warning of something that cannot happen.
- **Cost if wrong / revisit when:** the Hard setting, 8 badges and the champion caps are read from the code only.
- **Refs:** pipeline/state/reader.py, pipeline/nuzlocke/engine.py, pipeline/exec/grind.py, tests/test_game_level_cap.py

### D-661 · 2026-12-29 · The trainer flag base is recorded once the ROM's code proves it
- **By:** claude (approved by the user)
- **Scope:** general, engines with their own data (1.15.2 on)
- **Decision:** `step_scripts` records `flag_bases` when the ROM's code adds the engine's TRAINER_FLAGS_START before FlagGet; else a note says beaten stays unknown. The vanilla value is never recorded. A trainer behind several alarms, each with its own variable, still counts as unfought.
- **Why:** beaten trainers read as unknown and stopped walks. Heart & Soul: base 0x500, 566 save states without a mismatch.
- **Refs:** pipeline/rom/extract/scan.py, pipeline/exec/executor.py, tests/test_extract_scan.py, tests/test_executor.py

### D-662 · 2026-12-29 · Whether HM moves can be forgotten is a fact per ROM
- **By:** claude (approved by the user)
- **Scope:** general; rom:pokemon-hns-79ee6df0 (they can), rom:emerald-us-f3ae0881 (they can't)
- **Decision:** `mechanics.can_forget_hm`: true: HM slots are replaced like any other; false: the learn packet marks them `not_possible`; absent: as before (no mark, the field check refuses).
- **Why:** the field check assumed every game refuses, and refused a legal choice on Heart & Soul. Its code has CannotForgetMove as a constant false.
- **Cost if wrong / revisit when:** a new ROM needs the flag set by hand.
- **Refs:** pipeline/battle/{preview,learn}.py, pipeline/exec/items.py, tests/test_field_learn_move.py

### D-663 · 2026-12-29 · A phone call during a walk is read to its end and the goal goes on
- **By:** user (approved), claude (the change)
- **Scope:** general, where the profile proves a call's window
- **Decision:** only the exact match-call window counts as a call. Its text is returned as `phone_calls` and logged where it rang. A question, a battle, another message or a script that moves the player stops the goal as before; no choice is ever answered. A call is never a scripted stop.
- **Why:** calls broke healing trips and PC actions, and one was reported as a scripted stop.
- **Cost if wrong / revisit when:** a call during a Mach Bike dash, or already open when a goal starts, still stops it.
- **Refs:** pipeline/exec/{dialogue,executor}.py, pipeline/mcp_server.py, pipeline/run/recorder.py, tests/test_phone_call_walk.py

### D-664 · 2026-12-29 · Ways a map script opens on load are part of the world graph's data
- **By:** claude (approved by the user)
- **Scope:** general; data rebuilt for rom:pokemon-hns-79ee6df0 only
- **Decision:** extraction lists the ways an on-load script opens under a flag (gate `retiled`) and `travel_to` / `heal_at_center` plan over them. An exit that only comes back to the player's own region ranks last. A sign is never faced by stepping on the warp behind it.
- **Why:** healing trips went up a floor and back, walked into a staircase, or found no way down from a tower's top floor.
- **Cost if wrong / revisit when:** Emerald and Seaglass get these ways only when their world graph is extracted again; about 20 maps each would gain some.
- **Refs:** pipeline/world/graph.py, pipeline/exec/travel.py, tests/test_retiled_ways.py

### D-665 · 2026-12-29 · Travel plans the slides inside maps with ice
- **By:** user (asked for the leftovers of D-659), claude (the change)
- **Scope:** general
- **Decision:** on maps with ice `travel_to` and `heal_at_center` search by the tile a leg lands on, and each leg must pass the walk's own planner; a leg with no slide is closed with its cause (story flag, Strength boulder, object, ice, elevation, warp). The stored graph keeps ice as floor. Maps without ice cost one cached test.
- **Why:** the graph's regions lose where a slide ends, so trips picked legs the walk then called unreachable.
- **Cost if wrong / revisit when:** a trip over ice takes up to 2 s to plan, a hopeless one up to 4 s. A pushed boulder still counts as a wall in the graph; a gate whose own tile is ice stays closed.
- **Refs:** pipeline/exec/travel.py (Slides), tests/test_ice_travel.py

### D-666 · 2026-12-29 · Still objects too far off to be seen are walls first, a guess second
- **By:** claude
- **Scope:** general
- **Decision:** a walk is planned with the ROM's places of unloaded still objects as walls. Only when no way exists are those that may have moved (a sighted trainer beaten or unknown, an object a script moves) tried as a cost; the walk then says who blocked it. The others may refuse a way, and the hint says the place is from the ROM.
- **Why:** a walk went 24 steps to end at a trainer it could have known of; a hard wall for all would refuse open ways, since a trainer who walked up stays there until the map reloads.
- **Cost if wrong / revisit when:** 11,000 walks per ROM on ice-free maps: 17, 8 and 4 newly refused, each through such an object's tile. An object moved for good through a variable id is not known.
- **Refs:** pipeline/exec/{navigator,executor}.py, tests/test_ice_travel.py

### D-667 · 2026-12-29 · heal_at_center saves after every visit but one
- **By:** user (asked for the leftover), claude (the rule)
- **Scope:** general
- **Decision:** a visit whose heal can not be shown (full HP before, an unread slot) saves too. When the party reads shorter after the nurse it does not save, and says so. A prompt door's hint quotes the question and names the map its warp leads to, and the tool that was called.
- **Why:** the docstring promised a save that did not happen; a sign that resets switches was called a way "through".
- **Refs:** pipeline/exec/{field,travel}.py, tests/test_field.py, tests/test_travel.py

### D-668 · 2026-12-29 · A suppressed ability counts nowhere in the preview
- **By:** user (asked for the leftover), claude (the change)
- **Scope:** general
- **Decision:** under Gastro Acid an ability reads "suppressed" (not unread) in every rule, and the calc gets an ability without effect. One rule says who breaks abilities (Mold Breaker and its like, Sunsteel Strike and its like); an Ability Shield stops it. With two Damp holders of ours, one is counted on for the bench rows.
- **Why:** eight places asked for Mold Breaker directly and missed Gastro Acid.
- **Cost if wrong / revisit when:** breakers still do not pass Sand Veil, Snow Cloak, Wonder Skin or Levitate's ground check; Neutralizing Gas from a third battler, Mycelium Might, Embargo and Magic Room on a Shield are not modelled. 960 ordinary previews are unchanged.
- **Refs:** pipeline/battle/{mechanics,preview,preview_conditions,preview_doubles}.py, tests/test_mechanics.py, tests/test_preview_damp.py

### D-669 · 2026-12-29 · Badges read but not logged yet are unknown, not 0
- **By:** user (asked for the leftover), claude (the change)
- **Scope:** general
- **Decision:** while the run's log holds no badge and the game reads some, the look tools say the count is not confirmed (null). The read is still not trusted (D-133).
- **Why:** a run started from a save said 0 badges and the first cap until its first action.
- **Cost if wrong / revisit when:** until then `boss_info(vs_party=True)`, `battle_preview` and the rule checks still use the first cap.
- **Refs:** pipeline/nuzlocke/{lookups,rules}.py, pipeline/run/recap.py, tests/test_badge_count_shared.py

### D-670 · 2026-12-29 · The PC's box screen is read through its pointer
- **By:** user (asked for the fix), claude (the change)
- **Scope:** general; profile data for rom:pokemon-hns-79ee6df0
- **Decision:** the menu list and the box chooser are read at `sStorage` + an offset, on every use. Discovery finds the pointer (with 2 to 5 party members) and doctor names profiles without it, which keep their fixed addresses. A boxed Pokémon at 0 HP reads `dead` with a note when no death is logged; an Egg never does.
- **Why:** the screen lives on the heap, whose layout depends on the map: a profile discovered in one town failed in another.
- **Cost if wrong / revisit when:** Emerald and Seaglass need `nuz discover <rom> --only pc_storage` again.
- **Refs:** pipeline/exec/pc.py, pipeline/rom/discover/pc_storage.py, pipeline/rom/doctor.py, tests/test_pc.py

### D-671 · 2026-12-29 · Whirlpools and waterfalls are ways a trip can take
- **By:** user (asked for the fix), claude (the change)
- **Scope:** general; data rebuilt for rom:pokemon-hns-79ee6df0 only
- **Decision:** a whirlpool is a gate that needs what its own script checks (here badge 7 alone). A region of plain tiles at the water's elevation beside water (foam below a waterfall) is surfed over, so waterfalls join up. `unlearned_hm_use` in a profile says an HM in the bag and a party Pokémon that can learn it are enough.
- **Why:** trips through the Dragon's Den and over every waterfall were refused although the game allows them.
- **Cost if wrong / revisit when:** 1500 plans per ROM: none lost.
- **Refs:** pipeline/world/{graph,reach}.py, pipeline/exec/{travel,field}.py, pipeline/rom/field_moves.py, tests/test_ice_travel.py

### D-672 · 2026-12-29 · Boulders, bridge tiles and walls are named for what they are
- **By:** claude
- **Scope:** general
- **Decision:** a Strength boulder is called one, `step` reports the push (`boulders_moved`), and an unreachable place names the trigger tiles that change the floor, or says that walls and not ice are the cause. A tile no way leads to is not suggested to stand on.
- **Why:** players tried to talk to boulders, and spent turns on hints that could not work.
- **Cost if wrong / revisit when:** a chain of such triggers is still not planned over.
- **Refs:** pipeline/exec/{executor,travel}.py, pipeline/world/grid.py, tests/test_executor.py

### D-673 · 2026-12-29 · Hidden items' flag base is read from the ROM; more things are item sources
- **By:** claude
- **Scope:** general; data rebuilt for rom:pokemon-hns-79ee6df0
- **Decision:** the hidden-item base comes from the ROM's code (0xEA here, 0x1F4 in Emerald and Seaglass). A ball whose script is a plain `finditem` is an `item_ball` gate, and a rock that may drop one of several items is an `obstacle_item`.
- **Why:** 17 hidden items read as taken. Proven in the game: picking one up set exactly the named flag.
- **Cost if wrong / revisit when:** Emerald's stored graph needs a re-extraction for the ball gates.
- **Refs:** pipeline/rom/extract/{scan,items,story}.py, tests/test_extract_scan.py

### D-674 · 2026-12-29 · Lists have names, `choose` takes one, and a script's bag can be answered
- **By:** claude
- **Scope:** general; list data in the profile of rom:pokemon-hns-79ee6df0
- **Decision:** the options of script lists are read from the ROM. `choose` takes an index or an option's exact name; a name or index not on the list is refused with the list and no press. When a script opens the bag, the screen is `bag_choose` and `use_item` without a slot picks the item. PP Up and PP Max ask for the move and stop at three.
- **Why:** these screens could only be passed with raw buttons.
- **Cost if wrong / revisit when:** the mulch, Blender and lady bags stay unnamed.
- **Refs:** pipeline/exec/{dialogue,items}.py, pipeline/state/reader.py, pipeline/mcp_server.py, tests/test_use_item.py

### D-675 · 2026-12-29 · A switch the game would refuse is refused first, only when certain
- **By:** user (asked for the fix), claude (the rule)
- **Scope:** general
- **Decision:** previews show `switch_blocked` or `switch_unknown`, by the engine's own rules (abilities, traps, Ghosts, Shed Shell, Neutralizing Gas, items that do not work). `battle_turn` refuses a certain one before any press; an unknown one is tried, and the game's refusal is closed back to the action menu. Forced replacements are never refused.
- **Why:** a trapped switch left the party menu open and no action worked. A wrong refusal could cost a Pokémon, so doubt never blocks.
- **Cost if wrong / revisit when:** checked on 300,000 random states against the engines' source; Commander and Sky Drop were not part of it.
- **Refs:** pipeline/battle/{mechanics,actor,doubles,preview,preview_doubles}.py, tests/test_actor.py

### D-676 · 2026-12-29 · Last Resort, Rest, screens, Haze, Psych Up and Focus Energy are judged in the preview
- **By:** claude
- **Scope:** general
- **Decision:** the preview says when these moves fail now. Last Resort uses the engine's own record of used moves; unread means `may_fail`. The battle text buffer is not shown on the field.
- **Why:** the preview counted on moves that did nothing, and an older battle's text was read as the current one.
- **Refs:** pipeline/battle/{mechanics,preview}.py, tests/test_preview.py

### D-677 · 2026-12-29 · Seaglass's gStatuses3 address was a frame counter
- **By:** claude; supersedes the address found by discovery
- **Scope:** rom:seaglass-3.0-b9f4d332; discovery in general
- **Decision:** 0x020005CC, proven by the ROM's code and 43 Leech Seed values in save states. Discovery accepts the seeder's bits, rejects overlaps with known symbols and needs a second pair.
- **Why:** it wanted exactly 4, which a counter happened to hold once; the real word also carries who seeded.
- **Refs:** pipeline/battle/condition_discovery.py, roms/seaglass-3.0-b9f4d332/profile.json, tests/test_conditions.py

### D-678 · 2026-12-29 · Heart & Soul's story variables are known
- **By:** claude
- **Scope:** rom:pokemon-hns-79ee6df0
- **Decision:** `sb1.vars` = 0x1ABC, 512 bytes, added by a full extraction. Step triggers and floor changes that depend on a variable are now read.
- **Why:** proven by compiling the hack's headers and by 24 states of a run. 1859 walks: none newly refused.
- **Refs:** roms/pokemon-hns-79ee6df0/profile.json, tests/test_ice_travel.py

### D-679 · 2026-12-29 · A phone call is known by its command, caller's name included; boulder advice only when the push opens the way
- **By:** claude
- **Scope:** general; data rebuilt for rom:pokemon-hns-79ee6df0 only
- **Decision:** the bytes of a caller's name are no longer decoded as script commands, so six maps' step triggers read as phone calls and a trip goes on through them. A trip names a tile to push a boulder from only when that straight push opens the way.
- **Why:** a call on the road to the League read as a trainer battle, and the advice for one boulder jammed it.
- **Cost if wrong / revisit when:** Emerald and Seaglass still have their old stored data. A rebuild shifts Emerald's areas for a cause not checked yet: find it before rebuilding.
- **Refs:** pipeline/rom/extract/{script,triggers}.py, pipeline/exec/travel.py, tests/test_ice_travel.py

### D-680 · 2026-12-29 · The Fly cursor is read and A is pressed only on the right town; a game may show several region maps
- **By:** claude; replaces the blind cursor of D-297 where the map's struct is found
- **Scope:** general; data for rom:pokemon-hns-79ee6df0
- **Decision:** extraction finds every region map grid and stores a town's `squares`. `fly` finds the open map's struct in RAM, moves by the cursor it reads, tries each square and presses A only with the town's section under the cursor. Without the struct it still flies blind.
- **Why:** six flights failed in one evening. After the first step into Kanto the hack shows a joined Johto+Kanto map with every town on another square, and only the first map was known.
- **Cost if wrong / revisit when:** the struct is live-proven on Heart & Soul only; a miss elsewhere falls back to the blind way.
- **Refs:** pipeline/exec/fly.py, pipeline/rom/extract/fly.py, tests/test_fly_region_map.py

### D-681 · 2026-12-29 · A door belongs to the ground below it
- **By:** claude
- **Scope:** general; data rebuilt for rom:pokemon-hns-79ee6df0 only
- **Decision:** a warp tile with collision joins the region of the tile below it before any other neighbour.
- **Why:** a theater's door had joined the walkable roof above it, so trips to and from it had no path. Six doors changed here; of 82 compared trips none got worse and 8 became possible. An animated door only opens to a player walking up.
- **Cost if wrong / revisit when:** Emerald has four such doors on Route 110, right only after its graph is rebuilt.
- **Refs:** pipeline/world/graph.py, tests/test_world_graph.py

### D-682 · 2026-12-29 · Stat boosts a foe starts with are extracted and shown before the fight
- **By:** claude; follows the user's rule that a boss's full picture is always reported
- **Scope:** general; data for rom:pokemon-hns-79ee6df0
- **Decision:** the script command that queues starting boosts is found in the ROM and tied to its battle. trainers.json rows carry `start_boosts`: a list, `[]` for none, null for unknown, absent for not extracted. boss_info (also its numbers against the party), next_boss, area_info and the trainer stop state them. Twelve scripted wild battles that were not listed before are now statics.
- **Why:** five trainers in a row had raised stats nothing had warned of. Only eight trainers in this game have them, none of them in the League or before it.
- **Cost if wrong / revisit when:** for a team of several the data does not say which Pokémon gets the boost: the text says so and the numbers leave it out. A `goto_if` after a `waitstate` between boost and battle is not followed (strict xfail; no such script here).
- **Refs:** pipeline/rom/extract/{scan,script,story}.py, pipeline/nuzlocke/lookups.py, pipeline/battle/matchup.py, tests/test_start_boosts.py

### D-683 · 2026-12-29 · Only the needed parts of the extracted data were replaced in mid-run
- **By:** claude
- **Scope:** rom:pokemon-hns-79ee6df0
- **Decision:** a full extraction would also add 13 gift items, flag setters and triggers and change surf reach and the areas' order. Those were left out while a run is being played.
- **Cost if wrong / revisit when:** run the full extraction after the run and check the areas' order first.
- **Refs:** roms/pokemon-hns-79ee6df0/extracted/

### D-684 · 2026-12-29 · The shiny clause covers gifts
- **By:** claude; narrows D-177 by the user's existing shiny clause
- **Scope:** general
- **Decision:** a shiny gift may always be used and uses no area. An older log is judged the same way when it is read again. A gift sent to the PC is logged with what the box says.
- **Why:** a shiny gift was called unusable because its area had been used.
- **Refs:** pipeline/nuzlocke/{engine,ledger}.py, pipeline/run/recorder.py, tests/test_nuzlocke_engine.py

### D-685 · 2026-12-29 · A game option that replaces an ability is read
- **By:** claude
- **Scope:** rom:pokemon-hns-79ee6df0; the mechanism is general (profile `ability_setting`)
- **Decision:** nine legendary Pokémon have another first ability while the option is on. team, species_info, boss_info and the preview name the one the game uses, for both sides.
- **Why:** team said Pressure where the battle had Marvel Scale.
- **Refs:** pipeline/state/reader.py, pipeline/nuzlocke/lookups.py, roms/pokemon-hns-79ee6df0/profile.json, tests/test_reader.py

### D-686 · 2026-12-29 · Who goes first, a static foe's stats, lost held items and nameless gifts are said plainly
- **By:** claude
- **Scope:** general
- **Decision:** `goes_first` answers for equal priority and `goes_first_unless` names the foe's priority moves; it stays 0 when every usable foe move beats ours. A foe whose stats in RAM are below what its IVs give is calculated from the RAM. battle_end and the result carry `held_items_lost` (null when it cannot be told yet). `nickname` with no keyboard open names the Name Rater.
- **Why:** a 0 read as "we are slower"; a scripted battle fills stats before it rolls IVs; a berry knocked off is never given back by the game, and nothing said it was gone.
- **Refs:** pipeline/battle/preview.py, pipeline/run/recorder.py, pipeline/exec/naming.py, tests/test_preview_priority.py, tests/test_run_recorder.py

### D-687 · 2026-12-30 · Of two items with one name, the carried one is meant
- **By:** claude
- **Scope:** general; seen on rom:pokemon-hns-79ee6df0 (two Sitrus Berries, 523 and 897)
- **Decision:** a name shared by several items means the one in the bag (the larger stack when both are), for a purchase the one the shop sells. Lookups with neither carried ask for the id. `item_info` and `find_item` show `same_name`, and `in_bag` counts by id.
- **Why:** give_item looked for the other twin and said a carried berry was not in the bag.
- **Refs:** pipeline/state/bag.py, pipeline/exec/{items,mart}.py, pipeline/battle/use_item.py, pipeline/nuzlocke/lookups.py, tests/test_lookups_bag_team_pc.py

### D-688 · 2026-12-30 · The speaker's name box is not a menu; a walk that stops on a question says so
- **By:** claude
- **Scope:** general (engines with name boxes)
- **Decision:** the small window with the speaker's name is not read as an open choice. A walking tool still answers nothing when a question such as the repel one comes up, but names it, lists the options and says how to go on.
- **Cost if wrong / revisit when:** the cause of the phone call read as a choice is inferred from the engine source; the save states from that moment are gone. Check it on the next call.
- **Refs:** pipeline/state/reader.py, pipeline/exec/executor.py, pipeline/battle/actor.py, tests/test_reader.py, tests/test_executor.py

### D-689 · 2026-12-30 · Delayed hits and self-healing moves are modelled; a plain KO is warned about
- **By:** claude
- **Scope:** general
- **Decision:** Future Sight and Doom Desire do 0 damage in the turn of use; `delayed` holds their numbers and `delayed_hit` warns of one on its way. Roost, Recover, Soft-Boiled, Moonlight, Synthesis, Morning Sun and Shore Up state what they heal and that they fail at full HP; Roost's `hits_after` gives the foe's moves on a user that is no longer Flying. A singles preview warns when a foe's plain or critical hit can KO, once per fact.
- **Why:** a delayed hit was rated as an immediate KO, Roost was unknown, and a critical hit that could KO had no warning.
- **Cost if wrong / revisit when:** a pending hit is not tracked in doubles, and its user is known by name only. Wish, Strength Sap and others stay unknown.
- **Refs:** pipeline/battle/{preview,mechanics,hits,conditions}.py, tests/test_preview.py, tests/test_mechanics.py

### D-690 · 2026-12-30 · The ability option also reaches the bench in battle
- **By:** claude; completes D-685
- **Scope:** rom:pokemon-hns-79ee6df0; the mechanism is general
- **Decision:** the party read during a battle applies the same ability setting as the state read, through one shared function.
- **Why:** the preview's `switch_ins` still named the replaced ability.
- **Refs:** pipeline/state/reader.py, pipeline/battle/actor.py, tests/test_actor.py

### D-691 · 2026-12-30 · A fight is beaten when the game says so, and a step trigger is named as one
- **By:** claude; supersedes the counting by name in D-289
- **Scope:** general
- **Decision:** boss_info judges a fight by its trainer flag, then by the trainer id won in the log, then by name; when it cannot tell it says so. A rival with no name in the ROM is called "Rival". Fights started by stepping on a tile are marked: every tile in boss_info, once per area in area_info.
- **Why:** an unbeaten rival was called "behind the run" because another nameless opponent had been counted for him.
- **Refs:** pipeline/nuzlocke/lookups.py, tests/test_lookups.py

### D-692 · 2026-12-30 · Followers are no obstacle, scripts that move the player are told, and a repel that blocks everything is refused
- **By:** claude
- **Scope:** general
- **Decision:** the Pokémon that walks behind the player is ignored when checking whether a rock is gone. `interact` reports `moved` when the game's script changed the player's tile. `find_encounter` refuses at once (`repel_blocks`) when an active repel blocks every wild Pokémon of the place, else names which can pass.
- **Why:** the follower stood where the smashed rock had been and travel tried to smash it; a search under a repel walked until it wore off.
- **Cost if wrong / revisit when:** two rocks one behind the other still stop travel_to; `interact` on each works. Roaming Pokémon are not in the repel check.
- **Refs:** pipeline/exec/{travel,dialogue,field}.py, tests/test_travel.py, tests/test_field.py

### D-693 · 2026-12-31 · Two entries carry the number D-630
- **By:** claude
- **Scope:** general
- **Decision:** both stay as written. D-630 of 2026-12-26 is the README diagrams (numbered on `main`); D-630 of 2026-12-24 is script lists, full-party catches, PP-only heals and phone calls (numbered on the Heart & Soul branch). Cite them with the date.
- **Why:** two branches took the next free number at the same time. Old entries are never edited, and commits already name both.
- **Alternatives:** renumbering one of them (commit messages would then point at the wrong entry).
- **Cost if wrong / revisit when:** a bare "D-630" is ambiguous. In the commits of the Heart & Soul branch it means the 2026-12-24 one.
- **Refs:** docs/decision-log.md

### D-694 · 2026-12-31 · Fury Cutter stops at 160 power, and ours is shown at the least it can do
- **By:** claude (found by the final review of the Heart & Soul branch)
- **Scope:** general
- **Decision:** Fury Cutter's power is never shown above 160, for a foe and for us. Our own Fury Cutter with landed uses counted is shown at base power, with a note that its next use can have more, on every ROM. This supersedes the Fury Cutter part of D-619 (our row at the next use's power) and of the older ruling that used the longest table with no cap.
- **Why:** our row could say x8 or x16 (320 or 640 power) where the game gives 160, and a miss page that was not read left the count too high. Both make a KO that will not happen look sure. The cap is read from the source: `min(basePower, 160)` in 1.15.2; in 1.9.3 the count stops at 3, 4 or 5 by generation, which ends at 160 from base 40, 20 or 10.
- **Alternatives:** the step count per generation (more data for the same 160); reading the game's own counter (its place in RAM is not known on any ROM).
- **Cost if wrong / revisit when:** our Fury Cutter looks weaker than it is after some hits in a row. A hack that changes the move's base power or the cap needs its own value.
- **Refs:** pipeline/battle/power_rules.py, pipeline/battle/preview.py, tests/test_power_rules.py, tests/test_preview_rollout_streak.py
