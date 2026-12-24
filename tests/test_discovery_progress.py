"""discovery.json: the live progress file written by run_discovery / discover."""
import json
from types import SimpleNamespace

import pytest

import pipeline.rom.discover.runner as runner
from pipeline.rom.discover import Found
from pipeline.rom.discover.progress import Progress


def _read(p):
    return json.loads(p.read_text())


def _patch(monkeypatch, **steps):
    for name, fn in steps.items():
        monkeypatch.setattr(runner, name, fn)


def test_statuses_in_order_and_found(tmp_path, monkeypatch):
    path = tmp_path / "discovery.json"
    seen = []

    def pos(c, ask):
        seen.append(("position", _read(path)["steps"][0]["status"]))
        return [1], [2]

    def sb1(c, xs, ys, out, pos_prior=None):
        out.add("gSaveBlock1Ptr", 0x03005D8C, 4, "found via pos")

    _patch(monkeypatch, step_position=pos, step_saveblock1=sb1,
           step_location=lambda c, ask, out, prior=None: None)
    prog = Progress(path, "rom1")
    assert _read(path)["steps"] == []
    runner.run_discovery(None, lambda q: "", "expansion", Found(),
                         only={"position", "saveblock", "location"}, progress=prog)
    d = _read(path)
    assert seen == [("position", "running")]
    by = {s["name"]: s for s in d["steps"]}
    assert [s["name"] for s in d["steps"]] == ["position", "saveblock", "location"]
    assert by["position"]["status"] == "done" and by["position"]["found"] == []
    assert by["saveblock"]["found"] == ["gSaveBlock1Ptr"]
    assert by["saveblock"]["evidence"] == ["gSaveBlock1Ptr: found via pos"]
    assert by["location"]["status"] == "done"
    assert d["rom_id"] == "rom1" and d["question"] is None and d["updated"]


def test_skipped_when_precondition_missing(tmp_path, monkeypatch):
    path = tmp_path / "discovery.json"
    _patch(monkeypatch, step_position=lambda c, ask: ([], []))
    runner.run_discovery(None, lambda q: "", "expansion", Found(),
                         only={"position", "saveblock"}, progress=Progress(path, "r"))
    by = {s["name"]: s["status"] for s in _read(path)["steps"]}
    assert by == {"position": "done", "saveblock": "skipped"}


def test_status_sequence_and_valid_json_every_write(tmp_path, monkeypatch):
    path = tmp_path / "discovery.json"
    history = []
    orig = Progress._write

    def spy(self):
        orig(self)
        d = _read(path)  # must parse after every write
        history.append([s["status"] for s in d["steps"]])

    monkeypatch.setattr(Progress, "_write", spy)
    _patch(monkeypatch, step_position=lambda c, ask: ([], []))
    runner.run_discovery(None, lambda q: "", "expansion", Found(),
                         only={"position", "saveblock"}, progress=Progress(path, "r"))
    assert history[0] == []
    assert ["pending", "pending"] in history
    assert ["running", "pending"] in history
    assert ["done", "pending"] in history
    assert history[-1] == ["done", "skipped"]


def test_question_set_during_ask_and_cleared(tmp_path, monkeypatch):
    path = tmp_path / "discovery.json"
    during = []

    def pos(c, ask):
        ans = ask("Walk right?")
        during.append((ans, _read(path)["question"]))
        return [1], [1]

    _patch(monkeypatch, step_position=pos)
    runner.run_discovery(None, lambda q: during.append(("asked", _read(path)["question"])) or "y",
                         "expansion", Found(), only={"position"}, progress=Progress(path, "r"))
    q = during[0][1]
    assert during[0][0] == "asked" and q["step"] == "position" and q["text"] == "Walk right?" and q["asked"]
    assert during[1][0] == "y" and during[1][1] is None
    assert _read(path)["question"] is None


@pytest.mark.parametrize("exc", [RuntimeError("boom"), KeyboardInterrupt()])
def test_failed_step_recorded(tmp_path, monkeypatch, exc):
    path = tmp_path / "discovery.json"

    def pos(c, ask):
        ask("q?")
        raise exc

    def ask(q):
        return "x"

    _patch(monkeypatch, step_position=pos)
    with pytest.raises(type(exc)):
        runner.run_discovery(None, ask, "expansion", Found(),
                             only={"position", "saveblock"}, progress=Progress(path, "r"))
    d = _read(path)
    by = {s["name"]: s for s in d["steps"]}
    assert by["position"]["status"] == "failed"
    assert "error" in by["position"]
    assert by["saveblock"]["status"] == "pending"
    assert d["question"] is None


def test_failed_while_asking_clears_question(tmp_path, monkeypatch):
    path = tmp_path / "discovery.json"

    def ask(q):
        raise KeyboardInterrupt

    _patch(monkeypatch, step_position=lambda c, a: a("q?"))
    with pytest.raises(KeyboardInterrupt):
        runner.run_discovery(None, ask, "expansion", Found(), only={"position"},
                             progress=Progress(path, "r"))
    d = _read(path)
    assert d["steps"][0]["status"] == "failed" and d["question"] is None


def test_no_progress_still_works(monkeypatch):
    ran = []
    _patch(monkeypatch, step_position=lambda c, ask: ran.append(1) or ([], []))
    out = Found()
    assert runner.run_discovery(None, lambda q: "", "expansion", out, only={"position"}) is out and ran == [1]


def test_flags_step_in_progress_and_signature_passed(tmp_path, monkeypatch):
    path = tmp_path / "discovery.json"
    seen = {}

    def flags(c, ask, out, sig, item_flags, profile=None):
        seen["sig"], seen["items"] = sig, item_flags
        out.add("sb1.flags", 0x13C0, 300, "sig")
        return True

    _patch(monkeypatch, step_flags=flags)
    out = Found()
    out.add("gSaveBlock1Ptr", 0x03005D8C, 4, "t")
    runner.run_discovery(None, lambda q: "", "expansion", out, only={"flags"},
                         flag_signature={"set": [1]}, item_flags={1039: {"map": "0.0", "item_name": "ETHER"}}, progress=Progress(path, "r"))
    assert seen["sig"] == {"set": [1]} and seen["items"] == {1039: {"map": "0.0", "item_name": "ETHER"}}
    s = _read(path)["steps"][0]
    assert s["name"] == "flags" and s["status"] == "done" and s["found"] == ["sb1.flags"]


def test_a_wrapped_step_that_finds_nothing_is_pending_not_done(tmp_path, monkeypatch):
    """The runner passes a step's False on: trainer recording only a pending reason must not read as done."""
    path = tmp_path / "discovery.json"

    def trainer(c, ask, out):
        out.pending["gBattleTypeFlags"] = "2 candidates"
        return False

    _patch(monkeypatch, step_trainer=trainer)
    runner.run_discovery(None, lambda q: "", "expansion", Found(), only={"trainer"}, progress=Progress(path, "r"))
    (s,) = _read(path)["steps"]
    assert (s["status"], s["reason"]) == ("pending", "2 candidates")


def test_party_saveblock2_and_battle_that_found_nothing_are_pending(tmp_path):
    """The real steps over blank RAM: each records why, and the runner passes that on."""
    path = tmp_path / "discovery.json"
    out = Found()
    out.add("gSaveBlock1Ptr", 0x03005D8C, 4, "t")
    blank = SimpleNamespace(read=lambda a, n: bytes(n), read_many=lambda ranges: [bytes(n) for _, n in ranges])
    runner.run_discovery(blank, lambda q: "", "expansion", out, only={"saveblock2", "party", "battle"},
                         progress=Progress(path, "r"))
    steps = _read(path)["steps"]
    assert [(s["name"], s["status"]) for s in steps] == [(n, "pending") for n in ("saveblock2", "party", "battle")]
    assert all(s["reason"] for s in steps)
