"""Issue 403: a warp leg whose warp leads into its own map (rooms of one map, e.g. Petalburg Gym 8.1) counts as taken
when the player stands on the warp's destination tile or in the edge's destination node."""
from pipeline.exec.travel import Nav, TravelMixin
from pipeline.state.reader import GameState
from pipeline.world.graph import Graph
from tests.test_travel import node

EDGE = {"kind": "warp", "gate": None, "map": "8.1", "at": [1, 5], "from": "8.1:7", "to": "8.1:8"}


class Fake(TravelMixin):
    """Drives _do_edge: the walk returns `walk`, then the player stands at `pos` on `key`."""

    def __init__(self, world, walk, pos, key="8.1", region="8.1:7"):
        self.world, self.walk, self.pos, self.key, self.region = world, walk, pos, key, region
        self.nudged = []
        self.client = self.profile = self.rom = None
        self.world_cache = type("C", (), {"get": lambda _, *a: world})()

    def _state(self):
        g, n = map(int, self.key.split("."))
        return GameState(frame=0, mode="overworld", map_group=g, map_num=n, x=self.pos[0], y=self.pos[1], objects=[])

    def _walk(self, *a):
        return dict(self.walk)

    def _locate(self, s, world):
        return self.region

    def _nudge_warp(self, edge, s, world, key, steps, fight=False, confirm=True):
        self.nudged.append((s.x, s.y))
        return {"status": "failed", "reason": "warp_did_not_fire", "steps": steps}


def _run(fake, edge=EDGE):
    nav = Nav(Graph(nodes=[node("8.1", 7), node("8.1", 8)], edges=[]))
    s = fake._state()
    return TravelMixin._do_edge(fake, nav, edge, s, fake.world, True, set(), 0)


def _door_world(warps):
    """A 10x10 map whose tile (1, 5) is a door (metatile 1), so the warp event there fires (world.warps)."""
    from pipeline.world import behaviors as B
    from pipeline.world.mapdata import MapData, Warp
    from pipeline.world.world import World
    gw = 10 + 15
    grid = [0] * (gw * (10 + 14))
    grid[(5 + 7) * gw + 1 + 7] = 1
    table = bytearray(1024)
    table[2] = B.MB_NON_ANIMATED_DOOR
    md = MapData(0, 10, 10, bytes(table), bytes(1024), warps=[Warp(x, y, 0, i, g, n) for x, y, i, g, n in warps])
    return World(0, 0, 10, 10, grid, md, set())


def _gym():
    # warp 0 at (1, 5) leads to warp 1 at (7, 6), both on map 8.1
    return _door_world([(1, 5, 1, 8, 1), (7, 6, 0, 8, 1)])


def test_walk_done_on_the_destination_tile_of_a_same_map_warp_is_warped_without_a_nudge():
    fake = Fake(_gym(), {"status": "done", "reason": "arrived", "steps": 4}, pos=(7, 6))
    r = _run(fake)
    assert r == {"status": "done", "reason": "warped", "steps": 4} and fake.nudged == []


def test_walk_unreachable_after_the_warp_moved_the_player_is_warped():
    fake = Fake(_gym(), {"status": "failed", "reason": "unreachable", "steps": 3}, pos=(7, 6))
    assert _run(fake) == {"status": "done", "reason": "warped", "steps": 3}
    # off the destination tile but located in the edge's destination node counts too
    fake = Fake(_gym(), {"status": "failed", "reason": "unreachable", "steps": 3}, pos=(8, 8), region="8.1:8")
    assert _run(fake)["reason"] == "warped"


def test_a_warp_to_another_map_that_did_not_fire_still_nudges():
    world = _door_world([(1, 5, 0, 9, 9)])
    fake = Fake(world, {"status": "done", "reason": "arrived", "steps": 2}, pos=(1, 5), region="8.1:8")
    edge = {**EDGE, "to": "9.9:0"}
    assert _run(fake, edge)["reason"] == "warp_did_not_fire" and fake.nudged == [(1, 5)]


def test_a_same_map_warp_with_the_player_off_its_destination_is_not_warped():
    fake = Fake(_gym(), {"status": "done", "reason": "arrived", "steps": 2}, pos=(1, 5))
    assert _run(fake)["reason"] == "warp_did_not_fire" and fake.nudged == [(1, 5)]
    fake = Fake(_gym(), {"status": "failed", "reason": "unreachable", "steps": 2}, pos=(2, 5))
    assert _run(fake) == {"status": "failed", "reason": "unreachable", "steps": 2}
