from pipeline.battle.field_screen import read_field_screen
from pipeline.battle.screen import Screen, read_screen
from pipeline.emu.client import KeyPress
from tests.helpers.fake_battle import ACT, BATTLE, FakeBattle, act, bmon, make_profile, text


def test_right_battler_choosing():
    fb = FakeBattle({"n": {"ctrls": {0: "busy", 2: "act"}, "text": "What will\nGUST do?"}}, "n",
                    double=True, trainer=True, ally=bmon(260, name="Gust"), foe2=bmon(261))
    s = read_field_screen(fb, make_profile(doubles=True))
    assert s.phase == "action_menu" and s.chooser == 2
    assert s.format == "double" and s.mode == "battle" and s.ctrls[2] == ACT


def test_target_picker_phase_and_cursor():
    node = {"ctrls": {0: "tgt"}, "cursor": {"name": "tgt", "kind": "battler", "ring": [1, 3, 2]}, "on": {}}
    fb = FakeBattle({"n": node}, "n", double=True, vals={"tgt": 3})
    p = make_profile(doubles=True)
    s = read_field_screen(fb, p)
    assert s.phase == "target_picker" and s.target_cursor == 3 and s.chooser == 0
    fb.press([KeyPress(keys=("Right",), hold=1, release=1)])
    assert read_field_screen(fb, p).target_cursor == 2       # the battler ring wraps on: 3 -> 2
    assert not fb.unexpected


def test_unknown_controller_is_busy():
    # "show" is a show-targets controller, but this profile (show=False) names no such signature
    fb = FakeBattle({"n": {"ctrls": {0: "show"}, "text": "Hotwings used Surf!"}}, "n", double=True)
    s = read_field_screen(fb, make_profile(doubles=True))
    assert s.phase == "busy" and s.chooser is None
    assert read_field_screen(fb, make_profile(doubles=True, show=True)).phase == "show_targets"


def test_party_select_seat():
    fb = FakeBattle({"n": {"cb2": "party", "ctrls": {2: "psel"}}}, "n", double=True)
    s = read_field_screen(fb, make_profile(("over", "battle", "party"), doubles=True))
    assert s.mode == "party_menu" and s.selecting == 2 and s.phase is None


def test_narrow_cursor_symbols():
    fb = FakeBattle({"n": act("n")}, "n", vals={"act": 1, "act2": 3})
    s = read_field_screen(fb, make_profile())
    assert s.action_cursors == (1, None, None, None) and s.move_cursors[2] is None and s.target_cursor is None
    s4 = read_field_screen(fb, make_profile(doubles=True))
    assert s4.action_cursors == (1, 0, 3, 0)


def test_partner_flags():
    fb = FakeBattle({"n": act("n")}, "n", trainer=True, partner=True)
    assert read_field_screen(fb, make_profile(doubles=True)).format == "partner"


def test_double_battle_question_mark_page_waiting_for_a_is_busy():
    """Same rule as read_screen: an unknown '?' line is text when gTextPrinters[0] waits for A, a prompt otherwise."""
    node = {"ctrls": {0: "yesno"}, "text": "I'm in shock--I lost?", "pwait": True}
    fb = FakeBattle({"n": node}, "n", double=True, trainer=True)
    s = read_field_screen(fb, make_profile(doubles=True, printers=True))
    assert s.phase == "busy" and s.paging is True
    assert read_field_screen(fb, make_profile(doubles=True)).phase == "prompt"         # unreadable printer
    node["pwait"] = False
    assert read_field_screen(fb, make_profile(doubles=True, printers=True)).phase == "prompt"
    node["pwait"] = b"\x01\x00"                    # still printing: doubles has no printing wait, a stop as before
    assert read_field_screen(fb, make_profile(doubles=True, printers=True)).phase == "prompt"


def test_singles_fake_unchanged():
    nodes = {"a": act("t", text="What will\nHOTWINGS do?"), "t": text("Hotwings used Tackle!", "a")}
    fb = FakeBattle(nodes, "a", trainer=True, vals={"act": 2, "move": 1})
    assert read_screen(fb, make_profile()) == Screen(
        cb2=BATTLE, mode="battle", phase="action_menu", ctrl=ACT, text="What will\nHOTWINGS do?", vartext="",
        action_cursor=2, move_cursor=1, is_trainer=True, double=False)
    # the bytes behind the singles symbols: battlers 2 and 3 empty, controllers 1..3 zero
    p = make_profile()
    bm, ctrl = fb.read_many([(p.symbols["gBattleMons"].addr, 384), (p.symbols["gBattlerControllerFuncs"].addr, 16)])
    assert bm[0x60 * 2:] == bytes(0x60 * 2) and ctrl[4:] == bytes(12)


def test_double_battle_question_line_that_waits_for_a_is_busy_even_while_it_prints():
    """Task 30 fault 6: the defeat line of a two-trainer double ends in a wait for A: never a yes/no prompt, while it
    prints (doubles reads printing as idle) or after its A (printer idle, buffer unchanged)."""
    from pipeline.rom.charmap import encode_text
    from tests.helpers.fake_battle import TEXT
    node = {"ctrls": {0: "yesno"}, "text": "x", "pwait": b"\x01\x00"}
    fb = FakeBattle({"n": node}, "n", double=True, trainer=True)
    raw = encode_text("Why did we lose\nto a kid?")[:-1] + b"\xfb\xff"
    real = fb.read_many
    fb.read_many = lambda ranges: [raw.ljust(n, b"\xff") if a == TEXT else r for (a, n), r in zip(ranges, real(ranges))]
    assert read_field_screen(fb, make_profile(doubles=True, printers=True)).phase == "busy"
    node["pwait"] = False
    assert read_field_screen(fb, make_profile(doubles=True, printers=True)).phase == "busy"
    assert read_field_screen(fb, make_profile(doubles=True)).phase == "busy"
