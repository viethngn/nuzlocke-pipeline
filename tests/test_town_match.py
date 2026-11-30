"""Town names match by unique prefix (live-run note 349): match_towns, heal_at_center, buy(town=), travel_to places."""
from types import SimpleNamespace as NS

from pipeline.exec.travel import Nav, _norm, match_towns
from test_field import two_center_sim
from test_mart import MartGame, shop_exec
from test_travel import AREAS, GRAPH, NAMES

HOENN = ["Dewford Town", "Slateport City", "Mauville City", "Lavaridge Town", "Lavender Town"]


def test_match_towns_takes_a_unique_prefix_any_case():
    for want in ("Dewford", "dewford", "DEWFORD town"):
        assert match_towns(_norm(want), HOENN) == ["Dewford Town"]
    assert match_towns("slateport", HOENN) == ["Slateport City"]


def test_match_towns_exact_beats_prefix_and_lists_an_ambiguous_one():
    assert match_towns("route 1", ["Route 1", "Route 10"]) == ["Route 1"]
    assert match_towns("route", ["Route 10", "Route 1"]) == ["Route 1", "Route 10"]
    assert match_towns("lav", HOENN) == ["Lavaridge Town", "Lavender Town"]


def test_match_towns_unknown_or_empty_is_nothing():
    assert match_towns("zzz", HOENN) == [] and match_towns("", HOENN) == [] and match_towns("x", [None, ""]) == []


def center(m, town):
    return {"kind": "pokemon_center", "map": m, "town": town, "object": {"x": 3, "y": 2, "local_id": 1}}


CENTERS = [center("0.5", "Dewford Town"), center("0.6", "Slateport City"),
           center("0.7", "Lavaridge Town"), center("0.8", "Lavender Town")]


def heal_sim():
    sim = two_center_sim([])
    sim._nav = lambda: NS(places=CENTERS)
    return sim


def test_heal_takes_a_town_prefix_and_its_center_phrase():
    for town, to in (("Dewford", [0, 5]), ("dewford", [0, 5]), ("Dewford Pokemon Center", [0, 5]),
                     ("slateport", [0, 6]), (" 0.8", [0, 8])):           # the last: a map key still works
        sim = heal_sim()
        r = sim.heal_at_center(town=town)
        assert r["reason"] == "healed" and sim.travels == [to], town


def test_heal_refuses_an_ambiguous_town_and_presses_nothing():
    sim = heal_sim()
    r = sim.heal_at_center(town="lav")
    assert (r["status"], r["reason"]) == ("failed", "bad_target")
    assert "matches several towns" in r["hint"] and "nothing was pressed" in r["hint"]
    assert r["candidates"] == ["Lavaridge Town", "Lavender Town"]
    assert sim.travels == [] and sim.walks == [] and sim.interacts == [] and sim.route_calls == []


def test_heal_unknown_town_still_lists_the_towns():
    sim = heal_sim()
    r = sim.heal_at_center(town="zzz")
    assert (r["status"], r["reason"]) == ("failed", "bad_target") and "candidates" not in r
    assert r["towns"] == ["Dewford Town", "Lavaridge Town", "Lavender Town", "Slateport City"] and sim.travels == []


SHOPS = [{"map": "1.1", "kind": "mart", "town": "Lavaridge Town"}, {"map": "1.2", "kind": "mart", "town": "Lavender Town"},
         {"map": "2.2", "kind": "mart", "town": "Slateport City"}, {"map": "3.3", "kind": "mart", "town": "Mauville City"}]


def mart_exec(g):
    ex, went = shop_exec(g, {"1.1", "1.2", "2.2", "3.3"})
    ex._nav = lambda: NS(places=SHOPS, map_names={})
    return ex, went


def test_buy_town_prefix_limits_the_sellers_to_that_towns_mart():
    g = MartGame(money=1000)
    ex, went = mart_exec(g)
    ex.buy("Potion", 1, town="slate")
    ex.buy("Potion", 1, town="Mauville Mart")
    ex.buy("Potion", 1, town=" 1.2 ")
    assert went == ["2.2", "3.3", "1.2"]


def test_buy_refuses_an_ambiguous_town_and_presses_nothing():
    g = MartGame(money=1000)
    ex, went = mart_exec(g)
    r = ex.buy("Potion", 1, town="lav")
    assert (r["status"], r["reason"]) == ("failed", "bad_target") and "matches several towns" in r["hint"]
    assert "nothing was pressed" in r["hint"] and r["candidates"] == ["Lavaridge Town", "Lavender Town"]
    r = ex.buy("Potion", 1, town="zzz")
    assert r["reason"] == "bad_target" and "Slateport City" in r["towns"] and "candidates" not in r
    assert went == [] and g.log == []


def test_resolve_place_takes_a_prefix_and_refuses_an_ambiguous_town():
    nav = Nav(GRAPH, map_names=NAMES, areas=AREAS,
              places=[center("0.1", "Oldale Town"), center("0.4", "Olivine City")])
    r = nav._resolve_place("oldale pokemon center")
    assert r["maps"] == {"0.1"} and r["label"] == "Oldale Town Pokémon Center"
    r = nav._resolve_place("ol pokemon center")
    assert "matches several towns" in r["error"] and r["candidates"] == ["Oldale Town", "Olivine City"]
    assert "maps" not in r
