"""Needs mGBA running vanilla Emerald with bridge loaded and a save with a starter.

Run: ./start.sh emerald-us-f3ae0881; uv run pytest -m live tests/live/test_vanilla_profile_live.py -v
"""

import pytest

from pipeline.emu.client import EmuClient
from pipeline.rom.profile import ProfileError, load_reference, require
from pipeline.state.reader import check_rom
from pipeline.state.pokemon import decode_party_mon

pytestmark = pytest.mark.live


def test_party_checksums_valid():
    p = load_reference("BPEE_vanilla")
    c = EmuClient()
    try:
        try:
            check_rom(c, p)
        except ProfileError:
            pytest.skip("loaded ROM is not vanilla Emerald")
        count = c.read(require(p, "gPlayerPartyCount").addr, 1)[0]
        if count == 0:
            pytest.skip("party count is 0; need a save with a starter")
        party = require(p, "gPlayerParty")
        raw = c.read(party.addr, 100)
        mon = decode_party_mon(raw, layout="vanilla")
        assert not (isinstance(mon, dict) and mon.get("bad_checksum"))
    finally:
        c.close()
