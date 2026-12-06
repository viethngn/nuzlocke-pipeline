"""The nuz server follows .nuz/session.json: a run or emulator switch rebuilds the context (commit 2e490df2)."""

import json
import os
from types import SimpleNamespace as NS

import pytest

from pipeline import mcp_server, paths
from pipeline.emu import client as emu_client
from pipeline.launch import launch


@pytest.fixture(autouse=True)
def _clean():
    mcp_server._ctx.clear()
    yield
    mcp_server._ctx.clear()


@pytest.fixture
def env(monkeypatch, tmp_path, real_active_run):
    """_get_ctx's collaborators stubbed; SESSION points into tmp_path, the profile at tmp_path/r/profile.json."""
    seen = NS(closed=[], checks=[], clients=[])

    class Ex:
        def __init__(self, client, profile, rom):
            self.client, self.profile, self.battle = client, profile, NS(run_ledger=None)

        def close(self):
            seen.closed.append(self)

    class Client:
        def __init__(self, port=None):
            self.port = port
            self.closes = 0
            seen.clients.append(self)

        def close(self):
            self.closes += 1

    monkeypatch.setenv("NUZ_ROM_ID", "r")
    monkeypatch.setattr(launch, "SESSION", tmp_path / ".nuz" / "session.json")
    monkeypatch.setattr(paths, "rom_dir", lambda rid: tmp_path / rid)    # active_run's run_dir
    monkeypatch.setattr(mcp_server, "rom_dir", lambda rid: tmp_path / rid)
    monkeypatch.setattr(mcp_server, "load_profile", lambda rid: json.loads((tmp_path / rid / "profile.json").read_text()))
    monkeypatch.setattr(mcp_server, "EmuClient", Client)
    monkeypatch.setattr(mcp_server, "check_rom", lambda c, p: seen.checks.append(c))
    monkeypatch.setattr(mcp_server, "find_rom", lambda rid: "rom.gba")
    monkeypatch.setattr(mcp_server, "RomImage", lambda path: None)
    monkeypatch.setattr(mcp_server, "Executor", Ex)
    (tmp_path / "r").mkdir()
    (tmp_path / "r" / "profile.json").write_text(json.dumps({"v": 1}))
    seen.tmp = tmp_path
    return seen


def _session(_tmp, run_id="run-a", pid=100, started_at="2026-12-01T03:00:00", port=None):
    f = launch.SESSION
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"rom_id": "r", "run_id": run_id, "pid": pid, "started_at": started_at, "port": port}))


def test_run_switch_rebuilds_with_the_new_run_dir(env):
    _session(env.tmp, run_id="run-a")
    c1, _, ex1 = mcp_server._get_ctx()
    assert ex1.run_dir == env.tmp / "r" / "runs" / "run-a" and len(env.checks) == 1
    assert mcp_server._get_ctx()[2] is ex1 and len(env.checks) == 1       # unchanged session: same context

    _session(env.tmp, run_id="run-b")
    c2, _, ex2 = mcp_server._get_ctx()
    assert ex2 is not ex1 and ex2.run_dir == env.tmp / "r" / "runs" / "run-b"
    assert env.closed == [ex1] and len(env.checks) == 2                    # old executor closed; check_rom again
    assert c2 is c1 and c1.closes == 1                                     # socket closed, the object kept


def test_new_emulator_same_run_rebuilds_and_reconnects(env, monkeypatch):
    real = emu_client.EmuClient(port=1)
    old_sock = NS(closed=False)
    old_sock.close = lambda: setattr(old_sock, "closed", True)
    real._sock = old_sock
    monkeypatch.setattr(mcp_server, "EmuClient", lambda: real)
    _session(env.tmp, pid=100, started_at="t1")
    _, _, ex1 = mcp_server._get_ctx()

    _session(env.tmp, pid=200, started_at="t2")
    c2, _, ex2 = mcp_server._get_ctx()
    assert ex2 is not ex1 and env.closed == [ex1] and len(env.checks) == 2
    assert c2 is real and old_sock.closed and real._sock is None          # the old mGBA's socket dropped
    new_sock = object()
    monkeypatch.setattr(emu_client.socket, "create_connection", lambda *a, **kw: new_sock)
    assert real._connect() is new_sock                                    # the next call reconnects to the new mGBA
    assert ex2.run_dir == env.tmp / "r" / "runs" / "run-a"


def test_run_switch_revalidates_even_with_a_cached_open_battle(env):
    _session(env.tmp, run_id="run-a")
    c1, _, ex1 = mcp_server._get_ctx()
    mcp_server._ctx.update(recorder=NS(profile={"v": 1}, _open_battle="e000010"),
                           recorder_key=("r", "run-a"))

    _session(env.tmp, run_id="run-b")
    _, _, ex2 = mcp_server._get_ctx()

    assert ex2 is not ex1 and env.closed == [ex1] and c1.closes == 1
    assert ex2.run_dir == env.tmp / "r" / "runs" / "run-b"
    assert len(env.checks) == 2 and "recorder" not in mcp_server._ctx


def test_same_rom_session_switch_uses_the_recorded_bridge_port(env, monkeypatch):
    monkeypatch.setenv("NUZ_BRIDGE_PORT", "8999")
    _session(env.tmp, run_id="run-a", port=9001)
    c1, _, ex1 = mcp_server._get_ctx()
    assert c1.port == 9001

    _session(env.tmp, run_id="run-b", port=9002)
    c2, _, ex2 = mcp_server._get_ctx()
    assert c2.port == 9002 and c2 is not c1
    assert c1.closes == 1 and env.closed == [ex1] and env.checks == [c1, c2]
    assert ex2.run_dir == env.tmp / "r" / "runs" / "run-b"


def test_no_session_file_keeps_a_stable_context(env):
    assert not launch.SESSION.exists()
    stamp = mcp_server._profile_stamp("r")
    assert stamp is not None and stamp[2] is None and mcp_server._profile_stamp("r") == stamp
    c1, _, ex1 = mcp_server._get_ctx()
    assert ex1.run_dir is None
    for _ in range(3):
        assert mcp_server._get_ctx()[2] is ex1
    assert not env.closed and c1.closes == 0 and len(env.checks) == 1


def test_profile_change_still_rebuilds(env):
    _session(env.tmp)
    c1, p1, ex1 = mcp_server._get_ctx()
    f = env.tmp / "r" / "profile.json"
    f.write_text(json.dumps({"v": 2}))
    st = f.stat()
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))           # a new mtime even on a coarse clock
    c2, p2, ex2 = mcp_server._get_ctx()
    assert p1 == {"v": 1} and p2 == {"v": 2} and ex2 is not ex1 and ex2.profile == {"v": 2}
    assert env.closed == [ex1] and c2 is c1 and len(env.checks) == 2
