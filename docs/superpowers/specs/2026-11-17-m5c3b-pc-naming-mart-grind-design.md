# M5c-3b: PC, naming screen, mart, grind helper — design

Status: scope approved by the user (D-113, 5c-3 split approved 2026-11-17; "go" 2026-11-17). Builds on 5c-3a's menu
driver (D-120/D-121) and the rules engine (D-109). Last part of 5c.

## Intent
The agent can run a Nuzlocke's upkeep itself: put dead Pokémon in the graveyard box, bench over-cap Pokémon and bring
them back, give every catch a unique themed nickname on the game's keyboard, buy and sell at a mart, and grind up to
the level cap and no further.

## Non-goals / anti-goals
- Never release a Pokémon; no memory writes; no cheats.
- No item moving inside the PC (MOVE ITEMS) — held items go through `give_item`/`take_item`.
- Press A only when RAM shows the expected screen and cursor target (entries by decoded text); unexpected → stop.
- No hard-coded addresses, callback2 values or layouts: discovered with evidence; `nuz doctor` lists needs and
  `live_verified` per tool.

## Design

### PC (`pc_deposit`, `pc_withdraw`, `pc_move`, `bury`, `bench`, `unbench`)
- Reach: `travel_to("pokemon_center")`, walk to the PC object (found like the nurse: the shared PC script, anchored in
  `places.json`), `interact`, choose the storage system entry by text, then WITHDRAW / DEPOSIT / MOVE POKéMON by text.
- Discovery step `pc_storage` (self-driving at a PC, like `field_menus`): storage-screen callback2 and discriminators,
  the box-screen cursor (area + position), the shown box number, the "selected mon" menu (STORE/WITHDRAW/MOVE/SHIFT/
  SUMMARY/MARK/RELEASE/CANCEL — RELEASE is never selected), and the box-switch arrows. Box contents are verified
  with 5c-1's `read_storage` after every action.
- Tools: `pc_deposit(slot, box)`, `pc_withdraw(box, box_slot)`, `pc_move(from_box, from_slot, to_box)`;
  `bury(slot)` = deposit a dead Pokémon into `rules.pc.graveyard_box`; `bench(slot, box=None)` = deposit an over-cap
  Pokémon into a non-graveyard box; `unbench(box, box_slot)` = withdraw when it's no longer over the cap.
- Rules: refuse withdrawing a dead Pokémon or moving anything out of the graveyard; refuse depositing the last
  living party member (the game also refuses); refuse depositing a living Pokémon into the graveyard; `unbench`
  refused while still over the cap. Events `pc_deposit`, `pc_withdraw`, `pc_move` (with personality, box, slot,
  `why: bury|bench|unbench|manual`).

### Naming screen (`nickname`)
- Reached from the game's "give a nickname?" prompt after a catch or gift (the agent answers yes via
  `answer_prompt`/`choose`, then calls `nickname`), and from the party submenu if the hack offers renaming (not
  required).
- Discovery step `naming_screen` (runs when the screen is open; otherwise pending): callback2, keyboard page
  (upper/lower/others), cursor x/y, and the name buffer; the keyboard layout is read from the game's keyboard
  tables in ROM (no assumed grid), with the charmap from `pipeline/rom/charmap.py`.
- `nickname(name)`: types the name letter by letter (moving the cursor by Up/Down/Left/Right, switching pages with
  SELECT/the page button as the game uses), checks the buffer after every letter, backspaces on a wrong letter, then
  OK/START to confirm. Max length from the screen (10 in Gen 3/expansion — read, not assumed). Characters not on the
  keyboard → refuse before typing.
- Rules: nickname required (rules.yaml `nicknames.required`): a catch/gift with no nickname writes the existing
  `rule_note` until named; unique across the run (ledger nicknames + party + PC); the theme (`nicknames.theme`) is
  guidance shown to the agent in the result and `help("nicknames")`, not machine-checked. Event `nickname`
  {personality, name}; the ledger records it.

### Mart (`buy`, `sell`)
- Reach: `travel_to("mart")` (or a named mart), interact with the clerk, choose BUY / SELL by text.
- Discovery step `mart` (self-driving at a mart): buy-list screen callback2, list cursor/scroll, quantity selector
  value, the "That will be X. OK?" yes/no; sell uses the bag in sell mode (5c-3a bag symbols, sell discriminator).
- `buy(item, qty=1)`: item must be in this mart's list (from `script_events.json` shop entries and the live list);
  money checked before (`state.money`) and after; confirm only when the prompt's price × qty matches. `sell(item,
  qty=1)`: only holdable non-key items; confirm only when the offered price matches the item's sell price (half of
  `price`). Events `bought`, `sold` {item, qty, money_before, money_after}.
- Rules: `banned_items` cannot be bought.

### Grind helper (`grind`)
- `grind(target_level=None, slots=None, max_battles=20)`: target = the level cap (engine) by default, never above it.
  Loop: `find_encounter("land", purpose="grind")` → battle with the best damaging move from `battle_preview` (no
  catching, no switching unless the lead is in danger) → stop when any listed party member would reach the target
  (EXP share: all members gain EXP, Seaglass) or would go over the cap on the next KO (estimate EXP from the
  preview; if unknown, stop at target − 1), when HP of any member < 40% (return `interrupted/low_hp` so the agent
  heals), on a trainer battle, or on anything unexpected.
- Never runs while the area is the agent's planned encounter area with an unused encounter (purpose grind requires
  the area to be used — the rules engine already refuses otherwise).
- Event `grind_session` {battles, levels before/after}.

## Left to the builder
Exact discovery sequences, keyboard navigation algorithm, EXP estimate, timeouts. Each choice under "Decisions".

## Checks
Unit: each tool against scripted fakes, every refusal, keyboard typing with a wrong-letter correction, buy/sell
price mismatch stop, grind stop conditions. Live (test run): at Petalburg's Center PC: deposit the second Pokémon to
box 1 and withdraw it back; catch a wild Pokémon on Route 102 with a Poké Ball (fresh test run → verdict `counts`)
and nickname it on the keyboard (if the catch fails, retry once with the second ball, else naming stays unit-only);
buy one Potion at Petalburg's mart and sell one Poké Ball if two remain; `grind` with `target_level` = current
level + 1 on Route 102 (stops at the target).
