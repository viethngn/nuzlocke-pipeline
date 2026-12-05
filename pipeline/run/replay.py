"""Capture one goal locally and replay its frame timeline in a disposable emulator."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
import zlib
from pathlib import Path

from pipeline.emu.client import MAX_STEPS, BridgeError, BridgeTimeout, EmuClient, KeyPress, check_press
from pipeline.launch import launch
from pipeline.run.context import RunRef, _atomic_write

PROTOCOL = 1
MAX_COMMANDS = 128
MAX_FRAMES = 18_000
MAX_TRACE_BYTES = 256 * 1024
MAX_STATE_BYTES = 8 * 1024 * 1024
_PASSIVE = frozenset({"ping", "read_ranges", "screenshot", "save_state"})
_DIGEST = re.compile(r"[0-9a-f]{64}")
_HEX32 = re.compile(r"[0-9a-f]{8}")
_CAPTURE_ID = re.compile(r"[0-9a-f]{24}")


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _rom_identity(path: Path) -> tuple[str, str]:
    sha, crc = hashlib.sha256(), 0
    with path.open("rb") as stream:
        while chunk := stream.read(65536):
            sha.update(chunk)
            crc = zlib.crc32(chunk, crc)
    return sha.hexdigest(), f"{crc:08x}"


def _directory(run: RunRef) -> Path:
    return run.dir / "saves" / "replay"


def arm_capture(run: RunRef, label: str, *, tool: str | None = None) -> Path:
    """Reserve a one-shot trace for the run's next goal, optionally by tool name."""
    label = label.strip()
    if not label or len(label) > 100:
        raise ValueError("capture label must have 1–100 characters")
    directory = _directory(run)
    directory.mkdir(parents=True, exist_ok=True)
    capture_id = secrets.token_hex(12)
    try:
        with (directory / "pending.json").open("x", encoding="utf-8") as stream:
            json.dump({"id": capture_id, "label": label, "tool": tool}, stream)
    except FileExistsError as e:
        raise ValueError("this run already has an armed capture") from e
    return directory / capture_id / "trace.json"


def _evidence(raw) -> dict:
    if (not isinstance(raw, dict) or type(raw.get("frame")) is not int or raw["frame"] < 0
            or type(raw.get("keys")) is not int or not 0 <= raw["keys"] <= 1023
            or not isinstance(raw.get("ram"), str) or not _HEX32.fullmatch(raw["ram"])):
        raise ValueError("invalid emulator frame evidence")
    return {"frame": raw["frame"], "ram": raw["ram"], "keys": raw["keys"]}


def _input(command: str, args: dict) -> tuple[dict, int]:
    if command == "advance":
        frames = args.get("frames")
        if type(frames) is not int or not 0 <= frames <= MAX_FRAMES:
            raise ValueError("invalid captured advance duration")
        return {"frames": frames}, frames
    if command != "press" or not isinstance(args.get("seq"), list) or len(args["seq"]) > MAX_STEPS:
        raise ValueError("invalid captured input command")
    seq = []
    for step in args["seq"]:
        if (not isinstance(step, dict) or not isinstance(step.get("keys"), list)
                or len(step["keys"]) > 10 or not all(isinstance(k, str) for k in step["keys"])
                or type(step.get("hold")) is not int or type(step.get("release")) is not int):
            raise ValueError("invalid captured key hold")
        seq.append(KeyPress(tuple(step["keys"]), step["hold"], step["release"]))
    seq = check_press(seq)
    return {"seq": [{"keys": list(s.keys), "hold": s.hold, "release": s.release} for s in seq]}, sum(
        s.hold + s.release for s in seq
    )


class _Capture:
    def __init__(self, start):
        self.start = start
        self.commands = []
        self.problem = None
        self.bytes = 0

    def prepare(self, payload):
        if self.problem:
            return None
        requests = payload.get("batch", [payload])
        observed = []
        for index, request in enumerate(requests):
            command = request["cmd"]
            if command in _PASSIVE:
                continue
            try:
                args, frames = _input(command, request["args"])
            except (ValueError, BridgeError):
                self.problem = f"unsupported or out-of-bounds emulator command: {command}"
                return None
            observed.append((index, command, args, frames))
        if not observed:
            return None
        if len(self.commands) + len(observed) > MAX_COMMANDS:
            self.problem = "capture command limit reached"
            return None
        marked = list(requests)
        for index, command, args, _ in observed:
            marked[index] = {"cmd": command, "args": {**args, "trace": True}}
        return ({"batch": marked} if "batch" in payload else marked[0]), observed

    def record(self, observed, result, batch):
        results = result if batch else [result]
        try:
            for index, command, args, frames in observed:
                receipt = results[index]["trace"]
                before, after = _evidence(receipt["before"]), _evidence(receipt["after"])
                previous = self.commands[-1]["after"] if self.commands else self.start
                if not previous["frame"] <= before["frame"] <= after["frame"] <= self.start["frame"] + MAX_FRAMES:
                    self.problem = "capture frame limit or discontinuity"
                    return
                entry = {"command": command, "args": args, "planned_frames": frames,
                         "before": before, "after": after}
                self.bytes += len(json.dumps(entry, separators=(",", ":"))) + 1
                if self.bytes > MAX_TRACE_BYTES - 4096:
                    self.problem = "capture byte limit reached"
                    return
                self.commands.append(entry)
        except (IndexError, KeyError, TypeError, ValueError):
            self.problem = "emulator did not return valid input timing evidence"


def _matches(identity, rom_crc32, *, isolated: bool) -> bool:
    return (isinstance(identity, dict) and identity.get("protocol") == PROTOCOL
            and identity.get("isolated") is isolated and identity.get("rom_crc32") == rom_crc32)


def _begin(client: EmuClient, run: RunRef, trace: dict, checkpoint: Path) -> _Capture:
    session = launch._read_session()
    emulator = session.get("emulator_sha256")
    if ((session.get("rom_id"), session.get("run_id"), session.get("port")) != (run.rom_id, run.run_id, client.port)
            or not isinstance(emulator, str) or not _DIGEST.fullmatch(emulator)):
        raise ValueError("start the capture run with the current launcher to record its emulator build")
    rom_sha256, rom_crc32 = _rom_identity(launch.find_rom(run.rom_id))
    if not _matches(client._call("trace_identity"), rom_crc32, isolated=False):
        raise ValueError("active emulator ROM or trace bridge is incompatible")
    start = _evidence(client._call("trace_anchor", {"path": str(checkpoint), "rom_crc32": rom_crc32}))
    if start["keys"] != 0 or not 0 < checkpoint.stat().st_size <= MAX_STATE_BYTES:
        checkpoint.unlink(missing_ok=True)
        raise ValueError("capture requires a bounded anchor with no keys held")
    trace.update({"rom_sha256": rom_sha256, "rom_crc32": rom_crc32, "emulator_sha256": emulator,
                  "start": start, "anchor_sha256": _sha256(checkpoint)})
    return _Capture(start)


def capture_goal(client: EmuClient, run: RunRef | None, tool: str, call):
    """Consume one armed trace around a recorder goal. Capture failure leaves play available."""
    if run is None:
        return call()
    directory = _directory(run)
    pending = directory / "pending.json"
    try:
        with pending.open("rb") as stream:
            request = json.loads(stream.read(1024))
        if not isinstance(request.get("label"), str) or len(request["label"]) > 100:
            return call()
        if request["tool"] not in (None, tool) or not _CAPTURE_ID.fullmatch(request["id"]):
            return call()
        pending.unlink()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return call()
    path = directory / request["id"] / "trace.json"
    trace = {"version": PROTOCOL, "label": request["label"], "tool": tool, "rom_id": run.rom_id}
    checkpoint = path.with_name("start.ss0")
    capture = None
    result = None
    try:
        try:
            path.parent.mkdir(mode=0o700)
            capture = _begin(client, run, trace, checkpoint)
        except (OSError, ValueError, BridgeError, BridgeTimeout, SystemExit) as e:
            trace["problem"] = str(e)[:500]
        if capture is None:
            result = call()
        else:
            with client.trace_commands(capture):
                result = call()
        if isinstance(result, dict):
            trace.update(status=str(result.get("status"))[:100], reason=str(result.get("reason") or "")[:500])
    except BaseException as e:
        trace.update(status="error", reason=f"{type(e).__name__}: {e}"[:500])
        raise
    finally:
        if capture is not None:
            trace["commands"] = capture.commands
            if capture.problem:
                trace["problem"] = capture.problem
            else:
                try:
                    trace["end"] = _evidence(client._call("trace_probe", {"rom_crc32": trace["rom_crc32"]}))
                    playback_commands(trace, checkpoint)
                except (OSError, ValueError, BridgeError, BridgeTimeout) as e:
                    trace["problem"] = str(e)[:500]
        try:
            _atomic_write(path, json.dumps(trace, separators=(",", ":")) + "\n")
        except OSError as e:
            trace["problem"] = str(e)[:500]
    if isinstance(result, dict):
        result = {**result, "capture": {"path": str(path), "replayable": "problem" not in trace}}
    return result


def playback_commands(trace: dict, checkpoint: Path) -> list[tuple[str, dict]]:
    """Validate an untrusted trace and compile only timed presses, waits and evidence checks."""
    start = _evidence(trace.get("start"))
    end = _evidence(trace.get("end"))
    records = trace.get("commands")
    if (not isinstance(records, list) or len(records) > MAX_COMMANDS or start["keys"] != 0
            or not start["frame"] <= end["frame"] <= start["frame"] + MAX_FRAMES):
        raise ValueError("trace exceeds its command or frame limit")

    commands = [("trace_restore", {"path": str(checkpoint), "state": start})]
    cursor = start["frame"]
    for entry in records:
        if not isinstance(entry, dict) or not isinstance(entry.get("args"), dict):
            raise ValueError("invalid trace command")
        command = entry.get("command")
        args, planned = _input(command, entry["args"])
        before, after = _evidence(entry.get("before")), _evidence(entry.get("after"))
        if (not cursor <= before["frame"] <= after["frame"] <= end["frame"]
                or type(entry.get("planned_frames")) is not int or planned != entry["planned_frames"]
                or planned > after["frame"] - before["frame"]):
            raise ValueError("trace timing is inconsistent")
        if before["frame"] > cursor:
            commands.append(("advance", {"frames": before["frame"] - cursor}))
        expect = {phase: {**evidence, "frame": evidence["frame"] - start["frame"]}
                  for phase, evidence in (("before", before), ("after", after))}
        commands.append((command, {**args, "trace": True, "expect": expect}))
        cursor = after["frame"]
    if end["frame"] > cursor:
        commands.append(("advance", {"frames": end["frame"] - cursor}))
    commands.append(("trace_check", {"state": {**end, "frame": end["frame"] - start["frame"]}}))
    return commands


def _private_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _await_private(client: EmuClient, proc, crc32: str) -> None:
    deadline = time.monotonic() + 20
    while proc.poll() is None and time.monotonic() < deadline:
        try:
            identity = client._call("trace_identity")
        except (OSError, BridgeTimeout):
            time.sleep(0.2)
        else:
            if _matches(identity, crc32, isolated=True):
                return
            break
    raise ValueError("could not verify a private replay bridge for this ROM build")


def play_trace(rom_id: str, trace_path: Path) -> dict:
    """Start and dispose of a separate mGBA instance, with a private port, token and file paths."""
    trace_path = Path(trace_path).resolve()
    with trace_path.open("rb") as stream:
        raw = stream.read(MAX_TRACE_BYTES + 1)
    if len(raw) > MAX_TRACE_BYTES:
        raise ValueError("trace file exceeds its size limit")
    trace = json.loads(raw)
    if (not isinstance(trace, dict) or trace.get("version") != PROTOCOL or trace.get("rom_id") != rom_id
            or not isinstance(trace.get("label"), str) or not 0 < len(trace["label"]) <= 100
            or "problem" in trace):
        raise ValueError("trace is incomplete, incompatible or for a different ROM")
    rom = launch.find_rom(rom_id)
    sha256, crc32 = _rom_identity(rom)
    if sha256 != trace.get("rom_sha256") or crc32 != trace.get("rom_crc32"):
        raise ValueError("ROM build does not match the trace")
    binary = shutil.which(launch.mgba_binary())
    if not binary or _sha256(Path(binary)) != trace.get("emulator_sha256"):
        raise ValueError("mGBA emulator build does not match the trace")
    checkpoint = trace_path.with_name("start.ss0")
    if not 0 < checkpoint.stat().st_size <= MAX_STATE_BYTES or _sha256(checkpoint) != trace.get("anchor_sha256"):
        raise ValueError("trace checkpoint is missing, oversized or has a different checksum")
    if not launch.supports_script_flag(binary):
        raise ValueError("isolated replay requires mGBA with the --script option")
    with tempfile.TemporaryDirectory(prefix="nuz-replay-") as tmp:
        root = Path(tmp)
        private_rom, private_state = root / "replay.gba", root / "start.ss0"
        shutil.copyfile(rom, private_rom)
        shutil.copyfile(checkpoint, private_state)
        if _sha256(private_rom) != sha256 or _sha256(private_state) != trace["anchor_sha256"]:
            raise ValueError("ROM or checkpoint changed while preparing the isolated replay")
        commands = playback_commands(trace, private_state)
        port, token = _private_port(), secrets.token_hex(32)
        bridge = root / "replay-bridge.lua"
        bridge.write_text(f'NUZ_BRIDGE_ISOLATION = {{port = {port}, token = "{token}"}}\n'
                          + launch.BRIDGE_LUA.read_text())
        shutil.copyfile(launch.BRIDGE_LUA.with_name("json.lua"), root / "json.lua")
        (root / "portable.ini").touch()
        settings = [arg for key in ("savegamePath", "savestatePath", "screenshotPath", "cheatsPath", "patchPath")
                    for arg in ("-C", f"{key}={root}")]
        env = {**os.environ, "XDG_CONFIG_HOME": tmp, "XDG_DATA_HOME": tmp, "XDG_CACHE_HOME": tmp}
        client = EmuClient(port=port, timeout=2, replay_token=token)
        with (root / "mgba.log").open("wb") as log:
            proc = subprocess.Popen([binary, *settings, "--script", str(bridge), str(private_rom)],
                                    cwd=root, env=env, stdout=log, stderr=log, start_new_session=True)
            try:
                _await_private(client, proc, crc32)
                client.batch(commands)
            finally:
                client.close()
                if proc.poll() is None:
                    proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
    return {"label": trace["label"], "commands": len(trace["commands"]),
            "frames": trace["end"]["frame"] - trace["start"]["frame"]}
