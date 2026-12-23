import json

from pipeline.ui.card import update

NAMES = {263: "Zigzagoon", 258: "Mudkip", 252: "Treecko", 129: "Magikarp", 280: "Ralts", 304: "Aron",
         116: "Horsea"}


def species(sid):
    return NAMES.get(sid, f"#{sid}"), f"/sprites/icons/{sid}.png"


AREA = {"mode": "area", "area": None, "encounter": None}


def ev(kind, data, town="Route 101", eid="e000001"):
    return {"id": eid, "type": kind, "town": town, "map_name": town, "stream_safe": True, "data": data}


def run(events, card=AREA):
    for e in events:
        card = update(card, e, species)
    return card


def trainer_start():
    return ev("battle_start", {"kind": "trainer", "party": [],
                               "opponent": [{"species": 252, "level": 5}, {"species": 280, "level": 6},
                                            {"species": 304, "level": 7}]})


def bt_decision(reason="Two hits", enemy=None, party=None):
    state = {"party": party or [{"nick": "Kestrel", "species": 258, "lv": 9, "hp": "30/41", "status": 0},
                                {"nick": "Bramble", "species": 263, "lv": 8, "hp": "25/25", "status": 0}],
             "enemy": enemy if enemy is not None else [{"nick": "Magikarp", "species": 129, "lv": 7,
                                                        "hp": "21/21", "status": 0}]}
    return ev("decision", {"kind": "battle_turn", "context": {"state": state}, "reason": reason})


PREVIEW = {"mine": [{"move": "Tackle", "minPct": 35.7, "maxPct": 50, "ko": "possible 2HKO"},
                    {"move": "Water Gun", "minPct": 60.1, "maxPct": 72.4, "ko": "guaranteed 2HKO"}],
           "theirs": [{"move": "Tackle", "minPct": 4.7, "maxPct": 14.2},
                      {"move": "Splash", "status": True},
                      {"move": "Flail", "minPct": 10.0, "maxPct": 36.0}]}


def turn(action, preview=PREVIEW, **extra):
    return ev("turn", {"tool": "battle_turn", "action": action, "preview": preview, **extra})


def test_battle_start_switches_to_battle_mode_without_foe_team():
    card = run([trainer_start()])
    assert card["mode"] == "battle" and card["foe"] is None
    dumped = json.dumps(card)
    for name in ("Treecko", "Ralts", "Aron", "/252.", "/280.", "/304."):
        assert name not in dumped


def test_wild_battle_start_shows_foe_without_hp():
    card = run([ev("battle_start", {"kind": "wild", "party": [], "opponent": [{"species": 263, "level": 2}]})])
    assert card["foe"]["species"] == "Zigzagoon" and card["foe"]["level"] == 2 and card["foe"]["hp_pct"] is None


def test_turn_rows_and_chosen_move():
    card = run([trainer_start(), bt_decision(), turn({"move": 1})])
    assert [r["move"] for r in card["rows"]] == ["Tackle", "Water Gun"]
    assert card["rows"][1] == {"move": "Water Gun", "min": 60.1, "max": 72.4, "ko": "guaranteed 2HKO",
                               "chosen": True}
    assert card["rows"][0]["chosen"] is False
    assert card["foe_max"] == 36.0


def test_status_moves_have_no_range():
    preview = {"mine": [{"move": "Growl", "status": True, "minPct": 0, "maxPct": 0}], "theirs": []}
    card = run([trainer_start(), turn({"move": 0}, preview=preview)])
    assert card["rows"][0]["min"] is None and card["rows"][0]["max"] is None
    assert card["foe_max"] is None


def test_reason_from_preceding_battle_turn_decision():
    card = run([trainer_start(), bt_decision("Two hits"), turn({"move": 0}, reason="not this one")])
    assert card["reason"] == "Two hits"
    card = run([turn({"move": 0}, reason="still not")], card)  # the decision is consumed by one turn
    assert card["reason"] is None


def party_start(party=None, opponent=None):
    return ev("battle_start", {"kind": "trainer",
                               "party": party or [{"personality": 111, "species": 258, "level": 10, "hp": 30,
                                                   "max_hp": 30}],
                               "opponent": opponent or [{"species": 252, "level": 9}, {"species": 263, "level": 11}]})


HP = {"you": "21/30", "foe": "9/18"}


def mon_turn(hits, active=111, hp=HP, action=None):
    return turn(action or {"move": 0}, preview={**PREVIEW, "hp": hp}, active=active, hits=hits)


def test_trainer_turn_foe_and_hp_from_turn():
    card = run([party_start(), mon_turn([{"side": "you", "attacker": "Pebble", "target": "Treecko"}])])
    assert card["ours"]["nickname"] == "Pebble" and card["ours"]["hp"] == 21 and card["ours"]["max_hp"] == 30
    assert card["foe"]["species"] == "Treecko" and card["foe"]["level"] == 9 and card["foe"]["hp_pct"] == 50
    shown = json.dumps({k: v for k, v in card.items() if k != "_keep"})
    assert "Zigzagoon" not in shown and "/263." not in shown


def test_foe_switch_shows_new_foe_once_named():
    card = run([party_start(), mon_turn([{"side": "you", "attacker": "Pebble", "target": "Treecko"}]),
                mon_turn([{"side": "foe", "attacker": "Foe Zigzagoon", "target": "Pebble"}], hp={"you": "15/30",
                                                                                                  "foe": "20/20"})])
    assert card["foe"]["species"] == "Zigzagoon" and card["foe"]["level"] == 11 and card["foe"]["hp_pct"] == 100
    assert card["ours"]["nickname"] == "Pebble" and card["ours"]["hp"] == 15


def test_turn_without_foe_name_keeps_previous_foe():
    card = run([party_start(), mon_turn([{"side": "you", "attacker": "Pebble", "target": "Treecko"}]),
                mon_turn([], hp={"you": "21/30", "foe": "6/18"})])
    assert card["foe"]["species"] == "Treecko" and card["foe"]["level"] == 9 and card["foe"]["hp_pct"] == 33
    assert card["ours"]["nickname"] == "Pebble"


def test_non_move_actions_are_one_line():
    start = [party_start([{"personality": 111, "species": 258, "level": 9, "hp": 30, "max_hp": 41},
                          {"personality": 222, "species": 263, "level": 8, "hp": 25, "max_hp": 25}]),
             bt_decision()]
    out = [{"side": "you", "attacker": "Kestrel", "target": "Treecko"}]
    cases = [({"switch": 1}, "switch to Bramble"), ({"run": True}, "ran"),
             ({"ball": "Poké Ball"}, "threw Poké Ball"), ({"item": "Potion"}, "used Potion")]
    for action, text in cases:
        card = run(start + [mon_turn(out, action=action)])
        assert card["action"] == text
        assert [r["move"] for r in card["rows"]] == ["Tackle", "Water Gun"]
        assert not any(r["chosen"] for r in card["rows"])
    switched = mon_turn([{"side": "foe", "attacker": "Foe Treecko", "target": "Bramble"}], active=222,
                        action={"switch": 1})
    assert run(start + [switched])["ours"]["nickname"] == "Bramble"


def test_battle_end_back_to_area():
    card = run([ev("map_enter", {"name": "Route 101"}), trainer_start(), turn({"move": 0}),
                ev("battle_end", {"outcome": "won", "reason": "battle_won"})])
    assert card["mode"] == "area" and card["area"] == "Route 101"


def encounter(sid=263, area="Route 101", eid="e000010", town=None):
    return ev("encounter", {"area_id": area.lower().replace(" ", "-"), "area_name": area, "species": sid,
                            "level": 3}, town=town or area, eid=eid)


def test_area_card_tracks_encounter_outcome():
    card = run([ev("map_enter", {"name": "Route 101"}), encounter()])
    assert card["mode"] == "area"
    assert card["encounter"] == {"species": "Zigzagoon", "icon": "/sprites/icons/263.png", "outcome": "open",
                                 "nickname": None}
    fainted = run([ev("encounter_end", {"encounter": "e000010", "outcome": "fainted"})], card)
    assert fainted["encounter"]["outcome"] == "fainted"
    caught = run([ev("catch", {"encounter": "e000010", "species": 263, "nickname": "Pipwick"}),
                  ev("encounter_end", {"encounter": "e000010", "outcome": "caught_or_whatever"})], card)
    assert caught["encounter"]["outcome"] == "caught" and caught["encounter"]["nickname"] == "Pipwick"


def test_map_enter_new_area_resets_encounter():
    card = run([ev("map_enter", {"name": "Route 101"}), encounter()])
    card = run([ev("map_enter", {"name": "Route 102"}, town="Route 102")], card)
    assert card["area"] == "Route 102" and card["encounter"] is None
    card = run([ev("map_enter", {"name": "Route 101"})], card)  # back again: the area's encounter returns
    assert card["encounter"]["species"] == "Zigzagoon"


def test_area_uses_event_town_for_buildings():
    card = run([ev("map_enter", {"name": "Shoal Cave: building (door at 14,33)"}, town="Shoal Cave"),
                encounter(116, area="Shoal Cave")])
    assert card["area"] == "Shoal Cave"
    assert card["encounter"]["species"] == "Horsea"


def test_doubles_turn_does_not_crash():
    seat = [{"move": "Tackle", "minPct": 10, "maxPct": 20}, {"move": "Ember", "minPct": 30, "maxPct": 40}]
    preview = {"mine": {"0": seat, "2": seat}, "theirs": {"1": seat}}
    action = {"orders": [{"pos": "0", "move": 1, "target": 1}, {"pos": "2", "move": 0, "target": 1}]}
    card = run([trainer_start(), turn(action, preview=preview)])
    assert card["rows"] == []
    assert isinstance(card["action"], str) and "\n" not in card["action"]
