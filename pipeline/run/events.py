"""Append-only run event log (events.jsonl) with a process-lifetime writer lock."""

from __future__ import annotations

import fcntl
import json
import os
from datetime import datetime, timezone
from pathlib import Path


class RunLocked(RuntimeError):
    """Another process already holds this run's event-log lock."""


def _parse(line: bytes | str):
    try:
        ev = json.loads(line)
    except ValueError:
        return None
    return ev if isinstance(ev, dict) and "id" in ev else None


class EventLog:
    def __init__(self, path):
        self.path = Path(path)
        self._lock_fd = None
        self._n = 0

    def open(self) -> "EventLog":
        if self._lock_fd is not None:
            return self
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(self.path) + ".lock", os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            raise RunLocked(f"{self.path} is locked by another process") from None
        self._lock_fd = fd
        self._repair()
        self._n = self._last_n()
        return self

    def close(self) -> None:
        if self._lock_fd is not None:
            os.close(self._lock_fd)
            self._lock_fd = None

    def __enter__(self):
        return self.open()

    def __exit__(self, *exc):
        self.close()

    def _repair(self) -> None:
        """Drop a torn trailing line (unparseable); terminate a valid unterminated one."""
        if not self.path.exists():
            return
        data = self.path.read_bytes()
        if not data:
            return
        lines = data.split(b"\n")
        if lines[-1] == b"":
            lines.pop()
        if not lines:
            return
        if _parse(lines[-1]) is None:
            lines.pop()
        out = b"".join(x + b"\n" for x in lines)
        if out != data:
            self.path.write_bytes(out)

    def _events(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            ev = _parse(line)
            if ev is not None:
                out.append(ev)
        return out

    def _last_n(self) -> int:
        ev = self._events()
        return int(ev[-1]["id"][1:]) if ev else 0

    def next_id(self) -> str:
        """The id the next append will get (used to name a screenshot before its event is written)."""
        return f"e{self._n + 1:06d}"

    def last_id(self) -> str | None:
        ev = self._events()
        return ev[-1]["id"] if ev else None

    def tail(self, n: int) -> list[dict]:
        return self._events()[-n:] if n > 0 else []

    def append(self, type, data, *, source="tracker", frame=None, map=None, map_name=None,
               xy=None, segment=0, shot=None, save=None, note=None, stream_safe=True) -> str:
        if self._lock_fd is None:
            raise RuntimeError("EventLog.open() must be called before append()")
        self._n += 1
        eid = f"e{self._n:06d}"
        ev = {
            "id": eid,
            "t": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
            "frame": frame, "segment": segment, "chapter": None, "type": type,
            "map": map, "map_name": map_name, "xy": xy, "data": data,
            "source": source, "stream_safe": stream_safe,
        }
        for k, v in (("shot", shot), ("save", save), ("note", note)):
            if v is not None:
                ev[k] = v
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        return eid
