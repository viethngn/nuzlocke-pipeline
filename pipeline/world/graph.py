"""Cross-map world graph built from the ROM: walkable regions as nodes, and warps, map
connections and gates (surf, waterfall, ledges, field-move obstacles, flag-gated objects)
as edges.

Tile rules are the navigator's (`enter_elevation`, `ledge_landing`) and behaviours.py's;
nothing is re-tabulated here. Regions are flood fills over one map's own tiles with the
gate cells (obstacle objects, flagged objects, waterfall tiles) removed; a gate edge joins
the regions on either side of a cluster of gate cells. Story events the map data cannot
show (boats, scripted blockers without a flag) are not invented.

An object that never moves (navigator.STILL_TYPES) with no hide flag is solid (in no region), unless a script of
its map moves or removes it (`moved_objects`). An item ball with a flag is the gate `item_ball:<flag>` (picking it up opens it).

Nodes   {id, map, tiles_count, kind: land|water, sample_tile}
Edges   {from, to, kind: warp|connection|gate|script_warp, gate: null|surf|cut|rock_smash|strength|whirlpool|
         waterfall|dive|ledge|slope|mach|acro|flag_clear:<n>|item_ball:<n>|item:<id>, at: [x, y], map}   (map = the `from` node's map)
`mach`: cracked floors and muddy slopes (the Mach Bike at full speed); `acro`: Acro Bike tiles. Graphs extracted before
D-207 carry `bike` for both (read as closed).
`item:<id>`: step triggers that push the player back unless the bag holds item <id> (triggers.py).
`script_warp` edges (a `warp`-family script command; gate "story") are one way: the script's
source region to the destination warp's region; `checks` {items, flags} = the script's checkitem / checkflag ids. `gate: null` on a `gate` edge is the free step from water onto land.
A ride (a script that hides the player on its map and shows him on another: a boat over connected water, no warp) is a
`script_warp` "story" edge too, to the destination map's biggest land region (`script_warps` entries with `ride: True`;
the edge carries `ride: true`).
A ride from an object's script whose template has a hide flag carries `hide_flag`: the way exists only while that
object is shown (the flag clear). A ride whose script runs only while a game variable holds a value, or compares one,
carries `var_gated: true` (its condition is not read).
A ride whose destination game code picks (a cable car: the script sets a variable and calls a special) is in no script:
it comes from the per-ROM file `roms/<rom-id>/extra_edges.json` (extra_edges), a `script_warp` "story" edge with
`ride: true`, `via` and `extra: true` from the region of its `at` to the region of its `dest_at`.
A bg event whose script warps after a prompt (a door that asks "go through?") is a `script_warp` with gate "prompt_door"
from the region beside its tile, `needs` = the checks passed before the prompt (prompt_warps); a template warp on its
tile is dropped. Field-move gate edges (cut, rock_smash, strength) carry `obstacle` [x, y], the object's own cell, and
`at` is the tile it is faced from (_obstacle_cell). A strength edge has `pushes` when that many pushes straight on from
`at` open the way (_pushes); without it the boulder only stands in the way. A `waterfall` edge from above to below carries `down`
(no Waterfall needed: it carries a surfer down). A `whirlpool` edge carries `obstacle` and `land` [x, y], the water tile
past the pool where its script sets the surfer down; the pool itself is solid.
"""
from __future__ import annotations

from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field

from pipeline.exec.navigator import _DIRS, STILL_TYPES, enter_elevation, ledge_landing, stairs_landing
from pipeline.rom.extract.script import decode_at, cmds_for, walk
from pipeline.rom.tables import _addr
from pipeline.state.reader import MAP_OFFSET
from pipeline.world import behaviors as B
from pipeline.world.mapdata import MAP_TYPE_UNDERWATER, MapData, decode_map_header, map_format, read_grid
from pipeline.world.rom_image import ROM_BASE, RomImage
from pipeline.world.world import World

WARP_ID_NONE = 0xFF
DYNAMIC_MAP = 0x7F                      # MAP_DYNAMIC: group and number 127 (destination set by script)
GATE_BY_MOVE = {"Cut": "cut", "Rock Smash": "rock_smash", "Strength": "strength", "Whirlpool": "whirlpool"}
LOCALID_PLAYER, MOVEMENT_END = 0xFF, 0xFE
# When one cluster of gate cells mixes gates, the edge carries the most demanding one (`gate`), and the others in `also`
# when its obstacle cell does not open straight onto the far side.
GATE_PRIORITY = ("acro", "mach", "strength", "rock_smash", "cut", "waterfall", "flag_clear", "item_ball", "item")
_BLOCKED_TILE = 1 << 10                      # collision bit: the border around the map is solid
_OPP = {"north": "south", "south": "north", "east": "west", "west": "east"}
_DELTA = {b: (dx, dy) for dx, dy, b in _DIRS.values()}
OBJ_ELEVATION, EV_ELEVATION, CO_VAR, CO_VALUE = 8, 4, 6, 8   # object template; coord / bg event
# The version of the rules that split a map into regions (node ids). Bump it when such a rule changes: a stored graph
# with an older number has node ids the live regions no longer match (travel refuses it, world_graph_stale).
REGION_RULES = 8         # 5: muddy slopes and Acro Bike tiles are no region floor (one-way `slope` edges)
                         # 6: an underwater map is one floor kind (land and water tiles are one region)
                         # 7: a cracked floor's hole is no region floor (it drops you; falls are not edges)
                         # 8: land regions per level: a 15 tile keeps the elevation one came with (a bridge, D-337)
SIDE_STEP = {"north": (0, -1), "south": (0, 1), "west": (-1, 0), "east": (1, 0)}


# -- data ---------------------------------------------------------------------------------

@dataclass
class MapSource:
    key: str                                  # "group.num"
    md: MapData
    grid: list[int]                           # width*height u16 (metatile | coll<<10 | elev<<12)
    name: str = ""


@dataclass
class Graph:
    nodes: list[dict] = field(default_factory=list)
    edges: list[dict] = field(default_factory=list)
    dropped: list[dict] = field(default_factory=list)      # {map, kind, reason, at, detail}
    notes: dict = field(default_factory=dict)              # counters from the build

    def to_json(self) -> dict:
        return {"nodes": self.nodes, "edges": self.edges, "dropped": self.dropped, "notes": self.notes}

    @classmethod
    def from_json(cls, data: dict) -> "Graph":
        return cls(nodes=list(data["nodes"]), edges=list(data["edges"]),
                   dropped=list(data.get("dropped", [])), notes=dict(data.get("notes", {})))

    def stats(self) -> dict:
        kinds = Counter(e["kind"] for e in self.edges)
        gates = Counter("free (water to land)" if e["gate"] is None else e["gate"].split(":")[0]
                        for e in self.edges if e["kind"] == "gate")
        return {"nodes": len(self.nodes), "nodes land": sum(n["kind"] == "land" for n in self.nodes),
                "nodes water": sum(n["kind"] == "water" for n in self.nodes),
                "edges": len(self.edges), **{f"edges {k}": v for k, v in sorted(kinds.items())},
                **{f"gate {k}": v for k, v in sorted(gates.items())},
                "dropped": len(self.dropped)}


# -- obstacle scripts ----------------------------------------------------------------------

def _hm_and_move_names(rom: RomImage, profile):
    """(TM/HM item id -> move name, from the ROM's item table; move id -> move name)."""
    from pipeline.rom.extract.items import tm_moves
    from pipeline.rom.tables import RomTables
    tables = RomTables(rom, profile)
    return {i: tables.move(m).name for i, m in tm_moves(rom, tables).items()}, lambda m: tables.move(m).name


def _carries_player(rom: RomImage, w) -> bool:
    """The walked script moves the player one way per facing (four applymovement of the player, each one action repeated
    the same number of times): a whirlpool he passes over."""
    runs = set()
    for c in w.cmds:
        if c.name != "applymovement" or c.args[0] != LOCALID_PLAYER:
            continue
        run = rom.bytes_at(c.args[1], 16).split(bytes([MOVEMENT_END]))[0]
        if not 0 < len(run) < 16 or len(set(run)) != 1:
            return False
        runs.add(run)
    return len(runs) == 4 and len({len(run) for run in runs}) == 1


def obstacle_script_map(rom: RomImage, profile, counts: Counter) -> tuple[dict[int, str], dict]:
    """{script address: gate} for the shared field-move object scripts, and the evidence. `counts`: object script ->
    number of object events using it.

    A script qualifies when it is used by at least two object events and, walked, checks exactly one badge flag
    (`checkflag` of one of scan.badge_flags), names exactly one field move (Cut, Rock Smash or Strength) by
    `checkitem` of its TM/HM item and/or `checkpartymove`, and sets a field-effect argument. Its badge is the one its
    own flag stands for (the evidence's `badge`; field_moves.find_field_moves reads it); `check` is which test it makes.
    A whirlpool's script names no move: one that checks a badge flag alone and carries the player over (_carries_player)
    is Whirlpool's in a ROM whose HMs teach that move (`check` None).
    """
    from pipeline.rom.extract.scan import badge_flags

    badge_of = {f: i + 1 for i, f in enumerate(badge_flags(profile))}
    cmds = cmds_for(profile)
    std = _addr(profile.rom_tables["std_scripts"]["addr"]) if "std_scripts" in profile.rom_tables else None
    hm, move_name = _hm_and_move_names(rom, profile)
    found: dict[int, str] = {}
    evidence: dict = {"scripts": []}
    for sc, n in counts.most_common():
        if n < 2:
            break
        w = walk(rom, sc, cmds, std)
        flags = {c.args[0] for c in w.cmds if c.name == "checkflag" and c.args[0] in badge_of}
        # another flag the script requires (`goto_if_unset`: checkflag, then goto_if FALSE), e.g. H&S's received-HM flag;
        # a `goto_if_set` bypass (FLAG_SYS_USE_STRENGTH) is not a requirement
        at = {c.addr: c for c in w.cmds}
        other = sorted({c.args[0] for c in w.cmds if c.name == "checkflag" and c.args[0] not in badge_of
                        and (nx := at.get(c.addr + c.length)) is not None and nx.name == "goto_if" and nx.args[0] == 0})
        items = {c.args[0]: hm[c.args[0]] for c in w.cmds if c.name == "checkitem" and c.args[0] in hm}
        knows = {move_name(c.args[0]) for c in w.cmds if c.name == "checkpartymove"}
        moves = set(items.values()) | knows
        pool = not moves and len(flags) == 1 and _carries_player(rom, w)
        if pool:
            moves = {m for m in hm.values() if m.casefold() == "whirlpool"}
        if len(flags) != 1 or len(moves) != 1 or not (pool or any(c.name == "setfieldeffectargument" for c in w.cmds)):
            continue
        (flag,), (move,) = flags, moves
        # the ROM's move names may be upper case (vanilla "CUT"): matched case-blind, kept under our name
        move = next((m for m in GATE_BY_MOVE if m.casefold() == move.casefold()), move)
        if move not in GATE_BY_MOVE:
            continue
        found[sc] = GATE_BY_MOVE[move]
        evidence["scripts"].append({"script": f"0x{sc:08X}", "gate": GATE_BY_MOVE[move], "objects": n,
                                    "badge_flag": f"0x{flag:03X}", "badge": badge_of[flag], "move": move,
                                    "check": "+".join(k for k, v in (("checkitem", items), ("checkpartymove", knows)) if v) or None,
                                    **({"hm_item": next(iter(items))} if items else {}),
                                    **({"other_flags": [f"0x{f:03X}" for f in other]} if other else {})})
    return found, evidence


def _item_ball_scripts(rom: RomImage, profile, scripts: set[int]) -> set[int]:
    """Object scripts that start with the shared item-ball native or `finditem` itself (setorcopyvar 0x8000 item,
    setorcopyvar 0x8001 amount, callstd STD_FIND_ITEM): picking the ball up sets its flag, so such an object is not a
    blocker the story removes."""
    from pipeline.rom.extract.scan import STD_FIND_ITEM, VAR_AMOUNT, VAR_ITEM
    t = profile.rom_tables.get("object_item_native")
    native = _addr(t["addr"]) if t else None
    cmds = cmds_for(profile)
    out = set()
    for sc in scripts:
        c = decode_at(rom, sc, cmds)
        if c is not None and c.name == "callnative" and c.args[0] == native:
            out.add(sc)
            continue
        for var in (VAR_ITEM, VAR_AMOUNT):
            if c is None or c.name != "setorcopyvar" or c.args[0] != var:
                break
            c = decode_at(rom, c.addr + c.length, cmds)
        else:
            if c is not None and c.name == "callstd" and c.args[0] == STD_FIND_ITEM:
                out.add(sc)
    return out


# -- per-map regions -----------------------------------------------------------------------

def _make_world(src: MapSource) -> World:
    md = src.md
    gw, gh = md.width + 2 * MAP_OFFSET + 1, md.height + 2 * MAP_OFFSET
    cells = [_BLOCKED_TILE] * (gw * gh)
    for y in range(md.height):
        row = (y + MAP_OFFSET) * gw + MAP_OFFSET
        cells[row:row + md.width] = src.grid[y * md.width:(y + 1) * md.width]
    return World(map_group=0, map_num=0, width=md.width, height=md.height, grid=cells, map=md)


def _gate_cells(src: MapSource, obstacles: dict[int, str], balls: set[int],
                moved, triggers=()) -> tuple[dict[tuple[int, int], str], set[tuple[int, int]]]:
    """(tiles walkable only through a gate: obstacle / flagged objects / item balls, waterfalls and step triggers that
    push the player back unless he carries an item, solid tiles: objects that never move, have no hide flag and no script
    of this map moves). `moved`: local ids of this map's moved objects; `triggers`: [[x, y, elevation, item]]
    (triggers.trigger_gates), a gate `item:<id>` where the trigger fires at the tile's elevation (event elevation 0: any)."""
    md = src.md
    cells: dict[tuple[int, int], str] = {}
    solid: set[tuple[int, int]] = set()
    warp_tiles = {(w.x, w.y) for w in md.warps}      # an object on a door is decoration, not a blocker
    for o in md.objects:
        if not (0 <= o.x < md.width and 0 <= o.y < md.height) or (o.x, o.y) in warp_tiles:
            continue
        if obstacles.get(o.script) == "whirlpool":
            solid.add((o.x, o.y))       # passed over in one go, never stood on: its edges are built apart
        elif o.script in obstacles:
            cells[(o.x, o.y)] = obstacles[o.script]
        elif o.flag_id and (o.x, o.y) not in cells:
            cells[(o.x, o.y)] = f"{'item_ball' if o.script in balls else 'flag_clear'}:{o.flag_id}"
        elif not o.flag_id and o.movement_type in STILL_TYPES and o.local_id not in moved:
            solid.add((o.x, o.y))
    for y in range(md.height):
        for x in range(md.width):
            v = src.grid[y * md.width + x]
            if (v >> 10) & 3 == 0 and md.behavior(v & 0x3FF) == B.MB_WATERFALL and (x, y) not in cells:
                cells[(x, y)] = "waterfall"
    def el(x, y):
        return src.grid[y * md.width + x] >> 12 & 0xF

    for x, y, elev, item in triggers:
        if not (0 <= x < md.width and 0 <= y < md.height) or (x, y) in cells:
            continue
        # a coord event compares the player's last elevation other than 0 and 15 (PlayerGetElevation): on a 0 or 15
        # tile that is the one he came with. shortcut: only a walkable neighbour's elevation is looked at, not a run of
        # 0 / 15 tiles before it; follow the run if a ROM gates a trigger reached that way
        came = {el(x + dx, y + dy) for dx, dy, _b in _DIRS.values()
                if 0 <= x + dx < md.width and 0 <= y + dy < md.height
                and not src.grid[(y + dy) * md.width + x + dx] >> 10 & 3} if el(x, y) in (0, 15) else set()
        if elev in (0, el(x, y)) or elev in came:
            cells[(x, y)] = f"item:{item}"
    return cells, solid - set(cells)


class Labels(dict):
    """{(x, y): region}; `levels` {(x, y): {carried elevation: region}} for each elevation-15 land tile: the game keeps
    the elevation one came with there (enter_elevation), so a bridge tile may sit in two regions (the value: the lowest)."""

    def __init__(self) -> None:
        super().__init__()
        self.levels: dict[tuple[int, int], dict[int, int]] = {}


# the helpers take any {(x, y): region} (a plain dict has no levels)
def regions_of(label: dict, t) -> set[int]:
    lv = getattr(label, "levels", {}).get(t)
    return set(lv.values()) if lv else {label[t]} if t in label else set()


def region_at(label: dict, t, elev) -> int | None:
    """The region of a player on t at elevation `elev` (a tile not on two levels: its one region)."""
    return getattr(label, "levels", {}).get(t, {}).get(elev, label.get(t))


def label_states(label: dict):
    """(tile, carried elevation or None, region) for every state."""
    levels = getattr(label, "levels", {})
    for t, i in label.items():
        yield from ((t, e, j) for e, j in levels[t].items()) if t in levels else ((t, None, i),)


class _Regions:
    """The regions of one map: label per tile (-1 = none), and a record per region."""

    def __init__(self, src: MapSource, obstacles: dict[int, str], balls: set[int], moved=(), triggers=()):
        self.src = src
        md = src.md
        self.world = _make_world(src)
        self.w, self.h = md.width, md.height
        self.gates, self.solid = _gate_cells(src, obstacles, balls, moved, triggers)
        for y in range(self.h):         # a bike crosses these: a muddy slope up or a cracked floor on the Mach Bike
            for x in range(self.w):     # (`mach`, D-207), Acro Bike tiles (`acro`, not ridden)
                v = src.grid[y * self.w + x]
                mb = md.behavior(v & 0x3FF)
                if not (v >> 10) & 3 and (x, y) not in self.gates and (mb in (B.MB_MUDDY_SLOPE, B.MB_CRACKED_FLOOR)
                                                                         or mb in B.ACRO_BIKE_ONLY):
                    self.gates[(x, y)] = "acro" if mb in B.ACRO_BIKE_ONLY else "mach"
        self.kind: dict[tuple[int, int], str] = {}
        self.under = under = md.map_type == MAP_TYPE_UNDERWATER     # one swims over floor and water alike there
        for y in range(self.h):
            for x in range(self.w):
                if (x, y) in self.gates or (x, y) in self.solid:
                    continue
                v = src.grid[y * self.w + x]
                if (v >> 10) & 3:
                    continue
                mb = md.behavior(v & 0x3FF)
                if B.is_water(mb) and not under:
                    self.kind[(x, y)] = "water"
                elif B.jump_dir(mb) is None and mb not in (B.MB_MUDDY_SLOPE, B.MB_CRACKED_FLOOR_HOLE) \
                        and mb not in B.ACRO_BIKE_ONLY:
                    self.kind[(x, y)] = "land"      # never on an Acro Bike tile or a hole, nor staying on a slope
        self.label = Labels()
        self.regions: list[dict] = []
        self._flood()
        self._float()
        self._attach_warp_tiles()

    def beh(self, x: int, y: int) -> int:
        return self.world.behavior(x, y)

    def step_ok(self, t: tuple[int, int], d: str) -> bool:
        """A surfer on t may move `d`: off a current only its way (ForcedMovement), unless that push is blocked."""
        cd = B.current_dir(self.beh(*t))
        if cd is None or cd == d:
            return True
        dx, dy = SIDE_STEP[cd]
        n = (t[0] + dx, t[1] + dy)
        pushed = (self.kind.get(n) == "water" or not (0 <= n[0] < self.w and 0 <= n[1] < self.h)
                  or (self.kind.get(n) == "land" and self.world.tile(*n)[2] == 3))     # pushed ashore: CanStopSurfing
        return not pushed or B.directionally_blocked(self.beh(*t), self.beh(*n), cd)

    def _flood(self) -> None:
        # union-find over states (tile, elevation carried there: enter_elevation; -1 on water). A 15 tile keeps the
        # elevation one came with, so a bridge tile sits in the region of each level that reaches it.
        el = lambda t: self.world.tile(*t)[2]       # noqa: E731
        parent: dict = {}

        def find(s):
            while parent[s] != s:
                parent[s] = parent[parent[s]]
                s = parent[s]
            return s

        def visit(todo):
            for st in todo:
                parent.setdefault(st, st)
            while todo:
                st = todo.pop()
                t, e = st
                for dx, dy, bname in _DIRS.values():
                    b = (t[0] + dx, t[1] + dy)
                    stairs = None if e == -1 else stairs_landing(self.world, *t, dx, dy, bname, e)
                    if stairs is not None:      # a diagonal step on sideways stairs: lands off the tile pressed to
                        if stairs is False or self.kind.get(stairs[:2]) != "land":
                            continue
                        b, nb = stairs[:2], (stairs[:2], stairs[2])
                    elif self.kind.get(b) != self.kind[t] or B.directionally_blocked(self.beh(*t), self.beh(*b), bname):
                        continue
                    elif e == -1:     # water: a one-way current step is no link (it becomes a `current` gate edge)
                        if not (self.step_ok(t, bname) and self.step_ok(b, _OPP[bname])):
                            continue
                        nb = (b, -1)
                    else:
                        ne = enter_elevation(self.world, b[0], b[1], e)
                        if ne is None:
                            continue
                        nb = (b, ne)
                    if nb not in parent:
                        parent[nb] = nb
                        todo.append(nb)
                    ra, rb = find(st), find(nb)
                    if ra != rb:
                        parent[rb] = ra

        visit([(t, -1 if k == "water" else el(t)) for t, k in self.kind.items() if k == "water" or el(t) != 15])
        reached = {t for t, _e in parent}
        visit([(t, 0) for t, k in self.kind.items() if k == "land" and t not in reached])    # only 15 tiles there
        by_tile: dict = defaultdict(list)
        for t, e in parent:
            by_tile[t].append(e)
        ids: dict = {}
        for y in range(self.h):
            for x in range(self.w):
                t = (x, y)
                if t not in by_tile:
                    continue
                lv = {}
                for e in sorted(by_tile[t]):
                    root = find((t, e))
                    if root not in ids:
                        ids[root] = len(self.regions)
                        self.regions.append({"kind": self.kind[t], "tiles": 0, "sample": [x, y]})
                    lv[e] = ids[root]
                self.label[t] = min(lv.values())
                if self.kind[t] == "land" and el(t) == 15:
                    self.label.levels[t] = lv
                for i in set(lv.values()):
                    self.regions[i]["tiles"] += 1

    def _float(self) -> None:
        """A region of plain tiles all at the water's elevation (1) beside water, with no warp on it, is surfed over (the
        foam below a waterfall): a surfer gets off only on a mismatch onto elevation 3 (CanStopSurfing), and no walker
        gets to it. Its kind becomes water; the region numbers stay as they are."""
        tiles: dict[int, list] = defaultdict(list)
        for t, _e, i in label_states(self.label):
            if self.regions[i]["kind"] == "land":
                tiles[i].append(t)
        doors = {(w.x, w.y) for w in self.src.md.warps}
        wet = {t for t, k in self.kind.items() if k == "water" and self.world.tile(*t)[2] == 1}
        for i, ts in tiles.items():
            if all(self.world.tile(*t)[2] == 1 and t not in doors for t in ts) \
                    and any((x + dx, y + dy) in wet for x, y in ts for dx, dy, _b in _DIRS.values()):
                self.regions[i]["kind"] = "water"
                self.kind |= dict.fromkeys(ts, "water")

    def states(self, t) -> list[tuple[int, int]]:
        """(elevation carried on tile t, region) per state of t."""
        lv = self.label.levels.get(t)
        return sorted(lv.items()) if lv else [(self.world.tile(*t)[2], self.label[t])] if t in self.label else []

    def _attach_warp_tiles(self) -> None:
        """A warp tile with its collision bit set is a leaf of the region of the tile below it (an animated door opens
        only to a player walking up into it: field_control_avatar.c TryDoorWarp; the tile above may be a walkable roof),
        else of the first adjacent region (or its own region when only gate cells touch it); it never joins regions
        together."""
        for w in self.src.md.warps:
            t = (w.x, w.y)
            if t in self.label or t in self.gates or not (0 <= w.x < self.w and 0 <= w.y < self.h):
                continue
            nb = [self.label[(w.x + dx, w.y + dy)] for dx, dy, _b in sorted(_DIRS.values(), key=lambda v: v[2] != "south")
                  if (w.x + dx, w.y + dy) in self.label]
            if nb:
                self.label[t] = nb[0]
                self.regions[nb[0]]["tiles"] += 1
            else:
                self.label[t] = len(self.regions)
                self.regions.append({"kind": "land", "tiles": 1, "sample": [w.x, w.y]})

    def node_id(self, idx: int) -> str:
        return f"{self.src.key}:{idx}"

    def dive_tiles(self) -> list[tuple[tuple[int, int], int]]:
        """(tile, region) the player dives from (a diveable tile) or, on an underwater map, emerges from (any tile but a
        no-surfacing one): TrySetDiveWarp, which never looks at the tile it lands on."""
        return [(t, li) for t, li in sorted(self.label.items(), key=lambda kv: (kv[0][1], kv[0][0]))
                if (self.beh(*t) not in B.UNABLE_TO_EMERGE if self.under else self.beh(*t) in B.DIVEABLE)]

    def dive_way(self) -> str:
        """The connection direction a dive here takes (SetDiveWarpEmerge underwater, else SetDiveWarpDive)."""
        return "emerge" if self.under else "dive"


def _dismount_over_bridge(r: "_Regions", start: tuple[int, int], li: int, ends: tuple[int, ...] = (0, 3)) -> bool:
    """A surfer stepping from the water onto an elevation-15 tile (a bridge) stays surfing at the water's elevation, so he
    reaches the land region only if, over its 15 tiles, he meets elevation-3 land (CanStopSurfing lets him off there) or a
    0 tile (it resets his elevation). Else the region (e.g. a bridge end at 4) is not reached from this tile.
    With ends=(3,) it answers the walker's side: a 15 tile keeps the elevation he came with, so Surf is offered from it
    only if its run of 15 tiles touches elevation-3 land."""
    seen, todo = {start}, [start]
    while todo:
        x, y = todo.pop()
        for dx, dy, _ in _DIRS.values():
            t = (x + dx, y + dy)
            if t in seen or li not in regions_of(r.label, t):
                continue
            elev = r.world.tile(*t)[2]
            if elev in ends:
                return True
            if elev == 15:
                seen.add(t)
                todo.append(t)
    return False


def _cuts(r, cluster, starts, goals, gate) -> bool:
    """Whether the cluster's cells of `gate` stand on every way from `starts` to `goals` through the cluster.
    shortcut: each gate is judged alone, so two side-by-side gates that are each one way round carry neither;
    judge them together if a ROM shows such a pair."""
    open_ = {t for t in cluster if r.gates[t] != gate and r.world.tile(*t)[1] == 0}
    queue = deque(t for t in starts if t in open_)
    seen = set(queue)
    while queue:
        t = queue.popleft()
        if t in goals:
            return False
        for dx, dy, _b in _DIRS.values():
            n = (t[0] + dx, t[1] + dy)
            if n in open_ and n not in seen:
                seen.add(n)
                queue.append(n)
    return True


def _pushes(r: "_Regions", cell, frm, lb: int) -> int | None:
    """How many pushes of the boulder on `cell`, straight on from `frm`, open the way to region `lb`; None when it jams
    first. Every other object stands at its starting place."""
    dx, dy = cell[0] - frm[0], cell[1] - frm[1]
    level, me, k = r.world.tile(*cell)[2], cell, 0
    while True:     # TryPushBoulder: the tile past it must be free and of its elevation; the player follows onto its own
        past, k = (me[0] + dx, me[1] + dy), k + 1
        if r.kind.get(past) != "land" or (level and r.world.tile(*past)[2] not in (0, 15, level)):
            return None
        if k > 1 and lb in regions_of(r.label, me):
            return k
        for ex, ey, bname in _DIRS.values():
            n = (me[0] + ex, me[1] + ey)
            if n != past and n in r.label and lb in regions_of(r.label, n) \
                    and not B.directionally_blocked(r.beh(*me), r.beh(*n), bname):
                return k
        me = past


def _obstacle_cell(r: "_Regions", cluster, gate: str, la: int, lb: int, at):
    """(the obstacle cell, the tile of region `la` to face it from) for a field-move gate edge la -> lb, or None.
    Candidates: the cluster's cells holding that gate with a walkable tile of `la` beside them. Rule: one that also has a
    tile of `lb` beside it first (its far side is reached without passing another gated or flagged cell), then the
    nearest to `at` (Manhattan), then the one in `at`'s row or column, then the lowest (y, x). A boulder that a push from
    a tile of `la` gets out of the way goes before all, faced from that tile."""
    cands = []
    for t in cluster:
        if r.gates[t] != gate or r.world.tile(*t)[1] != 0:
            continue
        near: dict[int, tuple[int, int]] = {}
        opens = False
        for dx, dy, bname in _DIRS.values():
            n = (t[0] + dx, t[1] + dy)
            if n in r.label and n not in r.gates and not B.directionally_blocked(r.beh(*n), r.beh(*t), _OPP[bname]):
                for li in sorted(regions_of(r.label, n)):
                    near.setdefault(li, n)
                    if gate == "strength" and li == la and not opens and _pushes(r, t, n, lb):
                        near[la], opens = n, True
        if la in near:
            d = abs(t[0] - at[0]) + abs(t[1] - at[1])
            cands.append(((not opens, lb not in near, d, t[0] != at[0] and t[1] != at[1], t[1], t[0]), t, near[la]))
    return min(cands)[1:] if cands else None


def map_regions(src: MapSource, obstacles: dict[int, str] | None = None, balls: set[int] | None = None,
                moved: dict | None = None, triggers: dict | None = None):
    """Public view of a map's regions: (label per (x, y), node-id function). For live lookups. `moved`: the graph's
    notes["objects moved by scripts"] ({map key: [local id]}) and `triggers` its notes["step trigger gates"], so the
    regions match the graph's."""
    r = _Regions(src, obstacles or {}, balls or set(), (moved or {}).get(src.key, ()), (triggers or {}).get(src.key, ()))
    return r.label, r.node_id


# -- the graph -----------------------------------------------------------------------------

class _Edges:
    def __init__(self) -> None:
        self.seen: dict[tuple, dict] = {}

    def add(self, frm: str, to: str, kind: str, gate, at, map_key: str) -> tuple[dict, bool]:
        """The stored edge and whether it is new (a duplicate keeps the first one's `at`). Each door (warp, prompt door)
        is its own edge."""
        key = (frm, to, kind, gate) if kind != "warp" and gate != "prompt_door" else (frm, to, kind, gate, tuple(at))
        new = key not in self.seen
        if new:
            self.seen[key] = {"from": frm, "to": to, "kind": kind, "gate": gate,
                              "at": [int(at[0]), int(at[1])], "map": map_key}
        return self.seen[key], new


def build_graph_from_sources(sources: list[MapSource], obstacles: dict[int, str] | None = None,
                             ball_scripts: set[int] | None = None,
                             script_warps: list[dict] | None = None, moved: dict | None = None,
                             triggers: dict | None = None, retiled: dict | None = None,
                             extra: list[dict] | None = None, dive_warps: list[dict] | None = None) -> Graph:
    """`ball_scripts`: item-ball object scripts; `moved`: {map key: local ids a script of that map moves}; `triggers`:
    {map key: [[x, y, elevation, item]]} item-gated push-back step triggers; `retiled`: {map key: {(x, y)}} tiles a
    script of that map turns into a walk-on warp, {(x, y): condition} (retiled_tiles: None, [{flag, set}], "var" or
    {"var_when": ...}; a set means unconditional); `extra`: the per-ROM ride records (extra_edges); `dive_warps`: the
    setdivewarp records (dive_warps)."""
    obstacles = obstacles or {}
    balls = ball_scripts or set()
    moved = moved or {}
    triggers = triggers or {}
    by_key = {s.key: s for s in sources}
    regs = {s.key: _Regions(s, obstacles, balls, moved.get(s.key, ()), triggers.get(s.key, ())) for s in sources}
    g = Graph()
    edges = _Edges()
    dropped = g.dropped
    notes: Counter = Counter()

    def drop(map_key: str, kind: str, reason: str, at=None, detail: str = "") -> None:
        dropped.append({"map": map_key, "kind": kind, "reason": reason,
                        "at": list(at) if at is not None else None, "detail": detail})

    for s in sources:
        r = regs[s.key]
        notes["objects that never move (solid)"] += len(r.solid)
        notes["item balls (gate item_ball:<flag>)"] += sum(v.startswith("item_ball:") for v in r.gates.values())
        notes["step triggers turning back without an item (gate item:<id>)"] += sum(
            v.startswith("item:") for v in r.gates.values())
        for i, reg in enumerate(r.regions):
            g.nodes.append({"id": r.node_id(i), "map": s.key, "tiles_count": reg["tiles"],
                            "kind": reg["kind"], "sample_tile": reg["sample"]})

    for s in sources:
        r = regs[s.key]
        md = s.md
        nid = r.node_id

        # warps (a warp under a prompt door is not stepped on: the door's script is the way through)
        doors = {tuple(sw["at"]) for sw in script_warps or [] if sw.get("prompt_door") and sw["map"] == s.key
                 and sw["xy"] is not None}
        arrows = {(w.x, w.y): (B.arrow_warp_dir(r.beh(w.x, w.y)), w.dest_group, w.dest_num) for w in md.warps
                  if 0 <= w.x < md.width and 0 <= w.y < md.height and B.arrow_warp_dir(r.beh(w.x, w.y))}
        for w in md.warps:
            at = (w.x, w.y)
            a = arrows.get(at)
            if a and arrows.get((w.x - _DELTA[a[0]][0], w.y - _DELTA[a[0]][1])) == a:
                # doubled arrow warps: pressing the arrow on the front one fires it, so this one is never reached
                notes["arrow warps behind a same-way arrow warp to the same map (unreachable)"] += 1
                continue
            if at in doors:
                notes["warps under a prompt door (the door's edge replaces them)"] += 1
                continue
            if w.warp_id == WARP_ID_NONE or (w.dest_group, w.dest_num) == (DYNAMIC_MAP, DYNAMIC_MAP):
                notes["warps with a dynamic destination (warp id 0xFF or map 127.127)"] += 1
                continue
            late = (retiled or {}).get(s.key, {})
            cond = None
            if 0 <= w.x < md.width and 0 <= w.y < md.height and not B.fires_warp(r.beh(*at)):
                if at not in late:
                    # IsWarpMetatileBehavior: a step there takes no warp; it is only where another warp lands
                    notes["warp events on a tile that takes no warp (landing points only)"] += 1
                    continue
                cond = late.get(at) if isinstance(late, dict) else None
            dkey = f"{w.dest_group}.{w.dest_num}"
            dst = by_key.get(dkey)
            if dst is None:
                drop(s.key, "warp", "bad_warp_dest", at, f"no map {dkey}")
                continue
            if w.warp_id >= len(dst.md.warps):
                drop(s.key, "warp", "bad_warp_dest", at,
                     f"map {dkey} has {len(dst.md.warps)} warps, warp id {w.warp_id}")
                continue
            if at not in r.label:
                off = not (0 <= w.x < md.width and 0 <= w.y < md.height)
                drop(s.key, "warp", "warp tile off the map" if off else "warp tile in no region", at)
                continue
            dw = dst.md.warps[w.warp_id]
            di = regs[dkey].label.get((dw.x, dw.y))
            if di is None:
                drop(s.key, "warp", "destination warp tile in no region", at, f"{dkey} warp {w.warp_id}")
                continue
            e, _new = edges.add(nid(r.label[at]), regs[dkey].node_id(di), "warp", None, at, s.key)
            if cond == "var" or isinstance(cond, dict):
                e["var_gated"] = True       # a door only in a layout swapped in behind a game variable (not read)
                if isinstance(cond, dict):
                    e["var_when"] = cond["var_when"]
            elif cond:
                e["layout_flags"] = cond    # a door only while these checks hold (flags of a layout swap, trainers beaten)

        # connections (side tiles -> the neighbour's landing tile)
        for c in md.connections:
            dkey = f"{c.group}.{c.num}"
            dst = by_key.get(dkey)
            if c.direction in ("dive", "emerge"):
                if dst is None:
                    drop(s.key, "connection", "bad_connection_dest", None, f"no map {dkey}")
                    continue
                if c.direction != r.dive_way():
                    continue                    # never taken: underwater only emerges, elsewhere one only dives
                dr = regs[dkey]
                for (x, y), li in r.dive_tiles():
                    if (x, y) in dr.label:      # to the same (x, y), whatever its region kind
                        edges.add(nid(li), dr.node_id(dr.label[(x, y)]), "gate", "dive", (x, y), s.key)
                continue
            if c.direction not in _OPP:
                drop(s.key, "connection", "unknown_direction", None, c.direction)
                continue
            if dst is None:
                drop(s.key, "connection", "bad_connection_dest", None, f"no map {dkey}")
                continue
            dr = regs[dkey]
            dw, dh = dst.md.width, dst.md.height
            n_edges = 0
            if c.direction in ("north", "south"):
                cells = [((x, 0 if c.direction == "north" else s.md.height - 1),
                          (x - c.offset, dh - 1 if c.direction == "north" else 0))
                         for x in range(s.md.width)]
            else:
                cells = [((0 if c.direction == "west" else s.md.width - 1, y),
                          (dw - 1 if c.direction == "west" else 0, y - c.offset))
                         for y in range(s.md.height)]
            for a, b in sorted(cells, key=lambda ab: (ab[0][1], ab[0][0])):
                for e, la in r.states(a):       # the elevation carries over to the next map
                    lb = region_at(dr.label, b, e)
                    if lb is None or r.regions[la]["kind"] != dr.regions[lb]["kind"]:
                        continue
                    if r.kind.get(a) == "water" and not r.step_ok(a, c.direction):
                        continue                     # a current there pushes the surfer back
                    edges.add(nid(la), dr.node_id(lb), "connection", None, a, s.key)
                    n_edges += 1
            if not n_edges:
                notes["connections with no walkable edge tile pair"] += 1

        # currents: a one-way step between two water regions (riding a current) is a `current` gate edge; onto or off
        # tiles surfed over that are no water (_float) it is a plain step
        for (x, y), li in sorted(r.label.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            if r.kind.get((x, y)) != "water":
                continue
            for dx, dy, bname in _DIRS.values():
                b = (x + dx, y + dy)
                lb = r.label.get(b)
                if lb is not None and lb != li and r.kind.get(b) == "water" and r.step_ok((x, y), bname) \
                        and not B.directionally_blocked(r.beh(x, y), r.beh(*b), bname):
                    gate = "current" if B.is_water(r.beh(x, y)) and B.is_water(r.beh(*b)) else None
                    edges.add(nid(li), nid(lb), "gate", gate, (x, y), s.key)

        # whirlpools: faced from the water, the script carries the surfer straight over to the water past the pool
        pools = {(o.x, o.y) for o in md.objects if obstacles.get(o.script) == "whirlpool"}
        for x, y in sorted(pools, key=lambda t: (t[1], t[0])):
            for dx, dy, _b in _DIRS.values():
                a, land = (x - dx, y - dy), (x, y)
                while land in pools:
                    land = (land[0] + dx, land[1] + dy)
                if a not in pools and r.kind.get(a) == r.kind.get(land) == "water" and r.label[a] != r.label[land]:
                    e, new = edges.add(nid(r.label[a]), nid(r.label[land]), "gate", "whirlpool", a, s.key)
                    if new:
                        e |= {"obstacle": [x, y], "land": list(land)}

        # surf: shore tiles between land and water regions. The game offers Surf, and lets the surfer off, only at
        # player elevation 3 with a mismatch: elevation-3 land, or 15 that keeps it (IsPlayerFacingSurfableFishableWater,
        # CanStopSurfing). A 0 tile sets the elevation to 0, which never mismatches: no Surf from it, but a surfer
        # moves onto it (still surfing), e.g. an underwater warp hole.
        for (x, y), _e, li in sorted(label_states(r.label), key=lambda kv: (kv[0][1], kv[0][0], kv[2])):
            elev = r.world.tile(x, y)[2]
            if r.regions[li]["kind"] != "land" or elev not in (0, 3, 15):
                continue
            for dx, dy, bname in _DIRS.values():
                b = (x + dx, y + dy)
                lb = r.label.get(b)
                if lb is None or r.regions[lb]["kind"] != "water":
                    continue
                if B.directionally_blocked(r.beh(x, y), r.beh(*b), bname):
                    continue
                # fast water: "the current is too fast" to Surf onto (exp1152 field_control_avatar.c
                # GetInteractedWaterScript, EventScript_CurrentTooFast); a surfer may still move onto it
                if B.is_water(r.beh(*b)) and r.beh(*b) != B.MB_FAST_WATER and (elev == 3 or (elev == 15 and _dismount_over_bridge(r, (x, y), li, (3,)))):
                    edges.add(nid(li), nid(lb), "gate", "surf", (x, y), s.key)
                if r.step_ok(b, _OPP[bname]) and (elev != 15 or _dismount_over_bridge(r, (x, y), li)):
                    edges.add(nid(lb), nid(li), "gate", None, b, s.key)

        # ledges: one-way hops between regions
        for y in range(md.height):
            for x in range(md.width):
                if B.jump_dir(r.beh(x, y)) is None or (x, y) in r.gates or (x, y) in r.solid:
                    continue
                for dx, dy, bname in _DIRS.values():
                    a = (x - dx, y - dy)
                    if B.jump_dir(r.beh(x, y)) != bname:
                        continue
                    for e, la in r.states(a):
                        if r.regions[la]["kind"] != "land":
                            continue
                        land = ledge_landing(r.world, x, y, dx, dy, bname, e)
                        if land is None:
                            continue
                        lb = region_at(r.label, (land[0], land[1]), land[2])
                        if lb is None or lb == la:
                            notes["ledge hops inside one region"] += 1
                            continue
                        edges.add(nid(la), nid(lb), "gate", "ledge", a, s.key)

        # muddy slopes: stepped onto from any side but its foot, one slides a walker south to the first other tile (one
        # way, a `slope` edge; up only on the Mach Bike at full speed: its `mach` gate).
        # shortcut: elevations along the slide are not checked; check them if a ROM puts a slope across a level change
        for y in range(md.height):
            for x in range(md.width):
                if r.beh(x, y) != B.MB_MUDDY_SLOPE or r.gates.get((x, y), "mach") != "mach" or r.world.tile(x, y)[1]:
                    continue
                foot = (x, y + 1)
                while foot[1] < md.height and r.beh(*foot) == B.MB_MUDDY_SLOPE:
                    foot = (x, foot[1] + 1)
                lb = r.label.get(foot)
                if lb is None or r.regions[lb]["kind"] != "land":
                    continue
                for dx, dy, bname in _DIRS.values():
                    a = (x - dx, y - dy)
                    la = r.label.get(a)
                    if bname == "north" or la is None or la == lb or r.regions[la]["kind"] != "land" \
                            or B.directionally_blocked(r.beh(*a), r.beh(x, y), bname):
                        continue
                    edges.add(nid(la), nid(lb), "gate", "slope", a, s.key)

        # gate-cell clusters join the regions around them
        seen: set[tuple[int, int]] = set()
        for start in sorted(r.gates, key=lambda t: (t[1], t[0])):
            if start in seen:
                continue
            cluster, queue = [], deque([start])
            seen.add(start)
            while queue:
                t = queue.popleft()
                cluster.append(t)
                for dx, dy, _b in _DIRS.values():
                    n = (t[0] + dx, t[1] + dy)
                    if n in r.gates and n not in seen:
                        seen.add(n)
                        queue.append(n)
            kinds = {r.gates[t].split(":")[0] for t in cluster}
            gate_name = next(p for p in GATE_PRIORITY if p in kinds)
            if len(kinds) > 1:
                notes["gate clusters mixing gates"] += 1
            gate = next(r.gates[t] for t in cluster if r.gates[t].split(":")[0] == gate_name)
            others = sorted({r.gates[t] for t in cluster} - {gate})
            ring: list[tuple[int, tuple[int, int]]] = []
            entry: dict[int, set] = {}      # region -> the cluster cells a step from it enters
            sides: dict[int, set] = {}      # region -> the sides of the cluster it touches
            for t in cluster:
                if r.world.tile(*t)[1] != 0:
                    continue
                for dx, dy, bname in _DIRS.values():
                    n = (t[0] + dx, t[1] + dy)
                    if n in r.gates or B.directionally_blocked(r.beh(*n), r.beh(*t), _OPP[bname]):
                        continue
                    for ln in sorted(regions_of(r.label, n)):     # shortcut: a 15 tile's every level; check its elevation
                        ring.append((ln, n))                # if a ROM puts a gate cell beside a bridge
                        entry.setdefault(ln, set()).add(t)
                        sides.setdefault(ln, set()).add(bname)
            for la, a in ring:
                for lb, _b in ring:
                    if la != lb:
                        ob = _obstacle_cell(r, cluster, gate, la, lb, a) if gate in GATE_BY_MOVE.values() else None
                        e, new = edges.add(nid(la), nid(lb), "gate", gate, ob[1] if ob else a, s.key)
                        k = _pushes(r, *ob, lb) if ob and gate == "strength" else None
                        if ob and (new or (k and "pushes" not in e)):
                            e |= {"at": list(ob[1]), "obstacle": list(ob[0]), **({"pushes": k} if k else {})}
                        if gate == "waterfall" and "north" in sides[la] and "south" in sides[lb]:
                            e["down"] = True        # surfed onto from above, it carries you down: no Waterfall needed
                        # the way also crosses each other gate of the cluster that no way inside it goes round
                        also = [o for o in others if new and _cuts(r, cluster, entry[la], entry[lb], o)]
                        if also:
                            e["also"] = also

    # scripted warps: `warp`-family commands in object / coord / bg / map scripts; gate "story"
    ungated: set[int] = set()       # story edges an ungated script reaches: no ride gate sticks to them
    for sw in script_warps or []:
        s, dkey = by_key.get(sw["map"]), f"{sw['dest'][0]}.{sw['dest'][1]}"
        dst = by_key.get(dkey)
        if s is None or dst is None:
            drop(sw["map"], "script_warp", "bad_warp_dest", sw.get("at"), f"no map {dkey}")
            continue
        r, dr = regs[s.key], regs[dkey]
        at = sw.get("at")
        li = r.label.get(tuple(at)) if at else None
        if li is None and at:
            li = next((r.label[(at[0] + dx, at[1] + dy)] for dx, dy, _b in _DIRS.values()
                       if (at[0] + dx, at[1] + dy) in r.label), None)
        if li is None:      # map scripts (no tile): the map's biggest land region
            land = [i for i, reg in enumerate(r.regions) if reg["kind"] == "land"]
            if not land:
                drop(s.key, "script_warp", "no source region", at, sw["cmd"])
                continue
            li = max(land, key=lambda i: r.regions[i]["tiles"])
        di = None
        wid = sw.get("warp_id")
        if wid is not None and wid != WARP_ID_NONE and wid < len(dst.md.warps):
            dw = dst.md.warps[wid]
            di = dr.label.get((dw.x, dw.y))
        if di is None and sw.get("xy") is not None:
            di = dr.label.get(tuple(sw["xy"]))
        if di is None and sw.get("ride"):
            # shortcut: the ride's last tile (the end of its movement) is not read, the map's biggest land region
            # stands in; upgrade if a ride lands apart from that region
            land = [i for i, reg in enumerate(dr.regions) if reg["kind"] == "land"]
            di = max(land, key=lambda i: dr.regions[i]["tiles"]) if land else None
        if di is None:
            drop(s.key, "script_warp", "destination tile in no region", at, f"{dkey} {sw['cmd']}"
                 + (" (a prompt door: its x, y could not be resolved)" if sw.get("prompt_door") and sw["xy"] is None
                    else ""))
            continue
        if sw.get("prompt_door"):
            e, new = edges.add(r.node_id(li), dr.node_id(di), "script_warp", "prompt_door", at, s.key)
            if new and sw["needs"]:
                e["needs"] = sw["needs"]
            notes["prompt doors"] += 1
            continue
        e, new = edges.add(r.node_id(li), dr.node_id(di), "script_warp", "story", at or (0, 0), s.key)
        if sw.get("ride"):
            e["ride"] = True            # travel_to walks to a ride's start and names it (it never rides)
        if new and sw.get("checks"):
            e["checks"] = sw["checks"]
        elif not new and not sw.get("checks"):
            e.pop("checks", None)       # an unchecked script reaches the same place: no gate
        # rides only: on the existing script warps the rule took the ticket ferries' basis away (their attendant's
        # flag has no clearer in any script), see the Task 25 report
        hide = next((o.flag_id for o in s.md.objects if o.local_id == sw["object"]), 0) \
            if sw.get("ride") and "object" in sw else 0
        if not (hide or sw.get("var_gated")):
            ungated.add(id(e))          # a script that is always there reaches the same place: no ride gate
            e.pop("hide_flag", None)
            e.pop("var_gated", None)
            e.pop("var_when", None)
        elif id(e) not in ungated:
            # shortcut: two hidden objects on one edge keep the first flag; upgrade if a ROM shows such a pair
            if hide and "hide_flag" not in e:
                e["hide_flag"] = hide   # offered by an object hidden while this flag is set
            if sw.get("var_gated"):
                when = sw.get("var_when")
                if "var_gated" not in e:
                    if when is not None:
                        e["var_when"] = list(when)
                elif "var_when" in e and when is not None:
                    e["var_when"] += [w for w in when if w not in e["var_when"]]
                else:
                    e.pop("var_when", None)     # one script's condition can not be stated: the edge's is unknown
                e["var_gated"] = True   # runs only behind a game variable the story pass can not place
        notes["rides" if sw.get("ride") else "script warps"] += 1

    # setdivewarp: a map with no connection the dive's way dives to the tile its map scripts set (SetDiveWarp).
    # shortcut: a script that picks the tile by where the player stands (getplayerxy) gives each of its targets from every
    # dive tile; read the branch if a ROM puts two such targets in one region
    for dw in dive_warps or []:
        r, dkey = regs.get(dw["map"]), f"{dw['dest'][0]}.{dw['dest'][1]}"
        dr = regs.get(dkey)
        if r is None or dr is None:
            drop(dw["map"], "dive_warp", "bad_warp_dest", None, f"no map {dkey}")
            continue
        if any(c.direction == r.dive_way() for c in r.src.md.connections):
            continue                            # the connection is taken first
        dws, wid = dr.src.md.warps, dw["warp_id"]
        di = dr.label.get((dws[wid].x, dws[wid].y)) if wid != WARP_ID_NONE and wid < len(dws) else \
            dr.label.get(tuple(dw["xy"])) if dw["xy"] else None
        if di is None:
            drop(dw["map"], "dive_warp", "destination tile in no region", None, f"{dkey} {dw['xy']}")
            continue
        for t, li in r.dive_tiles():
            edges.add(r.node_id(li), dr.node_id(di), "gate", "dive", t, r.src.key)
        notes["dive warps (setdivewarp)"] += 1

    # rides from the per-ROM file: game code picks their destination, so no script shows it (extra_edges)
    for x in extra or []:
        r, dr = regs.get(x["map"]), regs.get(x["dest"])
        li = r.label.get(tuple(x["at"])) if r else None
        di = dr.label.get(tuple(x["dest_at"])) if dr else None
        if li is None or di is None:
            drop(x["map"], "extra", "tile in no region", x["at"], f"{x['via']} to {x['dest']} {x['dest_at']}")
            continue
        e, _new = edges.add(r.node_id(li), dr.node_id(di), x["kind"], "story", x["at"], x["map"])
        e.update(ride=True, via=x["via"], extra=True)
        if x["checks"]["flags"] or x["checks"]["items"]:
            e["checks"] = x["checks"]
        if x["var_when"]:
            e.update(var_gated=True, var_when=list(x["var_when"]))
        notes["extra edges"] += 1

    g.edges = sorted(edges.seen.values(), key=lambda e: (_mk(e["map"]), e["from"], e["to"], e["kind"],
                                                         str(e["gate"]), e["at"]))
    g.nodes.sort(key=lambda n: (_mk(n["map"]), int(n["id"].split(":")[1])))
    g.notes = dict(notes)
    return g


def _mk(key: str) -> tuple[int, int]:
    a, b = key.split(".")
    return int(a), int(b)


WARP_CMDS = {"warp", "warpsilent", "warpdoor", "warpteleport", "warpspinenter", "warpmossdeepgym",
             "warpwhitefade"}         # (map group, map num, warp id, x, y)
GAME_VARS = (0x4000, 0x8000)          # saved game variables (0x8000 on are temporary / special)
PLAYER_ID = 0xFF                      # OBJ_EVENT_ID_PLAYER (hideobjectat / showobjectat local id)


def script_warps(rom: RomImage, profile, maps) -> list[dict]:
    """Scripted warps: every `warp`-family command reachable from a map's object, coord, bg or map
    scripts, as {map, at: [x, y] | None, dest: [group, num], warp_id, xy, cmd, script, checks?}. Map scripts have
    no tile (`at` None). The destination is the dest map's warp `warp_id` when valid, else the x,y. `checks`
    {items, flags}: every checkitem / checkflag the script runs anywhere (a ferry's ticket checks; not tied to
    one warp: the menu that picks the destination is not read). A ride (`hideobjectat` of the player on the script's map
    and `showobjectat` of him on another) is an entry with `cmd` "showobjectat", `ride: True`, no warp_id / xy. An
    object's script adds `object` (its local id). A `var_gated` ride adds `var_when` (_var_when) when it can be stated."""
    from pipeline.rom.extract.triggers import script_paths

    out: list[dict] = []
    seen: set[tuple] = set()
    cmds = cmds_for(profile)
    std = _addr(profile.rom_tables["std_scripts"]["addr"]) if "std_scripts" in profile.rom_tables else None

    def entry(mk: str, at, sc: int, wr: list, source: str, lid, var, value) -> None:
        who = {"object": lid} if source == "object" and lid is not None else {}     # the object that offers it
        dyn = None      # the last setdynamicwarp: a following warp to MAP_DYNAMIC goes there
        checks = {"items": sorted({c.args[0] for c in wr if c.name == "checkitem" and c.args}),
                  "flags": sorted({c.args[0] for c in wr if c.name == "checkflag" and c.args})}
        doors = prompt_warps(rom, sc, cmds, std) if source == "bg" and at else {}
        # the script runs only while a game variable holds a value (a coord or map-script table entry), or compares one
        var_gated = var is not None or any(c.name in ("compare_var_to_value", "compare_var_to_var") and c.args
                                           and GAME_VARS[0] <= c.args[0] < GAME_VARS[1] for c in wr)
        hidden = any(c.name == "hideobjectat" and len(c.args) >= 3 and c.args[0] == PLAYER_ID
                     and f"{c.args[1]}.{c.args[2]}" == mk for c in wr)
        for c in wr:
            # a ride: the player hidden on this map and shown on another (a boat over connected water, no warp)
            if hidden and c.name == "showobjectat" and len(c.args) >= 3 and c.args[0] == PLAYER_ID \
                    and f"{c.args[1]}.{c.args[2]}" != mk:
                key = (mk, tuple(at) if at else None, c.args[1], c.args[2], "ride")
                if key not in seen:
                    seen.add(key)
                    when = None
                    if var_gated:
                        paths, over = script_paths(rom, sc, cmds, std)
                        own = [{"var": var, "op": "==", "value": value}] if var is not None else []
                        when = None if over else _var_when([(own + w, trail) for w, trail, _ in paths
                                                            if any(t.addr == c.addr for t in trail)])
                    out.append({"map": mk, "at": at, "dest": [c.args[1], c.args[2]], "warp_id": None, "xy": None,
                                "cmd": c.name, "script": f"0x{sc:08X}", "ride": True, **who,
                                **({"var_gated": True} if var_gated else {}),
                                **({"var_when": when} if when is not None else {}),
                                **({"checks": checks} if checks["items"] or checks["flags"] else {})})
            if c.name == "setdynamicwarp" and len(c.args) >= 5:
                dyn = c.args[:5]
            if c.name in WARP_CMDS and len(c.args) >= 5:
                g, n, wid, x, y = c.args[:5]
                if (g, n) == (DYNAMIC_MAP, DYNAMIC_MAP):
                    if dyn is None:
                        continue
                    g, n, wid, x, y = dyn
                xy = None if x >= 0x8000 or y >= 0x8000 else [x, y]
                for door in doors.get(c.addr) or [None]:
                    if door:
                        xy = door["xy"]
                    key = (mk, tuple(at) if at else None, g, n, wid, tuple(xy) if xy else None, repr(door))
                    if key not in seen:
                        seen.add(key)
                        out.append({"map": mk, "at": at, "dest": [g, n], "warp_id": wid, "xy": xy,
                                    "cmd": c.name, "script": f"0x{sc:08X}", **who,
                                    **({"checks": checks} if checks["items"] or checks["flags"] else {}),
                                    **({"prompt_door": True, "prompt": door["prompt"], "needs": door["needs"]}
                                       if door else {})})

    for mk, at, sc, lid, wr, source, var, value in _map_scripts(rom, profile, maps):
        entry(mk, at, sc, wr, source, lid, var, value)
    return out


PROMPT_CMDS = {"yesnobox", "multichoice", "multichoicedefault", "multichoicegrid", "dynmultichoice"}
_BRANCH_CMDS = {"goto_if", "call_if", "gotostd_if", "callstd_if"}


def prompt_warps(rom: RomImage, sc: int, cmds: dict, std: int | None) -> dict[int, list[dict]]:
    """{warp command address: [{prompt, xy, needs}]} for each path of script `sc` that reaches a `warp`-family command
    after a prompt (PROMPT_CMDS: a door that asks "go through?"). `xy`: the command's x, y, literal or the value the path
    `setvar`s that variable to before (None when either is not known); `needs`: the checks the path passes (before the
    prompt, and after it the ones that pick the destination, marked "picks": True; never the answer itself), a temporary var copied from a game
    var named as that game var, in triggers.py's shape ({"flag", "set"}, {"item", "held"}, {"var", "op", "value"}, {"check", "taken"}) plus
    {"trainer": id, "beaten": b} for checktrainerflag."""
    from pipeline.rom.extract.flags import VAR_RESULT, VARS_FROM
    from pipeline.rom.extract.triggers import SPECIAL_VARS, VAR_WRITES, _branch, script_paths

    out: dict[int, list[dict]] = defaultdict(list)
    for _when, trail, _why in script_paths(rom, sc, cmds, std)[0]:
        consts: dict[int, int] = {}
        alias: dict[int, int] = {}          # copyvar: a temporary var holding a game var's value
        needs: list[dict] = []
        prompt = None
        for i, c in enumerate(trail):
            n = c.name
            if n in WARP_CMDS and prompt and len(c.args) >= 5:
                xy = [consts.get(v) if v >= VARS_FROM else v for v in c.args[3:5]]
                rec = {"prompt": prompt, "xy": None if None in xy else xy, "needs": needs}
                if rec not in out[c.addr]:
                    out[c.addr].append(rec)
            if n in VAR_WRITES:
                alias.pop(c.args[0], None)
                consts.pop(c.args[0], None)
                if n == "setvar":
                    consts[c.args[0]] = c.args[1]
                elif n == "copyvar" and c.args[1] >= VARS_FROM:
                    alias[c.args[0]] = alias.get(c.args[1], c.args[1])
            elif n in ("special", "callnative"):
                consts = {k: v for k, v in consts.items() if k < SPECIAL_VARS}
            if n in PROMPT_CMDS:
                prompt = prompt or n
            elif n in _BRANCH_CMDS and i + 1 < len(trail):
                try:
                    target = c.args[-1] if n in ("goto_if", "call_if") else rom.u32(std + 4 * c.args[1])
                except Exception:  # noqa: BLE001 - no std table: the side taken is unknown
                    continue
                taken = trail[i + 1].addr == target
                p, p2 = (trail[i - 1] if i else None), (trail[i - 2] if i > 1 else None)
                if p is not None and p.name == "checktrainerflag":
                    cond = _trainer_flag_cond(p, c, taken, consts)
                else:
                    cond = next((cd for side, cd in _branch(p, p2, c.args[0], consts, {}) if side == taken), None)
                if cond and "var" in cond:
                    if prompt and cond["var"] == VAR_RESULT:
                        continue                 # the answer to the prompt: the player's, not a lock
                    cond = {**cond, "var": alias.get(cond["var"], cond["var"])}    # a copy is read as its source
                if cond and prompt:
                    cond = {**cond, "picks": True}      # read after the question: it picks the room, not a lock
                if cond and cond not in needs:
                    needs = [x for x in needs if not _implied(x, cond)] + [cond]
    return dict(out)


def _trainer_flag_cond(check, branch, taken: bool, consts: dict) -> dict:
    """The side `taken` of `branch` (a goto_if / call_if) after `check` (checktrainerflag): {"trainer": id, "beaten": b},
    or {"check": "checktrainerflag", "taken": taken} when the id or the side's value can not be told."""
    from pipeline.rom.extract.flags import COND_TRUE, VARS_FROM

    tid = consts.get(check.args[0]) if check.args[0] >= VARS_FROM else check.args[0]
    vals = {v for v in (0, 1) if v in COND_TRUE.get(branch.args[0], set())}
    vals = vals if taken else {0, 1} - vals
    return ({"trainer": tid, "beaten": vals == {1}} if tid is not None and len(vals) == 1
            else {"check": "checktrainerflag", "taken": taken})


def _retile_trainer(rom: RomImage, trail, j: int, std: int | None) -> list[dict] | None:
    """The trainer condition a path's command `j` (a setmetatile) runs under: the nearest trainer evidence before it on
    the path, a `trainerbattle` (won: its trainers beaten) or a checktrainerflag branch whose side is known, as
    [{"trainer": id, "beaten": b}]; None when there is none. shortcut: only the nearest trainer check counts, other
    checks of the path (flags, variables) are not read; upgrade if a ROM puts a door behind both."""
    from pipeline.rom.extract.script import tb_trainers

    for i in range(j - 1, -1, -1):
        c = trail[i]
        if c.name == "trainerbattle":
            return [{"trainer": t, "beaten": True} for t in tb_trainers(c)]
        if c.name in _BRANCH_CMDS and i and trail[i - 1].name == "checktrainerflag":
            try:
                target = c.args[-1] if c.name in ("goto_if", "call_if") else rom.u32(std + 4 * c.args[1])
            except Exception:  # noqa: BLE001 - no std table: the side taken is unknown
                return None
            cond = _trainer_flag_cond(trail[i - 1], c, trail[i + 1].addr == target, {})
            return [cond] if "trainer" in cond else None
    return None


def _implied(old: dict, new: dict) -> bool:
    """`old` says less than `new` on the same variable (var != a, then var == b)."""
    return (new.get("op") == "==" and old.get("op") == "!=" and old.get("var") == new.get("var")
            and old["value"] != new["value"])


def event_scripts(rom: RomImage, profile, maps):
    """Every object, coord and bg script of a map, then its map scripts, as {map, source: object|coord|bg|map_script,
    at: [x, y] | None, local_id, elevation, var, value, script, type} (local_id for objects, var/value for coord events and
    map-script table entries (on-frame, on-warp), None elsewhere; type: a map script's MAP_SCRIPT_* type, None elsewhere;
    map scripts have no tile)."""
    from pipeline.rom.extract import scan as S

    ok = rom.contains
    for m in maps:
        mk = f"{m.group}.{m.num}"
        found = []

        def ev(source, at, sc, local_id=None, elevation=None, var=None, value=None, type=None):
            found.append({"map": mk, "source": source, "at": at, "local_id": local_id, "elevation": elevation,
                          "var": var, "value": value, "script": sc, "type": type})
        try:
            if m.events_ptr and ok(m.events_ptr, 20):
                e = m.events_ptr
                no, _nw, nc, nb = rom.bytes_at(e, 4)
                po, pc, pb = (rom.u32(e + S.EV_OBJ_PTR), rom.u32(e + S.EV_COORD_PTR), rom.u32(e + S.EV_BG_PTR))
                for i in range(no if ok(po, no * S.OBJ_SIZE) else 0):
                    a = po + i * S.OBJ_SIZE
                    ev("object", [S._s16(rom.u16(a + S.OBJ_X)), S._s16(rom.u16(a + S.OBJ_Y))],
                       rom.u32(a + S.OBJ_SCRIPT), rom.u8(a + S.OBJ_LOCAL), rom.u8(a + OBJ_ELEVATION))
                for i in range(nc if ok(pc, nc * S.COORD_SIZE) else 0):
                    a = pc + i * S.COORD_SIZE
                    ev("coord", [S._s16(rom.u16(a + S.CO_X)), S._s16(rom.u16(a + S.CO_Y))],
                       rom.u32(a + S.CO_SCRIPT), None, rom.u8(a + EV_ELEVATION), rom.u16(a + CO_VAR),
                       rom.u16(a + CO_VALUE))
                for i in range(nb if ok(pb, nb * S.BG_SIZE) else 0):
                    a = pb + i * S.BG_SIZE
                    if rom.u8(a + S.BG_KIND) in S.BG_SCRIPT_KINDS:
                        ev("bg", [S._s16(rom.u16(a + S.BG_X)), S._s16(rom.u16(a + S.BG_Y))],
                           rom.u32(a + S.BG_UNION), None, rom.u8(a + EV_ELEVATION))
            if m.scripts_ptr and ok(m.scripts_ptr):
                p = m.scripts_ptr
                for i in range(S.MS_MAX):
                    if not ok(p + 5 * i, 5):
                        break
                    ty, ptr = rom.u8(p + 5 * i), rom.u32(p + 5 * i + 1)
                    if ty == 0:
                        break
                    if ty in S.MS_TABLE_TYPES:
                        for j in range(S.TABLE_MAX):
                            if not ok(ptr + 8 * j, 8) or rom.u16(ptr + 8 * j) == 0:
                                break
                            ev("map_script", None, rom.u32(ptr + 8 * j + 4), var=rom.u16(ptr + 8 * j),
                               value=rom.u16(ptr + 8 * j + 2), type=ty)      # runs while var == value
                    else:
                        ev("map_script", None, ptr, type=ty)
        except Exception:      # one unreadable map must not stop the others (the scan reports them)
            pass
        yield from found


def dive_warps(rom: RomImage, profile, maps) -> list[dict]:
    """Every setdivewarp in a map's map scripts, as {map, dest: [group, num], warp_id, xy: [x, y] | None, on: the
    MAP_SCRIPT_* type, script}. The engine dives by the last one a map script ran on the map (sFixedDiveWarp, cleared on
    each warp), so every type counts: the ROMs set it ON_RESUME, or ON_DIVE_WARP as the player dives."""
    cmds = cmds_for(profile)
    std = _addr(profile.rom_tables["std_scripts"]["addr"]) if "std_scripts" in profile.rom_tables else None
    out: list[dict] = []
    for e in event_scripts(rom, profile, maps):
        sc = e["script"]
        if e["source"] != "map_script" or not rom.contains(sc):
            continue
        try:
            wr = walk(rom, sc, cmds, std).cmds
        except Exception:  # noqa: BLE001 - an unreadable script sets nothing we can read
            continue
        for c in wr:
            if c.name == "setdivewarp" and len(c.args) >= 5:
                g, n, wid, x, y = c.args[:5]
                rec = {"map": e["map"], "dest": [g, n], "warp_id": wid,
                       "xy": None if x >= GAME_VARS[0] or y >= GAME_VARS[0] else [x, y],    # a variable (VarGet)
                       "on": e["type"], "script": f"0x{sc:08X}"}
                if rec not in out:
                    out.append(rec)
    return out


def _map_scripts(rom: RomImage, profile, maps):
    """(map key, tile or None, script, object local id or None, the walked commands, source, var or None, value or None)
    for every ``event_scripts`` entry whose script walks (a coord / map-script table entry runs only while var == value)."""
    cmds = cmds_for(profile)
    std = _addr(profile.rom_tables["std_scripts"]["addr"]) if "std_scripts" in profile.rom_tables else None
    for e in event_scripts(rom, profile, maps):
        sc = e["script"]
        try:
            wr = walk(rom, sc, cmds, std).cmds if rom.contains(sc) else None
        except Exception:
            continue
        if wr is not None:
            yield e["map"], e["at"], sc, e["local_id"], wr, e["source"], e["var"], e["value"]


# (local id, ...): the object leaves its tile (removeobject: talked to, it removes itself, or another script does)
MOVE_CMDS = {"applymovement", "setobjectxy", "setobjectxyperm", "removeobject"}
VAR_LAST_TALKED = 0x800F        # expansion 1.9.3 include/constants/vars.h: in an object's own script, that object


def layout_table(rom: RomImage, sources: list[MapSource]) -> int | None:
    """The address of gMapLayouts (layout id L at +4*(L-1)), found as the one place every map header's (layout id,
    layout pointer) pair agrees with; None when it is not found."""
    pairs = {s.md.map_layout_id: s.md.layout_ptr for s in sources if s.md.map_layout_id}
    if not pairs:
        return None
    lid, ptr = next(iter(pairs.items()))
    data, i = rom._data, -1
    while (i := data.find(ptr.to_bytes(4, "little"), i + 1)) >= 0:
        base = ROM_BASE + i - 4 * (lid - 1)
        if all(rom.contains(base + 4 * (k - 1), 4) and rom.u32(base + 4 * (k - 1)) == p for k, p in pairs.items()):
            return base
    return None


_BRANCHES = ("goto_if", "call_if", "gotostd_if", "callstd_if")


def _unstated(trail) -> bool:
    """The path branches on what its checks do not carry: a temporary or special variable's value (a special's or
    specialvar's result; checkitem's is its {item} check), or a variable the script changed itself (addvar, copyvar...)
    before comparing it, where the saved value is not the one compared."""
    from pipeline.rom.extract.triggers import VAR_WRITES

    written: set[int] = set()
    for i, c in enumerate(trail):
        if c.name in VAR_WRITES and c.name != "setvar" and c.args:
            written.add(c.args[0])
        elif c.name in ("compare_var_to_value", "compare_var_to_var") and c.args:
            branched = i + 1 < len(trail) and trail[i + 1].name in _BRANCHES
            item = i > 0 and trail[i - 1].name == "checkitem"
            if branched and (c.args[0] in written or (c.args[0] >= GAME_VARS[1] and not item)):
                return True
    return False


def _var_when(paths: list) -> list | None:
    """From (checks, trail) per path: each path's checks, one list per path: {var, op, value} (a game variable),
    {flag, set} and {item, held}; the script runs when every check of one path holds. None (unknown) when a path holds
    a check of another kind ({check}: compare_var_to_var or a branch on an unread command), when _unstated, or when no
    path is known. A var 0 entry (a coord event that runs on every step) is no condition."""
    out: list = []
    for w, trail in paths:
        if any("check" in c for c in w) or _unstated(trail):
            return None
        p = [c for c in w if c.get("var", 1)]
        if p not in out:
            out.append(p)
    return out or None


def _swap_condition(paths: list) -> object:
    """The condition a layout swap (or a tile change) is reached under, from its script paths' checks: None when some
    path has none; [{flag, set}] for the fewest flag checks of a path that checks only flags; else {"var_when": ...}
    (_var_when), or "var" when that can not be stated. shortcut: a path's checks include those after the command; a
    later check only makes the edge more conditional (the safe side). `paths`: (checks, trail) per path."""
    if any(_unstated(trail) for _w, trail in paths):
        return "var"        # a branch its checks do not carry: no path's checks can be trusted as its condition
    whens = [w for w, _trail in paths]
    if any(not w for w in whens):
        return None
    flags = [w for w in whens if all("flag" in c for c in w)]
    if flags:
        return min(flags, key=len)
    when = _var_when(paths)
    return {"var_when": when} if when is not None else "var"


def _keep_cond(old, new):
    """Two ways to one retiled tile: the least conditional wins (none, then flags, then a variable); two variable
    conditions join their paths, and an unknown one ("var") makes the tile's unknown. Two trainer conditions (doors a
    script places once a trainer is beaten) join as [{"any": [[need, ...], ...]}]: open once any one holds."""
    def rank(c):
        return 0 if c is None else 1 if isinstance(c, list) else 2

    def alts(c):        # a trainer-only condition as its alternatives, else None
        if not isinstance(c, list) or not c or not all("trainer" in n or "any" in n for n in c):
            return None
        return c[0]["any"] if "any" in c[0] else [c]
    a, b = alts(old), alts(new)
    if a is not None and b is not None and old != new:
        return [{"any": a + [x for x in b if x not in a]}]
    if rank(new) != rank(old) or rank(new) < 2:
        return new if rank(new) < rank(old) else old
    if isinstance(old, dict) and isinstance(new, dict):
        return {"var_when": old["var_when"] + [p for p in new["var_when"] if p not in old["var_when"]]}
    return "var"


def map_source(rom: RomImage, info, lid: int | None = None, table: int | None = None,
               fmt=None) -> MapSource:
    """MapSource of map `info` (a MapInfo) from the ROM; with `lid`, built from layout lid of gMapLayouts at `table`
    in place of its header's own (as setmaplayoutindex loads it: pointer and id)."""
    from pipeline.world.mapdata import MAP_HEADER_SIZE

    head = bytearray(rom.bytes_at(info.header_addr, MAP_HEADER_SIZE))
    if lid is not None:
        head[0:4] = rom.u32(table + 4 * (lid - 1)).to_bytes(4, "little")
        head[0x12:0x14] = lid.to_bytes(2, "little")
    md = decode_map_header(rom, bytes(head), fmt)
    return MapSource(f"{info.group}.{info.num}", md, read_grid(rom, md), info.mapsec_name)


def always_layouts(rom: RomImage, profile, maps) -> dict[str, int]:
    """{map key: layout id} of each map one of whose map scripts (not a table entry) runs `setmaplayoutindex L` with one
    L on every path (none cut short or stopped early): the game always loads that map with layout L. A map whose
    scripts name two such layouts is left out."""
    from pipeline.rom.extract.triggers import script_paths

    cmds = cmds_for(profile)
    std = _addr(profile.rom_tables["std_scripts"]["addr"]) if "std_scripts" in profile.rom_tables else None
    out: dict[str, int] = {}
    mixed: set[str] = set()
    for e in event_scripts(rom, profile, maps):
        sc, key = e["script"], e["map"]
        if e["source"] != "map_script" or e["var"] is not None or not sc or not rom.contains(sc):
            continue
        try:
            if not any(c.name == "setmaplayoutindex" for c in walk(rom, sc, cmds, std).cmds):
                continue
            paths, over = script_paths(rom, sc, cmds, std)
        except Exception:  # noqa: BLE001 - an unreadable script decides nothing
            continue
        lids = {frozenset(c.args[0] for c in trail if c.name == "setmaplayoutindex") for _w, trail, _why in paths}
        if over or any(why for _w, _t, why in paths) or len(lids) != 1 or len(next(iter(lids))) != 1:
            continue
        lid, = next(iter(lids))
        if out.get(key, lid) != lid:
            mixed.add(key)
        out[key] = lid
    return {k: v for k, v in out.items() if k not in mixed}


def retiled_tiles(rom: RomImage, profile, maps, sources: list[MapSource] | None = None,
                  found: dict | None = None) -> dict[str, dict]:
    """{map key: {(x, y): condition}}: warp tiles a script of the map turns into a walk-on warp at run time. A
    `setmetatile` that places a walk-on warp metatile (None, or [{trainer, beaten}] when a trainer check comes first:
    _retile_trainer, joined by _keep_cond), and every tile that is a walk-on warp in a layout a `setmaplayoutindex` of
    the map swaps in (the swap's condition, _swap_condition). `found`, when given,
    gets {(map key, layout id): condition} of every swap read."""
    from pipeline.rom.extract.triggers import script_paths

    by_key = {s.key: s for s in sources or []}
    out: dict[str, dict] = {}

    def keep(key, tile, cond):
        tiles = out.setdefault(key, {})
        tiles[tile] = _keep_cond(tiles[tile], cond) if tile in tiles else cond

    swaps: dict[tuple[str, int], list] = {}
    cut: set[str] = set()
    cmds = cmds_for(profile)
    std = _addr(profile.rom_tables["std_scripts"]["addr"]) if "std_scripts" in profile.rom_tables else None
    for e in event_scripts(rom, profile, maps):
        sc, key = e["script"], e["map"]
        if not sc or not rom.contains(sc):
            continue
        try:
            wr = walk(rom, sc, cmds, std).cmds
        except Exception:  # noqa: BLE001 - an unreadable script changes nothing here
            continue
        src = by_key.get(key)

        def door(c):        # only a metatile whose behaviour is a walk-on warp makes the tile one (a closed door is not)
            return c.name == "setmetatile" and src is not None and B.fires_warp(src.md.behavior(c.args[2] & 0x3FF))
        placed = {c.addr for c in wr if door(c)}
        if placed:
            # a door placed after a trainer is beaten (its object's trainerbattle, an on-load checktrainerflag) opens
            # only then; a placing the paths do not reach (cut short) keeps no condition. shortcut: past PATH_LIMIT the
            # paths read stand for the rest (an on-load script checking 7 trainers has more); upgrade if a ROM places a
            # door unconditionally only on a path not read
            paths, _over = script_paths(rom, sc, cmds, std)
            seen = set()
            for _when, trail, _why in paths:
                for j, c in enumerate(trail):
                    if c.addr in placed:
                        seen.add(c.addr)
                        keep(key, (c.args[0], c.args[1]), _retile_trainer(rom, trail, j, std))
            for c in wr:
                if door(c) and c.addr not in seen:
                    keep(key, (c.args[0], c.args[1]), None)
        if any(c.name == "setmaplayoutindex" for c in wr):
            paths, over = script_paths(rom, sc, cmds, std)
            if over:
                cut.add(key)        # paths cut short: a variable condition can not be stated
            own = [{"var": e["var"], "op": "==", "value": e["value"]}] if e["var"] is not None else []
            for when, trail, _why in paths:
                when = own + when
                for c in trail:
                    if c.name == "setmaplayoutindex":
                        swaps.setdefault((key, c.args[0]), []).append((when, trail))
    table = layout_table(rom, sources) if swaps and sources else None
    infos = {f"{m.group}.{m.num}": m for m in maps}
    for (key, lid), whens in swaps.items():
        src = by_key.get(key)
        if table is None or src is None or key not in infos or lid < 1 or not rom.contains(table + 4 * (lid - 1), 4):
            continue
        try:
            sw = map_source(rom, infos[key], lid, table, map_format(profile))
            md, grid = sw.md, sw.grid
        except Exception:  # noqa: BLE001 - an unreadable layout opens nothing
            continue
        cond = _swap_condition(whens)
        if isinstance(cond, dict) and key in cut:
            cond = "var"
        if found is not None:
            found[(key, lid)] = cond
        for w in md.warps:
            if 0 <= w.x < md.width and 0 <= w.y < md.height and B.fires_warp(md.behavior(grid[w.y * md.width + w.x] & 0x3FF)):
                keep(key, (w.x, w.y), cond)
    return out


def moved_objects(rom: RomImage, profile, maps) -> dict[str, list[int]]:
    """{map key: sorted local ids} of the objects a script of that map moves or removes (MOVE_CMDS, or applymovement_map naming
    the map), from its object, coord, bg and map scripts as script_warps walks them."""
    out: dict[str, set[int]] = defaultdict(set)
    for mk, _at, _sc, lid, wr, _src, _var, _value in _map_scripts(rom, profile, maps):
        for c in wr:
            if c.name == "applymovement_map" and len(c.args) >= 4:
                key, who = f"{c.args[2]}.{c.args[3]}", c.args[0]
            elif c.name in MOVE_CMDS and c.args:
                key, who = mk, c.args[0]
            else:
                continue
            # shortcut: another variable as the local id names no object we can tell, so none is opened; upgrade if
            # a ROM walls a way that way (a var-moved still object would show as a wall the game opens)
            out[key].add(lid if who == VAR_LAST_TALKED and lid is not None else who)
    return {k: sorted(v) for k, v in out.items()}


EXTRA_KEYS = {"kind", "ride", "map", "at", "dest", "dest_at", "via", "checks", "var_when", "basis", "evidence"}


def extra_edges(path) -> list[dict]:
    """The ride records of a per-ROM `extra_edges.json` ({"schema": "<words>", "edges": [record]}); [] when there is no
    file. A record: {kind "script_warp", ride true, map "g.n", at [x, y] (the tile of whom the player talks to), dest
    "g.n", dest_at [x, y] (where the player stands when control returns), via (words the player reads), checks {flags,
    items} (what the script checks first), var_when (a var-gated ride's condition, as script_warps gives it) or null,
    basis "rom" | "live", evidence}. ValueError on a record off this schema."""
    import json
    import re
    from pathlib import Path

    path = Path(path)
    if not path.exists():
        return []
    recs = json.loads(path.read_text()).get("edges")
    if not isinstance(recs, list):
        raise ValueError(f"{path}: no \"edges\" list")
    key = re.compile(r"\d+\.\d+")

    def xy(v) -> bool:
        return isinstance(v, list) and len(v) == 2 and all(isinstance(i, int) for i in v)

    def check(c) -> bool:      # one var_when check, in the shapes travel.when_holds reads
        return isinstance(c, dict) and (set(c) == {"var", "op", "value"} and c["op"] in ("==", "!=", "<", ">", "<=", ">=")
                                        and isinstance(c["var"], int) and isinstance(c["value"], int)
                                        or set(c) == {"flag", "set"} or set(c) == {"item", "held"})
    for i, x in enumerate(recs):
        ck = x.get("checks")
        if not (set(x) == EXTRA_KEYS and x["kind"] == "script_warp" and x["ride"] is True
                and all(isinstance(x[k], str) and key.fullmatch(x[k]) for k in ("map", "dest"))
                and xy(x["at"]) and xy(x["dest_at"]) and isinstance(x["via"], str) and x["via"]
                and isinstance(ck, dict) and set(ck) == {"flags", "items"}
                and all(isinstance(v, list) for v in ck.values())
                and (x["var_when"] is None or isinstance(x["var_when"], list)
                     and all(isinstance(p, list) and all(map(check, p)) for p in x["var_when"]))
                and x["basis"] in ("rom", "live") and isinstance(x["evidence"], str)):
            raise ValueError(f"{path}: edge {i} is off the schema: {x}")
    return recs


MAP_SCRIPT_ON_LOAD = 1          # include/constants/map_scripts.h


def retiled_ways(rom: RomImage, profile, maps, sources: list[MapSource], obstacles, balls, moved, triggers) -> list[dict]:
    """[{map, needs, tiles: [[x, y, grid value]], ways: [[from node, to node, at]]}] per path of an on-load map script whose
    `setmetatile`s join regions of the stored layout (a shutter or door a flag keeps open): `needs` are the path's checks,
    `at` the from-region's tile nearest the changed ones. A path with a check that can not be stated is left out."""
    from pipeline.rom.extract.flags import VARS_FROM
    from pipeline.rom.extract.triggers import script_paths

    by_key = {s.key: s for s in sources}
    cmds = cmds_for(profile)
    std = _addr(profile.rom_tables["std_scripts"]["addr"]) if "std_scripts" in profile.rom_tables else None
    out = []
    for ev in event_scripts(rom, profile, maps):
        src = by_key.get(ev["map"])
        if ev["type"] != MAP_SCRIPT_ON_LOAD or src is None or not rom.contains(ev["script"]):
            continue
        try:
            paths, _over = script_paths(rom, ev["script"], cmds, std)
        except Exception:  # noqa: BLE001 - an unreadable script opens nothing
            continue
        md, base = src.md, None
        for when, trail, why in paths:
            put = [c.args for c in trail if c.name == "setmetatile"]
            if not put or why or _unstated(trail) or any("check" in c for c in when) \
                    or any(v >= VARS_FROM for a in put for v in a[:3]):
                continue
            grid = list(src.grid)
            for x, y, tile, wall in put:        # MapGridSetMetatileIdAt keeps the elevation
                if x < md.width and y < md.height:
                    i = y * md.width + x
                    grid[i] = grid[i] & 0xF000 | tile & 0x3FF | (0xC00 if wall else 0)
            cells = {(i % md.width, i // md.width) for i, v in enumerate(grid) if v != src.grid[i]}
            if not cells:
                continue
            args = (obstacles, balls, moved.get(src.key, ()), triggers.get(src.key, ()))
            base = base or _Regions(src, *args)
            opened = _Regions(MapSource(src.key, md, grid, src.name), *args)
            joined: dict[int, dict[int, list]] = defaultdict(lambda: defaultdict(list))   # opened region -> stored region -> tiles
            for t, e, i in label_states(opened.label):
                if (j := region_at(base.label, t, e)) is not None:
                    joined[i][j].append(t)
            ways = []
            for i, parts in joined.items():
                near = [c for c in cells if i in regions_of(opened.label, c)]
                if len(parts) < 2 or not near:
                    continue
                for a, tiles in sorted(parts.items()):
                    at = min(tiles, key=lambda t: (min(abs(t[0] - x) + abs(t[1] - y) for x, y in near), t[1], t[0]))
                    ways += [[base.node_id(a), base.node_id(b), list(at)] for b in sorted(parts) if b != a]
            if ways:
                out.append({"map": src.key, "needs": when, "ways": ways,
                            "tiles": sorted([x, y, grid[y * md.width + x]] for x, y in cells)})
    return out


def build_graph(rom: RomImage, profile, maps, extra: list[dict] | None = None) -> Graph:
    """The world graph of a ROM. `maps` is `extract.maps.list_maps(...)`; `extra`: the ROM's extra_edges records."""
    fmt = map_format(profile)
    sources = [map_source(rom, m, fmt=fmt) for m in maps]
    # a map whose scripts load another layout on every entry is built from it (the base layout is never seen)
    layouts = always_layouts(rom, profile, maps)
    table = layout_table(rom, sources) if layouts else None
    for i, m in enumerate(maps):
        key = sources[i].key
        if key not in layouts:
            continue
        lid = layouts[key]
        if table is not None and lid >= 1 and rom.contains(table + 4 * (lid - 1), 4):
            try:
                sources[i] = map_source(rom, m, lid, table, fmt)
                continue
            except Exception:  # noqa: BLE001 - an unreadable layout keeps the base one
                pass
        del layouts[key]
    counts: Counter = Counter()
    for s in sources:
        for o in s.md.objects:
            if o.script:
                counts[o.script] += 1
    obstacles, evidence = obstacle_script_map(rom, profile, counts)
    balls = _item_ball_scripts(rom, profile, {sc for sc in counts})
    sw = script_warps(rom, profile, maps)
    moved = moved_objects(rom, profile, maps)
    from pipeline.rom.extract.triggers import coord_triggers, trigger_gates
    gates = trigger_gates(coord_triggers(rom, profile, maps)[0])
    swaps: dict = {}
    dw = dive_warps(rom, profile, maps)
    g = build_graph_from_sources(sources, obstacles, balls, sw, moved, gates,
                                 retiled_tiles(rom, profile, maps, sources, swaps), extra, dw)
    g.notes["layouts"] = layouts                        # travel builds these maps from the same layout (_source_for)
    g.notes["layout swaps behind a condition (base layout, conditional doors)"] = sorted(
        f"{k} layout {lid}" for k, lid in swaps if layouts.get(k) != lid)
    g.notes["script warp commands found"] = len(sw)
    g.notes["setdivewarp map scripts"] = dw
    g.notes["obstacle scripts"] = evidence["scripts"]
    g.notes["item-ball scripts"] = len(balls)
    g.notes["objects moved by scripts"] = moved        # map_regions needs it to rebuild a map's regions as here
    g.notes["step trigger gates"] = gates               # and this
    # notes, not edges: the segment pass (reach.py) can not place when such a flag is set; travel's Nav plans over them
    g.notes["ways a map script opens on load"] = retiled_ways(rom, profile, maps, sources, obstacles, balls, moved, gates)
    g.notes["region_rules"] = REGION_RULES
    return g
