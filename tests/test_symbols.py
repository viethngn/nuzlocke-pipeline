import json

import pytest

from pipeline import paths
from pipeline.rom import symbols
from pipeline.rom.onboard import onboard
from pipeline.rom.profile import Profile, Symbol, from_dict, load_profile
from pipeline.rom.symbols import apply_symbols, load_and_apply, parse_sym, sym_file_for

EMERALD_SHA1 = "f3ae088181bf583e55daf962a92bb46f4f1d07b7"
EMERALD_PROFILE = paths.REPO / "roms" / "emerald-us-f3ae0881" / "profile.json"


@pytest.fixture
def emerald():
    """A copy of the real Emerald profile (never saved), cut to the party symbols: onboarding has since filled in
    the rest (gBattleMons, sMenu...), which these tests expect apply_symbols to add."""
    if not EMERALD_PROFILE.exists():
        pytest.skip("Emerald profile absent")
    p = from_dict(json.loads(EMERALD_PROFILE.read_text()))
    p.symbols = {n: s for n, s in p.symbols.items() if n in ("gPlayerParty", "gPlayerPartyCount")}
    return p


def test_parse_sym_reads_name_and_address():
    text = (
        "02024084 g 00000160 gBattleMons\n"
        "\n"
        "not a symbol line\n"
        "zzzzzzzz g 00000004 gBadAddr\n"
        "02000000 x 00000004 gBadKind\n"
        "020244ec g 00000258 gPlayerParty\n"
        "0203a124 l 00000004 sMenu\n"
        "0203bcac l 00000004 sMenu\n"
    )
    assert parse_sym(text) == {"gBattleMons": 0x02024084, "gPlayerParty": 0x020244EC, "sMenu": 0x0203A124}


def test_sym_file_for_known_and_unknown_sha1():
    path = sym_file_for(EMERALD_SHA1)
    assert path is not None and path.exists()
    assert sym_file_for(EMERALD_SHA1.upper()) == path
    assert sym_file_for("0" * 40) is None


def test_apply_fills_gPlayerParty_for_emerald(emerald):
    before = {n: s.addr for n, s in emerald.symbols.items()}
    assert "gBattleMons" not in before and "gBagPockets" not in before
    out = load_and_apply(emerald)
    assert emerald.symbols["gPlayerParty"].addr == 0x020244EC == before["gPlayerParty"]
    assert emerald.symbols["gPlayerPartyCount"].addr == 0x020244E9
    for name in ("gBattleMons", "gBagPockets"):
        assert name in out
        assert f"pret symbols {EMERALD_SHA1}" in emerald.symbols[name].evidence
    assert emerald.symbols["gBattleMons"].addr == 0x02024084
    assert f"pret symbols {EMERALD_SHA1}" in emerald.symbols["gPlayerParty"].evidence
    assert not [line for line in out if line.startswith("kept ")]


def test_apply_never_overwrites_a_different_symbol():
    p = Profile(rom_id="x", sha1=EMERALD_SHA1, base="E", layout="vanilla")
    p.symbols["gX"] = Symbol(addr=0x02000000, size=4, evidence=["live"])
    out = apply_symbols(p, {"gX": 0x02000010})
    assert any(line.startswith("kept gX:") for line in out)
    assert "gX" not in out
    assert p.symbols["gX"].addr == 0x02000000 and p.symbols["gX"].evidence == ["live"]


def test_apply_skips_a_name_repeated_at_different_addresses(emerald):
    emerald.symbols["gX"] = Symbol(addr=0x0203A124, size=4, evidence=["x"])
    out = apply_symbols(emerald, {"gX": 0x0203BCAC}, repeated={"gX"})  # reported as skipped, value and evidence kept
    assert any(line.startswith("skipped gX:") for line in out)
    assert emerald.symbols["gX"].addr == 0x0203A124 and emerald.symbols["gX"].evidence == ["x"]


def test_a_repeated_local_takes_the_one_copy_of_its_struct_size(emerald):
    addrs, sizes, rep = symbols._parse("0203a124 l 00000004 sMenu\n0203bcac l 00000004 sMenu\n"
                                       "0203cd90 l 0000000c sMenu\n")
    assert addrs["sMenu"] == 0x0203CD90 and sizes["sMenu"] == 12 and "sMenu" not in rep
    _, _, rep = symbols._parse("02000000 l 0000000c sMenu\n02000100 l 0000000c sMenu\n")
    assert "sMenu" in rep                          # two of that size: discovery decides
    out = load_and_apply(emerald)                  # the real Emerald .sym: menu.c's 12-byte struct Menu
    assert "sMenu" in out and emerald.symbols["sMenu"].addr == 0x0203CD90


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "REPO", tmp_path)
    monkeypatch.setattr(paths, "ROMS", tmp_path / "roms")
    rom = tmp_path / "hack.gba"
    data = bytearray(0x100100)
    data[0xA0:0xAC] = b"POKEMON EMER\x00"[:12]
    data[0xAC:0xB0] = b"BPEE"
    data[0x100000:0x100004] = b"\xde\xad\xbe\xef"
    rom.write_bytes(bytes(data))
    return tmp_path, rom


def test_onboard_without_symbols_says_discovery_decides(env, capsys):
    _, rom = env
    rid = onboard(rom)
    out, err = capsys.readouterr()
    assert "no symbols for this ROM: discovery will decide" in err
    assert out == "" and rid.startswith("pokemon-emer-")  # stdout stays clean: the caller prints the id


def test_onboard_with_symbols_lists_names(env, capsys, monkeypatch):
    tmp, rom = env
    sym = tmp / "x.sym"
    sym.write_text("02024084 g 00000160 gBattleMons\n020244ec g 00000258 gPlayerParty\n")
    monkeypatch.setattr(symbols, "sym_file_for", lambda sha1: sym)
    rid = onboard(rom)
    out, err = capsys.readouterr()
    assert "pret symbols:" in err and "gBattleMons" in err and "gPlayerParty" in err
    assert "no symbols" not in err and out == ""
    assert load_profile(rid).symbols["gBattleMons"].addr == 0x02024084
