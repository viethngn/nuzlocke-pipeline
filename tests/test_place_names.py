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
