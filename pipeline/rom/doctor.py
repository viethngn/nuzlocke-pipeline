"""`nuz doctor <rom-id>`: what each MCP tool needs from the ROM profile, what is missing or unverified, and which
`nuz discover --only <step>` fills it in (and at what game moment). A report; nothing here changes the profile.

Requirement keys: ``symbol:NAME``, ``layout:NAME``, ``mode:NAME`` (mode_signatures), ``battle_sig:NAME``,
``table:NAME`` (rom_tables), ``mechanics:NAME``, ``extracted:FILE`` (roms/<id>/extracted/FILE.json).
``mechanics:engine`` holds only when pipeline/ has data files for the profile's engine and its play constants
are ported (engine.play_mismatch, PLAY_ENGINES).
"""

from __future__ import annotations

import json

from pipeline import paths
from pipeline.battle.catch import BAG_SYMBOLS
from pipeline.battle.switch import NEEDS_SYMBOLS as SWITCH_SYMBOLS
from pipeline.rom.engine import play_mismatch
from pipeline.rom.fishing_task import printer_list
from pipeline.rom.profile import load_profile

CORE = ["symbol:gSaveBlock1Ptr", "symbol:sb1.pos", "symbol:sb1.location", "symbol:gPlayerParty",
        "symbol:gPlayerPartyCount", "symbol:gMain", "mode:overworld", "mode:battle"]
CORE_OPT = ["symbol:gSaveBlock2Ptr", "symbol:sb2.playerName", "symbol:gEnemyParty", "symbol:gObjectEvents",
            "symbol:sb1.flags", "symbol:sb1.money", "symbol:sb2.encryptionKey"]
DIALOGUE = ["symbol:gStringVar4", "symbol:sMenu", "symbol:gWindows", "symbol:sLockFieldControls"]
MAP = ["symbol:gMapHeader", "symbol:gBackupMapLayout", "symbol:gObjectEvents"]
BATTLE = ["symbol:gBattleMons", "layout:BattlePokemon", "symbol:gActionSelectionCursor",
          "symbol:gMoveSelectionCursor", "symbol:gDisplayedStringBattle", "symbol:gBattlerControllerFuncs",
          "battle_sig:action_menu", "battle_sig:move_menu", "table:species", "table:moves", "table:abilities",
          "table:items", "table:type_chart"]

MENUS = ["mode:start_menu", "mode:party_menu", "mode:party_submenu", "symbol:gStartMenuCursor",
         "symbol:gPartyMenuCursor", "symbol:gPartySubmenuCursor", "symbol:sStartMenuActions",
         "symbol:sPartyMenuInternal", "layout:PartyMenuInternal", "layout:FieldMenus"]   # (the field menus)

# Fields of a heap block (the game's Alloc'd structs): their address differs per map and per screen, so a fixed
# address is evidence only. symbol -> (static pointer symbol, layout naming the offset) that reads it, or None while
# no pointer is known (then the reader re-verifies what it reads and refuses as not_discovered).
HEAP_FIELDS: dict[str, tuple[str, str] | None] = {
    "sPartySubmenuActions": ("sPartyMenuInternal", "PartyMenuInternal"),
    "gMoveForgetCursor": None,          # learn_move calibrates the summary screen's cursor on the screen every time
    "sStorage.menuItems": None,         # sStorage (pokemon_storage_system.c) is Alloc'd
    "sChooseBoxMenu.curBox": None,      # sChooseBoxMenu points into sStorage
}

PC_NEED = ["mode:pc_storage", "symbol:sBoxCursorArea", "symbol:sBoxCursorPosition", "symbol:sStorage.menuItems",
           "symbol:sChooseBoxMenu.curBox", "layout:PCStorage"]
MART_NEED = ["mode:mart_list", "mode:bag", "symbol:sMartInfo.itemList", "layout:Mart", "symbol:gBagPosition",
             "symbol:gBagPosition.pocket", "layout:FieldMenus", "layout:Bag", "extracted:items", "extracted:places",
             "symbol:sb1.money", "symbol:sb2.encryptionKey", "layout:FieldMenus.field_bag_callback"] + [
    f"layout:Mart.{k}" for k in ("menu_table", "menu", "sell_bag_callback", "sell_divisor")]   # what MartDriver.check requires
NAMING_NEED = ["mode:naming_screen", "symbol:sNamingCursor", "layout:NamingScreen"]
# fish reads the bite text only from gTextPrinters (D-124: recorded by hand, no discover step yet), or, on an engine whose
# printers are a linked list, from what `nuz tables` finds in the ROM (LISTED_PRINTERS, rom/fishing_task.py)
LISTED_PRINTERS = ["symbol:sFirstTextPrinter", "layout:TextPrinter", "symbol:gTasks", "layout:Fishing"]
FISH_NEED = (CORE + MAP + DIALOGUE + MENUS + ["symbol:gStringVar4", "symbol:gBagPosition", "symbol:gBagPosition.pocket",
                                              "mode:field_bag", "layout:Bag", "extracted:items", "symbol:gSaveBlock2Ptr",
                                              "symbol:sb2.encryptionKey", "symbol:gTextPrinters"])
SURF_NEED = ["symbol:gPlayerAvatar", "layout:PlayerAvatar"]    # the surfing flag (water method; fish's ashore check)
RUN_OPT = ["symbol:gPlayerAvatar", "layout:AutoRun"]   # the landing wait, the auto-run byte (run_state)
NO_STEP = {"symbol:gTextPrinters", "mechanics:engine", "mode:fly_map",
           "symbol:sb1.vars"}          # no discover step fills these: the doctor names them only (sb1.vars: `nuz extract --only vars`)
PC_TOOLS_NEED =(CORE + MAP + DIALOGUE + PC_NEED + ["symbol:gPokemonStoragePtr", "layout:Storage", "extracted:species",
                                                    "extracted:world_graph", "extracted:places"])

# tool -> (required, optional). One place; tests/test_doctor.py checks every registered MCP tool has an entry.
TOOL_NEEDS: dict[str, tuple[list[str], list[str]]] = {
    "get_state": (CORE, CORE_OPT + DIALOGUE),
    "walk_to": (CORE + MAP, CORE_OPT + DIALOGUE),
    "step": (CORE + MAP, CORE_OPT + DIALOGUE),
    "travel_to": (CORE + MAP + DIALOGUE + ["extracted:world_graph"],
                  CORE_OPT + ["extracted:items", "extracted:areas", "extracted:maps", "extracted:script_events",
                              "symbol:sb1.flags", "mechanics:badge_flags", "layout:Bag", "extracted:places"]),
    "find_encounter": (CORE + MAP, CORE_OPT + DIALOGUE + SURF_NEED + FISH_NEED),     # optional: water, then the rods
    "heal_at_center": (CORE + MAP + DIALOGUE + ["extracted:world_graph", "extracted:places"],
                       CORE_OPT + ["extracted:items", "extracted:areas", "extracted:maps",
                                   "extracted:script_events", "symbol:sb1.flags", "mechanics:badge_flags",
                                   "layout:Bag"]),
    "party_order": (CORE + DIALOGUE + MENUS, CORE_OPT),
    # the Fly map has no discover step: its callback2 is checked when mode:fly_map is recorded by hand (live test)
    "fly": (CORE + MAP + DIALOGUE + MENUS + ["extracted:fly", "symbol:sb1.flags"],
            CORE_OPT + ["symbol:gStringVar4", "mode:fly_map"]),
    "take_item": (CORE + DIALOGUE + MENUS + ["symbol:gStringVar4"], CORE_OPT + ["extracted:items"]),
    "give_item": (CORE + DIALOGUE + MENUS + ["symbol:gStringVar4", "symbol:gBagPosition", "symbol:gBagPosition.pocket",
                                             "mode:field_bag", "layout:Bag", "extracted:items", "symbol:gSaveBlock2Ptr",
                                             "symbol:sb2.encryptionKey"], CORE_OPT),
    "use_item": (CORE + DIALOGUE + MENUS + ["symbol:gStringVar4", "symbol:gBagPosition", "symbol:gBagPosition.pocket",
                                            "mode:field_bag", "layout:Bag", "extracted:items", "symbol:gSaveBlock2Ptr",
                                            "symbol:sb2.encryptionKey"], CORE_OPT),
    "use_repel": (CORE + DIALOGUE + MENUS + ["symbol:gStringVar4", "symbol:gBagPosition", "symbol:gBagPosition.pocket",
                                             "mode:field_bag", "layout:Bag", "extracted:items", "symbol:gSaveBlock2Ptr",
                                             "symbol:sb2.encryptionKey"], CORE_OPT),
    "set_exp_share": (CORE + DIALOGUE + MENUS + ["symbol:gStringVar4", "symbol:gBagPosition", "symbol:gBagPosition.pocket",
                                                 "mode:field_bag", "layout:Bag", "extracted:items", "symbol:gSaveBlock2Ptr",
                                                 "symbol:sb2.encryptionKey"], CORE_OPT),
    "set_running": (CORE, CORE_OPT + RUN_OPT),
    "save_game": (CORE + DIALOGUE + MENUS + ["symbol:gStringVar4"], CORE_OPT),
    "fish": (FISH_NEED, CORE_OPT + SURF_NEED),
    "grind": (CORE + MAP + BATTLE + DIALOGUE, CORE_OPT + ["extracted:species", "layout:BattlePokemon"]),
    "buy": (CORE + MAP + DIALOGUE + MART_NEED + ["extracted:world_graph", "symbol:gSaveBlock2Ptr"], CORE_OPT + ["extracted:script_events"]),
    "sell": (CORE + MAP + DIALOGUE + MART_NEED + ["extracted:world_graph", "symbol:gSaveBlock2Ptr"], CORE_OPT),
    "nickname": (CORE + NAMING_NEED + ["symbol:gStringVar4"], CORE_OPT + ["layout:Storage"]),
    "pc_deposit": (PC_TOOLS_NEED, CORE_OPT),
    "pc_withdraw": (PC_TOOLS_NEED, CORE_OPT),
    "pc_move": (PC_TOOLS_NEED, CORE_OPT),
    "bury": (PC_TOOLS_NEED, CORE_OPT),
    "bench": (PC_TOOLS_NEED, CORE_OPT),
    "unbench": (PC_TOOLS_NEED, CORE_OPT),
    "interact": (CORE + MAP + DIALOGUE, CORE_OPT),
    "advance_dialog": (CORE + DIALOGUE, CORE_OPT + ["mode:egg_hatch"]),
    "choose": (CORE + DIALOGUE, CORE_OPT),
    "press_buttons": (CORE, CORE_OPT),
    "battle_preview": (CORE + BATTLE, CORE_OPT),
    "battle_turn": (CORE + BATTLE, list(dict.fromkeys(
        CORE_OPT + [f"symbol:{s}" for s in SWITCH_SYMBOLS]
        + ["mode:party_menu", "layout:PartyMenuInternal", "layout:FieldMenus"]          # {"switch": n}
        + [f"symbol:{s}" for s in BAG_SYMBOLS] + ["mode:bag", "layout:Bag", "symbol:gTextPrinters"]   # {"item": ...}
        + ["symbol:gMultiUsePlayerCursor", "battle_sig:target_picker", "battle_sig:party_select"]))),   # doubles
    "answer_prompt": (CORE + BATTLE, CORE_OPT + ["mode:egg_hatch"]),
    "choose_party": (CORE + [f"symbol:{s}" for s in SWITCH_SYMBOLS]
                     + ["mode:party_menu", "layout:PartyMenuInternal", "layout:FieldMenus"], CORE_OPT),
    "catch": (list(dict.fromkeys(CORE + BATTLE + [f"symbol:{s}" for s in BAG_SYMBOLS]
                                 + ["mode:bag", "layout:Bag", "symbol:gBattleTypeFlags"])), CORE_OPT),
    "learn_move": (CORE + BATTLE + ["mode:move_forget", "battle_sig:yes_no"], CORE_OPT),
    "bag": (["symbol:gSaveBlock1Ptr", "symbol:gSaveBlock2Ptr", "symbol:sb2.encryptionKey", "layout:Bag",
             "extracted:items"], ["symbol:gBagPockets"]),
    "team": (CORE + ["table:moves", "extracted:species", "extracted:items"], CORE_OPT),
    "exp_share": (CORE + ["layout:Bag", "extracted:items"], CORE_OPT),
    "running": (CORE, CORE_OPT + RUN_OPT),
    "pc": (["symbol:gPokemonStoragePtr", "layout:Storage", "extracted:species"], ["table:moves"]),
    "area_info": (["extracted:areas"], ["mechanics:badge_flags", "symbol:sb1.flags"]),
    "species_info": (["extracted:species", "extracted:learnsets"], []),
    "boss_info": (["extracted:bosses"], []),
    "next_boss": (["extracted:bosses"], ["mechanics:badge_flags", "symbol:sb1.flags"]),
    "find_item": (["extracted:items"], ["symbol:sb1.flags", "symbol:gSaveBlock2Ptr", "layout:Bag"]),
    "item_info": (["extracted:items"], ["layout:Bag"]),
    "narrate": ([], []),
    "recap": (["extracted:bosses"], []),
    "screenshot": ([], []),
    "look": ([], []),
    "ask_user": ([], []),
    "user_answer": ([], []),
    "help": ([], []),
}
# the test-run cheats (pipeline.dev): each refuses inside a battle (gMain against the battle signature)
_OUT, _SB = ["symbol:gMain", "mode:battle"], ["symbol:gSaveBlock1Ptr", "symbol:gSaveBlock2Ptr", "symbol:sb2.encryptionKey"]
_PARTY = ["symbol:gPlayerParty", "symbol:gPlayerPartyCount"]
TOOL_NEEDS |= {
    "dev_give_item": (_OUT + _SB + ["layout:Bag", "extracted:items"], ["symbol:gBagPockets"]),
    "dev_remove_item": (_OUT + _SB + ["layout:Bag", "extracted:items"], ["symbol:gBagPockets"]),
    "dev_set_money": (_OUT + _SB + ["symbol:sb1.money"], []),
    "dev_heal_party": (_OUT + _PARTY, []),
    "dev_set_party_mon": (_OUT + _PARTY + ["extracted:species", "table:species", "table:moves", "table:items"], []),
    "dev_add_party_mon": (_OUT + _PARTY + ["table:species", "table:items"], []),
    "dev_set_flag": (_OUT + ["symbol:gSaveBlock1Ptr", "symbol:sb1.flags"], []),
    "dev_set_var": (_OUT + ["symbol:gSaveBlock1Ptr", "symbol:sb1.vars"], []),
    "dev_set_badges": (_OUT + ["symbol:gSaveBlock1Ptr", "symbol:sb1.flags", "mechanics:badge_flags"], []),
    "dev_warp": (_OUT + ["symbol:gSaveBlock1Ptr", "symbol:sb1.location", "symbol:sb1.pos", "mode:overworld",
                         "mode:load_map"], []),
}
# The walk (map), battle and extracted-data tools, choose_party (PICKS), advance_dialog (tile behaviours) and
# get_state (its detail mode's world and battle constants) read engine constants (engine.ENGINE_FACTS): they need the engine.
TOOL_NEEDS = {t: (req + ["mechanics:engine"] if t in ("choose_party", "advance_dialog", "get_state") or any(
                  k in ("symbol:gBackupMapLayout", "symbol:gBattleMons") or k.startswith(("extracted:", "table:"))
                  for k in req) else req, opt)
              for t, (req, opt) in TOOL_NEEDS.items()}

# tools whose live path has not run against the real game yet (the doctor shows `live_verified: false`)
LIVE_UNVERIFIED = {
    "find_encounter": "rod methods (and water with an unconfirmed surf bit) are unit-tested only",
    "exp_share": "flag 0x20 decoded from the ROM (Seaglass 3.0), never read live",
    "set_exp_share": "unit-tested only: the bag USE path, the game's turned on/off text and the flag read-back",
    "running": "the message tracking verified live; the Seaglass flag SaveBlock2+0xF2C bit 0 was measured by hand on a "
               "test run, its read through gSaveBlock2Ptr is unit-tested only",
    "set_running": "unit-tested only: R and its \"Auto Run Enabled.\" / \"Auto Run Disabled.\" box were seen live "
                   "through press_buttons (A closed it); the tool's own read-and-close path never ran live",
    "save_game": "unit-tested only against expansion 1.9.3's save dialog texts (start_menu.c); Seaglass's texts, the "
                 "YES/NO read and mGBA's savegamePath (the run's own battery file) are not live-checked",
    "choose_party": "unit-tested only against expansion 1.9.3's choose-half party menu (CONFIRM in the cursor ring, "
                    "ENTER / NO ENTRY); refused on a real run until the live partner check (plan Task 20)",
}

# live-verified for part of their job: still `live_verified: true`, with the note on what is not
LIVE_PARTIAL = {
    "battle_turn": "moves, switches, run and advance verified live; {\"item\": ...} (bag, in-battle party menu, the refusal "
                   "text via gTextPrinters) is unit-tested only",
    "fish": "verified live with an Old Rod at the Route 102 pond (no_bite twice, a bite -> A on 'A POKéMON's on the hook!' -> wild Magikarp/Goldeen "
            "with the encounter method 'rod'); the text comes from the text printers (gTextPrinters), recorded by hand; Good/Super Rod untested; "
            "on a ROM with listed printers (sFirstTextPrinter) no cast ran live yet",
    "use_repel": "verified live (Repel: bag 1 -> 0, repel_used event); the repel step counter in RAM was not located",
    "learn_move": "the field's TM / Rare Candy question verified live (Facade replaced Growl via field_learn_move, forget cursor read back); "
                  "the battle's 'Delete a move?' path verified live (Bite replaced Growl after a grind)",
    "answer_prompt": "verified live for the nickname question (answer no); use_next and shift prompts are unit-tested only",
    "grind": "the cut grind of D-175 (the lead's chosen move, hand-back on danger, cap, blocked move or trainer) is unit-tested "
             "only; the older grind was verified live on Route 102 (7 battles, lead Lv. 10 -> 11)",
    "buy": "verified live at Petalburg's Mart (Potion x2, X Speed, Orange Mail; a missing Great Ball refused from the live list); "
           "the price-mismatch back-out and the wrong-item correction are unit-tested only",
    "sell": "verified live (Poké Ball x1, a single Orange Mail with no quantity window); the offer-mismatch back-out is unit-tested only",
    "nickname": "verified live for a name with capitals and lowercase (page switch) after a catch; the symbols page and a "
                "dropped-press re-plan are unit-tested only; the keyboard struct's heap pointer is re-verified by the typed buffer",
    "bury": "verified live as a deposit into the graveyard box (box 14); the dead-only rule is unit-tested (no dead Pokémon in the save)",
    "bench": "verified live as a deposit into the first box with room; the over-the-cap rule is unit-tested",
    "unbench": "verified live as a withdraw; the still-over-the-cap rule is unit-tested",
    "use_item": "verified live for medicine (Potion), Rare Candy (Lv. 11 -> 12) and TMs (a TM the Pokémon cannot learn is reported failed/no_effect; "
                "a TM with four moves hands over the learn-move question); stones/evolution and PP items are unit-tested only",
}

M = "in the overworld (anytime)"
FLAGS_WHEN = ("in the overworld, only after you hand-write roms/<rom-id>/flag_signature.json: JSON with \"set\" (flag numbers "
              "known to be 1 in this save), \"clear\" (known to be 0) and \"badge_flags\" (the badge flag numbers); without "
              "it the step does nothing; see another ROM's roms/*/flag_signature.json (`nuz onboard --auto` writes one); when "
              "it matches several places the step asks you to pick up an item ball not taken yet, so stand near one; "
              "money also needs sb2.encryptionKey, "
              "which `battle_bag` finds")
BALLS = ("in a wild battle at the action menu with Poké Balls in the bag (on a new game: only once the player has been "
         "given Poké Balls, so the step cannot run earlier; `nuz dev give-item` needs sb2.encryptionKey, which only this step finds)")
# requirement (exact key or "symbol:prefix*" style via ORDER below) -> (discover step, game moment)
PRODUCERS: dict[str, tuple[str, str]] = {
    "symbol:sb1.pos": ("position", "overworld: you walk a few steps when asked"),
    "symbol:gSaveBlock1Ptr": ("saveblock", "overworld (after position)"),
    "symbol:sb1.location": ("location", "overworld: warp through a door when asked"),
    "symbol:gSaveBlock2Ptr": ("saveblock2", M), "symbol:sb2.playerName": ("saveblock2", M),
    "symbol:sb2.playerTrainerId": ("saveblock2", M),
    "symbol:gPlayerParty": ("party", M), "symbol:gPlayerPartyCount": ("party", M),
    "symbol:gMain": ("battle", "start a wild battle when asked"),
    "symbol:gEnemyParty": ("battle", "start a wild battle when asked"),
    "mode:overworld": ("battle", M), "mode:battle": ("battle", "in a wild battle"),
    "symbol:gMapHeader": ("map", M), "symbol:gBackupMapLayout": ("map", M), "symbol:gObjectEvents": ("objects", M),
    "symbol:gStringVar4": ("dialogue", "talk to an NPC when asked"), "symbol:sMenu": ("dialogue", "talk to an NPC when asked"),
    "symbol:gWindows": ("dialogue", "talk to an NPC when asked"),
    "symbol:sLockFieldControls": ("dialogue", "talk to an NPC when asked"),
    "symbol:sb1.flags": ("flags", FLAGS_WHEN), "symbol:sb1.money": ("flags", FLAGS_WHEN),
    "mechanics:badge_flags": ("flags", FLAGS_WHEN),
    "symbol:gBattleTypeFlags": ("trainer", "a wild battle, then a trainer battle"),
    "symbol:sb1.bagPokeBalls": ("battle_bag", BALLS),
    "symbol:sb2.encryptionKey": ("battle_bag", BALLS),
    "symbol:gBagPosition.pocket": ("battle_bag", BALLS),
    "symbol:gBagPosition": ("battle_bag", BALLS),
    "mode:bag": ("battle_bag", BALLS),
    "layout:Bag": ("bag", "anytime after battle_bag (so after the player has Poké Balls) and `nuz extract` (pure RAM read; put an item in each pocket to verify its name)"),
    "symbol:gBagPockets": ("bag", "anytime after battle_bag (so after the player has Poké Balls) and `nuz extract`"),
    "symbol:gPokemonStoragePtr": ("storage", M), "layout:Storage": ("storage", M),
    "mode:move_forget": ("learn_move", "at a learn-move prompt (\"Delete a move?\")"),
    "symbol:gMoveForgetCursor": ("learn_move", "at a learn-move prompt (\"Delete a move?\")"),
}
FIELD = "in the overworld, nothing open (the step presses START, then B back out)"
for _k in ("mode:start_menu", "mode:party_menu", "mode:party_submenu", "mode:field_bag", "symbol:gStartMenuCursor",
           "symbol:gPartyMenuCursor", "symbol:gPartySubmenuCursor", "symbol:sStartMenuActions",
           "symbol:sPartySubmenuActions", "symbol:sPartyMenuInternal", "layout:PartyMenuInternal",
           "symbol:gPlayerAvatar", "layout:PlayerAvatar", "layout:FieldMenus"):
    PRODUCERS[_k] = ("field_menus", FIELD)
PRODUCERS["layout:FieldMenus.field_bag_callback"] = ("field_menus", FIELD)
for _k in ("symbol:gBattleMons", "layout:BattlePokemon", "symbol:gActionSelectionCursor",
           "symbol:gMoveSelectionCursor", "symbol:gDisplayedStringBattle", "symbol:gBattlerControllerFuncs",
           "battle_sig:action_menu", "battle_sig:move_menu"):
    PRODUCERS[_k] = ("battle_ram", "in a wild battle at the FIGHT menu (after `nuz tables`)")
PCS = ("in front of a Pokémon Center PC (facing it) with two or more Pokémon in the party; the step first checks in RAM that the "
       "tile you face is a PC (places.json), then presses A only on it and on text-verified entries, otherwise B (nothing is deposited)")
for _k in PC_NEED:
    PRODUCERS[_k] = ("pc_storage", PCS)
for _k in NAMING_NEED:
    PRODUCERS[_k] = ("naming_screen", "with the naming keyboard open (answer yes to a \"give a nickname?\" prompt); the step moves the cursor, "
                                     "presses SELECT, types one character per page and deletes it; it never confirms")
for _k in ("mode:mart_list", "symbol:sMartInfo.itemList", "layout:Mart", *(k for k in MART_NEED if k.startswith("layout:Mart."))):
    PRODUCERS[_k] = ("mart", "in front of a Mart clerk, facing them, with an item in the bag (on a new game: after the player has Poké Balls); the step first checks in RAM that you "
                             "face the clerk (places.json), then presses A only on them, on text-verified entries and the first "
                             "item, never on a YES (nothing is bought or sold)")
for _k in ("symbol:gMultiUsePlayerCursor", "battle_sig:target_picker", "battle_sig:party_select"):
    PRODUCERS[_k] = ("battle_doubles", "in a trainer double battle at the left Pokémon's action menu, on a test run; the step "
                                       "opens FIGHT, a move's target picker and the party menu and backs out with B; it "
                                       "never confirms a move or an item")
PRODUCERS["mode:egg_hatch"] = ("egg_hatch", "on a test run, at an Egg's hatch stopped on 'Would you like to nickname the newly "
                                            "hatched X?' with YES/NO showing; the step presses nothing")
PRODUCERS["mode:load_map"] = ("load_map", "on the overworld, facing a warp one step away; name its direction when asked")
# the battle's YES/NO controller: a field prompt (TM, Rare Candy) never gives it (D-553)
PRODUCERS["battle_sig:yes_no"] = ("learn_move", "in a battle, at its YES/NO prompt \"Delete a move to make room for X?\" "
                                                "(4 moves known) or \"Give a nickname to the captured X?\"; not the field "
                                                "prompt of a TM or Rare Candy")
for _k in ("layout:AutoRun",):         # the byte itself: symbol sb2.autoRun / sb1.autoRun / autoRun
    PRODUCERS[_k] =("run_state", "test run only, in the overworld on an open outdoor tile with no grass or trainer around; "
                                  "the step takes one-tile steps out and back and taps the run key four times, reading and "
                                  "closing its message each time (left in the overworld as found)")
# a ROM with timed encounters (1.15.2 on): these tools' time_now (the time's table, the Dusk Ball's night) needs the clock
CLOCK_TOOLS = ("area_info", "find_encounter", "battle_preview", "catch")
PRODUCERS["symbol:gLocalTime"] = ("clock", "not built yet (D-538): the step only reports pending; until it is built "
                                           "time_now stays unread")


def _has(profile, key: str, rom_id: str) -> bool:
    kind, _, name = key.partition(":")
    if kind == "symbol":
        return name in profile.symbols
    if kind == "layout":
        name, _, sub = name.partition(".")        # layout:Mart.sell_divisor: one key of the layout
        v = profile.layouts.get(name)
        return bool(v and (name != "Bag" or v.get("pockets")) and (not sub or sub in v))
    if kind == "mode":
        return name in profile.mode_signatures
    if kind == "battle_sig":
        return name in profile.battle_signatures
    if kind == "table":
        return bool(profile.rom_tables.get(name))
    if key == "mechanics:engine":
        return play_mismatch(profile) is None
    if kind == "mechanics":
        return name in profile.mechanics
    if kind == "extracted":
        return (paths.rom_dir(rom_id) / "extracted" / f"{name}.json").exists()
    return False


def unverified(profile) -> list[dict]:
    """Things present in the profile that rest on weak evidence."""
    out = []
    for n, r in ((profile.layouts.get("Bag") or {}).get("pockets") or {}).items():
        if r.get("named_by") != "contents":
            out.append({"what": f"layout:Bag pocket {n}", "why": f"named by {r.get('named_by')}: no item seen in it yet",
                        "fix": ("bag", "after putting an item of that pocket in the bag (a TM, a berry, a key item)")})
    st = profile.layouts.get("Storage")
    if st and any("not a checksum" in e for e in st.get("evidence") or []):
        out.append({"what": "layout:Storage", "why": "slot size not confirmed by a boxed Pokémon's checksum",
                    "fix": ("storage", "after depositing a Pokémon in a box")})
    for name, via in HEAP_FIELDS.items():
        if name in profile.symbols and (via is None or via[0] not in profile.symbols or not profile.layouts.get(via[1])):
            out.append({"what": f"symbol:{name}", "why": "a heap field stored as a fixed address with no pointer + offset "
                        + (f"(symbol:{via[0]}, layout:{via[1]})" if via else "known yet (readers re-verify and refuse)")
                        + ": it moves with the heap per map", "fix": PRODUCERS.get(f"symbol:{via[0]}") if via else None})
    if not profile.verified:
        out.append({"what": "profile", "why": "profile.verified is false", "fix": None})
    return out


def diagnose(rom_id: str, tools: list[str] | None = None) -> dict:
    profile = load_profile(rom_id)
    names = tools if tools is not None else list(TOOL_NEEDS)
    report, steps = [], {}

    def row(key: str) -> dict:
        ok = _has(profile, key, rom_id)
        r = {"need": key, "present": ok}
        if not ok:
            run_kind = ((profile.mechanics or {}).get("run") or {}).get("kind")
            if key == "mechanics:engine":
                r["why"] = play_mismatch(profile)
            elif key == "layout:AutoRun" and run_kind in ("hold_b", "none"):
                r["why"] = f"not applicable: mechanics.run.kind is {run_kind!r} (no auto-run toggle)"
            elif key.startswith("extracted:"):
                from pipeline.rom.extract import step_writing
                step = step_writing(key.split(":", 1)[1])
                r["fix"] = {"command": f"nuz extract {rom_id}" + (f" --only {step}" if step else ""),
                            "when": "anytime (reads the ROM)"}
            elif key.startswith("table:") or key in LISTED_PRINTERS:
                r["fix"] = {"command": f"nuz tables {rom_id}", "when": "anytime (reads the ROM)"}
            elif key in PRODUCERS:
                step, when = PRODUCERS[key]
                r["fix"] = {"command": f"nuz discover {rom_id} --only {step}", "when": when}
                steps.setdefault(step, when)
        return r

    from pipeline.rom.extract.story import time_of_day
    timed = time_of_day(profile) is not None
    listed = "gTextPrinters" not in profile.symbols and ("sFirstTextPrinter" in profile.symbols or printer_list(profile))
    for t in names:
        req, opt = TOOL_NEEDS.get(t, ([], []))
        opt = opt + ["symbol:gLocalTime"] if timed and t in CLOCK_TOOLS else opt
        if listed and t in ("fish", "find_encounter"):
            req, opt = ([n for k in ks for n in (LISTED_PRINTERS if k == "symbol:gTextPrinters" else [k])]
                        for ks in (req, opt))
        rrows, orows = [row(k) for k in dict.fromkeys(req)], [row(k) for k in dict.fromkeys(opt)]
        miss = [r["need"] for r in rrows if not r["present"]]
        status = "ready" if not miss else "missing"
        report.append({"tool": t, "status": status, "live_verified": t not in LIVE_UNVERIFIED,
                       **({"live_note": LIVE_UNVERIFIED.get(t) or LIVE_PARTIAL[t]} if t in LIVE_UNVERIFIED or t in LIVE_PARTIAL else {}), "missing": miss,
                       "missing_optional": [r["need"] for r in orows if not r["present"]],
                       "requires": rrows, "optional": orows})
    return {"rom_id": rom_id, "tools": report, "unverified": unverified(profile),
            "steps_to_run": [{"command": f"nuz discover {rom_id} --only {s}", "when": w} for s, w in steps.items()]}


def render(rep: dict) -> str:
    ready = [t for t in rep["tools"] if t["status"] == "ready"]
    lines = [f"nuz doctor {rep['rom_id']}", ""]
    for t in rep["tools"]:
        mark = "ok     " if t["status"] == "ready" else "MISSING"
        lines.append(f"{mark} {t['tool']}" + ("" if t.get("live_verified", True) and not t.get("live_note") else
                                         f"  [live_verified: {str(t.get('live_verified', True)).lower()}: {t.get('live_note')}]"))
        for r in t["requires"]:
            if not r["present"]:
                fix = r.get("fix")
                lines.append(f"          needs {r['need']}" + (f"  -> {fix['command']}  [{fix['when']}]" if fix else "")
                             + (f"  ({r['why']})" if r.get("why") else ""))
        if t["missing_optional"]:
            lines.append("          optional, absent: " + ", ".join(t["missing_optional"]))
    if rep["unverified"]:
        lines += ["", "Unverified:"]
        for u in rep["unverified"]:
            f = u["fix"]
            lines.append(f"  - {u['what']}: {u['why']}" + (f"  -> nuz discover {rep['rom_id']} --only {f[0]}  [{f[1]}]" if f else ""))
    if rep["steps_to_run"]:
        lines += ["", "Run, in this order:"]
        lines += [f"  {s['command']}    # {s['when']}" for s in rep["steps_to_run"]]
    lines += ["", f"{len(ready)}/{len(rep['tools'])} tools ready; {len(rep['steps_to_run'])} discovery step(s) to run; "
                  f"{len(rep['unverified'])} unverified item(s)."]
    return "\n".join(lines)


def run(rom_id: str, as_json: bool = False) -> str:
    rep = diagnose(rom_id)
    return json.dumps(rep, indent=1, ensure_ascii=False) if as_json else render(rep)
