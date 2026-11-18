"""Audit fixes for pipeline/run and pipeline/nuzlocke: items 3, 8, 9, 15-18."""
import json
import os
from types import SimpleNamespace as NS

import pytest

from pipeline.nuzlocke import lookups
from pipeline.nuzlocke.engine import RulesEngine
from pipeline.nuzlocke.rules import Rules, level_cap
from pipeline.run import context
from pipeline.run.cast import build_cast
from pipeline.run.check_log import check_log
from pipeline.run.events import EventLog
from pipeline.run.state import snapshot_from
from tests.test_nuzlocke_engine import PARTY, Sink, end, env, make_engine, mon, st, wild  # noqa: F401
from tests.test_rules_wiring import make as make_wired, wild_state
from tests.test_run_recorder import events, st as rst
from tests.test_run_events import EXTRACTED, _Tables, _gs
from tests.test_check_log import good


# 3 -------------------------------------------------------------------------------------------
def test_bad_checksum_slot_does_not_lose_deaths_or_badges(env):  # noqa: F811
    eng, s = make_engine(env), Sink()
    bad = {"bad_checksum": True}
    before = st("battle", party=[mon(1, 1, hp=20), bad, mon(3, 10, hp=20)], enemy=[mon(9, 30)], badges=0)
    after = st("battle", party=[mon(1, 1, hp=0), bad, mon(3, 10, hp=20)], enemy=[mon(9, 30)], badges=1)
    eng.after("battle_turn", {}, {}, before, after, [{"id": "e000900", "type": "faint", "data": {"personality": 1}}], s)
    assert [d[1]["personality"] for d in s.of("death")] == [1] and s.of("badge")
    # no crash on the dict slot, and the rule check fails closed on it
    assert eng.check("use_item", {"item": "Rare Candy", "slot": 2}, after).startswith("rule_check_failed")


# 8 -------------------------------------------------------------------------------------------
def test_crashed_rule_check_refuses_and_presses_nothing(tmp_path):
    rec, d, eng = make_wired(tmp_path, [rst(map_=(0, 16))] * 6)
    eng.check = lambda *a: 1 / 0
    called = []
    out = rec.around("walk_to", {}, lambda: called.append(1) or {"status": "done"})
    assert not called
    assert out["status"] == "failed" and out["reason"] == "rule_check_failed" and "ZeroDivisionError" in out["record_error"]
    assert [e for e in events(d) if e["type"] == "goal_end"][-1]["data"]["reason"] == "rule_check_failed"


# 9 -------------------------------------------------------------------------------------------
def test_torn_multibyte_tail_is_readable_and_repaired(tmp_path):
    p = tmp_path / "events.jsonl"
    log = EventLog(p)
    log.append("narration", {"text": "Pokémon"})
    with open(p, "ab") as f:
        f.write('{"id": "e000002", "data": {"t": "é'.encode()[:-1])  # cut inside the 2-byte "é"
    assert [e["id"] for e in log.tail(5)] == ["e000001"]
    assert [e["id"] for e in log.since(None)] == ["e000001"]
    assert check_log(tmp_path) is not None  # does not raise on the torn line
    assert log.append("narration", {"text": "next"}) == "e000002"
    assert [e["id"] for e in log.tail(5)] == ["e000001", "e000002"]


# 15 ------------------------------------------------------------------------------------------
SEGS = [{"cap": 15}, {"cap": 19}]


def test_one_level_cap_everywhere():
    assert level_cap(SEGS, Rules(), 1) == 19 and level_cap(SEGS, Rules(), 9) == 19
    assert level_cap(SEGS, Rules(), None) is None                           # unreadable badges: unknown
    assert level_cap(SEGS, Rules(level_cap_enabled=False), 1) is None
    s = snapshot_from(_gs(badges=1), NS(), _Tables(), EXTRACTED, None, None, rules=Rules(level_cap_enabled=False))
    assert s["level_cap"] is None
    assert lookups.level_cap(NS(segments=SEGS, bosses=[]), Rules(), None) is None
    assert lookups.level_cap(NS(segments=SEGS, bosses=[]), Rules(level_cap_enabled=False), 0) is None


def test_engine_unreadable_badges_cap_unknown(env):  # noqa: F811
    eng, s = make_engine(env), Sink()
    unread = st(party=[mon(1, 1, level=40)])
    unread.badges = None
    assert eng.cap(None) is None
    r = eng.after("walk_to", {}, {}, unread, unread, [], s)
    assert r["cap"] is None and r["over_cap"] == []


# 16 ------------------------------------------------------------------------------------------
def _catch(eng, s, party):
    wild(eng, s, party=party)
    after_party = party if len(party) >= 6 else party + [mon(500, 10)]
    end(eng, s, "caught", party=party, after_party=after_party)
    return s.of("catch")[0][1]


def test_catch_into_a_full_party_goes_to_the_pc(env):  # noqa: F811
    full = [mon(100 + i) for i in range(6)]
    eng, s = make_engine(env), Sink()
    data = _catch(eng, s, full)
    assert data["in_party"] is False
    log = [{"id": "e000001", "type": "catch", "data": data, "map_name": "R"}]
    assert build_cast(log, None)["members"]["000001f4"]["status"] == "benched"
    eng2, s2 = make_engine(env), Sink()
    assert _catch(eng2, s2, [mon(100)])["in_party"] is True


def test_catch_with_unreadable_party_is_unknown_and_old_logs_stay_party():
    ev = {"id": "e000001", "type": "catch", "data": {"personality": 5, "species": 1, "in_party": None}}
    assert build_cast([ev], None)["members"]["00000005"]["status"] == "unknown"
    del ev["data"]["in_party"]
    assert build_cast([ev], None)["members"]["00000005"]["status"] == "party"


def test_check_log_has_no_gap_for_a_box_catch(tmp_path):
    log = good()
    log[1]["data"]["in_party"] = False
    log[6]["data"]["personality"] = 999       # nobody dies: the catch stays in the cast
    (tmp_path / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in log))
    (tmp_path / "state.json").write_text(json.dumps({"party": [], "last_event_id": "e000008"}))
    assert not [g for g in check_log(tmp_path) if g["kind"] == "cast_out_of_step"]


# 17 ------------------------------------------------------------------------------------------
def test_tail_and_since_read_from_the_end(tmp_path):
    log = EventLog(tmp_path / "events.jsonl")
    for i in range(300):
        log.append("x", {"i": i, "pad": "é" * 200})
    assert [e["data"]["i"] for e in log.tail(2)] == [298, 299]
    assert len(log.tail(10**9)) == 300 and log.tail(0) == []
    assert [e["id"] for e in log.since("e000298")] == ["e000299", "e000300"]
    assert log.since("e000300") == [] and len(log.since(None)) == 300


def test_cast_fold_is_incremental(tmp_path, monkeypatch):
    rec, d = __import__("tests.test_run_recorder", fromlist=["make"]).make(tmp_path, [rst()] * 20)
    rec.around("walk_to", {}, lambda: {"status": "done"})
    rec.emit("catch", {"personality": 7, "species": 1, "level": 5, "in_party": True})
    rec._write_cast()
    seen = []
    orig = rec.log.since
    rec.log.since = lambda eid: (seen.append(eid), orig(eid))[1]
    rec.emit("level_up", {"personality": 7, "level": 6})
    rec._write_cast()
    assert seen and seen[0] is not None and "00000007" in json.loads((d / "cast.json").read_text())["members"]
    assert json.loads((d / "cast.json").read_text())["members"]["00000007"]["level"] == 6
    # a fresh recorder folds from disk and agrees
    full = build_cast(EventLog(d / "events.jsonl").tail(10**9), None)["members"]
    assert json.loads((d / "cast.json").read_text())["members"] == json.loads(json.dumps(full))


# 18 ------------------------------------------------------------------------------------------
def test_run_json_write_is_atomic(tmp_path, monkeypatch):
    run = tmp_path
    (run / "run.json").write_text(json.dumps({"status": "active", "ended": None}))
    before = (run / "run.json").read_text()

    def boom(*a):
        raise OSError("boom")
    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        context.set_status(run, "lost", "x")
    assert (run / "run.json").read_text() == before
    assert not list(run.glob(".run-*.tmp"))


def test_set_status_failure_does_not_abort_after(env, monkeypatch):  # noqa: F811
    eng, s = make_engine(env), Sink()
    monkeypatch.setattr(context, "set_status", lambda *a: (_ for _ in ()).throw(OSError("disk")))
    party = [mon(1, 1, hp=0)]
    r = eng.after("battle_turn", {}, {}, st("battle", party=party, enemy=[mon(9, 30)]),
                  st("battle", party=party, enemy=[mon(9, 30)]),
                  [{"id": "e000900", "type": "faint", "data": {"personality": 1}}], s)
    assert s.of("run_end") and s.of("rule_note")[0][1]["note"] == "set_status_failed"
    assert "cap" in r  # the rest of after() ran
