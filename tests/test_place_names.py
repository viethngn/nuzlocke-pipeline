"""Indoor maps get names the extract supports (notes item 108): travel_to takes them, events keep the town."""
from types import SimpleNamespace as NS

import pytest

from pipeline.exec.travel import Nav
from pipeline.world.graph import Graph
from pipeline.world.place_names import derive


def _e(frm, to, kind="warp", at=(0, 0)):
    return {"from": f"{frm}:0", "to": f"{to}:0", "kind": kind, "gate": None, "at": list(at), "map": frm}


# Rustboro (0.3) and Route 104 (0.4) joined by a connection; 11.x are Rustboro's interiors, as in Seaglass
MAPS = [{"group": g, "num": n, "mapsec_name": s} for g, n, s in [
    (0, 3, "Rustboro City"), (0, 4, "Route 104"), (11, 0, "Rustboro City"), (11, 1, "Rustboro City"),
    (11, 3, "Rustboro City"), (11, 5, "Rustboro City"), (11, 7, "Rustboro City"), (8, 1, "Petalburg City"),
    (24, 7, "Granite Cave"), (24, 8, "Granite Cave")]]
EDGES = [_e("0.3", "0.4", "connection"), _e("0.4", "0.3", "connection"),
         _e("0.3", "11.0", at=(11, 15)), _e("0.3", "11.0", at=(12, 15)), _e("11.0", "0.3"), _e("11.0", "11.1"),
         _e("11.1", "11.0"), _e("0.3", "11.3", at=(26, 19)), _e("11.3", "0.3"), _e("0.3", "11.5", at=(16, 38)),
         _e("0.3", "11.7", at=(16, 45)), _e("8.1", "0.4"), _e("0.4", "24.7", at=(3, 3)), _e("24.7", "24.8")]
GRAPH = {"nodes": [{"id": f"{k}:0", "map": k, "tiles_count": 9, "kind": "land", "sample_tile": [0, 0]}
                   for k in sorted({f"{m['group']}.{m['num']}" for m in MAPS})], "edges": EDGES}
PLACES = [{"kind": "pokemon_center", "map": "11.5", "town": "Rustboro City"},
          {"kind": "mart", "map": "11.7", "town": "Rustboro City"}]
BOSSES = [{"id": "roxanne-265", "name": "Roxanne", "kind": "gym", "maps": ["11.3"]},
          {"id": "norman-269", "name": "Norman", "kind": "gym", "maps": ["8.1"]}]
AREAS = {"rustboro-city": {"id": "rustboro-city", "name": "Rustboro City",
                           "maps": ["0.3", "11.0", "11.1", "11.3", "11.5", "11.7"]}}


def names():
    return derive(MAPS, GRAPH, PLACES, BOSSES)


def nav():
    return Nav(Graph(nodes=GRAPH["nodes"], edges=EDGES), map_names={k: v["name"] for k, v in names().items()},
               areas=AREAS, places=PLACES)


def test_indoor_maps_get_derived_names_streets_and_caves_keep_theirs():
    n = names()
    assert n["11.3"] == {"name": "Rustboro City: Gym", "town": "Rustboro City", "derived": True,
                         "basis": "boss trainer roxanne-265"}
    assert n["11.5"]["name"] == "Rustboro City: Pokémon Center"
    assert n["11.7"]["name"] == "Rustboro City: Mart"
    assert n["11.0"]["name"] == "Rustboro City: building (door at 11,15)"
    assert n["11.1"]["name"] == "Rustboro City: building (door at 11,15), inner map 11.1"
    assert n["0.3"] == {"name": "Rustboro City", "town": "Rustboro City", "derived": False}
    assert n["24.7"]["name"] == n["24.8"]["name"] == "Granite Cave"      # a cave floor: no street door
    assert not n["24.8"]["derived"]


def test_a_map_with_a_nurse_and_a_clerk_names_both():
    # odyssey-01-6: the League lobby (a nurse and a clerk) read "Ever Grande City: Mart"
    n = derive(MAPS, GRAPH, PLACES + [{"kind": "mart", "map": "11.5", "town": "Rustboro City"}], BOSSES)
    assert n["11.5"]["name"] == "Rustboro City: Pokémon Center and Mart"
    assert n["11.7"]["name"] == "Rustboro City: Mart"


def test_no_graph_means_todays_section_names():
    assert {k: v["name"] for k, v in derive(MAPS).items()}["11.3"] == "Rustboro City"


@pytest.mark.parametrize("target", ["Rustboro City Gym", "rustboro city gym", "Rustboro Gym",
                                    "Rustboro City: Gym"])
def test_gym_name_resolves_to_its_map(target):
    r = nav().resolve(target)
    assert r["maps"] == {"11.3"} and r["tile"] is None


def test_center_by_short_town_name():
    assert nav().resolve("Rustboro Pokemon Center")["maps"] == {"11.5"}


def test_town_still_means_its_street():
    assert nav().resolve("Rustboro City")["maps"] == {"0.3"}


def test_ambiguous_name_lists_candidates():
    r = nav().resolve("gym")
    assert "error" in r and r["candidates"] == ["Petalburg City: Gym", "Rustboro City: Gym"]


def test_travel_to_done_reports_the_map_name_and_town():
    from test_travel import Sim

    sim = Sim()
    sim._travel_nav.map_names = {**sim._travel_nav.map_names, "0.0": "Oldale Town: building (door at 1,1)"}
    sim._travel_nav.towns = {"0.0": "Oldale Town"}
    r = sim.travel_to([0, 0])
    assert r["status"] == "done" and r["map_name"] == "Oldale Town: building (door at 1,1)"
    assert r["town"] == "Oldale Town"


def test_boss_info_names_the_gym_as_travel_to_takes_it(tmp_path):
    import json

    from pipeline.nuzlocke import lookups

    for f, v in (("maps", MAPS), ("world_graph", GRAPH), ("places", {"places": PLACES}),
                 ("bosses", {"bosses": BOSSES, "segments": []})):
        (tmp_path / f"{f}.json").write_text(json.dumps(v))
    view = lookups.boss_info(lookups.Extracted(tmp_path), name_or_id="roxanne-265")
    assert view["maps"] == ["Rustboro City: Gym"]
    assert nav().resolve(view["maps"][0])["maps"] == {"11.3"}


def test_indoor_event_has_the_specific_name_and_the_town_area_keys_unchanged():
    from pipeline.run.recorder import Recorder

    ext = {"maps": MAPS, "map_names": names(), "areas": {"areas": list(AREAS.values())}}
    rec = Recorder.__new__(Recorder)
    rec.extracted = ext
    assert rec._map_name(11, 3) == "Rustboro City: Gym"
    assert rec._town(11, 3) == "Rustboro City"
    assert rec._map_name(0, 3) == "Rustboro City" and rec._town(0, 3) == "Rustboro City"
    # the rules engine keys areas by area id over map ids, never by a name: the gym stays in rustboro-city
    from pipeline.nuzlocke.engine import RulesEngine
    eng = NS(map_area={m: a["id"] for a in AREAS.values() for m in a["maps"]}, rules=NS(separate_fishing_surf=False))
    eng.area_of = lambda m: RulesEngine.area_of(eng, m)
    assert RulesEngine.area_key(eng, [11, 3]) == RulesEngine.area_key(eng, [0, 3]) == "rustboro-city"


# -- buildings named from the sign at their door (Task 24)
DEVON_SIGN = [{"map": "0.3", "at": [27, 20], "text": "DEVON CORP."}]


def test_a_sign_at_the_door_names_the_building():
    n = derive(MAPS, GRAPH, PLACES, None, DEVON_SIGN)
    assert n["11.3"] == {"name": "Rustboro City: Devon Corp.", "town": "Rustboro City", "derived": True,
                         "basis": "sign at 27,20"}


def test_a_sign_never_renames_a_kind_building():
    assert derive(MAPS, GRAPH, PLACES, BOSSES, DEVON_SIGN)["11.3"]["name"] == "Rustboro City: Gym"


def test_the_nearer_sign_wins_and_mixed_case_is_kept():
    signs = DEVON_SIGN + [{"map": "0.3", "at": [26, 20], "text": "Corp. Annex"}]
    assert derive(MAPS, GRAPH, PLACES, None, signs)["11.3"]["name"] == "Rustboro City: Corp. Annex"


# a street (1.0) with two doors two tiles apart (2.0 at 5,5; 2.1 at 7,5) and one lone door (2.2 at 20,5)
T_MAPS = [{"group": g, "num": n, "mapsec_name": s} for g, n, s in [
    (1, 0, "Lilycove City"), (1, 1, "Route 121"), (2, 0, "Lilycove City"), (2, 1, "Lilycove City"),
    (2, 2, "Lilycove City")]]
T_GRAPH = {"edges": [_e("1.0", "1.1", "connection"), _e("1.1", "1.0", "connection"),
                     _e("1.0", "2.0", at=(5, 5)), _e("1.0", "2.1", at=(7, 5)), _e("1.0", "2.2", at=(20, 5))]}


@pytest.mark.parametrize("sign", [
    {"map": "1.0", "at": [6, 6], "text": "BAKERY"},                         # near two doors
    {"map": "1.0", "at": [21, 6], "text": "ROUTE 121"},                      # a route sign: a section name
    {"map": "1.0", "at": [21, 6], "text": "→ JAGGED PATH"},                  # an arrow: another place
    {"map": "1.0", "at": [21, 6], "text": "TO ROUTE 121"},                   # a direction: a section past the start
    {"map": "1.0", "at": [21, 6], "text": "Welcome! This is the harbor"},    # reads as a sentence
    {"map": "1.0", "at": [21, 12], "text": "BAKERY"},                        # 7 tiles away
    {"map": "1.1", "at": [21, 6], "text": "BAKERY"},                         # another map
])
def test_a_sign_names_nothing_unless_it_reads_like_one_doors_name(sign):
    n = derive(T_MAPS, T_GRAPH, None, None, [sign])
    assert [v["name"] for k, v in sorted(n.items()) if k.startswith("2.")] == [
        "Lilycove City: building (door at 5,5)", "Lilycove City: building (door at 7,5)",
        "Lilycove City: building (door at 20,5)"]


def test_a_sign_names_the_building_whose_door_is_nearest_even_past_three_tiles():
    """Live fault: Rustboro's DEVON CORPORATION sign is 5 tiles from the nearer tile of Devon's two-wide door (and 9
    from the Gym's), past the old 3-tile reach, so the building kept 'building (door at 11,15)'."""
    sign = [{"map": "0.3", "at": [17, 20], "text": "DEVON CORPORATION"}]
    assert derive(MAPS, GRAPH, PLACES, BOSSES, sign)["11.0"]["name"] == "Rustboro City: Devon Corporation"


def test_a_line_that_starts_with_a_section_name_still_names():
    sign = {"map": "1.0", "at": [21, 6], "text": "LILYCOVE CITY GAME CORNER"}
    assert derive(T_MAPS, T_GRAPH, None, None, [sign])["2.2"]["name"] == "Lilycove City: Lilycove City Game Corner"


def test_a_lone_door_takes_its_sign_title_cased():
    sign = {"map": "1.0", "at": [21, 6], "text": "MR. BRINEY'S COTTAGE"}
    assert derive(T_MAPS, T_GRAPH, None, None, [sign])["2.2"]["name"] == "Lilycove City: Mr. Briney's Cottage"


def sign_nav():
    n = derive(MAPS, GRAPH, PLACES, None, DEVON_SIGN)
    nv = Nav(Graph(nodes=GRAPH["nodes"], edges=EDGES), map_names={k: v["name"] for k, v in n.items()},
             areas=AREAS, places=PLACES)
    nv.towns = {k: v["town"] for k, v in n.items()}
    nv.inner = {k: v["root"] for k, v in n.items() if v.get("root")}
    return nv


def test_a_sign_named_building_resolves():
    assert sign_nav().resolve("Devon Corp")["maps"] == {"11.3"}


def test_an_unknown_building_lists_the_towns_buildings():
    r = sign_nav().resolve("Rustboro Bakery")
    assert r["error"] == "unknown place 'Rustboro Bakery'"
    assert r["buildings"] == ["Rustboro City: Devon Corp.", "Rustboro City: Mart", "Rustboro City: Pokémon Center",
                              "Rustboro City: building (door at 11,15)"]


def test_a_building_and_its_own_inner_rooms_are_one_target():
    """11.0 (door 11,15) named from a sign; 11.1 is its inner room: the name means the building, not a choice."""
    n = derive(MAPS, GRAPH, PLACES, BOSSES, [{"map": "0.3", "at": [12, 16], "text": "DEVON CORP."}])
    assert n["11.1"]["name"] == "Rustboro City: Devon Corp., inner map 11.1" and n["11.1"]["root"] == n["11.0"]["name"]
    nv = Nav(Graph(nodes=GRAPH["nodes"], edges=EDGES), map_names={k: v["name"] for k, v in n.items()}, areas=AREAS,
             places=PLACES)
    nv.inner = {k: v["root"] for k, v in n.items() if v.get("root")}
    assert nv.resolve("Devon Corp")["maps"] == {"11.0"}
    assert nv.resolve("Devon Corp inner map 11.1")["maps"] == {"11.1"}


def test_the_buildings_list_says_how_many_it_left_out():
    nv = sign_nav()
    nv.map_names = {**nv.map_names, **{f"30.{i}": f"Rustboro City: house {i:02}" for i in range(12)}}
    nv.towns = {**nv.towns, **{f"30.{i}": "Rustboro City" for i in range(12)}}
    nv.by_map = {**nv.by_map, **{f"30.{i}": [f"30.{i}:0"] for i in range(12)}}
    r = nv.resolve("Rustboro Bakery")
    assert len(r["buildings"]) == 10 and r["buildings_not_listed"] == 6


def test_an_inner_room_is_left_out_of_the_buildings_by_its_root_not_its_name():
    nv = sign_nav()
    nv.map_names = {**nv.map_names, "30.0": "Rustboro City: back room"}       # no ", inner map " in the name
    nv.towns = {**nv.towns, "30.0": "Rustboro City"}
    nv.by_map = {**nv.by_map, "30.0": ["30.0:0"]}
    nv.inner = {**nv.inner, "30.0": "Rustboro City: Devon Corp."}
    assert "Rustboro City: back room" not in nv.resolve("Rustboro Bakery")["buildings"]
    nv.inner.pop("30.0")
    assert "Rustboro City: back room" in nv.resolve("Rustboro Bakery")["buildings"]


def test_an_unknown_place_with_no_town_word_lists_no_buildings():
    assert "buildings" not in sign_nav().resolve("Bakery")
