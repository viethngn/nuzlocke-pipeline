"""HitTracker against scripted (text, snapshot) pages."""
from types import SimpleNamespace

import pytest

from pipeline.battle.hits import HitTracker


def mon(nick, hp, pers=1, species=None, max_hp=20):
    return {"personality": pers, "species": species or nick, "nickname": nick, "level": 5, "hp": hp,
            "max_hp": max_hp, "status": None, "stages": None, "item": None, "ability": None}


def snap(you_hp=18, foe_hp=20, you="HOTWINGS", foe="WURMPLE"):
    return {"you": mon(you, you_hp, 1), "foe": mon(foe, foe_hp, 2)}


ITEMS = ("Poké Ball", "Potion", "Super Potion")


# ROM move rows the tracker reads: a binding move carries MOVE_EFFECT_WRAP (14), a self move targets MOVE_TARGET_USER (16)
MOVES = {"Sand Tomb": SimpleNamespace(target=0, secondary=[{"effect": 14, "chance": 100, "self": False}]),
         "Bulk Up": SimpleNamespace(target=16, secondary=[]), "HEALING WISH": SimpleNamespace(target=16, secondary=[]),
         "TACKLE": SimpleNamespace(target=0, secondary=[]), "Rain Dance": SimpleNamespace(target=272, secondary=[]),
         "Spikes": SimpleNamespace(target=64, secondary=[]), "Bide": SimpleNamespace(target=16, secondary=[])}


def run(pages, settled=None, effect=None):
    t = HitTracker(lambda: settled, effect, is_item=lambda n: n in ITEMS, move_row=MOVES.get)
    ev = []
    for text, s in pages:
        ev += t.feed(text, s)
    return ev, t.take_hits()


def test_plain_hit():
    ev, hits = run([("HOTWINGS used EMBER!", snap()), ("Wild WURMPLE fainted!", snap(foe_hp=0))])
    h = hits[0]
    assert (h["side"], h["attacker"], h["move"], h["target"], h["damage"]) == ("you", "HOTWINGS", "EMBER", "WURMPLE", 20)
    assert h["effectiveness"] == "normal" and h["hp_before"] == 20 and h["hp_after"] == 0 and h["unknown"] == []
    assert ev[0]["type"] == "ko" and ev[0]["personality"] == 2 and ev[0]["attacker"]["nickname"] == "HOTWINGS"


def test_crit_and_super_effective():
    _, hits = run([("HOTWINGS used EMBER!", snap()), ("A critical hit!", snap(foe_hp=5)),
                   ("It's super effective!", snap(foe_hp=5))])
    assert hits[0]["crit"] is True and hits[0]["effectiveness"] == "super" and hits[0]["damage"] == 15


def test_immune_and_miss():
    _, hits = run([("HOTWINGS used EMBER!", snap()), ("It doesn't affect Wild WURMPLE...", snap()),
                   ("HOTWINGS used GROWL!", snap()), ("HOTWINGS's attack missed!", snap())])
    assert hits[0]["effectiveness"] == "immune" and hits[0]["damage"] == 0
    assert hits[1]["missed"] is True and hits[1]["damage"] == 0


def test_multi_hit():
    _, hits = run([("HOTWINGS used DOUBLE KICK!", snap()), ("Hit 3 time(s)!", snap(foe_hp=8))])
    assert len(hits) == 1 and hits[0]["damage"] == 12 and "multi_hit_split" in hits[0]["unknown"]


def test_residual_faint():
    ev, hits = run([("Wild WURMPLE was hurt by poison!", snap(foe_hp=3)), ("Wild WURMPLE fainted!", snap(foe_hp=0))])
    assert ev[0]["type"] == "ko" and ev[0]["hit"]["source"] == "poison" and ev[0]["hit"]["move"] is None
    assert ev[0]["hit"]["damage"] == 3 and ev[0]["attacker"] is None and hits[0]["source"] == "poison"


def test_same_name_both_sides():
    s = snap(you="ZIGZAGOON", foe="ZIGZAGOON")
    _, hits = run([("Wild ZIGZAGOON used TACKLE!", s), ("ZIGZAGOON used TACKLE!", s)])
    assert [h["side"] for h in hits] == ["foe", "you"] and hits[0]["target"] == "ZIGZAGOON"


def test_hits_across_calls():
    t = HitTracker(lambda: snap(foe_hp=10))
    t.feed("HOTWINGS used EMBER!", snap())
    first = t.take_hits()
    assert len(first) == 1 and first[0]["damage"] == 10 and t.take_hits() == []


def test_our_faint():
    ev, hits = run([("Wild WURMPLE used TACKLE!", snap(you_hp=4)), ("HOTWINGS fainted!", snap(you_hp=0))])
    assert ev[0]["type"] == "faint" and ev[0]["personality"] == 1
    assert ev[0]["attacker"]["nickname"] == "WURMPLE" and ev[0]["hit"]["move"] == "TACKLE" and ev[0]["hit"]["damage"] == 4


def test_hp_unsettled():
    _, hits = run([("HOTWINGS used EMBER!", snap())])
    assert hits[0]["damage"] is None and "hp" in hits[0]["unknown"]


def test_unknown_side():
    _, hits = run([("MYSTERY used TACKLE!", snap())])
    assert hits[0]["side"] == "unknown" and "side" in hits[0]["unknown"]


def test_back_to_back_moves_settle_first_damage():
    _, hits = run([("HOTWINGS used EMBER!", snap()), ("Wild WURMPLE used TACKLE!", snap(foe_hp=12)),
                   ("HOTWINGS used EMBER!", snap(you_hp=10, foe_hp=12))], settled=snap(you_hp=10, foe_hp=5))
    assert [h["damage"] for h in hits] == [8, 8, 7]


def test_unknown_side_faint_is_not_ours():
    ev, _ = run([("MYSTERY fainted!", snap())])
    assert ev[0]["type"] == "faint_unknown" and "side" in ev[0]["unknown"] and ev[0]["personality"] is None


def test_event_lists_unreadable_fields():
    ev, _ = run([("HOTWINGS used EMBER!", {}), ("Wild WURMPLE fainted!", {})])
    assert ev[0]["type"] == "faint_unknown" or ev[0]["type"] == "ko"
    assert {"personality", "target"} <= set(ev[0]["unknown"])


def test_faint_in_the_next_call_keeps_the_attacker_and_move():
    t = HitTracker(lambda: snap(you_hp=4))
    t.feed("Wild WURMPLE used TACKLE!", snap(you_hp=18))
    first = t.take_hits()                                   # the call ended before the "fainted!" page
    ev = t.feed("HOTWINGS fainted!", snap(you_hp=0))
    h = ev[0]["hit"]
    assert first[0]["move"] == "TACKLE" and first[0]["damage"] == 14
    assert ev[0]["type"] == "faint" and h["move"] == "TACKLE" and h["attacker"] == "Wild WURMPLE" and h["source"] == "move"
    assert h["hp_before"] == 18 and h["hp_after"] == 0 and h["damage"] == 18
    assert ev[0]["attacker"]["nickname"] == "WURMPLE" and "cause" not in ev[0]["hit"]["unknown"]


def test_faint_of_another_battler_or_turn_is_not_attributed_to_the_previous_hit():
    t = HitTracker(lambda: snap(you_hp=4))
    t.feed("Wild WURMPLE used TACKLE!", snap(you_hp=18))
    t.take_hits()
    ev = t.feed("Wild WURMPLE fainted!", snap(foe_hp=0))    # the other side
    assert ev[0]["hit"]["move"] is None and "cause" in ev[0]["hit"]["unknown"]


def test_period_in_a_name_does_not_split_the_sentence():
    ev, hits = run([("Wild Mr. Mime fainted!", snap(foe="Mr. Mime", foe_hp=0))])
    assert ev[0]["type"] == "ko"
    _, hits = run([("Dr. Bones used EMBER! It's super effective!", snap(you="Dr. Bones", foe_hp=5))])
    assert hits[0]["side"] == "you" and hits[0]["attacker"] == "Dr. Bones"


def test_bag_item_use_is_not_a_move_hit():
    """Live tides-01: "You used Poké Ball!" (sText_PlayerUsedItem) was logged as a move by "You"."""
    _, hits = run([("WURMPLE used TACKLE!", snap()), ("You used\nPoké Ball!", snap(you_hp=15)),
                   ("WALLY used Potion!", snap(you_hp=15))])
    assert [h["move"] for h in hits] == ["TACKLE"] and hits[0]["damage"] == 3


def test_trainer_item_use_is_an_item_event_not_a_hit():
    """Audit r4 #8: "LEADER BRAWLY used Super Potion!" was an unknown-side hit; the item knowledge was lost."""
    ev, hits = run([("LEADER BRAWLY used Super Potion!", snap(foe_hp=5)), ("WURMPLE's HP was restored.", snap())])
    assert hits == [] and ev == [{"type": "battle_item", "user": "LEADER BRAWLY", "item": "Super Potion", "turn": 1}]


def test_item_heal_keeps_a_nickname_with_an_apostrophe():
    """A nickname holding "'s " is the whole name: no item name contains "'s "."""
    def s(hp):
        return {"you": mon("Sailor's Knot", hp, 1, max_hp=32), "foe": mon("Lotad", 20, 2)}
    _, hits = run([("Sailor's Knot's Sitrus Berry restored health!", s(10)),
                   ("Sailor's Knot's Leftovers restored its HP a little!", s(18))], settled=s(20))
    assert [(h["target"], h["source"]) for h in hits] == [("Sailor's Knot", "item"), ("Sailor's Knot", "item")]


def _lileep(hp):
    return {"you": mon("Buoybell", 24, 1, max_hp=31), "foe": mon("Lileep", hp, 2, max_hp=40)}


def test_residual_heal_after_a_move_is_its_own_record():
    """Live tides-04 turn 7: Confusion took 7 (40 -> 33), then Ingrain healed 2; the hit said 5 (40 -> 35)."""
    _, hits = run([("Foe Lileep used Rock Tomb!", _lileep(40)), ("Foe Lileep's attack missed!", _lileep(40)),
                   ("Buoybell used Confusion!", _lileep(40)), ("Lileep♀", _lileep(33)),
                   ("Foe Lileep absorbed nutrients with its roots!", _lileep(33))], settled=_lileep(35))
    conf, root = hits[1], hits[2]
    assert (conf["move"], conf["damage"], conf["hp_after"], conf["unknown"]) == ("Confusion", 7, 33, [])
    assert (root["source"], root["target"], root["damage"], root["hp_before"], root["hp_after"], root["unknown"]) == (
        "other", "Foe Lileep", -2, 33, 35, [])


def test_residual_page_read_after_its_change_splits_by_the_known_amount():
    """The heal's own page already shows 35: 1/16 of 40 = 2 is given back to the move, both marked inferred."""
    _, hits = run([("Buoybell used Confusion!", _lileep(40)),
                   ("Foe Lileep absorbed nutrients with its roots!", _lileep(35))], settled=_lileep(35))
    conf, root = hits
    assert (conf["damage"], conf["hp_after"], conf["unknown"]) == (7, 33, ["damage"])
    assert (root["damage"], root["hp_before"], root["hp_after"], root["unknown"]) == (-2, 33, 35, ["damage"])
    # no read after the heal's page (the settled read failed): nothing says it was late, so no split
    _, hits = run([("Buoybell used Confusion!", _lileep(40)),
                   ("Foe Lileep absorbed nutrients with its roots!", _lileep(33))])
    assert (hits[0]["damage"], hits[0]["unknown"], hits[1]["damage"], hits[1]["unknown"]) == (7, [], None, ["hp"])


def test_unaffected_and_protect_lines():
    """ROM text: "<X> was unaffected." / "<X> is unaffected!" are no effect; "<X> protected itself!" is the miss
    message of a move Protect blocked (MOVE_RESULT_MISSED, B_MSG_PROTECTED)."""
    _, hits = run([("HOTWINGS used EMBER!", snap()), ("Wild WURMPLE was unaffected.", snap()),
                   ("HOTWINGS used TACKLE!", snap()), ("Wild WURMPLE protected itself!", snap())])
    assert hits[0]["effectiveness"] == "immune" and hits[0]["damage"] == 0
    assert hits[1]["missed"] is True and hits[1]["damage"] == 0 and "protected itself" in hits[1]["text"]


def test_berry_restored_health_closes_the_hit_before_the_heal():
    """Audit r4 #2: the ROM's berry line was not a residual, so the heal was taken off the hit (50 -> 32 said 18)."""
    def s(hp):
        return {"you": mon("Swellow", 40, 1, max_hp=60), "foe": mon("Makuhita", hp, 2, max_hp=60)}
    _, hits = run([("Swellow used Peck!", s(50)), ("Foe Makuhita's Sitrus Berry restored health!", s(20)),
                   ("What will Swellow do?", s(32))], settled=s(32))
    peck, berry = hits
    assert (peck["move"], peck["damage"], peck["hp_after"]) == ("Peck", 30, 20)
    assert (berry["source"], berry["target"], berry["damage"], berry["hp_before"], berry["hp_after"]) == (
        "item", "Foe Makuhita", -12, 20, 32)


def test_forced_switch_is_not_damage():
    """Audit r4 #3: Whirlwind dragged in another Pokémon at 10: 57 - 10 was logged as 47 damage."""
    before = {"you": mon("Sandpiper", 57, 1, max_hp=60), "foe": mon("Tropius", 40, 2, max_hp=60)}
    after = {"you": mon("Bollard", 10, 3, max_hp=30), "foe": before["foe"]}
    _, hits = run([("Foe Tropius used Whirlwind!", before), ("Bollard was dragged out!", after)], settled=after)
    h = hits[0]
    assert (h["move"], h["hp_before"], h["hp_after"], h["damage"], h["target_left"]) == (
        "Whirlwind", 57, None, None, True)
    assert "hp" in h["unknown"]


def test_attacker_switching_out_keeps_the_targets_damage():
    """U-turn / Volt Switch: the attacker's own seat changes; the target took the damage and did not leave."""
    before = snap()
    after = {"you": mon("SIDEKICK", 20, 3), "foe": mon("WURMPLE", 12, 2)}
    _, hits = run([("HOTWINGS used U-turn!", before), ("HOTWINGS went back to you!", after)], settled=after)
    h = hits[0]
    assert (h["target"], h["damage"], "target_left" in h) == ("WURMPLE", 8, False)


def test_absorb_ability_heal_is_not_an_item():
    """"X restored HP using its Water Absorb!" (an ability's text): source other, not item."""
    _, hits = run([("HOTWINGS used WATER GUN!", snap()), ("Wild WURMPLE restored HP using its Water Absorb!", snap()),
                   ("What will HOTWINGS do?", snap())], settled=snap(foe_hp=20))
    assert hits[1]["target"] == "Wild WURMPLE" and hits[1]["source"] == "other", hits


def test_confusion_self_hit_is_its_own_record_on_the_confused_battler():
    """Live: "It hurt itself in its confusion!" added the self-hit to the open hit (the move that confused)."""
    _, hits = run([("Wild WURMPLE used SUPERSONIC!", snap()), ("HOTWINGS became confused!", snap()),
                   ("HOTWINGS is confused!", snap()), ("It hurt itself in its confusion!", snap()),
                   ("Wild WURMPLE used TACKLE!", snap(you_hp=15))], settled=snap(you_hp=12))
    sup, conf, tackle = hits
    assert sup["move"] == "SUPERSONIC" and sup["damage"] is None
    assert (conf["source"], conf["side"], conf["target"], conf["damage"], conf["unknown"]) == (
        "confusion", "you", "HOTWINGS", 3, [])
    assert tackle["damage"] == 3
    # no "X is confused!" seen: the self-hit's battler is unknown, never guessed
    _, hits = run([("Wild WURMPLE used TACKLE!", snap()), ("It hurt itself in its confusion!", snap(you_hp=15))])
    assert hits[1]["source"] == "confusion" and hits[1]["target"] is None and set(hits[1]["unknown"]) >= {"side", "target"}


def test_leech_seed_sap_names_the_seeders_side_not_the_battler_on_its_seat():
    """Live run-live-checks e001177: the sap was side unknown; its KO must not name whoever holds our seat now."""
    ev, hits = run([("Wild WURMPLE's health is sapped by LEECH SEED!", snap(foe_hp=2)),
                    ("Wild WURMPLE fainted!", snap(foe_hp=0))])
    assert (hits[0]["side"], hits[0]["attacker"], hits[0]["target"]) == ("you", None, "Wild WURMPLE")
    assert ev[0]["type"] == "ko" and ev[0]["attacker"] is None and "attacker" in ev[0]["unknown"]


def test_item_line_by_a_trainer_named_like_a_battler_is_an_item_line():
    """A trainer whose name equals a nickname on the field: "WALLY used Potion!" is still an item line."""
    ev, hits = run([("WALLY used Potion!", snap(you="WALLY"))])
    assert hits == [] and ev == [{"type": "battle_item", "user": "WALLY", "item": "Potion", "turn": 1}]


def test_an_unnamed_confusion_self_hit_then_a_faint_is_that_battlers():
    """The "is confused!" page was missed: the faint that follows names the battler; the foe's move is not blamed."""
    ev, hits = run([("Wild WURMPLE used TACKLE!", snap(you_hp=5)), ("It hurt itself in its confusion!", snap(you_hp=3)),
                    ("HOTWINGS fainted!", snap(you_hp=0))])
    tackle, conf = hits
    assert tackle["damage"] == 2 and (conf["source"], conf["side"], conf["target"], conf["damage"]) == (
        "confusion", "you", "HOTWINGS", 3)
    assert ev[0]["hit"] is conf and "side" not in conf["unknown"] and "target" not in conf["unknown"]


def _pooch(you_hp, foe_hp, you_max=130, foe="Sandshrew", foe_max=54):
    return {"you": mon("Poochyena", you_hp, 1, max_hp=you_max), "foe": mon(foe, foe_hp, 2, max_hp=foe_max)}


def test_leech_seed_heals_its_seeder_on_its_own_record():
    """Live run-live-checks-3 e000667: the Oran Berry was logged -16 (real 10): the seeder's 6 from the sap was folded in."""
    _, hits = run([("Poochyena used Leech Seed!", _pooch(70, 54)), ("Wild Sandshrew was seeded!", _pooch(70, 54)),
                   ("Wild Sandshrew used Swift!", _pooch(70, 54)),
                   ("Poochyena's Oran Berry restored health!", _pooch(65, 54)), ("Sandshrew♂", _pooch(65, 54)),
                   ("Wild Sandshrew's health is sapped by LEECH SEED!", _pooch(81, 48))], settled=_pooch(81, 48))
    swift, berry, sap, heal = hits[1:]
    assert (swift["damage"], berry["source"], berry["damage"], berry["hp_after"]) == (5, "item", -10, 75)
    assert berry["item"] == "Oran Berry"                          # the player's hits name it (task 30 fault 11)
    assert (sap["side"], sap["target"], sap["source"], sap["damage"], sap["unknown"]) == (
        "you", "Wild Sandshrew", "leech_seed", 6, [])             # the drain is named too; the heal has heal: true
    assert "heal" not in sap
    assert (heal["source"], heal["heal"], heal["target"], heal["damage"], heal["hp_before"], heal["hp_after"],
            heal["unknown"]) == ("leech_seed", True, "Poochyena", -6, 75, 81, [])
    # turn 2: the foe's Magnitude was logged 16 (81 -> 65): the hit was 22, the heal 6
    _, hits = run([("Wild Sandshrew used Magnitude!", _pooch(81, 48)),
                   ("Wild Sandshrew's health is sapped by LEECH SEED!", _pooch(65, 42))], settled=_pooch(65, 42))
    mag, sap, heal = hits
    assert (mag["damage"], mag["hp_after"], heal["damage"], heal["hp_before"]) == (22, 59, -6, 59)


def test_leech_seed_heal_cap_unknown_at_full_hp():
    """The seeder ends at full HP: the heal may have been capped, so its amount is only an upper bound."""
    _, hits = run([("Wild Sandshrew used Swift!", _pooch(128, 54)),
                   ("Wild Sandshrew's health is sapped by LEECH SEED!", _pooch(130, 48))], settled=_pooch(130, 48))
    swift, _, heal = hits
    assert (heal["damage"], heal["hp_before"], heal["hp_after"], heal["unknown"]) == (-6, None, 130, ["heal_cap"])
    assert swift["damage"] is None and "hp" in swift["unknown"]      # its HP after is not known: never 128 -> 130


def test_binding_damage_names_its_side_and_move():
    """Live run-live-checks-3 e000492: "Poochyena is hurt by Sand Tomb!" was side unknown, attacker null."""
    def s(you):
        return _pooch(you, 51, you_max=54, foe="Trapinch", foe_max=51)
    _, hits = run([("Wild Trapinch used Sand Tomb!", s(54)), ("Poochyena was trapped by SAND TOMB!", s(33)),
                   ("Trapinch♀", s(33)), ("Poochyena is hurt by Sand Tomb!", s(33))], settled=s(27))
    tomb = hits[1]
    assert (tomb["side"], tomb["move"], tomb["source"], tomb["attacker"], tomb["target"], tomb["damage"],
            tomb["unknown"]) == ("foe", "Sand Tomb", "move", "Wild Trapinch", "Poochyena", 6, [])
    # the binding move's use was not seen (an earlier call, a restart): the attacker is unknown, the side is not
    _, hits = run([("Poochyena is hurt by Sand Tomb!", s(33))], settled=s(27))
    assert (hits[0]["side"], hits[0]["move"], hits[0]["attacker"], hits[0]["unknown"]) == (
        "foe", "Sand Tomb", None, ["attacker"])


def test_self_move_hits_no_one():
    """Live Brawly: "Foe Makuhita used Bulk Up!" was logged as a hit with target our Poochyena."""
    s = _pooch(130, 50, foe="Makuhita", foe_max=50)
    _, hits = run([("Foe Makuhita used Bulk Up!", s), ("Foe Makuhita's Attack rose!", s),
                   ("Foe Makuhita's Defense rose!", s), ("Poochyena used TACKLE!", s)], settled=s)
    assert [h["move"] for h in hits] == ["TACKLE"]
    # a self move that faints its user (Healing Wish) still names it as the cause
    ev, hits = run([("HOTWINGS used HEALING WISH!", snap()), ("HOTWINGS fainted!", snap(you_hp=0))],
                   effect=lambda m: "EFFECT_HEALING_WISH")
    assert ev[0]["self_kind"] == "sacrifice" and [h["source"] for h in hits] == ["self"]


def test_both_sides_seeded_never_fold_a_sap_into_a_hit():
    """Review probe: the first sap closed on the second sap's page (Swift logged 26, real 10). Each sap's page already
    shows its own change: Swift 10, our sap 16 (128 max), the foe's heal 16 (100 -> 116), the foe's sap 6, our heal 6."""
    def s(you, foe):
        return _pooch(you, foe, you_max=128, foe_max=54)
    _, hits = run([("Wild Sandshrew used Swift!", s(100, 30)),
                   ("Poochyena's health is sapped by LEECH SEED!", s(74, 46)),
                   ("Wild Sandshrew's health is sapped by LEECH SEED!", s(80, 40))], settled=s(80, 40))
    swift, sap1, heal1, sap2, heal2 = hits
    assert (swift["damage"], swift["hp_after"], swift["unknown"]) == (10, 90, [])
    assert (sap1["target"], sap1["damage"], sap1["hp_before"], sap1["hp_after"], sap1["unknown"]) == (
        "Poochyena", 16, 90, 74, [])
    assert (heal1["target"], heal1["damage"], heal1["hp_before"], heal1["hp_after"], heal1["unknown"]) == (
        "Sandshrew", -16, 30, 46, [])
    assert (sap2["damage"], sap2["hp_before"], sap2["hp_after"], sap2["unknown"]) == (6, 46, 40, [])
    assert (heal2["target"], heal2["damage"], heal2["hp_before"], heal2["hp_after"], heal2["unknown"]) == (
        "Poochyena", -6, 74, 80, [])


def test_two_users_of_one_binding_move_leave_the_binder_unknown():
    """Two battlers of one side used Sand Tomb: "is hurt by Sand Tomb!" names neither."""
    s = _pooch(54, 51, you_max=54, foe="Trapinch", foe_max=51)
    _, hits = run([("Wild Trapinch used Sand Tomb!", s), ("Wild Vibrava used Sand Tomb!", s),
                   ("Poochyena is hurt by Sand Tomb!", s)], settled=_pooch(48, 51, you_max=54, foe="Trapinch"))
    assert (hits[-1]["side"], hits[-1]["move"], hits[-1]["attacker"], hits[-1]["unknown"]) == (
        "foe", "Sand Tomb", None, ["attacker"])


def test_field_and_hazard_moves_have_no_target():
    """Rain Dance (the whole field, target 272) and Spikes (the opponents' field, 64) name no Pokémon as their target."""
    _, hits = run([("Wild WURMPLE used Rain Dance!", snap()), ("It started to rain!", snap()),
                   ("Wild WURMPLE used Spikes!", snap()), ("HOTWINGS used TACKLE!", snap())], settled=snap(foe_hp=15))
    assert [(h["move"], h["target"]) for h in hits] == [("TACKLE", "WURMPLE")]


def test_a_heal_blocked_seeder_gets_no_heal_invented():
    """Review probe: the seeder under Heal Block heals 0, but the log wrote -6 and took it out of Swift (16, real 10)."""
    def s(you, foe):
        return _pooch(you, foe)
    _, hits = run([("Wild Sandshrew used Heal Block!", s(110, 54)), ("Poochyena was prevented from healing!", s(110, 54)),
                   ("Wild Sandshrew used Swift!", s(110, 54)),
                   ("Wild Sandshrew's health is sapped by LEECH SEED!", s(100, 48))], settled=s(100, 48))
    swift, sap, heal = hits[1:]
    assert (sap["damage"], sap["unknown"]) == (6, [])
    assert (heal["damage"], heal["hp_before"], heal["unknown"]) == (None, None, ["damage"])
    assert swift["damage"] is None and "hp" in swift["unknown"]
    # the heal block wore off: the next sap heals again
    _, hits = run([("Poochyena was prevented from healing!", s(100, 48)), ("Poochyena's Heal Block wore off!", s(100, 48)),
                   ("Wild Sandshrew's health is sapped by LEECH SEED!", s(106, 42))], settled=s(106, 42))
    assert (hits[-1]["source"], hits[-1]["damage"], hits[-1]["unknown"]) == ("leech_seed", -6, [])


def test_a_heal_block_passed_by_baton_pass_stays_on_the_seat():
    """Review finding: Baton Pass passes Heal Block to the incoming battler, which then heals 0 from the sap."""
    def s(you_hp, foe_hp, you="Poochyena", pers=1):
        return {"you": mon(you, you_hp, pers, max_hp=130), "foe": mon("Sandshrew", foe_hp, 2, max_hp=54)}
    _, hits = run([("Wild Sandshrew used Heal Block!", s(110, 54)), ("Poochyena was prevented from healing!", s(110, 54)),
                   ("Poochyena used Baton Pass!", s(110, 54)), ("Go! Mightyena!", s(100, 54, "Mightyena", 3)),
                   ("Wild Sandshrew used Swift!", s(100, 54, "Mightyena", 3)),
                   ("Wild Sandshrew's health is sapped by LEECH SEED!", s(90, 48, "Mightyena", 3))],
                  settled=s(90, 48, "Mightyena", 3))
    swift, heal = hits[-3], hits[-1]
    assert (heal["source"], heal["damage"], heal["unknown"]) == ("leech_seed", None, ["damage"])
    assert swift["damage"] is None or swift["damage"] == 10


def test_a_late_first_sap_page_says_unknown():
    """The first sap's page already holds the second sap and its heal (the seeder's HP is the same on both pages): the
    hit before it read 4 for a real 10. Now both saps' seats say unknown, never a folded number."""
    def s(you, foe):
        return _pooch(you, foe, you_max=128, foe_max=54)
    _, hits = run([("Wild Sandshrew used Swift!", s(100, 30)),
                   ("Poochyena's health is sapped by LEECH SEED!", s(80, 40)),
                   ("Wild Sandshrew's health is sapped by LEECH SEED!", s(80, 40))], settled=s(80, 40))
    swift, sap1, heal1 = hits[:3]
    assert swift["damage"] is None and "hp" in swift["unknown"]
    assert (sap1["damage"], sap1["hp_before"], sap1["hp_after"]) == (None, None, None) and "hp" in sap1["unknown"]
    assert (heal1["damage"], heal1["hp_before"], heal1["hp_after"]) == (None, None, None)


def test_a_sap_that_faints_its_target_has_no_hp_before():
    """The drain can be smaller than 1/8 when it KOs: the nominal 6 is flagged and HP-before is not guessed."""
    ev, hits = run([("Wild Sandshrew's health is sapped by LEECH SEED!", _pooch(80, 0)),
                    ("Wild Sandshrew fainted!", _pooch(80, 0))])
    sap = hits[0]
    assert (sap["damage"], sap["hp_before"], sap["hp_after"], sap["unknown"]) == (6, None, 0, ["damage"])
    assert ev[0]["hit"] is sap and hits[1]["unknown"] == ["heal_cap"]


def test_bide_is_not_a_no_target_move():
    """Bide targets its user in the move table but hits the foe when it unleashes: its damage and its KO are its own."""
    ev, hits = run([("HOTWINGS used Bide!", snap(foe_hp=12)), ("HOTWINGS unleashed its energy!", snap(foe_hp=12)),
                    ("Wild WURMPLE fainted!", snap(foe_hp=0))], effect=lambda m: "EFFECT_BIDE" if m == "Bide" else None)
    assert (hits[0]["move"], hits[0]["target"], hits[0]["damage"]) == ("Bide", "WURMPLE", 12)
    assert ev[0]["type"] == "ko" and ev[0]["hit"]["move"] == "Bide"


def test_a_multi_hit_kos_effectiveness_printed_after_the_faint_is_the_moves():      # task 30 fault 4, item 143
    ev, hits = run([("HOTWINGS used DOUBLE KICK!", snap()), ("Wild WURMPLE fainted!", snap(foe_hp=0)),
                    ("It's super effective!", snap(foe_hp=0)), ("Hit 1 time(s)!", snap(foe_hp=0))])
    assert ev[0]["hit"]["effectiveness"] == "super" and hits[0]["effectiveness"] == "super"
    assert "multi_hit_split" in hits[0]["unknown"] and hits[0]["text"].endswith("Hit 1 time(s)!")
    # a residual the hit caused, between the faint and the pages, never takes them
    ev, hits = run([("HOTWINGS used DOUBLE KICK!", snap()), ("Wild WURMPLE fainted!", snap(you_hp=18, foe_hp=0)),
                    ("HOTWINGS was hurt by Wild WURMPLE's Rough Skin!", snap(you_hp=16, foe_hp=0)),
                    ("It's not very effective…", snap(you_hp=16, foe_hp=0)), ("Hit 1 time(s)!", snap(you_hp=16, foe_hp=0))])
    assert ev[0]["hit"]["effectiveness"] == "not_very"
    assert [(h["source"], h["effectiveness"]) for h in hits] == [("move", "not_very"), ("other", "normal")]
    # the next move's page is the next move's, a single hit's own pages stay its own
    _, hits = run([("HOTWINGS used EMBER!", snap()), ("It's super effective!", snap(foe_hp=5)),
                   ("Wild WURMPLE fainted!", snap(foe_hp=0)), ("Wild WURMPLE used TACKLE!", snap(foe_hp=0)),
                   ("It's not very effective…", snap(you_hp=15, foe_hp=0))])
    assert [h["effectiveness"] for h in hits] == ["super", "not_very"]


def test_a_delayed_hits_effectiveness_is_never_the_last_moves():      # review A1
    _, hits = run([("HOTWINGS used DOUBLE KICK!", snap()), ("Wild WURMPLE fainted!", snap(foe_hp=0)),
                   ("Wild ZUBAT took the Future Sight attack!", snap(foe_hp=0)),
                   ("It's super effective!", snap(foe_hp=0))])
    assert hits[0]["move"] == "DOUBLE KICK" and hits[0]["effectiveness"] == "normal"
    assert "super effective" not in hits[0]["text"]


def _the_wild(you_hp, foe_hp=15):
    return {"you": mon("Zephyr", you_hp, 1, "Hoppip", 27), "foe": mon("PIDGEY", foe_hp, 2, "Pidgey", 15)}


def test_the_wild_foes_hit_has_its_side_target_and_hp_and_is_the_faints_own():
    """Expansion 1.15's wild prefix ("The wild "), the pages of nuzmode-test-1 e000154."""
    ev, hits = run([("Go! Zephyr!", _the_wild(1)), ("The wild PIDGEY used PECK!", _the_wild(1)),
                    ("It's super effective!", _the_wild(0)), ("Zephyr fainted!", _the_wild(0))])
    assert len(hits) == 1 and hits[0] is ev[0]["hit"] and ev[0]["type"] == "faint"
    h = hits[0]
    assert (h["side"], h["target"], h["hp_before"], h["damage"], h["unknown"]) == ("foe", "Zephyr", 1, 1, [])


def test_a_ko_first_read_at_0_hp_never_says_0_was_the_hp_before():
    faint = ("Zephyr fainted!", _the_wild(0))
    t = HitTracker()
    t.alive([(1, 1)])                                       # the party as the call began
    h = t.feed(*faint)[0]["hit"]
    assert (h["hp_before"], h["damage"]) == (1, 1) and "damage" in h["unknown"]      # inferred, and said so
    h = HitTracker().feed(*faint)[0]["hit"]
    assert (h["hp_before"], h["damage"]) == (None, None) and "hp" in h["unknown"]
    # it moved after the hit, so the hit did not take its last HP, and what did was not read: neither record claims it
    ev, hits = run([("The wild PIDGEY used PECK!", _the_wild(1)), ("Zephyr used SPLASH!", _the_wild(0)), faint])
    assert (hits[0]["hp_after"], hits[0]["damage"], ev[0]["hit"]["hp_before"]) == (None, None, None)


def test_the_hp_before_a_late_ko_is_the_last_read_never_an_older_or_another_battles():
    def ko(t):
        t.feed("The wild PIDGEY used PECK!", _the_wild(0))
        return t.feed("Zephyr fainted!", _the_wild(0))[0]["hit"]
    t = HitTracker()
    t.alive([(1, 4)])
    t.alive([(1, 27), (3, 0), (None, 9)])                   # healed since; a fallen or unread member says nothing
    assert (ko(t)["hp_before"], t.take_hits()[0]["damage"]) == (27, 27)
    t = HitTracker()
    t.alive([(1, 4)])
    t.reset()                                               # another battle
    assert ko(t)["hp_before"] is None


def test_unread_faint_is_only_the_open_hit_that_left_ours_at_0():
    def lost(*pages):
        t = HitTracker()
        for page in pages:
            t.feed(*page)
        t.feed("You have no more Pokémon that can fight!", pages[-1][1])
        return t.unread_faint(), t.take_hits()
    peck = ("The wild PIDGEY used PECK!", _the_wild(9))
    assert lost(peck, ("It's super effective!", _the_wild(2)))[0] == []                     # it survived
    assert lost(peck, ("Zephyr fainted!", _the_wild(0)))[0] == []                           # its page was read
    other = {**_the_wild(0), "you": mon("Boreas", 0, 3)}
    assert lost(peck, ("It's super effective!", other))[0] == []                            # another one on the seat
    ev, hits = lost(("Zephyr was hurt by its poisoning!", _the_wild(2)), ("It's super effective!", _the_wild(0)))
    assert [(e["type"], e["basis"], e["hit"]["source"], e["attacker"]) for e in ev] == [("faint", "hp", "poison", None)]
    assert len(hits) == 1 and hits[0] is ev[0]["hit"] and hits[0]["damage"] == 2             # one record


def test_the_last_hit_keeps_its_ko_when_an_earlier_one_was_survived():
    """Tackle, then poison takes the last HP: only the poison's record is the KO, however late the pages were read."""
    pois = "HOTWINGS was hurt by its poison!"
    for late in (3, 0):
        ev, hits = run([("Wild WURMPLE used TACKLE!", snap(you_hp=15)), ("A critical hit!", snap(you_hp=3)),
                        (pois, snap(you_hp=late)), ("HOTWINGS fainted!", snap(you_hp=0))])
        tackle, last = hits
        assert (tackle["hp_before"], tackle["hp_after"], tackle["damage"]) == (15, 3, 12), late
        assert ev[0]["type"] == "faint" and ev[0]["hit"] is last and last["source"] == "poison"
        assert (last["hp_before"], last["hp_after"], last["damage"]) == (3, 0, 3), late


# -- effectiveness when its page was not read (instant text): the ROM chart's word is inferred, never stated as read --
SUPER, IMMUNE = "It's super effective!", "It doesn't affect Wild WURMPLE..."
UNREAD = [          # chart multiplier (None: it cannot tell), the foe's HP after (of 20), pages, effectiveness, marked
    (2, 5, [], "super", True), (0.25, 15, [], "not_very", True), (1, 15, [], "normal", False),
    (None, 15, [], None, True),
    (0, 20, [], None, True), (2, 20, [], None, True),                      # no damage seen: maybe an immunity
    (0.5, 5, [SUPER], "super", False), (0, 20, [IMMUNE], "immune", False),    # the page wins over the chart
    (2, 20, ["HOTWINGS's attack missed!"], "normal", False)]
POWER = {n: SimpleNamespace(target=0, secondary=[], power=p) for n, p in (("EMBER", 40), ("GROWL", 0))}


def judged(x, *pages, move="EMBER", settled=None):
    """HitTracker with a chart that knows only `move` on the foe's species (7): any other question raises."""
    def sp(s):
        return {"you": {**s["you"], "species_id": 8}, "foe": {**s["foe"], "species_id": 7}}
    t = HitTracker(lambda: settled and sp(settled), move_row=POWER.get, matchup=lambda m, sid: {(move, 7): x}[m, sid])
    ev = [e for text, s in ((f"HOTWINGS used {move}!", snap()), *pages) for e in t.feed(text, sp(s))]
    (h,) = t.take_hits()
    return h, ev


@pytest.mark.parametrize("x, hp, pages, want, marked", UNREAD)
def test_an_unread_effectiveness_is_marked_unless_neutral(x, hp, pages, want, marked):
    h, _ = judged(x, *((p, snap(foe_hp=hp)) for p in pages), settled=snap(foe_hp=hp))
    assert (h["effectiveness"], h["unknown"].count("effectiveness")) == (want, int(marked))


@pytest.mark.parametrize("x", (2, 0.5, None))
def test_an_effectiveness_page_read_after_the_faint_removes_the_mark(x):
    fell = ("Wild WURMPLE fainted!", snap(foe_hp=0))
    assert "effectiveness" in judged(x, fell)[0]["unknown"]
    h, ev = judged(x, fell, (SUPER, snap(foe_hp=0)))
    assert (h["effectiveness"], h["unknown"]) == ("super", []) and ev[0]["hit"] is h


def test_a_status_move_is_not_judged():
    assert "effectiveness" not in judged(2, move="GROWL", settled=snap())[0]["unknown"]


@pytest.mark.parametrize("move, page, foe_hp, want", [
    ("EMBER", None, 20, (None, None)), ("EMBER", "HOTWINGS's attack missed!", 20, (True, 0)),
    ("EMBER", "It doesn't affect Wild WURMPLE...", 20, (False, 0)), ("EMBER", None, 12, (False, 8)),
    ("EMBER", "A critical hit!", 20, (False, None))])
def test_a_hit_that_took_no_hp_is_unknown_unless_a_page_said_why(move, page, foe_hp, want):
    h, _ = judged(1, *([(page, snap(foe_hp=foe_hp))] if page else []), move=move, settled=snap(foe_hp=foe_hp))
    assert ((h["missed"], h["damage"]), "missed" in h["unknown"]) == (want, want[0] is None)


HEALED = "Wild WURMPLE's Sitrus Berry restored health!"


@pytest.mark.parametrize("pages, end, damage", [
    ([(HEALED, 8, "Sitrus Berry")], (13, None), 12),                 # the heal seen on its own: exact
    ([(HEALED, 13, None)], (13, None), None),                        # its page read after the heal: the net is 7
    ([(HEALED, 13, "Sitrus Berry")], (13, None), None),              # the same, the item not yet cleared
    ([], (13, None), None), ([], (20, None), None),                  # its page lost; a heal of the whole hit
    ([], (8, None), None),                                           # Knock Off, Cheri, Occa: nothing wrong is said
    ([], (8, "Sitrus Berry"), 12),                                   # not eaten
])
def test_a_healing_berrys_net_is_never_the_hits_damage(pages, end, damage):
    def s(hp, item):
        x = snap(foe_hp=hp)
        x["foe"]["item"] = item
        return x
    t = HitTracker(lambda: s(*end), move_row=POWER.get)
    t.feed("HOTWINGS used EMBER!", s(20, "Sitrus Berry"))
    for text, hp, item in pages:
        t.feed(text, s(hp, item))
    ember, *heal = t.take_hits()
    assert ember["damage"] == damage and ("hp" in ember["unknown"]) is (damage is None)
    assert [h["damage"] for h in heal] == ([-5] if damage and pages else [None] * len(pages))


# -- ours left its seat after the hit: its own HP is in our party ------------------------------------------------------
LEAVE_MOVES = {"Pursuit": SimpleNamespace(power=40, target=0, secondary=[]),
               "Whirlwind": SimpleNamespace(power=0, target=0, secondary=[])}


def _leave(row, *late, move="Pursuit", new_hp=40, **old):
    """OLD at 50/60 is hit and NEW takes its seat; `row` = OLD's party HP and item (or the lookup itself)."""
    foe = mon("WURMPLE", 50, 2, max_hp=80)
    on = {"you": mon("NEW", new_hp, 3, max_hp=80), "foe": foe}
    party = row if callable(row) else lambda p: {"personality": 1, "max_hp": 60, "item": None, **row} if p == 1 else None
    t = HitTracker(lambda: dict(late[-1][1] if late else on), move_row=LEAVE_MOVES.get, party=party)
    for text, s in ((f"Foe WURMPLE used {move}!", {"you": {**mon("OLD", 50, 1, max_hp=60), **old}, "foe": foe}),
                    ("Go! NEW!", on), *late):
        t.feed(text, s)
    return t.take_hits()


def _unread(_):
    raise OSError("bridge")


@pytest.mark.parametrize("row, kw, want", [
    ({"hp": 20}, {}, (30, 20)),
    ({"hp": 20, "item": "Sitrus Berry"}, {"item": "Sitrus Berry"}, (30, 20)),
    ({"hp": 32}, {"item": "Sitrus Berry"}, (None, None)),           # its berry is gone: the net of the hit and a heal
    ({"hp": 50}, {}, (None, 50)),                                   # no drop seen: never 0 damage
    ({"hp": 0}, {}, (None, None)),
    ({"hp": 40}, {"ability": "Regenerator"}, (None, None)),         # healed as it left
    ({"hp": 20}, {"move": "Whirlwind"}, (None, None)),
    (_unread, {}, (None, None)), (lambda _: None, {}, (None, None))])
def test_the_hit_on_ours_that_left_is_read_from_its_own_party_slot(row, kw, want):
    (h,) = _leave(row, **kw)
    assert (h["target"], h["hp_before"], h["damage"], h["hp_after"], h["target_left"]) == ("OLD", 50, *want, True)
    assert ("hp" in h["unknown"]) == (want[0] is None)


def test_a_foe_our_move_forced_out_has_no_hp_after():
    """Its personality is not in our party: null, never the next foe's HP."""
    after = {"you": mon("HOTWINGS", 18, 1), "foe": mon("ZUBAT", 9, 5)}
    t = HitTracker(lambda: after, move_row=LEAVE_MOVES.get, party=lambda p: {"personality": 1, "hp": 18, "item": None} if p == 1 else None)
    for text, s in (("HOTWINGS used Pursuit!", snap()), ("ZUBAT was dragged out!", after)):
        t.feed(text, s)
    (h,) = t.take_hits()
    assert (h["damage"], h["hp_after"], h["target_left"]) == (None, None, True) and "hp" in h["unknown"]


@pytest.mark.parametrize("new_hp, page, you, foe", [
    (40, "Foe WURMPLE's health is sapped by LEECH SEED!", 50, 40),      # the heal of our seat: said 10 damage, 40 after
    (20, "NEW is buffeted by the sandstorm!", 20, 50)])                 # page read late, NEW at OLD's HP: said 25
def test_a_residual_on_the_one_that_came_in_does_not_change_the_leavers_hit(new_hp, page, you, foe):
    h = _leave({"hp": 20}, (page, {"you": mon("NEW", you, 3, max_hp=80), "foe": mon("WURMPLE", foe, 2, max_hp=80)}),
               new_hp=new_hp)[0]
    assert (h["target"], h["damage"], h["hp_after"]) == ("OLD", 30, 20)


def test_the_leavers_damage_is_inferred_when_its_ability_is_unread():
    """It may have Regenerator: the HP its party slot holds can include that heal."""
    for ability, unknown in ((None, ["damage"]), ("Blaze", [])):
        (h,) = _leave({"hp": 20}, ability=ability)
        assert (h["damage"], h["hp_after"], h["unknown"]) == (30, 20, unknown)


def _newcomer_faints(*pages):
    """OLD (50/60, 20 in the party) leaves on a Pursuit, NEW (8/80) comes in and faints after `pages`."""
    foe, new = mon("WURMPLE", 50, 2, max_hp=80), lambda hp: mon("NEW", hp, 3, max_hp=80)      # noqa: E731
    t = HitTracker(None, move_row={**LEAVE_MOVES, "TACKLE": POWER["EMBER"]}.get,
                   party=lambda p: {"personality": 1, "hp": 20, "max_hp": 60, "item": None} if p == 1 else None)
    t.feed("Foe WURMPLE used Pursuit!", {"you": {**mon("OLD", 50, 1, max_hp=60), "ability": "Blaze"}, "foe": foe})
    for text in ("Go! NEW!", *pages):
        t.feed(text, {"you": new(8), "foe": foe})
    (ev,) = t.feed("NEW fainted!", {"you": new(0), "foe": foe})
    return ev, t.take_hits()


@pytest.mark.parametrize("page, source, move", [
    ("NEW is hurt by spikes!", "other", None), ("NEW is buffeted by the sandstorm!", "weather", None),
    ("Foe WURMPLE used TACKLE!", "move", "TACKLE")])
def test_the_newcomers_faint_is_its_own_record_and_the_leavers_hit_stays(page, source, move):
    ev, (pursuit, last) = _newcomer_faints(page)
    assert (pursuit["target"], pursuit["damage"], pursuit["hp_after"], pursuit["unknown"]) == ("OLD", 30, 20, [])
    assert ev["hit"] is last and ev["personality"] == 3
    assert (last["target"], last["source"], last["move"], last["damage"], last["hp_after"]) == ("NEW", source, move, 8, 0)


def test_a_newcomers_faint_with_its_cause_unread_is_not_the_leavers_hit():
    ev, hits = _newcomer_faints()
    assert ev["hit"]["target"] == "NEW" and ev["hit"]["move"] is None and "cause" in ev["hit"]["unknown"]
    assert (hits[0]["target"], hits[0]["damage"]) == ("OLD", 30)


# -- Future Sight / Doom Desire ---------------------------------------------------------------
LATE_USE = [("Wild WURMPLE used Future Sight!", snap()), ("Wild WURMPLE foresaw\nan attack!", snap())]
LATE_ROW = {**MOVES, "Future Sight": SimpleNamespace(target=0, secondary=[], power=120)}


def late(pages, settled=None):
    t = HitTracker(lambda: settled, lambda m: "EFFECT_FUTURE_SIGHT" if m == "Future Sight" else "EFFECT_HIT", move_row=LATE_ROW.get)
    ev = []
    for text, s in LATE_USE + pages:
        ev += t.feed(text, s)
    return ev, t.take_hits()


def test_the_use_of_future_sight_is_delayed_with_no_damage():
    _, (h,) = late([], snap())
    assert (h["result"], h["damage"], h["missed"], h["unknown"]) == ("delayed", 0, False, [])
    _, hits = run([("Wild WURMPLE used Future Sight!", snap()), ("But it failed!", snap())], snap(), lambda m: "EFFECT_FUTURE_SIGHT")
    assert hits[0]["result"] == "failed"


def test_a_future_sight_landing_is_its_own_hit_of_the_one_that_used_it():
    _, hits = late([("Wild WURMPLE used TACKLE!", snap()), ("HOTWINGS took the\nFuture Sight attack!", snap(you_hp=15)),
                    ("It's super effective!", snap(you_hp=4))], snap(you_hp=4))
    assert [(h["move"], h["attacker"], h["damage"], h["effectiveness"]) for h in hits] == [
        ("Future Sight", "Wild WURMPLE", 0, "normal"), ("TACKLE", "Wild WURMPLE", 3, "normal"),
        ("Future Sight", "Wild WURMPLE", 11, "super")]
    assert (hits[2]["side"], hits[2]["source"], hits[2]["target"], hits[2]["unknown"]) == ("foe", "move", "HOTWINGS", [])
    _, (h,) = run([("HOTWINGS took the\nFuture Sight attack!", snap()), ("A critical hit!", snap(you_hp=8))], snap(you_hp=8))
    assert h["attacker"] is None and h["unknown"] == ["attacker"] and h["crit"] is True      # its use was not seen


@pytest.mark.parametrize("page", ["But it failed!", "HOTWINGS avoided the attack!"])
def test_a_future_sight_landing_that_does_nothing_is_a_miss(page):
    _, hits = late([("HOTWINGS took the\nFuture Sight attack!", snap()), (page, snap())], snap())
    assert (hits[-1]["move"], hits[-1]["missed"], hits[-1]["damage"]) == ("Future Sight", True, 0)


@pytest.mark.parametrize("out, who", [("WURMPLE", "WURMPLE"), ("ZUBAT", None)])
def test_a_faint_to_a_future_sight_names_its_user_only_while_it_is_out(out, who):
    s = snap(you_hp=0, foe=out)
    ev, hits = late([("HOTWINGS took the\nFuture Sight attack!", snap(foe=out)), ("HOTWINGS fainted!", s)])
    assert ev[0]["type"] == "faint" and ev[0]["hit"] is hits[-1] and hits[-1]["attacker"] == "Wild WURMPLE"
    assert (ev[0]["attacker"] or {}).get("nickname") == who
