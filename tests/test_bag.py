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
TBL = 0x02030000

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
            else:   # RAM that holds nothing of ours: zeros with whatever overlaps laid over it
                if not (0x02000000 <= a < 0x02040000 or 0x03000000 <= a < 0x03008000):
                    raise AssertionError(f"unmapped read {a:#x}+{n}")
                buf = bytearray(n)
                for base, data in self.mem.items():
                    lo, hi = max(a, base), min(a + n, base + len(data))
                    if lo < hi:
                        buf[lo - a: hi - a] = data[lo - base: hi - base]
                out.append(bytes(buf))
        return out

    def set_table(self, entries, sb1=SB1, at=TBL):
        self.mem[at] = b"".join(struct.pack("<IBxxx", sb1 + o, n) for o, n in entries)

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
    fake = Fake(bag_bytes(table_zone()))
    fake.set_table(TABLE)
    prof = profile()
    out = found_from(prof)
    out.symbols["sb1.bagPokeBalls"] = Symbol(BALLS_OFF + 24, 4, ["t"])

    def ask(q):
        raise AssertionError("bag step must not ask")

    run_discovery(fake, ask, "expansion", out, only={"bag"}, items=ITEMS_S)
    assert set(out.layouts["Bag"]["pockets"]) == set(POCKETS)


# a bag zone of 13 slots: Items(4) KeyItems(2) Balls(3) TM/HM(2) Berries(2); table order = enum order
TABLE = [(BALLS_OFF, 4), (BALLS_OFF + 4 * 6, 3), (BALLS_OFF + 4 * 9, 2), (BALLS_OFF + 4 * 11, 2),
         (BALLS_OFF + 4 * 4, 2)]


def table_zone():
    z = [E_] * 13
    z[0], z[6] = (13, 3), (1, 5)
    return z


def test_table_gives_every_pocket_exact_and_names_the_rest():
    fake = Fake(bag_bytes(table_zone()))
    fake.set_table(TABLE)
    out = found_from(profile())
    out.symbols["sb1.bagPokeBalls"] = Symbol(BALLS_OFF + 24, 4, ["t"])
    assert step_bag_pockets(fake, out, ITEMS_S)
    pk = out.layouts["Bag"]["pockets"]
    assert out.symbols["gBagPockets"].addr == TBL and out.symbols["gBagPockets"].size == 40
    assert {n: (r["offset"] - BALLS_OFF, r["slots"]) for n, r in pk.items()} == {
        "Items": (0, 4), "Poké Balls": (24, 3), "TM/HM": (36, 2), "Berries": (44, 2), "Key Items": (16, 2)}
    assert pk["Items"]["named_by"] == pk["Poké Balls"]["named_by"] == "contents"
    assert pk["Key Items"]["named_by"] == "enum order" and pk["Key Items"]["unverified"] is True
    assert not pk["Items"]["unverified"]
    prof = profile()
    prof.symbols, prof.layouts = out.symbols, out.layouts
    bag = read_bag(fake, prof, ITEMS_S)
    assert bag["Key Items"] == [] and bag["TM/HM"] == [] and bag["Berries"] == []
    assert bag["Items"] == [{"id": 13, "name": "Potion", "qty": 3}]
    from pipeline.state.bag import pocket_flags
    assert pocket_flags(prof)["Key Items"] and not pocket_flags(prof)["Items"]


def test_a_known_table_needs_only_one_pocket_seen_by_contents():
    # vanilla Emerald after the intro: only Poke Balls in the bag, gBagPockets from the pret symbol file (D-552)
    z = [E_] * 13
    z[6] = (1, 5)
    fake = Fake(bag_bytes(z))
    fake.set_table(TABLE)
    out = found_from(profile())
    out.symbols["sb1.bagPokeBalls"] = Symbol(BALLS_OFF + 24, 4, ["t"])
    out.symbols["gBagPockets"] = Symbol(TBL, 40, ["pret symbols"])
    assert step_bag_pockets(fake, out, ITEMS_S)
    pk = out.layouts["Bag"]["pockets"]
    assert {n: (r["index"], r["offset"] - BALLS_OFF) for n, r in pk.items()} == {
        "Items": (0, 0), "Poké Balls": (1, 24), "TM/HM": (2, 36), "Berries": (3, 44), "Key Items": (4, 16)}
    assert pk["Poké Balls"]["named_by"] == "contents" and pk["Items"]["named_by"] == "enum order"


def test_an_unknown_table_still_needs_two_pockets_seen():
    z = [E_] * 13
    z[6] = (1, 5)
    fake = Fake(bag_bytes(z))
    fake.set_table(TABLE)
    out = found_from(profile())
    out.symbols["sb1.bagPokeBalls"] = Symbol(BALLS_OFF + 24, 4, ["t"])
    assert step_bag_pockets(fake, out, ITEMS_S)
    assert "index" not in out.layouts["Bag"]["pockets"]["Poké Balls"] and "gBagPockets" in out.pending


def test_enum_order_disagreement_leaves_pockets_unnamed():
    table = [TABLE[1], TABLE[0]] + TABLE[2:]            # Balls first: the confirmed entries disagree with the enum
    fake = Fake(bag_bytes(table_zone()))
    fake.set_table(table)
    out = found_from(profile())
    out.symbols["sb1.bagPokeBalls"] = Symbol(BALLS_OFF + 24, 4, ["t"])
    assert step_bag_pockets(fake, out, ITEMS_S)
    pk = out.layouts["Bag"]["pockets"]
    assert set(pk) == {"Items", "Poké Balls", "pocket_2", "pocket_3", "pocket_4"}
    assert pk["pocket_2"]["named_by"] == "unnamed"


def test_table_pointers_reread_when_savebock1_moves():
    fake = Fake(bag_bytes(table_zone()))
    fake.set_table(TABLE)
    out = found_from(profile())
    out.symbols["sb1.bagPokeBalls"] = Symbol(BALLS_OFF + 24, 4, ["t"])
    step_bag_pockets(fake, out, ITEMS_S)
    prof = profile()
    prof.symbols, prof.layouts = out.symbols, out.layouts
    other = 0x02004000
    fake.mem[other] = bag_bytes(table_zone(), size=0x2000)
    fake.mem[PTR1] = struct.pack("<I", other)
    fake.set_table([(o + 8, n) for o, n in TABLE], sb1=other)     # the game rebuilt it, shifted by 8 bytes
    fake.mem[other] = bag_bytes([E_, E_] + table_zone())
    assert read_bag(fake, prof, ITEMS_S)["Items"] == [{"id": 13, "name": "Potion", "qty": 3}]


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
