"""Save-state policy (automatic, run-local) and operator-only recovery.

Policy: a rolling buffer of the last 5 kept goal-start states plus the current goal's, one state per trainer battle, and milestone
states (called by 5b). Recovery loads a state; it is only reachable from the CLI / start.sh, never from an
MCP tool (a loaded state would let the player undo a death), and it needs a reason that is logged.
"""

from __future__ import annotations

import re
from pathlib import Path

from pipeline.run.events import EventLog

ROLLING = 5
STATE_GLOB = "*.ss[0-9]"


class SavePolicy:
    def __init__(self, client, run_dir):
        self.client, self.run_dir = client, Path(run_dir)
        self.saves = self.run_dir / "saves"

    def _save(self, name: str) -> str | None:
        try:
            self.saves.mkdir(parents=True, exist_ok=True)
            path = self.saves / name
            if not path.exists():
                self.client.save_state(str(path))
            return f"saves/{name}"
        except Exception:  # noqa: BLE001 - a failed save must not break play
            return None

    def at_goal_start(self, event_id: str) -> str | None:
        # prune before saving: the new state may still be dropped (a refused call), so it must not evict a kept one
        for old in sorted(self.saves.glob("goal-*.ss0"))[:-ROLLING]:
            old.unlink(missing_ok=True)
        return self._save(f"goal-{event_id}.ss0")

    def drop_goal(self, event_id: str) -> bool:
        """Delete one goal's rolling save (a goal that changed nothing); trainer/milestone saves are never touched."""
        path = self.saves / f"goal-{event_id}.ss0"
        if not path.exists():
            return False
        path.unlink(missing_ok=True)
        return True

    def before_trainer_battle(self, event_id: str) -> str | None:
        return self._save(f"battle-{event_id}.ss0")

    def milestone(self, event_id: str, kind: str) -> str | None:
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "-", kind) or "milestone"
        return self._save(f"milestone-{safe}-{event_id}.ss0")

    def checkpoint(self, event_type: str, event_id: str, kind: str | None = None) -> str | None:
        """Recorder hook: goal_start rolls; a trainer battle_start saves once; anything else saves nothing."""
        if event_type == "goal_start":
            return self.at_goal_start(event_id)
        if event_type == "battle_start" and kind == "trainer":
            return self.before_trainer_battle(event_id)
        return None


def newest_state(run_dir: Path) -> Path | None:
    found = list((Path(run_dir) / "saves").glob(STATE_GLOB))
    return max(found, key=lambda p: (p.stat().st_mtime, p.name)) if found else None


def recover(client, run_dir, reason: str | None, state: str | None = None) -> Path:
    """Operator-only: load a saved state (default newest) and log a `recovery` event. Needs a reason."""
    if not reason or not reason.strip():
        raise ValueError("recovery needs a reason (--reason TEXT); it is logged in the run")
    run_dir = Path(run_dir)
    if state:
        path = Path(state)
        if not path.is_absolute():
            # cwd first, then the run's saves/ (a bare file name), then the run folder
            path = next((c for c in (path, run_dir / "saves" / path.name, run_dir / path) if c.exists()), path)
    else:
        path = newest_state(run_dir)
    if path is None or not path.exists():
        raise FileNotFoundError(f"no save state to load in {run_dir / 'saves'}" if path is None
                                else f"no such state: {path}")
    client.load_state(str(path))
    try:
        rel = str(path.relative_to(run_dir))
    except ValueError:
        rel = str(path)
    with EventLog(run_dir / "events.jsonl") as log:
        log.append("recovery", {"reason": reason.strip(), "state": rel}, source="user")
    return path
