"""Task 11: the doubles seat primitives (enter one order, back out) on the four-battler fake.

The rule under test: A or B only after RAM shows the expected screen, the expected seat and the expected cursor.
"""
from dataclasses import replace
from types import SimpleNamespace as NS

from pipeline.battle.actor import BattleActor, Call
from pipeline.battle.orders import Order
from pipeline.battle.seats import MOVE_TARGET as T
from pipeline.rom.tables import Move
from tests.helpers.fake_battle import FakeBattle, FakeTables, bmon, make_profile
from tests.test_preview import SPECIES
from tests.test_preview_doubles import MOVES

MOVES.setdefault(107, Move(107, "Haze", 1, 2, 0, 0, 30, effect_name="EFFECT_HAZE", target=T["all_battlers"]))
KNOWN = ("over", "battle", "party", "bag")
PARTY = [dict(nickname="GALE", species=3, moves=(1, 3, 4, 0), pp=(10, 10, 10, 0), hp=18, max_hp=20, level=5,
              personality=0xA0),
         dict(nickname="KNOT", species=3, moves=(1, 0, 0, 0), pp=(10, 0, 0, 0), hp=18, max_hp=20, level=5,
              personality=0xA2),
         dict(nickname="TIDE", species=3, moves=(1, 0, 0, 0), pp=(10, 0, 0, 0), hp=15, max_hp=20, level=5,
              personality=0xA4)]
CUR = {0: ("act", "move"), 2: ("act2", "move2")}


class Tables(FakeTables):
    def species(self, i): return SPECIES[3]
    def move(self, i): return MOVES[i]
    def ability(self, i): return NS(name="")


def mon(name, pv, moves=(1, 0, 0, 0)):
    return bmon(3, moves=moves, pp=tuple(10 if m else 0 for m in moves), name=name, types=(1, 1, 10),
                personality=pv)


def seat(b, on_move=None, ring=(1, 3, 2), **extra):
    """One seat's screens: action menu -> move menu -> picker / show screen -> `next` (the next seat, busy)."""
    ac, mc = CUR[b]

    def from_move(f):
        return (on_move or (lambda f: "next"))(f)
    n = {"act": {"ctrls": {b: "act"}, "text": "What will\nX do?", "cursor": {"name": ac, "kind": "grid"},
                 "on": {"A": lambda f: {0: "move", 1: "bag", 2: "pm"}.get(f.vals[ac]), "B": "act"}},
         "move": {"ctrls": {b: "move"}, "cursor": {"name": mc, "kind": "grid"}, "on": {"A": from_move, "B": "act"}},
         "tgt": {"ctrls": {b: "tgt"}, "cursor": {"name": "tgt", "kind": "battler", "ring": list(ring)},
                 "set": {"tgt": ring[0]}, "on": {"A": "next", "B": "move"}},
         "show": {"ctrls": {b: "show"}, "on": {"A": "next", "B": "move"}},
         "showf": {"ctrls": {b: "showf"}, "on": {"A": "next", "B": "move"}},
         "next": {"ctrls": {2: "act"} if b == 0 else {}, "text": "What will\nKNOT do?" if b == 0 else ""},
         "over": {"cb2": "over"}}
    n.update(extra)
    return n


def mk(nodes, start="act", *, ally=True, foe2=True, vals=None, items=None, show=True):
    f = FakeBattle(nodes, start, trainer=True, double=True, party=[dict(p) for p in PARTY],
                   player=mon("Gale", 0xA0, (1, 3, 4, 107)), foe=mon("FoeA", 0xB0),
                   ally=mon("Knot", 0xA2) if ally else None, foe2=mon("FoeB", 0xB2) if foe2 else None,
                   vals=vals, items=items)
    p = make_profile(KNOWN, doubles=True, show=show, party_menu=True, bag=True, items=True)
    return f, BattleActor(f, p, Tables(), reader=f.reader)


def call():
    return Call(goal={"type": "test"})


def picker_a(f):
    return "tgt"


# -- enter a move ----------------------------------------------------------------------------------------------

def test_enter_move_with_picker():
    f, a = mk(seat(0, on_move=picker_a))
    r = a._enter_move(call(), Order("left", "move", move=0, target="foe_right"), 0, a._field())
    assert r is None, r
    assert f.keys() == ["A", "A", "Right", "A"] and not f.unexpected
    assert [p for p in f.presses if p == ("tgt", "A")] == [("tgt", "A")] and f.vals["tgt"] == 3
    assert f.cur == "next"


def test_enter_move_no_picker_one_foe_left():
    f, a = mk(seat(0), ally=False, foe2=False)        # Tackle with one other battler: no picker
    r = a._enter_move(call(), Order("left", "move", move=0), 0, a._field())
    assert r is None, r
    assert f.keys() == ["A", "A"] and "tgt" not in f.visited and f.cur == "next"


def test_enter_spread_confirms_show_screen_once():
    f, a = mk(seat(0, on_move=lambda f: "show" if f.vals["move"] == 1 else None))   # Rock Slide: both foes
    r = a._enter_move(call(), Order("left", "move", move=1), 0, a._field())
    assert r is None, r
    assert f.keys() == ["A", "Right", "A", "A"] and f.presses.count(("show", "A")) == 1 and f.cur == "next"


def test_enter_refuses_wrong_chooser():
    n = seat(0)
    n["act"]["ctrls"] = {2: "act"}                     # the right battler's menu is open
    f, a = mk(n)
    for o in (Order("left", "move", move=0, target="foe_right"), Order("left", "switch", switch=2)):
        r = a._enter_move(call(), o, 0, a._field()) if o.kind == "move" else a._enter_switch(call(), o, 0, a._field())
        assert r is not None and r[0] == "menu_desync" and "right" in r[1], r
    fail, info = a._enter_item(call(), Order("left", "item", item="Potion", item_target=2), 0, a._field())
    assert fail[0] == "menu_desync" and info is None
    assert f.presses == []


def test_aim_stops_when_cursor_does_not_follow():
    n = seat(0, on_move=picker_a)
    del n["tgt"]["cursor"]                              # Right does nothing to gMultiUsePlayerCursor
    n["tgt"]["on"]["Right"] = "tgt"
    f, a = mk(n, vals={"tgt": 1})
    r = a._enter_move(call(), Order("left", "move", move=0, target="foe_right"), 0, a._field())
    assert r is not None and r[0] == "menu_desync", r
    assert ("tgt", "A") not in f.presses and f.cur == "tgt"
    assert f.keys().count("Right") <= 4


def test_aim_never_a_off_target_ring():
    f, a = mk(seat(0, on_move=picker_a, ring=(1, 2)))   # the ring never reaches foe_right
    r = a._enter_move(call(), Order("left", "move", move=0, target="foe_right"), 0, a._field())
    assert r is not None and r[0] == "menu_desync" and ("tgt", "A") not in f.presses


def test_dropped_commit_a_retried_once():
    seen = []

    def drop_first(f):
        seen.append(1)
        return None if len(seen) == 1 else "next"
    f, a = mk(seat(0, on_move=drop_first), ally=False, foe2=False)     # Tackle, no screen; first A is lost
    r = a._enter_move(call(), Order("left", "move", move=0), 0, a._field())
    assert r is None and f.keys() == ["A", "A", "A"] and f.cur == "next"


def test_dropped_commit_a_not_retried_twice():
    f, a = mk(seat(0, on_move=lambda f: None), ally=False, foe2=False)
    r = a._enter_move(call(), Order("left", "move", move=0), 0, a._field())
    assert r is not None and r[0] == "menu_desync" and f.keys() == ["A", "A", "A"]


# -- switch and item for the right seat ---------------------------------------------------------------------------

def test_enter_switch_for_right_seat():
    def entry(f):
        return "next" if [16, 0, 7][f.vals["scur"]] == 16 else "bad"
    n = seat(2, pm={"cb2": "party", "ctrls": {2: "psel"}, "cursor": {"name": "pcur", "kind": "ring",
                                                                       "ring": [0, 1, 2, 7]},
                    "on": {"A": lambda f: "sub" if f.vals["pcur"] == 2 else "bad"}},
             sub={"cb2": "party", "ctrls": {2: "psel"}, "sub": [16, 0, 7], "set": {"scur": 0},
                  "cursor": {"name": "scur", "kind": "list", "max": 2}, "on": {"A": entry}},
             bad={"cb2": "party", "on": {}})
    f, a = mk(n, vals={"act": 2})                     # the left's cursor sits on POKéMON: it must not be read
    r = a._enter_switch(call(), Order("right", "switch", switch=2), 2, a._field())
    assert r is None, r
    assert f.keys() == ["Down", "A", "Down", "Down", "A", "A"] and not f.unexpected and f.cur == "next"
    assert f.vals["act"] == 2 and f.vals["act2"] == 2


def test_enter_switch_party_menu_for_other_seat_presses_nothing_more():
    n = seat(2, pm={"cb2": "party", "ctrls": {0: "psel"}, "on": {}})   # the menu reads as the left's
    f, a = mk(n, vals={"act2": 2})
    r = a._enter_switch(call(), Order("right", "switch", switch=2), 2, a._field())
    assert r is not None and r[0] == "menu_desync" and f.keys() == ["A"]


def test_enter_item_for_right_seat():
    def selected(f):
        return "POTION is\nselected."
    n = seat(2, bag={"cb2": "bag", "cursor": [{"name": "pocket", "kind": "hlist", "max": 4},
                                              {"name": "icur", "kind": "list", "max": 0}],
                     "on": {"A": "bagsub", "B": "act"}},
             bagsub={"cb2": "bag", "vartext": selected, "on": {"A": "pm", "B": "bag"}},
             pm={"cb2": "party", "cursor": {"name": "pcur", "kind": "ring", "ring": [0, 1, 2, 7]},
                 "on": {"A": lambda f: "next" if f.vals["pcur"] == 2 else "bad"}},
             bad={"cb2": "party", "on": {}})
    # the left's cursor reads BAG: a singles cursor read would press A on FIGHT for the right
    f, a = mk(n, vals={"act": 1, "act2": 0}, items=[(28, 3)])
    fail, info = a._enter_item(call(), Order("right", "item", item="Potion", item_target=2), 2, a._field())
    assert fail is None, fail
    assert info["name"] == "Potion" and info["mon"].personality == 0xA4
    assert f.keys()[:2] == ["Right", "A"] and f.vals["act2"] == 1 and f.cur == "next" and not f.unexpected
    assert "_read_cursor" not in vars(a)                 # the seat cursor read is restored


# -- back out -----------------------------------------------------------------------------------------------------

def test_back_out_from_picker_two_bs_read_back():
    f, a = mk(seat(0), start="tgt")
    out = a._back_out(call(), [], a._fscreen())
    assert out == {"backed_out": True, "held": [], "at": {"pos": "left", "phase": "action_menu"}}
    assert f.presses == [("tgt", "B"), ("move", "B")]


def test_back_out_from_right_menu_cancels_left():
    n = seat(2)
    n["act"]["on"]["B"] = "left"
    n["left"] = {"ctrl": "act", "text": "What will\nGALE do?"}
    f, a = mk(n)
    out = a._back_out(call(), [Order("left", "move", move=0, target="foe_left")], a._fscreen())
    assert out == {"backed_out": True, "held": [], "at": {"pos": "left", "phase": "action_menu"}}
    assert f.keys() == ["B"]


def test_back_out_b_ignored_reports_held_left():
    f, a = mk(seat(2))                                  # B on the right's menu: the game keeps the left's item
    out = a._back_out(call(), [Order("left", "item", item="Potion", item_target=2)], a._fscreen())
    assert out == {"backed_out": True, "held": ["left"], "at": {"pos": "right", "phase": "action_menu"}}
    assert f.keys() == ["B"]


def test_back_out_partner_battle_no_b_on_right_menu():
    f, a = mk(seat(2))
    out = a._back_out(call(), [Order("left", "move", move=0, target="foe_left")],
                      replace(a._fscreen(), format="partner"))
    assert out["held"] == ["left"] and out["at"]["pos"] == "right" and f.presses == []


def test_back_out_unidentified_screen_no_press():
    for node in ({"text": "GALE used\nTackle!"}, {"cb2": "party", "ctrls": {2: "psel"}}, {"cb2": "mystery"}):
        f, a = mk({"x": node, "over": {"cb2": "over"}}, start="x")
        out = a._back_out(call(), [Order("left", "move", move=0, target="foe_left")], a._fscreen())
        assert out["backed_out"] is False and out["held"] == ["left"] and f.presses == [], node
