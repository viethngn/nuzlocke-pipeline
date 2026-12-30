from pipeline.exec.navigator import plan_path
from pipeline.state.reader import Obj
from pipeline.world import behaviors as B
from pipeline.world.mapdata import MapData, ObjectEvent, Warp
from pipeline.world.world import World

W, H = 8, 6
GW = W + 15


def make_world(cells=None, behaviours=None, sides=(), warps=()):
    """cells: {(x,y): (collision, elevation)}; behaviours: {(x,y): behaviour}.
    Metatile id = 1 + index of behaviour, behaviour table built per distinct value."""
    grid = [0] * (GW * (H + 14))
    behs = {0: 0}
    behaviours = {**{(w.x, w.y): B.MB_NON_ANIMATED_DOOR for w in warps}, **(behaviours or {})}    # a warp: a door
    for (x, y), v in behaviours.items():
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
    cells.update({(x, y): (1, 0) for x in range(0, W) for y in range(1, H)})   # no 0 tile to step off and reset on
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


def _long_way_round():
    """Row 0 x 0..2 is the short way (object on (1,0)); the way round goes down column 0, along row 5, up column 7
    and back along row 3 and up column 2: 22 steps against 2."""
    open_ = {(0, 0), (1, 0), (2, 0)} | {(0, y) for y in range(6)} | {(x, 5) for x in range(8)} \
        | {(7, y) for y in range(3, 6)} | {(x, 3) for x in range(2, 8)} | {(2, y) for y in range(4)}
    return make_world({(x, y): (1, 0) for x in range(W) for y in range(H) if (x, y) not in open_})


def _with_template(w, movement_type):
    w.map.objects = [ObjectEvent(local_id=1, graphics_id=0, x=1, y=0, elevation=0, script=0, flag_id=0,
                                 movement_type=movement_type)]
    return w


def test_an_object_that_never_moves_is_a_wall_a_wanderer_a_cost():
    face_down, wander = 8, 2      # MOVEMENT_TYPE_FACE_DOWN, MOVEMENT_TYPE_WANDER_AROUND
    p = plan_path(_with_template(_long_way_round(), face_down), (0, 0), 0, (2, 0), [obj(1, 0)])
    assert p is not None and len(p) == 22
    assert plan_path(_with_template(_long_way_round(), wander), (0, 0), 0, (2, 0), [obj(1, 0)]) == ["right"] * 2
    # no template for the live object: a cost as today; an unknown movement type too
    assert plan_path(_long_way_round(), (0, 0), 0, (2, 0), [obj(1, 0)]) == ["right"] * 2
    assert plan_path(_with_template(_long_way_round(), 0x99), (0, 0), 0, (2, 0), [obj(1, 0)]) == ["right"] * 2


def test_a_still_object_with_no_way_round_closes_the_way_at_its_live_position():
    cells = {(x, y): (1, 0) for x in range(1, 4) for y in range(H) if y != 1}
    w = _with_template(make_world(cells), 7)       # template at (1, 0); it stands at (2, 1) now
    assert plan_path(w, (0, 1), 0, (4, 1), [obj(2, 1)]) is None
    assert plan_path(w, (0, 1), 0, (4, 1), [obj(2, 1, True)]) == ["right"] * 4      # the follower is never one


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


def _sea(land_elev=3, water_elev=1, extra_beh=None):
    """Columns 0-3 water (elevation `water_elev`), 4-7 land (elevation `land_elev`)."""
    beh = {(x, y): B.MB_OCEAN_WATER for x in range(4) for y in range(H)}
    beh.update(extra_beh or {})
    cells = {(x, y): (0, water_elev if x < 4 else land_elev) for x in range(W) for y in range(H)}
    return make_world(cells, beh)


def test_surfer_gets_ashore_onto_elevation_3():
    """Surfing, the player stands at the water's elevation (1); the game lets him off only onto elevation-3 land."""
    assert plan_path(_sea(), (2, 0), 1, (5, 0), [], swim=True) == ["right"] * 3
    assert plan_path(_sea(land_elev=4), (2, 0), 1, (5, 0), [], swim=True) is None


def test_ashore_the_surfer_walks_and_cannot_reenter_water():
    assert plan_path(_sea(), (5, 0), 3, (2, 0), [], swim=False) is None
    # water (3, 0) and (3, 5) joined only over the land column 4: landing ends the surf, so no way back on
    cells = {(x, y): (0, 1 if x < 4 else 3) for x in range(W) for y in range(H)}
    cells.update({(x, y): (1, 1) for x in range(3) for y in range(H)})
    cells.update({(3, y): (1, 1) for y in range(1, H - 1)})
    beh = {(x, y): B.MB_OCEAN_WATER for x in range(4) for y in range(H)}
    w = make_world(cells, beh)
    assert plan_path(w, (3, 0), 1, (4, 5), [], swim=True) == ["right"] + ["down"] * 5
    assert plan_path(w, (3, 0), 1, (3, 5), [], swim=True) is None


def test_surfer_passes_a_bridge_without_landing():
    """Elevation 15 (a bridge) makes no elevation mismatch: the surfer goes on over it, still surfing."""
    beh = {(x, 0): B.MB_OCEAN_WATER for x in range(W) if x != 3}
    beh[(3, 0)] = B.MB_BRIDGE_OVER_OCEAN
    cells = {(x, y): (0 if y == 0 else 1, 15 if x == 3 else 1) for x in range(W) for y in range(H)}
    assert plan_path(make_world(cells, beh), (1, 0), 1, (5, 0), [], swim=True) == ["right"] * 4


def test_current_is_one_way():
    """A westward current pushes the surfer west: he can ride it west but not cross it east."""
    beh = {(x, y): B.MB_OCEAN_WATER for x in range(W) for y in range(H)}
    beh.update({(x, y): B.MB_WESTWARD_CURRENT for x in range(2, 6) for y in range(H)})
    cells = {(x, y): (0, 1) for x in range(W) for y in range(H)}
    w = make_world(cells, beh)
    assert plan_path(w, (0, 2), 1, (7, 2), [], swim=True) is None
    assert plan_path(w, (7, 2), 1, (0, 2), [], swim=True) == ["left"] * 7
    # a calm lane through the current is taken going east
    beh.update({(x, 4): B.MB_OCEAN_WATER for x in range(2, 6)})
    p = plan_path(make_world(cells, beh), (0, 2), 1, (7, 2), [], swim=True)
    assert p is not None and p.count("down") == 2 and p.count("up") == 2


def test_current_into_a_wall_gives_control_back():
    beh = {(x, y): B.MB_OCEAN_WATER for x in range(W) for y in range(H)}
    beh[(3, 2)] = B.MB_WESTWARD_CURRENT
    cells = {(x, y): (0, 1) for x in range(W) for y in range(H)}
    cells[(2, 2)] = (1, 1)
    assert plan_path(make_world(cells, beh), (3, 2), 1, (3, 0), [], swim=True) == ["up", "up"]


def _bridge_stair():
    """Row 0: x0 elevation 3, x1 an elevation-0 stair, x2-x3 elevation 4, x4-x6 a 15 bridge, x7 elevation 4; walls below
    (the shape of Route 120's bridge west end, stair (7,15))."""
    elev = [3, 0, 4, 4, 15, 15, 15, 4]
    cells = {(x, 0): (0, e) for x, e in enumerate(elev)}
    cells.update({(x, y): (1, 0) for x in range(W) for y in range(1, H)})
    return make_world(cells)


def test_an_elevation_0_tile_resets_the_elevation():
    """ObjectEventUpdateElevation: stepping onto an elevation-0 tile sets the player's elevation to 0 (only 15 keeps
    it), and 0 matches anything: the stair joins elevation 4 and elevation 3, both ways."""
    w = _bridge_stair()
    assert plan_path(w, (7, 0), 4, (0, 0), []) == ["left"] * 7
    assert plan_path(w, (0, 0), 3, (7, 0), []) == ["right"] * 7


def test_surfer_onto_an_elevation_0_tile_takes_elevation_0():
    """A surfer stepping onto a 0 tile (no mismatch) stays surfing at elevation 0, which then matches the next tile."""
    beh = {(x, 0): B.MB_OCEAN_WATER for x in range(3)}
    cells = {(x, 0): (0, e) for x, e in enumerate([1, 1, 1, 0, 4, 4, 4, 4])}
    cells.update({(x, y): (1, 0) for x in range(W) for y in range(1, H)})
    assert plan_path(make_world(cells, beh), (0, 0), 1, (5, 0), [], swim=True) == ["right"] * 5


def test_a_surfer_goes_down_a_waterfall_but_never_up_it():
    """A waterfall pushes a surfer south (ForcedMovement_PushedSouthByCurrent); up needs the Waterfall field move."""
    beh = {(0, y): B.MB_OCEAN_WATER for y in range(H)} | {(0, 2): B.MB_WATERFALL}
    cells = {(0, y): (0, 1) for y in range(H)} | {(x, y): (1, 0) for x in range(1, W) for y in range(H)}
    w = make_world(cells, beh)
    assert plan_path(w, (0, 0), 1, (0, 4), [], swim=True) == ["down"] * 4
    assert plan_path(w, (0, 4), 1, (0, 0), [], swim=True) is None


def test_route_120_bridge_west_end_on_the_rom():
    """The real stair: Route 120's bridge (15,15), elevation 4, walks west over the elevation-0 tile (7,15) to (6,15)."""
    import pytest
    from tests.test_world_graph import ROM_FILE, SEAGLASS
    if not ROM_FILE.exists():
        pytest.skip("Seaglass ROM not present")
    from pipeline.rom.extract.maps import list_maps
    from pipeline.rom.profile import load_profile
    from pipeline.world.graph import MapSource, _make_world
    from pipeline.world.mapdata import MAP_HEADER_SIZE, decode_map_header, read_grid
    from pipeline.world.rom_image import RomImage
    rom = RomImage(ROM_FILE)
    m = next(m for m in list_maps(rom, load_profile(SEAGLASS)) if (m.group, m.num) == (0, 35))
    md = decode_map_header(rom, rom.bytes_at(m.header_addr, MAP_HEADER_SIZE))
    w = _make_world(MapSource("0.35", md, read_grid(rom, md)))
    assert w.tile(7, 15)[2] == 0
    assert plan_path(w, (15, 15), 4, (6, 15), []) == ["left"] * 9


def _visits(start, path):
    x, y, out = *start, []
    for d in path:
        x, y = x + {"up": 0, "down": 0, "left": -1, "right": 1}[d], y + {"up": -1, "down": 1, "left": 0, "right": 0}[d]
        out.append((x, y))
    return out


def test_non_goal_warp_is_avoided_when_a_detour_exists():
    w = make_world(warps=[Warp(2, 0, 0, 0, 1, 1)])
    path = plan_path(w, (0, 0), 0, (4, 0), [])
    assert path is not None and (2, 0) not in _visits((0, 0), path)


def test_non_goal_warp_is_crossed_in_a_one_tile_corridor():
    w = make_world({(x, 1): (1, 0) for x in range(W)}, warps=[Warp(2, 0, 0, 0, 1, 1)])
    assert plan_path(w, (0, 0), 0, (4, 0), []) == ["right"] * 4


def test_never_leave_an_arrow_warp_its_way():
    warps = [Warp(3, 3, 0, 0, 1, 1)]
    w = make_world(behaviours={(3, 3): B.MB_SOUTH_ARROW_WARP}, warps=warps)
    path = plan_path(w, (3, 3), 0, (3, 5), [])
    assert path is not None and path[0] != "down"
    walled = make_world({(2, 3): (1, 0), (4, 3): (1, 0), (3, 2): (1, 0)},
                        behaviours={(3, 3): B.MB_SOUTH_ARROW_WARP}, warps=warps)
    assert plan_path(walled, (3, 3), 0, (3, 5), []) is None


def test_path_stays_on_the_map_until_the_connection_step():
    w = make_world({(x, 1): (1, 0) for x in range(7)}, sides={"west"})
    path = plan_path(w, (0, 2), 0, (0, 0), [])
    assert path is not None and (7, 1) in _visits((0, 2), path)
    assert all(x >= 0 for x, _ in _visits((0, 2), path))
    assert plan_path(w, (1, 2), 0, (-1, 2), []) == ["left"] * 2


def test_surfer_reaches_an_offmap_goal():
    beh = {(x, y): B.MB_OCEAN_WATER for x in range(-7, 4) for y in range(H)}
    w = make_world(behaviours=beh, sides={"west"})
    assert plan_path(w, (1, 2), 0, (-1, 2), [], swim=True) == ["left"] * 2


def test_ledge_onto_a_non_goal_warp_takes_the_detour():
    w = make_world(behaviours={(2, 2): B.MB_JUMP_SOUTH}, warps=[Warp(2, 3, 0, 0, 1, 1)])
    path = plan_path(w, (2, 1), 0, (2, 4), [])
    assert path is not None and (2, 3) not in _visits((2, 1), path)


def test_a_current_into_the_border_strip_ends_the_plan():
    beh = {(x, y): B.MB_OCEAN_WATER for x in range(-7, W) for y in range(H)}
    beh[(0, 2)] = B.MB_WESTWARD_CURRENT
    w = make_world(behaviours=beh, sides={"west"})
    assert plan_path(w, (0, 2), 0, (0, 0), [], swim=True) is None
    path = plan_path(w, (1, 2), 0, (0, 0), [], swim=True)
    assert path is not None and (0, 2) not in _visits((1, 2), path)


def test_a_ledge_into_the_border_strip_only_as_the_goal():
    w = make_world(behaviours={(0, 2): B.MB_JUMP_WEST}, sides={"west"})
    assert plan_path(w, (1, 2), 0, (-1, 2), []) == ["left"]
    assert plan_path(w, (1, 2), 0, (-2, 2), []) is None


# -- step triggers (Task 18)
from pipeline.exec.navigator import trigger_costs, trigger_view  # noqa: E402


def trig(at, kind="push_back", item=None, elevation=3, var=0x4003, value=0, branches=None, script="0x082898BD"):
    if branches is None:
        branches = [{"when": [{"item": item, "held": False}] if item else [], "classes": [kind],
                     "moves_player": kind == "push_back", "message": True}]
    return {"at": list(at), "elevation": elevation, "var": var, "value": value, "script": script, "kind": kind,
            "kinds": [kind], "item": item, "branches": branches}


GOGGLES = 734


def _fenced():
    """A wall down x=3 open only at y=0 (the trigger) and y=5: the way round is 10 steps longer."""
    return make_world({(3, y): (1, 3) for y in range(1, 5)} | {(x, y): (0, 3) for x in range(W) for y in range(H)
                                                                if x != 3 or y in (0, 5)})


def test_a_push_back_without_its_item_is_gone_round_and_with_it_crossed():
    recs = {(3, 0): [trig((3, 0), item=GOGGLES)]}
    p = plan_path(_fenced(), (0, 0), 3, (6, 0), [], triggers=trigger_costs(recs, set()))
    assert len(p) == 16 and "down" in p
    p = plan_path(_fenced(), (0, 0), 3, (6, 0), [], triggers=trigger_costs(recs, {GOGGLES}))
    assert p == ["right"] * 6
    # unread bag (None): it costs
    assert len(plan_path(_fenced(), (0, 0), 3, (6, 0), [], triggers=trigger_costs(recs, None))) == 16


def test_a_trigger_is_never_a_wall():
    w = make_world({(3, y): (1, 3) for y in range(1, H)} | {(x, y): (0, 3) for x in range(W) for y in range(H)
                                                            if x != 3 or y == 0})
    for kind in ("push_back", "map_change", "unknown_effect", "unknown"):
        recs = {(3, 0): [trig((3, 0), kind=kind)]}
        assert plan_path(w, (0, 0), 3, (6, 0), [], triggers=trigger_costs(recs, set())) == ["right"] * 6


def test_scene_and_ambient_cost_nothing():
    for kind in ("scene", "ambient"):
        assert trigger_costs({(3, 0): [trig((3, 0), kind=kind)]}, set()) == {}
        assert plan_path(_fenced(), (0, 0), 3, (6, 0), [],
                         triggers=trigger_costs({(3, 0): [trig((3, 0), kind=kind)]}, set())) == ["right"] * 6


def test_a_trigger_on_another_elevation_costs_nothing():
    recs = {(3, 0): [trig((3, 0), kind="map_change", elevation=4)]}
    assert plan_path(_fenced(), (0, 0), 3, (6, 0), [], triggers=trigger_costs(recs, set())) == ["right"] * 6
    recs = {(3, 0): [trig((3, 0), kind="map_change", elevation=0)]}     # 0: any elevation
    assert len(plan_path(_fenced(), (0, 0), 3, (6, 0), [], triggers=trigger_costs(recs, set()))) == 16


def test_a_trigger_on_an_elevation_0_tile_fires_for_the_elevation_the_player_came_with():
    """PlayerGetElevation is the last elevation other than 0 and 15: on a 0 tile, the one of the tile before."""
    w = _fenced()
    w.grid[(0 + 7) * GW + 3 + 7] &= ~(0xF << 12)                 # the gap at (3, 0) is an elevation-0 tile
    recs = {(3, 0): [trig((3, 0), kind="map_change", elevation=3)]}
    crossed = []
    assert len(plan_path(w, (0, 0), 3, (6, 0), [], triggers=trigger_costs(recs, set()), crossed=crossed)) == 16
    assert len(plan_path(w, (0, 0), 3, (2, 0), [], crossed=crossed)) == 2
    assert plan_path(w, (2, 0), 3, (3, 0), [], crossed=crossed) == ["right"] and crossed == [(3, 0, 3)]


def test_crossed_lists_each_entered_tile_with_its_elevation():
    crossed = []
    assert plan_path(make_world(), (0, 0), 0, (2, 0), [], crossed=crossed) == ["right", "right"]
    assert crossed == [(1, 0, 0), (2, 0, 0)]


def test_trigger_view_says_the_condition_in_plain_words():
    names = {GOGGLES: "Go-Goggles"}.get
    v = trigger_view(trig((16, 40), item=GOGGLES), lambda i: names(i, f"item {i}"))
    assert v == {"at": [16, 40], "kind": "push_back", "item": "Go-Goggles",
                 "what": "a step trigger at (16,40) pushes you back unless item Go-Goggles is in the bag; "
                         "it runs only while variable 0x4003 is 0"}
    flag = trig((1, 1), branches=[{"when": [{"flag": 149, "set": False}], "classes": ["push_back"]},
                                  {"when": [{"flag": 149, "set": True}], "classes": ["scene"]}])
    assert trigger_view(flag, str)["what"].startswith("a step trigger at (1,1) pushes you back unless flag 149 is set;")
    var = trig((1, 1), var=0, branches=[{"when": [{"var": 0x4093, "op": "!=", "value": 2}], "classes": ["push_back"]}])
    assert trigger_view(var, str)["what"] == ("a step trigger at (1,1) pushes you back while variable 0x4093 is not 2; "
                                               "it runs on every step")
    for kind in ("unknown_effect", "unknown"):
        assert "whose effect is unknown" in trigger_view(trig((1, 1), kind=kind), str)["what"]
    weather = trig((17, 38), kind="ambient", var=8, script="0x00000000")
    assert trigger_view(weather, str)["what"] == "a step trigger at (17,38) changes the weather"


def test_a_chain_of_checks_reads_as_one_condition_and_records_by_value_as_one():
    """Heart & Soul 0.14 (27,10): "unless flag 88 is set or while flag 88 is set and unless flag 551 is set or ..."."""
    from pipeline.exec.navigator import trigger_views
    f = lambda n, on: {"flag": n, "set": on}  # noqa: E731
    push = [[f(88, False)], [f(88, True), f(551, False)], [f(88, True), f(551, True), f(511, False)]]
    chain = [{"when": w, "classes": ["push_back"]} for w in push]
    recs = [trig((27, 10), var=0x4091, value=v, branches=chain) for v in (1, 2, 4)]
    assert [v["what"] for v in trigger_views(recs, str)] == [
        "a step trigger at (27,10) pushes you back unless flag 88 is set and flag 551 is set and flag 511 is set; "
        "it runs only while variable 0x4091 is 1, 2 or 4"]
    always = trig((1, 1), branches=[{"when": [f(5, on)], "classes": ["push_back"]} for on in (True, False)])
    assert trigger_view(always, str)["what"].startswith("a step trigger at (1,1) pushes you back;")
    two = trig((1, 1), branches=[{"when": [f(1, True), f(2, False)], "classes": ["push_back"]},
                                 {"when": [f(3, False)], "classes": ["push_back"]}])
    assert "while flag 1 is set and flag 2 is not set or while flag 3 is not set;" in trigger_view(two, str)["what"]


def test_a_trigger_that_warps_names_the_map_it_warps_to():
    """Review of 109c74a: a scene that warps read as "code the reader can not follow"."""
    rec = trig((1, 1), kind="unknown_effect", branches=[{"when": [], "classes": ["unknown_effect"], "warps": [[1, 2, 3, 4, 5]],
                                                          "specials": [], "natives": [], "moves_objects": []}])
    assert trigger_view(rec, str)["what"].startswith("a step trigger at (1,1) warps you to map 1.2;")
    push = trig((1, 1), kind="push_back", item=None, branches=[
        {"when": [], "classes": ["push_back"]}, {"when": [], "classes": ["unknown_effect"], "warps": [[3, 4, 0, 1, 1]]}])
    what = trigger_view(push, str)["what"]
    assert what.startswith("a step trigger at (1,1) pushes you back") and "a branch of it warps you to map 3.4" in what


def test_sand_with_the_encounter_bit_is_avoided_like_grass():
    """Round 1 fault 15: desert sand starts wild battles; the ROM's tile table says so, the hand list did not."""
    w = make_world(behaviours={(x, 0): 0x25 for x in range(1, 4)})
    assert plan_path(w, (0, 0), 0, (4, 0), []) == ["right"] * 4             # by the hand list sand is floor
    w.tile_attrs = {"encounter": [0x25], "surfable": []}
    assert plan_path(w, (0, 0), 0, (4, 0), [])[0] == "down"


def test_a_muddy_slope_is_crossed_only_downhill_and_an_acro_bike_tile_is_a_wall():
    """Live fault (Route 111): MB_MUDDY_SLOPE (0xD0) was floor both ways; the walk wandered 100 steps and failed.
    ForcedMovement_MuddySlope slides a walker south; CheckAcroBikeCollision makes a bumpy slope or a rail a wall."""
    slope = {(2, y): B.MB_MUDDY_SLOPE for y in (1, 2)}
    walls = {(x, y): (1, 0) for x in (1, 3) for y in (1, 2)}         # a slope column between two walls
    w = make_world(walls, slope)
    assert plan_path(w, (2, 0), 0, (2, 3), []) == ["down"] * 3
    w = make_world({**walls, **{(x, 1): (1, 0) for x in range(W) if x != 2}}, slope)   # the slope is the only way up
    assert plan_path(w, (2, 3), 0, (2, 0), []) is None
    assert plan_path(w, (2, 3), 0, (2, 0), [], climb=True) is not None
    bumpy = make_world({(x, 1): (1, 0) for x in range(W) if x != 2}, {(2, 1): B.MB_BUMPY_SLOPE})
    assert plan_path(bumpy, (2, 0), 0, (2, 2), []) is None and plan_path(bumpy, (2, 2), 0, (2, 0), []) is None


# -- Task 15 (round 5): a trigger is judged by its own variable when it can be read
def test_a_push_back_whose_variable_reads_off_costs_nothing_in_plan_path():
    recs = {(3, 0): [trig((3, 0), var=0x4050, value=0)]}
    p = plan_path(_fenced(), (0, 0), 3, (6, 0), [], triggers=trigger_costs(recs, set(), lambda n: 1))
    assert p == ["right"] * 6
    for var in (lambda n: 0, lambda n: None, None):            # on, unread, or no reader (an old caller): it costs
        assert len(plan_path(_fenced(), (0, 0), 3, (6, 0), [], triggers=trigger_costs(recs, set(), var))) == 16


def test_map_var_reads_a_temporary_variable_only_on_the_map_it_was_read_on():
    import struct

    from pipeline.exec.navigator import map_var
    from pipeline.state.reader import GameState

    s = GameState(frame=0, mode="overworld", map_group=3, map_num=1, x=0, y=0, party=[], facing="down", objects=[])
    assert map_var(s, "3.1")(0x4050) is None                   # an old profile: no vars read
    b = bytearray(0x200)
    struct.pack_into("<H", b, 2 * 3, 5)
    struct.pack_into("<H", b, 2 * 0x50, 9)
    s.vars = bytes(b)
    assert map_var(s, "3.1")(0x4003) == 5 and map_var(s, "3.2")(0x4003) is None and map_var(s)(0x4003) is None
    assert map_var(s, "3.2")(0x4050) == 9 and map_var(s)(0x4050) == 9


# -- Task 17 (round 5): rotating gates, planned over the orientations read live
def _gate_corridor(extra_walls=()):
    """Wall column x=4 open at (4,2) and (4,3), (3,3) walled: the only way east crosses the left edge of (4,2), where the
    N arm of an L1 gate pivoting at (4,3)'s top-left corner lies (made-up gate)."""
    walls = {(4, y) for y in range(H) if y not in (2, 3)} | {(3, 3), *extra_walls}
    return make_world({t: (1, 0) for t in walls})


def test_a_gate_arm_on_the_only_way_is_pushed_and_the_plan_carries_the_turn():
    from tests.test_gates import L1, room
    r, gp = room((4, 3, L1, 0)), []
    assert plan_path(_gate_corridor(), (0, 2), 0, (7, 2), [], gates=(r, (0,)), gate_plan=gp) == ["right"] * 7
    assert gp == [(0,)] * 3 + [(1,)] * 4                  # the step into (4,2) turns it clockwise


def test_a_gate_whose_swing_is_walled_closes_the_way():
    from tests.test_gates import L1, room
    w = _gate_corridor({(4, 3)})                          # (4,3) is in the arm's swing
    assert plan_path(w, (0, 2), 0, (7, 2), [], gates=(room((4, 3, L1, 0)), (0,))) is None
    assert plan_path(w, (0, 2), 0, (7, 2), []) == ["right"] * 7       # gate-blind, the arm is not seen


_TWO_GATE_WALLS = [(0, 1), (0, 3), (0, 4), (1, 2), (1, 5), (2, 2), (2, 3), (2, 4), (4, 0), (4, 4), (5, 1), (5, 4), (6, 5),
                   (7, 2), (7, 3)]


def test_two_gates_where_the_first_must_be_pushed_twice():
    """Made-up room (found by search, each push checked necessary): gate 0 (shape 11, at 270) must turn twice and gate
    1 (shape 9) once; with gate 0 allowed only one turn, or gate 1 held, there is no way."""
    from tests.test_gates import TABLES, GateRoom, puzzle
    w = make_world({t: (1, 0) for t in _TWO_GATE_WALLS})
    p, o = puzzle((7, 1, 11, 3), (4, 2, 9, 0)), (3, 0)
    r, gp = GateRoom(p, TABLES), []
    path = plan_path(w, (0, 0), 0, (7, 0), [], gates=(r, o), gate_plan=gp)
    assert path is not None
    seq = [o, *gp]
    assert [t for a, b in zip(seq, seq[1:]) for t in r.turns(a, b)] == [
        {"gate": 1, "at": [4, 2], "from": 0, "to": 3}, {"gate": 0, "at": [7, 1], "from": 3, "to": 0},
        {"gate": 0, "at": [7, 1], "from": 0, "to": 1}]

    class Once(GateRoom):
        def move_effect(self, dest, d, orient, solid):
            e = super().move_effect(dest, d, orient, solid)
            return (0, None) if e and e[1] and e[0] == 0 and orient[0] != 3 else e

    class Held(GateRoom):
        def move_effect(self, dest, d, orient, solid):
            e = super().move_effect(dest, d, orient, solid)
            return (1, None) if e and e[0] == 1 else e
    assert plan_path(w, (0, 0), 0, (7, 0), [], gates=(Once(p, TABLES), o)) is None
    assert plan_path(w, (0, 0), 0, (7, 0), [], gates=(Held(p, TABLES), o)) is None


def test_the_gate_search_is_bounded(monkeypatch):
    import pytest

    import pipeline.exec.navigator as nav
    from pipeline.world.gates import GateSearchLimit
    from tests.test_gates import L1, room
    monkeypatch.setattr(nav, "GATE_STATES", 10)
    with pytest.raises(GateSearchLimit):
        plan_path(_gate_corridor(), (0, 2), 0, (7, 2), [], gates=(room((4, 3, L1, 0)), (0,)))
    assert plan_path(_gate_corridor(), (0, 2), 0, (7, 2), []) is not None    # no gates: no bound


def test_fortree_gym_from_the_door_to_the_leader_over_the_gates_read_on_entry():
    """The real puzzle (12.1) from the ROM with Task 2's entry bytes: a way from the door (15,24) to the leader's tile
    (15,2) exists only by turning gates (item 293 found 99 steps); replaying it move by move agrees with the plan."""
    import pytest
    from tests.test_world_graph import ROM_FILE, SEAGLASS
    if not ROM_FILE.exists():
        pytest.skip("Seaglass ROM not present")
    from pipeline.exec.navigator import DELTA
    from pipeline.rom.extract.gates import find_gate_puzzles, find_gate_tables
    from pipeline.rom.extract.maps import list_maps
    from pipeline.rom.profile import load_profile
    from pipeline.world.gates import GateRoom, solid
    from pipeline.world.graph import MapSource, _make_world
    from pipeline.world.mapdata import MAP_HEADER_SIZE, decode_map_header, read_grid
    from pipeline.world.rom_image import RomImage
    rom = RomImage(ROM_FILE)
    maps = list_maps(rom, load_profile(SEAGLASS))
    tables = find_gate_tables(rom)
    r = GateRoom(find_gate_puzzles(rom, tables, maps)["puzzles"]["12.1"], tables)
    m = next(m for m in maps if (m.group, m.num) == (12, 1))
    md = decode_map_header(rom, rom.bytes_at(m.header_addr, MAP_HEADER_SIZE))
    w = _make_world(MapSource("12.1", md, read_grid(rom, md)))
    o = r.orient_from_vars({0x4000: 0x0201, 0x4001: 0x0101, 0x4002: 0x0000, 0x4003: 0x0200}.get)
    gp = []
    path = plan_path(w, (15, 24), w.tile(15, 24)[2], (15, 2), [], gates=(r, o), gate_plan=gp)
    assert path is not None and 90 <= len(path) <= 110 and gp[-1] != o
    x, y, cur = 15, 24, o
    for d, want in zip(path, gp):
        x, y = x + DELTA[d][0], y + DELTA[d][1]
        eff = r.move_effect((x, y), d, cur, solid(w))
        assert eff is None or eff[1] is not None
        cur = cur if eff is None else eff[1]
        assert cur == want
    assert len(plan_path(w, (15, 24), w.tile(15, 24)[2], (15, 2), [])) < len(path)   # gate-blind: through the arms


# -- Task 7b (round 6, D-207): the Mach Bike's straight dash over cracked floors and up muddy slopes
def _strip(gate=B.MB_CRACKED_FLOOR, top_wall=True, extra=None):
    """Column x=2 between walls: floor (2,5)..(2,3), the gate tile at (2,2), floor (2,1), a wall at (2,0)."""
    cells = {(x, y): (1, 0) for x in (1, 3) for y in range(H)}
    if top_wall:
        cells[(2, 0)] = (1, 0)
    return make_world(cells, {(2, 2): gate, **(extra or {})})


def test_a_ride_line_runs_up_two_tiles_crosses_the_strip_and_ends_against_a_wall():
    """bike.c MachBikeTransition_TrySpeedUp: the first step is at normal speed, the second fast, the third onwards at
    PLAYER_SPEED_FASTEST (bikeFrameCounter 2); field_tasks.c CrackedFloorPerStepCallback drops a player who enters a
    cracked floor slower than that, and a held direction against a wall stops the bike (Bike_SetBikeStill)."""
    from pipeline.exec.navigator import ride_lines
    below, above = {(2, y) for y in (3, 4, 5)}, {(2, 1)}
    (line,) = ride_lines(_strip(), below, above)
    assert (line["start"], line["dir"], line["end"], line["gates"]) == ((2, 5), "up", (2, 1), [(2, 2)])
    assert line["tiles"] == [(2, 4), (2, 3), (2, 2), (2, 1)]
    assert ride_lines(_strip(), {(2, 4), (2, 3)}, above) == []          # one step of run-up (or none) is too slow
    # a map side with no connection is a wall (fieldmap.c GetMapGridBlockAt); one with a connection is a map change
    (edge,) = ride_lines(_strip(top_wall=False), below, above | {(2, 0)})
    assert edge["end"] == (2, 0)
    open_north = _strip(top_wall=False)
    open_north.connection_sides = {"north"}
    assert ride_lines(open_north, below, above | {(2, 0)}) == []
    # a door, or a warp (passed in `avoid`), never stops the dash: held into it the bike may take it
    assert ride_lines(_strip(extra={(2, 0): B.MB_ANIMATED_DOOR}), below, above) == []
    assert ride_lines(_strip(), below, above, avoid={(2, 0)}) == []
    assert ride_lines(_strip(), below, above, avoid={(2, 1)}) == []     # an object (a trainer's sight, a trigger) on it
    assert ride_lines(_strip(), below, above, avoid={(2, 5)}) == []     # a warp on the start (round 6 live: a ladder)
    assert ride_lines(_strip(extra={(2, 1): B.MB_CRACKED_FLOOR_HOLE}), below, above | {(2, 1)}) == []
    row = make_world({**{(x, y): (1, 0) for x in range(W) for y in (1, 3)}, (0, 2): (1, 0)}, {(4, 2): B.MB_CRACKED_FLOOR})
    (west,) = ride_lines(row, {(5, 2), (6, 2), (7, 2)}, {(1, 2), (2, 2), (3, 2)})      # any way, not only north
    assert (west["start"], west["dir"], west["end"]) == ((7, 2), "left", (1, 2))


def test_a_muddy_slope_is_ridden_only_up_and_only_after_the_run_up():
    """field_player_avatar.c ForcedMovement_MuddySlope: the slope holds only a player moving north at
    PLAYER_SPEED_FASTEST; any other way slides him south."""
    from pipeline.exec.navigator import ride_lines
    w = _strip(B.MB_MUDDY_SLOPE)
    (line,) = ride_lines(w, {(2, y) for y in (3, 4, 5)}, {(2, 1)})
    assert (line["start"], line["dir"], line["gates"]) == ((2, 5), "up", [(2, 2)])
    assert ride_lines(w, {(2, 4), (2, 3)}, {(2, 1)}) == []
    assert ride_lines(_strip(B.MB_MUDDY_SLOPE, top_wall=False), {(2, 1), (2, 0)}, {(2, 3), (2, 4), (2, 5)}) == []



def _meant(text, env):
    """A trigger condition's plain words judged for the values `env` ({(kind, id): value}), as a reader takes them."""
    import re

    from pipeline.exec.navigator import _OPS
    is_ = {"is": "==", **{v: k for k, v in _OPS.items()}}
    ops = {"==": int.__eq__, "!=": int.__ne__, "<": int.__lt__, ">": int.__gt__, "<=": int.__le__, ">=": int.__ge__}

    def atom(t):
        if m := re.fullmatch(r"(item|flag) (\d+) is (not )?(?:set|in the bag)", t):
            return env[m[1], int(m[2])] != bool(m[3])
        if m := re.fullmatch(r"variable (0x\w+) (is(?: not| below| above| at most| at least)?) (\d+)", t):
            return ops[is_[m[2]]](env["var", int(m[1], 16)], int(m[3]))
        m = re.fullmatch(r"its (.+) check is (true|false)", t)
        return env["check", m[1]] == (m[2] == "true")

    def part(p):
        word, rest = p.split(" ", 1)
        return all(map(atom, rest.split(" and "))) == (word == "while")
    return not text or any(all(map(part, re.split(r" and (?=while |unless )", alt)))
                           for alt in re.split(r" or (?=while |unless )", text))


def _same_condition(paths):
    from itertools import product

    from pipeline.exec.navigator import _any_of
    says = {"item": "held", "flag": "set", "check": "taken"}
    ops = {"==": int.__eq__, "!=": int.__ne__, "<": int.__lt__, ">": int.__gt__, "<=": int.__le__, ">=": int.__ge__}
    key = lambda c: next((k, c[k]) for k in ("item", "flag", "var", "check") if k in c)  # noqa: E731
    text, dom = _any_of(paths, str), {}
    for c in (c for p in paths for c in p):
        dom.setdefault(key(c), set()).update({c["value"] + d for d in (-1, 0, 1)} if "var" in c else {True, False})
    for vals in product(*dom.values()):
        env = dict(zip(dom, vals))
        real = any(all(ops[c["op"]](env[key(c)], c["value"]) if "var" in c else env[key(c)] == c[says[key(c)[0]]]
                       for c in p) for p in paths)
        assert _meant(text, env) == real, (text, paths, env)


def test_the_simplified_condition_means_what_the_branches_mean():
    """Every value of every variable, over handmade branch lists and every push-back of the extracted ROMs."""
    import json
    from pathlib import Path
    f = lambda n, on: {"flag": n, "set": on}  # noqa: E731
    i = lambda n, on: {"item": n, "held": on}  # noqa: E731
    v = lambda op, n: {"var": 0x4001, "op": op, "value": n}  # noqa: E731
    g = lambda on: {"check": "GENDER", "taken": on}  # noqa: E731
    for paths in ([[]], [[f(1, True)], [f(1, False)]], [[f(1, True)], [f(1, False), i(2, False)]],
                  [[f(1, False)], [f(1, True), i(2, False)], [f(1, True), i(2, True), v("<", 3)]],
                  [[v("==", 2)], [v("!=", 2), v("==", 4)], [v("!=", 2), v("!=", 4), g(True)]],
                  [[f(1, True), f(2, False)], [f(1, False), f(2, True)]], [[f(1, False), i(2, False)]],
                  [[v(">=", 2), g(False)], [v("<", 2), f(3, False)]]):
        _same_condition(paths)
    for file in (Path(__file__).parents[1] / "roms").glob("*/extracted/triggers.json"):     # git-ignored: none on a clone
        for r in (r for rs in json.loads(file.read_text()).values() for r in rs):
            if whens := [b["when"] for b in r["branches"] if "push_back" in b["classes"]]:
                _same_condition(whens)
