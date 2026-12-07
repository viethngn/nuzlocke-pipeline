"""Live world view: backup map grid, tile behaviours, and exits for the current map."""
from __future__ import annotations

from dataclasses import dataclass, field

from pipeline.emu.client import EmuClient
from pipeline.rom.profile import Profile, require
from pipeline.state.reader import MAP_OFFSET
from pipeline.world import behaviors as B
from pipeline.world.mapdata import MAP_HEADER_SIZE, MapData, decode_map_header, map_format
from pipeline.world.rom_image import RomImage


@dataclass
class World:
    map_group: int
    map_num: int
    width: int
    height: int
    grid: list[int]
    map: MapData
    connection_sides: set[str] = field(default_factory=set)
    tile_attrs: dict | None = None      # profile rom_tables.tile_attributes; None: encounter tiles by the hand lists

    @property
    def grid_width(self) -> int:
        return self.width + 2 * MAP_OFFSET + 1

    def in_bounds(self, x: int, y: int) -> bool:
        """Inside the full backup grid (includes the connected maps' edge tiles)."""
        return -MAP_OFFSET <= x < self.width + MAP_OFFSET + 1 and -MAP_OFFSET <= y < self.height + MAP_OFFSET

    def on_map(self, x: int, y: int) -> bool:
        """Inside this map's own [0,width) x [0,height) rectangle."""
        return 0 <= x < self.width and 0 <= y < self.height

    def tile(self, x: int, y: int) -> tuple[int, int, int]:
        """(metatile, collision, elevation) at map coordinates."""
        if not self.in_bounds(x, y):
            raise IndexError(f"({x},{y}) is outside the backup grid")
        v = self.grid[(y + MAP_OFFSET) * self.grid_width + (x + MAP_OFFSET)]
        return v & 0x3FF, (v >> 10) & 3, v >> 12

    def behavior(self, x: int, y: int) -> int:
        return self.map.behavior(self.tile(x, y)[0])

    def encounter_kind(self, x: int, y: int) -> str | None:
        return B.encounter_kind(self.tile_attrs, self.behavior(x, y))

    def is_grass(self, x: int, y: int) -> bool:
        return B.is_grass(self.tile_attrs, self.behavior(x, y))


def warps(world: World) -> list:
    """The map's warp events a step (or an arrow press) can take: B.fires_warp on its tile's behaviour, read from this
    grid (live: a script's setmetatile counts). A warp event on any other tile is only another warp's landing point."""
    return [w for w in world.map.warps if not world.in_bounds(w.x, w.y) or B.fires_warp(world.behavior(w.x, w.y))]


def warp_landing(world: World, wp) -> tuple[int, int] | None:
    """The tile warp `wp` lands on when it leads into this same map (rooms of one map joined by warps): its warp_id
    indexes this map's warps. The caller checks the destination is this map; None for a warp_id out of range."""
    if wp.warp_id >= len(world.map.warps):
        return None
    d = world.map.warps[wp.warp_id]
    return d.x, d.y


def exits(world: World) -> dict:
    return {
        "warps": [{"x": w.x, "y": w.y, "to": [w.dest_group, w.dest_num]} for w in world.map.warps],
        "connections": [{"direction": c.direction, "to": [c.group, c.num]}
                        for c in world.map.connections],
    }


def nearest_tiles(world: World, start: tuple[int, int], pred, limit: int = 8) -> list[list[int]]:
    """On-map tiles whose behaviour satisfies `pred`, nearest first (Manhattan; ties by row, then column), as [x, y]."""
    sx, sy = start
    hits = [(abs(x - sx) + abs(y - sy), y, x)
            for y in range(world.height) for x in range(world.width)
            if world.tile(x, y)[1] == 0 and pred(world.behavior(x, y))]
    return [[x, y] for _, y, x in sorted(hits)[:limit]]


class WorldCache:
    """Caches decoded MapData per (group, num, layout_ptr); the grid is always re-read.

    Hit: one read_many (header + layout struct + grid, using the cached shape).
    Miss: two (header + layout struct, then the grid).
    """

    def __init__(self) -> None:
        self._maps: dict[tuple[int, int, int], MapData] = {}
        self._shape: dict[tuple[int, int], tuple[int, int, int, int]] = {}  # layout_ptr,w,h,mapptr

    def get(self, c: EmuClient, p: Profile, rom: RomImage, state) -> World:
        hdr_sym = require(p, "gMapHeader")
        lay_sym = require(p, "gBackupMapLayout")
        gk = (state.map_group, state.map_num)
        ranges = [(hdr_sym.addr, MAP_HEADER_SIZE), (lay_sym.addr, 12)]
        guess = self._shape.get(gk)
        if guess:
            ranges.append((guess[3], (guess[1] + 2 * MAP_OFFSET + 1) * (guess[2] + 2 * MAP_OFFSET) * 2))
        res = c.read_many(ranges)
        header = res[0]
        lptr = int.from_bytes(header[0:4], "little")
        bw = int.from_bytes(res[1][0:4], "little", signed=True)
        bh = int.from_bytes(res[1][4:8], "little", signed=True)
        mptr = int.from_bytes(res[1][8:12], "little")

        md = self._maps.get((*gk, lptr))
        if md is None:
            md = decode_map_header(rom, header, map_format(p))
            self._maps[(*gk, lptr)] = md
        cells = (md.width + 2 * MAP_OFFSET + 1) * (md.height + 2 * MAP_OFFSET)
        if guess and len(res) > 2 and guess[:3] == (lptr, md.width, md.height) and guess[3] == mptr \
                and (bw, bh) == (md.width + 15, md.height + 14):
            raw = res[2]
        else:
            raw = c.read_many([(mptr, cells * 2)])[0]
        self._shape[gk] = (lptr, md.width, md.height, mptr)
        grid = [int.from_bytes(raw[i : i + 2], "little") for i in range(0, cells * 2, 2)]
        return World(map_group=gk[0], map_num=gk[1], width=md.width, height=md.height,
                     grid=grid, map=md,
                     connection_sides={cn.direction for cn in md.connections},
                     tile_attrs=p.rom_tables.get("tile_attributes"))
