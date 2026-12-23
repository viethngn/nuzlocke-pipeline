import struct

import pytest

from pipeline.rom.charmap import encode_text
from pipeline.rom.discover import (
    Found, diff_candidates, find_party, find_pointers_to, merge_profile,
    pick_gmain, render_report, step_battle, step_party, step_saveblock1, step_saveblock1,
)
from pipeline.rom.profile import Profile, Symbol
from tests.helpers.mon_builder import build_party_mon

EW = 0x02000000
IW = 0x03000000


def _buf(size=0x1000):
    return bytearray(size)


def test_diff_candidates_step_right():
    a, b = _buf(), _buf()
    struct.pack_into("<H", a, 0x100, 10)
    struct.pack_into("<H", b, 0x100, 11)
    struct.pack_into("<H", a, 0x200, 5)    # changes by 2
    struct.pack_into("<H", b, 0x200, 7)
    struct.pack_into("<H", a, 0x300, 20)   # changes by -1
    struct.pack_into("<H", b, 0x300, 19)
    assert diff_candidates({EW: bytes(a)}, {EW: bytes(b)}, 2, +1) == {EW + 0x100}
    assert diff_candidates({EW: bytes(a)}, {EW: bytes(b)}, 2, -1) == {EW + 0x300}


def test_find_party_with_count_byte():
    d = _buf(0x400)
    d[0x100 - 3] = 2
    d[0x100:0x164] = build_party_mon(layout="expansion", species=300)
    d[0x164:0x1C8] = build_party_mon(layout="expansion", species=301, personality=0x2222)
    assert find_party({EW: bytes(d)}, "expansion") == [EW + 0x100]


def test_find_party_ignores_lone_valid_struct():
    d = _buf(0x400)
    d[0x100 - 3] = 2   # claims two mons, only one is real
    d[0x100:0x164] = build_party_mon(layout="expansion", species=300)
    assert find_party({EW: bytes(d)}, "expansion") == []
    d[0x100 - 3] = 0   # no count byte at all
    assert find_party({EW: bytes(d)}, "expansion") == []


def test_find_pointers_to():
    d = _buf(0x100)
    struct.pack_into("<I", d, 0x10, 0x02005000)
    struct.pack_into("<I", d, 0x20, 0x02005002)
    struct.pack_into("<I", d, 0x30, 0x02006000)
    assert find_pointers_to({IW: bytes(d)}, (0x02005000, 0x02005003)) == [IW + 0x10, IW + 0x20]


class FakeClient:
    def __init__(self, mem: dict[int, bytes]):
        self.mem = mem

    def read_many(self, ranges):
        out = []
        for a, n in ranges:
            for base, data in self.mem.items():
                if base <= a < base + len(data):
                    out.append(data[a - base : a - base + n])
                    break
        return out


def test_saveblock1_pointer_and_pos_offset():
    iw = bytearray(0x8000)
    struct.pack_into("<I", iw, 0x5D8C - 0x0, 0x02005000)
    struct.pack_into("<I", iw, 0x100, 0x02009000)   # decoy pointer to another candidate
    out = Found()
    base = step_saveblock1(FakeClient({IW: bytes(iw)}), [0x02005000], [0x02005002], out)
    assert base == 0x02005000
    assert out.symbols["gSaveBlock1Ptr"].addr == IW + 0x5D8C
    assert out.symbols["sb1.pos"].addr == 0 and out.symbols["gSaveBlock1Ptr"].evidence


def _main(buf, off, cb1, cb2, saved, vblank, counter):
    struct.pack_into("<4I", buf, off, cb1, cb2, saved, vblank)
    struct.pack_into("<I", buf, off + 0x24, counter)


def test_pick_gmain_prefers_vanilla_prior():
    over, bat = bytearray(0x8000), bytearray(0x8000)
    _main(over, 0x22C0, 0, 0x08001001, 0, 0x08003001, 100)
    _main(bat, 0x22C0, 0, 0x08002001, 0, 0x08003001, 400)
    _main(over, 0x1000, 0x08000001, 0x08000011, 0, 0x08000021, 100)
    _main(bat, 0x1000, 0x08000001, 0x08000099, 0, 0x08000021, 400)
    g = pick_gmain({IW: bytes(over)}, {IW: bytes(bat)}, 0x030022C0)
    assert g == (0x030022C0, 0x08001001, 0x08002001)


def test_pick_gmain_rejects_shifted_lookalike():
    # Real gMain at 0x14B4; reading it 4 bytes late (0x14B8) sees callback2/savedCallback/
    # vblank as "callback1/2/vblank" -- the counter check must reject it (seen live on Seaglass).
    over, bat = bytearray(0x8000), bytearray(0x8000)
    _main(over, 0x14B4, 0x08179791, 0x08179791, 0x080AAB05, 0x08179F61, 1000)
    _main(bat, 0x14B4, 0x08081D7D, 0x08080549, 0x080AAB05, 0x08080C81, 1600)
    g = pick_gmain({IW: bytes(over)}, {IW: bytes(bat)}, 0x030022C0)
    assert g == (0x030014B4, 0x08179791, 0x08080549)


def test_merge_keeps_unfound_and_features():
    old = Profile("r", "s", "b", "expansion",
                  symbols={"gMain": Symbol(1, 4, ["x"]), "gEnemyParty": Symbol(2, 4, ["x"])},
                  hack_features={"f": 1})
    new = Profile("r", "s", "b", "expansion", symbols={"gMain": Symbol(9, 4, ["y"])})
    m = merge_profile(old, new)
    assert m.symbols["gMain"].addr == 9 and m.symbols["gEnemyParty"].addr == 2
    assert m.hack_features == {"f": 1}
    rep = render_report(m)
    assert "gObjectEvents | pending (M2)" in rep


class MemClient:
    def __init__(self, mem: dict[int, bytes]):
        self.mem = mem

    def read(self, addr, n):
        for base, data in self.mem.items():
            if base <= addr and addr + n <= base + len(data):
                return data[addr - base : addr - base + n]
        raise AssertionError(hex(addr))


def _answers(*a):
    it = iter(a)
    return lambda prompt: next(it)


def _location_run(before_loc, after_loc, relocate):
    from pipeline.rom.discover import step_location
    old, new = 0x02005000, 0x02007000 if relocate else 0x02005000
    ptr_addr = IW + 0x10

    class C:
        def __init__(self):
            self.warped = False
            self.mem = {old: bytearray(0x100), new: bytearray(0x100)}

        def advance(self, f):
            return 0

        def read(self, addr, n):
            if addr == ptr_addr:
                return struct.pack("<I", new if self.warped else old)
            return bytes(self.mem[addr][:n])

    c = C()
    c.mem[old][4:6] = bytes(before_loc)
    if relocate:
        c.mem[new][4:6] = bytes(after_loc)
    else:
        c.mem[old][4:6] = bytes(before_loc)
    prompts = []

    def ask(q):
        prompts.append(q)
        if len(prompts) == 2:
            c.warped = True
            if not relocate:
                c.mem[old][4:6] = bytes(after_loc)
        return ""

    out = Found()
    out.add("gSaveBlock1Ptr", ptr_addr, 4, "x")
    return step_location(c, ask, out), out, prompts


def test_step_location_relocated_base():
    off, out, prompts = _location_run((0, 5), (1, 9), relocate=True)
    assert off == 4
    assert "relocated 0x02005000 -> 0x02007000" in out.symbols["sb1.location"].evidence[1]
    assert "door" in prompts[0] and len(prompts) == 2


def test_step_location_same_group_only_num_changes():
    off, out, _ = _location_run((0, 5), (0, 9), relocate=False)
    assert off == 4
    assert "did not move" in out.symbols["sb1.location"].evidence[1]


def _sb2_setup(name_bytes, tid, gender=0):
    sb2 = 0x02006000
    iw = bytearray(0x40)
    struct.pack_into("<I", iw, 0x14, sb2)          # gSaveBlock1Ptr at IW+0x10, sb2 ptr at +0x14
    ew = bytearray(0x100)
    ew[0:8] = name_bytes
    ew[8] = gender
    struct.pack_into("<H", ew, 0xA, tid)
    out = Found()
    out.add("gSaveBlock1Ptr", IW + 0x10, 4, "x")
    return MemClient({IW: bytes(iw), sb2: bytes(ew)}), out


def test_step_saveblock2_verifies_name_and_tid():
    from pipeline.rom.charmap import encode_text
    from pipeline.rom.discover import step_saveblock2
    name = encode_text("ASH").ljust(8, b"\xff")[:8]
    c, out = _sb2_setup(name, 12345)
    assert step_saveblock2(c, _answers("ASH", "", "12345"), out) == 0x02006000
    assert out.symbols["gSaveBlock2Ptr"].addr == IW + 0x14
    assert out.symbols["sb2.playerTrainerId"].addr == 0xA
    c, out = _sb2_setup(name, 12345)
    step_saveblock2(c, _answers("ASH", "", ""), out)
    assert "sb2.playerTrainerId" not in out.symbols and "sb2.playerName" in out.symbols
    c, out = _sb2_setup(name, 12345)
    assert step_saveblock2(c, _answers("BOB", ""), out) is None
    assert "gSaveBlock2Ptr" not in out.symbols


def test_step_saveblock2_non_numeric_tid_is_a_blank_answer():
    from pipeline.rom.charmap import encode_text
    from pipeline.rom.discover import step_saveblock2
    name = encode_text("ASH").ljust(8, b"\xff")[:8]
    for bad in ("ID 12345", "0x3039", "70000", "-1"):
        c, out = _sb2_setup(name, 12345)
        assert step_saveblock2(c, _answers("ASH", "", bad), out) == 0x02006000
        assert "sb2.playerTrainerId" not in out.symbols and "sb2.playerName" in out.symbols
    c, out = _sb2_setup(name, 12345)
    step_saveblock2(c, _answers("ASH", "", "12 345"), out)  # spaces stripped
    assert out.symbols["sb2.playerTrainerId"].addr == 0xA


def test_step_saveblock2_records_the_gender_byte_only_when_it_matches():
    from pipeline.rom.charmap import encode_text
    from pipeline.rom.discover import step_saveblock2
    name = encode_text("ASH").ljust(8, b"\xff")[:8]
    for answer, byte, kept in (("girl", 1, True), ("Boy", 0, True), ("girl", 0, False), ("boy", 1, False),
                               ("", 0, False), ("dunno", 1, False)):
        c, out = _sb2_setup(name, 12345, gender=byte)
        step_saveblock2(c, _answers("ASH", answer, ""), out)
        assert ("sb2.playerGender" in out.symbols) is kept, (answer, byte)
        if kept:
            assert (out.symbols["sb2.playerGender"].addr, out.symbols["sb2.playerGender"].size) == (8, 1)


def test_report_marks_battle_flags_pending():
    rep = render_report(Profile("r", "s", "b", "expansion"))
    assert "gBattleTypeFlags | pending" in rep and "trainer battle" in rep


# -- map grid / header / object events ------------------------------------------
from pipeline.rom.discover import (  # noqa: E402
    find_backup_layout, find_map_header, find_object_events, find_player_object,
    step_map, step_objects,
)
from pipeline.world.rom_image import RomImage  # noqa: E402

ROM = 0x08000000


def _rom_with_layout(w, h, at=0x100):
    data = bytearray(0x1000)
    struct.pack_into("<ii", data, at, w, h)
    return RomImage.from_bytes(bytes(data)), ROM + at


def test_find_backup_layout():
    iw = bytearray(0x200)
    struct.pack_into("<iiI", iw, 0x40, 40, 30, EW + 0x5000)
    struct.pack_into("<iiI", iw, 0x80, 10, 30, EW + 0x5000)      # too narrow
    struct.pack_into("<iiI", iw, 0xC0, 40, 30, 0x08000000)       # ptr not in EWRAM
    assert find_backup_layout(bytes(iw), (EW, 0x40000)) == [IW + 0x40]


def test_find_map_header_matches_dims():
    rom, lay = _rom_with_layout(25, 16)
    ew = bytearray(0x400)
    struct.pack_into("<II", ew, 0x100, lay, ROM + 0x800)
    struct.pack_into("<II", ew, 0x200, lay, 0)                   # events ptr not ROM
    assert find_map_header(bytes(ew), rom, 25 + 15, 16 + 14) == [EW + 0x100]
    assert find_map_header(bytes(ew), rom, 30, 30) == []


def _obj(buf, addr_off, x, y, player=True, sprite=0, local=0):
    flags = 1 | ((1 << 16) if player else 0)
    struct.pack_into("<I", buf, addr_off, flags)
    buf[addr_off + 8] = local
    struct.pack_into("<hh", buf, addr_off + 0x10, x + 7, y + 7)
    buf[addr_off + 0x23] = sprite


def test_find_player_object():
    ew = bytearray(0x1000)
    _obj(ew, 0x100, 12, 9)
    _obj(ew, 0x200, 12, 9, player=False)     # same coords, not the player
    _obj(ew, 0x300, 13, 9)                   # player flags, wrong coords
    assert find_player_object(bytes(ew), 12, 9) == [EW + 0x100]


def _clear(buf, off):
    buf[off + 8: off + 11] = b"\xff\xff\xff"


def test_find_object_events_slot_shape():
    ew = bytearray(0x2000)       # zeros before the array are not well-formed
    a = 0x400
    for k in range(16):
        if k != 3:
            _clear(ew, a + k * 0x24)
    _obj(ew, a + 3 * 0x24, 12, 9)
    assert find_object_events(bytes(ew), EW + a + 3 * 0x24) == EW + a


def test_find_object_events_rejects_zero_prefix():
    ew = bytearray(0x2000)
    p = 0x400
    ew[p:p + 4] = b"\xc1\x80\x01\x00"                      # live player flags bytes (LE 0x000180C1)
    ew[p + 8] = 0xFF
    struct.pack_into("<hh", ew, p + 0x10, 19, 16)
    ew[p + 0x24:p + 0x28] = b"\x03\x00\x00\x00"           # live follower flags bytes
    ew[p + 0x24 + 8] = 0xFE
    struct.pack_into("<hh", ew, p + 0x24 + 0x10, 19, 16)
    for k in range(2, 16):
        _clear(ew, p + k * 0x24)
    assert find_object_events(bytes(ew), EW + p) == EW + p


def test_find_object_events_ambiguous_none():
    ew = bytearray(0x2000)
    p = 0x400
    _clear(ew, p - 0x24)       # a cleared slot before the player makes A=P-0x24 valid too
    _obj(ew, p, 12, 9)
    for k in range(1, 16):
        _clear(ew, p + k * 0x24)
    assert find_object_events(bytes(ew), EW + p) is None


class MemClient(FakeClient):
    def read(self, a, n):
        return self.read_many([(a, n)])[0]


def _world():
    rom, lay = _rom_with_layout(25, 16)
    iw, ew = bytearray(0x8000), bytearray(0x40000)
    struct.pack_into("<iiI", iw, 0x5DC0 - 0x0, 40, 30, EW + 0x20000)
    struct.pack_into("<II", ew, 0x37318 - 0, lay, ROM + 0x800)
    a = 0x37350
    for k in range(16):
        _clear(ew, a + k * 0x24)
    ew[a + 2 * 0x24 + 8:a + 2 * 0x24 + 11] = bytes(3)
    ew[a + 3 * 0x24 + 8:a + 3 * 0x24 + 11] = bytes(3)
    _obj(ew, a + 2 * 0x24, 12, 9, sprite=7)
    _obj(ew, a + 3 * 0x24, 12, 10, player=False, local=0xFE)
    return rom, MemClient({EW: bytes(ew), IW: bytes(iw)})


def test_step_map_and_objects_write_symbols_with_evidence():
    rom, c = _world()
    out = Found()
    assert step_map(c, rom, out)
    assert out.symbols["gBackupMapLayout"].addr == IW + 0x5DC0
    assert out.symbols["gMapHeader"].addr == EW + 0x37318
    assert all(out.symbols[n].evidence for n in ("gBackupMapLayout", "gMapHeader"))
    assert "skipped" in out.symbols["gMapHeader"].evidence[0]
    assert step_objects(c, out, (12, 9))
    assert out.symbols["gObjectEvents"].addr == EW + 0x37350
    assert out.symbols["gObjectEvents"].size == 0x240
    assert "gPlayerAvatar" not in out.symbols
    assert "[3]" in out.symbols["gObjectEvents"].evidence[0]   # follower slot noted


def test_step_map_ambiguous_writes_nothing():
    rom, c = _world()
    ew = bytearray(c.mem[EW])
    struct.pack_into("<II", ew, 0x100, ROM + 0x100, ROM + 0x800)   # second header match
    c.mem[EW] = bytes(ew)
    out = Found()
    assert not step_map(c, rom, out)
    assert not out.symbols and set(out.pending) == {"gBackupMapLayout", "gMapHeader"}


def test_merge_profile_keep_verified():
    base = dict(rom_id="r", sha1="s", base="b", layout="expansion", fingerprint={})
    old = Profile(symbols={"a": Symbol(1, 1, ["e"])}, verified=True, **base)
    new = Profile(symbols={"b": Symbol(2, 1, ["e"])}, verified=False, **base)
    assert merge_profile(old, new, keep_verified=True).verified is True
    assert merge_profile(old, new).verified is False


def test_merge_profile_keeps_area_order():
    base = dict(rom_id="r", sha1="s", base="b", layout="expansion", fingerprint={})
    old = Profile(area_order={"order": ["route-101"], "confirmed": False}, **base)
    new = Profile(**base)
    assert merge_profile(old, new).area_order == {"order": ["route-101"], "confirmed": False}


# -- ROMs whose variables are laid out unlike vanilla ---------------------------
@pytest.mark.parametrize("plus4, minus4, typed, found", [
    ("HERO", "ASH", "ASH", -4),       # +4 is another pointer, its text is not the name
    (None, "ASH", "ASH", -4),         # +4 is no pointer at all
    ("ASH", "ASH", "ASH", 4),         # both match: vanilla's place wins
    ("HERO", "MAY", "ASH", None),
    ("", "", "", None),               # a blank answer equals blank text, but names nothing
    (None, None, "ASH", None),
])
def test_step_saveblock2_beside_saveblock1_on_either_side(plus4, minus4, typed, found):
    from pipeline.rom.discover import step_saveblock2
    iw, ew = bytearray(0x40), bytearray(0x200)
    for off, text, at in ((4, plus4, 0), (-4, minus4, 0x100)):
        if text is not None:
            struct.pack_into("<I", iw, 0x10 + off, EW + at)
            ew[at:at + 8] = encode_text(text).ljust(8, b"\xff")[:8]
    out, asked = Found(), []
    out.add("gSaveBlock1Ptr", IW + 0x10, 4, "x")
    got = step_saveblock2(MemClient({IW: bytes(iw), EW: bytes(ew)}),
                          lambda q: asked.append(q) or (typed if "name" in q else ""), out)
    assert sum("name" in q for q in asked) == (0 if plus4 is minus4 is None else 1)
    if found is None:
        assert got is None and "gSaveBlock2Ptr" not in out.symbols and out.pending["gSaveBlock2Ptr"]
    else:
        assert got == EW + (0 if found == 4 else 0x100) and not out.pending
        assert out.symbols["gSaveBlock2Ptr"].addr == IW + 0x10 + found


PARTY, COPY, COUNT, CHANCE = EW + 0x24000, EW + 0x8000, EW + 0x23F00, EW + 0x100


def _mons(n):
    return b"".join(build_party_mon(layout="expansion", species=300 + i, personality=0x1111 * (i + 1))
                    for i in range(n))


def _at(*pairs):
    """A client over EWRAM and IWRAM, zero but for the (address, bytes) pairs."""
    ew = bytearray(0x40000)
    for a, raw in pairs:
        ew[a - EW:a - EW + len(raw)] = raw
    return MemClient({EW: bytes(ew), IW: bytes(0x8000)})


def _code(*fns, literals=()):
    """A ROM with one Thumb function per (named, written) pair: it loads every address and stores a byte to the
    `written` ones; then bare literal words."""
    rom = bytearray(0x200)
    for named, written in fns:
        words = [*named, *written]
        n = 1 + len(words) + len(written) + 1                   # push, ldr per word, strb per written, pop
        pool = (2 * n + 3) & ~3
        code = [0xB500]
        for i in range(len(words)):
            code.append(0x4800 | (i % 6 + 1) << 8 | (pool + 4 * i - (2 * len(code) + 4 & ~3)) // 4)
            if i >= len(named):
                code.append(0x7000 | (i % 6 + 1) << 3)          # strb r0, [rn, #0]
        code.append(0xBD00)
        rom += struct.pack(f"<{n}H", *code).ljust(pool, b"\0") + struct.pack(f"<{len(words)}I", *words)
    return RomImage.from_bytes(bytes(rom) + struct.pack(f"<{len(literals)}I", *literals))


def _party(c, rom, n):
    out, asked = Found(), []

    def ask(q):
        asked.append(q)
        return str(n) if "How many" in q else "y"
    return step_party(c, ask, "expansion", out, rom), out, asked


@pytest.mark.parametrize("n", [1, 6])
def test_step_party_count_at_party_minus_3_needs_no_rom(n):
    c = _at((PARTY - 3, bytes([n])), (PARTY, _mons(n)))
    for rom in (None, _code(literals=[COPY] * 9)):
        got, out, _ = _party(c, rom, n)
        assert got == out.symbols["gPlayerParty"].addr == PARTY and not out.pending
        assert out.symbols["gPlayerPartyCount"].addr == PARTY - 3


@pytest.mark.parametrize("n", [2, 6])
def test_step_party_finds_a_count_kept_elsewhere_by_the_code(n):
    """A copy of the party decodes too but the code hardly names it; CHANCE holds the count's value by chance and is
    written beside the party, by a function that names other RAM as well."""
    c = _at((PARTY, _mons(n)), (COPY, _mons(n)), (COUNT, bytes([n])), (CHANCE, bytes([n])))
    rom = _code(([PARTY], [COUNT]), ([PARTY, IW + 0x40], [CHANCE]), ([PARTY], []), literals=[COPY])
    got, out, _ = _party(c, rom, n)
    assert got == out.symbols["gPlayerParty"].addr == PARTY and not out.pending
    assert out.symbols["gPlayerPartyCount"].addr == COUNT


@pytest.mark.parametrize("rom, why", [
    (None, "needs the ROM"),
    (_code(([PARTY], [COUNT]), literals=[COPY]), "no struct leads"),                          # party: a tie
    (_code(), "no struct leads"),                                                             # party: never named
    (_code(([PARTY], [COUNT]), ([PARTY], [CHANCE])), "no clear count byte"),                  # count: a tie
    (_code(([PARTY], [EW + 0x200])), "no clear count byte"),                                  # count: wrong value
])
def test_step_party_without_a_clear_winner_is_pending(rom, why):
    c = _at((PARTY, _mons(2)), (COPY, _mons(2)), (COUNT, b"\2"), (CHANCE, b"\2"))
    got, out, asked = _party(c, rom, 2)
    assert got is None and not out.symbols and not asked and why in out.pending["gPlayerParty"]


def test_step_battle_takes_the_enemy_party_the_code_names():
    enemy, stale = EW + 0x25000, PARTY + 0x258
    c = _at((PARTY, _mons(2)), (stale, _mons(1)), (enemy, _mons(2)))
    rom = _code(literals=[PARTY] * 9 + [enemy] * 3 + [stale])
    out = Found()
    step_battle(c, lambda q: "", "expansion", PARTY, out, rom)
    assert out.symbols["gEnemyParty"].addr == enemy and "gEnemyParty" not in out.pending
    for party, r in ((None, rom), (PARTY, None), (PARTY, _code(literals=[PARTY] * 9 + [enemy, stale]))):
        out = Found()
        step_battle(c, lambda q: "", "expansion", party, out, r)
        assert "gEnemyParty" not in out.symbols and out.pending["gEnemyParty"]


def _objects(*removed, graphics=0):
    """_world with the numbered slots left as 1.15.2's RemoveObjectEvent does: active and graphicsId cleared, the other
    flags, the localId and the coordinates kept."""
    ew = bytearray(_world()[1].mem[EW])
    for k in removed:
        o = 0x37350 + k * 0x24
        struct.pack_into("<IH", ew, o, 1 << 8, graphics)
        ew[o + 8:o + 11] = bytes([k + 1, 3, 1])
        struct.pack_into("<hh", ew, o + 0x10, 20, 11)
    return ew


def _step_objects(ew):
    out = Found()
    return step_objects(MemClient({EW: bytes(ew)}), out, (12, 9)), out


def test_step_objects_accepts_a_removed_slot_only_without_graphics():
    ok, out = _step_objects(_objects(0, 5))
    assert ok and out.symbols["gObjectEvents"].addr == EW + 0x37350
    ok, out = _step_objects(_objects(5, graphics=7))
    assert not ok and "gObjectEvents" in out.pending


def test_step_objects_settles_several_players_by_the_slot_array():
    ew = _objects()
    _obj(ew, 0x100, 12, 9)                                         # a second player struct, no array around it
    ok, out = _step_objects(ew)
    assert ok and out.symbols["gObjectEvents"].addr == EW + 0x37350
    array = ew[0x37350:0x37350 + 0x240]
    ew[0x1000:0x1000 + 0x240] = array                              # a whole copy: two arrays
    ok, out = _step_objects(ew)
    assert not ok and not out.symbols and "arrays" in out.pending["gObjectEvents"]
    ew = bytearray(0x40000)
    _obj(ew, 0x100, 12, 9)
    _obj(ew, 0x800, 12, 9)                                         # two players, no array
    ok, out = _step_objects(ew)
    assert not ok and not out.symbols and "gObjectEvents" in out.pending


NEAR, REAL = IW + 0x22C0, IW + 0x14B4        # NEAR is vanilla's gMain address


def _battle_client(*mains):
    """(client, ask): each address holds a gMain-shaped struct whose callback2 changes when the battle prompt is answered."""
    over, bat = bytearray(0x8000), bytearray(0x8000)
    for i, a in enumerate(mains):
        _main(over, a - IW, 0, 0x08001001 + 0x100 * i, 0, 0x08003001, 100)
        _main(bat, a - IW, 0, 0x08002001 + 0x100 * i, 0, 0x08003001, 400)
    c = MemClient({EW: bytes(0x40000), IW: bytes(over)})

    def ask(q):
        c.mem[IW] = bytes(bat)
        return ""
    return c, ask


@pytest.mark.parametrize("rom, want", [
    (None, NEAR),                                                   # no ROM: closest to the vanilla address
    (_code(literals=[REAL] * 4 + [NEAR]), REAL),
    (_code(literals=[REAL, NEAR]), None),
    (_code(), None),
])
def test_step_battle_gmain_is_the_match_the_code_names_most(rom, want):
    c, ask = _battle_client(NEAR, REAL)
    out = Found()
    step_battle(c, ask, "expansion", None, out, rom)
    if want is None:
        assert "gMain" not in out.symbols and not out.mode_signatures and "ROM literals" in out.pending["gMain"]
    else:
        i = (NEAR, REAL).index(want)
        assert out.symbols["gMain"].addr == want and "gMain" not in out.pending
        assert out.mode_signatures == {"overworld": 0x08001001 + 0x100 * i, "battle": 0x08002001 + 0x100 * i}


def test_battle_rerun_with_a_weaker_match_keeps_the_recorded_gmain(tmp_path):
    from pipeline.rom.discover import run_discovery
    rom = tmp_path / "t.gba"
    lits = [REAL] * 4 + [NEAR]
    rom.write_bytes(struct.pack(f"<{len(lits)}I", *lits).ljust(0x200, b"\0"))
    sym, sigs = Symbol(REAL, 1084, ["t"]), {"overworld": 0x0800A001, "battle": 0x0800B001}
    prof = Profile(rom_id="t", sha1="", base="x", layout="expansion", symbols={"gMain": sym}, mode_signatures=dict(sigs))
    out = Found(symbols={"gMain": sym}, mode_signatures=dict(sigs))
    c, ask = _battle_client(NEAR)                                   # only the weaker struct matches this time
    run_discovery(c, ask, "expansion", out, rom_path=rom, only={"battle"}, profile=prof)
    assert out.symbols["gMain"].addr == REAL and out.mode_signatures == sigs
    assert f"kept the recorded 0x{REAL:08X}" in out.pending["gMain"]
