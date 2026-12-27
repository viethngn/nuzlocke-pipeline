"""Operator handoff and the lock shared by goals, handoff, and recovery."""
from __future__ import annotations

import fcntl
import hashlib
import json
from contextlib import contextmanager
from contextvars import ContextVar

from pipeline.launch import launch
from pipeline.run import context
from pipeline.run.events import EventLog

_held = ContextVar("operation_lock", default=False)


class ControlError(ValueError):
    """An operator handoff or session record cannot be used."""


@contextmanager
def operation_lock():
    """Wait for the current goal to finish before changing who can issue input."""
    if _held.get():
        yield
        return
    lock = launch.SESSION.with_name("operation.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        token = _held.set(True)
        try:
            yield
        finally:
            _held.reset(token)


def session_text():
    try:
        return launch.SESSION.read_text()
    except FileNotFoundError:
        return None


def session_metadata(text):
    try:
        data = json.loads(text) if text is not None else None
    except ValueError as e:
        raise ControlError("unreadable session.json") from e
    if not isinstance(data, dict) or not isinstance(data.get("rom_id"), str) or not data["rom_id"]:
        raise ControlError("no recorded emulator session")
    return data


def operator_state(session):
    if session is None:
        return {}
    path = launch.SESSION.with_name("operator.json")
    try:
        state = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except ValueError as e:
        raise ControlError("unreadable operator state") from e
    if not isinstance(state, dict) or not isinstance(state.get("paused"), bool):
        raise ControlError("unreadable operator state")
    return state if state.get("session") == _session_key(session) else {}


def _session_key(session):
    return hashlib.sha256(session.encode()).hexdigest()


def _write_marker(session: str, paused: bool, old: dict) -> None:
    marker = {"session": _session_key(session), "paused": paused, "revision": old.get("revision", 0) + 1}
    path = launch.SESSION.with_name("operator.json")
    context._atomic_write(path, json.dumps(marker) + "\n")


def mark_recovery() -> None:
    """Invalidate the MCP recorder and actor around an in-session state load."""
    with operation_lock():
        session = session_text()
        session_metadata(session)
        old = operator_state(session)
        _write_marker(session, old.get("paused", False), old)


def set_paused(paused: bool, reason: str, refresh=None, force: bool = False) -> dict:
    if not reason.strip():
        raise ControlError("give a reason for the operator handoff")
    with operation_lock():
        session = session_text()
        run = context.active_run() if session else None
        if run is None:
            raise ControlError("start a named run before changing operator control")
        old = operator_state(session)
        if old.get("paused", False) == paused:
            return {"paused": paused, "changed": False}
        snapshot = None
        if not paused:
            snapshot = refresh() if refresh else None
            if not force and (not snapshot or (snapshot.get("mode") not in ("overworld", "dialogue", "battle", "menu")
                                               and snapshot.get("screen") not in ("pokenav", "party_menu", "choose_party", "battle_lineup"))):
                raise ControlError("screen is unrecognized; agent input is still paused (--force to resume anyway)")
        if paused:
            _write_marker(session, paused, old)
        data = {"reason": reason.strip(), **({"state": snapshot} if snapshot is not None else {}),
                **({"forced": True} if force else {})}
        log = EventLog(run.dir / "events.jsonl")
        eid = log.append("operator_pause" if paused else "operator_resume", data,
                         source="user", stream_safe=False)
        if not paused:
            _write_marker(session, paused, old)
        return {"paused": paused, "changed": True, "event_id": eid, **data}
