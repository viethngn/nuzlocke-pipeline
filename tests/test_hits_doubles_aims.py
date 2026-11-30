"""FieldHitTracker._aimed: a move record with no target from HP or text takes the order's pick (note 371; c6c9fb43)."""
from types import SimpleNamespace as NS

import pytest

from pipeline.battle.hits_doubles import FieldHitTracker
from pipeline.battle.orders import Order
from tests.test_doubles_entry import call, mk, picker_a, seat
from tests.test_hits import MOVES
from tests.test_hits_doubles import field, mon

NAMES = ("GALE", "KNOT", "ZUBAT", "WURMPLE")


def run(pages, aims, turn=1, settled=None, effect=lambda m: "EFFECT_HIT", move_row=MOVES.get):
    t = FieldHitTracker(lambda: settled, effect, move_row=move_row)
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


# -- 93818ec2: no stale aim or redirected pick names a miss ---------------------------------------------------------

def test_a_failed_pick_then_a_no_picker_retry_leaves_no_aim():
    """The picker fails off the ring (aim set), the seat is back on its action menu, Rock Slide (no picker) is taken."""
    f, a = mk(seat(0, on_move=lambda f: "show" if f.vals["move"] == 1 else picker_a(f), ring=(1, 2)))
    a.conditions.turn = 1
    r = a._enter_move(call(), Order("left", "move", move=0, target="foe_right"), 0, a._field())
    assert r is not None and r[0] == "menu_desync" and a.field_hits.aims == {"left": (1, "foe_right")}, r
    f._enter("act")                                     # the seat backed out to its action menu
    assert a._enter_move(call(), Order("left", "move", move=1), 0, a._field()) is None
    assert "left" not in a.field_hits.aims
    s = field(names=NAMES)
    h, = run([("GALE used Tackle!", s), ("GALE's attack missed!", s)], a.field_hits.aims, settled=s)
    assert h["target_pos"] is None and "target" in h["unknown"]


FOLLOW = lambda m: "EFFECT_FOLLOW_ME" if m == "Spotlight" else "EFFECT_HIT"     # noqa: E731 - by effect only


@pytest.mark.parametrize("move", ["Spotlight", "Follow Me", "Rage Powder"])
def test_follow_me_this_turn_leaves_a_picked_miss_unknown(move):
    s = field(names=NAMES)
    h = run([(f"The opposing WURMPLE used {move}!", s), ("GALE used Tackle!", s), ("GALE's attack missed!", s)],
            {"left": (1, "foe_left")}, settled=s, effect=FOLLOW)[-1]
    assert h["attacker"] == "GALE" and h["missed"] and h["target_pos"] is None and "target" in h["unknown"]


def test_follow_me_on_an_earlier_turn_does_not_block_the_pick():
    s = field(names=NAMES)
    t = FieldHitTracker(lambda: s, FOLLOW, move_row=MOVES.get)
    t.turn, t.aims = 1, {"right": (2, "foe_left")}
    t.feed("The opposing WURMPLE used Follow Me!", s)
    t.turn = 2
    t.feed("KNOT used Tackle!", s)
    t.feed("KNOT's attack missed!", s)
    h = t.take_hits()[-1]
    assert h["attacker"] == "KNOT" and h["missed"]
    assert h["target_pos"] == "foe_left"


# the ROM's move type, read as `_move_row(name).type` (a TYPE_NAMES id): 14 Electric, 12 Water, 1 Normal
TYPED = {"Thunder Shock": NS(type=14, target=0, secondary=[]), "Water Gun": NS(type=12, target=0, secondary=[]),
         "Tackle": NS(type=1, target=0, secondary=[])}.get


@pytest.mark.parametrize("move,ability", [("Thunder Shock", "Lightning Rod"), ("Water Gun", "Storm Drain"),
                                          ("Thunder Shock", "LIGHTNINGROD"), ("Water Gun", "stormdrain")])
def test_a_rod_ability_elsewhere_leaves_a_typed_miss_unknown(move, ability):
    s = field(names=NAMES)
    s["right"] = {**s["right"], "ability": ability}      # the ally can draw it too
    h, = run([(f"GALE used {move}!", s), ("GALE's attack missed!", s)], {"left": (1, "foe_left")}, settled=s,
             move_row=TYPED)
    assert h["target_pos"] is None and "target" in h["unknown"]


@pytest.mark.parametrize("move,ability", [("Tackle", "Lightning Rod"), ("Water Gun", "Lightning Rod"),
                                          ("Thunder Shock", "Storm Drain")])
def test_a_rod_for_another_type_keeps_the_pick(move, ability):
    s = field(names=NAMES)
    s["foe_right"] = {**s["foe_right"], "ability": ability}
    h, = run([(f"GALE used {move}!", s), ("GALE's attack missed!", s)], {"left": (1, "foe_left")}, settled=s,
             move_row=TYPED)
    assert h["target_pos"] == "foe_left" and "target" not in h["unknown"]


def test_the_attackers_own_rod_keeps_the_pick():
    s = field(names=NAMES)
    s["left"] = {**s["left"], "ability": "Lightning Rod"}
    h, = run([("GALE used Thunder Shock!", s), ("GALE's attack missed!", s)], {"left": (1, "foe_left")}, settled=s,
             move_row=TYPED)
    assert h["target_pos"] == "foe_left"


def test_no_redirect_fainted_pick_still_goes_to_the_partner():
    s = field(fl=0, names=NAMES)
    h, = run([("GALE used Thunder Shock!", s), ("GALE's attack missed!", s)], {"left": (1, "foe_left")}, settled=s,
             move_row=TYPED, effect=FOLLOW)
    assert h["target_pos"] == "foe_right" and h["target"] == "WURMPLE"


def test_a_named_or_hp_dropping_hit_is_unchanged_by_a_redirect():
    s = field(names=NAMES)
    s["foe_right"] = {**s["foe_right"], "ability": "Lightning Rod"}
    h, = run([("GALE used Thunder Shock!", s), ("The opposing ZUBAT avoided the attack!", s)],
             {"left": (1, "foe_right")}, settled=s, move_row=TYPED)
    assert h["target_pos"] == "foe_left" and "target" not in h["unknown"]
    after = {**s, "foe_right": {**s["foe_right"], "hp": 12}}
    h, = run([("The opposing ZUBAT used Follow Me!", s), ("GALE used Thunder Shock!", s)],
             {"left": (1, "foe_left")}, settled=after, move_row=TYPED)[-1:]
    assert (h["target_pos"], h["damage"]) == ("foe_right", 8)
