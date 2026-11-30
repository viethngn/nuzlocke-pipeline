import struct

from pipeline.battle.field_screen import read_field_screen
from pipeline.battle.screen import Screen, prompt_kind, read_screen
from pipeline.emu.client import KeyPress
from tests.helpers.fake_battle import ACT, BATTLE, INSTR, FakeBattle, act, bmon, make_profile, text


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


# -- the battle script's own yes/no state (profile.mechanics.battle_prompts), singles and doubles ------------------
def _both(node, **kw):
    """(read_screen, read_field_screen) of one node, with the script facts in the profile unless kw says otherwise."""
    p = make_profile(doubles=True, **({"script": True} | kw))
    single = FakeBattle({"n": node}, "n", trainer=True)
    double = FakeBattle({"n": node}, "n", double=True, trainer=True, ally=bmon(260, name="Gust"), foe2=bmon(261))
    return read_screen(single, p), read_field_screen(double, p)


def test_script_state_one_at_a_prompt_opcode_is_the_prompt():
    s, d = _both({"text": "Use next POKéMON?", "script": (0x67, 1, 0)})
    assert (s.phase, s.prompt_basis, s.script_kind, s.cursor) == ("prompt", "script", "yes_no", 0)
    assert d.phase == "prompt"
    assert prompt_kind(s.text, script=s.script_kind) == "use_next"    # the text names which plain yes/no box
    s, d = _both({"text": "Hotwings is trying to learn\nEmber.", "script": (0x5A, 1, 1)})
    assert (s.phase, s.script_kind, s.cursor) == ("prompt", "learn_move", 1) and d.phase == "prompt"
    assert prompt_kind(s.text, script=s.script_kind) == "learn_move"   # the opcode decides, whatever the text
    assert _both({"text": "Stop learning\nEmber?", "script": (0x5B, 1, 0)})[0].script_kind == "stop_learning"
    assert _both({"text": "Give a nickname to the\ncaptured Lotad?", "script": (0xF3, 1, 0)})[0].script_kind == "nickname"


def test_a_question_line_with_no_box_up_is_no_prompt():
    # the same question while the box is still being drawn (state 0), the printer idle: no prompt yet
    s, d = _both({"text": "Use next POKéMON?", "script": (0x67, 0, 0)}, printers=True)
    assert (s.phase, s.prompt_basis) == ("busy", None) and d.phase == "busy"
    # a double's defeat line ending '?' during another command (the record's live fault 6): no prompt (text says yes)
    line = "Hiker Sam and Lass Ann\nwere defeated!?"
    s, d = _both({"text": line, "script": (0x10, 1, 0)}, printers=True)
    assert s.phase == "busy" and d.phase == "busy"
    s, d = _both({"text": line, "script": (0x10, 1, 0)}, script=False)
    assert (s.phase, s.prompt_basis, s.script_kind) == ("prompt", "text", None) and d.phase == "prompt"


def test_with_an_unread_printer_a_question_the_script_calls_no_box_waits():
    """No verified printer: "busy" would mean an A on the page, so a question line waits (singles: printing) or stops
    (doubles: prompt) whether its box is one no command of ours names or one not yet taking input."""
    for node in ({"text": "Send it to the PC?", "script": (0xFF, 1, 0)},
                 {"text": "Use next POKéMON?", "script": (0x67, 0, 0)}):
        s, d = _both(node)
        assert (s.phase, s.prompt_basis) == ("printing", None) and d.phase == "prompt", node
    s, d = _both({"text": "Hotwings used\nTackle!", "script": (0x10, 0, 0)})      # a plain page stays a page
    assert s.phase == "busy" and d.phase == "busy"


def test_the_text_rule_decides_where_the_script_cannot():
    # the forfeit box waits at endselectionscript (the controller draws it): the text rule, as before
    s, d = _both({"text": "Would you like to forfeit\nthe match?", "script": (0x44, 0, 0)})
    assert (s.phase, s.prompt_basis) == ("prompt", "text") and d.phase == "prompt"
    # an instruction pointer outside the ROM: the text rule
    fb = FakeBattle({"n": {"text": "Use next POKéMON?"}}, "n", trainer=True)
    p = make_profile(script=True)
    real = fb._mem
    fb._mem = lambda: real() | {INSTR: struct.pack("<I", 0x02000000)}
    assert read_screen(fb, p).prompt_basis == "text"
    # an old profile (no battle_prompts): today's verdicts, basis "text"
    s, d = _both({"text": "Use next POKéMON?", "script": (0x10, 0, 0)}, script=False)
    assert (s.phase, s.prompt_basis) == ("prompt", "text") and d.phase == "prompt"
