"""Rotating-gate rooms (turnstile gates that turn when the player pushes an arm), judged from
extracted/rotating_gates.json as the engine judges them (expansion 1.9.3 src/rotating_gate.c, the move rule in that
file's `tables.basis`): a gate's pivot is the top-left corner of its tile and its arms lie on the grid lines through it,
so an arm blocks a crossing of a tile edge, never a tile. A move is judged by its destination tile and direction: the
gates in config order, the first one whose push entry there names an arm it has decides; it turns when no tile its arms
sweep has map collision (no objects, no other gates, no elevation), else the move is blocked."""
from __future__ import annotations

GATE_STATES = 2_000_000         # plan_path's bound on (tile, elevation, surf, orientations) states in a gate room
PUSH_INDEX = {"down": 0, "up": 1, "left": 2, "right": 3}     # push[dir - 1]: DIR_SOUTH 1, NORTH 2, WEST 3, EAST 4


class GateSearchLimit(Exception):
    """plan_path passed GATE_STATES states in a gate room without reaching the goal."""


class GateRoom:
    """One map's puzzle (`puzzles["g.n"]` with `gates`) and the shared `tables`."""

    def __init__(self, puzzle: dict, tables: dict):
        self.gates = [(g["at"][0], g["at"][1], g["shape"]) for g in puzzle["gates"]]
        self.var = puzzle["orientation_vars"]["var"]
        self.push, self.layout = tables["push"], tables["arm_layout"]
        self.swept = {1: tables["swept_acw"], 2: tables["swept_cw"]}     # rotation 1 anticlockwise, 2 clockwise

    def orient_from_vars(self, var) -> tuple[int, ...] | None:
        """The orientations now: gate k is the low byte of var(base + k // 2) when k is even, the high byte when odd.
        None when any of them is unread or above 3."""
        out = []
        for k in range(len(self.gates)):
            v = var(self.var + k // 2)
            if v is None or (v >> 8 * (k % 2)) & 0xFF > 3:
                return None
            out.append((v >> 8 * (k % 2)) & 0xFF)
        return tuple(out)

    def move_effect(self, dest: tuple[int, int], direction: str, orient: tuple, solid) -> tuple[int, tuple | None] | None:
        """For a step `direction` into `dest` that normal collision allows: None when no gate has an arm across it;
        (k, None) when gate k's arm blocks it (the arm can not turn); (k, orientations after) when gate k turns.
        `solid(x, y)`: the map collision there is not 0."""
        for k, (gx, gy, shape) in enumerate(self.gates):
            bx, by = dest[0] - gx + 2, dest[1] - gy + 2
            if not (0 <= bx <= 3 and 0 <= by <= 3):
                continue
            info = self.push[PUSH_INDEX[direction]][by * 4 + bx]
            if info == 0xFF:
                continue
            arm, long, rot, o = (info & 0xF) >> 1, info & 1, info >> 4, orient[k]
            if not self.layout[shape][((arm - o) % 4) * 2 + long]:
                continue
            if rot not in self.swept:
                return k, None
            sw = self.swept[rot]
            for i in range(4):
                for j in range(2):
                    if self.layout[shape][2 * i + j] and solid(gx + sw[2 * ((o + i) % 4) + j][0],
                                                                gy + sw[2 * ((o + i) % 4) + j][1]):
                        return k, None
            return k, (*orient[:k], (o + 1) % 4 if rot == 2 else (o + 3) % 4, *orient[k + 1:])
        return None

    def arm_tiles(self, orient: tuple) -> dict[tuple[int, int], str]:
        """{tile: mark} for drawing: "=" an arm on the tile's top edge, "|" on its left edge, "+" both."""
        edges: dict[tuple[int, int], set] = {}
        for (gx, gy, shape), o in zip(self.gates, orient):
            for a in range(4):
                for j in range(2):
                    if self.layout[shape][((a - o) % 4) * 2 + j]:
                        tile, edge = {0: ((gx, gy - 1 - j), "|"), 1: ((gx + j, gy), "="), 2: ((gx, gy + j), "|"),
                                      3: ((gx - 1 - j, gy), "=")}[a]
                        edges.setdefault(tile, set()).add(edge)
        return {t: "+" if len(e) == 2 else e.pop() for t, e in edges.items()}

    def turns(self, before: tuple, after: tuple) -> list[dict]:
        """The gates whose orientation (0..3 = 0/90/180/270 degrees) differs, as {gate, at, from, to}."""
        return [{"gate": k, "at": [self.gates[k][0], self.gates[k][1]], "from": a, "to": b}
                for k, (a, b) in enumerate(zip(before, after)) if a != b]


def solid(world):
    """`move_effect`'s collision test on a World: outside the backup grid is the border (always solid)."""
    return lambda x, y: not world.in_bounds(x, y) or world.tile(x, y)[1] != 0
