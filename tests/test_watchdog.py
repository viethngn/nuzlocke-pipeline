from pipeline.nuzlocke.rules import Rules
from tests.test_run_recorder import events, make, st

OK = lambda: {"status": "done"}  # noqa: E731


def test_watchdog_crossing_once(tmp_path):
    rec, d = make(tmp_path, [st()])
    outs = [rec.around("walk_to", {}, lambda: {"status": "failed", "reason": "blocked"}) for _ in range(27)]
    assert not any("watchdog" in o for o in outs[:25])
    assert outs[25]["watchdog"]["goals_since_progress"] == 26 and outs[26]["watchdog"]["goals_since_progress"] == 27
    assert outs[25]["watchdog"]["hint"] == "consider ask_user"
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
                                "check": lambda *a: None, "after": lambda *a: None, "reload": lambda *a: None})()
    outs = [rec.around("walk_to", {}, OK) for _ in range(3)]
    assert "watchdog" not in outs[1] and outs[2]["watchdog"]["goals_since_progress"] == 3
    assert Rules.from_dict({}).watchdog_goals == 25
    rec._rebuild()  # the count lives in the log
    assert rec._goals_since == 3
