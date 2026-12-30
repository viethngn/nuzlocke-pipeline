"""FieldHitTracker: hits and faints by position and HP change (plan Review Focus 4)."""
from types import SimpleNamespace

import pytest

from pipeline.battle.hits_doubles import FieldHitTracker, position_of
from tests.test_hits import MOVES, POWER, UNREAD

SEAT = {"left": "you", "right": "you", "foe_left": "foe", "foe_right": "foe"}
BATTLER = {"left": 0, "foe_left": 1, "right": 2, "foe_right": 3}


def mon(pos, nick, hp, pers, species=None, seat=None):
    return {"personality": pers, "species": species or nick, "species_id": 1, "nickname": nick, "level": 5, "hp": hp,
            "max_hp": 20, "status": None, "stages": None, "item": None, "ability": None, "battler": BATTLER[pos],
            "seat": seat or SEAT[pos]}


def field(left=20, right=20, fl=20, fr=20, *, names=("GALE", "KNOT", "LOTAD", "LOTAD"), right_seat=None):
    return {"left": mon("left", names[0], left, 0xA0), "right": mon("right", names[1], right, 0xA2, seat=right_seat),
            "foe_left": mon("foe_left", names[2], fl, 0xB0), "foe_right": mon("foe_right", names[3], fr, 0xB2)}


def run(pages, settled=None):
    t = FieldHitTracker(lambda: settled, lambda m: "EFFECT_LEECH_SEED" if m == "Leech Seed" else "EFFECT_HIT",
                        move_row=MOVES.get)
    ev = []
    for text, s in pages:
        ev += t.feed(text, s)
    return ev, t.take_hits()


def test_hit_by_position():
    s = field(names=("GALE", "KNOT", "WURMPLE", "ZUBAT"))
    _, hits = run([("GALE used Tackle!", s), ("KNOT used Ember!", field(fr=12, names=("GALE", "KNOT", "WURMPLE", "ZUBAT")))],
                  settled=field(fl=15, fr=12, names=("GALE", "KNOT", "WURMPLE", "ZUBAT")))
    assert [(h["attacker_pos"], h["target_pos"], h["damage"]) for h in hits] == [("left", "foe_right", 8),
                                                                               ("right", "foe_left", 5)]
    assert hits[0]["target"] == "ZUBAT" and hits[0]["side"] == "you" and hits[0]["unknown"] == []


def test_a_stat_or_status_move_with_its_own_page_is_not_unread():
    names = ("GALE", "KNOT", "WURMPLE", "ZUBAT")
    for effect, page in (("EFFECT_ATTACK_DOWN", "The opposing ZUBAT's Attack fell!"),
                         ("EFFECT_PARALYZE", "The opposing ZUBAT is paralyzed, so it may be unable to move!")):
        t = FieldHitTracker(None, lambda m, e=effect: e, move_row=lambda m: SimpleNamespace(power=0, target=0, secondary=[]))
        for text in ("GALE used Growl!", page):
            t.feed(text, field(names=names))
        assert [h["missed"] for h in t.take_hits()] == [False], effect


def test_spread_one_hit_per_target():
    _, hits = run([("The opposing LOTAD used Surf!", field()), ("It's super effective!", field(left=8, right=14, fr=17))],
                  settled=field(left=8, right=14, fr=17))
    # the attacker is not named apart (two LOTAD at full HP): every other battler that lost HP is a target
    assert {h["target_pos"]: h["damage"] for h in hits} == {"left": 12, "right": 6, "foe_right": 3}
    assert all(h["move"] == "Surf" and h["effectiveness"] == "super" for h in hits)


def test_same_species_foes():
    ev, hits = run([("GALE used Tackle!", field()), ("The opposing LOTAD fainted!", field(fr=0))])
    assert hits[0]["target_pos"] == "foe_right" and hits[0]["damage"] == 20
    assert ev[0]["type"] == "ko" and ev[0]["pos"] == "foe_right" and ev[0]["personality"] == 0xB2
    assert ev[0]["hit"]["move"] == "Tackle" and ev[0]["attacker"]["personality"] == 0xA0
    # both at 0 (Earthquake): each faint page names one, never the same one twice
    ev, _ = run([("KNOT used Earthquake!", field()), ("The opposing LOTAD fainted!", field(left=10, fl=0, fr=0)),
                 ("The opposing LOTAD fainted!", field(left=10, fl=0, fr=0))])
    assert ev[0]["personality"] is None and "personality" in ev[0]["unknown"]      # a tie: not guessed
    assert ev[0]["type"] == "ko"


def test_our_same_species_faint_personality():
    names = ("LOTAD", "LOTAD", "ZUBAT", "WURMPLE")
    ev, hits = run([("The opposing ZUBAT used Wing Attack!", field(names=names)),
                    ("LOTAD fainted!", field(right=0, names=names))])
    assert ev[0]["type"] == "faint" and ev[0]["pos"] == "right" and ev[0]["personality"] == 0xA2
    assert ev[0]["target"]["personality"] == 0xA2 and ev[0]["hit"]["move"] == "Wing Attack"
    assert ev[0]["attacker"]["personality"] == 0xB0 and hits[0]["target_pos"] == "right"


def test_retarget_logged_as_actual_target():
    names = ("GALE", "KNOT", "ZUBAT", "WURMPLE")
    _, hits = run([("GALE used Tackle!", field(fl=0, names=names))], settled=field(fl=0, fr=11, names=names))
    assert len(hits) == 1 and hits[0]["target_pos"] == "foe_right" and hits[0]["damage"] == 9
    assert hits[0]["target"] == "WURMPLE"


def test_partner_faint_not_a_faint():
    ev, _ = run([("The opposing LOTAD used Tackle!", field(right_seat="partner")),
                 ("KNOT fainted!", field(right=0, right_seat="partner"))])
    assert ev[0]["type"] == "partner_faint" and ev[0]["personality"] == 0xA2


def test_miss_names_the_target_or_says_unknown():
    names = ("GALE", "KNOT", "ZUBAT", "WURMPLE")
    _, hits = run([("GALE used Tackle!", field(names=names)), ("The opposing WURMPLE avoided the attack!", field(names=names)),
                   ("KNOT used Growl!", field(names=names))], settled=field(names=names))
    assert hits[0]["target_pos"] == "foe_right" and hits[0]["damage"] == 0 and hits[0]["missed"]
    assert hits[1]["target_pos"] is None and "target" in hits[1]["unknown"]


def test_faint_in_the_next_call_keeps_the_move():
    t = FieldHitTracker(lambda: field(fr=0))
    t.feed("GALE used Tackle!", field())
    first = t.take_hits()
    ev = t.feed("The opposing LOTAD fainted!", field(fr=0))
    assert first[0]["target_pos"] == "foe_right" and ev[0]["hit"]["move"] == "Tackle" and ev[0]["pos"] == "foe_right"
    assert t.take_hits() == []                       # the hit already handed out is not reported twice


def test_position_of_prefix_and_tie():
    s = field()
    assert position_of("The opposing LOTAD", s, "foe") is None
    assert position_of("The opposing LOTAD", field(fl=0), "foe") == "foe_right"
    assert position_of("The opposing LOTAD", field(fl=0), "foe", fainted=True) == "foe_left"
    assert position_of("KNOT", s, "you") == "right"


def test_double_turn_feeds_the_field_tracker():
    """The actor: a double battle's pages go to field_hits; the result carries actives; singles keep `hits`."""
    from tests.test_doubles_turn import TACKLE_L, TACKLE_R, mk, nodes
    f, a = mk(nodes())
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    hits = next(e["hits"] for e in r["new_events"] if e["type"] == "hits")
    assert {h["attacker_pos"] for h in hits} == {"left", "right"} and all("target_pos" in h for h in hits)
    assert r["actives"] == {"left": 0xA0, "right": 0xA2} and r["active"] == 0xA0
    a._reset_battle()
    assert a._format is None


def test_protected_itself_is_a_miss_on_that_target():
    _, hits = run([("GALE used Tackle!", field()), ("The opposing LOTAD protected itself!", field())],
                  settled=field())
    assert hits[0]["missed"] is True and hits[0]["damage"] == 0 and "protected itself" in hits[0]["text"]


def test_residual_heal_after_a_move_is_its_own_record():
    names = ("GALE", "KNOT", "LILEEP", "ZUBAT")
    _, hits = run([("GALE used Confusion!", field(names=names)),
                   ("The opposing LILEEP absorbed nutrients with its roots!", field(fl=13, names=names))],
                  settled=field(fl=14, names=names))
    assert [(h["source"], h["target_pos"], h["damage"], h["unknown"]) for h in hits] == [
        ("move", "foe_left", 7, []), ("other", "foe_left", -1, [])]


def test_forced_switch_is_not_damage():
    """Audit r4 #3: the seat Whirlwind empties is the target, and the new Pokémon's HP is not its damage."""
    names = ("GALE", "KNOT", "TROPIUS", "ZUBAT")
    after = field(names=names)
    after["left"] = mon("left", "BOLLARD", 10, 0xA4)
    _, hits = run([("The opposing TROPIUS used Whirlwind!", field(left=17, names=names)),
                   ("BOLLARD was dragged out!", after)], settled=after)
    h, = hits
    assert (h["target_pos"], h["target"], h["hp_before"], h["hp_after"], h["damage"], h["target_left"]) == (
        "left", "GALE", 17, None, None, True)


def test_berry_heal_after_a_hit_is_its_own_record():
    """Task 21 in doubles: the hit keeps its real damage, the berry heal is its own record on that battler."""
    _, hits = run([("The opposing LOTAD used Tackle!", field()), ("KNOT's Sitrus Berry restored health!", field(right=8)),
                   ("What will GALE do?", field(right=13))], settled=field(right=13))
    assert [(h["source"], h["target_pos"], h["damage"], h["hp_before"], h["hp_after"]) for h in hits] == [
        ("move", "right", 12, 20, 8), ("item", "right", -5, 8, 13)]


def test_a_seat_refilled_after_a_faint_is_not_a_target():
    """Task 22 review: foe_left fainted earlier; its replacement arriving while ZUBAT's Tackle was open made a record."""
    names = ("GALE", "KNOT", "LOTAD", "ZUBAT")
    before = field(fl=0, names=names)
    after = {**field(right=12, names=names), "foe_left": mon("foe_left", "NEWMON", 20, 0xC0)}
    _, hits = run([("The opposing ZUBAT used Tackle!", before), ("Trainer sent out NEWMON!", after)], settled=after)
    assert [(h["target_pos"], h["damage"], h.get("target_left")) for h in hits] == [("right", 8, None)]


def test_the_attackers_own_seat_changing_is_not_a_target():
    """U-turn in doubles: GALE leaves its seat; only the foe it hit is a target, with its damage."""
    names = ("GALE", "KNOT", "LOTAD", "ZUBAT")
    after = {**field(fl=12, names=names), "left": mon("left", "BUOY", 20, 0xA4)}
    _, hits = run([("GALE used U-turn!", field(names=names)), ("GALE went back to you!", after)], settled=after)
    assert [(h["target_pos"], h["damage"], h.get("target_left")) for h in hits] == [("foe_left", 8, None)]


def test_confusion_self_hit_is_its_own_record_on_the_confused_position():
    names = ("GALE", "KNOT", "WURMPLE", "ZUBAT")
    _, hits = run([("The opposing ZUBAT used Supersonic!", field(names=names)), ("KNOT is confused!", field(names=names)),
                   ("It hurt itself in its confusion!", field(names=names)),
                   ("GALE used Tackle!", field(right=14, names=names))], settled=field(right=14, fl=15, names=names))
    conf = hits[1]
    assert (conf["source"], conf["target_pos"], conf["damage"], conf["side"]) == ("confusion", "right", 6, "you"), hits
    assert hits[0]["move"] == "Supersonic" and hits[0]["damage"] in (None, 0) and hits[0]["target_pos"] != "right"


def test_an_unnamed_confusion_self_hit_then_a_faint_is_that_positions():
    names = ("GALE", "KNOT", "WURMPLE", "ZUBAT")
    ev, hits = run([("It hurt itself in its confusion!", field(right=4, names=names)),
                    ("KNOT fainted!", field(right=0, names=names))])
    conf = ev[0]["hit"]
    assert (conf["source"], conf["target_pos"], conf["side"], conf["damage"]) == ("confusion", "right", "you", 4), ev
    assert ev[0]["pos"] == "right" and len(hits) == 1


def test_leech_seed_heals_the_seeders_position_on_its_own_record():
    """run-live-checks-3 e000667 in a double: the berry keeps its 10, the seeder's 2 is its own heal record."""
    names = ("GALE", "KNOT", "LOTAD", "ZUBAT")
    _, hits = run([("GALE used Leech Seed!", field(left=5, names=names)),
                   ("The opposing LOTAD was seeded!", field(left=5, names=names)),
                   ("GALE's Oran Berry restored health!", field(left=5, names=names)),
                   ("The opposing LOTAD's health is sapped by Leech Seed!", field(left=17, fl=18, names=names))],
                  settled=field(left=17, fl=18, names=names))
    berry, sap, heal = hits[1:]
    assert (berry["target_pos"], berry["damage"], berry["hp_after"]) == ("left", -10, 15)
    assert (sap["target_pos"], sap["side"], sap["damage"], sap["unknown"]) == ("foe_left", "you", 2, [])
    assert (heal["source"], heal["heal"], heal["target_pos"], heal["target"], heal["damage"], heal["hp_before"],
            heal["hp_after"], heal["unknown"]) == ("leech_seed", True, "left", "GALE", -2, 15, 17, [])


def test_binding_damage_names_its_side_move_and_user():
    names = ("GALE", "KNOT", "TRAPINCH", "ZUBAT")
    _, hits = run([("The opposing TRAPINCH used Sand Tomb!", field(names=names)),
                   ("KNOT was trapped by SAND TOMB!", field(right=12, names=names)),
                   ("KNOT is hurt by Sand Tomb!", field(right=12, names=names))], settled=field(right=10, names=names))
    tomb = hits[1]
    assert (tomb["side"], tomb["move"], tomb["source"], tomb["attacker"], tomb["attacker_pos"], tomb["target_pos"],
            tomb["damage"], tomb["unknown"]) == ("foe", "Sand Tomb", "move", "The opposing TRAPINCH", "foe_left",
                                                 "right", 2, [])


def test_self_move_hits_no_one():
    names = ("GALE", "KNOT", "MAKUHITA", "ZUBAT")
    _, hits = run([("The opposing MAKUHITA used Bulk Up!", field(names=names)),
                   ("The opposing MAKUHITA's Attack rose!", field(names=names))], settled=field(names=names))
    assert hits == []


def test_an_unknown_seeder_seat_leaves_the_folded_hit_unknown():
    """Both our positions used Leech Seed: the heal's seat is unknown, and the hit closed on the sap page (Wing Attack,
    real 8, logged 6 with the heal inside) says its HP after is unknown."""
    names = ("GALE", "KNOT", "LOTAD", "ZUBAT")
    _, hits = run([("GALE used Leech Seed!", field(names=names)), ("KNOT used Leech Seed!", field(names=names)),
                   ("The opposing ZUBAT used Wing Attack!", field(names=names)),
                   ("The opposing LOTAD's health is sapped by Leech Seed!", field(left=14, fl=18, names=names))],
                  settled=field(left=14, fl=18, names=names))
    wing = next(h for h in hits if h["move"] == "Wing Attack")
    heal = hits[-1]
    assert (wing["target_pos"], wing["damage"], wing["hp_after"], "hp" in wing["unknown"]) == ("left", None, None, True)
    assert (heal["source"], heal["target_pos"], heal["damage"], heal["unknown"]) == (
        "leech_seed", None, -2, ["heal_cap", "target"])


def test_two_foes_using_one_binding_move_leave_the_binder_unknown():
    names = ("GALE", "KNOT", "TRAPINCH", "TRAPINCH2")
    _, hits = run([("The opposing TRAPINCH used Sand Tomb!", field(names=names)),
                   ("The opposing TRAPINCH2 used Sand Tomb!", field(names=names)),
                   ("GALE is hurt by Sand Tomb!", field(names=names))], settled=field(left=17, names=names))
    tomb = hits[-1]
    assert (tomb["side"], tomb["attacker"], tomb["attacker_pos"], tomb["unknown"]) == ("foe", None, None, ["attacker"])


def test_a_multi_hit_kos_late_effectiveness_after_a_contact_ability_is_the_moves():     # task 30 fault 4
    names = ("GALE", "KNOT", "CARVA", "KRAB")
    ev, hits = run([("GALE used Double Kick!", field(names=names)), ("A critical hit!", field(names=names)),
                    ("The opposing CARVA fainted!", field(fl=0, names=names)),
                    ("GALE was hurt by the opposing CARVA's Rough Skin!", field(left=18, fl=0, names=names)),
                    ("It's super effective!", field(left=18, fl=0, names=names)),
                    ("Hit 1 time(s)!", field(left=18, fl=0, names=names))], settled=field(left=18, fl=0, names=names))
    assert ev[0]["type"] == "ko" and ev[0]["hit"]["effectiveness"] == "super" and ev[0]["hit"]["crit"] is True
    skin = next(h for h in hits if h["source"] != "move")
    assert skin["effectiveness"] == "normal" and "Hit 1" not in skin["text"]


def test_the_wild_foes_of_a_double_are_found_on_their_seats():
    """Expansion 1.15's wild prefix: "The wild "."""
    names = ("GALE", "KNOT", "WURMPLE", "ZUBAT")
    ev, hits = run([("The wild ZUBAT used Tackle!", field(names=names)), ("GALE used Tackle!", field(left=12, names=names)),
                    ("The wild WURMPLE fainted!", field(left=12, fl=0, names=names))])
    assert [(h["side"], h["attacker_pos"], h["target_pos"], h["damage"]) for h in hits] == [
        ("foe", "foe_right", "left", 8), ("you", "left", "foe_left", 20)]
    assert [(e["type"], e["pos"], e["personality"]) for e in ev] == [("ko", "foe_left", 0xB0)]


def test_two_foes_on_one_of_ours_the_second_page_read_late_leaves_the_split_inferred(monkeypatch):
    monkeypatch.setitem(MOVES, "Tackle", SimpleNamespace(target=0, secondary=[], power=40))
    a, b = "The opposing LOTAD used Tackle!", "The opposing SEEDOT used Tackle!"
    names = ("GALE", "KNOT", "LOTAD", "SEEDOT")
    _, hits = run([(a, field(names=names)), (b, field(right=5, names=names))], settled=field(right=5, names=names))
    assert (hits[0]["damage"], hits[0]["unknown"], hits[1]["damage"]) == (15, ["damage"], None)
    ev, hits = run([(a, field(names=names)), (b, field(right=12, names=names)), ("KNOT fainted!", field(right=0, names=names))])
    assert [(h["attacker_pos"], h["damage"], h["hp_after"], h["unknown"]) for h in hits] == [
        ("foe_left", 8, 12, []), ("foe_right", 12, 0, [])] and ev[0]["hit"] is hits[1]


@pytest.mark.parametrize("x, hp, pages, want, marked", UNREAD)
def test_an_unread_effectiveness_is_marked_unless_neutral(x, hp, pages, want, marked):
    t = FieldHitTracker(lambda: field(fr=hp), move_row=POWER.get, matchup=lambda m, sid: {("EMBER", 1): x}[m, sid])
    t.aims = {"left": (t.turn, "foe_right")}
    t.feed("GALE used EMBER!", field())
    for p in pages:
        t.feed(p.replace("Wild WURMPLE", "the opposing LOTAD").replace("HOTWINGS", "GALE"), field(fr=hp))
    (h,) = t.take_hits()
    assert (h["target_pos"], h["effectiveness"], h["unknown"].count("effectiveness")) == ("foe_right", want, int(marked))


def test_each_target_of_a_spread_is_judged_by_its_own_species_and_a_late_page_wins():
    s, after = field(), field(fl=10, fr=0)
    for f in (s, after):
        f["foe_right"]["species_id"] = 2
    t = FieldHitTracker(lambda: after, move_row=POWER.get, matchup=lambda m, sid: {1: 1, 2: 2}[sid])
    t.feed("GALE used EMBER!", s)
    assert {h["target_pos"]: (h["effectiveness"], h["unknown"]) for h in t.take_hits()} == {
        "foe_left": ("normal", []), "foe_right": ("super", ["effectiveness"])}
    t.feed("GALE used EMBER!", field())
    (ko,) = t.feed("The opposing LOTAD fainted!", field(fl=0))
    assert ko["hit"]["unknown"] == [] and ko["hit"]["effectiveness"] == "normal"       # species 1: 1x
    t.feed("It's not very effective...", field(fl=0))
    assert ko["hit"]["effectiveness"] == "not_very" and "effectiveness" not in ko["hit"]["unknown"]


@pytest.mark.parametrize("aimed", [True, False])
def test_a_doubles_move_that_took_no_hp_with_no_page_is_no_hit_and_no_miss(aimed):
    t = FieldHitTracker(field, move_row=POWER.get)
    if aimed:
        t.aims["left"] = (1, "foe_left")
    t.feed("GALE used EMBER!", field())
    (h,) = t.take_hits()
    assert h["missed"] is None and "missed" in h["unknown"], h


def _leaver_field(pages, party):
    rows = {"Pursuit": SimpleNamespace(power=40, target=0, secondary=[]),
            "Dragon Tail": SimpleNamespace(power=60, target=0, secondary=[])}
    t = FieldHitTracker(lambda: pages[-1][1], lambda m: "EFFECT_LEECH_SEED" if m == "Leech Seed" else "EFFECT_HIT",
                        move_row=rows.get, party=lambda p: {"personality": p, "max_hp": 20, "item": None, "hp": party[p]}
                        if p in party else None)
    for text, s in pages:
        t.feed(text, s)
    return t.take_hits()


LEAVER_NAMES = ("GALE", "KNOT", "LOTAD", "ZUBAT")


def _bollard(hp, **kw):
    return {**field(names=LEAVER_NAMES, **kw), "left": mon("left", "BOLLARD", hp, 0xA4)}


def test_the_hit_on_ours_that_left_its_seat_is_read_from_our_party():
    pages = [("The opposing ZUBAT used Pursuit!", field(names=LEAVER_NAMES)), ("Go! BOLLARD!", _bollard(9))]
    for party, want in (({0xA0: 8, 0xA4: 9}, (12, 8)), ({0xA4: 9}, (None, None)), ({0xA0: 0}, (None, None))):
        (h,) = _leaver_field(pages, party)
        assert (h["target"], h["target_pos"], h["damage"], h["hp_after"], h["target_left"]) == (
            "GALE", "left", *want, True), party


def test_a_sap_healing_the_one_that_came_in_does_not_change_the_leavers_hit():
    hits = _leaver_field([("GALE used Leech Seed!", field(names=LEAVER_NAMES)),
                          ("The opposing LOTAD was seeded!", field(names=LEAVER_NAMES)),
                          ("The opposing ZUBAT used Pursuit!", field(names=LEAVER_NAMES)), ("Go! BOLLARD!", _bollard(9)),
                          ("The opposing LOTAD's health is sapped by Leech Seed!", _bollard(11, fl=18))], {0xA0: 8})
    h = next(h for h in hits if h["target"] == "GALE")
    assert (h["damage"], h["hp_after"]) == (12, 8)


def test_a_foe_forced_out_never_takes_the_hp_of_a_party_member_with_its_personality():
    after = {**field(names=LEAVER_NAMES), "foe_left": mon("foe_left", "X", 9, 0xC4)}
    (h,) = _leaver_field([("GALE used Dragon Tail!", field(names=LEAVER_NAMES)), ("X was dragged out!", after)], {0xB0: 3})
    assert (h["target"], h["damage"], h["hp_after"]) == ("LOTAD", None, None)


def test_the_partners_pokemon_that_left_its_seat_stays_null():
    """It is not ours: its HP is never told, even when our party's rows hold its personality."""
    def on(hp, nick, pers, seat):
        return {**field(names=LEAVER_NAMES), "right": mon("right", nick, hp, pers, seat=seat)}
    for seat, want in (("partner", (None, None)), ("you", (12, 8))):
        (h,) = _leaver_field([("The opposing ZUBAT used Dragon Tail!", on(20, "KNOT", 0xA2, seat)),
                              ("BUOY was dragged out!", on(9, "BUOY", 0xA6, seat))], {0xA2: 8})
        assert (h["target"], h["damage"], h["hp_after"], h["target_left"]) == ("KNOT", *want, True), seat


@pytest.mark.parametrize("page, source, move", [("BOLLARD is hurt by spikes!", "other", None),
                                                ("The opposing LOTAD used Tackle!", "move", "Tackle"), (None, "other", None)])
def test_the_newcomers_faint_is_its_own_record(page, source, move):
    t = FieldHitTracker(None, lambda m: "EFFECT_HIT", move_row={"Pursuit": POWER["EMBER"], "Tackle": POWER["EMBER"]}.get,
                        party=lambda p: {"personality": p, "hp": 8, "max_hp": 20, "item": None} if p == 0xA0 else None)
    for text, s in (("The opposing ZUBAT used Pursuit!", field(names=LEAVER_NAMES)), ("Go! BOLLARD!", _bollard(3)),
                    *([(page, _bollard(3))] if page else [])):
        t.feed(text, s)
    (ev,) = t.feed("BOLLARD fainted!", _bollard(0))
    pursuit, last = t.take_hits()
    assert (pursuit["target"], pursuit["damage"], pursuit["hp_after"]) == ("GALE", 12, 8)
    assert ev["hit"] is last and (last["target"], last["source"], last["move"], last["damage"]) == ("BOLLARD", source, move, 3)
    assert ("cause" in last["unknown"]) == (page is None)


def test_a_spread_move_that_made_one_leave_did_not_faint_the_newcomer():
    """GALE's Eject Button; what fainted BOLLARD (entry hazards) was not read."""
    t = FieldHitTracker(None, lambda m: "EFFECT_HIT", party=lambda p: None,
                        move_row={"Earthquake": SimpleNamespace(power=100, target=32, secondary=[])}.get)
    for text, s in (("The opposing ZUBAT used Earthquake!", field(names=LEAVER_NAMES)),
                    ("Go! BOLLARD!", _bollard(3, right=15, fl=15))):
        t.feed(text, s)
    (ev,) = t.feed("BOLLARD fainted!", _bollard(0, right=15, fl=15))
    assert ev["hit"]["move"] is None and "cause" in ev["hit"]["unknown"] and ev["hit"]["hp_before"] != 20


@pytest.mark.parametrize("user, who", [("ZUBAT", "ZUBAT"), ("BOLLARD", None)])
def test_a_future_sight_in_a_double_battle_is_delayed_then_lands_on_its_own_target(user, who):
    names = ("GALE", "KNOT", "LOTAD", "ZUBAT")
    now = (*names[:3], user)                          # who is on its user's seat when it lands
    t = FieldHitTracker(None, lambda m: "EFFECT_FUTURE_SIGHT", move_row=MOVES.get)
    t.feed("The opposing ZUBAT used Future Sight!", field(names=names))
    t.feed("The opposing ZUBAT foresaw\nan attack!", field(names=names))
    (use,) = t.take_hits()
    assert (use["result"], use["damage"]) == ("delayed", 0)
    t.feed("KNOT took the\nFuture Sight attack!", field(names=now))
    (ev,) = t.feed("KNOT fainted!", field(right=0, names=now))
    (h,) = t.take_hits()
    assert (h["move"], h["attacker"], h["target_pos"], h["damage"]) == ("Future Sight", "The opposing ZUBAT", "right", 20)
    assert ev["hit"] is h and (ev["attacker"] or {}).get("nickname") == who
