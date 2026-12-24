from pipeline.ui.obs import AutoStop


class FakeClient:
    def __init__(self):
        self.stops = 0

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
