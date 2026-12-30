from collections import deque

import pytest

from pipeline.paths import rom_dir
from pipeline.world import behaviors as B
from pipeline.world.graph import Graph, MapSource, _Regions, build_graph, build_graph_from_sources
from pipeline.world.mapdata import Connection, MapData, ObjectEvent, Warp
from pipeline.world.rom_image import RomImage

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")

# Synthetic maps: a tile's metatile id is its behaviour, so the attribute table is the identity.
ATTRS = b"".join(i.to_bytes(2, "little") for i in range(512))
CHARS = {".": (B.MB_NORMAL, 0, 3), "#": (B.MB_NORMAL, 1), "~": (B.MB_OCEAN_WATER, 0, 1), "o": (B.MB_NORMAL, 0),
         "F": (B.MB_WATERFALL, 0), "v": (B.MB_JUMP_SOUTH, 0), "d": (B.MB_ANIMATED_DOOR, 1),
         "^": (B.MB_NORMAL, 0, 4), "<": (B.MB_WESTWARD_CURRENT, 0), "=": (B.MB_NORMAL, 0, 15),
         "_": (B.MB_NORMAL, 0), "m": (B.MB_MUDDY_SLOPE, 0), "b": (B.MB_BUMPY_SLOPE, 0),
         "c": (B.MB_CRACKED_FLOOR, 0), "D": (B.MB_DEEP_WATER, 0, 1), "s": (B.MB_SEAWEED, 0, 3),
         "N": (B.MB_NO_SURFACING, 0, 3), "h": (B.MB_CRACKED_FLOOR_HOLE, 0)}   # optional third: elevation; "_": plain floor even under a warp event


def make_map(key, rows, warps=(), connections=(), objects=(), map_type=0):
    h, w = len(rows), len(rows[0])
    grid = []
    at = {(wp.x, wp.y) for wp in warps}
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            beh, coll, *el = CHARS[ch]
            if (x, y) in at and beh == B.MB_NORMAL and ch != "_":
                beh = B.MB_NON_ANIMATED_DOOR       # a warp's floor tile is a door: the engine takes no warp on plain floor
            grid.append(beh | (coll << 10) | ((el[0] if el else 0) << 12))
    md = MapData(layout_ptr=0, width=w, height=h, primary_attrs=ATTRS, secondary_attrs=bytes(1024),
                 warps=list(warps), connections=list(connections), objects=list(objects), map_type=map_type)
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


def test_a_warp_event_on_plain_floor_is_a_landing_point_only_unless_a_script_retiles_it():
    """Live fault: Lavaridge Gym's warp events on plain floor (where the other floor's holes land) were graph warps."""
    a = make_map("0.0", ["_..."], warps=[warp(0, 0, 0, 1, 0), warp(1, 0, 0, 1, 0)])
    b = make_map("0.1", ["..", ".."], warps=[warp(1, 0, 0, 0, 0)])
    g = build_graph_from_sources([a, b])
    assert [e["at"] for e in edges_of(g, kind="warp", map="0.0")] == [[1, 0]] and not g.dropped
    assert g.notes["warp events on a tile that takes no warp (landing points only)"] == 1
    g = build_graph_from_sources([a, b], retiled={"0.0": {(0, 0)}})     # a door a script opens at run time
    assert [e["at"] for e in edges_of(g, kind="warp", map="0.0")] == [[0, 0], [1, 0]]


def test_a_muddy_slope_is_a_one_way_slope_edge_down_and_an_acro_tile_no_floor():
    a = make_map("0.0", ["#.#", "#m#", "#m#", "#.#", "#b#", "#.#"])
    g = build_graph_from_sources([a])
    lab = {tuple(n["sample_tile"]): n["id"] for n in g.nodes}
    top, foot, low = lab[(1, 0)], lab[(1, 3)], lab[(1, 5)]
    assert len({top, foot, low}) == 3
    got = {(e["from"], e["to"], e["gate"]) for e in g.edges}
    # a bike crosses them: the Mach Bike up the slope (`mach`), the Acro Bike over the bumpy tile (`acro`, D-207)
    assert got == {(top, foot, "slope"), (top, foot, "mach"), (foot, top, "mach"), (foot, low, "acro"), (low, foot, "acro")}



def test_a_cracked_floor_strip_is_a_mach_gate_between_two_floors():
    """On foot a cracked floor drops you to the floor below (only the Mach Bike at speed crosses): not floor, a gate."""
    a = make_map("0.0", ["#.#", "#c#", "#c#", "#.#"])
    g = build_graph_from_sources([a])
    lab = {tuple(n["sample_tile"]): n["id"] for n in g.nodes}
    top, low = lab[(1, 0)], lab[(1, 3)]
    assert top != low and len(g.nodes) == 2
    assert {(e["from"], e["to"], e["gate"]) for e in g.edges} == {(top, low, "mach"), (low, top, "mach")}


def test_a_cracked_floors_hole_is_no_floor_and_no_gate():
    """A hole drops you (CrackedFloorPerStepCallback); falls are no edges (D-208): it splits the floor, no edge crosses."""
    g = build_graph_from_sources([make_map("0.0", ["#.#", "#h#", "#.#"])])
    assert len(g.nodes) == 2 and not g.edges


def test_a_cluster_mixing_mach_and_acro_tiles_is_an_acro_gate_that_also_needs_the_mach_bike():
    a = make_map("0.0", ["#.#", "#c#", "#b#", "#.#"])
    g = build_graph_from_sources([a])
    assert {(e["gate"], tuple(e.get("also", ()))) for e in g.edges} == {("acro", ("mach",))}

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


def test_a_plain_finditem_script_is_an_item_ball_and_a_script_that_does_more_first_is_not():
    import struct
    from types import SimpleNamespace

    from pipeline.world.graph import _item_ball_scripts
    from pipeline.world.rom_image import ROM_BASE, RomImage
    var = lambda v, x: b"\x1a" + struct.pack("<HH", v, x)      # noqa: E731  setorcopyvar
    find = var(0x8000, 13) + var(0x8001, 1) + b"\x09\x01\x02"
    scripts = {0x100: find, 0x140: b"\x6a" + find,                                # lock first: a person or a story object
               0x180: find[:-2] + b"\x00\x02",                                   # giveitem's std, not finditem's
               0x1C0: var(0x8001, 1) + var(0x8000, 13) + b"\x09\x01\x02", 0x200: b"\x02"}
    buf = bytearray(0x300)
    for at, code in scripts.items():
        buf[at:at + len(code)] = code
    prof = SimpleNamespace(rom_id="x", layout="expansion", rom_tables={}, mechanics={})
    assert _item_ball_scripts(RomImage.from_bytes(bytes(buf)), prof, {ROM_BASE + x for x in scripts}) == {ROM_BASE + 0x100}


def test_a_whirlpool_joins_the_water_on_both_sides_and_names_where_it_sets_the_surfer_down():
    pool = [obj(x, y, script=0x08350A88, local_id=2 * y + x) for x in (2, 3) for y in (0, 1)]
    g = build_graph_from_sources([make_map("0.0", ["~~~~~~", "~~~~~~"], objects=pool)], obstacles={0x08350A88: "whirlpool"})
    west, east = "0.0:0", "0.0:1"
    assert [(e["from"], e["to"], e["at"], e["obstacle"], e["land"]) for e in edges_of(g, gate="whirlpool")] == [
        (west, east, [1, 0], [2, 0], [4, 0]), (east, west, [4, 0], [3, 0], [1, 0])] and len(g.edges) == 2
    # a way round it is no gate; nor is a pool with land behind it
    for rows in (["~~~~~~", "~~~~~~", "~~~~~~"], ["~~~~..", "~~~~.."]):
        g = build_graph_from_sources([make_map("0.0", rows, objects=pool)], obstacles={0x08350A88: "whirlpool"})
        assert not edges_of(g, gate="whirlpool")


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


def test_an_item_trigger_on_an_elevation_0_tile_is_a_gate_when_a_neighbour_has_its_elevation():
    """On a 0 tile the player keeps the elevation he came with (PlayerGetElevation): an elevation-3 trigger there fires
    for a player coming from the elevation-3 tiles around it."""
    corridor = make_map("0.0", ["#.#", "#o#", "#.#"])        # "." elevation 3, "o" elevation 0
    g = build_graph_from_sources([corridor], triggers={"0.0": [[1, 1, 3, 266]]})
    assert len(g.nodes) == 2 and {e["gate"] for e in g.edges} == {"item:266"}
    assert len(build_graph_from_sources([corridor], triggers={"0.0": [[1, 1, 4, 266]]}).nodes) == 1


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
def test_seaglass_field_moves_equal_the_gen3_table_and_need_the_hm_in_the_bag(rom_graph):
    from pipeline.rom.field_moves import field_moves, find_field_moves
    _rom, profile, _maps, g = rom_graph
    fm = find_field_moves(g.notes["obstacle scripts"])
    assert fm["badges"] == {"Cut": 1, "Flash": 2, "Rock Smash": 3, "Strength": 4, "Surf": 5, "Fly": 6, "Dive": 7,
                            "Waterfall": 8}
    assert fm["rule"] == "hm_in_bag" and {s["check"] for s in g.notes["obstacle scripts"]} == {"checkitem"}
    held = field_moves(profile)                 # the profile holds what the ROM gives, plus D-340's ruled fact
    assert held["unlearned_hm_use"] is True and held["evidence"]["unlearned_hm_use"]
    assert {**held, "evidence": {k: v for k, v in held["evidence"].items() if k != "unlearned_hm_use"}} \
        == {**fm, "unlearned_hm_use": True}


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
    # 175 before prompt doors (176 in the graph extracted before still objects were walls); + the 12 gym doors; + the
    # 4 boat rides (survey Q1: Dewford to Routes 104 and 109, and back from each)
    assert sum(1 for e in g.edges if e["kind"] == "script_warp") == 191
    assert g.notes["script warp commands found"] == 291 and g.notes["rides"] == 4
    nodes = {n["id"]: n["map"] for n in g.nodes}
    rides = {(nodes[e["from"]], nodes[e["to"]]) for e in g.edges if e["kind"] == "script_warp" and e["gate"] == "story"
             and {nodes[e["from"]], nodes[e["to"]]} <= {"0.11", "0.19", "0.24"}}
    assert rides == {("0.11", "0.19"), ("0.11", "0.24"), ("0.19", "0.11"), ("0.24", "0.11")}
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


# -- prompt doors and the obstacle's own cell ------------------------------------------------

def _door_rom():
    """bg doors whose script asks yes/no (std 5) then warpdoor to x, y set by setvar on two temporary vars: one locked by a
    variable, one by a trainer, one whose x is never set, and a sign that warps with no prompt."""
    import struct

    from tests.test_extract_scan import STD, B, a, bg, ctx_for, mi

    def cmp(v, n):
        return b"\x21" + struct.pack("<HH", v, n)

    def goto_if(c, off):
        return b"\x06" + bytes([c]) + struct.pack("<I", a(off))

    def setvar(v, n):
        return b"\x16" + struct.pack("<HH", v, n)

    def warpdoor(x, y):
        return b"\x3b\x08\x01\xff" + struct.pack("<HH", x, y)

    ask = b"\x09\x05" + cmp(0x800D, 1)                    # callstd 5 (yes/no); compare VAR_RESULT, 1
    b = B()
    struct.pack_into("<I", b.buf, STD + 4 * 5, a(0x240))
    b.put(0x240, b"\x6e\x14\x08\x03")                     # yesnobox 20, 8; return
    b.put(0x3000, b"\x69" + cmp(0x4085, 6) + goto_if(0, 0x3F00) + setvar(0x8008, 7) + setvar(0x8009, 85) + ask
          + goto_if(1, 0x3E00) + b"\x6b\x02")
    b.put(0x3100, b"\x60\x47\x00" + goto_if(0, 0x3F00) + setvar(0x8008, 1) + setvar(0x8009, 98) + ask
          + goto_if(1, 0x3E00) + b"\x6b\x02")
    b.put(0x3200, setvar(0x8009, 5) + ask + goto_if(1, 0x3E80) + b"\x02")
    b.put(0x3300, warpdoor(3, 4) + b"\x02")
    b.put(0x3400, ask + goto_if(1, 0x3480) + b"\x02")                    # a room picked after the question
    b.put(0x3480, cmp(0x4090, 2) + goto_if(1, 0x34C0) + b"\x02")
    b.put(0x34C0, warpdoor(2, 2) + b"\x02")
    b.put(0x3E00, b"\x68" + warpdoor(0x8008, 0x8009) + b"\x6b\x02")      # the doors' shared tail
    b.put(0x3E80, warpdoor(0x8010, 0x8009) + b"\x02")
    b.put(0x3F00, b"\x6b\x02")                                            # "the door is locked"
    b.events(bgs=[bg(0, 1, 105, struct.pack("<I", a(0x3000))), bg(0, 7, 105, struct.pack("<I", a(0x3100))),
                  bg(0, 4, 4, struct.pack("<I", a(0x3200))), bg(0, 9, 9, struct.pack("<I", a(0x3300))),
                  bg(0, 5, 5, struct.pack("<I", a(0x3400)))])
    return ctx_for(b, [mi(group=8, num=1, events=0x1000)])


def test_a_door_that_asks_yes_no_is_a_prompt_door_gated_by_what_it_checks_before_the_prompt():
    from pipeline.world.graph import script_warps

    ctx = _door_rom()
    sw = {tuple(r["at"]): r for r in script_warps(ctx.rom, ctx.profile, ctx.data["maps"])}
    var, trainer, unset, sign = sw[(1, 105)], sw[(7, 105)], sw[(4, 4)], sw[(9, 9)]
    assert (var["prompt_door"], var["prompt"], var["xy"], var["dest"], var["cmd"]) == (True, "yesnobox", [7, 85], [8, 1],
                                                                                        "warpdoor")
    assert var["needs"] == [{"var": 0x4085, "op": ">=", "value": 6}]
    assert (trainer["xy"], trainer["needs"]) == ([1, 98], [{"trainer": 0x47, "beaten": True}])
    assert unset["prompt_door"] and unset["xy"] is None and unset["needs"] == []
    assert "prompt_door" not in sign and sign["xy"] == [3, 4]
    # a check made after the question picks the room: marked, never read as the door's lock
    assert sw[(5, 5)]["needs"] == [{"var": 0x4090, "op": "==", "value": 2, "picks": True}]


def test_a_prompt_door_edge_replaces_the_warp_on_its_tile_and_keeps_each_door():
    room = make_map("8.1", ["#####", "#.#.#", "#.#.#"], warps=[warp(1, 0, 8, 1, 1), warp(3, 1, 8, 1, 0)])
    ck = [{"trainer": 0x47, "beaten": True}]
    sw = [{"map": "8.1", "at": [1, 0], "dest": [8, 1], "warp_id": 255, "xy": [3, 2], "cmd": "warpdoor",
           "prompt_door": True, "prompt": "yesnobox", "needs": ck},
          {"map": "8.1", "at": [1, 3], "dest": [8, 1], "warp_id": 255, "xy": [3, 2], "cmd": "warpdoor",
           "prompt_door": True, "prompt": "yesnobox", "needs": []},
          {"map": "8.1", "at": [3, 0], "dest": [8, 1], "warp_id": 255, "xy": None, "cmd": "warpdoor",
           "prompt_door": True, "prompt": "yesnobox", "needs": []}]
    g = build_graph_from_sources([room], script_warps=sw)
    doors = edges_of(g, kind="script_warp")
    assert sorted((e["at"], e["gate"], e.get("needs")) for e in doors) == [([1, 0], "prompt_door", ck),
                                                                            ([1, 3], "prompt_door", None)]
    assert all((e["from"], e["to"]) == ("8.1:0", "8.1:1") for e in doors)
    assert [e["at"] for e in edges_of(g, kind="warp")] == [[3, 1]]        # the warp under the door at (1, 0) is gone
    assert g.notes["prompt doors"] == 2
    (d,) = g.dropped
    assert d["at"] == [3, 0] and "could not be resolved" in d["detail"]


ROCK = 0x08222222


def _rock_cluster(second_rock=True):
    """Rock A at (2,1) and a flagged NPC at (2,2) under it (like the survey's Route 111 case), rock B at (1,2)."""
    objs = [obj(2, 1, script=ROCK, flag=18, local_id=16), obj(2, 2, script=0x08333333, flag=843, local_id=46)]
    if second_rock:
        objs.append(obj(1, 2, script=ROCK, flag=17, local_id=15))
    return make_map("0.26", ["#..##", "#..##", "#...#" if second_rock else "##..#", "#...#", "#####"], objects=objs)


def test_a_field_move_gate_sits_on_the_rock_that_is_reached_without_passing_the_flagged_object():
    g = build_graph_from_sources([_rock_cluster()], obstacles={ROCK: "rock_smash"})
    north, south = "0.26:0", "0.26:1"
    up, = edges_of(g, kind="gate", **{"from": south, "to": north})
    down, = edges_of(g, kind="gate", **{"from": north, "to": south})
    assert (up["gate"], up["obstacle"], up["at"]) == ("rock_smash", [1, 2], [1, 3])
    assert (down["obstacle"], down["at"]) == ([1, 2], [1, 1])
    # only rock A: from the north it is faced from (2,0) or (1,1) (nearest the ring tile first); from the south it can
    # not be faced without passing the NPC: no obstacle cell is named, as before
    g = build_graph_from_sources([_rock_cluster(False)], obstacles={ROCK: "rock_smash"})
    down, = edges_of(g, kind="gate", **{"from": north, "to": south})
    up, = edges_of(g, kind="gate", **{"from": south, "to": north})
    assert down["obstacle"] == [2, 1] and tuple(down["at"]) in {(2, 0), (1, 1)} and "obstacle" not in up


@needs_rom
def test_the_survey_prompt_doors_and_rock_on_seaglass(rom_graph):
    _rom, _p, _m, g = rom_graph
    doors = [e for e in g.edges if e["gate"] == "prompt_door"]
    # the gym's 12 doors, and one sign of 29.0 whose yes/no leads to one of 8 rooms picked by a game variable
    assert len(doors) == 20 and sum(e["map"] == "8.1" for e in doors) == 12
    assert all(len(e["needs"]) == 2 and e["needs"][0] == {"var": 0x40A7, "op": "==", "value": 1}
               and e["needs"][1].get("picks") for e in doors if e["map"] == "29.0")
    by = {tuple(e["at"]): e for e in doors}
    assert by[(1, 105)]["needs"] == [{"var": 0x4085, "op": ">=", "value": 6}]
    assert by[(1, 79)]["needs"] == [{"trainer": 0x47, "beaten": True}]
    assert not [d for d in g.dropped if "8.1 warpdoor" in d["detail"]]
    # the desert's item gates: all ten trigger tiles (four of them elevation-0 tiles) split its two sides off
    assert g.notes["step triggers turning back without an item (gate item:<id>)"] == 10
    sides = {(e["from"], e["to"]) for e in g.edges if e["map"] == "0.26" and str(e["gate"]).startswith("item:")}
    assert len({n for p in sides for n in p}) == 3
    rocks = [e for e in g.edges if e["map"] == "0.26" and e.get("obstacle") in ([18, 101], [19, 100])]
    assert sorted((e["obstacle"], e["at"]) for e in rocks) == [([18, 101], [18, 100]), ([18, 101], [18, 102])]


def test_a_corridor_of_a_rock_then_a_flagged_npc_carries_both_gates():
    """Review of 431d36a: the edge read "rock smash" and open once the move was known, though the NPC still blocks."""
    from pipeline.exec.travel import GateView
    rock = 0x08222222
    m = make_map("0.0", ["#.#", "#.#", "#.#", "#.#"], objects=[obj(1, 1, script=rock, flag=18, local_id=1),
                                                             obj(1, 2, script=0x08333333, flag=843, local_id=2)])
    g = build_graph_from_sources([m], obstacles={rock: "rock_smash"})
    es = [e for e in g.edges if e["kind"] == "gate"]
    assert es and all(e["gate"] == "rock_smash" and e["also"] == ["flag_clear:843"] for e in es)
    gv = GateView(badges=set(range(1, 9)), hm={"Rock Smash": True}, flag=lambda n: False)
    assert all(not gv.check(e)[0] and "843" in gv.check(e)[1] for e in es)
    assert all(GateView(badges=set(range(1, 9)), hm={"Rock Smash": True}, flag=lambda n: n == 843).check(e)[0] for e in es)


def test_a_cluster_gate_is_carried_only_when_it_cuts_the_way():
    """Review of 2f8247a: every other gate of a cluster was carried, though one standing aside closes nothing."""
    aside = make_map("0.0", ["#.##", "#..#", "#.##"], objects=[obj(1, 1, script=0x08333333, flag=10, local_id=1),
                                                                obj(2, 1, script=0x08444444, flag=20, local_id=2)])
    es = [e for e in build_graph_from_sources([aside]).edges if e["kind"] == "gate"]
    assert es and all(e["gate"] == "flag_clear:10" and "also" not in e for e in es)
    series = make_map("0.0", ["#.#", "#.#", "#.#", "#.#"], objects=[obj(1, 1, script=0x08333333, flag=10, local_id=1),
                                                                     obj(1, 2, script=0x08444444, flag=20, local_id=2)])
    es = [e for e in build_graph_from_sources([series]).edges if e["kind"] == "gate"]
    assert es and all(e["also"] == ["flag_clear:20"] for e in es)


# -- rides: the player hidden on his map and shown on another (a boat, no warp command) ----------------------

def test_a_script_that_hides_the_player_and_shows_him_on_another_map_is_a_ride():
    """Object 1 hides the player on its own map 0.11 and shows him on 0.19 (a boat over connected water): a script warp
    entry with no tile to land on, carrying the script's checks. Object 2 shows him elsewhere without hiding him: no ride."""
    from pipeline.world.graph import script_warps
    from tests.test_extract_scan import B, ctx_for, mi
    from tests.test_extract_scan import obj as ev_obj

    b = B()
    b.put(0x3000, b"\x2b\xbd\x00" + b"\x59\xff\x00\x00\x0b" + b"\x58\xff\x00\x00\x13" + b"\x02")
    b.put(0x3100, b"\x58\xff\x00\x00\x09" + b"\x02")
    b.events(objs=[ev_obj(1, 12, 9, 0x3000), ev_obj(2, 3, 3, 0x3100)])
    ctx = ctx_for(b, [mi(group=0, num=11, events=0x1000)])
    sw = script_warps(ctx.rom, ctx.profile, ctx.data["maps"])
    assert sw == [{"map": "0.11", "at": [12, 9], "dest": [0, 19], "warp_id": None, "xy": None, "cmd": "showobjectat",
                   "script": "0x08003000", "ride": True, "object": 1, "checks": {"items": [], "flags": [0xBD]}}]


def test_a_ride_lands_on_the_biggest_land_region_of_its_map_and_keeps_its_checks():
    """Survey Q1: the boat's map script (no tile) leaves from the map's biggest land region, the dock; it lands on the
    destination's biggest land region (the ride's last tile is not read)."""
    route = make_map("0.19", ["...#.", "...#."])                    # the dock 0.19:0 (6 tiles) and a strip of 2
    town = make_map("0.11", ["~~~", ".#.", "...", "#.#"])
    ck = {"items": [], "flags": [306, 189]}
    sw = [{"map": "0.19", "at": None, "dest": [0, 11], "warp_id": None, "xy": None, "cmd": "showobjectat", "ride": True,
           "checks": ck}]
    g = build_graph_from_sources([route, town], script_warps=sw)
    e, = edges_of(g, kind="script_warp")
    big = max((n for n in g.nodes if n["map"] == "0.11" and n["kind"] == "land"), key=lambda n: n["tiles_count"])
    assert (e["from"], e["to"], e["gate"], e["checks"], e["ride"]) == ("0.19:0", big["id"], "story", ck, True)
    assert g.notes["rides"] == 1 and not g.dropped


def test_a_story_edge_offered_by_an_object_with_a_hide_flag_carries_the_flag():
    """Finding 2 of the Task 25 review: the boatman is hidden (flag 0x2E3) until a later scene shows him; his ride exists
    only while he is shown. A second script reaching the same place from an object with no hide flag drops it."""
    town = make_map("0.11", [".....", "....."], objects=[obj(4, 1, flag=0x2E3, movement=8, local_id=1),
                                                          obj(0, 1, movement=8, local_id=2)])
    route = make_map("0.19", ["...", "..."])
    sw = [{"map": "0.11", "at": [4, 1], "dest": [0, 19], "warp_id": None, "xy": None, "cmd": "showobjectat",
           "ride": True, "object": 1}]
    e, = edges_of(build_graph_from_sources([town, route], script_warps=sw), kind="script_warp")
    assert e["hide_flag"] == 0x2E3
    sw.append({**sw[0], "at": [0, 1], "object": 2})
    e, = edges_of(build_graph_from_sources([town, route], script_warps=sw), kind="script_warp")
    assert "hide_flag" not in e



def test_a_ride_from_a_variable_conditional_map_script_is_var_gated():
    """Survey Q1's boat: a map-script table entry (runs while var 0x408E == 1) hides the player and shows him elsewhere."""
    from pipeline.world.graph import script_warps
    from tests.test_extract_scan import B, ctx_for, mi

    b = B()
    b.put(0x3000, b"\x59\xff\x00\x00\x13" + b"\x58\xff\x00\x00\x0b" + b"\x02")
    b.put(0x2000, b"\x02" + (0x08002010).to_bytes(4, "little") + b"\x00")             # map-script type 2 -> table
    b.put(0x2010, (0x408E).to_bytes(2, "little") + (1).to_bytes(2, "little") + (0x08003000).to_bytes(4, "little"))
    ctx = ctx_for(b, [mi(group=0, num=19, scripts=0x2000)])
    sw, = script_warps(ctx.rom, ctx.profile, ctx.data["maps"])
    assert (sw["ride"], sw["dest"], sw["var_gated"], sw["at"]) == (True, [0, 11], True, None)
    route = make_map("0.19", ["...", "..."])
    town = make_map("0.11", ["...", "..."])
    e, = edges_of(build_graph_from_sources([route, town], script_warps=[sw]), kind="script_warp")
    assert e["var_gated"] is True


def test_two_gated_rides_on_one_edge_keep_a_gate_in_either_order_and_an_ungated_one_opens_it():
    """Re-review finding 3: a ride of a hidden object and a ride behind a game variable share an edge."""
    town = make_map("0.11", [".....", "....."], objects=[obj(4, 1, flag=0x2E3, movement=8, local_id=1)])
    route = make_map("0.19", ["...", "..."])
    hidden = {"map": "0.11", "at": [4, 1], "dest": [0, 19], "warp_id": None, "xy": None, "cmd": "showobjectat",
              "ride": True, "object": 1}
    var = {**hidden, "at": None, "var_gated": True}
    var.pop("object")
    plain = {**var}
    plain.pop("var_gated")
    for sw in ([hidden, var], [var, hidden]):
        e, = edges_of(build_graph_from_sources([town, route], script_warps=sw), kind="script_warp")
        assert (e.get("hide_flag"), e.get("var_gated")) == (0x2E3, True), sw
    for sw in ([hidden, plain], [plain, hidden], [var, plain, hidden]):
        e, = edges_of(build_graph_from_sources([town, route], script_warps=sw), kind="script_warp")
        assert "hide_flag" not in e and "var_gated" not in e, sw


def test_a_warp_that_is_a_door_only_in_a_swapped_layout_is_a_conditional_edge():
    """Review finding 1: Route 131's Sky Pillar door (36,6) is deep water in the map's own layout and a door in the
    layout its map script swaps in behind a game variable: the edge is kept, marked by the swap's condition."""
    a = make_map("0.0", ["_..."], warps=[warp(0, 0, 0, 1, 0)])
    b = make_map("0.1", ["..", ".."], warps=[warp(1, 0, 0, 0, 0)])
    (e,) = edges_of(build_graph_from_sources([a, b], retiled={"0.0": {(0, 0): "var"}}), kind="warp", map="0.0")
    assert e["var_gated"] is True and "layout_flags" not in e
    (e,) = edges_of(build_graph_from_sources([a, b], retiled={"0.0": {(0, 0): [{"flag": 5, "set": True}]}}),
                    kind="warp", map="0.0")
    assert e["layout_flags"] == [{"flag": 5, "set": True}] and "var_gated" not in e
    (e,) = edges_of(build_graph_from_sources([a, b], retiled={"0.0": {(0, 0): None}}), kind="warp", map="0.0")
    assert "var_gated" not in e and "layout_flags" not in e


@needs_rom
def test_route_131s_sky_pillar_door_comes_from_its_swapped_layout():
    from pipeline.rom.extract.maps import list_maps
    from pipeline.rom.profile import load_profile
    from pipeline.world.graph import layout_table, retiled_tiles
    from pipeline.world.mapdata import MAP_HEADER_SIZE, decode_map_header, read_grid

    profile, rom = load_profile(SEAGLASS), RomImage(ROM_FILE)
    maps = list_maps(rom, profile)
    sources = []
    for m in maps:
        md = decode_map_header(rom, rom.bytes_at(m.header_addr, MAP_HEADER_SIZE))
        sources.append(MapSource(f"{m.group}.{m.num}", md, read_grid(rom, md)))
    assert layout_table(rom, sources) is not None
    late = retiled_tiles(rom, profile, maps, sources)
    # Task 14: every path of its map script reaches the swap (the checks guard only the weather)
    ge, lt = {"var": 0x405E, "op": ">=", "value": 4}, {"var": 0x405E, "op": "<", "value": 4}
    assert late["0.46"][(36, 6)] == {"var_when": [[ge, {"flag": 0x88A, "set": True}], [ge, {"flag": 0x88A, "set": False}],
                                                  [lt]]}
    # review of Task 14: the stairs swap only on a special's result, which is not read
    assert late["15.13"][(3, 1)] == "var"
    # review finding 7: the E4 rooms place a closed door (behaviour 0x00) on (6,13): no walk-on warp there
    assert all((6, 13) not in late.get(k, {}) for k in ("16.0", "16.1", "16.2", "16.3"))
    # round 6 item 319: so Route 131 is always loaded with layout 319 (the survey's Q13 e) and is built from it
    from pipeline.world.graph import always_layouts
    assert always_layouts(rom, profile, maps)["0.46"] == 0x13F


# -- the variable condition of a var-gated ride or layout swap is kept (var_when) ------------------------------

def _ride_ctx(script: bytes, coords=(), objs_at=0x3000):
    """Map 0.11: `script` at 0x3000 (an object's, or a coord event's when `coords` is given); a ride at 0x3100 that hides
    the player on 0.11 and shows him on 0.19."""
    from tests.test_extract_scan import B, ctx_for, mi
    from tests.test_extract_scan import obj as ev_obj

    b = B()
    b.put(0x3000, script)
    b.put(0x3100, b"\x59\xff\x00\x00\x0b" + b"\x58\xff\x00\x00\x13" + b"\x02")
    b.events(objs=[] if coords else [ev_obj(1, 12, 9, objs_at)], coords=coords)
    return ctx_for(b, [mi(group=0, num=11, events=0x1000)])


def _ge_405e_4_then_ride() -> bytes:       # compare_var_to_value 0x405E, 4; goto_if_ge ride; end
    return b"\x21" + (0x405E).to_bytes(2, "little") + (4).to_bytes(2, "little") + b"\x06\x04" \
        + (0x08003100).to_bytes(4, "little") + b"\x02"


def test_a_ride_behind_a_variable_check_keeps_the_check():
    from pipeline.world.graph import script_warps

    ctx = _ride_ctx(_ge_405e_4_then_ride())
    sw, = script_warps(ctx.rom, ctx.profile, ctx.data["maps"])
    assert sw["var_gated"] is True
    assert sw["var_when"] == [[{"var": 0x405E, "op": ">=", "value": 4}]]


def test_a_coord_ride_puts_its_own_var_first_in_each_path():
    import struct

    from pipeline.world.graph import script_warps
    from tests.test_extract_scan import a

    coord = struct.pack("<hhBBHHHI", 12, 9, 3, 0, 0x4063, 1, 0, a(0x3000))
    ctx = _ride_ctx(_ge_405e_4_then_ride(), coords=[coord])
    sw, = script_warps(ctx.rom, ctx.profile, ctx.data["maps"])
    assert sw["var_when"] == [[{"var": 0x4063, "op": "==", "value": 1}, {"var": 0x405E, "op": ">=", "value": 4}]]


def test_a_ride_behind_a_var_to_var_check_has_no_var_when():
    from pipeline.world.graph import script_warps

    vv = b"\x22" + (0x405E).to_bytes(2, "little") + (0x405F).to_bytes(2, "little") + b"\x06\x04" \
        + (0x08003100).to_bytes(4, "little") + b"\x02"
    ctx = _ride_ctx(vv)
    sw, = script_warps(ctx.rom, ctx.profile, ctx.data["maps"])
    assert sw["var_gated"] is True and "var_when" not in sw


def test_a_var_gated_ride_edge_keeps_var_when_and_an_unknown_script_drops_it():
    route = make_map("0.19", ["...", "..."])
    town = make_map("0.11", ["...", "..."])
    ge = [[{"var": 0x405E, "op": ">=", "value": 4}]]
    eq = [[{"var": 0x4063, "op": "==", "value": 1}]]
    one = {"map": "0.11", "at": None, "dest": [0, 19], "warp_id": None, "xy": None, "cmd": "showobjectat",
           "ride": True, "var_gated": True, "var_when": ge}
    e, = edges_of(build_graph_from_sources([route, town], script_warps=[one]), kind="script_warp")
    assert e["var_when"] == ge
    e, = edges_of(build_graph_from_sources([route, town], script_warps=[one, {**one, "var_when": eq}]),
                  kind="script_warp")
    assert e["var_when"] == ge + eq                 # either script's paths reach it
    unknown = {k: v for k, v in one.items() if k != "var_when"}
    for sw in ([one, unknown], [unknown, one]):
        e, = edges_of(build_graph_from_sources([route, town], script_warps=sw), kind="script_warp")
        assert e["var_gated"] is True and "var_when" not in e, sw
    plain = {k: v for k, v in unknown.items() if k != "var_gated"}
    e, = edges_of(build_graph_from_sources([route, town], script_warps=[one, plain]), kind="script_warp")
    assert "var_gated" not in e and "var_when" not in e


def test_a_layout_swap_behind_a_variable_check_gives_the_warp_its_var_when():
    from pipeline.world.graph import _swap_condition

    ge = {"var": 0x405E, "op": ">=", "value": 4}
    assert _swap_condition([([ge], [])]) == {"var_when": [[ge]]}
    assert _swap_condition([([ge], []), ([{"check": "compare_var_to_var", "taken": True}], [])]) == "var"
    a = make_map("0.0", ["_..."], warps=[warp(0, 0, 0, 1, 0)])
    b = make_map("0.1", ["..", ".."], warps=[warp(1, 0, 0, 0, 0)])
    (e,) = edges_of(build_graph_from_sources([a, b], retiled={"0.0": {(0, 0): {"var_when": [[ge]]}}}),
                    kind="warp", map="0.0")
    assert e["var_gated"] is True and e["var_when"] == [[ge]] and "layout_flags" not in e


# -- review fixes: a condition the extractor can not carry makes the swap's variable state unknown ----------------

def _u16(v):
    return v.to_bytes(2, "little")


def _swap_of(script: bytes):
    """_swap_condition of the paths of `script` (at 0x3000) that reach its setmaplayoutindex."""
    from pipeline.rom.extract.script import load_cmds
    from pipeline.rom.extract.triggers import script_paths
    from pipeline.world.graph import _swap_condition
    from tests.test_extract_scan import B, STD, a

    b = B()
    b.put(0x3000, script)
    b.put(0x3800, b"\xa7" + _u16(7) + b"\x02")                    # setmaplayoutindex 7; end
    b.put(0x3900, b"\x02")
    paths, _over = script_paths(b.rom(), a(0x3000), load_cmds(), a(STD))
    return _swap_condition([(w, t) for w, t, _ in paths if any(c.name == "setmaplayoutindex" for c in t)])


def _if(cond, off, call=False):
    return (b"\x07" if call else b"\x06") + bytes([cond]) + (0x08000000 + off).to_bytes(4, "little")


def _cmp(var, val):
    return b"\x21" + _u16(var) + _u16(val)


def test_a_swap_behind_a_specials_result_is_unknown():
    """Review finding 1 (15.13's stairs): setvar 0x8004; special; compare VAR_RESULT, 0; call_if == swap."""
    sc = b"\x16" + _u16(0x8004) + _u16(0x10) + b"\x25" + _u16(0xEA) + _cmp(0x800D, 0) + _if(1, 0x3800, call=True) \
        + _cmp(0x40C0, 0) + _if(5, 0x3900) + b"\x02"
    assert _swap_of(sc) == "var"


def test_a_swaps_flag_check_stays_in_its_path():
    """Review finding 2: compare var, 2; goto_if != end; checkflag F; goto_if unset end; swap."""
    sc = _cmp(0x4050, 2) + _if(5, 0x3900) + b"\x2b" + _u16(0x123) + _if(0, 0x3900) + b"\xa7" + _u16(7) + b"\x02"
    assert _swap_of(sc) == {"var_when": [[{"var": 0x4050, "op": "==", "value": 2}, {"flag": 0x123, "set": True}]]}


def test_a_swap_behind_a_check_not_modelled_is_unknown():
    """Review finding 3: a goto_if after a command _branch does not read gives a bare {check} entry."""
    sc = _cmp(0x4050, 2) + _if(5, 0x3900) + b"\xa0" + _if(1, 0x3800) + b"\x02"
    assert _swap_of(sc) == "var"


def test_a_swap_behind_a_variable_the_script_changed_first_is_unknown():
    """Review finding 4: addvar 0x4050, 1; compare 0x4050, 3; goto_if == swap: the saved value is not 3."""
    sc = b"\x17" + _u16(0x4050) + _u16(1) + _cmp(0x4050, 3) + _if(1, 0x3800) + b"\x02"
    assert _swap_of(sc) == "var"


def test_two_variable_swaps_on_one_tile_join_and_an_unknown_one_wins():
    """Review finding 5: keep() joined nothing; the first variable condition hid the other."""
    from pipeline.world.graph import _keep_cond

    ge = [[{"var": 0x405E, "op": ">=", "value": 4}]]
    eq = [[{"var": 0x405F, "op": "==", "value": 1}]]
    assert _keep_cond({"var_when": ge}, {"var_when": eq}) == {"var_when": ge + eq}
    assert _keep_cond({"var_when": ge}, "var") == "var" and _keep_cond("var", {"var_when": ge}) == "var"
    assert _keep_cond({"var_when": ge}, None) is None and _keep_cond({"var_when": ge}, [{"flag": 1, "set": True}]) \
        == [{"flag": 1, "set": True}]


# -- extra edges: rides whose destination game code picks, from a per-ROM file (Task 18) -----------------------

def _cable(**kw):
    return {"kind": "script_warp", "ride": True, "map": "0.0", "at": [1, 1], "dest": "0.1", "dest_at": [1, 1],
            "via": "cable car", "checks": {"flags": [], "items": []}, "var_when": None, "basis": "rom",
            "evidence": "test", **kw}


def _stations():
    up = make_map("0.0", ["#.#", "#.#", "...", "..."])      # the attendant's corridor, then the floor
    down = make_map("0.1", ["...", "...", "..."])
    return up, down


def test_an_extra_ride_joins_two_regions_the_scripts_can_not():
    up, down = _stations()
    assert not edges_of(build_graph_from_sources([up, down]), kind="script_warp")
    g = build_graph_from_sources([up, down], extra=[_cable()])
    e, = edges_of(g, kind="script_warp")
    assert (e["from"], e["to"], e["gate"], e["at"], e["map"]) == ("0.0:0", "0.1:0", "story", [1, 1], "0.0")
    assert (e["ride"], e["via"], e["extra"]) == (True, "cable car", True)
    assert "checks" not in e and "var_gated" not in e and not g.dropped and g.notes["extra edges"] == 1
    ck = {"flags": [5], "items": []}
    when = [[{"var": 0x40A3, "op": "==", "value": 1}]]
    e, = edges_of(build_graph_from_sources([up, down], extra=[_cable(checks=ck, var_when=when)]), kind="script_warp")
    assert (e["checks"], e["var_gated"], e["var_when"]) == (ck, True, when)


def test_an_extra_ride_on_a_wall_or_a_missing_map_is_dropped_and_adds_nothing():
    up, down = _stations()
    for bad in (_cable(at=[0, 0]), _cable(dest_at=[5, 5]), _cable(dest="7.7")):
        g = build_graph_from_sources([up, down], extra=[bad])
        assert not edges_of(g, kind="script_warp") and "extra edges" not in g.notes, bad
        d, = g.dropped
        assert (d["kind"], d["reason"], d["map"]) == ("extra", "tile in no region", "0.0"), bad


def test_extra_edges_reads_the_file_and_refuses_a_record_off_the_schema(tmp_path):
    import json

    from pipeline.world.graph import extra_edges

    path = tmp_path / "extra_edges.json"
    assert extra_edges(path) == []                                  # most ROMs have no file
    path.write_text(json.dumps({"schema": "...", "edges": [_cable()]}))
    assert extra_edges(path) == [_cable()]
    for bad in (_cable(at=[1]), _cable(dest=[0, 1]), _cable(basis="guess"), _cable(ride=False),
                _cable(checks={"flags": []}), _cable(via=""), {k: v for k, v in _cable().items() if k != "evidence"},
                _cable(var_when=[[[0x40A3, 1]]]), _cable(var_when=[[{"var": 0x40A3, "op": "=", "value": 1}]])):
        path.write_text(json.dumps({"edges": [bad]}))
        with pytest.raises(ValueError):
            extra_edges(path)
    path.write_text(json.dumps({"schema": "..."}))
    with pytest.raises(ValueError):
        extra_edges(path)
    path.write_text(json.dumps({"edges": [_cable(var_when=[[{"var": 0x40A3, "op": ">=", "value": 1}, {"flag": 5, "set": True}]])]}))
    assert extra_edges(path)[0]["var_when"][0][1] == {"flag": 5, "set": True}


@needs_rom
def test_seaglass_cable_car_gives_mt_chimney_a_way_from_route_112(rom_graph):
    """Survey Q8: the attendant at (6,6) of each station starts the ride; no other way joins the two stations."""
    from pipeline.exec.travel import GateView, Nav
    from pipeline.world.graph import extra_edges

    rom, profile, maps, g0 = rom_graph
    extra = extra_edges(rom_dir(SEAGLASS) / "extra_edges.json")
    assert len(extra) == 3
    from pipeline.world.graph import build_graph as bg
    g = bg(rom, profile, maps, extra)
    rides = {(e["from"], e["to"]) for e in g.edges if e.get("extra") and e["via"] == "cable car"}
    assert rides == {("19.0:7", "19.1:7"), ("19.1:7", "19.0:7")} and g.notes["extra edges"] == 3
    assert not [d for d in g.dropped if d["kind"] == "extra"]
    route = max(_town_nodes(g, maps, "Route 112"), key=lambda n: n["tiles_count"])["id"]
    chimney = {n["id"] for n in g.nodes if n["map"] == "24.12"}
    gates = GateView(badges=set(range(1, 9)), hm={m: True for m in ("Cut", "Surf", "Strength", "Rock Smash")},
                     flag=lambda n: True, rides=True)
    assert Nav(g0).plan(route, chimney, gates).get("no_path")
    p = Nav(g).plan(route, chimney, gates)
    assert not p.get("no_path") and any(e.get("via") == "cable car" for e in p["edges"])


# -- round 6 item 319: a map whose scripts swap its layout on every path is built from the swapped layout ---------

def layout_swap_rom(every_path: bool):
    """(rom, profile, maps) of a synthetic ROM: map 0.0 (base layout 1: two strips split by a wall, the warp at (3,0)
    on plain floor) whose on-transition script swaps in layout 2 (one region, a door at (3,0)); every path (Route 131's
    shape: a check guards only a call that does nothing, then the swap) or only one branch. Map 0.1 (layout 3) has
    the door back."""
    from pipeline.rom.extract.maps import MapInfo
    from tests.test_extract_scan import MS, B as Rom, a, ctx_for

    b = Rom(size=0x8000)
    fl, wall, door = B.MB_NORMAL | 3 << 12, B.MB_NORMAL | 1 << 10 | 3 << 12, B.MB_NON_ANIMATED_DOOR | 3 << 12
    b.put(0x4000 + 0x10, a(0x4100).to_bytes(4, "little"))
    b.put(0x4100, ATTRS)
    b.put(0x4020 + 0x10, a(0x4600).to_bytes(4, "little"))
    grids = {1: [fl, fl, wall, fl] * 2, 2: [fl, fl, fl, door, fl, fl, fl, fl], 3: [fl, door]}
    for lid, grid in grids.items():
        lay, at = 0x5000 + 0x20 * (lid - 1), 0x5000 + 0x100 * lid
        w = 2 if lid == 3 else 4
        b.put(lay, w.to_bytes(4, "little") + (len(grid) // w).to_bytes(4, "little") + bytes(4)
              + a(at).to_bytes(4, "little") + a(0x4000).to_bytes(4, "little") + a(0x4020).to_bytes(4, "little"))
        b.put(at, b"".join(v.to_bytes(2, "little") for v in grid))
        b.put(0x5400 + 4 * (lid - 1), a(lay).to_bytes(4, "little"))          # gMapLayouts
    for num, (hdr, ev, lid, wx, scripts) in enumerate([(0x6000, 0x6100, 1, 3, MS), (0x6040, 0x6200, 3, 1, 0)]):
        b.put(hdr, a(0x5000 + 0x20 * (lid - 1)).to_bytes(4, "little") + a(ev).to_bytes(4, "little")
              + (a(scripts) if scripts else 0).to_bytes(4, "little") + bytes(6) + lid.to_bytes(2, "little"))
        b.put(ev, bytes([0, 1, 0, 0]) + bytes(4) + a(ev + 0x80).to_bytes(4, "little") + bytes(8))
        b.put(ev + 0x80, wx.to_bytes(2, "little") + bytes(2) + bytes([3, 0, 1 - num, 0]))
    b.put(MS, b"\x03" + a(0x3000).to_bytes(4, "little") + b"\x00")             # on-transition -> 0x3000
    cmp = b"\x21" + _u16(0x405E) + _u16(4)
    if every_path:      # compare; call_if >= (a call that only returns); call swap; end
        b.put(0x3000, cmp + b"\x07\x04" + a(0x3800).to_bytes(4, "little") + b"\x04" + a(0x3900).to_bytes(4, "little")
              + b"\x02")
    else:               # compare; call_if >= swap; end
        b.put(0x3000, cmp + b"\x07\x04" + a(0x3900).to_bytes(4, "little") + b"\x02")
    b.put(0x3800, b"\x03")
    b.put(0x3900, b"\xa7" + _u16(2) + b"\x03")                                # setmaplayoutindex 2; return
    maps = [MapInfo(0, 0, a(0x6000), 1, "Sea", a(0x6100), a(MS)), MapInfo(0, 1, a(0x6040), 2, "Pillar", a(0x6200), 0)]
    ctx = ctx_for(b, maps)
    return ctx.rom, ctx.profile, maps


def test_a_map_whose_scripts_swap_its_layout_on_every_path_is_built_from_that_layout():
    from pipeline.world.graph import always_layouts

    rom, profile, maps = layout_swap_rom(every_path=True)
    assert always_layouts(rom, profile, maps) == {"0.0": 2}
    g = build_graph(rom, profile, maps)
    assert g.notes["layouts"] == {"0.0": 2}
    assert [n["id"] for n in g.nodes if n["map"] == "0.0"] == ["0.0:0"]          # layout 2: one region
    (e,) = edges_of(g, kind="warp", map="0.0")
    assert e["from"] == "0.0:0" and "var_gated" not in e and "layout_flags" not in e
    assert g.notes["layout swaps behind a condition (base layout, conditional doors)"] == []


def test_a_layout_swap_on_one_branch_keeps_the_base_layout_and_a_conditional_door():
    from pipeline.world.graph import always_layouts

    rom, profile, maps = layout_swap_rom(every_path=False)
    assert always_layouts(rom, profile, maps) == {}
    g = build_graph(rom, profile, maps)
    assert g.notes["layouts"] == {}
    assert sorted(n["id"] for n in g.nodes if n["map"] == "0.0") == ["0.0:0", "0.0:1"]
    (e,) = edges_of(g, kind="warp", map="0.0")
    assert e["from"] == "0.0:1" and e["var_gated"] is True
    assert g.notes["layout swaps behind a condition (base layout, conditional doors)"] == ["0.0 layout 2"]


# -- round 6 Task 6: dive and emerge by the engine's tile rule (TrySetDiveWarp) and setdivewarp map scripts ----------

UNDERWATER = 5      # MAP_TYPE_UNDERWATER


def _sea_and_floor(surface_rows, floor_rows, dive=True, emerge=True):
    sea = make_map("0.0", surface_rows, connections=[Connection("dive", 0, 0, 1)] if dive else [])
    floor = make_map("0.1", floor_rows, connections=[Connection("emerge", 0, 0, 0)] if emerge else [],
                     map_type=UNDERWATER)
    return build_graph_from_sources([sea, floor])


def test_dive_from_deep_water_onto_an_underwater_floor_of_land_kind():
    g = _sea_and_floor(["~DD.", "~DD."], ["..ss", "..ss"])
    assert [n["id"] for n in g.nodes if n["map"] == "0.1"] == ["0.1:0"]      # floor and seaweed: one region
    (e,) = edges_of(g, gate="dive", map="0.0")
    assert (e["from"], e["to"], e["kind"]) == ("0.0:0", "0.1:0", "gate") and e["at"] == [1, 0]   # a deep-water tile
    # emerging: from any floor tile, whatever the tile above (onto the water, or the land at x 3)
    assert {e["to"]: e["at"] for e in edges_of(g, gate="dive", map="0.1")} == {"0.0:0": [0, 0], "0.0:1": [3, 0]}


def test_deep_water_on_a_map_with_no_dive_connection_gives_no_dive_edge():
    g = _sea_and_floor(["DDDD"], ["...."], dive=False)
    assert not edges_of(g, gate="dive", map="0.0")


def test_no_emerge_from_a_no_surfacing_tile():
    g = _sea_and_floor(["DD##"], ["NN.."])
    assert not edges_of(g, gate="dive", map="0.1")           # the floor under the water is all no-surfacing
    assert edges_of(g, gate="dive", map="0.0")


def test_a_setdivewarp_map_script_gives_a_dive_edge_to_its_tile():
    sea = make_map("0.0", ["DD..", "...."])
    floor = make_map("0.1", ["...."], map_type=UNDERWATER)
    dw = [{"map": "0.1", "dest": [0, 0], "warp_id": 0xFF, "xy": [3, 1], "on": 6},
          {"map": "0.0", "dest": [0, 1], "warp_id": 0xFF, "xy": [2, 0], "on": 5}]
    g = build_graph_from_sources([sea, floor], dive_warps=dw)
    (up,) = edges_of(g, gate="dive", map="0.1")
    assert (up["from"], up["to"]) == ("0.1:0", "0.0:1")      # to the land region holding (3, 1)
    (down,) = edges_of(g, gate="dive", map="0.0")
    assert (down["from"], down["to"], down["at"]) == ("0.0:0", "0.1:0", [0, 0])


def test_a_connection_beats_the_setdivewarp():
    sea = make_map("0.0", ["DD", ".."], connections=[Connection("dive", 0, 0, 1)])
    floor = make_map("0.1", ["..", ".."], map_type=UNDERWATER)
    other = make_map("0.2", [".."])
    g = build_graph_from_sources([sea, floor, other],
                                 dive_warps=[{"map": "0.0", "dest": [0, 2], "warp_id": 0xFF, "xy": [0, 0], "on": 5}])
    assert {e["to"] for e in edges_of(g, gate="dive", map="0.0")} == {"0.1:0"}


def test_dive_warps_reads_setdivewarp_from_each_map_script_type():
    import struct

    from tests.test_extract_scan import MS, B as RB, a, ctx_for, mi
    from pipeline.world.graph import dive_warps

    b = RB()
    b.put(MS, b"\x06" + struct.pack("<I", a(0x3000)) + b"\x05" + struct.pack("<I", a(0x3100)) + b"\x00")
    b.put(0x3000, b"\x40\x18\x47\xff" + struct.pack("<HH", 10, 19) + b"\x02")      # setdivewarp 24.71, 10, 19
    b.put(0x3100, b"\x40\x00\x31\xff" + struct.pack("<HH", 60, 31) + b"\x02")
    ctx = ctx_for(b, [mi(group=24, num=70, scripts=MS)])
    assert dive_warps(ctx.rom, ctx.profile, ctx.data["maps"]) == [
        {"map": "24.70", "dest": [24, 71], "warp_id": 0xFF, "xy": [10, 19], "on": 6, "script": f"0x{a(0x3000):08X}"},
        {"map": "24.70", "dest": [0, 49], "warp_id": 0xFF, "xy": [60, 31], "on": 5, "script": f"0x{a(0x3100):08X}"}]


# Doubled arrow warps (note 336): a same-way arrow warp to the same map one step further along the arrow is unreachable.
ARROW = {"north": B.MB_NORTH_ARROW_WARP, "south": B.MB_SOUTH_ARROW_WARP, "east": B.MB_EAST_ARROW_WARP,
         "west": B.MB_WEST_ARROW_WARP}
STEP = {"north": (0, -1), "south": (0, 1), "east": (1, 0), "west": (-1, 0)}
DOUBLED = "arrow warps behind a same-way arrow warp to the same map (unreachable)"


def arrow_room(tiles, warps):
    """5x5 floor room; `tiles` {(x, y): behaviour} overrides the floor (elevation 3 kept), `warps` its warp events."""
    src = make_map("0.0", ["....."] * 5, warps=warps)
    for (x, y), beh in tiles.items():
        src.grid[y * 5 + x] = beh | (3 << 12)
    return src


def doors(*keys):
    return [make_map(k, ["..", ".."], warps=[warp(1, 0, 0, 0)]) for k in keys]


def warp_ats(g):
    return sorted(tuple(e["at"]) for e in edges_of(g, kind="warp", map="0.0"))


@pytest.mark.parametrize("way", ["north", "south", "east", "west"])
def test_doubled_arrow_warps_keep_only_the_front_one(way):
    dx, dy = STEP[way]
    front, back = (2, 2), (2 + dx, 2 + dy)        # the dropped one is further along the arrow
    a = arrow_room({front: ARROW[way], back: ARROW[way]}, [warp(*front, 0, 1), warp(*back, 0, 1)])
    g = build_graph_from_sources([a, *doors("0.1")])
    assert warp_ats(g) == [front]
    assert g.notes.get(DOUBLED) == 1
    assert not g.dropped


def test_doubled_arrow_warps_to_different_maps_both_kept():
    a = arrow_room({(2, 1): ARROW["north"], (2, 2): ARROW["north"]}, [warp(2, 1, 0, 1), warp(2, 2, 0, 2)])
    g = build_graph_from_sources([a, *doors("0.1", "0.2")])
    assert warp_ats(g) == [(2, 1), (2, 2)]
    assert DOUBLED not in g.notes


@pytest.mark.parametrize("front_beh", [ARROW["east"], ARROW["south"], B.MB_NON_ANIMATED_DOOR])
def test_stacked_warps_not_both_same_way_arrows_both_kept(front_beh):
    a = arrow_room({(2, 1): ARROW["north"], (2, 2): front_beh}, [warp(2, 1, 0, 1), warp(2, 2, 0, 1)])
    g = build_graph_from_sources([a, *doors("0.1")])
    assert warp_ats(g) == [(2, 1), (2, 2)]
    assert DOUBLED not in g.notes


def test_a_single_arrow_warp_with_floor_behind_it_is_kept():
    a = arrow_room({(2, 1): ARROW["north"]}, [warp(2, 1, 0, 1)])
    g = build_graph_from_sources([a, *doors("0.1")])
    assert warp_ats(g) == [(2, 1)]
    assert DOUBLED not in g.notes


def test_the_doubled_arrow_skip_leaves_regions_and_node_ids_alone():
    tiles = {(1, 1): ARROW["north"], (1, 2): ARROW["north"], (2, 1): ARROW["north"], (2, 2): ARROW["north"]}
    doubled = arrow_room(tiles, [warp(x, y, 0, 1) for x, y in tiles])
    front_only = arrow_room(tiles, [warp(1, 2, 0, 1), warp(2, 2, 0, 1)])
    g, h = (build_graph_from_sources([m, *doors("0.1")]) for m in (doubled, front_only))
    assert g.nodes == h.nodes
    assert g.edges == h.edges
    assert g.notes.get(DOUBLED) == 2


# -- regions per level (D-337) --------------------------------------------------------------

def test_a_bridge_over_a_floor_is_two_regions_and_its_tile_sits_in_both():
    """A 15 tile keeps the elevation one came with: the bridge (4) and the floor under it (3) are two regions."""
    from pipeline.world.graph import map_regions, region_at, regions_of
    m = make_map("0.0", ["#^#", ".=.", "#^#"])         # "^" elevation 4, "=" 15, "." 3
    label, _ = map_regions(m)
    bridge, floor = label[(1, 0)], label[(0, 1)]
    assert bridge != floor and label[(1, 2)] == bridge and label[(2, 1)] == floor
    assert regions_of(label, (1, 1)) == {bridge, floor}
    assert (region_at(label, (1, 1), 4), region_at(label, (1, 1), 3)) == (bridge, floor)
    assert len(build_graph_from_sources([m]).nodes) == 2


def test_a_plain_bridge_joins_its_banks_and_a_0_tile_resets_the_elevation():
    from pipeline.world.graph import map_regions
    assert len(set(map_regions(make_map("0.0", ["^===^"]))[0].values())) == 1    # one level end to end
    label, _ = map_regions(make_map("0.0", [".=^"]))      # 3 to 15 to 4: no way across (was one region)
    assert label[(0, 0)] != label[(2, 0)]
    assert len(set(map_regions(make_map("0.0", ["^=o=."]))[0].values())) == 1   # the 0 tile resets: 4 meets 3


@needs_rom
def test_victory_road_b2f_bridge_and_the_floor_under_it_are_apart_and_the_lake_joins_them(rom_graph):
    """odyssey-01-6: from the bridge (14,20) to (5,26) under it the way is the west shore, Surf, down the waterfall
    (no Waterfall needed), the lower pool and ashore under the bridge."""
    from pipeline.exec.travel import GateView, Nav
    from pipeline.world.graph import map_regions, map_source, region_at
    rom, _p, maps, g = rom_graph
    m = next(m for m in maps if (m.group, m.num) == (24, 45))
    obstacles = {int(s["script"], 16): s["gate"] for s in g.notes["obstacle scripts"]}
    label, node_id = map_regions(map_source(rom, m), obstacles, set(), g.notes["objects moved by scripts"],
                                 g.notes["step trigger gates"])
    on_bridge, under = node_id(region_at(label, (14, 20), 4)), node_id(label[(5, 26)])
    assert on_bridge != under and node_id(label[(13, 24)]) == under
    assert node_id(region_at(label, (14, 20), 3)) == under          # the same tile, walked from below
    gates = GateView(badges=set(range(1, 9)), hm={"Surf": True, "Waterfall": False})
    plan = Nav(g).plan(on_bridge, {under}, gates)
    assert [e["gate"] for e in plan["edges"]] == ["surf", "waterfall", None]
    assert plan["edges"][1]["down"] and plan["edges"][1]["to"] == node_id(label[(13, 17)])
    up = next(e for e in g.edges if e["gate"] == "waterfall" and e["from"] == plan["edges"][1]["to"]
              and e["to"] == plan["edges"][1]["from"])
    assert "down" not in up and not gates.check(up)[0]               # climbing back needs the HM


def test_plain_tiles_at_the_waters_elevation_beside_it_are_surfed_over_whether_or_not_a_waterfall_is_above(monkeypatch):
    """The foam row below a waterfall; `f`: a plain tile at elevation 1."""
    rows = ["#~#", "#W#", "#f#", "#~#"]
    monkeypatch.setitem(CHARS, "W", (B.MB_WATERFALL, 0, 1))
    monkeypatch.setitem(CHARS, "f", (B.MB_NORMAL, 0, 1))
    kinds = lambda g: {tuple(n["sample_tile"]): n["kind"] for n in g.nodes}  # noqa: E731
    g = build_graph_from_sources([make_map("0.0", rows)])
    at = {n["id"]: tuple(n["sample_tile"]) for n in g.nodes}
    assert set(kinds(g).values()) == {"water"}
    assert {(at[e["from"]], at[e["to"]], e["gate"], bool(e.get("down"))) for e in g.edges} == {
        ((1, 0), (1, 2), "waterfall", True), ((1, 2), (1, 0), "waterfall", False), ((1, 2), (1, 3), None, False),
        ((1, 3), (1, 2), None, False)}
    assert kinds(build_graph_from_sources([make_map("0.0", ["~f"])]))[(1, 0)] == "water"        # no waterfall
    assert kinds(build_graph_from_sources([make_map("0.0", ["~."])]))[(1, 0)] == "land"         # a shore
    assert kinds(build_graph_from_sources([make_map("0.0", ["#f"])]))[(1, 0)] == "land"         # no water
    # a warp he steps off onto it: walked on
    assert kinds(build_graph_from_sources([make_map("0.0", ["~f"], warps=[warp(1, 0, 0, 0, 0)])]))[(1, 0)] == "land"


@pytest.mark.parametrize("rows, joins", [
    (["^^^", "#d#", "..."], (1, 2)),       # a walkable roof above: the door belongs to the floor below
    (["...", "#d#", "###"], (1, 0)),       # floor above only
    (["###", ".d#", "###"], (0, 1)),       # floor beside only
    (["^^^", ".d.", "..."], (1, 2)),       # floor below and beside
    (["###", "#d#", "###"], None),         # nothing beside: a region of its own
])
def test_a_solid_door_is_a_leaf_of_the_floor_it_is_entered_from(rows, joins):
    r = _Regions(make_map("0.0", rows, warps=[warp(1, 1, 0, 1, 0)]), {}, set())
    others = {li for t, li in r.label.items() if t != (1, 1)}
    assert r.label[(1, 1)] == r.label[joins] if joins else r.label[(1, 1)] not in others
