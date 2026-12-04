"""Independent checks of D-342 (League lobby 16.10): heal_at_center with an off-camera nurse; place names that join a
nurse and a clerk. Fakes only; the Seaglass checks read roms/seaglass-*/extracted and skip when it is absent."""
import json
from pathlib import Path

import pytest

from pipeline.exec.travel import Nav
from pipeline.state.reader import Obj
from pipeline.world.place_names import derive
from tests.test_field import CENTER, PLACES, Sim, center_sim, make_world, mon

NURSE = Obj(1, 3, 2, 0, 0, False)          # local id 1 at her places.json tile (3, 2)
CLERK = Obj(2, 16, 2, 0, 0, False)         # the lobby's clerk, far from her


def run(objects, *, key=CENTER, pos=(3, 4), places=None):
    sim = center_sim(key=key, pos=pos)
    sim.s.objects = list(objects)
    if places is not None:
        sim._nav = lambda: type("N", (), {"places": places})()
    return sim, sim.heal_at_center()


def heals(sim, r):
    return r["reason"] == "healed" and sim.interacts == ["up"]


def test_nurse_live_on_her_tile_with_a_clerk_heals_as_before():
    sim, r = run([NURSE, CLERK])
    assert heals(sim, r) and sim.walks == []


def test_nurse_live_on_another_tile_is_refused_and_the_hint_says_where():
    sim, r = run([Obj(1, 5, 2, 0, 0, False), CLERK], pos=(7, 5))
    assert r["status"] == "failed" and r["reason"] == "nurse_not_found" and "(5, 2)" in r["hint"]
    assert sim.walks == [] and sim.interacts == []


def test_nurse_not_spawned_no_objects_at_all_is_walked_to():
    sim, r = run([], pos=(7, 5))
    assert heals(sim, r) and sim.walks == [(3, 4, True, False)]


def test_nurse_not_spawned_only_the_clerk_live_is_walked_to_and_the_clerk_is_not_talked_to():
    sim, r = run([CLERK], pos=(7, 5))
    assert heals(sim, r) and sim.walks == [(3, 4, True, False)]      # the stand tile is the nurse's, not the clerk's


def test_after_travel_into_a_center_with_the_nurse_not_spawned_it_still_heals():
    sim = center_sim()                                              # outside: travel_to puts it on CENTER (3, 5)
    sim.s.objects = []
    r = sim.heal_at_center()
    assert sim.travels == ["pokemon_center"] and heals(sim, r)


def test_a_follower_with_the_nurses_local_id_is_not_the_nurse():
    sim, r = run([Obj(1, 9, 9, 0, 0, True)], pos=(7, 5))           # is_follower: ignored, so she is not live
    assert heals(sim, r)


def test_a_nurse_row_without_a_local_id_never_refuses():
    # latent: places.json always writes local_id; but without one the live-elsewhere guard is gone (old: refused
    # whenever objects were live and none stood on her tile)
    places = [{"kind": "pokemon_center", "map": CENTER, "town": "Town", "object": {"x": 3, "y": 2}}]
    sim, r = run([Obj(1, 5, 2, 0, 0, False)], places=places)
    assert heals(sim, r)


def test_a_flag_hidden_nurse_is_walked_to_then_fails_as_no_heal_prompt_with_no_heal():
    sim = center_sim(key=CENTER, pos=(7, 5))
    sim.s.objects = [CLERK]
    sim.dialog = ("", False)                                        # A at an empty tile: nothing opens
    r = sim.heal_at_center()
    assert r["status"] == "failed" and r["reason"] == "no_heal_prompt" and r.get("healed") is not True
    assert sim.walks == [(3, 4, True, False)] and sim.chooses == []   # it did walk first; nothing was chosen


def test_another_npc_on_the_nurses_tile_while_she_is_not_live_is_talked_to():
    # characterises (old code did the same: any object on the tile passed): the only guard is the dialogue check
    sim, r = run([Obj(9, 3, 2, 0, 0, False)])
    assert sim.interacts == ["up"] and r["reason"] == "healed"      # fake dialog is the nurse's: no way to tell in a fake


# -- place names

MAPS = [{"group": g, "num": n, "mapsec_name": s} for g, n, s in
        [(0, 3, "Rustboro City"), (11, 5, "Rustboro City"), (11, 6, "Rustboro City"), (11, 7, "Rustboro City"),
         (11, 8, "Rustboro City"), (11, 9, "Rustboro City")]]


def _e(frm, to, at=(0, 0)):
    return {"from": f"{frm}:0", "to": f"{to}:0", "kind": "warp", "gate": None, "at": list(at), "map": frm}


GRAPH = {"nodes": [], "edges": [{"from": "0.3:0", "to": "0.3:0", "kind": "connection", "gate": None, "at": [0, 0],
                                 "map": "0.3"},
                               _e("0.3", "11.5", (1, 1)), _e("0.3", "11.6", (2, 2)), _e("0.3", "11.7", (3, 3)),
                               _e("0.3", "11.8", (4, 4)), _e("11.5", "11.9")]}


def pk(kind, m):
    return {"kind": kind, "map": m, "town": "Rustboro City"}


def test_both_orders_and_kinds_give_one_name():
    for places in ([pk("pokemon_center", "11.5"), pk("mart", "11.5")], [pk("mart", "11.5"), pk("pokemon_center", "11.5")]):
        n = derive(MAPS, GRAPH, places, [])
        assert n["11.5"]["name"] == "Rustboro City: Pokémon Center and Mart"
        assert "pokemon_center and mart" in n["11.5"]["basis"]


def test_a_pc_row_does_not_count_and_a_gym_still_wins():
    n = derive(MAPS, GRAPH, [pk("pc", "11.5"), pk("mart", "11.5"), pk("mart", "11.6"), pk("pokemon_center", "11.6")],
               [{"id": "g", "name": "G", "kind": "gym", "maps": ["11.6"]}])
    assert n["11.5"]["name"] == "Rustboro City: Mart" and n["11.6"]["name"] == "Rustboro City: Gym"


def test_two_combined_maps_in_a_town_are_told_apart_and_inner_rooms_follow_the_root():
    places = [pk(k, m) for m in ("11.5", "11.7") for k in ("pokemon_center", "mart")]
    n = derive(MAPS, GRAPH, places, [])
    assert n["11.5"]["name"] == "Rustboro City: Pokémon Center and Mart (door at 1,1)"
    assert n["11.7"]["name"] == "Rustboro City: Pokémon Center and Mart (door at 3,3)"
    assert n["11.9"]["name"] == n["11.5"]["name"] + ", inner map 11.9" and n["11.9"]["root"] == n["11.5"]["name"]


EXT = next(iter(Path("roms").glob("seaglass-*/extracted")), None)
needs_seaglass = pytest.mark.skipif(EXT is None or not (EXT / "places.json").exists(), reason="no seaglass extract")


def _j(f):
    return json.loads((EXT / f).read_text())


@needs_seaglass
def test_seaglass_exactly_these_maps_changed_name():
    import subprocess
    import types

    src = subprocess.check_output(["git", "show", "e6515e89~1:pipeline/world/place_names.py"]).decode()
    old_mod = types.ModuleType("old_pn")
    exec(compile(src, "old", "exec"), old_mod.__dict__)                  # the pre-D-342 derive, from git
    pl = _j("places.json")
    args = (_j("maps.json"), _j("world_graph.json"), pl["places"], _j("bosses.json")["bosses"], pl["signs"])
    old, new = old_mod.derive(*args), derive(*args)
    changed = {k: (old[k]["name"], new[k]["name"]) for k in new if old[k]["name"] != new[k]["name"]}
    assert set(changed) == {"16.9", "16.10", "26.60", "26.61", "26.62", "26.63", "26.64", "26.65", "26.88"}
    assert changed["16.10"] == ("Ever Grande City: Mart", "Ever Grande City: Pokémon Center and Mart")
    assert changed["26.60"] == ("Trainer Hill: Mart", "Trainer Hill: Pokémon Center and Mart")
    assert all(n.startswith(o.split(",")[0].replace("Mart", "Pokémon Center and Mart")) for o, n in changed.values())


@needs_seaglass
@pytest.mark.parametrize("target,maps", [
    ("Ever Grande City Pokemon Center", {"16.10", "16.12"}), ("Ever Grande City Mart", {"16.10"}),
    ("Ever Grande City: Mart", {"16.10"}), ("Ever Grande City: Pokémon Center and Mart", {"16.10"}),
    ("Trainer Hill Mart", {"26.60"}), ("Trainer Hill Pokemon Center", {"26.60"}),
    ("Trainer Hill: Pokémon Center and Mart", {"26.60"}), ("Ever Grande City", {"0.8"}),
])
def test_seaglass_travel_targets_still_resolve(target, maps):
    r = Nav.load(EXT).resolve(target)
    assert "error" not in r and r["maps"] == maps


@needs_seaglass
def test_seaglass_every_center_and_mart_map_is_in_the_nav_and_every_town_phrase_resolves():
    nav = Nav.load(EXT)
    for p in nav.places:
        if p["kind"] in ("pokemon_center", "mart") and p["map"] in nav.by_map and not p.get("outdoor"):  # D-346
            word = "Pokemon Center" if p["kind"] == "pokemon_center" else "Mart"
            r = nav.resolve(f"{p['town']} {word}")
            assert "error" not in r and p["map"] in r["maps"], (p, r)


@needs_seaglass
def test_seaglass_places_every_center_has_a_local_id_one_per_map():
    cs = [p for p in _j("places.json")["places"] if p["kind"] == "pokemon_center"]
    assert all(isinstance(p["object"].get("local_id"), int) for p in cs)
    assert len({p["map"] for p in cs}) == len(cs)                      # `centers` is keyed by map: one nurse each
