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
from pipeline.exec.executor import Executor
from pipeline.launch.launch import find_rom
from pipeline.state.reader import check_rom, read_state
from pipeline.world.rom_image import RomImage
from pipeline.world.behaviors import is_tall_grass
from pipeline.world.world import nearest_tiles, exits

mcp = FastMCP("nuz")
_ctx: dict = {}


def _get_ctx():
    """Return (client, profile, executor); builds them once, after check_rom."""
    if "client" not in _ctx:
        rom_id = os.environ.get("NUZ_ROM_ID")
        if not rom_id:
            raise ProfileError("NUZ_ROM_ID is not set")
        profile = load_profile(rom_id)
        client = EmuClient()
        check_rom(client, profile)
        try:
            rom = RomImage(find_rom(rom_id))
        except SystemExit as e:  # find_rom exits on a missing/ambiguous ROM
            raise ProfileError(str(e)) from e
        _ctx["profile"], _ctx["client"] = profile, client
        _ctx["executor"] = Executor(client, profile, rom)
    return _ctx["client"], _ctx["profile"], _ctx["executor"]


def _guard(fn):
    try:
        return fn()
    except (ProfileError, BridgeError, BridgeTimeout, OSError) as e:
        return {"error": str(e) or type(e).__name__}


@mcp.tool()
def get_state(detail: bool = False) -> dict:
    """Current game state: mode, map, position, party. detail=True adds objects, on-screen text,
    the map's exits (warps and connections) and the nearest walkable tall-grass tiles."""

    def run():
        c, p, ex = _get_ctx()
        st = read_state(c, p)
        if not detail:
            return st.summary()
        out = dataclasses.asdict(st)
        if st.mode in ("overworld", "dialogue"):
            world = ex.world_cache.get(c, p, ex.rom, st)
            out["exits"] = exits(world)
            out["tall_grass"] = nearest_tiles(world, (st.x, st.y), is_tall_grass)
        return out

    return _guard(run)


@mcp.tool()
def press_buttons(seq: list[dict]) -> dict:
    """Raw escape hatch: [{"keys": ["A"], "hold": 6, "release": 6}, ...]. Returns frame and state."""

    def run():
        c, p, _ = _get_ctx()
        steps = [
            KeyPress(tuple(s["keys"]), int(s.get("hold", 6)), int(s.get("release", 6)))
            for s in seq
        ]
        frame = c.press(steps)
        return {"frame": frame, "state": read_state(c, p).summary()}

    return _guard(run)


@mcp.tool()
def walk_to(x: int, y: int, avoid_grass: bool = True) -> dict:
    """Walk to map tile (x, y), re-planning around obstacles and stopping early on a battle, dialogue or map change. A warp/door tile, or an off-map tile next to a connection (e.g. y = -1 for north), can be the target to change maps. Returns {status, reason, ...} with status done/failed/interrupted."""
    return _guard(lambda: _get_ctx()[2].walk_to(x, y, avoid_grass=avoid_grass))


@mcp.tool()
def interact(direction: str | None = None) -> dict:
    """Face direction (up/down/left/right, lowercase; default the current facing) and press A on whatever is there, then advance any dialogue until it ends or a prompt opens. Returns {status, reason, ...} with the text seen."""
    return _guard(lambda: _get_ctx()[2].interact(direction))


@mcp.tool()
def advance_dialog() -> dict:
    """Press A through the open dialogue until it closes or a choice prompt opens. Returns {status, reason, ...} with the text seen."""
    return _guard(lambda: _get_ctx()[2].advance_dialog())


@mcp.tool()
def choose(option: int) -> dict:
    """Pick an option in the open prompt menu; option is the 0-based menu index (0 = top entry). Returns {status, reason, ...} after the selection resolves."""
    return _guard(lambda: _get_ctx()[2].choose(option))


if __name__ == "__main__":
    mcp.run()
