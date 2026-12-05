"""Bounded navigation observations for the read-only route view."""

from __future__ import annotations

from collections import deque
from contextvars import ContextVar

from pipeline.run.events import EventLog
from pipeline.run.goals import GoalStarts, coordinate_pair, event_location, goal_target, object_fields

ROUTE_TOOLS = ("walk_to", "step", "travel_to")
BREADCRUMBS = 32
TRANSITIONS = 12
RECENT_EVENTS = 200
BLOCKERS = ("occupied", "blocked", "blocked_by", "closed", "trigger", "arrival", "door", "doors")
TRACE: ContextVar[RouteTrace | None] = ContextVar("route_trace", default=None)


class RouteTrace:
    def __init__(self, tool: str, args: dict, start_id: str | None):
        self.tool, self.target, self.start_id = tool, goal_target(args), start_id
        self.points: deque = deque(maxlen=BREADCRUMBS)
        self.transitions: deque = deque(maxlen=TRANSITIONS)
        self.plan: dict = {}
        self.blocker: dict | None = None

    def observe(self, state) -> None:
        # read_state returns a placeholder while the SaveBlock is unavailable.
        if getattr(state, "mode", None) == "unknown" and getattr(state, "frame", None) == 0:
            return
        map_id = coordinate_pair((getattr(state, "map_group", None), getattr(state, "map_num", None)))
        xy = coordinate_pair((getattr(state, "x", None), getattr(state, "y", None)))
        if map_id is None or xy is None:
            return
        point = {"map": map_id, "xy": xy}
        if self.points:
            last = self.points[-1]
            if last == point:
                return
            if last["map"] != point["map"]:
                self.transitions.append({"from": last, "to": point})
        self.points.append(point)

    def snapshot(self) -> dict:
        return {"breadcrumbs": list(self.points), "transitions": list(self.transitions), **self.plan,
                **({"last_blocker": self.blocker} if self.blocker is not None else {})}

    def result(self, out) -> dict:
        if not self.points:
            return {}
        blockers = {k: v[:6] if isinstance(v, list) else v
                    for k, v in object_fields(out).items() if k in BLOCKERS and v}
        return {**self.snapshot(), **({"blockers": blockers} if blockers else {})}


def observe_route(state) -> None:
    if (trace := TRACE.get()) is not None:
        trace.observe(state)


def plan_route(state, target: tuple, direction: str | None = None, to: tuple | None = None) -> None:
    if (trace := TRACE.get()) is not None:
        trace.observe(state)
        trace.plan = {"leg_target": {"map": [state.map_group, state.map_num], "xy": list(target)}}
        if direction is not None and to is not None:
            trace.plan["first_step"] = {"map": [state.map_group, state.map_num],
                                        "from": [state.x, state.y], "to": list(to), "direction": direction}


def observe_blocker(state, direction: str, at: tuple, obj) -> None:
    if (trace := TRACE.get()) is not None:
        trace.blocker = {"map": [state.map_group, state.map_num], "from": [state.x, state.y], "at": list(at),
                         "direction": direction, "local_id": obj.local_id if obj is not None else None}


def _locations(records):
    for record in records if isinstance(records, list) else ():
        data = object_fields(record)
        map_id, xy = coordinate_pair(data.get("map")), coordinate_pair(data.get("xy"))
        if map_id is not None and xy is not None:
            yield {"map": map_id, "xy": xy}


def _goal(event: dict, start: dict, route: dict) -> dict:
    data, first = object_fields(event.get("data")), object_fields(start.get("data"))
    return {"tool": data.get("tool") or first.get("tool"), "event_id": event.get("id"),
            "goal_start": start.get("id") or data.get("goal_start"),
            "target": goal_target(object_fields(data.get("args")) or object_fields(first.get("args"))),
            "first_step": route.get("first_step"), "leg_target": route.get("leg_target"),
            "status": "incomplete" if event.get("type") == "goal_start" else data.get("status"),
            "reason": data.get("reason"), "hint": data.get("hint"),
            "blockers": route.get("blockers"), "last_blocker": route.get("last_blocker")}


def route_view(log: EventLog | None, *, current: dict | None = None, grid: dict | None = None) -> dict:
    """Use live position/grid when supplied and describe only observed history."""
    breadcrumbs: deque = deque(maxlen=BREADCRUMBS)
    transitions: deque = deque(maxlen=TRANSITIONS)
    events = log.tail(RECENT_EVENTS) if log is not None else []
    pending_map_enters: list[str] = []
    latest = None
    starts = GoalStarts()

    def point(loc, event_id, source):
        if not breadcrumbs or any(loc[k] != breadcrumbs[-1][k] for k in ("map", "xy")):
            breadcrumbs.append({**loc, "event_id": event_id, "source": source})

    def trace_rows(route, event_id):
        for loc in _locations(route.get("breadcrumbs")):
            point(loc, event_id, "movement_observation")
        changes = route.get("transitions")
        for row in changes if isinstance(changes, list) else ():
            ends = list(_locations([object_fields(row).get("from"), object_fields(row).get("to")]))
            if len(ends) == 2:
                transitions.append({"from": ends[0], "to": ends[1], "event_id": event_id,
                                    "source": "movement_observation"})

    for event in events:
        kind, eid, data = event.get("type"), event["id"], object_fields(event.get("data"))
        if kind == "goal_start":
            starts.add(event)
            pending_map_enters.clear()
            if data.get("tool") in ROUTE_TOOLS:
                latest = _goal(event, event, {})
        elif kind == "goal_end":
            start = starts.end(data)
            route = object_fields(data.get("route"))
            if isinstance(route.get("transitions"), list) and route["transitions"]:
                # map_enter compares the call's endpoints. A traced multi-leg
                # route has the maps seen along the way, including return trips.
                transitions = deque((t for t in transitions if t["event_id"] not in pending_map_enters),
                                    maxlen=TRANSITIONS)
            elif not pending_map_enters:
                prev, new = event_location(start), event_location(event)
                if prev and new and prev["map"] and new["map"] and prev["map"] != new["map"]:
                    transitions.append({"from": prev, "to": new, "event_id": eid, "source": "goal_endpoints"})
            if route:
                trace_rows(route, eid)
            if (data.get("tool") or object_fields(start.get("data")).get("tool")) in ROUTE_TOOLS:
                latest = _goal(event, start, route)
            pending_map_enters.clear()
        elif kind == "map_enter":
            prev, new = coordinate_pair(data.get("from")), coordinate_pair(data.get("to"))
            if prev is not None and new is not None:
                loc = coordinate_pair(event.get("xy"))
                transitions.append({"from": {"map": prev}, "to": {"map": new, **({"xy": loc} if loc else {})},
                                    "event_id": eid, "source": "map_enter"})
                pending_map_enters.append(eid)
        if kind in ("goal_start", "goal_end"):
            loc = event_location(event)
            if loc and loc["map"] is not None and loc["xy"] is not None:
                point(loc, eid, "goal_endpoint")
    if (trace := TRACE.get()) is not None:
        route = trace.snapshot()
        trace_rows(route, trace.start_id)
        latest = {"tool": trace.tool, "event_id": trace.start_id, "goal_start": trace.start_id,
                  "status": "in_progress", "target": trace.target,
                  "first_step": route.get("first_step"), "leg_target": route.get("leg_target"),
                  "last_blocker": trace.blocker, "reason": None, "hint": None, "blockers": None}
    live = {k: current[k] for k in ("frame", "mode", "map", "pos", "map_name") if k in current} if current else None
    return {"current": live, "grid": grid, "latest_goal": latest, "breadcrumbs": list(breadcrumbs),
            "transitions": list(transitions), "events_scanned": len(events),
            "coverage": "Breadcrumbs are observed positions. Goal endpoints and map_enter describe net map changes. "
                        "Tiles between observations may be unrecorded."}
