import json
import struct
from pathlib import Path

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.extract.script import (
    CMDS_JSON, Cmd, createmon_extra_len, decode_at, find_std_scripts, generate_cmds,
    load_cmds, script_ptrs, walk,
)
from pipeline.world.rom_image import ROM_BASE, RomImage

CMDS = load_cmds()


def p32(v):
    return struct.pack("<I", v)


def p16(v):
    return struct.pack("<H", v)


def a(off):
    return ROM_BASE + off


def rom_with(*placed, size=0x1000):
    buf = bytearray(size)
    for off, data in placed:
        buf[off:off + len(data)] = data
    return RomImage.from_bytes(bytes(buf))


def test_decode_known_cmds():
    rom = rom_with((0, b"\x29" + p16(0x0102)      # setflag 0x102
                   + b"\x16" + p16(0x4000) + p16(7)  # setvar 0x4000, 7
                   + b"\x05" + p32(a(0x80))        # goto 0x80
                   + b"\x02"))                      # end
    c = decode_at(rom, a(0), CMDS)
    assert (c.name, c.args, c.length) == ("setflag", [0x102], 3)
    c = decode_at(rom, a(3), CMDS)
    assert (c.name, c.args, c.length) == ("setvar", [0x4000, 7], 5)
    c = decode_at(rom, a(8), CMDS)
    assert (c.name, c.args, c.length) == ("goto", [a(0x80)], 5)
    c = decode_at(rom, a(13), CMDS)
    assert (c.name, c.args, c.length) == ("end", [], 1)
    assert isinstance(c, Cmd) and c.addr == a(13) and c.op == 2


def test_decode_unknown_opcode_is_none():
    rom = rom_with((0, b"\xfe"))
    assert decode_at(rom, a(0), CMDS) is None


def test_json_shape_and_source():
    data = json.loads(CMDS_JSON.read_text())
    assert "expansion/1.9.3" in data["source"] and data["source"].startswith("https://")
    assert data["cmds"]["0x5c"] == {"name": "trainerbattle", "args": "special"}
    assert data["cmds"]["0x02"] == {"name": "end", "args": []}
    kinds = {t for v in data["cmds"].values() if v["args"] != "special" for t in v["args"]}
    assert kinds <= {"byte", "half", "word", "ptr", "var"}


def test_generate_matches_committed_json_on_small_input():
    inc = "\t.macro foo a:req, b:req\n\t.byte 0x77\n\t.2byte \\a\n\t.4byte \\b\n\t.endm\n"
    out = generate_cmds(inc)
    assert out["cmds"]["0x77"] == {"name": "foo", "args": ["half", "word"]}


def test_walk_branches_both():
    rom = rom_with(
        (0, b"\x21" + p16(0x4000) + p16(1) + b"\x06\x01" + p32(a(0x40)) + b"\x02"),
        (0x40, b"\x29" + p16(5) + b"\x02"),
    )
    res = walk(rom, a(0), CMDS)
    names = [(c.addr, c.name) for c in res.cmds]
    assert (a(0), "compare_var_to_value") in names
    assert (a(0x40), "setflag") in names          # taken branch
    assert (a(11), "end") in names                # fall-through branch
    assert res.unknown == []


def test_call_returns_and_continues():
    rom = rom_with(
        (0, b"\x04" + p32(a(0x40)) + b"\x29" + p16(9) + b"\x02"),
        (0x40, b"\x2a" + p16(3) + b"\x03"),
    )
    res = walk(rom, a(0), CMDS)
    assert {c.name for c in res.cmds} == {"call", "setflag", "clearflag", "end", "return"}


def test_walk_loop_terminates():
    rom = rom_with((0, b"\x29" + p16(1) + b"\x05" + p32(a(0))))
    res = walk(rom, a(0), CMDS)
    assert [c.name for c in res.cmds] == ["setflag", "goto"]


def test_unknown_opcode_reported():
    rom = rom_with((0, b"\x29" + p16(1) + b"\xfe\x29" + p16(2)))
    res = walk(rom, a(0), CMDS)
    assert res.unknown == [(a(3), 0xFE)]
    assert [c.name for c in res.cmds] == ["setflag"]   # path stopped, setflag at 4 not decoded


def test_trainerbattle_lengths():
    # type -> (pointer count, expected length)
    for t, n in [(0, 2), (1, 3), (2, 3), (3, 1), (4, 3), (5, 2), (6, 4), (7, 3), (8, 4),
                 (9, 2), (10, 2), (11, 2), (12, 2)]:
        ptrs = b"".join(p32(a(0x100 + 4 * i)) for i in range(n))
        rom = rom_with((0, bytes([0x5C, t]) + p16(0x1F3) + p16(0) + ptrs + b"\x02"))
        c = decode_at(rom, a(0), CMDS)
        assert c.name == "trainerbattle"
        assert c.length == 6 + 4 * n, t
        assert c.args[:3] == [t, 0x1F3, 0]
        assert c.args[3:] == [a(0x100 + 4 * i) for i in range(n)]
    # two trainers: no local_id
    rom = rom_with((0, bytes([0x5C, 13]) + p16(10) + p32(a(0x100)) + p16(11) + p32(a(0x104))))
    c = decode_at(rom, a(0), CMDS)
    assert c.length == 14 and c.args == [13, 10, a(0x100), 11, a(0x104)]
    # unknown type byte
    assert decode_at(rom_with((0, bytes([0x5C, 99]) + b"\0" * 20)), a(0), CMDS) is None


def test_trainerbattle_walks_continue_script_and_falls_through():
    rom = rom_with(
        (0, bytes([0x5C, 2]) + p16(5) + p16(0) + p32(a(0x300)) + p32(a(0x304)) + p32(a(0x80))
         + b"\x02"),
        (0x80, b"\x29" + p16(7) + b"\x02"),
    )
    res = walk(rom, a(0), CMDS)
    tb = res.cmds[0]
    assert script_ptrs(tb) == [a(0x80)]
    assert any(c.name == "setflag" and c.addr == a(0x80) for c in res.cmds)
    # text pointers are not walked
    assert not any(c.addr in (a(0x300), a(0x304)) for c in res.cmds)
    assert any(c.name == "end" and c.addr == a(18) for c in res.cmds)  # post-battle fallthrough


def test_callnative_stepped_over():
    rom = rom_with((0, b"\x23" + p32(a(0x500)) + b"\x25" + p16(0x30) + b"\x29" + p16(1) + b"\x02"))
    res = walk(rom, a(0), CMDS)
    assert [c.name for c in res.cmds] == ["callnative", "special", "setflag", "end"]
    assert [(c.name, c.args) for c in res.natives] == [("callnative", [a(0x500)]),
                                                       ("special", [0x30])]


def test_native_extra_skips_createmon_data():
    # callnative ScrCmd_createmon ; side 0 slot 6 species 25 level 5 flags 0b11 + 2 u16 ; end
    data = (b"\x23" + p32(a(0x500)) + b"\x00\x06" + p16(25) + p16(5) + p32(0b11) + p16(1) + p16(2)
            + b"\x02")
    rom = rom_with((0, data))
    assert createmon_extra_len(rom, a(5)) == 14
    res = walk(rom, a(0), CMDS, native_extra={a(0x500): createmon_extra_len})
    assert [c.name for c in res.cmds] == ["callnative", "end"]
    assert res.cmds[0].length == 5 + 14


def test_std_scripts_followed():
    rom = rom_with(
        (0, b"\x09\x01\x02"),                       # callstd 1; end
        (0x100, p32(a(0x200)) + p32(a(0x210))),     # std table
        (0x210, b"\x29" + p16(4) + b"\x03"),
    )
    res = walk(rom, a(0), CMDS, std_table=a(0x100))
    assert any(c.name == "setflag" and c.addr == a(0x210) for c in res.cmds)
    res2 = walk(rom, a(0), CMDS)  # without a table callstd is just stepped over
    assert not any(c.name == "setflag" for c in res2.cmds)


def test_dynmultichoice_length():
    body = (b"\xe3" + p16(1) + p16(2) + b"\x00\x04\x00" + p16(0) + b"\x00" + b"\x02"
            + p32(a(0x300)) + p32(a(0x310)))
    c = decode_at(rom_with((0, body)), a(0), CMDS)
    assert c.length == 12 + 8 and c.args[-2:] == [a(0x300), a(0x310)]


def test_find_std_scripts_absent_in_synthetic_rom():
    assert find_std_scripts(rom_with((0, b"\x02"), size=0x400)) is None


# -- real ROM --------------------------------------------------------------------------

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_GLOB = sorted((Path(__file__).resolve().parents[1] / "roms" / SEAGLASS / "rom").glob("*.gba"))
ABS_GLOB = sorted(Path("/Users/viethnguyen/Documents/pet_projects/nuzlocke-pipeline/roms/"
                       + SEAGLASS + "/rom").glob("*.gba"))
needs_rom = pytest.mark.skipif(not (ROM_GLOB or ABS_GLOB), reason="Seaglass ROM not present")


@needs_rom
def test_find_std_scripts_real_rom():
    rom = RomImage((ROM_GLOB or ABS_GLOB)[0])
    entry = find_std_scripts(rom)
    assert entry is not None
    assert entry["count"] >= 9 and entry["evidence"]
    table = int(entry["addr"], 16)
    # every std script decodes cleanly to an end/return with no unknown opcodes
    for i in range(entry["count"]):
        res = walk(rom, rom.u32(table + 4 * i), CMDS, std_table=table)
        assert res.unknown == [], (i, res.unknown)
        assert any(c.name in ("return", "end") for c in res.cmds)


def test_find_std_scripts_vanilla_table_matches_default():
    roms = sorted((Path(__file__).resolve().parents[1] / "roms" / "emerald-us-f3ae0881" / "rom").glob("*.gba"))
    if not roms:
        pytest.skip("vanilla Emerald ROM not present")
    from pipeline.rom.engine import engine_data
    rom = RomImage(roms[0])
    vanilla = load_cmds(engine_data("script_cmds", "vanilla"))
    assert find_std_scripts(rom, vanilla) == find_std_scripts(rom) is not None


def test_static_missing_finds_real_command_after_decoy_opcode_byte():
    from pipeline.rom.engine import engine_data
    from pipeline.rom.extract.scan import static_missing
    real = b"\xB6" + p16(0x10) + b"\x05" + p16(0)          # setwildbattle species 0x10, level 5, no item
    tail = b"\x29" + p16(0x0100) + b"\xB7"                 # setflag, dowildbattle
    decoy = b"\xB6\x00\x00\x05"                            # false match: its bytes 0-5 would swallow `real`'s opcode
    rom = rom_with((0x100, decoy + real + tail))
    assert static_missing(rom, load_cmds(engine_data("script_cmds", "vanilla")), set(), 0x200) == [(a(0x104), 0x10, 5)]
