"""pret symbols as a tie-break only: pret_addrs / pret_tiebreak, the alias, and the two discovery call sites."""
import dataclasses

from pipeline.rom.discover import Found, battle, field_menus
from pipeline.rom.discover.core import EWRAM
from pipeline.rom.profile import Profile
from pipeline.rom.symbols import load_and_apply, pret_addrs, pret_tiebreak
from tests import test_discover_battle as tdb

VANILLA = "f3ae088181bf583e55daf962a92bb46f4f1d07b7"


def test_tiebreak_picks_the_pret_address_with_evidence():
    assert pret_tiebreak(VANILLA, "gBattleMons", [0x02024084, 0x02023868]) == (
        0x02024084, f"pret symbols {VANILLA}: gBattleMons")
    # the tools' name sStartMenuActions is pret's sCurrentStartMenuActions
    assert pret_tiebreak(VANILLA, "sStartMenuActions", [0x0203760E, 0x02037610]) == (
        0x02037610, f"pret symbols {VANILLA}: sCurrentStartMenuActions")
    assert pret_tiebreak(VANILLA.upper(), "gBattleMons", [0x02023868, 0x02024084])[0] == 0x02024084


def test_tiebreak_is_none_when_it_cannot_decide():
    assert pret_tiebreak(VANILLA, "gBattleMons", [0x02024084]) is None            # one candidate
    assert pret_tiebreak(VANILLA, "gBattleMons", []) is None
    assert pret_tiebreak(VANILLA, "gBattleMons", [0x02023868, 0x02023870]) is None  # no pret candidate
    assert pret_tiebreak(VANILLA, "sMenu", [0x0203A124, 0x0203CD90]) is None      # two pret candidates
    for sha1 in ("", "0" * 40):                                                   # Seaglass / unknown ROM
        assert pret_tiebreak(sha1, "gBattleMons", [0x02024084, 0x02023868]) is None


def test_pret_addrs_lists_every_address_of_a_repeated_local():
    name, addrs = pret_addrs(VANILLA, "sMenu")
    assert name == "sMenu" and addrs == {0x0203A124, 0x0203BCAC, 0x0203CD90}
    assert pret_addrs(VANILLA, "sStartMenuActions") == ("sCurrentStartMenuActions", frozenset({0x02037610}))
    assert pret_addrs("", "sMenu") == ("sMenu", frozenset())


def test_apply_symbols_follows_the_alias():
    p = Profile(rom_id="x", sha1=VANILLA, base="E", layout="vanilla")   # in memory only
    out = load_and_apply(p)
    assert p.symbols["gTextPrinters"].addr == 0x020201B0 and "gTextPrinters" in out
    assert p.symbols["gTextPrinters"].size == 0x480
    assert f"pret symbols {VANILLA}" in p.symbols["gTextPrinters"].evidence
    assert p.symbols["sStartMenuActions"].addr == 0x02037610


# -- call sites -------------------------------------------------------------------------
def _entries_with(monkeypatch, sha1, cands):
    monkeypatch.setattr(field_menus, "snapshot", lambda c, rs: {EWRAM[0]: b""})
    monkeypatch.setattr(field_menus, "find_action_lists", lambda *a, **k: list(cands))
    out = Found()
    out.sha1 = sha1
    got = field_menus._entries(None, out, b"", ("BAG",), 7, "sStartMenuActions", "start menu")
    return got, out


def test_field_menus_entries_apply_the_tiebreak_only_for_a_known_sha1(monkeypatch):
    cands = [(0x0203760E, 0x08000100, ["a"]), (0x02037610, 0x08000200, ["BAG"])]
    got, out = _entries_with(monkeypatch, VANILLA, cands)
    assert got == (["BAG"], 0x08000200)
    assert out.symbols["sStartMenuActions"].addr == 0x02037610
    assert f"pret symbols {VANILLA}: sCurrentStartMenuActions" in out.symbols["sStartMenuActions"].evidence
    got, out = _entries_with(monkeypatch, "", cands)
    assert got is None and "sStartMenuActions" in out.pending and "sStartMenuActions" not in out.symbols


def _battle(monkeypatch, sha1):
    monkeypatch.setattr(tdb, "BMONS", 0x02024084)          # where pret puts gBattleMons
    real = battle.find_battle_mons

    def with_decoy(*a, **k):
        got = real(*a, **k)
        return got + [dataclasses.replace(m, addr=0x02023868) for m in got]
    monkeypatch.setattr(battle, "find_battle_mons", with_decoy)
    out = tdb._out()
    out.sha1 = sha1
    ok = battle.step_battle_ram(tdb.BattleSim(), lambda q: "", "expansion", tdb.Tables(), out)
    return ok, out


def test_battle_ram_applies_the_tiebreak_for_vanilla(monkeypatch):
    ok, out = _battle(monkeypatch, VANILLA)
    assert out.symbols["gBattleMons"].addr == 0x02024084 and "gBattleMons" not in out.pending
    assert f"pret symbols {VANILLA}: gBattleMons" in out.symbols["gBattleMons"].evidence


def test_battle_ram_stays_pending_without_a_sha1(monkeypatch):
    ok, out = _battle(monkeypatch, "")
    assert "gBattleMons" in out.pending and "gBattleMons" not in out.symbols


def test_guide_addresses_break_a_tie_only_when_near_and_clear(tmp_path, monkeypatch):
    """D-545: roms/<id>/guide.sym (a hack built from source, addresses a little off) picks the candidate near its
    address when the others are clearly farther; never an exact claim, never a pick between two near ones."""
    import json

    from pipeline import paths
    from pipeline.rom import symbols

    monkeypatch.setattr(paths, "ROMS", tmp_path)
    symbols.guide_file_for.cache_clear()
    d = tmp_path / "hack-abc"
    d.mkdir()
    (d / "profile.json").write_text(json.dumps({"sha1": "AB" * 20}))
    (d / "guide.sym").write_text("02023860 g 00000004 gBattleTypeFlags\n")
    sha = "ab" * 20
    got = pret_tiebreak(sha, "gBattleTypeFlags", [0x02023868, 0x02024084])
    assert got[0] == 0x02023868 and "not exact" in got[1]
    assert pret_tiebreak(sha, "gBattleTypeFlags", [0x02023868, 0x02023900]) is None      # both near: no pick
    assert pret_tiebreak(sha, "gBattleTypeFlags", [0x02025000, 0x02026000]) is None      # none near
    assert pret_tiebreak("cd" * 20, "gBattleTypeFlags", [0x02023868, 0x02024084]) is None  # another ROM
    symbols.guide_file_for.cache_clear()
