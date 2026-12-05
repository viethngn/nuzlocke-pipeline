"""Issue 405: a `nuz recover` load of the same battle's start state starts a fresh battle in the actor."""
from pipeline.nuzlocke.ledger import RunLedger
from tests.test_actor import _items_actor

TRAINER = {"type": "battle_start", "data": {"kind": "trainer"}}
RECOVERY = {"type": "recovery", "data": {}}


def _open(monkeypatch, *events):
    """An actor mid-battle (turn 5, one foe Hyper Potion used, earlier lines unread) on a ledger of `events`."""
    led = RunLedger()
    for ev in events:
        led.apply(ev)
    a = _items_actor(monkeypatch, "LEADER NORMAN used Hyper Potion!")
    a.run_ledger = lambda: led
    a.preview()
    a.conditions.turn = 5
    a._items_unread = True
    return a, led


def test_a_recovery_event_is_counted():
    led = RunLedger()
    led.apply(TRAINER)
    led.apply(RECOVERY)
    led.apply(RECOVERY)
    assert led.recoveries == 2 and led.battle_starts == 1


def test_a_recovery_resets_the_open_battle_with_the_same_foe(monkeypatch):
    a, led = _open(monkeypatch, TRAINER)
    led.apply(RECOVERY)                                   # same battle_starts, same foe personality
    assert a.preview()["trainer_items"] == {"trainer": "Leader Norman", "items": ["Hyper Potion", "Hyper Potion"]}
    assert a.conditions.turn == 1 and a._items_used == []


def test_a_recovery_resets_even_when_the_last_start_was_late(monkeypatch):
    a, led = _open(monkeypatch, {"type": "battle_start", "data": {"kind": "trainer", "late": True}})
    led.apply(RECOVERY)
    a.preview()
    assert a.conditions.turn == 1 and a._items_used == [] and not a._items_unread


def test_a_reloaded_ledger_without_a_new_recovery_keeps_the_open_battle(monkeypatch):
    a, _ = _open(monkeypatch, TRAINER, RECOVERY)
    led2 = RunLedger()                                    # engine.reload(): the same log, a new object
    for ev in (TRAINER, RECOVERY):
        led2.apply(ev)
    a.run_ledger = lambda: led2
    assert a.preview()["trainer_items"]["used_unknown"] is True
    assert a.conditions.turn == 5 and a._items_used


def test_a_late_start_without_a_recovery_keeps_the_open_battle(monkeypatch):
    a, led = _open(monkeypatch, TRAINER)
    led.apply({"type": "battle_start", "data": {"kind": "trainer", "late": True}})
    a.preview()
    assert a.conditions.turn == 5 and a._items_used and a._items_unread


def _turn(text, hit):
    return {"type": "turn", "data": {"tool": "battle_turn", "action": {"move": 0}, "reason": "turn",
                                     "lines": [text], "hits": [{"turn": hit}]}}


def test_open_battle_log_restarts_the_open_battle_on_a_recovery():
    """D-258: after `nuz recover` and a server restart, _restore_turn must not replay the steps before the recovery."""
    from pipeline.run.recorder import open_battle_log
    assert open_battle_log([TRAINER, _turn("Foe used Tackle!", 1), RECOVERY]) == {
        "turn": 1, "steps": [], "complete": True}


def test_open_battle_log_ignores_a_recovery_outside_a_battle():
    from pipeline.run.recorder import open_battle_log
    assert open_battle_log([RECOVERY]) is None
    closed = [TRAINER, _turn("Foe used Tackle!", 1), {"type": "battle_end", "data": {}}]
    assert open_battle_log(closed + [RECOVERY]) is None


def test_open_battle_log_keeps_only_the_turns_after_a_recovery():
    from pipeline.run.recorder import open_battle_log
    ob = open_battle_log([TRAINER, RECOVERY, _turn("Foe used Growl!", 1)])
    assert ob == {"turn": 2, "steps": [{"lines": ["Foe used Growl!"], "ended": True}], "complete": True}


def test_verified_recovery_preserves_logged_turns_and_clears_the_unfinished_call():
    from pipeline.run.recorder import open_battle_log

    start = {"type": "goal_start", "data": {"tool": "battle_turn"}}
    recover = {"type": "recovery", "data": {"checkpoint_event": "e000005"}}
    played = [TRAINER, _turn("Foe used Tackle!", 1), start, recover, start, _turn("Foe used Growl!", 2),
              {"type": "goal_end", "data": {"tool": "battle_turn", "status": "done"}}]
    restored = open_battle_log(played)
    assert restored["turn"] == 3
    assert restored["complete"] is True
