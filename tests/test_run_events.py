import json
import multiprocessing
from types import SimpleNamespace

import pytest

from pipeline.run.events import EventLog, RunLocked
from pipeline.run.state import snapshot_from, write_state


def test_ids_monotonic_across_reopen(tmp_path):
    p = tmp_path / "events.jsonl"
    with EventLog(p).open() as log:
        assert log.append("goal_start", {"a": 1}) == "e000001"
        assert log.append("goal_end", {}) == "e000002"
        assert log.last_id() == "e000002"
    with EventLog(p).open() as log:
        assert log.append("narration", {"text": "x"}, source="claude") == "e000003"
        ev = log.tail(1)[0]
        assert len(log.tail(10)) == 3
    assert ev["id"] == "e000003" and ev["source"] == "claude" and ev["t"].endswith("Z")
    assert ev["segment"] == 0 and ev["chapter"] is None and ev["stream_safe"] is True


def _hold(path, ready, release):
    with EventLog(path).open():
        ready.set()
        release.wait(10)


def test_lock_prevents_concurrent_writers(tmp_path):
    p = tmp_path / "events.jsonl"
    ready, release = multiprocessing.Event(), multiprocessing.Event()
    proc = multiprocessing.Process(target=_hold, args=(p, ready, release))
    proc.start()
    try:
        assert ready.wait(10)
        with pytest.raises(RunLocked):
            EventLog(p).open()
    finally:
        release.set()
        proc.join()
    EventLog(p).open().close()


def test_torn_last_line(tmp_path):
    p = tmp_path / "events.jsonl"
    with EventLog(p).open() as log:
        log.append("a", {})
    with open(p, "a") as f:
        f.write('{"id": "e000002", "ty')
    with EventLog(p).open() as log:
        assert log.last_id() == "e000001"
        assert log.append("b", {}) == "e000002"
    lines = p.read_text().splitlines()
    assert [json.loads(x)["id"] for x in lines] == ["e000001", "e000002"]


class _Named:
    def __init__(self, name):
        self.name = name


class _Tables:
    def species(self, i):
        return _Named(f"S{i}")

    def move(self, i):
        return _Named(f"M{i}")


def _gs(**kw):
    mon = SimpleNamespace(nickname="Bob", species=261, level=7, hp=10, max_hp=20,
                          status=0, moves=[33, 0, 0, 0], pp=[35, 0, 0, 0])
    base = dict(frame=5, mode="overworld", map_group=0, map_num=16, x=3, y=4,
                party=[mon, {"bad_checksum": True}])
    base.update(kw)
    return SimpleNamespace(**base)


EXTRACTED = {
    "bosses": {"segments": [{"index": 0, "cap": 15}, {"index": 1, "cap": 19}]},
    "areas": {"areas": [{"id": "route-101", "name": "Route 101", "maps": ["0.16"]}]},
}


def test_snapshot_shape_and_nulls():
    s = snapshot_from(_gs(), SimpleNamespace(rom_id="r"), _Tables(), EXTRACTED,
                      {"tool": "walk_to"}, "e000009")
    assert s["last_event_id"] == "e000009" and s["goal"] == {"tool": "walk_to"}
    assert s["map"] == [0, 16] and s["area"] == "route-101" and s["area_name"] == "Route 101"
    assert s["mode"] == "overworld" and s["pos"] == [3, 4] and s["frame"] == 5
    assert s["badges"] is None and s["money"] is None and s["level_cap"] is None
    assert s["party"][0] == {"species": 261, "species_name": "S261", "nickname": "Bob",
                             "level": 7, "hp": 10, "max_hp": 20, "status": 0,
                             "moves": [{"id": 33, "name": "M33", "pp": 35}]}
    assert s["party"][1] == {"bad_checksum": True}


def test_cap_by_badges():
    s = snapshot_from(_gs(badges=1, money=300), SimpleNamespace(), _Tables(), EXTRACTED, None, None)
    assert s["badges"] == 1 and s["money"] == 300 and s["level_cap"] == 19 and s["goal"] is None
    s = snapshot_from(_gs(badges=9), SimpleNamespace(), _Tables(), EXTRACTED, None, None)
    assert s["level_cap"] == 19  # clamps to last segment
    s = snapshot_from(_gs(map_group=9), SimpleNamespace(), _Tables(), EXTRACTED, None, None)
    assert s["area"] is None


def test_write_state_atomic(tmp_path):
    write_state(tmp_path, {"a": 1})
    write_state(tmp_path, {"a": 2})
    assert json.loads((tmp_path / "state.json").read_text()) == {"a": 2}
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"]
