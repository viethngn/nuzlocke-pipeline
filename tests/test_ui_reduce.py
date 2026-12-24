"""One event through every overlay reducer (pipeline/ui/reduce.py)."""
import copy
import json
from pathlib import Path

from pipeline.ui import card, episode
from pipeline.ui.reduce import public, step
from pipeline.ui.view import apply, new_view, species_lookup

FIX = Path(__file__).parent / "fixtures" / "ui"
RUN = FIX / "run_small"
SP = species_lookup(FIX / "sprites.json")
EVENTS = [json.loads(line) for line in (RUN / "events.jsonl").read_text().splitlines()]


def fresh():
    return new_view(json.loads((RUN / "run.json").read_text()), SP), episode.new_episode()


def test_step_equals_the_reducers_by_hand():
    view, ep = fresh()
    want_view, want_ep = fresh()
    for now, ev in enumerate(EVENTS):
        view, ep = step(view, ep, ev, now, SP)
        if ev.get("stream_safe") is not False:
            v = apply(want_view, ev, SP)
            v["card"] = card.update(v["card"], ev, SP)
            want_ep, want_view = episode.on_event(want_ep, v, ev, now, SP, True)
        assert (view, ep) == (want_view, want_ep), ev["id"]
    assert view["last_id"] == "e000015" and view["end"] is not None  # the log reached the end card


def test_stream_unsafe_event_changes_nothing():
    view, ep = fresh()
    for ev in EVENTS[:11]:  # through the badge: an end card is pending
        view, ep = step(view, ep, ev, 1.0, SP)
    assert ep["pending"]
    before = copy.deepcopy((view, ep))
    ev = {"id": "e1", "type": "narration", "town": "Route 102", "data": {"text": "secret"}, "stream_safe": False}
    assert step(view, ep, ev, 2.0, SP) == before


def test_step_does_not_mutate_its_inputs():
    view, ep = fresh()
    for ev in EVENTS:
        before = copy.deepcopy((view, ep, ev))
        out = step(view, ep, ev, 1.0, SP)
        assert (view, ep, ev) == before, ev["id"]
        view, ep = out


def test_public_drops_private_keys_at_every_depth():
    x = {"a": 1, "_b": 2, "c": {"_d": 3, "e": [{"_f": 4, "g": 5}, [{"_h": 6}], "_text"]}}
    assert public(x) == {"a": 1, "c": {"e": [{"g": 5}, [{}], "_text"]}}


def test_a_dead_mon_is_not_alive_on_the_end_card():
    view, ep = fresh()
    log = [*EVENTS[:9], {"id": "e1", "type": "death", "data": {"personality": 1001, "species": 258, "nickname": "Pebble"}},
           EVENTS[8],  # a later snapshot that still has it at 12 HP
           {"id": "e2", "type": "run_end", "data": {"status": "lost"}}, {"id": "e3", "type": "narration", "data": {"text": "Over."}}]
    for ev in log:
        view, ep = step(view, ep, ev, 1.0, SP)
    assert [d["nickname"] for d in view["end"]["deaths"]] == ["Pebble"]
    assert {m["nickname"] for m in view["end"]["team"] if m["hp"] != 0} == {"Gust"}
