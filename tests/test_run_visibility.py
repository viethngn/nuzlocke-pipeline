import json

from pipeline import paths
from pipeline.cli import main
from pipeline.run.events import EventLog
from pipeline.run.route import route_view

from test_executor import Sim, make, make_world
from test_run_recorder import make as make_recorder
from test_travel import Sim as TravelSim, warp_to


def test_run_report_groups_failures_and_survives_an_unfinished_call(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(paths, "ROMS", tmp_path)
    log = EventLog(tmp_path / "test-rom/runs/first/events.jsonl")
    for xy in ([2, 3], [2, 3], [3, 3]):
        log.append("goal_start", {"tool": "walk_to", "args": {"x": 4, "y": 3, "reason": str(log.last_id())}},
                   map=[0, 1], xy=xy)
        log.append("goal_end", {"tool": "walk_to", "status": "failed", "reason": "blocked"},
                   map=[0, 1], xy=xy)
    log.append("goal_start", {"tool": "interact"})
    badge = log.append("badge", {"badge": 1})
    log.append("goal_end", {"tool": "interact", "status": "done"})
    orphan = log.append("goal_end", {"tool": "save_game", "status": "done"})
    pending = log.append("goal_start", {"tool": "travel_to", "args": {"target": "Pallet Town"}})
    with log.path.open("ab") as handle:
        handle.write(b'{"id": "e000012", "type": "goal_end", "data": "\xc3')
    log_bytes = log.path.read_bytes()
    lock = log.path.with_suffix(".jsonl.lock")
    lock.unlink()

    assert main(["run-report", "test-rom", "first", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["as_of_event"] == pending
    assert report["calls"]["by_status"] == {"failed": 3, "done": 2, "incomplete": 1}
    assert report["calls"]["incomplete_event_ids"] == [pending]
    assert report["calls"]["unmatched_end_event_ids"] == [orphan]
    failures = report["failure_groups"]
    assert [row["count"] for row in failures] == [2, 1]
    assert failures[0]["location"]["xy"] == [2, 3]
    assert failures[0]["target"] == {"x": 4, "y": 3}
    assert failures[0]["event_ids"] == ["e000002", "e000004"]
    assert report["milestones"][-1]["event_id"] == badge
    assert report["calls_since_last_milestone"] == 1
    assert main(["run-report", "first"]) == 0
    assert "walk_to" in capsys.readouterr().out
    assert log.path.read_bytes() == log_bytes
    assert not lock.exists()


def test_report_keeps_an_unmatched_end_apart_from_an_older_start_of_the_same_tool(tmp_path):
    from pipeline.run.report import run_report

    log = EventLog(tmp_path / "events.jsonl")
    old = log.append("goal_start", {"tool": "travel_to", "args": {"target": "Pallet Town"}})
    end = log.append("goal_end", {"tool": "travel_to", "goal_start": None, "status": "error"})

    report = run_report(tmp_path)
    assert report["calls"]["incomplete_event_ids"] == [old]
    assert report["calls"]["unmatched_end_event_ids"] == [end]
    assert not report["failure_groups"][0]["target"]


def test_route_distinguishes_intended_step_observed_jump_and_stop(tmp_path):
    sim = Sim(make_world())
    ex = make(sim)
    rec, run = make_recorder(tmp_path, [sim.s])
    rec._reader = sim.read
    in_progress = []

    def hook(sim, key):
        in_progress.append(route_view(rec.log)["latest_goal"])
        sim.step(key, tiles=3)
        return True

    sim.hook = hook
    out = rec.around("walk_to", {"x": 5, "y": 0}, lambda: ex.walk_to(5, 0))
    assert out["reason"] == "overshot"
    assert "route" not in out
    assert in_progress[0]["status"] == "in_progress"
    assert in_progress[0]["first_step"]["to"] == [1, 0]
    current = sim.s.summary()
    grid = ex.room_grid(sim.s)
    route = route_view(EventLog(run / "events.jsonl"), current=current, grid=grid)
    assert route["current"]["pos"] == [3, 0]
    assert route["grid"] == grid
    assert [point["xy"] for point in route["breadcrumbs"]] == [[0, 0], [3, 0]]
    assert route["latest_goal"]["target"] == {"x": 5, "y": 0}
    assert route["latest_goal"]["reason"] == "overshot"
    assert route["latest_goal"]["event_id"] == out["event_ids"][-1]


def test_route_keeps_each_observed_map_change_inside_one_travel_call(tmp_path):
    sim = TravelSim()
    sim.on_walk = lambda sim, x, y: warp_to(sim, "0.3", (0, 0)) if x > 7 else (
        warp_to(sim, "0.4", (1, 1)) if sim.s.map_num == 3 else None)
    rec, run = make_recorder(tmp_path, [sim.s])
    rec._reader = lambda *_: sim._state()
    out = rec.around("travel_to", {"target": [0, 4]}, lambda: sim.travel_to([0, 4]))
    assert out["status"] == "done"
    route = route_view(EventLog(run / "events.jsonl"))
    assert [row["to"]["map"] for row in route["transitions"]] == [[0, 3], [0, 4]]
    assert [row["from"]["map"] for row in route["transitions"]] == [[0, 0], [0, 3]]


def test_route_uses_labeled_endpoints_for_older_runs(tmp_path):
    log = EventLog(tmp_path / "events.jsonl")
    log.append("goal_start", {"tool": "walk_to", "args": {"x": 4, "y": 0}}, map=[0, 1], xy=[0, 0])
    enter = log.append("map_enter", {"from": [0, 1], "to": [0, 2]}, map=[0, 2], xy=[9, 9])
    end = log.append("goal_end", {"tool": "walk_to", "status": "done", "reason": "reached"},
                     map=[0, 2], xy=[9, 9])
    route = route_view(log)
    assert [point["xy"] for point in route["breadcrumbs"]] == [[0, 0], [9, 9]]
    assert {point["source"] for point in route["breadcrumbs"]} == {"goal_endpoint"}
    assert route["latest_goal"]["target"] == {"x": 4, "y": 0}
    assert route["latest_goal"]["event_id"] == end
    assert route["latest_goal"]["first_step"] is None
    assert route["transitions"] == [
        {"from": {"map": [0, 1]}, "to": {"map": [0, 2], "xy": [9, 9]},
         "event_id": enter, "source": "map_enter"},
    ]


def test_route_preserves_last_observed_blocker_after_replanning(tmp_path):
    sim = Sim(make_world(), walls={(1, 0)})
    rec, run = make_recorder(tmp_path, [sim.s])
    rec._reader = sim.read
    ex = make(sim)
    out = rec.around("walk_to", {"x": 3, "y": 0}, lambda: ex.walk_to(3, 0))

    assert out["status"] == "done"
    latest = route_view(EventLog(run / "events.jsonl"))["latest_goal"]
    assert latest["last_blocker"] == {
        "map": [0, 0], "from": [0, 0], "at": [1, 0], "direction": "right", "local_id": None,
    }


def test_route_preserves_retained_map_transitions_when_breadcrumbs_roll_off(tmp_path):
    sim = Sim(make_world(), pos=(0, 0))
    rec, run = make_recorder(tmp_path, [sim.s])
    rec._reader = sim.read
    ex = make(sim)

    def walk_squares():
        for _ in range(3):
            for x, y in ((7, 0), (7, 5), (0, 5), (0, 0)):
                out = ex.walk_to(x, y)
        return out

    def change_map_on_first_press(sim, key):
        sim.s.map_num = 1
        sim.hook = None

    sim.hook = change_map_on_first_press
    out = rec.around("travel_to", {"target": [0, 1]}, walk_squares)
    assert out["status"] == "done"

    log = EventLog(run / "events.jsonl")
    end = log.tail(1)[0]
    assert len(end["data"]["route"]["breadcrumbs"]) == 32
    route = route_view(log)
    assert len(route["breadcrumbs"]) == 32
    assert route["transitions"][0]["from"]["map"] == [0, 0]
    assert route["transitions"][0]["to"]["map"] == [0, 1]


def test_route_describes_endpoint_map_change_when_enter_event_is_missing(tmp_path):
    log = EventLog(tmp_path / "events.jsonl")
    log.append("goal_start", {"tool": "travel_to"}, map=[0, 1], xy=[3, 2])
    end = log.append("goal_end", {"tool": "travel_to", "status": "done"}, map=[0, 9], xy=[6, 5])

    route = route_view(log)
    assert route["transitions"] == [
        {"from": {"map": [0, 1], "xy": [3, 2]}, "to": {"map": [0, 9], "xy": [6, 5]},
         "event_id": end, "source": "goal_endpoints"},
    ]
