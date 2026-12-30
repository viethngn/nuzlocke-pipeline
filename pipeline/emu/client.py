"""Blocking client for the nuz-bridge mGBA Lua server (newline-delimited JSON over TCP)."""

from __future__ import annotations

import json
import os
import socket
import threading
from dataclasses import dataclass
from pathlib import Path


class BridgeError(Exception):
    """The bridge answered with ok=false."""


class BridgeTimeout(Exception):
    """No response from the bridge in time."""


class _ClosedBeforeResponse(BridgeError):
    """Peer closed the socket before sending a response line."""


SYNC_CMDS = frozenset({"ping", "read_ranges", "screenshot", "save_state"})
SOFT_RESET = frozenset({"A", "B", "Start", "Select"})      # held together, the game soft-resets (unsaved progress lost)
MAX_HOLD = 120              # frames a key is held or released in one step (2 s); more wedges the bridge's queue
MAX_STEPS = 50
KEYS = ("A", "B", "Select", "Start", "Right", "Left", "Up", "Down", "R", "L")    # bridge.lua KEY_BIT names
_KEY_NAMES = {k.lower(): k for k in KEYS}


@dataclass(frozen=True)
class KeyPress:
    keys: tuple[str, ...]
    hold: int = 6
    release: int = 6


class PressRefused(BridgeError):
    """A key sequence the client never sends (nothing was pressed)."""


def check_press(seq: list[KeyPress]) -> list[KeyPress]:
    """The whole sequence with key names in the bridge's spelling (any case accepted), or PressRefused before anything
    is sent: an unknown key, the soft-reset combo, a hold or release outside 0..MAX_HOLD frames, more than MAX_STEPS steps."""
    if len(seq) > MAX_STEPS:
        raise PressRefused(f"{len(seq)} steps; at most {MAX_STEPS} per call (nothing pressed)")
    out = []
    for s in seq:
        bad = [k for k in s.keys if str(k).lower() not in _KEY_NAMES]
        if bad:
            raise PressRefused(f"unknown key {bad[0]!r}; keys are {', '.join(KEYS)} (nothing pressed)")
        s = KeyPress(tuple(_KEY_NAMES[k.lower()] for k in s.keys), s.hold, s.release)
        if SOFT_RESET <= set(s.keys):
            raise PressRefused("A+B+Start+Select soft-resets the game; refused (nothing pressed)")
        if not (0 <= s.hold <= MAX_HOLD and 0 <= s.release <= MAX_HOLD):
            raise PressRefused(f"hold {s.hold} / release {s.release}: each is 0..{MAX_HOLD} frames (nothing pressed)")
        out.append(s)
    return out


class EmuClient:
    def __init__(self, host: str = "127.0.0.1", port: int | None = None, timeout: float = 10.0):
        self.host = host
        self.port = port if port is not None else int(os.environ.get("NUZ_BRIDGE_PORT", 8888))
        self.timeout = timeout
        self._sock: socket.socket | None = None
        self._buf = b""
        self._next_id = 0
        self._lock = threading.RLock()  # MCP tools run in worker threads; one request/close at a time

    # -- transport ---------------------------------------------------------
    def close(self) -> None:
        with self._lock:
            if self._sock is not None:
                try:
                    self._sock.close()
                finally:
                    self._sock = None
                    self._buf = b""

    def _connect(self) -> socket.socket:
        if self._sock is None:
            try:
                self._sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
            except socket.timeout as e:
                raise BridgeTimeout(self._timeout_msg(self.timeout)) from e
            self._buf = b""
        return self._sock

    @staticmethod
    def _timeout_msg(seconds: float) -> str:
        return (
            f"bridge did not answer within {seconds:g}s "
            "(is mGBA paused or the bridge not loaded?)"
        )

    @staticmethod
    def _cmd_frames(cmd: str, args: dict) -> int:
        if cmd == "press":
            return sum(s.get("hold", 1) + s.get("release", 1) for s in args.get("seq", []))
        if cmd == "advance":
            return max(int(args.get("frames", 0)), 0)
        return 0

    def _readline(self, sock: socket.socket) -> bytes:
        while b"\n" not in self._buf:
            chunk = sock.recv(65536)
            if not chunk:
                self.close()
                raise _ClosedBeforeResponse("bridge closed the connection")
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        return line

    def _request(self, payload: dict, frames: int = 0) -> dict:
        with self._lock:
            return self._request_locked(payload, frames)

    def _request_locked(self, payload: dict, frames: int) -> dict:
        if not self._is_sync(payload):
            return self._request_once(payload, frames)
        try:
            return self._request_once(payload, frames)
        except (ConnectionResetError, BrokenPipeError, _ClosedBeforeResponse):
            self.close()  # one fresh connection, one resend (sync-only requests are idempotent)
            return self._request_once(payload, frames)

    @staticmethod
    def _is_sync(payload: dict) -> bool:
        cmds = [c["cmd"] for c in payload["batch"]] if "batch" in payload else [payload["cmd"]]
        return all(c in SYNC_CMDS for c in cmds)

    def _request_once(self, payload: dict, frames: int = 0) -> dict:
        sock = self._connect()
        self._next_id += 1
        rid = self._next_id
        effective = self.timeout + frames / 60 * 2
        sock.settimeout(effective)
        try:
            sock.sendall((json.dumps({"id": rid, **payload}) + "\n").encode())
            while True:
                resp = json.loads(self._readline(sock))
                if resp.get("id") == rid:
                    break
                if "id" not in resp:
                    raise BridgeError(resp.get("error", "bridge error without id"))
                # stale response from an earlier request: skip
        except socket.timeout as e:
            # Connection is now out of sync with the bridge; start fresh next call.
            self.close()
            raise BridgeTimeout(self._timeout_msg(effective)) from e
        except OSError:
            self.close()
            raise
        if not resp.get("ok"):
            msg = resp.get("error", "unknown bridge error")
            if "index" in resp:
                raise BridgeError(f"{msg} (batch index {resp['index']})")
            raise BridgeError(msg)
        return resp

    def _call(self, cmd: str, args: dict | None = None, frames: int = 0):
        return self._request({"cmd": cmd, "args": args or {}}, frames)["result"]

    # -- commands ----------------------------------------------------------
    def ping(self) -> dict:
        return self._call("ping")

    def read(self, addr: int, n: int) -> bytes:
        return self.read_many([(addr, n)])[0]

    def read_many(self, ranges: list[tuple[int, int]]) -> list[bytes]:
        res = self._call("read_ranges", {"ranges": [[a, n] for a, n in ranges]})
        return [bytes.fromhex(h) for h in res]

    def write(self, addr: int, data: bytes) -> None:
        self._call("write_range", {"addr": addr, "hex": data.hex()})

    def press(self, seq: list[KeyPress]) -> int:
        seq = check_press(seq)
        steps = [{"keys": list(s.keys), "hold": s.hold, "release": s.release} for s in seq]
        frames = sum(s.hold + s.release for s in seq)
        return self._call("press", {"seq": steps}, frames)["frame"]

    def watch(self, seq: list[KeyPress], ranges: list[tuple[int, int]], every: int) -> list[list[bytes]]:
        """`press` (a step with no keys only waits) with `ranges` read before it, every `every` frames meanwhile and on
        its last frame: one batch, so no frame passes unseen between two reads."""
        read = ("read_ranges", {"ranges": [[a, n] for a, n in ranges]})
        cmds: list[tuple[str, dict]] = [read]
        held = iter(check_press([s for s in seq if s.keys]))     # MAX_HOLD is for keys: a wait may be longer
        for s in (next(held) if s.keys else s for s in seq):
            for keys, frames in ((s.keys, s.hold), ((), s.release)):
                while frames > 0:
                    n = min(every, frames)
                    frames -= n
                    cmds += [("press", {"seq": [{"keys": list(keys), "hold": n, "release": 0}]}) if keys
                             else ("advance", {"frames": n}), read]
        return [[bytes.fromhex(h) for h in r] for r in self.batch(cmds)[::2]]

    def advance(self, frames: int) -> int:
        return self._call("advance", {"frames": frames}, frames)["frame"]

    def screenshot(self, path: Path) -> Path:
        return Path(self._call("screenshot", {"path": str(path)}))

    def save_state(self, path: Path) -> None:
        self._call("save_state", {"path": str(path)})

    def load_state(self, path: Path) -> None:
        self._call("load_state", {"path": str(path)})

    def batch(self, cmds: list[tuple[str, dict]]) -> list:
        frames = sum(self._cmd_frames(c, a) for c, a in cmds)
        return self._request({"batch": [{"cmd": c, "args": a} for c, a in cmds]}, frames)["result"]
