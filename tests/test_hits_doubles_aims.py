"""FieldHitTracker._aimed: a move record with no target from HP or text takes the order's pick (note 371; c6c9fb43)."""
from pipeline.battle.hits_doubles import FieldHitTracker
from tests.test_hits import MOVES
from tests.test_hits_doubles import field, mon

NAMES = ("GALE", "KNOT", "ZUBAT", "WURMPLE")


def run(pages, aims, turn=1, settled=None):
    t = FieldHitTracker(lambda: settled, lambda m: "EFFECT_HIT", move_row=MOVES.get)
    t.turn, t.aims = turn, dict(aims)
    for text, s in pages:
        t.feed(text, s)
    return t.take_hits()


def test_miss_redirected_from_a_fainted_pick_names_the_partner():
    """tides-05 e005007/e005013/e005017: Bullet Seed KOs foe_left Spinda, Undertow's Mud Shot aimed there misses."""
    s = {"left": mon("left", "SEABREEZE", 20, 0xA0), "right": mon("right", "UNDERTOW", 20, 0xA2),
         "foe_left": mon("foe_left", "SPINDA", 0, 0xD0), "foe_right": mon("foe_right", "SPINDA", 14, 0xD1)}
    h, = run([("Undertow used Mud Shot!", s), ("Undertow's attack missed!", s)], {"right": (1, "foe_left")})
    assert h["missed"] and h["target_pos"] == "foe_right" and h["target"] == "SPINDA"
    assert "target" not in h["unknown"]


def test_miss_on_a_living_pick_names_that_foe():
    s = field(names=NAMES)
    h, = run([("GALE used Tackle!", s), ("GALE's attack missed!", s)], {"left": (1, "foe_left")}, settled=s)
    assert h["missed"] and h["target_pos"] == "foe_left" and h["target"] == "ZUBAT"


def test_no_foe_alive_but_it_failed_leaves_the_target_unknown():
    s = field(fl=0, fr=0, names=NAMES)
    h, = run([("GALE used Tackle!", s), ("But it failed!", s)], {"left": (1, "foe_left")}, settled=s)
    assert not h["missed"] and h["target_pos"] is None and "target" in h["unknown"]


def test_an_aim_from_an_earlier_turn_is_not_used():
    s = field(names=NAMES)
    h, = run([("GALE used Tackle!", s), ("GALE's attack missed!", s)], {"left": (1, "foe_left")}, turn=2, settled=s)
    assert h["target_pos"] is None and "target" in h["unknown"]


def test_an_hp_drop_beats_the_aim():
    h, = run([("GALE used Tackle!", field(names=NAMES))], {"left": (1, "foe_left")},
             settled=field(fr=11, names=NAMES))
    assert (h["target_pos"], h["damage"]) == ("foe_right", 9)


def test_spread_and_self_moves_unchanged_by_an_aim():
    hits = run([("The opposing LOTAD used Surf!", field()), ("It's super effective!", field(left=8, right=14, fr=17))],
               {"foe_left": (1, "left"), "foe_right": (1, "left")}, settled=field(left=8, right=14, fr=17))
    assert {h["target_pos"]: h["damage"] for h in hits} == {"left": 12, "right": 6, "foe_right": 3}
    names = ("GALE", "KNOT", "MAKUHITA", "ZUBAT")
    assert run([("The opposing MAKUHITA used Bulk Up!", field(names=names)),
                ("The opposing MAKUHITA's Attack rose!", field(names=names))],
               {"foe_left": (1, "left")}, settled=field(names=names)) == []
