"""A* path planner over the live map grid. Pure Python; the executor presses the buttons."""
from __future__ import annotations

import heapq
from dataclasses import replace
from itertools import count

from pipeline.rom.extract.triggers import TEMP_VARS
from pipeline.state.reader import Obj
from pipeline.world import behaviors as B
from pipeline.world.gates import GATE_STATES, GateSearchLimit, solid
from pipeline.world.mapdata import MAP_TYPE_UNDERWATER
from pipeline.world.world import World, warps

# direction -> (dx, dy, behaviour-name); fixed order gives deterministic tie-breaking.
_DIRS = {"up": (0, -1, "north"), "down": (0, 1, "south"),
         "left": (-1, 0, "west"), "right": (1, 0, "east")}
DELTA = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
OPP = {"up": "down", "down": "up", "left": "right", "right": "left"}

TURN_COST = 0.5
GRASS_COST = 3.0
NPC_COST = 20.0
LEDGE_COST = 2.0
# shortcut: one seen tile outweighs any detour under 1000 steps (walk_to caps at 200), so a single A* pass is
# "no seen tile if possible, else as few as possible"; upgrade to a lexicographic cost if walks ever get longer.
SIGHT_COST = 1000.0
# A step trigger that may push back or change the room costs as a seen tile: gone round when a way of similar length
# exists, crossed when not. Never a wall: what its script does on each branch is not read. One whose own variable
# reads off is no cost at all (live_triggers).
TRIGGER_COST = SIGHT_COST
COSTLY_TRIGGERS = ("push_back", "map_change", "unknown_effect", "unknown")
WALL_COST = 1e6                 # a tile that starts a double battle: crossed only when nothing else is left
# Facings a movement type can take (1.9.3 event_object_movement: FACE_*, the FACE_X_AND_Y turners, which only ever
# turn their listed ways, even towards the player, and WALK/JOG/RUN_IN_PLACE_*); any other turns all ways, walks or is unknown.
_FACINGS = {7: ("up",), 8: ("down",), 9: ("left",), 10: ("right",),
            0x0D: ("down", "up"), 0x0E: ("left", "right"), 0x0F: ("up", "left"), 0x10: ("up", "right"),
            0x11: ("down", "left"), 0x12: ("down", "right"), 0x13: ("down", "up", "left"),
            0x14: ("down", "up", "right"), 0x15: ("up", "left", "right"), 0x16: ("down", "left", "right"),
            **{0x40 + 4 * k + i: (d,) for k in range(3) for i, d in enumerate(("down", "up", "left", "right"))}}
# Movement types that never leave their tile (expansion 1.9.3 include/constants/event_object_movement.h:
# MOVEMENT_TYPE_NONE 0, MOVEMENT_TYPE_LOOK_AROUND 1, the _FACINGS types, MOVEMENT_TYPE_INVISIBLE 0x4C (an unseen
# object such as a hidden Kecleon: it blocks its tile) and WALK_SLOWLY_IN_PLACE_* 0x4D-0x50). Any other type wanders
# or is unknown: it may move, so it stays a cost (NPC_COST), never a wall.
STILL_TYPES = frozenset({0, 1, *_FACINGS, 0x4C, 0x4D, 0x4E, 0x4F, 0x50})
# MOVEMENT_TYPE_ROTATE_COUNTERCLOCKWISE / _CLOCKWISE turn on their tile too: walls for a walk, and what ends a slide on
# ice. shortcut: not in STILL_TYPES, whose walls number the stored world graph's regions; add them at a re-extraction
STANDING_TYPES = STILL_TYPES | {0x17, 0x18}
# Movement types that walk within the template's range (1.9.3 event_object_movement.c sMovementTypeHasRange: the
# WANDER_* 0x2-0x6, WALK_UP_AND_DOWN..WALK_RIGHT_AND_LEFT 0x19-0x1C, WALK_SEQUENCE_* 0x1D-0x34, COPY_PLAYER* 0x35-0x38
# and 0x3B-0x3E); a 0 range is raised to 1 (InitObjectEventStateFromTemplate).
RANGED_TYPES = frozenset({*range(0x2, 0x7), *range(0x19, 0x39), *range(0x3B, 0x3F)})


# Tiles around the player (left, right, up, down) whose objects the game loads (TrySpawnObjectEvents)
LOADED_WINDOW = (9, 10, 7, 9)


def in_window(at: tuple[int, int], x: int, y: int) -> bool:
    """An object at (x, y) is near enough to a player on `at` for the game to have it loaded."""
    left, right, up, down = LOADED_WINDOW
    return -left <= x - at[0] <= right and -up <= y - at[1] <= down


def known_objects(world: World, s) -> list[Obj]:
    """The live objects of `s`, and those never moving that are too far away to be loaded, at their template tiles
    (`loaded` False). One inside the window and not live is absent; so is, for this list, one whose hide flag is unread.
    shortcut: a tile a script gave it for good (setobjectxyperm) is not read; the walk plans again once it is loaded."""
    live = {o.local_id for o in s.objects if not o.is_follower}
    flags = getattr(s, "flags", b"")
    return [*s.objects, *(Obj(t.local_id, t.x, t.y, t.elevation, t.graphics_id, False, loaded=False)
                          for t in world.map.objects
                          if t.movement_type in STANDING_TYPES and t.local_id not in live
                          and not in_window((s.x, s.y), t.x, t.y)
                          and (not t.flag_id or (t.flag_id // 8 < len(flags) and not s.flag(t.flag_id))))]


def hidden_objects(world: World, s) -> list[Obj]:
    """The never-moving objects of the map whose hide flag reads set, at their template tiles."""
    return [Obj(t.local_id, t.x, t.y, t.elevation, t.graphics_id, False) for t in world.map.objects
            if t.movement_type in STANDING_TYPES and t.flag_id and s.flag(t.flag_id)]


def still_objects(world: World, objects: list[Obj], *, unloaded: bool = False) -> dict[tuple[int, int], int]:
    """{live tile: local id} of the live objects (not the follower) whose template never moves: walls where they
    stand now (a trainer that walked up stays where it stopped until the map reloads). No template: not here.
    `unloaded`: with those known_objects adds."""
    types = {t.local_id: t.movement_type for t in world.map.objects}
    return {(o.x, o.y): o.local_id for o in objects
            if not o.is_follower and (unloaded or o.loaded) and types.get(o.local_id) in STANDING_TYPES}


def sight_tiles(world: World, x: int, y: int, trainer_type: int, movement_type: int, rng: int,
                elevation: int = 0, blockers=frozenset()) -> set:
    """Tiles a trainer at (x, y) sees (trainer_see.c GetTrainerApproachDistance): each way it can face, up to `rng`,
    stopped by a solid tile or one of another elevation than its own (`elevation`, its template's; or its tile's).
    A turner sees only the way it faces at the moment, so a seen tile may still be passed unchallenged.
    An object also blocks its line in the game (CheckPathBetweenTrainerAndPlayer): `blockers` are the tiles of the
    objects known to stand there (the caller passes only never-moving live ones: a missed one only makes it larger)."""
    faces = _FACINGS.get(movement_type, tuple(DELTA)) if trainer_type == 1 else tuple(DELTA)
    own = world.tile(x, y)[2] if world.in_bounds(x, y) else 0
    elevs = {elevation} | ({own} if own != 15 else set())      # ObjectEventUpdateElevation: its tile unless 15
    out = set()
    for d in faces:
        dx, dy = DELTA[d]
        for k in range(1, rng + 1):
            t = (x + dx * k, y + dy * k)
            if t in blockers or not world.in_bounds(*t) or world.tile(*t)[1] or \
                    all(_mismatch(e, world.tile(*t)[2]) for e in elevs):
                break
            out.add(t)
    return out


def beaten_unknown(s, tid: int | None) -> str:
    """Why trainer `tid`'s beaten flag reads None (GameState.trainer_beaten)."""
    return ("no flags" if not getattr(s, "flags", b"") else "no trainer id" if tid is None
            else "no trainer flag base (profile mechanics.flag_bases) or the flag is past the flags read")


def double_walls(watchers: list[dict], fight: bool) -> set:
    """Tiles where stepping starts a double battle the walk must not enter: without `fight` (fight_trainers), seen by
    two unbeaten trainers at once, both walking up (one battle against both, D-179)."""
    out, seen = set(), set()
    for w in watchers:
        if w.get("trigger"):
            continue        # a battle step trigger: its own stop, never one of two trainers walking up
        if not fight:
            out |= seen & w["tiles"]
        seen |= w["tiles"]
    return out


def fires(rec: dict, elevation: int) -> bool:
    """A coord event runs only for a player on its elevation (0: any elevation). `elevation` is the one the game
    compares (PlayerGetElevation: the last other than 0 and 15, so on a 0 tile the one he came with): see plan_path's
    `crossed`."""
    return rec["elevation"] in (0, elevation)


def map_var(s, key: str | None = None):
    """The game variable reader (n -> value or None) for judging something on map `key` (None: on any map, a gate
    judged before the trip) from state `s`: GameState.var, except that a temporary variable (the engine clears them
    whenever a map loads) reads None unless `key` is the map `s` was read on. A state without variables reads None."""
    var = getattr(s, "var", None) or (lambda n: None)
    if key is not None and key == f"{s.map_group}.{s.map_num}":
        return var
    return lambda n: None if n in TEMP_VARS else var(n)


def armed_values(recs: dict) -> set[tuple[int, int]]:
    """(variable, value) pairs the step triggers of a map (triggers.json records by tile) set: a step on one of them on
    the way can arm another whose variable and value these are."""
    return {(v, val) for rs in recs.values() for r in rs for v, val in (r.get("sets") or {}).get("vars", ())}


def trigger_runs(rec: dict, var, armed: set = frozenset()) -> bool | None:
    """Whether a step trigger's script runs when stepped on now: the engine runs a coord event while its variable equals
    its value (variable 0: on every step). None when `var` (map_var) can not read it, or when another trigger of the map
    sets it to that value (`armed`, armed_values): the walk judges once, before its first press."""
    if not rec["var"]:
        return True
    if (rec["var"], rec["value"]) in armed:
        return None
    v = var(rec["var"])
    return None if v is None else v == rec["value"]


def live_triggers(recs: dict, var) -> dict:
    """`recs` (triggers.json records by tile) without the ones whose variable reads off (trigger_runs False): they are no
    stop, no cost and no watcher. An unread variable keeps the record, and so does one another trigger here can arm."""
    armed = armed_values(recs)
    out = {t: [r for r in rs if trigger_runs(r, var, armed) is not False] for t, rs in recs.items()}
    return {t: rs for t, rs in out.items() if rs}


def trigger_costs(recs: dict, key_items: set[int] | None, var=None) -> dict[tuple[int, int], set[int]]:
    """{tile: elevations} of the step triggers (triggers.json records by tile) plan_path costs: a push-back (free when
    its item is in `key_items`; None: the bag is unread), a room change, an unknown effect or a scripted wild battle. A
    scene or an ambient trigger costs nothing (a trainer battle one is a watcher: Executor._battle_triggers). `var`
    (map_var): a trigger whose variable reads off costs nothing."""
    out: dict[tuple[int, int], set[int]] = {}
    for t, rs in (live_triggers(recs, var) if var else recs).items():
        for r in rs:
            if (r["kind"] in COSTLY_TRIGGERS or (r.get("battle") or {}).get("wild")) \
                    and not (r["kind"] == "push_back" and r["item"] in (key_items or ())):
                out.setdefault(t, set()).add(r["elevation"])
    return out


_OPS = {"==": "is", "!=": "is not", "<": "is below", ">": "is above", "<=": "is at most", ">=": "is at least"}
_DOES = {"push_back": "pushes you back", "map_change": "changes the room's tiles",
         "unknown_effect": "runs a script whose effect is unknown (code the reader can not follow)",
         "unknown": "runs a script whose effect is unknown", "scene": "starts a scene",
         "ambient": "runs an ambient script (weather, a sound or a message)"}


def _cond(c: dict, item_name) -> str:
    if "item" in c:
        return f"{'while' if c['held'] else 'unless'} item {item_name(c['item'])} is in the bag"
    if "flag" in c:
        return f"{'while' if c['set'] else 'unless'} flag {c['flag']} is set"
    if "var" in c:
        return f"while variable {c['var']:#x} {_OPS.get(c['op'], c['op'])} {c['value']}"
    return f"while its {c['check']} check is {'true' if c['taken'] else 'false'}"


_NOT = {"==": "!=", "!=": "==", "<": ">=", ">=": "<", ">": "<=", "<=": ">"}


def _negated(c: dict) -> dict:
    k = next((k for k in ("held", "set", "taken") if k in c), None)
    return {**c, k: not c[k]} if k else {**c, "op": _NOT.get(c.get("op"))}


def _any_of(paths: list[list[dict]], item_name) -> str:
    """"unless ..." or "while ..." for a script that does it on any of `paths` (each: conditions that all hold), "" when
    it always does. A check that only says an earlier branch was not taken is left out: A or (not A and B) is A or B."""
    paths = [list(p) for p in paths]
    while cut := next(((p, c) for p in paths for c in p if [_negated(c)] in paths), None):
        cut[0].remove(cut[1])
    if [] in paths:
        return ""
    paths = [p for i, p in enumerate(paths) if p not in paths[:i] and not any(q != p and all(c in p for c in q) for q in paths)]
    if len(paths) == 1:
        return " and ".join(_cond(c, item_name) for c in paths[0])
    if all(len(p) == 1 and _cond(p[0], item_name).startswith("unless ") for p in paths):
        return "unless " + " and ".join(_cond(p[0], item_name).removeprefix("unless ") for p in paths)

    def holds(c: dict) -> str:
        said = _cond(c, item_name)
        return said.removeprefix("while ") if said.startswith("while ") else \
            said.removeprefix("unless ").replace(" is set", " is not set").replace(" is in the bag", " is not in the bag")
    return " or ".join("while " + " and ".join(map(holds, p)) for p in paths)


def trigger_views(recs, item_name) -> list[dict]:
    """trigger_view of each of `recs` (one tile's), those that differ only in their variable's value as one."""
    groups: list[list[dict]] = []
    for r in recs:
        g = next((g for g in groups if {**g[0], "value": None} == {**r, "value": None}), None)
        g.append(r) if g else groups.append([r])
    return [trigger_view(g[0], item_name, [r["value"] for r in g]) for g in groups]


def trigger_view(rec: dict, item_name, values: list | None = None) -> dict:
    """A triggers.json record as a result shows it: {at, kind, what (plain words), item (its name)?}. `item_name`:
    item id -> name; `values`: every value of its variable it runs at (default the record's own). Says what the tile's script does when it runs, never that it ran."""
    x, y = rec["at"]
    out = {"at": [x, y], "kind": rec["kind"]}
    if int(rec["script"], 16) == 0:         # no script: a weather change (var = the weather)
        return {**out, "what": f"a step trigger at ({x},{y}) changes the weather"}
    what = f"a step trigger at ({x},{y}) {_DOES.get(rec['kind'], _DOES['unknown'])}"
    if rec["kind"] == "scene" and any(b.get("phone_call") for b in rec["branches"]):
        what = f"a step trigger at ({x},{y}) rings a phone call"
    warps = list(dict.fromkeys(f"{w[0]}.{w[1]}" for b in rec["branches"] for w in b.get("warps") or ()))
    if rec["kind"] == "unknown_effect" and warps:          # a scene that ends in a warp: name where it goes
        what = f"a step trigger at ({x},{y}) warps you to map {' or '.join(warps)}" + (
            " (and runs code the reader can not follow)" if any(b.get("specials") or b.get("natives") or b.get("moves_objects")
                                                                 for b in rec["branches"]) else "")
    if rec["kind"] == "push_back":
        if rec["item"] is not None:
            out["item"] = item_name(rec["item"])
            what += f" unless item {out['item']} is in the bag"
        else:
            whens = [b["when"] for b in rec["branches"] if "push_back" in b["classes"]]
            if whens and (when := _any_of(whens, item_name)):
                what += " " + when
    if warps and rec["kind"] != "unknown_effect":           # a push-back (or any kind) with a branch that warps
        what += f"; a branch of it warps you to map {' or '.join(warps)}"
    vals = [str(v) for v in values or [rec["value"]]]
    vals = " or ".join(filter(None, [", ".join(vals[:-1]), vals[-1]]))
    what += f"; it runs only while variable {rec['var']:#x} is {vals}" if rec["var"] else "; it runs on every step"
    return {**out, "what": what}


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
    """New elevation state if (x, y) can be walked onto (land only; underwater, floor and water are one floor, as the
    graph's regions build it), else None.

    `collision_ok` lets a warp, door or arrow-warp goal be entered despite its collision bit (D-039).
    """
    if not world.in_bounds(x, y):
        return None
    if not world.on_map(x, y) and not _offmap_ok(world, x, y):
        return None
    _, coll, elev = world.tile(x, y)
    if coll and not collision_ok:
        return None
    if B.is_water(world.behavior(x, y)) and world.map.map_type != MAP_TYPE_UNDERWATER:
        return None
    if not (cur_elev == 0 or elev in (0, 15) or elev == cur_elev):
        return None
    return cur_elev if elev == 15 else elev     # ObjectEventUpdateElevation: a 0 tile sets 0, only 15 keeps it


def stairs_landing(world: World, x: int, y: int, dx: int, dy: int, bname: str, el: int):
    """A press `bname` from (x, y) that sideways stairs turn diagonal (B.stairs_diagonal): its landing (x, y, elevation);
    None: no diagonal (an ordinary step); False: a diagonal this plan refuses (off the map or onto a collision tile, which
    the game does not check: GetSidewaysStairsCollision overrides the collision of the tile pressed towards; or onto
    water, which would put a walker on a water-encounter tile: the world graph keeps land landings only)."""
    if not world.in_bounds(x + dx, y + dy):
        return None
    diag = B.stairs_diagonal(world.behavior(x, y), world.behavior(x + dx, y + dy), bname)
    if diag is None:
        return None
    lx, ly = x + diag[0], y + diag[1]
    if not world.on_map(lx, ly) or world.tile(lx, ly)[1] or B.is_water(world.behavior(lx, ly)):
        return False
    elev = world.tile(lx, ly)[2]
    return lx, ly, el if elev == 15 else elev       # ObjectEventUpdateElevation, as enter_elevation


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


def ice_run(world: World, x: int, y: int, el: int, d: str, stops, closed: set = frozenset(),
            seen: list | None = None) -> list | None:
    """The tiles (x, y, elevation) ice carries a player on to after a press `d` put him on (x, y) at elevation `el`; []
    when it does not. ForcedMovement_Slip (field_player_avatar.c): on MB_ICE he keeps moving `d`, no input, until he is
    on another tile or the game refuses the next step (a wall, another elevation, an object: `stops`; `closed`: edges
    found refused). He stops there and may then press any way. The last tile may be one a plan never enters on purpose
    (a hole, water without a mismatch): the caller judges it. None: carried where stairs_landing or ledge_landing
    refuses, or a ledge jump whose landing an object holds (ShouldJumpLedge judges no landing); `seen`, when given, gets
    the tiles crossed in that case too. shortcut: a rotating gate on ice is not judged; add it if a ROM has one."""
    dx, dy, bname = _DIRS[d]
    run: list = [] if seen is None else seen
    while world.on_map(x, y) and world.behavior(x, y) == B.MB_ICE and ((x, y), d) not in closed:
        nx, ny = x + dx, y + dy
        land = stairs_landing(world, x, y, dx, dy, bname, el)
        if land is None:
            mb, (_, coll, elev) = world.behavior(nx, ny), world.tile(nx, ny)
            if B.jump_dir(mb) == bname:
                land = ledge_landing(world, nx, ny, dx, dy, bname, el)
                if not land or land[:2] in stops:
                    run.append((nx + dx, ny + dy, el))
                    return None
            elif coll or _mismatch(el, elev) or mb in B.ACRO_BIKE_ONLY or not (
                    world.on_map(nx, ny) or _offmap_ok(world, nx, ny)) or (
                    mb not in B.UNMODELLED and B.directionally_blocked(world.behavior(x, y), mb, bname)):
                break
            else:
                land = nx, ny, el if elev == 15 else elev
        if not land:
            return None
        if land[:2] in stops:
            break
        run.append(land)
        x, y, el = land
    return run


class Way(list):
    """plan_path's directions. `slides`: {index of a press ice carries on: every tile it crosses, the landing last}."""

    def __init__(self, dirs, slides: dict):
        super().__init__(dirs)
        self.slides = slides


# The Mach Bike (expansion 1.9.3 bike.c MachBikeTransition_TrySpeedUp): held straight, the first step is at normal speed,
# the second fast, the third onwards PLAYER_SPEED_FASTEST (bikeFrameCounter 0, 1, 2). A cracked floor entered slower
# drops the player (field_tasks.c CrackedFloorPerStepCallback); a muddy slope holds only a player moving north at that
# speed (field_player_avatar.c ForcedMovement_MuddySlope). So the first such tile is the third step of a straight run
# or later: two run-up steps (the second step's speed-up and the floor callback share a frame; not leaned on).
RIDE_RUN_UP = 2
# frames one step takes at each speed (event_object_movement.c sStepTimes: MOVE_SPEED_NORMAL 16, FAST_1 8, FASTER 4)
RIDE_STEP_FRAMES = (16, 8, 4)
RIDE_GATES = frozenset({B.MB_CRACKED_FLOOR, B.MB_MUDDY_SLOPE})
# never on a dash: a hole drops you, forced movement (ice, walk / slide tiles, a waterfall) takes the bike off its line
RIDE_UNSAFE = frozenset({B.MB_CRACKED_FLOOR_HOLE, B.MB_ICE, B.MB_WATERFALL, *B.ACRO_BIKE_ONLY,
                         *range(B.MB_WALK_EAST, B.MB_TRICK_HOUSE_PUZZLE_8_FLOOR + 1)})
# bike.c GetBikeCollisionAt: a tile where running is not allowed (IsRunningDisallowedByMetatile) is COLLISION_IMPASSABLE
# to a bike. shortcut: the Pacifidlog log bridge (also running-disallowed) is not listed; add it if a dash ever ends on one
BIKE_WALLS = frozenset({B.MB_NO_RUNNING, B.MB_LONG_GRASS, B.MB_HOT_SPRINGS})


def ride_frames(steps: int) -> int:
    """Frames a straight Mach Bike run of `steps` tiles takes from standing, plus a turn in place before it."""
    return RIDE_STEP_FRAMES[0] + sum(RIDE_STEP_FRAMES[min(i, 2)] for i in range(steps))


def ride_lines(world: World, starts, ends, avoid=frozenset()) -> list[dict]:
    """Straight Mach Bike dashes over a cracked floor or up a muddy slope: {start, dir, tiles, gates, end}. From
    `start` (one of `starts`) the bike is held `dir`: RIDE_RUN_UP steps on plain floor, then floor and gate tiles (a
    muddy slope only going up), until a wall (a collision bit, another elevation, a tile a bike collides with, a map
    side with no connection; never a door or an `avoid` tile such as a warp) stops it on `end`, plain floor in `ends`. Held against that wall the bike stays put, so how long the button is held past it
    does not matter. No tile of the line is in `avoid` (objects, trainers' sight, step triggers, warps: a stop on a
    cracked floor drops you)."""
    out = []
    for sx, sy in sorted(starts, key=lambda t: (t[1], t[0])):
        if (sx, sy) in avoid:
            continue            # a warp under the start: the walk onto it would take it (round 6 live, a ladder)
        el0 = world.tile(sx, sy)[2] if world.in_bounds(sx, sy) else 15
        if el0 == 15:
            continue            # the elevation he came with is not known here
        for d, (dx, dy, _b) in _DIRS.items():
            tiles, gates, el = [], [], el0
            x, y = sx, sy
            while True:
                x, y = x + dx, y + dy
                # fieldmap.c GetMapGridBlockAt: past a map side with no connection the grid is undefined or the border
                # block with MAPGRID_COLLISION_MASK: a wall (a side with a connection is a map change)
                edge = not world.on_map(x, y)
                if edge and _offmap_ok(world, x, y):
                    break
                _, coll, elev = world.tile(x, y) if not edge else (0, 1, 0)
                mb = world.behavior(x, y) if not edge else 0
                if coll or _mismatch(el, elev) or mb in BIKE_WALLS:      # the stop
                    # never a door or a warp: held into one, the bike may take it
                    if gates and tiles[-1] not in gates and tiles[-1] in ends and not (
                            (x, y) in avoid or B.is_door(mb) or B.arrow_warp_dir(mb)):
                        out.append({"start": (sx, sy), "dir": d, "tiles": tiles, "gates": gates, "end": tiles[-1]})
                    break
                gate = mb in RIDE_GATES and (mb == B.MB_CRACKED_FLOOR or d == "up")
                nel = enter_elevation(world, x, y, el)
                if (x, y) in avoid or nel is None or mb in RIDE_UNSAFE or (mb in RIDE_GATES and not gate) \
                        or (gate and len(tiles) < RIDE_RUN_UP) or B.jump_dir(mb) or B.current_dir(mb) \
                        or B.is_door(mb) or B.arrow_warp_dir(mb):
                    break
                tiles.append((x, y))
                if gate:
                    gates.append((x, y))
                el = nel
    return out


def _mismatch(cur_elev: int, elev: int) -> bool:
    """IsElevationMismatchAt: elevation 0 (the object's) or a 0/15 tile never mismatches."""
    return cur_elev != 0 and elev not in (0, 15) and elev != cur_elev


def plan_path(world: World, start: tuple[int, int], start_elev: int, goal: tuple[int, int],
              objects: list[Obj], *, avoid_grass: bool = True,
              blocked_edges: set = frozenset(), swim: bool = False, sight: set = frozenset(),
              walls: set = frozenset(), triggers: dict | None = None, crossed: list | None = None,
              climb: bool = False, gates: tuple | None = None, gate_plan: list | None = None) -> list[str] | None:
    """Directions ("up"/"down"/"left"/"right") from start to goal (a Way), or None if unreachable.

    On foot a step onto ice is one move to where the slide ends (ice_run); every tile crossed costs as a step onto it.

    `swim`: the player is surfing. Water is open; a step onto land that mismatches his elevation gets him off
    only onto elevation 3 (CanStopSurfing), and from then on he walks (no way back onto the water). A step
    that does not mismatch (a 0/15 bridge) keeps him surfing. A water current pushes him its way (one-way).
    `sight`: tiles an unbeaten trainer sees; the path avoids them, or crosses as few as it can (SIGHT_COST).
    `walls`: tiles that start a double battle (double_walls); avoided before any sight tile (WALL_COST).
    A warp event that is not the goal costs WALL_COST too, and an arrow warp is never left its way.
    An off-map tile (a connected map's strip) is entered only as the goal.
    `triggers`: {tile: elevations} of step triggers (trigger_costs); one entered at its elevation (0: any) costs
    TRIGGER_COST. `crossed`, when given, is filled with (x, y, elevation) of each tile the path enters (on a 0 tile the
    elevation the player came with: the one a coord event there compares).
    A live object whose template never moves (still_objects) is a wall; any other live object costs NPC_COST. One
    not loaded (known_objects; TravelMixin._known_objects leaves only those that may have moved) is a wall too while a way
    exists; when none does, the plan is made again with it as a cost, still ending a slide on ice.
    On foot a muddy slope is never entered moving north and is left only south (it slides you down: only travel_to's
    Mach Bike dash, ride_lines, goes up one), and an Acro Bike tile (B.ACRO_BIKE_ONLY) or a cracked floor is a wall;
    A cracked floor's hole is a wall on foot and on the bike, except as the goal (the player's own drop). `climb` lifts
    them all (only to say why a goal is unreachable).
    `gates`: (GateRoom, orientations read now) in a rotating-gate room: the search state carries the orientations; a
    step whose move an arm blocks is taken only when that gate turns (GateRoom.move_effect), and the turned
    orientations go on. `gate_plan`, when given, is filled with the orientations after each step. Past GATE_STATES
    states it raises GateSearchLimit."""
    if start == goal:
        return []
    if any(not o.loaded for o in objects):
        path = plan_path(world, start, start_elev, goal, [replace(o, loaded=True) for o in objects], avoid_grass=avoid_grass,
                         blocked_edges=blocked_edges, swim=swim, sight=sight, walls=walls, triggers=triggers,
                         crossed=crossed, climb=climb, gates=gates, gate_plan=gate_plan)
        if path is not None:
            return path
    still = still_objects(world, objects)
    stops = still_objects(world, objects, unloaded=True)
    npcs = {(o.x, o.y) for o in objects if not o.is_follower}
    warp_tiles = {(w.x, w.y) for w in warps(world)}
    triggers = triggers or {}

    def trig(x: int, y: int, el: int) -> float:
        els = triggers.get((x, y))
        return TRIGGER_COST if els and (0 in els or el in els) else 0.0

    def goal_special(x: int, y: int) -> bool:
        if (x, y) in warp_tiles:
            return True
        mb = world.behavior(x, y)
        return B.is_door(mb) or B.arrow_warp_dir(mb) is not None

    def enterable(x: int, y: int, cur_elev: int, surfing: bool, is_goal: bool) -> tuple[int, bool] | None:
        """(new elevation, still surfing) if (x, y) can be entered, else None."""
        if not surfing:
            nel = enter_elevation(world, x, y, cur_elev, collision_ok=is_goal and goal_special(x, y))
            return None if nel is None else (nel, False)
        if not world.in_bounds(x, y) or not (world.on_map(x, y) or _offmap_ok(world, x, y)):
            return None
        _, coll, elev = world.tile(x, y)
        if coll and not (is_goal and goal_special(x, y)):
            return None
        if B.is_water(world.behavior(x, y)) or not _mismatch(cur_elev, elev):
            return (cur_elev if elev == 15 else elev), True
        return (3, False) if elev == 3 else None

    def tile_cost(x: int, y: int, el: int) -> float:
        cost = trig(x, y, el)
        if (x, y) in npcs:
            cost += NPC_COST
        if (x, y) in sight:
            cost += SIGHT_COST
        if (x, y) in walls:
            cost += WALL_COST
        if avoid_grass and world.is_grass(x, y):
            cost += GRASS_COST
        if (x, y) in warp_tiles and (x, y) != goal:
            cost += WALL_COST   # a warp that fires (world.warps: by its tile's behaviour): last resort
        return cost

    def no_end(x: int, y: int, d: str) -> bool:
        """A slide's last tile the game would let him onto but the plan does not."""
        mb = world.behavior(x, y)
        return (mb in B.UNMODELLED or B.jump_dir(mb) is not None
                or (B.is_water(mb) and world.map.map_type != MAP_TYPE_UNDERWATER)
                or (not climb and (mb == B.MB_CRACKED_FLOOR or (mb == B.MB_CRACKED_FLOOR_HOLE and (x, y) != goal)
                                   or (mb == B.MB_MUDDY_SLOPE and d == "up"))))

    def h(x: int, y: int) -> int:
        return abs(x - goal[0]) + abs(y - goal[1])

    tie = count()
    room, orient0 = gates or (None, None)
    collide = solid(world)
    s0 = (start[0], start[1], start_elev, swim, None, orient0)
    best = {s0: 0.0}
    parent: dict = {}
    heap = [(h(*start), next(tie), 0.0, s0)]
    while heap:
        _, _, g, st = heapq.heappop(heap)
        if g > best.get(st, float("inf")):
            continue
        x, y, el, surfing, last, orient = st
        if (x, y) == goal:
            path, tiles, orients, runs = [], [], [], []
            while st in parent:
                prev, d, run = parent[st]
                came, trace = prev[2], []
                for tx, ty, tel in run or (st[:3],):
                    trace.append((tx, ty, tel or came))
                    came = tel or came
                tiles += trace[::-1]
                runs.append([t[:2] for t in run])
                orients.append(st[5])
                st = prev
                path.append(d)
            if crossed is not None:
                crossed[:] = tiles[::-1]
            if gate_plan is not None:
                gate_plan[:] = orients[::-1]
            return Way(path[::-1], {i: r for i, r in enumerate(runs[::-1]) if r})
        if room and len(best) > GATE_STATES:
            raise GateSearchLimit(f"{GATE_STATES} states")
        cur_mb = world.behavior(x, y)
        succ = []
        for d, (dx, dy, bname) in _DIRS.items():
            if ((x, y), d) in blocked_edges:
                continue
            if (x, y) in warp_tiles and B.arrow_warp_dir(cur_mb) == bname:
                continue            # TryArrowWarp: this step leaves the map
            nx, ny = x + dx, y + dy
            if not world.in_bounds(nx, ny):
                continue
            turn = TURN_COST if last is not None and last != d else 0.0
            tmb = world.behavior(nx, ny)
            stairs = None if surfing else stairs_landing(world, x, y, dx, dy, bname, el)
            if stairs is False:
                continue
            if stairs or (B.jump_dir(tmb) is not None and not surfing):
                land = stairs or ledge_landing(world, nx, ny, dx, dy, bname, el,
                                               collision_ok=lambda lx, ly: (lx, ly) == goal and goal_special(lx, ly))
                if land is None or land[:2] in still:
                    continue
                lx, ly, nel = land
                cost = (1.0 if stairs else LEDGE_COST) + turn + tile_cost(lx, ly, nel or el)
                nxt = (lx, ly, nel, False, d, orient)       # a ledge jump is judged before the gates
            else:
                if B.directionally_blocked(cur_mb, tmb, bname) or (nx, ny) in still \
                        or (tmb == B.MB_CRACKED_FLOOR_HOLE and not climb and (nx, ny) != goal):
                    continue            # a hole drops you, on foot and on the bike: only the named goal drops on purpose
                if not surfing and not climb and (tmb in B.ACRO_BIKE_ONLY or tmb == B.MB_CRACKED_FLOOR
                                                  or (tmb == B.MB_MUDDY_SLOPE and d == "up")
                                                  or (cur_mb == B.MB_MUDDY_SLOPE and d != "down")):
                    continue
                ent = enterable(nx, ny, el, surfing, (nx, ny) == goal)
                if ent is None:
                    continue
                turned = orient
                if room and (eff := room.move_effect((nx, ny), d, orient, collide)) is not None:
                    if eff[1] is None:
                        continue            # an arm that can not turn blocks this move
                    turned = eff[1]
                cost = 1.0 + turn + tile_cost(nx, ny, ent[0] or el)   # a 0 tile keeps the elevation a coord event compares
                nxt = (nx, ny, ent[0], ent[1], d, turned)
            run: tuple | list = ()
            if world.behavior(*nxt[:2]) == B.MB_ICE and not nxt[3]:
                on = ice_run(world, *nxt[:3], d, stops, blocked_edges)
                if on is None or (on and no_end(*on[-1][:2], d)):
                    continue
                if on:
                    run, came = [nxt[:3], *on], nxt[2] or el
                    for tx, ty, tel in on:
                        came = tel or came
                        cost += 1.0 + tile_cost(tx, ty, came)
                    nxt = (*on[-1], False, d, nxt[5])
            succ.append((bname, cost, nxt, d, run))
        # ForcedMovement on a current: the push is the only move, unless it is blocked (then input works again)
        forced = [t for t in succ if t[0] == B.current_dir(cur_mb)] if surfing else []
        # the next map's border strip is a map change: only as the last step (a push into it ends the plan)
        succ = [t for t in forced or succ if world.on_map(*t[2][:2]) or t[2][:2] == goal]
        for _b, cost, nxt, d, run in succ:
            ng = g + cost
            if ng < best.get(nxt, float("inf")):
                best[nxt] = ng
                parent[nxt] = (st, d, run)
                heapq.heappush(heap, (ng + h(nxt[0], nxt[1]), next(tie), ng, nxt))
    return None
