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
