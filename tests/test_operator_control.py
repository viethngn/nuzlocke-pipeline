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


def test_cli_recover_works_while_paused_and_keeps_the_pause(tmp_path, monkeypatch, capsys):
    import pipeline.emu.client as emu
    from pipeline.cli import main
    from pipeline.run.control import operator_state, set_paused

    session, run = _session(tmp_path, monkeypatch)
    (run.dir / "saves").mkdir()
    (run.dir / "saves" / "stop-x.ss0").write_bytes(b"1")
    loaded = []
    monkeypatch.setattr(emu, "EmuClient", lambda **kw: NS(load_state=loaded.append, close=lambda: None))
    set_paused(True, "crashed goal")
    before = json.loads(session.with_name("operator.json").read_text())["revision"]
    stamp = mcp._profile_stamp("rom")

    assert main(["recover", "rom", "run-a", "--reason", "crash"]) == 0, capsys.readouterr().err
    assert loaded == [str(run.dir / "saves" / "stop-x.ss0")]
    state = operator_state(session.read_text())
    assert state["paused"] is True and state["revision"] == before + 1
    assert mcp._profile_stamp("rom") != stamp
    assert [e["type"] for e in EventLog(run.dir / "events.jsonl").since(None)] == ["operator_pause", "recovery"]


def test_forced_resume_needs_a_reason_and_is_logged_as_forced(tmp_path, monkeypatch):
    import pytest

    from pipeline.cli import main
    from pipeline.run.control import operator_state, set_paused

    session, run = _session(tmp_path, monkeypatch)
    set_paused(True, "stuck on an unknown screen")
    with pytest.raises(ValueError, match="reason"):
        set_paused(False, "  ", refresh=lambda: {"mode": "unknown"}, force=True)
    monkeypatch.setattr(mcp, "operator_snapshot", lambda: {"mode": "unknown"})
    assert main(["operator", "resume", "--reason", "screen is fine"]) == 2      # unforced: still paused
    assert operator_state(session.read_text())["paused"] is True
    assert main(["operator", "resume", "--force", "--reason", "screen is fine"]) == 0
    assert operator_state(session.read_text())["paused"] is False
    events = EventLog(run.dir / "events.jsonl").since(None)
    assert [e["type"] for e in events] == ["operator_pause", "operator_resume"]
    assert events[-1]["data"]["forced"] is True and events[-1]["data"]["state"] == {"mode": "unknown"}


def _hold_lock_in_another_process(session):
    import subprocess
    import sys

    lock = session.with_name("operation.lock")
    proc = subprocess.Popen(
        [sys.executable, "-c", "import fcntl,sys; h=open(sys.argv[1],'a'); fcntl.flock(h,fcntl.LOCK_EX);"
         " print('held',flush=True); sys.stdin.read()", str(lock)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "held"
    return proc


def _call(name, args):
    import asyncio

    res = asyncio.run(mcp.mcp.call_tool(name, args))
    return json.loads(res.content[0].text)


def test_read_only_tools_answer_while_another_process_holds_the_lock_and_play_tools_wait(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    session, run = _session(tmp_path, monkeypatch)
    monkeypatch.setattr(mcp, "_press_buttons", lambda seq, **kw: {"status": "done"})
    before = sorted(p.name for p in run.dir.rglob("*"))
    proc = _hold_lock_in_another_process(session)
    try:
        with ThreadPoolExecutor() as pool:
            looked = pool.submit(_call, "help", {})
            assert isinstance(looked.result(timeout=10), dict)              # [look]: no wait on the lock
            assert isinstance(pool.submit(_call, "running", {}).result(timeout=10), dict)
            pressed = pool.submit(_call, "press_buttons", {"seq": [{"keys": ["A"]}]})
            import time
            time.sleep(0.5)
            assert not pressed.done()                                         # [act] waits for the holder
            proc.stdin.close()
            assert pressed.result(timeout=10) == {"status": "done"}
    finally:
        proc.kill()
        proc.wait()
    assert sorted(p.name for p in run.dir.rglob("*")) == before            # read-only: no event or run file


def test_screenshot_still_waits_for_the_lock(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    session, _ = _session(tmp_path, monkeypatch)
    monkeypatch.setattr(mcp, "_get_ctx", lambda: (None, None, None))
    monkeypatch.setattr(mcp, "_recorder", lambda: NS(screenshot=lambda note: {"error": "stub"}))
    proc = _hold_lock_in_another_process(session)
    try:
        with ThreadPoolExecutor() as pool:
            shot = pool.submit(_call, "screenshot", {})
            import time
            time.sleep(0.5)
            assert not shot.done()
            proc.stdin.close()
            assert shot.result(timeout=10) == {"error": "stub"}
    finally:
        proc.kill()
        proc.wait()


def test_context_is_rebuilt_once_when_the_session_changes(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    session, _ = _session(tmp_path, monkeypatch)
    monkeypatch.setenv("NUZ_ROM_ID", "rom")
    clients, built = [], []

    def client(**kw):
        c = NS(port=kw.get("port"), closed=False)
        c.close = lambda: setattr(c, "closed", True)
        clients.append(c)
        return c

    def executor(c, p, rom):
        import time
        time.sleep(0.05)       # widen the window two refreshing threads would race in
        built.append(c)
        return NS(rom=rom)

    monkeypatch.setattr(mcp, "EmuClient", client)
    monkeypatch.setattr(mcp, "load_profile", lambda rom_id: {"rom": rom_id})
    monkeypatch.setattr(mcp, "check_rom", lambda c, p: None)
    monkeypatch.setattr(mcp, "find_rom", lambda rom_id: "rom.gba")
    monkeypatch.setattr(mcp, "RomImage", lambda path: path)
    monkeypatch.setattr(mcp, "Executor", executor)

    first = mcp._get_ctx()
    mcp._ctx["recorder"], mcp._ctx["recorder_key"] = "old", ("rom", "run-a")
    session.write_text(json.dumps({"pid": 124, "rom_id": "rom", "run_id": "run-a", "port": 8889}))
    with ThreadPoolExecutor(4) as pool:
        results = [f.result(timeout=10) for f in [pool.submit(mcp._get_ctx) for _ in range(4)]]
    assert len(built) == 2 and len({id(r[2]) for r in results}) == 1      # one rebuild for the new session
    assert results[0][2] is not first[2] and results[0][0].port == 8889
    assert clients[0].closed and "recorder" not in mcp._ctx


def test_battle_preview_waits_for_the_operation_lock(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from pipeline.run.control import operation_lock

    _session(tmp_path, monkeypatch)
    ran = Event()
    monkeypatch.setattr(mcp, "_get_ctx", lambda: (None, None, NS(battle_preview=lambda: ran.set() or {"ok": 1})))
    monkeypatch.setattr(mcp, "_recorder", lambda: NS(saw_preview=lambda out: None))
    with ThreadPoolExecutor() as pool:
        with operation_lock():
            pending = pool.submit(_call, "battle_preview", {})
            assert not ran.wait(0.5)                # a play goal holds the lock: preview waits
        assert pending.result(timeout=5) == {"ok": 1}
