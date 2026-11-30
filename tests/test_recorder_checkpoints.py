"""A goal save dropped by the recorder (a refused call, a no-progress failure) never costs a kept checkpoint."""
import json
from pathlib import Path
from types import SimpleNamespace as NS

from pipeline.run.context import RunRef
from pipeline.run.recorder import Recorder
from pipeline.run.saves import SavePolicy


def _st():
    return NS(frame=1, mode="overworld", map_group=0, map_num=9, x=1, y=1,
              party=[NS(personality=1, species=280, nickname="N1", level=5, hp=20, max_hp=20, status=0,
                        moves=[33, 0, 0, 0], pp=[35, 0, 0, 0])],
              enemy_party=None, text="", summary=lambda: {"mode": "overworld"})


def _rec(tmp_path):
    run = tmp_path / "run"
    rec = Recorder(NS(), None, NS(species=lambda i: NS(name=f"S{i}"), move=lambda i: NS(name=f"M{i}")),
                   RunRef("rom", "run-001", run),
                   extracted={"bosses": {"segments": [{"cap": 15}]}, "areas": {"areas": []},
                              "maps": [{"group": 0, "num": 9, "mapsec_name": "Home"}]},
                   reader=lambda c, p: _st())
    rec.saves = SavePolicy(NS(save_state=lambda p: Path(p).write_bytes(b"ss")), run)
    saves = run / "saves"
    saves.mkdir(parents=True)
    kept = [f"goal-a{i}.ss0" for i in range(1, 6)]   # sort before the recorder's e-ids: the oldest, pruned first
    for k in kept:
        (saves / k).write_bytes(b"ss")
    return rec, run, kept


def _goal_end(run):
    return [json.loads(x) for x in (run / "events.jsonl").read_text().splitlines()
            if json.loads(x)["type"] == "goal_end"][-1]["data"]


def _goals(run):
    return sorted(f.name for f in (run / "saves").glob("goal-*"))


def test_a_refused_call_keeps_all_five_goal_saves(tmp_path):
    rec, run, kept = _rec(tmp_path)
    rec.engine = NS(unchecked={}, reload=lambda: None, judge_tail=lambda *a, **k: None,
                    check=lambda tool, args, state, emit: "rule_blocked: not here", _badges=lambda s: 0)
    called = []
    out = rec.around("walk_to", {}, lambda: called.append(1))
    assert out["reason"] == "rule_blocked" and not called
    assert _goal_end(run)["save_dropped"] is True
    assert _goals(run) == kept


def test_a_no_progress_failed_goal_keeps_all_five_goal_saves(tmp_path):
    rec, run, kept = _rec(tmp_path)
    rec.around("walk_to", {}, lambda: {"status": "failed", "reason": "unreachable", "steps": 0})
    assert _goal_end(run)["save_dropped"] is True
    assert _goals(run) == kept
