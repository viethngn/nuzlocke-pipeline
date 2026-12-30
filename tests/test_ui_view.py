import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from pipeline.run.context import story_narrator, story_title
from pipeline.run.state import snapshot_from
from pipeline.state.pokemon import Mon
from pipeline.state.reader import GameState
from pipeline.ui.view import apply, new_view, species_lookup, with_state

FIX = Path(__file__).parent / "fixtures" / "ui"
RUN = FIX / "run_small"
SP = species_lookup(FIX / "sprites.json")


def events():
    return [json.loads(line) for line in (RUN / "events.jsonl").read_text().splitlines()]


def fresh():
    return new_view(json.loads((RUN / "run.json").read_text()), SP)


def ev(kind, data=None, i=1, **extra):
    return {"id": f"e{i:06d}", "type": kind, "data": data or {}, "stream_safe": True, **extra}


def replay(evs=None):
    view = fresh()
    for e in evs if evs is not None else events():
        view = apply(view, e, SP)
    return view


def test_new_view_header_from_run_json():
    head = fresh()["header"]
    assert (head["story"], head["attempt"], head["episode"]) == ("testsea", 2, 1)


def test_header_story_is_title_with_id_fallback(tmp_path):
    run = json.loads((RUN / "run.json").read_text())
    (tmp_path / "stories.yaml").write_text("stories:\n  - id: testsea\n    title: The Sea Road Story\n")
    assert new_view(run, SP, story_title(tmp_path, "testsea"))["header"]["story"] == "The Sea Road Story"
    assert new_view(run, SP, story_title(tmp_path, "other"))["header"]["story"] == "testsea"
    assert new_view(run, SP, story_title(tmp_path / "none", "testsea"))["header"]["story"] == "testsea"


def test_header_narrator_from_stories_with_default(tmp_path):
    (tmp_path / "stories.yaml").write_text("stories:\n  - id: testsea\n    narrator: Pebble\n  - id: other\n")
    for story, shown in (("testsea", "Pebble"), ("other", "Claude")):
        assert new_view({}, SP, narrator=story_narrator(tmp_path, story))["header"]["narrator"] == shown


def test_stream_unsafe_event_dropped():
    view = apply(fresh(), ev("narration", {"text": "a"}, i=1), SP)
    after = apply(view, ev("death", {"species": 258, "nickname": "Pebble"}, i=2, stream_safe=False), SP)
    assert after == view and after["last_id"] == "e000001"
    assert "Not for the stream." not in json.dumps(replay())


def test_counts_deaths_not_faints():
    view = apply(fresh(), ev("faint", {"species": 258}), SP)
    view = apply(view, ev("whiteout", {}), SP)
    assert view["header"]["deaths"] == 0
    view = apply(view, ev("death", {"species": 258, "nickname": "Pebble"}), SP)
    assert view["header"]["deaths"] == 1
    assert replay()["header"]["deaths"] == 1


def test_caught_counts_catch_events():
    assert replay()["header"]["caught"] == 2


def test_badge_sets_badges_cap_episode():
    head = apply(fresh(), ev("badge", {"badge": 2, "new_cap": 21}), SP)["header"]
    assert (head["badges"], head["cap"], head["episode"]) == (2, 21, 3)


def test_goal_shows_only_worth_showing_tools():
    view = apply(fresh(), ev("goal_start", {"tool": "travel_to", "args": {"place": "Dewford Town"}}), SP)
    assert view["header"]["goal"] == "travel to Dewford Town"
    view = apply(view, ev("goal_start", {"tool": "press_buttons", "args": {"seq": []}}), SP)
    assert view["header"]["goal"] == "travel to Dewford Town"


def test_goal_never_shows_a_map_id():
    view = apply(fresh(), ev("goal_start", {"tool": "travel_to", "args": {"target": "16.4"}}), SP)
    assert view["header"]["goal"] is None  # "travel to" alone says nothing


def test_team_from_party_change_then_decision_hp():
    evs = events()
    view = replay(evs[:8])  # through the second party_change
    assert [(m["nickname"], m["species"], m["level"]) for m in view["team"]] == [("Pebble", "Mudkip", 6), ("Gust", "Zigzagoon", 3)]
    assert view["team"][0]["icon"] == "/sprites/icons/mudkip/icon-0.png"
    view = apply(view, evs[8], SP)  # decision with context.state.party
    pebble = view["team"][0]
    assert (pebble["hp"], pebble["max_hp"], pebble["status"]) == (12, 41, "par")
    assert view["team"][1]["status"] is None


def test_team_hp_from_battle_start_by_personality():
    view = replay(events()[:5])  # party_change then battle_start
    pebble = view["team"][0]
    assert (pebble["nickname"], pebble["hp"], pebble["max_hp"]) == ("Pebble", 19, 21)


def test_feed_keeps_narration_reasoned_decisions_and_milestones():
    view = fresh()
    for i, k in enumerate(["battle_turn", "step", "interact", "party_order", "press_buttons", "advance_dialog", "answer_prompt"]):
        view = apply(view, ev("decision", {"kind": k, "reason": "x"}, i=i), SP)
    assert view["feed"] == []
    view = apply(view, ev("decision", {"kind": "learn_move"}, i=10), SP)  # no reason
    assert view["feed"] == []

    feed = replay()["feed"]
    assert feed[0] == {"id": "e000002", "kind": "narration", "text": "A fresh start by the sea.", "mood": "hopeful",
                       "mon": None}
    texts = [f["text"] for f in feed]
    assert "learn move: Water Gun beats Tackle" in texts
    assert not any("Tackle to weaken" in t for t in texts)
    assert "Caught Gust the Zigzagoon" in texts
    assert {"catch", "badge", "death", "narration", "decision"} <= {f["kind"] for f in feed}


def test_feed_mon_on_death_and_catch_with_species_name_fallback():
    icon = "/sprites/icons/mudkip/icon-0.png"
    for kind in ("death", "catch"):
        for nick, shown in (("Pebble", "Pebble"), (None, "Mudkip")):
            view = apply(fresh(), ev(kind, {"species": 258, "nickname": nick}), SP)
            assert view["feed"][-1]["mon"] == {"nickname": shown, "species": "Mudkip", "icon": icon}


def test_feed_mon_on_evolution_is_the_new_species():
    data = {"decision": "allow", "from": "Mudkip", "to": "Treecko", "to_species": 252, "personality": 1001}
    mon = {"species": "Treecko", "icon": "/sprites/icons/treecko/icon-0.png"}
    item = apply(fresh(), ev("evolution", data), SP)["feed"][-1]  # nickname not known yet
    assert item["text"] == "Mudkip evolved into Treecko" and item["mon"] == {"nickname": "Treecko", **mon}
    item = apply(replay(events()[:3]), ev("evolution", data), SP)["feed"][-1]  # the party names it
    assert item["mon"] == {"nickname": "Pebble", **mon}


def test_cancelled_or_unnamed_evolution_makes_no_feed_item():
    data = {"from": "Mudkip", "to": "Treecko", "to_species": 252}
    for change in ({"decision": "cancel"}, {"from": None}, {"to": None}):
        assert apply(fresh(), ev("evolution", {**data, **change}), SP)["feed"] == []


def test_feed_caps_at_30():
    view = fresh()
    for i in range(40):
        view = apply(view, ev("narration", {"text": str(i)}, i=i), SP)
    assert len(view["feed"]) == 30
    assert view["feed"][-1]["text"] == "39" and view["feed"][0]["text"] == "10"


def test_unknown_species_falls_back():
    assert SP(9999) == ("#9999", None)
    view = apply(fresh(), ev("party_change", {"party": [{"personality": 5, "species": 9999, "nickname": "Kelp", "level": 4}]}), SP)
    assert view["team"][0]["species"] == "#9999" and view["team"][0]["icon"] is None
    view = apply(view, ev("death", {"species": 9999}), SP)
    assert view["feed"][-1]["text"] == "#9999 the #9999 fell"


def test_with_state_sets_team_and_cap():
    view = with_state(fresh(), json.loads((RUN / "state.json").read_text()), SP)
    assert [(m["nickname"], m["species"], m["level"], m["hp"], m["max_hp"], m["status"]) for m in view["team"]] == [
        ("Pebble", "Mudkip", 14, 30, 41, None), ("Gust", "Zigzagoon", 12, 33, 33, None)]
    head = view["header"]
    assert (head["badges"], head["episode"], head["cap"], head["cap_lifted"], head["area"]) == (1, 2, 21, True, "Route 102")


def test_view_has_no_paths():
    text = json.dumps(replay())
    assert "shot" not in text and "save" not in text and "saves/" not in text


def test_apply_returns_new_dict_and_keeps_card_and_end():
    view = fresh()
    after = apply(view, events()[2], SP)
    assert view["team"] == [] and after is not view
    assert after["card"] == view["card"] and after["end"] is None


def test_goal_area_slug_reads_as_words():
    for target, shown in (("route-121", "Route 121"), ("mossdeep-city", "Mossdeep City"),
                          ("Dewford Town", "Dewford Town")):
        view = apply(fresh(), ev("goal_start", {"tool": "travel_to", "args": {"place": target}}), SP)
        assert view["header"]["goal"] == f"travel to {shown}"


def test_no_area_before_a_map_loads():
    view = apply(fresh(), ev("narration", {"text": "hi"}, map=[0, 0], xy=[0, 0], map_name="Seaside Town"), SP)
    assert view["header"]["area"] is None
    view = apply(view, ev("narration", {"text": "hi"}, i=2, map=[1, 4], xy=[6, 5], town="Seaside Town"), SP)
    assert view["header"]["area"] == "Seaside Town"


def test_map_zero_elsewhere_is_a_real_area():
    view = apply(fresh(), ev("narration", {"text": "hi"}, map=[0, 0], xy=[10, 12], map_name="Seaside Town"), SP)
    assert view["header"]["area"] == "Seaside Town"


def test_state_before_a_map_loads_keeps_no_area():
    state = {"map": [0, 0], "pos": [0, 0], "area_name": "Seaside Town"}
    assert with_state(fresh(), state, SP)["header"]["area"] is None
    assert with_state(fresh(), {**state, "pos": [3, 4]}, SP)["header"]["area"] == "Seaside Town"


def fallen():
    """Pebble (12/41, paralysed) and Gust, then Pebble dies."""
    view = replay(events()[:9])
    assert [m["hp"] for m in view["team"]][0] == 12
    return apply(view, ev("death", {"personality": 1001, "species": 258, "nickname": "Pebble"}, i=50), SP)


def hps(view):
    return {m["nickname"]: m["hp"] for m in view["team"]}


def test_death_sets_hp_to_zero_at_once():
    view = fallen()
    assert view["team"][0]["nickname"] == "Pebble" and view["team"][0]["hp"] == 0 and view["team"][0]["status"] is None
    assert hps(view)["Gust"] != 0


def test_the_dead_stay_dead_through_later_snapshots():
    snapshot = events()[8]  # a decision whose party still has Pebble at 12/41
    battle = ev("battle_start", {"party": [{"personality": 1001, "level": 6, "hp": 41, "max_hp": 41}]}, i=51)
    for view in (apply(fallen(), snapshot, SP), apply(fallen(), battle, SP),
                 with_state(fallen(), json.loads((RUN / "state.json").read_text()), SP)):
        assert hps(view)["Pebble"] == 0 and hps(view)["Gust"] != 0


def test_recovery_clears_the_dead():
    view = apply(fallen(), ev("recovery", {"reason": "test", "state": "a"}, i=51), SP)
    assert hps(apply(view, events()[8], SP))["Pebble"] == 12


def test_goal_leaves_out_a_buildings_door():
    for target, shown in (("Seaside Town: building (door at 32,14)", "travel to Seaside Town"),
                          ("building (door at 32,14)", None)):
        view = apply(fresh(), ev("goal_start", {"tool": "travel_to", "args": {"place": target}}), SP)
        assert view["header"]["goal"] == shown


@pytest.mark.parametrize("fmt, ours", [("partner", 2), ("double", 5)])
def test_a_partners_pokemon_never_join_the_overlays_team(fmt, ours):
    """Both sources: state.json as the recorder writes it, and a decision's state summary."""
    mons = [Mon(personality=i, ot_id=1, nickname=f"N{i}", species=258, held_item=0, exp=0, moves=[], pp=[], evs={}, ivs={},
                ability_slot=0, is_egg=False, level=5, hp=9, max_hp=20, stats={}, status=0, shiny=False, nature=0)
            for i in range(5)]
    for m, slot in zip(mons, (0, 1, 3, 4, 5)):
        m.slot = slot
    st = GameState(frame=1, mode="battle", map_group=0, map_num=1, x=2, y=3, party=mons, battle_format=fmt)
    snap = snapshot_from(st, None, NS(species=lambda i: NS(name="Mudkip")), {}, None, "e1")
    assert [i for i, r in enumerate(snap["party"]) if r.get("partner")] == list(range(ours, 5))
    want = [f"N{i}" for i in range(ours)]
    assert [m["nickname"] for m in with_state(fresh(), snap, SP)["team"]] == want
    view = apply(fresh(), ev("decision", {"kind": "battle_turn", "context": {"state": st.summary()}}), SP)
    assert [m["nickname"] for m in view["team"]] == want
