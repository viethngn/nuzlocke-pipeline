import json
import struct
from types import SimpleNamespace

import pytest

from pipeline.paths import rom_dir
from pipeline.rom import hold_effects as he
from pipeline.rom.extract import items as it
from pipeline.rom.profile import Profile
from pipeline.rom.tables import RomTables
from pipeline.world.rom_image import ROM_BASE, RomImage

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")


def test_hold_effect_names():
    assert he.HOLD_EFFECTS[107] == "PLATE" and he.HOLD_EFFECT_IDS["LEFTOVERS"] == 43
    assert he.HOLD_EFFECT_IDS["CHOICE_BAND"] == 29 and he.HOLD_EFFECT_IDS["FOCUS_SASH"] == 85
    assert he.hold_effect_name(110) == "UNKNOWN_110"


def test_read_item_fields_synthetic():
    buf = bytearray(0x200)
    name = 0x80                                       # name anchor; struct starts 0x14 before
    struct.pack_into("<I", buf, name - 0x14, 4800)    # price
    struct.pack_into("<I", buf, name - 0x0C, ROM_BASE + 0x40)
    buf[name + 0x2A], buf[name + 0x2B], buf[name + 0x2D] = 43, 10, 1
    rom = RomImage.from_bytes(bytes(buf))
    f = {"price": -0x14, "field_use_func": -0x0C, "hold_effect": 0x2A, "hold_param": 0x2B}
    assert it.read_item_fields(rom, ROM_BASE + name, f) == {
        "price": 4800, "field_use_func": ROM_BASE + 0x40, "hold_effect": 43, "hold_param": 10, "pocket": 1}
    assert it.read_item_fields(rom, ROM_BASE + name, None) == {"pocket": 1}   # pocket has a fixed offset


def test_find_field_poison_synthetic():
    script = (b"\x69\x25\xca\x00\x27\x21\x0d\x80\x01\x00\x06\x01\x00\x01\x00\x08"
              b"\x21\x0d\x80\x03\x00\x06\x01\x20\x01\x00\x08\x6b\x02")      # EventScript_FieldPoison
    buf = bytearray(0x200)
    buf[0x81:0x81 + len(script)] = script
    assert it.find_field_poison(RomImage.from_bytes(bytes(buf)))["kind"] == "none"     # Gen 5+: no code loads it
    struct.pack_into("<I", buf, 0x40, ROM_BASE + 0x81)                                 # a code literal pool word
    assert it.find_field_poison(RomImage.from_bytes(bytes(buf)))["kind"] == "steps"
    assert it.find_field_poison(RomImage.from_bytes(bytes(0x100)))["kind"] == "unknown"


def test_tm_moves_read_the_anchored_pocket_offset():
    """is_tm / tm_moves use the pocket offset extract anchored (fields.pocket), not the D-084 prior, when they differ."""
    stride, buf = 0x54, bytearray(0x400)
    for i, (pocket, move) in enumerate(((1, 0), (3, 15), (1, 7))):
        name = 0x20 + i * stride
        buf[name + 0x2E] = pocket                     # this ROM keeps the pocket one byte later than the prior
        struct.pack_into("<H", buf, name + it.ITEM_MOVE_OFF, move)
    rom = RomImage.from_bytes(bytes(buf))
    tables = SimpleNamespace(profile=SimpleNamespace(rom_tables={"items": {
        "addr": ROM_BASE + 0x20, "stride": stride, "count": 3, "fields": {"pocket": 0x2E}}}))
    assert it.tm_moves(rom, tables) == {1: 15} and it.is_tm(rom, tables, 1) and not it.is_tm(rom, tables, 2)


def test_item_entry_and_sources_synthetic():
    raw = {"pocket": 1, "price": 5000, "hold_effect": 43, "hold_param": 10, "battle_usage": 0,
           "field_use": 4, "importance": 0, "fling_power": 10, "field_use_func": ROM_BASE + 0x1234}
    e = it.item_entry(472, "Leftovers", "d", raw, None, [])
    assert e["hold_effect_name"] == "LEFTOVERS" and e["pocket"] == "Items"
    assert e["field_use_func"] == "0x08001234" and "tm_move" not in e
    assert it.item_entry(1, "Tm01", "", {"pocket": 3}, (264, "Focus Punch"), [])["tm_move_name"] == "Focus Punch"
    events = [
        {"type": "shop", "map": "0.0", "map_name": "A", "x": 1, "y": 2, "items": [{"item": 28}, {"item": 1}]},
        {"type": "item_ball", "map": "9.9", "map_name": "Z", "x": 3, "y": 4, "item": 28, "flag": 7, "quantity": 2},
        {"type": "gift_item", "map": "0.0", "map_name": "A", "x": 5, "y": 6, "item": 28, "forbidden": True},
        {"type": "trainer_battle", "map": "0.0", "map_name": "A", "x": 0, "y": 0},
    ]
    areas = {"areas": [{"id": "a", "maps": ["0.0", "0.1"], "first_segment": 2}]}
    src = it.build_sources(events, areas)
    assert [s["type"] for s in src[28]] == ["shop", "item_ball"]
    assert src[28][0]["area_id"] == "a" and src[28][0]["segment"] == 2
    assert src[28][1]["area_id"] is None and src[28][1]["flag"] == 7 and src[28][1]["quantity"] == 2
    assert [s["type"] for s in src[1]] == ["shop"]


def test_find_item_fields_synthetic():
    """The finder locates fields by anchor items, wherever the struct puts them."""
    stride, n = 0x54, 12
    names = ["", "Poké Ball", "Great Ball", "Master Ball", "Potion", "Leftovers", "Choice Band", "Oran Berry",
             "Quick Claw", "Sitrus Berry", "Bicycle", "Old Rod"]
    names += ["Tm01", "Net Ball", "Escape Rope", "Heart Scale", "Macho Brace", "X Attack", "X Defense", "Dire Hit"]
    n = len(names)
    base = 0x100
    buf = bytearray(base + n * stride + 0x40)
    P = {  # name -> (price, pocket, hold, param, importance, field_use, battle, fling, has_effect)
        "Poké Ball": (200, 2, 0, 0, 0, 4, 0, 0, 0), "Great Ball": (600, 2, 0, 0, 0, 4, 0, 0, 0),
        "Master Ball": (0, 2, 0, 0, 0, 4, 0, 0, 0), "Net Ball": (1000, 2, 0, 0, 0, 4, 0, 0, 0),
        "Potion": (200, 1, 0, 0, 0, 1, 1, 30, 1), "Leftovers": (5000, 1, 43, 10, 0, 4, 0, 10, 1),
        "Choice Band": (5000, 1, 29, 0, 0, 4, 0, 10, 1), "Oran Berry": (20, 4, 1, 10, 0, 4, 1, 10, 1),
        "Quick Claw": (8000, 1, 26, 20, 0, 4, 0, 80, 1), "Sitrus Berry": (20, 4, 100, 25, 0, 4, 1, 10, 1),
        "Bicycle": (0, 5, 0, 0, 1, 2, 0, 0, 0), "Old Rod": (0, 5, 0, 0, 1, 2, 0, 0, 0),
        "Tm01": (3000, 3, 0, 0, 0, 4, 0, 0, 0), "Escape Rope": (550, 1, 0, 0, 0, 2, 0, 30, 1),
        "Heart Scale": (100, 1, 0, 0, 0, 4, 0, 30, 0), "Macho Brace": (3000, 1, 24, 0, 0, 4, 0, 60, 1),
        "X Attack": (500, 1, 0, 0, 0, 4, 4, 30, 1), "X Defense": (550, 1, 0, 0, 0, 4, 4, 30, 1),
        "Dire Hit": (650, 1, 0, 0, 0, 4, 6, 30, 1),
    }
    for i, nm in enumerate(names):
        s = base + i * stride            # struct start; the name anchor is s + 0x14
        for j, c in enumerate(nm.encode("ascii", "ignore") if nm != "Poké Ball" else b"Poke Ball"):
            buf[s + 0x14 + j] = c
        if nm not in P:
            continue
        price, pocket, hold, param, imp, fu, bu, fl, eff = P[nm]
        struct.pack_into("<I", buf, s, price)
        if eff:
            struct.pack_into("<I", buf, s + 8, ROM_BASE + 0x20)
        buf[s + 0x14 + 0x2A], buf[s + 0x14 + 0x2B], buf[s + 0x14 + 0x2C] = hold, param, imp
        buf[s + 0x14 + 0x2D], buf[s + 0x14 + 0x2E] = pocket, fu
        buf[s + 0x14 + 0x2F], buf[s + 0x14 + 0x30] = bu, fl
    rom = RomImage.from_bytes(bytes(buf))
    ids = {nm.lower(): i for i, nm in enumerate(names) if nm}
    prof = Profile("t", "s", "pokeemerald", "expansion",
                   rom_tables={"items": {"addr": ROM_BASE + base + 0x14, "stride": stride, "count": n}})
    tables = SimpleNamespace(profile=prof, item_id=lambda nm: ids.get(nm.lower()))
    fields, evidence, problems = it.find_item_fields(rom, tables)
    assert problems == []
    assert fields == {"price": -0x14, "field_use_func": -0x0C, "hold_effect": 0x2A, "hold_param": 0x2B,
                      "importance": 0x2C, "pocket": 0x2D, "field_use": 0x2E, "fling_power": 0x30,
                      "battle_usage": 0x2F}
    assert any("hold_effect" in e for e in evidence)
    # a table missing an anchor item reports it instead of guessing
    ids.pop("leftovers")
    _, _, problems = it.find_item_fields(rom, tables)
    assert any(p.startswith("hold_effect") for p in problems)


# -- Seaglass (skipped without the ROM) -------------------------------------------------

@pytest.fixture(scope="module")
def sea():
    from pipeline.rom.profile import load_profile
    rom = RomImage(ROM_FILE)
    prof = load_profile(SEAGLASS)
    tables = RomTables(rom, prof)
    fields, evidence, problems = it.find_item_fields(rom, tables)
    return rom, prof, tables, fields, problems


@needs_rom
def test_seaglass_anchored_fields(sea):
    rom, prof, t, fields, problems = sea
    assert problems == []
    assert fields["price"] == -0x14 and fields["pocket"] == it.ITEM_POCKET_OFF
    addr, stride, _ = it._items(t)

    def f(name):
        return it.read_item_fields(rom, addr + t.item_id(name) * stride, fields)

    assert f("Poké Ball")["price"] == 200 and f("Potion")["price"] == 200
    assert f("Net Ball")["pocket"] == f("Poké Ball")["pocket"] == 2
    assert he.hold_effect_name(f("Leftovers")["hold_effect"]) == "LEFTOVERS"
    assert he.hold_effect_name(f("Choice Band")["hold_effect"]) == "CHOICE_BAND"
    assert f("X Attack")["battle_usage"] and f("X Attack")["battle_usage"] == f("X Defense")["battle_usage"]
    assert f("Leftovers")["hold_param"] == 10 and f("Quick Claw")["fling_power"] == 80


@needs_rom
def test_seaglass_items_json(sea):
    """Run the step against the checked-in extracted/ data and verify items.json."""
    from pipeline.rom.extract import ExtractCtx
    from pipeline.rom.extract.output import Report, extracted_dir
    rom, prof, t, fields, _ = sea
    d = extracted_dir(SEAGLASS)
    ctx = ExtractCtx(SEAGLASS, rom, prof, RomTables(rom, prof), Report())
    ctx.data["script_events"] = json.loads((d / "script_events.json").read_text())
    ctx.data["areas"] = json.loads((d / "areas.json").read_text())
    data = it.decode_items(ctx, fields, it.build_sources(ctx.data["script_events"], ctx.data["areas"]))
    by = {v["name"]: v for v in data.values()}
    assert by["Net Ball"]["pocket"] == by["Poké Ball"]["pocket"] == "Poké Balls"
    assert by["Leftovers"]["hold_effect_name"] == "LEFTOVERS" and by["Potion"]["price"] == 200
    assert by["Tm01"]["tm_move_name"] == "Focus Punch" and by["Hm03"]["tm_move_name"] == "Surf"
    assert by["Potion"]["sources"], "Potion has at least one source"
    assert all(v["field_use_func"] is None or v["field_use_func"].startswith("0x08") for v in data.values())
    for e in ctx.data["script_events"]:
        if e["type"] == "shop" and not e.get("forbidden"):
            for x in e["items"]:
                assert any(s["type"] == "shop" and s["map"] == e["map"]
                           for s in data[str(x["item"])]["sources"]), (e["map_name"], x)
    for v in data.values():
        for s in v["sources"]:
            assert set(s) >= {"type", "map", "map_name", "area_id", "x", "y", "segment"}
