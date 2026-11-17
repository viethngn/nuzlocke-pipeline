# M5c-1: bag, team and PC lookups, and the playing guide — design

Status: approved by the user 2026-11-17 (in chat). Parent: D-101 (M5 split), revised in chat into 5c-1 (read-only
lookups), 5c-2 (travel), 5c-3 (menu drivers). Builds on 5b's lookups (`pipeline/nuzlocke/lookups.py`).

## Intent
The playing agent must know what it has before it decides anything: every bag pocket, each team member in full, and
what is in the PC boxes, and it must know that these lookups exist. Nothing here presses a button or writes memory;
moving Pokémon and items is 5c-3.

## Goals
- Read all bag pockets from RAM, each found by evidence, never by assumed numbering.
- `bag(pocket?)`, `team()`, `pc(box?)` lookup tools; `item_info` / `find_item` use the full bag.
- `state.json` gains `bag`, `team` and `pc` summaries (UI contract, D-072).
- The agent is told what to look up and when: MCP server `instructions` plus a `help()` tool.

## Non-goals / anti-goals
- No menu driving, no memory writes (5c-3). No travel (5c-2).
- Never guess a pocket or a box location: an unconfirmed pocket reads `not_discovered`, not empty.
- No hard-coded addresses (D-050/D-055); found offsets go into `profile.json` with evidence.

## Approaches
1. **Discover pocket/storage locations once, read them every call (chosen).** Same pattern as `sb1.bagPokeBalls`
   (D-068): a discovery step finds the offsets with evidence; tools read RAM through them.
2. Read the bag through the bag screen — slow, presses buttons, can't run mid-battle.
3. Assume vanilla/expansion offsets — rejected (D-055), and the user warned the pockets differ.

## Design

### Bag (`pipeline/state/bag.py`)
- **Three pocket numberings are separate and never converted by arithmetic:** the item struct's `pocket` field
  (`items.json` `pocket`, e.g. Poké Balls = "Poké Balls" from field value 2), the order of the pocket arrays in
  SaveBlock1, and the bag screen's tab order (the battle bag's balls tab is `layouts.Bag.balls_pocket = 1`). Each is
  stored under its own name in `profile.json` `layouts.Bag`: `pockets: {<pocket name>: {offset, slots, evidence}}`
  (SaveBlock1-relative), `ui_order: [...]` only if observed.
- **Finding pockets:** a slot is `u16 item id, u16 quantity XOR (encryptionKey & 0xFFFF)` (as the balls pocket). From
  the known `sb1.bagPokeBalls` offset, scan SaveBlock1 for runs of slots whose non-empty items all belong to one
  `items.json` pocket and whose quantities decode to 1..999 (Key Items and TM/HM may decode to 1). A pocket is
  confirmed only if it holds ≥1 item of that pocket; its slot count is the distance to the next confirmed pocket or
  the structural gap (evidence lists both). HMs are in the **TM/HM** pocket; rods in **Key Items**.
- A pocket with no items in the current save stays `not_discovered`; discovery can be re-run later
  (`nuz discover <rom> --only bag`) once the save holds an item of it.
- `read_bag(client, profile, items) -> {pocket name: [{id, name, qty}] | "not_discovered"}`.

### PC storage (`pipeline/state/storage.py`)
- Expansion `struct PokemonStorage { u8 currentBox; BoxPokemon boxes[TOTAL_BOXES][IN_BOX_COUNT]; u8
  boxNames[TOTAL_BOXES][9]; u8 boxWallpapers[TOTAL_BOXES]; }` behind `gPokemonStoragePtr`.
- **Finding it:** the IWRAM pointer next to `gSaveBlock2Ptr` (vanilla order SaveBlock1, SaveBlock2, PokemonStorage)
  is a prior only; confirm by decoding box names (`BOX 1`, `BOX 2`… or renamed text) at `1 + boxes*30*80` and
  `currentBox < TOTAL_BOXES`; box count and box size are found from where the names decode, not assumed. Any boxed
  Pokémon must pass the BoxPokemon checksum (`pipeline/state/pokemon.py` decoding). Recorded as symbols
  `gPokemonStoragePtr` and layout `Storage {boxes, per_box, names_off, mon_size}` with evidence.
- `read_storage(...) -> {current_box, boxes: [{index, name, mons: [{slot, mon}]}]}`. Box Pokémon have no stored
  level/HP/stats: the level comes from EXP and the growth rate (species.json needs `growth_rate`; add it in
  extraction), stats are computed with the standard formula from base/IV/EV/nature.

### Lookup tools (`pipeline/nuzlocke/lookups.py` + MCP), read-only, not recorded
- **`bag(pocket=None)`** — pockets by name with items (name, qty, one-line effect from `items.json`: e.g. "heals 20
  HP", "teaches Surf"; HMs say whether the badge to use them in the field is owned), `not_discovered` pockets named.
- **`team()`** — per party slot: nickname, species, types, level, EXP to next level, HP, status (named), nature,
  ability (name, from the species' ability slot), held item (name + effect), moves (name, type, category, power,
  accuracy, PP/max PP), stats, IVs, EVs, shiny, and Nuzlocke standing from the ledger (dead, over cap, how/where
  obtained).
- **`pc(box=None)`** — current box, every box's name and Pokémon (same fields as `team()` minus live HP/status),
  which box is the graveyard (rules.yaml `pc.graveyard_box`, new key, default the last box), and counts.
- `item_info` / `find_item` use `read_bag` for `in_bag` on every item. Without an emulator these tools return
  `{error: "no emulator"}` (bag/team/pc) or omit bag fields (item_info).
- `state.json` gains `bag` (pocket → [name, qty]), `team` (compact), `pc` ({current_box, counts, graveyard}) written
  by the recorder after each tool call, read failures leave the previous value and add nothing to results.

### Playing guide
- The MCP server's `instructions` string (FastMCP `instructions=`) lists the tools in three groups — look (get_state,
  team, bag, pc, area_info, species_info, item_info, find_item, boss_info, next_boss), act (play tools), speak
  (narrate, reason on decisions) — and the habits: check `team`/`bag` before a decision, `area_info` before an
  encounter, `boss_info` before a boss, `item_info` for any unknown item, give `reason`s.
- `help(topic=None)` returns the same guide as structured JSON, and per topic (`items`, `team`, `pc`, `encounters`,
  `bosses`, `rules`) which tool answers what. Every tool docstring's first line says which group it is in.

## Left to the builder
Exact scan heuristics for pocket boundaries; how the growth-rate field is anchored in the species struct; the stat
formula's gen details (use the calc gen); text for one-line effects. Each choice goes under "Decisions".

## Checks
Unit: slot decode with key, pocket confirmation and `not_discovered`, storage decode on synthetic bytes, level from
EXP per growth rate, stats formula against a known Pokémon, guide lists every MCP tool (test enumerates them).
Live: `bag()` on the current save matches the in-game bag (balls count, Potions, TM/HM and Key Items if held);
`team()` matches the summary screen of the first Pokémon; `pc()` decodes box names and any boxed Pokémon.
