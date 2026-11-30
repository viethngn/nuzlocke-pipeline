"""Checks over Seaglass's extracted data (fix round 4, Task 26). They read the tracked files under
roms/seaglass-3.0-b9f4d332/, never the ROM, and skip when a file is absent."""
import json
import subprocess
from pathlib import Path

import pytest

ROM = Path(__file__).resolve().parents[1] / "roms" / "seaglass-3.0-b9f4d332"
D = ROM / "extracted"


def _load(name):
    p = D / f"{name}.json"
    if not p.exists():
        pytest.skip(f"{p} absent")
    return json.loads(p.read_text())


def test_route_113_sleeping_trainer_walls_off_the_west_strip_of_row_6():
    # The trainer on (7,6) never moves: the land west of it on row 6 (x 0..6) is its own region, reached only from
    # Fallarbor (0.13); the main region meets Fallarbor lower down (rows 9-14, the stored edge at row 9).
    g = _load("world_graph")
    land = {n["id"]: n for n in g["nodes"] if n["map"] == "0.28" and n["kind"] == "land"}
    strip = [n for n in land.values() if n["sample_tile"] == [0, 6]]
    assert len(strip) == 1 and strip[0]["tiles_count"] == 7      # (7,6) would join it to the main region
    sid = strip[0]["id"]
    main = max(land.values(), key=lambda n: n["tiles_count"])["id"]
    touching = [e for e in g["edges"] if sid in (e["from"], e["to"])]
    assert {(e["kind"], e["from"], e["to"]) for e in touching} == {("connection", sid, "0.13:9"),
                                                                   ("connection", "0.13:9", sid)}
    joins = [e for e in g["edges"] if e["kind"] == "connection" and (e["from"], e["to"]) == (main, "0.13:9")]
    assert [e["at"] for e in joins] == [[0, 9]]


def test_flag_setters_name_who_sets_the_audit_flags():
    fs = _load("flag_setters")
    assert [(s["map"], s["source"], s["at"], s["local_id"], s["how"]) for s in fs["setters"]["882"]] == \
        [("9.0", "object", [5, 5], 1, "setflag")]
    assert [(s["map"], s["source"], s["at"], s["needs"]["var"]) for s in fs["setters"]["819"]] == \
        [("24.0", "coord", [14, 18], [0x40BF, 0])]
    assert fs["hide_flag_of"]["969"] == [{"map": "0.4", "local_id": 6, "at": [25, 8]}]
    assert fs["setters"]["969"][0]["how"] == "removeobject"
    assert len(fs["clearers"]) > 100 and all(c["how"] == "clearflag" for cs in fs["clearers"].values() for c in cs)


def test_route_111_sandstorm_pushes_back_without_the_go_goggles():
    tr, items = _load("triggers"), _load("items")
    goggles = next(int(k) for k, v in items.items() if v["name"] == "Go-Goggles")
    sand = [r for r in tr["0.26"] if r["kind"] == "push_back"]
    assert len(sand) == 10
    # VAR_TEMP_3 (0x4003) is reset on every map load, so the push-back fires again each visit until the bag holds them
    assert {(r["item"], r["var"], r["value"]) for r in sand} == {(goggles, 0x4003, 0)}


def test_mauville_gym_switches_are_triggers_running_specials():
    # The switches change the floor through specials (their effect is not guessed), not through setmetatile.
    tr = _load("triggers")
    gym = tr["10.0"]
    assert len(gym) == 4 and {r["kind"] for r in gym} == {"unknown_effect"}
    assert all(any(b.get("specials") for b in r["branches"]) for r in gym)


def test_every_species_has_a_hidden_ability_key():
    sp = _load("species")
    assert all("hidden_ability" in s for s in sp.values())
    assert sum(s["hidden_ability"] is not None for s in sp.values()) > len(sp) // 2


def test_every_area_has_by_map_for_each_of_its_maps_with_a_wild_table():
    enc, areas = _load("encounters"), _load("areas")["areas"]
    for a in areas:
        for m in a["maps"]:
            if (enc.get(m) or {}).get("methods"):
                assert m in a.get("by_map", {}), (a["id"], m)


def test_profile_has_the_tile_attribute_table():
    p = ROM / "profile.json"
    if not p.exists():
        pytest.skip("profile absent")
    assert json.loads(p.read_text())["rom_tables"]["tile_attributes"]["addr"] == "0x086994FC"


def test_profile_gender_symbol_is_found_by_the_reader():
    from pipeline.rom.profile import load_profile
    from pipeline.state.reader import _optional

    if not (ROM / "profile.json").exists():
        pytest.skip("profile absent")
    sym = _optional(load_profile(ROM.name), "sb2.playerGender")
    assert sym is not None and (sym.addr, sym.size) == (8, 1)


def test_extraction_report_has_no_failed_check():
    p = D / "extraction_report.md"
    if not p.exists():
        pytest.skip("report absent")
    assert not [ln for ln in p.read_text().splitlines() if ln.startswith("- FAIL")]


def test_trainer_mons_carry_nature_and_the_rule_ability():
    tr, bosses = _load("trainers"), _load("bosses")["bosses"]
    mons = [m for t in tr for m in t["party"]] + [m for b in bosses for m in b["team"]]
    assert mons and all(m.get("nature") for m in mons)
    rule = [m for m in mons if m.get("ability_basis") == "rule"]
    assert len(rule) > 0.9 * len(mons) and all(m.get("ability") for m in rule)


def test_places_have_signs_and_buildings_named_from_them():
    from pipeline.world.place_names import load

    pl = _load("places")
    assert len(pl["signs"]) == 309 and all({"map", "at", "text"} <= set(s) for s in pl["signs"])
    named = [v for v in load(D).values() if (v.get("basis") or "").startswith("sign at")]
    assert len(named) == 34        # 6 more since the nearest-door rule (Devon Corporation, two harbors, ...)


def test_world_graph_has_the_four_rides_and_the_cable_car():
    g = _load("world_graph")
    rides = {(e["from"].split(":")[0], e["to"].split(":")[0]): e for e in g["edges"]
             if e["kind"] == "script_warp" and ("hide_flag" in e or "var_gated" in e) and not e.get("extra")}
    assert set(rides) == {("0.11", "0.19"), ("0.11", "0.24"), ("0.19", "0.11"), ("0.24", "0.11")}
    assert [k for k, e in rides.items() if e.get("var_gated")] == [("0.19", "0.11")]
    assert all(e["hide_flag"] for k, e in rides.items() if k != ("0.19", "0.11"))
    # fix round 5 Task 18: the cable car comes from extra_edges.json (game code picks its destination); the fix wave
    # added Mr. Briney's cottage ride (live, offered while flag 739, which hides him, reads clear)
    cable = [e for e in g["edges"] if e.get("extra")]
    assert {(e["map"], tuple(e["at"]), e["to"].split(":")[0], e["via"]) for e in cable} == \
        {("19.0", (6, 6), "19.1", "cable car"), ("19.1", (6, 6), "19.0", "cable car"),
         ("17.0", (5, 4), "0.11", "Mr. Briney's boat")}
    assert [e for e in g["edges"] if e.get("ride")] == list(rides.values()) + cable


def test_world_graph_keeps_the_variable_condition_of_its_var_gated_edges():
    """Fix round 5, Task 14: the Route 104 dock ride and the Sky Pillar door carry `var_when` (skipped until
    the re-extraction writes the key; Task 25 re-extracted)."""
    g = _load("world_graph")
    gated = [e for e in g["edges"] if e.get("var_gated")]
    assert len(gated) == 3 and sum("var_when" in e for e in gated) == 2      # Task 25's re-extraction wrote the key
    when = {(e["map"], tuple(e["at"])): e.get("var_when") for e in gated}
    assert when[("0.19", (0, 0))] and all(p[0] == {"var": 0x408E, "op": "==", "value": 1} for p in when[("0.19", (0, 0))])
    # round 6 item 319: Route 131's scripts load layout 319 on every entry, so the map is built from it and the Sky
    # Pillar door is an open warp from the island
    assert g["notes"]["layouts"] == {"0.46": 319}
    door, = [e for e in g["edges"] if e["kind"] == "warp" and e["map"] == "0.46" and e["at"] == [36, 6]]
    assert door["to"].startswith("24.77:") and "var_gated" not in door
    sky, = [a for a in _load("areas")["areas"] if a["id"] == "sky-pillar"]
    assert sky["first_segment_reach"] == 6 and "segment_conflict" not in sky       # no longer closed by the door
    assert when[("15.13", (3, 1))] is None          # the stairs swap only on a special's result (not read)
    assert when[("17.0", (5, 4))] == [[{"flag": 739, "set": False}]]       # the cottage ride (extra_edges.json)


def test_travel_from_brineys_cottage_plans_over_his_ride_only_while_he_is_shown():
    """Fix wave round 5, item 10 (live fault 3): the cottage talk was no ride, so travel_to("Dewford Town") walked out
    toward Route 104's sail (not offered) and failed."""
    from pipeline.exec.travel import GateView, Nav
    from pipeline.world.graph import Graph

    nav = Nav(Graph.from_json(_load("world_graph")))
    dewford = {n["id"] for n in nav.graph.nodes if n["map"] == "0.11"}
    shown = GateView(flag=lambda n: False if n == 739 else None, var=lambda n: 2 if n == 0x408E else None, rides=True)
    p = nav.plan("17.0:0", dewford, shown)
    assert p["edges"][0]["map"] == "17.0" and p["edges"][0]["at"] == [5, 4] and p["edges"][0]["ride"]
    gone = GateView(flag=lambda n: n == 739, var=lambda n: 2 if n == 0x408E else None, rides=True)
    assert nav.plan("17.0:0", dewford, gone).get("no_path")              # hidden, and the Route 104 sail reads off


def test_mirage_tower_is_no_earlier_than_its_go_goggles_gate():
    """Fix wave: its only ways are behind the Go-Goggles step trigger (item 734, no placed source): levels alone said 2.
    Since fix round 5 (var_when, the cable car) the story pass reaches it at 5, so the conflict names that pass instead."""
    a = next(a for a in _load("areas")["areas"] if a["id"] == "mirage-tower")
    assert (a["first_segment_reach"], a["segment_basis"]) == (5, "reach+levels")
    assert (a["segment_conflict"]["level"], a["segment_conflict"]["reach"]) == (2, 5)


def test_stored_world_graph_is_not_stale_for_the_trip_tools():
    from pipeline.exec.travel import Nav

    _load("world_graph")
    assert Nav.load(D).stale is False


# Fix round 5, Task 25: the re-extraction with badge-script bosses, battle strings, gates, variable conditions and the
# cable car. Exact counts come from the ROM survey (task-1-rom-survey.md "Overrides for later tasks").

def test_boss_segments_are_unchanged_since_3764d04_and_853_854_left_the_rivals():
    b = _load("bosses")
    old = subprocess.run(["git", "show", "3764d04:roms/seaglass-3.0-b9f4d332/extracted/bosses.json"],
                         cwd=ROM.parents[1], capture_output=True, text=True)
    if old.returncode:
        pytest.skip("no git history here")
    assert b["segments"] == json.loads(old.stdout)["segments"]
    assert not {"brendan-853", "may-854"} & {x["id"] for x in b["bosses"]}      # no starter line, no map


def test_trainers_have_gender_and_every_rival_names_starter_and_player_gender():
    tr, bosses = _load("trainers"), _load("bosses")["bosses"]
    assert all(t["gender"] in ("male", "female") for t in tr)
    rivals = [x for x in bosses if x["kind"] == "rival"]
    assert len(rivals) == 30 and all(x["variant"]["starter"] and x["variant"]["player_gender"] for x in rivals)


def test_battle_text_has_the_table_and_a_template_for_every_carried_key():
    from pipeline.battle.texts import KEYS

    bt = _load("battle_text")
    assert bt["table"] == {"addr": "0x084C9A44", "start": 12, "count": 701}
    names = {n for n, _fallback in KEYS.values() if n}
    assert {n for n in names if n.startswith("STRINGID_")} <= set(bt["strings"])
    assert {n for n in names if not n.startswith("STRINGID_")} <= set(bt["other"])
    # its bytes are in the ROM outside the battle strings (extraction report note)
    assert [k for k, ok in bt["phrase_check"].items() if not ok] == ["field.terrain_end.the terrain returned to normal"]


def test_rotating_gates_are_read_for_fortree_gym_and_the_trick_house():
    rg = _load("rotating_gates")
    assert "not_found" not in rg and rg["unread_loaders"] == []
    assert {k: len(p["gates"]) for k, p in rg["puzzles"].items()} == {"12.1": 8, "29.8": 11}


def test_trick_house_scene_and_push_back_are_two_triggers():
    tr = _load("triggers")
    for m in ("29.11", "29.12"):
        got = {(tuple(r["at"]), r["var"], r["value"], r["kind"]) for r in tr[m]}
        assert got == {((5, 4), 0x4001, 1, "scene"), ((7, 4), 0x4001, 0, "push_back")}, m
        scene = next(r for r in tr[m] if r["kind"] == "scene")
        assert [0x4001, 0] in scene["sets"]["vars"]


def test_profile_field_moves_are_the_gen_3_badges_each_with_its_basis():
    fm = json.loads((ROM / "profile.json").read_text())["mechanics"]["field_moves"]
    assert fm["rule"] == "hm_in_bag"
    assert fm["badges"] == {"Cut": 1, "Flash": 2, "Rock Smash": 3, "Strength": 4, "Surf": 5, "Fly": 6, "Dive": 7,
                            "Waterfall": 8}
    assert all(fm["evidence"].get(m) for m in fm["badges"])
    assert all("obstacle script" in fm["evidence"][m] for m in ("Cut", "Rock Smash", "Strength"))


def test_profile_keeps_the_variables_and_battle_prompts_and_gains_the_candy_table():
    p = json.loads((ROM / "profile.json").read_text())
    assert p["symbols"]["sb1.vars"]["addr"] == "0x000014EC"
    assert {"opcodes", "state", "cursor"} <= set(p["mechanics"]["battle_prompts"])
    assert p["mechanics"]["exp_candy"]["values"] == [100, 800, 3000, 10000, 30000]


def test_mt_chimney_is_reached_over_the_cable_car_and_not_earlier_than_its_levels():
    # D-200 3: reach alone never makes an area earlier than the safe floor its levels give
    a = next(a for a in _load("areas")["areas"] if a["id"] == "mt-chimney")
    assert (a["first_segment"], a["first_segment_reach"], a["segment_basis"]) == (3, 5, "reach+levels")
    assert a["segment_conflict"]["level"] == 3


def test_dive_opens_seafloor_cavern_cave_of_origin_and_sootopolis_at_the_dive_segment():
    """Round 6 Task 6: dive edges by the engine's tile rule and the setdivewarp map scripts (Underwater Sootopolis 24.5
    emerges into Sootopolis 0.7; Underwater Seafloor Cavern 24.26 into its entrance 24.27)."""
    areas = {a["id"]: a for a in _load("areas")["areas"]}
    for aid in ("seafloor-cavern", "cave-of-origin", "sootopolis-city"):
        assert (areas[aid]["first_segment_reach"], areas[aid]["segment_basis"]) == (7, "reach+levels")
    g = _load("world_graph")
    nodes = {n["id"]: n["map"] for n in g["nodes"]}
    dive = {(nodes[e["from"]], nodes[e["to"]]) for e in g["edges"] if e["gate"] == "dive"}
    assert {("24.5", "0.7"), ("0.7", "24.5"), ("24.26", "24.27"), ("24.27", "24.26"), ("0.43", "0.53")} <= dive


def test_juans_gym_is_reached_at_the_dive_segment_and_four_underwater_areas_lose_reach():
    """Round 6 Task 6 review: pinned so that a later rule change shows. Juan's gym (15.0) is reached at 7 by the story
    pass (the Sky Pillar variable is not modelled); four post-game underwater areas whose routes have only ocean water
    (not diveable) fall back to their levels."""
    from pipeline.nuzlocke.lookups import Extracted
    from pipeline.rom.extract.reach import start_nodes
    from pipeline.world.graph import Graph
    from pipeline.world.reach import compute_reach

    _load("world_graph")
    ex = Extracted(D)
    g = Graph.from_json(ex._load("world_graph"))
    r = compute_reach(g, [e for e in ex._load("script_events") or [] if not e.get("forbidden")], ex.segments,
                      start_nodes(list(ex.areas.values()), g)[0], ex.hm_badges, flag_setters=ex._load("flag_setters"))
    assert r.map_seg.get("15.0") == 7
    areas = {a["id"]: a for a in _load("areas")["areas"]}
    for aid in ("underwater-204", "underwater-206", "underwater-207", "underwater-208"):
        assert (areas[aid]["first_segment"], areas[aid]["first_segment_reach"], areas[aid]["segment_basis"]) == \
            (12, None, "levels"), aid

