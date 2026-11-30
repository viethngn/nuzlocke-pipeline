# Double battles: design

Date: 2026-11-20. Status: approved by the owner on 2026-11-20 with the answers under "Owner's answers".

## Intent and why

The pipeline plays single battles only. `battle_turn` refuses a double battle and presses nothing, and run
tides-04 is paused at the first one (Twins Gina & Mia, Route 104 north). Seaglass has 78 double-battle trainers.
On the main path they are the Mossdeep gym (Tate & Liza, badge 7) and the Maxie fight in the Mossdeep Space Center
(badge 8), which is fought beside an NPC partner. A Nuzlocke run cannot finish without them.

The player agent must be able to play a double battle through the same tools, with the same guarantees as a single
battle: no blind press, every cursor read back, every faint of ours a death, a complete event log, and a preview
good enough to decide from.

## Goals

1. Play a trainer double battle from the first text to the end: moves with targets, switching, items, forced
   replacements after a faint, learn-move and evolution prompts afterwards.
2. Play a double battle beside an NPC partner (a "partner battle"): the player controls one Pokémon, the game
   controls the partner's.
3. A preview that covers the whole field: each of our Pokémon against each foe, each foe against each of ours,
   spread moves, and the bench.
4. The rules and the log stay correct: deaths, the level cap, the "dead are never used" rule, and the partner's
   Pokémon are never ours.
5. The walking tools stop treating double trainers as walls once doubles work.

## Non-goals

- Wild double battles (owner: not required; most GBA ROMs have none). If one is met, the tools keep refusing it
  as today.
- Link battles, the Battle Frontier's formats, and battles against two separately controlled opponents beyond what
  the game presents as an ordinary double battle.
- `grind` in double battles (it trains on wild singles).
- Modelling the partner's or the foes' AI. The preview shows what they can do, not what they will do.

## Anti-goals

- Single battles must not change: same inputs, same outputs, same tests.
- No press on a screen the tool has not identified. A double battle has more screens that look alike (two action
  menus, a target picker, a party menu that marks who is already out); a wrong A commits a move against the wrong
  target or sends out the wrong Pokémon, and neither can be undone.
- No development or testing on the real run.

## Constraints

- The standing play rules apply: tools never load a save state or write game memory on a real run; `press_buttons`
  stays a last resort; the rules engine refuses what breaks a rule before any press.
- Everything the tools read from RAM must come from the profile (discovered or decoded from the ROM), never from a
  hard-coded address.
- ROM: Seaglass 3.0 on pokeemerald-expansion 1.9.3. Battler numbering there: 0 our left, 1 foe left, 2 our right,
  3 foe right.

## Approaches

**How the player gives orders**

1. One `battle_turn` call per turn carrying an order for every Pokémon the player controls (chosen by the owner).
   All orders are checked before any press; then they are entered in sequence. A turn is never left half-entered
   by the tool: if entering the second order fails, the tool backs out with B to the first action menu when it can
   identify the screens, and reports exactly what is and is not entered.
2. One call per Pokémon. Simpler, but the game holds a half-entered turn between calls and a mistake in the second
   order means undoing the first. Rejected.
3. Hand play with `press_buttons`. No log, no checks. Rejected for anything on the main path.

**How it is built**

A. A doubles path beside the singles path (chosen). The battle state reader learns to read all four battlers; a
   new doubles driver uses the existing primitives (tap, grid cursor moves with read-back, text paging, the
   party-menu and bag drivers). The singles code keeps its shape and its tests. Cost: some logic exists twice
   (order checks, the drive loop's decisions).
B. Generalise the single-battle actor to N battlers and make singles the N=1 case. Cleaner in the end, but it
   rewrites the code a live run depends on, with 1700 tests written against the current shapes. Rejected for now;
   A does not prevent it later.

**Partner battles**

The owner asked that the case where the player is paired with an NPC and controls one Pokémon be designed in. It
is the same driver with one seat less, not a second system:

- Every battler position has a seat: `you`, `partner` or `foe`. An ordinary double has two `you` seats; a partner
  battle has one `you` and one `partner`.
- `battle_turn` takes one order per `you` seat. So in a partner battle the call looks like a single-battle call
  plus a target.
- What differs is everything around the order, listed under "Partner battles" below.

## The design

### What the player sees and sends

`get_state`, `battle_preview` and every battle result say `format`: `single`, `double` or `partner`.

In `double` and `partner` the battle block lists battlers by seat and side instead of one `you` and one `foe`:

```
battlers: [
  {pos: "left",  seat: "you",     name, species, level, hp, status, party_slot},
  {pos: "right", seat: "you" | "partner", ...},
  {pos: "foe_left",  seat: "foe", ...},
  {pos: "foe_right", seat: "foe", ...}
]
```

An empty position (fainted with nothing left to send) is listed as `empty: true`.

Orders:

```
battle_turn({"orders": [
  {"pos": "left",  "move": 1, "target": "foe_right"},
  {"pos": "right", "switch": 4}
]})
```

- One order per `you` seat that can act this turn; an order for an empty or partner position is refused.
- An order is one of: `move` (+ `target` when the move needs one), `switch` (party slot), `item` (+ `target` party
  slot, as in singles).
- `target` is `foe_left`, `foe_right`, `ally` or `self`. Whether the game opens the target picker is worked out
  live each turn (see "Game facts"): when it will open, `target` is required and must be one the picker can reach
  for that move; when it will not (a spread move, a self move, or only one other battler left), `target` may be
  left out, and one that is given must be the Pokémon the game will hit or the order is refused. The preview says
  for each move whether it needs a target now.
- `run` is not offered in a trainer battle, as in singles.
- `battle_turn({"advance": true})`, `learn_move`, `answer_prompt` and the evolution answers keep their single-battle
  form.
- A forced replacement (after a faint) is `battle_turn({"switch": n})` as in singles, once per empty position; the
  result says which position is being filled.
- Using the single-battle form (`{"move": 0}`) in a double battle is refused with a hint showing the orders form;
  the orders form in a single battle is refused the same way.

All orders are validated together before any press: unknown move slot, no PP, a disabled move, a target the move
cannot take or that is empty, two switches to the same Pokémon, a switch to a Pokémon already on the field, a
switch or item target that is dead by the rules, two orders for one position.

### Entering a turn

For each `you` seat in the game's order (left first): identify that seat's action menu (the profile tells which
battler is choosing), then enter the order with the same read-back cursor moves as singles. For a move that needs a
target the tool waits for the target picker, moves the target cursor, reads it back, and presses A only when the
cursor is on the ordered target. A move that hits several battlers opens the game's show-targets screen instead:
the tool identifies that screen and confirms it with one A. After the last order the existing drive loop pages the
turn's text to the next decision.

If anything does not match (the wrong seat's menu, a cursor that does not read back, a picker that did not open),
the tool stops pressing. When it can identify the screen it backs out by the game's own rules (B in a move menu or
a picker returns to that battler's action menu; B on the right battler's action menu cancels the left battler's
order and returns to its menu, giving back an item it had chosen) and says where it ended; when the left position
is empty, or in a partner battle, there is nothing to back out to and it stops at the current action menu. It
never confirms an order it could not verify, and its result always says which orders the game now holds.

### The preview

`battle_preview` in a double battle returns, per `you` seat: each known move against each foe (the existing damage
rows), with `needs_target`, and for a spread move the rows for every Pokémon it hits (the ally included when it
hits the ally) at spread damage. Per foe: each known move against each of our battlers and against the partner.
`switch_ins` stays per benched Pokémon, now with rows from both foes; the one-hit warning considers that both foes
can hit the same Pokémon in one turn (a KO by their two strongest hits together is a warning of its own).
Turn order is listed for all four. The catch block is absent (trainer battles only).

### The log and the rules

- Hits name attacker and target by position and identity. A spread move produces one hit per target. The battle
  text alone cannot tell two foes of one species apart, so a hit is attributed from the HP change of each battler
  together with the text; the target logged is the Pokémon that was actually hit (the game retargets when the
  ordered target has fainted). A hit that cannot be attributed is logged with the unknown fields marked, as
  singles do.
- A forced replacement result says which position is being filled and which stays empty when no Pokémon is left
  for it. A switch call with no replacement prompt open and no action menu is refused, as in singles.
- Every faint of one of our Pokémon is a death, as in singles. Deaths, level-ups and party changes are detected
  from the party as today.
- The rules engine's checks for a battle order (dead target, dead switch-in, banned item, the lead rules) are
  applied to every order in the list.
- The "dead lead" notion becomes "the Pokémon the game will send out": the first two living party members in a
  double battle.
- `DOUBLE_BATTLES_SUPPORTED` is turned on when the live checks pass; the walking tools then treat a double trainer
  like any other trainer, and `trainer_ahead` still says `double: true` so the player knows what is coming.
  Owner's ruling for a player with one Pokémon: the walk may proceed (the game does not block it); the hint may
  warn. The owner's note: a double battle does not start when the party has only one Pokémon. The builder checks
  from the ROM what the game counts there (party size or usable Pokémon) and what the trainer does instead, and
  the hint says that.

### Partner battles

- **Recognising one.** From the battle type flags (the in-game-partner bit). `format: partner`.
- **Seats.** We are the left position (battler 0); the partner is the right (battler 2) and is never ordered.
  There is one order per turn and nothing to back out to.
- **Targets.** `ally` means the partner's Pokémon. The preview shows what our spread moves do to it, and lists the
  partner's Pokémon's known moves against the foes as information (they are in the party data), marked as not
  ours to order.
- **The partner's Pokémon are not ours.** While the battle runs, the game puts the partner's Pokémon into the
  player's party slots. They are excluded from everything that treats the party as ours: no gift or catch event, no
  nickname demand, no death when they faint, no level-cap check, no Exp. Share or grind bookkeeping, never a switch
  target, never an item target. The log records the partner's Pokémon and their faints as what they are. They are
  told apart by the battle being a partner battle together with their party slots (the game writes them to the
  last three) and by not being in the run's ledger.
- **Our party is rearranged for the battle.** The game keeps only the Pokémon we chose, in the order we chose
  them, in the first slots, and restores the full party afterwards with HP and faints carried over. So during the
  battle a party slot is the slot the tools show at that moment (`switch: n` means the live slot, as in singles),
  and the engine keeps matching our Pokémon by identity, not slot, through the battle and the restore. The first
  Pokémon chosen is the one sent out.
- **Choosing who fights.** Before such a battle the game asks the player to pick part of the party. That screen
  needs a small tool of its own (`choose_party`: the slots in the order to pick them; the first leads), with the
  same cursor read-back, refused for a Pokémon dead by the rules. In expansion 1.9.3 it is the choose-three party
  screen, and cancelling it returns to the script's question. Whether Seaglass changed that script must be decoded
  from the ROM and checked live.
- **Winning and losing.** Owner's ruling: a partner battle that the partner finishes after all of ours have
  fainted counts as won. Our fainted Pokémon are dead; the run continues. The builder confirms that the game
  reports it as a win and, if the game reports otherwise, raises it instead of logging a loss.
- **After the battle** the party is whole again; the engine must not log the partner's Pokémon leaving as releases,
  nor ours returning as new.

### What must be learned from the game

Added to the profile, by decoding the ROM where possible and by discovery on a test run otherwise:

- which battler is choosing, per-battler controller state, the per-battler action and move cursors, the target
  cursor and the signature of the target picker;
- which positions are empty, and which party slot each battler is;
- the battle type bits for double, two opponents, and in-game partner;
- which moves open the target picker in a double battle (from the move's target data and this ROM's settings);
- how the party menu marks Pokémon that are out or already ordered to come in;
- for partner battles: where the partner's Pokémon sit in the party, and the party-choice screen.

### Development and testing

- Unit tests with the existing fakes, extended to four battlers, for the order checks, the entry sequence, the
  back-out, the preview, the log and the engine rules.
- Live work happens on a test run (story `pipeline-tests`) started from a copy of tides-04's saved state at the
  Twins battle, through the operator CLI with a reason. The real run is not started until doubles pass there.
  Needs the owner's OK, since it loads a save state (on the test run only).
- A partner battle cannot be reached from that state. Its driver is built and unit-tested now; its live check
  happens on a test run when a save near the Space Center exists (dev cheats are allowed on test runs), before the
  real run gets there. Until that check passes, a partner battle keeps the current refusal.

### Game facts (checked against expansion 1.9.3; Seaglass may differ and each is re-checked from the ROM)

- Battlers: 0 our left, 1 foe left, 2 our right, 3 foe right. In a partner battle we are 0, the partner 2.
- The target picker opens for a single-target move, and for a move that may target the user or an ally while the
  ally is alive. It is skipped when at most one other battler is alive, and at 0 PP. Its cursor is a battler id
  and starts on the foe's left, or the right when the left is gone. It can reach the ally, and the user for a
  move that allows it.
- A move that hits two or three battlers opens a show-targets screen that needs one A (the expansion's default
  setting; Seaglass's value is decoded).
- B on the right battler's action menu cancels the left battler's order, except when the left is absent or the
  battle has a partner. B in a move menu returns to that battler's own action menu.
- Forced replacements are asked per position, left then right; with one Pokémon left only one is asked.
- A partner battle saves the party, shows the choose-three screen, keeps the chosen three in picked order in
  slots 0 to 2, writes the partner's Pokémon to slots 3 to 5, and restores the party afterwards.
- The profile already has the controller function table (four entries) and the action-menu and move-menu
  signatures, so "who is choosing" needs no new symbol; the two selection cursors are per-battler arrays of which
  the profile holds the first entry. New: the battler-to-party-slot table, the absent-battler flags, the target
  cursor, and the signatures of the target picker and the show-targets screen.

## Staging

1. Read: four battlers, seats, formats, the profile facts. `get_state` and the preview report a double battle
   correctly; orders are still refused.
2. Play ordinary doubles: orders, targets, switches, items, replacements, the log and the rules. Live on the test
   copy of the Twins battle. Then lift the wall and resume tides-04.
3. Partner battles: seats, party exclusion, `choose_party`. Unit-tested now, live-checked later as above.

## Left to the builder

- The names of new profile symbols and how each is found.
- How the doubles driver is split into modules, and how much of the singles checks it reuses by call rather than
  by copy.
- The exact field names inside preview rows and hit records, as long as singles keep theirs.
- Frame waits, which must be measured on the test run and never assumed.

## Owner's answers (2026-11-20)

- A partner battle the partner finishes counts as won.
- A test run may be started from a copy of tides-04's save state at the Twins; only the test run loads it.
- One Pokémon and a double trainer: warn if useful, never a wall; a double battle does not start with one Pokémon
  in the party.

## Calls made by the author after the builder check (for the owner to correct)

- `target` is checked against what the game will do this turn, not against the move's data alone.
- In a partner battle a slot number means the live slot the tools show, not the slot before the battle.
- The partner's Pokémon are recognised by the battle type plus their slots plus their absence from the ledger.
- The partner's moves are shown in the preview as information.
- The log records the Pokémon actually hit when the game retargets.
