import json

import pytest
import yaml

from pipeline import paths
from pipeline.launch import launch
from pipeline.rom.onboard import new_run
from pipeline.run import context
from pipeline.run.context import RunRef, active_run, load_run_json, set_status

REAL = launch.SESSION       # as launch has it, before any test patches it


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "REPO", tmp_path)
    monkeypatch.setattr(paths, "ROMS", tmp_path / "roms")
    monkeypatch.setattr(launch, "SESSION", tmp_path / ".nuz" / "session.json")
    (tmp_path / "roms" / "r1" / "runs").mkdir(parents=True)
    return tmp_path


def test_attempts_count_per_story(env):
    a1 = new_run("r1", "x1", story="a")
    a2 = new_run("r1", "x2", story="a")
    b1 = new_run("r1", "x3", story="b")
    assert [load_run_json(d)["attempt"] for d in (a1, a2, b1)] == [1, 2, 1]
    assert load_run_json(a1)["story"] == "a"
    stories = yaml.safe_load((env / "roms" / "r1" / "stories.yaml").read_text())["stories"]
    assert [s["id"] for s in stories] == ["a", "b"]


def test_default_story_is_run_id(env):
    run = new_run("r1", "run-001")
    j = load_run_json(run)
    assert j["story"] == "run-001" and j["attempt"] == 1
    assert j["status"] == "active" and j["ended"] is None and j["started"]


def test_rules_hash_and_theme(env):
    run = new_run("r1", "x1")
    h1 = load_run_json(run)["rules_hash"]
    assert load_run_json(run)["nickname_theme"] is None
    rules = run / "rules.yaml"
    rules.write_text(rules.read_text().replace("theme: null", "theme: sea shanties"))
    run2 = new_run("r1", "x2")
    assert load_run_json(run2)["rules_hash"] == h1
    (run / "run.json").unlink()
    adopted = new_run("r1", "x1", adopt=True)
    j = load_run_json(adopted)
    assert j["rules_hash"] != h1
    assert j["nickname_theme"] == "sea shanties"


def test_adopt_keeps_files(env):
    run = env / "roms" / "r1" / "runs" / "old"
    run.mkdir(parents=True)
    (run / "rules.yaml").write_text("nicknames:\n  theme: birds\n")
    (run / "events.jsonl").write_text('{"a":1}\n')
    out = new_run("r1", "old", adopt=True)
    assert out == run
    assert (run / "events.jsonl").read_text() == '{"a":1}\n'
    assert (run / "rules.yaml").read_text() == "nicknames:\n  theme: birds\n"
    j = load_run_json(run)
    assert j["nickname_theme"] == "birds" and j["story"] == "old"


def test_adopt_requires_existing_and_no_run_json(env):
    with pytest.raises(FileNotFoundError):
        new_run("r1", "nope", adopt=True)
    new_run("r1", "x1")
    with pytest.raises(FileExistsError):
        new_run("r1", "x1", adopt=True)
    with pytest.raises(FileExistsError):
        new_run("r1", "x1")


def test_set_status(env):
    run = new_run("r1", "x1")
    set_status(run, "lost", "2026-01-01T00:00:00")
    j = load_run_json(run)
    assert j["status"] == "lost" and j["ended"] == "2026-01-01T00:00:00"
    with pytest.raises(ValueError):
        set_status(run, "bogus", None)


def test_pytest_never_plays_the_real_session(env, monkeypatch):
    run = new_run("r1", "x1")
    launch.SESSION.parent.mkdir()
    launch.SESSION.write_text(json.dumps({"rom_id": "r1", "run_id": "x1"}))
    assert context.REAL_SESSION == REAL and active_run() == RunRef("r1", "x1", run)
    monkeypatch.setattr(context, "REAL_SESSION", launch.SESSION)            # this temporary file stands in for the real one
    assert active_run() is None
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    assert active_run() is None                                             # collection and subprocesses too
    monkeypatch.delenv("PYTEST_VERSION")
    assert active_run() == RunRef("r1", "x1", run)


def test_active_run(env):
    assert active_run() is None
    run = new_run("r1", "x1")
    launch.SESSION.parent.mkdir()
    launch.SESSION.write_text(json.dumps({"rom_id": "r1", "run_id": "x1"}))
    assert active_run() == RunRef("r1", "x1", run)
    launch.SESSION.write_text(json.dumps({"rom_id": "r1", "run_id": None}))
    assert active_run() is None
