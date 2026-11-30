"""Reach-based area order and method opening (pipeline/world/reach.py)."""
import json

import pytest

from pipeline.paths import rom_dir
from pipeline.world.graph import Graph
from pipeline.world.reach import apply_reach, compute_reach

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
EXT = rom_dir(SEAGLASS) / "extracted"
needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")
needs_ext = pytest.mark.skipif(not (EXT / "areas.json").exists(), reason="extracted json not present")

SEGMENTS = [{"index": i, "id": f"s{i}", "cap": 10 + 5 * i} for i in range(8)]


def node(nid, kind="land"):
    return {"id": nid, "map": nid.split(":")[0], "tiles_count": 5, "kind": kind, "sample_tile": [0, 0]}


def edge(a, b, kind="warp", gate=None):
    return {"from": a, "to": b, "kind": kind, "gate": gate, "at": [0, 0], "map": a.split(":")[0]}


def hm_event(m, move, item, name):
    return {"type": "gift_item", "map": m, "item": item, "item_name": name, "tm_move_name": move}


def area(aid, maps, level_seg=0, methods=()):
    enc = {m: {"slots": [{"species": 1, "species_name": "X", "min": 5, "max": 5}], "available_from_segment": level_seg}
           for m in methods}
    return {"id": aid, "name": aid, "mapsec": 1, "maps": maps, "first_segment": level_seg,
            "first_segment_basis": "land", "first_segment_level": 5, "encounters": enc,
            "by_map": {maps[0]: {m: {"slots": enc[m]["slots"]} for m in methods}}}


def world():
    """town(1.0) -free- route(1.1); sea(1.2) reached from the route by surf; island(1.3) is on the sea;
    cave(1.4) behind a cut tree; ship(1.5) and nowhere(1.6) have no path; the HMs sit in the town (Cut)
    and the route (Surf)."""
    nodes = [node("1.0:0"), node("1.1:0"), node("1.2:0", "water"), node("1.3:0"), node("1.4:0"),
             node("1.4:1"), node("1.5:0"), node("1.6:0")]
    edges = [edge("1.0:0", "1.1:0"), edge("1.1:0", "1.0:0"),
             edge("1.1:0", "1.2:0", "gate", "surf"), edge("1.2:0", "1.1:0", "gate", None),
             edge("1.2:0", "1.3:0", "gate", None), edge("1.3:0", "1.2:0", "gate", "surf"),
             edge("1.1:0", "1.4:0", "gate", "cut"), edge("1.4:0", "1.1:0", "gate", "cut"),
             edge("1.4:0", "1.4:1", "gate", "flag_clear:900")]
    events = [hm_event("1.0", "Cut", 100, "Hm01"), hm_event("1.1", "Surf", 101, "Hm03"),
              {"type": "gift_item", "map": "1.3", "item": 102, "item_name": "Old Rod"}]
    return Graph(nodes=nodes, edges=edges), events


def test_an_item_gate_opens_where_the_item_is_obtainable():
    g = Graph(nodes=[node("1.0:0"), node("1.1:0"), node("1.2:0"), node("1.3:0")],
              edges=[edge("1.0:0", "1.1:0", "gate", "cut"), edge("1.0:0", "1.2:0", "gate", "item:734"),
                     edge("1.0:0", "1.3:0", "gate", "item:999")])
    ev = [hm_event("1.0", "Cut", 100, "Hm01"), {"type": "gift_item", "map": "1.1", "item": 734, "item_name": "Goggles"}]
    r = compute_reach(g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 2})
    assert r.map_seg["1.2"] == 2 and "1.3" not in r.map_seg        # the goggles are behind the cut tree; 999 is nowhere
    assert r.usable_seg["item:734"] == 2 and r.usable_seg["item:999"] is None


def test_surf_area_gets_the_surf_segment():
    g, ev = world()
    r = compute_reach(g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5})
    assert r.map_seg["1.0"] == 0 and r.map_seg["1.1"] == 0
    assert r.map_seg["1.2"] == 5 and r.map_seg["1.3"] == 5      # surf: badge 5, Hm03 found at segment 0
    assert r.map_seg["1.4"] == 1                                 # cut: badge 1
    assert r.map_seg["1.4"] == r.node_seg["1.4:1"]               # flag_clear is open
    assert "1.5" not in r.map_seg and "1.6" not in r.map_seg


def test_cut_edge_into_water_still_needs_surf():
    g, ev = world()
    g.nodes.append(node("1.7:0", "water"))
    g.edges.append(edge("1.1:0", "1.7:0", "gate", "cut"))
    r = compute_reach(g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5})
    assert r.map_seg["1.7"] == 5


def test_item_behind_a_gate_delays_the_move():
    g, _ = world()
    ev = [hm_event("1.3", "Surf", 101, "Hm03")]                  # Hm03 on the island: surf is needed to reach it
    r = compute_reach(g, ev, SEGMENTS, {"1.0:0"}, {"Surf": 5})
    assert "1.3" not in r.map_seg and r.usable_seg["Surf"] is None


def test_apply_reach_areas_and_methods():
    g, ev = world()
    areas = [area("town", ["1.0"]), area("route", ["1.1", "1.2"], methods=["land", "water", "rock_smash"]),
             area("sea", ["1.2"], methods=["water"]), area("isle", ["1.3"], level_seg=2, methods=["old_rod"]),
             area("lost", ["1.5"], level_seg=3, methods=["land"])]
    ev.append(hm_event("1.1", "Rock Smash", 103, "Hm06"))
    out = apply_reach(areas, g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5, "Rock Smash": 3},
                      rods={"old_rod": "Old Rod"})
    by = {a["id"]: a for a in areas}
    assert by["town"]["first_segment_reach"] == 0 and by["town"]["segment_basis"] == "reach"
    assert by["sea"]["first_segment_reach"] == 5
    assert by["route"]["encounters"]["water"]["opens_segment_reach"] == 5      # the water node touches the area at 5
    assert by["route"]["encounters"]["land"]["opens_segment_reach"] == 0
    assert by["route"]["encounters"]["rock_smash"]["opens_segment_reach"] == 3
    assert by["route"]["by_map"]["1.1"]["water"]["opens_segment_reach"] is None   # no water on that map
    # the rod is given on the island, reachable at 5
    assert by["isle"]["encounters"]["old_rod"]["opens_segment_reach"] == 5
    # no path even with every gate open: the level estimate stays and the area is listed
    assert by["lost"]["first_segment_reach"] is None and by["lost"]["segment_basis"] == "levels"
    assert out["on_levels"] == ["lost"]
    assert by["town"]["order_reach"] < by["sea"]["order_reach"]
    assert by["lost"]["order_reach"] > by["town"]["order_reach"]


def test_rod_not_given_anywhere_stays_unknown():
    g, ev = world()
    ev = ev[:2]
    areas = [area("isle", ["1.3"], methods=["old_rod"])]
    apply_reach(areas, g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5}, rods={"old_rod": "Old Rod"})
    assert areas[0]["encounters"]["old_rod"]["opens_segment_reach"] is None


@needs_ext
def test_seaglass_extracted_reach_fields():
    areas = {a["id"]: a for a in json.loads((EXT / "areas.json").read_text())["areas"]}
    for aid in ("route-101", "route-102"):
        assert areas[aid]["first_segment_reach"] == 0 and areas[aid]["segment_basis"] == "reach"
    for aid in ("dewford-town", "pacifidlog-town"):                 # D-089: not reachable at segment 0
        assert areas[aid]["first_segment_reach"] != 0
    assert areas["route-104"]["encounters"]["water"]["opens_segment_reach"] >= 5


@needs_rom
def test_seaglass_reach_from_the_rom():
    from pipeline.world.graph import Graph as G
    g = G.from_json(json.loads((EXT / "world_graph.json").read_text()))
    assert g.nodes and g.edges


def test_story_edge_only_area_is_max_of_reach_and_levels():
    g, ev = world()
    g.nodes.append(node("1.8:0"))
    g.edges.append(edge("1.0:0", "1.8:0", "script_warp", "story"))
    areas = [area("harbor", ["1.8"], level_seg=3, methods=["land"]), area("early", ["1.8"], level_seg=0, methods=["land"])]
    apply_reach(areas, g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5})
    assert (areas[0]["first_segment_reach"], areas[0]["segment_basis"]) == (3, "reach+levels")
    assert (areas[1]["first_segment_reach"], areas[1]["segment_basis"]) == (0, "reach+levels")
    assert areas[0]["encounters"]["land"]["opens_segment_reach"] == 3
    assert areas[0]["encounters"]["land"]["opens_basis"] == "reach+levels"


def test_story_shortcut_beats_a_late_free_route():
    g, ev = world()           # the island 1.3 is surf-only (segment 5) in the free pass
    g.edges.append(edge("1.0:0", "1.3:0", "script_warp", "story"))
    areas = [area("isle", ["1.3"], level_seg=1)]
    apply_reach(areas, g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5})
    assert (areas[0]["first_segment_reach"], areas[0]["segment_basis"]) == (1, "reach+levels")
    areas = [area("isle", ["1.3"], level_seg=7)]
    apply_reach(areas, g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5})
    assert (areas[0]["first_segment_reach"], areas[0]["segment_basis"]) == (5, "reach")


def test_free_pass_closes_flag_clear():
    g, ev = world()
    r = compute_reach(g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5}, story=False)
    assert "1.4:1" not in r.node_seg


def test_an_item_ball_gate_is_open_in_both_passes():
    g, ev = world()
    for e in g.edges:
        if e["gate"] == "flag_clear:900":
            e["gate"] = "item_ball:900"
    for story in (True, False):
        assert "1.4:1" in compute_reach(g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5}, story=story).node_seg


def test_segment_conflict_when_reach_is_two_later_through_a_gate():
    g, ev = world()
    areas = [area("sea", ["1.2"], level_seg=0, methods=["water"]), area("isle", ["1.3"], level_seg=4),
             area("cave", ["1.4"], level_seg=0), area("town", ["1.0"], level_seg=0)]
    apply_reach(areas, g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5})
    by = {a["id"]: a for a in areas}
    c = by["sea"]["segment_conflict"]
    assert (c["level"], c["reach"]) == (0, 5) and "Surf" in c["why"] and "transport" in c["why"]
    assert by["sea"]["first_segment_reach"] == 5                       # the value is not changed
    assert by["sea"]["encounters"]["water"]["segment_conflict"]["reach"] == 5
    assert "segment_conflict" not in by["isle"]                          # 5 vs 4: less than 2 apart
    assert "segment_conflict" not in by["cave"]                          # 1 vs 0
    assert "segment_conflict" not in by["town"]


def test_area_with_no_level_evidence_takes_no_bare_story_lower_bound():
    """first_segment_basis "none": first_segment is the no-evidence fallback (the last segment). A story path is only a
    lower bound and a guess is no evidence for "earlier", so the fallback stands as the level (area and methods; Task 25
    review finding 1: boats carried the story pass to segment 0 across the map)."""
    g, ev = world()
    g.nodes.append(node("1.8:0"))
    g.edges.append(edge("1.0:0", "1.8:0", "gate", "flag_clear:890"))
    a = area("harbor", ["1.8"], level_seg=7, methods=["land"])
    a["first_segment_basis"], a["first_segment_level"] = "none", None
    apply_reach([a], g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5})
    assert (a["first_segment_reach"], a["segment_basis"]) == (7, "reach+levels") and "event" not in a
    assert a["encounters"]["land"]["opens_segment_reach"] == 7


def test_area_reached_only_through_a_script_warp_without_level_evidence_is_event_only():
    """A ticket ferry's script warp carries no gate: an island with no level evidence that only it reaches is
    event-only (event true, no reach segment), not "segment 0". With level evidence the story rule stands."""
    g, ev = world()
    g.nodes.append(node("1.8:0"))
    g.edges.append(edge("1.0:0", "1.8:0", "script_warp", "story"))
    a = area("faraway-island", ["1.8"], level_seg=7, methods=["land"])
    a["first_segment_basis"], a["first_segment_level"] = "none", None
    b = area("harbor", ["1.8"], level_seg=3, methods=["land"])
    apply_reach([a, b], g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5})
    assert a["event"] is True and (a["first_segment_reach"], a["segment_basis"]) == (None, "event")
    assert (a["encounters"]["land"]["opens_segment_reach"], a["encounters"]["land"]["opens_basis"]) == (None, "event")
    assert "event" not in b and (b["first_segment_reach"], b["segment_basis"]) == (3, "reach+levels")


def _ferry(checks, extra_events=()):
    """town 1.0 -> port 1.7 (behind Surf, segment 5) -ferry script warp-> island 1.8; the ticket is given in the cave
    1.4 (behind Cut, segment 1)."""
    g, ev = world()
    g.nodes += [node("1.7:0"), node("1.8:0")]
    g.edges += [edge("1.3:0", "1.7:0"), {**edge("1.7:0", "1.8:0", "script_warp", "story"), "checks": checks}]
    ev = ev + [{"type": "gift_item", "map": "1.4", "map_name": "Cave", "x": 3, "y": 4, "object_id": 2,
                "script": "0x08000100", "item": 728, "item_name": "Eon Ticket", "flag": 2227},
               {"type": "gift_item", "map": "1.4", "map_name": "Cave", "x": 3, "y": 4, "object_id": 2,
                "script": "0x08000100", "item": 727, "item_name": "S.S. Ticket", "flag": 291}, *extra_events]
    a = area("southern-island", ["1.8"], level_seg=7, methods=["land"])
    a["first_segment_basis"], a["first_segment_level"] = "none", None
    return g, ev, a


def test_ticket_ferry_island_is_reachable_with_the_ticket_and_its_giver():
    """The ferry script checks the ticket item: reachable, `access` names the ticket and its giver, the segment is the
    later of the port (5) and the gift (1)."""
    g, ev, a = _ferry({"items": [728], "flags": [999]})
    out = apply_reach([a], g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5})
    assert "event" not in a and (a["first_segment_reach"], a["segment_basis"]) == (5, "ticket")
    assert a["access"]["needs"] == "Eon Ticket" and a["access"]["candidates"] == ["Eon Ticket"]
    assert a["access"]["from"] == {"map": "1.4", "map_name": "Cave", "giver": "object 2 at (3, 4)",
                                   "script": "0x08000100", "segment": 1}
    assert (a["encounters"]["land"]["opens_segment_reach"], a["encounters"]["land"]["opens_basis"]) == (5, "ticket")
    assert out["ticket"] == ["southern-island"] and out["event_only"] == []


def test_ticket_tied_by_the_flag_its_gift_sets():
    """No checkitem, but the script checks the flag the S.S. Ticket's gift sets: that ticket is the gate."""
    g, ev, a = _ferry({"items": [], "flags": [291]})
    apply_reach([a], g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5})
    assert a["access"]["needs"] == "S.S. Ticket" and a["first_segment_reach"] == 5


def test_several_tickets_checked_says_which_is_unknown():
    g, ev, a = _ferry({"items": [728, 727], "flags": []})
    apply_reach([a], g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5})
    assert a["access"]["needs"] is None and a["access"]["candidates"] == ["Eon Ticket", "S.S. Ticket"]
    assert a["access"]["from"]["giver"] == "object 2 at (3, 4)"       # one giver hands out every candidate


def test_ferry_with_no_sourced_check_stays_event_only():
    g, ev, a = _ferry({"items": [555], "flags": [998]})
    apply_reach([a], g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5})
    assert a["event"] is True and a["first_segment_reach"] is None and "access" not in a


# -- a boat that needs only story flags; only the gates still closed are named ------------------------------

def _boat(checks):
    """town 1.0 (the port, segment 0) -boat script warp-> island 1.8; flag 500 is set by an object in the cave 1.4
    (behind Cut, segment 1)."""
    g, ev = world()
    g.nodes.append(node("1.8:0"))
    g.edges.append({**edge("1.0:0", "1.8:0", "script_warp", "story"), "checks": checks})
    setters = {"setters": {"500": [{"map": "1.4", "source": "object", "at": [3, 4], "local_id": 2, "how": "setflag"}]}}
    return g, ev, setters


def test_a_boat_whose_flags_are_set_by_a_reachable_event_opens_in_the_free_pass():
    g, ev, setters = _boat({"items": [], "flags": [500]})
    a = area("isle", ["1.8"], level_seg=3, methods=["land"])
    apply_reach([a], g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5}, flag_setters=setters)
    assert (a["first_segment_reach"], a["segment_basis"]) == (1, "reach")
    assert a["encounters"]["land"]["opens_segment_reach"] == 1
    r = compute_reach(g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5}, story=False, flag_setters=setters)
    assert r.node_seg["1.8:0"] == 1 and r.moves_without_item == []


def test_a_boat_stays_closed_in_the_free_pass_when_a_flag_has_no_setter_or_it_checks_an_item():
    for checks in ({"items": [], "flags": [500, 501]}, {"items": [728], "flags": [500]}, {"items": [], "flags": []}):
        g, ev, setters = _boat(checks)
        r = compute_reach(g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5}, story=False, flag_setters=setters)
        assert "1.8:0" not in r.node_seg, checks
    a = area("isle", ["1.8"], level_seg=3)
    apply_reach([a], g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5})           # no flag_setters: as before
    assert (a["first_segment_reach"], a["segment_basis"]) == (3, "reach+levels")


def test_a_gate_the_cheapest_path_does_not_need_is_not_named():
    """The lake 2.2 is reached at segment 5 by Surf alone (from 2.0) and by Surf then Strength (from 2.1, found first):
    the conflict names Surf only."""
    g = Graph(nodes=[node("1.0:0"), node("2.1:0"), node("2.0:0"), node("2.2:0")],
              edges=[edge("1.0:0", "2.1:0", "gate", "surf"), edge("1.0:0", "2.0:0", "gate", "surf"),
                     edge("2.1:0", "2.2:0", "gate", "strength"), edge("2.0:0", "2.2:0")])
    ev = [hm_event("1.0", "Surf", 101, "Hm03"), hm_event("1.0", "Strength", 104, "Hm04")]
    a = area("lake", ["2.2"], level_seg=0)
    apply_reach([a], g, ev, SEGMENTS, {"1.0:0"}, {"Surf": 5, "Strength": 4})
    assert a["first_segment_reach"] == 5 and a["segment_conflict"]["why"].startswith("no path without Surf among")


def test_a_gate_one_way_needs_and_another_does_not_is_not_named():
    """Reached at segment 5 by Surf + Strength and by Rock Smash alone: no one move makes it late, so none is named
    (before, the way found first named its gates)."""
    g = Graph(nodes=[node("1.0:0"), node("2.1:0"), node("2.2:0")],
              edges=[edge("1.0:0", "2.1:0", "gate", "surf"), edge("2.1:0", "2.2:0", "gate", "strength"),
                     edge("1.0:0", "2.2:0", "gate", "rock_smash")])
    ev = [hm_event("1.0", "Surf", 101, "Hm03"), hm_event("1.0", "Strength", 104, "Hm04"),
          hm_event("1.0", "Rock Smash", 106, "Hm06")]
    a = area("path", ["2.2"], level_seg=0)
    apply_reach([a], g, ev, SEGMENTS, {"1.0:0"}, {"Surf": 5, "Strength": 5, "Rock Smash": 5})
    assert a["first_segment_reach"] == 5 and "segment_conflict" not in a    # no one move makes it late


def test_a_gate_already_open_at_the_areas_level_segment_is_not_named():
    """The pond 1.9 is behind Cut (open from 1) then Surf (5); its levels say segment 2: only Surf explains the gap."""
    g, ev = world()
    g.nodes.append(node("1.9:0", "water"))
    g.edges.append(edge("1.4:0", "1.9:0", "gate", "surf"))
    g.edges = [e for e in g.edges if e["to"] != "1.2:0"]                # no other water
    a = area("pond", ["1.9"], level_seg=2)
    apply_reach([a], g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5})
    assert a["first_segment_reach"] == 5 and a["segment_conflict"]["why"].startswith("no path without Surf among")



def _hidden_boat(clearer_needs):
    """The boat 1.0 -> 1.8 is offered by an object hidden by flag 700; the island is also reached by Surf at 5."""
    g, ev, setters = _boat({"items": [], "flags": []})
    g.edges[-1]["hide_flag"] = 700
    g.edges.append(edge("1.2:0", "1.8:0", "gate", None))
    if clearer_needs is not None:
        setters["clearers"] = {"700": [{"map": "1.4", "source": "object", "at": [1, 1], "local_id": 3,
                                        "how": "clearflag", "needs": clearer_needs}]}
    return g, ev, setters


def test_a_ride_from_a_hidden_object_opens_when_what_shows_it_is_reachable():
    g, ev, setters = _hidden_boat({"items": [], "flags": [], "var": None})       # cleared in the Cut cave: segment 1
    a = area("isle", ["1.8"], level_seg=0)
    apply_reach([a], g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5}, flag_setters=setters)
    assert (a["first_segment_reach"], a["segment_basis"]) == (1, "reach+levels")


def test_a_ride_whose_object_is_shown_by_an_unplaced_script_lowers_nothing_and_is_named():
    """Cleared only by a map script behind a variable, or by nothing: the story pass does not take the ride; the
    conflict names it as a way that may open the island earlier."""
    for needs in ({"items": [], "flags": [], "var": [0x408F, 0]}, None):
        g, ev, setters = _hidden_boat(needs)
        a = area("isle", ["1.8"], level_seg=0)
        apply_reach([a], g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5}, flag_setters=setters)
        assert (a["first_segment_reach"], a["segment_basis"]) == (5, "reach"), needs
        assert "hidden object" in a["segment_conflict"]["why"] and "segment 0" in a["segment_conflict"]["why"]


def test_a_story_path_two_segments_before_the_free_pass_is_a_conflict():
    """Finding 2: the boat (no hidden object, nothing read about when it runs) gives 0, the free pass 5 (Surf)."""
    g, ev, setters = _boat({"items": [], "flags": []})
    g.edges.append(edge("1.2:0", "1.8:0", "gate", None))
    a = area("isle", ["1.8"], level_seg=0)
    apply_reach([a], g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5}, flag_setters=setters)
    assert (a["first_segment_reach"], a["segment_basis"]) == (0, "reach+levels")
    assert (a["segment_conflict"]["level"], a["segment_conflict"]["reach"]) == (0, 0)
    assert "only through a story script" in a["segment_conflict"]["why"]



def test_a_ride_behind_a_game_variable_lowers_no_segment_and_is_named():
    """A map-script ride that runs only while a variable holds a value: the island keeps its Surf segment (5) and the
    conflict names the ride."""
    g, ev, setters = _boat({"items": [], "flags": []})
    g.edges[-1]["var_gated"] = True
    g.edges.append(edge("1.2:0", "1.8:0", "gate", None))
    a = area("isle", ["1.8"], level_seg=0)
    apply_reach([a], g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5}, flag_setters=setters)
    assert (a["first_segment_reach"], a["segment_basis"]) == (5, "reach")
    assert "game variable" in a["segment_conflict"]["why"] and "segment 0" in a["segment_conflict"]["why"]


def test_a_clearer_that_is_itself_a_hidden_object_is_a_condition():
    """Re-review finding 4: the only clearer is an object hidden by its own flag: the ride lowers nothing."""
    g, ev, setters = _hidden_boat({"items": [], "flags": [], "var": None})
    setters["hide_flag_of"] = {"701": [{"map": "1.4", "local_id": 3, "at": [1, 1]}]}
    a = area("isle", ["1.8"], level_seg=0)
    apply_reach([a], g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5}, flag_setters=setters)
    assert (a["first_segment_reach"], a["segment_basis"]) == (5, "reach")
    assert "segment 0" in a["segment_conflict"]["why"]


def test_a_ride_with_both_gates_is_unknown_in_the_story_pass_and_open_in_the_unknown_pass():
    g, ev, setters = _hidden_boat({"items": [], "flags": [], "var": None})
    g.edges[-2]["var_gated"] = True
    a = area("isle", ["1.8"], level_seg=0)
    apply_reach([a], g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5}, flag_setters=setters)
    assert a["first_segment_reach"] == 5 and "segment 0" in a["segment_conflict"]["why"]


def test_an_area_behind_a_gate_whose_opening_is_not_placed_is_no_earlier_than_where_the_gate_is_reached():
    """Fix wave: an item gate whose item has no placed source closed the way, and the level estimate alone gave a
    segment earlier than the gate is even reached (the unsafe direction)."""
    g = Graph(nodes=[node("1.0:0"), node("1.1:0"), node("1.2:0"), node("1.3:0")],
              edges=[edge("1.0:0", "1.1:0", "gate", "cut"), edge("1.1:0", "1.2:0", "gate", "item:999")])
    ev = [hm_event("1.0", "Cut", 100, "Hm01")]
    tower = area("tower", ["1.2"], level_seg=1, methods=("land",))
    late = area("late", ["1.2"], level_seg=6)
    alone = area("alone", ["1.3"], level_seg=1)              # no way at all: the levels stay
    apply_reach([tower, late, alone], g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 3})
    assert (tower["first_segment_reach"], tower["segment_basis"]) == (3, "reach+levels")
    assert tower["segment_conflict"]["level"] == 1 and tower["segment_conflict"]["reach"] == 3
    assert "item:999" in tower["segment_conflict"]["why"]
    land = tower["encounters"]["land"]
    assert (land["opens_segment_reach"], land["opens_basis"]) == (3, "reach+levels") and land["segment_conflict"]
    assert (late["first_segment_reach"], late["segment_basis"]) == (6, "reach+levels")     # the later of the two
    assert (alone["first_segment_reach"], alone["segment_basis"]) == (None, "levels") and "segment_conflict" not in alone


def test_an_area_behind_an_acro_bike_way_is_named_as_such():
    """Review finding 6: the Safari's north read as plain unknown; its only way is a bike's. The tools ride only the
    Mach Bike (D-207): an Acro way stays closed, and so does an old graph's `bike` gate."""
    for gate, said in (("acro", "an Acro Bike way (the tools ride only the Mach Bike)"),
                       ("bike", "a bike way (from a graph extracted before the Mach Bike was ridden: re-extract)")):
        g = Graph(nodes=[node("1.0:0"), node("2.0:0")], edges=[edge("1.0:0", "2.0:0", "gate", gate)])
        a = area("north", ["2.0"], level_seg=3)
        ev = [{"type": "gift_item", "map": "1.0", "item": 707, "item_name": "Mach Bike"}]
        apply_reach([a], g, ev, SEGMENTS, {"1.0:0"}, {})
        assert compute_reach(g, ev, SEGMENTS, {"1.0:0"}, {}).moves_without_item == []      # no HM is missing for it
        assert said in a["segment_conflict"]["why"], a


def test_a_mach_way_opens_where_the_mach_bike_is_obtainable_and_not_without_it():
    """D-207: Sky Pillar's cracked floors (gate `mach`) open once the Mach Bike can be had (Mauville, behind a cut tree
    here)."""
    g = Graph(nodes=[node("1.0:0"), node("1.1:0"), node("1.2:0")],
              edges=[edge("1.0:0", "1.1:0", "gate", "cut"), edge("1.0:0", "1.2:0", "gate", "mach")])
    bike = {"type": "gift_item", "map": "1.1", "item": 707, "item_name": "Mach Bike"}
    r = compute_reach(g, [hm_event("1.0", "Cut", 100, "Hm01"), bike], SEGMENTS, {"1.0:0"}, {"Cut": 2})
    assert r.map_seg["1.2"] == 2 and r.usable_seg["Mach Bike"] == 2 and r.moves_without_item == []
    r = compute_reach(g, [hm_event("1.0", "Cut", 100, "Hm01")], SEGMENTS, {"1.0:0"}, {"Cut": 2})
    assert "1.2" not in r.map_seg and r.usable_seg["Mach Bike"] is None
    a = area("pillar", ["1.2"], level_seg=3)
    apply_reach([a], g, [hm_event("1.0", "Cut", 100, "Hm01")], SEGMENTS, {"1.0:0"}, {"Cut": 2})
    assert "a Mach Bike way" in a["segment_conflict"]["why"], a


def test_a_way_behind_an_unread_condition_is_no_earlier_than_where_that_way_reaches_the_area():
    """Review fixes: Sky Pillar's door is a var-gated warp; the floor took where the closed edge starts (5), earlier than
    the area itself with the condition open (7 before): the floor is the later of the two."""
    g = Graph(nodes=[node("1.0:0"), node("1.2:0"), node("2.0:0", "water")],
              edges=[{**edge("1.0:0", "1.2:0"), "var_gated": True}, edge("1.2:0", "2.0:0", "gate", "surf")])
    a = area("tower", ["2.0"], level_seg=2, methods=["water"])
    apply_reach([a], g, [hm_event("1.0", "Surf", 101, "Hm03")], SEGMENTS, {"1.0:0"}, {"Surf": 5})
    assert a["first_segment_reach"] == 5 and "with every unread condition open" in a["segment_conflict"]["why"]


def test_a_closed_way_elsewhere_upstream_is_not_named_for_an_area_it_does_not_close():
    g = Graph(nodes=[node("1.0:0"), node("2.0:0"), node("3.0:0")],
              edges=[edge("1.0:0", "2.0:0", "gate", "acro"), edge("1.0:0", "3.0:0", "gate", "item:999"),
                     edge("3.0:0", "1.0:0")])
    a = area("north", ["2.0"], level_seg=3)
    apply_reach([a], g, [], SEGMENTS, {"1.0:0"}, {})
    assert "an Acro Bike way" in a["segment_conflict"]["why"] and "item:999" not in a["segment_conflict"]["why"]


def test_an_area_behind_a_ride_with_no_condition_and_a_gate_keeps_its_segment_not_event():
    """Task 18: a cable car (a ride with no hide flag, variable or check) is no ticket ferry: the area behind it and a
    Cut tree, with no level evidence, keeps its story segment instead of falling to `event`. A ride with a check is
    still judged as a ferry."""
    for gates, event in (({}, False), ({"checks": {"flags": [5], "items": []}}, True)):
        g, ev = world()
        g.nodes += [node("1.8:0"), node("1.9:0")]
        g.edges += [{**edge("1.0:0", "1.8:0", "script_warp", "story"), "ride": True, **gates},
                    edge("1.8:0", "1.9:0", "gate", "cut")]
        a = area("summit", ["1.9"], level_seg=7, methods=["land"])
        a["first_segment_basis"], a["first_segment_level"] = "none", None
        apply_reach([a], g, ev, SEGMENTS, {"1.0:0"}, {"Cut": 1, "Surf": 5})
        if event:
            assert a["event"] is True and a["segment_basis"] == "event", gates
        else:
            assert "event" not in a and (a["first_segment_reach"], a["segment_basis"]) == (7, "reach+levels"), a


def test_areas_behind_dive_open_at_the_dive_segment():
    from pipeline.world.graph import build_graph_from_sources
    from pipeline.world.mapdata import Connection
    from tests.test_world_graph import make_map

    # a beach (1.0) by deep water with a dive connection to a floor (1.1) whose map script sets the emerge into a
    # city's pool (1.2): neither has a path but diving
    beach = make_map("1.0", ["..DD"], connections=[Connection("dive", 0, 1, 1)])
    floor = make_map("1.1", ["...."], map_type=5)
    city = make_map("1.2", ["DD.."])
    g = build_graph_from_sources([beach, floor, city], dive_warps=[
        {"map": "1.1", "dest": [1, 2], "warp_id": 0xFF, "xy": [0, 0], "on": 5}])
    r = compute_reach(g, [hm_event("1.0", "Surf", 101, "Hm03"), hm_event("1.0", "Dive", 102, "Hm08")], SEGMENTS,
                      {"1.0:0"}, {"Surf": 5, "Dive": 7})
    assert r.map_seg["1.1"] == 7 and r.map_seg["1.2"] == 7


def test_open_edges_open_only_the_var_gated_edges_named():
    """Task 8: `open_edges` opens a var_gated edge (its condition read holding now); any other gate stays as reach has it."""
    g = Graph(nodes=[node("1.0:0"), node("1.1:0"), node("1.2:0")],
              edges=[{**edge("1.0:0", "1.1:0", "script_warp", "story"), "var_gated": True},
                     edge("1.0:0", "1.2:0", "gate", "acro")])
    assert "1.1" not in compute_reach(g, [], SEGMENTS, {"1.0:0"}, {}).map_seg
    r = compute_reach(g, [], SEGMENTS, {"1.0:0"}, {}, open_edges={("1.0:0", "1.1:0"), ("1.0:0", "1.2:0")})
    assert r.map_seg["1.1"] == 0 and "1.2" not in r.map_seg
