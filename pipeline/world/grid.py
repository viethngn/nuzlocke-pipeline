"""A text picture of the room around the player, from the tile reads the walking code already uses."""
from __future__ import annotations

from pipeline.exec.navigator import _offmap_ok
from pipeline.world import behaviors as B
from pipeline.world.world import World

LEGEND = ('@ you, # wall, . floor, " tall/long grass (other encounter tiles unmarked), ~ water, '
          'v^<> ledge (jump way), D warp (way not shown), ? effect not drawn (current, ice, slide, hole, one-way), '
          '! floor in unbeaten sight, blank off map. Upper live, lower ROM spot (stale?): T trainer, '
          'B beaten, I item, O other, U unknown. Heights not drawn: bridges, raised floors may not connect')
_LEDGE = {"south": "v", "north": "^", "west": "<", "east": ">"}
# Walkable behaviours that move or stop the player in a way the grid does not draw.
_SPECIAL = {B.MB_ICE, B.MB_THIN_ICE, B.MB_CRACKED_ICE, B.MB_CRACKED_FLOOR, B.MB_CRACKED_FLOOR_HOLE, B.MB_MT_PYRE_HOLE,
            B.MB_MUDDY_SLOPE, B.MB_UP_ESCALATOR, B.MB_DOWN_ESCALATOR, B.MB_TRICK_HOUSE_PUZZLE_8_FLOOR, B.MB_INVALID,
            *range(B.MB_JUMP_NORTHEAST, B.MB_SLIDE_SOUTH + 1), *(b for s in B._BLOCKED.values() for b in s)}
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
    if B.is_tall_grass(mb):
        return '"'
    return "?" if mb in _SPECIAL or mb not in _NAMED else "."


def text_grid(world: World, at: tuple[int, int], objects: list[dict], sight: set,
              half_w: int = 7, half_h: int = 5) -> list[str]:
    """One string per row, (2*half_w+1) x (2*half_h+1) cells centred on `at` (origin at[0]-half_w, at[1]-half_h);
    LEGEND names the marks. `objects`: room_objects rows (`live`, `kind`, `beaten`, `taken`); `sight`: tiles unbeaten
    trainers see. It suggests no route."""
    warps = {(w.x, w.y) for w in world.map.warps}
    marks = {}
    for o in objects:
        if o.get("taken") is True:
            continue                                                           # a taken item or gift is gone
        if o["kind"] == "trainer":
            c = "B" if o.get("beaten") is True else "T"                       # unknown counts as unbeaten
        else:
            c = {"item": "I", "unknown": "U"}.get(o["kind"], "O")
        marks[tuple(o["at"])] = c if o["live"] else c.lower()
    marks[tuple(at)] = "@"
    rows = []
    for y in range(at[1] - half_h, at[1] + half_h + 1):
        row = ""
        for x in range(at[0] - half_w, at[0] + half_w + 1):
            c = marks.get((x, y)) or _terrain(world, x, y, warps)
            row += "!" if c == "." and (x, y) in sight else c      # never hides grass, a ledge or an object
        rows.append(row)
    return rows
