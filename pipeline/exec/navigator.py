"""A* path planner over the live map grid. Pure Python; the executor presses the buttons."""
from __future__ import annotations

import heapq
from itertools import count

from pipeline.state.reader import Obj
from pipeline.world import behaviors as B
from pipeline.world.world import World

# direction -> (dx, dy, behaviour-name); fixed order gives deterministic tie-breaking.
_DIRS = {"up": (0, -1, "north"), "down": (0, 1, "south"),
         "left": (-1, 0, "west"), "right": (1, 0, "east")}

TURN_COST = 0.5
GRASS_COST = 3.0
NPC_COST = 20.0
LEDGE_COST = 2.0


def _offmap_ok(world: World, x: int, y: int) -> bool:
    """Off-map cells are walkable only if every side they lie on has a connection."""
    sides = []
    if x < 0:
        sides.append("west")
    elif x >= world.width:
        sides.append("east")
    if y < 0:
        sides.append("north")
    elif y >= world.height:
        sides.append("south")
    return all(s in world.connection_sides for s in sides)


def enter_elevation(world: World, x: int, y: int, cur_elev: int, *, collision_ok: bool = False) -> int | None:
    """New elevation state if (x, y) can be walked onto (land only), else None.

    `collision_ok` lets a warp, door or arrow-warp goal be entered despite its collision bit (D-039).
    """
    if not world.in_bounds(x, y):
        return None
    if not world.on_map(x, y) and not _offmap_ok(world, x, y):
        return None
    _, coll, elev = world.tile(x, y)
    if coll and not collision_ok:
        return None
    if B.is_water(world.behavior(x, y)):
        return None
    if not (cur_elev == 0 or elev in (0, 15) or elev == cur_elev):
        return None
    return elev if elev not in (0, 15) else cur_elev


def ledge_landing(world: World, nx: int, ny: int, dx: int, dy: int, bname: str, el: int,
                  *, collision_ok=lambda lx, ly: False) -> tuple[int, int, int] | None:
    """If (nx, ny) is a ledge tile that can be jumped moving `bname`, the landing (x, y, elevation)."""
    if B.jump_dir(world.behavior(nx, ny)) != bname:
        return None
    lx, ly = nx + dx, ny + dy
    nel = enter_elevation(world, lx, ly, el, collision_ok=collision_ok(lx, ly))
    if nel is None or B.jump_dir(world.behavior(lx, ly)) is not None:
        return None
    return lx, ly, nel


def plan_path(world: World, start: tuple[int, int], start_elev: int, goal: tuple[int, int],
              objects: list[Obj], *, avoid_grass: bool = True,
              blocked_edges: set = frozenset(), swim: bool = False) -> list[str] | None:
    """Directions ("up"/"down"/"left"/"right") from start to goal, or None if unreachable.

    `swim`: the player is surfing, so open water is walkable (land only as the goal, to get ashore)."""
    if start == goal:
        return []
    npcs = {(o.x, o.y) for o in objects if not o.is_follower}
    warp_tiles = {(w.x, w.y) for w in world.map.warps}

    def goal_special(x: int, y: int) -> bool:
        if (x, y) in warp_tiles:
            return True
        mb = world.behavior(x, y)
        return B.is_door(mb) or B.arrow_warp_dir(mb) is not None

    def enterable(x: int, y: int, cur_elev: int, is_goal: bool) -> int | None:
        """New elevation state if (x, y) can be entered, else None."""
        if swim and world.in_bounds(x, y) and (world.on_map(x, y) or _offmap_ok(world, x, y)) \
                and world.tile(x, y)[1] == 0 and B.is_water(world.behavior(x, y)):
            return el
        return enter_elevation(world, x, y, cur_elev, collision_ok=is_goal and goal_special(x, y))

    def h(x: int, y: int) -> int:
        return abs(x - goal[0]) + abs(y - goal[1])

    tie = count()
    s0 = (start[0], start[1], start_elev, None)
    best = {s0: 0.0}
    parent: dict = {}
    heap = [(h(*start), next(tie), 0.0, s0)]
    while heap:
        _, _, g, st = heapq.heappop(heap)
        if g > best.get(st, float("inf")):
            continue
        x, y, el, last = st
        if (x, y) == goal:
            path = []
            while st in parent:
                st, d = parent[st]
                path.append(d)
            return path[::-1]
        cur_mb = world.behavior(x, y)
        for d, (dx, dy, bname) in _DIRS.items():
            if ((x, y), d) in blocked_edges:
                continue
            nx, ny = x + dx, y + dy
            if not world.in_bounds(nx, ny):
                continue
            turn = TURN_COST if last is not None and last != d else 0.0
            tmb = world.behavior(nx, ny)
            if B.jump_dir(tmb) is not None:
                land = ledge_landing(world, nx, ny, dx, dy, bname, el,
                                     collision_ok=lambda lx, ly: (lx, ly) == goal and goal_special(lx, ly))
                if land is None:
                    continue
                lx, ly, nel = land
                cost = LEDGE_COST + turn + (NPC_COST if (lx, ly) in npcs else 0.0)
                if avoid_grass and B.is_tall_grass(world.behavior(lx, ly)):
                    cost += GRASS_COST
                nxt = (lx, ly, nel, d)
            else:
                if B.directionally_blocked(cur_mb, tmb, bname):
                    continue
                nel = enterable(nx, ny, el, (nx, ny) == goal)
                if nel is None:
                    continue
                cost = 1.0 + turn
                if (nx, ny) in npcs:
                    cost += NPC_COST
                if avoid_grass and B.is_tall_grass(tmb):
                    cost += GRASS_COST
                nxt = (nx, ny, nel, d)
            ng = g + cost
            if ng < best.get(nxt, float("inf")):
                best[nxt] = ng
                parent[nxt] = (st, d)
                heapq.heappush(heap, (ng + h(nxt[0], nxt[1]), next(tie), ng, nxt))
    return None
