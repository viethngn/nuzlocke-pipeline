"""Run-local emulator checkpoints and operator-only crash recovery."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from pathlib import Path

from pipeline.run.events import EventLog

ROLLING = 5
STATE_GLOB = "*.ss[0-9]"
_NOTES = frozenset({"decision", "narration", "screenshot", "watchdog", "user_help",
                    "operator_pause", "operator_resume", "checkpoint"})
_RECOVERABLE = frozenset({"goal_start", "checkpoint"})


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checkpoint_fields(run_dir: Path, rel: str | None) -> dict:
    if not rel:
        return {}
    try:
        return {"save": rel, "save_sha256": _digest(run_dir / rel)}
    except OSError:
        return {"save": rel}


class SavePolicy:
    def __init__(self, client, run_dir):
        self.client = client
        self.saves = Path(run_dir) / "saves"
        self._last_save = None

    def _save(self, name: str, *, reuse: bool = False) -> str | None:
        try:
            self.saves.mkdir(parents=True, exist_ok=True)
            path = self.saves / name
            if not reuse or path != self._last_save or not path.is_file():
                pending = path.with_name(f".{name}.tmp")
                try:
                    self.client.save_state(str(pending))
                    pending.replace(path)
                finally:
                    pending.unlink(missing_ok=True)
                self._last_save = path
            return f"saves/{name}"
        except Exception:  # noqa: BLE001 - a failed automatic save must not break play
            return None

    def at_goal_start(self, event_id: str) -> str | None:
        # Prune before saving: a refused call may drop its own save.
        for old in sorted(self.saves.glob("goal-*.ss0"))[:-ROLLING]:
            old.unlink(missing_ok=True)
        return self._save(f"goal-{event_id}.ss0")

    def drop_goal(self, event_id: str) -> bool:
        path = self.saves / f"goal-{event_id}.ss0"
        existed = path.is_file()
        path.unlink(missing_ok=True)
        return existed

    def before_trainer_battle(self, event_id: str) -> str | None:
        return self._save(f"battle-{event_id}.ss0", reuse=True)

    def milestone(self, event_id: str, kind: str) -> str | None:
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "-", kind) or "milestone"
        return self._save(f"milestone-{safe}-{event_id}.ss0")

    def checkpoint(self, event_type: str, event_id: str, kind: str | None = None) -> str | None:
        if event_type == "goal_start":
            return self.at_goal_start(event_id)
        if event_type == "battle_start" and kind == "trainer":
            return self.before_trainer_battle(event_id)
        return None


def save_stop_checkpoint(client, run_dir: Path, *, name: str | None = None) -> Path:
    """A stop checkpoint certifies a completed log position under the writer lock."""
    run_dir = Path(run_dir)
    log = EventLog(run_dir / "events.jsonl")
    policy = SavePolicy(client, run_dir)
    rel = None

    def prepare(eid):
        nonlocal rel
        if log._tail_state()[1] is not None:
            raise ValueError("the event log ends in an incomplete entry")
        boundary = next((e for e in reversed(log.since(None))
                         if e["type"] in {"goal_start", "goal_end", "recovery", "checkpoint"}), None)
        if boundary and (boundary["type"] == "goal_start"
                         or (boundary["type"] == "goal_end" and boundary["data"].get("status") == "error")):
            raise ValueError(f"unfinished goal at {boundary['id']}; use a verified crash checkpoint")
        rel = policy._save(name or f"stop-{datetime.now():%Y%m%d-%H%M%S}-{eid}.ss0")
        if rel is None:
            raise RuntimeError("emulator stop checkpoint could not be saved")
        fields = checkpoint_fields(run_dir, rel)
        if "save_sha256" not in fields:
            raise RuntimeError("emulator stop checkpoint could not be verified")
        return fields

    log.append("checkpoint", {"kind": "stop"}, source="user", prepare=prepare)
    return run_dir / rel


def _explicit_path(run_dir: Path, state: str) -> Path:
    path = Path(state)
    if not path.is_absolute():
        candidates = (run_dir / "saves" / path.name, path) if path.parent == Path(".") else (path, run_dir / path)
        path = next((c for c in candidates if c.exists()), path)
    if not path.is_file():
        raise FileNotFoundError(f"no such state: {path}")
    path = path.resolve()
    if path.parent != (run_dir / "saves").resolve() or not path.match(STATE_GLOB):
        raise ValueError("recovery requires a checkpoint in this run's saves directory")
    return path


def _verify(path: Path, original: dict, suffix: list[dict]) -> None:
    event_id = original["id"]
    if not original.get("save_sha256"):
        raise ValueError(f"{path.name} has no verified checkpoint event (legacy or incomplete save)")
    if original["type"] not in _RECOVERABLE:
        raise ValueError(f"{original['type']} checkpoint {event_id} is for inspection; use a goal-start or stop checkpoint")
    for event in suffix:
        if event["type"] in _NOTES:
            continue
        if event["type"] == "recovery" and (event.get("data") or {}).get("checkpoint_event") == event_id:
            continue
        raise ValueError(f"loading {path.name} would rewind recorded {event['type']} at {event['id']}")
    if _digest(path) != original["save_sha256"]:
        raise ValueError(f"{path.name} checksum differs from checkpoint {event_id}")


def _selection(log: EventLog, run_dir: Path, state: str | None) -> tuple[Path, str]:
    if log._tail_state()[1] is not None:
        raise ValueError("the event log ends in an incomplete entry; no safe checkpoint can be verified")
    history = log.since(None)
    if state:
        path = _explicit_path(run_dir, state)
        for index in range(len(history) - 1, -1, -1):
            event = history[index]
            if event.get("save") == f"saves/{path.name}":
                _verify(path, event, history[index + 1:])
                return path, event["id"]
        raise ValueError(f"{path.name} has no verified checkpoint event in this run")

    saves = run_dir / "saves"
    files = {f"saves/{p.name}": p for p in saves.glob(STATE_GLOB) if p.is_file() and not p.is_symlink()}
    if not files:
        raise FileNotFoundError(f"no save state to load in {saves}")
    problem = None
    for index in range(len(history) - 1, -1, -1):
        event = history[index]
        path = files.get(event.get("save"))
        if not path or not event.get("save_sha256") or event["type"] not in _RECOVERABLE:
            continue
        try:
            _verify(path, event, history[index + 1:])
        except ValueError as e:
            problem = problem or e
        else:
            return path, event["id"]
    if problem:
        raise problem
    raise ValueError(f"no verified goal-start or stop checkpoint in {saves}")


def recover(client, run_dir, reason: str | None, state: str | None = None, *, before_load=None) -> Path:
    """Load only a checkpoint aligned with the current run ledger, then append the reason."""
    if not reason or not reason.strip():
        raise ValueError("recovery needs a reason (--reason TEXT); it is logged in the run")
    run_dir = Path(run_dir).resolve()
    log = EventLog(run_dir / "events.jsonl")
    data = {"reason": reason.strip()}
    path = None

    def prepare(_eid):
        nonlocal path
        path, event_id = _selection(log, run_dir, state)
        if before_load is not None:
            before_load()
        client.load_state(str(path))
        data.update(state=f"saves/{path.name}", checkpoint_event=event_id)
        return {}

    log.append("recovery", data, source="user", prepare=prepare)
    return path
