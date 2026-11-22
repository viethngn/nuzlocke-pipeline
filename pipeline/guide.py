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
        "heal_at_center": "go to the nearest Pokemon Center and heal the whole team (then saves the game)",
        "save_game": "save the game in-game (start menu SAVE) into this run's own save file",
        "party_order": "swap two party slots (set your lead before a boss)",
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
        "grind": "train up to a target level under the cap: candies first, then wild battles on a used area",
        "buy": "buy an item at a Pokemon Mart (travels to the nearest one)",
        "sell": "sell a bag item to a Mart clerk",
        "nickname": "type a name on the game's keyboard (after answering yes to \"give a nickname?\")",
        "interact": "face a direction and press A on what is there",
        "advance_dialog": "press through open dialogue",
        "choose": "pick an option in an open prompt menu",
        "battle_turn": "make one battle decision: move, switch, item, run, advance",
        "catch": "throw a ball at the wild Pokemon",
        "learn_move": "answer the learn-a-move prompt",
        "answer_prompt": "answer a battle yes/no prompt (use next, nickname, shift)",
        "choose_party": "pick the 1 to 3 Pokemon that fight beside a partner, in order (not live-checked yet: test runs only)",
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
    "Before a switch, read switch_ins in `battle_preview`: the foe's moves against each bench Pokemon; its hp is after entry hazards (entry says what they cost); never send in one with a warning (it faints on entry, one hit can KO it, or a foe move's damage against it is unknown).",
    "Use `travel_to` for any trip longer than one map; use `walk_to` inside a map.",
    "Running is your choice (`running`, `set_running`): as far as known it does not change wild encounters or trainer sight, and the walk tools stay exact either way (one tile per press, every stop on its tile).",
    "`walk_to` and `travel_to` go around unbeaten trainers' sight lines; on a trainer_ahead stop, check `team` and heal or pick another way before calling again with fight_trainers=True. A `double: true` stop is a double-battle trainer: check both lead Pokémon, and play it with battle_turn({\"orders\": [...]}). A `two_trainers: true` stop is a tile two trainers see at once, which the walking tools do not cross yet: find another way or `ask_user`.",
    "Pass `reason` on act tools (`travel_to`, `walk_to`, `find_encounter`, `heal_at_center`, `fish`, `party_order`, `give_item`, `take_item`, `use_item`, `use_repel`, `set_exp_share`, `set_running`, `save_game`, `pc_deposit`, `pc_withdraw`, `pc_move`, `bury`, `bench`, `unbench`, `nickname`, `buy`, `sell`, `grind`, `interact`, `choose`, `battle_turn`, `catch`, `learn_move`, `choose_party`) for real decisions.",
    "Call `heal_at_center` when the team is hurt, before a gym or a long route; never walk on with a fainting-low team. Its hint lists every status with what the ability does with it (Poison Heal, Guts...) and the cure: whether to cure is your call.",
    "The game is saved at every `heal_at_center` heal; call `save_game` at other moments (before a boss, before stopping). A save is a safety copy if the emulator's states are lost, not an undo: no tool loads it.",
    "Heal with `use_item` (a Potion on a hurt Pokemon) instead of walking to a Center when it is cheaper.",
    "Hurt and carrying Potions: heal with `use_item` where you stand; do not walk past trainers hurt.",
    "In battle, heal with `battle_turn({\"item\": \"Potion\", \"target\": nickname})` (`use_item` is field only); it spends the turn.",
    "Name the Pokémon by nickname in every slot argument (target, switch, slot, slots, box_slot) of `battle_turn`, `use_item`, `party_order`, `pc_deposit` and the rest: every index counts from 0 (party slots, box slots, box numbers, move slots, menu options), as `team`, `pc` and get_state show them; a result's resolved names who a slot went to.",
    "Set your lead with `party_order` before a boss or a risky route; check `team` after.",
    "Use `find_encounter` to look for the area's first encounter; pass purpose=\"grind\" only to train on a used area.",
    "Shop with `buy` and `sell` at a Mart: the clerk's real list is the truth (it grows with badges); `item_info` has prices and `find_item` says where an item is sold.",
    "`grind` stops for low HP, status, no PP, trainers and the cap; heal when it says low_hp or no_pp; on status read what the ability does with it (Poison Heal, Guts...), then cure it or call again with allow_status=True.",
    "`grind` trains in a fixed order: Exp. Candies, then Rare Candies (no risk, anywhere, never past the cap); then Exp. Share on with the strongest member under the cap in front; then Exp. Share off with the weak one in front, only while one foe hit cannot KO it (else it switches on turn one).",
    "Before you `grind`, put a Pokemon that is at the level cap in the PC (`pc_deposit`; `pc_withdraw` it before the gym): with the Exp. Share on it would soak exp and end grind early (grind stops with capped_in_party otherwise; keep_capped=True keeps it).",
    "`grind` puts the party order and the Exp. Share back when it stops in the overworld; when it cannot (a stop in a battle), its restored block gives found, now and the exact calls to make (fix): make them yourself, grind never does them later. Its members block says which method each one used, why one was skipped, and the exp per battle and battles to the target at that pace (to judge fighting by hand).",
    "Use `narrate` at story moments: plans, reactions, deaths, wins.",
    "A result with a watchdog block means many calls changed nothing (no battle won, exp, catch, item, heal, save, flag or new map): its recent list says which; change approach. When really stuck (a puzzle, a rules doubt, a wall no tool gets past), call `ask_user`, stop pressing buttons, ask the user in chat, then `user_answer` with the reply.",
    "Never use `press_buttons` when a goal tool exists.",
    "Battle tools return to the Fight/Bag menu themselves from an open move menu or battle bag: never `press_buttons` for that.",
    "The start of a new game (title screen and main menu, intro speech, wall clock, starter bag) has no goal tool: there, and only there, use `press_buttons` one press at a time with `look` before and after (help(\"new_game\")).",
    "A result reason rule_check_failed or cap_unknown means the rules could not be checked (an unreadable read): nothing was pressed; check `get_state` or `team`, then retry or `ask_user`; never work around it with `press_buttons`. heal_at_center, find_encounter, fish and grind go ahead on an unreadable read instead, and their `rules.warnings` says checks_not_run with the checks that did not run (e.g. a dead Pokémon the nurse would revive): `get_state` and act on it (bury the dead).",
    "A result reason double_battle_unsupported means a wild double battle or a battle beside a partner: nothing was pressed; never use `press_buttons` in it; call `ask_user` (the operator plays or skips that battle).",
    "Before a battle beside a partner the game opens a party screen with CONFIRM: pick who fights with `choose_party` (1 to 3 nicknames or party slots counted from 0, the first leads; fewer when fewer can fight), never `press_buttons`; until it is live-checked it refuses on a real run (not_live_checked): call `ask_user`.",
    "In a double battle call `battle_preview` first; one `battle_turn` carries an order for each of your Pokémon that can act; a refused order presses nothing. Give a move's target only when its preview row says needs_target; after a failure read held (what the game still holds) before the next call (help(\"doubles\")).",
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
                     "starter bag: Right, A, then A on YES at \"Do you choose this POKeMON?\"",
                     "the starter's nickname is not asked at the bag: Birch asks later in his lab (yes, then `nickname`)"]},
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
                    "Still refused: a wild double battle and a battle beside a partner (double_battle_unsupported, "
                    "nothing pressed: `ask_user`); a tile two trainers see at once is never crossed (`walk_to` / "
                    "`travel_to` stop with two_trainers: find another way or `ask_user`)."]},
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
           f"- A Pokemon that faints is dead: never revived, healed or used again. `bury` it at once (it goes to {gy}).",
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
        out.append("- `find_encounter`, `fish`, and `walk_to` / `travel_to` / `heal_at_center` when their way crosses an "
                   "unused area's grass, cave floor or surfed water (even with avoid_grass=False), stop once with encounter_at_risk (no balls, a hurt or dead lead or one "
                   "Pokemon alive while another waits in the PC): fix it, or call again with confirm=True. `grind` battles only on used areas (its candies work anywhere).")
        if r.dupes_clause:
            out.append("- Dupes clause: a Pokemon whose family you already caught does not use the area; keep looking "
                       "(`area_info` lists dupes).")
        out.append("- " + ("Static and gift Pokemon use the area's encounter too." if r.static_and_gift_count
                           else "Static and gift Pokemon are free: they do not use the area."))
    else:
        out.append("- No one-per-area limit: any wild Pokemon may be caught.")
    if r.shiny_clause:
        out.append("- Shiny clause: a shiny can always be caught and does not use the area.")
    if r.nicknames_required or r.nicknames_unique:
        theme = (d.get("nicknames") or {}).get("theme")
        out.append("- " + " ".join(filter(None, [
            "Every catch and gift gets a nickname: answer yes at the prompt (`answer_prompt`), then `nickname`."
            if r.nicknames_required else None,
            "No two Pokemon in the run share a name (the fallen included)." if r.nicknames_unique else None,
            f"Naming theme: {str(theme).strip()}" if theme else "No naming theme: pick a name that suits the Pokemon."])))
    cap = d.get("level_cap") or {}
    if r.level_cap_enabled:
        src = cap.get("source")
        src = ("the next gym leader's highest level, then the Elite Four's and the Champion's"
               if src == "next_gym_leader_highest" else str(src))
        out.append(f"- Level cap: {src} (`next_boss` shows it)."
                   + (" A Pokemon over the cap is benched (`bench`; `unbench` when the cap rises)." if r.over_cap == "bench"
                      else f" Over the cap: {r.over_cap}.")
                   + " A catch gives exp as a KO does (`battle_preview`'s `catch_level_cap` names who it could take over;"
                   " its `exp_over_cap` names who one KO could take over in any battle, trainers' and doubles' included)."
                   + (" `grind`, Rare Candy and Exp. Candies stop at the cap." if r.grinding == "up_to_cap" else ""))
    else:
        out.append("- No level cap.")
    if r.banned_items:
        out.append(f"- Banned items (never use, give or buy): {', '.join(map(str, d.get('banned_items')))}.")
    if r.repel_manipulation == "forbidden":
        out.append("- Repels are forbidden.")
    battle = d.get("battle") or {}
    if battle.get("style") == "set":
        out.append("- Battle style Set: no free switch when a foe faints (the game option).")
    if battle.get("items_allowed") is False:
        out.append("- No items in battle.")
    else:
        out.append("- Items are allowed in battle: `battle_turn({\"item\": name, \"target\": nickname})` (it spends the turn).")
    if d.get("cheats_and_codes") == "forbidden":
        out.append("- No cheats or codes.")
    out.append("- An Egg in the party: hatch it as soon as possible by walking back and forth where no encounter is at "
               "stake (a town or a used area; `team` shows about how many steps are left). Until it hatches it takes a "
               "party slot and never fights (it is never the lead). When it hatches (\"Oh?\") the walk stops with "
               "egg_hatching: call `advance_dialog` (it waits through the hatch scene to the nickname question), then "
               "`answer_prompt(\"yes\")` and `nickname`, like any gift.")
    out.append("- The tools refuse what breaks a rule (rule_blocked, not_counted, encounter_at_risk, cap_unknown): a refusal "
               "is the rule working, not a bug; never work around it with `press_buttons`. The rest is your judgement: "
               "when to take an encounter, how to weaken, when to heal; `ask_user` on a rules doubt.")
    return out


def instructions() -> str:
    """Built once at server start and fixed for the session, so it names no run: the session may switch runs since."""
    lines = ["Nuzlocke playing guide. FIRST call help(\"rules\"): the rules of the active run and how to play them.\n"]
    lines += rules_briefing(_active_rules()[0], "the rules as of server start, maybe not the current run's")
    lines.append("\nTools by group (each docstring starts with its group in brackets):")
    for g, tools in GROUPS.items():
        lines.append(f"\n[{g}]")
        lines += [f"- {t}: {d}" for t, d in tools.items()]
    lines.append("\nHabits:")
    lines += [f"- {h}" for h in HABITS]
    lines.append("\nCall help(topic) (items, team, pc, nicknames, encounters, bosses, rules, ask_user, new_game, doubles) to see which tool answers what.")
    return "\n".join(lines)


def help_info(topic: str | None = None) -> dict:
    if topic is None:
        return {"groups": GROUPS, "habits": HABITS, "topics": sorted(TOPICS)}
    t = TOPICS.get(topic)
    if t is None:
        return {"error": f"unknown topic {topic!r}", "topics": sorted(TOPICS)}
    return {"topic": topic, **t, **({"briefing": rules_briefing()} if topic == "rules" else {})}
