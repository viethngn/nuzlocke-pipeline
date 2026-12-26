"""Run context: which run is active, run.json, stories."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml

from pipeline import paths

REAL_SESSION = paths.REPO / ".nuz" / "session.json"      # launch.SESSION, whatever a test makes of that one
STATUSES = ("active", "lost", "won", "abandoned")


@dataclass(frozen=True)
class RunRef:
    rom_id: str
    run_id: str
    dir: Path


def run_dir(rom_id: str, run_id: str) -> Path:
    return paths.rom_dir(rom_id) / "runs" / run_id


def active_run() -> RunRef | None:
    """The run named by .nuz/session.json, or None when there is no session or no run id. Under pytest never the real
    session's: a test writes into no live run, wherever its file lies (tests/conftest.py covers tests/ alone)."""
    from pipeline.launch import launch

    session = launch.SESSION
    if session == REAL_SESSION and ("PYTEST_VERSION" in os.environ or "PYTEST_CURRENT_TEST" in os.environ):
        return None
    if not session.exists():
        return None
    try:
        data = json.loads(session.read_text())
    except (OSError, ValueError):
        return None
    rom_id, run_id = data.get("rom_id"), data.get("run_id")
    if not rom_id or not run_id:
        return None
    return RunRef(rom_id, run_id, run_dir(rom_id, run_id))


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def load_run_json(run: Path) -> dict:
    return json.loads((Path(run) / "run.json").read_text())


def _atomic_write(path: Path, text: str) -> None:
    """temp file + rename: a crash leaves the old file, never a torn one."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _write_run_json(run: Path, data: dict) -> None:
    _atomic_write(Path(run) / "run.json", json.dumps(data, indent=2) + "\n")


def set_status(run: Path, status: str, ended: str | None) -> None:
    if status not in STATUSES:
        raise ValueError(f"unknown status {status!r}; expected one of {STATUSES}")
    data = load_run_json(run)
    data["status"] = status
    data["ended"] = ended
    _write_run_json(run, data)


def rules_hash(run: Path) -> str:
    return hashlib.sha256((Path(run) / "rules.yaml").read_bytes()).hexdigest()


def nickname_theme(run: Path) -> str | None:
    rules = yaml.safe_load((Path(run) / "rules.yaml").read_text()) or {}
    return (rules.get("nicknames") or {}).get("theme")


def count_attempts(rom_id: str, story: str, exclude: Path | None = None) -> int:
    """Runs of this ROM that already have a run.json in the story."""
    n = 0
    for p in sorted((paths.rom_dir(rom_id) / "runs").glob("*/run.json")):
        if exclude is not None and p.parent == exclude:
            continue
        try:
            if json.loads(p.read_text()).get("story") == story:
                n += 1
        except (OSError, ValueError):
            continue
    return n


def register_story(rom_id: str, story: str, title: str | None = None) -> None:
    """Add the story to roms/<id>/stories.yaml if it is not listed yet."""
    f = paths.rom_dir(rom_id) / "stories.yaml"
    data = yaml.safe_load(f.read_text()) if f.exists() else None
    data = data or {}
    stories = data.setdefault("stories", [])
    if any(s.get("id") == story for s in stories):
        return
    stories.append({"id": story, "title": title or story})
    _atomic_write(f, yaml.safe_dump(data, sort_keys=False))


def _story_text(rom: Path, story: str, key: str) -> str | None:
    """`key` of `story` in <rom>/stories.yaml; None when the file, the entry or the key is missing or unreadable."""
    try:
        stories = (yaml.safe_load((Path(rom) / "stories.yaml").read_text()) or {}).get("stories") or []
    except (OSError, yaml.YAMLError, AttributeError):
        return None
    for s in stories:
        if isinstance(s, dict) and s.get("id") == story and s.get(key):
            return str(s[key])
    return None


def story_title(rom: Path, story: str) -> str | None:
    return _story_text(rom, story, "title")


def story_narrator(rom: Path, story: str) -> str | None:
    """Who the overlay's text box says is speaking."""
    return _story_text(rom, story, "narrator")


def write_run_json(rom_id: str, run: Path, story: str) -> dict:
    data = {
        "story": story,
        "attempt": count_attempts(rom_id, story, exclude=run) + 1,
        "status": "active",
        "started": now(),
        "ended": None,
        "rules_hash": rules_hash(run),
        "nickname_theme": nickname_theme(run),
    }
    _write_run_json(run, data)
    register_story(rom_id, story)
    return data
