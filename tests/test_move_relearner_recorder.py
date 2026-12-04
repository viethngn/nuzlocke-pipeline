"""D-343 check: a relearner learn answered by learn_move logs move_learned once and no moves_read follows it."""
import json
from types import SimpleNamespace as NS

from tests.test_run_recorder import events, make, mon, st


def test_a_field_learn_logs_move_learned_and_no_moves_read(tmp_path):
    gift = mon(7)
    learned = NS(**{**vars(mon(7)), "moves": [44, 0, 0, 0]})
    rec, d = make(tmp_path, [st(party=[gift])] * 1 + [st(party=[learned])] * 8)
    rec._open()
    rec._emit("gift", {"personality": 7, "species": 280, "nickname": "N7", "level": 5, "moves": ["M33"]}, st())
    rec.around("learn_move", {"forget": 0}, lambda: {"status": "done", "reason": "replaced", "new_events": [
        {"type": "move_learned", "move": 44, "slot": 1, "personality": 7, "move_slot": 0, "forgot": 33}]})
    rec.around("interact", {}, lambda: {"status": "done", "reason": "closed"})
    assert [e for e in events(d) if e["type"] == "moves_read"] == []
    assert len([e for e in events(d) if e["type"] == "move_learned"]) == 1
    cast = json.loads((d / "cast.json").read_text())["members"]
    assert cast[f"{7:08x}"]["moves"] == ["M44"]


def test_a_hand_finished_learn_is_caught_by_moves_read_once(tmp_path):
    """The old route (e023426): no learn_move call, press_buttons finished it: moves_read, once."""
    gift = mon(7)
    learned = NS(**{**vars(mon(7)), "moves": [44, 0, 0, 0]})
    rec, d = make(tmp_path, [st(party=[gift])] * 3 + [st(party=[learned])] * 8)
    rec._open()
    rec._emit("gift", {"personality": 7, "species": 280, "nickname": "N7", "level": 5, "moves": ["M33"]}, st())
    rec.around("interact", {}, lambda: {"status": "done", "reason": "closed"})
    rec.around("interact", {}, lambda: {"status": "done", "reason": "closed"})
    assert len([e for e in events(d) if e["type"] == "moves_read"]) == 1
