from types import SimpleNamespace

import pytest

from pipeline.ui.obs import AutoStop


class FakeClient:
    def __init__(self, **status):
        self.stops = self.asked = 0
        self.status = SimpleNamespace(**(status or {"output_active": True, "output_duration": 45_000}))

    def get_record_status(self):
        self.asked += 1
        return self.status

    def stop_record(self):
        self.stops += 1


def make(client=None, **kw):
    client = client or FakeClient()
    logs = []
    return AutoStop(connect=lambda: client, log=logs.append, **kw), client, logs


def test_stops_once_after_delay():
    a, c, _ = make(delay=45)
    assert a.check(100.0, 144.9) is False
    assert c.stops == 0
    assert a.check(100.0, 145.0) is True
    assert c.stops == 1
    assert a.check(100.0, 160.0) is False
    assert c.stops == 1


def test_new_card_stops_again():
    a, c, _ = make(delay=45)
    a.check(100.0, 150.0)
    a.check(500.0, 560.0)
    assert c.stops == 2


def test_no_card_no_call():
    a, c, _ = make()
    assert a.check(None, 1e9) is False
    assert c.stops == 0


def test_unreachable_obs_logs_and_returns_false(monkeypatch):
    monkeypatch.setenv("OBS_WS_PASSWORD", "s3cret-sentinel")
    logs = []

    def boom():
        raise ConnectionRefusedError("ws://localhost:4455 pw=s3cret-sentinel")

    a = AutoStop(connect=boom, delay=45, log=logs.append)
    assert a.check(100.0, 200.0) is False
    assert len(logs) == 1
    assert "stop the recording by hand" in logs[0]
    assert "s3cret-sentinel" not in logs[0]


def test_failed_stop_not_retried_for_same_card():
    calls = []
    logs = []

    def boom():
        calls.append(1)
        raise OSError("down")

    a = AutoStop(connect=boom, delay=45, log=logs.append)
    assert a.check(100.0, 150.0) is False
    assert a.check(100.0, 151.0) is False
    assert len(calls) == 1
    assert len(logs) == 1


@pytest.mark.parametrize("status, says", [
    ({"output_active": True, "output_duration": 44_999}, "started after the end card"),
    ({"output_active": False, "output_duration": 0}, "no recording is running"),
    ({"output_active": True}, "stop the recording by hand"),
    ({"output_active": True, "output_duration": None}, "stop the recording by hand"),
    ({"output_duration": 90_000}, "stop the recording by hand"),
])
def test_not_stopped_and_the_card_is_handled_once(status, says):
    a, c, logs = make(FakeClient(**status), delay=45)
    assert a.check(100.0, 145.0) is False
    c.status = FakeClient().status  # would be stopped now, but this card is done
    assert a.check(100.0, 200.0) is False
    assert (c.stops, c.asked, len(logs)) == (0, 1, 1) and says in logs[0]
    assert a.check(500.0, 545.0) is True and c.stops == 1  # the next card is not


def test_status_error_never_stops():
    a, c, logs = make(delay=45)
    c.get_record_status = lambda: 1 / 0
    assert a.check(100.0, 145.0) is False
    assert c.stops == 0 and "stop the recording by hand" in logs[0]


def test_paused_recording_is_stopped():
    a, c, _ = make(FakeClient(output_active=True, output_paused=True, output_duration=60_000), delay=45)
    assert a.check(100.0, 145.0) is True and c.stops == 1
