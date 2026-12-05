"""Append-only run event log (events.jsonl) with a per-append writer lock."""

from __future__ import annotations

import fcntl
import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


def _parse(line: bytes | str):
    try:
        ev = json.loads(line)
    except ValueError:
        return None
    return ev if isinstance(ev, dict) and "id" in ev else None


_CHUNK = 8192


class EventLog:
    """Writers take an flock on `<path>.lock` for each append only, so several processes (the MCP server,
    `nuz recover`) can share one log. Ids come from the file's last line under that lock."""

    def __init__(self, path):
        self.path = Path(path)

    def open(self) -> "EventLog":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        return self

    def close(self) -> None:
        pass

    def __enter__(self):
        return self.open()

    def __exit__(self, *exc):
        self.close()

    @contextmanager
    def _locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(self.path) + ".lock", os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)  # closing releases the flock

    def _tail_state(self) -> tuple[int, int | None, bool]:
        """Read only the file's tail: (last valid event number, offset to truncate a torn tail to or None,
        whether a valid last line still needs its newline)."""
        try:
            f = open(self.path, "rb")
        except FileNotFoundError:
            return 0, None, False
        with f:
            size = f.seek(0, os.SEEK_END)
            start, buf = size, b""
            while start > 0 and buf.count(b"\n") < 3:
                start = max(0, start - _CHUNK)
                f.seek(start)
                buf = f.read(size - start)
        # (offset, bytes) of each line; a first line cut by the chunk start is dropped unless it is the file start
        lines, off = [], start
        for part in buf.split(b"\n"):
            lines.append((off, part))
            off += len(part) + 1
        if start > 0:
            lines = lines[1:]
        terminated = buf.endswith(b"\n")
        if terminated:
            lines.pop()
        trunc, need_nl = None, False
        while lines:
            o, raw = lines[-1]
            ev = _parse(raw)
            if ev is not None:
                need_nl = not terminated if trunc is None else False
                return int(ev["id"][1:]), trunc, need_nl
            trunc = o
            lines.pop()
        return 0, trunc, False

    def _events(self) -> list[dict]:
        return list(self.iter_events())

    def iter_events(self):
        """Every valid event. Read as bytes and decoded per line: a torn multi-byte write at the tail must not make
        the log unreadable (the next append repairs it)."""
        try:
            f = self.path.open("rb")
        except FileNotFoundError:
            return
        with f:
            for line in f:
                if (event := _parse(line)) is not None:
                    yield event

    def _back(self, stop) -> list[dict]:
        """Valid events from the end of the file backwards in growing chunks, until `stop(events_so_far)` says
        enough (or the file start is reached); returned in log order."""
        try:
            f = open(self.path, "rb")
        except FileNotFoundError:
            return []
        with f:
            size = f.seek(0, os.SEEK_END)
            start, chunk = size, _CHUNK
            while True:
                start = max(0, start - chunk)
                f.seek(start)
                lines = f.read(size - start).split(b"\n")
                if start > 0:
                    lines = lines[1:]  # cut by the chunk start
                evs = [ev for ev in map(_parse, lines) if ev is not None]
                if start == 0 or stop(evs):
                    return evs
                chunk *= 2

    def tail(self, n: int) -> list[dict]:
        if n <= 0:
            return []
        return self._back(lambda evs: len(evs) > n)[-n:]

    def since(self, eid: str | None) -> list[dict]:
        """Events after `eid` (all of them when None)."""
        if eid is None:
            return self._events()
        evs = self._back(lambda evs: evs and evs[0]["id"] <= eid)
        return [e for e in evs if e["id"] > eid]

    def last_id(self) -> str | None:
        n = self._tail_state()[0]
        return f"e{n:06d}" if n else None

    def append(self, type, data, *, source="tracker", frame=None, map=None, map_name=None,
               xy=None, segment=None, shot=None, save=None, note=None, stream_safe=True, shot_error=None,
               unknown=None, prepare=None, town=None) -> str:
        """`prepare(eid) -> {shot, shot_error, save, save_sha256}` runs under the lock once the id is fixed (files named by id)."""
        save_sha256 = None
        if segment is None and "segment" not in (unknown or []):
            unknown = [*(unknown or []), "segment"]   # badges unread: null plus unknown, never a made-up 0 (D-133)
        with self._locked():
            last, trunc, need_nl = self._tail_state()
            eid = f"e{last + 1:06d}"
            if prepare is not None:
                got = prepare(eid)
                shot, shot_error = got.get("shot", shot), got.get("shot_error", shot_error)
                save = got.get("save", save)
                save_sha256 = got.get("save_sha256")
            if trunc is not None or need_nl:
                with open(self.path, "r+b") as f:
                    if trunc is not None:
                        f.truncate(trunc)
                    else:
                        f.seek(0, os.SEEK_END)
                        f.write(b"\n")
                    f.flush()
                    os.fsync(f.fileno())
            ev = {
                "id": eid,
                "t": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                "frame": frame, "segment": segment, "chapter": None, "type": type,
                "map": map, "map_name": map_name, "xy": xy, "data": data,
                "source": source, "stream_safe": stream_safe,
            }
            for k, v in (("town", town), ("shot", shot), ("save", save), ("save_sha256", save_sha256), ("note", note), ("unknown", unknown)):
                if v is not None:
                    ev[k] = v
            if shot_error is not None:  # the shot was asked for and failed: an explicit null, not a missing key
                ev["shot"], ev["shot_error"] = None, shot_error
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
        return eid
