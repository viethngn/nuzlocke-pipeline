"""Playing guide: one source for the MCP server `instructions` string and the help() tool."""

from __future__ import annotations


GROUPS: dict[str, dict[str, str]] = {
    "look": {
        "get_state": "mode, map, position, party; detail=True adds exits and grass",
        "bag": "what you carry: items by pocket, balls, TMs and key items",
        "team": "your party in full: stats, moves, level, EXP, held item",
        "exp_share": "whether you have the Exp. Share and whether it is on",
        "running": "whether this ROM can run and whether running is on",
        "pc": "boxed Pokemon, box names and which box is the graveyard",
        "battle_preview": "damage numbers and turn order for the current battle",
        "area_info": "an area's encounters by method, odds of new families, dupes, gifts",
        "species_info": "a species' types, stats, moves, evolutions and where to find it",
        "boss_info": "a boss trainer's team, level cap and location",
        "next_boss": "the lowest-cap unbeaten gym, or the next league boss",
        "find_item": "where to get an item",
        "item_info": "what an item does, its price and pocket",
        "look": "see the game screen now (an image); not recorded",
        "screenshot": "save a screenshot into the run log for the comic writer (also shows it)",
        "help": "this guide, or which tool answers what for a topic",
        "recap": "the run so far from its log: party, the dead, used areas, your notes, open questions",
    },
    "act": {
        "walk_to": "walk to a map tile, re-planning around obstacles",
        "step": "move exactly N tiles one way (a turn is not a step), with walk_to's stops",
        "travel_to": "go to a place or map tile across maps: warps, routes, Surf/Cut/Dive gates",
        "find_encounter": "pace on grass, cave or surfed water, or keep casting a rod, until a wild battle",
        "fish": "cast a rod once at the water next to you (not live-verified yet)",
        "heal_at_center": "heal the team at a Pokemon Center, then save",
        "fly": "fly to a visited town",
        "save_game": "save the game in-game (start menu SAVE) into this run's own save file",
        "party_order": "swap two party slots (the lead is slot 0)",
        "give_item": "give a bag item to a party Pokemon to hold",
        "take_item": "take a Pokemon's held item back into the bag",
        "use_item": "field only: use a bag item on a party Pokemon: medicine, Rare Candy, stones, PP items, TMs",
        "use_repel": "use a Repel from the bag (unless the rules forbid it)",
        "set_exp_share": "switch the key-item Exp. Share on or off (read back after)",
        "set_running": "run or walk (auto-run toggle or held B, as this ROM has it)",
        "pc_deposit": "put a party Pokemon in a PC box (at a Pokemon Center PC)",
        "pc_withdraw": "take a boxed Pokemon into the party (never a dead one)",
        "pc_move": "move a boxed Pokemon to another box",
        "bury": "put a dead party Pokemon in the graveyard box",
        "bench": "box a Pokemon that is over the level cap",
        "unbench": "take a benched Pokemon back once it is under the cap",
        "grind": "wild battles on a used area with your lead and one move, up to the cap or a lower level",
        "buy": "buy an item at a Pokemon Mart (travels to one that sells it)",
        "sell": "sell a bag item to a Mart clerk",
        "nickname": "type a name on the game's keyboard (after answering yes to \"give a nickname?\")",
        "interact": "face a direction and press A on what is there",
        "advance_dialog": "press through open dialogue",
        "choose": "pick an option in an open prompt menu",
        "battle_turn": "make one battle decision: move, switch, item, run, advance",
        "catch": "throw a ball at the wild Pokemon",
        "learn_move": "answer the learn-a-move prompt",
        "answer_prompt": "answer a battle yes/no prompt (use next, nickname, shift)",
        "choose_party": "pick the 1 to 3 Pokemon that fight beside a partner, in order",
        "press_buttons": "raw key escape hatch, only when no goal tool fits",
    },
    "speak": {
        "narrate": "say something in your own voice for the run log and the comic writer",
        "ask_user": "you are stuck: log a question for the user (with a screenshot) and notify them",
        "user_answer": "record the user's answer to an ask_user question, in the log and the ROM's wiki",
    },
    "dev": {
        "dev_give_item": "test runs only: add an item to the bag",
        "dev_remove_item": "test runs only: take an item out of the bag",
        "dev_set_money": "test runs only: set the money",
        "dev_heal_party": "test runs only: heal the party, never the dead",
        "dev_set_party_mon": "test runs only: rewrite a party member (level, exp, HP, status, moves, held item)",
        "dev_add_party_mon": "test runs only: copy a party member into the first empty slot",
        "dev_set_flag": "test runs only: set or clear an event flag",
        "dev_set_var": "test runs only: set a saved game variable",
        "dev_set_badges": "test runs only: own the first N badges",
        "dev_warp": "test runs only: load a map with the player on a tile",
    },
}

HABITS: list[str] = [
    "Start or resume a stretch with `recap`, then `get_state` and `look`: trust the screen, not a note.",
    "Before you stop, leave notes with narrate(kind=\"note\", topic=...) (`narrate`); `recap` reads them back. A lesson true for every run of this ROM gets rom=True: `area_info` and `boss_info` read it back as notes.",
    "When stuck (a puzzle, a rules doubt, a wall no tool gets past), call `ask_user` (a battle ruling as kind=\"rules\"), stop pressing buttons and ask in chat. Every answer, from the user or the controller, MUST be recorded with `user_answer`: an answer left in chat stays open in `recap` for the next player.",
    "Before a boss, boss_info(name, vs_party=True) (`boss_info`): matchup is each boss Pokémon's best hit on each living member and back (worst case over its unknown nature and abilities; singles numbers), exp what its team could give each member; its items are the bag items it may use (`battle_preview` trainer_items: what is left). In doubles every Pokémon of yours sent out gains exp.",
    "Look first: `team` and `bag`, `area_info` before an encounter, `species_info` before a catch or evolution, `item_info` for an unknown item.",
    "Call `battle_preview` before each turn: goes_first: who moves first; goes_first_unless: foe moves that still beat you; unknown damage is never safe; could_be_up_to is a bound; in a wild battle run is the chance to flee or what blocks it.",
    "Before a switch read switch_ins in `battle_preview`: hp after entry hazards and the foe's moves against each bench Pokémon; a warning means it faints on entry, one hit can KO it or a damage is unknown.",
    "Before a team, training, an encounter or a boss: help(\"strategy\") (`help`).",
    "Use `travel_to` across maps, `walk_to` inside one. `step` moves exactly one tile per count. With `press_buttons`, the first tap in a new direction only turns.",
    "Walks avoid unbeaten trainers' sight. A trainer_ahead stop: check `team`, then another way or fight_trainers=True; double: true is a double battle (battle_turn orders). A two_trainers stop: one double battle against both, crossed with fight_trainers=True only when no other way exists.",
    "A long detour stops (detour: true, detour_steps): take the short way (fight_trainers=True) or the long one (detour_limit=None) on `walk_to`, `travel_to` or `heal_at_center`.",
    "`find_encounter` without purpose takes an unused area's encounter; purpose=\"grind\" and `grind` battle only on used areas.",
    "`grind` fights with your lead and the move you name, never past the cap, and hands the battle back on any danger, on a KO past the cap, on a shiny or on no PP: then you switch, run or fight with `battle_turn`.",
    "`heal_at_center` heals and saves (town= picks the Center); its hint lists each status and the cure. `save_game` saves at other moments: a safety copy, not an undo (no tool loads it).",
    "Name Pokémon by nickname in every slot argument (`battle_turn`, `use_item`, `pc_deposit`...); every index counts from 0, as `team` and `pc` show.",
    "Used areas: `travel_to` on_wild=\"run\" flees wild battles; `use_repel` avoids them.",
    "`buy` goes to a Mart whose clerk sells the item (town= picks one). `find_item` says where an item is.",
    "Pass `reason` on act tools for real decisions; `narrate` story moments: plans, reactions, deaths, wins.",
    "After a gym badge or at the run's end, `narrate` a goodbye (the episode, who carried it, who fell, what is next, see you next episode), then stop the stretch and report.",
    "A watchdog block means many calls changed nothing: change approach. Never use `press_buttons` when a goal tool exists.",
    "The start of a new game (title screen and main menu, intro speech, wall clock, starter bag) has no goal tool: there, and only there, use `press_buttons` one press at a time with `look` before and after (help(\"new_game\")).",
    "rule_check_failed or cap_unknown: rules unread, nothing pressed; check `get_state` or `team`, retry or `ask_user`. heal_at_center, find_encounter, fish and grind go ahead and say checks_not_run in rules.warnings (a dead Pokémon the nurse would revive: `bury` it).",
    "double_battle_unsupported (a wild double battle): nothing was pressed; never `press_buttons` there; call `ask_user`.",
    "Before a battle beside a partner pick who fights with `choose_party`; in it order only your own: a row with partner: true is the partner's.",
    "In a double battle call `battle_preview` first; one `battle_turn` carries an order for each of your Pokémon that can act; a refused order presses nothing; give a target only on needs_target (help(\"doubles\")).",
]

TOPICS: dict[str, dict] = {
    "items": {"question": "What is this item, where do I get it, what do I carry?",
              "tools": {"item_info": "what an item does", "find_item": "where to get it", "bag": "what you carry"},
              "details": {
               "find_item": "`obstacles`: field-move obstacles (`obstacle`: rock_smash) whose script can hand it out when "
                            "cleared; `one_of_several`: it gives this or another item, not surely this one, or nothing.",
               "item_info": "`same_name`: the ids of other items with this name (two items can share one, with other "
                            "effects). A shared name means the one in your bag; with neither there it is refused with "
                            "the ids: pass one. `in_bag` counts this id alone. The tools that use, give, sell or throw "
                            "an item take the one in your bag too, `buy` the one a shop sells.",
               "bag": "Each item's effect line reads like \"heals 20 HP\" or \"teaches Surf\"; an HM says whether the "
                      "badge for its field use is owned. Pockets named only from the game's table order carry "
                      "`unverified: true`; undiscovered pockets are listed under `not_discovered`."}},
    "team": {"question": "What can my Pokemon do?",
             "tools": {"team": "party stats, moves, EXP", "species_info": "a species' moves and evolutions",
                       "battle_preview": "numbers in the current battle"}},
    "pc": {"question": "Who is in storage, and how do I move them?",
           "tools": {"pc": "boxed Pokemon, box names and the graveyard box",
                     "pc_deposit": "party -> box", "pc_withdraw": "box -> party", "pc_move": "box -> box",
                     "bury": "dead party Pokemon -> graveyard box", "bench": "over-cap Pokemon -> a box",
                     "unbench": "benched Pokemon -> party, once it is under the cap"}},
    "nicknames": {"question": "What should I name this Pokemon? (the run's naming theme is in the result of `nickname` and of this topic)",
                  "tools": {"nickname": "type the name on the game's keyboard once the prompt is answered yes",
                            "answer_prompt": "answer yes to \"Give a nickname to the captured X?\" first",
                            "team": "names already used in the party", "pc": "names already used in the boxes"}},
    "ask_user": {"question": "I am stuck: how do I ask the user, and what happens to the answer?",
                 "tools": {"ask_user": "log the question (kind puzzle, rules or other) with a screenshot and notify the user; returns a qid",
                           "user_answer": "record the answer: a log event and a line in the ROM's wiki (area page, or rulings for rules)"}},
    "encounters": {"question": "What can I catch here, and should I?",
                   "tools": {"area_info": "encounters, odds of new families, dupes",
                             "species_info": "what a species is and where else it lives",
                             "catch": "throw the ball"},
                   "details": {
                    "area_info": "Methods: land, water, hidden, old_rod, good_rod, super_rod, rock_smash. Each has `open`"
                                 " (now) or `opens` (what it needs: HM + badge for Surf/Rock Smash, the rod), the species"
                                 " grouped by evolution family with each family's chance %, level range, `new` (family "
                                 "not yet caught) and `odds_new`: the chance % of each family that is still new, "
                                 "renormalised after the dupes clause (empty and `all_caught` when nothing new remains; "
                                 "null with `unknown: [\"odds_new\"]` when the slots have no chances, as for `hidden`). "
                                 "`rom_note`: this ROM's word on the method (e.g. another action that starts the same "
                                 "encounter). "
                                 "Gifts and statics: one with `choice` is one of several (`starter`: the starter pick); "
                                 "a static with raised stats at the start of its battle has `starting_boosts`; "
                                 "one with `flag` is a map object only while its hide flag is clear (`shown` with the "
                                 "emulator). Run-state fields are left out without an active run. `reachable_now` (with the emulator; not for an "
                                 "event-only area or a used encounter): a way behind a game variable (a boat ride) whose "
                                 "condition reads holding now and that reaches the area ahead of `first_segment`: \"<way>, "
                                 "offered now (<check> reads <value>)\", or \"may be offered (...): <why>\" when its script "
                                 "checks story flags not known set (as travel_to says). `gates` (with the emulator): each "
                                 "story-flag or carried-item gate on the area's maps that reads closed now, with why (travel_to's "
                                 "text: the object that blocks and what sets its flag, or the item needed); an unread flag is "
                                 "left out. `trainers`: the area's "
                                 "trainers by map name, keyed \"Name (group.num)\" when several maps share a name "
                                 "(travel_to takes the group.num). Each row is {name, at: [[x, y], ...] (empty with "
                                 "at_unknown when a script starts the battle), double (only when true), team: [\"Species "
                                 "LvN\"], with \"(starts with ...)\" when it starts the battle with raised stats (left out once beaten; \"unknown\" without trainer data), beaten (the game's "
                                 "trainer flag; null with beaten_unknown when it cannot be read; absent with no game "
                                 "state)}. Every rival variant (each starter's and each player gender's fight) is listed, "
                                 "none left out: which one you face is your call. A rival row carries the ROM's tags: "
                                 "`for_starter` (the player's starter the fight is for) and `player_gender`, each when "
                                 "the data gives it. `step_triggers` {map name: [[x, y], ...]}: the tiles where a step starts a trainer "
                                 "battle, nobody to talk to there (whose: boss_info's `at` for a boss). "
                                 "`segment_conflict` {level, reach, why}: the segment from levels and the one from the "
                                 "world graph disagree; `why` names gates with no path around them (ways a story event "
                                 "holds closed, an NPC in the way, are not counted), a story script (a "
                                 "ride or warp) whose opening segment is not read, or a story script offered by a hidden"
                                 " object or run behind a game variable that may reach it at an earlier segment, or a gate closing every way "
                                 "whose opening is not placed (the segment is then no earlier than where that way is "
                                 "reached). It informs only. `notes`: this area's page in the ROM's wiki, newest lines last,"
                                 " whole lines up to about 4,000 characters (`notes_left_out` counts the older lines left"
                                 " out): solved user questions (`Q: .. A: ..`) and notes kept with narrate(kind=\"note\", "
                                 "rom=True) (`[topic]: text`). A line ending in \"(test run)\" was written by a test run, "
                                 "not confirmed by a real one. A line ending in \"(from run <run id>)\" was written by "
                                 "another run of this ROM (the wiki is shared by every run of it): its question, answer "
                                 "or party was that run's, not this one's. No page, no `notes`. Ids keep the gender "
                                 "signs as \"-m\" / \"-f\" (\"nidoran-m\"); older ids still find their area or boss."}},
    "bosses": {"question": "What am I about to fight?",
               "tools": {"next_boss": "the next boss and level cap", "boss_info": "any boss by name"},
               "details": {
                "boss_info": "`team` is the trainer's party list (its team sheet, `team_note` says so), not the order "
                             "it sends them out, and in a double battle the first two are not necessarily the two "
                             "leads. Team rows: species,`species_id` (several forms share one species name), level, moves, "
                             "item, `ability` or `ability_one_of` (the slot 0 or 1 abilities a Pokemon with no set "
                             "ability may have; `may_include_hidden: true` when the ROM data cannot tell the hidden "
                             "slot apart) and `ivs`; `nature` when the ROM gives it, and `ability_basis: \"rule\"` when `ability` "
                             "comes from the engine's rule for an empty ability field (it may be the hidden one). A row's "
                             "`starting_boosts` {stat: stages}: raised stats it starts the battle with (the game says its aura "
                             "flared to life); the team's `starting_boosts` says it in words: \"none\", what the first foe "
                             "sent out starts with, \"unknown\", or \"not extracted\" (no data: not the same as none); with vs_party, `matchup_note` says when the "
                             "numbers do not count them. "
                             "Compact team lines add \"(starts with ...)\". `items`: the trainer's bag (the items it may use; "
                             "[] with `items_note` when this run's trainers use none; "
                             "\"unknown\" without its trainer data). `at`: a list of {map, map_name, x, y} where the "
                             "boss stands, or with `step_trigger: true` a tile that starts the battle when you step on it, "
                             "nobody to talk to there (empty, with `at_unknown: true`, when the data has none). Also `maps`, "
                             "`segment`, `cap` (this boss's own segment cap), `kind`, `class`. `level_cap`, once at the "
                             "top: the cap in force now (null with `unknown` or `level_cap_lifted`, as in `team`): the highest "
                             "level of the leader's team that applies now. `level_cap_unsure` {why, by_team: {id: cap}} "
                             "beside it (`cap_unsure` in next_boss): which team applies is not read, so the lowest that "
                             "may apply counts; keep to it. `notes`: the ROM wiki lines of the boss's areas that"
                             " name it (its name as written or in capitals, or its id in a note's topic), as "
                             "area_info's `notes` (`notes_left_out`). An id gives that sheet in full and every other team of the name in `other_teams`. A name gives its "
                             "upcoming fight: the entries of that name with the same segment and the same maps, the "
                             "first (segment order, then the ROM's order within a segment) not beaten after the last beaten one, by the "
                             "game's trainer flags (unread: the run's wins; no run log: the first not behind the badge count). A "
                             "rival whose name the ROM leaves to the player is \"Rival\" here. One sheet comes flat as above; several "
                             "(variants: every starter and both player genders, none left out) come as {name, "
                             "segment, sheets: [each in full], note} (what all sheets share, `team_note` and `notes`, is given once beside "
                             "them): which one you face is your call. BEFORE ANY BOSS, RIVAL, ELITE FOUR MEMBER OR "
                             "CHAMPION READ EVERY TEAM LISTED AND PLAN AGAINST ALL THAT COULD APPLY. Where the boss's "
                             "script picks the team, each sheet has `when` (paths of {flag, set} / {var, op, value} "
                             "checks: picked when every check of one path holds; null: not read) and `applies` (true, "
                             "false or null = not read, by the flags now: it changes when you beat another leader "
                             "first); `flags` says whose battle sets them. The name's other teams are `other_teams`: [{id, segment, "
                             "what (same fight, a rematch and how that is known, beaten, not beaten though a later one is, that not known (a name gives `beaten_unknown` beside its fight then), the upcoming or a later fight, "
                             "or not known), when?, applies?, maps, team: [\"Species LvN @ item: moves\"]}]; its id gives "
                             "IVs and abilities. Every fight behind the run: {name, note, other_teams}. A name "
                             "whose entries have no segment at all returns {error, did_you_mean: [every id], matches: "
                             "[{id, name, class, segment, kind, maps, team: [\"Species LvN @ item: moves\"], for_starter?, "
                             "player_gender?}]}. A rival fight (view or match) carries the ROM's tags as data: "
                             "`for_starter`, the player's starter species the fight is for, and `player_gender`, each "
                             "when the data gives it. "
                             "vs_party=True adds `matchup`: per boss Pokemon {foe, level, item, ability or "
                             "ability_one_of, nature, field?, vs: [{name, foe_best, my_best, faster, warnings?}]}, "
                             "one entry per living party member of yours (the dead, a partner's and unreadable slots "
                             "left out). `foe_best`: the foe's best hit on it (move, maxPct, critMaxPct, ko, "
                             "kills_on_rolls, goes_first, survives_at_1 / may_survive_at_1; `grows_to` / `power_assumed` for a "
                             "growing move (Rollout, Ice Ball, Fury Cutter): it is ranked by its top step, `maxPct` "
                             "its next hit; `fails` when none of its hits would work, and why; `fallback` when the calc used a stand-in; `could_be_up_to` when the"
                             " foe's ability is not modelled; `bounds` [{move, up_to, why}] for moves whose damage is"
                             " only bounded, such as Counter or Bide; `unknown` names foe moves whose damage is "
                             "unknown: not known to be safe). `my_best`: your best hit on the foe (move, maxPct, ko; "
                             "`may_survive_at_1` when an ability it may have can leave it at 1 HP). `faster`: you, "
                             "foe or tie (`faster_uncertain`: the badges are unread, so who is faster is not certain). `warnings`: the battle preview's warnings, such as a priority move that "
                             "goes first and can KO, and the foe's best hit after one use of a setup move. Each foe "
                             "is built from the ROM tables: its IVs, `starting_boosts`, EVs 0 (or, when `evs` is on its row, the EVs this run's trainers get at "
                             "your badge count now: a later boss will have more), full HP, turn 1; your Pokemon at their "
                             "current HP and status. A foe whose ability or nature is not known is computed with each"
                             " possible ability and with natures that raise each of its stats; every number is the "
                             "worst for you (nature: \"unknown: worst case shown\"; a known nature is used as it is). "
                             "`worst_case_over` on a foe row names what was unknown and run at its worst for you "
                             "(\"abilities A, B\", \"ability (unknown, not modelled)\", \"nature\"): why a number can be "
                             "well above the one in battle. `foe_best.by_ability`: the one possible ability whose runs "
                             "gave that top hit (absent when another ability gives the same). A foe's Intimidate is counted "
                             "(your Attack -1); weather or terrain its ability sets on entry is counted both ways and"
                             " `field` says so. The numbers are for a single battle: in a double battle spread moves "
                             "do less. A six-Pokemon boss gives about 9,000 to 13,000 characters. Numbers only: they "
                             "pick no lead and no move. `exp`: {members: [{name, level, cap, exp_to_next, gain_up_to,"
                             " passes_cap}], note}: for each living member at or under the cap, the exp the whole "
                             "boss team could give it (as if it took every KO: an upper bound) and whether that "
                             "passes the cap; null numbers when a foe's exp is not known; `over_cap` [{name, level, cap}]: "
                             "living members over the cap now, left out of `members` and named in the note. Where the game's own cap is read and holds, the note says at which level exp stops. A name "
                             "match tells the gender signs apart (\"nidoran m\" works); a boss whose name is a common "
                             "word is found in notes only in capitals, capitalised mid-sentence, as a possessive or "
                             "alone at a sentence start, or by its [topic] id. "
                             "Without the emulator "
                             "`matchup` is {error}; without a run `exp` is {error}. With no boss of that name or id, "
                             "it shows any trainer of that name from the ROM's trainer table (`kind: \"trainer\"`, "
                             "`boss: false`, `segment: null`, `cap: null`); several such trainers give `matches` (each with its full `team`) and "
                             "`did_you_mean` with ids like \"<name>-<trainer id>\".",
                "next_boss": "Without readable badges, or while the game reads badges the run's log has not recorded yet (a run "
                             "started from a save, until an action), it returns {error} with `unknown` (`team` then has "
                             "`level_cap` null and marks no one over it); past the last badge, when "
                             "the log cannot tell which league boss is next, {error, did_you_mean}; `assumed_badges: "
                             "0` without a run. `boss` is the segment boss's fight as boss_info gives it by name: "
                             "flat for one sheet, `sheets` for several, the name's `other_teams`, without `level_cap`: the top "
                             "`cap` is the one in force (`cap_unsure`: see boss_info). Read every team listed, not only "
                             "the one that `applies`."}},
    "rules": {"question": "What do the Nuzlocke rules allow?",
              "tools": {"area_info": "whether the area's encounter is used and what counts as a dupe",
                        "catch": "refuses throws the rules block (see its `rules` block)",
                        "get_state": "run state",
                        "team": "each Pokemon's standing: dead, over the level cap, how and where it was obtained (none for a "
                                "battle partner's: `partner`)",
                        "pc": "which box is the graveyard for fallen Pokemon"},
              "gifts_and_loans": [
                  "With the shiny clause on, a shiny gift is always usable and uses no area. Any other "
                  "gift that arrives after its area's encounter was used is kept and named but never fielded "
                  "(D-177): pc_withdraw, unbench, choose_party, party_order into the lead, a battle switch, "
                  "find_encounter / fish while it is the lead, and grind while it is anywhere in the party refuse with "
                  "rule_blocked (\"... it is kept but never fielded (D-177)\"). If one lands in the party, deposit it with pc_deposit at once: the "
                  "gift's result, `team` and `get_state` warn while it stays. A battle that sends it out at its start (a "
                  "double battle sends out two) goes on and it may fight (a rule_note); after that battle every result"
                  " says to box it, and find_encounter, fish, grind and walk_to / travel_to / step with fight_trainers "
                  "are refused until it is deposited (walking to a PC is not) (D-209). If the rest faint and the game "
                  "sends it out (no other living Pokemon of yours can come out), it is a white-out under the run's "
                  "white-out rule: under run_ends the run ends (run_end, lost); beside a partner the battle's end "
                  "decides. In a wild battle answer no at \"Use next POKeMON?\" and flee: yes is refused. With the run's "
                  "rule static_and_gift_count off, no gift is unusable.",
                  "Pokemon a script lends you (yours left the party with no PC tool, faint or death, and others took "
                  "their place) are a loan: never the run's, they use no area, and their faints are no deaths.",
                  "An in-game trade is no loan: when the one who arrives carries the original-trainer id and species "
                  "of an entry of the ROM's trade table and the one who left is the species it asks for, the newcomer "
                  "is a gift (judged by the gift rules above; `in_game_trade` on the gift names who was given).",
                  "A gift sent straight to the PC has an unknown level in the log."]},
    "new_game": {"question": "The game just started: how do I get through the scenes no tool knows?",
                 "tools": {"look": "see the screen before and after every press (get_state says mode unknown here)",
                           "press_buttons": "one press at a time, only in these scenes",
                           "nickname": "the naming keyboard for your own name",
                           "ask_user": "a screen you do not recognise"},
                 "scenes": ["title screen and main menu (CONTINUE / NEW GAME / OPTION): at the title screen "
                            "(get_state `screen: \"title\"`) press Start once; at the main menu (`screen: "
                            "\"main_menu\"`) CONTINUE (A on the top entry) resumes a saved game, NEW GAME starts over",
                            "intro speech (the professor, the player model, the name)",
                            "wall clock in the bedroom",
                            "starter bag (a full-screen chooser; `choose` does not see it)"]},
    "doubles": {"question": "How do I play a double battle?",
                "tools": {"battle_preview": "the numbers, by position (left, right, foe_left, foe_right)",
                          "battle_turn": "one order per Pokemon of yours that acts, all in one call",
                          "ask_user": "a battle the tools refuse"},
                "steps": [
                    "Call `battle_preview` first. `mine`: per seat of yours (left, right), one row per move; "
                    "`needs_target: true` means the move opens the target picker; `vs` is its damage per target "
                    "(its keys are the targets it can take); a row with `refused` is a move battle_turn refuses. "
                    "`theirs`: each foe's moves against each of your seats. `switch_ins`: what each foe does to each "
                    "bench Pokemon as it comes in, with a `warning` when one hit or both foes together can KO it. "
                    "`order`: by speed (`tie` means the game picks at random); `priority` lists a battler's moves outside "
                    "priority 0: they go before every lower priority, whatever the speed.",
                    "One battle_turn orders every Pokemon of yours that gets a menu this turn: "
                    "{\"orders\": [{\"pos\": \"left\", \"move\": 1, \"target\": \"foe_right\"}, "
                    "{\"pos\": \"right\", \"switch\": 4}]}; an item is {\"pos\": \"left\", \"item\": \"Potion\", "
                    "\"target\": 2} (a party slot, counted from 0). A slot can be the Pokémon's nickname instead, "
                    "which is safer: {\"pos\": \"right\", \"switch\": \"Harpoon\"}, {\"pos\": \"left\", \"item\": "
                    "\"Potion\", \"target\": \"Buoybell\"}; the result's `resolved` names who each slot went to. Leave out a position that is empty or gets no menu (recharge, a "
                    "locked move, Bide).",
                    "Give a move's `target` (foe_left, foe_right, ally, self) only when its row says needs_target, "
                    "and then one of its `vs` keys; otherwise leave it out.",
                    "Every order is checked before any press: a refused order (`refused`, with a hint each) presses "
                    "nothing. When an order fails after another was entered, the tool backs out: `held` lists the "
                    "orders the game still holds, `unknown` those it could not tell, `at` where it stopped. A call "
                    "made at the right's menu while the left can act takes the held left order back first.",
                    "When one of yours faints: interrupted/choose_switch with `position` (whose party menu is open) "
                    "and `empty` (positions that stay empty); battle_turn({\"switch\": n}) fills it (with two to "
                    "fill, another choose_switch follows).",
                    "Beside a partner (format partner): `choose_party` picks who fights, then only the left position is "
                    "yours to order; party rows with partner: true are the partner's, never yours to send out.",
                    "Still refused: a wild double battle (double_battle_unsupported, "
                    "nothing pressed: `ask_user`). A walk's stop with two_trainers is a tile two trainers see at once: "
                    "with fight_trainers=True it is crossed only when no other way exists, and with two usable Pokemon "
                    "that starts one double battle against both; if one faces away as you step (a turner), two "
                    "battles in a row instead, with no turn on the field between (party_order cannot run there)."]},
    "walking": {"question": "How do I get somewhere, and why did a walk stop?",
        "tools": {
            "get_state": "where you are, the room's objects (detail=True) and a text grid (detail=\"grid\")",
            "walk_to": "a tile of this map",
            "step": "exactly N tiles one way",
            "travel_to": "a place on another map",
            "find_encounter": "pace or cast until a wild battle",
            "fish": "one cast",
            "heal_at_center": "a Pokemon Center heal",
            "fly": "a visited town, by Fly"},
        "details": {
            "get_state": "`map_name` is the map's own name (indoors \"<town>: Gym\", \"<town>: building (door at x,y)\")."
                         " With the start menu open, mode is `menu` and `menu` is `start` (every tool result's state says so"
                         " too; every act tool but press_buttons refuses with failed/menu_open, nothing pressed: "
                         "press_buttons([\"B\"]) closes it). `battle`: {phase, you: "
                         "{name, hp, status}, foe: {...}, prompt_kind (when a yes/no prompt is open; with "
                         "`prompt_basis`: \"script\" when the battle script's own state said a yes/no box is up, "
                         "\"text\" when only the question's text did)}; in a double "
                         "battle also `format` (double|partner), `chooser` and `battlers` [{pos, seat, name, species,"
                         " level, hp, status, party_slot (from 0), empty?}]. `map` [group, num] and `pos` [x, y] have the same "
                         "keys with or without detail. detail=True gives every state field but one at its default (left out: null or "
                         "unread, empty text, no prompt, false flags; a Pokemon's 0 held item and status, no EVs or PP "
                         "Ups, not an egg, not shiny). detail=True `objects`: every object of "
                         "the map from the ROM's templates, each {id, at, live, kind}. `live: false` comes with `spawned: false`: "
                         "the game has not spawned it yet (too far from the camera), so `at` is its map spot; it is "
                         "there, walk closer to see it. `wanders: true`: it walks around, so `at` is a snapshot. kind: trainer (`trainer`: its class and name, or every trainer its script can fight joined by \" / \" when the script branches (the starter, the player's gender; none picked); `beaten`: true once any of them is;`sight` and `can_face`, the ways it can look, "
                         "for a trainer that battles on sight), item (`item`), gift_item (an NPC giving `item`), gift or static (a Pokemon, `species`; with `flag` and `shown` in area_info when a hide flag decides whether it is there), npc, or "
                         "unknown (no events data, or a live object with no template). `taken` on items, gifts and "
                         "statics says whether its flag is set. `beaten: null` comes with `beaten_unknown`: \"no "
                         "flags\" (flags unread), \"no trainer id\" or \"no trainer flag base (profile "
                         "mechanics.flag_bases) or the flag is past the flags read\". A taken item ball or a gone NPC is not listed; "
                         "signs are not listed. Outside the overworld and dialogue there is no `objects` but "
                         "`objects_unavailable`. detail=\"grid\" adds `grid`: {origin, rows, legend, sight_unmarked?, "
                         "sight_unmarked_more?}: 15 x 11 tiles around you, one string per row; a cell's map x, y = "
                         "origin + (column, row). `legend` explains the marks (@ you, # wall, . floor, \" tall grass, "
                         "~ water, v^<> ledge, D warp, ? special tile, ! floor an unbeaten trainer sees, T B I O U "
                         "objects: capitals seen now, lower case the ROM's spot, maybe gone); heights (bridges) are "
                         "not drawn. `sight_unmarked`: up to 3 sighted tiles [x, y] that carry another mark (grass, a"
                         " ledge, water, an object), `sight_unmarked_more` how many more. It shows the room; it plans"
                         " no route. In another mode `grid` is {error}. A `detail` other than true, false or \"grid\" "
                         "returns {error}. detail=True `tall_grass` (the old key name is kept) lists the nearest land "
                         "encounter tiles: grass, sand, ash, cave floor and whatever else the ROM's tile table marks "
                         "for wild battles (without the table, a hand list of tile kinds); `water` the same for water encounter "
                         "tiles (surf). `player_gender`: \"male\", "
                         "\"female\", or null when it cannot be read. `screen`: \"title\" at the title screen, "
                         "\"main_menu\" at the CONTINUE / NEW GAME menu (mode stays unknown on both; no tool presses "
                         "there: help(\"new_game\")), \"pokenav\" while the PokéNav itself is open (mode unknown; no tool "
                         "drives it: every act tool but press_buttons refuses with failed/pokenav_open, nothing "
                         "pressed; A turns a call's pages and ends it after the last one, B backs out), \"mart_list\" in a shop's BUY list (`buy` works from it), "
                         "\"bag_choose\" when a script opened the bag for you to choose an item (use_item(item) picks it), \"match_call\" "
                         "while a PokéNav Match Call is up; the plain call shows"
                         " it only when known, detail=True too with `call_waits`: true when that "
                         "call's page waits for A. `party_note` (`team` too): the game is moving a Pokemon in or out of the party "
                         "right now, so read it again before taking anyone for gone. During a Match Call mode is dialogue with the call's text once its "
                         "message prints (the ringing \"……\" page has no text): advance_dialog pages it. In a dialogue "
                         "`options` names a script's open list (a scrolling one; where this ROM's profile knows its lists also a plain choice, the Repels offered "
                         "when one wears off, the PC's menu), top first (choose(n) or choose(name) picks); `note` says what the "
                         "read cannot tell: a list whose names it cannot read, a call whose text it cannot read, or the "
                         "controls held with no message on screen (a door, a fade). In a room with "
                         "rotating gates the grid draws each arm from the positions read now: `=` an arm on the tile's "
                         "top edge, `|` on its left edge, `+` both (the legend says so); `grid.gates_unread` (no arm "
                         "drawn) when they cannot be read.",
            "walk_to": "interrupted/battle: a wild battle the last step started (waited for), or a call made while a "
                       "battle is open or starting (nothing pressed); interrupted/choice_prompt when that battle shows "
                       "a learn-move question (answer it with learn_move). failed/not_in_overworld: a message, menu or "
                       "cutscene; the hint says what the screen is. A warp target counts as reached only on the map "
                       "it leads to (a warp whose destination a script sets: on any map); landing anywhere else is "
                       "interrupted/wrong_warp with `from_tile` (the tile pressed from) and the map entered in the "
                       "hint. interrupted/map_changed: another map was entered before the goal. `grass`: {avoided: "
                       "false, needed: true} when the only way was through tall grass (a wild battle may start); "
                       "`grass.note` says the area is unused and a wild battle there will count. Trainers: an "
                       "unbeaten trainer's sight (range and the ways it can face, from the ROM; stopped by a wall or "
                       "a change of elevation; a turning trainer sees only the way it faces when you step, so one on "
                       "`on_path` may let you pass; an unreadable beaten flag counts as unbeaten) is avoided when "
                       "there is a way around; when the only way crosses one, the walk stops on the tile before with "
                       "interrupted/trainer_ahead (the trainer, its team and your party in the hint) unless "
                       "fight_trainers=True, which takes the short way and fights whoever sees it. fight_trainers=True "
                       "never goes looking for trainers: it only stops walking around their sight; to fight a trainer "
                       "off the way, walk_to a tile it sees. `on_path` lists every trainer that could see a tile of "
                       "the way, so it can name more than will fight. `trainers`: "
                       "{avoided, on_path: [{trainer, at, team (\"Species Lv (held item)\"), items (the healing and "
                       "battle items in its bag, from the ROM's trainer data; [] with items_note when this run's trainers use none), double?}]} when the map has an "
                       "unbeaten trainer; an unknown trainer shows its name only. A double-battle trainer (its ROM "
                       "flag) is avoided and fought like any: its stop has `double: true` and the hint says to play "
                       "it with battle_turn({\"orders\": [...]}), and, with fewer than two usable Pokemon, that the "
                       "game does not start a double battle then. A tile two unbeaten trainers see at once (one "
                       "double battle against both) is walked around; when it is the only way the walk stops before "
                       "it with trainer_ahead, `double: true`, `two_trainers: true` and both trainers named, unless "
                       "fight_trainers=True (then it walks in; with two usable Pokemon that starts one double battle "
                       "against both, or, if one faces away as you step, two battles in a row with no turn on the "
                       "field between: both start with the order you step in with). Sight is judged as the game does: an object that never moves (a live one, standing in the "
                       "line) blocks a trainer's view past it; a trainer that walks (its ROM movement type has a range) "
                       "is taken to see from every tile of its range; and the trainers are read again after each press "
                       "(one that moved, appeared or stepped aside replans the way on). A single trainer's stop also "
                       "names, with `two_trainers: true`, a tile two trainers see at once that the way "
                       "fight_trainers=True would walk then crosses. detour_limit (default 1.5): before the first step, if the way around unbeaten "
                       "trainers' sight is longer than detour_limit x the short way, it stops with "
                       "interrupted/trainer_ahead and `detour: true`, nothing pressed; `trainers.detour_steps` is the"
                       " extra steps and `trainers.short_way` names the trainers only the short way meets; the hint "
                       "also names any trainer the way around still passes. Call again with fight_trainers=True (the "
                       "short way) or detour_limit=None (walk around). None never stops for a detour; 0 stops on any."
                       " A done walk that detoured reports `trainers.detour_steps`; a replan after a bump never stops"
                       " for a detour. Encounter tiles: when the way crosses an unused area's land encounter tiles "
                       "or water while surfing (whatever avoid_grass says; in a cave there is no way around) it stops"
                       " before the first one with interrupted/encounter_at_risk only when that encounter is at risk (no "
                       "Poke Balls, a dead lead or one below half HP, or one Pokemon alive while another waits in the"
                       " PC) unless confirm=True; otherwise it walks in and `grass.note` says the encounter counts. A "
                       "surfer's way that gets off onto land is judged by the land encounter; an encounter check that "
                       "cannot be read stops too (encounter_at_risk, \"the encounter rules could not be checked: "
                       "...\"): call again with confirm=True to go anyway. "
                       "failed/current_drift: a water current pushed you off the path again and again (pick a target "
                       "downstream or go around). A walk that ends on a current waits until the current lets go "
                       "(bounded) before it judges the goal: interrupted/carried when it carried you off the goal tile "
                       "(the goal is on the current: pick a calm tile), interrupted/still_moving when it still carried "
                       "you at the last read (look first). "
                       "failed/unreachable (nothing pressed): the hint says what blocks the tile (the nearest tile "
                       "you can reach, or walls, water, ledges), and names a step trigger that changes the room's tiles when stepped on now "
                       "(a bridge that appears; also in travel_to's no_path): it may open the way. On ice a press slides you until a tile that is not ice, a wall "
                       "or an object ends it: the walk plans each slide as one step, judges every tile it crosses, and "
                       "plans again from where you stand when something else ended it; an ice tile no slide ends on can "
                       "not be reached. A never-moving object too far off to be loaded counts as standing at its place in the "
                       "ROM (the hint says so when it is why: walk nearer to check); one that may have moved since (a beaten trainer "
                       "who walked up to you, an object a script moves) is passed only when no other way is left, and the walk "
                       "ends failed/blocked, naming it, if it stands there after all. interrupted/still_moving: a slide had not ended at the last read. A muddy slope is crossed only downhill (it slides you "
                       "to its foot; up only on the Mach Bike at full speed) and an Acro Bike tile (a bumpy slope, a "
                       "rail) or a cracked floor is a wall on foot: walk_to and step do not ride (travel_to "
                       "rides the Mach Bike), and the hint says when one is why. On the Mach Bike walk_to moves a tile a "
                       "press as on foot (it never holds a direction). failed/blocked after the walk has moved: `blocked: "
                       "[[x, y, dir], ...]` (the steps that did not move you, in order: the last one stopped the "
                       "walk, the earlier ones were walked around), `moved: {from, steps}` and a hint naming, for "
                       "each bump, the object in the way (`object local id N at (x,y) was in the way`) or something "
                       "not in the map data; `blocked: []` means the way closed without a refused step (the hint "
                       "gives the map's reason). A refused press, or a step onto a costly step trigger (a switch), "
                       "reads the room again first: a barrier a script drew since the plan is planned around. interrupted/dialogue and interrupted/script_lock: the hint has the "
                       "text on screen, the tile the walk stopped on and the one it was heading for, says when it is a question (every "
                       "tool that walks stops on one and answers none, a repel running out with another in the bag "
                       "too: choose(option), then call the same tool again), and says when a "
                       "script moved you off the planned path; `repeated_stop: true` when dialogue stopped a walk on "
                       "the same tile twice in a row (a scripted stop: the same call will stop there again). "
                       "A phone call that rings on the way is read to its end and the walk goes on (every tool that "
                       "walks): `phone_calls` [{map, at, text}] has what was said and where it rang (`open`: it is "
                       "still on screen). Only the Mach Bike's dash over a cracked floor reads none: a call stops the trip there. A call whose text "
                       "cannot be read, or anything a script shows after the call, stops the walk as above; "
                       "interrupted/moved: a script moved you after the call. "
                       "interrupted/egg_hatching: an Egg is hatching (\"Oh?\" or \"Huh?\"): nothing more is pressed; call "
                       "advance_dialog, then answer_prompt and nickname. interrupted/fainted; "
                       "interrupted/step_budget. Each press moves at most one tile, running or not; "
                       "interrupted/overshot if a press ever moved further (the tiles crossed were not checked); a slide on ice "
                       "that did so onto the goal is done/reached, with the hint saying it. "
                       "After a map change, a dialogue or script-lock hint says \"the map changed to g.n (<name>); "
                       "the walk stopped at (x, y)\". "
                       "Objects: one that never moves (standing, looking around, facing or turning in place, or an "
                       "invisible one: a hidden object still fills its tile) is a "
                       "wall where it stands now; any other object is avoided only when there is another way. "
                       "failed/occupied (nothing pressed): such an object stands on the goal tile; `occupied` is "
                       "{local_id, at}. Step triggers (floor tiles whose script runs when you step on them): "
                       "`triggers_on_path` lists {at, kind, item?, what} for each costly one the planned way enters "
                       "(kind push_back, map_change, unknown_effect or unknown; `what` says in plain words what its "
                       "script does; it may already be inert). The walk goes around one when a way of similar length "
                       "exists and crosses it when not; it never refuses because of one. A push-back whose item is "
                       "in the Key Items pocket costs nothing. interrupted/step_trigger: a press left you off the "
                       "planned way on a tile whose trigger can move you; the walk stopped rather than press that "
                       "step again. A stop by dialogue, a script lock or step_trigger on or right after a trigger tile"
                       " names it in `trigger` ({at, kind, item?, what}, every record of that tile) and in the hint. "
                       "A step trigger whose script starts a trainer battle not yet fought (no beaten flag of its "
                       "trainer; unread flags count as not fought, and so does a trainer whom several triggers with "
                       "their own variables start: his flag does not tell which one is spent) is treated as a trainer's sight on its own tile: "
                       "walked around when a way exists, else trainer_ahead before it (nothing pressed, `trigger` and "
                       "the hint name the tile and the trainer; `trainers.on_path` has its team, or `variants` when "
                       "the script picks one by a check not read). The walking tools read the game's variables: a "
                       "trigger that runs only while a game variable holds a value is no stop, no cost and not in "
                       "`triggers_on_path` or `trainers.on_path` when the variable reads another value, and \"starts\""
                       " a battle when it reads that value. It MAY start one (the hint says so) when the variable can"
                       " not be read (an old profile, or a temporary variable 0x4000-0x400F, which is judged only on "
                       "the map it was read on) or when another step trigger on this map can set it to that value. Its own way through is walk_to(x, y) "
                       "to exactly that tile (every other stop of that walk holds; travel_to's `resume` says it; no other tool, "
                       "pacing included, ever steps on one); "
                       "fight_trainers=True also steps on, but lifts every trainer stop of the call. One whose script "
                       "starts a wild battle stops before it with encounter_at_risk unless confirm=True (no longer once the flag its "
                       "map script arms it under reads spent); its hint says \"it runs while variable X is V (it reads W)\" when "
                       "that variable is read, else that it is not read. "
                       "trainer_ahead with `detour: true` may carry `detour_triggers`: the step triggers the way "
                       "around crosses. trainer_ahead is also returned before a warp or a step off the map edge when "
                       "an unbeaten trainer of the next map sees the arrival tile or a tile next to it: `arrival` "
                       "{map, at} names that tile, `trainers.on_path` entries carry `map`, nothing is pressed for "
                       "that step; fight_trainers=True goes on. A warp event whose tile is no warp in the game (not a "
                       "door, ladder, stairs, hole or other warp behaviour) is only where another warp lands: walked "
                       "over as floor, never taken (also in travel_to's world graph). An on_path entry with `beaten_unknown` (\"no flags\" "
                       "or \"no trainer id\") counts as unbeaten. interrupted/warp_ahead also comes before a step onto"
                       " a hole whose landing the ROM's warps do not give (a map script sets it); walk_to with the "
                       "hole as the goal drops through it. Encounter tiles come from the ROM's tile table (grass, "
                       "sand, ash, cave floor and whatever else the hack marks); without the table a hand list is "
                       "used and the result says `tiles_basis: \"hand list\"`. avoid_grass avoids every land "
                       "encounter tile but cave floor (`grass.needed` is true when the way had to cross one). With "
                       "the table, water battles start only on water the table marks (not on currents); surfing "
                       "under a bridge is water too. Surf bit: the first Surf the tools make checks the surfing bit. "
                       "`surf_bit_confirmed: true`: it read set on water and the confirmation is saved to the ROM's "
                       "profile (once per ROM). `surf_bit_unconfirmed`: why it could not be confirmed; land and water"
                       " judgements stay cautious. `surf_bit_unsaved`: confirmed for this session only. "
                       "`surf_bit_contradiction`: the confirmed bit disagrees with your tile, so land or water here "
                       "is uncertain: ask_user. `underwater_bit_unverified`: underwater is judged by the map's type, "
                       "the avatar's underwater bit not being measured on this ROM; seaweed counts as water encounters "
                       "there. While the bit is unconfirmed, a walk on foot over a bridge in an "
                       "unused area stops with encounter_at_risk too. failed/unreachable for a water tile names the "
                       "travel_to([g, n, x, y]) that gets there. Rotating gates: in a room with them every move is "
                       "planned and checked against the gates' positions read from the game; `gates_turned` lists "
                       "each gate a press turned as {gate, at, from, to} (orientation 0..3 = 0/90/180/270 degrees; "
                       "`at` is the gate's tile, whose top-left corner is its pivot). failed/gates_unread: the "
                       "positions can not be read, or the ROM's puzzle data for this room was refused; nothing "
                       "pressed (interrupted/gates_unread after a press: they could no longer be read, nothing more "
                       "pressed). interrupted/gate_mismatch: after a press the gates read differently from the plan; "
                       "nothing more pressed. failed/gates_search_limit: the search passed 2,000,000 gate positions "
                       "without finding a way; nothing more pressed. failed/unreachable there: no order of gate pushes "
                       "from the positions read now opens a way.",
            "step": "Before each tile, with nothing pressed for it: interrupted/warp_ahead when the tile is a warp, "
                    "or a ledge, ice or a current would carry you onto one, or you stand on an arrow warp facing out "
                    "(walk_to that tile takes it); interrupted/trainer_ahead when an unbeaten trainer sees the tile "
                    "or a tile the press carries you to (`trainers`, `double`, `two_trainers` as walk_to) unless "
                    "fight_trainers=True; interrupted/encounter_at_risk before an unused area's encounter tile (water "
                    "too while the surf state cannot be read), as walk_to, unless confirm=True (else `grass.note`). After a press: done/stepped when every tile "
                    "moved exactly one; failed/blocked with `blocked: [x, y, dir]` when a tile did not let you "
                    "through after two presses (the hint names an object standing there, or why a Strength boulder did not move). A push "
                    "that only moves a boulder is followed by one more press onto its tile; `boulders_moved` [{local_id, "
                    "from, to (null: no longer on the map)}] and the hint say where each went. interrupted/overshot with "
                    "`moved: {from, to}` when one press carried you further (a ledge, ice or a current: look, then "
                    "step again); interrupted/still_moving with `moved` when the press was still carrying you at the "
                    "last read (look before the next move); interrupted/map_changed through a map edge; "
                    "interrupted/battle, dialogue, script_lock (`repeated_stop` as walk_to), egg_hatching or fainted."
                    " failed/bad_count and failed/bad_direction press nothing; off the overworld it fails as walk_to "
                    "does. As walk_to: `triggers_on_path`, `trigger` and interrupted/step_trigger; warp_ahead "
                    "before a hole; trainer_ahead for a trainer of the next map with `arrival`; `tiles_basis` and "
                    "the surf bit keys. In a rotating-gate room as walk_to (`gates_turned`, gates_unread, "
                    "gate_mismatch); a step into a gate arm whose swing is walled is failed/blocked, \"a rotating "
                    "gate's arm at (x, y) can not turn that way\", nothing pressed.",
            "travel_to": "Targets: a town or route name means its outdoor map, not the houses in it; a building is "
                         "\"<town>: Gym\" (also \"<town> Gym\") or \"<town>: building (door at x,y)\" as map_name gives it;"
                         " a name that fits several places fails with `candidates`; failed/bad_target for a map or "
                         "tile it cannot use (the hint says why; nothing pressed). A name that matches no place word "
                         "for word resolves by its first words, the whole name's or the building part's after the town"
                         " (\"Devon Corp\" finds \"<town>: Devon Corporation\"): every word but the last must be a whole "
                         "word of the name, the last may be cut short, a number is never cut; several such places give "
                         "bad_target with `did_you_mean`. Field moves are used where a gate needs one (yes is pressed only when "
                         "the prompt names the move). A field-move gate stays closed, with the reason in `closed`, on "
                         "\"<Move> needs a party member that knows it (none does)\" (on a ROM whose rule needs one), "
                         "\"<Move>: the party is unread, so whether a member knows it is unknown (not guessing)\" or "
                         "\"<Move>: its badge is not in the profile's field-move table, not guessing\". Dive (down from deep water, up "
                         "from the sea floor) is pressed standing on the dive tile (A to dive, B to come up); yes only when the prompt names Dive "
                         "(another prompt: interrupted/unexpected_prompt with its text); failed/dive_no_warp: yes was "
                         "answered but the map did not change. A `whirlpool` gate is faced from the water and carries you to the tile past it; it needs only its badge when its script checks nothing else. "
                         "A `mach` gate is ridden: the leg walks to the start of a straight run (two "
                         "steps of plain floor before the first cracked floor or slope, a slope only going up, and a "
                         "wall past the far side that stops the bike on floor (a map side with no connection counts, a "
                         "door or warp never does); no object, trainer's sight, step trigger or warp on it), gets on the Mach Bike (the bag's USE, or SELECT when registered; off by the bag entry that takes USE's place while riding), and holds the "
                         "direction in one press until the bike stops at that wall (it never stops on a cracked floor: "
                         "that drops you). Encounters on the run are judged as on foot. The leg's `bike` says \"riding\" "
                         "(it stays on while the next leg rides too, or when the trip ends) or \"got off\" (the next leg "
                         "walks). Any walk (walk_to, a leg's walk to a run-up) gets off the bike first: a bike collides "
                         "with no-running and long-grass tiles. failed/bike_state_unverified (nothing pressed): the bike's bits in gPlayerAvatar are "
                         "not measured on this ROM; failed/no_ride_line: no such run crosses the gate: that climb is the user's (D-208): "
                         "call ask_user, the user rides it by hand, then call travel_to again to carry on; failed/ride_line_blocked: the run was not "
                         "clear once there (look first); a run never starts on a warp; a walk to its start that enters another map "
                         "is interrupted/map_changed and the trip plans on from there; failed/bike_refused "
                         "with the game's words (cycling not allowed here); failed/ride_short: the bike stopped elsewhere "
                         "(look before moving); failed/fell: it dropped to the floor below. Underwater the floor and the seaweed are walked as one "
                         "floor; seaweed is water for encounter_at_risk. Strength puzzles are not supported yet. It stops early"
                         " on a battle (also when called while one is open or starting), dialogue or an unexpected "
                         "prompt: call it again with the same target to resume from where you stand. on_wild=\"run\" "
                         "(default \"stop\"; also on heal_at_center, buy and sell): a wild battle the rules judge no "
                         "area's one chance (area_used, dupe, not_counted, exempt) is run from (intro paged, RUN) and the trip "
                         "goes on; `wild_runs` lists each {species, level, area, verdict}. It never runs from a counted "
                         "encounter, a shiny (or an unread one), a trainer or a double battle, or past a failed RUN: "
                         "then it stops on the battle as today, `wild_not_run` saying why. failed/loop: a "
                         "leg ended where an earlier leg began (the same tile on the same graph node); `loop` has the"
                         " legs from that one on. interrupted/wrong_warp (with `from_tile`, no `resume`: calling "
                         "again can take the same warp) and failed/blocked (its `blocked`, `moved` and `blocked_by`, no `resume`; "
                         "a bumped object a story flag hides is named in `closed` with what sets the flag) "
                         "as walk_to. A dialogue or script lock stops it as walk_to does (text, tiles, a moved "
                         "player, `repeated_stop`; no `resume` then). failed/no_path names the gates that block the "
                         "way and why (`closed`; a Strength boulder is given with the tile to push it straight on from and how often when "
                         "that opens the way, else only with its own tile), or says this map has no exit in the graph (scripted exits: walk_to "
                         "one from get_state(detail=True)); when the only way is a warp the live grid does not reach, "
                         "`closed` names that warp's own gate (`var_gated`) and Surf when the way to it is on water. "
                         "On a map with ice the trip plans walk_to's slides from the tile each leg lands on, and goes round "
                         "through other maps when no slide gets there; `closed` then names what stops the leg: the object in "
                         "the way (its flag's gate, `strength`, or `object`), `bike` (only a bike crosses), `elevation` (past the "
                         "gate lies another level), `warp` (every way goes over a warp that takes you), or `ice` (no order "
                         "of slides gets there, or none without an object a flag hides now, e.g. a boulder not yet pushed down). "
                         "A no_path (or a leg's failed/unreachable) for a floor of the building you are in that the tools "
                         "cannot reach from your floor (a climb, a fall or a closed door they do not handle) is a puzzle: "
                         "call ask_user (D-208), the user does it by hand, then call travel_to again. "
                         "`grass` is for the whole trip; with avoid_grass=True, avoided false and `needed_legs` (the "
                         "legs whose own walk had to cross tall grass; a leg that stopped early counts when the walk it"
                         " planned crossed grass), and the hint names those legs and maps. Each "
                         "leg avoids unbeaten trainers' sight and stops as walk_to does (trainer_ahead with `double`,"
                         " `two_trainers`, `detour`; encounter_at_risk unless confirm=True; else `grass.note`, and the hint when there is no other, names each leg that crossed an unused area's encounter tiles); `trainers` sums the legs"
                         " and `trainers.detour_steps` sums their detours. `avoid_grass` keeps each leg out of tall grass "
                         "when it can. interrupted/leg_budget: 50 legs in one call (call again to continue); "
                         "failed/not_on_graph: your tile is in no walkable region of the world graph; "
                         "failed/warp_did_not_fire: a door or warp tile was reached but the map did not change; "
                         "failed/field_move_refused: no prompt for the gate's field move appeared. "
                         "Closed gates (`closed[].why`, the no_path hint): an item ball on the way (gate "
                         "`item_ball:<flag>`): pick it up with interact; a step trigger that turns you back unless you"
                         " carry an item (gate `item:<id>`; \"the bag is unread\" when its pocket cannot be read); a warp "
                         "that is a door only in a layout a map script swaps in (open or closed by its flags and game "
                         "variables as they read; closed with \"can not be read\" when one check can not be read); cracked floors or a muddy slope up (gate `mach`: "
                         "open with the Mach Bike in the bag); Acro Bike tiles (gate `acro`: always closed, the tools "
                         "ride only the Mach Bike); a way open only in the layout the map's script sets on entry, a shutter "
                         "or door a flag keeps open (gate `retiled`: `why` gives the flags); gate `bike` (a graph extracted before the Mach Bike was ridden: "
                         "re-extract); a "
                         "story flag: the objects it hides and what sets it (talking to an object, stepping on a tile "
                         "while a game variable holds a value, checking a tile, or a map script, with any item or flag "
                         "that script checks first), or \"no setter found in the scripts read\" or \"a setter was seen"
                         " but could not be read fully\". A gate edge with `also` is open only when every gate it names"
                         " is open too. Doors that ask yes/no: a leg through one carries `needs` (what opens it, in "
                         "words). interrupted/prompt_door: the trip faced the door and pressed A, and its question is "
                         "open (`door` {at, map, face}); the hint quotes it and names the map the door's warp "
                         "leads to (it can be the same map: a sign that sends you back): choose(0) (YES), then "
                         "call the same tool again (`resume` says so). failed/door_locked: the door showed only a message; the hint has the text and what "
                         "opens it. failed/no_door_front: no walkable tile in front of the door on the planned side "
                         "(\"reachable on the live grid\": the room in memory walls it off). failed/door_ahead: you "
                         "stand on a door's front tile facing another way; the hint names the tile and the way to face."
                         " A door that opens on a game variable is open or closed by its value: its `needs` says \"(it "
                         "reads N)\". interrupted/door_condition_unknown (before any press): the way goes through a door whose "
                         "lock is a game variable that cannot be read, or a beaten trainer whose flag cannot be read (asked on any plan of the call, also after a live-grid "
                         "leg or a replan; earlier legs may have been walked); `doors` [{map, at, needs}]; call again with "
                         "try_doors=True to walk there and try it (each `resume` then keeps try_doors=True). A door whose room a game variable picks after its "
                         "question is closed for planning. Live grid: when the stored graph has no route or no region "
                         "for your tile, the trip first walks on the room as it is in memory to the nearest warp whose "
                         "far side leads on (a leg with `kind: \"live_grid\"`). no_path and not_on_graph then carry "
                         "`tried_warps` (warp tiles of this map that lead on but the live grid cannot reach; up to 4, "
                         "nearest first; [] when none leads on), `live_nodes` (the stored regions your live region "
                         "shares tiles with; several or none: the room differs from the ROM layout) or `live_unread: "
                         "true`, and `closed` for a gate past a warp the live grid reaches. When a still object (one "
                         "that never moves: a wall for the planner, e.g. a rival standing in a doorway) stands on the "
                         "only live way to such a warp, no_path names it in the hint and in `blocked_by` [{local_id, "
                         "name, kind, at, talk_from, facing}]: talk to it (interact facing `facing` from `talk_from`) "
                         "or it may move after a story event; nothing was pressed. buy, sell, heal_at_center and the "
                         "PC tools pass `blocked_by` on. Legs carry "
                         "`triggers_on_path` and a stopped leg's `trigger`; step_trigger and warp_ahead stops give no "
                         "`resume`; a stop before a battle step trigger carries `resume` on every leg, the last walk to "
                         "the target tile included (walk_to onto that tile, then call travel_to again). trainer_ahead with `arrival` and the surf bit keys as walk_to. "
                         "failed/world_graph_stale (also heal_at_center, the PC tools, buy and sell): the world data "
                         "was extracted before the current walk rules; nothing was pressed; walk_to, step and "
                         "find_encounter still work. failed/bad_target for an unknown place may carry `buildings` (the "
                         "named buildings, up to 10, of a town a word of the query names) and `buildings_not_listed` "
                         "(how many more). A building may be named from the sign nearest its door (\"<town>: <name>\");"
                         " one with no readable sign keeps \"building (door at x,y)\". Names match with the gender "
                         "signs kept and accents folded. Rides (a boat or another story script that takes you to "
                         "another map): travel_to never rides. When the only way, or a cheaper way whose ride is surely "
                         "offered, goes over one, it walks next to the ride's start and stops with interrupted/ride, "
                         "nothing pressed there: `ride` {map, at, to, to_name, via?, stand, face, condition?}; `via` "
                         "says how it goes (\"cable car\") when the world data knows it. Face `face` and"
                         " interact, then advance_dialog, and choose (YES is 0) at its question; once you land, call "
                         "travel_to again. `condition` says why the ride may not be offered yet (the one who offers it"
                         " is hidden by a story flag not known clear, its script runs only behind a game variable "
                         "that can not be read, or it checks a story flag not known set or an item not known in the "
                         "bag first); such a ride never wins over a walking way; one whose variable condition reads "
                         "holding carries no variable doubt. When that story flag reads set (the one who offers it is "
                         "not there) or its variable condition reads failing, it is \"not offered now\" and nothing is "
                         "walked: failed/no_path with `ride`, the way closed until the ride is offered. The walk to the ride's start stops as "
                         "any leg does; that holds when the ride is behind a warp too, and such a ride is never planned while "
                         "another ride or way exists. A leg a current carried on (carried) is planned on from where "
                         "you settled. failed/ride: a ride a map script starts (no tile to walk to); the hint"
                         " says so. Any other story script still closes the way (no_path).",
            "find_encounter": "Ends done/battle when one begins; interrupted on a stop while pacing (dialogue, a map "
                              "change, step_budget after max_steps; rods: max_casts). failed with nothing pressed: "
                              "repel_blocks (a repel is active and no wild Pokemon of this map's table reaches your lead's level), "
                              "bad_method, not_in_overworld (the hint says what the screen is and the call that fits it; a battle open"
                              " or starting is interrupted/battle as walk_to), not_surfing, no_encounter_tiles (none on this map) or "
                              "no_free_tile_to_pace (tiles can be reached but no tile next to one is free to pace onto: a "
                              "wall, a warp or a trainer's sight on every side) or "
                              "no_reachable_encounter_tiles (the hint names the nearest tile and the gate, e.g. a Cut"
                              " tree, that walls it off); both hints name the nearest map you can reach with "
                              "encounters of that method, the travel_to to get there and whether its encounter is still "
                              "unused, already used (or not counting yet: a battle there spends nothing) or not known: "
                              "it never walks there itself. While a repel is active (land and water) `repel` has steps_left, lead_level, "
                              "highest, can_pass and blocked (this map's species and levels, at any time of day), or a note when "
                              "they cannot be read. A tile the live grid walls off (an object in a gap) is "
                              "skipped for the map's next reachable one. Rods cast from the shore you face, like `fish`. "
                              "Water needs you to be surfing (the surf bit is still a prior: refused as "
                              "not_discovered while it reads not surfing). rule_blocked when this area's encounter is"
                              " already used, unless purpose=\"grind\" (battles for experience, only on a used area: on"
                              " an unused one it is rule_blocked). A map with no wild table for the method (a town "
                              "with no grass) is never refused as unused: there it says no_encounter_tiles. "
                              "encounter_at_risk (nothing pressed): no Poke Balls in the bag, the lead below half HP or an unusable gift (D-177),"
                              " or only one Pokemon alive while the run owns another living one (in the PC); call "
                              "again with confirm=True to go ahead. Refused (rule_blocked, nothing pressed, even with"
                              " confirm=True) while the lead is dead by the rules (healed after it fell): bury it "
                              "first. An Egg hatching stops it as walk_to does. Encounter tiles come from the ROM's "
                              "tile table (`tiles_basis` as walk_to); the hints say \"land encounter tiles\" or \"water "
                              "encounter tiles\" and which basis was used. no_encounter_tiles also comes before any "
                              "pacing when the area data gives this map no table for the method. Tiles behind a step "
                              "trigger that needs an item are used only when the bag holds it (an unread pocket keeps "
                              "them closed, and the refusal says so); it paces off costly trigger tiles when it can. "
                              "Refused (rule_blocked, nothing pressed) while the lead is an unusable gift (D-177): "
                              "deposit it or put another in front.",
            "fish": "Uses the rod from the bag (start menu, BAG, the rod, USE; no registered-item shortcut) after "
                    "turning to the adjacent water: failed/no_water when none is next to you (walk_to a shore tile), "
                    "failed/no_rod when you carry none, failed/not_discovered when the Key Items pocket is not "
                    "discovered. Presses A the moment \"Oh! A bite!\" shows. done/battle: the encounter's method is the"
                    " rod; done/no_bite (cast: no_nibble or got_away). rule_blocked when this area's (rod) encounter "
                    "is used: grind with find_encounter(method=\"rod\", purpose=\"grind\"). encounter_at_risk as "
                    "find_encounter. Refused (rule_blocked, nothing pressed) while the lead is dead by the rules "
                    "(bury it first) or an unusable gift (D-177).",
            "fly": "`destination` is a town name (a start of it is enough when only one town fits). It presses Start > "
                   "POKéMON > the first party member with HP left that knows Fly (else one that can learn it) > its Fly entry, then moves the Fly map "
                   "cursor onto the town and presses A. Refused with nothing pressed: failed/not_in_overworld, "
                   "not_extracted (no fly data: the ROM needs `nuz extract`), flags_unread, bad_target (no or several towns"
                   " match: `candidates`, `flyable`), not_visited (`flyable` lists the towns Fly reaches now), "
                   "already_there, fly_not_allowed_here (the game allows Fly only in towns, cities and on routes: go "
                   "outside), no_fly_user, fly_not_learned (this game needs Fly taught; also after the menus when its menu "
                   "lacks Fly), hm_not_in_bag, badge_missing (only when the profile read Fly's badge from this ROM; "
                   "otherwise the game answers). failed/fly_refused: the game said no in the party menu (its text in the"
                   " hint); the menus are closed with B. done/flew: you are on the town's map (`destination`, `user`). "
                   "failed/wrong_destination: you landed elsewhere (the map is in the state); failed/not_flown: the "
                   "cursor was not put on the town (A not pressed), or A flew nowhere; the map was closed with B (the "
                   "hint says which, and if it could not be). `fly_map` holds what was seen (its screen id, the town's "
                   "square there; `unverified` when the profile lacks its id). The arrival is logged as a map_enter like a walk's.",
            "heal_at_center": "Without `town` the pick is the Center whose way crosses the fewest unbeaten trainers' "
                              "sight (none when any way is safe; a way across a tile two trainers see at once ranks "
                              "last), then the fewest steps; when that pick is not the nearest Center, nothing is "
                              "pressed: interrupted/choose_center with `center` (the pick and why) and `centers`: "
                              "call again with town=<name>. `center`: {town, map, steps, trainers_on_path, why}; "
                              "`centers`, only on interrupted/choose_center, interrupted/trainer_ahead and failed/no_path (every other result has "
                              "`center` only): up to 6 reachable Centers by steps [{town, map, steps, trainers_on_path, "
                              "two_trainers?}]; `steps_note` (with `centers`): the steps come from the map graph, which does not know "
                              "scripted blocks (a road closed by the story, weather that needs an item). An unknown "
                              "`town` is failed/bad_target with `towns`, nothing pressed; failed/no_places when the "
                              "ROM's place data has no Center. When the way crosses an unbeaten trainer's sight it "
                              "returns interrupted/trainer_ahead at once (nothing pressed; the trainers and their "
                              "teams in the hint, a double-battle trainer marked, `double` / `two_trainers` on the "
                              "stop; a battle step trigger is named as one that \"starts\" or \"may start\" a battle, "
                              "with walk_to(x, y) onto exactly that tile as its way through) unless fight_trainers=True. The walk's own stops (detour, encounter_at_risk "
                              "unless confirm=True, a battle, dialogue, any prompt it does not know) come back with "
                              "travel_to's `resume` said for heal_at_center: call it again. A ride, step_trigger or warp_ahead stop comes back as travel_to gives it, with no `resume`, its `ride`, `door`, `trigger` and `arrival` copied: do what its hint says first (take the ride: interact at it, answer as the game asks), then call again."
                              " A result without a heal has `healed: false` and `party_hp: "
                              "{now}` only, and its hint names a member under half HP with the potions in the bag "
                              "(use_item heals where you stand) and every member with a status, with what its ability"
                              " does with it (e.g. Poison Heal, Guts), its cure in the bag or the Center, and for "
                              "poison whether walking hurts it in this game; `party_hp` rows carry each member's "
                              "`status`. done/healed records a `heal` event with every member's HP before and after; "
                              "done/healed_unverified: the party reads shorter than before, some party slots could not be read, or the nurse said she healed "
                              "a party with nothing to restore that can be read, so no heal event is "
                              "written (check `team`); it still saves, except when the party reads shorter "
                              "(`saved: false`: a save could keep a lost member); "
                              "failed/not_healed: the dialogue ended but the hint's Pokemon "
                              "are still hurt; failed/nurse_not_found: the nurse stands off her tile; failed/no_access_to_nurse: no "
                              "reachable tile in front of her; an `interact` refusal at the nurse (door_ahead, "
                              "facing_unknown, tiles_unread) or interrupted/moved comes back as itself with its hint; "
                              "failed/no_heal_prompt: talking to her opened no choice "
                              "prompt (`text_seen`) and healed no hurt member (`healed: null`: the party was at full HP and no PP rose, so "
                              "it is unknown). Refused (rule_blocked, nothing pressed) while a dead Pokemon is in the"
                              " party, since the nurse would revive it. After done/healed or healed_unverified it saves (but see above): `saved: true`, or"
                              " `saved: false` with `save: {status, reason, hint}` (a failed save never fails the "
                              "heal). failed/nurse_blocked: an object stands on every reachable tile in front of the "
                              "nurse (a wanderer is waited for once, 300 frames, nothing pressed); `blocked_by` "
                              "{local_id, at} names it (\"the only reachable tile\" when there is one); "
                              "heal_at_center(town=...) goes to another Center. That wait may end in "
                              "interrupted/battle or failed/not_in_overworld. A door_condition_unknown stop names the "
                              "travel_to(<target>, try_doors=True) to make first, as heal_at_center takes no "
                              "try_doors."}},
    "battle": {"question": "What do the battle numbers mean, and what can a battle tool return?",
        "tools": {
            "battle_preview": "the numbers",
            "battle_turn": "one decision",
            "catch": "throw a ball",
            "learn_move": "the learn-a-move prompt",
            "answer_prompt": "the other yes/no prompts",
            "choose_party": "who fights beside a partner"},
        "details": {
            "battle_preview": "Rows (`mine`: your active Pokemon's moves against the foe; `theirs`: the foe's against"
                              " you): minPct/maxPct are % of the target's max HP; `ko` accounts for its current HP; "
                              "`expected_pct` (average roll x hit chance x chance to act); `hit`, `crit_chance`, "
                              "`critMaxPct` (the top roll on a crit; with `crit_chance` 1 every number of the row is "
                              "the crit's); `pp` on your rows. `kills_on_rolls`: \"n of 16\" "
                              "on a one-hit move whose `ko` is a chance: how many of the 16 damage rolls KO the "
                              "target at its current HP (crits not counted); absent on a sure or no KO, on multi-hit "
                              "moves and when the row's numbers were adjusted after the calc. A 2-5-hit move has "
                              "`hit_count` [fewest, most]: minPct assumes the fewest, maxPct, critMaxPct and ko the "
                              "most, expected_pct the average; its `ko` for a one-hit KO reads e.g. \"OHKO on 4 or 5 "
                              "hits (30%)\" (weighted by the game's hit odds: 2 and 3 hits 35% each, 4 and 5 hits 15% "
                              "each; with Loaded Dice 4 or 5 at half each), for a 2HKO or slower both ends, e.g. "
                              "\"guaranteed 3HKO at 5 hits; possible 6HKO at 2 hits\"; Skill Link reads as a fixed 5 "
                              "hits. `no_effect` (the reason: a type immunity or an ability such as Water Absorb; "
                              "0%). `effects`: secondary effects, stat changes named (\"50% Defense -1\"), with "
                              "\"(Contrary: raises it)\", \"(Contrary: lowers it)\" or \"(Simple: doubled)\" when the "
                              "affected Pokemon's ability turns it; the target's Shield Dust or Covert Cloak hides "
                              "only effects on the target, Sheer Force only chance effects. Against a Pokemon "
                              "underground, in the air or underwater (Dig, Fly, Dive): `misses` (it cannot reach it "
                              "if it moves first), `hidden_x2` (its numbers are doubled) or `x2_if_you_move_first` "
                              "{minPct, maxPct, critMaxPct} (the order is uncertain; `ko` adds the KO they make). "
                              "`survives_at_1` (Sturdy or a Focus Sash at full HP, every fact read: that one hit "
                              "cannot KO, and `ko` says so; a second hit, a multi-hit move or a Mold Breaker-type "
                              "attacker still KOs) or `may_survive_at_1` (a Focus Band, or the attacker's ability "
                              "unread: `ko` says \"unless\", still counted as a KO). `blocked` and `fails` say why a "
                              "move is blocked or fails now (an explosion while a Pokemon with Damp is on the field, a partner's "
                              "too, shows 0 damage); a status move has `works` (true, false, or \"unknown\" "
                              "when its effect is not modelled: never count on it) and `why`. `damage: \"unknown\"` and"
                              " no numbers when a move's power cannot be known (every move when the ROM's move data "
                              "is not verified: see `note`); moves whose damage a rule fixes (OHKO moves, Super Fang,"
                              " Endeavor, Psywave) have those numbers; moves that return damage taken (Counter, "
                              "Mirror Coat, Metal Burst, Bide) have only `maxPct` with `bound: true` (at most that) "
                              "and `why`. `ability_unmodelled` (an ability the calc does not know) gives a foe row, "
                              "and our row against our own ally, `could_be_up_to` / `crit_could_be_up_to`: judge KOs "
                              "by these bounds, not maxPct (`ko` and `warnings` do); `ability_applied` names a ROM "
                              "ability already in the numbers. `if_used` on a foe setup move: its best hit, speed and"
                              " boosts after it (none on a Ghost's Curse: it raises nothing, its `why` and a warning say "
                              "what it does). `if_you_switch` on a foe's Pursuit: its doubled numbers if your Pokemon "
                              "switches out (it hits before the switch; also in `warnings`). `self_damage_pct` (recoil with a crit counted, contact chip, an HP cost, all "
                              "its HP for Explosion or Memento), `self_damage_on_miss_pct` "
                              "(a crash on a miss) and the top-level `confusion_self_hit` are damage to your own "
                              "Pokemon. `grows` / `grows_to` / `next_hit` / `power_assumed`: a move whose power "
                              "changes (minPct, maxPct and ko are the very next use's, the chain so far and Defense "
                              "Curl counted; `grows_to` is the chain's top). `no_pp`: a foe "
                              "move at 0 PP (numbers kept, `blocked`: it cannot use it); `foe_struggle` with a `struggle` row: the foe has no move "
                              "it can use (PP, Disable, a Choice lock ...) and will use Struggle. `weather_uncertain`: the weather may be suppressed, or a "
                              "weather or terrain line this ROM may word differently left the field open (`field.source`"
                              " reads \"text (unconfirmed phrases: ...)\", `weather_may_be` / `terrain_may_be` list the "
                              "states it may be in, a warning names them); the row is then the worse of every state: a"
                              " foe row the larger numbers, yours the smaller, and a foe move is shown failing (such as "
                              "under Psychic Terrain) only if it fails in every state, yours if it fails in any. `fallback`: the calc did not know a name and used a "
                              "stand-in. `countered` on your damage rows: {move, maxPct} when the foe knows Counter /"
                              " Mirror Coat / Metal Burst for this move's category: the most it could send back, % of"
                              " your max HP, from your top hit (crit counted, capped at the HP the foe has left; all the"
                              " foe has left (x the factor) when our row is unsure or lowered on purpose: unknown hit,"
                              " an unmodelled ability of ours, suppressed weather, an unsure Flash Fire / Stakeout / "
                              "Slow Start / Supreme Overlord fact, or Rivalry with a gender unread); Shell Side Arm and "
                              "Photon Geyser count as both categories; in doubles a spread move's bound is from its "
                              "full hit; absent when your lowest hit surely KOs and nothing lets the foe survive at 1"
                              " HP. Order: each row has `goes_first`, 1, 0 or the chance it moves first: for your row"
                              " the worst case over the foe's usable moves but the priority moves that beat your Speed, which "
                              "`goes_first_unless` names (with it, `goes_first` holds only if the foe picks another move), "
                              "for a foe row the worst case for you over your usable moves (usable: not blocked, not at 0 PP and not failing; only the "
                              "locked move when a side is locked). `goes_first_why`: goes_first is 0 though `speed` "
                              "reads \"you first\", as every move the foe can use has a higher priority. `goes_first_range` [min, max] when it depends on "
                              "which move the other side picks. `goes_first_unknown: true` on your rows when the "
                              "foe's moves are unread: `goes_first` is shown as 0 (unknown is not safe) and your rows"
                              " claim no flinch and no \"moves first\". `order` says who moves first for the pair named"
                              " in `order.basis` {you, foe} (each side's highest expected-damage usable move, not a "
                              "prediction) and why (speed, priority, Trick Room, Stall / Lagging Tail); `speed` is "
                              "the plain speed comparison (`speed_uncertain`: the badges are unread and a badge's Speed "
                              "boost could turn it round); `order.priority` lists every move of either side outside "
                              "priority 0 (Prankster, Gale Wings, Triage, Grassy Glide included) with the other "
                              "side's moves it goes before or after, or why it fails (Psychic Terrain against a "
                              "grounded target, Queenly Majesty, Fake Out after its user's first turn); such a row "
                              "has `priority`. A status row's `works` (true, false or \"unknown\") and `why` say what it does now "
                              "(Rest: the heal, the sleep, a Chesto or Lum Berry that wakes it at once; Recover, Roost, Moonlight "
                              "and their kind: the HP healed in this weather, and that they fail at full HP). `hits_after` on a Roost "
                              "that works on a Flying Pokemon: the other side's moves whose numbers change if they come after it (it "
                              "is not Flying until the turn ends); a KO among them is in `warnings`. Future Sight and Doom Desire do "
                              "nothing this turn (0 in the row): `delayed` has their numbers against the current target, and `why` when "
                              "they land. `delayed_hit` {move, by, turns (1: at the end of this turn), its numbers or damage: "
                              "\"unknown\"}: a foe's on its way to your side, also in `warnings` and in a switch-in's `warning` (yours: "
                              "`conditions.foe.side.future_sight`; not tracked in doubles). Last Resort: `fails` "
                              "(0 damage) names the moves its user must still use, `may_fail` when the used moves cannot be "
                              "read. `switch_blocked` (doubles: per position): what keeps your Pokemon in (a binding move, "
                              "Mean Look, Ingrain, Fairy Lock, the foe's Shadow Tag, Arena Trap or Magnet Pull); "
                              "`switch_unknown`: why that cannot be told; both absent when it can switch, and also in `warnings`, "
                              "which name its moves that switch it out all the same (U-turn, Baton Pass). "
                              "`act`: each side's chance to act this turn (sleep, paralysis, "
                              "confusion, flinch) with `reasons`; yours is the worst case over the foe's moves that "
                              "go first and can flinch you (Fake Out on its first turn: 0). Truant reasons: \"Truant: "
                              "loafs this turn\" (p 0), \"Truant: acts this turn, loafs next\" (it loafed last turn, "
                              "moved two turns ago, or just came in; a Pokemon dragged in by Roar, Whirlwind, Dragon "
                              "Tail, Circle Throw or Red Card counts as switched in), \"Truant: loafs every other turn"
                              " (phase unknown)\" (the foe, p kept) or \"Truant: loafs every other turn (phase unknown,"
                              " assumed to loaf)\" (yours, p 0; always so in doubles for now); when this ROM's battle "
                              "strings do not confirm the loaf or recharge line, a foe's reads \"Truant: phase unknown, "
                              "assumed to act (...)\" and yours \"assumed to loaf\"; a suppressed Truant "
                              "(Gastro Acid) gets none. `hp`, `status`; `boosts`: non-zero stat stages per side "
                              "(absent when none); `conditions`: statuses, screens, hazards and locks inferred from "
                              "battle text and RAM (turns left as \"≈0-3\": over already, or up to 3 more); `field`: weather, "
                              "terrain and screens (`field_known` false when nothing was tracked; `screens_may_be_over`: "
                              "past its shortest length with no end line seen, so the numbers take yours as over and "
                              "the foe's as up); `end_of_turn`: the residual damage and healing after the moves; "
                              "`stats_note` (which foe stats are inferred, or in battle below what its IVs give); `notes`. `warnings` flag what changes the call: a foe about to heal, a "
                              "move lock, uncertain stats, a move of yours whose own cost can faint its user, a foe move that can KO your active Pokemon in one hit or with a critical hit, a foe setup move's KO, a foe Ghost's Curse, a foe's Pursuit on your switch, a foe priority move that goes first"
                              " and can KO or flinch you (a positive-priority foe move when it goes before any of "
                              "your usable moves, a priority-0 or lower one only when it goes before all of them). "
                              "`facts`: each side's types, ability and held item ({\"you\", \"foe\"}; doubles per "
                              "position; each switch-in row has its own). `item_notes`: one line per side for a held "
                              "healing berry (when it heals; the amount doubled for a holder with Ripen, and the note"
                              " says so) and for an ability that turns stat changes or the holder's type (Contrary, "
                              "Simple, Color Change); absent when there is nothing to say. `switch_ins`: per living "
                              "bench Pokemon (none dead by the rules, even above 0 HP; one sharing a personality with a "
                              "fielded one, a Shedinja beside its Ninjask, is listed, though battle_turn refuses that "
                              "switch) {slot, name, hp (after entry "
                              "hazards), entry (with hazards on your side: damage, lines, status, speed it takes on "
                              "coming in), facts, theirs (the foe's moves against it at that HP, with the entry "
                              "status and Speed drop, stat stages otherwise zero; each row with `goes_first` and "
                              "maybe `goes_first_range`), warning (it faints on entry; one foe hit, or a crit, can KO"
                              " it; a foe move's damage against it is unknown, or the foe's moves are unread: never "
                              "safe)}. `catch` (wild battles): each ball's odds (`catch_assumes` says what they "
                              "assume), or {\"refused\": ...} with the rules engine's refusal (area used, dupe, not "
                              "counted, run over). `run` (wild battles only; {\"unknown\": \"battle type unread\"} when the battle's "
                              "kind cannot be read): {chance, next_chance, tries}: the "
                              "chance RUN works now and on the next try (each failed try adds 30/256 by the game's "
                              "formula; it uses the raw Speed stats, stat stages do not count); `sure` names what "
                              "guarantees escape (Ghost type, Smoke Ball, Run Away, or you are not slower: chance "
                              "1.0); `blocked` names what stops it (the foe's Shadow Tag, Arena Trap, Magnet Pull, or"
                              " a trap on you: chance 0); `chance: null` with `unknown` when a factor cannot be known"
                              " (the foe's ability unread, or earlier tries lost to a server restart). Running uses "
                              "the area's encounter. `trainer_items` (trainer battles): the foe trainer's bag items "
                              "from the ROM's trainer data, minus the ones this battle's text shows it used: "
                              "{trainer, items}, with `used_unknown: true` when some item lines were not read (then "
                              "`items` may list more than it has left, never fewer); {items_unknown: [names]}: "
                              "several trainers have this party with different items; {unknown: why}: the trainer "
                              "could not be matched or read, its items are not known (never read that as \"no items\");"
                              " {items: [], note}: this run's trainers use none; no key for a matched trainer with no items or a wild battle. Held items are in "
                              "`facts` / `item_notes`. `exp_over_cap` {members: [{name, level, cap, exp_to_next, "
                              "gain_up_to, from (the foe), passes_cap}], note} in any battle (wild or trainer, single"
                              " or double) when one KO of a living foe could take a living member past the level cap:"
                              " who gains is the whole party with the Exp. Share on, else the Pokemon on the field; "
                              "gain_up_to is an upper bound (no double-battle split). In a wild battle with balls the"
                              " same note is `catch_level_cap` (a catch gives exp as a KO does; catching is never "
                              "refused for it). Both only inform, and both are absent where the game's own level cap is read and is not "
                              "above the run's: the game then cuts the exp there. Doubles: `format`, `seats` and, per position, "
                              "`mine` {left, right: rows per move with `screen`, `needs_target`, `spread` and `vs` "
                              "per target it can hit}, `theirs` {foe_left, foe_right: each foe move against each of "
                              "yours}, `partner` (partner battles: its moves), `switch_ins`, `order` (by effective "
                              "speed; `tie: true` on battlers of equal speed, which the game orders at random; "
                              "`priority` lists the moves outside priority 0, which go before every lower priority "
                              "whatever the speed), `field` (`field_known` false and a \"field unknown\" note when "
                              "nothing was tracked), `warnings` (including the two foes together KOing one of yours) "
                              "and `notes`; their rows carry no `goes_first`: read `order`. Damage against your "
                              "Pokemon is always the full number (a spread move's reduced number is the extra "
                              "`spreadPct`); your spread move against the foes shows the reduced number while it hits"
                              " two or more (`fullPct` is the full one, which applies if the other target faints "
                              "first; `fullPct_x2_if_you_move_first` its double against a hidden foe). A row with "
                              "`refused` opens a target screen not discovered for this ROM (battle_turn refuses it). "
                              "`lock` (only when your Pokemon's moves are limited): {by, forced, turns} when it must "
                              "use one move (Encore, Choice item, rampage, Bide, Uproar, a two-turn move), {by: "
                              "recharging, skips_turn} while it recharges, else {blocked: {move: why}, turns} "
                              "(Disable, Taunt, Torment, Imprison ...); the other rows show `blocked`. "
                              "The foe's moves come from RAM and its EVs are inferred: its numbers are estimates.",
            "battle_turn": "{\"move\": 0-3}: with every move at 0 PP, any slot presses FIGHT and the game uses Struggle"
                           " (`struggle: true`); under Encore (battle_preview warns: must use X) FIGHT opens no move "
                           "menu: any slot plays the locked move, done/turn with `forced` {move, asked, note}. "
                           "A locked Pokemon (Rollout, Outrage, Thrash, Uproar, Bide, a recharge, a two-turn move's "
                           "second turn) gets no action menu and the game plays its turns on its own: one call plays the "
                           "whole span to the next decision, each hit labelled with its game turn. A call started "
                           "mid-span takes {\"advance\": true} or {\"move\": the forced slot} (another slot is "
                           "refused, nothing pressed). On a profile without the battle turn counter the span's hits "
                           "carry one turn and the result says so (`turns_note`). "
                           "{\"switch\": 0-5 or nickname}: a party slot from the `party` list, never the one on the "
                           "field or a fainted one: from the action menu it switches voluntarily; at the party menu a"
                           " faint or \"Use next POKeMON?\" opens (interrupted/choose_switch) it sends that slot out, "
                           "and slots are team order throughout (the order of `team`, as in item targets and the "
                           "`party` list of the choose_switch result), whatever order the menu shows. A slot dead by the rules is refused (rule_blocked) whatever"
                           " its HP reads; so is an unusable gift (D-177) unless no other living usable Pokemon of "
                           "yours is in the party (then the forced switch goes through: a white-out under the run's rule, D-206); a Pokemon that shares its "
                           "personality with one on the field (a Shedinja beside its Ninjask) is refused "
                           "(illegal_action, \"... not supported yet\"); nothing is pressed if the menu is not as expected; the foe hits the "
                           "incoming Pokemon this turn (the preview's `switch_ins`). {\"run\": true}: refused with "
                           "nothing pressed in a known trainer battle, and in a wild battle whose preview `run` reads `blocked` "
                           "(failed/illegal_action, the reason in the hint: Arena Trap, a binding move...); allowed "
                           "while the battle kind cannot be read "
                           "(in a trainer battle the game itself then says no); while the intro text is still paging it is paged first "
                           "(as {\"advance\": true} does; `intro` holds it). {\"item\": name, \"target\": ...}: by its"
                           " in-game name, if the rules allow items in battle: medicine on the party slot `target` "
                           "(from 0 as for switch, or a nickname; the in-battle menu's own order is matched by "
                           "personality), or an X item / Guard Spec. / Poke Doll on the active Pokemon with no "
                           "target. Refused with nothing pressed: unknown_item, not_in_bag, needs_target, bad_slot, "
                           "dead (0 HP: no Revive either), not_usable (no battle use; a ball: use catch; an "
                           "Ether-type item that asks for a move), bad_action (a target for an item that takes none),"
                           " rule_blocked (banned, or no items in battle). failed/no_effect when the game says it "
                           "won't have any effect, failed/refused_by_game on any other refusal text: back at the action menu, the "
                           "item kept, the turn not spent. A used"
                           " item comes back as `item_event` (item_used, HP before and once the item took effect, before any move). "
                           "{\"evolution\": \"allow\"|\"cancel\"}: answers an evolution scene it stopped at (the packet "
                           "shows the stats and moves before and after; cancel holds B through the scene and is permanent for "
                           "that level-up). After a cancel `evolution` says what happened: {asked, evolved (true, false "
                           "or null when unknown), species}; if the game evolved it anyway the log has the evolution "
                           "and its moves, not a cancel. Names: unknown_name and bad_slot are refused with the party by index in the "
                           "hint, nothing pressed. Results. done/turn: `state_summary` is the next preview "
                           "(battle_preview's fields, but `exp_over_cap` / `catch_level_cap`: `warnings` says them). "
                           "`unread`: moves whose page, or whose result, the game showed too briefly to read, and "
                           "what the HP, the status or a later page says; their hit records have `missed` null (a miss, a block or no effect) and "
                           "`crit` null when unknown; `result` (\"landed\", \"failed\", or \"delayed\": a Future Sight set up, its damage comes later) on a move whose effect was read; `move` null on a "
                           "miss whose move is not known. Its `switch_ins` rows are compact: slot, name, hp, entry, "
                           "warning (every one-hit KO and unknown damage), and `worst_hit`: the foe move that hits it "
                           "hardest (doubles: with its `foe` position), with its prediction (move, maxPct, critMaxPct, "
                           "ko, could_be_up_to, crit_could_be_up_to, bound, damage, grows_to, x2_if_you_move_first, "
                           "fullPct, goes_first, no_effect, blocked, fails, may_fail), its dangers and unknowns "
                           "(delayed, ability_unmodelled, kills_on_rolls, weather_uncertain, why, error, status, works, "
                           "fallback), its `effects` on the incoming Pokemon (not the foe's own \"self\" effects) and "
                           "`crit_chance` when 50% or more; `switch_ins_full: \"battle_preview\"`: battle_preview has "
                           "the full rows (every foe move, minPct, facts, every effect, hit, expected_pct). In a double battle the per-target rows (`mine[].vs`, `theirs[].vs`) "
                           "drop the repeated `pp` and a `crit_chance` under 0.5, and the foes' rows also drop "
                           "`minPct`, `hit` and `expected_pct`. Hit records: `source: \"leech_seed\"` is the seeded one's drain, with `heal: true` "
                           "the seeder healed (negative `damage`; `unknown: [\"heal_cap\"]`: at most that much); a "
                           "binding move's damage each turn is `source: \"move\"` with that `move` and the user's side "
                           "(`attacker` null with `unknown: [\"attacker\"]` when its use was not seen), and so is a Future Sight or Doom Desire that lands (its `text` \"X took the ... attack!\"); a move that "
                           "targets its own user writes none. done/battle_won, battle_lost, ran, caught, foe_fled "
                           "when the battle ends (`state_summary` is the overworld state); done/outcome_unknown when "
                           "it ended but how could not be read (logged as unknown, never as a loss). Any result that ends a "
                           "battle has `held_items_lost` [{slot, name, began_with, holds_now}] when party Pokemon hold no "
                           "longer what they began it with (knocked off, eaten, swapped), read after the "
                           "game gave back what it restores (an expansion game restores no berry); null when a catch closed before "
                           "that: look at `team` once on the field. "
                           "interrupted/choice_prompt with prompt_kind, `prompt_basis` (\"script\" or \"text\", as "
                           "get_state) and text (learn_move: call learn_move; "
                           "use_next, nickname, shift, add_to_party: call answer_prompt; add_to_party, a catch with a full party, says "
                           "in `answers` what yes and no do); interrupted/evolution with a packet; "
                           "interrupted/choose_sent_to_pc after yes to add_to_party: the party screen asks who goes to the PC "
                           "(its hint has the presses); "
                           "interrupted/choose_switch at the party menu; interrupted/unknown_screen when the screen "
                           "is not recognised (nothing pressed); interrupted/double_battle_unsupported in a wild "
                           "double battle (nothing pressed: call ask_user, never "
                           "press_buttons). failed with nothing or only the cursor moved: not_my_turn (with a dialogue open on the "
                           "field, a trainer's words before the battle: its text, and advance_dialog continues it), "
                           "illegal_action, bad_action, menu_desync, not_discovered, timeout; failed/move_refused "
                           "when the game refused the move (its text in the hint; never retried); failed/trapped when"
                           " the game refused a switch (a trapping move or ability; its menu is closed again); a switch "
                           "or run that is known to be blocked is illegal_action with the reason, nothing pressed (a "
                           "replacement after a faint never is); failed/switch_unconfirmed when "
                           "the party menu closed but the chosen Pokemon never showed as active (check get_state "
                           "before acting). A result whose hint is not the battle text carries `lines`, the battle "
                           "pages the call read (a failed call's too); a KO whose move page was never read names the "
                           "move from PP, an Encore/Choice lock or the last move (the hit's `move_source`). `retried:"
                           " true`: a dropped move press was pressed once more; when the turn played and the next "
                           "turn's move menu ended up open, one B gives done/turn at the action menu, else "
                           "failed/menu_desync still carries the turn's `hits` and HP and nothing more is pressed. "
                           "Battle tools return to the Fight/Bag menu themselves from an open move menu or battle bag"
                           " (one B per menu level, read back after each; failed/menu_desync if it does not appear; "
                           "`closed_first` in the result says which they closed); "
                           "the party menu, prompts and text get no B. Double battles (get_state's `battle.format` is"
                           " \"double\"; a walking tool's trainer_ahead stop with `double: true` says one is coming): "
                           "each order is {\"pos\": \"left\"|\"right\"} plus exactly one of \"move\": 0-3 (+ \"target\"), "
                           "\"switch\": 0-5 or nickname, or \"item\": name (+ \"target\": a party slot or nickname). A "
                           "move's `target` (\"foe_left\", \"foe_right\", \"ally\" or \"self\") is required exactly when its "
                           "preview row has `needs_target: true` (the game opens the target picker this turn) and "
                           "must be one of the row's `vs` keys; otherwise leave it out (if given, it must be the one "
                           "Pokemon the move will hit). Leave out a position that is empty or gets no action menu this "
                           "turn: recharge, a move that locks it for several turns (Rollout, Outrage, Thrash, Uproar)"
                           " or Bide; an order for it is refused (`refused` reason bad_action, \"leave it out\"). The single forms are refused in a double battle (bad_action) and "
                           "`orders` in a single battle; {\"advance\": true} works in both. Every order is checked "
                           "before any press: failed/illegal_action with `refused` [{pos, reason, hint}] (bad_action,"
                           " illegal_action, rule_blocked or not_discovered: a missing or extra order, a foe's "
                           "position, an empty move slot, 0 PP, a move blocked by Disable, Taunt, Encore or a Choice "
                           "lock, a move whose target screen is not discovered, a wrong or missing target, a fainted,"
                           " Egg or on-field switch slot, a slot ordered twice, a Pokemon dead by the rules on the "
                           "field, whose only order is a switch) and nothing pressed. Orders are entered left, then "
                           "right. If one fails after another was entered, the tool backs out with B through screens "
                           "it has identified (read back after each) and the result has `entered`, `held` (the orders"
                           " the game still holds), `unknown` (those it could not tell; only when any) and `at` "
                           "({pos, phase} now); every other failed or interrupted result after orders were entered "
                           "also has `held` and, when any, `unknown` (none held once the turn's text was paged). A "
                           "call made at the right's action menu while the left can act first takes the left's held "
                           "order back with B; failed/menu_desync if the game keeps it (call ask_user). "
                           "failed/move_refused: the game refused an order (the position, the move and the game's "
                           "text in the hint); the tool pages that text with one A, reads the seat's menu back and "
                           "backs out to your first action menu, so `held` is normally []; if no menu came back, "
                           "`held` and `unknown` say what the game may still hold. failed/no_effect: an item would "
                           "have no effect (kept, turn not spent). Under Encore the Pokemon still gets its menu: order the "
                           "locked move's slot (others "
                           "are refused when the lock is known): done/turn has `forced` {positions, note}. done/turn "
                           "adds `format`, `entered`, `item_events`, `switched_in` {pos: {nickname, personality}} and"
                           " `actives` {pos: personality}; `hits` carry `attacker_pos` and `target_pos` (one hit per "
                           "target of a spread move), faint events carry `pos`. No B is pressed to leave a move menu "
                           "or bag in a double battle: battle_turn needs one of your action menus (else not_my_turn, "
                           "nothing pressed). When one of yours faints: interrupted/choose_switch with `position` "
                           "(whose party menu is open) and `empty` (positions that will stay empty: no Pokemon left "
                           "to send); {\"switch\": n} fills that position (with two empty, another choose_switch "
                           "follows); a Pokemon already on the field or already sent to the other position is "
                           "refused, nothing pressed.",
            "catch": "Opens the bag, the Poke Balls pocket, selects `ball` and uses it; needs that ball in the bag. "
                     "From an open move menu or battle bag it returns to the Fight/Bag menu first (one B per menu "
                     "level, read back after each; failed/menu_desync if it does not appear; `closed_first` says "
                     "which it closed). failed/not_discovered "
                     "when the bag is not yet discovered for this ROM (nothing pressed); failed/menu_desync when the "
                     "bag cursor did not land on that ball (nothing thrown; the bag may still be open: check "
                     "get_state); failed/refused_by_game when the game itself refused the ball (its words in the hint: "
                     "its own Nuzlocke mode, a full box, no Pokemon in sight...): no ball used, the turn not spent, back "
                     "at the action menu; interrupted/double_battle_unsupported in a wild double battle "
                     "(nothing pressed: call ask_user); a trainer double battle is refused like any trainer "
                     "battle (illegal_action). The rules engine refuses (rule_blocked, nothing pressed) when the "
                     "encounter's area is used, it is a dupe, it does not count (not_counted: no Poke Balls received "
                     "yet), the ball is in the rules' banned_items, or the run is over; rule_check_failed when the "
                     "rules cannot be checked (e.g. no encounter verdict for this battle): fail closed, nothing "
                     "pressed. A catch gives exp as a KO does: `level_cap` (the preview's `catch_level_cap`, read "
                     "before the throw) is a note, never a refusal. A first catch's Pokedex page (\"... data was added to "
                     "the POKeDEX.\") gets one A, as the level-up box does, and the call goes on to the nickname "
                     "question. failed/no_ball (nothing pressed): that ball is not "
                     "in the bag.",
            "learn_move": "The previous result's prompt packet has the new move and the current ones. A slot answer "
                          "to an open \"Stop learning X?\" is refused with nothing pressed. In a battle: done/turn or "
                          "the battle's end after the text, or interrupted/choice_prompt if another prompt follows; "
                          "None logs move_skipped only once \"did not learn X\" shows (else "
                          "interrupted/unexpected_text, nothing more pressed). Outside a battle (TM, Rare Candy): "
                          "done/replaced or done/skipped (a `move_skipped` event {move, slot, personality, item when a TM} in "
                          "`new_events`, logged only after the game's \"did not learn\" page, else failed/not_verified; "
                          "its `slot` is the party slot counted from 0, a field it could not read is null and named in "
                          "`unknown`); when a Rare Candy's learn goes on, interrupted/learn_move "
                          "(another level-up move), interrupted/evolution_learn_move (with `packet` and `move`: call "
                          "learn_move again) or interrupted/evolution_learn_refused (call ask_user); its result "
                          "carries an `evolution` event when the learn went on into an evolution (stopped, with a "
                          "note, when the use_item that raised the question had allow_evolution=False). "
                          "failed/bad_slot outside 0-3. On the forget screen it presses Down, Down, Up, Up (or Up, "
                          "Up, Down, Down near the bottom) to find its cursor, then moves to the slot; "
                          "failed/menu_desync (no A on a move; the hint says what was pressed and gives the hand "
                          "steps) when it cannot; move_learned is logged from the party's moves, also when you finish"
                          " by hand, and `warning` says so if another move than the slot's was forgotten; "
                          "failed/not_discovered (nothing pressed) when the forget screen is not yet discovered; a "
                          "forget screen an earlier call left open is finished by learn_move(slot) from where its "
                          "cursor is. failed/forget_refused (an HM move the game will not forget): the forget screen is "
                          "still open, or nothing was pressed; its hint says what to do next. Where this game is known "
                          "to refuse, the packet's option for an HM move has `not_possible`; a game known to allow it "
                          "forgets HMs like any move. It works the same in a "
                          "trainer double battle; interrupted/double_battle_unsupported if the text after it leads "
                          "into a wild double battle (call ask_user).",
            "answer_prompt": "Outside a battle it answers only an Egg hatch's \"nickname the newly hatched X?\" (after "
                             "advance_dialog's interrupted/hatch_nickname_prompt): yes opens the naming keyboard "
                             "(interrupted/naming_keyboard: call nickname), no goes back to the field; "
                             "failed/not_discovered (nothing pressed, the hand steps in the hint) where this ROM's "
                             "hatch scene is not discovered. It works the same in a trainer double battle (a party "
                             "menu then stops as battle_turn's choose_switch, with `position`); "
                             "interrupted/double_battle_unsupported in a wild double battle "
                             "(nothing pressed: call ask_user). Refused with nothing pressed: failed/cursor_on_no for \"yes\" "
                             "while the yes/no cursor reads on NO (A would answer No; \"no\" always presses B), "
                             "failed/wrong_tool on a learn-move "
                             "or \"Stop learning X?\" prompt (use learn_move), failed/unknown_prompt on a prompt it does "
                             "not handle (`text` in the result). Refused with rule_blocked for \"yes\" while only unusable gifts (D-177) of "
                             "yours are alive and none is on the field: at a wild battle's \"Use next POKeMON?\" it would "
                             "send one out, a white-out (D-206); answer no and flee (D-209). Its refusals in a battle carry `prompt_basis` "
                             "(\"script\" or \"text\", as get_state) beside `prompt_kind`.",
            "choose_party": "Each pick is chosen by ENTER in its submenu and read back in RAM, then CONFIRM: "
                            "done/chosen with `chosen` [{slot (from 0), nickname, personality}]. Pick fewer than 3 "
                            "when fewer can fight. Refused with nothing pressed: bad_action"
                            " (not 1 to 3 different slots), illegal_action (an empty slot, an Egg or 0 HP), "
                            "not_choose_screen (that party screen is not open), not_discovered, rule_blocked (a "
                            "Pokemon dead by the rules or an unusable gift, D-177), unknown_name, bad_slot. Any unexpected screen stops with "
                            "nothing more pressed (failed/menu_desync, no_enter: the submenu shows NO ENTRY, "
                            "too_many), with `chosen` so far: call ask_user, never press_buttons."}},
    "field": {"question": "How do the party, item, PC, shop and naming tools work, and what can they return?",
        "tools": {
            "team": "the party",
            "exp_share": "the Exp. Share",
            "running": "running",
            "pc": "the boxes",
            "party_order": "swap slots",
            "give_item": "hold an item",
            "take_item": "take it back",
            "use_item": "use an item in the field",
            "use_repel": "a Repel",
            "set_exp_share": "Exp. Share on/off",
            "set_running": "run or walk",
            "save_game": "save",
            "pc_deposit": "party -> box",
            "pc_withdraw": "box -> party",
            "pc_move": "box -> box",
            "bury": "the dead -> graveyard box",
            "bench": "over the cap -> box",
            "unbench": "back from the bench",
            "buy": "a Mart purchase",
            "sell": "a Mart sale",
            "nickname": "the naming keyboard",
            "interact": "press A on something",
            "advance_dialog": "page dialogue",
            "choose": "a prompt menu",
            "press_buttons": "raw keys"},
        "details": {
            "party_order": "Start menu, POKeMON, slot A, SWITCH, slot B; entries chosen by their on-screen text, "
                           "every press checked in RAM, the order read back: done/reordered with `from`, `to` (from "
                           "0) and `personalities`. Refused (rule_blocked, nothing pressed) when a Pokemon dead by "
                           "the rules or an unusable gift (D-177) would go to slot 0, whatever its HP reads. B back to the overworld at the end "
                           "or on any failure; interrupted/menu_desync with `menu` (what was read instead) when a "
                           "press did not reach the expected screen; failed/not_discovered when the field menus are "
                           "not discovered (nothing pressed). An unknown name (unknown_name) or an index past the "
                           "party (bad_slot) is refused with the party by index in the hint, nothing pressed; "
                           "`resolved` names who the slot went to.",
            "give_item": "Party menu, ITEM, GIVE, the item in its pocket. A \"swap items?\" prompt is answered yes only"
                         " when its text names the held item (it then goes back to the bag); any other prompt stops it "
                         "(interrupted/unexpected_prompt) and presses No. done/given once the held item reads back. "
                         "Refused with nothing pressed: rule_blocked (a dead Pokemon), not_in_bag, unknown_item, or "
                         "the item already held. interrupted/menu_desync when the bag cursor is not on that item "
                         "(nothing given, menus closed with B): check `bag`, then call again. An unknown name "
                         "(unknown_name) or an index past the party (bad_slot) is refused with the party by index in "
                         "the hint, nothing pressed; `resolved` names who the slot went to.",
            "take_item": "Party menu, ITEM, TAKE; done/taken once the held item reads empty. Refused "
                         "(holding_nothing) for one holding nothing. An unknown name (unknown_name) or an index past "
                         "the party (bad_slot) is refused with the party by index in the hint, nothing pressed; "
                         "`resolved` names who the slot went to.",
            "choose": "`option`: the index from 0, or an option's name as get_state's `options` lists it (case ignored). "
                      "failed/bad_option (nothing pressed) when the index is past the list, or no option or more than one has that name, with the options "
                      "in the hint, or when this prompt's names cannot be read (a YES/NO box: 0 = YES). "
                      "interrupted/choose_item (from advance_dialog and interact too): the script opened the bag for you to "
                      "choose an item (screen bag_choose): use_item(item) picks it.",
            "use_item": "In a bag a script opened to choose from (screen bag_choose), without a slot: puts the cursor on the "
                        "item, checks it, picks it and pages the script's text: the result is advance_dialog's, with `picked` "
                        "and `bag_changes`; failed/wrong_pocket, not_in_bag (nothing pressed, the bag stays open). Else: "
                        "Start menu, BAG, the item, USE, then the Pokemon. PP items: `move` picks the move (from 0, "
                        "in the order `team` lists them); failed/no_such_move when it names an empty move slot, "
                        "failed/pp_up_limit for a PP Up or PP Max on a move that has had 3 PP Ups "
                        "(nothing pressed). TMs/HMs teach the move: failed/cannot_learn or failed/already_knows with "
                        "the game's text. done/used is checked in RAM (HP, level, species, moves, PP, bag count). "
                        "failed/no_effect when the game used nothing up (its text, e.g. \"It won't have any effect.\", "
                        "in the hint). interrupted/menu_desync when the bag row, move row or TM question was not the "
                        "expected one (nothing chosen, menus closed with B): check `bag` and `team`, then call again. "
                        "The Mach Bike with no slot gets on or off (SELECT when registered, else the bag's USE): "
                        "done/got_on or got_off read back from the bike bit; failed/bike_refused with the game's words; "
                        "failed/bike_state_unverified while the bit is not measured on this ROM (nothing pressed)."
                        " Any other item the ROM gives no party target (most key items) needs no slot: done/used with "
                        "`bag_changes` {item: {before, after}}; done/used_unverified when the bag did not change (the "
                        "game's text in the hint says whether it worked); failed/not_closed when B did not close what "
                        "it opened; failed/not_usable (nothing pressed) when the ROM gives it no field use."
                        " A rod is refused (use_fish): call fish. An item that starts a wild battle (Honey) has "
                        "find_encounter's rules: encounter_at_risk unless confirm=True, rule_blocked on a used area."
                        " An `evolution` event gives `from` and `to` as species names and `to_species` as the species id."
                        " `count` uses up to that many on one Pokemon and stops at the first learn question, evolution, refusal "
                        "or empty bag: `used` says how many, `stopped` why (null when all were used)."
                        " A move-learn prompt (Rare Candy level-up, TM with four moves) is NOT answered: "
                        "interrupted/learn_move with the prompt text. An evolution that then asks to learn a move: "
                        "interrupted/evolution_learn_move with `packet` and `move` (call learn_move), or "
                        "interrupted/evolution_learn_refused when the scene could not be handed over (call ask_user)."
                        " Evolutions are let through (B is never pressed on an evolution scene) unless "
                        "allow_evolution=False, which stops a Rare Candy's evolution; a stone's cannot be stopped (it"
                        " evolves and the notes say so); the learn_move that answers its interrupted/learn_move "
                        "follows the same allow_evolution. Refused with nothing pressed: a dead or 0-HP Pokemon "
                        "(revives included), an Egg, a banned item, an item not in the bag, and a Rare Candy or Exp. "
                        "Candy that would pass the level cap (rule_blocked; for an Exp. Candy the hint says how many "
                        "of each size still fit; where the game's own cap is read and holds for candies, only a Pokemon at "
                        "that cap is refused, and an Exp. Candy's exp past it is lost) or while caps are on but the cap (or, for an Exp. Candy, the "
                        "Pokemon's growth rate or exp) cannot be read (cap_unknown), unless allow_over_cap=True "
                        "(logged as a rule_note). An Exp. Candy's exp comes from this ROM's candy exp table "
                        "(profile.mechanics.exp_candy); while that table is not known an Exp. Candy under a level cap "
                        "is refused too (cap_unknown, \"this ROM's candy exp table is not known\"; allow_over_cap=True "
                        "uses it anyway, logged as a rule_note over_cap with `unknown: [\"candy_exp\"]`; Rare Candy still works). allow_over_cap only lifts this refusal: a ROM with its own Rare "
                        "Candy cap still answers failed/no_effect. Repels: use_repel. An unknown name (unknown_name) "
                        "or an index past the party (bad_slot) is refused with the party by index in the hint, "
                        "nothing pressed; `resolved` names who the slot went to.",
            "use_repel": "Start menu, BAG, the item, USE. Refused (rule_blocked) when the run's rules set "
                         "`encounters.repel_manipulation: forbidden` or ban the item.",
            "save_game": "Start menu, SAVE (chosen by its text), YES to \"save the game?\" and to the overwrite "
                         "question (or the WARNING about a different game file), then the game's own \"saved the game\""
                         " back to the overworld. A is pressed only on a recognised question with the cursor read on "
                         "YES; any other text stops it (interrupted/unknown_text, nothing more pressed). Otherwise "
                         "failed/save_error, canceled, not_saved, battery_not_written or no_run_battery (the emulator"
                         " was not started with this run's battery file: nothing pressed), with `texts` seen. The "
                         "save goes to runs/<run>/saves/, never another run's.",
            "set_exp_share": "The game says \"turned on\" / \"turned off\", then B to the overworld; the state is read "
                             "back from its flag, else the game's text; done/toggled has `texts`.",
            "set_running": "kind hold_b: done/set, nothing pressed; every later walked step holds B while on. kind "
                           "auto_run_toggle: taps the profile's key, reads the game's message (the one the profile "
                           "records) as the proof, closes it with A and ends in the overworld; when the first tap "
                           "gave the other state it taps once more: done/toggled (verified_by message, `texts`), "
                           "failed/unexpected_text (any other text: nothing more pressed), failed/not_closed, "
                           "failed/unverified. A toggle that shows no message is tapped only when RAM knows the state"
                           " (verified_by ram). Refused with nothing pressed: failed/state_unknown, "
                           "failed/no_running, failed/unknown_kind, failed/not_in_overworld.",
            "running": "auto_run_toggle: `on` is read from RAM when the profile knows the flag, else from the game's "
                       "own message the last time the key was pressed (set_running, press_buttons or a walk that met "
                       "it), kept in this server's memory, so a restart forgets it. Running does not change the walk "
                       "tools' stops.",
            "pc": "HP and status of a boxed Pokemon are as stored in the box; one at 0 HP counts as dead (`standing.dead`, with `dead_note` when the run's log holds no death for it) and is never"
                  " withdrawn. On a ROM whose profile says the PC heals on withdrawal (mechanics.pc_heals_on_withdraw) "
                  "a hurt or statused one shows full HP and no status, with `stored_hp` and `stored_status` as the box "
                  "holds them (the 0 HP rule reads the stored HP). The graveyard box is rules.yaml `pc.graveyard_box`, default the last box.",
            "pc_deposit": "At the PC: storage PC, DEPOSIT POKeMON, the slot, STORE, the box in the \"Deposit in which "
                          "BOX?\" chooser. Every press is checked in RAM (cursor area and position, the menu's own "
                          "entry texts, the chooser's box) and the result read back from the PC and the party: "
                          "done/deposited with `box`, `box_slot` (from 0) and a `pc_deposit` event. RELEASE is never "
                          "selected. Refused before any press: rule_blocked (a dead Pokemon outside the graveyard "
                          "box: use bury; a living one into it), failed/last_pokemon (the last living party member), "
                          "bad_box, box_full, bad_slot. failed/not_deposited when the read-back disagrees. Every PC "
                          "tool travels to the nearest Pokemon Center first when you are not in one; it takes no fight_trainers, detour_limit or try_doors: on a "
                          "trainer_ahead stop, travel_to(\"pokemon_center\", fight_trainers=True) (or "
                          "detour_limit=None) first, then call it again. A way across an unused area's land encounter tiles or surfed water stops with "
                          "interrupted/encounter_at_risk as travel_to does; confirm=True goes ahead. After a walk to the Center, `steps` counts "
                          "the tiles walked as well as the presses, and `moved` says from where (map, tile) to where you "
                          "stand now, whether the tool finished or stopped; a `blocked`"
                          " or failed way is met again by the same call: clear the way, or travel_to another Center "
                          "first. An `interact` refusal at the PC (door_ahead, facing_unknown, tiles_unread) or "
                          "interrupted/moved comes back as itself with its hint. failed/pc_blocked: an object stands on every reachable tile in front of the PC (a wanderer is waited for once, 300 frames, nothing pressed); `blocked_by` {local_id, at} names it; use another Center's PC (travel_to(\"<town> pokemon center\")), then call again; that wait may end in interrupted/battle or failed/not_in_overworld. A door_condition_unknown stop names the travel_to(\"pokemon_center\", try_doors=True) to make first. A ride, step_trigger or warp_ahead stop comes back as travel_to gives it, with no `resume`, its `ride`, `door`, `trigger` and `arrival` copied: do what its hint says first (take the ride: interact at it, answer as the game asks), then call again. Other failures: no_places, not_in_center, "
                          "no_access_to_pc, no_pc_menu, not_closed, menu_desync, not_discovered (the PC storage is "
                          "not discovered or cannot be read). An unknown name (unknown_name) or an index past the "
                          "party (bad_slot) is refused with the party by index in the hint, nothing pressed; "
                          "`resolved` names who the slot went to.",
            "pc_withdraw": "At the PC: storage PC, WITHDRAW POKeMON, the box title arrows, the slot, WITHDRAW. "
                           "Verified by the PC contents and the party: done/withdrawn with `party_slot` (from 0) and "
                           "a `pc_withdraw` event. Refused before any press: an unusable gift (rule_blocked: \"it is kept but never fielded (D-177)\"), a dead Pokemon (one at 0 HP in the box "
                           "included), anything in the graveyard box (nothing leaves it), a full party, an empty "
                           "slot, a bad box or slot. failed/not_withdrawn when the read-back disagrees. Every PC tool"
                           " travels to the nearest Pokemon Center first when you are not in one; it takes no fight_trainers, detour_limit or try_doors: on a "
                           "trainer_ahead stop, travel_to(\"pokemon_center\", fight_trainers=True) (or "
                           "detour_limit=None) first, then call it again. A way across an unused area's land encounter tiles or surfed water stops with "
                          "interrupted/encounter_at_risk as travel_to does; confirm=True goes ahead. After a walk to the Center, `steps` counts "
                          "the tiles walked as well as the presses, and `moved` says from where (map, tile) to where you "
                          "stand now, whether the tool finished or stopped; a `blocked`"
                          " or failed way is met again by the same call: clear the way, or travel_to another Center "
                          "first. An `interact` refusal at the PC (door_ahead, facing_unknown, tiles_unread) or "
                          "interrupted/moved comes back as itself with its hint. failed/pc_blocked: an object stands on every reachable tile in front of the PC (a wanderer is waited for once, 300 frames, nothing pressed); `blocked_by` {local_id, at} names it; use another Center's PC (travel_to(\"<town> pokemon center\")), then call again; that wait may end in interrupted/battle or failed/not_in_overworld. A door_condition_unknown stop names the travel_to(\"pokemon_center\", try_doors=True) to make first. A ride, step_trigger or warp_ahead stop comes back as travel_to gives it, with no `resume`, its `ride`, `door`, `trigger` and `arrival` copied: do what its hint says first (take the ride: interact at it, answer as the game asks), then call again. Other failures: no_places, not_in_center, "
                           "no_access_to_pc, no_pc_menu, not_closed, menu_desync, not_discovered (the PC storage is "
                           "not discovered or cannot be read). A box slot counts from 0 (0-29, row by row, 6 across, "
                           "as `pc` lists it); an unknown name (unknown_name) or a slot past 29 (bad_slot) is refused"
                           " with the box's Pokemon by slot in the hint, nothing pressed; `resolved` names who the "
                           "slot went to.",
            "pc_move": "MOVE POKeMON, pick it up (MOVE), carry it across the box arrows, PLACE. Verified by the PC "
                       "contents: done/moved with `box`, `box_slot` (from 0) and a `pc_move` event. Refused before "
                       "any press: moving out of the graveyard box, a living Pokemon into it, a dead one (0 HP "
                       "included) anywhere else, the same box, a full target box, an empty slot. If a step fails "
                       "while the Pokemon is in the cursor's hand the result says so: check `pc`. failed/not_moved "
                       "when the read-back disagrees. Every PC tool travels to the nearest Pokemon Center first when "
                       "you are not in one; it takes no fight_trainers"
                       " or detour_limit: on a trainer_ahead stop, travel_to(\"pokemon_center\", fight_trainers=True) "
                       "(or detour_limit=None) first, then call it again. A way across an unused area's land encounter tiles or surfed water stops with "
                          "interrupted/encounter_at_risk as travel_to does; confirm=True goes ahead. After a walk to the Center, `steps` counts "
                          "the tiles walked as well as the presses, and `moved` says from where (map, tile) to where you "
                          "stand now, whether the tool finished or stopped; a `blocked`"
                          " or failed way is met again by the same call: clear the way, or travel_to another Center "
                          "first. An `interact` refusal at the PC (door_ahead, facing_unknown, tiles_unread) or "
                          "interrupted/moved comes back as itself with its hint. failed/pc_blocked: an object stands on every reachable tile in front of the PC (a wanderer is waited for once, 300 frames, nothing pressed); `blocked_by` {local_id, at} names it; use another Center's PC (travel_to(\"<town> pokemon center\")), then call again; that wait may end in interrupted/battle or failed/not_in_overworld. A door_condition_unknown stop names the travel_to(\"pokemon_center\", try_doors=True) to make first. A ride, step_trigger or warp_ahead stop comes back as travel_to gives it, with no `resume`, its `ride`, `door`, `trigger` and `arrival` copied: do what its hint says first (take the ride: interact at it, answer as the game asks), then call again. Other failures: no_places, not_in_center, "
                       "no_access_to_pc, no_pc_menu, not_closed, menu_desync, not_discovered (the PC storage is not "
                       "discovered or cannot be read). A box slot counts from 0 (0-29, row by row, 6 across, as `pc` "
                       "lists it); an unknown name (unknown_name) or a slot past 29 (bad_slot) is refused with the "
                       "box's Pokemon by slot in the hint, nothing pressed; `resolved` names who the slot went to.",
            "bury": "Same checks and presses as pc_deposit; the graveyard box is rules.yaml `pc.graveyard_box` "
                    "(default the last box). holds_item: the result names `held_item` and the hint says so; after "
                    "another refusal (last_pokemon) the hint names only the held item. A buried Pokemon keeps its "
                    "held item in the graveyard box, where no tool reaches it; give_item to the fallen is refused. An"
                    " unknown name (unknown_name) or an index past the party (bad_slot) is refused with the party by "
                    "index in the hint, nothing pressed; `resolved` names who the slot went to. No route to any PC (the League "
                    "rooms lead only on): failed/no_pc_reachable; the death is already recorded: keep it in the party, "
                    "never send it out, bury it at the next PC. A way still open (someone to talk to, scripted exits)"
                    " stays no_path with travel's hint.",
            "bench": "Same presses as pc_deposit. Refused (rule_blocked) unless the Pokemon is above the current cap;"
                     " force=True with a `reason` lifts that (logged as a rule_note); never a dead Pokemon (bury) or "
                     "the last living one. An unknown name (unknown_name) or an index past the party (bad_slot) is "
                     "refused with the party by index in the hint, nothing pressed; `resolved` names who the slot "
                     "went to.",
            "unbench": "Same presses as pc_withdraw. Refused (rule_blocked) while it is still over the cap, for an unusable gift (D-177), for a "
                       "dead one (0 HP in the box included) or anything in the graveyard box; cap_unknown while caps "
                       "are on but the cap cannot be read. A box slot counts from 0 (0-29, row by row, 6 across, as "
                       "`pc` lists it); an unknown name (unknown_name) or a slot past 29 (bad_slot) is refused with "
                       "the box's Pokemon by slot in the hint, nothing pressed; `resolved` names who the slot went "
                       "to.",
            "buy": "In a Mart it buys there, unless `town` names another; else it walks with travel_to to the nearest"
                   " Mart whose clerk sells the item (the ROM's shop data), or to the one in `town`. It stands in "
                   "front of a clerk, BUY, the item in the clerk's live list, the quantity, then YES only when the "
                   "shop's prompt names the item and shows exactly quantity x the item's price; a prompt that differs"
                   " is backed out (interrupted/price_mismatch, nothing spent). A clerk may have several shop "
                   "variants and lists grow with badges: the live list is the truth; a variant whose story flags or "
                   "badges read unset does not count, and not_sold_here's `closed_marts` [{map, town, opens}] names "
                   "the shut ones that list it (in `town` when given). A street stall is a Mart too (its clerk is talked to "
                   "across the counter). done/bought with `money`, "
                   "`qty_in_bag` {before, after}, `shop` {map, town, steps} and a `bought` event. Refused before "
                   "pressing: unknown_item, bad_quantity, not_enough_money, rule_blocked (a banned item), "
                   "not_sold_here (no known stock list of a Mart, or of one in `town`, has it; no clerk of this Mart "
                   "sells it; or it is not in the live list); failed/no_path when Marts sell it but no walking path "
                   "reaches any of them from here (a boat or other scripted ride, or a closed gate, comes first; "
                   "`sold_at` names them). Every not_sold_here lists `sold_at` [{map, map_name, town}] (up to 5, nearest first): call again"
                   " with town= one of them. failed/bad_target with `towns` for an unknown `town`. The walk stops as "
                   "travel_to does (encounter_at_risk unless confirm=True; after a battle or dialogue call again to "
                   "continue); after the walk `steps` counts the tiles walked as well as the presses and `moved` says from "
                   "where (map, tile) to where you stand now, whether it finished or stopped; and a `blocked` or failed way is met again by the same call: clear the way, or travel_to "
                   "another Mart first. An `interact` refusal at the clerk (door_ahead, facing_unknown, "
                   "tiles_unread) or interrupted/moved comes back as itself with its hint. buy and sell take"
                   " no fight_trainers or detour_limit: on a trainer_ahead stop the hint names the travel_to(\"<g.n>\","
                   " fight_trainers=True) (or detour_limit=None) to make first, then call again; a door_condition_unknown stop "
                   "names the travel_to(<target>, try_doors=True) to make first. A ride, step_trigger or warp_ahead stop comes back as travel_to gives it, with no `resume`, its `ride`, `door`, `trigger` and `arrival` copied: do what its hint says first (take the ride: interact at it, answer as the game asks), then call again. failed/clerk_blocked: objects stand "
                   "on every reachable tile in front of the clerk (a wanderer is waited for once); `blocked_by` "
                   "{local_id, at} names the first. not_sold_here may carry `sold_at_order` when the world data is "
                   "stale: `sold_at` is then in map order, not nearest first. Other failures: "
                   "no_places, not_in_mart, no_access_to_clerk, no_clerk_menu, not_closed, not_verified.",
            "sell": "Outside a Mart it walks to the nearest one first, as buy does (confirm, trainer_ahead). SELL "
                    "opens the bag in sell mode; YES only when the offer equals quantity x the item's price / the "
                    "ROM's sell divisor. Money and the bag are read back: done/sold with `qty_in_bag` and a `sold` "
                    "event. Refused before pressing: unknown_item, bad_quantity, not_sellable (key items, HMs, items "
                    "without a price), not_in_bag (more than the bag holds). interrupted/menu_desync when the bag "
                    "cursor is not on that item (nothing sold, the shop closed with B): check `bag`, then call again;"
                    " interrupted/price_mismatch when the offer differs. Other failures as buy.",
            "nickname": "A game whose own rules force nicknames opens the keyboard with no yes/no question: the tool "
                        "before it stops at interrupted/naming_keyboard. The keyboard's character grids come from the ROM; every cursor move is read back from RAM (a"
                        " dropped press is re-planned), A is pressed only on the target cell, and the name buffer is "
                        "checked after every letter (a wrong one is deleted and retyped); then START and A on OK. "
                        "Refused before pressing: failed/not_on_keyboard (its hint names the Name Rater's map, for a gift "
                        "the game asks no name for), unsupported_character (the result lists the"
                        " keyboard), too_long (the screen's limit, at most 12 stored on an expansion ROM, 10 on "
                        "vanilla), name_taken or rule_blocked (nicknames are unique across the ledger, party, PC and "
                        "the fallen). `what` (pokemon, player, box; from the ROM template): the player's own name "
                        "(new-game intro) skips the Pokemon rules, is checked against the player name and records no "
                        "`nickname` event. done/named records a `nickname` event for a Pokemon; done/named_unverified"
                        " (the keyboard closed but the name does not read back yet: check `team`; the hint says when "
                        "the kind was unreadable) records none. A catch with a full party is sent to the PC after the name: "
                        "the result has `where: \"box\"`, and the log records the catch "
                        "(`in_party: false`), which uses the area like any catch, and `sent_to_pc: true` when the box read-back "
                        "proves it. After a catch's keyboard the battle goes on as battle_turn's would (`named` keeps "
                        "the naming's reason): done/caught, or interrupted/evolution when a Pokemon evolves after it "
                        "(answer with battle_turn({\"evolution\": ...}), then learn_move). The run's naming `theme` is guidance, not checked. done/named carries "
                        "`nickname_event` {name, species, where, party_slot or box and box_slot}, counted from 0 like "
                        "every index the tools show. A catch with no nickname at the end of its battle is noted in the "
                        "log (nickname_missing) until a name is logged; after nickname or a PC tool, one named in a box"
                        " but unnamed in the log gets its `nickname` event from the box. A name typed past the tools "
                        "(raw presses) that is already used in the run is noted (nickname_duplicate); the log keeps "
                        "the true name.",
            "advance_dialog": "A PokéNav Match Call (get_state `screen: \"match_call\"`): it pages the call to its end, "
                              "pressing A only on a call page that waits for it (at most 60 presses), and returns "
                              "done/closed with the call's text. An Egg's hatch: it pages \"Oh?\" (or \"Huh?\"), then waits through the hatch scene pressing nothing "
                              "and stops at interrupted/hatch_nickname_prompt; on a ROM where that scene is not "
                              "discovered yet it stops at interrupted/egg_hatching with the steps to do by hand.",
            "interact": "Turns with one tap only when not facing that way already (facing it, it presses A only), so it "
                        "never walks. Refused with nothing pressed: failed/door_ahead (the tap would take a door or "
                        "warp ahead, or an arrow warp underfoot: walk_to it to go through), failed/facing_unknown, "
                        "failed/tiles_unread. If a press still moved the player: interrupted/moved with `map_changed` "
                        "(true when it went through a warp), nothing pressed after it. `moved` {from, to, why} on any other "
                        "result: the script it started moved the player itself (a following Pokemon that smashes a rock or "
                        "cuts a tree changes places with him first)."}},
    "grind": {"question": "How does grind train, and why did it stop?",
        "tools": {
            "grind": "wild battles with one move up to a level",
            "party_order": "the lead it fights with",
            "set_exp_share": "who shares the exp",
            "battle_turn": "play a battle grind handed back"},
        "details": {
            "grind": "It searches only a used area's land encounter tiles (grass, sand, ash, cave floor: the ROM's tile "
                     "table), first those reached without stepping into a live object's tile (one may stand in a "
                     "fence gap). "
                     "`target_level` defaults to the level cap, or 100 with caps off. "
                     "Refused with nothing pressed: failed/bad_move (not a damaging move of the lead, by slot or "
                     "name), failed/bad_max_battles (1..100), failed/no_party, failed/cap_unknown (caps on but "
                     "unreadable), failed/rule_blocked (the area's encounter is unused) or rule_check_failed, "
                     "interrupted/party_unreadable, interrupted/no_pp (the chosen move has 0 PP). Between battles: done/target_reached, done/max_battles, "
                     "interrupted/fainted_member (bury it; nothing to bury when the hint says it left the party), interrupted/status (the lead has any status, or another "
                     "member gained one during this call; another member's status from before the call is your call), "
                     "interrupted/no_pp (the chosen move ran out of PP: grind never uses another move; heal at a Pokémon Center or "
                     "restore its PP with an item from the bag, then call grind again), interrupted/step_budget (three searches in a row found no "
                     "battle), or another find_encounter stop. A map with no wild table for the method is never "
                     "refused as unused. Inside a battle it hands the open battle back, nothing more pressed, with "
                     "the `preview` that caused it: interrupted/danger (a foe hit or crit at the preview's upper "
                     "bound, plus your move's recoil, a confusion self-hit and the end-of-turn damage such as poison,"
                     " burn, weather or Leech Seed, can KO the lead at its live battle HP; or a damage, your own "
                     "move's included, is unknown; the hint names the moves), interrupted/cap_limit (the next KO "
                     "would take the lead, or anyone while the Exp. Share is on or unread, over the cap; never where the game's own cap is read and stops the exp), "
                     "interrupted/cap_unknown, interrupted/shiny (the foe is shiny; first turn, nothing pressed after"
                     " the opening text), interrupted/no_effect (the chosen move has no effect on this foe), "
                     "interrupted/no_pp (the chosen move has no live PP; grind never uses another move or Struggle), "
                     "interrupted/move_blocked (the chosen move is blocked or fails now), interrupted/perish_count "
                     "(the lead has a Perish Song count), interrupted/destiny_bond (the foe has Destiny Bond up: a KO"
                     " would take the lead with it), interrupted/trainer_battle, interrupted/double_battle (a wild double "
                     "battle: grind hands it back before any move; the battle is yours), interrupted/turn_limit, interrupted/status (the lead "
                     "is statused), interrupted/trapped (the lead cannot escape: `preview.run.blocked`), "
                     "interrupted/move_locked (`preview.lock`: Encore, Taunt, Disable, Torment, Choice, rampage, "
                     "recharge), interrupted/stat_drop (a lead stat stage at -4 or lower), interrupted/bide_stored (the"
                     " foe's Bide has stored damage; a Bide not yet storing damage is no danger). Finish the battle "
                     "with battle_turn, then call grind again. An evolution is returned as interrupted/evolution with"
                     " a hint naming battle_turn({\"evolution\": \"allow\"|\"cancel\"}). Any other "
                     "battle result (a learn-move prompt, a loss) is returned as it is, unanswered. "
                     "`lead`: {name, before, after, gained_exp, exp_per_battle, battles_to_target}; `exp_share` as "
                     "read. failed/at_cap (nothing pressed): the lead is at or over the level cap before any battle; "
                     "the hint names its level and the cap. done/target_reached with `battles: 0`: the lead was "
                     "already at or over target_level; the hint says no battle was played. bad_move's hint lists the"
                     " lead's damaging moves by slot from 0. danger's hint names only what the preview shows. "
                     "failed/no_encounter_tiles: none on this map; grind never travels, and battles only on the land "
                     "tiles of a used area (one recap's `areas_used` names with no method or with \"(land)\"). "
                     "rule_blocked while an unusable gift (D-177) is in the party: deposit it first. `new_events` "
                     "lists, in order, the events of every battle of the call (faints, level-ups, learns, evolutions, a battle "
                     "end other than a win), so a faint in an earlier battle shows there. On an emulator or bridge error the result "
                     "is {error, new_events} with the battles already played. The per-turn `hits`, the KOs and the won battle ends are left out of "
                     "`new_events` here (they are in the log); `hits_left_out` and `kos` count them, and `event_ids` keeps only the call's last id. Deaths, faints, catches, "
                     "level-ups, learn and evolution prompts and rule notes always stay."}},
    "notes": {"question": "How do I keep notes, read the run back, ask the user, or leave something for the comic?",
        "tools": {
            "narrate": "a story line or a note",
            "recap": "the run so far, notes included",
            "ask_user": "a question for the user",
            "user_answer": "record the reply",
            "screenshot": "keep a screen for the comic",
            "look": "see the screen"},
        "details": {
            "narrate": "A note is a fact or plan you want back later; notes stay in the run's log, so a restarted "
                       "server or a fresh session reads them back. rom=True writes it on the current area's page of "
                       "the ROM's wiki (the town's page inside a building), for every later run of this ROM: the "
                       "result has `wiki` (the page). If the page already has the same note under the same topic, "
                       "nothing is added and the result has `wiki_skipped: \"same note on the page\"`. In a test run "
                       "the wiki line is tagged \"(test run)\" and the result has `wiki_tagged: \"test run\"`. If the "
                       "wiki write fails, the note is still logged: `done` with `wiki_error` (calling again would log"
                       " it twice). Refused with nothing written: bad_kind (kind is story or note; rom=True on a "
                       "story), bad_text (empty, or a note over 400 characters; the hint gives the text's length; a story "
                       "has no limit), bad_topic (a note without a valid "
                       "topic, or a story with one); failed/no_run without an active run.",
            "recap": "`badges` and `level_cap` null with `badges_note`: the log holds no badge yet but the game reads some. `as_of` (the last event id) and `state_as_of` (the id the last state snapshot was taken at; "
                     "when it is older than `as_of`, `where`, `party` and `pc` may be out of date). `where`, `party` "
                     "(slot from 0, name, species, level, hp; `dead: true` for a member that died but is still in the"
                     " party) and `pc` (Pokemon per box, graveyard count) come from that snapshot (null before the "
                     "first one; `dead` is matched by Pokemon key, or by name with `matched_by: \"name\"` when the "
                     "snapshot's team does not line up; `unusable: true` for a gift that came after its area was "
                     "used, D-177, matched like `dead`: by the snapshot's team slot, else by name with `matched_by`; "
                     "matched by a name more than one Pokemon of the log carried, "
                     "`dead` or `unusable` reads \"ambiguous\", never a guess). Also `badges`, `level_cap`, `next_boss`, `dead` (one line each: name, species, "
                     "level, what killed it, where, in the battle the fatal faint happened in; a death by its own hand reads \"hurt itself in its confusion\" or \"its own <move>\"), `areas_used`, `families_caught`, `trainers_beaten` (count, and "
                     "the last 10 names the log holds), the newest 5 `open_questions` (ask_user questions with no "
                     "user_answer yet), `notes` (your newest note per topic, newest first, whole, up to 20 topics or "
                     "4,000 characters) and the last `narrations` story lines. Questions and stories "
                     "are cut at 150 characters with `cut: true`; `notes_left_out`, `questions_left_out` and "
                     "`trainers_beaten.names_left_out` count what was left out; `trainers_beaten.names_unknown` counts battles won "
                     "whose trainer name the log does not hold. It leaves out what the log cannot "
                     "tell. Without an active run: {error}.",
            "user_answer": "The wiki line goes on the area's page for puzzle and other questions, on rulings for "
                           "rules ones. In a test run it is tagged \"(test run)\". A retry for an answered qid writes "
                           "nothing new: it returns the first answer with `already: true`. failed/unknown_qid: no such "
                           "question in this run's log; failed/record_error: the log or wiki write failed (the hint "
                           "names the error).",
            "ask_user": "failed/record_error: the question could not be logged (the hint names the error); "
                        "a failed notification still returns waiting_for_user with `notify_error`."}},
    "strategy": {"question": "How do I build a team, level it and win boss fights without losing anyone?",
                 "tools": {"boss_info": "a boss's sheet, vs_party", "species_info": "final forms, learnsets", "team": "stats, moves, exp, held items",
                           "bag": "healing and PP restores", "battle_preview": "damage, field, switch-ins", "pc": "deposit capped Pokemon",
                           "party_order": "the best lead for the next opponent"},
                 "practices": {
                  "team": [
                   "Judge every candidate, boxed ones too, by its final evolution at the next cap (base stats, typing, learnset), not its current level: levels can be trained. Plan each evolution early (stone, trade item, level, a move it must know).",
                   "Before any boss, rival, Elite Four member or Champion, read every team `boss_info` lists and plan against all that could apply: a leader's team, and the level cap with it, can change with the order you beat the leaders in.",
                   "Build against every sheet of the next boss while areas to catch answers are still open: two answers to each big threat, a status-immune tank, physical and special attackers both (stat-up stackers and Counter/Mirror Coat punish one kind).",
                   "Moves come from level-up, TMs, HMs and the move relearner: pick STAB, coverage for the sheet, and PP for the whole fight. A wild catch may know only its last four level-up moves: read them before planning.",
                   "Held items count: check what each member holds before a boss, and what is free or for sale.",
                   "HM users: keep a Pokemon that can use each HM you need in reach and under the cap; an HM move may need the Move Deleter to remove."],
                  "levels and exp": [
                   "Train to the cap LAST: clear the other trainers first (their exp counts), keep a buffer under the cap going into a gym, then top up right before the leader.",
                   "When the Exp. Share feeds the whole party (`exp_share` tells), every party member gains exp from a KO, the one at the cap included: deposit capped Pokemon before training; moving them off the lead is not enough. The exception: a game that itself stops exp at its cap (a capped Pokemon then gains none and can stay). In doubles the first two slots go out: put uncapped Pokemon there.",
                   "`exp_over_cap` is an upper bound: check the real exp to the next level in `team`.",
                   "Trainer fights give more exp than wild ones (a bonus and higher levels). A one-shot lead with the Exp. Share on levels the bench; low-level trainees sit in the back, never lead.",
                   "While training, heal at a Pokemon Center (it also restores PP), not with healing items: save those for boss fights (before one, and in it where the rules allow items). Don't grind with a statused lead or one a likely wild foe can KO from its HP."],
                  "encounters": [
                   "Before an area's one encounter: lead healthy, 8-15 balls, a plan to weaken without a KO (sleep moves can miss and sleep can last one turn). Roar/Whirlwind or a flee ends the chance; running from a wild battle does not keep an unused area."],
                  "boss fights": [
                   "`boss_info(name, vs_party=True)` before the fight, then read the first preview's `field` block (terrain or weather can stop a plan).",
                   "Plan for the crit every turn: if a foe move's crit max reaches a Pokemon's HP, switch or heal first (a move, or an item where the rules allow it). Crits ignore screens, the attacker's stat drops and the defender's boosts. Trust the preview's KO % over your own sums.",
                   "A gamble with a life on it is not worth a few percent when a safer line exists (a 4% crit killed a Pokemon in the League).",
                   "The AI picks the move that KOs: never leave a low-HP Pokemon in front of it. Items used in battle (a foe trainer's too) act first in the turn.",
                   "Kill setup sweepers (Dragon Dance, Calm Mind, Bulk Up) before they boost twice; bring Haze/Roar, priority or a sure super-effective hit. Double-switch to drain a nuke's PP.",
                   "Before a switch, check the switch-in against every foe move and read the whole warning; in doubles a switch gives both foes a free hit.",
                   "Never take a statused key attacker into a boss: carry cures and use them before the fight. Asleep or confused, even at 75% HP, a crit plus a self-hit can kill.",
                   "Mechanics that cost lives (where the game has them): Bide (don't hit it unless your HP is well over twice what it stored), Counter/Mirror Coat (alternate physical and special), Truant (heal or set up on its active turn), Pursuit (switching out is not free), Fake Out (turn-1 flinch), Sucker Punch fails into status moves, Lightning Rod pulls Electric moves, Wide Guard blocks spread moves, Surf hits your partner.",
                   "Stock enough healing for the boss: 8+ good potions for a four-Pokemon leader where the rules allow items in battle; where they do not, enough to start at full HP and PP with no status, and healing moves and held items for the fight."],
                  "gauntlets (Elite Four and Champion)": [
                   "Usually no PC, shop or Center inside: build the six and the bag against every sheet of all members before the first door, with PP restores.",
                   "Between fights heal everyone to full and cure status, put the best lead for the next opponent first (`party_order`), and save."],
                  "habits": [
                   "Name Pokemon by nickname; every slot and move index counts from 0: read the move list before typing a number.",
                   "Before an item errand, `walk_to` the tile: \"unreachable\" means a gate (Cut, water, a ledge); skip it.",
                   "Narrate as you go, not at the end."]}},
    "dev": {"question": "How do I set up a test scenario (onboarding a ROM, a live check)?",
            "tools": {t: d for t, d in GROUPS["dev"].items()},
            "results": "The `nuz dev` cheats, for test runs only: each works only in an active run of story "
                       "pipeline-tests and is refused anywhere else (result refused, reason; nothing read or written). "
                       "Never inside a battle. done: the cheat's read-back values and `event` (a `cheat` event in the "
                       "run's log). failed: a bridge or profile error; a write that may have landed is still logged."},
}


def all_tools() -> set[str]:
    return {t for g in GROUPS.values() for t in g}


def _active_rules() -> tuple[dict | None, str]:
    """(the active run's rules.yaml, label); (None, "default rules; ...") without a run or when it cannot be read."""
    import yaml

    from pipeline.run.context import active_run

    run = active_run()
    if run is None:
        return None, "default rules; no active run"
    try:
        return yaml.safe_load((run.dir / "rules.yaml").read_text()) or {}, f"run {run.rom_id}/{run.run_id}"
    except Exception:  # noqa: BLE001 - unreadable rules: the briefing falls back to the defaults and says so
        return None, f"default rules; the rules.yaml of run {run.rom_id}/{run.run_id} could not be read"


def rules_briefing(data: dict | None = None, label: str | None = None) -> list[str]:
    """How this Nuzlocke run works and how to play it, worded from the rules (rules.yaml over the template's defaults).
    No `data`: the active run's rules, or the defaults when there is none."""
    import yaml

    from pipeline.nuzlocke.rules import TEMPLATE, Rules, _merge

    if data is None and label is None:
        data, label = _active_rules()
    d = _merge(yaml.safe_load(TEMPLATE.read_text()) or {}, data or {})
    r = Rules.from_dict(d)
    gy = r.graveyard_box
    # rules.yaml numbers the box from 1 (the owner's config); the player counts from 0
    gy = "the last PC box" if gy == "last" else f"box {gy - 1}" if isinstance(gy, int) else f"the box {gy!r}"
    out = [f"How this Nuzlocke run works and how to play it ({label or 'this run'}; help(\"rules\") is always current):",
           f"- A Pokemon that faints is dead: never revived, healed or used again. `bury` it at once (it goes to {gy}) "
           "unless the game itself boxed it.",
           "- " + ("Losing a battle or a white-out (every Pokemon fainted) ends the run."
                   if r.whiteout == "run_ends" else
                   f"A white-out does not end the run ({r.whiteout}), but every fainted Pokemon stays dead.")]
    if r.first_per_area:
        out.append("- " + ("Encounters count only once you have received Poke Balls: wild battles before that are free "
                           "(results say not_counted)." if r.count_from == "first_balls" else
                           "Encounters count from the very first wild battle, Poke Balls or not."))
        out.append("- Then the first wild battle in an area is that area's one chance, whether you looked for it or walked "
                   "into it: if it faints, flees or you run, the area is spent"
                   + (" (land, water and each rod are separate chances)." if r.separate_fishing_surf
                      else " (one chance per area, whatever the method: grass, cave, surf or rod)."))
        out.append("- So before entering an unused area's grass, cave or water: be healed and carry Poke Balls. In that "
                   "battle weaken it without a KO (`battle_preview` shows damage ranges: never use a move whose range can "
                   "KO it), then `catch`.")
        out.append("- `find_encounter`, `fish`, and `walk_to` / `step` / `travel_to` / `heal_at_center` / `buy` / `sell` / PC "
                   "tools when their way crosses an "
                   "unused area's land encounter tiles or surfed water (even with avoid_grass=False), stop once with encounter_at_risk (no balls, a dead lead or one below half HP, or one "
                   "Pokemon alive while another waits in the PC): fix it, or call again with confirm=True.")
        if r.dupes_clause:
            out.append("- Dupes clause: a Pokemon whose family you already caught does not use the area; keep looking "
                       "(`area_info` lists dupes).")
        out.append("- " + ("Static and gift Pokemon use the area's encounter too." if r.static_and_gift_count
                           else "Static and gift Pokemon are free: they do not use the area."))
    else:
        out.append("- No one-per-area limit: any wild Pokemon may be caught.")
    if r.exempt_maps:
        out.append(f"- Exempt maps ({', '.join(f'{k}: {v}' for k, v in r.exempt_maps.items())}): a catch there uses "
                   "no area and is no dupe, but it is boxed for good and never used.")
    if r.shiny_clause:
        out.append("- Shiny clause: any shiny, a gift too, is yours to use and uses no area.")
    if r.nicknames_required or r.nicknames_unique:
        theme = (d.get("nicknames") or {}).get("theme")
        out.append("- " + " ".join(filter(None, [
            "Every catch and gift gets a nickname: answer yes (`answer_prompt`, or `choose` out of battle), then `nickname` (never asked: a Name Rater)."
            if r.nicknames_required else None,
            "No two Pokemon in the run share a name (the fallen included)." if r.nicknames_unique else None,
            f"Naming theme: {str(theme).strip()}" if theme else "No naming theme: pick a name that suits the Pokemon."])))
    cap = d.get("level_cap") or {}
    if r.level_cap_enabled:
        src = cap.get("source")
        lift = ", checked once before the first Elite Four battle, then lifted for the rest of the league"
        league = ("the Champion's highest for the whole league, from the last badge" + lift if r.league_cap == "champion"
                  else "the Elite Four's and the Champion's")
        src = (f"the next gym leader's highest level, then {league}" if src == "next_gym_leader_highest"
               else str(src) + ("; league cap: the Champion's highest" + lift if r.league_cap == "champion" else ""))
        out.append(f"- Level cap: {src} (`next_boss` shows it)."
                   + (" A Pokemon over the cap is benched (`bench`; `unbench` when the cap rises)." if r.over_cap == "bench"
                      else f" Over the cap: {r.over_cap}.")
                   + " A catch gives exp as a KO does (`battle_preview`: `catch_level_cap` names who it could take over,"
                   " `exp_over_cap` who one KO could, in any battle)."
                   + (" `grind`, Rare Candy and Exp. Candies stop at the cap." if r.grinding == "up_to_cap" else ""))
    else:
        out.append("- No level cap.")
    if r.banned_items:
        out.append(f"- Banned items (never use, give or buy): {', '.join(map(str, d.get('banned_items')))}.")
    if r.repel_manipulation == "forbidden":
        out.append("- Repels are forbidden.")
    battle = d.get("battle") or {}
    if battle.get("style") == "set":
        out.append("- Battle style Set: no free switch when a foe faints.")
    if battle.get("items_allowed") is False:
        out.append("- No items in battle: yours to keep even if a tool or `press_buttons` would allow one. Still fine: "
                   "`catch` in a wild battle, held items given beforehand, bag items before and after a fight."
                   + (" Foe trainers may use theirs." if r.trainer_items else ""))
        out.append("- Mid-fight only moves, abilities and held items heal, so before each trainer or boss: full HP and PP, "
                   "no status, held items and lead set on purpose. Collect items to prepare with (item balls, gifts, "
                   "berries, shops, held items).")
    else:
        out.append("- Items are allowed in battle: `battle_turn({\"item\": name, \"target\": nickname})` (it spends the turn).")
    if not r.trainer_items:
        out.append("- Foe trainers use no bag items (held items still work).")
    if d.get("cheats_and_codes") == "forbidden":
        out.append("- No cheats or codes.")
    out.append("- An Egg in the party: hatch it at once by walking back and forth in a town or a used area (`team` "
               "shows about how many steps are left). Until then it takes a party slot and never fights or leads. When it "
               "hatches the walk stops with egg_hatching: `advance_dialog` (to the nickname question), then "
               "`answer_prompt(\"yes\")` and `nickname`.")
    out.append("- The tools refuse what breaks a rule (rule_blocked, not_counted, encounter_at_risk, cap_unknown): a refusal "
               "is the rule working, not a bug; never work around it with `press_buttons`. The rest is your judgement: "
               "when to take an encounter, how to weaken, when to heal.")
    return out


def instructions() -> str:
    """Built once at server start and fixed for the session, so it names no run: the session may switch runs since."""
    lines = ["Nuzlocke playing guide. FIRST call help(\"rules\"): the rules of the active run and how to play them.\n"]
    lines += rules_briefing(_active_rules()[0], "the rules as of server start, maybe not the current run's")
    lines.append("\nTools by group (each docstring starts with its group in brackets):")
    for g, tools in GROUPS.items():
        if g == "dev":      # test-run cheats for the onboarding agent: kept out of every player's context (help("dev"))
            continue
        lines.append(f"\n[{g}]")
        lines += [f"- {t}: {d}" for t, d in tools.items()]
    lines.append("\nHabits:")
    lines += [f"- {h}" for h in HABITS]
    lines.append(f"\nCall help(topic) ({', '.join(TOPICS)}) to see which tool answers what; the topics also hold each tool's details.")
    return "\n".join(lines)


def help_info(topic: str | None = None, rom_notes: dict | None = None) -> dict:
    """`rom_notes`: the active ROM's hack_features.yaml `guide_notes` ({topic: [line, ...]}); the topic's lines
    come back as `rom_notes` (seen on that ROM, not tool facts)."""
    if topic is None:
        return {"groups": GROUPS, "habits": HABITS, "topics": sorted(TOPICS)}
    t = TOPICS.get(topic)
    home = next((n for n, x in TOPICS.items() if topic in x.get("details", {})), None)   # a tool's details' topic
    if t is None and topic in all_tools():      # a tool name: its details and the topic that holds them
        return {"tool": topic, "topic": home, "details": TOPICS[home]["details"][topic] if home else None}
    if t is None:
        return {"error": f"unknown topic {topic!r}", "topics": sorted(TOPICS)}
    notes = (rom_notes or {}).get(topic)
    # a name that is a topic and a tool whose details sit in another topic (ask_user): those details too
    tool = {"tool_details": TOPICS[home]["details"][topic], "tool_details_topic": home} if home not in (None, topic) else {}
    return {"topic": topic, **t, **({"briefing": rules_briefing()} if topic == "rules" else {}),
            **({"rom_notes": notes} if notes else {}), **tool}
