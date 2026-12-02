"""Event-only areas (areas.json `event: true`, no segment) are labelled in every lookup, never given a segment."""
import json

import pytest

from pipeline.nuzlocke import lookups as L

NOTE = "event-only: not reachable in normal play"


@pytest.fixture
def ex(tmp_path):
    slot = {"species": 1, "min": 30, "max": 30, "chance": 100.0}
    areas = [
        {"id": "route-101", "name": "Route 101", "maps": ["0.16"], "first_segment": 0, "first_segment_reach": 0,
         "segment_basis": "reach", "by_map": {"0.16": {"land": {"slots": [slot]}}},
         "encounters": {"land": {"slots": [slot], "opens_segment_reach": 0, "opens_basis": "reach"}}},
        {"id": "faraway-island", "name": "Faraway Island", "maps": ["26.56"], "event": True, "first_segment": 12,
         "first_segment_reach": None, "segment_basis": "event", "by_map": {"26.56": {"land": {"slots": [slot]}}},
         "encounters": {"land": {"slots": [slot], "opens_segment_reach": None, "opens_basis": "event",
                                 "available_from_segment": 12}},
         "statics": [{"species": 1, "species_name": "Mew", "level": 30, "map": "26.56"}]}]
    (tmp_path / "areas.json").write_text(json.dumps({"areas": areas}))
    (tmp_path / "species.json").write_text(json.dumps({"1": {"name": "Mew", "family": 1, "evolutions": []}}))
    (tmp_path / "items.json").write_text(json.dumps({"5": {"name": "Potion", "sources": [
        {"type": "item_ball", "area_id": "faraway-island", "map_name": "Faraway", "segment": 12},
        {"type": "item_ball", "area_id": "route-101", "map_name": "R101", "segment": 0}]}}))
    return L.Extracted(tmp_path)


def test_area_info_says_event_only_not_a_segment(ex):
    out = L.area_info(ex, area="faraway-island")
    assert out["first_segment"] is None and out["segment_basis"] == "event" and out["note"] == NOTE
    land = out["by_map"][0]["methods"]["land"]
    assert land["available_from_segment"] is None and land["segment_basis"] == "event" and land["note"] == NOTE
    normal = L.area_info(ex, area="route-101")
    assert normal["first_segment"] == 0 and "note" not in normal


def test_species_info_labels_event_only_places_and_lists_them_last(ex):
    out = L.species_info(ex, name="Mew")
    assert [r["area"] for r in out["locations"]] == ["route-101", "faraway-island"]
    assert out["locations"][1]["note"] == NOTE and "note" not in out["locations"][0]
    assert out["statics"][0]["note"] == NOTE


def test_find_item_labels_event_only_sources_without_a_segment(ex):
    balls = L.find_item(ex, name="Potion")["item_balls"]
    assert [b["area_id"] for b in balls] == ["route-101", "faraway-island"]
    assert balls[1]["note"] == NOTE and "segment" not in balls[1]
    assert balls[0]["segment"] == 0


@pytest.fixture
def ex_ticket(tmp_path):
    slot = {"species": 1, "min": 30, "max": 30, "chance": 100.0}
    giver = {"map": "0.6", "map_name": "Mossdeep City", "giver": "object 18 at (42, 10)", "script": "0x0827A02A",
             "segment": 5}
    areas = [
        {"id": "battle-frontier", "name": "Battle Frontier", "maps": ["26.4"], "first_segment": 12,
         "first_segment_reach": 6, "segment_basis": "ticket",
         "access": {"needs": "S.S. Ticket", "candidates": ["S.S. Ticket"], "from": giver},
         "by_map": {"26.4": {"land": {"slots": [slot]}}},
         "encounters": {"land": {"slots": [slot], "opens_segment_reach": 6, "opens_basis": "ticket"}}},
        {"id": "faraway-island", "name": "Faraway Island", "maps": ["26.56"], "first_segment": 12,
         "first_segment_reach": 6, "segment_basis": "ticket",
         "access": {"needs": None, "candidates": ["Eon Ticket", "Old Sea Map"], "from": giver},
         "statics": [{"species": 1, "species_name": "Mew", "level": 30, "map": "26.56"}]}]
    (tmp_path / "areas.json").write_text(json.dumps({"areas": areas}))
    (tmp_path / "species.json").write_text(json.dumps({"1": {"name": "Mew", "family": 1, "evolutions": []}}))
    (tmp_path / "items.json").write_text(json.dumps({"5": {"name": "Potion", "sources": [
        {"type": "item_ball", "area_id": "battle-frontier", "map_name": "BF", "segment": 12}]}}))
    return L.Extracted(tmp_path)


def test_ticket_areas_say_which_ticket_and_where_with_their_segment(ex_ticket):
    out = L.area_info(ex_ticket, area="battle-frontier")
    note = "needs the S.S. Ticket (from Mossdeep City (0.6), object 18 at (42, 10), segment 5)"
    assert out["first_segment"] == 6 and out["segment_basis"] == "ticket" and out["note"] == note
    land = out["by_map"][0]["methods"]["land"]
    assert land["available_from_segment"] == 6 and land["note"] == note
    mew = L.species_info(ex_ticket, name="Mew")["statics"][0]
    assert mew["note"] == ("needs a ticket from Mossdeep City (0.6), object 18 at (42, 10), segment 5 "
                           "(which ticket: unknown; one of Eon Ticket, Old Sea Map)")
    ball, = L.find_item(ex_ticket, name="Potion")["item_balls"]
    assert ball["segment"] == 6 and ball["note"] == note


def test_area_info_statics_report_their_hide_flag_like_gifts(tmp_path):
    from types import SimpleNamespace as NS
    st = {"species": 150, "species_name": "Mewtwo", "level": 70, "map": "24.10", "flag": 0x2B}
    plain = {"species": 1, "species_name": "Mew", "level": 30, "map": "24.10"}
    area = {"id": "cave", "name": "Cave", "maps": ["24.10"], "first_segment": 0, "first_segment_reach": 0,
            "segment_basis": "reach", "by_map": {}, "encounters": {}, "statics": [st, plain]}
    (tmp_path / "areas.json").write_text(json.dumps({"areas": [area]}))
    (tmp_path / "species.json").write_text(json.dumps({"1": {"name": "Mew", "family": 1, "evolutions": []}}))
    (tmp_path / "items.json").write_text("{}")
    ex = L.Extracted(tmp_path)
    mewtwo, mew = L.area_info(ex, area="cave")["statics"]                  # no state: no `shown`
    assert mewtwo["flag"] == 0x2B and "hide flag" in mewtwo["note"] and "shown" not in mewtwo
    assert mew == {"species": 1, "species_name": "Mew", "level": 30, "map": "24.10"}   # no flag: unchanged
    for set_flag in (True, False):
        state = NS(map_group=0, map_num=0, flags=bytes(256), flag=lambda n, s=set_flag: s and n == 0x2B)
        mewtwo, mew = L.area_info(ex, state=state, area="cave")["statics"]
        assert mewtwo["shown"] is (not set_flag) and "shown" not in mew
