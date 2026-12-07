"""M6 Task 10: the fallback. With no pret symbols for a ROM's SHA-1, discovery (the anchor finders) must write the
same tables and the same extracted json as the run with symbols. Runs onboard, `nuz tables` and the extract steps
on temp copies of the Emerald rom (roms/ is redirected to a tmp dir; the real roms/emerald-us-f3ae0881 is never written).
"""
import hashlib
import json

import pytest

import pipeline.rom.symbols as symbols
from pipeline import paths
from pipeline.rom.symbols import parse_sym

EMERALD = "emerald-us-f3ae0881"
ROM_FILES = sorted((paths.rom_dir(EMERALD) / "rom").glob("*.gba"))
pytestmark = pytest.mark.skipif(not ROM_FILES, reason="Emerald ROM not present")
STEPS = ["species", "items", "learnsets", "trainers", "encounters", "trades"]
FILES = [f"{n}.json" for n in STEPS]
SYM = next(symbols.SYMBOLS_DIR.glob("f3ae0881*.sym"), None)


def _strip(x):
    """A rom_tables entry without its `evidence` fields (they say which route found the table)."""
    if isinstance(x, dict):
        return {k: _strip(v) for k, v in x.items() if k != "evidence"}
    return [_strip(v) for v in x] if isinstance(x, list) else x


def run_flow(tmp_path_factory, name, *, sym="real", rom_path=None, monkeypatch=None, capsys=None):
    """onboard + cmd_tables + run_extract on a fresh roms/ dir; sym is "real" (the shipped .sym), None (no symbols)
    or a Path to a .sym file returned for every lookup. Returns (rom_id, rom_dir, stderr of onboard, tables output)."""
    import pipeline.cli as cli
    from pipeline.rom.extract import run_extract
    from pipeline.rom.onboard import onboard

    root = tmp_path_factory.mktemp(name)
    mp = pytest.MonkeyPatch()
    mp.setattr(paths, "ROMS", root / "roms")
    if sym != "real":
        mp.setattr(symbols, "sym_file_for", lambda sha1: sym)    # the one lookup: onboard, cmd_tables and rom_symbols all call it
    try:
        rom_id = onboard(rom_path or ROM_FILES[0])
        err = capsys.readouterr().err
        assert cli.cmd_tables(type("A", (), {"rom_id": rom_id, "json": False})()) == 0
        tables_out = capsys.readouterr().out
        rc = run_extract(rom_id, STEPS)
        capsys.readouterr()
        assert rc == 0, f"extract exit {rc}"
        return rom_id, paths.rom_dir(rom_id), err, tables_out
    finally:
        mp.undo()


@pytest.fixture(scope="module")
def withsym(tmp_path_factory):
    return _flow(tmp_path_factory, "withsym", "real")


@pytest.fixture(scope="module")
def nosym(tmp_path_factory):
    return _flow(tmp_path_factory, "nosym", None)


def _flow(tmp_path_factory, name, sym, **kw):
    # capsys is function-scoped: use capfd-free manual capture through a small shim
    import contextlib
    import io
    import sys
    err, out = io.StringIO(), io.StringIO()

    class Cap:
        def readouterr(self):
            r = type("R", (), {"err": err.getvalue(), "out": out.getvalue()})
            err.truncate(0), err.seek(0), out.truncate(0), out.seek(0)
            return r
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
        r = run_flow(tmp_path_factory, name, sym=sym, capsys=Cap(), **kw)
    return r


def _json(d, f):
    return _strip(json.loads((d / "extracted" / f).read_text()))


def _tables(d):
    return _strip(json.loads((d / "profile.json").read_text())["rom_tables"])


def test_no_symbols_onboard_says_discovery_decides(nosym):
    _, _, err, _ = nosym
    assert "no symbols for this ROM: discovery will decide" in err


def test_with_symbols_onboard_lists_them(withsym):
    assert "pret symbols:" in withsym[2] and "no symbols" not in withsym[2]


def test_same_rom_tables(withsym, nosym):
    a, b = _tables(withsym[1]), _tables(nosym[1])
    for n in ("species", "moves", "abilities", "items", "type_chart", "trainers", "trainer_class_names"):
        assert n in a and n in b, n
    a.pop("tmhm_moves"), b.pop("tmhm_moves")     # see the two tests below
    assert a == b


def _tmhm(d):
    from pipeline.rom.tables import ROM_BASE
    t = _tables(d)["tmhm_moves"]
    data = ROM_FILES[0].read_bytes()
    o = int(t["addr"], 0) - ROM_BASE
    return t, data[o:o + 2 * t["count"]]


def test_tmhm_moves_content_same_without_symbols(withsym, nosym):
    """The 58 moves read are the same bytes whichever copy is found."""
    (ta, ba), (tb, bb) = _tmhm(withsym[1]), _tmhm(nosym[1])
    assert (ta["stride"], ta["count"]) == (tb["stride"], tb["count"]) and ba == bb


@pytest.mark.xfail(strict=True, reason="FINDING: the ROM holds two byte-identical 58-move copies, sTMHMMoves "
                   "(0x08616040) and pret's sUnusedData (0x08615B94); the anchors cannot tell them apart, "
                   "so the fallback picks the first (the unused one)")
def test_tmhm_moves_same_address_without_symbols(withsym, nosym):
    assert _tmhm(withsym[1])[0] == _tmhm(nosym[1])[0]


def test_same_extracted_json(withsym, nosym):
    for f in FILES:
        assert (withsym[1] / "extracted" / f).exists() and (nosym[1] / "extracted" / f).exists(), f
        assert _json(withsym[1], f) == _json(nosym[1], f), f


def test_evidence_says_which_route(withsym, nosym):
    ev = lambda d: json.dumps(json.loads((d / "profile.json").read_text())["rom_tables"]["trainers"]["evidence"])
    assert "pret symbols" in ev(withsym[1]) and "pret symbols" not in ev(nosym[1])


@pytest.mark.skipif(SYM is None, reason="no symbols file shipped")
def test_wrong_symbol_is_rejected_and_anchor_wins(tmp_path_factory, withsym):
    """gTrainers shifted by +4 fails its known-value check; the anchor finder gives the true address and
    the evidence records both."""
    addrs = parse_sym(SYM.read_text())
    real = addrs["gTrainers"]
    bad = tmp_path_factory.mktemp("badsym") / "bad.sym"
    bad.write_text("".join(f"{a + (4 if n == 'gTrainers' else 0):08x} g 00000000 {n}\n" for n, a in addrs.items()))
    _, d, _, _ = _flow(tmp_path_factory, "badsym", bad)
    t = json.loads((d / "profile.json").read_text())["rom_tables"]["trainers"]
    assert int(t["addr"], 0) == real == int(
        json.loads((withsym[1] / "profile.json").read_text())["rom_tables"]["trainers"]["addr"], 0)
    ev = json.dumps(t["evidence"])
    assert f"gTrainers 0x{real + 4:08X} failed its anchor check" in ev and "ROXANNE@" in ev
    assert _json(d, "trainers.json") == _json(withsym[1], "trainers.json")


def test_unknown_sha1_no_symbols_still_extracts(tmp_path_factory, withsym):
    """A vanilla-layout ROM nobody has symbols for (one unused trailing byte changed): the anchors find the tables."""
    rom = tmp_path_factory.mktemp("unknown") / "Pokemon Emerald (variant).gba"
    data = bytearray(ROM_FILES[0].read_bytes())
    assert set(data[-16:]) == {0xFF}, "expected the ROM to end in padding"
    data[-1] = 0x00
    rom.write_bytes(bytes(data))
    sha1 = hashlib.sha1(bytes(data)).hexdigest()
    assert symbols.sym_file_for(sha1) is None     # never patched here: no .sym exists for this SHA-1
    rid, d, err, _ = _flow(tmp_path_factory, "unknown", "real", rom_path=rom)
    assert rid.endswith(sha1[:8]) and "no symbols for this ROM: discovery will decide" in err
    ref = withsym[1]
    for n in ("species", "items", "trainers"):
        assert _json(d, f"{n}.json") == _json(ref, f"{n}.json"), n
    a, b = _tables(d), _tables(ref)
    assert a.pop("tmhm_moves")["count"] == b.pop("tmhm_moves")["count"]    # address: the finding above
    assert a == b
