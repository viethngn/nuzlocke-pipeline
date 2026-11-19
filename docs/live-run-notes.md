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
