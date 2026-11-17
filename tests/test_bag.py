"""Bag pockets: discovery on synthetic SaveBlock1 bytes (pure RAM) and the reader."""

import struct

import pytest

from pipeline.rom.discover import Found, run_discovery
from pipeline.rom.discover.bag import step_bag_pockets
from pipeline.rom.profile import Profile, Symbol
from pipeline.state.bag import POCKETS, decode_slots, find_pockets, read_bag

SB1, SB2 = 0x02000000, 0x02008000
PTR1, PTR2 = 0x03000000, 0x03000004
KEY_OFF, BALLS_OFF = 0xAC, 0x40
KEY = 0xC110

ITEMS = {
    1: {"id": 1, "name": "Poké Ball", "pocket": "Poké Balls"},
    2: {"id": 2, "name": "Great Ball", "pocket": "Poké Balls"},
    13: {"id": 13, "name": "Potion", "pocket": "Items"},
    14: {"id": 14, "name": "Antidote", "pocket": "Items"},
    100: {"id": 100, "name": "Sitrus Berry", "pocket": "Berries"},
    200: {"id": 200, "name": "Old Rod", "pocket": "Key Items"},
    300: {"id": 300, "name": "TM01", "pocket": "TM/HM"},
    301: {"id": 301, "name": "Hm01", "pocket": "TM/HM"},
}
ITEMS_S = {str(k): v for k, v in ITEMS.items()}   # items.json keys are strings


def slot(item, qty, key=KEY):
    return struct.pack("<HH", item, qty ^ key if item else key)


def bag_bytes(slots, key=KEY, size=0x2000):
    """SaveBlock1 bytes with `slots` (list of (item, qty)) from BALLS_OFF - 4*lead."""
    b = bytearray(size)
    for i, (it, q) in enumerate(slots):
        b[BALLS_OFF + 4 * i: BALLS_OFF + 4 * i + 4] = slot(it, q, key)
    return bytes(b)


class Fake:
    def __init__(self, sb1_bytes, key=KEY, sb1=SB1, sb2=SB2):
        self.mem = {PTR1: struct.pack("<I", sb1), PTR2: struct.pack("<I", sb2),
                    sb1: sb1_bytes, sb2: bytes(KEY_OFF) + struct.pack("<I", 0xAB000000 | key)}

    def set_key(self, key, sb1_bytes):
        self.mem[SB2] = bytes(KEY_OFF) + struct.pack("<I", 0xAB000000 | key)
        self.mem[SB1] = sb1_bytes

    def read_many(self, ranges):
        out = []
        for a, n in ranges:
            for base, data in self.mem.items():
                if base <= a and a + n <= base + len(data):
                    out.append(data[a - base: a - base + n])
                    break
            else:
                raise AssertionError(f"unmapped read {a:#x}+{n}")
        return out

    def read(self, a, n):
        return self.read_many([(a, n)])[0]

    def press(self, *a, **k):
        raise AssertionError("bag discovery must not press buttons")

    advance = press


def profile(pockets=None):
    syms = {"gSaveBlock1Ptr": Symbol(PTR1, 4, ["t"]), "gSaveBlock2Ptr": Symbol(PTR2, 4, ["t"]),
            "sb1.bagPokeBalls": Symbol(BALLS_OFF, 4, ["t"]),
            "sb2.encryptionKey": Symbol(KEY_OFF, 4, ["t"])}
    lay = {"Bag": {"balls_pocket": 1}}
    if pockets:
        lay["Bag"]["pockets"] = pockets
    return Profile(rom_id="t", sha1="", base="b", layout="expansion", symbols=syms, layouts=lay)


def found_from(prof):
    return Found(symbols=dict(prof.symbols), layouts={k: dict(v) for k, v in prof.layouts.items()})


E_ = (0, 0)   # an empty slot


def test_slots_decode():
    raw = slot(13, 5) + slot(0, 0) + slot(2, 999)
    assert decode_slots(raw, KEY) == [(13, 5), (0, 0), (2, 999)]


def test_run_of_same_pocket_items_confirmed():
    # Items pocket at the start of the bag zone, balls at the anchor 0x40 (slot 10 of the zone)
    zone = [(13, 3), (14, 2)] + [E_] * 8 + [(1, 5), (2, 7)] + [E_] * 6
    data = bag_bytes([E_] * 0 + zone)
    got = find_pockets(data, KEY, ITEMS, BALLS_OFF)
    assert got["Items"]["offset"] == BALLS_OFF
    assert got["Poké Balls"]["offset"] == BALLS_OFF + 4 * 10
    assert got["Items"]["slots"] == 10          # up to the next confirmed pocket
    assert got["Poké Balls"]["slots"] == 8      # to the end of the zone
    assert "Berries" not in got and "TM/HM" not in got
    assert all(e["evidence"] for e in got.values())


def test_mixed_pocket_run_rejected():
    zone = [(13, 3), (100, 2), (14, 1)] + [E_] * 5 + [(1, 5)] + [E_] * 4
    got = find_pockets(bag_bytes(zone), KEY, ITEMS, BALLS_OFF + 4 * 8)
    assert "Items" not in got and "Berries" not in got
    assert "Poké Balls" in got


def test_empty_pocket_not_discovered():
    zone = [(1, 5)] + [E_] * 4
    fake = Fake(bag_bytes(zone))
    prof = profile()
    out = found_from(prof)
    assert step_bag_pockets(fake, out, ITEMS_S)
    pockets = out.layouts["Bag"]["pockets"]
    assert set(pockets) == {"Poké Balls"}
    assert out.layouts["Bag"]["balls_pocket"] == 1
    prof.layouts = out.layouts
    bag = read_bag(fake, prof, ITEMS_S)
    assert set(bag) == set(POCKETS)
    assert bag["Poké Balls"] == [{"id": 1, "name": "Poké Ball", "qty": 5}]
    for name in POCKETS:
        if name != "Poké Balls":
            assert bag[name] == "not_discovered"


def test_key_items_and_tmhm_quantity_one():
    zone = [(200, 1)] + [E_] * 2 + [(301, 1), (300, 1)] + [E_] * 2 + [(1, 3)] + [E_]
    got = find_pockets(bag_bytes(zone), KEY, ITEMS, BALLS_OFF + 4 * 7)
    assert set(got) == {"Key Items", "TM/HM", "Poké Balls"}


def test_quantity_out_of_range_not_a_zone():
    zone = [(13, 0x7FFF)] + [E_] * 3 + [(1, 5)]       # qty > 999 is not a plausible slot
    got = find_pockets(bag_bytes(zone), KEY, ITEMS, BALLS_OFF + 4 * 4)
    assert "Items" not in got


def test_discovery_needs_no_buttons_and_pending_without_anchor():
    fake = Fake(bag_bytes([(1, 5)] + [E_] * 3))
    out = Found(symbols={})
    assert step_bag_pockets(fake, out, ITEMS_S) is False
    assert "layouts.Bag.pockets" in out.pending


def test_no_item_in_zone_is_pending():
    fake = Fake(bag_bytes([E_] * 4))
    out = found_from(profile())
    assert step_bag_pockets(fake, out, ITEMS_S) is False
    assert "pockets" not in out.layouts["Bag"]


def test_run_discovery_bag_step_never_asks():
    fake = Fake(bag_bytes([(13, 2)] + [E_] * 9 + [(1, 5)] + [E_] * 3))
    prof = profile()
    out = found_from(prof)

    def ask(q):
        raise AssertionError("bag step must not ask")

    run_discovery(fake, ask, "expansion", out, only={"bag"}, items=ITEMS_S)
    assert set(out.layouts["Bag"]["pockets"]) == {"Items", "Poké Balls"}


def test_read_bag_filters_foreign_pocket_items_and_names():
    # the Items region is an upper bound; a Berries item inside it is not reported as an Item
    zone = [(13, 3), (100, 2)] + [E_] * 2 + [(1, 5)] + [E_]
    fake = Fake(bag_bytes(zone))
    prof = profile({"Items": {"offset": BALLS_OFF, "slots": 4, "evidence": ["t"]},
                    "Poké Balls": {"offset": BALLS_OFF + 16, "slots": 2, "evidence": ["t"]}})
    bag = read_bag(fake, prof, ITEMS_S)
    assert bag["Items"] == [{"id": 13, "name": "Potion", "qty": 3}]


def test_key_read_each_call():
    prof = profile({"Poké Balls": {"offset": BALLS_OFF, "slots": 4, "evidence": ["t"]}})
    fake = Fake(bag_bytes([(1, 5)], key=0x1234), key=0x1234)
    assert read_bag(fake, prof, ITEMS_S)["Poké Balls"][0]["qty"] == 5
    fake.set_key(0xBEEF, bag_bytes([(1, 9)], key=0xBEEF))
    assert read_bag(fake, prof, ITEMS_S)["Poké Balls"][0]["qty"] == 9


def test_pointers_read_each_call():
    prof = profile({"Poké Balls": {"offset": BALLS_OFF, "slots": 4, "evidence": ["t"]}})
    fake = Fake(bag_bytes([(1, 5)]))
    read_bag(fake, prof, ITEMS_S)
    other = 0x02004000
    fake.mem[other] = bag_bytes([(2, 8)])
    fake.mem[PTR1] = struct.pack("<I", other)
    assert read_bag(fake, prof, ITEMS_S)["Poké Balls"] == [{"id": 2, "name": "Great Ball", "qty": 8}]


def test_report_renders_nested_pockets():
    from pipeline.rom.discover import render_report

    prof = profile({"Poké Balls": {"offset": BALLS_OFF, "slots": 4, "evidence": ["ev one"]}})
    text = render_report(prof)
    assert "Bag.pockets" not in text and "pockets.Poké Balls: SaveBlock1+0x40, 4 slots (ev one)" in text
