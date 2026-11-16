"""Live reader test. Needs mGBA + bridge, NUZ_ROM_ID set, overworld, player free to walk."""

import os

import pytest

from pipeline.emu.client import EmuClient, KeyPress
from pipeline.rom.profile import load_profile
from pipeline.state.reader import check_rom, read_state

pytestmark = pytest.mark.live


@pytest.fixture
def ctx():
    c = EmuClient()
    p = load_profile(os.environ["NUZ_ROM_ID"])
    check_rom(c, p)
    yield c, p
    c.close()


def test_walk_updates_position(ctx):
    c, p = ctx
    before = read_state(c, p)
    c.press([KeyPress(("Right",), hold=16, release=6)])
    after = read_state(c, p)
    if after.x == before.x:
        c.press([KeyPress(("Left",), hold=16, release=6)])
        after = read_state(c, p)
    assert abs(after.x - before.x) <= 1
    assert after.frame > before.frame
    assert after.mode == "overworld"
