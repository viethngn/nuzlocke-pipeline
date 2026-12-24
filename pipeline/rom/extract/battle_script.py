"""`--only battle_script`: the battle script's yes/no commands and the RAM they keep their state in, read from the ROM.

Expansion 1.9.3 runs battle scripts as `gBattleScriptingCommandsTable[*gBattlescriptCurrInstr]()`
(src/battle_main.c RunBattleScriptCommands: `ldr rA,=gBattlescriptCurrInstr; ldr rA,[rA]; ldrb rA,[rA];
ldr rT,=table; lsl rA,#2; ldr r,[rA,rT]`). The table is found by that dispatch and its opcodes are its slots in the
engine's command order (data/*_battle_script_cmds.json). A yes/no box is up while the current command is one of
PROMPTS and its state byte reads 1 (src/battle_script_commands.c Cmd_yesnobox :7979, Cmd_yesnoboxlearnmove :7556,
Cmd_yesnoboxstoplearningmove :7672, Cmd_trygivecaughtmonnick :15634): gBattleCommunication[0] for yesnobox and
trygivecaughtmonnick, gBattleScripting.learnMoveState for the two learn-move boxes; the cursor is
gBattleCommunication[1]. Both RAM symbols come from the handlers' code: gBattleCommunication is the one word both
communication handlers read a byte of at +0, gBattleScripting (and the learnMoveState offset) the one word + offset
both learn-move handlers read a byte at. The forfeit box (`forfeityesnobox`, a `various` that hands the box to the
controller) leaves the selection script at `endselectionscript` (data/battle_scripts_1.s
BattleScript_AskIfWantsToForfeitMatch): there the text rule decides.
"""
from __future__ import annotations

import re
import struct
import sys
from pathlib import Path

from pipeline.rom.engine import load_engine_data

ROM_BASE = 0x08000000
PROMPTS = ("yesnobox", "yesnoboxlearnmove", "yesnoboxstoplearningmove", "trygivecaughtmonnick")
COMM = ("yesnobox", "trygivecaughtmonnick")              # state in gBattleCommunication[0]
LEARN = ("yesnoboxlearnmove", "yesnoboxstoplearningmove")  # state in gBattleScripting.learnMoveState
TEXT_RULE = ("endselectionscript",)                     # a selection script's question (the forfeit box): text decides
FN_REACH = 0x400        # bytes of a handler scanned for its literal loads and byte reads
CURR, COMM_SYM, LEARN_SYM = "gBattlescriptCurrInstr", "gBattleCommunication", "gBattleScripting.learnMoveState"


def _ram(w: int) -> bool:
    return 0x02000000 <= w < 0x02040000 or 0x03000000 <= w < 0x03008000     # EWRAM, IWRAM


def _thumb_run(rom, t: int, n: int) -> bool:
    """n Thumb code pointers (odd ROM words) from t."""
    return t % 4 == 0 and rom.contains(t, 4 * n) and all(
        (w := rom.u32(t + 4 * i)) & 1 and rom.contains(w & ~1, 2) for i in range(n))


def _dispatches(rom, data: bytes) -> list[tuple[int, int, int]]:
    """(table, instr-pointer word, address) of every `ldr rA,=X; ldr rA,[rA]; ldrb rA,[rA]; ldr rT,=table;
    lsl rA,#2; ldr r,[rA,rT]` in the ROM (and of pokeemerald's form, below)."""
    out = []
    for a in range(8):
        pair = struct.pack("<2H", 0x6800 | a << 3 | a, 0x7800 | a << 3 | a)   # ldr rA,[rA,#0]; ldrb rA,[rA,#0]
        o = data.find(pair)
        while o >= 0:
            if o % 2 == 0 and o >= 2 and o + 10 <= len(data):
                h_x, _, _, h_t, h_lsl, h_ld = struct.unpack_from("<6H", data, o - 2)
                t = h_t >> 8 & 7
                if (h_x >> 11 == 0x09 and h_x >> 8 & 7 == a and h_t >> 11 == 0x09 and t != a
                        and h_lsl == (0x0080 | a << 3 | a) and h_ld >> 9 == 0x2C and {h_ld >> 6 & 7, h_ld >> 3 & 7} == {a, t}):
                    lit_x, lit_t = ((o + 2) & ~3) + (h_x & 0xFF) * 4, ((o + 8) & ~3) + (h_t & 0xFF) * 4
                    if lit_x + 4 <= len(data) and lit_t + 4 <= len(data):
                        out.append((struct.unpack_from("<I", data, lit_t)[0], struct.unpack_from("<I", data, lit_x)[0],
                                    ROM_BASE + o - 2))
            # pret pokeemerald's agbcc build: `ldr rT,=table; ldr rA,=X; ldr [rA]; ldrb; lsl #2; add rD,rA,rT;
            # ldr [rD,#0]` (RunBattleScriptCommands)
            if o % 2 == 0 and o >= 4 and o + 10 <= len(data):
                h_t, h_x, _, _, h_lsl, h_add, h_ld = struct.unpack_from("<7H", data, o - 4)
                t = h_t >> 8 & 7
                if (h_x >> 11 == 0x09 and h_x >> 8 & 7 == a and h_t >> 11 == 0x09 and t != a
                        and h_lsl == (0x0080 | a << 3 | a) and h_add >> 9 == 0x0C
                        and {h_add >> 6 & 7, h_add >> 3 & 7} == {a, t} and h_ld & 0xFFF8 == 0x6800 | (h_add & 7) << 3):
                    lit_x, lit_t = ((o + 2) & ~3) + (h_x & 0xFF) * 4, ((o) & ~3) + (h_t & 0xFF) * 4
                    if lit_x + 4 <= len(data) and lit_t + 4 <= len(data):
                        out.append((struct.unpack_from("<I", data, lit_t)[0], struct.unpack_from("<I", data, lit_x)[0],
                                    ROM_BASE + o - 4))
            o = data.find(pair, o + 1)
    return out


def _handler_reads(rom, fn: int) -> tuple[set[int], set[tuple[int, int]], set[tuple[int, int]]]:
    """(literal words, {(RAM word, k)} of `ldrb rd,[rn,#k]` with rn last loaded from a RAM literal, the same of `strb`)
    of the handler at fn, up to the first `push {.., lr}` after a return (`pop {.., pc}` / `bx`): the next function."""
    # shortcut: registers are followed through literal loads only (any other write forgets them, a call r0-r3);
    # a value moved between registers is lost, so a handler written that way reads as not found; a leaf function
    # (no push) after the handler adds its reads
    regs: dict[int, int | None] = {}
    lits, reads, writes, a, returned = set(), set(), set(), fn, False
    skip: set[int] = set()
    while a < fn + FN_REACH and rom.contains(a, 2):
        if a in skip:
            a += 4
            continue
        h = rom.u16(a)
        if returned and h >> 8 == 0xB5:
            break
        returned = returned or h >> 8 == 0xBD or h & 0xFF87 == 0x4700
        top = h >> 11
        if top == 0x09:                                            # ldr rd, [pc, #imm]
            lit = ((a + 4) & ~3) + (h & 0xFF) * 4
            skip.add(lit)
            w = rom.u32(lit) if rom.contains(lit, 4) else None
            lits.add(w)
            regs[h >> 8 & 7] = w if w is not None and _ram(w) else None
        elif top == 0x0E:                                          # strb rd, [rn, #k]
            w = regs.get(h >> 3 & 7)
            if w is not None:
                writes.add((w, h >> 6 & 31))
        elif top == 0x0F:                                          # ldrb rd, [rn, #k]
            w = regs.get(h >> 3 & 7)
            if w is not None:
                reads.add((w, h >> 6 & 31))
            regs[h & 7] = None
        elif top in (0x1E, 0x1F):                                  # bl / blx halves
            regs.update({r: None for r in range(4)})
        elif top >> 2 == 0b001 and top != 0b00101:                 # mov / add / sub #imm (not cmp)
            regs[h >> 8 & 7] = None
        elif top <= 0x03 or h >> 10 == 0b010000 or top in (0x0D, 0x11) or h >> 9 in (0x2C, 0x2E, 0x2F, 0x2B):
            regs[h & 7] = None                                     # shifts, add/sub, ALU, ldr imm/sp, ldr(b/h/sh) reg
        a += 2
    return lits, reads, writes


def find_battle_prompt_facts(rom, layout=None) -> dict | None:
    """``{"opcodes", "text_opcodes", "state", "symbols": {name: (addr, size)}, "evidence"}`` or None: the table is the
    only one dispatched by a `ldrb [[X]]` read with at least the engine's command count of Thumb pointers, every
    prompt handler's pool holds X, and the two RAM words are each read the way the engine reads them. Layout "vanilla":
    pret pokeemerald's command order (same four handlers and states, src/battle_script_commands.c). `layout` may be
    a profile: its engine's order with the ROM's patch (1.15.2: yesnobox 0x66, ...)."""
    from pipeline.rom.engine import engine_data, engine_version, has_engine_files, profile_engine
    cmds = load_engine_data("battle_script_cmds", layout)["cmds"]
    data_file, engine = engine_data("battle_script_cmds", layout).name, profile_engine(layout)[1]
    version = engine_version(engine) if has_engine_files(engine) else engine
    layout = layout if layout is None or isinstance(layout, str) else getattr(layout, "layout", None)
    op = {name: int(k, 16) for k, name in cmds.items()}
    n = len(cmds)
    data = rom.bytes_at(ROM_BASE, len(rom))
    hits = _dispatches(rom, data)
    found = {(t, x) for t, x, _a in hits if _ram(x) and _thumb_run(rom, t, n)}
    if len(found) != 1:
        return None
    (table, curr), = found
    at = [a for t, x, a in hits if (t, x) == (table, curr)]
    handler = {name: rom.u32(table + 4 * op[name]) & ~1 for name in PROMPTS}
    reads = {name: _handler_reads(rom, fn) for name, fn in handler.items()}
    if any(curr not in lits for lits, _r, _w in reads.values()):
        return None
    comm = {w for w, k in reads[COMM[0]][1] & reads[COMM[1]][1] if k == 0} - {curr}
    if len(comm) != 1 or (next(iter(comm)), 1) not in reads["yesnobox"][1]:
        return None
    comm_w = comm.pop()
    learn = {(w, k) for w, k in reads[LEARN[0]][1] & reads[LEARN[1]][1] if w not in (curr, comm_w)}
    if len(learn) != 1:
        return None
    (scripting, k), = learn
    state = {name: f"{COMM_SYM}+0" for name in COMM} | {name: LEARN_SYM for name in LEARN}
    where = ", ".join(f"0x{a:08X}" for a in sorted(at))
    return {
        "opcodes": {name: op[name] for name in PROMPTS},
        "text_opcodes": {name: op[name] for name in TEXT_RULE},
        "state": state, "cursor": f"{COMM_SYM}+1",
        "symbols": {CURR: (curr, 4), COMM_SYM: (comm_w, 2), LEARN_SYM: (scripting + k, 1)},
        "evidence": [
            f"gBattleScriptingCommandsTable 0x{table:08X}: the only table with >= {n} Thumb pointers dispatched as "
            f"`ldr =X; ldr [X]; ldrb; ldr =table; lsl #2; ldr [rA, rT]` (at {where}); X = {CURR} 0x{curr:08X}",
            f"opcodes = the table slots in the engine's command order (data/{data_file}): "
            + ", ".join(f"{name} 0x{op[name]:02X} -> 0x{handler[name]:08X}" for name in PROMPTS)
            + f"; {TEXT_RULE[0]} 0x{op[TEXT_RULE[0]]:02X} (the forfeit box: text rule); each prompt handler's pool "
              f"holds {CURR}",
            f"{COMM_SYM} 0x{comm_w:08X}: the one RAM word both {COMM[0]} and {COMM[1]} read a byte of at +0 (the "
            f"state), and {COMM[0]} at +1 (the cursor)",
            f"gBattleScripting 0x{scripting:08X}, learnMoveState at +0x{k:X}: the one RAM word and offset both "
            f"{LEARN[0]} and {LEARN[1]} read a byte at",
            f"state 1 = the yes/no input in all four ({'pokeemerald' if layout == 'vanilla' else version} "
            "src/battle_script_commands.c Cmd_yesnobox, "
            "Cmd_yesnoboxlearnmove, Cmd_yesnoboxstoplearningmove, Cmd_trygivecaughtmonnick)"]}


def step_battle_script(ctx) -> None:
    from pipeline.rom.profile import Symbol, load_profile, save_profile

    got = find_battle_prompt_facts(ctx.rom, ctx.profile)
    ctx.report.check("battle prompt commands from the battle script's command table", got is not None,
                     "; ".join(got["evidence"]) if got else "no single command table with the four prompt handlers "
                     "read as the engine reads them: nothing written, the battle yes/no stays on the text rule")
    if got is None:
        return
    syms = {name: Symbol(addr, size, got["evidence"]) for name, (addr, size) in got.pop("symbols").items()}
    fresh = load_profile(ctx.rom_id)        # re-read: other steps or tools may have saved since this run loaded it
    for p in (fresh, ctx.profile):
        p.mechanics["battle_prompts"] = got
        p.symbols.update(syms)
    save_profile(fresh)


def generate_cmds(c_source: str) -> dict:
    """1.9.3 src/battle_script_commands.c's gBattleScriptingCommandsTable (`Cmd_<name>, //0xNN` rows; pret pokeemerald's
    `[B_SCR_OP_<X>] = Cmd_<name>, //0xNN`) -> the data file's {"cmds": {"0xNN": name}}."""
    rows = re.findall(r"^\s+(?:\[\w+\]\s*=\s*)?Cmd_(\w+),\s*//(0x[0-9A-Fa-f]+)", c_source.split("gBattleScriptingCommandsTable[]", 1)[1],
                      re.M)
    assert [int(o, 16) for _n, o in rows] == list(range(len(rows))), "table rows out of order"
    return {"cmds": {f"0x{int(o, 16):02X}": name for name, o in rows}}


if __name__ == "__main__":
    import json
    src = ("pret/pokeemerald acea1ac95db43453ea86dc52b45919f7bbf3ac79 src/battle_script_commands.c "
           "gBattleScriptingCommandsTable (generated with: python -m pipeline.rom.extract.battle_script "
           "battle_script_commands.c vanilla > pipeline/rom/data/pokeemerald_battle_script_cmds.json)") \
        if sys.argv[2:] == ["vanilla"] else ("https://raw.githubusercontent.com/rh-hideout/pokeemerald-expansion/expansion/1.9.3/src/"
           "battle_script_commands.c gBattleScriptingCommandsTable (tag expansion/1.9.3; generated with: python -m "
           "pipeline.rom.extract.battle_script battle_script_commands.c > "
           "pipeline/rom/data/expansion_1_9_3_battle_script_cmds.json)")
    out = generate_cmds(Path(sys.argv[1]).read_text())
    body = ",\n".join(f"  {json.dumps(k)}: {json.dumps(v)}" for k, v in out["cmds"].items())
    print('{\n "source": ' + json.dumps(src) + ',\n "cmds": {\n' + body + "\n }\n}")
