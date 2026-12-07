import struct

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
