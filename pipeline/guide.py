"""Playing guide: one source for the MCP server `instructions` string and the help() tool."""

from __future__ import annotations

# tools the guide lists before they are registered (none left: bag/team/pc landed with the M5c-1 lookups).
PLANNED: set[str] = set()

GROUPS: dict[str, dict[str, str]] = {
    "look": {
        "get_state": "mode, map, position, party; detail=True adds exits and grass",
        "bag": "what you carry: items by pocket, balls, TMs and key items",
        "team": "your party in full: stats, moves, level, EXP, held item",
        "pc": "boxed Pokemon, box names and which box is the graveyard",
        "battle_preview": "damage numbers and turn order for the current battle",
        "area_info": "an area's encounters by method, odds of new families, dupes, gifts",
        "species_info": "a species' types, stats, moves, evolutions and where to find it",
        "boss_info": "a boss trainer's team, level cap and location",
        "next_boss": "the next boss for your badge count",
        "find_item": "where to get an item",
        "item_info": "what an item does, its price and pocket",
        "look": "see the game screen now (an image); not recorded",
        "screenshot": "save a screenshot into the run log for the comic writer, with an optional note (also shows it)",
        "help": "this guide, or which tool answers what for a topic",
    },
    "act": {
        "walk_to": "walk to a map tile, re-planning around obstacles",
        "travel_to": "go to a place or map tile across maps: warps, routes, Surf/Cut gates; resumes after a battle",
        "find_encounter": "pace on grass, cave or surfed water, or keep casting a rod, until a wild battle starts",
        "fish": "cast a rod once at the water next to you (not live-verified yet)",
        "heal_at_center": "go to the nearest Pokemon Center and heal the whole team",
        "party_order": "swap two party slots (set your lead before a boss)",
        "give_item": "give a bag item to a party Pokemon to hold",
        "take_item": "take a Pokemon's held item back into the bag",
        "use_item": "use a bag item on a party Pokemon: medicine, Rare Candy, stones, PP items, TMs",
        "use_repel": "use a Repel from the bag (unless the rules forbid it)",
        "pc_deposit": "put a party Pokemon in a PC box (at a Pokemon Center PC)",
        "pc_withdraw": "take a boxed Pokemon into the party (never a dead one)",
        "pc_move": "move a boxed Pokemon to another box",
        "bury": "put a dead party Pokemon in the graveyard box",
        "bench": "box a Pokemon that is over the level cap",
        "unbench": "take a benched Pokemon back once it is under the cap",
        "grind": "fight wild battles on a used area for experience, up to a target level under the cap",
        "buy": "buy an item at a Pokemon Mart (travels to the nearest one)",
        "sell": "sell a bag item to a Mart clerk",
        "nickname": "type a name on the game's keyboard (after answering yes to \"give a nickname?\")",
        "interact": "face a direction and press A on what is there",
        "advance_dialog": "press through open dialogue",
        "choose": "pick an option in an open prompt menu",
        "battle_turn": "make one battle decision: move, switch, run, advance",
        "catch": "throw a ball at the wild Pokemon",
        "learn_move": "answer the learn-a-move prompt",
        "answer_prompt": "answer a battle yes/no prompt (use next, nickname, shift)",
        "press_buttons": "raw key escape hatch, only when no goal tool fits",
    },
    "speak": {
        "narrate": "say something in your own voice for the run log and the comic writer",
        "ask_user": "you are stuck: log a question for the user (with a screenshot) and notify them",
        "user_answer": "record the user's answer to an ask_user question, in the log and the ROM's wiki",
    },
}

HABITS: list[str] = [
    "Call `look` to see the screen before any `press_buttons`; use `screenshot` only for a moment worth keeping for the comic.",
    "Check `team` and `bag` before decisions (what you can field, heal and throw).",
    "Call `area_info` before taking an encounter: the method, the odds of a new family, dupes.",
    "Call `boss_info` or `next_boss` before a boss or a gym.",
    "Call `item_info` for any item you do not know.",
    "Call `species_info` before catching or evolving decisions.",
    "Call `battle_preview` before each battle turn and pick moves by its numbers.",
    "Use `travel_to` for any trip longer than one map; use `walk_to` inside a map.",
    "Pass `reason` on act tools (`travel_to`, `walk_to`, `find_encounter`, `heal_at_center`, `fish`, `party_order`, `give_item`, `take_item`, `use_item`, `use_repel`, `pc_deposit`, `pc_withdraw`, `pc_move`, `bury`, `bench`, `unbench`, `nickname`, `buy`, `sell`, `grind`, `interact`, `choose`, `battle_turn`, `catch`, `learn_move`) for real decisions.",
    "Call `heal_at_center` when the team is hurt, before a gym or a long route; never walk on with a fainting-low team.",
    "Heal with `use_item` (a Potion on a hurt Pokemon) instead of walking to a Center when it is cheaper; a fainted Pokemon is dead: never revive it.",
    "Set your lead with `party_order` before a boss or a risky route; check `team` after.",
    "Use `find_encounter` to look for the area's first encounter; pass purpose=\"grind\" only to train on a used area.",
    "Heal and carry Poké Balls before taking an area's first encounter (`heal_at_center`, `buy`): running, a KO or a flee spends it, and a walk-in wild battle on an unused area is that area's encounter too.",
    "`bury` a Pokemon the moment it dies (it goes in the graveyard box and never comes back); `bench` one that is over the level cap and `unbench` it when the cap rises.",
    "Every catch and gift gets a unique nickname: answer yes to the game's nickname prompt (`answer_prompt`), then call `nickname`; follow the run's naming theme (`help(\"nicknames\")`).",
    "Shop with `buy` and `sell` at a Mart: the clerk's real list is the truth (it grows with badges); `item_info` has prices and `find_item` says where an item is sold.",
    "Use `grind` to train up to the level cap on a used area (it stops for low HP, trainers and the cap); heal when it says low_hp.",
    "Use `narrate` at story moments: plans, reactions, deaths, wins.",
    "When stuck (a puzzle, a rules doubt, a result with a watchdog block), call `ask_user`, stop pressing buttons, ask the user in chat, then `user_answer` with the reply.",
    "Never use `press_buttons` when a goal tool exists.",
    "The start of a new game (title screen and main menu, intro speech, wall clock, starter bag) has no goal tool: there, and only there, use `press_buttons` one press at a time with `look` before and after (help(\"new_game\")).",
    "A result reason rule_check_failed or cap_unknown means the rules could not be checked (an unreadable read): nothing was pressed; check `get_state` or `team`, then retry or `ask_user`; never work around it with `press_buttons`.",
    "A result reason double_battle_unsupported means a double battle: nothing was pressed; never use `press_buttons` in it; call `ask_user` (the operator plays or skips that battle).",
]

TOPICS: dict[str, dict] = {
    "items": {"question": "What is this item, where do I get it, what do I carry?",
              "tools": {"item_info": "what an item does", "find_item": "where to get it", "bag": "what you carry"}},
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
                             "catch": "throw the ball"}},
    "bosses": {"question": "What am I about to fight?",
               "tools": {"next_boss": "the next boss and level cap", "boss_info": "any boss by name"}},
    "rules": {"question": "What do the Nuzlocke rules allow?",
              "tools": {"area_info": "whether the area's encounter is used and what counts as a dupe",
                        "catch": "refuses throws the rules block (see its `rules` block)",
                        "get_state": "run state",
                        "team": "each Pokemon's standing: dead, over the level cap, how and where it was obtained",
                        "pc": "which box is the graveyard for fallen Pokemon"}},
    "new_game": {"question": "The game just started: how do I get through the scenes no tool knows?",
                 "tools": {"look": "see the screen before and after every press (get_state says mode unknown here)",
                           "press_buttons": "one press at a time, only in these scenes",
                           "nickname": "the naming keyboard for your own name",
                           "ask_user": "a screen you do not recognise"},
                 "scenes": ["title screen and main menu (CONTINUE / NEW GAME / OPTION)",
                            "intro speech (the professor, the player model, the name)",
                            "wall clock in the bedroom (its yes/no starts on NO)",
                            "starter bag on Route 101 (a full-screen chooser; `choose` does not see it)"],
                 "observed_on_seaglass": [  # one run (tides-01), not verified drivers
                     "title: Start, Start, A shows the menu; Down, A picks NEW GAME",
                     "intro: A through the speech; A on \"Model 1\"; then the naming keyboard (`nickname` worked)",
                     "wall clock: A presses; at \"Is this the correct time?\" press Up (to YES), then A",
                     "starter bag: Right, A, then A on YES at \"Do you choose this POKeMON?\""]},
}


def all_tools() -> set[str]:
    return {t for g in GROUPS.values() for t in g}


def instructions() -> str:
    lines = ["Nuzlocke playing guide. Tools by group (each docstring starts with its group in brackets):"]
    for g, tools in GROUPS.items():
        lines.append(f"\n[{g}]")
        lines += [f"- {t}: {d}" for t, d in tools.items()]
    lines.append("\nHabits:")
    lines += [f"- {h}" for h in HABITS]
    lines.append("\nCall help(topic) (items, team, pc, nicknames, encounters, bosses, rules, ask_user, new_game) to see which tool answers what.")
    return "\n".join(lines)


def help_info(topic: str | None = None) -> dict:
    if topic is None:
        return {"groups": GROUPS, "habits": HABITS, "topics": sorted(TOPICS)}
    t = TOPICS.get(topic)
    if t is None:
        return {"error": f"unknown topic {topic!r}", "topics": sorted(TOPICS)}
    return {"topic": topic, **t}
