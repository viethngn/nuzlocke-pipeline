"""Metatile behaviour constants and predicates.

Ported from pokeemerald-expansion expansion/1.9.3:
  include/constants/metatile_behaviors.h
  src/metatile_behavior.c   (MetatileBehavior_Is* helpers, sTileBitAttributes)
  src/event_object_movement.c (IsMetatileDirectionallyImpassable,
      gOppositeDirectionBlockedMetatileFuncs, gDirectionBlockedMetatileFuncs)
"""
from __future__ import annotations

import functools
from types import SimpleNamespace

LAYOUT_SOURCE = "pokeemerald-expansion expansion/1.9.3"

MB_NORMAL = 0x00
MB_SECRET_BASE_WALL = 0x01
MB_TALL_GRASS = 0x02
MB_LONG_GRASS = 0x03
MB_DEEP_SAND = 0x06
MB_SHORT_GRASS = 0x07
MB_CAVE = 0x08
MB_LONG_GRASS_SOUTH_EDGE = 0x09
MB_NO_RUNNING = 0x0A
MB_INDOOR_ENCOUNTER = 0x0B
MB_MOUNTAIN_TOP = 0x0C
MB_BATTLE_PYRAMID_WARP = 0x0D
MB_MOSSDEEP_GYM_WARP = 0x0E
MB_MT_PYRE_HOLE = 0x0F
MB_POND_WATER = 0x10
MB_INTERIOR_DEEP_WATER = 0x11
MB_DEEP_WATER = 0x12
MB_WATERFALL = 0x13
MB_SOOTOPOLIS_DEEP_WATER = 0x14
MB_OCEAN_WATER = 0x15
MB_PUDDLE = 0x16
MB_SHALLOW_WATER = 0x17
MB_NO_SURFACING = 0x19
MB_STAIRS_OUTSIDE_ABANDONED_SHIP = 0x1B
MB_SHOAL_CAVE_ENTRANCE = 0x1C
MB_ICE = 0x20
MB_SAND = 0x21
MB_SEAWEED = 0x22
MB_ASHGRASS = 0x24
MB_FOOTPRINTS = 0x25
MB_THIN_ICE = 0x26
MB_CRACKED_ICE = 0x27
MB_HOT_SPRINGS = 0x28
MB_LAVARIDGE_GYM_B1F_WARP = 0x29
MB_SEAWEED_NO_SURFACING = 0x2A
MB_REFLECTION_UNDER_BRIDGE = 0x2B
MB_IMPASSABLE_EAST = 0x30
MB_IMPASSABLE_WEST = 0x31
MB_IMPASSABLE_NORTH = 0x32
MB_IMPASSABLE_SOUTH = 0x33
MB_IMPASSABLE_NORTHEAST = 0x34
MB_IMPASSABLE_NORTHWEST = 0x35
MB_IMPASSABLE_SOUTHEAST = 0x36
MB_IMPASSABLE_SOUTHWEST = 0x37
MB_JUMP_EAST = 0x38
MB_JUMP_WEST = 0x39
MB_JUMP_NORTH = 0x3A
MB_JUMP_SOUTH = 0x3B
MB_JUMP_NORTHEAST = 0x3C
MB_JUMP_NORTHWEST = 0x3D
MB_JUMP_SOUTHEAST = 0x3E
MB_JUMP_SOUTHWEST = 0x3F
MB_WALK_EAST = 0x40
MB_WALK_WEST = 0x41
MB_WALK_NORTH = 0x42
MB_WALK_SOUTH = 0x43
MB_SLIDE_EAST = 0x44
MB_SLIDE_WEST = 0x45
MB_SLIDE_NORTH = 0x46
MB_SLIDE_SOUTH = 0x47
MB_TRICK_HOUSE_PUZZLE_8_FLOOR = 0x48
MB_EASTWARD_CURRENT = 0x50
MB_WESTWARD_CURRENT = 0x51
MB_NORTHWARD_CURRENT = 0x52
MB_SOUTHWARD_CURRENT = 0x53
MB_NON_ANIMATED_DOOR = 0x60
MB_LADDER = 0x61
MB_EAST_ARROW_WARP = 0x62
MB_WEST_ARROW_WARP = 0x63
MB_NORTH_ARROW_WARP = 0x64
MB_SOUTH_ARROW_WARP = 0x65
MB_CRACKED_FLOOR_HOLE = 0x66
MB_AQUA_HIDEOUT_WARP = 0x67
MB_LAVARIDGE_GYM_1F_WARP = 0x68
MB_ANIMATED_DOOR = 0x69
MB_UP_ESCALATOR = 0x6A
MB_DOWN_ESCALATOR = 0x6B
MB_WATER_DOOR = 0x6C
MB_WATER_SOUTH_ARROW_WARP = 0x6D
MB_DEEP_SOUTH_WARP = 0x6E
MB_BRIDGE_OVER_OCEAN = 0x70
MB_BRIDGE_OVER_POND_LOW = 0x71
MB_BRIDGE_OVER_POND_MED = 0x72
MB_BRIDGE_OVER_POND_HIGH = 0x73
MB_FORTREE_BRIDGE = 0x78
MB_BRIDGE_OVER_POND_HIGH_EDGE_1 = 0x7C
MB_BRIDGE_OVER_POND_HIGH_EDGE_2 = 0x7D
MB_UNUSED_BRIDGE = 0x7E
MB_BIKE_BRIDGE_OVER_BARRIER = 0x7F
MB_COUNTER = 0x80
MB_PC = 0x83
MB_TELEVISION = 0x86
MB_PETALBURG_GYM_DOOR = 0x8D
MB_BERRY_TREE_SOIL = 0xA0
MB_IMPASSABLE_SOUTH_AND_NORTH = 0xC0
MB_IMPASSABLE_WEST_AND_EAST = 0xC1
MB_SECRET_BASE_BREAKABLE_DOOR = 0xBE
MB_MUDDY_SLOPE = 0xD0
MB_BUMPY_SLOPE = 0xD1
MB_CRACKED_FLOOR = 0xD2
MB_ISOLATED_VERTICAL_RAIL = 0xD3
MB_ISOLATED_HORIZONTAL_RAIL = 0xD4
MB_VERTICAL_RAIL = 0xD5
MB_HORIZONTAL_RAIL = 0xD6
MB_INVALID = 0xFF

# Behaviours 1.9.3 does not have, in its MB_UNUSED_* slots (a fork may fill those slots its own way: Seaglass does). An
# engine whose data names them (pipeline/rom/data/expansion_<v>_metatile_behaviors.json plus the ROM's engine patch)
# has MapData.behavior return them as EXT | id (behavior_map), so every other engine reads exactly the ids above.
EXT = 0x100
# pokeemerald-expansion 1.15.2 include/constants/metatile_behaviors.h (exp1152)
MB_STRENGTH_BUTTON = EXT | 0x23
MB_FAST_WATER = EXT | 0x2C
MB_CYCLING_ROAD_WATER = EXT | 0x2D
MB_SIDEWAYS_STAIRS_RIGHT_SIDE = EXT | 0x49
MB_SIDEWAYS_STAIRS_LEFT_SIDE = EXT | 0x4A
MB_SIDEWAYS_STAIRS_RIGHT_SIDE_TOP = EXT | 0x4B
MB_SIDEWAYS_STAIRS_LEFT_SIDE_TOP = EXT | 0x4C
MB_SIDEWAYS_STAIRS_RIGHT_SIDE_BOTTOM = EXT | 0x4D
MB_SIDEWAYS_STAIRS_LEFT_SIDE_BOTTOM = EXT | 0x4E
MB_ROCK_STAIRS = EXT | 0x4F
MB_SPIN_RIGHT = EXT | 0x54
MB_SPIN_LEFT = EXT | 0x55
MB_SPIN_UP = EXT | 0x56
MB_SPIN_DOWN = EXT | 0x57
MB_STOP_SPINNING = EXT | 0x58
MB_CYCLING_ROAD_PULL_DOWN = EXT | 0xC8
MB_CYCLING_ROAD_PULL_DOWN_GRASS = EXT | 0xC9
MB_UP_RIGHT_STAIR_WARP = EXT | 0xEB
MB_UP_LEFT_STAIR_WARP = EXT | 0xEC
MB_DOWN_RIGHT_STAIR_WARP = EXT | 0xED
MB_DOWN_LEFT_STAIR_WARP = EXT | 0xEE
MB_ROCK_CLIMB = EXT | 0xEF
# fork behaviours a ROM's engine patch may name (the ids its header gives them)
MB_TALL_GRASS_IMPASSABLE_NORTH = EXT | 0xD7
MB_CAVE_IMPASSABLE_NORTH = EXT | 0xD8
MB_HEADBUTT_TREE = EXT | 0xF0
MB_WATER_NORTH_ARROW_WARP = EXT | 0xF1
MB_BRIDGE_OVER_ICE = EXT | 0xF2

# Sideways stairs (hns src/metatile_behavior.c IsSidewaysStairs*): stairs_blocked and stairs_diagonal
_STAIRS_LEFT = frozenset({MB_SIDEWAYS_STAIRS_LEFT_SIDE, MB_SIDEWAYS_STAIRS_LEFT_SIDE_BOTTOM})
_STAIRS_RIGHT = frozenset({MB_SIDEWAYS_STAIRS_RIGHT_SIDE, MB_SIDEWAYS_STAIRS_RIGHT_SIDE_BOTTOM})
_STAIRS_LEFT_ANY = _STAIRS_LEFT | {MB_SIDEWAYS_STAIRS_LEFT_SIDE_TOP}
_STAIRS_RIGHT_ANY = _STAIRS_RIGHT | {MB_SIDEWAYS_STAIRS_RIGHT_SIDE_TOP}
_STAIRS_TOP = frozenset({MB_SIDEWAYS_STAIRS_LEFT_SIDE_TOP, MB_SIDEWAYS_STAIRS_RIGHT_SIDE_TOP})
_STAIRS_BOTTOM = frozenset({MB_SIDEWAYS_STAIRS_LEFT_SIDE_BOTTOM, MB_SIDEWAYS_STAIRS_RIGHT_SIDE_BOTTOM})
SIDEWAYS_STAIRS = _STAIRS_LEFT_ANY | _STAIRS_RIGHT_ANY
# Get{Left,Right}SideStairsDirection (hns src/field_player_avatar.c:2265-2293): a horizontal press goes diagonally
_LEFT_DIAG = {"west": (-1, 1), "east": (1, -1)}        # DIR_SOUTHWEST, DIR_NORTHEAST
_RIGHT_DIAG = {"west": (-1, -1), "east": (1, 1)}       # DIR_NORTHWEST, DIR_SOUTHEAST


def stairs_blocked(cur: int, nxt: int, direction: str) -> bool:
    """The seven sideways-stairs rules GetCollisionAtCoords applies before any other (hns src/event_object_movement.c
    :6900-6916): a step from behaviour `cur` onto `nxt` going `direction` is COLLISION_IMPASSABLE."""
    d = direction
    return ((nxt == MB_SIDEWAYS_STAIRS_LEFT_SIDE_TOP and d == "east")
            or (nxt == MB_SIDEWAYS_STAIRS_RIGHT_SIDE_TOP and d == "west")
            or (nxt == MB_SIDEWAYS_STAIRS_RIGHT_SIDE_BOTTOM and d in ("east", "south"))
            or (nxt == MB_SIDEWAYS_STAIRS_LEFT_SIDE_BOTTOM and d in ("west", "south"))
            or (cur in _STAIRS_TOP and d == "north")
            or (cur not in _STAIRS_TOP and d == "south" and nxt in _STAIRS_TOP)
            or (cur not in _STAIRS_BOTTOM and d == "north" and nxt in _STAIRS_BOTTOM))


def stairs_diagonal(cur: int, nxt: int, direction: str) -> tuple[int, int] | None:
    """(dx, dy) when a press `direction` from behaviour `cur` towards a tile of behaviour `nxt` moves diagonally
    (GetSidewaysStairsCollision, hns src/event_object_movement.c:6796-6838, then directionOverwrite); else None (an
    ordinary step, or one stairs_blocked refuses). The diagonal move ignores the collision of the tile pressed towards
    (COLLISION_SIDEWAYS_STAIRS_TO_* turns it into COLLISION_NONE); only an object on the landing tile stops it."""
    d = direction
    if d not in ("east", "west") or stairs_blocked(cur, nxt, d) or is_water(nxt):
        return None
    if nxt in _STAIRS_LEFT:
        return None if d == "west" and cur != nxt else _LEFT_DIAG[d]
    if nxt in _STAIRS_RIGHT:
        return None if d == "east" and cur != nxt else _RIGHT_DIAG[d]
    if cur in _STAIRS_LEFT_ANY:
        return _LEFT_DIAG[d] if d == "west" and nxt != cur else None
    if cur in _STAIRS_RIGHT_ANY:
        return _RIGHT_DIAG[d] if d == "east" and nxt != cur else None
    return None


# Movement the tools do not model, so never planned onto (directionally_blocked): spin
# tiles are forced movement (metatile_behavior.c IsForcedMovementTile, field_player_avatar.c sForcedMovementFuncs);
# the cycling-road pull drags a bike rider down (bike.c IsCyclingRoadPullDownTile); Rock Climb needs its field move
# (field_control_avatar.c EventScript_UseRockClimb); a bridge over ice is ice at elevation 3 or lower (the fork's
# metatile_behavior.c IsIce). MB_ROCK_STAIRS only slows the walk (ObjectMovingOnRockStairs) and MB_STOP_SPINNING
# only ends a spin: both walkable.
UNMODELLED = frozenset({MB_SPIN_RIGHT, MB_SPIN_LEFT, MB_SPIN_UP, MB_SPIN_DOWN,
                        MB_CYCLING_ROAD_PULL_DOWN, MB_CYCLING_ROAD_PULL_DOWN_GRASS, MB_ROCK_CLIMB, MB_BRIDGE_OVER_ICE})


def behavior_map(profile) -> dict[int, int]:
    """{ROM behaviour id: EXT | id} for the behaviours above the profile's engine data names; {} for an engine with no
    behaviour data (1.9.3, vanilla), whose ids are this module's."""
    return _behavior_map(getattr(profile, "rom_id", None), getattr(profile, "layout", None),
                         (getattr(profile, "mechanics", None) or {}).get("engine"))


# shortcut: cached per (ROM, layout, engine) for the process (every map decode asks); a re-extract needs a restart
@functools.cache
def _behavior_map(rom_id, layout, engine) -> dict[int, int]:
    from pipeline.rom.engine import EngineError, load_engine_data
    try:
        ids = load_engine_data("metatile_behaviors", SimpleNamespace(
            rom_id=rom_id, layout=layout, mechanics={"engine": engine} if engine else {}))["ids"]
    except EngineError:
        return {}
    out = {}
    for name, raw in ids.items():
        mine = globals().get(name)
        if isinstance(mine, int) and mine & 0xFF != raw:
            # shortcut: one id per name; an engine that moves a 1.9.3 id or puts one of these elsewhere needs a table
            raise ValueError(f"metatile behaviour {name} is 0x{raw:02X} on {engine}, this module has 0x{mine & 0xFF:02X}")
        if isinstance(mine, int) and mine >= EXT:
            out[raw] = mine
    return out


# CheckAcroBikeCollision (field_player_avatar.c, sAcroBikeTrickMetatiles): on these a walker collides (a wheelie hop
# or a rail the Acro Bike rides): a wall on foot whatever the tile's collision bit.
ACRO_BIKE_ONLY = frozenset({MB_BUMPY_SLOPE, MB_ISOLATED_VERTICAL_RAIL, MB_ISOLATED_HORIZONTAL_RAIL, MB_VERTICAL_RAIL,
                            MB_HORIZONTAL_RAIL})
# ForcedMovement_MuddySlope: a muddy slope pushes the player south unless he moves north at the fastest speed (the Mach
# Bike at full speed): on foot it is crossed only downhill, sliding to its foot.
# MB_CRACKED_FLOOR holds only the Mach Bike at speed: a `mach` gate travel_to rides (D-207), a wall on foot (D-206)
HOLE_HINT = "a hole in a cracked floor: stepping on it drops you to the floor below (on foot and on the bike)"
CRACKED_FLOOR_HINT = ("a cracked floor: on foot you fall to the floor below; only the Mach Bike at full speed crosses "
                      "it (travel_to rides it there)")

# MetatileBehavior_IsDiveable / MetatileBehavior_IsUnableToEmerge (metatile_behavior.c; values from
# include/constants/metatile_behaviors.h). Without BUGFIX a water door does not stop emerging.
DIVEABLE = frozenset({MB_INTERIOR_DEEP_WATER, MB_DEEP_WATER, MB_SOOTOPOLIS_DEEP_WATER})
UNABLE_TO_EMERGE = frozenset({MB_NO_SURFACING, MB_SEAWEED_NO_SURFACING})

# sTileBitAttributes entries carrying TILE_FLAG_SURFABLE (metatile_behavior.c).
_SURFABLE = frozenset({
    MB_POND_WATER, MB_INTERIOR_DEEP_WATER, MB_DEEP_WATER, MB_WATERFALL,
    MB_SOOTOPOLIS_DEEP_WATER, MB_OCEAN_WATER, MB_NO_SURFACING, MB_SEAWEED,
    MB_SEAWEED_NO_SURFACING, MB_EASTWARD_CURRENT, MB_WESTWARD_CURRENT,
    MB_NORTHWARD_CURRENT, MB_SOUTHWARD_CURRENT, MB_WATER_DOOR,
    MB_WATER_SOUTH_ARROW_WARP, 0x6F,  # MB_UNUSED_6F
})
# 1.15.2 and fork sTileBitAttributes entries with TILE_FLAG_SURFABLE (exp1152 metatile_behavior.c:138-139, the fork's :142)
_SURFABLE_EXT = frozenset({MB_FAST_WATER, MB_CYCLING_ROAD_WATER, MB_WATER_NORTH_ARROW_WARP})

_EAST_BLOCKED = frozenset({MB_IMPASSABLE_EAST, MB_IMPASSABLE_NORTHEAST,
                           MB_IMPASSABLE_SOUTHEAST, MB_IMPASSABLE_WEST_AND_EAST,
                           MB_SECRET_BASE_BREAKABLE_DOOR})
_WEST_BLOCKED = frozenset({MB_IMPASSABLE_WEST, MB_IMPASSABLE_NORTHWEST,
                           MB_IMPASSABLE_SOUTHWEST, MB_IMPASSABLE_WEST_AND_EAST,
                           MB_SECRET_BASE_BREAKABLE_DOOR})
_NORTH_BLOCKED = frozenset({MB_IMPASSABLE_NORTH, MB_IMPASSABLE_NORTHEAST,
                            MB_IMPASSABLE_NORTHWEST, MB_IMPASSABLE_SOUTH_AND_NORTH,
                            MB_TALL_GRASS_IMPASSABLE_NORTH, MB_CAVE_IMPASSABLE_NORTH})   # the fork's IsNorthBlocked
_SOUTH_BLOCKED = frozenset({MB_IMPASSABLE_SOUTH, MB_IMPASSABLE_SOUTHEAST,
                            MB_IMPASSABLE_SOUTHWEST, MB_IMPASSABLE_SOUTH_AND_NORTH})

_BLOCKED = {"north": _NORTH_BLOCKED, "south": _SOUTH_BLOCKED,
            "east": _EAST_BLOCKED, "west": _WEST_BLOCKED}
_OPPOSITE = {"north": "south", "south": "north", "east": "west", "west": "east"}


# Floor that does nothing to a walker crossing it, for a press held over several tiles. A list of what is allowed: an id
# not here (a warp, forced movement, a one-way edge, a fork's own use of an unused slot) is never held over.
PLAIN = frozenset({MB_NORMAL, MB_SHORT_GRASS, MB_NO_RUNNING, MB_MOUNTAIN_TOP, MB_PUDDLE, MB_SHALLOW_WATER, MB_SAND,
                   MB_FOOTPRINTS, MB_REFLECTION_UNDER_BRIDGE})


def is_water(mb: int) -> bool:
    """MetatileBehavior_IsSurfableWaterOrUnderwater."""
    return mb in _SURFABLE or mb in _SURFABLE_EXT


def is_tall_grass(mb: int) -> bool:
    return mb in (MB_TALL_GRASS, MB_LONG_GRASS)


# The hand lists used when the profile has no tile_attributes table (an older profile, or a ROM where it was not found).
HAND_LAND = frozenset({MB_TALL_GRASS, MB_LONG_GRASS, MB_CAVE, MB_INDOOR_ENCOUNTER})
HAND_WATER = frozenset(_SURFABLE - {MB_WATERFALL})


# MetatileBehavior_IsBridgeOverWater (expansion 1.9.3 metatile_behavior.c): a surfer under one of these meets the
# map's water encounters (wild_encounter.c StandardWildEncounter: surfing && IsBridgeOverWater); a walker on it does not
BRIDGE_OVER_WATER = frozenset({MB_BRIDGE_OVER_OCEAN, MB_BRIDGE_OVER_POND_LOW, MB_BRIDGE_OVER_POND_MED,
                               MB_BRIDGE_OVER_POND_HIGH, MB_BRIDGE_OVER_POND_HIGH_EDGE_1,
                               MB_BRIDGE_OVER_POND_HIGH_EDGE_2, MB_UNUSED_BRIDGE, MB_BIKE_BRIDGE_OVER_BARRIER})


def encounter_kind(attrs: dict | None, mb: int) -> str | None:
    """"land" / "water" when a wild battle can start on behaviour `mb`, else None. `attrs` is the profile's
    tile_attributes (sTileBitAttributes): MetatileBehavior_IsLandWildEncounter = has encounters and not surfable,
    IsWaterWildEncounter = both (wild_encounter.c). None: the hand lists. A bridge over water is "water" either way: the
    engine's water check for a surfer there; callers judge water only for a surfer (or an unknown surf state)."""
    if mb in BRIDGE_OVER_WATER:
        return "water"
    if attrs is None:
        return "land" if mb in HAND_LAND else "water" if mb in HAND_WATER else None
    raw = mb & 0xFF                     # the ROM's id (behavior_map keeps it in the low byte)
    if raw not in attrs["encounter"]:
        return None
    return "water" if raw in attrs["surfable"] else "land"


def is_grass(attrs: dict | None, mb: int) -> bool:
    """A land encounter tile a walk can go around (tall grass, sand, ash): not a cave's or an indoor room's floor,
    where every floor tile holds encounters."""
    return mb not in (MB_CAVE, MB_INDOOR_ENCOUNTER, MB_CAVE_IMPASSABLE_NORTH) and encounter_kind(attrs, mb) == "land"


def is_door(mb: int) -> bool:
    """Warp-style doors/ladders (project definition; wider than the game's IsDoor)."""
    return mb in (MB_NON_ANIMATED_DOOR, MB_ANIMATED_DOOR, MB_WATER_DOOR, MB_LADDER)


# IsWarpMetatileBehavior (expansion 1.9.3 field_control_avatar.c): a step onto a warp event's tile takes the warp only
# when the tile's behaviour is one of these (doors, ladders, escalators, holes, the gym warps; MB_BRIDGE_OVER_OCEAN is
# IsUnionRoomWarp). Any other warp event is only where another warp lands (a landing point), never taken by a step.
WARP_BEHAVIORS = frozenset({MB_ANIMATED_DOOR, MB_LADDER, MB_UP_ESCALATOR, MB_DOWN_ESCALATOR, MB_NON_ANIMATED_DOOR,
                            MB_WATER_DOOR, MB_DEEP_SOUTH_WARP, MB_LAVARIDGE_GYM_B1F_WARP, MB_LAVARIDGE_GYM_1F_WARP,
                            MB_AQUA_HIDEOUT_WARP, MB_MT_PYRE_HOLE, MB_MOSSDEEP_GYM_WARP, MB_BRIDGE_OVER_OCEAN})


def fires_warp(mb: int) -> bool:
    """A warp event on a tile of behaviour `mb` can be taken: stepped onto (WARP_BEHAVIORS) or pressed on (an arrow
    warp, TryArrowWarp)."""
    return mb in WARP_BEHAVIORS or arrow_warp_dir(mb) is not None


def arrow_warp_dir(mb: int) -> str | None:
    """Direction you must press to take an arrow warp, per MetatileBehavior_Is*ArrowWarp."""
    if mb == MB_EAST_ARROW_WARP:
        return "east"
    if mb == MB_WEST_ARROW_WARP:
        return "west"
    if mb in (MB_NORTH_ARROW_WARP, MB_STAIRS_OUTSIDE_ABANDONED_SHIP, MB_WATER_NORTH_ARROW_WARP):
        return "north"
    # IsDirectionalStairWarpMetatileBehavior (exp1152 field_screen_effect.c): pressed east or west on the tile, as an
    # arrow warp (field_player_avatar.c CheckForPlayerAvatarCollision, COLLISION_STAIR_WARP)
    if mb in (MB_UP_RIGHT_STAIR_WARP, MB_DOWN_RIGHT_STAIR_WARP):
        return "east"
    if mb in (MB_UP_LEFT_STAIR_WARP, MB_DOWN_LEFT_STAIR_WARP):
        return "west"
    if mb in (MB_SOUTH_ARROW_WARP, MB_WATER_SOUTH_ARROW_WARP, MB_SHOAL_CAVE_ENTRANCE):
        return "south"
    return None


def current_dir(mb: int) -> str | None:
    """Direction a water current (MB_*WARD_CURRENT, the ForcedMovement table) pushes a surfer; None off a current."""
    # a waterfall is in that table too (ForcedMovement_PushedSouthByCurrent): a surfer on it goes down, no prompt
    return {MB_EASTWARD_CURRENT: "east", MB_WESTWARD_CURRENT: "west", MB_NORTHWARD_CURRENT: "north",
            MB_SOUTHWARD_CURRENT: "south", MB_WATERFALL: "south"}.get(mb)


def jump_dir(mb: int) -> str | None:
    return {MB_JUMP_EAST: "east", MB_JUMP_WEST: "west",
            MB_JUMP_NORTH: "north", MB_JUMP_SOUTH: "south"}.get(mb)


def directionally_blocked(cur_mb: int, target_mb: int, direction: str) -> bool:
    """IsMetatileDirectionallyImpassable: moving `direction` from a tile with
    behaviour cur_mb to one with target_mb.

    Mirrors the 1.9.3 tables, indexed by DIR_SOUTH=1, NORTH=2, WEST=3, EAST=4:
    gOppositeDirectionBlockedMetatileFuncs = {South, North, West, East}Blocked
    applied to the current tile, and gDirectionBlockedMetatileFuncs =
    {North, South, East, West}Blocked applied to the target. So moving D tests
    Is<D>Blocked(cur) or Is<opposite D>Blocked(target).
    """
    if direction not in _BLOCKED:
        raise ValueError(f"bad direction {direction!r}")
    if target_mb in UNMODELLED or stairs_blocked(cur_mb, target_mb, direction):
        return True                     # never planned (UNMODELLED), or a sideways-stairs rule
    return (cur_mb in _BLOCKED[direction]
            or target_mb in _BLOCKED[_OPPOSITE[direction]])
