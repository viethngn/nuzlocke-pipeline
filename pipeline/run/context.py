"""Run context: which run is active, run.json, stories."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml

from pipeline import paths

STATUSES = ("active", "lost", "won", "abandoned")


@dataclass(frozen=True)
class RunRef:
    rom_id: str
    run_id: str
    dir: Path


def run_dir(rom_id: str, run_id: str) -> Path:
    return paths.rom_dir(rom_id) / "runs" / run_id


def active_run() -> RunRef | None:
    """The run named by .nuz/session.json, or None when there is no session or no run id."""
    from pipeline.launch import launch

    session = launch.SESSION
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


def _write_run_json(run: Path, data: dict) -> None:
    (Path(run) / "run.json").write_text(json.dumps(data, indent=2) + "\n")


def set_status(run: Path, status: str, ended: str | None) -> None:
    if status not in STATUSES:
        raise ValueError(f"unknown status {status!r}; expected one of {STATUSES}")
    data = load_run_json(run)
    data["status"] = status
    data["ended"] = ended
    _write_run_json(run, data)


def set_purpose(run: Path, purpose: str) -> None:
    data = load_run_json(run)
    data["purpose"] = purpose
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
    f.write_text(yaml.safe_dump(data, sort_keys=False))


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
