"""A read-only summary of recorded goal calls, failure groups and milestones."""

from __future__ import annotations

import json
from collections import Counter, deque
from pathlib import Path

from pipeline.run.events import EventLog
from pipeline.run.goals import GoalStarts, event_location, goal_target, object_fields
from pipeline.run.route import ROUTE_TOOLS

MILESTONES = ("badge", "catch", "gift", "evolution", "flag_set", "death", "whiteout", "run_end")
RECENT_MILESTONES = 10
EVENT_REFERENCES = 5
FAILURE_STATUSES = ("failed", "error")
ROUTINE_ROUTE_STOPS = ("battle", "map_changed", "carried", "step_budget", "leg_budget")


def _label(value, default: str) -> str:
    return value if isinstance(value, str) and value else default


def _milestone(event: dict, data: dict) -> dict | None:
    kind = event.get("type")
    fields = ()
    if kind in MILESTONES:
        fields = ("badge", "nickname", "species", "flags", "status", "why")
    elif kind == "map_enter" and data.get("first_visit") is True:
        fields = ("to", "name")
    elif kind == "battle_end" and data.get("outcome") in ("won", "caught"):
        fields = ("outcome", "kind", "trainer", "trainer_id")
    else:
        return None
    return {"event_id": event["id"], "type": kind, "location": event_location(event),
            "detail": {k: data[k] for k in fields if data.get(k) is not None}}


def run_report(run_dir: Path) -> dict:
    run_dir = Path(run_dir)
    calls: Counter = Counter()
    by_tool: dict[str, Counter] = {}
    starts = GoalStarts()
    failures: dict[tuple, dict] = {}
    milestones: deque = deque(maxlen=RECENT_MILESTONES)
    unmatched: deque = deque(maxlen=EVENT_REFERENCES)
    last_id = milestone_goal = None
    started = completed = missed = milestones_count = since = 0
    for event in EventLog(run_dir / "events.jsonl").iter_events():
        if not isinstance(event.get("id"), str):
            continue
        last_id = event["id"]
        kind, data = event.get("type"), object_fields(event.get("data"))
        if kind == "goal_start":
            started += 1
            starts.add(event)
        if milestone := _milestone(event, data):
            milestones.append(milestone)
            milestones_count += 1
            since = 0
            milestone_goal = next(reversed(starts.pending), None)
        if kind != "goal_end":
            continue
        completed += 1
        start = starts.end(data)
        if not start:
            missed += 1
            unmatched.append(last_id)
        if milestone is None and (not start or start.get("id") != milestone_goal):
            since += 1
        start_data = object_fields(start.get("data"))
        status = _label(data.get("status"), "unknown")
        tool = _label(data.get("tool"), _label(start_data.get("tool"), "unknown"))
        calls[status] += 1
        by_tool.setdefault(tool, Counter())[status] += 1
        reason = _label(data.get("reason"), _label(data.get("error"), "unknown"))
        route_stop = status == "interrupted" and tool in ROUTE_TOOLS and reason not in ROUTINE_ROUTE_STOPS
        if status not in FAILURE_STATUSES and not route_stop:
            continue
        target = goal_target(object_fields(data.get("args")) or object_fields(start_data.get("args")))
        location = event_location(event) or event_location(start) or {}
        key = (tool, json.dumps(target, sort_keys=True), tuple(location.get("map") or ()),
               tuple(location.get("xy") or ()), location.get("map_name") if location.get("map") is None else None)
        group = failures.setdefault(key, {"tool": tool, "target": target, "location": location or None,
                                          "count": 0, "by_status": Counter(), "reasons": Counter(),
                                          "event_ids": deque(maxlen=EVENT_REFERENCES)})
        group["count"] += 1
        group["by_status"][status] += 1
        group["reasons"][reason] += 1
        group["event_ids"].append(last_id)
    for start in starts.pending.values():
        calls["incomplete"] += 1
        tool = _label(object_fields(start.get("data")).get("tool"), "unknown")
        by_tool.setdefault(tool, Counter())["incomplete"] += 1
    groups = sorted(failures.values(), key=lambda g: (g["count"], g["event_ids"][-1]), reverse=True)
    for group in groups:
        group["event_ids"] = list(group["event_ids"])
    return {
        "run_id": run_dir.name, "as_of_event": last_id,
        "calls": {"started": started, "completed": completed, "by_status": calls, "by_tool": by_tool,
                  "incomplete_event_ids": list(starts.pending)[-EVENT_REFERENCES:],
                  "unmatched_ends": missed, "unmatched_end_event_ids": list(unmatched)},
        "failure_groups": groups, "repeated_failure_groups": sum(g["count"] > 1 for g in groups),
        "milestone_count": milestones_count, "milestones": list(milestones),
        "calls_since_last_milestone": since if milestones else None,
    }


def _counts(counts: dict) -> str:
    return ", ".join(f"{kind} {n}" for kind, n in counts.items()) or "none"


def _where(location: dict | None) -> str:
    loc = location or {}
    map_id, xy = loc.get("map"), loc.get("xy")
    key = ".".join(map(str, map_id)) if map_id else None
    name = loc.get("map_name")
    area = f"{name} ({key})" if name and key else name or key or "unknown map"
    return f"{area} {tuple(xy)}" if xy else area


def format_report(report: dict) -> str:
    calls = report["calls"]
    lines = [f"Run {report['run_id']} through {report['as_of_event'] or 'no events'}",
             f"Goals  {calls['started']} started, {calls['completed']} ended ({_counts(calls['by_status'])})"]
    lines.extend(f"  {tool}  {_counts(counts)}" for tool, counts in sorted(calls["by_tool"].items()))
    if calls["incomplete_event_ids"]:
        lines.append(f"Goals without a recorded end  {', '.join(calls['incomplete_event_ids'])}")
    if calls["unmatched_ends"]:
        lines.append(f"Goal ends without a matching start  {calls['unmatched_ends']} "
                     f"({', '.join(calls['unmatched_end_event_ids'])})")
    lines.append(f"Failure and navigation stop groups  {len(report['failure_groups'])} "
                 f"({report['repeated_failure_groups']} repeated)")
    for group in report["failure_groups"]:
        target = json.dumps(group["target"], ensure_ascii=False, sort_keys=True) if group["target"] else ""
        refs = ", ".join(group["event_ids"])
        lines.append(f"  {group['count']}× {group['tool']} {target} at {_where(group['location'])} "
                     f"({_counts(group['by_status'])}, {_counts(group['reasons'])}) [{refs}]")
    recent = report["milestones"]
    if recent:
        lines.append(f"Milestones  {report['milestone_count']} recorded, "
                     f"{report['calls_since_last_milestone']} completed calls since the latest")
        for row in recent:
            detail = json.dumps(row["detail"], ensure_ascii=False) if row["detail"] else ""
            lines.append(f"  {row['event_id']} {row['type']} {detail} at {_where(row['location'])}")
    else:
        lines.append("Milestones  none recorded")
    return "\n".join(lines)
