import struct
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from pipeline.paths import rom_dir
from pipeline.rom.charmap import encode_text
from pipeline.rom.profile import Profile, from_dict, to_dict
from pipeline.rom.tables import (
    GEN9_TYPE_CHART, RomTables, TYPE_NAMES, find_name_table, find_pointer_table,
    find_type_chart,
)
from pipeline.world.rom_image import ROM_BASE, RomImage

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"


def _img(size=0x4000):
    return bytearray(size)


def _name(buf, off, s, field_len=None):
    b = encode_text(s)
    buf[off:off + len(b)] = b
    # pad bytes stay 0x00, like a C char[] initialiser


def _profile(**tables):
    return Profile("t", "sha", "pokeemerald", "expansion", rom_tables=tables)


# -- finders (synthetic) ---------------------------------------------------------------

def test_find_name_table_stride():
    buf = _img()
    _name(buf, 0x400 + 0x2C, "BULBASAUR")
    _name(buf, 0x400 + 0xD0 + 0x2C, "IVYSAUR")
    # decoy: IVYSAUR at a distance that is not a multiple of 4
    _name(buf, 0x900, "BULBASAUR")
    _name(buf, 0x900 + 0x33, "IVYSAUR")
    rom = RomImage.from_bytes(bytes(buf))
    # the decoy pair has a bad stride, so the real pair is the only answer
    buf2 = bytearray(buf)
    buf2[0x900:0x900 + 10] = bytes(10)
    rom2 = RomImage.from_bytes(bytes(buf2))
    assert find_name_table(rom2, "BULBASAUR", "IVYSAUR", 13) == (ROM_BASE + 0x42C, 0xD0)
    assert find_name_table(rom, "BULBASAUR", "IVYSAUR", 13) == (ROM_BASE + 0x42C, 0xD0)
    assert find_name_table(rom, "BULBASAUR", "CHARMANDER", 13) is None


def test_find_name_table_title_case():
    buf = _img()
    _name(buf, 0x400, "Stench")
    _name(buf, 0x41C, "Drizzle")
    rom = RomImage.from_bytes(bytes(buf))
    assert find_name_table(rom, "STENCH", "DRIZZLE", 17) == (ROM_BASE + 0x400, 0x1C)


def test_find_pointer_table():
    buf = _img()
    strings = {"POUND": 0x100, "KARATE CHOP": 0x120, "DOUBLE SLAP": 0x140}
    for s, off in strings.items():
        buf[off - 1] = 0xFF                      # string pool: previous string terminator
        _name(buf, off, s)
    _name(buf, 0x180, "GROUND POUND")            # contains POUND, must not match
    # pointer table at 0x800, stride 0x38
    for i, off in enumerate(strings.values()):
        struct.pack_into("<I", buf, 0x800 + 0x38 * i, ROM_BASE + off)
    # decoy pointer to the embedded POUND at a lone location
    struct.pack_into("<I", buf, 0xC00, ROM_BASE + 0x180 + 7)
    rom = RomImage.from_bytes(bytes(buf))
    assert find_pointer_table(rom, "POUND", "KARATE CHOP", "DOUBLE SLAP") == (ROM_BASE + 0x800, 0x38)
    assert find_pointer_table(rom, "POUND", "KARATE CHOP", "TACKLE") is None     # third check fails


# -- decoding (synthetic) --------------------------------------------------------------

def _move_rom(entries: dict[int, bytes], stride=0x38, base=0x400):
    buf = _img()
    for mid, e in entries.items():
        buf[base + mid * stride:base + mid * stride + len(e)] = e
    return buf


def _move_entry(name_ptr, effect=1, bf1=0, bf2=0, pp=0, w1=0, w2=0, addl=0):
    e = bytearray(0x38)
    struct.pack_into("<IIHHHB", e, 0, name_ptr, 0, effect, bf1, bf2, pp)
    struct.pack_into("<II", e, 0x14, w1, w2)
    struct.pack_into("<I", e, 0x24, addl)
    return bytes(e)


def _tables_for_moves(buf):
    return RomTables(RomImage.from_bytes(bytes(buf)),
                     _profile(moves={"addr": f"0x{ROM_BASE + 0x400:08X}", "stride": 0x38, "count": 4}))


def test_move_id_by_name():
    buf = _img()
    _name(buf, 0x100, "POUND")
    _name(buf, 0x120, "SURF")
    buf[0x400 + 0x38:0x400 + 0x70] = _move_entry(ROM_BASE + 0x100)
    buf[0x400 + 0x70:0x400 + 0xA8] = _move_entry(ROM_BASE + 0x120)
    t = _tables_for_moves(buf)
    assert t.move_id("Pound") == 1 and t.move_id("surf") == 2 and t.move_id("Nope") is None


def test_move_bitfields_decode():
    buf = _img()
    _name(buf, 0x100, "POUND")
    bf1 = 1 | (0 << 5) | (40 << 7)
    bf2 = 100 | (0 << 7)
    buf[0x400 + 0x38:0x400 + 0x38 + 0x38] = _move_entry(ROM_BASE + 0x100, 1, bf1, bf2, 35)
    m = _tables_for_moves(buf).move(1)
    assert (m.name, m.type, m.category, m.power, m.accuracy, m.pp) == ("Pound", 1, 0, 40, 100, 35)
    assert m.effect == 1 and m.effect_name == "EFFECT_HIT"
    bf1 = 12 | (1 << 5) | (90 << 7)              # Water, Special, 90
    buf[0x400 + 0x70:0x400 + 0x70 + 0x38] = _move_entry(ROM_BASE + 0x100, 1, bf1, 100 | (5 << 7), 15)
    m = _tables_for_moves(buf).move(2)
    assert (m.type, m.category, m.power, m.target) == (12, 1, 90, 5)


def test_move_flags_and_priority():
    buf = _img()
    _name(buf, 0x100, "QUICK ATTACK")
    w1 = 1 | (2 << 11) | (1 << 15) | (1 << 20) | (1 << 22) | (1 << 25) | (1 << 29) | (1 << 31)
    w2 = (1 << 0) | (1 << 2) | (1 << 12) | (1 << 13)
    buf[0x438:0x470] = _move_entry(ROM_BASE + 0x100, w1=w1, w2=w2)
    m = _tables_for_moves(buf).move(1)
    assert m.priority == 1 and m.strike_count == 2 and m.crit_stage == 1
    assert m.flags == {"contact", "magic_coat", "punching", "sound", "powder",
                       "dance", "slicing", "thaws_user", "ignores_substitute"}
    buf[0x438:0x470] = _move_entry(ROM_BASE + 0x100, w1=0xF)      # s4 -1
    assert _tables_for_moves(buf).move(1).priority == -1
    buf[0x438:0x470] = _move_entry(ROM_BASE + 0x100, w2=0b1111 << 7)
    assert _tables_for_moves(buf).move(1).flags == {"damages_underground", "damages_underwater", "damages_airborne",
                                                     "damages_airborne_double"}


def test_additional_effects_decode():
    buf = _img()
    _name(buf, 0x100, "EMBER")
    buf[0x200:0x208] = struct.pack("<HBB", 3, 0, 10) + struct.pack("<HBB", 9, 1, 30)
    buf[0x438:0x470] = _move_entry(ROM_BASE + 0x100, w1=2 << 18, addl=ROM_BASE + 0x200)
    m = _tables_for_moves(buf).move(1)
    assert m.secondary == [{"effect": 3, "chance": 10, "self": False},
                           {"effect": 9, "chance": 30, "self": True}]
    buf[0x438:0x470] = _move_entry(ROM_BASE + 0x100)
    assert _tables_for_moves(buf).move(1).secondary == []
    buf[0x200:0x204] = struct.pack("<HBB", 0, 0, 100)                 # effect 0 with a chance: no effect, skipped
    buf[0x438:0x470] = _move_entry(ROM_BASE + 0x100, w1=1 << 18, addl=ROM_BASE + 0x200)
    assert _tables_for_moves(buf).move(1).secondary == []


def test_species_ability_item_decode():
    buf = _img()
    e = 0x400 + 0xD0                              # species id 1
    buf[e:e + 6] = bytes([45, 49, 49, 45, 65, 65])
    buf[e + 6:e + 9] = bytes([13, 4, 45])
    buf[e + 0x12] = 31
    struct.pack_into("<HHH", buf, e + 0x18, 65, 0, 34)
    _name(buf, e + 0x2C, "Bulbasaur")
    _name(buf, 0x1000 + 0x1C, "STENCH")
    _name(buf, 0x1800 + 0x54, "POKé BALL")
    t = RomTables(RomImage.from_bytes(bytes(buf)), _profile(
        species={"addr": f"0x{ROM_BASE + 0x400:08X}", "stride": 0xD0, "count": 2},
        abilities={"addr": f"0x{ROM_BASE + 0x1000:08X}", "stride": 0x1C, "count": 2},
        items={"addr": f"0x{ROM_BASE + 0x1800:08X}", "stride": 0x54, "count": 2}))
    s = t.species(1)
    assert (s.name, s.types, s.catch_rate, s.gender_ratio) == ("Bulbasaur", (13, 4), 45, 31)
    assert s.base == {"hp": 45, "atk": 49, "def": 49, "spe": 45, "spa": 65, "spd": 65}
    assert s.abilities == (65, 0, 34)
    assert t.ability(1).name == "Stench"
    assert t.item(1).name == "Poké Ball" and t.item_id("poké ball") == 1 and t.item_id("nope") is None


def _learn_rom():
    """Species id 1 at 0x400 (stride 0xD0) with learnset @+0x8C and evolutions @+0x98."""
    buf = _img()
    e = 0x400 + 0xD0
    struct.pack_into("<I", buf, e + 0x8C, ROM_BASE + 0x1000)
    struct.pack_into("<I", buf, e + 0x98, ROM_BASE + 0x1100)
    for i, (m, lv) in enumerate([(10, 1), (45, 1), (52, 6)]):
        struct.pack_into("<HH", buf, 0x1000 + 4 * i, m, lv)
    struct.pack_into("<HH", buf, 0x100C, 0xFFFF, 0)
    struct.pack_into("<HHHH", buf, 0x1100, 4, 16, 2, 0)
    struct.pack_into("<HHHH", buf, 0x1108, 7, 20, 3, 0)
    struct.pack_into("<HHHH", buf, 0x1110, 0xFFFF, 0, 0, 0)
    # species 2 has no evolutions: terminator first
    e2 = 0x400 + 2 * 0xD0
    struct.pack_into("<I", buf, e2 + 0x8C, ROM_BASE + 0x1000)
    struct.pack_into("<I", buf, e2 + 0x98, ROM_BASE + 0x1110)
    return RomTables(RomImage.from_bytes(bytes(buf)), _profile(
        species={"addr": f"0x{ROM_BASE + 0x400:08X}", "stride": 0xD0, "count": 3,
                 "fields": {"levelUpLearnset": 0x8C, "evolutions": 0x98}}))


def test_learnset_and_evolutions_decode():
    t = _learn_rom()
    assert t.learnset(1) == [(1, 10), (1, 45), (6, 52)]
    assert t.evolutions(1) == [{"method": 4, "param": 16, "target": 2},
                               {"method": 7, "param": 20, "target": 3}]
    assert t.evolutions(2) == []


def test_evolutions_skip_evo_none_and_name_late_methods():
    """Seaglass raw entries: Primeape 47 (Annihilape), Stantler 47, Dunsparce 43/44, Alolan Rattata EVO_NONE."""
    from pipeline.rom.evo_methods import method_name
    buf = _img()
    e = 0x400 + 0xD0
    struct.pack_into("<I", buf, e + 0x98, ROM_BASE + 0x1100)
    struct.pack_into("<HHHH", buf, 0x1100, 0xFFFE, 0, 1476, 0)          # Alolan Rattata -> "Raticate"
    struct.pack_into("<HHHH", buf, 0x1108, 0xFFFF, 0, 0, 0)
    t = RomTables(RomImage.from_bytes(bytes(buf)), _profile(
        species={"addr": f"0x{ROM_BASE + 0x400:08X}", "stride": 0xD0, "count": 2, "fields": {"evolutions": 0x98}}))
    assert t.evolutions(1) == []
    assert method_name(47) == "USE_MOVE_TWENTY_TIMES"
    assert (method_name(43), method_name(44)) == ("MOVE_TWO_SEGMENT", "MOVE_THREE_SEGMENT")
    assert method_name(4) == "LEVEL" and method_name(24) == "FRIENDSHIP_MOVE_TYPE"


def test_learnset_needs_recorded_offsets():
    buf = _img()
    t = RomTables(RomImage.from_bytes(bytes(buf)), _profile(
        species={"addr": f"0x{ROM_BASE + 0x400:08X}", "stride": 0xD0, "count": 3}))
    with pytest.raises(Exception, match="nuz tables"):
        t.learnset(1)


def _chart_bytes(chart):
    return b"".join(struct.pack("<21I", *r) for r in chart)


def test_find_type_chart():
    buf = _img(0x4000)
    chart = [list(r) for r in GEN9_TYPE_CHART]
    chart[8][9] = 0x0800                          # hack edit: Ghost -> Steel resisted
    chart[17][19] = 0x1000                        # Dragon -> Fairy no longer immune
    blob = _chart_bytes(chart)
    buf[0x1002:0x1002 + len(blob)] = blob
    rom = RomImage.from_bytes(bytes(buf))
    assert find_type_chart(rom) == ROM_BASE + 0x1002
    t = RomTables(rom, _profile(type_chart={"addr": f"0x{ROM_BASE + 0x1002:08X}", "stride": 84, "count": 21}))
    assert t.type_chart()["Normal"]["Ghost"] == 0 and t.type_chart()["Fighting"]["Normal"] == 2.0
    diff = {(c["attacker"], c["defender"]): (c["rom"], c["gen9"]) for c in t.type_chart_diff_vs_gen9()}
    assert diff == {("Ghost", "Steel"): (0.5, 1.0), ("Dragon", "Fairy"): (1.0, 0.0)}
    # wrecked in too many rows, or lacking the Normal->Ghost immunity: not a chart
    for r in range(3, 12):
        chart[r] = [0x1800] * 21
    buf[0x1002:0x1002 + len(blob)] = _chart_bytes(chart)
    assert find_type_chart(RomImage.from_bytes(bytes(buf))) is None


def test_profile_rom_tables_roundtrip():
    p = _profile(species={"addr": "0x08001000", "stride": 208, "count": 3, "evidence": ["x"]})
    assert from_dict(to_dict(p)).rom_tables == p.rom_tables
    d = to_dict(p)
    del d["rom_tables"]                            # old profiles must still load
    assert from_dict(d).rom_tables == {}


def test_type_names():
    assert TYPE_NAMES[1] == "Normal" and TYPE_NAMES[9] == "Steel" and TYPE_NAMES[19] == "Fairy"


# -- Seaglass (skipped without the ROM) -------------------------------------------------

needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")


@pytest.fixture(scope="module")
def sea():
    from pipeline.rom.tables import discover_tables
    rom = RomImage(ROM_FILE)
    return rom, RomTables(rom, _profile(**discover_tables(rom)))


@needs_rom
def test_seaglass_tables_anchor(sea):
    rom, t = sea
    m = t.move(1)
    assert (m.name, m.type, m.category, m.power, m.pp) == ("Pound", 1, 0, 40, 35)
    s = t.species(1)
    assert s.name == "Bulbasaur" and s.types == (13, 4)
    tor = t.species(255)
    assert tor.name == "Torchic" and 11 in tor.types
    assert t.ability(1).name == "Stench" and t.ability(2).name == "Drizzle"
    assert t.ability(3).name == "Speed Boost"
    assert t.item_id("Poké Ball") == 1 and t.item(2).name == "Great Ball"


@needs_rom
def test_seaglass_type_changes(sea):
    _, t = sea
    by_name = {t.species(i).name: t.species(i) for i in range(1, 15)}
    by_name |= {n: s for n, s in ((t.species(i).name, t.species(i)) for i in (9, 12))}
    assert set(t.species(9).types) == {12, 9}      # Blastoise: Water/Steel
    assert set(t.species(12).types) == {7, 15}     # Butterfree: Bug/Psychic


@needs_rom
def test_seaglass_move_extras(sea):
    _, t = sea
    by = {t.move(i).name: t.move(i) for i in (14, 33, 45, 52, 79, 86, 98)}
    qa = by["Quick Attack"]
    assert qa.priority == 1 and "contact" in qa.flags
    assert [(s["effect"], s["chance"]) for s in by["Ember"].secondary] == [(3, 10)]
    assert "powder" in by["Sleep Powder"].flags
    assert "sound" in by["Growl"].flags
    assert "contact" in by["Tackle"].flags
    assert by["Thunder Wave"].effect_name == "EFFECT_PARALYZE"
    assert t.species(1).gender_ratio == 127         # Seaglass starters are 50/50 (vanilla 31)
    assert t.species(32).gender_ratio == 0 and t.species(29).gender_ratio == 254   # Nidoran M / F


@needs_rom
def test_seaglass_type_chart(sea):
    rom, t = sea
    assert find_type_chart(rom) is not None
    chart = t.type_chart()
    assert chart["Normal"]["Ghost"] == 0 and chart["Fighting"]["Normal"] == 2.0
    print("type chart diff vs Gen 9:", t.type_chart_diff_vs_gen9())


@needs_rom
def test_learnset_and_evolution_anchors(sea):
    from pipeline.rom.tables import discover_tables
    rom, _ = sea
    found = discover_tables(rom)
    assert found["species"]["fields"] == {"levelUpLearnset": 0x8C, "evolutions": 0x98}
    t = RomTables(rom, _profile(**found))
    name = lambda i: t.move(i).name
    tor = [(lv, name(m)) for lv, m in t.learnset(255)]
    assert tor[:2] == [(1, "Scratch"), (1, "Growl")] and (6, "Ember") in tor
    assert t.evolutions(255) == [{"method": 4, "param": 16, "target": 256}]
    assert (9, "Vine Whip") in [(lv, name(m)) for lv, m in t.learnset(1)]
    assert t.evolutions(256)[0]["target"] == 257 and t.evolutions(256)[0]["param"] == 36
    assert t.evolutions(257) == []
    for n in ("Flame Wheel", "Sacred Fire", "Scald", "Flare Blitz", "Fusion Flare",
              "Steam Eruption", "Burn Up", "Pyro Ball", "Scorching Sands", "Matcha Gotcha"):
        mv = next(t.move(i) for i in range(1, 867) if t.move(i).name == n)
        assert "thaws_user" in mv.flags, n
    for n in ("Ember", "Tackle"):
        mv = next(t.move(i) for i in range(1, 867) if t.move(i).name == n)
        assert "thaws_user" not in mv.flags, n
    hidden = {"damages_underground", "damages_underwater", "damages_airborne", "damages_airborne_double"}
    for n, want in (("Earthquake", {"damages_underground"}), ("Magnitude", {"damages_underground"}),
                    ("Surf", {"damages_underwater"}), ("Whirlpool", {"damages_underwater"}),
                    ("Thunder", {"damages_airborne"}), ("Sky Uppercut", {"damages_airborne"}),
                    ("Gust", {"damages_airborne_double"}), ("Twister", {"damages_airborne_double"}),
                    ("Tackle", set()), ("Swift", set())):
        mv = next(t.move(i) for i in range(1, 867) if t.move(i).name == n)
        assert mv.flags & hidden == want, n


# -- descriptions (M4 part 2) -------------------------------------------------------------

def test_move_description_decoded_and_null():
    buf = _img()
    _name(buf, 0x100, "POUND")
    _name(buf, 0x140, "Hits hard.")
    e = bytearray(_move_entry(ROM_BASE + 0x100))
    struct.pack_into("<I", e, 4, ROM_BASE + 0x140)
    buf[0x438:0x470] = e
    buf[0x470:0x4A8] = _move_entry(ROM_BASE + 0x100)          # null description pointer
    t = _tables_for_moves(buf)
    assert t.move(1).description == "Hits hard." and t.move(2).description == ""


def test_item_description_decoded_and_null():
    buf = _img()
    _name(buf, 0x1800 + 0x54, "POKé BALL")
    _name(buf, 0x300, "Catches Pokémon.")
    struct.pack_into("<I", buf, 0x1800 + 0x54 - 8, ROM_BASE + 0x300)
    _name(buf, 0x1800 + 0xA8, "GREAT BALL")                    # description pointer left null
    t = RomTables(RomImage.from_bytes(bytes(buf)), _profile(
        items={"addr": f"0x{ROM_BASE + 0x1800:08X}", "stride": 0x54, "count": 3}))
    assert t.item(1).description == "Catches Pokémon." and t.item(2).description == ""


@needs_rom
def test_seaglass_descriptions(sea):
    _, t = sea
    pound = t.move(1).description
    assert pound and "�" not in pound
    assert "hp" in t.item(t.item_id("Potion")).description.lower()


def test_item_ids_lists_every_item_with_a_shared_name_lowest_first():
    names = ["????", "Sitrus Berry", "Potion", "Sitrus Berry"]
    t = object.__new__(RomTables)
    t._item_ids, t._t, t.item = None, lambda kind: (0, 0, len(names)), lambda i: NS(name=names[i])
    assert t.item_ids("sitrus berry") == [1, 3] and t.item_ids("Potion") == [2] and t.item_ids("nope") == []
    assert t.item_id("Sitrus Berry") == 1 and t.item_id("nope") is None
