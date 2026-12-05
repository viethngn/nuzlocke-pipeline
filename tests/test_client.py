import json
import socketserver
import threading
import time

import pytest

from pipeline.emu.client import BridgeError, BridgeTimeout, EmuClient, KeyPress, PressRefused


class FakeBridge:
    """In-process line-JSON server. `handler(req) -> resp dict | None` (None = never reply)."""

    def __init__(self, handler):
        self.requests = []
        outer = self

        class H(socketserver.StreamRequestHandler):
            def handle(self):
                for line in self.rfile:
                    req = json.loads(line)
                    outer.requests.append(req)
                    resp = handler(req)
                    if resp is None:
                        continue
                    self.wfile.write((json.dumps(resp) + "\n").encode())
                    self.wfile.flush()

        class S(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True

        self.server = S(("127.0.0.1", 0), H)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def make():
    made = []

    def _make(handler, timeout=2.0):
        fb = FakeBridge(handler)
        c = EmuClient(port=fb.port, timeout=timeout)
        made.append((fb, c))
        return fb, c

    yield _make
    for fb, c in made:
        c.close()
        fb.close()


def ok(req, result):
    return {"id": req["id"], "ok": True, "result": result}


def test_read_decodes_hex(make):
    fb, c = make(lambda r: ok(r, ["deadbeef"]))
    assert c.read(0x02000000, 4) == b"\xde\xad\xbe\xef"
    assert fb.requests[0]["cmd"] == "read_ranges"
    assert fb.requests[0]["args"] == {"ranges": [[0x02000000, 4]]}


def test_read_many_single_roundtrip(make):
    fb, c = make(lambda r: ok(r, ["00", "0102"]))
    assert c.read_many([(1, 1), (2, 2)]) == [b"\x00", b"\x01\x02"]
    assert len(fb.requests) == 1


def test_bridge_error_raises(make):
    fb, c = make(lambda r: {"id": r["id"], "ok": False, "error": "unknown command: x"})
    with pytest.raises(BridgeError) as e:
        c.ping()
    assert str(e.value) == "unknown command: x"


def test_batch_error_includes_index(make):
    fb, c = make(lambda r: {"id": r["id"], "ok": False, "error": "boom", "index": 1})
    with pytest.raises(BridgeError) as e:
        c.batch([("ping", {}), ("nope", {})])
    assert "boom" in str(e.value) and "1" in str(e.value)
    assert fb.requests[0]["batch"] == [
        {"cmd": "ping", "args": {}},
        {"cmd": "nope", "args": {}},
    ]


def test_batch_returns_results(make):
    fb, c = make(lambda r: ok(r, [{"frame": 1}, True]))
    assert c.batch([("ping", {}), ("save_state", {"path": "x"})]) == [{"frame": 1}, True]


def test_timeout_message(make):
    fb, c = make(lambda r: None, timeout=0.2)
    with pytest.raises(BridgeTimeout) as e:
        c.ping()
    assert str(e.value) == (
        "bridge did not answer within 0.2s (is mGBA paused or the bridge not loaded?)"
    )


def test_batch_deferred_timeout_extended(make):
    def h(r):
        time.sleep(0.5)
        return ok(r, [{"frame": 600}])

    fb, c = make(h, timeout=0.2)
    assert c.batch([("advance", {"frames": 600})]) == [{"frame": 600}]


def test_ids_match_responses(make):
    fb, c = make(lambda r: ok(r, {"frame": r["id"]}))
    assert [c.ping()["frame"] for _ in range(3)] == [1, 2, 3]
    assert [r["id"] for r in fb.requests] == [1, 2, 3]


def test_press_advance(make):
    def h(r):
        return ok(r, {"frame": 10 if r["cmd"] == "press" else 20})

    fb, c = make(h)
    assert c.press([KeyPress(("A", "B"), hold=2, release=3)]) == 10
    assert fb.requests[0]["args"] == {"seq": [{"keys": ["A", "B"], "hold": 2, "release": 3}]}
    assert c.advance(5) == 20


def test_press_refuses_soft_reset_long_holds_and_long_sequences(make):
    """A+B+Start+Select soft-resets the game; a huge hold wedges the bridge's queue: refused before anything is sent."""
    fb, c = make(lambda r: ok(r, {"frame": 1}))
    for seq in ([KeyPress(("A", "B", "Start", "Select"))], [KeyPress(("A",), hold=100000)],
                [KeyPress(("A",), release=-1)], [KeyPress(("A",))] * 51):
        with pytest.raises(PressRefused):
            c.press(seq)
    assert fb.requests == []
    assert c.press([KeyPress(("A", "B", "Start"), hold=120, release=120)] * 50) == 1


def test_press_refuses_unknown_keys_and_normalises_case(make):
    """START reaches the bridge as Start; a bad key anywhere refuses the whole sequence before anything is sent."""
    fb, c = make(lambda r: ok(r, {"frame": 1}))
    with pytest.raises(PressRefused, match="unknown key 'Jump'.*A, B, Select, Start, Right, Left, Up, Down, R, L"):
        c.press([KeyPress(("A",)), KeyPress(("Jump",))])
    with pytest.raises(PressRefused, match="soft-resets"):
        c.press([KeyPress(("a", "b", "START", "select"))])
    assert fb.requests == []
    c.press([KeyPress(("START",)), KeyPress(("select", "up"))])
    assert [s["keys"] for s in fb.requests[0]["args"]["seq"]] == [["Start"], ["Select", "Up"]]


def test_deferred_timeout_extended(make):
    def h(r):
        time.sleep(0.5)
        return ok(r, {"frame": 1})

    fb, c = make(h, timeout=0.2)
    # 60 frames -> +2s allowance, so a 0.5s reply is fine
    assert c.advance(60) == 1
    with pytest.raises(BridgeTimeout):
        c.ping()


def test_paths_screenshot_state(make):
    fb, c = make(lambda r: ok(r, r["args"].get("path", True)))
    from pathlib import Path

    assert c.screenshot(Path("/tmp/a.png")) == Path("/tmp/a.png")
    c.save_state(Path("/tmp/s.ss0"))
    c.load_state(Path("/tmp/s.ss0"))
    assert [r["cmd"] for r in fb.requests] == ["screenshot", "save_state", "load_state"]


def _resetting(make, reset_cmd=None, always=False):
    state = {"reset": 0}

    def h(r):
        cmds = [r["cmd"]] if "cmd" in r else [b["cmd"] for b in r["batch"]]
        hit = reset_cmd is None or reset_cmd in cmds
        if hit and (always or state["reset"] == 0):
            state["reset"] += 1
            raise ConnectionResetError  # kills this handler thread -> socket closes, no reply
        return ok(r, ["00"] if "cmd" in r else [{"frame": 1}])

    return make(h)


def test_read_retries_once_after_reset(make):
    fb, c = _resetting(make)
    assert c.read(0x100, 1) == b"\x00"
    assert len(fb.requests) == 2


def test_sync_batch_retries_once(make):
    fb, c = _resetting(make)
    assert c.batch([("ping", {})]) == [{"frame": 1}]
    assert len(fb.requests) == 2


def test_read_gives_up_after_second_failure(make):
    fb, c = _resetting(make, always=True)
    with pytest.raises((BridgeError, ConnectionError)):
        c.read(0x100, 1)
    assert len(fb.requests) == 2


def test_press_never_retries(make):
    fb, c = _resetting(make, reset_cmd="press", always=True)
    with pytest.raises((ConnectionResetError, BridgeError)):
        c.press([KeyPress(("A",))])
    assert len([r for r in fb.requests if r["cmd"] == "press"]) == 1


def test_deferred_batch_never_retries(make):
    fb, c = _resetting(make, reset_cmd="advance", always=True)
    with pytest.raises((ConnectionResetError, BridgeError)):
        c.batch([("ping", {}), ("advance", {"frames": 1})])
    assert len(fb.requests) == 1


def test_two_threads_on_one_client_each_get_their_own_reply(make):
    def echo(r):
        time.sleep(0.001)
        return ok(r, [r["args"]["ranges"][0][0].to_bytes(4, "big").hex()])

    fb, c = make(echo, timeout=1.0)

    def worker(addr):
        return [c.read(addr, 4) for _ in range(100)]

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(2) as pool:
        a, b = pool.submit(worker, 1), pool.submit(worker, 2)
        assert a.result(timeout=30) == [(1).to_bytes(4, "big")] * 100
        assert b.result(timeout=30) == [(2).to_bytes(4, "big")] * 100
