"""Read the goal and location fields shared by old and current run logs."""

from __future__ import annotations


def object_fields(value) -> dict:
    return value if isinstance(value, dict) else {}


def goal_target(args: dict) -> dict:
    """Keep the target-defining arguments and omit traversal and logging options."""
    return {k: v for k, v in args.items() if v is not None and k not in (
        "reason", "confirm", "avoid_grass", "fight_trainers", "detour_limit", "try_doors",
        "on_wild", "max_steps", "max_legs", "slots_from",
    )}


def coordinate_pair(value) -> list | None:
    if isinstance(value, (tuple, list)) and len(value) == 2 and all(type(n) is int for n in value):
        return list(value)
    return None


def event_location(event: dict) -> dict | None:
    map_id, xy = coordinate_pair(event.get("map")), coordinate_pair(event.get("xy"))
    name = event.get("map_name")
    if map_id is None and xy is None and not isinstance(name, str):
        return None
    return {"map": map_id, "xy": xy, **({"map_name": name} if isinstance(name, str) and name else {})}


class GoalStarts:
    """Match ends to explicit IDs or to the latest compatible start in older sequential logs."""

    def __init__(self):
        self.pending: dict[str, dict] = {}

    def add(self, event: dict) -> None:
        if isinstance(event.get("id"), str):
            self.pending[event["id"]] = event

    def end(self, data: dict) -> dict:
        if "goal_start" in data:
            goal_id = data["goal_start"]
            return self.pending.pop(goal_id, {}) if isinstance(goal_id, str) else {}
        if not self.pending:
            return {}
        # An older log may have a start with no close after a restart. Don't reuse
        # it for an unmatched end of a later tool call.
        recent_id = next(reversed(self.pending))
        recent = self.pending[recent_id]
        start_tool = object_fields(recent.get("data")).get("tool")
        if start_tool and data.get("tool") and start_tool != data["tool"]:
            return {}
        return self.pending.pop(recent_id)
