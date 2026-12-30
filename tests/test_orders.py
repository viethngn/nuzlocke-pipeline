import re
from types import SimpleNamespace as NS

import pytest

import pipeline.battle.conditions as conditions_mod   # FieldState.pair's RAM tier
from pipeline.battle.conditions import Conditions, Entry
from pipeline.battle.orders import Order, acting_battlers, check_orders, parse_orders
from pipeline.battle.seats import MOVE_TARGET as T
from pipeline.rom.tables import Move
from tests.test_preview_doubles import MOVES, TB, field_state, mon

MOVES.setdefault(106, Move(106, "Acupressure", 1, 2, 0, 0, 30, effect_name="EFFECT_ACUPRESSURE",
                         target=T["user"] | T["ally"]))
MOVES.setdefault(107, Move(107, "Haze", 1, 2, 0, 0, 30, effect_name="EFFECT_HAZE", target=T["all_battlers"]))
MOVES.setdefault(108, Move(108, "Curse", 8, 2, 0, 0, 10, effect_name="EFFECT_CURSE", target=T["selected"]))
MOVES.setdefault(109, Move(109, "Expanding Force", 14, 0, 80, 100, 10, effect_name="EFFECT_EXPANDING_FORCE",
                           target=T["selected"]))
ALL_SCREENS = {"picker", "show_targets", "show_field"}


def pmon(slot, name, hp=40, egg=False, species=3, pv=None):
    return NS(personality=slot if pv is None else pv, nickname=name, hp=hp, max_hp=40, is_egg=egg, species=species)


# party slot i holds personality i; left is personality 0, right is set to 1
def fs_(**kw):
    kw.setdefault("right", mon("Knot", pv=1))
    return field_state(**kw)


PARTY = [pmon(0, "Gale"), pmon(1, "Knot"), pmon(2, "Tide"), pmon(3, "Shell"), pmon(4, "Gull", hp=0),
         pmon(5, "Egg", egg=True)]


def check(orders, fs=None, *, party=PARTY, screens=ALL_SCREENS, dead=frozenset(), partner_slots=frozenset()):
    if isinstance(orders, dict):
        parsed, err = parse_orders(orders, (fs or fs_()).format)
        assert err is None, err
        orders = parsed
    return check_orders(orders, fs or fs_(), party, screens=set(screens), dead=set(dead),
                        partner_slots=set(partner_slots), tables=TB)


def o(*items):
    return {"orders": list(items)}


def mv(pos, slot, target=None):
    d = {"pos": pos, "move": slot}
    if target:
        d["target"] = target
    return d


def by_pos(refusals):
    return {r["pos"]: r for r in refusals}


# -- parse ---------------------------------------------------------------------------------------------------

def test_singles_form_in_double_refused():
    orders, err = parse_orders({"move": 0}, "double")
    assert orders is None and err[0] == "bad_action" and "orders" in err[1]


def test_orders_form_in_single_refused():
    orders, err = parse_orders(o(mv("left", 0, "foe_left")), "single")
    assert orders is None and err[0] == "bad_action" and "{'move'" in err[1]


def test_parse_builds_orders():
    orders, err = parse_orders(o(mv("left", 1, "foe_right"), {"pos": "right", "switch": 4},
                                 {"pos": "left", "item": "Potion", "target": 2}), "double")
    assert err is None
    assert orders == [Order("left", "move", 1, "foe_right", None, None, None),
                      Order("right", "switch", None, None, 4, None, None),
                      Order("left", "item", None, None, None, "Potion", 2)]


def test_order_needs_exactly_one_kind():
    for bad in ({"pos": "left"}, {"pos": "left", "move": 0, "switch": 2}, {"pos": "left", "move": 0, "x": 1},
                {"pos": "middle", "move": 0}, {"move": 0}, "left", {"pos": "left", "switch": 2, "target": "ally"}):
        orders, err = parse_orders(o(bad), "double")
        assert orders is None and err[0] == "bad_action", bad
    assert parse_orders({"orders": []}, "double")[1][0] == "bad_action"
    assert parse_orders({"orders": [], "move": 0}, "double")[1][0] == "bad_action"


def test_run_refused():
    orders, err = parse_orders(o({"pos": "left", "run": True}), "double")
    assert orders is None and err[0] == "illegal_action"


def test_move_slot_out_of_range():
    for bad in (4, -1, True, "0"):
        assert parse_orders(o(mv("left", bad)), "double")[1][0] == "illegal_action", bad


def test_bad_target_name():
    assert parse_orders(o(mv("left", 0, "foe_middle")), "double")[1][0] == "bad_action"


# -- who must be ordered -------------------------------------------------------------------------------------

def test_valid_turn_passes():
    assert check(o(mv("left", 0, "foe_left"), mv("right", 0, "foe_right"))) == []


def test_missing_order_for_acting_seat():
    r = check(o(mv("left", 0, "foe_left")))
    assert [x["pos"] for x in r] == ["right"] and r[0]["reason"] == "bad_action"


def test_two_orders_for_one_position():
    r = check(o(mv("left", 0, "foe_left"), mv("left", 0, "foe_right"), mv("right", 0, "foe_left")))
    assert [x["pos"] for x in r] == ["left"]


def test_order_for_foe_position_refused():
    r = check(o(mv("left", 0, "foe_left"), mv("right", 0, "foe_left"), mv("foe_left", 0, "foe_left")))
    assert [x["pos"] for x in r] == ["foe_left"]


def test_order_for_empty_position():
    fs = fs_(right=mon("Knot", hp=0, pv=1))
    assert acting_battlers(fs) == [0]
    r = check(o(mv("left", 0, "foe_left"), mv("right", 0, "foe_left")), fs)
    assert [x["pos"] for x in r] == ["right"] and "empty" in r[0]["hint"]
    assert check(o(mv("left", 0, "foe_left")), fs) == []


def test_order_for_partner_refused():
    fs = fs_(fmt="partner")
    assert acting_battlers(fs) == [0]
    r = check(o(mv("left", 0, "foe_left"), mv("right", 0, "foe_left")), fs)
    assert [x["pos"] for x in r] == ["right"] and "partner" in r[0]["hint"]
    assert check(o(mv("left", 0, "foe_left")), fs) == []


def test_locked_seat_order_refused():
    for key, val in (("recharge", True), ("multiple_turns", True), ("bide_turns", 2), ("uproar_turns", 3),
                     ("lock_confuse_turns", 2)):
        right = mon("Knot", pv=1)
        right.volatile = {key: val}
        fs = fs_(right=right)
        assert acting_battlers(fs) == [0], key
        r = check(o(mv("left", 0, "foe_left"), mv("right", 0, "foe_left")), fs)
        assert [x["pos"] for x in r] == ["right"] and "menu" in r[0]["hint"], key
        assert check(o(mv("left", 0, "foe_left")), fs) == [], key


# -- moves ---------------------------------------------------------------------------------------------------

def test_move_slot_empty():
    r = check(o(mv("left", 0, "foe_left"), mv("right", 1, "foe_left")))
    assert [x["pos"] for x in r] == ["right"] and "empty" in r[0]["hint"]


def test_zero_pp_refused():
    left = mon("Gale", (1, 5), pv=0)
    left.moves[0]["pp"] = 0
    r = check(o(mv("left", 0, "foe_left"), mv("right", 0, "foe_left")), fs_(left=left))
    assert [x["pos"] for x in r] == ["left"] and "0 PP" in r[0]["hint"]


def test_struggle_allowed_at_zero_pp():
    left = mon("Gale", (1, 5), pv=0)
    for m in left.moves:
        m["pp"] = 0
    fs = fs_(left=left)
    assert check(o(mv("left", 0), mv("right", 0, "foe_left")), fs) == []
    # Struggle opens no picker and its target is the game's pick: a named target is refused
    assert [x["pos"] for x in check(o(mv("left", 0, "foe_left"), mv("right", 0, "foe_left")), fs)] == ["left"]


def test_disabled_move_refused(monkeypatch):
    def cond(state):
        c = Conditions()
        if state.player.nickname == "Gale":
            c.vol["you"]["disable"] = Entry(turns=3, move="Tackle")
        return c
    monkeypatch.setattr(conditions_mod, "conditions_from_state", cond)
    r = check(o(mv("left", 0, "foe_left"), mv("right", 0, "foe_left")))
    assert [x["pos"] for x in r] == ["left"] and "Disabled" in r[0]["hint"]


def test_encore_other_move_refused(monkeypatch):
    def cond(state):
        c = Conditions()
        if state.player.nickname == "Gale":
            c.vol["you"]["encore"] = Entry(turns=3, move="Tackle")
        return c
    monkeypatch.setattr(conditions_mod, "conditions_from_state", cond)
    left = mon("Gale", (1, 5), pv=0)
    r = check(o(mv("left", 1, "foe_left"), mv("right", 0, "foe_left")), fs_(left=left))
    assert [x["pos"] for x in r] == ["left"] and "Encore" in r[0]["hint"]
    assert check(o(mv("left", 0, "foe_left"), mv("right", 0, "foe_left")), fs_(left=left)) == []


# -- targets -------------------------------------------------------------------------------------------------

def test_curse_by_non_ghost_takes_no_target():
    fs = fs_(left=mon("Gale", (1, 108), pv=0))          # the move data says selected; the game says user
    assert check(o(mv("left", 1), mv("right", 0, "foe_left")), fs) == []
    r = check(o(mv("left", 1, "foe_left"), mv("right", 0, "foe_left")), fs)
    assert [x["pos"] for x in r] == ["left"] and "no target picker" in r[0]["hint"]
    ghost = mon("Gale", (1, 108), pv=0)
    ghost.types = ["Ghost"]
    r = check(o(mv("left", 1), mv("right", 0, "foe_left")), fs_(left=ghost))
    assert [x["pos"] for x in r] == ["left"] and "give 'target'" in r[0]["hint"]


def test_expanding_force_unknown_terrain_refused():
    fs = fs_(left=mon("Gale", (1, 109), pv=0))           # field not read: picker or both foes is unknown
    fs.field = {**fs.field, "known": False}
    r = check(o(mv("left", 1, "foe_left"), mv("right", 0, "foe_left")), fs)
    assert [x["pos"] for x in r] == ["left"] and "Psychic Terrain" in r[0]["hint"]
    fs.field = {**fs.field, "known": True, "terrain": "psychic"}
    assert check(o(mv("left", 1), mv("right", 0, "foe_left")), fs) == []    # both foes: no picker


def test_target_required_when_picker_opens():
    r = check(o(mv("left", 0), mv("right", 0, "foe_left")))
    assert [x["pos"] for x in r] == ["left"] and "target" in r[0]["hint"]


def test_target_unreachable():
    # Tackle cannot target its user; Acupressure (user|ally) reaches only the user and the ally
    r = check(o(mv("left", 0, "self"), mv("right", 0, "foe_left")))
    assert [x["pos"] for x in r] == ["left"]
    fs = fs_(left=mon("Gale", (106,), pv=0))
    assert check(o(mv("left", 0, "ally"), mv("right", 0, "foe_left")), fs) == []
    r = check(o(mv("left", 0, "foe_left"), mv("right", 0, "foe_left")), fs)
    assert [x["pos"] for x in r] == ["left"]


def test_given_target_must_match_auto_target():
    fs = fs_(left=mon("Gale", (4,), pv=0))       # Swords Dance: no picker, hits the user
    assert check(o(mv("left", 0), mv("right", 0, "foe_left")), fs) == []
    assert check(o(mv("left", 0, "self"), mv("right", 0, "foe_left")), fs) == []
    r = check(o(mv("left", 0, "foe_left"), mv("right", 0, "foe_left")), fs)
    assert [x["pos"] for x in r] == ["left"]
    # one other battler alive: Tackle opens no picker and hits that foe
    fs = fs_(foe_left=mon("FoeA", hp=0), right=mon("Knot", hp=0, pv=1))
    assert check(o(mv("left", 0)), fs) == []
    assert check(o(mv("left", 0, "foe_right")), fs) == []
    # Rock Slide hits two: no single target to name
    fs = fs_(left=mon("Gale", (3,), pv=0))
    assert check(o(mv("left", 0), mv("right", 0, "foe_left")), fs) == []
    assert [x["pos"] for x in check(o(mv("left", 0, "foe_left"), mv("right", 0, "foe_left")), fs)] == ["left"]


def test_target_empty_position_refused():
    fs = fs_(foe_left=mon("FoeA", hp=0))
    r = check(o(mv("left", 0, "foe_left"), mv("right", 0, "foe_right")), fs)
    assert [x["pos"] for x in r] == ["left"] and "empty" in r[0]["hint"]


def test_spread_needs_discovered_screen():
    fs = fs_(left=mon("Gale", (3,), pv=0), right=mon("Knot", (107,), pv=1))   # Rock Slide, Haze
    r = by_pos(check(o(mv("left", 0), mv("right", 0)), fs, screens={"picker"}))
    assert r["left"]["reason"] == "not_discovered" and "show_targets" in r["left"]["hint"]
    assert r["right"]["reason"] == "not_discovered" and "show_field" in r["right"]["hint"]
    assert check(o(mv("left", 0), mv("right", 0)), fs, screens={"show_targets", "show_field"}) == []


def test_picker_needs_discovered_screen():
    r = check(o(mv("left", 0, "foe_left"), mv("right", 0, "foe_left")), screens=set())
    assert {x["reason"] for x in r} == {"not_discovered"} and len(r) == 2


# -- switches ------------------------------------------------------------------------------------------------

def test_switch_out_of_range_or_empty():
    for slot in (6, -1, True):
        r = check(o({"pos": "left", "switch": slot}, mv("right", 0, "foe_left")))
        assert [x["pos"] for x in r] == ["left"], slot
    r = check(o({"pos": "left", "switch": 3}, mv("right", 0, "foe_left")), party=PARTY[:3])
    assert [x["pos"] for x in r] == ["left"] and "empty" in r[0]["hint"]


def test_switch_to_fainted_or_egg():
    for slot in (4, 5):
        r = check(o({"pos": "left", "switch": slot}, mv("right", 0, "foe_left")))
        assert [x["pos"] for x in r] == ["left"], slot


def test_switch_to_dead_by_rules():
    r = check(o({"pos": "left", "switch": 2}, mv("right", 0, "foe_left")), dead={2})
    assert [x["pos"] for x in r] == ["left"] and r[0]["reason"] == "rule_blocked"


def test_two_switches_same_slot():
    r = check(o({"pos": "left", "switch": 2}, {"pos": "right", "switch": 2}))
    assert [x["pos"] for x in r] == ["right"]
    assert check(o({"pos": "left", "switch": 2}, {"pos": "right", "switch": 3})) == []


def test_switch_to_field_mon():
    for slot in (0, 1):
        r = check(o({"pos": "left", "switch": slot}, mv("right", 0, "foe_left")))
        assert [x["pos"] for x in r] == ["left"] and "field" in r[0]["hint"], slot


def test_a_pokemon_sharing_a_field_personality_is_refused_honestly():
    # Ninjask (species 3, personality 0) on the left; Shedinja (species 9) in slot 2 was born with its personality
    party = [PARTY[0], PARTY[1], pmon(2, "Husk", species=9, pv=0), PARTY[3]]
    r = check(o({"pos": "right", "switch": 2}, mv("left", 0, "foe_left")), party=party)
    assert [x["pos"] for x in r] == ["right"] and "shares its personality" in r[0]["hint"], r
    r = check(o({"pos": "right", "switch": 0}, mv("left", 0, "foe_left")), party=party)
    assert "already on the field" in r[0]["hint"]


def test_switch_to_partner_slot():
    fs = fs_(fmt="partner")
    r = check(o({"pos": "left", "switch": 3}), fs, partner_slots={3, 4, 5})
    assert [x["pos"] for x in r] == ["left"] and "partner" in r[0]["hint"]
    assert check(o({"pos": "left", "switch": 2}), fs, partner_slots={3, 4, 5}) == []


# -- items ---------------------------------------------------------------------------------------------------

def test_item_targets():
    ok = o({"pos": "left", "item": "Potion", "target": 2}, mv("right", 0, "foe_left"))
    assert check(ok) == []
    assert check(o({"pos": "left", "item": "X Attack"}, mv("right", 0, "foe_left"))) == []
    for slot, kw in ((4, {}), (5, {}), (2, {"dead": {2}}), (3, {"partner_slots": {3}}), (6, {}),
                     (3, {"party": PARTY[:3]})):
        r = check(o({"pos": "left", "item": "Potion", "target": slot}, mv("right", 0, "foe_left")), **kw)
        assert [x["pos"] for x in r] == ["left"], (slot, kw)


# -- the rules -----------------------------------------------------------------------------------------------

def test_dead_on_field_only_switch():
    dead = {1}                                   # right (party slot 1) fell, was healed, and is out again
    r = check(o(mv("left", 0, "foe_left"), mv("right", 0, "foe_left")), dead=dead)
    assert [x["pos"] for x in r] == ["right"] and r[0]["reason"] == "rule_blocked"
    r = check(o(mv("left", 0, "foe_left"), {"pos": "right", "item": "Potion", "target": 0}), dead=dead)
    assert [x["pos"] for x in r] == ["right"] and r[0]["reason"] == "rule_blocked"
    assert check(o(mv("left", 0, "foe_left"), {"pos": "right", "switch": 2}), dead=dead) == []


def test_dead_on_field_unread_slot_is_never_alive():
    fs = fs_()
    fs.party_slots[2] = None                     # right's party slot unread: matched by personality
    r = check(o(mv("left", 0, "foe_left"), mv("right", 0, "foe_left")), fs, dead={1})
    assert [x["pos"] for x in r] == ["right"] and r[0]["reason"] == "rule_blocked"


def test_dead_on_field_shared_personality_is_never_alive():
    # slot 3 is a dead Shedinja sharing right's personality; party_slots names the first match (slot 1)
    party = PARTY[:3] + [pmon(1, "Husk")] + PARTY[4:]
    r = check(o(mv("left", 0, "foe_left"), mv("right", 0, "foe_left")), party=party, dead={3})
    assert [x["pos"] for x in r] == ["right"] and r[0]["reason"] == "rule_blocked"


def test_all_refusals_listed():
    r = check(o(mv("left", 1, "foe_left"), {"pos": "right", "switch": 0}))
    assert [x["pos"] for x in r] == ["left", "right"]
    assert all(set(x) == {"pos", "reason", "hint"} for x in r)


BAD_FORMS = [{"move": 0}, {"orders": []}, {"orders": "left"}, {"orders": [{"pos": "left", "switch": 1}], "move": 0}]


@pytest.mark.parametrize("bad", BAD_FORMS)
def test_a_bad_form_beside_a_partner_shows_only_the_left_order(bad):
    orders, (reason, hint) = parse_orders(bad, "partner")
    assert orders is None and reason == "bad_action" and "'pos': 'left'" in hint and "'right'" not in hint
    assert "'pos': 'right'" in parse_orders(bad, "double")[1][1]            # an ordinary double still names both


@pytest.mark.xfail(strict=True, reason="product bug: _parse_one lists every position whatever the format")
@pytest.mark.parametrize("bad", [{"move": 0}, {"pos": "middle", "move": 0}])
def test_an_order_with_no_good_pos_beside_a_partner_does_not_offer_right(bad):
    hint = parse_orders(o(bad), "partner")[1][1].replace(repr(bad), "")
    assert not re.search(r"\bright\b", hint), hint
