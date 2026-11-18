import pytest

from pipeline import paths
from pipeline.run import ask
from tests.test_run_recorder import events, make, st


@pytest.fixture
def rec(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "ROMS", tmp_path / "roms")
    calls = []
    monkeypatch.setattr(ask, "_run", lambda *a, **k: calls.append(a[0]))
    r, d = make(tmp_path, [st()])
    r._lookup_ex = type("X", (), {"map_area": {"0.9": "home"}, "areas": {"home": {"name": "Home"}}})()
    r.calls, r.d = calls, d
    return r


def test_ask_writes_event_and_hint(rec):
    out = ask.ask_user(rec, "which statue?", "puzzle")
    assert out["status"] == "waiting_for_user" and out["qid"] and "user_answer" in out["hint"]
    e = events(rec.d)[0]
    assert e["type"] == "user_help" and e["data"] == {"qid": out["qid"], "question": "which statue?", "kind": "puzzle"}
    assert e["shot"] and "notify_error" not in out
    assert rec.calls[0][0] == "osascript" and rec.calls[0][-1] == "which statue?"


def test_notify_failure_not_fatal(rec, monkeypatch):
    def boom(*a, **k):
        raise FileNotFoundError("osascript")
    monkeypatch.setattr(ask, "_run", boom)
    out = ask.ask_user(rec, "q", "other", screenshot=False)
    assert out["status"] == "waiting_for_user" and "osascript" in out["notify_error"]
    assert "shot" not in events(rec.d)[0]


def test_answer_appends_wiki(rec, tmp_path):
    q1 = ask.ask_user(rec, "which\nstatue?", "puzzle")["qid"]
    q2 = ask.ask_user(rec, "can I grind?", "rules")["qid"]
    a1 = ask.user_answer(rec, q1, "the left one")
    a2 = ask.user_answer(rec, q2, "yes")
    wiki = tmp_path / "roms" / "rom" / "wiki" / "wiki"
    area = (wiki / "areas" / "home.md").read_text()
    assert area.startswith("# Home\n") and f"{a1['event_id']}: Q: which statue? A: the left one" in area
    assert f"{a2['event_id']}: Q: can I grind? A: yes" in (wiki / "rulings.md").read_text()
    assert [e["source"] for e in events(rec.d) if e["type"] == "user_answer"] == ["user", "user"]


def test_answer_retry_is_idempotent(rec, tmp_path):
    q = ask.ask_user(rec, "which statue?", "puzzle")["qid"]
    a1 = ask.user_answer(rec, q, "the left one")
    a2 = ask.user_answer(rec, q, "the left one")            # a client-side timeout retry
    assert a2["status"] == "done" and a2["event_id"] == a1["event_id"] and a2["already"]
    assert len([e for e in events(rec.d) if e["type"] == "user_answer"]) == 1
    area = (tmp_path / "roms" / "rom" / "wiki" / "wiki" / "areas" / "home.md").read_text()
    assert area.count(a1["event_id"]) == 1


def test_unknown_qid(rec):
    out = ask.user_answer(rec, "q999", "x")
    assert out["status"] == "failed" and out["reason"] == "unknown_qid"


def test_answer_not_skipped_by_another_runs_line(rec, tmp_path):
    # event ids restart per run; the wiki is per ROM, so another run's line with the same id must not count
    q = ask.ask_user(rec, "which statue?", "puzzle")["qid"]
    eid = f"e{int(events(rec.d)[-1]['id'][1:]) + 1:06d}"  # the id this answer will get
    page = tmp_path / "roms" / "rom" / "wiki" / "wiki" / "areas" / "home.md"
    page.parent.mkdir(parents=True)
    page.write_text(f"# Home\n\n- 2026-01-01 other-run/{eid}: Q: old A: old\n- 2026-01-01 {eid}: Q: older A: older\n")
    a = ask.user_answer(rec, q, "the left one")
    assert a["status"] == "done" and a["event_id"] == eid
    ask.user_answer(rec, q, "the left one")                 # same run, same question: still one line
    assert page.read_text().count(f"{rec.run.run_id}/{eid}: Q: which statue? A: the left one") == 1
