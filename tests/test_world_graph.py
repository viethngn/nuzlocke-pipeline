from collections import deque

import pytest

from pipeline.paths import rom_dir
from pipeline.world import behaviors as B
from pipeline.world.graph import Graph, MapSource, build_graph, build_graph_from_sources
from pipeline.world.mapdata import Connection, MapData, ObjectEvent, Warp
from pipeline.world.rom_image import RomImage

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")

# Synthetic maps: a tile's metatile id is its behaviour, so the attribute table is the identity.
ATTRS = b"".join(i.to_bytes(2, "little") for i in range(512))
CHARS = {".": (B.MB_NORMAL, 0, 3), "#": (B.MB_NORMAL, 1), "~": (B.MB_OCEAN_WATER, 0, 1), "o": (B.MB_NORMAL, 0),
         "F": (B.MB_WATERFALL, 0), "v": (B.MB_JUMP_SOUTH, 0), "d": (B.MB_ANIMATED_DOOR, 1),
         "^": (B.MB_NORMAL, 0, 4), "<": (B.MB_WESTWARD_CURRENT, 0), "=": (B.MB_NORMAL, 0, 15)}   # optional third: elevation


def make_map(key, rows, warps=(), connections=(), objects=()):
    h, w = len(rows), len(rows[0])
    grid = []
    for row in rows:
        for ch in row:
            beh, coll, *el = CHARS[ch]
            grid.append(beh | (coll << 10) | ((el[0] if el else 0) << 12))
    md = MapData(layout_ptr=0, width=w, height=h, primary_attrs=ATTRS, secondary_attrs=bytes(1024),
                 warps=list(warps), connections=list(connections), objects=list(objects))
    return MapSource(key, md, grid)


def warp(x, y, group, num, warp_id=0):
    return Warp(x=x, y=y, elevation=0, warp_id=warp_id, dest_group=group, dest_num=num)


def obj(x, y, script=0, flag=0, movement=2, local_id=1):
    """movement 2 (MOVEMENT_TYPE_WANDER_AROUND) by default: an object that may move."""
    return ObjectEvent(local_id=local_id, graphics_id=0, x=x, y=y, elevation=0, script=script, flag_id=flag,
                       movement_type=movement)


def edges_of(g, **kw):
    return [e for e in g.edges if all(e[k] == v for k, v in kw.items())]


def test_warp_edge():
    a = make_map("0.0", ["....", "...."], warps=[warp(1, 1, 0, 1, 0)])
    b = make_map("0.1", ["..", ".."], warps=[warp(1, 0, 0, 0, 0)])
    g = build_graph_from_sources([a, b])
    (e,) = edges_of(g, kind="warp", map="0.0")
    assert (e["from"], e["to"], e["gate"], e["at"]) == ("0.0:0", "0.1:0", None, [1, 1])
    assert not g.dropped


def test_bad_warp_dest_reported():
    a = make_map("0.0", ["...."], warps=[warp(1, 0, 5, 5, 0), warp(2, 0, 0, 1, 7)])
    b = make_map("0.1", ["..", ".."], warps=[warp(0, 0, 0, 0, 0)])
    g = build_graph_from_sources([a, b])
    assert not edges_of(g, kind="warp", map="0.0")
    assert [(d["map"], d["reason"], d["at"]) for d in g.dropped] == [
        ("0.0", "bad_warp_dest", [1, 0]), ("0.0", "bad_warp_dest", [2, 0])]


def test_dynamic_warp_is_not_a_bad_dest():
    a = make_map("0.0", ["...."], warps=[warp(1, 0, 127, 127, 255)])
    g = build_graph_from_sources([a])
    assert not g.dropped and not g.edges


def test_connection_edge_uses_offset():
    # a's only walkable top tile is x=2; with offset 1 it lands on b's x=1 (bottom row).
    a = make_map("0.0", ["##.#", "...."], connections=[Connection("north", 1, 0, 1)])
    b = make_map("0.1", ["####", "####", "#..#"], connections=[Connection("south", -1, 0, 0)])
    g = build_graph_from_sources([a, b])
    (e,) = edges_of(g, kind="connection", map="0.0")
    assert (e["from"], e["to"], e["at"]) == ("0.0:0", "0.1:0", [2, 0])
    # b's x=1 bottom tile is a's x=2 minus the offset; the reverse edge exists too
    (r,) = edges_of(g, kind="connection", map="0.1")
    assert (r["from"], r["to"]) == ("0.1:0", "0.0:0")


def test_surf_gate_to_water_region():
    a = make_map("0.0", ["..~~", "..~~"])
    g = build_graph_from_sources([a])
    kinds = {n["id"]: n["kind"] for n in g.nodes}
    assert sorted(kinds.values()) == ["land", "water"]
    (to_water,) = edges_of(g, kind="gate", gate="surf")
    assert kinds[to_water["from"]] == "land" and kinds[to_water["to"]] == "water"
    assert to_water["at"] == [1, 0]
    (back,) = edges_of(g, kind="gate", gate=None)
    assert (back["from"], back["to"]) == (to_water["to"], to_water["from"]) and back["at"] == [2, 0]


def test_waterfall_gate_joins_water_regions():
    a = make_map("0.0", ["~~", "FF", "~~"])
    g = build_graph_from_sources([a])
    falls = edges_of(g, kind="gate", gate="waterfall")
    assert {(e["from"], e["to"]) for e in falls} == {("0.0:0", "0.0:1"), ("0.0:1", "0.0:0")}


def test_ledge_is_one_way():
    a = make_map("0.0", ["...", "vvv", "..."])
    g = build_graph_from_sources([a])
    (e,) = edges_of(g, kind="gate", gate="ledge")
    assert (e["from"], e["to"]) == ("0.0:0", "0.0:1") and e["at"][1] == 0
    assert not edges_of(g, kind="gate", gate="ledge", **{"from": "0.0:1"})


def test_flag_clear_gate_from_blocking_object():
    a = make_map("0.0", ["#.#", "#.#", "#.#"], objects=[obj(1, 1, flag=77)])
    g = build_graph_from_sources([a])
    es = edges_of(g, kind="gate")
    assert {(e["from"], e["to"], e["gate"]) for e in es} == {("0.0:0", "0.0:1", "flag_clear:77"),
                                                            ("0.0:1", "0.0:0", "flag_clear:77")}


def test_object_that_does_not_split_is_no_gate_and_an_item_ball_is_its_own_gate():
    open_room = make_map("0.0", ["...", "...", "..."], objects=[obj(1, 1, flag=5)])
    assert not build_graph_from_sources([open_room]).edges
    corridor = make_map("0.0", ["#.#", "#.#", "#.#"], objects=[obj(1, 1, script=0x08111111, flag=1039)])
    g = build_graph_from_sources([corridor], ball_scripts={0x08111111})
    assert len(g.nodes) == 2 and {e["gate"] for e in g.edges} == {"item_ball:1039"}
    assert g.notes["item balls (gate item_ball:<flag>)"] == 1


def test_an_item_push_back_trigger_is_an_item_gate_at_its_elevation_only():
    from pipeline.world.graph import map_regions

    corridor = make_map("0.0", ["#.#", "#.#", "#.#"])        # "." is elevation 3
    g = build_graph_from_sources([corridor], triggers={"0.0": [[1, 1, 3, 266]]})
    assert len(g.nodes) == 2 and {e["gate"] for e in g.edges} == {"item:266"}
    assert g.notes["step triggers turning back without an item (gate item:<id>)"] == 1
    label, _ = map_regions(corridor, triggers={"0.0": [[1, 1, 3, 266]]})
    assert label[(1, 0)] != label[(1, 2)]                      # live regions split as the graph's
    assert len(build_graph_from_sources([corridor], triggers={"0.0": [[1, 1, 0, 266]]}).nodes) == 2   # 0: any
    assert not build_graph_from_sources([corridor], triggers={"0.0": [[1, 1, 4, 266]]}).edges        # never fires


def test_an_object_that_never_moves_is_solid_unless_a_script_of_its_map_moves_it():
    """No hide flag and MOVEMENT_TYPE_FACE_DOWN (8): a wall; a wanderer (2) is floor; moved by a script: floor."""
    def corridor(movement):
        return make_map("0.0", ["#.#", "#.#", "#.#"], objects=[obj(1, 1, movement=movement, local_id=3)])
    g = build_graph_from_sources([corridor(8)])
    assert len(g.nodes) == 2 and not g.edges and g.notes["objects that never move (solid)"] == 1
    assert len(build_graph_from_sources([corridor(2)]).nodes) == 1
    assert len(build_graph_from_sources([corridor(0x99)]).nodes) == 1          # unknown type: may move
    assert len(build_graph_from_sources([corridor(8)], moved={"0.0": [3]}).nodes) == 1
    assert len(build_graph_from_sources([corridor(8)], moved={"0.1": [3]}).nodes) == 2     # another map's script
    # on a warp tile it is decoration, as any object there
    door = make_map("0.0", ["#d#", "#.#"], warps=[warp(1, 0, 0, 0, 0)], objects=[obj(1, 0, movement=8)])
    assert not build_graph_from_sources([door]).dropped


def test_moved_objects_reads_the_maps_scripts():
    """A coord script's applymovement names local id 2 (still, blocking): it is moved; VAR_LAST_TALKED in object 5's
    own script names object 5; applymovement_map names its own map."""
    from types import SimpleNamespace as NS

    from pipeline.world.graph import moved_objects

    base = 0x08000000
    buf = bytearray(0x600)
    buf[0x100:0x114] = bytes([1, 0, 1, 0]) + (base + 0x200).to_bytes(4, "little") + bytes(4) \
        + (base + 0x240).to_bytes(4, "little") + bytes(4)                     # 1 object, 1 coord event
    buf[0x200] = 5                                                             # object: local id 5
    buf[0x210:0x214] = (base + 0x320).to_bytes(4, "little")
    buf[0x24C:0x250] = (base + 0x300).to_bytes(4, "little")                    # coord event's script
    buf[0x300:0x308] = bytes([0x4F, 2, 0]) + (base + 0x400).to_bytes(4, "little") + bytes([0x02])
    buf[0x320:0x328] = bytes([0x4F, 0x0F, 0x80]) + (base + 0x400).to_bytes(4, "little") + bytes([0x02])
    buf[0x340:0x34A] = bytes([0x50, 7, 0]) + (base + 0x400).to_bytes(4, "little") + bytes([0, 3, 0x02])
    buf[0x400] = 0xFE
    rom = RomImage.from_bytes(bytes(buf))
    maps = [NS(group=0, num=1, events_ptr=base + 0x100, scripts_ptr=None)]
    assert moved_objects(rom, NS(rom_tables={}), maps) == {"0.1": [2, 5]}
    buf[0x327:0x32C] = bytes([0x05]) + (base + 0x340).to_bytes(4, "little")   # object 5's script goes on to the _map one
    rom = RomImage.from_bytes(bytes(buf))
    assert moved_objects(rom, NS(rom_tables={}), maps) == {"0.1": [2, 5], "0.3": [7]}
    buf[0x320:0x324] = bytes([0x53, 0x0F, 0x80, 0x02])                       # removeobject VAR_LAST_TALKED: talked away
    rom = RomImage.from_bytes(bytes(buf))
    assert moved_objects(rom, NS(rom_tables={}), maps) == {"0.1": [2, 5]}


def test_obstacle_object_is_a_field_move_gate_and_door_objects_are_not_blockers():
    a = make_map("0.0", ["#.#", "#.#", "#.#"], objects=[obj(1, 1, script=0x08222222, flag=17)])
    g = build_graph_from_sources([a], obstacles={0x08222222: "cut"})
    assert {(e["gate"]) for e in g.edges} == {"cut"} and len(g.nodes) == 2
    door = make_map("0.0", ["..", "dd"], warps=[warp(0, 1, 0, 0, 0)], objects=[obj(0, 1, flag=9)])
    g = build_graph_from_sources([door])
    assert not edges_of(g, kind="gate") and not g.dropped


def test_json_round_trip():
    a = make_map("0.0", ["..~~"], warps=[warp(0, 0, 9, 9, 0)])
    g = build_graph_from_sources([a])
    g2 = Graph.from_json(g.to_json())
    assert (g2.nodes, g2.edges, g2.dropped) == (g.nodes, g.edges, g.dropped)


# -- real ROM ------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def rom_graph():
    from pipeline.rom.extract.maps import list_maps
    from pipeline.rom.profile import load_profile
    profile = load_profile(SEAGLASS)
    rom = RomImage(ROM_FILE)
    maps = list_maps(rom, profile)
    return rom, profile, maps, build_graph(rom, profile, maps)


def _free_reach(g, start_nodes):
    adj = {}
    for e in g.edges:
        if e["gate"] is None:
            adj.setdefault(e["from"], []).append(e["to"])
    seen, q = set(start_nodes), deque(start_nodes)
    while q:
        for n in adj.get(q.popleft(), []):
            if n not in seen:
                seen.add(n)
                q.append(n)
    return seen


def _town_nodes(g, maps, name):
    keys = {f"{m.group}.{m.num}" for m in maps if m.mapsec_name == name}
    return [n for n in g.nodes if n["map"] in keys and n["kind"] == "land"]


@needs_rom
def test_littleroot_to_oldale_without_gates(rom_graph):
    _rom, _p, maps, g = rom_graph
    littleroot = max(_town_nodes(g, maps, "Littleroot Town"), key=lambda n: n["tiles_count"])
    reach = _free_reach(g, [littleroot["id"]])
    for name in ("Route 101", "Oldale Town"):
        assert any(n["id"] in reach for n in _town_nodes(g, maps, name)), name


@needs_rom
def test_dewford_not_reachable_without_gates(rom_graph):
    _rom, _p, maps, g = rom_graph
    littleroot = max(_town_nodes(g, maps, "Littleroot Town"), key=lambda n: n["tiles_count"])
    reach = _free_reach(g, [littleroot["id"]])
    dewford = _town_nodes(g, maps, "Dewford Town")
    assert dewford and not any(n["id"] in reach for n in dewford)


@needs_rom
def test_graph_has_cut_gates_and_obstacle_scripts(rom_graph):
    rom, profile, maps, g = rom_graph
    assert any(e["gate"] == "cut" for e in g.edges)
    assert {"cut", "rock_smash", "strength"} <= {e["gate"] for e in g.edges}
    sc = {e["gate"]: int(e["script"], 16) for e in g.notes["obstacle scripts"]}
    assert set(sc) == {"cut", "rock_smash", "strength"} and all(v > 0x08000000 for v in sc.values())


@needs_rom
def test_connection_edges_come_in_pairs(rom_graph):
    _rom, _p, _m, g = rom_graph
    pairs = {(e["from"], e["to"]) for e in g.edges if e["kind"] == "connection"}
    current = {n for e in g.edges if e["gate"] == "current" for n in (e["from"], e["to"])}   # one-way by design
    missing = [p for p in pairs if (p[1], p[0]) not in pairs and not current & set(p)]
    assert len(missing) <= 0.02 * len(pairs)


def test_script_warp_edge_story_gated():
    a = make_map("0.0", ["....", "...."], warps=[warp(1, 1, 0, 1, 0)])
    b = make_map("0.1", ["..", ".."], warps=[warp(1, 0, 0, 0, 0)])
    c = make_map("0.2", ["...", "..."])
    sw = [{"map": "0.0", "at": [0, 0], "dest": [0, 2], "warp_id": 255, "xy": [2, 1], "cmd": "warp"},
          {"map": "0.1", "at": None, "dest": [0, 2], "warp_id": 255, "xy": [0, 0], "cmd": "warpsilent"},
          {"map": "0.0", "at": [0, 0], "dest": [9, 9], "warp_id": 255, "xy": [0, 0], "cmd": "warp"}]
    g = build_graph_from_sources([a, b, c], script_warps=sw)
    es = edges_of(g, kind="script_warp")
    assert {(e["from"], e["to"], e["gate"]) for e in es} == {("0.0:0", "0.2:0", "story"), ("0.1:0", "0.2:0", "story")}
    assert [(d["kind"], d["reason"]) for d in g.dropped] == [("script_warp", "bad_warp_dest")]


def test_script_warp_edge_carries_its_scripts_item_and_flag_checks():
    """The ferry script's checkitem / checkflag ride on the edge; a second, unchecked script to the same place drops them."""
    a = make_map("0.0", ["....", "...."])
    c = make_map("0.2", ["...", "..."])
    ck = {"items": [728], "flags": [291]}
    sw = [{"map": "0.0", "at": [0, 0], "dest": [0, 2], "warp_id": 255, "xy": [2, 1], "cmd": "warp", "checks": ck}]
    e, = edges_of(build_graph_from_sources([a, c], script_warps=sw), kind="script_warp")
    assert e["checks"] == ck
    sw.append({"map": "0.0", "at": [0, 0], "dest": [0, 2], "warp_id": 255, "xy": [2, 1], "cmd": "warp"})
    e, = edges_of(build_graph_from_sources([a, c], script_warps=sw), kind="script_warp")
    assert "checks" not in e


def test_no_surf_or_landing_on_a_cliff_top():
    """Surf is offered, and the surfer let off, only on elevation-3 land (15 keeps it); a 4 cliff top has neither."""
    g = build_graph_from_sources([make_map("0.0", ["^^~~", "^^~~"])])
    assert not edges_of(g, kind="gate")


def test_surfer_onto_a_bridge_reaches_the_land_only_where_he_can_get_off():
    """Water -> an elevation-15 bridge tile keeps the surfer surfing at the water's elevation: with only a 4 bridge end
    beyond (Route 120 before the Devon Scope) the land is not reached; with 3 land beyond he gets off there."""
    g = build_graph_from_sources([make_map("0.0", ["^=~~", "^=~~"])])
    assert not [e for e in edges_of(g, kind="gate", gate=None) if e["to"].endswith(":0")]
    assert not edges_of(g, kind="gate", gate="surf")      # the bridge keeps the 4 elevation: Surf is never offered
    g = build_graph_from_sources([make_map("0.0", [".=~~", ".=~~"])])
    assert edges_of(g, kind="gate", gate=None)
    assert edges_of(g, kind="gate", gate="surf")


def test_no_surf_from_an_elevation_0_tile():
    """Standing on an elevation-0 tile sets the player's elevation to 0, which never mismatches the water: the game
    offers no Surf there (IsPlayerFacingSurfableFishableWater needs the mismatch)."""
    g = build_graph_from_sources([make_map("0.0", ["oo~~", "oo~~"])])
    assert not edges_of(g, kind="gate", gate="surf")
    (onto,) = edges_of(g, kind="gate", gate=None)          # a surfer still moves onto it (an underwater warp hole)
    assert onto["at"] == [2, 0]


def test_current_is_a_one_way_edge():
    """Water joined only through a westward current: east -> west rides it, west -> east has no edge."""
    from pipeline.exec.travel import GateView, Nav

    g = build_graph_from_sources([make_map("0.0", ["~<<~"])])
    n = Nav(g)
    label = {tuple(nd["sample_tile"]): nd["id"] for nd in g.nodes}
    west, east = label[(0, 0)], label[(3, 0)]
    assert west != east and edges_of(g, gate="current")
    assert not n.plan(east, {west}, GateView()).get("no_path")
    assert n.plan(west, {east}, GateView())["no_path"]


def test_connection_not_left_from_a_current_pushing_back():
    """A westward current on a's east edge pushes the surfer back: no a -> b edge there; b -> a still lands on it."""
    a = make_map("0.0", ["~<"], connections=[Connection("east", 0, 0, 1)])
    b = make_map("0.1", ["~~"], connections=[Connection("west", 0, 0, 0)])
    g = build_graph_from_sources([a, b])
    assert not edges_of(g, kind="connection", map="0.0")
    assert len(edges_of(g, kind="connection", map="0.1")) == 1


@needs_rom
def test_event_scripts_keeps_the_script_warps(rom_graph):
    from pipeline.world.graph import event_scripts

    rom, profile, maps, g = rom_graph
    # the same as before event_scripts was factored out (176 in the graph extracted before still objects were walls)
    assert sum(1 for e in g.edges if e["kind"] == "script_warp") == 175
    assert g.notes["script warp commands found"] == 287
    evs = list(event_scripts(rom, profile, maps))
    assert {e["source"] for e in evs} == {"object", "coord", "bg", "map_script"}
    m = next(e for e in evs if e["map"] == "24.0" and e["source"] == "coord" and e["at"] == [14, 18])
    assert (m["elevation"], m["var"], m["value"], m["local_id"]) == (4, 0x40BF, 0, None)


def test_event_scripts_reads_each_event_kind():
    from tests.test_extract_flags import build
    from tests.test_extract_scan import ctx_for, mi
    from pipeline.world.graph import event_scripts

    ctx = ctx_for(build(), [mi(group=9, num=0, events=0x1000)])
    evs = list(event_scripts(ctx.rom, ctx.profile, ctx.data["maps"]))
    assert [(e["source"], e["at"], e["local_id"]) for e in evs][:2] == [("object", [5, 5], 1), ("object", [6, 6], 2)]
    assert {k: evs[-1][k] for k in ("map", "source", "at", "elevation", "var", "value")} == {
        "map": "9.0", "source": "coord", "at": [14, 18], "elevation": 4, "var": 0x40BF, "value": 0}
