from pipeline.rom.identify import identify, known_rom_id


def test_identify_reads_header(tmp_path):
    data = bytearray(0x200)
    data[0xA0:0xA0 + 12] = b"POKEMON EMER"
    data[0xAC:0xAC + 6] = b"BPEE01"
    p = tmp_path / "x.gba"
    p.write_bytes(bytes(data))
    info = identify(p)
    assert info.title == "POKEMON EMER"
    assert info.game_code == "BPEE"
    assert info.base_guess == "E"
    assert info.size == 0x200
    assert len(info.sha1) == 40


def test_known_rom_ids():
    assert known_rom_id("b9f4d332d30fc88c379f9e037f9eae3b2755ead4") == "seaglass-3.0-b9f4d332"
    assert known_rom_id("f3ae088181bf583e55daf962a92bb46f4f1d07b7") == "emerald-us-f3ae0881"


def test_unknown_rom_id_is_none():
    assert known_rom_id("0" * 40) is None
