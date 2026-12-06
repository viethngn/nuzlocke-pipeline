"""M6 Task 7b: the world data of vanilla Emerald (maps, warps, Fly, Pokemon Centers and marts, rotating gates, obstacle
scripts, HM gates matched ignoring case) on a temp copy of the rom dir after a full `run_extract` (the `ex_run` fixture
of test_extract_vanilla_scan.py: nothing is written into roms/emerald-us-f3ae0881).

Expected values are parsed from pret/pokeemerald @ acea1ac (.scratch/pret/pokeemerald), file cited per assertion.
"""
import json
import re
from collections import Counter
from types import SimpleNamespace

import pytest

from tests.test_extract_vanilla_scan import PRET, ROM_FILES, ex_run, needs_pret  # noqa: F401 (ex_run: fixture)

pytestmark = pytest.mark.skipif(not ROM_FILES, reason="Emerald ROM not present")


def _groups() -> dict[str, list[str]]:
    """pret data/maps/map_groups.json: group name -> map names, in order (group id = position in group_order)."""
    d = json.loads((PRET / "data/maps/map_groups.json").read_text())
    return {g: d[g] for g in d["group_order"]}


def _map_ids() -> dict[str, str]:
    """map dir name -> "group.num"."""
    return {m: f"{g}.{n}" for g, names in enumerate(_groups().values()) for n, m in enumerate(names)}


def _pret_map(name: str) -> dict:
    return json.loads((PRET / "data/maps" / name / "map.json").read_text())


# -- maps, mapsec names, warps -------------------------------------------------------------------------

@needs_pret
def test_34_map_groups_518_maps_equal_pret(ex_run):
    maps = ex_run.read("maps")
    groups = _groups()
    assert len(groups) == 34 and sum(map(len, groups.values())) == 518          # map_groups.json
    assert len(maps) == 518 and len({m["group"] for m in maps}) == 34
    assert {f"{m['group']}.{m['num']}" for m in maps} == set(_map_ids().values())
    assert Counter(m["group"] for m in maps) == Counter({g: len(n) for g, n in enumerate(groups.values())})


@needs_pret
def test_mapsec_names_equal_pret_for_every_map_and_five_known(ex_run):
    secs = {s["id"]: s["name"] for s in
            json.loads((PRET / "src/data/region_map/region_map_sections.json").read_text())["map_sections"]}
    ids = _map_ids()
    got = {f"{m['group']}.{m['num']}": m["mapsec_name"] for m in ex_run.read("maps")}
    # pret writes the names in capitals ("LITTLEROOT TOWN"): ours are title case
    bad = {k: (got[k], secs[_pret_map(n)["region_map_section"]]) for n, k in ids.items()
           if _pret_map(n)["region_map_section"] in secs
           and got[k].casefold() != secs[_pret_map(n)["region_map_section"]].casefold()}
    assert not bad, bad
    for name, want in {"PetalburgCity": "PETALBURG CITY", "LittlerootTown": "LITTLEROOT TOWN", "FortreeCity_Gym": "FORTREE CITY",
                       "Route101": "ROUTE 101", "LavaridgeTown_Gym_1F": "LAVARIDGE TOWN"}.items():
        assert secs[_pret_map(name)["region_map_section"]] == want and got[ids[name]].upper() == want


@needs_pret
def test_littleroot_town_has_pret_three_warps(ex_run):
    from pipeline.world.mapdata import MAP_HEADER_SIZE, decode_map_header
    m = next(m for m in ex_run.ctx.data["maps"] if (m.group, m.num) == (0, 9))
    warps = decode_map_header(ex_run.rom, ex_run.rom.bytes_at(m.header_addr, MAP_HEADER_SIZE)).warps
    ids = _map_ids()
    want = [(w["x"], w["y"], tuple(map(int, ids[_dest_dir(w["dest_map"])].split("."))), int(w["dest_warp_id"]))
            for w in _pret_map("LittlerootTown")["warp_events"]]                  # data/maps/LittlerootTown/map.json
    assert len(warps) == 3
    assert [(w.x, w.y, (w.dest_group, w.dest_num), w.warp_id) for w in warps] == want
    assert [w["dest_map"] for w in _pret_map("LittlerootTown")["warp_events"]] == [
        "MAP_LITTLEROOT_TOWN_MAYS_HOUSE_1F", "MAP_LITTLEROOT_TOWN_BRENDANS_HOUSE_1F", "MAP_LITTLEROOT_TOWN_PROFESSOR_BIRCHS_LAB"]


def _dest_dir(const: str) -> str:
    """MAP_LITTLEROOT_TOWN_MAYS_HOUSE_1F -> the pret map dir name, by the `id` of each map.json."""
    return next(p.parent.name for p in (PRET / "data/maps").glob("*/map.json") if json.loads(p.read_text())["id"] == const)


# -- Fly ----------------------------------------------------------------------------------------------

@needs_pret
def test_fly_destinations_are_the_16_visited_flag_towns_of_pret(ex_run):
    text = (PRET / "include/constants/flags.h").read_text()
    base = int(re.search(r"#define SYSTEM_FLAGS\s.*// (0x[0-9A-F]+)", text)[1], 16)
    visited = [(m[1], base + int(m[2], 16)) for m in re.finditer(r"#define FLAG_VISITED_(\w+)\s+\(SYSTEM_FLAGS \+ (0x[0-9A-F]+)\)", text)]
    assert len(visited) == 16 and base == 0x860
    got = ex_run.read("fly")["destinations"]
    assert [(d["name"], d["visited_flag"]) for d in got] == [(n.replace("_", " ").title(), f) for n, f in visited]
    assert [d["name"] for d in got][-1] == "Ever Grande City"
    # each destination is the town's own map: its mapsec name is the destination's name
    names = {f"{m['group']}.{m['num']}": m["mapsec_name"] for m in ex_run.read("maps")}
    assert all(names[d["map"]] == d["name"] for d in got)


# -- Pokemon Centers and marts ---------------------------------------------------------------------------

@needs_pret
def test_the_18_nurse_maps_are_found_as_pokemon_centers(ex_run):
    ids = _map_ids()
    nurse = {k for n, k in ids.items()
             if any(o["graphics_id"] == "OBJ_EVENT_GFX_NURSE" for o in _pret_map(n).get("object_events", []))}
    centers = {p["map"] for p in ex_run.read("places")["places"] if p["kind"] == "pokemon_center"}
    pcs = {p["map"] for p in ex_run.read("places")["places"] if p["kind"] == "pc"}
    assert len(nurse) == 18 and centers == nurse == pcs
    # 16 of them are the *_PokemonCenter_1F maps; the other two have a nurse too (a counter on the way to the League,
    # the Trainer Hill entrance), and are healing places as well
    other = {n for n, k in ids.items() if k in nurse and not n.endswith("_PokemonCenter_1F")}
    assert other == {"EverGrandeCity_PokemonLeague_1F", "TrainerHill_Entrance"}


@needs_pret
def test_marts_match_pret_except_the_decoration_shops(ex_run):
    ids = _map_ids()
    plain: Counter = Counter()
    decor: set[str] = set()
    for p in (PRET / "data/maps").glob("*/scripts.inc"):
        t = p.read_text()
        plain[p.parent.name] = len(re.findall(r"^\s*pokemart\s+\w+", t, re.M))          # `pokemart <list>`
        if re.search(r"^\s*pokemartdecoration2?\s+\w+", t, re.M):
            decor.add(p.parent.name)
    marts = Counter(p["map"] for p in ex_run.read("places")["places"] if p["kind"] == "mart")
    want = {ids[n] for n, c in plain.items() if c}
    assert set(marts) == want and len(want) == 19
    only_decor = {n for n in decor if not plain[n]}
    assert only_decor == {"FortreeCity_DecorationShop", "Route104_PrettyPetalFlowerShop", "LilycoveCity_DepartmentStore_5F",
                          "LilycoveCity_DepartmentStoreRooftop"}                         # the four decoration shops
    assert not {ids[n] for n in only_decor} & set(marts)
    assert marts["0.1"] == plain["SlateportCity"] == 2                                   # the two market stalls (outdoors)
    assert sum(marts.values()) == 23


# -- rotating gates (pret src/rotating_gate.c) -----------------------------------------------------------

def _pret_gate_configs():
    src = (PRET / "src/rotating_gate.c").read_text()
    shapes = {n: i for i, n in enumerate(re.findall(r"^\s*(GATE_SHAPE_\w+),$", src, re.M))}            # enum :25-121
    orient = {n: i for i, n in enumerate(re.findall(r"^\s*(GATE_ORIENTATION_\d+),$", src, re.M))}      # enum :123-156
    assert shapes["GATE_SHAPE_T2"] == 5 and orient["GATE_ORIENTATION_90"] == 1

    def table(name):
        body = re.search(rf"{name}\[\] =\s*\{{(.*?)\n\}};", src, re.S)[1]
        return [{"at": [int(x), int(y)], "shape": shapes[s], "orientation": orient[o]}
                for x, y, s, o in re.findall(r"\{\s*(\d+),\s*(\d+),\s*(\w+),\s*(\w+)\}", body)]
    return table("sRotatingGate_FortreePuzzleConfig"), table("sRotatingGate_TrickHousePuzzleConfig")   # :191-202, :204-217


@needs_pret
def test_rotating_gates_equal_pret_fortree_gym_and_trick_house_puzzle_6(ex_run):
    fortree, trick = _pret_gate_configs()
    ids = _map_ids()
    assert ids["FortreeCity_Gym"] == "12.1" and ids["Route110_TrickHousePuzzle6"] == "29.8"
    got = ex_run.read("rotating_gates")["puzzles"]
    assert set(got) == {"12.1", "29.8"}
    assert got["12.1"]["gates"] == fortree and len(fortree) == 8
    assert got["29.8"]["gates"] == trick and len(trick) == 11
    # rotating_gate.c:193: { 6, 7, GATE_SHAPE_T2, GATE_ORIENTATION_90 }
    assert got["12.1"]["gates"][0] == {"at": [6, 7], "shape": 5, "orientation": 1}
    assert got["12.1"]["map_key"] == "0x010C" and got["29.8"]["map_key"] == "0x081D"      # group | num << 8 (1 << 8 | 12, 8 << 8 | 29)
    assert next(c for n, ok, c in ex_run.report.checks if n.startswith("rotating gate tables"))


# -- obstacle scripts and field moves -------------------------------------------------------------------

@needs_pret
def test_obstacle_scripts_are_pret_cut_rock_smash_strength_with_party_knows(ex_run):
    from pipeline.rom.symbols import parse_sym, sym_file_for
    sym = parse_sym(sym_file_for(ex_run.profile.sha1).read_text())
    found = {s["gate"]: s for s in ex_run.read("world_graph")["notes"]["obstacle scripts"]}
    assert set(found) == {"cut", "rock_smash", "strength"}
    src = (PRET / "data/scripts/field_move_scripts.inc").read_text()
    for gate, label, move, badge in (("cut", "EventScript_CutTree", "Cut", 1), ("rock_smash", "EventScript_RockSmash", "Rock Smash", 3),
                                     ("strength", "EventScript_StrengthBoulder", "Strength", 4)):
        s = found[gate]
        body = re.search(rf"^{label}::\n(.*?)\n\n", src, re.M | re.S)[1]
        assert f"goto_if_unset FLAG_BADGE0{badge}_GET" in body and "checkpartymove" in body       # field_move_scripts.inc
        assert (int(s["script"], 16), s["move"], s["badge"], s["check"]) == (sym[label], move, badge, "checkpartymove")
    fm = ex_run.profile.mechanics["field_moves"]
    assert fm["rule"] == "party_knows"
    assert fm["badges"] == {"Cut": 1, "Flash": 2, "Rock Smash": 3, "Strength": 4, "Surf": 5, "Fly": 6, "Dive": 7, "Waterfall": 8}


@needs_pret
def test_hm_gates_are_matched_ignoring_case_the_rom_names_are_upper_case(ex_run):
    hms = re.findall(r"F\((\w+)\)", re.search(r"FOREACH_HM\(F\)(.*?)\n\n", (PRET / "include/constants/tms_hms.h").read_text(), re.S)[1])
    assert hms == ["CUT", "FLY", "SURF", "STRENGTH", "FLASH", "ROCK_SMASH", "WATERFALL", "DIVE"]
    got = {i["name"]: i["tm_move_name"] for i in ex_run.read("items").values() if re.fullmatch(r"HM0\d", i["name"])}
    assert got == {f"HM0{n}": m.replace("_", " ") for n, m in enumerate(hms, 1)}              # "ROCK SMASH": not "Rock Smash"
    detail = next(d for n, ok, d in ex_run.report.checks if n.startswith("every HM gate has an HM item") and ok)
    assert "all located" in detail
    # each HM move is the tm_move_name of an item some script gives, under its upper-case name
    assert {m.replace("_", " ") for m in hms} <= {e["tm_move_name"] for e in ex_run.events if e.get("tm_move_name")}


@pytest.mark.parametrize("name", ["Rock Smash", "ROCK SMASH"])           # Seaglass (expansion) names vs vanilla names
def test_obstacle_script_move_names_match_case_blind_and_keep_our_name(monkeypatch, name):
    import struct

    from pipeline.world import graph as G
    from pipeline.world.rom_image import ROM_BASE
    from tests.test_field_moves import _obstacle_rom
    monkeypatch.setattr(G, "_hm_and_move_names", lambda rom, p: ({687: name}, {249: name}.get))
    profile = SimpleNamespace(rom_tables={}, mechanics={"badge_flags": [2149 + i for i in range(8)]})
    check = b"\x47" + struct.pack("<HH", 687, 1)                                      # checkitem HM06, 1
    found, ev = G.obstacle_script_map(_obstacle_rom(check), profile, Counter({ROM_BASE + 0x100: 3}))
    assert found == {ROM_BASE + 0x100: "rock_smash"} and ev["scripts"][0]["move"] == "Rock Smash"


@pytest.mark.parametrize("cut,surf", [("Cut", "Surf"), ("CUT", "SURF")])
def test_reach_finds_an_hm_item_whatever_the_case_of_its_move_name(cut, surf):
    from pipeline.world.reach import compute_reach
    from tests.test_reach import SEGMENTS, hm_event, world
    g, _ev = world()
    ev = [hm_event("1.0", cut, 100, "HM01"), hm_event("1.1", surf, 101, "HM03")]
    r = compute_reach(g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5})
    assert (r.map_seg["1.1"], r.map_seg["1.2"], r.map_seg["1.4"]) == (0, 5, 1)       # as test_reach.test_surf_area_gets_the_surf_segment
