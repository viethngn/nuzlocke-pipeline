"""Event-script (Gen 3 bytecode) decoder and walker, pokeemerald-expansion 1.9.3 opcodes (vanilla pokeemerald's
with `load_cmds(cmds_json("vanilla"))`).

The opcode table (`data/expansion_1_9_3_script_cmds.json`) is generated from
`asm/macros/event.inc` at the pinned tag by `generate_cmds` (run this module with the
path of a downloaded event.inc to regenerate; for pokeemerald add the path of `data/script_cmd_table.inc`,
whose SCR_OP_* order gives the opcodes, -> `data/pokeemerald_script_cmds.json`). The decoder never guesses: an opcode
that is not in the table stops that path and is reported as `(addr, op)`.

Byte-level notes (see D-notes in the Task 4 report):
  * `giveitem`/`finditem`/`msgbox` are macros over `setorcopyvar`/`loadword` + `callstd`.
  * `givemon`/`createmon` are `callnative ScrCmd_createmon` followed by inline data, `setspeakername` (1.15.2) one
    followed by the name's pointer: `cmds_for` puts both natives of the profile in the table, and `decode_at` steps
    over the data (`walk(native_extra=...)` does it for a table without them).
"""

from __future__ import annotations

import json
import re
import sys
import weakref
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from pipeline.world.rom_image import ROM_BASE, RomError, RomImage

CMDS_JSON = Path(__file__).resolve().parents[1] / "data" / "expansion_1_9_3_script_cmds.json"
SOURCE_URL = ("https://raw.githubusercontent.com/rh-hideout/pokeemerald-expansion/"
              "expansion/1.9.3/asm/macros/event.inc")
GENERATOR = ("curl -sfL " + SOURCE_URL + " -o event.inc && "
             "python -m pipeline.rom.extract.script event.inc > "
             "pipeline/rom/data/expansion_1_9_3_script_cmds.json")

WIDTH_TYPE = {1: "byte", 2: "half", 4: "word"}
PTR_PARAMS = {"destination", "text", "movements", "products", "func", "ptr", "ptr1", "ptr2",
              "source", "name", "pointer", "argv"}
VAR_PARAMS = {"var", "var1", "var2", "output", "destination", "source"}

# Macros whose bodies branch on .ifb / .if and so cannot be sized mechanically.
# (opcode, name, args). Verified by hand against event.inc 1.9.3.
OVERRIDES: dict[int, tuple[str, object]] = {
    0x4F: ("applymovement", ["half", "ptr"]),
    0x50: ("applymovement_map", ["half", "ptr", "byte", "byte"]),
    0x51: ("waitmovement", ["half"]),
    0x52: ("waitmovement_map", ["half", "byte", "byte"]),
    0x53: ("removeobject", ["half"]),
    0x54: ("removeobject_map", ["half", "byte", "byte"]),
    0x55: ("addobject", ["half"]),
    0x56: ("addobject_map", ["half", "byte", "byte"]),
    0x5C: ("trainerbattle", "special"),
    0xE3: ("dynmultichoice", "special"),
}

# pret pokeemerald (acea1ac) event.inc: these macros start with a `.if` warning block or emit an implicit waitstate,
# so they are sized by hand too (byte layout per macro: setvar/copyvar 2+2, special 2, specialvar 2+2, waitstate 0,
# move/turnrotatingtileobjects 2 / 0 before the separate waitmovement command). No dynmultichoice (table ends at 0xE2).
VANILLA_OVERRIDES: dict[int, tuple[str, object]] = {k: v for k, v in OVERRIDES.items() if k != 0xE3} | {
    0x16: ("setvar", ["var", "half"]),
    0x19: ("copyvar", ["var", "var"]),
    0x25: ("special", ["half"]),
    0x26: ("specialvar", ["var", "half"]),
    0x27: ("waitstate", []),
    0xD3: ("moverotatingtileobjects", ["half"]),
    0xD4: ("turnrotatingtileobjects", []),
}
VANILLA_SOURCE = ("pret/pokeemerald acea1ac95db43453ea86dc52b45919f7bbf3ac79 asm/macros/event.inc + "
                  "data/script_cmd_table.inc (generated with: python -m pipeline.rom.extract.script event.inc "
                  "script_cmd_table.inc > pipeline/rom/data/pokeemerald_script_cmds.json)")

# trainerbattle: type -> (number of 4-byte pointers, indexes of those that are scripts).
# From the `trainerbattle` macro in event.inc (the pointer comments say text / event script).
TRAINER_BATTLE_PTRS: dict[int, tuple[int, tuple[int, ...]]] = {
    0: (2, ()),            # SINGLE: intro, defeat
    1: (3, (2,)),          # CONTINUE_SCRIPT_NO_MUSIC: intro, defeat, script
    2: (3, (2,)),          # CONTINUE_SCRIPT
    3: (1, ()),            # SINGLE_NO_INTRO_TEXT: defeat
    4: (3, ()),            # DOUBLE: intro, defeat, not_enough
    5: (2, ()),            # REMATCH
    6: (4, (3,)),          # CONTINUE_SCRIPT_DOUBLE
    7: (3, ()),            # REMATCH_DOUBLE
    8: (4, (3,)),          # CONTINUE_SCRIPT_DOUBLE_NO_MUSIC
    9: (2, ()),            # PYRAMID
    10: (2, ()),           # SET_TRAINER_A
    11: (2, ()),           # SET_TRAINER_B
    12: (2, ()),           # HILL
}
TB_TWO_TRAINERS = 13       # type byte, trainer_a u16, lose_a ptr, trainer_b u16, lose_b ptr (no local_id)

FLOW_STOP = {"end", "return", "endram", "returnram"}


@dataclass
class Cmd:
    addr: int
    op: int
    name: str
    args: list[int]
    length: int


@dataclass
class WalkResult:
    cmds: list[Cmd] = field(default_factory=list)
    unknown: list[tuple[int, int]] = field(default_factory=list)
    natives: list[Cmd] = field(default_factory=list)


# -- table generation ------------------------------------------------------------------

def _parse_macros(text: str) -> dict[str, tuple[list[str], list[str]]]:
    macros: dict[str, tuple[list[str], list[str]]] = {}
    cur = None
    for line in text.split("\n"):
        s = line.split("@")[0].strip()
        m = re.match(r"\.macro\s+(\w+)\s*(.*)", s)
        if m:
            cur = m.group(1)
            params = [p.split(":")[0].split("=")[0].strip()
                      for p in re.split(r"[,\s]+", m.group(2)) if p.strip()]
            macros[cur] = (params, [])
            continue
        if s == ".endm":
            cur = None
        elif cur and s:
            macros[cur][1].append(s)
    return macros


def _arg_type(width: int, param: str | None) -> str:
    if width == 4:
        return "ptr" if param in PTR_PARAMS else "word"
    if width == 2 and param in VAR_PARAMS:
        return "var"
    return WIDTH_TYPE[width]


def generate_cmds(event_inc: str, table_inc: str | None = None) -> dict:
    """Build the opcode table from the text of event.inc. Returns the JSON-ready dict. With `table_inc` (pokeemerald's
    script_cmd_table.inc) the macros' `.byte SCR_OP_*` become the table index, and of two macros on one opcode
    (showplayer = showobjectat) the one named like the table's ScrCmd_ function is kept."""
    overrides, canon = OVERRIDES, {}
    if table_inc is not None:
        entries = re.findall(r"^\s*script_cmd_table_entry\s+(\w+)\s+ScrCmd_(\w+)", table_inc, re.M)
        canon = {i: fn for i, (_c, fn) in enumerate(entries)}
        index = {c: i for i, (c, _fn) in enumerate(entries)}
        event_inc = re.sub(r"\.byte (SCR_OP_\w+)", lambda m: f".byte {index[m.group(1)]:#04x}", event_inc)
        overrides = VANILLA_OVERRIDES
    macros = _parse_macros(event_inc)
    cmds: dict[int, tuple[str, object]] = {}
    for name, (_params, body) in macros.items():
        if not body or not re.fullmatch(r"\.byte 0x[0-9a-fA-F]+", body[0]):
            continue
        op = int(body[0].split()[1], 16)
        if op in overrides:
            continue
        args: list[str] = []
        ok = True
        for line in body[1:]:
            m = re.fullmatch(r"\.(byte|2byte|4byte)\s+(.*)", line)
            if m:
                width = {"byte": 1, "2byte": 2, "4byte": 4}[m.group(1)]
                p = re.fullmatch(r"\\(\w+)", m.group(2).strip())
                args.append(_arg_type(width, p.group(1) if p else None))
            elif re.fullmatch(r"map \\\w+", line):
                args += ["byte", "byte"]
            elif re.fullmatch(r"formatwarp .*", line):
                args += ["byte", "byte", "byte", "half", "half"]   # map(2) warpId x y
            elif re.fullmatch(r"stringvar .*", line):
                args.append("byte")
            else:
                ok = False
        if not ok:
            raise ValueError(f"cannot size macro {name!r}: {body}")
        if op in cmds:
            if canon and args == cmds[op][1] and canon[op] in (name, cmds[op][0]):
                cmds[op] = (canon[op], args)   # an alias macro of the same bytes
                continue
            raise ValueError(f"duplicate opcode {op:#04x}: {cmds[op][0]} / {name}")
        cmds[op] = (name, args)
    for op, (name, args) in overrides.items():
        cmds[op] = (name, args)
    if canon and set(cmds) != set(canon):
        raise ValueError(f"opcodes without a macro / past the table: {sorted(set(canon) ^ set(cmds))}")
    return {
        "source": VANILLA_SOURCE if canon else SOURCE_URL + "  (tag expansion/1.9.3; generated with: " + GENERATOR + ")",
        "cmds": {f"0x{op:02x}": {"name": n, "args": a} for op, (n, a) in sorted(cmds.items())},
    }


def cmds_for(profile) -> dict[int, dict]:
    """The opcode table of the profile's engine with its ROM's patch (layout "vanilla" -> pret pokeemerald's)."""
    from pipeline.rom.engine import load_engine_data
    from pipeline.rom.tables import _addr
    d = load_engine_data("script_cmds", profile if hasattr(profile, "layout") else None)
    cmds = {int(k, 16): v for k, v in d["cmds"].items()}
    rt = getattr(profile, "rom_tables", None) or {}
    inline = {_addr(rt[k]["addr"]): v for k, v in INLINE_NATIVES.items() if k in rt}
    if inline:
        cmds[CALLNATIVE] = {**cmds[CALLNATIVE], "inline": inline}
    return cmds


def load_cmds(path: Path = CMDS_JSON) -> dict[int, dict]:
    data = json.loads(Path(path).read_text())
    return {int(k, 16): v for k, v in data["cmds"].items()}


# -- decoding --------------------------------------------------------------------------

_WIDTH = {"byte": 1, "half": 2, "var": 2, "word": 4, "ptr": 4, "tptr": 4}
# "tptr": a native pointer that may carry 1.15.2's +ROM_SIZE "requests effects" tag (asm/macros/event.inc callnative)
ROM_SIZE_TAG = 0x02000000


def untag(p: int) -> int:
    """A ROM pointer without 1.15.2's +ROM_SIZE tag (0x0A...... -> 0x08......)."""
    return p - ROM_SIZE_TAG if ROM_BASE + ROM_SIZE_TAG <= p < ROM_BASE + 2 * ROM_SIZE_TAG else p


def _read(rom: RomImage, addr: int, width: int) -> int:
    return {1: rom.u8, 2: rom.u16, 4: rom.u32}[width](addr)


TB_FIXED_ARGS = 14   # 1.15.2's fixed 41-byte trainerbattle: flags, localIdA, trainerA, introA, defeatA, eventA,
#                     localIdB, trainerB, introB, defeatB, eventB, victory, cannotBattle, rivalBattleFlags


def tb_trainers(cmd: Cmd) -> list[int]:
    """The trainer ids a trainerbattle fights: 1.15.2's fixed form (trainer B when not TRAINER_NONE 0), else 1.9.3's
    by type (TWO_TRAINERS: two)."""
    if len(cmd.args) == TB_FIXED_ARGS:
        return [cmd.args[2]] + ([cmd.args[7]] if cmd.args[7] else [])
    return [cmd.args[1], cmd.args[3]] if cmd.args[0] == TB_TWO_TRAINERS else [cmd.args[1]]


def script_ptrs(cmd: Cmd) -> list[int]:
    """Pointers in `cmd` that point at event scripts (only trainerbattle carries any)."""
    if cmd.name != "trainerbattle":
        return []
    if len(cmd.args) == TB_FIXED_ARGS:     # eventA, eventB (NULL when none)
        return [p for p in (cmd.args[5], cmd.args[10]) if p]
    t = cmd.args[0]
    if t in TRAINER_BATTLE_PTRS:
        _n, script_idx = TRAINER_BATTLE_PTRS[t]
        return [cmd.args[3 + i] for i in script_idx]
    return []


def decode_at(rom: RomImage, addr: int, cmds: dict[int, dict]) -> Cmd | None:
    """Decode one command. None means unknown opcode (or one that runs off the ROM)."""
    try:
        op = rom.u8(addr)
        spec = cmds.get(op)
        if spec is None:
            return None
        name, argspec = spec["name"], spec["args"]
        if argspec == "special":
            return _decode_special(rom, addr, op, name)
        args: list[int] = []
        pos = addr + 1
        for t in argspec:
            w = _WIDTH[t]
            v = _read(rom, pos, w)
            args.append(untag(v) if t == "tptr" else v)
            pos += w
        if args and args[0] in spec.get("inline", ()):
            own, extra = spec["inline"][args[0]]
            if own:
                name, args = own, [rom.u32(pos)]
            pos += extra(rom, pos)
        return Cmd(addr, op, name, args, pos - addr)
    except RomError:
        return None


def _decode_special(rom: RomImage, addr: int, op: int, name: str) -> Cmd | None:
    if name == "trainerbattle":
        t = rom.u8(addr + 1)
        if t == TB_TWO_TRAINERS:
            args = [t, rom.u16(addr + 2), rom.u32(addr + 4), rom.u16(addr + 8), rom.u32(addr + 10)]
            return Cmd(addr, op, name, args, 14)
        if t not in TRAINER_BATTLE_PTRS:
            return None
        n = TRAINER_BATTLE_PTRS[t][0]
        args = [t, rom.u16(addr + 2), rom.u16(addr + 4)]
        args += [rom.u32(addr + 6 + 4 * i) for i in range(n)]
        return Cmd(addr, op, name, args, 6 + 4 * n)
    if name == "dynmultichoice":
        # op left:2 top:2 ignoreB:1 maxBeforeScroll:1 shouldSort:1 initial:2 callbacks:1 count:1 ptr*count
        a = addr + 1
        args = [rom.u16(a), rom.u16(a + 2), rom.u8(a + 4), rom.u8(a + 5), rom.u8(a + 6),
                rom.u16(a + 7), rom.u8(a + 9)]
        count = rom.u8(a + 10)
        args.append(count)
        args += [rom.u32(a + 11 + 4 * i) for i in range(count)]
        return Cmd(addr, op, name, args, 12 + 4 * count)
    return None


def createmon_extra_len(rom: RomImage, addr: int) -> int:
    """Length of the inline data that follows `callnative ScrCmd_createmon` (givemon/createmon).

    Layout: side:1 slot:1 species:2 level:2 flags:4, then one u16 per set bit of flags (24 bits; 1.15.2 adds bit 24,
    dmaxLevel, and always sets the nature and gender bits 2 and 4: asm/macros/event.inc givemon).
    `addr` is the first byte after the 5-byte callnative command.
    """
    flags = rom.u32(addr + 6)
    return 10 + 2 * bin(flags & 0x1FFFFFF).count("1")


CALLNATIVE = 0x23
# profile.rom_tables key of a native that reads data after its callnative -> (the name its Cmd gets, args [the pointer];
# None: it stays a callnative, args [native]), the data's length)
# stat_boost_native: ScrCmd_settotemboost (asm/macros/event.inc), u16 battler then a u16 stage per stat (BOOST_KEYS order);
# wild_moves_native: twice u16 species, u8 level, u16 item, u16 moves[4]
INLINE_NATIVES = {"createmon_native": (None, createmon_extra_len),
                  "speakername_native": ("setspeakername", lambda _rom, _addr: 4),
                  "stat_boost_native": (None, lambda _rom, _addr: 16),
                  "wild_moves_native": (None, lambda _rom, _addr: 26)}


# -- walking ---------------------------------------------------------------------------

_caches: "weakref.WeakKeyDictionary[RomImage, dict]" = weakref.WeakKeyDictionary()


def _valid_ptr(rom: RomImage, p: int) -> bool:
    return ROM_BASE <= p < ROM_BASE + len(rom)


def walk(rom: RomImage, entry: int, cmds: dict[int, dict], std_table: int | None = None,
         native_extra: dict[int, Callable[[RomImage, int], int]] | None = None) -> WalkResult:
    """Walk every path reachable from `entry`.

    Follows goto/call/goto_if/call_if (both branches), gotostd/callstd (and `_if` forms)
    through the std-script table at `std_table`, and every script pointer a trainerbattle
    carries. Stops a path at end/return/unknown opcode. `special`/`callnative` are stepped
    over and also returned in `natives`. The v* (relative-address) commands are stepped
    over, not followed. `native_extra` maps a native function pointer to a function
    `(rom, addr_after_callnative) -> extra_byte_count` for natives followed by inline data
    (ScrCmd_createmon); that data is included in the callnative's `length`.
    Results are cached per ROM by entry (and std_table / table identities).
    """
    cache = _caches.setdefault(rom, {})
    key = (entry, std_table, id(cmds), id(native_extra))
    if key in cache:
        return cache[key]

    res = WalkResult()
    visited: set[int] = set()
    stack = [entry]

    def push(p: int) -> None:
        if _valid_ptr(rom, p) and p not in visited:
            stack.append(p)

    def push_std(idx: int) -> None:
        if std_table is None:
            return
        try:
            push(rom.u32(std_table + 4 * idx))
        except RomError:
            pass

    while stack:
        pc = stack.pop()
        while _valid_ptr(rom, pc) and pc not in visited:
            visited.add(pc)
            cmd = decode_at(rom, pc, cmds)
            if cmd is None:
                try:
                    res.unknown.append((pc, rom.u8(pc)))
                except RomError:
                    pass
                break
            if cmd.name == "callnative" and native_extra:
                fn = native_extra.get(cmd.args[0])
                if fn is not None:
                    try:
                        cmd.length += fn(rom, pc + cmd.length)
                    except RomError:
                        res.unknown.append((pc, cmd.op))
                        break
            res.cmds.append(cmd)
            n = cmd.name
            if n in ("special", "specialvar", "callnative", "gotonative"):
                res.natives.append(cmd)
            if n in FLOW_STOP:
                break
            if n == "goto":
                push(cmd.args[0])
                break
            if n in ("call", "call_if", "goto_if"):
                push(cmd.args[-1])   # branch target; execution also falls through
            elif n == "gotostd":
                push_std(cmd.args[0])
                break
            elif n == "callstd":
                push_std(cmd.args[0])
            elif n in ("gotostd_if", "callstd_if"):
                push_std(cmd.args[1])
            elif n == "trainerbattle":
                for p in script_ptrs(cmd):
                    push(p)
            pc += cmd.length
    cache[key] = res
    return res


# -- std-script table anchor -----------------------------------------------------------

# gStdScripts (event_scripts.s, 11 entries): entries 2..5 are the std msgbox scripts, whose
# bodies are the same on every pokeemerald-based build. Matched by decoded command names.
_STD_SIGNATURE = {
    2: ["lock", "faceplayer", "message", "waitmessage", "waitbuttonpress", "release", "return"],
    3: ["lockall", "message", "waitmessage", "waitbuttonpress", "releaseall", "return"],
    4: ["message", "waitmessage", "waitbuttonpress", "return"],
    5: ["message", "waitmessage", "yesnobox", "return"],
}
_STD_COUNT = 11
# 1.15.2 (data/event_scripts.s gStdScripts, data/scripts/std_msgbox.inc:10-18): 13 entries; Std_MsgboxSign sets and
# clears FLAG_SAFE_FOLLOWER_MOVEMENT around its body
STD_1_15 = (13, _STD_SIGNATURE | {3: ["setflag", "lockall", "message", "waitmessage", "waitbuttonpress",
                                      "releaseall", "clearflag", "return"]})


def find_std_scripts(rom: RomImage, cmds: dict[int, dict] | None = None,
                     shape: tuple[int, dict] = (_STD_COUNT, _STD_SIGNATURE)) -> dict | None:
    """Locate gStdScripts (`shape` = (entry count, signatures)) by the shape of its msgbox entries (indexes 2-5).

    Returns a rom_tables-style entry `{"addr", "count", "evidence"}` or None. Not registered
    anywhere here; the caller stores it.
    """
    import struct

    cmds = cmds or load_cmds()
    n = len(rom) // 4
    words = struct.unpack(f"<{n}I", rom.bytes_at(ROM_BASE, n * 4))
    lim = ROM_BASE + len(rom)

    def names(p: int) -> list[str]:
        return [c.name for c in walk(rom, p, cmds).cmds]

    count, signature = shape
    lock = next(op for op, v in cmds.items() if v["name"] == "lock")
    for i in range(n - count):
        w = words[i + 2]
        if not (ROM_BASE <= w < lim) or rom.u8(w) != lock:
            continue
        if not all(ROM_BASE <= words[i + k] < lim for k in range(count)):
            continue
        if all(names(words[i + k]) == sig for k, sig in signature.items()):
            addr = ROM_BASE + 4 * i
            return {"addr": f"0x{addr:08X}", "count": count,
                    "evidence": [f"{count} script pointers at {addr:#010x}; entries 2-5 decode "
                                 f"to the std msgbox NPC/Sign/Default/YesNo scripts"]}
    return None


if __name__ == "__main__":
    out = generate_cmds(Path(sys.argv[1]).read_text(), Path(sys.argv[2]).read_text() if len(sys.argv) > 2 else None)
    body = ",\n".join(f"  {json.dumps(k)}: {json.dumps(v)}" for k, v in out["cmds"].items())
    print('{\n "source": ' + json.dumps(out["source"]) + ',\n "cmds": {\n' + body + "\n }\n}")
