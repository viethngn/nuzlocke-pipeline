"""A text picture of the room around the player, from the tile reads the walking code already uses."""
from __future__ import annotations

from pipeline.exec.navigator import _offmap_ok
from pipeline.world import behaviors as B
from pipeline.world.world import World, warps

LEGEND = ('@ you, # wall, . floor, " grass, sand (cave etc. unmarked), ~ water, v^<> ledge, D warp (way not shown), '
          '? special (current, ice, slide, hole, one-way), ! floor in unbeaten sight (else: sight_unmarked), blank off '
          'map. Caps: seen now; lower: ROM spot, may be gone. T trainer, B beaten, I item, O other, U unknown. Heights '
          'not drawn: bridges/raised floors may not connect')
# an obstacle object's kind from its field-move gate (the world graph's obstacle scripts), its mark, and the legend
# entry room_grid adds only for a mark drawn (the plain worst case is at the size bound already)
OBSTACLE_KIND = {"rock_smash": "rock", "strength": "boulder", "cut": "tree", "whirlpool": "whirlpool"}
OBSTACLE_LEGEND = {"R": "R rock (Rock Smash)", "S": "S boulder (Strength)", "C": "C tree (Cut)", "W": "W whirlpool (Whirlpool)"}
_MARK = {"item": "I", "unknown": "U", "rock": "R", "boulder": "S", "tree": "C", "whirlpool": "W"}
# room_grid adds this in a rotating-gate room only (the plain worst case is at the size bound already)
GATE_LEGEND = ". Rotating gate arm (positions read now): = on the tile's top edge, | on its left edge, + both"
SIGHT_LIST_MAX = 3      # shortcut: room_grid lists the nearest 3 and counts the rest, to stay small; raise it if players miss tiles
_LEDGE = {"south": "v", "north": "^", "west": "<", "east": ">"}
# Walkable behaviours that move or stop the player in a way the grid does not draw.
_SPECIAL = {B.MB_ICE, B.MB_THIN_ICE, B.MB_CRACKED_ICE, B.MB_CRACKED_FLOOR, B.MB_CRACKED_FLOOR_HOLE, B.MB_MT_PYRE_HOLE,
            B.MB_MUDDY_SLOPE, B.MB_UP_ESCALATOR, B.MB_DOWN_ESCALATOR, B.MB_TRICK_HOUSE_PUZZLE_8_FLOOR, B.MB_INVALID,
            *range(B.MB_JUMP_NORTHEAST, B.MB_SLIDE_SOUTH + 1), *(b for s in B._BLOCKED.values() for b in s), *B.UNMODELLED}
_NAMED = {v for k, v in vars(B).items() if k.startswith("MB_")}


def _terrain(world: World, x: int, y: int, warps: set) -> str:
    if not world.in_bounds(x, y) or not (world.on_map(x, y) or _offmap_ok(world, x, y)):
        return " "
    mb = world.behavior(x, y)
    if (x, y) in warps or B.is_door(mb) or B.arrow_warp_dir(mb) is not None:
        return "D"
    if B.jump_dir(mb):
        return _LEDGE[B.jump_dir(mb)]
    if world.tile(x, y)[1]:
        return "#"
    if B.current_dir(mb):
        return "?"                                   # one-way like a ledge
    if B.is_water(mb):
        return "~"
    if world.is_grass(x, y):
        return '"'
    return "?" if mb in _SPECIAL or mb not in _NAMED else "."


def text_grid(world: World, at: tuple[int, int], objects: list[dict], sight: set,
              half_w: int = 7, half_h: int = 5, arms: dict | None = None) -> list[str]:
    """One string per row, (2*half_w+1) x (2*half_h+1) cells centred on `at` (origin at[0]-half_w, at[1]-half_h);
    LEGEND names the marks. `objects`: room_objects rows (`live`, `kind`, `beaten`, `taken`); `sight`: tiles unbeaten
    trainers see; `arms`: GateRoom.arm_tiles, drawn on floor only. It suggests no route."""
    taken = {(w.x, w.y) for w in warps(world)}
    marks, rank = {}, {}
    for o in objects:
        if o.get("taken") is True and not o["live"]:
            continue                                     # a taken item is gone; a gift-giver who still stands is drawn
        if o["kind"] == "trainer":
            c = "B" if o.get("beaten") is True else "T"                       # unknown counts as unbeaten
        else:
            c = _MARK.get(o["kind"], "O")
        r, at_o = (bool(o["live"]), o["kind"] == "trainer"), tuple(o["at"])
        if at_o not in rank or r > rank[at_o]:                                 # live first, then a trainer
            marks[at_o], rank[at_o] = c if o["live"] else c.lower(), r
    marks[tuple(at)] = "@"
    rows = []
    for y in range(at[1] - half_h, at[1] + half_h + 1):
        row = ""
        for x in range(at[0] - half_w, at[0] + half_w + 1):
            c = marks.get((x, y)) or _terrain(world, x, y, taken)
            if c == "." and arms and (x, y) in arms:
                c = arms[(x, y)]                                    # an arm lies on an edge of a floor tile
            row += "!" if c == "." and (x, y) in sight else c      # never hides grass, a ledge or an object
        rows.append(row)
    return rows


def sight_unmarked(rows: list[str], origin: tuple[int, int], sight: set) -> list[list[int]]:
    """Tiles in the window a trainer sees that carry no `!` (grass, a ledge, water, an object, you), nearest the
    window's centre first, as [x, y] (room_grid keeps the first SIGHT_LIST_MAX)."""
    cx, cy = origin[0] + len(rows[0]) // 2, origin[1] + len(rows) // 2
    hits = sorted((abs(x - cx) + abs(y - cy), y, x) for x, y in sight
                  if 0 <= y - origin[1] < len(rows) and 0 <= x - origin[0] < len(rows[0])
                  and rows[y - origin[1]][x - origin[0]] != "!")
    return [[x, y] for _, y, x in hits]
