"""--only battle_script: the yes/no commands from the battle script's command table, the RAM from their handlers."""
import struct

from pipeline.rom.extract.battle_script import find_battle_prompt_facts
from pipeline.world.rom_image import RomImage

BASE = 0x08000000
CURR, COMM, SCRIPTING, K = 0x02000510, 0x02000690, 0x020007E8, 0x1F
OPS = {"yesnobox": 0x67, "yesnoboxlearnmove": 0x5A, "yesnoboxstoplearningmove": 0x5B, "trygivecaughtmonnick": 0xF3}


def _fn(rom: bytearray, at: int, reads: list[tuple[int, int]]) -> None:
    """At offset `at`: push {lr}; per (word, k) `ldr r0,=word; ldrb r1,[r0,#k]`; `ldr r2,=CURR`; pop {pc}; the pool."""
    words = [w for w, _k in reads] + [CURR]
    code = [0xB500]
    n = 1 + 2 * len(reads) + 1 + 1
    pool = (at + 2 * n + 3) & ~3
    for i, (_w, k) in enumerate(reads):
        a = at + 2 * len(code)
        code += [0x4800 | (pool + 4 * i - ((a + 4) & ~3)) // 4, 0x7800 | k << 6 | 0 << 3 | 1]
    a = at + 2 * len(code)
    code += [0x4A00 | (pool + 4 * len(reads) - ((a + 4) & ~3)) // 4, 0xBD00]
    struct.pack_into(f"<{len(code)}H", rom, at, *code)
    struct.pack_into(f"<{len(words)}I", rom, pool, *words)


def _dispatch(rom: bytearray, at: int, table: int) -> None:
    """ldr r2,=CURR; ldr r2,[r2]; ldrb r2,[r2]; ldr r3,=table; lsl r2,#2; ldr r3,[r2,r3]; bx r3; pool at at+16."""
    assert at % 4 == 0
    struct.pack_into("<8H", rom, at, 0x4A03, 0x6812, 0x7812, 0x4B03, 0x0092, 0x58D3, 0x4718, 0)
    struct.pack_into("<2I", rom, at + 16, CURR, table)


def make_rom(tables=1) -> RomImage:
    rom = bytearray(0x10000)
    handlers = {"yesnobox": [(COMM, 0), (COMM, 1)], "trygivecaughtmonnick": [(0x02000509, 0), (COMM, 0), (COMM, 1)],
                "yesnoboxlearnmove": [(0x020005EC, 24), (COMM, 1), (SCRIPTING, K)],
                "yesnoboxstoplearningmove": [(COMM, 1), (SCRIPTING, K), (0x030014B4, K)]}
    at = {}
    for i, (name, reads) in enumerate(handlers.items()):
        at[name] = 0x100 + 0x80 * i
        _fn(rom, at[name], reads)
    struct.pack_into("<H", rom, 0x400, 0x4770)                # bx lr: every other command
    for t in range(tables):
        table = 0x1000 + 0x800 * t
        for op in range(256):
            struct.pack_into("<I", rom, table + 4 * op, BASE + 0x401)
        for name, op in OPS.items():
            struct.pack_into("<I", rom, table + 4 * op, BASE + at[name] + 1)
        _dispatch(rom, 0x600 + 0x20 * t, BASE + table)
    return RomImage.from_bytes(bytes(rom))


def test_the_four_opcodes_and_the_ram_from_the_table_and_handlers():
    got = find_battle_prompt_facts(make_rom())
    assert got["opcodes"] == OPS and got["text_opcodes"] == {"endselectionscript": 0x44}
    assert got["symbols"] == {"gBattlescriptCurrInstr": (CURR, 4), "gBattleCommunication": (COMM, 2),
                              "gBattleScripting.learnMoveState": (SCRIPTING + K, 1)}
    assert got["state"]["yesnobox"] == "gBattleCommunication+0"
    assert got["state"]["yesnoboxstoplearningmove"] == "gBattleScripting.learnMoveState"
    assert got["evidence"]


def test_two_dispatched_tables_find_nothing():
    assert find_battle_prompt_facts(make_rom(tables=2)) is None
