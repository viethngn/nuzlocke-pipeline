"""Minimal MCP server: goal-level state + raw key escape hatch. Run: python -m pipeline.mcp_server"""

from __future__ import annotations

import dataclasses
import os

try:
    from mcp.server.fastmcp import FastMCP
except ImportError:  # mcp 2.x renamed FastMCP to MCPServer
    from mcp.server.mcpserver import MCPServer as FastMCP

from pipeline.emu.client import BridgeError, BridgeTimeout, EmuClient, KeyPress
from pipeline.rom.profile import ProfileError, load_profile
from pipeline.paths import rom_dir
from pipeline.state.reader import check_rom, read_state
from pipeline.world.rom_image import RomImage
from pipeline.world.world import WorldCache, exits

mcp = FastMCP("nuz")
_ctx: dict = {}


def _get_ctx():
    if "client" not in _ctx:
        rom_id = os.environ.get("NUZ_ROM_ID")
        if not rom_id:
            raise ProfileError("NUZ_ROM_ID is not set")
        profile = load_profile(rom_id)
        client = EmuClient()
        check_rom(client, profile)
        _ctx["profile"], _ctx["client"] = profile, client
    return _ctx["client"], _ctx["profile"]


def _get_rom():
    if "rom" not in _ctx:
        rom_id = os.environ.get("NUZ_ROM_ID", "")
        files = sorted(p for p in (rom_dir(rom_id) / "rom").glob("*.gba"))
        if not files:
            raise ProfileError(f"no .gba found under roms/{rom_id}/rom")
        _ctx["rom"] = RomImage(files[0])
        _ctx["world_cache"] = WorldCache()
    return _ctx["rom"], _ctx["world_cache"]


def _guard(fn):
    try:
        return fn()
    except (ProfileError, BridgeError, BridgeTimeout, OSError) as e:
        return {"error": str(e) or type(e).__name__}


@mcp.tool()
def get_state(detail: bool = False) -> dict:
    """Current game state: mode, map, position, party. detail=True returns everything."""

    def run():
        c, p = _get_ctx()
        st = read_state(c, p)
        if not detail:
            return st.summary()
        out = dataclasses.asdict(st)
        if st.mode == "overworld":
            rom, cache = _get_rom()
            out["exits"] = exits(cache.get(c, p, rom, st))
        return out

    return _guard(run)


@mcp.tool()
def press_buttons(seq: list[dict]) -> dict:
    """Raw escape hatch: [{"keys": ["A"], "hold": 6, "release": 6}, ...]. Returns frame and state."""

    def run():
        c, p = _get_ctx()
        steps = [
            KeyPress(tuple(s["keys"]), int(s.get("hold", 6)), int(s.get("release", 6)))
            for s in seq
        ]
        frame = c.press(steps)
        return {"frame": frame, "state": read_state(c, p).summary()}

    return _guard(run)


if __name__ == "__main__":
    mcp.run()
