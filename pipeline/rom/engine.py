"""The engine build whose constants `pipeline/` keeps (plan ruling 7): a ROM on another build reads them wrong, so
`nuz doctor` checks `profile.mechanics["engine"]` against `ENGINE` (`engine_mismatch`)."""

from __future__ import annotations

import json
from pathlib import Path

ENGINE = "pokeemerald-expansion 1.9.3"
DATA_DIR = Path(__file__).resolve().parent / "data"

# module -> what it holds from ENGINE (the inventory of ruling 7; a new engine constant adds its line here)
ENGINE_FACTS: dict[str, str] = {
    "pipeline.rom.charmap": "the English character map and text control codes (charmap.txt, src/text.c)",
    "pipeline.world.behaviors": "metatile behaviour ids (include/constants/metatile_behaviors.h)",
    "pipeline.rom.tables": "MoveInfo / SpeciesInfo / ItemInfo offsets and the type chart; EFFECT_* names (data/*_move_effects.json); "
                           "type ids by layout (type_names, type_list); vanilla EFFECT_* -> MOVE_EFFECT_* secondaries "
                           "(VANILLA_SECONDARY)",
    "pipeline.battle.mechanics": "MOVE_EFFECT_* ids (data/*_move_effect_ids.json), weather bits, gen rules",
    "pipeline.battle.hits": "MOVE_EFFECT_WRAP (from the data file)",
    "pipeline.rom.extract.script": "script command ids and argument sizes (data/*_script_cmds.json)",
    "pipeline.rom.evo_methods": "EVO_* method ids (data/*_evolution_methods.json)",
    "pipeline.rom.extract.scan": "special vars (VAR_RESULT, gSpecialVar_*), std item scripts, warp commands, "
                                 "FLAG_BADGE01_GET = SYSTEM_FLAGS + 0x7 (only for a profile without badge_flags)",
    "pipeline.exec.navigator": "the coord-event rule (var == value); temporary vars via triggers.TEMP_VARS",
    "pipeline.rom.extract.story": "SPECIAL_GAME_CLEAR (the gSpecials index of GameClear; this ROM's table is longer than 1.9.3's), VAR_STARTER_MON",
    "pipeline.rom.extract.triggers": "OBJ_EVENT_ID_PLAYER, the special-var base, the compare operators",
    "pipeline.rom.extract.flags": "VAR_RESULT, the VarGet base, sScriptConditionTable",
    "pipeline.world.graph": "MAP_DYNAMIC, OBJ_EVENT_ID_PLAYER, VAR_LAST_TALKED, the saved / special var ranges",
    "pipeline.battle.screen": "BATTLE_TYPE_DOUBLE, the text control code PAUSE_UNTIL_PRESS, the yes/no state 1 of "
                              "the battle script commands (SCRIPT_KINDS)",
    "pipeline.battle.seats": "BATTLE_TYPE_MULTI / TWO_OPPONENTS / INGAME_PARTNER, B_POSITION_*, MOVE_TARGET_* "
                             "(MOVE_TARGET_KINDS: expansion and vanilla share the bits)",
    "pipeline.battle.state": "BATTLE_TYPE_TRAINER, the nature order, status2 bits by layout (STATUS2_FIELDS / "
                             "VANILLA_STATUS2_FIELDS), BattlePokemon ability width and type slots by layout",
    "pipeline.exec.field": "SURFING_FLAG (PLAYER_AVATAR_FLAG_SURFING)",
    "pipeline.exec.executor": "the trainerbattle command byte",
    "pipeline.battle.choose_party": "PICKS (GetMaxBattleEntries) and the CONFIRM / CANCEL menu rows",
    "pipeline.battle.condition_discovery": "STATUS3_* and the other status / field bit priors (vanilla: "
                                           "VANILLA_STATUS3_PRIORS, no gFieldStatuses, the profile's weather_bits)",
    "pipeline.battle.texts": "the STRINGID_* names each battle text rule reads (KEYS) and the {B_*} placeholder form",
    "pipeline.rom.extract.battle_text": "STRINGID_* and B_TXT_* placeholder ids (data/*_battle_string_ids.json), "
                                        "the BufferStringBattle table read",
    "pipeline.rom.extract.gates": "rotating_gate.c: the push tables (16 B each), swept tiles (8 x 4-byte entries), "
                                  "arm layout (12 x 8), the 8-byte puzzle entry, DIR_* order, VAR_TEMP_0 byte per gate",
    "pipeline.rom.extract.battle_script": "gBattleScriptingCommandsTable's command order (data/*_battle_script_cmds.json), "
                                          "the RunBattleScriptCommands dispatch, each yes/no command's state byte "
                                          "(1 = input) and the gBattleCommunication[1] cursor, endselectionscript for "
                                          "the forfeit box",
    "pipeline.world.gates": "rotating-gate orientation storage (one byte per gate from VAR_TEMP_0, 1.9.3 "
                            "rotating_gate.c:641-658) and push[dir - 1] DIR order",
    "pipeline.rom.extract.trades": "struct InGameTrade (60 bytes; species +0x0E, OT id +0x18, requested species +0x38) "
                                   "and gSpecialVars[4] = &gSpecialVar_0x8004 (GetInGameTradeSpeciesInfo's index)",
    "pipeline.state.reader": "the Match Call window template (match_call.c sMatchCallTextWindow, 8 bytes) and its "
                             "PIXEL_FILL(8); gTextPrinters indexed by window id",
}


def engine_data(name: str, layout: str | None = None) -> Path:
    """The data file `name` of ENGINE, e.g. "move_effects" -> data/expansion_1_9_3_move_effects.json; layout "vanilla"
    -> data/pokeemerald_<name>.json (pret pokeemerald constants)."""
    if layout == "vanilla":
        return DATA_DIR / f"pokeemerald_{name}.json"
    return DATA_DIR / f"expansion_{ENGINE.rsplit(' ', 1)[1].replace('.', '_')}_{name}.json"


def load_engine_data(name: str, layout: str | None = None) -> dict:
    return json.loads(engine_data(name, layout).read_text())


def engine_mismatch(profile) -> str | None:
    """None when the profile's engine is ENGINE, or vanilla pokeemerald on the vanilla layout; else what is wrong,
    naming both."""
    got = (profile.mechanics or {}).get("engine")
    if got == ENGINE or (got == "pokeemerald" and getattr(profile, "layout", None) == "vanilla"):
        return None
    if not got:
        return (f"engine not recorded: profile.mechanics.engine is absent; the engine constants in pipeline/ are "
                f"{ENGINE}'s (check the ROM's build, then record it)")
    return f"engine mismatch: this ROM is built on {got}, the engine constants in pipeline/ are {ENGINE}'s"
