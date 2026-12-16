"""Run sources for the overlay: tail a live run dir, or replay a finished log."""
import json
from datetime import datetime
from pathlib import Path


def _parse_lines(raw: bytes) -> list[dict]:
    out = []
    for line in raw.split(b"\n"):
        try:
            ev = json.loads(line)
        except ValueError:
            continue  # blank or corrupt line
        if isinstance(ev, dict):
            out.append(ev)
    return out


class LiveTail:
    def __init__(self, run_dir: Path):
        self.events_path = Path(run_dir) / "events.jsonl"
        self.state_path = Path(run_dir) / "state.json"
        self._offset = 0
        self._mtime = None

    def read_new(self) -> list[dict]:
        """Complete new lines since the last call; a trailing partial line waits."""
        try:
            with open(self.events_path, "rb") as f:
                f.seek(self._offset)
                raw = f.read()
        except OSError:
            return []
        end = raw.rfind(b"\n") + 1  # 0 when no complete line yet
        self._offset += end
        return _parse_lines(raw[:end])

    def read_state(self) -> dict | None:
        """Parsed state.json when its mtime changed and it parses, else None."""
        try:
            mtime = self.state_path.stat().st_mtime_ns
            if mtime == self._mtime:
                return None
            state = json.loads(self.state_path.read_text())
        except (OSError, ValueError):
            return None  # missing or mid-rewrite: retry next poll
        self._mtime = mtime
        return state if isinstance(state, dict) else None


def load_events(path: Path) -> list[dict]:
    raw = Path(path).read_bytes()
    return _parse_lines(raw[: raw.rfind(b"\n") + 1])


def _ts(ev: dict) -> float | None:
    try:
        return datetime.fromisoformat(str(ev["t"]).replace("Z", "+00:00")).timestamp()
    except (KeyError, ValueError):
        return None


def replay_schedule(events: list[dict], speed: float = 10, max_gap: float = 5) -> list[tuple[float, dict]]:
    """(delay before the event in seconds, event); bad or backwards timestamps give 0."""
    out, prev = [], None
    for ev in events:
        t = _ts(ev)
        gap = 0.0 if t is None or prev is None else max(0.0, t - prev) / speed
        out.append((min(gap, max_gap), ev))
        if t is not None:
            prev = t
    return out
