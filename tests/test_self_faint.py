"""A faint caused by the fainted Pokémon's own move (Memento, Explosion, recoil, crash) names that move (item 83)."""
import json

from pipeline.battle.hits import HitTracker
from pipeline.battle.hits_doubles import FieldHitTracker
from pipeline.run.check_log import check_log
from tests.test_hits import snap
from tests.test_hits_doubles import mon

EFFECTS = {"Memento": "EFFECT_MEMENTO", "EXPLOSION": "EFFECT_EXPLOSION", "TACKLE": "EFFECT_HIT",
           "DOUBLE-EDGE": "EFFECT_HIT", "HIGH JUMP KICK": "EFFECT_RECOIL_IF_MISS", "Tackle": "EFFECT_HIT"}


def run(tracker, pages, settled=None):
    t = tracker(lambda: settled, effect=EFFECTS.get)
    ev = []
    for text, s in pages:
        ev += t.feed(text, s)
    return ev, t.take_hits()


def drift(right):
    """The test run's field at e000050 (run-doubles-test): Driftwood the Zigzagoon on the right."""
    return {"left": mon("left", "Barnacle", 29, 968843449, species="Shroomish"),
            "foe_left": mon("foe_left", "Seedot", 13, 0xB0), "right": mon("right", "Driftwood", right, 863685821,
                                                                            species="Zigzagoon"),
            "foe_right": mon("foe_right", "Lotad", 14, 0xB2)}


def test_memento_in_doubles_replayed_from_the_log():
    # e000050's text, page by page: Memento sets the user's HP to 0 and the user faints
    ev, hits = run(FieldHitTracker, [("Driftwood used Memento!", drift(28)),
                                     ("Foe Lotad's Attack harshly fell!", drift(0)),
                                     ("Foe Lotad's Sp. Atk harshly fell!", drift(0)), ("Driftwood fainted!", drift(0))])
    f = ev[0]
    assert f["type"] == "faint" and f["self"] is True and f["self_kind"] == "sacrifice"
    h = f["hit"]
    assert (h["source"], h["move"], h["attacker"], h["side"], h["attacker_pos"], h["target_pos"]) == \
        ("self", "Memento", "Driftwood", "you", "right", "right")
    assert (h["hp_before"], h["hp_after"], h["damage"]) == (28, 0, 28) and "cause" not in h["unknown"]
    assert f["attacker"]["personality"] == f["target"]["personality"] == 863685821 and f["unknown"] == []
    assert hits[-1] is h


def test_explosion_in_a_single_battle():
    ev, _ = run(HitTracker, [("HOTWINGS used EXPLOSION!", snap(you_hp=18, foe_hp=20)),
                             ("Wild WURMPLE fainted!", snap(you_hp=0, foe_hp=0)),
                             ("HOTWINGS fainted!", snap(you_hp=0, foe_hp=0))])
    assert ev[0]["type"] == "ko" and ev[0]["hit"]["move"] == "EXPLOSION"     # the foe's KO is unchanged
    f = ev[1]
    assert f["type"] == "faint" and f["self"] is True and f["self_kind"] == "sacrifice"
    assert (f["hit"]["source"], f["hit"]["move"], f["hit"]["attacker"], f["hit"]["target"]) == \
        ("self", "EXPLOSION", "HOTWINGS", "HOTWINGS")
    assert f["hit"]["damage"] == 18 and f["attacker"]["personality"] == f["target"]["personality"] == 1


def test_recoil_faint_names_the_move():
    ev, _ = run(HitTracker, [("HOTWINGS used DOUBLE-EDGE!", snap(you_hp=4, foe_hp=20)),
                             ("HOTWINGS is hit with recoil!", snap(you_hp=4, foe_hp=8)),
                             ("HOTWINGS fainted!", snap(you_hp=0, foe_hp=8))])
    f = ev[0]
    assert f["self"] is True and f["self_kind"] == "recoil" and f["hit"]["source"] == "recoil"
    assert (f["hit"]["move"], f["hit"]["attacker"], f["hit"]["damage"]) == ("DOUBLE-EDGE", "HOTWINGS", 4)
    assert f["attacker"]["personality"] == 1


def test_crash_faint_from_a_missed_high_jump_kick():
    ev, _ = run(HitTracker, [("HOTWINGS used HIGH JUMP KICK!", snap(you_hp=5)),
                             ("Wild WURMPLE avoided the attack!", snap(you_hp=5)),
                             ("HOTWINGS kept going and crashed!", snap(you_hp=0)),
                             ("HOTWINGS fainted!", snap(you_hp=0))])
    f = ev[0]
    assert f["self"] is True and f["self_kind"] == "crash" and f["hit"]["move"] == "HIGH JUMP KICK"


def test_hit_after_its_own_move_keeps_the_hit():
    ev, _ = run(HitTracker, [("HOTWINGS used EXPLOSION!", snap(you_hp=18, foe_hp=20)),
                             ("Wild WURMPLE used TACKLE!", snap(you_hp=18, foe_hp=20)),
                             ("HOTWINGS fainted!", snap(you_hp=0, foe_hp=20))])
    assert "self" not in ev[0] and ev[0]["hit"]["move"] == "TACKLE" and ev[0]["hit"]["side"] == "foe"


def test_unexplained_faint_stays_unknown():
    # a plain move whose user faints with no recoil/crash text and no sacrifice effect: no guess
    ev, _ = run(HitTracker, [("HOTWINGS used TACKLE!", snap(you_hp=3)), ("HOTWINGS fainted!", snap(you_hp=0))])
    assert "self" not in ev[0] and "cause" in ev[0]["hit"]["unknown"] and ev[0]["hit"]["move"] is None
    ev, _ = run(FieldHitTracker, [("Driftwood used Tackle!", drift(3)), ("Driftwood fainted!", drift(0))])
    assert "self" not in ev[0] and "cause" in ev[0]["hit"]["unknown"] and ev[0]["hit"]["move"] is None


def _log(tmp_path, faint_data):
    rows = [{"id": "e1", "type": "battle_start", "data": {}, "shot": None},
            {"id": "e2", "type": "turn", "data": {"text": "x fainted!", "hits": [faint_data["hit"]]}},
            {"id": "e3", "type": "faint", "data": {**faint_data, "battle_kind": "wild"}},
            {"id": "e4", "type": "death", "data": {"personality": faint_data["personality"], "cause_event": "e3"}}]
    (tmp_path / "events.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    return [g["kind"] for g in check_log(tmp_path)]


def test_check_log_tells_a_self_faint_but_not_an_unknown_one(tmp_path):
    ev, _ = run(FieldHitTracker, [("Driftwood used Memento!", drift(28)), ("Driftwood fainted!", drift(0))])
    assert "moment_unattributed" not in _log(tmp_path, {k: v for k, v in ev[0].items() if k != "type"})
    ev, _ = run(FieldHitTracker, [("Driftwood used Tackle!", drift(3)), ("Driftwood fainted!", drift(0))])
    assert "moment_unattributed" in _log(tmp_path, {k: v for k, v in ev[0].items() if k != "type"})


def test_a_fatal_recoil_or_poison_first_read_at_0_hp_counts_from_the_last_read():
    """1.15.2 writes the HP before it prints the recoil line: every fatal recoil reads 0 on its own page."""
    for line in ("HOTWINGS is hit with recoil!", "HOTWINGS was hurt by its poisoning!"):
        ev, hits = run(HitTracker, [("HOTWINGS used DOUBLE-EDGE!", snap(you_hp=4)), (line, snap(you_hp=0, foe_hp=8)),
                                    ("HOTWINGS fainted!", snap(you_hp=0, foe_hp=8))])
        h = ev[0]["hit"]
        assert (h["hp_before"], h["damage"], h["unknown"]) == (4, 4, ["damage"]) and hits[0]["damage"] == 12, line
        ev, _ = run(HitTracker, [(line, snap(you_hp=0)), ("HOTWINGS fainted!", snap(you_hp=0))])
        assert (ev[0]["hit"]["hp_before"], ev[0]["hit"]["damage"]) == (None, None), line      # never read alive
        ev, _ = run(FieldHitTracker, [("Driftwood used DOUBLE-EDGE!", drift(4)),
                                      (line.replace("HOTWINGS", "Driftwood"), drift(0)), ("Driftwood fainted!", drift(0))])
        h = ev[0]["hit"]
        assert (h["hp_before"], h["damage"], h["unknown"]) == (4, 4, ["damage"]), line


def test_a_self_ko_first_read_at_0_hp_counts_from_the_last_read():
    ev, _ = run(HitTracker, [("Go! HOTWINGS!", snap(you_hp=18)), ("HOTWINGS used EXPLOSION!", snap(you_hp=0)),
                             ("HOTWINGS fainted!", snap(you_hp=0))])
    h = ev[0]["hit"]
    assert ev[0]["self_kind"] == "sacrifice" and (h["hp_before"], h["damage"], h["unknown"]) == (18, 18, ["damage"])
    ev, _ = run(FieldHitTracker, [("Go! Driftwood!", drift(28)), ("Driftwood used Memento!", drift(0)),
                                  ("Driftwood fainted!", drift(0))])
    h = ev[0]["hit"]
    assert ev[0]["self_kind"] == "sacrifice" and (h["hp_before"], h["damage"], h["unknown"]) == (28, 28, ["damage"])


def test_a_ko_in_doubles_first_read_at_0_hp_keeps_its_move_and_attacker():
    ev, hits = run(FieldHitTracker, [("Go! Driftwood!", drift(5)), ("Foe Lotad used Tackle!", drift(0)),
                                     ("Driftwood fainted!", drift(0))])
    h = ev[0]["hit"]
    assert (h["move"], h["attacker_pos"], h["target_pos"], h["hp_before"], h["damage"], h["unknown"]) == \
        ("Tackle", "foe_right", "right", 5, 5, ["damage"])
    assert ev[0]["attacker"]["nickname"] == "Lotad" and len(hits) == 1 and hits[0] is h


def test_the_unread_faint_of_a_self_ko_or_of_a_hit_an_earlier_call_closed():
    lost = ("You have no more Pokémon that can fight!", snap(you_hp=0))
    t = HitTracker(effect=EFFECTS.get)
    t.feed("HOTWINGS used EXPLOSION!", snap(you_hp=18))
    t.feed(*lost)
    (e,) = t.unread_faint()
    assert (e["type"], e["basis"], e["self_kind"], e["hit"]["move"], e["hit"]["damage"]) == \
        ("faint", "hp", "sacrifice", "EXPLOSION", 18)
    assert t.unread_faint() == []                            # logged once
    t = HitTracker(effect=EFFECTS.get)
    t.feed("Wild WURMPLE used TACKLE!", snap(you_hp=3))
    t.take_hits()                                            # the call ended here
    t.feed(*lost)
    (e,) = t.unread_faint()
    assert (e["hit"]["move"], e["hit"]["damage"], e["attacker"]["nickname"]) == ("TACKLE", 3, "WURMPLE")
    t = HitTracker(effect=EFFECTS.get)                       # its page was read in the earlier call
    t.feed("Wild WURMPLE used TACKLE!", snap(you_hp=3))
    t.feed("HOTWINGS fainted!", snap(you_hp=0))
    t.take_hits()
    t.feed(*lost)
    assert t.unread_faint() == []
    t = HitTracker(effect=EFFECTS.get)                       # nothing read can be the cause: no guess
    t.feed("HOTWINGS used TACKLE!", snap(you_hp=3))
    t.feed(*lost)
    assert t.unread_faint() == []


def test_a_foes_hit_never_takes_the_drop_of_our_later_self_ko():
    """nuzmode-test-2 e000218: the EXPLOSION page was read at 0 HP, so Tackle was logged as the KO."""
    def boom(*between):
        ev, hits = run(HitTracker, [("Wild WURMPLE used TACKLE!", snap(you_hp=15)), *between,
                                    ("HOTWINGS used EXPLOSION!", snap(you_hp=0)), ("HOTWINGS fainted!", snap(you_hp=0))])
        assert ev[0]["self_kind"] == "sacrifice" and hits[0]["move"] == "TACKLE"
        return [(h["hp_before"], h["hp_after"], h["damage"], h["unknown"]) for h in (hits[0], ev[0]["hit"])]
    unsplit = [(15, None, None, ["hp"]), (None, 0, None, ["hp"])]
    assert boom() == unsplit
    assert boom(("It's not very effective…", snap(you_hp=15))) == unsplit                # read before the drop
    assert boom(("It's not very effective…", snap(you_hp=12))) == [
        (15, 12, 3, ["damage"]), (12, 0, 12, ["damage"])]                                # a page between split them
    assert boom(("HOTWINGS avoided the attack!", snap(you_hp=15))) == [(15, 15, 0, []), (15, 0, 15, ["damage"])]
    ev, _ = run(HitTracker, [("HOTWINGS used EXPLOSION!", snap(you_hp=15)), ("HOTWINGS fainted!", snap(you_hp=0))])
    assert (ev[0]["hit"]["hp_before"], ev[0]["hit"]["damage"], ev[0]["hit"]["unknown"]) == (15, 15, [])
    ev, hits = run(FieldHitTracker, [("Foe Lotad used Tackle!", drift(15)), ("Driftwood used Memento!", drift(0)),
                                     ("Driftwood fainted!", drift(0))])
    assert (hits[0]["hp_after"], hits[0]["damage"], ev[0]["hit"]["hp_before"]) == (None, None, None)


def test_a_hit_that_may_hold_a_later_recoils_drop_is_inferred():
    pages = [("Wild WURMPLE used TACKLE!", snap(you_hp=15)), ("HOTWINGS used DOUBLE-EDGE!", snap(you_hp=8))]
    _, hits = run(HitTracker, [*pages, ("HOTWINGS is hit with recoil!", snap(you_hp=8, foe_hp=9)),
                               ("Go!", snap(you_hp=8, foe_hp=9))])
    assert (hits[0]["damage"], hits[0]["unknown"]) == (7, ["damage"]) and hits[2]["damage"] is None
    _, hits = run(HitTracker, [*pages, ("HOTWINGS is hit with recoil!", snap(you_hp=5, foe_hp=9)),
                               ("Go!", snap(you_hp=5, foe_hp=9))])
    assert (hits[0]["damage"], hits[0]["unknown"]) == (7, [])
