"""One event through every overlay reducer: shared by the live server and the Shorts builder."""
from __future__ import annotations

from pipeline.ui import card, episode
from pipeline.ui.view import Species, apply


def step(view: dict, ep: dict, ev: dict, now: float, species: Species, live_started: bool = True) -> tuple[dict, dict]:
    """(view, ep) after `ev`. Raises on a malformed event; the inputs are never changed."""
    if ev.get("stream_safe") is False:
        return view, ep
    v = apply(view, ev, species)
    v["card"] = card.update(v["card"], ev, species)
    ep, v = episode.on_event(ep, v, ev, now, species, live_started)
    return v, ep


def public(x):
    """Drop private keys ("_pids", "_keep") at every depth before sending."""
    if isinstance(x, dict):
        return {k: public(v) for k, v in x.items() if not k.startswith("_")}
    if isinstance(x, list):
        return [public(v) for v in x]
    return x
