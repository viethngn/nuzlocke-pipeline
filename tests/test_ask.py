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


def _note_rec(tmp_path, monkeypatch, map_):
    monkeypatch.setattr(paths, "ROMS", tmp_path / "roms")
    r, d = make(tmp_path, [st(map_=map_)])
    r._lookup_ex = type("X", (), {"map_area": {"0.34": "route-119"}, "areas": {"route-119": {"name": "Route 119"}}})()
    r.extracted["map_names"] = {"0.40": {"name": "Lilycove City: Mart", "town": "Lilycove City"}}
    return r, d


def test_note_is_logged_with_kind_and_topic(tmp_path, monkeypatch):
    rec, d = _note_rec(tmp_path, monkeypatch, (0, 34))
    out = rec.narrate("Winona: stop Dragon Dance first", kind="note", topic="winona-plan")
    e = events(d)[-1]
    assert out == {"status": "done", "event_id": e["id"]} and e["type"] == "narration"
    assert e["data"] == {"text": "Winona: stop Dragon Dance first", "kind": "note", "topic": "winona-plan"}
    assert not (tmp_path / "roms").exists()                  # no rom=True: the wiki is untouched


def test_rom_note_goes_to_the_area_page_once(tmp_path, monkeypatch):
    rec, d = _note_rec(tmp_path, monkeypatch, (0, 34))
    a = rec.narrate("Winona: stop Dragon Dance first", kind="note", topic="winona-plan", rom=True)
    b = rec.narrate("Winona: stop Dragon Dance first", kind="note", topic="winona-plan", rom=True)
    page = tmp_path / "roms" / "rom" / "wiki" / "wiki" / "areas" / "route-119.md"
    body = page.read_text()
    assert a["wiki"] == b["wiki"] == "wiki/wiki/areas/route-119.md" and body.startswith("# Route 119\n")
    assert f" run-001/{a['event_id']} [winona-plan]: Winona: stop Dragon Dance first\n" in body
    assert body.count("[winona-plan]") == 1 and "wiki_tagged" not in a and "(test run)" not in body
    assert b["wiki_skipped"] == "same note on the page" and "wiki_skipped" not in a
    assert (tmp_path / "roms" / "rom" / "wiki" / "wiki.lock").exists()


def test_rom_note_in_a_building_goes_to_the_town_page(tmp_path, monkeypatch):
    rec, d = _note_rec(tmp_path, monkeypatch, (0, 40))
    out = rec.narrate("Mart sells Ultra Balls", kind="note", topic="lilycove-mart", rom=True)
    assert out["wiki"] == "wiki/wiki/areas/lilycove-city.md"
    assert "[lilycove-mart]: Mart sells Ultra Balls" in (tmp_path / "roms" / "rom" / out["wiki"]).read_text()


@pytest.mark.parametrize("kw, reason", [
    ({"kind": "memo"}, "bad_kind"),
    ({"kind": "note", "topic": "t", "text": "x" * 401}, "bad_text"),
    ({"kind": "note", "topic": "t", "text": "  "}, "bad_text"),
    ({"kind": "note"}, "bad_topic"),
    ({"kind": "note", "topic": "Winona Plan"}, "bad_topic"),
    ({"kind": "note", "topic": "x" * 41}, "bad_topic"),
    ({"topic": "winona-plan"}, "bad_topic"),
    ({"rom": True}, "bad_kind"),
])
def test_bad_notes_write_nothing(tmp_path, monkeypatch, kw, reason):
    rec, d = _note_rec(tmp_path, monkeypatch, (0, 34))
    out = rec.narrate(**{"text": "a note", **kw})
    assert out["status"] == "failed" and out["reason"] == reason and out["hint"]
    assert not (d / "events.jsonl").exists() or not events(d)
    assert not (tmp_path / "roms").exists()


def test_note_of_400_chars_is_kept(tmp_path, monkeypatch):
    rec, d = _note_rec(tmp_path, monkeypatch, (0, 34))
    assert rec.narrate("x" * 400, kind="note", topic="t")["status"] == "done"


def test_long_note_hint_gives_its_length(tmp_path, monkeypatch):
    rec, d = _note_rec(tmp_path, monkeypatch, (0, 34))
    out = rec.narrate("x" * 401, kind="note", topic="t")
    assert out["reason"] == "bad_text" and "(this one is 401)" in out["hint"] and "a story has no limit" in out["hint"]
    assert not (d / "events.jsonl").exists() or not events(d)


def test_story_has_no_length_limit(tmp_path, monkeypatch):
    rec, d = _note_rec(tmp_path, monkeypatch, (0, 34))
    assert rec.narrate("x" * 1000)["status"] == "done"
    assert rec.narrate("")["reason"] == "bad_text"
    assert events(d)[-1]["data"]["text"] == "x" * 1000


def test_help_notes_states_the_length_limit():
    from pipeline import guide
    t = str(guide.help_info("notes"))
    assert "a note over 400 characters" in t and "a story has no limit" in t


def test_wiki_failure_keeps_the_logged_note_done(tmp_path, monkeypatch):
    rec, d = _note_rec(tmp_path, monkeypatch, (0, 34))

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(ask, "append_wiki_line", boom)
    out = rec.narrate("a note", kind="note", topic="t", rom=True)
    assert out["status"] == "done" and out["event_id"] == events(d)[-1]["id"] and "wiki" not in out
    assert "disk full" in out["wiki_error"] and len(events(d)) == 1


def test_test_run_wiki_note_is_tagged(tmp_path, monkeypatch):
    import json

    from pipeline.dev import TEST_STORY
    rec, d = _note_rec(tmp_path, monkeypatch, (0, 34))
    d.mkdir(parents=True, exist_ok=True)
    (d / "run.json").write_text(json.dumps({"story": TEST_STORY, "status": "active"}))
    out = rec.narrate("a note", kind="note", topic="t", rom=True)
    body = (tmp_path / "roms" / "rom" / out["wiki"]).read_text()
    assert out["wiki_tagged"] == "test run" and f" run-001/{out['event_id']} [t] (test run): a note\n" in body


def test_wiki_dedupe_matches_the_whole_text_after_the_key(tmp_path, monkeypatch):
    rec, d = _note_rec(tmp_path, monkeypatch, (0, 34))
    rec.narrate("x [t]: y", kind="note", topic="u", rom=True)
    out = rec.narrate("y", kind="note", topic="t", rom=True)
    assert f" run-001/{out['event_id']} [t]: y\n" in (tmp_path / "roms" / "rom" / out["wiki"]).read_text()


def test_real_run_note_is_written_beside_the_same_test_run_line(tmp_path, monkeypatch):
    rec, d = _note_rec(tmp_path, monkeypatch, (0, 34))
    page = tmp_path / "roms" / "rom" / "wiki" / "wiki" / "areas" / "route-119.md"
    page.parent.mkdir(parents=True)
    page.write_text("# Route 119\n\n- 2026-01-01 other-run/e000001 [t] (test run): a note\n")
    out = rec.narrate("a note", kind="note", topic="t", rom=True)
    assert "wiki_skipped" not in out and f" run-001/{out['event_id']} [t]: a note\n" in page.read_text()


def test_test_run_answer_is_tagged_and_read_back_marked(rec, tmp_path):
    import json

    from pipeline.dev import TEST_STORY
    from pipeline.nuzlocke import lookups as L
    area = tmp_path / "roms" / "rom" / "wiki" / "wiki" / "areas" / "home.md"
    q = ask.ask_user(rec, "which statue?", "puzzle")["qid"]
    real = ask.user_answer(rec, q, "left")
    assert f" run-001/{real['event_id']}: Q: which statue? A: left\n" in area.read_text()     # a real run: no tag
    (rec.d / "run.json").write_text(json.dumps({"story": TEST_STORY, "status": "active"}))
    q2 = ask.ask_user(rec, "which statue?", "puzzle")["qid"]
    out = ask.user_answer(rec, q2, "left")
    assert set(out) == {"status", "event_id", "wiki"}                       # the result is unchanged
    assert f" run-001/{out['event_id']} (test run): Q: which statue? A: left\n" in area.read_text()   # same text: written
    assert ask.user_answer(rec, q2, "left")["already"] and area.read_text().count(out["event_id"]) == 1
    ex = type("X", (), {"dir": tmp_path / "roms" / "rom" / "extracted"})()
    assert [L._wiki_text(ln, "run-001") for ln in L.wiki_lines(ex, "home")] == [
        "Q: which statue? A: left", "Q: which statue? A: left (test run)"]
    assert [L._wiki_text(ln, "run-002") for ln in L.wiki_lines(ex, "home")] == [
        "Q: which statue? A: left (from run run-001)", "Q: which statue? A: left (test run) (from run run-001)"]


def test_a_town_page_keeps_the_gender_sign(tmp_path, monkeypatch):
    rec, d = _note_rec(tmp_path, monkeypatch, (0, 40))
    rec.extracted["map_names"] = {"0.40": {"name": "Nidoran♂ Town: Mart", "town": "Nidoran♂ Town"}}
    assert rec.narrate("a note", kind="note", topic="t", rom=True)["wiki"] == "wiki/wiki/areas/nidoran-m-town.md"
