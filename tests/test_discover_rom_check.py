"""discover refuses to write a profile when the emulator runs another ROM (c1b955bc)."""
import json

import pytest

import pipeline.rom.discover.runner as runner
from pipeline.dev import DevError
from pipeline.rom.profile import Profile, ProfileError, load_profile, make_fingerprint, save_profile
from tests.test_rom_audit_fixes import BASE, _run, env  # noqa: F401  (env is a fixture)


@pytest.fixture
def steps(monkeypatch):
    ran = []
    monkeypatch.setattr(runner, "run_discovery", lambda c, ask, layout, out, **kw: ran.append(kw.get("only")) or out)
    return ran


def _nothing_written(tmp):
    assert not (tmp / "profile.json").exists()
    assert not (tmp / "profile_report.md").exists()
    assert not (tmp / "discovery.json").exists()


@pytest.mark.parametrize("game", [{"title": "OTHER", "code": "BPEE"}, {"title": "T", "code": "BPRE"}])
def test_other_header_refuses_and_names_both_games(env, steps, game):
    tmp, rom, client = env
    client.ping = lambda: game
    with pytest.raises(ProfileError) as e:
        _run(env)
    msg = str(e.value)
    assert repr(game["title"]) in msg and game["code"] in msg      # the loaded game
    assert "'T'" in msg and "BPEE" in msg                          # the requested ROM
    assert steps == []
    _nothing_written(tmp)


def test_header_padding_is_ignored(env, steps):
    tmp, rom, client = env
    client.ping = lambda: {"title": "T\x00\x00 ", "code": "BPEE"}
    save_profile(Profile(**BASE))      # discovery refuses a ROM `nuz onboard` has not written a profile for
    _run(env)
    assert steps == [None]


def test_same_header_other_bytes_refuses(env, steps):
    tmp, rom, client = env
    client.read_many = lambda rs: [b"\xff" * n for _, n in rs]      # a hack on the same base header
    with pytest.raises(ProfileError, match="loaded ROM does not match profile r"):
        _run(env)
    assert steps == []
    _nothing_written(tmp)


def test_reads_the_rom_file_fingerprint_at_0x08100000(env, steps):
    tmp, rom, client = env
    seen = []
    client.read_many = lambda rs: seen.extend(rs) or [bytes(n) for _, n in rs]
    save_profile(Profile(**BASE))
    _run(env)
    assert seen == [(0x08100000, 64)]


def test_correct_rom_onboarding_passes(env, steps):
    tmp, rom, client = env
    save_profile(Profile(**BASE))
    p = _run(env)
    assert steps == [None]
    assert load_profile("r").fingerprint == make_fingerprint(rom) == p.fingerprint


def test_correct_rom_existing_profile_only_passes(env, steps):
    tmp, rom, client = env
    save_profile(Profile(**{**BASE, "fingerprint": make_fingerprint(rom)}))
    _run(env, only={"battle"})
    assert steps == [{"battle"}]


def test_pressing_step_in_real_run_refuses_before_ping(env, steps, monkeypatch):
    tmp, rom, client = env
    from pipeline import paths
    from pipeline.launch import launch
    monkeypatch.setattr(paths, "ROMS", tmp / "roms")
    d = tmp / "roms" / "r" / "runs" / "main"
    d.mkdir(parents=True)
    (d / "run.json").write_text(json.dumps({"story": "main-story", "status": "active"}))
    launch.SESSION.write_text(json.dumps({"rom_id": "r", "run_id": "main"}))
    pinged = []
    client.ping = lambda: pinged.append(1) or {"title": "OTHER", "code": "XXXX"}
    with pytest.raises(DevError, match="real runs never cheat"):
        _run(env, only={"position"})
    assert pinged == [] and steps == []
    _nothing_written(tmp)
