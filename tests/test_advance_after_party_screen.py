"""Issue 402: after a SHIFT by hand on the in-battle party menu, the battle screen is redrawn under a callback2 no
signature names; advance waits it out (pressing nothing) instead of failing, and get_state names the party menu."""
from pipeline.state.reader import read_state
from tests.helpers.fake_battle import CB2, text
from tests.test_actor import mk, simple_turn
from tests.test_reader import Fake, make_profile


def redraw_nodes(auto=True):
    n = simple_turn()
    n["redraw"] = {"cb2": "mystery"}
    if auto:
        n["redraw"]["auto"] = (30, "sent")
    n["sent"] = text("Go! SIDEKICK!", "sent2")
    n["sent2"] = text("Wild Wurmple used\nTackle!", "act")
    return n


def test_advance_waits_out_the_redraw_then_pages_to_the_action_menu():
    f, a = mk(redraw_nodes(), start="redraw")
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert r["transient_callback2"] == [CB2["mystery"]]
    assert all(node != "redraw" for node, _ in f.presses)        # nothing pressed during the wait
    assert f.keys() == ["A", "A"] and f.cur == "act" and f.unexpected == []


def test_a_redraw_that_never_ends_fails_not_my_turn_with_nothing_pressed():
    f, a = mk(redraw_nodes(auto=False), start="redraw")
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"]) == ("failed", "not_my_turn"), r
    assert f.presses == [] and f.cur == "redraw"


def test_get_state_names_the_party_menu_by_its_signature():
    p = make_profile()
    p.mode_signatures["party_menu"] = CB2["party"]
    st = read_state(Fake(cb2=CB2["party"]), p)
    assert (st.mode, st.screen, st.summary()["screen"]) == ("unknown", "party_menu", "party_menu")
    assert read_state(Fake(cb2=CB2["party"]), make_profile()).screen is None
