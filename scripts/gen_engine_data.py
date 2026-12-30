"""Generate the pokeemerald-expansion engine data files from an expansion source tree (D-520, D-522).

Usage:
  python scripts/gen_engine_data.py <src> [--game EMERALD] [--out pipeline/rom/data]
  python scripts/gen_engine_data.py <hack src> --game POKEMON_HNS --base <upstream src> --out roms/<rom-id>

Without --base it writes layout_expansion_<X_Y_Z>.json and expansion_<X_Y_Z>_<name>.json (X.Y.Z read from the tree's
include/constants/expansion.h). With --base it writes <out>/engine_patch.json: only what the hack tree changes from
the base tree, key by key, in the shape {"source", "engine" (the base version), "data": {<name>: ...}, "structs": ...,
"mechanics": ...}.

Every struct offset and constant comes from compiling the tree's own headers with arm-none-eabi-gcc under the
Makefile's release flags (`-DMODERN=1 -DTESTING=0 -D<GAME_VERSION> -DRELEASE`): a whole field's offset by
__builtin_offsetof, a bitfield's [byte, bit, width] by setting it to -1 in a const struct and reading .rodata back,
and every enum or #define value by `const long long v = NAME;`. Names come from the preprocessed headers, so a
member a config switch leaves out is never listed. Script commands come from asm/macros/event.inc +
data/script_cmd_table.inc.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pipeline.rom.extract import script as S  # noqa: E402

FLAGS = ["-mthumb", "-mabi=apcs-gnu", "-march=armv4t", "-std=gnu17", "-DMODERN=1", "-DTESTING=0", "-DRELEASE"]
# Headers the build generates from JSON (or libc ones the GBA build takes from newlib). Empty is safe: nothing used
# here reads them in an #if, so a missing name is a compile error, never a silent layout change.
STUBS = ("string.h", "stdlib.h", "map_groups.h", "constants/map_groups.h", "constants/region_map_sections.h")
HEADERS = ("global.h", "pokemon.h", "move.h", "item.h", "data.h", "wild_encounter.h", "battle.h", "battle_main.h",
           "battle_message.h", "fpmath.h", "constants/expansion.h", "constants/flags.h", "constants/rtc.h",
           "constants/battle_string_ids.h", "constants/battle_script_commands.h", "constants/battle_move_effects.h",
           "constants/hold_effects.h", "constants/item.h", "constants/difficulty.h", "field_move.h",
           "constants/metatile_behaviors.h", "fieldmap.h", "text.h", "task.h")


def _sz(st: str, f: str) -> str:
    return f"sizeof(((struct {st} *)0)->{f})"


# layout key -> (C struct, {key: member path}, {key: constant expression}). Offsets are struct-relative, decimal;
# a bitfield is [byte, bit, width].
STRUCTS: dict[str, tuple[str, dict[str, str], dict[str, str]]] = {
    "species": ("SpeciesInfo", {
        "base_stats": "baseHP", "types": "types", "catch_rate": "catchRate", "exp_yield": "expYield",
        "gender_ratio": "genderRatio", "growth_rate": "growthRate", "abilities": "abilities", "name": "speciesName",
        "level_up_learnset": "levelUpLearnset", "teachable_learnset": "teachableLearnset",
        "evolutions": "evolutions", "front_pic": "frontPic", "back_pic": "backPic", "palette": "palette",
        "shiny_palette": "shinyPalette", "icon_sprite": "iconSprite", "front_pic_female": "frontPicFemale",
        "back_pic_female": "backPicFemale", "palette_female": "paletteFemale",
        "shiny_palette_female": "shinyPaletteFemale", "icon_sprite_female": "iconSpriteFemale",
        "icon_pal_index": "iconPalIndex"},
        {"abilities_count": "NUM_ABILITY_SLOTS", "abilities_width": _sz("SpeciesInfo", "abilities[0]"),
         "name_len": _sz("SpeciesInfo", "speciesName")}),
    "move": ("MoveInfo", {
        "name_ptr": "name", "description": "description", "effect": "effect", "type": "type",
        "category": "category", "power": "power", "accuracy": "accuracy", "target": "target", "pp": "pp",
        "priority": "priority", "strike_count": "strikeCount", "crit_stage": "criticalHitStage",
        "num_additional_effects": "numAdditionalEffects", "argument": "argument",
        "additional_effects": "additionalEffects", "battle_anim_script": "battleAnimScript"}, {}),
    "additional_effect": ("AdditionalEffect", {
        "move_effect": "moveEffect", "self": "self", "only_if_target_raised_stats": "onlyIfTargetRaisedStats",
        "on_charge_turn_only": "onChargeTurnOnly", "sheer_force_override": "sheerForceOverride",
        "pre_attack_effect": "preAttackEffect", "multistring": "multistring", "chance": "chance"}, {}),
    "ability_name": ("AbilityInfo", {"name": "name", "description": "description"},
                     {"name_len": _sz("AbilityInfo", "name")}),
    "item": ("ItemInfo", {
        "price": "price", "secondary_id": "secondaryId", "field_use_func": "fieldUseFunc",
        "description": "description", "effect": "effect", "name_ptr": "name", "plural_name": "pluralName",
        "hold_effect": "holdEffect", "hold_param": "holdEffectParam", "importance": "importance",
        "not_consumed": "notConsumed", "pocket": "pocket", "sort_type": "sortType", "type": "type",
        "battle_usage": "battleUsage", "fling_power": "flingPower", "icon_pic": "iconPic",
        "icon_palette": "iconPalette"}, {}),
    "tm_moves": ("TmHmIndexKey", {"item": "itemId", "move": "moveId"}, {}),
    "trainer": ("Trainer", {
        "ai_flags": "aiFlags", "party": "party", "items": "items", "starting_status": "startingStatus",
        "trainer_class": "trainerClass", "music": "encounterMusic", "gender": "gender", "pic": "trainerPic",
        "name": "trainerName", "battle_type": "battleType", "party_size": "partySize", "pool_size": "poolSize",
        "override_trainer": "overrideTrainer", "back_pic": "trainerBackPic"},
        {"name_len": _sz("Trainer", "trainerName"), "items_count": "MAX_TRAINER_ITEMS",
         "difficulty_rows": "DIFFICULTY_COUNT", "difficulty_default": "DIFFICULTY_NORMAL",
         "count": "TRAINERS_COUNT"}),
    "trainer_class": ("TrainerClass", {"name": "name", "money": "money", "ball": "ball"},
                      {"name_len": _sz("TrainerClass", "name"), "count": "TRAINER_CLASS_COUNT"}),
    "party_mon": ("TrainerMon", {
        "nickname": "nickname", "evs": "ev", "ivs": "iv", "moves": "moves", "species": "species",
        "held_item": "heldItem", "ability": "ability", "level": "lvl", "ball": "ball", "friendship": "friendship",
        "nature": "nature", "gender": "gender", "is_shiny": "isShiny", "tera_type": "teraType", "tags": "tags"}, {}),
    "evolution": ("Evolution", {"method": "method", "param": "param", "target": "targetSpecies",
                                "params": "params"}, {"end_method": "EVOLUTIONS_END"}),
    "evolution_param": ("EvolutionParam", {"condition": "condition", "arg1": "arg1", "arg2": "arg2",
                                           "arg3": "arg3"}, {"end": "CONDITIONS_END"}),
    "learnset": ("LevelUpMove", {"move": "move", "level": "level"},
                 {"end": "LEVEL_UP_MOVE_END", "max": "MAX_LEVEL_UP_MOVES"}),
    "wild_header": ("WildPokemonHeader", {
        "map_group": "mapGroup", "map_num": "mapNum", "land": "encounterTypes[0].landMonsInfo",
        "water": "encounterTypes[0].waterMonsInfo", "rock_smash": "encounterTypes[0].rockSmashMonsInfo",
        "fishing": "encounterTypes[0].fishingMonsInfo", "hidden": "encounterTypes[0].hiddenMonsInfo"},
        {"times": "TIMES_OF_DAY_COUNT", "time_stride": "sizeof(struct WildEncounterTypes)"}),
    "trade": ("InGameTrade", {"nickname": "nickname", "species": "species", "ot_id": "otId",
                              "requested_species": "requestedSpecies"},
              {"nickname_len": _sz("InGameTrade", "nickname")}),
    "field_move_info": ("FieldMoveInfo", {"is_unlocked_func": "isUnlockedFunc", "move": "moveID"},
                        {"count": "FIELD_MOVES_COUNT"}),
    "save_block1": ("SaveBlock1", {
        "pos": "pos", "location": "location", "player_party_count": "playerPartyCount",
        "player_party": "playerParty", "money": "money", "bag": "bag", "flags": "flags", "vars": "vars"}, {}),
    "text_printer": ("TextPrinter", {"current_char": "printerTemplate.currentChar", "next": "nextPrinter"}, {}),
    "task": ("Task", {"func": "func", "is_active": "isActive", "data": "data"}, {"count": "NUM_TASKS"}),
}
# system_flags is FLAG_SYS_POKEMON_GET, as profile.mechanics.flag_bases.system_flags is (set before the starter)
MECHANICS = {"badge01_flag": "FLAG_BADGE01_GET", "num_badges": "NUM_BADGES",
             "trainer_flags_start": "TRAINER_FLAGS_START", "system_flags": "FLAG_SYS_POKEMON_GET",
             "combine_bag_pockets": "I_COMBINE_BAG_POCKETS", "time_of_day_encounters": "OW_TIME_OF_DAY_ENCOUNTERS",
             "time_of_day_fallback": "OW_TIME_OF_DAY_FALLBACK",
             "level_cap_type": "B_LEVEL_CAP_TYPE", "mach_bike": "MACH_BIKE", "acro_bike": "ACRO_BIKE",
             "standard_bike": "STANDARD_BIKE",
             # include/constants/rtc.h, by OW_TIMES_OF_DAY: the hours each time of day begins and ends
             **{f"{t.lower()}_hour_{e.lower()}": f"{t}_HOUR_{e}" for t in ("MORNING", "DAY", "EVENING", "NIGHT")
                for e in ("BEGIN", "END")}}
# enum Item members read as mechanics (the bike items: one field-use function, the bike kind in secondaryId)
ITEM_MECHANICS = {"item_bicycle": "ITEM_BICYCLE", "item_mach_bike": "ITEM_MACH_BIKE", "item_acro_bike": "ITEM_ACRO_BIKE"}
# include/config/battle.h B_* generation configs pipeline.battle.mechanics models (GEN_CONFIGS, BALL_CONFIGS), written as
# generation numbers (GEN_N + 1: GEN_1 is 0 in include/config/general.h)
BATTLE_CONFIGS = ("B_CRIT_CHANCE", "B_CRIT_MULTIPLIER", "B_PARALYSIS_SPEED", "B_CONFUSION_SELF_DMG_CHANCE",
                  "B_BURN_FACADE_DMG", "B_GHOSTS_ESCAPE", "B_PARALYZE_ELECTRIC", "B_POWDER_GRASS",
                  "B_PRANKSTER_DARK_TYPES", "B_RECOIL_IF_MISS_DMG", "B_TOXIC_NEVER_MISS", "B_GALE_WINGS",
                  "B_SHADOW_TAG_ESCAPE", "B_ILLUMINATE_EFFECT", "B_TELEPORT_BEHAVIOR", "B_NET_BALL_MODIFIER",
                  "B_NEST_BALL_MODIFIER",
                  "B_REPEAT_BALL_MODIFIER", "B_TIMER_BALL_MODIFIER", "B_DUSK_BALL_MODIFIER", "B_QUICK_BALL_MODIFIER",
                  "B_LURE_BALL_MODIFIER", "B_HEAVY_BALL_MODIFIER", "B_DREAM_BALL_MODIFIER", "B_SPORT_BALL_MODIFIER",
                  "B_SAFARI_BALL_MODIFIER", "B_BURN_DAMAGE", "B_MULTIPLE_TARGETS_DMG", "B_INCAPACITATED_CATCH_BONUS",
                  "B_LOW_LEVEL_CATCH_BONUS", "B_MISSING_BADGE_CATCH_MALUS", "B_BADGE_BOOST")
# the flag each Gen 3 badge stat boost needs (include/config/battle.h; B_BADGE_BOOST at GEN_3 or lower), as flag ids
BADGE_BOOST_FLAGS = ("B_FLAG_BADGE_BOOST_ATTACK", "B_FLAG_BADGE_BOOST_DEFENSE", "B_FLAG_BADGE_BOOST_SPEED",
                     "B_FLAG_BADGE_BOOST_SPATK", "B_FLAG_BADGE_BOOST_SPDEF")
# data file name -> (top-level key, C enum name)
ENUM_FILES = {"move_effects": ("effects", "BattleMoveEffects"), "move_effect_ids": ("ids", "MoveEffect"),
              "evolution_methods": ("methods", "EvolutionMethods"),
              "evolution_conditions": ("conditions", "EvolutionConditions"),
              "hold_effects": ("hold_effects", "HoldEffect")}


class Probe:
    """Compiles probes against one source tree's headers."""

    OBJ = ["-w", "-fpermissive", "-fno-zero-initialized-in-bss"]

    def __init__(self, src: Path, game: str, work: Path):
        self.src, self.work = src, work
        stub = work / "stub"
        for s in STUBS:
            (stub / s).parent.mkdir(parents=True, exist_ok=True)
            (stub / s).touch()
        gcc_inc = subprocess.run(["arm-none-eabi-gcc", "-print-file-name=include"], capture_output=True,
                                 text=True, check=True).stdout.strip()
        self.cmd = ["arm-none-eabi-gcc", *FLAGS, f"-D{game}", "-ffreestanding", "-nostdinc", "-isystem", gcc_inc,
                    f"-I{stub}", f"-iquote{src}/include", f"-I{src}/include", f"-I{src}/gflib", f"-iquote{src}"]
        trade = src / "src/trade.c"   # struct InGameTrade lives in a .c file: take its text, not a copy
        m = re.search(r"^struct InGameTrade\s*\{.*?^\};", trade.read_text(), re.S | re.M) if trade.exists() else None
        self.prelude = "".join(f'#include "{h}"\n' for h in HEADERS if (src / "include" / h).exists()) + \
            (m.group(0) + "\n" if m else "")
        self.pre = self._run(["-E", "-P"], self.prelude, out=False)
        self.defines = set(re.findall(r"^#define (\w+)", self._run(["-E", "-dM"], self.prelude, out=False), re.M))
        (work / "prelude.h").write_text(self.prelude)   # precompiled once: each probe then compiles in a blink
        subprocess.run(self.cmd + self.OBJ + ["-x", "c-header", str(work / "prelude.h")], check=True,
                       capture_output=True)

    def _run(self, args: list[str], code: str, out: bool = True) -> str:
        c = self.work / "p.c"
        c.write_text(code)
        r = subprocess.run(self.cmd + args + [str(c)] + (["-o", str(self.work / "p.o")] if out else []),
                           capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"probe compile failed in {self.src}:\n{r.stderr[:3000]}")
        return r.stdout

    def _rodata(self, decls: list[str]) -> list[bytes]:
        """Compile `decls` (each `<type> x = <init>` ) and return each object's bytes."""
        code = '#include "prelude.h"\n' + "".join(f"__attribute__((used)) const {d.replace(' x =', f' x_{i} =', 1)};\n"
                                      for i, d in enumerate(decls))
        self._run(["-c", "-iquote", str(self.work)] + self.OBJ, code)
        o = str(self.work / "p.o")
        subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", "-j", ".rodata", o, o + ".bin"], check=True)
        ro = Path(o + ".bin").read_bytes()
        syms = {}
        for line in subprocess.run(["arm-none-eabi-objdump", "-t", o], capture_output=True, text=True,
                                   check=True).stdout.splitlines():
            p = line.split()
            if len(p) >= 6 and p[-3] == ".rodata" and p[-1].startswith("x_"):
                syms[int(p[-1][2:])] = (int(p[0], 16), int(p[-2], 16))
        return [ro[a:a + n] for a, n in (syms[i] for i in range(len(decls)))]

    def values(self, exprs: dict[str, str]) -> dict[str, int]:
        keys = list(exprs)
        got = self._rodata([f"long long x = (long long)({exprs[k]})" for k in keys])
        return {k: int.from_bytes(b, "little", signed=True) for k, b in zip(keys, got)}

    def body(self, kind: str, name: str) -> str:
        m = re.search(rf"\b{kind}\s+(?:__attribute__\s*\(\([^)]*\)\)\s*)?{name}\s*(?::\s*\w+\s*)?\{{", self.pre)
        if not m:
            raise KeyError(f"{kind} {name} not in {self.src}")
        i, depth = m.end(), 1
        while depth:
            depth += {"{": 1, "}": -1}.get(self.pre[i], 0)
            i += 1
        return self.pre[m.end():i - 1]

    def members(self, struct: str) -> dict[str, str]:
        """Top-level member name -> its bitfield width text ("" if not a bitfield), in declaration order."""
        out = {}
        for decl in _split(self.body("struct", struct), ";"):
            decl = re.sub(r"__attribute__\s*\(\(.*?\)\)", "", re.sub(r"\{.*\}", " ", decl, flags=re.S)).strip()
            if not decl:
                continue
            for part in _split(decl, ","):   # `u8 a:3, b:5;` declares two members
                head, _c, width = _split_top(part, ":")
                # a function pointer `bool32 (*name)(void)` is named inside its first parentheses
                name = (re.search(r"\(\s*\*\s*(\w+)\s*\)", head)
                        or re.search(r"(\w+)\s*(?:\[[^\]]*\]\s*)*$", head.strip())).group(1)
                out[name] = width.strip()
        return out

    def fields(self, struct: str, paths: dict[str, str]) -> dict[str, object]:
        bits = self.members(struct)
        keys = list(paths)
        whole = [k for k in keys if not bits.get(paths[k])]
        part = [k for k in keys if bits.get(paths[k])]
        out = self.values({k: f"__builtin_offsetof(struct {struct}, {paths[k]})" for k in whole})
        for k, b in zip(part, self._rodata([f"struct {struct} x = {{ .{paths[k]} = -1 }}" for k in part])):
            v = int.from_bytes(b, "little")
            lo, hi = (v & -v).bit_length() - 1, v.bit_length() - 1
            out[k] = [lo // 8, lo % 8, hi - lo + 1]
        return {k: out[k] for k in keys}

    def enum(self, name: str) -> list[str]:
        """Members of a named enum, without `A = B` aliases and a *COUNT sentinel after the last member
        (IF_BAG_ITEM_COUNT, before CONDITIONS_END, is a member)."""
        names = []
        for item in _split(self.body("enum", name), ","):
            m = re.match(r"\s*(\w+)\s*(?:=\s*(.*))?$", item, re.S)
            if m and not re.fullmatch(r"\s*[A-Za-z_]\w*\s*", m.group(2) or "0"):
                names.append(m.group(1))
        return names[:-1] if names and names[-1].endswith("COUNT") else names

    def enum_values(self, name: str) -> dict[str, int]:
        return self.values({n: n for n in self.enum(name)})


def _split(text: str, sep: str) -> list[str]:
    """Split on `sep` outside (), [], {}."""
    out, cur, depth = [], "", 0
    for ch in text:
        depth += ch in "([{"
        depth -= ch in ")]}"
        if ch == sep and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    return out + [cur] if cur.strip() else out


def _split_top(text: str, sep: str) -> tuple[str, str, str]:
    parts = _split(text, sep)
    return (parts[0], sep, sep.join(parts[1:])) if len(parts) > 1 else (text, "", "")


# -- script commands ---------------------------------------------------------------------------------------------

_IF = re.compile(r"\.if\w*\b")
SPECIAL = {"dynmultichoice"}   # table functions whose length depends on their arguments (like 1.9.3)


def _branches(lines: list[str]) -> list[list[str]]:
    """Every linear path through a macro body's .if/.else blocks. Assembler bookkeeping (.set, .warning, one-line
    `.ifgt x; .set ...; .endif`) is dropped: it emits no bytes."""
    out: list[list[str]] = [[]]
    i = 0
    while i < len(lines):
        s = lines[i]
        i += 1
        if _IF.match(s) and ".endif" in s or s.startswith((".set ", ".warning", ".error", ".print")):
            continue
        if not _IF.match(s):
            out = [o + [s] for o in out]
            continue
        arms, cur, depth, has_else = [], [], 0, False
        while True:
            t = lines[i]
            i += 1
            if _IF.match(t) and ".endif" not in t:
                depth += 1
            elif t == ".endif" and depth:
                depth -= 1
            elif t == ".endif":
                break
            elif depth == 0 and (t == ".else" or t.startswith(".elseif")):
                arms.append(cur)
                cur, has_else = [], has_else or t == ".else"
                continue
            cur.append(t)
        arms.append(cur)
        if not has_else:
            arms.append([])
        out = [o + b for o in out for arm in arms for b in _branches(arm)]
    return out


def _ptr_param(p: str | None) -> bool:
    # 1.15.2 trainerbattle names its text/script pointers intro_text_a, event_script_b, cannot_battle ...
    return p in S.PTR_PARAMS or bool(p and re.search(r"_text|_script|^cannot_battle$", p))


def _untyped(args):
    return [("ptr" if a == "tptr" else a) for a in args] if isinstance(args, list) else args


def script_cmds(event_inc: str, table_inc: str) -> dict[str, dict]:
    entries = re.findall(r"^\s*script_cmd_table_entry\s+(\w+)\s+ScrCmd_(\w+)", table_inc, re.M)
    index = {c: i for i, (c, _f) in enumerate(entries)}
    cmds: dict[int, tuple[str, object]] = {}
    for macro, (_params, body) in S._parse_macros(event_inc).items():
        first = None
        for lines in _branches(body):
            m = re.fullmatch(r"\.byte (SCR_OP_\w+)", lines[0]) if lines else None
            if not m:
                continue
            op = index[m.group(1)]
            fn = entries[op][1]
            first = op if first is None else first
            name = macro if op == first else (f"{macro}_map" if any(l.startswith("map ") for l in lines) else fn)
            args: object = []
            if fn in SPECIAL:
                name, args = fn, "special"
            else:
                for line in lines[1:]:
                    a = re.fullmatch(r"\.(byte|2byte|4byte)\s+(.*)", line)
                    if a:
                        width = {"byte": 1, "2byte": 2, "4byte": 4}[a.group(1)]
                        p = re.match(r"\\(\w+)", a.group(2).strip())
                        p = p.group(1) if p else None
                        # `\func + ROM_SIZE`: 1.15.2's "requests effects" tag on a native pointer (stripped on read)
                        args.append("tptr" if width == 4 and "ROM_SIZE" in line else
                                    "ptr" if width == 4 and _ptr_param(p) else S._arg_type(width, p))
                    elif re.fullmatch(r"map \\\w+", line):
                        args += ["byte", "byte"]
                    elif re.fullmatch(r"formatwarp .*", line):
                        args += ["byte", "byte", "byte", "half", "half"]   # map(2) warpId x y
                    elif re.fullmatch(r"stringvar .*", line):
                        args.append("byte")
                    else:
                        raise ValueError(f"cannot size macro {macro!r}: {line!r}")
            if op in cmds and cmds[op] != (name, args):
                if cmds[op][1] == args and fn in (name, cmds[op][0]):
                    cmds[op] = (fn, args)   # an alias macro of the same bytes (showplayer = showobjectat)
                    continue
                if _untyped(cmds[op][1]) == _untyped(args) and cmds[op][0] == macro:
                    if "tptr" in args:      # the tagged path of the same macro: the pointer may carry the tag
                        cmds[op] = (name, args)
                    continue                # another path of the same macro
                raise ValueError(f"opcode {op:#04x}: {cmds[op]} / {(name, args)}")
            cmds[op] = (name, args)
    # Table slots no macro emits (e.g. 1.15.2's 0x79 SCR_OP_GIVEMON -> ScrCmd_nop1) are left out, as in 1.9.3.
    return {f"0x{op:02x}": {"name": n, "args": a} for op, (n, a) in sorted(cmds.items())}


# -- whole tree --------------------------------------------------------------------------------------------------

def _git(src: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(src), *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else "unknown"


def generate(src: Path, game: str) -> tuple[str, str, dict, dict[str, dict]]:
    """-> (version "X.Y.Z", tree description, layout, {data name: file dict}) for one source tree."""
    tree = f"{_git(src, 'describe', '--tags')} ({_git(src, 'rev-parse', 'HEAD')}), -D{game}"
    with tempfile.TemporaryDirectory() as tmp:
        p = Probe(src, game, Path(tmp))
        ver = p.values({k: f"EXPANSION_VERSION_{k}" for k in ("MAJOR", "MINOR", "PATCH")})
        version = f"{ver['MAJOR']}.{ver['MINOR']}.{ver['PATCH']}"
        structs = {}
        for key, (st, paths, consts) in STRUCTS.items():
            structs[key] = {"size": p.values({"s": f"sizeof(struct {st})"})["s"], **p.fields(st, paths),
                            **(p.values(consts) if consts else {})}
        mv = p.members("MoveInfo")
        structs["move"]["flags"] = p.fields("MoveInfo", {n: n for n, w in mv.items()
                                                         if w == "1" and not n.startswith("padding")})
        structs["move"]["targets"] = p.enum_values("MoveTarget")
        structs["item"]["pockets"] = p.enum_values("Pocket")
        structs["wild_header"]["time_names"] = p.enum_values("TimeOfDay")
        structs["type_chart"] = {"form": "matrix", **p.values({"types": "NUMBER_OF_MON_TYPES",
                                 "cell_size": "sizeof(uq4_12_t)", "one_x": "UQ_4_12(1.0)"})}
        bag = p.members("Bag")
        slots = p.values({n: f"{_sz('Bag', n)} / sizeof(struct ItemSlot)" for n in bag})
        structs["save_block1"]["bag_pockets"] = {n: {"offset": o, "slots": slots[n]}
                                                 for n, o in p.fields("Bag", {n: n for n in bag}).items()}
        bp = p.members("BattlePokemon")
        structs["battle_pokemon"] = {"size": p.values({"s": "sizeof(struct BattlePokemon)"})["s"],
                                     **p.fields("BattlePokemon", {_snake(n): n for n in bp})}
        structs["volatiles"] = {"size": p.values({"s": "sizeof(struct Volatiles)"})["s"],
                                **p.fields("Volatiles", {n: n for n in p.members("Volatiles")})}
        structs["map_layout"] = map_layout(p, (src / "src/fieldmap.c").read_text())
        structs["fishing"] = fishing_steps((src / "src/fishing.c").read_text())
        # a config switch the tree does not have (upstream has no I_COMBINE_BAG_POCKETS) is left out
        mechanics = p.values({k: n for k, n in MECHANICS.items() if n in p.defines})
        items = set(p.enum("Item"))
        mechanics |= p.values({k: n for k, n in ITEM_MECHANICS.items() if n in items})

        def src_line(path: str) -> str:
            return f"{tree} {path}; generated with: python scripts/gen_engine_data.py <src> --game {game}"

        data = {"script_cmds": {"source": src_line("asm/macros/event.inc + data/script_cmd_table.inc"),
                                "cmds": script_cmds((src / "asm/macros/event.inc").read_text(),
                                                    (src / "data/script_cmd_table.inc").read_text())}}
        op = p.enum_values("BattleScriptOpcode")
        table = (src / "src/battle_script_commands.c").read_text().split("gBattleScriptingCommandsTable[]", 1)[1]
        rows = re.findall(r"^\s*\[(B_SCR_OP_\w+)\]\s*=\s*Cmd_(\w+)", table.split("};", 1)[0], re.M)
        data["battle_script_cmds"] = {"source": src_line("src/battle_script_commands.c gBattleScriptingCommandsTable"
                                                         " (opcodes = enum BattleScriptOpcode)"),
                                      "cmds": {f"0x{op[c]:02X}": n for c, n in sorted(rows, key=lambda r: op[r[0]])}}
        txt = re.findall(r"^#define (B_TXT_\w+)\s", (src / "include/battle_message.h").read_text(), re.M)
        data["battle_string_ids"] = {
            "source": src_line("include/constants/battle_string_ids.h enum StringID (gBattleStringsTable is indexed "
                               "by the id directly)"),
            "ids": p.enum_values("StringID"),
            "placeholders_source": src_line("include/battle_message.h B_TXT_* (the ids after a 0xFD byte, written "
                                            "{B_<name>} in a template without TXT_)"),
            "placeholders": {"B_" + k[len("B_TXT_"):]: v for k, v in p.values({n: n for n in txt}).items()}}
        for name, (key, enum) in ENUM_FILES.items():
            data[name] = {"source": src_line(f"enum {enum}"), key: p.enum_values(enum)}
        # MB_UNUSED_* are left out: a fork fills those slots (a patch only adds keys)
        mbs = dict.fromkeys(re.findall(r"\b(MB_\w+)\b", (src / "include/constants/metatile_behaviors.h").read_text()))
        data["metatile_behaviors"] = {"source": src_line("include/constants/metatile_behaviors.h, MB_UNUSED_* left out"),
                                      "ids": p.values({n: n for n in mbs if not n.startswith("MB_UNUSED")})}
        data["battle_config"] = {"source": src_line("include/config/battle.h B_* generation configs, as generation "
                                                    "numbers (GEN_N + 1); gen_latest is GEN_LATEST's"),
                                 **p.values({"gen_latest": "GEN_LATEST + 1"}),
                                 "configs": p.values({n: f"{n} + 1" for n in BATTLE_CONFIGS}),
                                 "badge_boost_flags": p.values({n: n for n in BADGE_BOOST_FLAGS})}
    layout = {"name": f"pokeemerald-expansion {version}",
              "note": f"Generated from {tree} by scripts/gen_engine_data.py: offsets are struct-relative, decimal, "
                      "compiled from the tree's own headers; a bitfield is [byte, bit, width].",
              "structs": structs, "mechanics": mechanics}
    return version, tree, layout, {k: data[k] for k in sorted(data)}


# the byte after secondaryTileset that says how a layout's tilesets are read: upstream `bool8 isFrlg`, a fork may widen
# it to a version number (H&S `u8 layoutVersion`, enum at include/global.fieldmap.h:59-63)
LAYOUT_VERSION_MEMBERS = ("isFrlg", "layoutVersion")


def map_layout(p: Probe, fieldmap_c: str) -> dict:
    """struct MapLayout offsets, and from src/fieldmap.c: primary metatiles per layout version (GetNumMetatilesInPrimary:
    a ternary on isFrlg or a switch on the version; `primary_metatiles` by version, else `primary_metatiles_default`)
    and the version whose attributes are u32 FRLG ones (ExtractMetatileAttribute's `if`)."""
    mem = p.members("MapLayout")
    ver = next((m for m in LAYOUT_VERSION_MEMBERS if m in mem), None)
    out = {"size": p.values({"s": "sizeof(struct MapLayout)"})["s"],
           **p.fields("MapLayout", {"primary_tileset": "primaryTileset", "secondary_tileset": "secondaryTileset",
                                    **({"version": ver} if ver else {})})}
    fn = lambda name: re.search(rf"^\w[\w ]*\b{name}\([^)]*\)\s*\{{(.*?)^\}}", fieldmap_c, re.S | re.M)  # noqa: E731
    if ver is None or not (body := fn("GetNumMetatilesInPrimary")):
        return out
    b = body.group(1)
    if t := re.search(r"->\w+\s*\?\s*(\w+)\s*:\s*(\w+)", b):           # isFrlg ? FRLG : EMERALD
        cases, default = [("1", t.group(1))], t.group(2)
    else:
        cases = re.findall(r"case\s+(\w+)\s*:\s*return\s+(\w+)\s*;", b)
        default = re.search(r"default\s*:\s*return\s+(\w+)\s*;", b).group(1)
    v = p.values({f"k{i}": k for i, (k, _) in enumerate(cases)} | {f"n{i}": n for i, (_, n) in enumerate(cases)}
                 | {"d": default})
    out["primary_metatiles"] = {str(v[f"k{i}"]): v[f"n{i}"] for i in range(len(cases))}
    out["primary_metatiles_default"] = v["d"]
    if (body := fn("ExtractMetatileAttribute")) and (m := re.search(
            r"if\s*\((\w+)(?:\s*==\s*(\w+))?\)\s*return\s*\(attributes\s*&\s*sMetatileAttrMasks\[", body.group(1))):
        out["u32_attributes_version"] = p.values({"v": m.group(2)})["v"] if m.group(2) else 1
    return out


# src/fishing.c task steps the pipeline reads: the ones that print a message, the two that wait for A on the bite, the last
FISHING_STEPS = ("got_bite", "wait_for_a", "a_press_no_minigame", "mon_on_hook", "not_even_nibble", "got_away", "end_no_mon")


def fishing_steps(fishing_c: str) -> dict:
    """{step: its number in src/fishing.c's unnamed step enum (the index into sFishingStateFuncs)}."""
    names = re.findall(r"FISHING_(\w+)", re.search(r"enum\s*\{\s*(FISHING_INIT\b.*?)\}", fishing_c, re.S).group(1))
    return {s: names.index(s.upper()) for s in FISHING_STEPS}


def _snake(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", name).lower()


def diff(base: dict, new: dict, where: str = "") -> dict:
    """What `new` changes from `base`, key by key. A key the new tree drops cannot be patched: it raises."""
    gone = [k for k in base if k not in new]
    if gone:
        raise ValueError(f"{where or 'top'}: the patched tree drops {gone[:5]} ({len(gone)}); a patch only adds")
    out = {}
    for k, v in new.items():
        b = base.get(k)
        if isinstance(v, dict) and isinstance(b, dict):
            d = diff(b, v, f"{where}.{k}")
            if d:
                out[k] = d
        elif v != b:
            out[k] = v
    return out


def dump(obj: dict) -> str:
    """One entry per line under each top-level key (the style of the 1.9.3 files), so diffs stay readable."""
    lines = []
    for k, v in obj.items():
        if isinstance(v, dict) and v:
            inner = ",\n".join(f"  {json.dumps(a)}: {json.dumps(b)}" for a, b in v.items())
            lines.append(f" {json.dumps(k)}: {{\n{inner}\n }}")
        else:
            lines.append(f" {json.dumps(k)}: {json.dumps(v)}")
    return "{\n" + ",\n".join(lines) + "\n}\n"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("src", type=Path)
    ap.add_argument("--game", default="EMERALD", help="GAME_VERSION as the Makefile sets it (H&S: POKEMON_HNS)")
    ap.add_argument("--base", type=Path, help="upstream tree: write only the differences as engine_patch.json")
    ap.add_argument("--base-game", default="EMERALD")
    ap.add_argument("--out", type=Path, default=ROOT / "pipeline/rom/data")
    a = ap.parse_args(argv)
    version, tree, layout, data = generate(a.src, a.game)
    a.out.mkdir(parents=True, exist_ok=True)
    if a.base is None:
        tag = version.replace(".", "_")
        (a.out / f"layout_expansion_{tag}.json").write_text(dump(layout))
        for name, d in data.items():
            (a.out / f"expansion_{tag}_{name}.json").write_text(dump(d))
        print(f"wrote layout + {len(data)} data files for {version} to {a.out}")
        return
    bversion, btree, blayout, bdata = generate(a.base, a.base_game)
    if bversion != version:
        raise SystemExit(f"base is {bversion}, the tree is {version}")
    strip = lambda d: {k: v for k, v in d.items() if "source" not in k}  # noqa: E731
    patch = {"source": f"{tree} minus the base {btree}; generated with: python scripts/gen_engine_data.py <src> "
                       f"--game {a.game} --base <base src> --out <dir>",
             "engine": f"pokeemerald-expansion {bversion}",   # the base this patch applies to
             "data": {n: d for n in data if (d := diff(strip(bdata[n]), strip(data[n]), n))},
             "structs": diff(blayout["structs"], layout["structs"], "structs"),
             "mechanics": diff(blayout["mechanics"], layout["mechanics"], "mechanics")}
    (a.out / "engine_patch.json").write_text(json.dumps(patch, indent=1) + "\n")
    print(f"wrote {a.out / 'engine_patch.json'}")


if __name__ == "__main__":
    main()
