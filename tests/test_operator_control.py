import json
import os
from types import SimpleNamespace as NS

from pipeline import mcp_server as mcp
from pipeline.launch import launch
from pipeline.run import context
from pipeline.run.events import EventLog


def _session(tmp_path, monkeypatch):
    session = tmp_path / ".nuz" / "session.json"
    session.parent.mkdir()
    session.write_text(json.dumps({"pid": 123, "rom_id": "rom", "run_id": "run-a"}))
    run = context.RunRef("rom", "run-a", tmp_path / "run-a")
    run.dir.mkdir()
    monkeypatch.setattr(launch, "SESSION", session)
    monkeypatch.setattr(context, "active_run", lambda: run)
    monkeypatch.setattr(mcp, "_ctx", {})
    return session, run


def test_rule_edits_change_the_next_goal_but_keep_in_flight_rules(tmp_path, monkeypatch):
    _, run = _session(tmp_path, monkeypatch)
    monkeypatch.setattr(mcp, "_get_ctx", lambda: (None, None, None))
    rules = run.dir / "rules.yaml"
    rules.write_text('encounters:\n  exempt_maps:\n    "0.57": Scuba Safari\n')

    seen = []
    from pipeline.run.recorder import Recorder

    def around(self, tool, args, fn):
        seen.append(self.engine.rules.exempt_maps.copy())
        return fn()

    monkeypatch.setattr(Recorder, "around", around)

    def edit_rules_mid_goal():
        rules.write_text("encounters:\n  exempt_maps: {}\n")
        assert mcp._recorder().engine.rules.exempt_maps == {"0.57": "Scuba Safari"}

    mcp._play("walk_to", {}, edit_rules_mid_goal)
    mcp._play("walk_to", {}, lambda: None)
    assert seen == [{"0.57": "Scuba Safari"}, {}]


def test_pause_blocks_agent_and_press_requires_operator_ownership(tmp_path, monkeypatch):
    from pipeline.run.control import set_paused

    session, run = _session(tmp_path, monkeypatch)
    monkeypatch.setattr(mcp, "_get_ctx", lambda: (None, None, None))
    monkeypatch.setattr(mcp, "_recorder", lambda: NS(around=lambda tool, args, fn: fn(), run=run, client=None))

    played = []
    call = lambda: played.append("pressed") or {"status": "done"}
    assert mcp._play("press_buttons", {}, call, operator=True)["reason"] == "operator_not_paused"
    set_paused(True, "testing a menu")
    assert mcp._play("walk_to", {}, call)["reason"] == "operator_paused"
    assert played == []
    assert mcp._play("press_buttons", {}, call, operator=True)["status"] == "done"
    assert played == ["pressed"]

    resumed = set_paused(False, "menu verified", refresh=lambda: {"mode": "overworld", "pos": [2, 3]})
    assert resumed["state"]["pos"] == [2, 3]
    assert mcp._play("walk_to", {}, call)["status"] == "done"
    assert [e["type"] for e in EventLog(run.dir / "events.jsonl").since(None)] == ["operator_pause", "operator_resume"]

    set_paused(True, "another pause")
    session.write_text(json.dumps({"pid": 124, "rom_id": "rom", "run_id": "run-a"}))
    assert mcp._play("walk_to", {}, call)["status"] == "done"


def test_resume_with_an_unrecognized_screen_keeps_pause(tmp_path, monkeypatch):
    import pytest

    from pipeline.run.control import operator_state, set_paused

    session, _ = _session(tmp_path, monkeypatch)
    set_paused(True, "checking unknown screen")
    with pytest.raises(ValueError, match="screen"):
        set_paused(False, "continue", refresh=lambda: {"mode": "unknown"})
    assert operator_state(session.read_text())["paused"] is True


def test_recovery_invalidates_cached_context_and_preserves_pause(tmp_path, monkeypatch):
    from pipeline.run.control import mark_recovery, operator_state, set_paused

    session, _ = _session(tmp_path, monkeypatch)
    set_paused(True, "recover crashed goal")
    stamp = mcp._profile_stamp("rom")
    mark_recovery()
    assert mcp._profile_stamp("rom") != stamp
    assert operator_state(session.read_text())["paused"] is True


def test_operator_commands_record_handoff_and_use_the_session_rom(tmp_path, monkeypatch, capsys):
    from pipeline.cli import main

    _, run = _session(tmp_path, monkeypatch)
    monkeypatch.setenv("NUZ_ROM_ID", "stale")
    monkeypatch.setattr(mcp, "operator_snapshot", lambda: {"mode": "overworld", "pos": [2, 3]})
    seen = []
    monkeypatch.setattr(mcp, "_press_buttons", lambda seq, **kw: seen.append((seq, kw)) or {"status": "done"})

    assert main(["operator", "pause", "--reason", "puzzle"]) == 0
    assert main(["operator", "press", '[{"keys":["Up"]}]', "--reason", "move one tile"]) == 0
    assert main(["operator", "resume", "--reason", "puzzle done"]) == 0

    assert seen == [([{"keys": ["Up"]}], {"operator": True, "reason": "move one tile"})]
    assert os.environ["NUZ_ROM_ID"] == "rom"
    assert "overworld" in capsys.readouterr().out
    assert [e["type"] for e in EventLog(run.dir / "events.jsonl").since(None)] == ["operator_pause", "operator_resume"]


def test_pause_waits_until_the_current_goal_releases_input(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from pipeline.run.control import operation_lock, operator_state, set_paused

    session, _ = _session(tmp_path, monkeypatch)
    starting = Event()

    def pause():
        starting.set()
        return set_paused(True, "current goal must finish")

    with ThreadPoolExecutor() as pool:
        with operation_lock():
            pending = pool.submit(pause)
            assert starting.wait(5)
            assert not pending.done()
            assert operator_state(session.read_text()) == {}
        assert pending.result(timeout=5)["paused"] is True


def test_invalid_edited_rules_fail_closed_without_using_old_rules(tmp_path, monkeypatch):
    _, run = _session(tmp_path, monkeypatch)
    monkeypatch.setattr(mcp, "_get_ctx", lambda: (None, None, None))
    rules = run.dir / "rules.yaml"
    rules.write_text("encounters: {}\n")
    mcp._recorder()
    rules.write_text("[]\n")
    ran = []
    out = mcp._play("walk_to", {}, lambda: ran.append(True))
    assert "invalid rules.yaml" in out["error"]
    assert not ran
