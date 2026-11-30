import json
import pathlib

import pytest

from pipeline.nuzlocke.rules import Rules
from pipeline.run.recorder import WATCHDOG_DEFAULT
from tests.test_run_recorder import events, make, st

OK = lambda: {"status": "done"}  # noqa: E731


def test_watchdog_crossing_once(tmp_path):
    rec, d = make(tmp_path, [st()])
    outs = [rec.around("walk_to", {}, lambda: {"status": "failed", "reason": "blocked"}) for _ in range(27)]
    assert not any("watchdog" in o for o in outs[:25])
    assert outs[25]["watchdog"]["goals_since_progress"] == 26 and outs[26]["watchdog"]["goals_since_progress"] == 27
    assert "ask_user" in outs[25]["watchdog"]["hint"]
    assert [e["type"] for e in events(d)].count("watchdog") == 1


def test_progress_resets(tmp_path):
    rec, d = make(tmp_path, [st()])
    for _ in range(26):
        rec.around("walk_to", {}, OK)
    assert rec.around("walk_to", {}, OK)["watchdog"]
    rec._emit("badge", {"badge": 1}, None)
    out = rec.around("walk_to", {}, OK)
    assert "watchdog" not in out and rec._goals_since == 1
    # a first map visit is progress, a revisit is not
    rec._emit("map_enter", {"first_visit": False}, None)
    assert rec._goals_since == 1
    rec._emit("map_enter", {"first_visit": True}, None)
    assert rec._goals_since == 0


def test_budget_from_rules_and_rebuild(tmp_path):
    rec, d = make(tmp_path, [st()])
    rec.engine = type("E", (), {"rules": Rules.from_dict({"watchdog": {"goals_without_progress": 2}}),
                                "check": lambda *a: None, "after": lambda *a: None, "reload": lambda *a: None,
                                "_badges": lambda *a: 0})()
    outs = [rec.around("walk_to", {}, OK) for _ in range(3)]
    assert "watchdog" not in outs[1] and outs[2]["watchdog"]["goals_since_progress"] == 3
    assert Rules.from_dict({}).watchdog_goals == 25
    rec._rebuild()  # the count lives in the log
    assert rec._goals_since == 3


def _flags(*bits):
    b = bytearray(16)
    for n in bits:
        b[n // 8] |= 1 << n % 8
    return bytes(b)


def _st(flags, badges):
    s = st()
    s.flags, s.badges = flags, badges
    return s


def test_badge_and_flag_events_are_progress(tmp_path):
    rec, d = make(tmp_path, [_st(_flags(), [])])
    for _ in range(26):
        rec.around("walk_to", {}, OK)
    assert rec._goals_since == 26
    out = rec.around("walk_to", {}, lambda: setattr(rec, "_reader", lambda c, p: _st(_flags(), [1])) or dict(OK()))
    assert "watchdog" not in out and rec._goals_since == 1
    b = [e for e in events(d) if e["type"] == "badge"]
    assert len(b) == 1 and b[0]["data"] == {"badge": 1} and b[0]["shot"]


def test_flag_set_and_temp_flag_ignored(tmp_path):
    rec, d = make(tmp_path, [_st(_flags(), None), _st(_flags(5), None)] + [_st(_flags(5), None), _st(_flags(5, 0x40), None)])
    rec.around("walk_to", {}, OK)   # only temp flag 5 appeared
    assert "flag_set" not in [e["type"] for e in events(d)]
    rec.around("walk_to", {}, OK)
    fs = [e for e in events(d) if e["type"] == "flag_set"]
    assert len(fs) == 1 and fs[0]["data"] == {"flags": [0x40]}
    assert rec._last_progress == fs[0]["id"] and rec._goals_since == 1


def test_first_read_emits_nothing(tmp_path):
    rec, d = make(tmp_path, [_st(_flags(0x40), [1])])
    rec.around("walk_to", {}, OK)
    assert not {"flag_set", "badge"} & {e["type"] for e in events(d)}


# -- what counts as progress (live-run note 107) -----------------------------------------------------------------------
REPLAYS = json.loads((pathlib.Path(__file__).parent / "fixtures" / "watchdog_replays.json").read_text())


def _replay(rec, evs) -> list[int]:
    """The counter after each goal_end of a logged slice, fed through the recorder's own tracker."""
    course = []
    for eid, t, d in evs:
        rec._track(t, d, eid)
        if t == "goal_end":
            course.append(rec._goals_since)
    return course


def test_stretch4_replay_stays_under_budget(tmp_path):
    """tides-04 stretch 4 (e000990-e001558): trainers beaten, a catch, levels and moves; the old counter reached 38."""
    rec, _ = make(tmp_path, [st()])
    course = _replay(rec, REPLAYS["tides04_stretch4"])
    assert max(course) < WATCHDOG_DEFAULT, course


def test_stuck_replay_crosses_budget(tmp_path):
    """tides-01's moving-truck wall (failed travel_to/walk_to, presses, nothing new), met again and again."""
    rec, _ = make(tmp_path, [st()])
    course = _replay(rec, REPLAYS["tides01_truck_wall"] * 4)
    assert course == list(range(1, len(course) + 1)) and course[-1] > WATCHDOG_DEFAULT


PROGRESS = [("badge", {"badge": 1}), ("catch", {}), ("gift", {}), ("flag_set", {"flags": [0x40]}),
            ("map_enter", {"first_visit": True}), ("battle_end", {"outcome": "won"}),
            ("battle_end", {"outcome": "caught"}), ("level_up", {}), ("move_learned", {}), ("evolution", {}),
            ("tm_taught", {}), ("heal", {}), ("bought", {}), ("sold", {}), ("item_used", {}), ("repel_used", {}),
            ("balls_received", {}), ("grind_session", {}), ("death", {}), ("whiteout", {}), ("run_end", {}),
            ("user_answer", {}), ("goal_end", {"tool": "save_game", "status": "done", "reason": "saved"})]
NOT_PROGRESS = [("map_enter", {"first_visit": False}), ("battle_end", {"outcome": "ran"}), ("party_reorder", {}),
                ("item_given", {}), ("item_taken", {}), ("dialogue", {}), ("decision", {}), ("turn", {}),
                ("encounter", {}), ("nickname", {})]


@pytest.mark.parametrize("t,d", PROGRESS, ids=[f"{t}-{d}" for t, d in PROGRESS])
def test_each_progress_kind_resets(tmp_path, t, d):
    rec, _ = make(tmp_path, [st()])
    for i in range(10):
        rec._track("goal_end", {"tool": "walk_to", "status": "failed", "reason": "unreachable"}, f"e{i:06d}")
    rec._track(t, d, "e000100")
    assert rec._goals_since == 0 and rec._last_progress == "e000100"


@pytest.mark.parametrize("t,d", NOT_PROGRESS, ids=[f"{t}-{d}" for t, d in NOT_PROGRESS])
def test_non_progress_keeps_count(tmp_path, t, d):
    rec, _ = make(tmp_path, [st()])
    for i in range(10):
        rec._track("goal_end", {"tool": "walk_to", "status": "done"}, f"e{i:06d}")
    rec._track(t, d, "e000100")
    assert rec._goals_since == 10


def test_watchdog_says_what_it_saw(tmp_path):
    rec, d = make(tmp_path, [st()])
    rec.emit("level_up", {"mon": "X", "level": 9})
    outs = [rec.around("walk_to", {"x": 2, "y": 5}, lambda: {"status": "failed", "reason": "unreachable"})
            for _ in range(WATCHDOG_DEFAULT + 1)]
    w = outs[-1]["watchdog"]
    assert w["last_progress_kind"] == "level_up"
    assert w["recent"][-1] == "walk_to failed/unreachable" and len(w["recent"]) == 5
    assert "26 calls" in w["hint"] and "walk_to failed/unreachable" in w["hint"] and "ask_user" in w["hint"]
    assert "gained exp" not in w["hint"] and "since then the log has no" in w["hint"]   # task-24 live, fault 17
    rec._rebuild()  # the recent goals live in the log too
    assert rec._recent[-1] == "walk_to failed/unreachable" and rec._last_kind == "level_up"
