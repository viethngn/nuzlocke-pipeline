import struct
from types import SimpleNamespace

from pipeline.rom.profile import Profile, Symbol
from pipeline.world.mapdata import Connection, MapData, Warp
from pipeline.world.world import World, WorldCache, exits
from tests.test_mapdata import BASE, build_rom

HDR, LAY, GRID = 0x02000100, 0x03000200, 0x02001000


def test_world_tile_offsets():
    w, h = 4, 3
    gw = w + 15
    grid = list(range(gw * (h + 14)))
    grid[7 * gw + 7] = 0x2000 | (1 << 10) | 0x155
    md = MapData(0, w, h, bytes(1024), bytes(1024), connections=[Connection("north", 0, 1, 2)])
    world = World(0, 1, w, h, grid, md, {"north"})
    assert world.tile(0, 0) == (0x155, 1, 2)
    assert world.tile(-7, -7)[0] == 0
    assert world.in_bounds(w + 7, h + 6) and not world.in_bounds(w + 8, 0)
    assert world.on_map(0, 0) and not world.on_map(-1, 0) and not world.on_map(w, 0)


def test_exits():
    md = MapData(0, 2, 2, b"", b"", warps=[Warp(3, 4, 0, 0, 5, 6)],
                 connections=[Connection("south", 0, 1, 2)])
    assert exits(World(0, 0, 2, 2, [], md)) == {
        "warps": [{"x": 3, "y": 4, "to": [5, 6]}],
        "connections": [{"direction": "south", "to": [1, 2]}]}


class FakeClient:
    def __init__(self, header, layout, grid):
        self.mem = {HDR: header, LAY: layout, GRID: grid}
        self.trips = 0

    def read_many(self, ranges):
        self.trips += 1
        out = []
        for a, n in ranges:
            for base, d in self.mem.items():
                if base <= a and a + n <= base + len(d):
                    out.append(d[a - base : a - base + n])
                    break
            else:
                raise AssertionError(f"unmapped {a:#x}+{n}")
        return out


def test_world_cache_hit_one_roundtrip():
    rom = build_rom()
    header = rom.bytes_at(BASE + 0x200, 0x1C)
    w, h = 10, 8
    cells = (w + 15) * (h + 14)
    grid = b"".join(struct.pack("<H", i & 0xFFFF) for i in range(cells))
    c = FakeClient(header, struct.pack("<iiI", w + 15, h + 14, GRID), grid + bytes(64))
    syms = {"gMapHeader": Symbol(HDR, 0x1C, ["t"]), "gBackupMapLayout": Symbol(LAY, 12, ["t"])}
    p = Profile(rom_id="t", sha1="", base="x", layout="x", symbols=syms)
    st = SimpleNamespace(map_group=0, map_num=1)
    cache = WorldCache()
    world = cache.get(c, p, rom, st)
    assert c.trips == 2 and world.width == w
    assert world.tile(0, 0)[0] == (7 * (w + 15) + 7) & 0x3FF
    c.mem[GRID] = b"\xff\xff" + grid[2:] + bytes(64)  # a door/boulder changed the grid
    c.trips = 0
    world2 = cache.get(c, p, rom, st)
    assert c.trips == 1 and world2.grid[0] == 0xFFFF and world2.map is world.map



def test_nearest_tiles_orders_by_distance_and_skips_blocked():
    from pipeline.world.world import nearest_tiles
    w, h = 6, 6
    gw = w + 15
    grid = [0] * (gw * (h + 14))

    def put(x, y, metatile, collision=0):
        grid[(y + 7) * gw + (x + 7)] = (collision << 10) | metatile

    attrs = bytearray(1024)
    attrs[2 * 2] = 0x02  # metatile 2 -> MB_TALL_GRASS
    put(2, 0, 2); put(5, 5, 2); put(1, 1, 2); put(0, 1, 2, collision=1)
    world = World(0, 0, w, h, grid, MapData(0, w, h, bytes(attrs), bytes(1024)))
    assert nearest_tiles(world, (0, 0), lambda mb: mb == 0x02, limit=2) == [[2, 0], [1, 1]]  # tie at distance 2: row first
