"""Live Fly test: TEST RUNS ONLY (e.g. run-live-checks-3), never a real run. Needs mGBA + bridge, NUZ_ROM_ID set, the
player outdoors in the overworld with a party member that knows Fly, the Fly badge, and at least two visited towns.
Set NUZ_FLY_TO (and optionally NUZ_FLY_BACK) to two visited towns, e.g.
    NUZ_ROM_ID=seaglass-3.0-b9f4d332 NUZ_FLY_TO="Rustboro City" NUZ_FLY_BACK="Fortree City" \\
        uv run pytest -m live tests/live/test_fly_live.py
It checks the unverified parts of `fly` (pipeline/exec/fly.py): one cursor square per press, the Fly map found by
what A on Fly opened. Note the `fly_map.cb2` it prints: it can go to profile mode_signatures.fly_map."""

import os

import pytest

from pipeline.emu.client import EmuClient
from pipeline.exec.executor import Executor
from pipeline.launch.launch import find_rom
from pipeline.rom.profile import load_profile
from pipeline.state.reader import check_rom, read_state
from pipeline.world.rom_image import RomImage

pytestmark = pytest.mark.live


def test_fly_there_and_back():
    rom_id, to = os.environ["NUZ_ROM_ID"], os.environ["NUZ_FLY_TO"]
    back = os.environ.get("NUZ_FLY_BACK")
    c = EmuClient()
    try:
        p = load_profile(rom_id)
        check_rom(c, p)
        ex = Executor(c, p, RomImage(find_rom(rom_id)))
        for dest in filter(None, (to, back)):
            res = ex.fly(dest)
            print(dest, res.get("fly_map"), res.get("hint"))
            assert res["status"] == "done" and res["reason"] == "flew", res
            st = read_state(c, p)
            want = next(d["map"] for d in ex._fly_data()["destinations"] if d["name"] == res["destination"])
            assert f"{st.map_group}.{st.map_num}" == want and st.mode == "overworld"
    finally:
        c.close()
