"""The overlay's views over one clip of a finished log: what is on screen at which second."""
from __future__ import annotations

from math import inf

from pipeline.ui.episode import FALLBACK_S, new_episode, tick
from pipeline.ui.reduce import public, step
from pipeline.ui.source import ts
from pipeline.ui.view import Species, new_view

MOMENT_S = 8.0


def clip_frames(events: list[dict], run_json: dict, species: Species, t0: float, length: float) -> list[dict]:
    """[{"start", "view", "moment"}], one per change; `t0` is the clip's start in epoch seconds."""
    view, ep = new_view(run_json, species), new_episode()
    moment, moment_end = None, inf
    now = 0.0
    frames: list[dict] = []

    def put(at: float) -> None:
        start = at - t0
        if not 0 <= start < length:
            return
        if frames and frames[-1]["start"] == start:
            frames.pop()
        shown = {k: v for k, v in public(view).items() if k != "last_id"}
        shown["card"].pop("said", None)  # only the live voice box reads it: no frame of its own
        if not frames or (frames[-1]["view"], frames[-1]["moment"]) != (shown, moment):
            frames.append({"start": start, "view": shown, "moment": moment})

    def run_to(t: float) -> None:
        """What is due before `t` without an event: the first frame, the end card's fallback, the end of a moment."""
        nonlocal view, ep, moment, moment_end
        for at in sorted((inf if frames else t0, ep["since"] + FALLBACK_S if ep["pending"] else inf, moment_end)):
            if at < t:
                if at >= moment_end:
                    moment, moment_end = None, inf
                ep, view = tick(ep, view, at)
                put(at)

    for ev in events:
        now = max(now, ts(ev) or now)  # a clock that steps back must not reorder the clip
        if now - t0 >= length:
            break
        run_to(now)
        try:
            new, ep = step(view, ep, ev, now, species)
        except Exception as e:  # one malformed event must not lose the clip
            print(f'short: skipped {ev.get("id")} ({type(e).__name__})')
            continue
        if new is not view and ev.get("type") in ("death", "badge"):
            moment, moment_end = new["feed"][-1], now + MOMENT_S
        view = new
        put(now)
    run_to(inf)
    return frames
