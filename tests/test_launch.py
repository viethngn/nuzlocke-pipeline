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
