import json
import os

from pipeline.ui.source import LiveTail, load_events, replay_schedule


def _line(n):
    return json.dumps({"n": n}) + "\n"


def test_read_new_returns_only_new_complete_lines(tmp_path):
    tail = LiveTail(tmp_path)
    p = tmp_path / "events.jsonl"
    assert tail.read_new() == []  # missing file
    p.write_text(_line(1) + _line(2) + '{"n": ')
    assert tail.read_new() == [{"n": 1}, {"n": 2}]
    with open(p, "a") as f:
        f.write("3}\n")
    assert tail.read_new() == [{"n": 3}]
    assert tail.read_new() == []


def test_partial_last_line_never_parsed_twice(tmp_path):
    tail = LiveTail(tmp_path)
    p = tmp_path / "events.jsonl"
    p.write_text('{"n": 1}')  # complete JSON but no newline yet
    assert tail.read_new() == []
    with open(p, "a") as f:
        f.write("\n")
    assert tail.read_new() == [{"n": 1}]
    assert tail.read_new() == []
    assert load_events(p) == [{"n": 1}]
    p.write_text(_line(1) + '{"n": 2}')
    assert load_events(p) == [{"n": 1}]


def test_read_state_none_when_unchanged_or_broken(tmp_path):
    tail = LiveTail(tmp_path)
    p = tmp_path / "state.json"
    assert tail.read_state() is None  # missing
    p.write_text('{"a": 1}')
    assert tail.read_state() == {"a": 1}
    assert tail.read_state() is None  # unchanged mtime
    p.write_text('{"a": ')
    st = p.stat()
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    assert tail.read_state() is None  # truncated
    p.write_text('{"a": 2}')
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000))
    assert tail.read_state() == {"a": 2}  # recovers


def _ev(t):
    return {"t": t}


def test_replay_schedule_speed_and_gap_cap():
    evs = [_ev("2026-01-01T00:00:00Z"), _ev("2026-01-01T00:00:10Z"), _ev("2026-01-01T00:10:10Z")]
    delays = [d for d, _ in replay_schedule(evs, speed=10, max_gap=5)]
    assert delays == [0, 1.0, 5.0]


def test_replay_schedule_bad_timestamps_get_zero_delay():
    evs = [_ev("2026-01-01T00:01:00Z"), {"x": 1}, _ev("garbage"), _ev("2026-01-01T00:00:00Z")]
    assert [d for d, _ in replay_schedule(evs)] == [0, 0, 0, 0]
