import pytest

from pipeline.rom.charmap import decode_text, encode_text


def test_decode_basic():
    assert decode_text(bytes([0xC2, 0xD9, 0xE0, 0xE0, 0xE3, 0xFF])) == "Hello"


def test_digits_space():
    assert decode_text(bytes([0x00])) == " "
    assert decode_text(bytes(range(0xA1, 0xAB))) == "0123456789"


def test_punctuation():
    assert decode_text(bytes([0xAB, 0xAC, 0xAD, 0xAE, 0xB8, 0xBA, 0xB4, 0xB5, 0xB6, 0xB0, 0x1B])) == "!?.-,/'♂♀…é"


@pytest.mark.parametrize("s", ["TORCHIC", "Poké Mon-1!", "A♂ B♀", "a\nb"])
def test_roundtrip_nickname(s):
    assert decode_text(encode_text(s)) == s


def test_stops_at_terminator():
    assert decode_text(bytes([0xBB, 0xFF, 0xBC])) == "A"


def test_newlines():
    assert decode_text(bytes([0xBB, 0xFE, 0xBC, 0xFA, 0xBD, 0xFB, 0xFF])) == "A\nB\nC\n"


def test_control_code_skipped():
    assert decode_text(bytes([0xBB, 0xFC, 0x01, 0x02, 0xBC, 0xFF])) == "AB"
    assert decode_text(bytes([0xBB, 0xFC, 0x04, 1, 2, 3, 0xBC, 0xFC, 0x07, 0xBD, 0xFF])) == "ABC"
    assert decode_text(bytes([0xFD, 0x01, 0xBB, 0xFF])) == "A"


def test_unknown_byte():
    assert decode_text(bytes([0xF7, 0x01, 0x77, 0xFF])) == "�"
    assert decode_text(bytes([0xFC])) == ""


def test_pkmn_ligature_glyphs_decode():
    # pokeemerald-expansion charmap.txt: PK = 53, PKMN = 53 54, POKEBLOCK = 55 56 57 58 59
    assert decode_text(bytes([0x53, 0x54, 0x00, 0xC7, 0xBB, 0xD3, 0xFF])) == "PKMN MAY"
    assert decode_text(bytes([0x55, 0x56, 0x57, 0x58, 0x59, 0xFF])) == "PokéBlock"


def test_encode_pkmn_spells_letters():
    assert encode_text("PKMN") == bytes([0xCA, 0xC5, 0xC7, 0xC8, 0xFF])


def test_nbsp_decodes_as_a_space_and_is_never_encoded():
    # expansion 1.15 battle_message.c: the spaces of a name it puts into battle text become CHAR_NBSP (0x39)
    assert decode_text(encode_text("DEFENSE CURL").replace(b"\x00", b"\x39")) == "DEFENSE CURL"
    assert encode_text(" ") == b"\x00\xff"


def test_direction_arrows_decode():
    assert decode_text(bytes([0x79, 0x7A, 0x7B, 0x7C, 0xFF])) == "↑↓←→"
