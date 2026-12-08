"""The engine builds whose constants `pipeline/` keeps (plan ruling 7): data/ holds one file set per expansion version,
picked by `profile.mechanics["engine"]` (read from the ROM's RHH header), plus the ROM's engine_patch.json. A ROM on a
build without files reads them wrong, so `nuz doctor` refuses it (`engine_mismatch`). `ENGINE` is the default."""

from __future__ import annotations

import json
from pathlib import Path

from pipeline.paths import rom_dir

ENGINE = "pokeemerald-expansion 1.9.3"
DATA_DIR = Path(__file__).resolve().parent / "data"

# module -> what it holds from ENGINE (the inventory of ruling 7; a new engine constant adds its line here)
ENGINE_FACTS: dict[str, str] = {
    "pipeline.rom.charmap": "the English character map and text control codes (charmap.txt, src/text.c)",
    "pipeline.world.behaviors": "metatile behaviour ids (include/constants/metatile_behaviors.h); 1.15.2 on, the "
                                "behaviours 1.9.3 lacks from data/*_metatile_behaviors.json and the engine patch "
                                "(behavior_map; MapData.behavior returns them as EXT | id)",
    "pipeline.rom.tables": "MoveInfo / SpeciesInfo / ItemInfo offsets and the type chart; EFFECT_* names (data/*_move_effects.json); "
                           "type ids by layout (type_names, type_list); vanilla EFFECT_* -> MOVE_EFFECT_* secondaries "
                           "(VANILLA_SECONDARY); 1.15.2 on, the merged effects by MoveInfo.argument (play_effect)",
    "pipeline.battle.mechanics": "MOVE_EFFECT_* ids (data/*_move_effect_ids.json; effect_names per engine), "
                                 "weather bits (ENGINE_WEATHER_BITS per engine), gen rules (1.15.2 on: GEN_CONFIGS / "
                                 "BALL_CONFIGS from data/*_battle_config.json; badge_boost from B_BADGE_BOOST and "
                                 "its B_FLAG_BADGE_BOOST_* flags), MOVE_TARGET bits / enum names "
                                 "aimed at a Pokemon (_AT_TARGET, _AT_TARGET_NAMES)",
    "pipeline.battle.hits": "MOVE_EFFECT_WRAP (from the data file; wrap_id per engine), NO_TARGET (bits and 1.15.2 "
                            "target names)",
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
                             "(MOVE_TARGET_KINDS: expansion and vanilla share the bits; enum: the 1.15.2 MoveTarget "
                             "names and HandleInputChooseMove screens)",
    "pipeline.battle.state": "BATTLE_TYPE_TRAINER, the nature order, status2 bits by layout (STATUS2_FIELDS / "
                             "VANILLA_STATUS2_FIELDS; 1.15.2 VOLATILES_FIELDS over the layout's volatiles, the "
                             "text-only conditions' members and timers included), "
                             "BattlePokemon ability width and type slots by layout",
    "pipeline.exec.field": "SURFING_FLAG (PLAYER_AVATAR_FLAG_SURFING)",
    "pipeline.exec.executor": "the trainerbattle command byte",
    "pipeline.battle.catching": "1.9.3 Cmd_handleballthrow's odds; 1.15.2 on ComputeCaptureOdds (catch_odds_115: "
                                "sBadgeLevel BADGE_LEVELS, the B_*_CATCH_* configs from data/*_battle_config.json)",
    "pipeline.battle.choose_party": "PICKS (GetMaxBattleEntries) and the CONFIRM / CANCEL menu rows",
    "pipeline.battle.actor": "_ram_traps: gStatuses3 ROOTED 1 << 10 / SKY_DROPPED 1 << 31 and gFieldStatuses "
                             "FAIRY_LOCK 1 << 11 (1.9.3), BATTLE_TYPE_FIRST_BATTLE 1 << 4; engines without gStatuses3 "
                             "(condition_discovery.ENGINE_PRIORS) read them from the BattlePokemon volatiles",
    "pipeline.battle.condition_discovery": "STATUS3_* and the other status / field bit priors (vanilla: "
                                           "VANILLA_STATUS3_PRIORS, no gFieldStatuses, the profile's weather_bits; "
                                           "ENGINE_PRIORS per engine)",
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


# expansion version -> its struct layout file (a version listed here has its data files too)
EXPANSION_LAYOUTS = {"1.9.3": "layout_expansion_1_9_3.json", "1.15.2": "layout_expansion_1_15_2.json"}
_PREFIX = "pokeemerald-expansion "


# engines whose play-side constants (ENGINE_FACTS modules) are ported; the doctor gates the play tools on it
PLAY_ENGINES = {"pokeemerald-expansion 1.9.3", "pokeemerald-expansion 1.15.2", "pokeemerald"}


class EngineError(Exception):
    pass


def has_engine_files(engine: str | None) -> bool:
    """True when `engine` is an expansion version pipeline/rom/data has files for."""
    return bool(engine) and engine.startswith(_PREFIX) and engine.removeprefix(_PREFIX) in EXPANSION_LAYOUTS


def engine_version(engine: str) -> str:
    """"pokeemerald-expansion 1.15.2" -> "1.15.2" when pipeline/ has that engine's data, else EngineError naming it
    (never the nearest version)."""
    if has_engine_files(engine):
        return engine.removeprefix(_PREFIX)
    raise EngineError(f"no engine data for {engine}")


def profile_engine(profile_or_layout) -> tuple[str | None, str]:
    """-> (layout, engine). A layout string or None reads ENGINE; a profile its mechanics.engine (unrecorded: ENGINE,
    as before; the doctor reports the missing record)."""
    if profile_or_layout is None or isinstance(profile_or_layout, str):
        return profile_or_layout, ENGINE
    return profile_or_layout.layout, (getattr(profile_or_layout, "mechanics", None) or {}).get("engine") or ENGINE


def engine_data(name: str, profile_or_layout=None) -> Path:
    """The base data file `name`: layout "vanilla" -> data/pokeemerald_<name>.json (pret pokeemerald constants); else
    the engine's, e.g. "move_effects" -> data/expansion_1_9_3_move_effects.json. The ROM's engine patch is merged by
    `load_engine_data`."""
    layout, engine = profile_engine(profile_or_layout)
    if layout == "vanilla":
        engine, p = "pokeemerald", DATA_DIR / f"pokeemerald_{name}.json"
    else:
        p = DATA_DIR / f"expansion_{engine_version(engine).replace('.', '_')}_{name}.json"
    if not p.exists():
        raise EngineError(f"no {name} data for {engine}")
    return p


def merge(base: dict, patch: dict) -> dict:
    """A dict value merges into the base dict key by key; any other value (a list too) replaces."""
    out = dict(base)
    for k, v in patch.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def engine_patch(profile) -> dict:
    """roms/<rom-id>/engine_patch.json: the hack's changes to its engine's base files ({} when none)."""
    rom_id = getattr(profile, "rom_id", None)
    p = rom_dir(rom_id) / "engine_patch.json" if rom_id else None
    if not (p and p.exists()):
        return {}
    patch, engine = json.loads(p.read_text()), profile_engine(profile)[1]
    if patch.get("engine") != engine:
        raise EngineError(f"{p} patches {patch.get('engine')}, the profile's engine is {engine}")
    return patch


def load_engine_data(name: str, profile_or_layout=None) -> dict:
    d = json.loads(engine_data(name, profile_or_layout).read_text())
    if profile_or_layout is None or isinstance(profile_or_layout, str):
        return d
    return merge(d, engine_patch(profile_or_layout).get("data", {}).get(name, {}))


def engine_mismatch(profile) -> str | None:
    """None when pipeline/ has data for the profile's engine (an expansion version with files, or vanilla
    pokeemerald on the vanilla layout); else what is wrong, naming it."""
    got = (profile.mechanics or {}).get("engine")
    if got == "pokeemerald" and getattr(profile, "layout", None) == "vanilla":
        return None
    if not got:
        return (f"engine not recorded: profile.mechanics.engine is absent; pipeline/ has engine data for "
                f"{ENGINE} and the other versions in pipeline/rom/data (check the ROM's build, then record it)")
    if got.startswith("pokeemerald-expansion "):
        try:
            engine_version(got)
            return None
        except EngineError as e:
            return f"{e}: pipeline/rom/data has no files for this version (generate them: scripts/gen_engine_data.py)"
    return f"engine mismatch: this ROM is built on {got}, the engine constants in pipeline/ are {ENGINE}'s"


def play_mismatch(profile) -> str | None:
    """engine_mismatch, then whether the play-side constants are ported to the engine (PLAY_ENGINES)."""
    why = engine_mismatch(profile)
    got = (profile.mechanics or {}).get("engine")
    return why or (None if got in PLAY_ENGINES else f"play constants not yet ported to {got}")
