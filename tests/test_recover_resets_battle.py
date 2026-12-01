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
