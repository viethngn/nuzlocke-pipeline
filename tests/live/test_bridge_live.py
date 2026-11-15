"""Live bridge tests. Need mGBA running Pokemon Emerald (BPEE) with bridge.lua loaded.

Run: uv run pytest -m live tests/live/test_bridge_live.py -v
"""

import json
import os
import socket

import pytest

pytestmark = pytest.mark.live

PORT = int(os.environ.get("NUZ_BRIDGE_PORT", "8888"))


class Conn:
    def __init__(self):
        self.sock = socket.create_connection(("127.0.0.1", PORT), timeout=30)
        self.f = self.sock.makefile("rwb")
        self.n = 0

    def call(self, **req):
        self.n += 1
        req["id"] = self.n
        self.f.write((json.dumps(req) + "\n").encode())
        self.f.flush()
        resp = json.loads(self.f.readline())
        assert resp["id"] == self.n
        return resp

    def close(self):
        self.f.close()
        self.sock.close()


@pytest.fixture
def conn():
    c = Conn()
    yield c
    c.close()


def test_ping(conn):
    r = conn.call(cmd="ping", args={})
    assert r["ok"], r
    assert r["result"]["code"] == "BPEE"


def test_read_ranges_bios_region(conn):
    r = conn.call(cmd="read_ranges", args={"ranges": [[0x08000000, 16]]})
    assert r["ok"], r
    assert len(r["result"][0]) == 32
    r = conn.call(cmd="read_ranges", args={"ranges": [[0x080000A0, 12]]})
    assert r["ok"], r
    assert bytes.fromhex(r["result"][0]).decode("ascii") == "POKEMON EMER"


def test_advance_is_deferred(conn):
    before = conn.call(cmd="ping", args={})["result"]["frame"]
    r = conn.call(cmd="advance", args={"frames": 30})
    assert r["ok"], r
    assert r["result"]["frame"] >= before + 30


def test_batch_error_index(conn):
    r = conn.call(batch=[{"cmd": "ping", "args": {}}, {"cmd": "nope", "args": {}}])
    assert r["ok"] is False
    assert r["index"] == 1
