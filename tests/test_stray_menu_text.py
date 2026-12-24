"""The move menu a stray A opened after the turn: its own text is no battle page (nuzmode-test-2 e000145)."""
from tests.helpers.fake_battle import move_menu, text
from tests.test_actor import mk, simple_turn


def test_the_move_menus_text_is_not_logged_as_a_page():
    n = simple_turn({"t2": text("Wild Wurmple used Tackle!", "opening"),
                     "opening": {"text": "TYPE/ROCK", "auto": (40, "move")},
                     "closing": {"text": "TYPE/ROCK", "auto": (40, "act2")}})
    n["move"] = {**move_menu(lambda f: "t1", nmoves=2, on={"B": "closing"}), "text": "TYPE/ROCK"}
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert r["hint"].split("\n")[-1] == "Wild Wurmple used Tackle!" and "TYPE/" not in str(a._battle_lines), r["hint"]
