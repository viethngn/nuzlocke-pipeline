# Fix round after tides-04: design

**Why:** the real run tides-04 was lost at the sixth gym with 194 live-run items open (113 to 306 in `docs/live-run-notes.md`). The audit of 2026-11-22 (`docs/audits/2026-11-22/README.md`, six area reports beside it) reduced them to about 60 causes. This design says in what order they are fixed, under which rules, and what "done" means. Decisions: D-173 to D-180.

## Goals
- A real run is never again lost, and no Pokémon dies, because a tool showed a wrong number or took a wrong step.
- The player agent needs no hand-written list of tool faults in its prompt.
- A fresh player agent can read back what the run and the ROM have taught so far.

## Non-goals
- New features beyond the audit (Fly travel, partner-battle checks, a second ROM).
- Speed. One player, one emulator, one run.

## Anti-goals (a fix that does one of these is wrong even if it works)
- **A tool that decides.** Tools act, inform and enforce Nuzlocke rules. Who leads, when to heal, fight or avoid, which shop or Center: the player's. A fix exposes the choice (an argument, a number); it does not make it.
- **A hack fact in tool code.** Nothing specific to Seaglass or any one hack in `pipeline/`. A fix is a general rule read from the ROM's own tables or the profile. Facts true for one ROM go under `roms/<rom-id>/`.
- **A preview that shows less.** The damage preview never shows less damage against our Pokémon than the game can deal. Where an effect cannot be modelled, the row shows an upper bound and says why (D-180).
- **A fix proven only by reading.** Each round ends with checks on a test run, replaying real battles reached with minimal dev cheats (D-174, D-181, D-182).

## Approaches considered
- **A. By harm, in five rounds (chosen by the user).** What kills first, then what costs the most hand work, then the design rules, then the record and the world data, then the large and the general pieces. Each round is small enough to review and is proven before the next.
- **B. By area, all at once.** Six implementers in parallel. Fastest; nothing proven until the end, and rounds cannot be reviewed apart.
- **C. Rounds 1 and 2 only, then play.** Cheapest; leaves `grind` deciding, the record wrong, no notes.

## The rounds
Finding numbers are the merged ones in the audit README; "r3 #8" means finding 8 of area report 3. Each round gets its own plan in `docs/superpowers/plans/`, written when its turn comes, because each test run changes what the next round needs.

### Round 1: preview safety and the cap warning (audit 1 to 4)
The preview stops understating the foe, and the player sees before a battle whose exp would pass the cap.
- Unknown ability flagged and bounded; per-ROM ability effects (r3 #1). Items 283, 169.
- Turn-1 weather (r3 #2). Items 253.
- Entry hazards in switch-in rows (r3 #3).
- Growing and doubling moves (r3 #4); self-damage rows (r3 #5); known power ranges and a warning for unknown foe damage (r3 #6); moves that call other moves (r3 #7); next-turn numbers after a foe setup move (r3 #8); semi-invulnerable turns (r3 #9); 0-PP and failing moves (r3 #13). Items 114, 135, 145, 153, 171, 202, 245, 251, 254, 280.
- Exp-over-cap note in every battle (r3 #15, r5 #4). Items 300, 306.
- The log records the prediction for foe hits, and `check-log` reports any hit above the preview's top (r3 #22): the net that finds the next miss by itself.

### Round 2: the small walking, menu and packet fixes (audit 7, 9, 10, 11, 13, 14)
- Door and warp loops: four causes (r1 #1 to #4). Items 122, 127, 141, 158, 182, 209, 211, 221, 227, 236, 248, 249, 265, 266, 274, 285, 299.
- `unreachable` only before any press, `blocked` after, naming what is in the way (r1 #6). Items 142, 159, 177, 207, 214, 294.
- Party submenu with field moves (r2 #1). Items 198, 241, 252, 275, 284, 288, 304.
- `nickname` with a full party (r2 #2). Items 113, 128, 168, 185, 199, 216, 229, 258, 272.
- Evolving Pokémon's name; evolution and learn packets (r4 #1, #7, #13; r5 #1). Items 115, 121, 140, 174, 188, 192, 205, 215, 256, 273.
- Prompt detection and A presses (r2 #3; r4 #4, #5). One test run settles which of the two proposed causes holds. Items 99, 117, 123, 124, 157, 166, 173, 206, 223, 259, 260, 269, 273, 279, 286.
- Hit log: berry heal, forced switch, trainer potions, Whirlwind ending a battle (r4 #2, #3, #6, #8). D-178. Items 144, 152, 194, 231, 243, 281, 303.
- Small ones: `interact` stepping (r1 #12), menus left open after a failed walk (r2 #11), TM count and `move_learned` slots (r2 #12, #13), long dialogue cut short (r2 #16), a space in a nickname (r2 #17), lock moves timing out (r4 #12). Items 119, 156, 163, 184, 200, 233, 237, 257, 267, 270, 295.

### Round 3: tools stay tools; notes and recap; hidden knowledge shown (audit 5, 6, 15, 20)
- `grind` cut down (D-175). Items 97, 139, 154, 189, 234, 235, 251, 271, 301.
- Choices exposed: `heal_at_center` and `buy` take a target; `travel_to` honours `fight_trainers` and names trainers on the short way; two-trainer tiles (D-179); the preview drops its one assumed move and gives each row its chance to go first (r3 #14; r6 #7 to #10; r1 #13, #14). Items 109, 145, 148, 176, 197, 218, 228, 237, 262, 278, 289, 290.
- Notes and recap (D-176); the wiki read back by `area_info` and `boss_info`; `user_answer` for every solved question (r5 #9, #10; r6 #3; r1 #22). Items 149, 196, 222, 292.
- What is extracted is shown: both sides' types, ability and item in the preview; trainers' healing items in `boss_info` and the preview; a pre-battle boss preview; `area_info` lists trainers and whether they are beaten (r3 #11, #12, #16, #18; r6 #1, #16, #18). Items 134, 146, 151, 152, 169, 170, 204, 231, 232, 242, 244, 268, 302.
- Cost: compact switch-in rows in turn results; docstrings moved to `help` topics; a `step` tool; a text grid of the room; object kinds (r3 #17; r4 #11; r6 #11, #12; r1 #17). Items 161, 164, 165, 190, 195, 224, 226, 263, 282, 296, 298.
- The guide gains what a fresh player needs (r6 #20) and loses Seaglass wording (r6 #19).
- Small: multi-hit KO text (r3 #10), run odds (r3 #19), roll counts (r3 #20), effect names (r3 #23), Counter's bound (r3 #24), `take_item` on the dead (r5 #8). Items 147, 150, 172, 183, 247, 281.

### Round 4: the run record and the world data (audit 8, 12, 16, 18)
- Record: nicknames of catches sent to the PC, trainer names, gifts to the PC (D-177), scripted loans, a death inside `grind`, `check-log` rules, the cast's death line (r5 #2, #3, #5, #6, #7, #11, #12).
- Solid objects from their ROM movement type; re-extract the world graph (r1 #5). Items 142, 159, 177, 207, 209, 221, 249, 287.
- Extraction: who sets each flag and whose hide flag it is; step-trigger conditions; prompt doors; room tiles changed by scripts; obstacle tiles; holes and geysers (r1 #7, #9, #10, #11, #15, #16; r6 #4). Items 162, 178, 179, 187, 193, 197, 210, 217, 220, 225, 238, 239, 240, 250, 264, 265, 277.
- Encounter tiles from the ROM's table; the surf bit (r2 #4, #18; r1 #19). Items 125, 136, 180, 201, 213, 276.
- Knowledge fixes: building names from signs, area access, the ♂/♀ name clash (r6 #13, #15, #17). Items 108, 118, 130, 131, 138, 160, 218.

### Round 5: rotating gates and ROM independence (audit 17, 19)
- Rotating gates found by content and planned over tile plus gate positions (r1 #8). Items 293, 296, 297.
- Bosses by "the script gives a badge", not by name; HM badges and flag bases from the profile; battle text rules built from the ROM's string tables; candy exp from the ROM (r6 #5, #6, #14; r4 #9; r5 #13; r1 #21, #24). Items 186.
- Match Call screen signature (r1 #18), unspawned objects (r1 #20), the `choose_party` live check (r6 #21).

### Items with no cause found from code
143, 161/165/190, 181, 210, 212, 225, 244. Each gets a test-run check in the round that owns its area; the audit reports name the check.

## Done, per round
1. Every task has a test that fails without the fix.
2. `uv run pytest` passes.
3. The round's test-run checklist passes on a test run (story `pipeline-tests`). Each check replays a battle that exists in the game, the one where the fault happened when there is one, reached with as few `nuz dev` cheats as possible and nothing cheated inside the battle (D-181, D-182); a cheat the checklist needs and `nuz dev` lacks is a task of that round.
4. `docs/live-run-notes.md` gets a section naming the items the round closed; the decision log gets any ruling made on the way.
5. The branch is reviewed; merging stays the user's call.

A real run starts again only when the user says so, and not before round 2 is done.

## Left to the builder
File layout inside each area, helper names, and test fixtures follow what the area already does. Where a finding gives two fixes (a quick one and a general one), the general one is built unless the round's plan says otherwise.
