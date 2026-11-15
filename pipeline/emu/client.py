"""Blocking client for the nuz-bridge mGBA Lua server (newline-delimited JSON over TCP)."""

from __future__ import annotations

import json
import os
import socket
from dataclasses import dataclass
from pathlib import Path


class BridgeError(Exception):
    """The bridge answered with ok=false."""


class BridgeTimeout(Exception):
    """No response from the bridge in time."""


@dataclass(frozen=True)
class KeyPress:
    keys: tuple[str, ...]
    hold: int = 6
    release: int = 6


@dataclass(frozen=True)
class UntilResult:
    met: bool
    frames: int
    value: int


class EmuClient:
    def __init__(self, host: str = "127.0.0.1", port: int | None = None, timeout: float = 10.0):
        self.host = host
        self.port = port if port is not None else int(os.environ.get("NUZ_BRIDGE_PORT", 8888))
        self.timeout = timeout
        self._sock: socket.socket | None = None
        self._buf = b""
        self._next_id = 0

    # -- transport ---------------------------------------------------------
    def close(self) -> None:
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
                raise BridgeTimeout(self._timeout_msg()) from e
            self._buf = b""
        return self._sock

    def _timeout_msg(self) -> str:
        return (
            f"no response from bridge at {self.host}:{self.port}; "
            "is mGBA paused or the bridge not loaded?"
        )

    def _readline(self, sock: socket.socket) -> bytes:
        while b"\n" not in self._buf:
            chunk = sock.recv(65536)
            if not chunk:
                self.close()
                raise BridgeError("bridge closed the connection")
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        return line

    def _request(self, payload: dict, frames: int = 0) -> dict:
        sock = self._connect()
        self._next_id += 1
        rid = self._next_id
        sock.settimeout(self.timeout + frames / 60 * 2)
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
            raise BridgeTimeout(self._timeout_msg()) from e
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
        steps = [{"keys": list(s.keys), "hold": s.hold, "release": s.release} for s in seq]
        frames = sum(s.hold + s.release for s in seq)
        return self._call("press", {"seq": steps}, frames)["frame"]

    def advance(self, frames: int) -> int:
        return self._call("advance", {"frames": frames}, frames)["frame"]

    def run_until(
        self, addr: int, size: int, op: str, value: int | None, max_frames: int
    ) -> UntilResult:
        watch: dict = {"addr": addr, "size": size, "op": op}
        if value is not None:
            watch["value"] = value
        r = self._call("run_until", {"watch": watch, "max_frames": max_frames}, max_frames)
        return UntilResult(bool(r["met"]), int(r["frames"]), int(r["value"]))

    def screenshot(self, path: Path) -> Path:
        return Path(self._call("screenshot", {"path": str(path)}))

    def save_state(self, path: Path) -> None:
        self._call("save_state", {"path": str(path)})

    def load_state(self, path: Path) -> None:
        self._call("load_state", {"path": str(path)})

    def batch(self, cmds: list[tuple[str, dict]]) -> list:
        return self._request({"batch": [{"cmd": c, "args": a} for c, a in cmds]})["result"]
