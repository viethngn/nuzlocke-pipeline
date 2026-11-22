"""ask_user / user_answer: the agent hands a question to the human, and the answer lands in the run log and the ROM's wiki."""
from __future__ import annotations

import datetime
import subprocess

HINT = "Stop pressing buttons. Ask the user this question in chat, then call user_answer(qid, answer)."
KINDS = ("puzzle", "rules", "other")
TEST_TAG = "(test run)"  # after the key of a wiki note a test run wrote: readers may show or skip it
_run = subprocess.run  # tests replace this: they must never call osascript


def notify(question: str) -> str | None:
    """Desktop notification; the question travels as an argv item, so it is never parsed as AppleScript. Returns an error or None."""
    try:
        _run(["osascript", "-e", "on run argv", "-e", 'display notification (item 1 of argv) with title "Nuzlocke: question"',
              "-e", "end run", question[:200]], timeout=5, check=True, capture_output=True)
        return None
    except Exception as e:  # noqa: BLE001 - a missing osascript or a timeout must not stop the run
        return f"{type(e).__name__}: {e}"


def _one_line(s: str) -> str:
    return " ".join(str(s).split())


def ask_user(rec, question: str, kind: str = "puzzle", screenshot: bool = True) -> dict:
    if rec.run is None:
        return {"status": "failed", "reason": "no_run", "hint": "no active run"}
    if kind not in KINDS:
        return {"status": "failed", "reason": "bad_kind", "hint": f"kind is one of {', '.join(KINDS)}"}
    rec._open()
    try:
        qid = f"q{sum(1 for e in rec.log.tail(10**9) if e['type'] == 'user_help') + 1:03d}"
        st = rec._read()
        eid = rec._emit("user_help", {"qid": qid, "question": question, "kind": kind}, st, source="claude", shot=screenshot)
        rec._write_state(st, None, eid)
        out = {"status": "waiting_for_user", "qid": qid, "hint": HINT}
        if err := notify(question):
            out["notify_error"] = err
        return out
    except Exception as e:  # noqa: BLE001
        return {"status": "failed", "reason": "record_error", "hint": f"{type(e).__name__}: {e}"}


def _area_page(rec, ev) -> tuple[str, str]:
    """(file stem, title) of the area the question was asked in, from the area table; the map name when it has none."""
    from pipeline.rom.extract.story import slug

    try:
        from pipeline import paths
        from pipeline.nuzlocke import lookups

        ex = rec._lookup_ex or lookups.Extracted(paths.rom_dir(rec.run.rom_id) / "extracted")
        aid = ex.map_area.get(".".join(map(str, ev.get("map") or [])))
        if aid:
            return aid, ex.areas[aid]["name"]
    except Exception:  # noqa: BLE001
        pass
    name = ev.get("town") or ev.get("map_name") or "unsorted"     # a page per town, not per building
    return slug(name) or "unsorted", name


def is_test_run(rec) -> bool:
    """The run's run.json story is the test story (dev.TEST_STORY); no readable run.json is a real run."""
    from pipeline.dev import TEST_STORY
    from pipeline.run.context import load_run_json

    try:
        return load_run_json(rec.run.dir).get("story") == TEST_STORY
    except Exception:  # noqa: BLE001 - no readable run.json: not a test run
        return False


def append_wiki_line(rec, ev, text: str, key: str) -> tuple[str, bool]:
    """Append `- <date> <key>: <text>` to the ROM wiki page of `ev` (rulings for a rules question, else its area's page).
    Skipped when the page has `key` already, or, for a tagged key (`run/eid [topic]`, maybe ending in TEST_TAG), a
    line with the same tag and text (a test-run note also counts a real run's line). Returns (the page's path relative
    to the ROM folder, whether the line was written)."""
    from pipeline import paths
    from pipeline.run.events import EventLog

    root = paths.rom_dir(rec.run.rom_id)
    wiki = root / "wiki" / "wiki"
    if ev["data"].get("kind") == "rules":
        page, title = wiki / "rulings.md", "Rulings"
    else:
        stem, title = _area_page(rec, ev)
        page = wiki / "areas" / f"{stem}.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    tag = key.partition(" ")[2]
    # only a note's `[topic]` key dedupes on text; an answer (maybe tagged) dedupes on its key alone
    wanted = {f"{tag}: {text}", f"{tag.removesuffix(' ' + TEST_TAG)}: {text}"} if tag.startswith("[") else set()
    with EventLog(wiki)._locked():  # one lock (<rom>/wiki/wiki.lock) for every page: runs share the wiki
        if not page.exists():
            page.write_text(f"# {title}\n\n")
        body = page.read_text(encoding="utf-8")
        same = any(ln.split(" ", 3)[3:] and ln.split(" ", 3)[3] in wanted for ln in body.splitlines())
        write = f" {key}: " not in body and not same
        if write:
            with page.open("a", encoding="utf-8") as f:
                f.write(f"- {datetime.date.today()} {key}: {text}\n")
    return str(page.relative_to(root)), write


def user_answer(rec, qid: str, answer: str) -> dict:
    if rec.run is None:
        return {"status": "failed", "reason": "no_run", "hint": "no active run"}
    rec._open()
    evs = rec.log.tail(10**9)
    q = next((e for e in evs if e["type"] == "user_help" and e["data"].get("qid") == qid), None)
    if q is None:
        return {"status": "failed", "reason": "unknown_qid", "hint": f"no question {qid!r} in this run's log"}
    # one answer per question: a retry returns the first one (and only fills in a wiki line a crash left out)
    old = next((e for e in evs if e["type"] == "user_answer" and e["data"].get("qid") == qid), None)
    try:
        if old is None:
            st = rec._read()
            eid = rec._emit("user_answer", {"qid": qid, "answer": answer}, st, source="user")
            rec._write_state(st, None, eid)
        else:
            eid, answer = old["id"], old["data"].get("answer", "")
        page, _ = append_wiki_line(rec, q, f"Q: {_one_line(q['data']['question'])} A: {_one_line(answer)}",
                                f"{rec.run.run_id}/{eid}"  # event ids restart per run but the wiki is per ROM
                                + (f" {TEST_TAG}" if is_test_run(rec) else ""))
        out = {"status": "done", "event_id": eid, "wiki": page}
        return out if old is None else {**out, "already": True, "answer": answer}
    except Exception as e:  # noqa: BLE001
        return {"status": "failed", "reason": "record_error", "hint": f"{type(e).__name__}: {e}"}
