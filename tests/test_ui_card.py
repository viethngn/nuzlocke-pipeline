import copy
import json

import pytest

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
    assert card["rows"][1] == {"move": "Water Gun", "min": 60.1, "max": 72.4, "ko": "2HKO", "chosen": True}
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
        # after a switch the numbers would be those of the mon that left
        assert [r["move"] for r in card["rows"]] == ([] if "switch" in action else ["Tackle", "Water Gun"])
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


@pytest.mark.parametrize("text, label", [
    ("guaranteed OHKO", "OHKO"),
    ("guaranteed 2HKO", "2HKO"),
    ("guaranteed 4HKO", "4HKO"),
    ("guaranteed 2HKO after poison damage", "2HKO"),
    ("guaranteed 2HKO after Leech Seed recovery", "2HKO"),
    ("no OHKO: Sturdy leaves it at 1 HP; guaranteed 2HKO", "2HKO"),
    ("6.3% chance to OHKO", "OHKO?"),
    ("75% chance to 3HKO", "3HKO?"),
    ("possible 2HKO", "2HKO?"),
    ("approx. 0.1% chance to 4HKO", "4HKO?"),
    ("3.5% chance to 2HKO after poison damage", "2HKO?"),
    ("50% chance to OHKO (guaranteed OHKO after poison damage)", "OHKO?"),
    ("at power 150: guaranteed OHKO", "OHKO?"),
    ("OHKO on 3, 4 or 5 hits (37.5%)", "OHKO?"),
    ("guaranteed 2HKO at 5 hits; 66.7% chance to 3HKO at 2 hits", "2HKO?"),
    ("guaranteed 2HKO after poison damage at 5 hits; guaranteed 4HKO after poison damage at 2 hits", "2HKO?"),
    ("guaranteed 2HKO after Leech Seed recovery at 5 hits", "2HKO?"),
    ("23.2% chance to 4HKO after Rain Dish recovery", "4HKO?"),
    ("guaranteed 5HKO", None),
    ("possible 14HKO (guaranteed 20HKO)", None),
    ("no OHKO: Sturdy leaves it at 1 HP", None),
    (None, None),
])
def test_ko_label(text, label):
    preview = {"mine": [{"move": "Tackle", "minPct": 10, "maxPct": 20, "ko": text}], "theirs": []}
    assert run([trainer_start(), turn({"move": 0}, preview=preview)])["rows"][0]["ko"] == label


PAIR = [{"personality": 111, "species": 258, "level": 9, "hp": 30, "max_hp": 41},
        {"personality": 222, "species": 263, "level": 8, "hp": 25, "max_hp": 25}]
NAMED = ev("party_change", {"party": [{"personality": 111, "nickname": "Kestrel"},
                                      {"personality": 222, "nickname": "Bramble"}]})


def switch(switch_ins, active=222, party=None, before=(NAMED,), **extra):
    """The card after Kestrel (5/41) attacks and then a switch to slot 1 is made."""
    events = [*before, party_start(PAIR),
              mon_turn([{"side": "you", "attacker": "Kestrel", "target": "Treecko"}], hp={"you": "5/41", "foe": "9/18"}),
              bt_decision(party=party)]
    preview = {**PREVIEW, "hp": {"you": "5/41", "foe": "9/18"}, "switch_ins": switch_ins}
    return run([*events, turn({"switch": 1}, preview=preview, active=active, hits=[], **extra)])


def ours(card):
    return card["ours"] and (card["ours"]["nickname"], card["ours"]["species"], card["ours"]["hp"], card["ours"]["max_hp"])


def test_switch_shows_the_incoming_mon_with_its_own_hp():
    card = switch([{"slot": 1, "name": "Bramble", "hp": "19/25"}])
    assert ours(card) == ("Bramble", "Zigzagoon", 19, 25)
    assert card["action"] == "switch to Bramble"
    assert card["rows"] == [] and card["foe_max"] is None  # the numbers of the mon that left


def test_switch_goes_by_nickname_when_the_slot_is_wrong():
    card = switch([{"slot": 1, "name": "Pebble", "hp": "7/33"}, {"slot": 2, "name": "Bramble", "hp": "19/25"}])
    assert ours(card) == ("Bramble", "Zigzagoon", 19, 25)
    assert card["action"] == "switch to Bramble"


def test_switch_without_switch_ins_uses_the_decision_party():
    party = [{"nick": "Kestrel", "species": 258, "hp": "5/41"}, {"nick": "Bramble", "species": 263, "hp": "18/25"}]
    assert ours(switch(None, party=party)) == ("Bramble", "Zigzagoon", 18, 25)


def test_switch_hp_is_unknown_rather_than_the_old_mons():
    assert ours(switch([{"slot": 1, "name": "Pebble", "hp": "7/33"}])) == ("Bramble", "Zigzagoon", None, None)
    assert ours(switch([{"slot": 1, "name": "Bramble", "hp": None}])) == ("Bramble", "Zigzagoon", None, None)
    assert switch([{"slot": 1, "name": "Bramble", "hp": "19/25"}], active=None)["ours"] is None


def test_failed_switch_leaves_the_card_alone():
    start = [NAMED, party_start(PAIR), mon_turn([{"side": "you", "attacker": "Kestrel", "target": "Treecko"}])]
    before = run(start)
    after = run([turn({"switch": 1}, active=None, status="failed")], before)
    assert after == before and ours(after)[0] == "Kestrel"


TRIO = [*PAIR, {"personality": 333, "species": 280, "level": 7, "hp": 20, "max_hp": 22}]
FOES = [{"species": 252, "level": 9}, {"species": 304, "level": 11}]


def seat(pos, name, level, hp, species=None, **extra):
    side = "foe" if pos.startswith("foe") else "you"
    return {"pos": pos, "seat": side, "name": name, "species": species or name, "level": level, "hp": hp, **extra}


SEATS = [seat("left", "Kestrel", 10, "24/41", "Mudkip"), seat("foe_left", "Treecko", 9, "9/18"),
         seat("right", "Bramble", 8, "3/25", "Zigzagoon"), seat("foe_right", "Aron", 11, "20/20")]
PARTNER_HIT = [{"side": "you", "attacker": "Bramble", "attacker_pos": "right", "target": "Treecko",
                "target_pos": "foe_left"}]


def doubles(seats=SEATS, hits=PARTNER_HIT, action=None, active=111, right=222, switch_ins=None):
    moves = [{"move": "Tackle", "minPct": 10, "maxPct": 20}]
    preview = {"format": "double", "seats": seats, "mine": {"left": moves, "right": moves}, "theirs": {},
               "switch_ins": switch_ins or []}
    action = action or {"orders": [{"pos": "left", "move": 0}, {"pos": "right", "move": 0}]}
    names = ev("party_change", {"party": [{"personality": 111, "nickname": "Kestrel"},
                                          {"personality": 222, "nickname": "Bramble"},
                                          {"personality": 333, "nickname": "Wisp"}]})
    return run([names, party_start(TRIO, FOES),
                turn(action, preview=preview, active=active, actives={"left": active, "right": right}, hits=hits)])


def test_doubles_shows_one_mon_not_a_mix_with_its_partner():
    card = doubles()  # the last hit is the partner's
    assert ours(card) == ("Kestrel", "Mudkip", 24, 41) and card["ours"]["level"] == 10  # the start said 30/41 at Lv 9
    assert (card["foe"]["species"], card["foe"]["level"], card["foe"]["hp_pct"]) == ("Treecko", 9, 50)


def test_doubles_mon_without_a_seat_has_unknown_hp():
    card = doubles(seats=[s for s in SEATS if s["name"] != "Kestrel"])
    assert ours(card) == ("Kestrel", "Mudkip", None, None)


def test_doubles_never_shows_an_empty_foe_seat():
    gone = seat("foe_left", "Treecko", 9, "0/18", empty=True)
    card = doubles(seats=[SEATS[0], gone, *SEATS[2:]])
    assert (card["foe"]["species"], card["foe"]["level"], card["foe"]["hp_pct"]) == ("Aron", 11, 100)
    assert doubles(seats=[SEATS[0], gone, SEATS[2]])["foe"] is None


def test_doubles_switch_into_the_right_seat():
    card = doubles(action={"switch": 2}, right=333, hits=[], switch_ins=[{"slot": 2, "name": "Wisp", "hp": "17/22"}])
    assert card["action"] == "switch to Wisp" and ours(card) == ("Wisp", "Ralts", 17, 22)


def test_foe_named_the_way_heart_and_soul_does():
    card = run([party_start(), mon_turn([{"side": "foe", "attacker": "The opposing TREECKO", "target": "Pebble"}])])
    assert card["foe"] and (card["foe"]["species"], card["foe"]["level"], card["foe"]["hp_pct"]) == ("Treecko", 9, 50)


THREE = [{"species": 252, "level": 9, "personality": 901}, {"species": 263, "level": 11, "personality": 902},
         {"species": 304, "level": 12, "personality": 903}]


def struck(name, before=9, attacker="Kestrel"):
    return {"side": "you", "attacker": attacker, "target": name, "hp_before": before}


def fell(sid, pid):
    return ev("ko", {"target": {"species_id": sid, "personality": pid}})


def fight(hits=(), foe="9/18", text="", action=None, active=111, you="21/30", switch_ins=None, **extra):
    preview = {**PREVIEW, "hp": {"you": you, "foe": foe}, "switch_ins": switch_ins}
    return turn(action or {"move": 0}, preview=preview, active=active, hits=list(hits), text=text, **extra)


def foe(card):
    return card["foe"] and (card["foe"]["species"], card["foe"]["level"], card["foe"]["hp_pct"])


@pytest.mark.parametrize("sid, name, text", [
    (252, "Treecko", "Foe Treecko"), (252, "Treecko", "The opposing TREECKO"), (252, "Treecko", "the opposing treecko"),
    (669, "Flabébé", "Foe Flabebe"), (669, "Flabebe", "The opposing FLABÉBÉ"),
    (122, "Mr. Mime", "The opposing MR.\u00a0MIME"), (122, "Mr. Mime", "Foe Mr. Mime"),
])
def test_foe_name_wordings(monkeypatch, sid, name, text):
    monkeypatch.setitem(NAMES, sid, name)
    start = party_start(opponent=[{"species": 304, "level": 12}, {"species": sid, "level": 9},
                                  {"species": 116, "level": 8}])
    hit = {"side": "foe", "attacker": text, "target": "Kestrel"}
    assert foe(run([start, fight(foe="33/33"), fight([hit])])) == (name, 9, 50)


@pytest.mark.parametrize("sent", ["RIVAL sent out Aron!", "YOUNGSTER MIKEY sent out ARON!"])
def test_new_foe_is_never_the_fallen_one(sent):
    start = [party_start(opponent=THREE), fight([struck("Treecko")], text=f"Foe Treecko fainted!\n{sent}"),
             fell(252, 901)]
    card = run([*start, fight(foe="33/33", text="Kestrel used Growl!")])
    assert foe(card) == ("Aron", 12, 100)
    assert foe(run([*start[:1], fight([struck("Treecko")]), fell(252, 901), fight(foe="33/33")])) is None  # two left


def test_foe_switching_during_the_turn():
    text = "RIVAL withdrew Treecko!\nRIVAL sent out Aron!\nKestrel used Tackle!"
    start = [party_start(opponent=THREE), fight([struck("Treecko")])]
    card = run([*start, fight([struck("Aron", before=33)], text=text)])
    assert foe(card) == ("Treecko", 9, 50)  # the turn's numbers are about Treecko
    assert foe(run([fight([struck("Aron", 20)], foe="20/33")], card)) == ("Aron", 12, 61)


def test_foe_nobody_can_name_is_not_shown():
    start = [party_start(opponent=THREE), fight([struck("Treecko")]), fell(252, 901)]
    assert foe(run([*start, fight([struck("Horsea", before=3)], foe="33/33")])) is None


def test_foe_healing_itself_does_not_rename_our_mon():
    heal = {"side": "foe", "attacker": "Foe Treecko", "target": "Treecko"}
    card = run([NAMED, party_start(PAIR), fight([struck("Treecko"), heal])])
    assert ours(card)[:2] == ("Kestrel", "Mudkip") and foe(card)[0] == "Treecko"
    card = run([party_start(PAIR), fight([struck("Treecko"), heal])])  # nicknames not known yet
    assert ours(card)[0] == "Kestrel"


def test_roar_keeps_the_mon_the_numbers_are_about():
    roar = {"side": "foe", "attacker": "Foe Treecko", "target": "Kestrel"}
    start = [NAMED, party_start(PAIR), fight([struck("Treecko")], you="30/41")]
    card = run([*start, fight([struck("Treecko"), roar], you="28/41", active=222, text="Bramble was dragged out!")])
    assert ours(card) == ("Kestrel", "Mudkip", 28, 41)
    card = run([fight([struck("Treecko", attacker="Bramble")], you="25/25", active=222)], card)
    assert ours(card) == ("Bramble", "Zigzagoon", 25, 25)


def test_recovery_clears_who_is_out_and_who_fell():
    start = [NAMED, party_start(PAIR, THREE), fight([struck("Treecko")], text="RIVAL sent out Aron!"), fell(252, 901),
             ev("recovery", {})]
    card = run([*start, fight([struck("Treecko", 18, "Bramble")], foe="18/18", you="25/25", active=222)])
    assert foe(card) == ("Treecko", 9, 100)
    assert ours(card) == ("Bramble", "Zigzagoon", 25, 25)


def test_doubles_order_with_a_switch():
    action = {"orders": [{"pos": "left", "switch": 2}, {"pos": "right", "move": 0, "target": "foe_left"}]}
    card = doubles(action=action, active=333, switch_ins=[{"slot": 2, "name": "Wisp", "level": 7, "hp": "17/22"}])
    assert card["action"] == "switch to Wisp / Tackle"
    assert ours(card) == ("Wisp", "Ralts", 17, 22)


def test_two_party_members_of_one_species():
    twins = [PAIR[0], {**PAIR[0], "personality": 444, "level": 12, "hp": 50, "max_hp": 50}]
    names = ev("party_change", {"party": [{"personality": 111, "nickname": "Kestrel"},
                                          {"personality": 444, "nickname": "Pebble"}]})
    start = [names, party_start(twins), fight([struck("Treecko")], you="30/41")]
    card = run([*start, fight(action={"switch": 1}, active=444, switch_ins=[{"slot": 1, "name": "Pebble", "hp": "50/50"}])])
    assert ours(card) == ("Pebble", "Mudkip", 50, 50) and card["ours"]["level"] == 12
    card = run([fight([struck("Treecko", attacker="Pebble")], you="44/50", active=444)], card)
    assert ours(card) == ("Pebble", "Mudkip", 44, 50) and card["ours"]["level"] == 12


def after_our_faint(text="", ko=()):
    """Our mon faints, then Bramble comes in: the preview is still the last turn's (foe at 9/18)."""
    hit = {**struck("Treecko"), "hp_after": 0 if ko else 2}
    return run([NAMED, party_start(PAIR, THREE), fight([hit], text=text), *ko,
                fight(action={"switch": 1}, active=222, switch_ins=[{"slot": 1, "name": "Bramble", "hp": "25/25"}])])


def test_stale_preview_after_our_faint_hides_a_new_foes_hp():
    assert foe(after_our_faint("RIVAL sent out Aron!", [fell(252, 901)])) == ("Aron", 12, None)


def test_stale_preview_after_our_faint_hides_the_same_foes_hp():
    assert foe(after_our_faint()) in (("Treecko", 9, None), ("Treecko", 9, 11))  # it was hit to 2/18, not 9/18


HIT_BACK = {"side": "foe", "attacker": "Foe Treecko", "target": "Kestrel", "hp_before": 21}


def switch_after(hits, fainted=True):
    """The same foe stays in when Bramble comes in; after a faint the preview is unchanged, else our HP moved on."""
    if fainted:
        last = fight([*hits, {**HIT_BACK, "hp_after": 0}], text="Kestrel fainted!", status="interrupted")
        end = [ev("faint", {"target": {"personality": 111, "species_id": 258, "hp": 0}}),
               ev("death", {"personality": 111, "species": 258, "nickname": "Kestrel", "level": 9})]
    else:
        last, end = fight(hits, status="done"), []
    bench = [{"slot": 1, "name": "Bramble", "hp": "25/25"}]
    return run([NAMED, party_start(PAIR, THREE), last, *end,
                fight(action={"switch": 1}, active=222, switch_ins=bench, you="21/30" if fainted else "15/30")])


@pytest.mark.parametrize("left, pct", [([None], None), ([5, None], None), ([5, 2], 11), ([], 50)])
def test_same_foes_hp_after_our_faint(left, pct):
    assert foe(switch_after([{**struck("Treecko"), "hp_after": n} for n in left])) == ("Treecko", 9, pct)


def test_foe_healed_back_before_a_voluntary_switch_keeps_its_hp():
    heal = {"side": "unknown", "attacker": None, "target": "Foe Treecko", "hp_before": 2, "hp_after": 9}
    card = switch_after([{**struck("Treecko"), "hp_after": 2}, heal], fainted=False)
    assert foe(card) == ("Treecko", 9, 50)


def test_refused_turn_leaves_the_card_unchanged():
    before = run([NAMED, party_start(PAIR, THREE), fight([struck("Treecko")])])
    refused = fight(foe="18/18", you="1/30", action={"move": 1}, status="failed", reason="refused_by_game")
    assert run([refused], before) == before


def test_hit_with_damage_but_no_hp_before_does_not_crash():
    hits = [{**struck("Treecko", None), "damage": 7, "hp_after": 2},
            {**HIT_BACK, "hp_before": None, "damage": 5, "hp_after": None}]
    assert foe(run([NAMED, party_start(PAIR, THREE), fight(hits)])) == ("Treecko", 9, 50)


def view(card):
    return {k: v for k, v in card.items() if k != "_keep"}


def opening(active=111, you="30/41", foe_hp="18/18"):
    return turn({"advance": True}, preview=None, active=active, hits=[], text="Go! Kestrel!",
                preview_after={**PREVIEW, "hp": {"you": you, "foe": foe_hp}})


def choose(chosen, reason="Finish it", kind="battle_turn", foe="9/18", you="21/30", switch_ins=None, preview=True):
    shown = {**PREVIEW, "hp": {"you": you, "foe": foe}, "switch_ins": switch_ins} if preview else None
    return ev("decision", {"kind": kind, "chosen": chosen, "reason": reason, "context": {"preview": shown}})


ONE = [{"species": 252, "level": 9, "personality": 901}]
START = [NAMED, party_start(PAIR, ONE), opening()]
BENCH = [{"slot": 1, "name": "Bramble", "hp": "19/25"}]


def test_opening_advance_shows_both_mons_and_no_move():
    card = run(START)
    assert ours(card) == ("Kestrel", "Mudkip", 30, 41) and foe(card) == ("Treecko", 9, 100)
    assert (card["rows"], card["action"], card["foe_max"], card["reason"]) == ([], None, None, None)


def test_later_advance_leaves_the_card_alone():
    before = run([*START, fight([struck("Treecko")])])
    assert view(run([opening(you="1/41", foe_hp="1/18")], before)) == view(before)


@pytest.mark.parametrize("named", [
    ev("gift", {"personality": 111, "species": 258, "nickname": "Kestrel"}),
    ev("catch", {"personality": 111, "species": 258, "nickname": "Kestrel", "encounter": "e000010"}),
    ev("nickname", {"personality": 111, "species": 258, "name": "Kestrel"}),
])
def test_nickname_learned_before_the_first_battle(named):
    unnamed = [ev("gift", {"personality": 111, "nickname": ""}), ev("nickname", {"personality": 111, "name": None})]
    assert ours(run([named, *unnamed, *START[1:]]))[0] == "Kestrel"
    assert ours(run([*unnamed, *START[1:]]))[0] == "Mudkip"


def test_decision_shows_the_whole_turn_before_it_is_played():
    card = run([*START, choose({"action": {"move": 1}})])
    assert [(r["move"], r["chosen"]) for r in card["rows"]] == [("Tackle", False), ("Water Gun", True)]
    assert (card["foe_max"], card["reason"]) == (36.0, "Finish it")
    assert ours(card) == ("Kestrel", "Mudkip", 21, 30) and foe(card) == ("Treecko", 9, 50)


def test_catch_decision_shows_the_throw_and_the_turn_keeps_its_reason():
    ball = {"ball": "Poké Ball"}
    card = run([*START, choose(ball, "One chance", kind="catch")])
    assert (card["action"], card["reason"], len(card["rows"])) == ("threw Poké Ball", "One chance", 2)
    assert view(run([fight(action=ball)], card)) == view(card)


@pytest.mark.parametrize("action, played", [
    ({"move": 1}, {"hits": [struck("Treecko")]}),
    ({"switch": 1}, {"active": 222, "switch_ins": BENCH}),
    ({"run": True}, {"active": None}),
])
def test_turn_after_a_decision_is_as_if_the_decision_was_never_shown(action, played):
    unseen = choose({"action": action}, preview=False)  # no preview: only the reason is remembered
    seen = choose({"action": action}, switch_ins=played.get("switch_ins"))
    last = fight(action=action, **played)
    assert run([*START, seen, last]) == run([*START, unseen, last])


@pytest.mark.parametrize("decision", [choose({"action": {"move": 1}}, preview=False), choose({"action": {"advance": True}})])
def test_decision_with_nothing_to_show_leaves_the_card_alone(decision):
    before = run([*START, fight([struck("Treecko")])])
    assert view(run([decision], before)) == view(before)


def test_refused_turn_restores_the_card_from_before_the_decision():
    before = run(START)
    shown = run([choose({"action": {"move": 1}})], before)
    assert view(shown) != view(before)
    assert view(run([fight(action={"move": 1}, status="failed", reason="refused_by_game")], shown)) == view(before)


def test_decision_hides_a_foe_nobody_can_name():
    start = [NAMED, party_start(PAIR, THREE), fight([struck("Treecko")]), fell(252, 901)]  # two could be out
    card = run([*start, choose({"action": {"move": 0}}, foe="33/33")])
    assert card["foe"] is None and card["rows"]


def test_doubles_decision_shows_a_foe_in_the_previews_seats():
    preview = {"format": "double", "seats": SEATS, "mine": {"left": PREVIEW["mine"], "right": PREVIEW["mine"]}, "theirs": {}}
    orders = {"orders": [{"pos": "left", "move": 0}, {"pos": "right", "move": 1}]}
    card = run([NAMED, party_start(TRIO, FOES), ev("decision", {
        "kind": "battle_turn", "chosen": {"action": orders}, "reason": "Both", "context": {"preview": preview}})])
    assert card["action"] == "Tackle / Water Gun" and card["reason"] == "Both"
    assert foe(card) in (("Treecko", 9, 50), ("Aron", 11, 100)) and ours(card) == ("Kestrel", "Mudkip", 24, 41)


def test_switch_decision_shows_who_comes_in():
    card = run([*START, choose({"action": {"switch": 1}}, switch_ins=BENCH)])
    assert ours(card) == ("Bramble", "Zigzagoon", 19, 25) and foe(card) == ("Treecko", 9, 50)
    assert (card["action"], card["rows"], card["reason"]) == ("switch to Bramble", [], "Finish it")


def test_second_decision_replaces_the_first():
    first, second = choose({"action": {"switch": 1}}, "No", switch_ins=BENCH), choose({"action": {"move": 0}}, "Yes")
    assert run([*START, first, second]) == run([*START, second])


def test_decision_then_ko_then_battle_end_gives_the_area_card():
    events = [ev("map_enter", {"name": "Route 101"}), *START, choose({"action": {"move": 1}}), fell(252, 901)]
    assert run(events)["mode"] == "battle"
    assert view(run([*events, ev("battle_end", {"outcome": "won"})])) == {**AREA, "area": "Route 101"}


def tell(eid, **extra):
    return ev("narration", {"text": "Here we go", **extra}, eid=eid)


def said(*events):
    return run([*START, *events])["said"]


HIT, MOVE = fight([struck("Treecko")]), choose({"action": {"move": 0}})
SWITCH = choose({"action": {"switch": 1}}, switch_ins=BENCH)
REFUSED = fight(action={"move": 0}, status="failed", reason="refused_by_game")
THROW, BALL = choose({"ball": "Poké Ball"}, kind="catch"), fight(action={"ball": "Poké Ball"})
ORDERS = {"orders": [{"pos": "left", "move": 0}, {"pos": "right", "move": 1}]}
SEATED = {"format": "double", "seats": SEATS, "mine": {"left": PREVIEW["mine"], "right": PREVIEW["mine"]}, "theirs": {}}
BOTH = ev("decision", {"kind": "battle_turn", "chosen": {"action": ORDERS}, "context": {"preview": SEATED}})
BOTH_HIT = turn(ORDERS, preview=SEATED, active=111, actives={"left": 111, "right": 222}, hits=PARTNER_HIT)


def test_narration_shows_at_once_without_an_earlier_turns_headline():
    assert said(SWITCH, fight(action={"switch": 1}, active=222, switch_ins=BENCH), tell("n1")) == {"id": "n1", "action": False}
    assert said(MOVE, HIT, tell("n1"), tell("n2")) == {"id": "n2", "action": False}
    assert said(SWITCH, tell("n1")) == {"id": "n1", "action": True}  # the coming turn's headline is already up


@pytest.mark.parametrize("decision, played", [(MOVE, HIT), (THROW, BALL), (BOTH, BOTH_HIT)])
def test_narration_stays_through_its_turn_until_the_next_decision(decision, played):
    first = [MOVE, HIT, tell("n1"), decision]
    assert said(*first) == said(*first, played) == said(*first, played, fell(252, 901)) == {"id": "n1", "action": True}
    assert said(*first, played, decision) is None and said(*first, played, decision, played) is None
    assert said(*first, played, tell("n2"), decision, played)["id"] == "n2"


def test_narration_between_a_decision_and_its_turn_stays_through_that_turn():
    events = [tell("n1"), MOVE, tell("n2"), HIT]
    assert said(*events) == {"id": "n2", "action": True} and said(*events, MOVE) is None


@pytest.mark.parametrize("between", [
    [opening()], [fight(action={"answer": "yes"})], [fight(action={"evolution": "allow"})],
    [choose({"action": {"advance": True}}), opening()], [MOVE, REFUSED], [MOVE, SWITCH, MOVE]])
def test_narration_is_not_used_up_before_a_turn_is_played(between):
    events = [MOVE, HIT, tell("n1"), *between]
    assert said(*events)["id"] == said(*events, MOVE)["id"] == said(*events, MOVE, HIT)["id"] == "n1"
    assert said(*events, MOVE, HIT, MOVE) is None


def test_narration_before_the_opening_text_stays_through_the_first_turn():
    card = run([*START[:2], tell("n1"), START[2], MOVE, HIT])
    assert card["said"] == {"id": "n1", "action": True}


def test_narration_does_not_outlive_a_recovery_or_the_battle():
    assert said(tell("n1"), ev("recovery", {}), MOVE) is None
    assert said(tell("n1"), MOVE, ev("recovery", {}), MOVE) is None
    assert said(tell("n1"), ev("recovery", {}), tell("n2"), MOVE, HIT)["id"] == "n2"
    assert said(tell("n1"), MOVE, party_start(PAIR, ONE)) is None
    assert "said" not in run([*START, tell("n1"), ev("battle_end", {})])
    assert run([*START, tell("n1"), ev("battle_end", {}), *START])["said"] is None


@pytest.mark.parametrize("quiet", [tell("n2", kind="note"), tell("n2", text="")])
def test_note_or_empty_narration_is_not_said_in_battle(quiet):
    assert said(quiet) is None and said(tell("n1"), quiet)["id"] == "n1"


def test_narration_changes_nothing_else_on_the_card():
    def rest(events):
        return {k: v for k, v in view(run([*START, *events])).items() if k != "said"}
    for events in ([MOVE, HIT], [SWITCH], [MOVE, REFUSED], [THROW, BALL, MOVE]):
        spoken = [x for n, e in enumerate(events) for x in (tell(f"n{n}"), e)]
        assert rest([*spoken, tell("last")]) == rest(events)


def test_update_never_changes_its_inputs():
    card = AREA
    for e in [ev("gift", {"personality": 111, "nickname": "Kestrel"}), *START, choose({"action": {"move": 1}}),
              tell("n1"), fight([struck("Treecko")]), choose({"action": {"switch": 1}}, switch_ins=BENCH),
              fight(action={"switch": 1}, status="failed"), choose({"ball": "Poké Ball"}, kind="catch"),
              fell(252, 901), ev("recovery", {}), ev("battle_end", {})]:
        was = copy.deepcopy((card, e))
        after = update(card, e, species)
        assert (card, e) == was, e["type"]
        card = after


def met(sid, verdict, eid):
    e = encounter(sid, eid=eid)
    return {**e, "data": {**e["data"], "verdict": verdict}}


def ended(eid, outcome):
    return ev("encounter_end", {"encounter": eid, "outcome": outcome})


@pytest.mark.parametrize("first, outcome, nickname", [
    ([ev("catch", {"encounter": "e000010", "species": 263, "nickname": "Pipwick"}), ended("e000010", "caught")],
     "caught", "Pipwick"),
    ([ended("e000010", "fainted")], "fainted", None),
])
def test_encounter_in_a_used_area_does_not_replace_the_first(first, outcome, nickname):
    card = run([met(263, "counts", "e000010"), *first, trainer_start(), met(116, "area_used", "e000020"),
                ended("e000020", "ran"), ev("battle_end", {"outcome": "ran"})])
    assert card["mode"] == "area" and card["encounter"] == {
        "species": "Zigzagoon", "icon": "/sprites/icons/263.png", "outcome": outcome, "nickname": nickname}


def test_encounter_in_a_used_area_with_no_entry_is_shown():
    card = run([met(116, "area_used", "e000020"), ended("e000020", "ran")])
    assert (card["encounter"]["species"], card["encounter"]["outcome"]) == ("Horsea", "ran")


def test_encounter_that_counts_replaces_a_dupe():
    card = run([met(263, "dupe", "e000010"), ended("e000010", "ran"), met(116, "counts", "e000020")])
    assert (card["encounter"]["species"], card["encounter"]["outcome"]) == ("Horsea", "open")
