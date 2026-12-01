"""D-259 in doubles: a seat locked into a move (Rollout, Thrash...) gets no action menu, so it is never ordered.

Unlike singles there is no forced-slot order to accept: any order for the locked seat, the forced slot included, is
refused (`illegal_action`, the seat's own reason `bad_action`) with nothing pressed; the other seat is ordered alone.
"""
import struct

import pytest

from tests.helpers.fake_battle import LAY
from tests.test_doubles_entry import mon
from tests.test_doubles_turn import TACKLE_L, TACKLE_R, mk, nodes

ROLLOUT = 1 << 12     # status2 multiple_turns
THRASH = 2 << 10      # status2 lock_confuse_turns = 2


def locked_right(status2):
    b = bytearray(mon("Knot", 0xA2))
    struct.pack_into("<I", b, LAY["status2"], status2)
    return bytes(b)


def left_only_nodes():
    n = nodes()
    n["tgt"]["on"]["A"] = "t1"          # no menu comes for the locked right: the turn text follows the left's order
    return n


@pytest.mark.parametrize("status2", [ROLLOUT, THRASH])
@pytest.mark.parametrize("slot", [0, 1])      # the forced slot (0) and another one: both refused
def test_order_for_the_locked_seat_is_refused_and_presses_nothing(status2, slot):
    f, a = mk(left_only_nodes(), ally=locked_right(status2))
    r = a.battle_turn({"orders": [TACKLE_L, {**TACKLE_R, "move": slot}]})
    assert (r["status"], r["reason"]) == ("failed", "illegal_action"), r
    assert [(x["pos"], x["reason"]) for x in r["refused"]] == [("right", "bad_action")], r
    assert "no action menu" in r["hint"] and "nothing was pressed" in r["hint"], r
    assert f.presses == [] and f.cur == "act"


@pytest.mark.parametrize("status2", [ROLLOUT, THRASH])
def test_only_the_free_seat_is_ordered(status2):
    f, a = mk(left_only_nodes(), ally=locked_right(status2))
    r = a.battle_turn({"orders": [TACKLE_L]})
    assert (r["status"], r["reason"]) == ("done", "turn") and r["entered"] == ["left"], r
    assert f.keys()[:3] == ["A", "A", "Right"] and not f.unexpected and f.cur == "nxt"   # FIGHT, Tackle, picker; the right is never opened
    assert not any(c == "act2" for c, _ in f.presses)


def test_orders_mid_span_on_the_busy_screen_press_nothing():
    f, a = mk(left_only_nodes(), start="t1", ally=locked_right(ROLLOUT))
    r = a.battle_turn({"orders": [TACKLE_L]})
    assert (r["status"], r["reason"]) == ("failed", "not_my_turn"), r
    assert f.presses == []
