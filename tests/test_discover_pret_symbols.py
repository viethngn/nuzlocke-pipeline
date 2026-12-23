"""discover() seeds the profile with pret symbols it lacks; run_discovery records a False step with a pending reason as pending."""
import json
import types

import pytest

import pipeline.rom.discover.runner as runner
from pipeline.rom.discover import Found
from pipeline.rom.discover.progress import Progress
from pipeline.rom.profile import Profile, Symbol, load_profile, save_profile
from tests.test_rom_audit_fixes import BASE, _run, env  # noqa: F401  (env is a fixture)

VANILLA_SHA1 = "f3ae088181bf583e55daf962a92bb46f4f1d07b7"
FP = {"offset": 0x100000, "hex": "00" * 64}      # the env fixture ROM's own


def _discover(env, monkeypatch, sha1, symbols):
    monkeypatch.setattr(runner, "identify", lambda p: types.SimpleNamespace(sha1=sha1, title="T", game_code="BPEE"))
    monkeypatch.setattr(runner, "run_discovery", lambda c, ask, layout, out, **kw: out)    # no step: only the seeding
    save_profile(Profile(**{**BASE, "sha1": sha1, "layout": "vanilla", "base": "pokeemerald", "fingerprint": FP,
                            "symbols": symbols}))
    _run(env, only={"battle"})
    return load_profile("r").symbols


def test_discover_adds_pret_symbols_without_overwriting(env, monkeypatch):
    have = {"gBattleMons": Symbol(0x02000000, 4, ["by hand"]), "gMain": Symbol(0x030022C0, 4, ["by hand"])}
    got = _discover(env, monkeypatch, VANILLA_SHA1, have)
    tp = got["gTextPrinters"]                                  # pret's sTextPrinters
    assert tp.addr == 0x020201B0 and f"pret symbols {VANILLA_SHA1}" in tp.evidence
    assert got["gBattleMons"].addr == 0x02000000 and got["gBattleMons"].evidence == ["by hand"]   # differing: kept
    assert f"pret symbols {VANILLA_SHA1}" in got["gMain"].evidence                                # matching: gains evidence


def test_discover_without_a_sym_file_adds_nothing(env, monkeypatch):
    got = _discover(env, monkeypatch, "0" * 40, {"gMain": Symbol(1, 4, ["e"])})
    assert set(got) == {"gMain"}


@pytest.mark.parametrize("pend, status, reason", [({"x": "why"}, "pending", "why"), ({}, "skipped", None)])
def test_step_returning_false_is_pending_only_with_a_recorded_reason(tmp_path, monkeypatch, pend, status, reason):
    def step(c, ask, out, sig, item_flags, profile=None):
        out.pending.update(pend)
        return False
    monkeypatch.setattr(runner, "step_flags", step)
    path = tmp_path / "discovery.json"
    runner.run_discovery(None, lambda q: "", "expansion", Found(), only={"flags"}, progress=Progress(path, "r"))
    (entry,) = json.loads(path.read_text())["steps"]
    assert entry["status"] == status and entry.get("reason") == reason


def test_unchanged_old_pending_entry_does_not_make_a_false_step_pending(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "step_flags", lambda c, ask, out, sig, item_flags, profile=None: False)
    out = Found()
    out.pending["x"] = "old"
    path = tmp_path / "discovery.json"
    runner.run_discovery(None, lambda q: "", "expansion", out, only={"flags"}, progress=Progress(path, "r"))
    assert json.loads(path.read_text())["steps"][0]["status"] == "skipped"
