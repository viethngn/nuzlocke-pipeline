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
