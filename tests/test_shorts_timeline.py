import json
from datetime import datetime, timezone

import pytest

from pipeline.shorts.timeline import clip_frames

T0 = 1_760_000_000.0
NAMES = {7: "Wobblefin", 8: "Mossback", 9: "Emberkit"}


def species(sid):
    return NAMES.get(sid, f"#{sid}"), None


def ev(at, kind, /, n=1, **data):
    """An event `at` seconds after the clip's start (None = no time)."""
    e = {"id": f"e{n:06d}", "type": kind, "data": data, "stream_safe": True}
    if at is not None:
        e["t"] = datetime.fromtimestamp(T0 + at, timezone.utc).isoformat()
    return e


def say(at, text, **kw):
    return ev(at, "narration", text=text, **kw)


def fall(at, nick="Bramble"):
    return ev(at, "death", species=7, nickname=nick)


def clip(*events, length=120.0):
    return clip_frames(list(events), {"story": "testsea", "attempt": 2}, species, T0, length)


def starts(frames):
    return [f["start"] for f in frames]


def texts(frame):
    return [i["text"] for i in frame["view"]["feed"]]


def moments(frames):
    return [f["moment"] and f["moment"]["text"] for f in frames]


def test_first_frame_holds_all_before_the_clip_then_one_frame_per_change():
    frames = clip(say(-500, "a"), say(-1, "b"), say(3, "c"), say(7.5, "d"), say(20, "late"), say(25, "later"), length=20)
    assert starts(frames) == pytest.approx([0, 3, 7.5])
    assert [texts(f) for f in frames] == [["a", "b"], ["a", "b", "c"], ["a", "b", "c", "d"]]


def test_event_at_the_clip_start_is_in_the_first_frame():
    frames = clip(say(-1, "a"), say(0, "b"))
    assert starts(frames) == pytest.approx([0]) and texts(frames[0]) == ["a", "b"]


def test_events_at_one_instant_give_one_frame():
    frames = clip(say(3, "a"), say(3, "b"))
    assert starts(frames) == pytest.approx([0, 3]) and texts(frames[1]) == ["a", "b"]


@pytest.mark.parametrize("quiet", [
    ev(3, "decision", n=2, kind="step", reason="walk on"),
    {**say(3, "secret", n=2), "stream_safe": False},
    {**fall(3), "stream_safe": False},
])
def test_event_with_no_visible_change_gives_no_frame(quiet):
    frames = clip(say(-1, "a"), quiet)
    assert starts(frames) == pytest.approx([0])
    assert texts(frames[0]) == ["a"] and frames[0]["moment"] is None


def test_last_id_and_private_keys_are_absent():
    party = [{"personality": 11, "species": 7, "nickname": "Bramble", "level": 9}]
    frames = clip(ev(-1, "party_change", party=party), ev(2, "battle_start", kind="wild", party=[], opponent=[]))
    assert len(frames) == 2
    text = json.dumps(frames)
    assert '"last_id"' not in text and '"_' not in text


@pytest.mark.parametrize("event, text", [
    (fall(5), "Bramble the Wobblefin fell"),
    (ev(5, "badge", badge=1, new_cap=20), "Badge 1 won"),
])
def test_moment_lasts_8_s_and_its_end_makes_a_frame(event, text):
    frames = clip(event, say(9, "hm"), length=30)
    assert starts(frames) == pytest.approx([0, 5, 9, 13])
    assert moments(frames) == [None, text, text, None]


def test_moment_ending_at_the_clip_end_makes_no_frame():
    assert starts(clip(fall(5), length=13)) == pytest.approx([0, 5])


def test_newer_moment_replaces_the_older_and_runs_its_own_8_s():
    frames = clip(fall(5), fall(10, "Thistle"))
    assert starts(frames) == pytest.approx([0, 5, 10, 18])
    assert moments(frames) == [None, "Bramble the Wobblefin fell", "Thistle the Wobblefin fell", None]


@pytest.mark.parametrize("at, want_starts, shown", [(-3, [0, 5], True), (-8, [0], False), (-50, [0], False)])
def test_moment_from_before_the_clip(at, want_starts, shown):
    frames = clip(fall(at))
    assert starts(frames) == pytest.approx(want_starts)
    assert bool(frames[0]["moment"]) is shown and frames[-1]["moment"] is None


@pytest.mark.parametrize("after", [[], [ev(100, "decision", n=2, kind="step")], [say(100, "too late", n=2)]])
def test_end_card_falls_back_after_60_s(after):
    frames = clip(ev(5, "badge", badge=1), *after)
    assert starts(frames)[:4] == pytest.approx([0, 5, 13, 65])
    assert [bool(f["view"]["end"]) for f in frames[:4]] == [False, False, False, True]
    assert all(f["view"]["end"]["goodbye"] is None for f in frames[3:])


def test_end_card_fallback_due_before_the_clip_is_in_the_first_frame():
    frames = clip(ev(-90, "badge", badge=1))
    assert starts(frames) == pytest.approx([0]) and frames[0]["view"]["end"]["badge"] == 1


def test_goodbye_shows_the_end_card_at_once():
    frames = clip(ev(5, "badge", badge=1), say(20, "bye"))
    assert starts(frames) == pytest.approx([0, 5, 13, 20])
    assert frames[-1]["view"]["end"]["goodbye"] == "bye"


@pytest.mark.parametrize("second", [say(None, "b"), {**say(None, "b"), "t": "soon"}, say(2, "b")])
def test_no_time_or_a_clock_stepping_back_takes_the_previous_time(second):
    frames = clip(say(4, "a"), second, say(6, "c"))
    assert starts(frames) == pytest.approx([0, 4, 6])
    assert [texts(f) for f in frames] == [[], ["a", "b"], ["a", "b", "c"]]


def test_malformed_event_is_skipped():
    frames = clip(say(2, "a"), {**ev(4, "death"), "data": "oops"}, say(6, "b"))
    assert starts(frames) == pytest.approx([0, 2, 6])
    assert texts(frames[-1]) == ["a", "b"] and moments(frames) == [None] * 3


def test_clip_starting_mid_battle():
    frames = clip(
        ev(-30, "battle_start", kind="trainer", party=[{"personality": 11, "species": 7, "level": 9, "hp": 30, "max_hp": 30}],
           opponent=[{"species": 8, "level": 8}, {"species": 9, "level": 10}]),
        ev(-5, "turn", n=2, active=11, action={"move": 0},
           preview={"mine": [{"move": "Splashdown", "minPct": 40, "maxPct": 50}], "theirs": [], "hp": {"you": "22/30", "foe": "10/20"}},
           hits=[{"side": "you", "attacker": "Bramble", "target": "Foe Mossback"}]),
        ev(10, "battle_end", n=3))
    assert starts(frames) == pytest.approx([0, 10])
    card = frames[0]["view"]["card"]
    assert card["mode"] == "battle" and card["rows"][0]["move"] == "Splashdown"
    assert (card["ours"]["nickname"], card["ours"]["hp"]) == ("Bramble", 22)
    assert (card["foe"]["species"], card["foe"]["hp_pct"]) == ("Mossback", 50)
    assert frames[1]["view"]["card"]["mode"] == "area"


def test_decision_makes_its_own_frame_before_its_turn():
    preview = {"mine": [{"move": "Splashdown", "minPct": 40, "maxPct": 50}], "theirs": [], "hp": {"you": "22/30", "foe": "10/20"}}
    frames = clip(
        ev(2, "battle_start", kind="wild", party=[{"personality": 11, "species": 7, "level": 9, "hp": 30, "max_hp": 30}],
           opponent=[{"species": 8, "level": 8}]),
        ev(5, "decision", n=2, kind="battle_turn", chosen={"action": {"move": 0}}, reason="now", context={"preview": preview}),
        ev(9, "turn", n=3, active=11, action={"move": 0}, preview=preview, hits=[]))
    assert starts(frames)[:3] == pytest.approx([0, 2, 5])
    card = frames[2]["view"]["card"]
    assert card["rows"][0]["chosen"] and card["reason"] == "now" and card["foe"]["hp_pct"] == 50


def test_battle_narration_leaves_no_trace_on_the_card():
    frames = clip(ev(2, "battle_start", kind="wild", party=[], opponent=[{"species": 8, "level": 8}]),
                  say(5, "here we go", n=2), ev(7, "recovery", n=3), ev(8, "decision", n=4, kind="battle_turn", reason="now"),
                  say(9, "again", n=5), ev(10, "turn", n=6, action={"run": True}, preview={}, hits=[]))
    assert starts(frames) == pytest.approx([0, 2, 5, 9, 10])  # what only the live voice box shows makes no frame
    assert all("said" not in f["view"]["card"] for f in frames)
    assert frames[-1]["view"]["card"]["reason"] == "now"


def test_empty_log_gives_one_opening_frame():
    frames = clip()
    assert starts(frames) == pytest.approx([0])
    assert frames[0]["view"]["header"]["story"] == "testsea" and frames[0]["moment"] is None
