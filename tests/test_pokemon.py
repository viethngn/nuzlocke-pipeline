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


@pytest.mark.parametrize("layout", ["vanilla", "expansion"])
@pytest.mark.parametrize("r", range(24))
def test_friendship_is_growth_byte_9(layout, r):
    raw = build_party_mon(layout=layout, personality=24 * 1000 + r, friendship=200 + r)
    assert decode_party_mon(raw, layout).friendship == 200 + r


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


# -- expansion 1.9.3 BoxPokemon: hiddenNatureModifier (0x12 bits 3-7) and shinyModifier (0x1E bit 14) --------
def test_expansion_mint_nature_and_box_stats():
    from pipeline.state.storage import calc_stats, decode_box_mon
    p = 21                                             # personality nature 21 (Gentle); 21 ^ 22 = 3 (Adamant)
    raw = build_party_mon(layout="expansion", personality=p, hidden_nature_modifier=21 ^ 3)
    assert decode_party_mon(raw, "expansion").nature == 3
    base = dict.fromkeys(("hp", "atk", "def", "spe", "spa", "spd"), 100)
    boxed = decode_box_mon(raw[:80], "expansion", {"280": {"growth_rate": "medium_fast", "base": base}})
    want = calc_stats(base, boxed.ivs, boxed.evs, boxed.level, 3)
    assert boxed.nature == 3 and boxed.stats == {k: v for k, v in want.items() if k != "hp"}
    assert boxed.stats["atk"] > boxed.stats["def"]  # Adamant raises Attack; Gentle would lower Defense only


def test_expansion_shiny_modifier_flips_shiny():
    tid, sid, p_hi = 1234, 5678, 0x1111
    ot = (sid << 16) | tid
    plain = (p_hi << 16) | (tid ^ sid ^ p_hi ^ 8)      # shiny value 8: not shiny by personality
    shiny = (p_hi << 16) | (tid ^ sid ^ p_hi ^ 7)
    assert decode_party_mon(build_party_mon(layout="expansion", personality=plain, ot_id=ot, shiny_modifier=1),
                            "expansion").shiny
    assert not decode_party_mon(build_party_mon(layout="expansion", personality=shiny, ot_id=ot, shiny_modifier=1),
                                "expansion").shiny   # IS_SHINY = (value < odds) ^ modifier
    assert not decode_party_mon(build_party_mon(layout="expansion", personality=plain, ot_id=ot), "expansion").shiny


def test_vanilla_ignores_the_expansion_modifier_bits():
    raw = bytearray(build_party_mon(personality=21))
    raw[0x12] |= 22 << 3                                   # vanilla 0x12 is the whole language byte
    raw[0x1E:0x20] = (1 << 14).to_bytes(2, "little")
    mon = decode_party_mon(bytes(raw), "vanilla")
    assert mon.nature == 21 and not mon.shiny


def test_expansion_nickname_has_eleventh_and_twelfth_characters_in_the_growth_substruct():
    # 1.9.3 PokemonSubstruct0: nickname11 = u32 G+4 bits 21-28 (after experience:21), nickname12 = u16 G+0xA bits 6-13
    raw = build_party_mon(layout="expansion", nickname="Dudunsparce", exp=0x1FFFFF)    # 'e' + 0xFF
    m = decode_party_mon(raw, "expansion")
    assert m.nickname == "Dudunsparce" and m.exp == 0x1FFFFF
    assert decode_party_mon(build_party_mon(layout="expansion", nickname="Firecracker"), "expansion").nickname == "Firecracker"
    assert decode_party_mon(build_party_mon(layout="expansion", nickname="Abcdefghijkl"), "expansion").nickname == "Abcdefghijkl"


def test_expansion_nickname_both_extra_bytes_zero_is_a_ten_character_name():
    raw = build_party_mon(layout="expansion", nickname="Abcdefghij", nickname11=0, nickname12=0)
    assert decode_party_mon(raw, "expansion").nickname == "Abcdefghij"


def test_vanilla_nickname_is_ten_characters():
    raw = build_party_mon(layout="vanilla", nickname="Abcdefghij", exp=0x1FE00000)   # bits 21-28 are experience there
    m = decode_party_mon(raw, "vanilla")
    assert m.nickname == "Abcdefghij" and m.exp == 0x1FE00000


def test_egg_nickname_reads_egg():
    raw = build_party_mon(layout="vanilla", nickname="RALTS", is_egg=True)    # pret: Japanese name, junk in our charmap
    assert decode_party_mon(raw, "vanilla").nickname == "Egg"
