"""on_wild="run" through the real recorder part() (PART) and RulesEngine: the verdict reaches _run_wild (D-284)."""
from types import SimpleNamespace as NS

from pipeline.exec.grind import GrindMixin
from tests.test_rules_wiring import _drive, _enter_battle, _finish
from tests.test_run_recorder import events, st
from tests.test_travel import wild_sim

FOE = NS(species=261, level=4, personality=88, shiny=False)


def recorded_trip(tmp_path, area_used):
    rec, d, eng, cur = _drive(tmp_path)
    if area_used:                       # an earlier counted battle in Route 101 used its one chance
        _enter_battle(rec, cur)
        _finish(rec, cur)
    rec._screen = lambda c, p: NS(is_trainer=False, text="Got away safely!")   # a wild battle; the run's last text
    sim = wild_sim(verdict=None)
    sim._part = GrindMixin._part        # the real one: hands each inner call to the recorder through PART
    maps = {"0.0": (0, 16), "0.1": (0, 9)}     # the sim's maps as the recorder reads them: start is Route 101
    rec._reader = lambda c, p: st(sim.s.mode, map_=maps[f"{sim.s.map_group}.{sim.s.map_num}"], xy=(sim.s.x, sim.s.y),
                                  enemy=[FOE] if sim.s.mode == "battle" else None)
    n0 = len(events(d)) if area_used else 0
    r = rec.around("travel_to", {"target": [0, 1], "on_wild": "run", "confirm": True},
                   lambda: sim.travel_to([0, 1], on_wild="run", confirm=True))
    return r, sim, events(d)[n0:]


def test_on_wild_run_through_the_real_recorder_runs_from_a_used_area_and_logs_it_once(tmp_path):
    r, sim, ev = recorded_trip(tmp_path, area_used=True)
    assert (r["status"], r["reason"]) == ("done", "reached"), r
    assert sim.turns == [{"run": True}]
    assert r["wild_runs"] == [{"species": "Poochyena", "level": 4, "area": "Oldale Town", "verdict": "area_used"}]
    t = [e["type"] for e in ev]
    assert t.count("battle_start") == 1 and t.count("encounter") == 1 and t.count("battle_end") == 1, t
    assert next(e for e in ev if e["type"] == "encounter")["data"]["verdict"] == "area_used"
    runs = [e for e in ev if e["type"] == "turn" and e["data"].get("tool") == "battle_turn"]
    assert len(runs) == 1 and runs[0]["data"]["action"] == {"run": True}
    assert t.index("battle_start") < t.index("encounter") < t.index("battle_end") < ev.index(runs[0])   # as a lone run
    assert next(e for e in ev if e["type"] == "battle_end")["data"]["outcome"] == "ran"
    assert t[-1] == "goal_end" and [e["id"] for e in ev] == sorted(e["id"] for e in ev)


def test_on_wild_run_through_the_real_recorder_stops_on_a_counted_encounter(tmp_path):
    r, sim, ev = recorded_trip(tmp_path, area_used=False)
    assert (r["status"], r["reason"]) == ("interrupted", "battle")
    assert "judged this battle counts" in r["wild_not_run"] and "wild_runs" not in r
    assert sim.turns == [] and sim.s.mode == "battle"
    t = [e["type"] for e in ev]
    assert t.count("battle_start") == 1 and t.count("encounter") == 1 and "battle_end" not in t, t
    assert next(e for e in ev if e["type"] == "encounter")["data"]["verdict"] == "counts"
