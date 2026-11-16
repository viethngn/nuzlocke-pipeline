import json

import pytest
import yaml

from pipeline import paths
from pipeline.rom.onboard import new_run, onboard
from pipeline.rom.profile import load_profile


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


def test_onboard_creates_layout(env):
    tmp, rom = env
    rid = onboard(rom)
    assert rid.startswith("pokemon-emer-")
    d = tmp / "roms" / rid
    for sub in ("rom", "extracted", "runs"):
        assert (d / sub).is_dir()
    assert (d / "rom" / "hack.gba").exists()
    assert (d / "hack_features.yaml").exists()
    p = load_profile(rid)
    assert (p.base, p.layout, p.verified) == ("unknown", "vanilla", False)


def test_onboard_idempotent_keeps_existing_features(env):
    tmp, rom = env
    rid = onboard(rom, layout="expansion")
    d = tmp / "roms" / rid
    (d / "hack_features.yaml").write_text("custom: 1\n")
    pj = json.loads((d / "profile.json").read_text())
    pj.update(base="E", verified=True, layout="vanilla", mode_signatures={"a": 1})
    (d / "profile.json").write_text(json.dumps(pj))
    assert onboard(rom) == rid
    assert (d / "hack_features.yaml").read_text() == "custom: 1\n"
    p = load_profile(rid)
    assert (p.base, p.verified, p.layout, p.mode_signatures) == ("E", True, "vanilla", {"a": 1})


def test_onboard_rejects_second_rom(env):
    tmp, rom = env
    rid = onboard(rom)
    (tmp / "roms" / rid / "rom" / "hack.gba").write_bytes(b"different")
    with pytest.raises(ValueError):
        onboard(rom)


def test_fingerprint_written(env):
    _, rom = env
    p = load_profile(onboard(rom))
    assert p.fingerprint["offset"] == 0x100000
    assert p.fingerprint["hex"].startswith("deadbeef")
    assert len(p.sha1) == 40


def test_new_run_rules_match_spec_defaults(env):
    _, rom = env
    rid = onboard(rom)
    run = new_run(rid, "run-001")
    r = yaml.safe_load((run / "rules.yaml").read_text())
    assert r["whiteout"] == "run_ends"
    assert r["battle"]["style"] == "set"
    assert r["encounters"]["separate_fishing_surf"] is False
    assert r["encounters"]["repel_manipulation"] == "allowed"
    assert r["hidden_info"] == "wiki_fair"
    assert r["level_cap"]["over_cap"] == "bench"
    assert r["cheats_and_codes"] == "forbidden"
    assert (run / "events.jsonl").exists() and (run / "shots").is_dir() and (run / "saves").is_dir()
    assert "Rules: rules.yaml" in (run / "run.md").read_text()
    with pytest.raises(FileExistsError, match="run-001"):
        new_run(rid, "run-001")


def test_templates_load():
    from pipeline.rom.onboard import TEMPLATES
    f = yaml.safe_load((TEMPLATES / "hack_features.yaml").read_text())
    assert f["docs"] == {"value": [], "source": None, "confirmed": False}
    assert f["level_caps"]["value"]["kind"] is None
