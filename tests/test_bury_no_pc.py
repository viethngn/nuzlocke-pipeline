"""D-345, checked independently: bury when the walk to a Center finds no route (failed/no_pc_reachable)."""
from dataclasses import replace

import pytest

from tests.test_pc import PcGame, _away_from_the_center, pm, real_reach_exec

NO_PATH = {"status": "failed", "reason": "no_path", "steps": 0, "hint": "no route in the world graph, even with every gate open"}


def _elpenor(*, item=None):
    dead = pm(101, dead=True, name="Elpenor")
    if item:
        dead["item"] = 13
    g = PcGame([pm(100), dead])
    ex = real_reach_exec(g, "pcmenu")
    ex._items_cache = {13: {"name": "Potion"}}
    return g, ex


def test_no_route_after_some_steps_says_where_it_moved_and_never_that_nothing_was_pressed():
    g, ex = _elpenor()
    here = g.state

    def travel(kw):
        g.state = lambda: replace(here(), map_group=9, map_num=9, x=4, y=4)
        return dict(NO_PATH, steps=7)
    _away_from_the_center(g, ex, travel)
    r = ex.bury(2)
    assert (r["status"], r["reason"], r["steps"]) == ("failed", "no_pc_reachable", 7)
    assert r["moved"]["steps"] == 7 and r["moved"]["to"] == {"map": "9.9", "at": [4, 4]}
    assert r["hint"].startswith("Elpenor's death is recorded; no Pokémon Center PC can be reached from here")
    assert r["hint"].endswith("call bury again at the next PC") and "nothing was pressed" not in r["hint"]
    assert g.log == [] and len(g.party) == 2


def test_a_dead_holder_with_no_pc_is_refused_holds_item_first_and_nothing_is_walked():
    g, ex = _elpenor(item=True)
    calls = []
    _away_from_the_center(g, ex, lambda kw: calls.append(kw) or dict(NO_PATH))
    r = ex.bury(2)
    assert (r["reason"], r["held_item"]) == ("holds_item", "Potion") and "take_item" in r["hint"]
    assert calls == [] and g.log == []                              # truthful: no walk was tried, so no route claim


def test_a_dead_holder_with_keep_item_and_no_pc_names_the_item_then_the_no_pc_hint():
    g, ex = _elpenor(item=True)
    _away_from_the_center(g, ex, lambda kw: dict(NO_PATH))
    r = ex.bury(2, keep_item=True)
    assert (r["status"], r["reason"], r["held_item"]) == ("failed", "no_pc_reachable", "Potion")
    assert r["hint"].startswith("Elpenor holds Potion; Elpenor's death is recorded")
    assert "went to the graveyard" not in r["hint"] and r["hint"].endswith("nothing was pressed")
    assert g.log == [] and g.party[1]["item"] == 13


def test_not_on_graph_keeps_its_own_reason_and_the_travel_hint():
    g, ex = _elpenor()
    _away_from_the_center(g, ex, lambda kw: {"status": "failed", "reason": "not_on_graph", "steps": 0,
                                             "hint": "the player's tile belongs to no walkable region"})
    r = ex.bury(2)
    assert (r["status"], r["reason"]) == ("failed", "not_on_graph")
    assert r["hint"].startswith("the player's tile belongs to no walkable region") and "death is recorded" not in r["hint"]


def test_a_later_bury_at_a_reachable_pc_buries_it_in_the_graveyard():
    g, ex = _elpenor()
    answers = [dict(NO_PATH), {"status": "done", "reason": "arrived", "steps": 5}]
    _away_from_the_center(g, ex, lambda kw: answers.pop(0))
    assert ex.bury(2)["reason"] == "no_pc_reachable" and len(g.party) == 2
    r = ex.bury(2)
    assert (r["status"], r["pc_event"]["why"], r["pc_event"]["box"]) == ("done", "bury", 14)
    assert g.boxes[13][0]["p"] == 101 and [m["p"] for m in g.party] == [100]


def test_no_path_is_renamed_for_bury_only():
    g = PcGame([pm(100), pm(102)])
    ex = real_reach_exec(g, "pcmenu")
    _away_from_the_center(g, ex, lambda kw: dict(NO_PATH))
    assert ex.pc_deposit(2, 1)["reason"] == "no_path"
    assert ex.bench(2)["reason"] == "no_path"


@pytest.mark.xfail(strict=True, reason="D-345 says the route detail stays in `closed`, `tried_warps`, `live_nodes`, but "
                                       "_reach_pc passes on none of them, so bury's result drops it with the hint")
def test_the_route_detail_dropped_from_the_hint_stays_in_the_result():
    g, ex = _elpenor()
    _away_from_the_center(g, ex, lambda kw: dict(NO_PATH, closed=[{"gate": "story", "map": "16.2"}],
                                                 tried_warps=[[5, 1]], live_nodes=["16.2#0"]))
    r = ex.bury(2)
    assert r["reason"] == "no_pc_reachable"
    assert (r.get("closed"), r.get("tried_warps"), r.get("live_nodes")) == (
        [{"gate": "story", "map": "16.2"}], [[5, 1]], ["16.2#0"])


@pytest.mark.xfail(strict=True, reason="travel's no_path also covers a way blocked by a person the player can talk to "
                                       "(blocked_by): bury then says no PC can be reached, which is not true")
def test_a_way_blocked_by_someone_to_talk_to_does_not_claim_no_pc_can_be_reached():
    g, ex = _elpenor()
    by = [{"name": "Hiker", "at": [7, 6], "kind": "npc", "facing": "up", "talk_from": [7, 7]}]
    _away_from_the_center(g, ex, lambda kw: dict(NO_PATH, blocked_by=by,
                                                 hint="closed; the way is blocked by Hiker at (7, 6): talk to them"))
    r = ex.bury(2)
    assert r["blocked_by"] == by                                    # the field is passed on
    assert "no Pokémon Center PC can be reached" not in r["hint"]
