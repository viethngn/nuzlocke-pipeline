import json
import os
import re
from pathlib import Path

import pytest

from pipeline.run import saves as S
from pipeline.run.events import EventLog


class Client:
    def __init__(self):
        self.saved, self.loaded = [], []

    def save_state(self, path):
        Path(path).write_bytes(b"ss")
        self.saved.append(str(path))

    def load_state(self, path):
        self.loaded.append(str(path))


def test_rolling_buffer_keeps_five(tmp_path):
    c = Client()
    p = S.SavePolicy(c, tmp_path)
    rels = [p.checkpoint("goal_start", f"e{i:06d}") for i in range(1, 9)]
    assert rels[-1] == "saves/goal-e000008.ss0"
    left = sorted(f.name for f in (tmp_path / "saves").glob("goal-*"))
    assert left == [f"goal-e{i:06d}.ss0" for i in range(3, 9)]   # five kept + the current goal's


def test_trainer_battle_saves_once_wild_never(tmp_path):
    c = Client()
    p = S.SavePolicy(c, tmp_path)
    assert p.checkpoint("battle_start", "e000010", kind="wild") is None
    assert p.checkpoint("battle_start", "e000011", kind=None) is None
    a = p.checkpoint("battle_start", "e000012", kind="trainer")
    b = p.checkpoint("battle_start", "e000012", kind="trainer")
    assert a == b == "saves/battle-e000012.ss0"
    assert len(c.saved) == 1


def test_milestone_not_rolled(tmp_path):
    p = S.SavePolicy(Client(), tmp_path)
    m = p.milestone("e000001", "gym-1")
    for i in range(2, 12):
        p.at_goal_start(f"e{i:06d}")
    assert (tmp_path / m).exists()


def test_save_failure_returns_none(tmp_path):
    class Bad(Client):
        def save_state(self, path):
            raise OSError("x")
    assert S.SavePolicy(Bad(), tmp_path).at_goal_start("e000001") is None


def run_dir(tmp_path):
    d = tmp_path / "run"
    (d / "saves").mkdir(parents=True)
    return d


def test_recover_requires_reason(tmp_path):
    d = run_dir(tmp_path)
    for r in (None, "", "  "):
        with pytest.raises(ValueError):
            S.recover(Client(), d, r)


def test_recover_loads_newest_and_logs(tmp_path):
    d = run_dir(tmp_path)
    old, new = d / "saves" / "goal-e000001.ss0", d / "saves" / "stop-x.ss0"
    old.write_bytes(b"1")
    new = S.save_stop_checkpoint(Client(), d, name=new.name)
    os.utime(old, (3, 3)); os.utime(new, (2, 2))
    c = Client()
    S.recover(c, d, "test")
    assert c.loaded == [str(new)]
    ev = [json.loads(x) for x in (d / "events.jsonl").read_text().splitlines()]
    assert ev[-1]["type"] == "recovery" and ev[-1]["source"] == "user"
    assert ev[-1]["data"]["reason"] == "test" and ev[-1]["data"]["state"] == "saves/stop-x.ss0"
    assert ev[-1]["segment"] is None and ev[-1]["unknown"] == ["segment"]   # badges unread here (D-133)


def test_recover_explicit_state_and_missing(tmp_path):
    d = run_dir(tmp_path)
    f = d / "saves" / "goal-e000001.ss0"
    with EventLog(d / "events.jsonl") as log:
        log.append("goal_start", {"tool": "walk"}, prepare=lambda eid: S.checkpoint_fields(d, S.SavePolicy(Client(), d).at_goal_start(eid)))
    c = Client()
    S.recover(c, d, "r", state="goal-e000001.ss0")
    assert c.loaded == [str(f)]
    with pytest.raises(FileNotFoundError):
        S.recover(c, d, "r", state="nope.ss0")
    (d / "saves" / "goal-e000001.ss0").unlink()
    with pytest.raises(FileNotFoundError):
        S.recover(c, d, "r")


def test_no_mcp_tool_loads_state():
    src = (Path(__file__).parent.parent / "pipeline" / "mcp_server.py").read_text()
    assert not re.search(r"load_state|saves\.recover|\brecover\b", src)


def test_cli_recover_needs_reason():
    from pipeline.cli import build_parser
    with pytest.raises(SystemExit):
        build_parser().parse_args(["recover", "rom", "run-001"])


def test_cli_recover_refuses_a_run_the_session_is_not_playing(tmp_path, monkeypatch, capsys, real_active_run):
    import pipeline.cli as cli
    import pipeline.emu.client as emu
    import pipeline.run.context as ctx
    from pipeline.launch import launch
    runs = tmp_path / "roms" / "rom" / "runs"
    monkeypatch.setattr(ctx, "run_dir", lambda rom, run: runs / run)
    session = tmp_path / "session.json"
    monkeypatch.setattr(launch, "SESSION", session)
    for run in ("run-A", "run-B"):
        (runs / run / "saves").mkdir(parents=True)
        S.save_stop_checkpoint(Client(), runs / run, name="stop-x.ss0")
    c = Client()
    c.close = lambda: None
    monkeypatch.setattr(emu, "EmuClient", lambda: c)
    argv = ["recover", "rom", "run-A", "--reason", "x"]
    assert cli.main(argv) != 0                       # no session at all
    session.write_text('{"rom_id":"rom","run_id":"run-B"}')
    assert cli.main(argv) != 0                     # the emulator plays run B
    assert "run-B" in capsys.readouterr().err
    assert c.loaded == [] and EventLog(runs / "run-A" / "events.jsonl").tail(1)[0]["type"] == "checkpoint"
    session.write_text('{"rom_id":"rom","run_id":"run-A"}')
    assert cli.main(argv) == 0
    assert len(c.loaded) == 1 and (runs / "run-A" / "events.jsonl").exists()
    marker = json.loads(session.with_name("operator.json").read_text())
    assert marker["paused"] is False and marker["revision"] == 1

    def bridge_timed_out(_path):
        raise emu.BridgeTimeout("bridge timed out after load")

    c.load_state = bridge_timed_out
    assert cli.main(argv) == 2
    assert "bridge timed out after load" in capsys.readouterr().err
    assert json.loads(session.with_name("operator.json").read_text())["revision"] == 2
    assert [e["type"] for e in EventLog(runs / "run-A" / "events.jsonl").since(None)] == [
        "checkpoint", "recovery"]


def _goals(tmp_path):
    return sorted(f.name for f in (tmp_path / "saves").glob("goal-*"))


def test_a_dropped_goal_save_never_evicts_a_kept_one(tmp_path):
    p = S.SavePolicy(Client(), tmp_path)
    for i in range(1, 6):
        p.at_goal_start(f"e{i:06d}")
    assert p.at_goal_start("e000006") == "saves/goal-e000006.ss0"
    assert p.drop_goal("e000006")
    assert _goals(tmp_path) == [f"goal-e{i:06d}.ss0" for i in range(1, 6)]


def test_next_goal_start_prunes_to_five_before_writing(tmp_path):
    c = Client()
    p = S.SavePolicy(c, tmp_path)
    for i in range(1, 7):
        p.at_goal_start(f"e{i:06d}")
    assert len(_goals(tmp_path)) == 6
    seen = []
    c.save_state = lambda path: seen.append(_goals(tmp_path)) or Path(path).write_bytes(b"ss")
    p.at_goal_start("e000007")
    assert seen == [[f"goal-e{i:06d}.ss0" for i in range(2, 7)]]   # five on disk when the new one is written
    assert _goals(tmp_path) == [f"goal-e{i:06d}.ss0" for i in range(2, 8)]


def test_milestone_and_trainer_saves_never_pruned(tmp_path):
    p = S.SavePolicy(Client(), tmp_path)
    keep = [p.milestone("e000001", "gym-1"), p.before_trainer_battle("e000002")]
    for i in range(3, 15):
        p.at_goal_start(f"e{i:06d}")
        p.drop_goal(f"e{i:06d}") if i % 2 else None
    assert all((tmp_path / k).exists() for k in keep)
    assert len(_goals(tmp_path)) <= 6


def _goal_checkpoint(run):
    log = EventLog(run / "events.jsonl")
    eid = log.append("goal_start", {"tool": "walk"}, prepare=lambda eid: S.checkpoint_fields(run, S.SavePolicy(Client(), run).at_goal_start(eid)))
    return log, run / "saves" / f"goal-{eid}.ss0"


def test_recover_refuses_to_rewind_death_and_keeps_log(tmp_path):
    log, path = _goal_checkpoint(tmp_path)
    log.append("decision", {"choice": "walk"})
    death = log.append("death", {"personality": 17})
    before = log.path.read_bytes()
    client = Client()

    with pytest.raises(ValueError, match=f"death.*{death}"):
        S.recover(client, tmp_path, "crash", state=str(path))

    assert client.loaded == []
    assert log.path.read_bytes() == before


def test_unfinished_goal_allows_crash_resume_across_notes(tmp_path):
    log, path = _goal_checkpoint(tmp_path)
    log.append("decision", {"choice": "walk"})
    log.append("narration", {"text": "The path is clear."})
    client = Client()

    S.recover(client, tmp_path, "crash", state=path.name)
    S.recover(client, tmp_path, "connection dropped again", state=path.name)

    assert client.loaded == [str(path), str(path)]
    assert log.tail(1)[0]["data"]["checkpoint_event"] == "e000001"
    assert [e["type"] for e in log.since(None)] == ["goal_start", "decision", "narration", "recovery", "recovery"]


def test_completed_goal_blocks_recovery_even_without_a_death(tmp_path):
    log, path = _goal_checkpoint(tmp_path)
    log.append("goal_end", {"tool": "walk", "status": "done"})
    with pytest.raises(ValueError, match="goal_end"):
        S.recover(Client(), tmp_path, "crash", state=path.name)


def test_recover_refuses_state_that_does_not_match_its_checkpoint(tmp_path):
    log, path = _goal_checkpoint(tmp_path)
    path.write_bytes(b"another save")
    client = Client()
    with pytest.raises(ValueError, match="checksum"):
        S.recover(client, tmp_path, "crash", state=str(path))
    assert client.loaded == []
    assert log.tail(1)[0]["type"] == "goal_start"


def test_legacy_state_is_rejected_even_if_named_after_an_event(tmp_path):
    d = run_dir(tmp_path)
    path = d / "saves" / "goal-e000001.ss0"
    path.write_bytes(b"legacy")
    EventLog(d / "events.jsonl").append("goal_start", {"tool": "walk"}, save="saves/goal-e000001.ss0")
    client = Client()
    with pytest.raises(ValueError, match="legacy|verified"):
        S.recover(client, d, "crash", state=path.name)
    assert client.loaded == []


def test_stop_checkpoint_matches_completed_progress_and_keeps_permadeath(tmp_path):
    log, _ = _goal_checkpoint(tmp_path)
    log.append("death", {"personality": 17})
    log.append("goal_end", {"tool": "walk", "status": "done"})
    path = S.save_stop_checkpoint(Client(), tmp_path, name="stop-test.ss0")
    client = Client()

    S.recover(client, tmp_path, "restart")

    assert client.loaded == [str(path)]
    assert [e["type"] for e in log.since(None)] == ["goal_start", "death", "goal_end", "checkpoint", "recovery"]


def test_stop_checkpoint_does_not_certify_an_open_goal(tmp_path):
    log, _ = _goal_checkpoint(tmp_path)
    with pytest.raises(ValueError, match="unfinished goal"):
        S.save_stop_checkpoint(Client(), tmp_path, name="stop-test.ss0")
    assert log.tail(1)[0]["type"] == "goal_start"



def test_default_recovery_uses_event_order_instead_of_mtime(tmp_path):
    a = S.save_stop_checkpoint(Client(), tmp_path, name="stop-a.ss0")
    b = S.save_stop_checkpoint(Client(), tmp_path, name="stop-b.ss0")
    os.utime(a, (99, 99))
    os.utime(b, (1, 1))
    client = Client()
    assert S.recover(client, tmp_path, "crash") == b
    assert client.loaded == [str(b)]


def test_recovery_does_not_discard_a_torn_event(tmp_path):
    log, path = _goal_checkpoint(tmp_path)
    with log.path.open("a") as stream:
        stream.write('{"id":"e000002","type":"death"')
    before = log.path.read_bytes()
    client = Client()
    with pytest.raises(ValueError, match="incomplete entry"):
        S.recover(client, tmp_path, "crash", state=path.name)
    assert log.path.read_bytes() == before
    assert client.loaded == []



def test_goal_checkpoint_resaves_if_event_id_was_reused(tmp_path):
    client = Client()
    policy = S.SavePolicy(client, tmp_path)
    path = tmp_path / policy.at_goal_start("e000001")
    path.write_bytes(b"earlier device state")

    assert tmp_path / policy.at_goal_start("e000001") == path
    assert path.read_bytes() == b"ss"
    assert len(client.saved) == 2
