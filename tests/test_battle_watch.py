"""Pages shorter than one A press: `_play` watches every press and wait, and judges each page by its own frame's memory."""
import types

import pytest

from pipeline.battle.actor import LABEL_RE
from pipeline.battle.hits_doubles import FieldHitTracker
from pipeline.battle.watch import FrameClient
from pipeline.emu.client import BridgeTimeout, KeyPress
from pipeline.world.rom_image import ROM_BASE, RomImage
from tests.helpers.fake_battle import bmon, move_menu, watching  # noqa: F401
from tests.test_actor import FOUR, mk, simple_turn
from tests.test_doubles_entry import PARTY
from tests.test_doubles_recording import ROWS, foe
from tests.test_doubles_turn import TACKLE_L, TACKLE_R, nodes
from tests.test_doubles_turn import mk as mk_doubles
from tests.test_hits import run as run_single
from tests.test_hits import snap
from tests.test_hits_doubles import field

TURN = [("HOTWINGS used\nTackle!", 8, 18, 20), ("It's not very\neffective…", 4, 18, 15),
        ("Wild Wurmple used\nScratch!", 6, 18, 15), ("A critical hit!", 4, 12, 15)]


def played(pages, *, end="act2", **kw):
    """The actor at the action menu; its first move plays `pages`: (text, frames until it goes by itself, our HP, the
    foe's HP while it shows), then `end`."""
    n = simple_turn({"move": move_menu("p0", nmoves=4)})
    for i, (t, frames, *_) in enumerate(pages):
        n[f"p{i}"] = {"text": t, "auto": (frames, f"p{i + 1}" if i + 1 < len(pages) else end), "on": {"A": None}}
    f, a = mk(n, player=bmon(255, moves=FOUR, pp=(10,) * 4))
    enter = f._enter

    def _enter(name):
        if name[0] == "p":
            _, _, you, foe_hp = pages[int(name[1:])]
            f.player, f.foe = bmon(255, moves=FOUR, pp=(9, 10, 10, 10), hp=you), bmon(263, name="Wurmple", hp=foe_hp)
        enter(name)
    f._enter = _enter
    return f, a


def hits(r):
    return [h for e in r["new_events"] if e["type"] == "hits" for h in e["hits"]]


# -- the actor ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lag", [0, 1, 3])
def test_pages_inside_one_press_are_all_told_in_order_with_their_own_hp(watching, lag):
    """22 frames of pages, then one that stays past the A's 24: `lag`, the game running on at a read outside the batch,
    changes nothing, as no page is judged by such a read."""
    f, a = played([*TURN, ("Wild Wurmple's\nAttack fell!", 40, 12, 15)])
    f.lag = lag
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert r["hint"].splitlines() == [" ".join(p[0].split()) for p in TURN] + ["Wild Wurmple's Attack fell!"]
    assert [(h["move"], h["hp_before"], h["hp_after"], h["effectiveness"], h["crit"]) for h in hits(r)] == [
        ("Tackle", 20, 15, "not_very", False), ("Scratch", 18, 12, None, True)], hits(r)
    assert not [k for k in f.presses if k[0] == "act2"] and not f.unexpected
    assert a.client is f


def test_the_loop_decides_on_the_last_frame_never_an_a_on_the_menu_that_opened(watching):
    """The page's own A opens the action menu inside its 24 frames: the next step sees the menu, not the page."""
    f, a = played([("HOTWINGS used\nTackle!", 60, 18, 20), ("It's super\neffective!", 6, 18, 15)])
    r = a.battle_turn({"move": 0})
    assert r["reason"] == "turn" and f.cur == "act2" and not [k for k in f.presses if k[0] == "act2"], f.presses
    assert r["hint"].splitlines()[-1] == "It's super effective!"


@pytest.mark.parametrize("broken", ["watch", "observe"])
def test_an_error_while_watching_puts_the_client_back(watching, monkeypatch, broken):
    f, a = played(TURN)
    call = a._begin({"type": "test"})

    def boom(*_):
        raise BridgeTimeout("paused")
    monkeypatch.setattr(*((f, "batch") if broken == "watch" else (a, "_screen")), boom)
    with pytest.raises(BridgeTimeout):
        a._wait(call, 10)
    assert a.client is f and a._playing is False


def test_a_wait_longer_than_a_key_may_be_held(watching):
    """learn.py waits out a late press: up to 288 frames after two tries of 24 + LATE_FRAMES."""
    f, a = played(TURN)
    a._wait(a._begin({"type": "test"}), 144)
    assert f.frame == 144


def test_after_a_bridge_error_the_hit_is_read_live_not_from_the_frame_before_the_press(watching):
    f, a = played([("HOTWINGS used\nTackle!", 60, 18, 20), ("Wild Wurmple used\nScratch!", 9999, 18, 15)])
    batch = type(f).batch

    def dies(self, cmds):              # the game plays on, the reply is lost
        was, out = self.cur, batch(self, cmds)
        if (was, self.cur) == ("p0", "p1"):
            raise BridgeTimeout("late")
        return out
    f.batch = types.MethodType(dies, f)
    r = a.battle_turn({"move": 0})
    assert r["reason"] == "bridge_error" and [(h["hp_after"], h["damage"]) for h in hits(r)] == [(15, 5)], hits(r)


def test_a_whole_turn_inside_the_committing_a_is_a_played_turn(watching):
    f, a = played(TURN)
    r = a.battle_turn({"move": 0})
    assert len(r.get("lines") or r["hint"].splitlines()) == 4        # its pages are read
    assert (r["status"], r["reason"]) == ("done", "turn"), r["hint"]


def test_doubles_pages_inside_one_press_and_a_faint_whose_page_is_never_shown(watching):
    n = nodes(t1={"text": "GALE used\nTackle!", "auto": (8, "t1x"), "on": {"A": None}},
              t1x={"text": "It's super\neffective!", "auto": (4, "t2"), "on": {"A": None}},
              t2={"text": "KNOT used\nTackle!", "auto": (110, "nxt"), "on": {"A": None}})
    f, a = mk_doubles(n)
    enter = f._enter

    def _enter(name):
        enter(name)
        if name == "t1x":
            f.foe2 = foe("FoeB", 0xB2, 0)
    f._enter = _enter
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert r["reason"] == "turn" and r["hint"].splitlines() == [
        "GALE used Tackle!", "It's super effective!", "KNOT used Tackle!"], r
    kos = [e for e in r["new_events"] if e["type"] == "ko"]
    assert [(e["pos"], e["personality"], e["basis"], e["hit"]["move"]) for e in kos] == [
        ("foe_right", 0xB2, "hp", "Tackle")], kos


def test_our_faint_with_no_page_is_told_when_the_party_menu_asks_for_the_next(watching):
    """The last page still showed it alive and the party menu hides the field: our party's HP tells."""
    party = [dict(p) for p in PARTY]
    party[0]["hp"] = 0
    f, a = mk_doubles(nodes(t2={"text": "The opposing FOEA used\nTackle!", "auto": (110, "pick"), "on": {"A": None}},
                            pick={"cb2": "party", "ctrls": {0: "psel"}, "party": party, "on": {}}))
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert r["reason"] == "choose_switch", r
    faints = [e for e in r["new_events"] if e["type"] == "faint"]
    assert [(e["pos"], e["personality"], e["basis"]) for e in faints] == [("left", 0xA0, "hp")], r["new_events"]


# -- was the order taken? -----------------------------------------------------------------------------------------
TAUNTED = "can't use\nTackle after the taunt!"
OLD = "The opposing FOEA used\nGrowl!"


def passing(text, frames, nxt):
    return {"text": text, "auto": (frames, nxt), "on": {"A": None}}


def one_seat(n):
    """A double battle with one battler of ours left; `n`: `nodes`, whose left picker commits the turn."""
    party = [dict(p) for p in PARTY]
    party[1]["hp"] = party[2]["hp"] = 0
    return mk_doubles(n, party=party, ally=foe("Knot", 0xA2, 0))


def menus_say(n, text):
    """The buffer still holds `text` while the left seat's menus are open."""
    for k in ("act", "move", "tgt"):
        n[k]["text"] = text
    return n


def after(presses, key):
    return presses[len(presses) - presses[::-1].index(key):]


PICKED = [("act", "A"), ("move", "A"), ("tgt", "Right"), ("tgt", "A")]


@pytest.mark.parametrize("frames", [6, 20])
@pytest.mark.parametrize("commit, presses", [("tgt", PICKED), ("act", [("act", "A")])], ids=["move", "encore"])
def test_one_seats_short_turn_is_played_with_no_second_a(watching, commit, presses, frames):
    n = nodes(t1=passing("GALE used\nTackle!", frames, "t2"), t2=passing(OLD, frames, "act"))
    n[commit]["on"]["A"] = "t1"
    f, a = one_seat(n)
    r = a.battle_turn({"orders": [TACKLE_L]})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert r["hint"].splitlines() == ["GALE used Tackle!", "The opposing FOEA used Growl!"]
    assert f.presses == presses and ("forced" in r) is (commit == "act")


def test_singles_encore_short_turn_is_played_with_no_second_a(watching):
    f, a = mk(simple_turn({"act": {**simple_turn()["act"], "on": {"A": "p0"}},
                           "p0": passing("HOTWINGS used\nTackle!", 8, "p1"),
                           "p1": passing("Wild Wurmple used\nScratch!", 8, "act2")}),
              player=bmon(255, moves=FOUR, pp=(10,) * 4))
    r = a.battle_turn({"move": 1})
    assert (r["status"], r["reason"], r["forced"]["move"]) == ("done", "turn", "Tackle") and f.presses == [("act", "A")], r


def test_singles_refusal_inside_the_a_is_refused_with_nothing_more_pressed(watching):
    f, a = mk(simple_turn({"move": move_menu("ref", nmoves=4), "ref": passing(f"HOTWINGS {TAUNTED}", 6, "move")}),
              player=bmon(255, moves=FOUR, pp=(10,) * 4))
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"]) == ("failed", "move_refused") and "after the taunt!" in r["hint"], r
    assert f.presses == [("act", "A"), ("move", "A")]


@pytest.mark.parametrize("seats", [1, 2])
def test_doubles_refusal_inside_the_a_is_refused_with_only_the_back_out_after_it(watching, seats):
    name, picker, menu = [("GALE", "tgt", "move"), ("KNOT", "tgt2", "move2")][seats - 1]
    n = nodes(ref=passing(f"{name} {TAUNTED}", 6, menu))
    n[picker]["on"]["A"] = "ref"
    f, a = (one_seat if seats == 1 else mk_doubles)(n)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R][:seats]})
    assert (r["status"], r["reason"], r["held"]) == ("failed", "move_refused", []), r
    assert f"{name} can't use Tackle after the taunt!" in r["lines"]
    assert {k for _, k in after(f.presses, (picker, "A"))} == {"B"} and f.cur == "act", f.presses


def test_a_dropped_a_is_still_not_taken(watching):
    f, a = mk(simple_turn({"move": move_menu(None, nmoves=4)}), player=bmon(255, moves=FOUR, pp=(10,) * 4))
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"], r["retried"]) == ("failed", "menu_desync", True), r
    assert f.presses == [("act", "A"), ("move", "A"), ("move", "A")]
    for k in ("act", "tgt"):
        n = nodes()
        n[k]["on"]["A"] = None
        f, a = one_seat(n)
        r = a.battle_turn({"orders": [TACKLE_L]})
        assert (r["status"], r["reason"], r["held"]) == ("failed", "menu_desync", []), r
        assert f.presses.count((k, "A")) == 2, f.presses


STALE = pytest.mark.xfail(strict=True, reason="product bug: a text of before the order, read again in a busy gap "
                                              "longer than one press, counts as the turn")


@pytest.mark.parametrize("old, gap", [(OLD, 6), pytest.param(OLD, 30, marks=STALE), ("VILEPLUME♀", 6),
                                      ("VILEPLUME♀", 30)], ids=["page", "page-long", "label", "label-long"])
@pytest.mark.parametrize("commit", ["act", "tgt"])
def test_doubles_a_page_from_before_the_order_is_no_proof_of_the_turn(watching, commit, old, gap):
    n = menus_say(nodes(gap=passing(old, gap, "act")), old)
    n[commit]["on"]["A"] = "gap"
    f, a = one_seat(n)
    r = a.battle_turn({"orders": [TACKLE_L]})
    assert (r["status"], r["reason"]) == ("failed", "menu_desync"), r


def test_a_page_read_between_two_seats_orders_is_no_proof_of_the_turn(watching):
    n = nodes(w2=passing("GALE's bond\ngrew strong!", 20, "act2"), gap={"text": "", "auto": (30, "act")})
    n["tgt2"]["on"]["A"] = "gap"
    f, a = mk_doubles(n)
    r = a.battle_turn({"orders": [TACKLE_L, TACKLE_R]})
    assert r["lines"] == ["GALE's bond grew strong!"] and (r["status"], r["reason"]) == ("failed", "menu_desync"), r


@pytest.mark.parametrize("old, gap", [(OLD, 6), pytest.param(OLD, 30, marks=STALE), ("VILEPLUME♀", 6),
                                      pytest.param("VILEPLUME♀", 30, marks=STALE)], ids=["page", "page-long", "label", "label-long"])
def test_singles_a_page_from_before_the_order_is_no_proof_of_the_turn(watching, old, gap):
    f, a = mk(simple_turn({"act": {**simple_turn()["act"], "text": old, "on": {"A": "gap"}},
                           "gap": passing(old, gap, "act")}), player=bmon(255, moves=FOUR, pp=(10,) * 4))
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"]) == ("failed", "menu_desync"), r


# -- FrameClient --------------------------------------------------------------------------------------------------
class Live:
    def __init__(self):
        self.asked = []

    def read_many(self, ranges):
        self.asked.append(ranges)
        return [b"\xee" * n for _, n in ranges]

    def press(self, seq): return "pressed"
    def advance(self, n): return n
    def ping(self): return "pong"


def test_frame_client_answers_from_the_frame_the_rom_or_live():
    live, rom = Live(), RomImage.from_bytes(bytes(range(64)))
    c = FrameClient(live, rom, [(0x100, 4), (0x200, 2)], [b"abcd", b"xy"])
    assert c.read_many([(0x101, 2), (0x900, 1), (0x200, 2), (ROM_BASE + 5, 2), (0x103, 2)]) == [
        b"bc", b"\xee", b"xy", b"\x05\x06", b"\xee\xee"]                 # in the order asked; one past an end is live
    assert live.asked == [[(0x900, 1), (0x103, 2)]]
    assert c.read(0x100, 4) == b"abcd" and len(live.asked) == 1 and c.ping() == "pong"
    for act in (lambda: c.press([KeyPress(("A",))]), lambda: c.advance(3)):
        c.raws = [b"abcd", b"xy"]
        act()
        assert c.read(0x100, 1) == b"\xee" and c.read(ROM_BASE, 1) == b"\x00"
    assert FrameClient(live, None).read(ROM_BASE, 1) == b"\xee"


# -- labels -------------------------------------------------------------------------------------------------------
def test_a_drawing_label_is_no_page(watching):
    f, a = played([("HOTWINGS used\nTackle!", 8, 18, 20), ("VILEPLUME♀", 4, 18, 15), ("PP", 4, 18, 15),
                   ("A critical hit!", 40, 18, 15)])
    r = a.battle_turn({"move": 0})
    assert r["hint"].splitlines() == ["HOTWINGS used Tackle!", "A critical hit!"]
    assert hits(r)[0]["crit"] is True


@pytest.mark.parametrize("text, label", [
    ("VILEPLUME♀", True), ("PP", True), ("35/35", True), ("Dynamic Punch", True), ("Mr. Mime♂", True),
    ("Go! ZUBAT!", False), ("But it failed!", False), ("…", False), ("A critical hit!", False), ("What?", False),
    ("The foe is hit 2 time(s)", False), ("Noooooo way♪ I lost", False)])
def test_label_rule(text, label):
    assert bool(LABEL_RE.fullmatch(text)) is label


# -- faints no page told ------------------------------------------------------------------------------------------
NAMES = ("GALE", "KNOT", "WURMPLE", "ZUBAT")
USED, SUPER, OUT = "GALE used Tackle!", "It's super effective!", "The opposing WURMPLE fainted!"


def f_(names=NAMES, **hp):
    return field(names=names, **hp)


def other(snap_, pos, pv, name="LOTAD"):
    return {**snap_, pos: {**snap_[pos], "personality": pv, "nickname": name, "species": name, "hp": 20}}


def tracker(*pages, party=None, aims=None):
    t = FieldHitTracker(None, lambda m: "EFFECT_HIT", move_row=ROWS.get)
    t.aims = aims or {}
    if party is not None:
        t._party = lambda pv: party.get(pv)
    return t, [e for text, s in pages for e in t.feed(text, s)]


def told(evs):
    return [(e["type"], e["pos"], e["personality"], e.get("basis"), e["hit"]["move"]) for e in evs]


KO = ("ko", "foe_left", 0xB0, "hp", "Tackle")


def test_an_unread_faint_is_told_once_at_the_turns_end():
    t, evs = tracker((USED, f_()))
    assert evs == [] and told(t.unread_faints(f_(fl=0))) == [KO]
    assert t.unread_faints(f_(fl=0)) == t.unread_faints() == []


def test_a_faint_whose_page_was_read_is_not_told_again():
    t, evs = tracker((USED, f_()), (OUT, f_(fl=0)))
    assert told(evs) == [(*KO[:3], None, "Tackle")]
    assert t.unread_faints(f_(fl=0)) == t.unread_faints() == []


def test_a_battler_never_read_alive_is_no_faint():
    t, evs = tracker((USED, f_(fl=0)))
    assert evs == t.unread_faints(f_(fl=0)) == []


def test_a_replaced_seat_tells_its_fallen_one_and_a_swapped_healthy_one_is_none():
    t, evs = tracker((USED, f_()), (SUPER, f_(fl=0)), ("RED sent out LOTAD!", other(f_(), "foe_left", 0xB4)))
    assert told(evs) == [KO] and t.unread_faints(other(f_(), "foe_left", 0xB4)) == []
    t, evs = tracker((USED, f_()), ("RED sent out LOTAD!", other(f_(), "foe_left", 0xB4)))
    assert evs == []


def test_a_revived_battler_can_faint_again():
    t, evs = tracker((USED, f_()), (OUT, f_(fl=0)), ("WURMPLE was revived!", f_(fl=10)))
    assert len(evs) == 1 and [e["pos"] for e in t.unread_faints(f_(fl=0))] == ["foe_left"]


def test_two_trainers_mons_with_one_personality_are_two_faints():
    def twins(**hp):
        s = f_(names=(*NAMES[:2], "LOTAD", "LOTAD"), **hp)
        return {**s, "foe_right": {**s["foe_right"], "personality": 0xB0}}
    t, evs = tracker((USED, twins()))
    assert [e["pos"] for e in t.unread_faints(twins(fl=0))] == ["foe_left"]
    assert [e["pos"] for e in t.unread_faints(twins(fl=0, fr=0))] == ["foe_right"]


def test_a_replacement_with_the_fallen_ones_personality_still_tells_the_faint():
    _, evs = tracker((USED, f_()), (SUPER, f_(fl=0)), ("RED sent out WURMPLE!", f_()))
    assert told(evs) == [KO]
    _, evs = tracker((USED, f_()), (SUPER, f_(fl=0)), ("RED sent out WURMPLE!", f_()), (OUT, f_(fl=0)))
    assert [e["pos"] for e in evs] == ["foe_left"] * 2 and evs[1].get("basis") is None        # and the twin's own


def test_at_the_battles_end_the_last_page_and_our_party_tell():
    t, _ = tracker((USED, f_()), (SUPER, f_(fl=0)), party={0xA0: {"hp": 0}, 0xA2: {"hp": 7}})
    assert [(e["type"], e["pos"]) for e in t.unread_faints()] == [("faint", "left"), ("ko", "foe_left")]
    assert t.unread_faints() == []


def test_singles_replaced_seat_tells_its_fallen_one_once():
    new = snap()
    new["foe"] = {**new["foe"], "personality": 9, "nickname": "ZUBAT", "species": "ZUBAT"}
    pages = [("HOTWINGS used TACKLE!", snap()), (SUPER, snap(foe_hp=0))]
    evs, _ = run_single([*pages, ("RED sent out ZUBAT!", new), ("ZUBAT used TACKLE!", new)])
    assert [(e["type"], e["personality"], e.get("basis")) for e in evs] == [("ko", 2, "hp")]
    evs, _ = run_single([*pages, ("Foe WURMPLE fainted!", snap(foe_hp=0)), ("RED sent out ZUBAT!", new)])
    assert [e.get("basis") for e in evs] == [None]


def test_singles_replacement_with_the_fallen_ones_personality():
    pages = [("HOTWINGS used TACKLE!", snap()), (SUPER, snap(foe_hp=0))]
    twin, fell = ("RED sent out WURMPLE!", snap()), ("Foe WURMPLE fainted!", snap(foe_hp=0))
    assert [(e["type"], e["personality"], e.get("basis")) for e in run_single([*pages, twin])[0]] == [("ko", 2, "hp")]
    assert [e.get("basis") for e in run_single([*pages, fell, twin])[0]] == [None]            # its page was read
    evs, _ = run_single([*pages, twin, ("HOTWINGS used TACKLE!", snap()), fell])              # and the twin's own faint
    assert [(e["type"], e.get("basis")) for e in evs] == [("ko", "hp"), ("ko", None)]


# -- the ally rule ------------------------------------------------------------------------------------------------
def rows(*pages, **kw):
    t, _ = tracker(*pages, **kw)
    return [(h["move"], h["source"], h["target_pos"], h["damage"]) for h in t.take_hits()]


STRAY = (None, "other", "right", 8)


@pytest.mark.parametrize("move, aims, page, want", [
    ("Tackle", None, SUPER, [("Tackle", "move", "foe_left", 10), STRAY]),
    ("Discharge", None, SUPER, [("Discharge", "move", "foe_left", 10), ("Discharge", "move", "right", 8)]),
    ("Rock Slide", None, SUPER, [("Rock Slide", "move", "foe_left", 10), STRAY]),
    ("Tackle", {"left": (1, "right")}, SUPER, [("Tackle", "move", "foe_left", 10), ("Tackle", "move", "right", 8)]),
    ("Tackle", {"left": (0, "right")}, SUPER, [("Tackle", "move", "foe_left", 10), STRAY]),       # last turn's order
], ids=["single-target", "spread", "foes-only-spread", "our-order", "old-order"])
def test_a_drop_on_the_users_ally_is_the_moves_only_when_it_can_reach_it(move, aims, page, want):
    got = rows((f"GALE used {move}!", f_()), (page, f_(right=12, fl=10)), aims=aims)
    assert sorted(got, key=str) == sorted(want, key=str)


def test_a_page_that_names_the_ally_makes_it_the_target():
    got = rows(("GALE used Tackle!", f_()), ("KNOT avoided the attack!", f_(right=12)))
    assert [g[:3] for g in got] == [("Tackle", "move", "right")]


# -- an unnamed confusion hit -------------------------------------------------------------------------------------
CONFUSED = "It hurt itself in its confusion!"


@pytest.mark.parametrize("hp, want", [
    ({"you_hp": 15}, ("you", "HOTWINGS", 3)), ({"foe_hp": 15}, ("foe", "WURMPLE", 5)),
    ({"you_hp": 15, "foe_hp": 15}, ("unknown", None, None)), ({}, ("unknown", None, None))],
    ids=["ours", "foe", "both", "none"])
def test_singles_confusion_goes_to_the_only_one_that_lost_hp(hp, want):
    _, got = run_single([(CONFUSED, snap()), ("HOTWINGS used TACKLE!", snap(**hp))])
    h = got[0]
    assert (h["source"], h["side"], h["target"], h["damage"]) == ("confusion", *want)
    assert {"side", "target"} & set(h["unknown"]) == (set() if want[1] else {"side", "target"})


@pytest.mark.parametrize("hp, want", [
    ({"right": 15}, ("you", "right", "KNOT", 5)), ({"fr": 15}, ("foe", "foe_right", "ZUBAT", 5)),
    ({"right": 15, "fr": 15}, ("unknown", None, None, None)), ({}, ("unknown", None, None, None))],
    ids=["ours", "foe", "two", "none"])
def test_doubles_confusion_goes_to_the_only_one_that_lost_hp(hp, want):
    t, _ = tracker((CONFUSED, f_()), ("GALE used Tackle!", f_(**hp)))
    h = t.take_hits()[0]
    assert (h["source"], h["side"], h["target_pos"], h["target"], h["damage"]) == ("confusion", *want)
    assert h["unknown"].count("target") == h["unknown"].count("side") == (0 if want[1] else 1)
