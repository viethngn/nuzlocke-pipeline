# M5c-3a: field menus — design

Status: approved by the user 2026-11-17 (chat). Parent: D-113 (5c split), D-073 (play like a player, check RAM after
every press). 5c-3b (PC, naming screen, mart, grind helper) follows.

## Intent
The agent manages its team outside battle the way a player does: reorder the party, give and take held items, use
items and TMs/HMs, use repels, fish. Every change is an event the rules engine checks first.

## Goals
- Discover the field menu screens and cursors, and `gPlayerAvatar` (surf/bike flags), by a self-driving discovery
  step (no operator questions).
- Act tools `party_order`, `give_item`, `take_item`, `use_item`, `use_repel`, `fish`; `find_encounter` rod methods
  call `fish`; `find_encounter("water")` works once the surfing flag is known.
- Events `party_reorder`, `item_given`, `item_taken`, `item_used`, `repel_used`, `tm_taught`; encounter `method`
  recorded from `find_encounter`/`fish`.

## Non-goals / anti-goals
- No memory writes, no cheats; nothing is put in the bag or party except by playing.
- Never press A unless RAM shows the cursor on the intended entry and the screen is the expected one; anything
  unexpected stops the tool (`interrupted/unexpected_screen`, nothing more pressed). Never press A on an unknown prompt.
- PC, naming screen, mart, grind helper: 5c-3b.
- No hard-coded addresses: screen ids (callback2 values), cursor bytes and text anchors are discovered with evidence.

## Approaches
1. **Per-screen signatures + cursor bytes, discovered once (chosen).** Like the battle and bag (D-068): `mode_signatures`
   for start menu, party menu, party submenu, field bag; cursor symbols found by "press Down, one byte +1, restore".
2. Screenshot/OCR-driven menus — slower, fragile, no RAM proof.
3. Write the party/bag structs directly — rejected (D-073, cheats forbidden).

## Design

### Discovery step `field_menus` (default run; self-driving in the overworld)
- Preconditions: overworld, no dialogue, no script lock (checked from state; otherwise `pending` with the reason).
- START → read callback2 and on-screen text (menu entries); record `mode_signatures.start_menu` and the start-menu
  cursor byte (Down/Up diff, restored). A only on the entry whose decoded text is POKéMON → `party_menu` signature and
  party cursor byte; A on slot 1 → submenu entries (SUMMARY, SWITCH, ITEM, …) and its cursor; B out each level and
  confirm the overworld returns. Same for BAG → `field_bag` signature, pocket and item cursor bytes (the field bag
  may share `gBagPosition` with the battle bag — verify, don't assume).
- `gPlayerAvatar`: find the struct by the player's facing/running flags changing as the player turns/moves (structural
  evidence: flags byte, then transition/run state, sprite id, object id matching the player object in
  `gObjectEvents`); record the walking value of the surf bit (`PLAYER_AVATAR_FLAG_SURFING` = bit 3 in expansion) as
  a prior marked `surf bit unconfirmed until seen surfing`.
- Menu entry texts are read from screen text (the dialogue/menu text reader), never indexed by assumed order.

### Menu driver (`pipeline/exec/menus.py`)
- `open_start() / open_party() / open_bag(pocket)`, `select(entry_text)`, `back()`: each press is followed by a state
  read; a step that doesn't reach the expected screen/cursor retries once then stops.
- All tools end back in the overworld (B out) unless they hand over to another prompt (learn-move, dialogue).

### Act tools (MCP, recorded, `[act]` docstrings, guide and doctor entries)
- `party_order(slot_a, slot_b)` — SWITCH in the party menu; checks the party order in RAM after.
- `give_item(slot, item)` / `take_item(slot)` — party submenu ITEM → GIVE/TAKE; the item must be in the bag
  (`read_bag`); "swap?" prompts answered only when the text names the items involved.
- `use_item(item, slot=None)` — bag → item → USE → party slot when needed. Medicine, status cures, Rare Candy, EV
  items, PP items (move choice: `move` argument), evolution stones (the evolution sequence is advanced and logged as
  `evolution`), TMs/HMs (teach: the move-learn prompt reuses `learn_move`; `tm_taught` event).
- `use_repel(item)` — bag → repel → USE; `repel_used` event (rules: `repel_manipulation`).
- `fish(rod)` — rod from Key Items (registered-item shortcut not assumed), face water, handle the bite ("Oh! A bite!"
  → A at the right time; "Not even a nibble"/"It got away" → `done/no_bite`); ends `done/battle` (rules engine verdict
  with `method` = the rod) or `done/no_bite`. Marked `live_verified: false` in `nuz doctor` until a real run has a
  rod and it succeeds once (the user chose this, 2026-11-17).
- `find_encounter(method)` — `old_rod|good_rod|super_rod` loop `fish` until a battle or `max_casts`; `water` uses the
  surfing flag. The engine's encounter `method` comes from the tool (no more `unknown` for these).

### Rules engine
- Refuse: give/take/use on a dead Pokémon (revive included — faint means dead), using an item on an egg, a repel
  when `repel_manipulation: forbidden`, items listed in `rules.yaml` `banned_items` (new optional key).
- New events are folded by the ledger where relevant (`tm_taught` updates nothing; `item_used` Rare Candy over the
  cap → `rule_note`).

## Left to the builder
Exact discovery press sequences and diffs, retry/timeouts, bite timing, how evolution sequences are recognised.
Each choice goes under "Decisions".

## Checks
Unit: menu driver against scripted screen fakes (each tool's happy path and an unexpected-screen stop), rules
refusals, fish outcomes (bite, no bite, got away, battle). Live (test run): discovery `field_menus`; swap lead; give
then take a held item (if the bag has one; else give is unit-only); `use_item("Potion", slot)` on a hurt Pokémon;
`find_encounter("water")` refuses clearly until surfing; `nuz doctor` shows `fish` not live-verified.
