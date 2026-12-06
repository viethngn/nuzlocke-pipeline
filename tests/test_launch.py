import socket
import pytest

from pipeline.launch import launch


def test_port_in_use_detects_listener():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen()
    try:
        assert launch.port_in_use(s.getsockname()[1]) is True
    finally:
        s.close()


def test_port_in_use_false_when_free():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    assert launch.port_in_use(port) is False


def test_start_refuses_when_port_busy(monkeypatch):
    monkeypatch.delenv("NUZ_BRIDGE_PORT", raising=False)
    monkeypatch.setattr(launch, "port_in_use", lambda port: True)
    with pytest.raises(SystemExit) as e:
        launch.start("seaglass-3.0-b9f4d332", None, False)
    assert str(e.value) == "port 8888 in use: another mGBA/bridge is running (run ./stop.sh)"


def test_start_rejects_unknown_rom_dir(monkeypatch):
    monkeypatch.setattr(launch, "port_in_use", lambda port: False)
    with pytest.raises(SystemExit) as e:
        launch.start("no-such-rom-00000000", None, False)
    assert "no-such-rom-00000000" in str(e.value)


def test_ensure_calc_deps_skips_when_installed(monkeypatch, tmp_path):
    (tmp_path / "node_modules").mkdir()
    monkeypatch.setattr(launch, "CALC_DIR", tmp_path)
    calls = []
    monkeypatch.setattr(launch.subprocess, "run", lambda *a, **k: calls.append(a))
    launch.ensure_calc_deps()
    assert calls == []


def test_ensure_calc_deps_runs_npm_ci_when_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(launch, "CALC_DIR", tmp_path)
    monkeypatch.setattr(launch.shutil, "which", lambda name: "/usr/bin/npm")
    calls = []

    class R:
        returncode = 0

    monkeypatch.setattr(launch.subprocess, "run", lambda cmd, **k: calls.append(cmd) or R())
    launch.ensure_calc_deps()
    assert calls == [["/usr/bin/npm", "ci", "--prefix", str(tmp_path)]]


def test_ensure_calc_deps_warns_without_npm(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(launch, "CALC_DIR", tmp_path)
    monkeypatch.setattr(launch.shutil, "which", lambda name: None)
    monkeypatch.setattr(launch.subprocess, "run", lambda *a, **k: pytest.fail("should not run"))
    launch.ensure_calc_deps()
    assert "npm not found" in capsys.readouterr().out


def _stop_with(monkeypatch, tmp_path, session_text, ps_out=""):
    sess = tmp_path / "session.json"
    sess.write_text(session_text)
    monkeypatch.setattr(launch, "SESSION", sess)
    runs, kills = [], []
    monkeypatch.setattr(launch.subprocess, "run",
                        lambda cmd, **k: runs.append(cmd) or type("R", (), {"stdout": ps_out})())
    monkeypatch.setattr(launch.os, "kill", lambda pid, sig: kills.append(pid))
    launch.stop()
    return runs, kills, sess


def test_stop_survives_a_corrupt_session_and_kills_only_the_bridge_mgba(monkeypatch, tmp_path):
    runs, kills, sess = _stop_with(monkeypatch, tmp_path, '{"rom_id": "x", "ru')     # half-written
    assert not kills and not sess.exists()
    assert runs == [["pkill", "-f", "--", f"--script {launch.BRIDGE_LUA}"]]       # not every mGBA on the machine


def test_stop_kills_the_session_pid(monkeypatch, tmp_path):
    runs, kills, _ = _stop_with(monkeypatch, tmp_path, '{"pid": 4242}', ps_out=launch.mgba_binary() + " --script x")
    assert kills == [4242] and not any(c[0] == "pkill" for c in runs)


def _start_with(monkeypatch, tmp_path, bridge):
    """Run start() with a fake mGBA (no --script) and a fake bridge wait; returns the fake process."""
    class Proc:
        pid = 4242
        terminated = False

        def terminate(self):
            self.terminated = True

    proc = Proc()
    monkeypatch.setattr(launch, "port_in_use", lambda port: False)
    monkeypatch.setattr(launch, "find_rom", lambda rom_id: tmp_path / "rom.gba")
    monkeypatch.setattr(launch, "ensure_calc_deps", lambda: None)
    monkeypatch.setattr(launch, "SESSION", tmp_path / ".nuz" / "session.json")
    monkeypatch.setattr(launch, "LOG", tmp_path / "mgba.log")
    monkeypatch.setattr(launch, "mgba_binary", lambda: "/fake/mgba")
    monkeypatch.setattr(launch, "supports_script_flag", lambda mgba: False)
    monkeypatch.setattr(launch.subprocess, "Popen", lambda *a, **k: proc)
    monkeypatch.setattr(launch, "wait_for_bridge", bridge)
    return proc


def test_start_terminates_mgba_when_bridge_never_answers(monkeypatch, tmp_path):
    def timeout(_):
        raise SystemExit("bridge did not answer")
    proc = _start_with(monkeypatch, tmp_path, timeout)
    with pytest.raises(SystemExit):
        launch.start("x", None, recover=False)
    assert proc.terminated                      # no session.json and no --script: stop.sh could never kill it
    assert not (tmp_path / ".nuz" / "session.json").exists()


def test_start_keeps_mgba_when_bridge_answers(monkeypatch, tmp_path):
    proc = _start_with(monkeypatch, tmp_path, lambda _: {"title": "T", "code": "C", "frame": 1})
    launch.start("x", None, recover=False)
    assert not proc.terminated
    assert '"pid": 4242' in (tmp_path / ".nuz" / "session.json").read_text()


# start refuses a run id with no run.json before it creates or starts anything (commit c1747b44)
@pytest.fixture
def run_env(monkeypatch, tmp_path):
    """A temp rom dir (rom/t.gba + shared t.sav), fake mGBA and bridge; returns (tmp_path, popen calls)."""
    (tmp_path / "rom").mkdir()
    (tmp_path / "rom" / "t.gba").write_bytes(b"rom")
    (tmp_path / "rom" / "t.sav").write_bytes(b"sav")        # so a real start copies it into runs/<id>/saves/
    calls = []
    monkeypatch.setattr(launch, "rom_dir", lambda rom_id: tmp_path)
    monkeypatch.setattr(launch, "port_in_use", lambda port: False)
    monkeypatch.setattr(launch, "ensure_calc_deps", lambda: None)
    monkeypatch.setattr(launch, "SESSION", tmp_path / ".nuz" / "session.json")
    monkeypatch.setattr(launch, "LOG", tmp_path / "mgba.log")
    monkeypatch.setattr(launch, "mgba_binary", lambda: "/fake/mgba")
    monkeypatch.setattr(launch, "supports_script_flag", lambda mgba: True)
    monkeypatch.setattr(launch.subprocess, "Popen", lambda cmd, **k: calls.append(cmd) or type("P", (), {"pid": 7})())
    monkeypatch.setattr(launch, "wait_for_bridge", lambda t: {"title": "T", "code": "C", "frame": 1})
    return tmp_path, calls


def _run(root, run_id):
    (root / "runs" / run_id).mkdir(parents=True)
    (root / "runs" / run_id / "run.json").write_text("{}")


def _refused(root, calls, run_id):
    assert calls == []
    assert not (root / ".nuz" / "session.json").exists()
    assert not (root / "runs" / run_id / "saves").exists()


def test_existing_run_starts(run_env):
    root, calls = run_env
    _run(root, "tides-05")
    launch.start("t", "tides-05", False)
    assert len(calls) == 1
    assert (root / "runs" / "tides-05" / "saves" / "t.sav").read_bytes() == b"sav"
    assert '"run_id": "tides-05"' in (root / ".nuz" / "session.json").read_text()


def test_existing_run_starts_with_recover(run_env, monkeypatch):
    root, calls = run_env
    _run(root, "tides-05")
    seen = []

    class Client:
        def close(self):
            seen.append("closed")

    monkeypatch.setattr(launch, "EmuClient", Client)
    monkeypatch.setattr("pipeline.run.saves.recover", lambda client, rd, reason: seen.append((rd.name, reason)) or "s1")
    launch.start("t", "tides-05", True, reason="crash")
    assert len(calls) == 1 and seen == [("tides-05", "crash"), "closed"]


def test_no_run_id_skips_check(run_env, monkeypatch):
    root, calls = run_env
    monkeypatch.setattr(launch, "check_run", lambda *a: pytest.fail("check_run called without a run id"))
    launch.start("t", None, False)
    assert len(calls) == 1


def test_folder_without_run_json_refused(run_env):
    root, calls = run_env
    (root / "runs" / "tides-05").mkdir(parents=True)
    with pytest.raises(SystemExit) as e:
        launch.start("t", "tides-05", False)
    assert "has no run.json" in str(e.value)
    assert "nuz new-run t tides-05 --adopt" in str(e.value)
    _refused(root, calls, "tides-05")


def test_missing_run_suggests_close_runs_with_run_json(run_env):
    root, calls = run_env
    for r in ("tides-05", "tides-06", "tides-07", "tides-08"):
        _run(root, r)
    (root / "runs" / "tides-5x").mkdir()                  # close, but no run.json: never suggested
    with pytest.raises(SystemExit) as e:
        launch.start("t", "tides-5", False)
    msg = str(e.value)
    assert msg.startswith("no run 'tides-5' for t (did you mean tides-05")
    assert "tides-5x" not in msg
    suggested = msg.split("did you mean ")[1].split("?")[0].split(", ")
    assert len(suggested) <= 3 and suggested[0] == "tides-05"
    assert msg.endswith("; to start a new one: uv run nuz new-run t tides-5")
    _refused(root, calls, "tides-5")


def test_missing_run_nothing_close(run_env):
    root, calls = run_env
    _run(root, "tides-05")
    with pytest.raises(SystemExit) as e:
        launch.start("t", "zzzzzzzz", False)
    assert "did you mean" not in str(e.value)
    assert str(e.value).startswith("no run 'zzzzzzzz' for t;")
    _refused(root, calls, "zzzzzzzz")


def test_missing_run_with_no_runs_folder(run_env):
    root, calls = run_env
    with pytest.raises(SystemExit) as e:
        launch.start("t", "tides-05", False)
    assert "did you mean" not in str(e.value)
    _refused(root, calls, "tides-05")


def test_port_in_use_refused_before_run_check(run_env, monkeypatch):
    root, calls = run_env
    monkeypatch.setattr(launch, "port_in_use", lambda port: True)
    with pytest.raises(SystemExit) as e:
        launch.start("t", "nope", False)
    assert "in use" in str(e.value)
    _refused(root, calls, "nope")


def test_unknown_rom_refused_before_run_check(run_env, monkeypatch, tmp_path_factory):
    root, calls = run_env
    empty = tmp_path_factory.mktemp("norom")
    monkeypatch.setattr(launch, "rom_dir", lambda rom_id: empty)
    with pytest.raises(SystemExit) as e:
        launch.start("t", "nope", False)
    assert "unknown rom id 't'" in str(e.value)
    _refused(root, calls, "nope")


@pytest.mark.parametrize("last", [{"type": "goal_start", "data": {"tool": "walk_to"}},
                                  {"type": "goal_end", "data": {"tool": "walk_to", "status": "error"}}])
def test_stop_saves_a_state_before_killing_even_after_an_unfinished_goal(monkeypatch, tmp_path, last):
    import json
    run = tmp_path / "roms" / "x" / "runs" / "run-001"
    run.mkdir(parents=True)
    (run / "events.jsonl").write_text(json.dumps({"id": "e000001", **last}) + "\n")
    monkeypatch.setattr(launch, "rom_dir", lambda rom: tmp_path / "roms" / rom)
    order = []

    class Client:
        def __init__(self, **kw): pass
        def ping(self): pass
        def save_state(self, path): order.append(("save", path))
        def close(self): pass

    monkeypatch.setattr(launch, "EmuClient", Client)
    monkeypatch.setattr(launch, "_kill_mgba", lambda pid: order.append(("kill", pid)))
    sess = tmp_path / "session.json"
    sess.write_text('{"pid": 7, "rom_id": "x", "run_id": "run-001"}')
    monkeypatch.setattr(launch, "SESSION", sess)
    launch.stop()
    assert [o[0] for o in order] == ["save", "kill"]
    assert order[0][1].startswith(str(run / "saves" / "stop-")) and not sess.exists()
