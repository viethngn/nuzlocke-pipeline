import struct
from types import SimpleNamespace

import pytest

from pipeline.rom.discover import Found
from pipeline.rom.discover.flags import find_flag_array, find_money, step_flags

SB1, SB2, PTR1, PTR2 = 0x02005000, 0x02008000, 0x03000000, 0x03000004
KEY = 0x9827B342
SIG = {"set": [1000, 0x500 + 318, 0x500 + 535], "clear": [0x500 + 265, 2151, 2152],
       "badge_flags": [2151, 2152]}


def _blob(flags_at=0x300, money_at=0x40, money=3556, size=0x3000):
    b = bytearray(size)
    for n in SIG["set"]:
        b[flags_at + n // 8] |= 1 << (n % 8)
    struct.pack_into("<I", b, money_at, money ^ KEY)
    return b


def test_find_flag_array_unique():
    assert find_flag_array(bytes(_blob()), SIG["set"], SIG["clear"]) == [0x300]


def test_find_flag_array_rejects_wrong_clear():
    b = _blob()
    b[0x300 + 2151 // 8] |= 1 << (2151 % 8)    # a badge bit set -> no match
    assert find_flag_array(bytes(b), SIG["set"], SIG["clear"]) == []


def test_find_money_xor():
    assert find_money(bytes(_blob()), KEY, 3556) == [0x40]
    assert find_money(bytes(_blob()), KEY, 3557) == []


class Fake:
    def __init__(self, blob):
        self.mem = {PTR1: struct.pack("<I", SB1), PTR2: struct.pack("<I", SB2),
                    SB1: bytes(blob), SB2 + 0xAC: struct.pack("<I", KEY)}

    def read(self, a, n):
        for base, d in self.mem.items():
            if base <= a and a + n <= base + len(d):
                return d[a - base : a - base + n]
        raise AssertionError(hex(a))


def _out():
    o = Found()
    o.add("gSaveBlock1Ptr", PTR1, 4, "t")
    o.add("gSaveBlock2Ptr", PTR2, 4, "t")
    o.add("sb2.encryptionKey", 0xAC, 4, "t")
    return o


def test_step_flags_records_symbols_and_badge_flags():
    out = _out()
    assert step_flags(Fake(_blob()), lambda q: "3556", out, SIG) is True
    f, m = out.symbols["sb1.flags"], out.symbols["sb1.money"]
    assert (f.addr, m.addr) == (0x300, 0x40) and f.evidence and m.evidence
    assert out.mechanics["badge_flags"] == [2151, 2152]


def test_step_flags_money_blank_is_pending_but_flags_kept():
    out = _out()
    step_flags(Fake(_blob()), lambda q: "", out, SIG)
    assert "sb1.flags" in out.symbols and "sb1.money" not in out.symbols
    assert "sb1.money" in out.pending


def test_step_flags_ambiguous_flags_pending():
    b = _blob()
    for n in SIG["set"]:                      # a second identical copy
        b[0x700 + n // 8] |= 1 << (n % 8)
    out = _out()
    step_flags(Fake(b), lambda q: "3556", out, SIG)
    assert "sb1.flags" not in out.symbols and "sb1.flags" in out.pending


def test_step_flags_size_covers_the_badge_flags():
    out = _out()
    step_flags(Fake(_blob()), lambda q: "3556", out, {**SIG, "badge_flags": [2151, 2400]})
    assert out.symbols["sb1.flags"].size == 301          # flag 2400 is in byte 300
    out = _out()
    step_flags(Fake(_blob()), lambda q: "3556", out, SIG)
    assert out.symbols["sb1.flags"].size == 300


def test_step_flags_without_signature_skips():
    assert step_flags(Fake(_blob()), lambda q: "1", _out(), None) is False


def test_step_flags_reads_money_after_the_answer():
    """The amount is typed after the flags read: the money is read again then (the player may have earned some)."""
    c = Fake(_blob(money=3000))

    def ask(q):
        c.mem[SB1] = bytes(_blob(money=3556))
        return "3556"

    out = _out()
    step_flags(c, ask, out, SIG)
    assert out.symbols["sb1.money"].addr == 0x40


ITEM_FLAGS = {1039: {"map": "0.0", "item_name": "MAX REVIVE"}, 1040: {"map": "0.0", "item_name": "POKé BALL"}}


def _twice(b, at):
    for n in SIG["set"]:
        b[at + n // 8] |= 1 << (n % 8)
    return b


def _flip(c, at, n):
    b = bytearray(c.mem[SB1])
    b[at + n // 8] |= 1 << (n % 8)
    c.mem[SB1] = bytes(b)


def _tie_run(changes, answer="Poke Ball", earlier=()):
    """Signature matches +0x300 (real) and +0x700; `changes` are (offset, flag) bits turned on during the pickup,
    `earlier` bits the player turned on before standing at the ball (a battle won on the way)."""
    c, out = Fake(_twice(_blob(), 0x700)), _out()

    def ask(q):
        if "Type ready" in q:
            for at, n in earlier:
                _flip(c, at, n)
            return "ready"
        if "pick up that item ball" in q:
            for at, n in changes:
                _flip(c, at, n)
            return answer
        return "3556"
    ok = step_flags(c, ask, out, SIG, ITEM_FLAGS)
    return ok, out


def test_step_flags_breaks_a_signature_tie_by_an_item_pickup():
    ok, out = _tie_run([(0x300, 1040)])
    f = out.symbols["sb1.flags"]
    assert ok and f.addr == 0x300 and "+0x300 (flag 1040)" in f.evidence[0]


def test_step_flags_a_look_alike_flip_without_a_named_match_stays_pending():
    """Review C1: no real pickup, a look-alike bit turns on: the named item is not that ball's, so nothing is kept."""
    ok, out = _tie_run([(0x700, 1039)])
    assert not ok and "sb1.flags" not in out.symbols and "sb1.flags" in out.pending


def test_step_flags_more_than_one_bit_on_is_not_a_pickup():
    """Review I1: walking changes other bytes too; an offset where another bit also turned on is rejected."""
    ok, out = _tie_run([(0x300, 1040), (0x700, 1040), (0x700, 1100)])
    assert ok and out.symbols["sb1.flags"].addr == 0x300


def test_step_flags_tie_stays_pending_when_no_or_skipped_pickup():
    for answer in ("skip", ""):
        ok, out = _tie_run([], answer)
        assert not ok and "sb1.flags" not in out.symbols and "sb1.flags" in out.pending


def test_step_flags_asks_for_no_pickup_without_a_tie():
    asked = []
    step_flags(Fake(_blob()), lambda q: asked.append(q) or "3556", _out(), SIG, ITEM_FLAGS)
    assert not any("item ball" in q for q in asked)


def test_step_flags_a_ball_on_another_map_is_not_the_pickup():
    """With sb1.location known, the flipped ball must lie on the map the player stands on."""
    c, out = Fake(_twice(_blob(), 0x700)), _out()
    out.add("sb1.location", 0x4, 8, "t")
    b = bytearray(c.mem[SB1]); b[4:6] = bytes([3, 1]); c.mem[SB1] = bytes(b)      # map 3.1; the balls are on 0.0

    def ask(q):
        if "Type ready" in q:
            return "ready"
        if "pick up that item ball" in q:
            _flip(c, 0x300, 1040)
            return "Poke Ball"
        return "3556"
    assert not step_flags(c, ask, out, SIG, ITEM_FLAGS) and "sb1.flags" in out.pending


def test_step_flags_bits_set_before_standing_at_the_ball_do_not_count():
    """Live run 3: the before-read came mid-battle and the battle's flag counted as a second bit. The before-read is
    taken at "ready", so a flag set on the way there is not part of the pickup."""
    ok, out = _tie_run([(0x300, 1040)], earlier=[(0x300, 1100)])
    assert ok and out.symbols["sb1.flags"].addr == 0x300


def test_step_flags_skip_at_ready_asks_no_pickup():
    asked = []
    c, out = Fake(_twice(_blob(), 0x700)), _out()
    step_flags(c, lambda q: asked.append(q) or ("skip" if "Type ready" in q else "3556"), out, SIG, ITEM_FLAGS)
    assert not any("pick up that item ball" in q for q in asked) and "sb1.flags" in out.pending


@pytest.mark.parametrize("flags_at, asked, kept", [(0x198C, False, 0x198C), (0x300, True, None)])
def test_step_flags_tie_goes_to_the_layouts_offset_when_it_matches(flags_at, asked, kept):
    """Heart & Soul's SaveBlock1.flags is +0x198C, 304 bytes; a tie without it still asks for a pickup."""
    prof = SimpleNamespace(rom_id="pokemon-hns-79ee6df0", layout="expansion",
                           mechanics={"engine": "pokeemerald-expansion 1.15.2"})
    out, qs = _out(), []
    step_flags(Fake(_twice(_blob(flags_at), 0x700)), lambda q: qs.append(q) or ("skip" if "Type ready" in q else "3556"),
               out, SIG, ITEM_FLAGS, prof)
    assert any("Type ready" in q for q in qs) == asked
    if kept is None:
        assert "sb1.flags" not in out.symbols and "sb1.flags" in out.pending
    else:
        f = out.symbols["sb1.flags"]
        assert (f.addr, f.size) == (kept, 304) and "sb1.flags" not in out.pending
