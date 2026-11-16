import pytest

from pipeline.state.pokemon import EXPANSION_LAYOUT_SOURCE, Mon, decode_party_mon
from tests.helpers.mon_builder import build_party_mon


def test_decode_vanilla_roundtrip():
    raw = build_party_mon(layout="vanilla", species=280, level=5, moves=(33, 45, 0, 0),
                          nickname="RALTS", held_item=13, exp=1234, evs=(1, 2, 3, 4, 5, 6),
                          ability_slot=1, hp=19, max_hp=21, status=8)
    mon = decode_party_mon(raw, "vanilla")
    assert isinstance(mon, Mon)
    assert (mon.species, mon.level, mon.moves, mon.nickname) == (280, 5, [33, 45, 0, 0], "RALTS")
    assert mon.held_item == 13 and mon.exp == 1234
    assert mon.pp == [35, 40, 0, 0]
    assert mon.evs == dict(hp=1, atk=2, spe=4, spa=5, spd=6, **{"def": 3})
    assert mon.ivs == dict(hp=10, atk=11, **{"def": 12}, spe=13, spa=14, spd=15)
    assert mon.ability_slot == 1 and not mon.is_egg
    assert (mon.hp, mon.max_hp, mon.status) == (19, 21, 8)
    assert mon.stats == dict(atk=11, **{"def": 10}, spe=12, spa=13, spd=9)


@pytest.mark.parametrize("layout", ["vanilla", "expansion"])
@pytest.mark.parametrize("r", range(24))
def test_substructure_order_all_24(layout, r):
    p = 0x10000 * 7 + 24 * 1000 + r
    raw = build_party_mon(layout=layout, personality=p, species=300 + r, moves=(r + 1, 2, 3, 4),
                          evs=(r, 0, 0, 0, 0, 9), ivs=(r, 1, 2, 3, 4, 5), exp=500 + r)
    mon = decode_party_mon(raw, layout)
    assert isinstance(mon, Mon)
    assert mon.species == 300 + r and mon.moves[0] == r + 1
    assert mon.evs["hp"] == r and mon.evs["spd"] == 9 and mon.ivs["hp"] == r
    assert mon.exp == 500 + r


def test_checksum_failure_flag():
    raw = bytearray(build_party_mon())
    raw[40] ^= 0x01
    assert decode_party_mon(bytes(raw), "vanilla") == {"bad_checksum": True}


def test_empty_slot_none():
    assert decode_party_mon(bytes(100), "vanilla") is None
    assert decode_party_mon(bytes(100), "expansion") is None


def test_expansion_species_above_411():
    raw = build_party_mon(layout="expansion", species=1000, held_item=900, exp=2_000_000,
                          moves=(1500, 33, 0, 0), pp=(100, 5, 0, 0), ability_slot=2)
    mon = decode_party_mon(raw, "expansion")
    assert mon.species == 1000 and mon.held_item == 900 and mon.exp == 2_000_000
    assert mon.moves == [1500, 33, 0, 0] and mon.pp == [100, 5, 0, 0]
    assert mon.ability_slot == 2


def test_expansion_egg_and_layouts_differ():
    raw = build_party_mon(layout="expansion", is_egg=True, ability_slot=1)
    assert decode_party_mon(raw, "expansion").is_egg
    assert decode_party_mon(raw, "expansion").ability_slot == 1
    assert "expansion/1.9" in EXPANSION_LAYOUT_SOURCE


def test_unknown_layout():
    with pytest.raises(ValueError):
        decode_party_mon(bytes(100), "nope")


@pytest.mark.parametrize("p", [1, 24, 25, 0xDEADBEEF, 0xFFFFFFFF])
def test_nature_is_personality_mod_25(p):
    mon = decode_party_mon(build_party_mon(personality=p), "vanilla")
    assert mon.nature == p % 25


def test_shiny_formula():
    # tid=1234 sid=5678 -> pick p so xor == 7 (shiny) / 8 (not shiny at default)
    tid, sid = 1234, 5678
    ot = (sid << 16) | tid
    base = tid ^ sid
    p_hi = 0x1111
    p_lo7 = base ^ p_hi ^ 7
    p_lo8 = base ^ p_hi ^ 8
    shiny = decode_party_mon(build_party_mon(personality=(p_hi << 16) | p_lo7, ot_id=ot), "vanilla")
    plain = decode_party_mon(build_party_mon(personality=(p_hi << 16) | p_lo8, ot_id=ot), "vanilla")
    assert shiny.shiny and not plain.shiny
    raw = build_party_mon(personality=(p_hi << 16) | p_lo8, ot_id=ot)
    assert decode_party_mon(raw, "vanilla", shiny_threshold=9).shiny
