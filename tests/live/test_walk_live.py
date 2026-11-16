"""Live walk test. Needs mGBA + bridge, NUZ_ROM_ID set, player in the overworld with open ground nearby."""

import os

import pytest

from pipeline.emu.client import EmuClient
from pipeline.exec.executor import Executor
from pipeline.launch.launch import find_rom
from pipeline.rom.profile import load_profile
from pipeline.state.reader import check_rom, read_state
from pipeline.world.rom_image import RomImage

pytestmark = pytest.mark.live


def test_walk_two_tiles():
    rom_id = os.environ["NUZ_ROM_ID"]
    c = EmuClient()
    try:
        p = load_profile(rom_id)
        check_rom(c, p)
        ex = Executor(c, p, RomImage(find_rom(rom_id)))
        st = read_state(c, p)
        assert st.mode == "overworld"
        res = target = None
        for dx, dy in ((2, 0), (-2, 0), (0, 2), (0, -2)):
            target = (st.x + dx, st.y + dy)
            res = ex.walk_to(*target)
            if res["status"] == "done":
                break
            st = read_state(c, p)
        assert res["status"] == "done", res
        after = read_state(c, p)
        assert (after.x, after.y) == target
    finally:
        c.close()

