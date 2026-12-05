import hashlib
import json
from pathlib import Path

import pytest

from pipeline.emu.client import EmuClient, KeyPress
from pipeline.run.context import RunRef


def _state(frame, ram="11111111"):
    return {"frame": frame, "ram": ram, "keys": 0}


def _local_session(tmp_path, monkeypatch):
    from pipeline.launch import launch

    run = RunRef("red-build", "test", tmp_path / "run")
    run.dir.mkdir()
    rom = tmp_path / "test.gba"
    rom.write_bytes(b"123456789")  # known CRC32 cbf43926
    monkeypatch.setattr(launch, "find_rom", lambda rom_id: rom)
    monkeypatch.setattr(launch, "SESSION", tmp_path / "live" / "session.json")
    launch.SESSION.parent.mkdir()
    launch.SESSION.write_text(json.dumps({
        "rom_id": run.rom_id, "run_id": run.run_id, "port": 38888, "emulator_sha256": "a" * 64,
    }))
    return run, rom


class _Transport(EmuClient):
    def __init__(self):
        super().__init__(port=38888)
        self.commands = []

    def _request_once(self, payload, frames=0):
        self.commands.append(payload)
        command = payload["cmd"]
        args = payload["args"]
        if command == "trace_identity":
            return {"result": {"protocol": 1, "rom_crc32": "cbf43926", "isolated": False}}
        if command == "trace_anchor":
            Path(args["path"]).write_bytes(b"checkpoint")
            return {"result": _state(20)}
        if command == "trace_probe":
            return {"result": _state(32, "33333333")}
        return {"result": {"frame": 29, "trace": {"before": _state(24), "after": _state(29, "22222222")}}}


def test_one_goal_capture_has_real_applied_frames_and_holds(tmp_path, monkeypatch):
    from pipeline.run import replay

    run, _ = _local_session(tmp_path, monkeypatch)
    trace = replay.arm_capture(run, "ledge walk", tool="walk")
    client = _Transport()
    assert replay.capture_goal(client, run, "battle", lambda: "other goal") == "other goal"
    assert client.commands == []
    result = replay.capture_goal(client, run, "walk", lambda: {
        "frame": client.press([KeyPress(("Right",), hold=3, release=2)]), "status": "failed", "reason": "stuck",
    })

    assert result["capture"] == {"path": str(trace), "replayable": True}
    saved = json.loads(trace.read_text())
    assert saved["start"] == _state(20)
    assert saved["end"] == _state(32, "33333333")
    assert saved["commands"] == [{
        "command": "press",
        "args": {"seq": [{"keys": ["Right"], "hold": 3, "release": 2}]},
        "planned_frames": 5,
        "before": _state(24),
        "after": _state(29, "22222222"),
    }]
    assert saved["status"] == "failed" and saved["reason"] == "stuck"
    assert replay.capture_goal(client, run, "walk", lambda: "next goal") == "next goal"
    assert len([p for p in client.commands if p["cmd"] == "trace_anchor"]) == 1


def test_capture_reports_limit_without_stopping_goal(tmp_path, monkeypatch):
    from pipeline.run import replay

    run, _ = _local_session(tmp_path, monkeypatch)
    monkeypatch.setattr(replay, "MAX_COMMANDS", 1)
    trace = replay.arm_capture(run, "over limit")
    client = _Transport()

    def goal():
        client.advance(5)
        client.advance(5)
        return {"status": "failed"}

    result = replay.capture_goal(client, run, "walk", goal)

    saved = json.loads(trace.read_text())
    assert len(saved["commands"]) == 1
    assert "limit" in saved["problem"]
    assert result["capture"]["replayable"] is False
    assert len([p for p in client.commands if p["cmd"] == "advance"]) == 2
    assert not client.commands[-1]["args"].get("trace")


def test_replay_refuses_rom_mismatch_before_starting_any_emulator(tmp_path, monkeypatch):
    from pipeline.launch import launch
    from pipeline.run import replay

    run, rom = _local_session(tmp_path, monkeypatch)
    trace = replay.arm_capture(run, "mismatched")
    replay.capture_goal(_Transport(), run, "walk", lambda: {"status": "failed"})
    rom.write_bytes(b"different ROM")
    monkeypatch.setattr(replay.subprocess, "Popen", lambda *a, **kw: pytest.fail("emulator started"))

    with pytest.raises(ValueError, match="ROM build"):
        replay.play_trace(run.rom_id, trace)
    assert launch.SESSION.is_file()


def test_replay_waits_original_frame_gaps_in_one_guarded_job(tmp_path, monkeypatch):
    from pipeline.run import replay

    _local_session(tmp_path, monkeypatch)
    checkpoint = tmp_path / "isolated" / "start.ss0"
    trace = {
        "start": _state(20),
        "commands": [{
            "command": "press",
            "args": {"seq": [{"keys": ["Right"], "hold": 3, "release": 2}]},
            "planned_frames": 5,
            "before": _state(24),
            "after": _state(29, "22222222"),
        }],
        "end": _state(32, "33333333"),
    }

    assert replay.playback_commands(trace, checkpoint) == [
        ("trace_restore", {"path": str(checkpoint), "state": _state(20)}),
        ("advance", {"frames": 4}),
        ("press", {"seq": [{"keys": ["Right"], "hold": 3, "release": 2}], "trace": True,
                   "expect": {"before": _state(4), "after": _state(9, "22222222")}}),
        ("advance", {"frames": 3}),
        ("trace_check", {"state": _state(12, "33333333")}),
    ]


def test_replay_rejects_timing_that_cannot_fit_between_recorded_frames(tmp_path):
    from pipeline.run import replay

    trace = {"start": _state(20), "end": _state(32), "commands": [{
        "command": "advance", "args": {"frames": 10}, "planned_frames": 10,
        "before": _state(24), "after": _state(29),
    }]}
    with pytest.raises(ValueError, match="timing"):
        replay.playback_commands(trace, tmp_path / "start.ss0")


def test_replay_requires_private_identity_before_sending_action_jobs(tmp_path, monkeypatch):
    from pipeline.emu.client import BridgeError
    from pipeline.launch import launch
    from pipeline.run import replay

    run, rom = _local_session(tmp_path, monkeypatch)
    trace = replay.arm_capture(run, "private")
    capture = _Transport()
    replay.capture_goal(capture, run, "walk", lambda: {"status": "failed"})
    binary = tmp_path / "mgba"
    binary.write_bytes(b"emulator")
    binary.chmod(0o700)
    config = json.loads(trace.read_text())
    config["emulator_sha256"] = hashlib.sha256(b"emulator").hexdigest()
    trace.write_text(json.dumps(config))
    original_session = launch.SESSION.read_bytes()
    monkeypatch.setattr(launch, "mgba_binary", lambda: str(binary))
    monkeypatch.setattr(launch, "supports_script_flag", lambda _: True)
    monkeypatch.setattr(replay, "_private_port", lambda: 40001)
    observed = {}

    class Process:
        def poll(self):
            return None

        def terminate(self):
            observed["terminated"] = True

        def wait(self, timeout):
            return 0

    def start(cmd, *, cwd, **opts):
        observed["cwd"] = cwd
        assert (cwd / "portable.ini").is_file()
        assert Path(cmd[-1]).parent == cwd and Path(cmd[-1]).read_bytes() == rom.read_bytes()
        assert f"savegamePath={cwd}" in cmd
        private_script = Path(cmd[-2]).read_text()
        assert f'token = "{observed["token"]}"' in private_script
        assert "port = 40001" in private_script
        return Process()

    class Client:
        def __init__(self, *, port, timeout, replay_token):
            assert port == 40001 and port != capture.port
            observed["token"] = replay_token

        def _call(self, command):
            assert command == "trace_identity"
            return {"protocol": 1, "rom_crc32": "cbf43926", "isolated": observed["isolated"]}

        def batch(self, commands):
            assert observed["isolated"] is True
            assert commands[0][0] == "trace_restore"
            assert Path(commands[0][1]["path"]).parent == observed["cwd"]
            raise BridgeError("replay divergence at goal end")

        def close(self):
            observed["closed"] = True

    monkeypatch.setattr(replay, "EmuClient", Client)
    monkeypatch.setattr(replay.subprocess, "Popen", start)
    observed["isolated"] = False
    with pytest.raises(ValueError, match="private replay bridge"):
        replay.play_trace(run.rom_id, trace)
    assert observed["closed"] and observed["terminated"] and not observed["cwd"].exists()
    observed["isolated"] = True
    with pytest.raises(BridgeError, match="divergence"):
        replay.play_trace(run.rom_id, trace)
    assert launch.SESSION.read_bytes() == original_session
    assert not observed["cwd"].exists()
