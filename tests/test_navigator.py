from pipeline.exec.navigator import plan_path
from pipeline.state.reader import Obj
from pipeline.world import behaviors as B
from pipeline.world.mapdata import MapData, Warp
from pipeline.world.world import World

W, H = 8, 6
GW = W + 15


def make_world(cells=None, behaviours=None, sides=(), warps=()):
    """cells: {(x,y): (collision, elevation)}; behaviours: {(x,y): behaviour}.
    Metatile id = 1 + index of behaviour, behaviour table built per distinct value."""
    grid = [0] * (GW * (H + 14))
    behs = {0: 0}
    for (x, y), v in (behaviours or {}).items():
        mt = behs.setdefault(v, len(behs))
        grid[(y + 7) * GW + x + 7] = mt
    for (x, y), (coll, elev) in (cells or {}).items():
        i = (y + 7) * GW + x + 7
        grid[i] = (grid[i] & 0x3FF) | (coll << 10) | (elev << 12)
    table = bytearray(1024)
    for v, mt in behs.items():
        table[mt * 2] = v
    md = MapData(0, W, H, bytes(table), bytes(1024), warps=list(warps))
    return World(0, 0, W, H, grid, md, set(sides))


def obj(x, y, follower=False):
    return Obj(1, x, y, 0, 0, follower)


def test_straight_line():
    assert plan_path(make_world(), (0, 0), 0, (3, 0), []) == ["right"] * 3
    assert plan_path(make_world(), (2, 2), 0, (2, 2), []) == []


def test_routes_around_wall():
    cells = {(1, y): (1, 0) for y in range(0, 5)}
    p = plan_path(make_world(cells), (0, 0), 0, (2, 0), [])
    assert p is not None and p.count("down") == 5 and p.count("up") == 5
    cells = {(1, y): (1, 0) for y in range(H)}
    assert plan_path(make_world(cells), (0, 0), 0, (2, 0), []) is None


def test_ledge_one_way():
    w = make_world(behaviours={(2, 2): B.MB_JUMP_SOUTH})
    assert plan_path(w, (2, 1), 0, (2, 3), []) == ["down"]
    assert plan_path(w, (2, 3), 0, (2, 1), []) is not None  # detours around the ledge
    cells = {(x, 2): (0, 0) for x in range(W)}
    full = make_world(cells, {(x, 2): B.MB_JUMP_SOUTH for x in range(W)})
    assert plan_path(full, (2, 3), 0, (2, 1), []) is None
    assert plan_path(full, (2, 1), 0, (2, 3), []) == ["down"]


def test_elevation_mismatch_blocks():
    cells = {(x, 0): (0, 4) for x in range(1, W)}
    cells.update({(x, y): (1, 0) for x in range(1, W) for y in range(1, H)})
    assert plan_path(make_world(cells), (0, 0), 3, (3, 0), []) is None
    assert plan_path(make_world(cells), (0, 0), 4, (3, 0), []) == ["right"] * 3
    assert plan_path(make_world(cells), (0, 0), 0, (3, 0), []) == ["right"] * 3


def test_water_unreachable():
    water = {(x, y): B.MB_OCEAN_WATER for x in range(3, 5) for y in range(H)}
    assert plan_path(make_world(behaviours=water), (0, 0), 0, (6, 0), []) is None


def test_npc_soft_obstacle_prefers_detour():
    w = make_world()
    p = plan_path(w, (0, 1), 0, (4, 1), [obj(2, 1)])
    assert p is not None and p.count("right") == 4 and len(p) == 6
    # no way around: still goes through
    cells = {(x, y): (1, 0) for x in range(1, 4) for y in range(H) if y != 1}
    assert plan_path(make_world(cells), (0, 1), 0, (4, 1), [obj(2, 1)]) == ["right"] * 4


def test_follower_ignored():
    assert plan_path(make_world(), (0, 1), 0, (4, 1), [obj(2, 1, True)]) == ["right"] * 4


def test_goal_door_tile_allowed():
    w = make_world({(3, 0): (1, 0)}, {(3, 0): B.MB_NON_ANIMATED_DOOR})
    assert plan_path(w, (0, 0), 0, (3, 0), []) == ["right"] * 3
    w2 = make_world({(3, 0): (1, 0)})
    assert plan_path(w2, (0, 0), 0, (3, 0), []) is None
    w3 = make_world({(3, 0): (1, 0)}, warps=[Warp(3, 0, 0, 0, 1, 1)])
    assert plan_path(w3, (0, 0), 0, (3, 0), []) == ["right"] * 3


def test_grass_avoided_unless_hunting():
    grass = {(x, 0): B.MB_TALL_GRASS for x in range(1, 4)}
    w = make_world(behaviours=grass)
    avoid = plan_path(w, (0, 0), 0, (4, 0), [])
    assert avoid[0] == "down"
    assert plan_path(w, (0, 0), 0, (4, 0), [], avoid_grass=False) == ["right"] * 4


def test_offmap_needs_connection():
    assert plan_path(make_world(), (0, 0), 0, (0, -1), []) is None
    assert plan_path(make_world(sides={"north"}), (0, 0), 0, (0, -1), []) == ["up"]
    assert plan_path(make_world(sides={"north"}), (0, 0), 0, (-1, -1), []) is None


def test_blocked_edges_and_turn_cost():
    w = make_world()
    p = plan_path(w, (0, 0), 0, (1, 0), [], blocked_edges={((0, 0), "right")})
    assert p == ["down", "right", "up"]
    p = plan_path(w, (0, 0), 0, (3, 3), [])
    assert sum(a != b for a, b in zip(p, p[1:])) == 1
