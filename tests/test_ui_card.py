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
