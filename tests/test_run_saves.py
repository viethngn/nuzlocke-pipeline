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
    old.write_bytes(b"1"); new.write_bytes(b"2")
    os.utime(old, (1, 1)); os.utime(new, (2, 2))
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
    f.write_bytes(b"1")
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
    import json

    import pipeline.cli as cli
    import pipeline.emu.client as emu
    import pipeline.run.context as ctx
    from pipeline.launch import launch
    runs = tmp_path / "roms" / "rom" / "runs"
    monkeypatch.setattr(ctx, "run_dir", lambda rom, run: runs / run)
    session = tmp_path / "session.json"               # stands in for .nuz/session.json
    monkeypatch.setattr(launch, "SESSION", session)
    for run in ("run-A", "run-B"):
        (runs / run / "saves").mkdir(parents=True)
        (runs / run / "saves" / "stop-x.ss0").write_bytes(b"1")
    c = Client()
    c.close = lambda: None
    monkeypatch.setattr(emu, "EmuClient", lambda: c)
    argv = ["recover", "rom", "run-A", "--reason", "x"]
    assert cli.main(argv) != 0                       # no session at all
    session.write_text('{"rom_id":"rom","run_id":"run-B"}')
    assert cli.main(argv) != 0                     # the emulator plays run B
    assert "run-B" in capsys.readouterr().err
    assert c.loaded == [] and not (runs / "run-A" / "events.jsonl").exists()
    session.write_text('{"rom_id":"rom","run_id":"run-A"}')
    assert cli.main(argv) == 0
    assert len(c.loaded) == 1 and (runs / "run-A" / "events.jsonl").exists()
    assert json.loads(session.with_name("operator.json").read_text())["revision"] == 1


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


def test_recover_loads_a_legacy_save_after_an_unfinished_goal(tmp_path):
    d = run_dir(tmp_path)
    with EventLog(d / "events.jsonl") as log:     # no checkpoint/save_sha256 fields, goal never ended
        log.append("goal_start", {"tool": "walk_to"})
    old, new = d / "saves" / "goal-e000001.ss0", d / "saves" / "battle-e000002.ss0"
    old.write_bytes(b"1"); new.write_bytes(b"2")
    os.utime(old, (1, 1)); os.utime(new, (2, 2))
    c = Client()
    assert S.recover(c, d, "crash") == new and c.loaded == [str(new)]
    assert EventLog(d / "events.jsonl").since(None)[-1]["data"] == {"reason": "crash", "state": "saves/battle-e000002.ss0"}
