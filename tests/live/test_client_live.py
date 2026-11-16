"""Live client tests. Need mGBA with bridge.lua loaded.

Run: uv run pytest -m live tests/live/test_client_live.py -v
"""

import pytest

from pipeline.emu.client import EmuClient, KeyPress

pytestmark = pytest.mark.live


@pytest.fixture
def client():
    c = EmuClient()
    yield c
    c.close()


def test_ping(client):
    assert "frame" in client.ping()


def test_press_returns_after_release(client):
    start = client.ping()["frame"]
    end = client.press([KeyPress(("B",), hold=2, release=2)])
    assert end >= start + 4


def test_large_read_survives_partial_sends():
    # 288 KB of RAM -> ~576 KB reply: larger than one non-blocking send.
    c = EmuClient()
    try:
        blobs = c.read_many([(0x02000000 + i * 0x1000, 0x1000) for i in range(64)]
                            + [(0x03000000 + i * 0x1000, 0x1000) for i in range(8)])
        assert sum(len(b) for b in blobs) == 0x48000
    finally:
        c.close()
