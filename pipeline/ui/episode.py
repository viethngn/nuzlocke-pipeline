"""Episode end card: a badge or run_end ends an episode; the next narration is its goodbye."""
from __future__ import annotations

from typing import Callable

Species = Callable[[int], tuple[str, str | None]]

FALLBACK_S = 60.0


def new_episode() -> dict:
    return {"pending": None, "since": None, "shown_at": None, "catches": [], "deaths": []}


def _show(ep: dict, view: dict, goodbye: str | None, now: float) -> tuple[dict, dict]:
    end = {**ep["pending"], "goodbye": goodbye}
    return {**ep, "pending": None, "since": None, "shown_at": now}, {**view, "end": end}


def on_event(ep: dict, view: dict, event: dict, now: float, species: Species,
             live_started: bool = True) -> tuple[dict, dict]:
    kind, data = event.get("type"), event.get("data") or {}
    if kind == "catch":
        return {**ep, "catches": ep["catches"] + [data.get("nickname")]}, view
    if kind == "death":
        name, icon = species(data.get("species"))
        return {**ep, "deaths": ep["deaths"] + [{"nickname": data.get("nickname"), "species": name,
                                                 "icon": icon}]}, view
    if kind in ("badge", "run_end"):
        if kind == "badge":
            episode = badge = data.get("badge")
            result = "badge"
        else:
            badge = view["header"]["badges"]
            episode, result = badge + 1, data.get("status")
        pending = {"episode": episode, "result": result, "badge": badge, "catches": ep["catches"],
                   "deaths": ep["deaths"], "team": list(view["team"])}
        # tallies reset at every trigger, live or not, so history still counts per episode
        ep = {**ep, "catches": [], "deaths": []}
        if not live_started:
            return ep, view
        return {**ep, "pending": pending, "since": now}, view
    if kind == "narration" and ep["pending"]:
        return _show(ep, view, data.get("text"), now)
    if kind == "goal_start" and ep["pending"] and data.get("tool") != "advance_dialog":
        return _show(ep, view, None, now)  # play moved on without a goodbye
    if kind == "goal_start" and view.get("end") is not None:
        return {**ep, "shown_at": None}, {**view, "end": None}
    return ep, view


def tick(ep: dict, view: dict, now: float) -> tuple[dict, dict]:
    if ep["pending"] and now - ep["since"] >= FALLBACK_S:
        return _show(ep, view, None, now)
    return ep, view


def card_shown_at(ep: dict) -> float | None:
    return ep["shown_at"]
