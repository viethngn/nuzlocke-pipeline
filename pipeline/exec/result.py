"""Goal result shape returned by the executor (spec 5.5)."""
from __future__ import annotations

from pipeline.state.reader import GameState

GRASS_HINT = "no way around the tall grass: walked through it (a wild battle may start)"


def goal_result(status: str, goal: dict, reason: str, steps: int, state: GameState,
                hint: str | None = None) -> dict:
    """status: done | interrupted | failed. state_summary is the final GameState.summary()."""
    out = {"status": status, "goal": goal, "reason": reason, "steps": steps,
           "state_summary": state.summary()}
    if hint is not None:
        out["hint"] = hint
    return out
