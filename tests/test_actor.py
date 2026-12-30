"""Battle actor: battle_turn and the post-battle loop, against a scripted fake battle."""
from types import SimpleNamespace as NS

import pytest

import pipeline.battle.actor as actor_mod
from pipeline.battle.actor import BattleActor
from tests.helpers.fake_battle import (CB2, COUNT, PARTY, FakeBattle, FakeTables, act, bmon, both_paths,  # noqa: F401
                                       make_profile, move_menu, text)

pytestmark = pytest.mark.usefixtures("both_paths")

FOUR = (33, 45, 10, 22)
NAMES = {33: "Tackle", 45: "Growl", 10: "Scratch", 22: "Vine Whip", 52: "Ember", 99: "Surf"}
PARTY4 = [dict(nickname="HOTWINGS", species=255, moves=FOUR, pp=(35, 40, 35, 25), hp=18, max_hp=20,
               level=5, personality=0x11111111),
          dict(nickname="SIDEKICK", species=256, moves=(33, 0, 0, 0), pp=(35, 0, 0, 0), hp=0, max_hp=20,
               level=5, personality=0x22222222),
          dict(nickname="BENCHED", species=257, moves=(33, 0, 0, 0), pp=(35, 0, 0, 0), hp=15, max_hp=20,
               level=5, personality=0x33333333)]


def tables():
    t = FakeTables()
    t.move_names = dict(NAMES)
    return t


def mk(nodes, start="act", known=("over", "battle"), **kw):
    pk = {k: kw.pop(k) for k in ("yes_no", "forget_cursor", "bag", "trainer_flags", "party_menu", "printers", "script") if k in kw}
    f = FakeBattle(nodes, start, **kw)
    return f, BattleActor(f, make_profile(known, **pk), tables(), reader=f.reader)


OVER = {"cb2": "over"}
FADE = {"text": "", "auto": (40, "over")}


def simple_turn(extra=None):
    """act -> FIGHT -> move menu -> two text pages -> next action menu."""
    n = {"act": act(lambda f: {0: "move", 3: "run"}.get(f.vals["act"])),
         "move": move_menu(lambda f: "t1", nmoves=2),
         "t1": text("HOTWINGS used Ember!", "t2"),
         "t2": text("Wild Wurmple lost\n20% of HP!", "act2"),
         "act2": act(None, on={"A": None}),
         "run": text("Got away safely!", "fade"), "fade": FADE, "over": OVER}
    n.update(extra or {})
    return n


# -- battle_turn: menus ---------------------------------------------------------------------
def test_move_navigates_by_cursor():
    f, a = mk(simple_turn(), player=bmon(255, moves=FOUR, pp=(10, 10, 10, 10)), vals={"act": 3})
    nodes = f.nodes
    nodes["move"] = move_menu(lambda f: "t1", nmoves=4)
    r = a.battle_turn({"move": 3})
    assert r["status"] == "done" and r["reason"] == "turn", r
    keys = f.keys()
    assert keys[0:2] in (["Up", "Left"], ["Left", "Up"])      # RUN(3) -> FIGHT(0)
    assert keys[2] == "A"                                     # FIGHT
    assert keys[3:5] in (["Right", "Down"], ["Down", "Right"])  # slot 0 -> slot 3
    assert keys[5:] == ["A", "A", "A"]                        # the move, then the two text pages
    assert f.unexpected == []
    assert r["steps"] == len(keys) and "new_events" in r and r["goal"]["type"] == "battle_turn"
    assert "used Ember" in r["hint"]


def test_move_navigation_avoids_empty_slots():
    # three moves: slot 3 does not exist, so 2 -> 1 must go via slot 0
    f, a = mk(simple_turn(), player=bmon(255, moves=(33, 45, 10, 0), pp=(10, 10, 10, 0)), vals={"move": 2})
    f.nodes["move"] = move_menu(lambda f: "t1", nmoves=3)
    r = a.battle_turn({"move": 1})
    assert r["reason"] == "turn" and f.unexpected == []
    assert f.keys()[:4] == ["A", "Up", "Right", "A"]


def test_zero_pp_refused_no_press():
    f, a = mk(simple_turn(), player=bmon(255, moves=(10, 45, 0, 0), pp=(0, 40, 0, 0)))
    r = a.battle_turn({"move": 0})
    assert r["status"] == "failed" and r["reason"] == "illegal_action"
    assert f.presses == [] and r["steps"] == 0
    assert "PP" in r["hint"]


def test_illegal_actions_refused_before_any_press():
    for action in ({"move": 2}, {"move": 4}, {"switch": 1}, {"switch": 0}, {"switch": 3}, {"switch": 9}, {"bogus": 1}):
        # slot 1 is fainted, 0 is the active mon (by personality), 3 and 9 are empty
        f, a = mk(simple_turn(), party=PARTY4, player=bmon(255, personality=PARTY4[0]["personality"]))
        r = a.battle_turn(action)
        assert r["status"] == "failed" and r["reason"] in ("illegal_action", "bad_action"), (action, r)
        assert f.presses == [], action


def test_switch_to_a_healthy_bench_mon_needs_party_menu_discovery():
    f, a = mk(simple_turn(), party=PARTY4)
    r = a.battle_turn({"switch": 2})
    assert r["status"] == "failed" and r["reason"] == "not_discovered" and f.presses == []


def test_run_refused_in_trainer_battle():
    f, a = mk(simple_turn(), trainer=True)
    r = a.battle_turn({"run": True})
    assert r["status"] == "failed" and r["reason"] == "illegal_action" and f.presses == []


def test_a_run_the_odds_read_as_blocked_is_refused_with_nothing_pressed(monkeypatch):
    """Follow-up item 4 (live B: Arena Trap, Wrap): battle_preview's run said blocked, yet RUN was pressed."""
    seen = []
    monkeypatch.setattr(actor_mod, "wild_run", lambda st, rules, tries: seen.append(tries) or
                        {"chance": 0.0, "blocked": "the foe's Arena Trap (you are on the ground)"})
    f, a = mk(simple_turn(), vals={"act": 3})
    r = a.battle_turn({"run": True})
    assert (r["status"], r["reason"]) == ("failed", "illegal_action") and f.presses == [], r
    assert "Arena Trap" in r["hint"] and len(seen) == 1
    monkeypatch.setattr(actor_mod, "wild_run", lambda st, rules, tries: {"chance": None, "unknown": "unread"})
    f, a = mk(simple_turn(), vals={"act": 3})
    assert a.battle_turn({"run": True})["reason"] != "illegal_action" and f.presses     # unknown: the game judges


def test_no_pp_left_struggles_through_fight_and_one_empty_move_is_refused():
    n = simple_turn({"act": act(lambda f: {0: "nomoves"}.get(f.vals["act"])),
                     "nomoves": text("HOTWINGS has no\nmoves left!", "t1")})
    f, a = mk(n, player=bmon(255, pp=(0, 0, 0, 0)), vals={"act": 1})
    r = a.battle_turn({"move": 1})
    assert r["status"] == "done" and r["struggle"] is True, r
    assert f.keys()[:2] == ["Left", "A"] and "move" not in f.visited      # FIGHT only, no move menu
    f, a = mk(simple_turn(), player=bmon(255, pp=(0, 5, 0, 0)))
    r = a.battle_turn({"move": 0})
    assert r["reason"] == "illegal_action" and "0 PP" in r["hint"] and f.presses == []


def test_encore_fight_runs_the_turn_with_no_move_menu_and_reports_it():
    """Notes item 96 (tides-04 e001014-e001024): Encore-locked, A on FIGHT opened no move menu, the game used the
    locked move and the turn played; grind and battle_turn said "nothing further was pressed"."""
    n = simple_turn({"act": act(lambda f: {0: "enc"}.get(f.vals["act"])),
                     "enc": text("HOTWINGS used\nTackle!", "t2")})
    f, a = mk(n, player=bmon(255, moves=FOUR, pp=(10, 10, 10, 10)), vals={"act": 0})
    turn = a.conditions.turn
    r = a.battle_turn({"move": 1})                       # grind's call: Growl asked, Tackle forced
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert "move" not in f.visited and f.keys()[0] == "A"
    assert r["forced"]["move"] == "Tackle" and r["forced"]["asked"] == "Growl", r
    assert "used Tackle" in r["hint"] and a.conditions.turn == turn + 1


def test_fight_with_no_move_menu_and_no_turn_text_says_what_was_pressed():
    n = simple_turn({"act": act(lambda f: {0: "limbo"}.get(f.vals["act"])),
                     "limbo": {"text": "What will\nHOTWINGS do?"}})
    f, a = mk(n, vals={"act": 0})
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"]) == ("failed", "menu_desync"), r
    assert "A on FIGHT was pressed" in r["hint"] and "advance" in r["hint"] and f.keys() == ["A"]


def test_preview_warns_of_an_encore_lock():
    from pipeline.battle.condition_rules import warnings
    from pipeline.battle.conditions import Conditions, Entry
    c = Conditions()
    c.vol["you"]["encore"] = Entry(turns=2, move="Tackle")
    w = warnings(c, {"you": "your Barnacle"})
    assert any("Encore" in x and "Tackle" in x and "FIGHT" in x for x in w), w


def test_catch_refused_but_run_allowed_while_trainer_flag_unknown():
    """A new ROM reads no battle kind until the first trainer battle: catch stays refused (nothing pressed), run is
    allowed (in a trainer battle the game itself refuses RUN with harmless text)."""
    f, a = mk(simple_turn(), trainer_flags=False, vals={"act": 3})
    r = a.catch("Poké Ball")
    assert r["status"] == "failed" and r["reason"] == "illegal_action" and "unknown" in r["hint"], r
    assert f.presses == []
    r = a.battle_turn({"run": True})
    assert r.get("reason") != "illegal_action" and f.presses, r


def _run_actor(pages):
    """A wild battle whose RUN shows `pages`, then the action menu again (no escape)."""
    n = simple_turn()
    names = [f"r{i}" for i in range(len(pages))]
    for i, (k, line) in enumerate(zip(names, pages)):
        n[k] = text(line, names[i + 1] if i + 1 < len(names) else "act2")
    n["run"] = n[names[0]]
    f, a = mk(n, vals={"act": 3})
    a.log_battle = lambda: {"turn": 1, "steps": [], "complete": True}     # this battle began under this server
    return a


def test_run_tries_count_only_runs_that_played_a_turn():
    a = _run_actor(["Can't escape!"])                    # refused at the menu: one line, no turn
    assert a.battle_turn({"run": True})["reason"] == "turn" and a._run_tries == 0
    a = _run_actor(["Can't escape!", "Wild Wurmple used Tackle!"])     # a failed try: the foe's turn follows
    a.battle_turn({"run": True})
    assert a._run_tries == 1
    a._reset_battle()
    assert a._run_tries == 0
    f, a = mk(simple_turn(), vals={"act": 3})
    a.log_battle = lambda: {"turn": 1, "steps": [], "complete": True}
    a.battle_turn({"run": True})                         # it got away: the battle ended and reset
    assert a._run_tries == 0


@pytest.mark.parametrize("pages, hurt, tries", [
    (["You couldn't get away!"], False, 1),                                 # e000654: the foe's own line was not read
    (["You couldn't get away!", "Wild Wurmple used Tackle!"], True, 1),
    (["Can't escape!"], True, 1),                                           # one text for both: the lost HP tells
    (["You can't escape!"], False, 0), (["Wild Wurmple prevents escape with Shadow Tag!"], False, 0),
    (["No! There's no running from a Trainer battle!"], False, 0)])
def test_a_played_failed_run_is_one_try_in_its_own_result_and_a_refused_one_none(monkeypatch, pages, hurt, tries):
    monkeypatch.setattr(actor_mod, "battle_preview", lambda st, tb, calc, run_tries=None, **kw: {"run": {"tries": run_tries}})
    a = _run_actor(pages)
    a.calc = NS()
    if hurt:
        a.client.nodes["act"] = act(lambda f: setattr(f, "player", bmon(255, hp=3)) or "run")
    r = a.battle_turn({"run": True})
    assert r["reason"] == "turn" and r["state_summary"]["run"] == {"tries": tries} and a._run_tries == tries
    assert a.conditions.turn == 1 + tries


def test_a_refused_run_does_not_end_the_turn_and_no_page_makes_tries_unknown():
    a = _run_actor(["Can't escape!"])
    a.battle_turn({"run": True})
    assert a.conditions.turn == 1                        # no turn played: weather, screens, the count stay
    a = _run_actor(["Can't escape!", "Wild Wurmple used Tackle!"])
    a.battle_turn({"run": True})
    assert a.conditions.turn == 2
    a._run_try(actor_mod.Call(goal={"run": True}), {"status": "done", "reason": "turn"})   # every page missed
    assert a._run_tries is None


def test_battle_state_reads_memory_traps_and_the_first_battle_flag(monkeypatch):
    from pipeline.rom.profile import Symbol
    from tests.helpers.fake_battle import FLAGS
    seen = []
    monkeypatch.setattr(actor_mod, "battle_preview", lambda st, tb, calc, **kw: seen.append(st) or {})
    f, a = mk(simple_turn())
    a.calc = NS()
    a.profile.symbols["gStatuses3"] = Symbol(0x100, 16, ["t"])
    read = a.client.read
    a.client.read = lambda addr, n: ((1 << 10).to_bytes(4, "little") if addr == 0x100 else
                                     (1 << 4).to_bytes(4, "little") if addr == FLAGS else read(addr, n))
    a.preview()
    assert seen[-1].player.volatile["ingrain"] is True and seen[-1].field["first_battle"] is True


def test_run_tries_unknown_at_a_restart():
    f, a = mk(simple_turn(), vals={"act": 3})            # an open battle at a restart, no log
    a.log_battle = lambda: None
    a._restore_turn()
    assert a._run_tries is None
    f, a = mk(simple_turn(), vals={"act": 3})            # a log with calls before the restart: their runs are unknown
    a.log_battle = lambda: {"turn": 2, "steps": [{"lines": ["x"], "ended": True}], "complete": True}
    a._restore_turn()
    assert a._run_tries is None


def test_ram_traps_read_memory_over_text_or_say_unknown():
    from pipeline.rom.profile import Symbol
    f, a = mk(simple_turn())
    st = NS(player=NS(volatile={}), field={})
    words = {0x100: (1 << 10).to_bytes(4, "little"), 0x200: (1 << 11).to_bytes(4, "little")}
    a.client.read = lambda addr, n: words[addr]
    a.profile.symbols["gStatuses3"] = Symbol(0x100, 16, ["t"])
    a.profile.symbols["gFieldStatuses"] = Symbol(0x200, 4, ["t"])
    a._ram_traps(st)
    assert {k for k, v in st.player.volatile.items() if v} == {"ingrain"} and st.player.volatile["sky_dropped"] is False and st.field == {"fairy_lock": True}
    del a.profile.symbols["gStatuses3"], a.profile.symbols["gFieldStatuses"]
    st = NS(player=NS(volatile={}), field={})
    a._ram_traps(st)
    assert st.player.volatile == {} and st.field == {}          # the text tier, whole: nothing to add
    a._items_unread = True                                      # a restart lost the text
    a.conditions.feed("HOTWINGS planted its roots!")
    assert "ingrain" in a.conditions.vol["you"]                 # the text after the restart has it
    a._ram_traps(st)
    assert "ingrain" not in st.player.volatile                  # the text tier keeps it (merged later)
    assert st.player.volatile.get("sky_dropped", 0) is None and st.field == {"fairy_lock": None}


def test_not_my_turn_when_not_at_action_menu():
    f, a = mk(simple_turn(), start="t1")
    r = a.battle_turn({"move": 0})
    assert r["status"] == "failed" and r["reason"] == "not_my_turn" and f.presses == []


def test_menu_desync_detected():
    n = simple_turn()
    n["act"] = act(lambda f: "move", cursor_valid=(0,))      # the game ignores Right/Down
    f, a = mk(n, vals={"act": 0})
    r = a.battle_turn({"run": True})
    assert r["status"] == "failed" and r["reason"] == "menu_desync"
    assert "A" not in f.keys() and len(f.keys()) == 1


def test_move_menu_never_opened_stops_without_a_second_press():
    n = simple_turn()
    n["act"] = act(lambda f: None)                            # A does nothing
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert r["status"] == "failed" and r["reason"] == "menu_desync"
    assert f.keys() == ["A"]


def test_timeout_after_3000_frames():
    n = simple_turn()
    n["t1"] = text("Endless text", "t1")
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert r["status"] == "failed" and r["reason"] == "timeout"
    assert f.frame >= 3000 and f.frame < 3200 and "B" not in f.keys()
    assert "no new battle text for" in r["hint"] and r["state_summary"]["quiet_frames"] >= 3000, r


def test_locked_move_turns_past_3000_frames_do_not_time_out():
    """Audit r4 #12, notes item 184: a Rollout lock plays turns with no action menu; new pages keep the call alive."""
    n = simple_turn()
    n["t1"] = text("HOTWINGS used Ember!", "r0")
    for i in range(25):                                   # a new page every 200 frames, 5000 frames in all
        n[f"r{i}"] = {"text": f"Rollout page {i}.", "on": {"A": None}, "auto": (200, f"r{i + 1}" if i < 24 else "act2")}
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert f.frame >= 5000 and "B" not in f.keys()


def test_text_that_alternates_forever_hits_the_hard_cap():
    n = simple_turn()
    n["t1"] = {"text": "Page one.", "on": {"A": None}, "auto": (100, "t2")}
    n["t2"] = {"text": "Page two.", "on": {"A": None}, "auto": (100, "t1")}
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"]) == ("failed", "timeout"), r
    assert actor_mod.MAX_CALL_FRAMES <= f.frame < actor_mod.MAX_CALL_FRAMES + 200 and "kept changing" in r["hint"]
    assert "Page one." not in r["hint"] and r["lines"], r          # the pages ride in `lines`, not the hint
    assert "B" not in f.keys()


def test_action_still_at_menu_after_a_waits_then_fails_instead_of_claiming_a_turn():
    n = simple_turn()
    n["move"] = move_menu(lambda f: "act")                    # A returns to the action menu, nothing happened
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert r["status"] == "failed" and r["reason"] == "menu_desync"


# -- post-battle loop ------------------------------------------------------------------------
def win_nodes(after_exp):
    n = simple_turn()
    n["t2"] = text("Wild Wurmple fainted!", "exp1")
    n["exp1"] = text("HOTWINGS gained 30 EXP. Points!", "exp2")
    n["exp2"] = text("SIDEKICK gained 15 EXP. Points!", "lv1")
    n["lv1"] = text("HOTWINGS grew to\nLV. 6!", "stats1")
    n["stats1"] = text("HP +2\nATK +1", "stats2")
    n["stats2"] = text("HP 22\nATK 12", "learn1")
    n["learn1"] = text("HOTWINGS learned\nEmber!", "lv2")
    n["lv2"] = text("HOTWINGS grew to\nLV. 7!", "stats3")
    n["stats3"] = text("HP +2", "stats4")
    n["stats4"] = text("HP 24", "learn2")
    n["learn2"] = text("HOTWINGS learned\nSurf!", after_exp)
    return n


def test_post_battle_multi_level_and_moves():
    n = win_nodes("fade")
    n["fade"], n["over"] = FADE, OVER
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert r["status"] == "done" and r["reason"] == "battle_won", r
    assert set(f.keys()) == {"A"} and f.unexpected == []
    assert f.cur == "over" and f.presses[-1][0] != "over"
    types = [e["type"] for e in r["new_events"] if e["type"] != "hits"]
    assert any(e["type"] == "hits" and e["hits"] for e in r["new_events"])     # the last turn keeps its hits
    assert types.count("level_up") == 2 and types.count("move_learned") == 2 and types[-1] == "battle_end"
    assert {"type": "level_up", "mon": "HOTWINGS", "level": 7} in r["new_events"]
    ml = [e for e in r["new_events"] if e["type"] == "move_learned"]
    assert ml[0]["learned"] == "Ember" and ml[0]["forgot"] is None and ml[0]["reason"] == "free slot"
    assert "grew to LV. 7!" in r["hint"]


def test_no_b_after_ko():
    n = win_nodes("fade")
    n["fade"], n["over"] = FADE, OVER
    f, a = mk(n)
    a.battle_turn({"move": 0})
    assert "B" not in f.keys()


def full_moveset_nodes(prompt_ctrl="yesno"):
    n = win_nodes("fade")
    n["learn1"] = text("HOTWINGS is trying to\nlearn Ember.", "cant")
    n["cant"] = text("But, HOTWINGS can't learn\nmore than four moves.", "prompt")
    n["prompt"] = {"ctrl": prompt_ctrl, "text": "Delete a move to make\nroom for Ember?", "on": {}}
    n["fade"], n["over"] = FADE, OVER
    return n


@pytest.mark.parametrize("yes_no", [True, False])
def test_learn_move_full_moveset_interrupts(yes_no, monkeypatch):
    seen = []
    monkeypatch.setattr(actor_mod, "move_learn_packet",
                        lambda mon, mid, tb, rules=None, **kw: seen.append((mon.nickname, mid)) or {"packet": "L"})
    f, a = mk(full_moveset_nodes("yesno" if yes_no else "busy"), party=PARTY4, yes_no=yes_no,
              player=bmon(255, moves=FOUR, pp=(10, 10, 10, 10)))
    r = a.battle_turn({"move": 0})
    assert r["status"] == "interrupted" and r["reason"] == "choice_prompt" and r["prompt_kind"] == "learn_move"
    assert r["packet"] == {"packet": "L"} and seen == [("HOTWINGS", 52)]    # test_learn_move_packet_in_interrupt
    assert f.cur == "prompt" and f.keys()[-1] == "A" and f.presses[-1][0] == "cant"   # nothing pressed at the prompt
    assert "Delete a move" in r["text"]


def test_learn_move_prompt_without_party_mon_has_no_packet():
    f, a = mk(full_moveset_nodes(), party=[dict(PARTY4[0], nickname="SOMEONE")], yes_no=True)
    r = a.battle_turn({"move": 0})
    assert r["reason"] == "choice_prompt" and r["prompt_kind"] == "learn_move" and r["packet"] is None
    assert "packet_note" in r


def test_evolution_interrupts_then_allow(monkeypatch):
    calls = []
    monkeypatch.setattr(actor_mod, "evolution_packet",
                        lambda mon, a_, b_, tb: calls.append((mon.nickname, a_, b_)) or {"packet": "E"})
    n = win_nodes("evo")
    n["evo"] = {"cb2": "evo", "vartext": "What?\nHOTWINGS is evolving!", "on": {"A": "evo2", "B": "evo_x"}}
    n["evo2"] = {"cb2": "evo", "vartext": "Congratulations! Your HOTWINGS\nevolved into Sp256!", "on": {"A": "fade"}}
    n["evo_x"] = {"cb2": "evo", "vartext": "Huh? HOTWINGS\nstopped evolving!", "on": {"A": "fade"}}
    n["fade"], n["over"] = FADE, OVER
    t = tables()
    t.evolutions = lambda sid: [{"method": 4, "param": 16, "target": 256}] if sid == 255 else []
    f = FakeBattle(n, "act")
    a = BattleActor(f, make_profile(("over", "battle")), t, reader=f.reader)
    r = a.battle_turn({"move": 0})
    assert r["status"] == "interrupted" and r["reason"] == "evolution"
    assert r["observed_callback2"] == CB2["evo"] and r["packet"] == {"packet": "E"}
    assert r["from"] == "Sp255" and r["to"] == "Sp256" and calls == [("HOTWINGS", 255, 256)]
    before = len(f.presses)
    r2 = a.battle_turn({"evolution": "allow"})
    assert r2["status"] == "done" and r2["reason"] == "battle_won", r2
    assert [k for _, k in f.presses[before:]] == ["A", "A"] and "B" not in f.keys()
    ev = [e for e in r2["new_events"] if e["type"] == "evolution"]
    assert ev and ev[0]["decision"] == "allow" and ev[0]["from"] == "Sp255"


def test_second_evolution_in_a_row_is_asked_before_any_press_on_its_scene():
    n = win_nodes("evo")
    n["evo"] = {"cb2": "evo", "vartext": "What?\nHOTWINGS is evolving!", "on": {"A": "evo2"}}
    n["evo2"] = {"cb2": "evo", "vartext": "HOTWINGS evolved into Sp256!", "on": {"A": "evo_b"}}
    n["evo_b"] = {"cb2": "evo", "vartext": "What?\nSIDEKICK is evolving!", "on": {"A": "evo_b2", "B": "evo_bx"}}
    n["evo_b2"] = {"cb2": "evo", "vartext": "SIDEKICK evolved into Sp257!", "on": {"A": "fade"}}
    n["evo_bx"] = {"cb2": "evo", "vartext": "Huh? SIDEKICK\nstopped evolving!", "on": {"A": "fade"}}
    n["fade"], n["over"] = FADE, OVER
    party = [dict(PARTY4[0], hp=18), dict(PARTY4[1], hp=20)]
    t = tables()
    t.evolutions = lambda sid: [{"method": 4, "param": 16, "target": sid + 1}] if sid in (255, 256) else []
    f = FakeBattle(n, "act", party=party)
    a = BattleActor(f, make_profile(("over", "battle")), t, reader=f.reader)
    assert a.battle_turn({"move": 0})["reason"] == "evolution"
    before = len(f.presses)
    r2 = a.battle_turn({"evolution": "allow"})
    assert r2["status"] == "interrupted" and r2["reason"] == "evolution" and r2["mon"] == "SIDEKICK", r2
    assert f.cur == "evo_b" and [k for _, k in f.presses[before:]] == ["A", "A"]   # nothing pressed on SIDEKICK's
    assert [e["personality"] for e in r2["new_events"] if e["type"] == "evolution"] == [0x11111111]
    r3 = a.battle_turn({"evolution": "cancel"})
    assert r3["status"] == "done" and r3["reason"] == "battle_won", r3
    ev = [e for e in r3["new_events"] if e["type"] == "evolution"]
    assert [(e["decision"], e["from"], e["personality"]) for e in ev] == [("cancel", "Sp256", 0x22222222)]


def test_evolution_allow_stops_at_the_learn_move_question_inside_the_scene():
    n = win_nodes("evo")
    n["evo"] = {"cb2": "evo", "vartext": "What?\nHOTWINGS is evolving!", "on": {"A": "evo2"}}
    n["evo2"] = {"cb2": "evo", "vartext": "HOTWINGS evolved into Sp256!", "on": {"A": "evo3"}}
    n["evo3"] = {"cb2": "evo", "vartext": "Delete a move to make\nroom for Ember?", "on": {"A": "fade"}}
    n["fade"], n["over"] = FADE, OVER
    f, a = mk(n)
    assert a.battle_turn({"move": 0})["reason"] == "evolution"
    r = a.battle_turn({"evolution": "allow"})
    assert r["status"] == "interrupted" and r["reason"] == "choice_prompt" and r["prompt_kind"] == "learn_move", r
    assert f.cur == "evo3" and f.unexpected == []          # the Yes/No question was never answered


def test_evolution_cancel_presses_b_once():
    n = win_nodes("evo")
    n["evo"] = {"cb2": "evo", "vartext": "What?\nHOTWINGS is evolving!", "on": {"A": "evo2", "B": "evo_x"}}
    n["evo2"] = {"cb2": "evo", "vartext": "Congratulations!", "on": {"A": "fade"}}
    n["evo_x"] = {"cb2": "evo", "vartext": "Huh? HOTWINGS\nstopped evolving!", "on": {"A": "fade"}}
    n["fade"], n["over"] = FADE, OVER
    f, a = mk(n)
    a.battle_turn({"move": 0})
    before = len(f.presses)
    r = a.battle_turn({"evolution": "cancel"})
    assert r["status"] == "done", r
    assert [k for _, k in f.presses[before:]] == ["B", "A"]
    assert [e["decision"] for e in r["new_events"] if e["type"] == "evolution"] == ["cancel"]


def test_evolution_cancel_holds_b_through_the_scene_until_it_stops():
    """Live (task 24 check 6): B taps before the sprite cycle did not stop it; the game stops an evolution only while
    B is held during the cycle. B is held in steps, read between, and released once "stopped evolving" shows."""
    n = win_nodes("evo")
    # the intro outlasts the old three taps (~160 frames); B counts only once the sprite cycle runs, and only held
    n["evo"] = {"cb2": "evo", "vartext": "What?\nHOTWINGS is evolving!", "auto": (200, "cycle")}
    n["cycle"] = {"cb2": "evo", "vartext": "What?\nHOTWINGS is evolving!",
                  "on": {"B": lambda f: "evo_x" if f.holds[-1][3] == 0 and f.holds[-2][1:] == ("B", 30, 0) else None},
                  "auto": (1000, "evo2")}
    n["evo2"] = {"cb2": "evo", "vartext": "Congratulations! Your HOTWINGS\nevolved into Sp256!", "on": {"A": "fade"}}
    n["evo_x"] = {"cb2": "evo", "vartext": "Huh? HOTWINGS\nstopped evolving!", "on": {"A": "fade"}}
    n["fade"], n["over"] = FADE, OVER
    f, a = mk(n)
    assert a.battle_turn({"move": 0})["reason"] == "evolution"
    before = len(f.holds)
    r = a.battle_turn({"evolution": "cancel"})
    assert r["status"] == "done" and "evo_x" in f.visited and "evo2" not in f.visited, r
    held = f.holds[before:]
    assert held[-1][1] == "A" and [h[1] for h in held[:-1]] == ["B"] * (len(held) - 1)
    assert all(h[2:] == (30, 0) for h in held[:-1])          # B held for the step, never let go between steps
    assert sum(h[2] for h in held[:-1]) >= 200                # down from the intro into the cycle
    assert r["evolution"] == {"asked": "cancel", "evolved": False, "species": None}
    ev = [e for e in r["new_events"] if e["type"] == "evolution"]
    assert ev[0]["decision"] == "cancel" and ev[0]["evolved"] is False


def test_evolution_cancel_the_game_ignored_is_logged_as_the_evolution_with_its_move():
    """Live (task 24 check 6): Torchic became Combusken after a cancel and learned Double Kick; the log said
    decision "cancel" and had no move_learned. The party RAM decides what is logged."""
    n = win_nodes("evo")
    evolved = [dict(nickname="HOTWINGS", species=256, moves=(10, 45, 22, 0), pp=(32, 40, 25, 0), hp=18, max_hp=20,
                    level=7, personality=0x11111111)]
    n["evo"] = {"cb2": "evo", "vartext": "What?\nHOTWINGS is evolving!", "auto": (200, "evo2")}
    n["evo2"] = {"cb2": "evo", "vartext": "Congratulations! Your HOTWINGS\nevolved into Sp256!", "on": {"A": "evo3"}}
    n["evo3"] = {"cb2": "evo", "vartext": "HOTWINGS learned\nVine Whip!", "party": evolved, "on": {"A": "fade"}}
    n["fade"], n["over"] = FADE, OVER
    f, a = mk(n)
    assert a.battle_turn({"move": 0})["reason"] == "evolution"
    r = a.battle_turn({"evolution": "cancel"})
    assert r["status"] == "done", r
    assert r["evolution"] == {"asked": "cancel", "evolved": True, "species": "Sp256"}
    ev = [e for e in r["new_events"] if e["type"] == "evolution"]
    assert len(ev) == 1 and "decision" not in ev[0] and ev[0]["asked"] == "cancel" and ev[0]["evolved"] is True
    assert ev[0]["to_species"] == 256 and ev[0]["personality"] == 0x11111111
    ml = [e for e in r["new_events"] if e["type"] == "move_learned" and e["learned"] == "Vine Whip"]
    assert ml == [{"type": "move_learned", "mon": "HOTWINGS", "learned": "Vine Whip", "forgot": None,
                   "reason": "learned in the evolution scene", "move_slot": 2, "personality": 0x11111111}]
    assert ("evo2", "B") not in f.presses                   # B released at the end text


def test_evolution_decision_without_evolution_screen_is_refused():
    f, a = mk(simple_turn())
    r = a.battle_turn({"evolution": "allow"})
    assert r["status"] == "failed" and r["reason"] == "not_my_turn" and f.presses == []


def test_evolution_recognised_by_known_signature():
    n = win_nodes("evo")
    n["evo"] = {"cb2": "evo", "vartext": "", "on": {"A": "fade"}}
    n["fade"], n["over"] = FADE, OVER
    f, a = mk(n, known=("over", "battle", "evo"))
    r = a.battle_turn({"move": 0})
    assert r["reason"] == "evolution" and f.presses[-1][1] == "A" and f.cur == "evo"


def test_unknown_callback_stops_without_press():
    n = win_nodes("odd")
    n["odd"] = {"cb2": "mystery", "text": "stale", "vartext": "Some page", "on": {"A": "fade"}}
    n["fade"], n["over"] = FADE, OVER
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert r["status"] == "interrupted" and r["reason"] == "unknown_screen"
    assert r["observed_callback2"] == CB2["mystery"] and "Some page" in r["text"]
    assert f.cur == "odd" and f.presses[-1][0] != "odd"


def test_known_signature_party_menu_is_choose_switch():
    n = win_nodes("pm")
    n["pm"] = {"cb2": "party", "on": {}}
    f, a = mk(n, known=("over", "battle", "party"))
    r = a.battle_turn({"move": 0})
    assert r["status"] == "interrupted" and r["reason"] == "choose_switch"


def test_pokedex_page_gets_only_a_when_known():
    n = win_nodes("dex")
    n["dex"] = {"cb2": "dex", "on": {"A": "fade"}}
    n["fade"], n["over"] = FADE, OVER
    f, a = mk(n, known=("over", "battle", "dex"))
    r = a.battle_turn({"move": 0})
    assert r["status"] == "done" and set(f.keys()) == {"A"}
    f2, a2 = mk(dict(n), known=("over", "battle"))
    r2 = a2.battle_turn({"move": 0})
    assert r2["reason"] == "unknown_screen" and r2["observed_callback2"] == CB2["dex"]


def test_trainer_win_dialogue_hint():
    n = win_nodes("fade")
    n["fade"] = {"text": "", "auto": (40, "over")}
    n["over"] = {"cb2": "over", "gmode": "dialogue", "gtext": "RIVAL: Well played."}
    f, a = mk(n, trainer=True)
    r = a.battle_turn({"move": 0})
    assert r["status"] == "done" and r["reason"] == "battle_won"
    assert "dialogue open" in r["hint"] and "RIVAL: Well played." in r["hint"]
    # task-24 live, fault 20: in the order it happened, the turn's battle lines before the message after the battle
    assert r["hint"].index(r["lines"][0]) < r["hint"].index("dialogue open") < r["hint"].index("RIVAL: Well played.")
    assert "B" not in f.keys() and f.presses[-1][0] != "over"


def test_use_next_pokemon_prompt():
    n = simple_turn()
    n["t2"] = text("HOTWINGS fainted!", "next")
    n["next"] = {"ctrl": "yesno", "text": "Use next POKéMON?", "on": {}}
    f, a = mk(n, yes_no=True)
    r = a.battle_turn({"move": 0})
    assert r["status"] == "interrupted" and r["reason"] == "choice_prompt" and r["prompt_kind"] == "use_next"
    assert "B" not in f.keys() and f.cur == "next"
    n["next"]["ctrl"] = "busy"                                  # still recognised from the text alone
    f, a = mk(n)
    assert a.battle_turn({"move": 0})["prompt_kind"] == "use_next"


def test_battle_end_reports_outcome():
    f, a = mk(simple_turn(), vals={"act": 3})
    r = a.battle_turn({"run": True})
    assert (r["status"], r["reason"]) == ("done", "ran")
    n = win_nodes("fade")
    n["fade"], n["over"] = FADE, OVER
    f, a = mk(n)
    assert a.battle_turn({"move": 0})["reason"] == "battle_won"
    n = simple_turn()
    n["t2"] = text("HOTWINGS fainted!", "lose")
    n["lose"] = text("TRAINER is out of usable\nPOKéMON!", "fade")
    n["fade"], n["over"] = FADE, OVER
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"]) == ("done", "battle_lost")
    n["lose"] = text("HOTWINGS fainted!", "fade")                # lost detected from an all-fainted party too
    f, a = mk(n, party=[dict(PARTY4[1])])
    assert a.battle_turn({"move": 0})["reason"] == "battle_lost"
    ends = [e for e in r["new_events"] if e["type"] == "battle_end"]
    assert ends and ends[0]["outcome"] == "lost"


def forced_out_tables():
    t = tables()
    t.move_names = {**NAMES, 18: "Whirlwind", 46: "Roar"}
    t.move = lambda i: NS(name=t.move_names.get(i, f"Mv{i}"), type=11, category=1, power=40, accuracy=100,
                          effect_name="EFFECT_ROAR" if i in (18, 46) else "EFFECT_HIT")
    return t


@pytest.mark.parametrize("line,outcome,move", [("Wild Tropius used\nWhirlwind!", "foe_fled", "Whirlwind"),
                                               ("HOTWINGS used\nRoar!", "ran", "Roar")])
def test_wild_battle_ended_by_a_forced_switch_is_fled_or_ran(line, outcome, move):
    n = simple_turn()
    n["t1"] = text(line, "fade")
    f = FakeBattle(n, "act")
    a = BattleActor(f, make_profile(("over", "battle")), forced_out_tables(), reader=f.reader)
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"], r["ended_by"]) == ("done", outcome, move), r
    end = [e for e in r["new_events"] if e["type"] == "battle_end"][0]
    assert (end["outcome"], end["ended_by"]) == (outcome, move)


def test_forced_switch_move_before_other_text_or_in_a_trainer_battle_is_not_an_end():
    n = simple_turn()
    n["t1"] = text("Wild Tropius used\nWhirlwind!", "t2")
    n["t2"] = text("HOTWINGS used\nEmber!", "fade")              # the last move line decides
    f = FakeBattle(n, "act")
    a = BattleActor(f, make_profile(("over", "battle")), forced_out_tables(), reader=f.reader)
    r = a.battle_turn({"move": 0})
    assert r["reason"] == "outcome_unknown" and "ended_by" not in r
    n["t2"] = text("Foe Tropius used\nWhirlwind!", "fade")
    f = FakeBattle(n, "act", trainer=True)
    a = BattleActor(f, make_profile(("over", "battle")), forced_out_tables(), reader=f.reader)
    assert a.battle_turn({"move": 0})["reason"] == "battle_won"


def test_ended_requires_stable_overworld_and_no_press_after():
    n = win_nodes("flick")
    n["flick"] = {"cb2": "over", "auto": (10, "back")}                # overworld for only 10 frames
    n["back"] = {"text": "More text", "on": {"A": "fade"}}
    n["fade"], n["over"] = FADE, OVER
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert r["reason"] == "battle_won"
    assert "back" in f.visited and f.presses[-1][0] == "back"          # kept going after the flicker
    assert all(node != "over" for node, _ in f.presses)                # nothing pressed in the overworld
    n2 = simple_turn()
    n2["t2"] = text("done", "ow")
    n2["ow"] = {"cb2": "over", "on": {}}
    f, a = mk(n2)
    a.battle_turn({"move": 0})
    assert f.unexpected == []                                          # test_no_press_after_ended
    assert f.presses[-1][0] != "ow"


def test_field_tracker_feeds_the_preview_state():
    n = simple_turn()
    n["t1"] = text("A sandstorm kicked up!", "t2")
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert a.field.export()["weather"] == "sand"
    assert r["state_summary"]["field"]["weather"] == "sand"


def test_state_summary_uses_preview_when_calc_available(monkeypatch):
    monkeypatch.setattr(actor_mod, "battle_preview",
                        lambda st, tb, calc, **kw: {"preview": True, "weather": st.field["weather"]})
    f = FakeBattle(simple_turn(), "act")
    a = BattleActor(f, make_profile(), tables(), calc=NS(), reader=f.reader)
    r = a.battle_turn({"move": 0})
    assert r["state_summary"] == {"preview": True, "weather": None, "phase": "action_menu"}


@pytest.mark.parametrize("pers, want", [(PARTY4[0]["personality"], 255), (0x99999999, None)])
def test_preview_takes_our_friendship_from_the_party_mon_matched_by_personality(monkeypatch, pers, want):
    """gBattleMons has no friendship in the Seaglass layout: our Return power comes from the party mon."""
    from pipeline.battle.preview import to_calc_move
    seen = {}
    monkeypatch.setattr(actor_mod, "battle_preview", lambda st, tb, calc, **kw: seen.setdefault("st", st))
    party = [dict(PARTY4[0], friendship=255)] + PARTY4[1:]
    f, a = mk(simple_turn(), party=party, player=bmon(255, personality=pers))
    a.calc = NS()
    a.battle_turn({"move": 0})
    assert seen["st"].player.friendship == want
    ret = to_calc_move({"name": "Return", "type": "Normal", "category": "Physical", "power": 1,
                        "effect_name": "EFFECT_RETURN"}, mon=seen["st"].player)
    assert ret.get("unknown") if want is None else ret["overrides"]["basePower"] == 102


# -- advance (battle intro) ---------------------------------------------------------------------
def intro_nodes():
    n = simple_turn()
    n["intro"] = text("Wild Wurmple appeared!", "intro2")
    n["intro2"] = text("Go! HOTWINGS!", "act")
    return n


def test_advance_through_intro_to_action_menu():
    f, a = mk(intro_nodes(), start="intro")
    r = a.battle_turn({"move": 0})
    assert r["status"] == "failed" and r["reason"] == "not_my_turn" and f.presses == []
    assert "battle_turn({'advance': true}) first" in r["hint"]
    r = a.battle_turn({"advance": True})
    assert r["status"] == "done" and r["reason"] == "turn", r
    assert f.keys() == ["A", "A"] and f.cur == "act" and "appeared" in r["hint"]
    assert a.field.export()["counters"]["weather"] is None and f.unexpected == []


def test_advance_at_action_menu_no_press():
    f, a = mk(simple_turn())
    r = a.battle_turn({"advance": True})
    assert r["status"] == "done" and r["reason"] == "turn" and f.presses == []


def test_advance_stops_at_prompt():
    n = intro_nodes()
    n["intro2"] = text("HOTWINGS fainted!", "next")
    n["next"] = {"ctrl": "yesno", "text": "Use next POKéMON?", "on": {}}
    f, a = mk(n, start="intro", yes_no=True)
    r = a.battle_turn({"advance": True})
    assert r["status"] == "interrupted" and r["prompt_kind"] == "use_next"
    assert f.keys() == ["A", "A"] and "B" not in f.keys()
    f, a = mk(simple_turn(), start="move")                    # an open move menu: its B, then the action menu
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"]) == ("done", "turn") and f.keys() == ["B"], r


# -- transient callbacks ------------------------------------------------------------------------
def transient_nodes(vartext="", auto=True):
    n = win_nodes("trans")
    n["trans"] = {"cb2": "mystery", "vartext": vartext}
    if auto:
        n["trans"]["auto"] = (30, "over")
    n["over"] = OVER
    return n


def test_transient_callback_waits_then_ended():
    f, a = mk(transient_nodes())
    r = a.battle_turn({"move": 0})
    assert r["status"] == "done" and r["reason"] == "battle_won", r
    assert r["transient_callback2"] == [CB2["mystery"]]
    assert all(node != "trans" for node, _ in f.presses) and f.presses[-1][0] != "over"


def test_persistent_unknown_callback_stops():
    f, a = mk(transient_nodes(auto=False))
    r = a.battle_turn({"move": 0})
    assert r["status"] == "interrupted" and r["reason"] == "unknown_screen"
    assert r["observed_callback2"] == CB2["mystery"] and r["transient_callback2"] == [CB2["mystery"]]
    assert all(node != "trans" for node, _ in f.presses)


def test_no_overworld_text_in_battle_log():
    f, a = mk(transient_nodes("What would you like to do?"))
    r = a.battle_turn({"move": 0})
    assert "What would you like" not in r.get("hint", "") and "grew to LV. 7" in r["hint"]


def test_turn_reports_hits():
    f, a = mk(simple_turn(), player=bmon(255, moves=FOUR, pp=(10, 10, 10, 10), name="HOTWINGS"), vals={"act": 0})
    r = a.battle_turn({"move": 0})
    hits = next(e["hits"] for e in r["new_events"] if e["type"] == "hits")
    assert hits[0]["move"] == "Ember" and hits[0]["side"] == "you" and f.unexpected == []


def test_hits_read_the_rom_move_rows_binding_damage_and_self_moves():
    """The actor hands the hit trackers the ROM move rows: a binding move's damage each turn is that move's on the other
    side (live fault 13), a foe's self move is no hit on ours (live fault 14)."""
    class RowTables(FakeTables):
        def move(self, i):
            row = super().move(i)
            row.target, row.secondary = (16 if i == 339 else 0), ([{"effect": 14}] if i == 328 else [])
            return row
    t = RowTables()
    t.move_names = {**NAMES, 328: "Sand Tomb", 339: "Bulk Up"}
    n = simple_turn({"t2": text("Wild Wurmple used Bulk Up!", "t3"), "t3": text("HOTWINGS is hurt by Sand Tomb!", "act2")})
    f = FakeBattle(n, "act", player=bmon(255, moves=FOUR, pp=(10, 10, 10, 10), name="HOTWINGS"), vals={"act": 0})
    a = BattleActor(f, make_profile(("over", "battle")), t, reader=f.reader)
    r = a.battle_turn({"move": 0})
    hits = next(e["hits"] for e in r["new_events"] if e["type"] == "hits")
    assert [(h["move"], h["side"], h["source"]) for h in hits] == [("Ember", "you", "move"), ("Sand Tomb", "foe", "move")]
    assert hits[1]["target"] == "HOTWINGS" and "attacker" in hits[1]["unknown"]      # its use was not seen


def test_failed_call_keeps_its_hits_for_the_next_call():
    f, a = mk(simple_turn(), player=bmon(255, moves=FOUR, pp=(10, 10, 10, 10), name="HOTWINGS"), vals={"act": 0})
    a.hits.feed("HOTWINGS used EMBER!", None)
    a._res(a._begin({}), "failed", "timeout", {})
    r = a._res(a._begin({}), "done", "turn", {})
    assert r["new_events"][0]["hits"][0]["move"] == "EMBER"


def test_text_pages_on_the_idle_controller_are_not_prompts():
    """The controller idles on the same function (the yes/no signature) between text pages; recorded live."""
    n = simple_turn()
    n["t1"] = {"ctrl": "yesno", "text": "HOTWINGS used Ember!", "on": {"A": "t2"}}
    n["t2"] = {"ctrl": "yesno", "text": "Wild Wurmple fainted!", "on": {"A": "t3"}}
    n["t3"] = {"ctrl": "yesno", "text": "Can't escape!", "on": {"A": "act2"}}
    f, a = mk(n, yes_no=True)
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert f.keys()[-3:] == ["A", "A", "A"] and "B" not in f.keys() and not f.unexpected


def test_trainer_lose_text_ending_in_a_question_mark_pages_with_advance():
    """Live (tides-04, School Kid Karen): her defeat line "I'm in shock--I lost?" ends in "?" but is plain text the game
    pages with A (the lose text carries PAUSE_UNTIL_PRESS: gTextPrinters[0] active, waiting for a press)."""
    n = simple_turn()
    n["lose"] = {"ctrl": "yesno", "text": "I'm in shock--I lost?", "pwait": True, "on": {"A": "fade"}}
    n["fade"], n["over"] = FADE, OVER
    f, a = mk(n, start="lose", yes_no=True, printers=True, trainer=True)
    r = a.battle_turn({"advance": True})
    assert r["status"] == "done" and r["reason"] == "battle_won", r
    assert f.keys() == ["A"] and not f.unexpected
    # the same question with the text printer finished (a yes/no box can be up) is a prompt: nothing pressed
    n["lose"]["pwait"] = False
    f, a = mk(n, start="lose", yes_no=True, printers=True, trainer=True)
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"], r["prompt_kind"]) == ("interrupted", "choice_prompt", "yes_no") and f.keys() == []
    # no verified battle_text_wait mark in the profile: unproven, so still an unknown prompt and nothing pressed
    n["lose"]["pwait"] = True
    f, a = mk(n, start="lose", yes_no=True, trainer=True)
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"], r["prompt_kind"]) == ("interrupted", "choice_prompt", "yes_no") and f.keys() == []


def test_the_battle_script_decides_the_yes_no_prompt():
    """With profile.mechanics.battle_prompts the box is read from the battle script (opcode + state 1); a '?' line
    during another command is a text page (record live fault 6), and the stop names its basis."""
    n = simple_turn()
    n["q"] = {"ctrl": "yesno", "text": "Use next POKéMON?", "script": (0x67, 1, 0)}
    f, a = mk(n, start="q", script=True)
    r = a.battle_turn({"advance": True})
    assert (r["reason"], r["prompt_kind"], r["prompt_basis"]) == ("choice_prompt", "use_next", "script") and f.keys() == []
    assert a.battle_block()["prompt_basis"] == "script"
    n["lose"] = {"ctrl": "yesno", "text": "Hiker Sam and Lass Ann\nwere defeated!?", "script": (0x10, 1, 0),
                 "pwait": True, "on": {"A": "fade"}}         # its page waits for A (the printer reads it)
    n["fade"], n["over"] = FADE, OVER
    f, a = mk(n, start="lose", yes_no=True, trainer=True, script=True, printers=True)
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"]) == ("done", "battle_won") and f.keys() == ["A"], r
    f, a = mk(n, start="lose", yes_no=True, trainer=True)          # no script facts: the text rule stops there
    r = a.battle_turn({"advance": True})
    assert (r["reason"], r["prompt_basis"]) == ("choice_prompt", "text") and f.keys() == []


def test_answer_prompt_yes_with_the_cursor_read_on_no_presses_nothing():
    """Fix wave round 5, item 9 (battle M7): A answers where the cursor is, so "yes" with the cursor on NO answered No
    and logged "yes"."""
    n = simple_turn()
    n["q"] = {"ctrl": "yesno", "text": "Use next POKéMON?", "script": (0x67, 1, 1), "on": {"A": "act", "B": "act"}}
    f, a = mk(n, start="q", script=True)
    r = a.answer_prompt("yes")
    assert (r["status"], r["reason"]) == ("failed", "cursor_on_no") and f.keys() == [], r
    assert "nothing was pressed" in r["hint"]
    f, a = mk(n, start="q", script=True)
    a.answer_prompt("no")                                   # B is No wherever the cursor is
    assert f.keys()[:1] == ["B"]
    n["q"]["script"] = (0x67, 1, 0)
    f, a = mk(n, start="q", script=True)
    a.answer_prompt("yes")
    assert f.keys()[:1] == ["A"]


def test_an_unidentified_box_gets_no_a_with_an_unread_printer():
    """The review's repro: a box no command of ours names (0xFF), and a known question before its box takes input."""
    for node in ({"ctrl": "yesno", "text": "Send it to the PC?", "script": (0xFF, 1, 0), "on": {"A": "act2"}},
                 {"ctrl": "yesno", "text": "Use next POKéMON?", "script": (0x67, 0, 0), "on": {"A": "act2"}}):
        n = simple_turn({"q": node})
        f, a = mk(n, start="q", script=True)
        a.battle_turn({"advance": True})
        assert f.keys() == [], node


def test_a_is_pressed_only_on_a_page_the_printer_holds_for_it():
    """Task 1 measurement: Kaleb's closing "?" line printed (active 1 state 0) before it waited for A; the As that
    reached the action menu (then the bag, items 166/286) were pressed on idle pages that advance by themselves."""
    n = simple_turn()
    n["lose"] = {"ctrl": "yesno", "text": "Have you no compassion\nor pity?", "pwait": b"\x01\x00",
                 "auto": (40, "lose2")}
    n["lose2"] = {"ctrl": "yesno", "text": "Have you no compassion\nor pity?", "pwait": True, "on": {"A": "fade"}}
    f, a = mk(n, start="lose", yes_no=True, printers=True, trainer=True)
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"]) == ("done", "battle_won"), r
    assert f.keys() == ["A"] and not f.unexpected                 # nothing pressed while it printed
    # turn text: one page waits for A, the next advances by itself into the action menu: no A after the first page
    n = simple_turn()
    n["t1"] = text("HOTWINGS used Ember!", "t2", pwait=True)
    n["t2"] = {"text": "Wild Wurmple lost\n20% of HP!", "auto": (60, "act2")}
    f, a = mk(n, printers=True)
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert f.keys() == ["A", "A", "A"] and not f.unexpected       # FIGHT, the move, the waiting page; none on t2
    # no verified battle_text_wait: every text page is pressed, as before (t2 too)
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"]) == ("done", "turn") and ("t2", "A") in f.unexpected, r


def test_an_idle_page_held_past_its_time_gets_an_a():
    """D-057: the level-up stats box waits on the joypad, not the printer (idle), for 2 As under the same text."""
    n = simple_turn()
    n["t1"] = text("HOTWINGS grew to\nLV. 6!", "box1", pwait=True)
    n["box1"] = text("HOTWINGS grew to\nLV. 6!", "box2")
    n["box2"] = text("HOTWINGS grew to\nLV. 6!", "act2")
    f, a = mk(n, printers=True)
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert f.keys() == ["A"] * 5 and not f.unexpected
    assert f.frame >= 2 * actor_mod.LEVEL_BOX_FRAMES


def test_the_pokedex_page_of_a_first_catch_gets_an_a_then_the_nickname_question_stops():
    """Live (task 24 check 5): after "X's data was added to the POKéDEX." the dex page opens over the battle
    (callback2 the battle's, the same text, an idle printer) and waits for A: catch and advance timed out (72 s)."""
    n = simple_turn()
    n["got"] = text("Gotcha!\nWild Wurmple was caught!", "dex1", pwait=True)
    n["dex1"] = text("Wurmple's data was\nadded to the POKéDEX.", "dexpage", pwait=True)
    n["dexpage"] = {"text": "Wurmple's data was\nadded to the POKéDEX.", "on": {"A": "fadeback"}}
    n["fadeback"] = {"text": "Wurmple's data was\nadded to the POKéDEX.", "auto": (50, "nick")}
    n["nick"] = {"text": "Give a nickname to the\ncaptured Wurmple?", "on": {}}
    f, a = mk(n, start="got", printers=True)
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"]) == ("interrupted", "choice_prompt"), r
    assert f.keys() == ["A", "A", "A"] and not f.unexpected and f.cur == "nick"   # 2 pages, 1 dex page; none on the question


def test_an_idle_page_that_is_not_the_level_up_box_never_gets_an_a():
    """A yes/no box whose line has no "?" (or an endless animation) under an idle printer: nothing is pressed, and the
    call ends in the honest timeout."""
    n = simple_turn()
    n["t1"] = text("HOTWINGS used Ember!", "t2", pwait=True)
    n["t2"] = text("Wild Wurmple is\nwatching closely.", "act2")
    f, a = mk(n, printers=True)
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"]) == ("failed", "timeout"), r
    assert f.keys() == ["A", "A", "A"] and not f.unexpected       # FIGHT, the move, t1; none on t2


def _move_node(on_a):
    n = simple_turn()
    n["move"] = move_menu(on_a, nmoves=2)
    return n


def test_dropped_move_press_is_retried_once_then_done():
    seen = []
    n = _move_node(lambda f: seen.append(1) or (None if len(seen) == 1 else "t1"))
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert r["status"] == "done" and r["reason"] == "turn" and r["retried"] is True, r
    assert f.keys().count("A") >= 3 and "B" not in f.keys() and not f.unexpected


def test_two_dropped_move_presses_stop():
    n = _move_node(lambda f: None)
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert r["status"] == "failed" and r["reason"] == "menu_desync" and r["retried"] is True, r
    assert f.keys() == ["A", "A", "A"]                       # FIGHT, the move, one retry


def test_refusal_text_at_the_move_menu_is_reported_and_not_retried():
    n = _move_node(lambda f: "refuse")
    n["refuse"] = {"ctrl": "move", "text": "The move is disabled!", "cursor": {"name": "move", "kind": "grid", "valid": [0, 1]},
                   "on": {"A": None}}
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert r["status"] == "failed" and r["reason"] == "move_refused" and "disabled" in r["hint"], r
    assert f.keys() == ["A", "A"]


def test_back_at_the_move_menu_after_busy_text_is_retried_once():
    seen = []
    n = _move_node(lambda f: "blip" if not seen.append(1) and len(seen) == 1 else "t1")
    n["blip"] = {"text": "", "auto": (20, "move")}              # a busy frame, then the move menu again
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert r["status"] == "done" and r["retried"] is True, r
    assert f.keys().count("A") >= 4 and "B" not in f.keys()     # FIGHT, the move, one retry, then text pages


def test_move_menu_after_the_turn_text_goes_back_to_the_action_menu():
    """Live tides-01 e000418 / tides-03 e000209: the turn played, then the next turn's move menu was open (a stray A on
    FIGHT). Never a second move press: one B (the menu's own back) to the action menu, and the turn is done."""
    n = simple_turn()
    n["t2"] = text("Wild Wurmple used Tackle!", "move")      # a stray A at the next action menu opened FIGHT
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"]) == ("done", "turn") and "retried" not in r, r
    assert f.keys() == ["A", "A", "A", "A", "B"]             # FIGHT, the move, two text pages, back
    hits = next(e["hits"] for e in r["new_events"] if e["type"] == "hits")
    assert [h["move"] for h in hits if h["source"] == "move"] == ["Ember", "Tackle"]


def test_move_menu_after_the_turn_text_b_not_back_fails_with_the_turns_hits():
    n = simple_turn()
    n["t2"] = text("Wild Wurmple used Tackle!", "move")
    n["move"] = move_menu(lambda f: "t1", nmoves=2, on={"B": None})   # B does nothing
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"]) == ("failed", "menu_desync"), r
    assert f.keys() == ["A", "A", "A", "A", "B"]             # nothing after the one B
    hits = next(e["hits"] for e in r["new_events"] if e["type"] == "hits")
    assert [h["move"] for h in hits if h["source"] == "move"] == ["Ember", "Tackle"]
    assert r["state_summary"]["player"]["hp"] == 18


def test_advance_into_a_stray_move_menu_goes_back_to_the_action_menu():
    n = simple_turn()
    n["t2"] = text("Wild Wurmple used Tackle!", "move")
    f, a = mk(n, start="t1")
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"]) == ("done", "turn") and f.keys() == ["A", "A", "B"], r


def test_no_a_on_the_what_will_page_before_the_action_menu_opens():
    """The controller prints "What will X do?" one function before the action menu's input handler (expansion
    PlayerHandleChooseAction -> HandleChooseActionAfterDma3): read as busy text, an A there lands on FIGHT."""
    n = simple_turn()
    n["t2"] = text("Wild Wurmple used Tackle!", "prep")
    n["prep"] = {"text": "What will\nHOTWINGS do?", "auto": (60, "act2")}
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert f.keys() == ["A", "A", "A", "A"] and not f.unexpected


def test_battle_turn_at_an_open_move_menu_goes_back_then_moves_as_usual():
    f, a = mk(simple_turn(), start="move")
    r = a.battle_turn({"move": 1})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert f.keys() == ["B", "A", "Right", "A", "A", "A"] and not f.unexpected
    assert r["closed_first"] == "the move menu was open: B closed it first"


def bag_turn(**bag_nodes):
    """simple_turn with the battle bag open over it: B fades it out, then the action menu is redrawn."""
    return simple_turn({"bag": {"cb2": "bag", "on": {"B": "bagfade"}}, "bagfade": {"cb2": "mystery", "auto": (40, "act")},
                        **bag_nodes})


@pytest.mark.parametrize("start,backs", [("bag", ["B"]), ("bagsub", ["B", "B"])])
def test_battle_turn_in_the_battle_bag_goes_back_then_acts(start, backs):
    f, a = mk(bag_turn(bagsub={"cb2": "bag", "on": {"B": "bag"}}), start=start, known=("over", "battle", "bag"), bag=True)
    r = a.battle_turn({"run": True})
    assert r["reason"] == "ran", r
    assert f.keys()[:len(backs) + 1] == [*backs, "Right"] and not f.unexpected
    assert r["closed_first"] == "the battle bag was open: B closed it first"     # task-24 live, fault 15


@pytest.mark.parametrize("after_b", [None, "t1"])
def test_bag_b_not_leading_to_the_action_menu_is_a_desync(after_b):
    """B that leaves the bag open twice (its two levels) or opens anything else: menu_desync, nothing more pressed."""
    f, a = mk(bag_turn(bag={"cb2": "bag", "on": {"B": after_b}}), start="bag", known=("over", "battle", "bag"), bag=True)
    r = a.battle_turn({"run": True})
    assert (r["status"], r["reason"]) == ("failed", "menu_desync"), r
    assert f.keys() == (["B", "B"] if after_b is None else ["B"])


def test_a_bag_outside_battle_gets_no_b():
    f, a = mk(bag_turn(), start="bag", known=("over", "battle", "bag"), bag=True)
    a.profile.layouts["FieldMenus"] = {"field_bag_callback": 0}     # the fake bag's callback: the field bag's
    r = a.battle_turn({"run": True})
    assert (r["status"], r["reason"]) == ("failed", "not_my_turn") and f.presses == [], r


def ball_turn(**bag_nodes):
    """A broke-free ball's text, whose last A lands on the next action menu (cursor still on BAG) and opens the bag."""
    return bag_turn(throw=text("You used\nPOKé BALL!", "free"), free=text("Oh no!\nThe POKéMON broke free!", "bag"),
                    **bag_nodes)


def test_a_bag_a_stray_a_opened_after_a_ball_is_closed_and_the_turn_is_done():
    """Audit r4 #5b, notes item 166: the stray A on the next BAG opened the battle bag; one B (its own back) closes it."""
    f, a = mk(ball_turn(), start="throw", known=("over", "battle", "bag"), bag=True)
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert f.keys() == ["A", "A", "B"] and f.cur == "act" and not f.unexpected
    assert "battle bag" in r["hint"] and "B closed it" in r["hint"] and r["lines"], r
    assert "the turn is over" in r["hint"] and "no turn lost" in r["hint"], r


@pytest.mark.parametrize("after_b", [None, "t1"])
def test_a_stray_bag_whose_b_does_not_reach_the_action_menu_is_a_desync(after_b):
    f, a = mk(ball_turn(bag={"cb2": "bag", "on": {"B": after_b}}), start="throw", known=("over", "battle", "bag"), bag=True)
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"]) == ("failed", "menu_desync"), r
    assert f.keys() == (["A", "A", "B", "B"] if after_b is None else ["A", "A", "B"])


def test_a_field_bag_after_battle_text_gets_no_b():
    f, a = mk(ball_turn(), start="throw", known=("over", "battle", "bag"), bag=True)
    a.profile.layouts["FieldMenus"] = {"field_bag_callback": 0}     # the fake bag's callback: the field bag's
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"]) == ("interrupted", "unknown_screen") and f.keys() == ["A", "A"], r


@pytest.mark.parametrize("node", [
    {"cb2": "party", "on": {}},                                          # forced or voluntary: cannot be told apart
    {"ctrl": "yesno", "text": "Use next POKéMON?", "on": {}},
    {"ctrl": "yesno", "text": "Give a nickname to the\ncaptured Wurmple?", "on": {}},
    {"ctrl": "yesno", "text": "Will TRAINER change POKéMON?\nChange POKéMON?", "on": {}},
    {"ctrl": "yesno", "text": "Delete a move to make\nroom for Ember?", "on": {}},
    {"cb2": "evo", "text": "What? HOTWINGS is evolving!", "on": {}},
    {"cb2": "mystery", "on": {}},
])
def test_no_b_outside_a_recognised_sub_menu(node):
    f, a = mk(simple_turn({"here": node}), start="here", known=("over", "battle", "bag", "party", "evo"), bag=True,
              yes_no=True)
    for r in (a.battle_turn({"run": True}), a.catch("Poké Ball")):
        assert r["status"] == "failed" and r["reason"] == "not_my_turn", r
    assert f.presses == []


def test_run_on_busy_text_pages_with_a_never_b_and_stops_when_the_text_does_not_move():
    """Run on battle text pages it as advance does (A only); text that never reaches a decision is returned, not run."""
    n = simple_turn({"here": {"text": "Wild Wurmple used Tackle!", "on": {}}})
    f, a = mk(n, start="here", known=("over", "battle", "bag", "party", "evo"), bag=True, yes_no=True)
    r = a.battle_turn({"run": True})
    assert (r["status"], r["reason"]) == ("failed", "timeout") and f.presses and set(f.keys()) == {"A"}, r


INTRO = {"intro": text("Wild Wurmple\nappeared!", "t1"), "t1": text("Wild Wurmple used\nTackle!", "t2"),
         "t2": text("HOTWINGS lost\n10% of HP!", "act")}


def test_run_on_the_wild_intro_text_pages_it_then_runs_with_both_events_merged():
    f, a = mk(simple_turn(INTRO), start="intro", vals={"act": 3})
    r = a.battle_turn({"run": True})
    assert r["reason"] == "ran" and "HOTWINGS lost" in r["intro"], r
    assert f.keys()[:3] == ["A", "A", "A"] and "B" not in f.keys() and not f.unexpected
    assert [e["type"] for e in r["new_events"]] == ["hits", "battle_end"], r["new_events"]     # paged, then the run's


@pytest.mark.parametrize("node", [
    {"ctrl": "yesno", "text": "Use next POKéMON?", "on": {}},
    {"cb2": "evo", "text": "What? HOTWINGS is evolving!", "on": {}},
])
def test_run_met_a_prompt_or_evolution_while_paging_returns_it_and_runs_nothing(node):
    n = simple_turn({"intro": text("Wild Wurmple\nappeared!", "stop"), "stop": node})
    f, a = mk(n, start="intro", known=("over", "battle", "bag", "party", "evo"), yes_no=True, vals={"act": 3})
    r = a.battle_turn({"run": True})
    assert (r["status"], r["reason"]) != ("done", "turn") and r["reason"] != "ran" and "intro" not in r, r
    assert f.keys() == ["A"] and f.cur == "stop", (r, f.keys())


def test_run_in_a_trainer_battle_pages_the_text_then_refuses_as_before():
    f, a = mk(simple_turn(INTRO), start="intro", trainer=True, vals={"act": 3})
    r = a.battle_turn({"run": True})
    assert (r["status"], r["reason"]) == ("failed", "illegal_action"), r
    assert f.keys() == ["A", "A", "A"] and f.cur == "act", f.keys()


def test_run_on_the_action_menu_is_unchanged_no_intro():
    f, a = mk(simple_turn(), vals={"act": 3})
    r = a.battle_turn({"run": True})
    assert r["reason"] == "ran" and "intro" not in r and f.keys()[0] != "B", r


def test_double_run_pages_nothing_and_has_no_intro():
    f, a = mk(simple_turn(INTRO), start="intro", trainer=False, double=True)
    r = a.battle_turn({"run": True})
    assert r["reason"] == "double_battle_unsupported" and "intro" not in r and f.presses == [], r


def test_battle_turn_at_an_open_move_menu_backs_out_for_run():
    f, a = mk(simple_turn(), start="move")
    r = a.battle_turn({"run": True})
    assert r["reason"] == "ran", r
    assert f.keys()[0] == "B" and "move" not in f.visited[1:] and not f.unexpected


def test_battle_turn_at_an_open_move_menu_b_not_back_presses_nothing_more():
    n = simple_turn()
    n["move"] = move_menu(lambda f: "t1", nmoves=2, on={"B": None})
    f, a = mk(n, start="move")
    r = a.battle_turn({"run": True})
    assert (r["status"], r["reason"]) == ("failed", "menu_desync") and f.keys() == ["B"], r


def test_one_turn_ko_battle_final_turn_keeps_both_hits():
    n = simple_turn()
    n["t1"] = text("Wild Wurmple used\nTackle!", "t1b")
    n["t1b"] = text("HOTWINGS used Ember!", "t2")
    n["t2"] = text("Wild Wurmple fainted!", "fade")
    n["fade"], n["over"] = FADE, OVER
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert r["reason"] == "battle_won", r
    hits = next(e for e in r["new_events"] if e["type"] == "hits")["hits"]
    assert [h["move"] for h in hits if h["source"] == "move"][:2] == ["Tackle", "Ember"]
    assert any(e["type"] == "ko" for e in r["new_events"])


def test_a_new_battle_drops_what_the_last_one_left_in_the_trackers():
    f, a = mk(simple_turn())
    a.hits.feed("HOTWINGS used EMBER!", {"you": {"nickname": "HOTWINGS", "hp": 18}, "foe": {"nickname": "W", "hp": 20}})
    a.battle_turn({"advance": True})                       # same battle: the open hit is reported
    f2, a2 = mk(simple_turn(), foe=bmon(263, name="Wurmple", personality=0x1111))
    a2.battle_turn({"advance": True})                      # learns this battle's id
    a2.hits.feed("HOTWINGS used EMBER!", {"you": {"nickname": "HOTWINGS", "hp": 18}, "foe": {"nickname": "W", "hp": 20}})
    f2.foe = bmon(263, name="Wurmple", personality=0x2222)  # the battle was closed late; another one began
    r = a2.battle_turn({"advance": True})
    assert not [e for e in r["new_events"] if e["type"] == "hits"], r["new_events"]


class DyingBridge(FakeBattle):
    def press(self, seq):
        if self.cur == "t3":
            from pipeline.emu.client import BridgeTimeout
            raise BridgeTimeout("paused")
        return super().press(seq)


def test_bridge_error_mid_call_keeps_the_events_so_far():
    n = simple_turn({"t1": text("HOTWINGS used Ember!", "t2"), "t2": text("Wild Wurmple fainted!", "t3"),
                     "t3": text("HOTWINGS grew to\nLv. 6!", "act2")})
    f = DyingBridge(n, "act")
    a = BattleActor(f, make_profile(("over", "battle")), tables(), reader=f.reader)
    r = a.battle_turn({"move": 0})
    assert r["status"] == "failed" and r["reason"] == "bridge_error" and "paused" in r["hint"], r
    types = [e["type"] for e in r["new_events"]]
    assert "ko" in types, r["new_events"]
    assert any(h["move"] == "Ember" for e in r["new_events"] if e["type"] == "hits" for h in e["hits"])


# -- double battles: wild ones are not supported, never pressed through ----------------------
def test_wild_double_battle_stops_every_entry_point_without_a_press():
    for start in ("t1", "act"):                                  # a "busy" text page and the action menu
        f, a = mk(simple_turn(), start=start, trainer=False, double=True)
        for r in (a.battle_turn({"advance": True}), a.battle_turn({"move": 0}), a.battle_turn({"run": True}),
                  a.catch("Poké Ball"), a.answer_prompt("yes")):
            assert r["status"] == "interrupted" and r["reason"] == "double_battle_unsupported", (start, r)
            assert "nothing was pressed" in r["hint"]
        assert f.presses == [], start


def test_trainer_double_singles_form_is_refused_without_a_press():
    for start in ("t1", "act"):
        f, a = mk(simple_turn(), start=start, trainer=True, double=True)
        for r in (a.battle_turn({"move": 0}), a.battle_turn({"run": True})):
            assert (r["status"], r["reason"]) == ("failed", "bad_action") and "orders" in r["hint"], (start, r)
        assert f.presses == [], start


def test_double_battle_found_mid_loop_stops_without_a_press():
    f, a = mk(simple_turn(), start="t1", trainer=False)
    f.double = True                    # the loop itself must check, not only the entry
    call = a._begin({"type": "battle_turn", "advance": True})
    r = a._drive(call)
    assert r["reason"] == "double_battle_unsupported" and f.presses == [], r


def test_single_battle_advance_unchanged_by_double_check():
    f, a = mk(simple_turn(), start="t1", trainer=True)
    r = a.battle_turn({"advance": True})
    assert r["reason"] == "turn" and f.keys() == ["A", "A"], r


def test_preview_has_exp_over_cap_in_a_trainer_battle(monkeypatch):
    """No catch block (a trainer battle): the exp-over-cap note still shows, asked for the battler in front."""
    monkeypatch.setattr(actor_mod, "battle_preview", lambda st, tb, calc, **kw: {"mine": []})
    note, seen = {"members": [], "note": "n"}, []
    f = FakeBattle(simple_turn(), "act", trainer=True, player=bmon(255, personality=0x11111111))
    a = BattleActor(f, make_profile(), tables(), calc=NS(), reader=f.reader)
    a.exp_cap_note = lambda battlers: seen.append(battlers) or note
    out = a.preview()
    assert out["exp_over_cap"] == note and "catch_level_cap" not in out and seen == [[0x11111111]]


@pytest.mark.parametrize("party, page, want", [
    (["Bowline"], "Marin got ¥220 for winning! What? Bowline is evolving!", "Bowline"),
    (["Breakwater"], "Breakwater grew to LV. 17! What? Breakwater is evolving!", "Breakwater"),
    (["SEA", "SEAGULL"], "What? SEAGULL is evolving!", "SEAGULL"),
    (["GULL"], "What? SEAGULL is evolving!", None),
    (["MR. MIME"], "What?\nMR. MIME is evolving!", "MR. MIME"),
    (["Bowline"], "Marin got ¥220 for winning!", None)])
def test_evolving_name_is_a_party_nickname_not_the_page_before(party, page, want):
    f, a = mk({"act": act("act")})
    a._party = lambda: [NS(nickname=n) for n in party]
    assert a._evolving_name(NS(all_text=page)) == want


def test_an_evolution_the_party_cannot_name_is_not_pressed_through():
    n = win_nodes("evo")
    n["evo"] = {"cb2": "evo", "vartext": "What?\nHOTWINGS is evolving!", "on": {"A": "evo2"}}
    n["evo2"] = {"cb2": "evo", "vartext": "HOTWINGS evolved into Sp256!", "on": {"A": "evo_b"}}
    n["evo_b"] = {"cb2": "evo", "vartext": "What?\nSTRANGER is evolving!", "on": {"A": "fade", "B": "fade"}}
    n["fade"], n["over"] = FADE, OVER
    f, a = mk(n, party=PARTY4)
    assert a.battle_turn({"move": 0})["reason"] == "evolution"
    before = len(f.presses)
    r = a.battle_turn({"evolution": "allow"})
    assert r["status"] == "interrupted" and r["reason"] == "evolution", r
    assert f.cur == "evo_b" and [k for _, k in f.presses[before:]] == ["A", "A"]   # nothing pressed on the unnamed one


def _unnamed_evo_nodes(then):
    n = win_nodes("evo")
    n["evo"] = {"cb2": "evo", "vartext": "What?\nSTRANGER is evolving!", "on": {"A": "evo2"}}
    n["evo2"] = {"cb2": "evo", "vartext": "STRANGER evolved into Sp256!", "on": {"A": then}}
    n["evo_b"] = {"cb2": "evo", "vartext": "What?\nOUTSIDER is evolving!", "on": {"A": "fade", "B": "fade"}}
    n["fade"], n["over"] = FADE, OVER
    return n


def test_a_second_unnamed_evolution_is_not_pressed_through():
    f, a = mk(_unnamed_evo_nodes("evo_b"), party=PARTY4)
    assert a.battle_turn({"move": 0})["reason"] == "evolution"
    before = len(f.presses)
    r = a.battle_turn({"evolution": "allow"})
    assert r["status"] == "interrupted" and r["reason"] == "evolution", r
    assert f.cur == "evo_b" and [k for _, k in f.presses[before:]] == ["A", "A"]


def test_one_unnamed_evolution_completes_after_one_allow():
    f, a = mk(_unnamed_evo_nodes("fade"), party=PARTY4)
    assert a.battle_turn({"move": 0})["reason"] == "evolution"
    r = a.battle_turn({"evolution": "allow"})
    assert r["status"] == "done" and r["reason"] == "battle_won", r


def _two_buffer_nodes():
    # the end line in gDisplayedStringBattle while gStringVar4 still holds "is evolving", and the other way round
    n = win_nodes("evo")
    n["evo"] = {"cb2": "evo", "vartext": "What?\nHOTWINGS is evolving!", "on": {"A": "evo2", "B": "evo_x"}}
    n["evo2"] = {"cb2": "evo", "text": "HOTWINGS evolved into Sp256!", "vartext": "What?\nHOTWINGS is evolving!",
                 "on": {"A": "fade"}}
    n["evo_x"] = {"cb2": "evo", "text": "Huh? HOTWINGS\nstopped evolving!", "vartext": "What?\nHOTWINGS is evolving!",
                  "on": {"A": "fade"}}
    n["evo_c"] = {"cb2": "evo", "text": "HOTWINGS evolved into Sp256!", "vartext": "What?\nSIDEKICK is evolving!",
                  "on": {"A": "evo_c2"}}
    n["evo_c2"] = {"cb2": "evo", "text": "SIDEKICK evolved into Sp257!", "vartext": "What?\nSIDEKICK is evolving!",
                   "on": {"A": "fade"}}
    n["fade"], n["over"] = FADE, OVER
    return n


@pytest.mark.parametrize("choice", ["allow", "cancel"])
def test_a_stale_is_evolving_in_the_other_buffer_does_not_ask_again(choice):
    f, a = mk(_two_buffer_nodes(), party=PARTY4)
    assert a.battle_turn({"move": 0})["reason"] == "evolution"
    r = a.battle_turn({"evolution": choice})
    assert r["status"] == "done" and r["reason"] == "battle_won", r


def test_a_new_evolution_beside_a_stale_end_line_is_asked_once():
    n = _two_buffer_nodes()
    n["evo2"]["on"] = {"A": "evo_c"}
    f, a = mk(n, party=PARTY4)
    assert a.battle_turn({"move": 0})["reason"] == "evolution"
    r = a.battle_turn({"evolution": "allow"})
    assert r["reason"] == "evolution" and r["mon"] == "SIDEKICK" and f.cur == "evo_c", r
    r = a.battle_turn({"evolution": "allow"})
    assert r["status"] == "done" and r["reason"] == "battle_won", r


def test_a_dotted_name_stays_whole_in_its_sentence():
    page = NS(text="", vartext="What?\nMIME JR. is evolving!")
    assert actor_mod._said(page, actor_mod.EVOLVING, ("MIME JR.",)) == {"mime jr. is evolving"}
    other = NS(text="", vartext="What?\nMR. MIME is evolving!")
    assert actor_mod._said(other, actor_mod.EVOLVING, ("MR. MIME",)) != actor_mod._said(page, actor_mod.EVOLVING,
                                                                                        ("MIME JR.",))


def _ended_evo(a, nick, page, party):
    a._party = lambda: [NS(nickname=n, species=1) for n in party]
    scr = NS(text="", vartext=page, all_text=page, cb2=CB2["evo"])
    a._evo = {"cb2": CB2["evo"], "nick": nick, "dotted": a._dotted(), "ended": True,
              "seen": actor_mod._said(scr, actor_mod.EVOLVING, a._dotted()), "end_before": frozenset()}
    return scr


def test_after_the_end_a_dotted_second_name_is_another_evolution():
    f, a = mk({"act": act("act")})
    _ended_evo(a, "MIME JR.", "What?\nMIME JR. is evolving!", ["MIME JR.", "MR. MIME"])
    page = "What?\nMR. MIME is evolving!"
    assert a._other_evolving(NS(text="", vartext=page, all_text=page))


def test_after_the_end_the_same_sentence_with_no_party_name_is_asked():
    f, a = mk({"act": act("act")})
    scr = _ended_evo(a, "HOTWINGS", "What?\nHOTWINGS is evolving!", ["HOTWINGS"])
    assert not a._other_evolving(scr)            # the decided Pokémon's stale line
    a._party = lambda: [NS(nickname="SIDEKICK", species=1)]
    assert a._other_evolving(scr)                # the name is not confirmed: the player decides


def test_cancel_presses_b_only_inside_the_decided_scene():
    n = win_nodes("evo")
    n["evo"] = {"cb2": "evo", "vartext": "What?\nSTRANGER is evolving!", "on": {"B": "evo_mid"}}
    n["evo_mid"] = {"cb2": "evo", "vartext": "", "on": {"B": "evo_o"}}       # "stopped evolving" not printed yet
    n["evo_o"] = {"cb2": "evo", "vartext": "What?\nOUTSIDER is evolving!", "on": {"A": "fade", "B": "fade"}}
    n["fade"], n["over"] = FADE, OVER
    f, a = mk(n, party=PARTY4)
    assert a.battle_turn({"move": 0})["reason"] == "evolution"
    before = len(f.presses)
    r = a.battle_turn({"evolution": "cancel"})
    assert r["reason"] == "evolution" and f.cur == "evo_o", r
    assert [k for _, k in f.presses[before:]] == ["B", "B"]


@pytest.mark.parametrize("kw", [{}, {"trainer": True, "double": True}])
def test_advance_on_the_battle_bag_with_no_text_paged_gets_no_b(kw):
    """The bag back-out's gate: only a bag opened after this call paged the turn's text is closed with B."""
    f, a = mk(bag_turn(), start="bag", known=("over", "battle", "bag"), bag=True, **kw)
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"]) == ("interrupted", "unknown_screen") and f.presses == [], r
    assert r["hint"] == "the battle bag is open; a move, item or run action closes it with B; advance does not", r


def test_preview_bench_skips_a_member_dead_by_the_rules(monkeypatch):
    """A fainted-then-revived member (dead in the ledger, HP > 0) gets no switch-in row; an unreadable ledger keeps it."""
    from pipeline.nuzlocke.ledger import RunLedger
    seen = []
    monkeypatch.setattr(actor_mod, "battle_preview", lambda st, tb, calc, **kw: seen.append(kw["bench"]) or {})
    party = [dict(p) for p in PARTY4]
    party[2]["hp"], party[2]["max_hp"] = 30, 40
    f = FakeBattle(simple_turn(), "act", trainer=True, party=party, player=bmon(255, personality=0x11111111))
    a = BattleActor(f, make_profile(), tables(), calc=NS(), reader=f.reader)
    led = RunLedger()
    led.dead[led.key(party[2])] = "e1"
    a.run_ledger = lambda: led
    a.preview()
    assert [i for i, _ in seen[-1]] == []

    def broken():
        raise OSError("log unreadable")
    a.run_ledger = broken
    a.preview()
    assert [i for i, _ in seen[-1]] == [2]


def test_preview_bench_keeps_a_live_ninjask_when_its_shedinja_is_dead(monkeypatch):
    """Ninjask and Shedinja share a personality: the dead one is told apart by its slot, not its personality."""
    from pipeline.nuzlocke.ledger import RunLedger
    seen = []
    monkeypatch.setattr(actor_mod, "battle_preview", lambda st, tb, calc, **kw: seen.append(kw["bench"]) or {})
    party = [dict(p) for p in PARTY4]
    party.append(dict(PARTY4[2], nickname="HUSK", species=258, hp=0))      # Shedinja: slot 2's personality
    f = FakeBattle(simple_turn(), "act", trainer=True, party=party, player=bmon(255, personality=0x11111111))
    a = BattleActor(f, make_profile(), tables(), calc=NS(), reader=f.reader)
    led = RunLedger(shed=frozenset({258}))
    led.dead[led.key(party[3])] = "e1"
    a.run_ledger = lambda: led
    a.preview()
    assert [i for i, _ in seen[-1]] == [2]


# -- the foe trainer's bag items (task 8) ------------------------------------------------------
NORMAN_ROWS = [{"class_name": "Leader", "name": "Norman", "party": [{"species": 327, "level": 27},
                                                                    {"species": 289, "level": 29}],
                "items": [{"item": 26, "item_name": "Hyper Potion"}, {"item": 26, "item_name": "Hyper Potion"}]}]


def _items_actor(monkeypatch, line, *, trainer=True, player_name="MAY"):
    monkeypatch.setattr(actor_mod, "battle_preview", lambda st, tb, calc, **kw: {"mine": []})
    n = simple_turn({"t1": text(line, "act")})
    f = FakeBattle(n, "t1", trainer=trainer, player=bmon(255, personality=0x11111111))
    t = tables()
    t.item_id = lambda name: 26 if name.lower().endswith("potion") else None
    a = BattleActor(f, make_profile(), t, calc=NS(), reader=f.reader)
    a._trainers = NORMAN_ROWS
    a.log_battle = lambda: {"turn": 1, "steps": [], "complete": True}     # this battle began under this server
    a._reader = lambda c, p: NS(enemy_party=[NS(species=327, level=27), NS(species=289, level=29)],
                                player_name=player_name)
    a.battle_turn({"advance": True})
    return a


def test_preview_trainer_items_minus_the_trainers_own_use(monkeypatch):
    a = _items_actor(monkeypatch, "LEADER NORMAN used Hyper Potion!")
    assert a.preview()["trainer_items"] == {"trainer": "Leader Norman", "items": ["Hyper Potion"]}


def test_preview_trainer_items_not_lowered_by_our_use_or_an_unknown_owner(monkeypatch):
    a = _items_actor(monkeypatch, "MAY used Hyper Potion!")
    assert a.preview()["trainer_items"] == {"trainer": "Leader Norman", "items": ["Hyper Potion", "Hyper Potion"]}
    a = _items_actor(monkeypatch, "LEADER NORMAN used Hyper Potion!", player_name="")
    assert a.preview()["trainer_items"] == {"trainer": "Leader Norman", "items": ["Hyper Potion", "Hyper Potion"],
                                            "used_unknown": True}


def test_preview_trainer_items_after_a_restart_mid_battle(monkeypatch):
    """A restart replays the logged item lines; a log missing some text, or no log at all, flags the count."""
    for log, want in [({"turn": 2, "steps": [{"lines": ["LEADER NORMAN used Hyper Potion!"], "ended": True}],
                        "complete": True}, {"trainer": "Leader Norman", "items": ["Hyper Potion"]}),
                      ({"turn": 2, "steps": [], "complete": False},
                       {"trainer": "Leader Norman", "items": ["Hyper Potion", "Hyper Potion"], "used_unknown": True}),
                      (None, {"trainer": "Leader Norman", "items": ["Hyper Potion", "Hyper Potion"], "used_unknown": True})]:
        monkeypatch.setattr(actor_mod, "battle_preview", lambda st, tb, calc, **kw: {"mine": []})
        f = FakeBattle(simple_turn(), "act", trainer=True, player=bmon(255, personality=0x11111111))
        t = tables()
        t.item_id = lambda name: 26 if name.lower().endswith("potion") else None
        a = BattleActor(f, make_profile(), t, calc=NS(), reader=f.reader)
        a._trainers, a.log_battle = NORMAN_ROWS, (lambda log=log: log)
        a._reader = lambda c, p: NS(enemy_party=[NS(species=327, level=27), NS(species=289, level=29)],
                                    player_name="MAY")
        assert a.preview()["trainer_items"] == want


def test_preview_trainer_items_reset_with_a_new_battle_or_a_rematch(monkeypatch):
    """Battle A's uses never come off battle B's list: another foe, or the same team after a trainer battle closed."""
    from pipeline.nuzlocke.ledger import RunLedger
    a = _items_actor(monkeypatch, "LEADER NORMAN used Hyper Potion!")
    assert a.preview()["trainer_items"]["items"] == ["Hyper Potion"]
    a.client.foe = bmon(263, name="Wurmple", personality=0x2222)          # the next trainer of a double gym
    assert a.preview()["trainer_items"]["items"] == ["Hyper Potion", "Hyper Potion"]
    led = RunLedger()
    a = _items_actor(monkeypatch, "LEADER NORMAN used Hyper Potion!")
    a.run_ledger = lambda: led
    assert a.preview()["trainer_items"]["items"] == ["Hyper Potion"]
    led.apply({"type": "battle_start", "data": {"kind": "trainer"}})       # a rematch in the log, same foe ids
    assert a.preview()["trainer_items"]["items"] == ["Hyper Potion", "Hyper Potion"]


def test_any_new_battle_start_resets_the_items_used_but_a_late_one_does_not(monkeypatch):
    """A battle logged with an unread kind is still a new battle; a late start is the battle already being played."""
    from pipeline.nuzlocke.ledger import RunLedger
    led = RunLedger()
    a = _items_actor(monkeypatch, "LEADER NORMAN used Hyper Potion!")
    a.run_ledger = lambda: led
    a.preview()
    led.apply({"type": "battle_start", "data": {"kind": None, "late": True}})   # unread kind: no trainer battle
    a.preview()
    assert a._items_used
    led.apply({"type": "battle_end", "data": {"outcome": "won"}})
    led.apply({"type": "battle_start", "data": {"kind": None}})
    a.preview()
    assert a._items_used == []


def test_a_reloaded_ledger_does_not_reset_an_open_battle(monkeypatch):
    """engine.reload() builds a new ledger object from the same log: the same count is the same battle."""
    from pipeline.nuzlocke.ledger import RunLedger
    a = _items_actor(monkeypatch, "LEADER NORMAN used Hyper Potion!")
    led = RunLedger()
    led.apply({"type": "battle_start", "data": {"kind": "trainer"}})
    a.run_ledger = lambda: led
    a.preview()
    a.conditions.turn = 5
    led2 = RunLedger()
    led2.apply({"type": "battle_start", "data": {"kind": "trainer"}})
    a.run_ledger = lambda: led2
    assert a.preview()["trainer_items"]["items"] == ["Hyper Potion"] and a.conditions.turn == 5
    led2.apply({"type": "battle_start", "data": {"kind": "trainer"}})
    a.preview()
    assert a.conditions.turn == 1


def test_preview_trainer_items_unknown_when_unmatched_or_unread(monkeypatch):
    a = _items_actor(monkeypatch, "LEADER NORMAN used Hyper Potion!")
    a._items_ctx = None
    a._reader = lambda c, p: NS(enemy_party=[NS(species=1, level=5)], player_name="MAY")
    assert a.preview()["trainer_items"] == {"unknown": "no trainer in the ROM's data has this party"}

    def broken(c, p):
        raise OSError("bridge")
    a._items_ctx = None                                  # not the cached match: the read itself fails
    a._reader = broken
    assert a.preview()["trainer_items"] == {"unknown": "the trainer's items could not be read (OSError)"}


def test_a_new_foe_after_a_reset_rereads_the_party(monkeypatch):
    a = _items_actor(monkeypatch, "LEADER NORMAN used Hyper Potion!")
    assert a.preview()["trainer_items"]["trainer"] == "Leader Norman"
    a.client.foe = bmon(263, name="Wurmple", personality=0x2222)          # the next battle
    a._reader = lambda c, p: NS(enemy_party=[NS(species=1, level=5)], player_name="MAY")
    assert a.preview()["trainer_items"] == {"unknown": "no trainer in the ROM's data has this party"}


def test_preview_reads_the_trainer_once_per_battle(monkeypatch):
    a = _items_actor(monkeypatch, "LEADER NORMAN used Hyper Potion!")
    reads, inner = [], a._reader
    a._reader = lambda c, p: reads.append(1) or inner(c, p)
    a._items_ctx = None                                  # as at the battle's first preview
    a.preview()
    a.preview()
    assert len(reads) == 1


def test_restart_replay_leaves_no_page_after_a_step_that_ended_a_turn():
    f, a = mk(simple_turn())
    a.log_battle = lambda: {"turn": 2, "steps": [{"lines": ["x used Tackle!"], "ended": True}], "complete": True}
    a._restore_turn()
    assert a._last_page is None
    f, a = mk(simple_turn())
    a.log_battle = lambda: {"turn": 1, "steps": [{"lines": ["x used Tackle!"], "ended": False}], "complete": True}
    a._restore_turn()
    assert a._last_page == "x used Tackle!"


def test_restart_replay_does_not_count_an_item_line_still_on_screen(monkeypatch):
    monkeypatch.setattr(actor_mod, "battle_preview", lambda st, tb, calc, **kw: {"mine": []})
    line = "LEADER NORMAN used Hyper Potion!"
    f = FakeBattle(simple_turn({"t1": text(line, "act")}), "t1", trainer=True, player=bmon(255, personality=0x11111111))
    t = tables()
    t.item_id = lambda name: 26 if name.lower().endswith("potion") else None
    a = BattleActor(f, make_profile(), t, calc=NS(), reader=f.reader)
    a._trainers = NORMAN_ROWS
    a.log_battle = lambda: {"turn": 1, "steps": [{"lines": [line], "ended": False}], "complete": True}
    a._reader = lambda c, p: NS(enemy_party=[NS(species=327, level=27), NS(species=289, level=29)], player_name="MAY")
    a.battle_turn({"advance": True})                     # the restart's first call re-reads the page on screen
    assert a.preview()["trainer_items"] == {"trainer": "Leader Norman", "items": ["Hyper Potion"]}


def test_preview_trainer_items_follow_the_runs_rule(monkeypatch):
    from pipeline.nuzlocke.rules import Rules
    a = _items_actor(monkeypatch, "MAY used Hyper Potion!")
    full = {"trainer": "Leader Norman", "items": ["Hyper Potion", "Hyper Potion"]}
    for rules in (None, Rules()):                        # no run, or the rule left out: as before
        a.run_rules = lambda: rules
        assert a.preview()["trainer_items"] == full
    a.run_rules = lambda: Rules(trainer_items=False)
    out = a.preview()["trainer_items"]
    assert out["items"] == [] and "no bag items" in out["note"] and "trainer" not in out


def test_preview_has_no_trainer_items_in_a_wild_battle(monkeypatch):
    a = _items_actor(monkeypatch, "Wild Wurmple used Tackle!", trainer=False)
    a.run_rules = lambda: NS(trainer_items=False)
    assert "trainer_items" not in a.preview()


def test_turn_summary_carries_compact_switch_ins_and_preview_keeps_the_full_rows():
    f = FakeBattle({"a": act("t"), "t": text("x", "a")}, "a")
    a = BattleActor(f, make_profile(), FakeTables(), calc=object(), reader=f.reader)
    row = {"slot": 1, "name": "GULL", "hp": "9/14", "warning": "w",
           "theirs": [{"move": "Ember", "maxPct": 80, "hit": 1.0, "effects": ["10% burn"], "expected_pct": 70}]}
    a._preview_of = lambda st: {"theirs": [], "switch_ins": [dict(row)]}
    out = a._turn_summary(object(), NS(phase="action_menu"))
    assert out["switch_ins"] == [{"slot": 1, "name": "GULL", "hp": "9/14", "warning": "w",
                                  "worst_hit": {"move": "Ember", "maxPct": 80, "effects": ["10% burn"]}}]
    assert out["switch_ins_full"] == "battle_preview" and out["phase"] == "action_menu"
    assert a.turn_switch_ins[0] is out["switch_ins"] and a.turn_switch_ins[1] == [row]   # the recorder's full rows
    assert a.preview()["switch_ins"] == [row]          # battle_preview keeps every key


def test_a_battle_a_grind_handed_back_is_not_reset_by_its_late_written_start(monkeypatch):
    """grind plays the battle through the actor; the recorder writes its start after the call: the player's next
    preview and turn keep the turn count and the conditions."""
    from pipeline.nuzlocke.ledger import RunLedger
    led = RunLedger()
    a = _items_actor(monkeypatch, "LEADER NORMAN used Hyper Potion!")
    a.run_ledger = lambda: led
    a.preview()
    a.conditions.turn = 4
    led.apply({"type": "battle_start", "data": {"kind": "wild", "foe_from": "events"}})
    led.apply({"type": "battle_end", "data": {"outcome": "won"}})
    led.apply({"type": "battle_start", "data": {"kind": "wild", "began_in": "grind"}})
    a.preview()
    assert a.conditions.turn == 4 and a._items_used


def test_a_battle_met_on_its_intro_with_no_log_is_no_restart_and_a_failed_run_before_a_faint_counts():
    """A grind's battle: the actor's first call is on the intro and the log has no start yet: nothing is unknown.
    A failed RUN whose foe turn ends in a faint (choose_switch) still counts its try."""
    f, a = mk(simple_turn(), vals={"act": 3})
    a.log_battle = lambda: None
    for intro in ("Wild Kelpie appeared!", "You encountered a\nwild Kelpie!", "You are challenged by\nLass Ann!",
                  "You are challenged by Lass Ann and\nSailor Ned!"):
        a._screen, a._turn_restored = lambda: NS(mode="battle", text=intro), False
        a._restore_turn()
        assert a._run_tries == 0 and not a._items_unread, intro
    call = actor_mod.Call(goal={"run": True})
    call.lines = ["Can't escape!", "Wild Kelpie used Double Slap!", "Pichu fainted!"]
    a._run_try(call, {"status": "interrupted", "reason": "choose_switch"})
    assert a._run_tries == 1
    a._run_try(call, {"status": "done", "reason": "turn"})
    assert a._run_tries == 2


# -- battle text rules from the ROM's strings (texts.py) ---------------------------------------
def _rom_texts(tmp_path, monkeypatch, strings):
    import json

    from pipeline import paths
    monkeypatch.setattr(paths, "ROMS", tmp_path)
    (tmp_path / "t" / "extracted").mkdir(parents=True)
    (tmp_path / "t" / "extracted" / "battle_text.json").write_text(json.dumps({"strings": strings, "other": {}}))


def test_a_run_ended_by_the_roms_own_got_away_line_is_ran(tmp_path, monkeypatch):
    n = simple_turn({"run": text("HERO slipped away!", "fade")})
    f, a = mk(n, vals={"act": 3})
    assert a.battle_turn({"run": True})["reason"] == "outcome_unknown"      # without the file: today's literal
    _rom_texts(tmp_path, monkeypatch, {"STRINGID_GOTAWAYSAFELY": "{B_PLAYER_NAME} slipped away!\\p"})
    f, a = mk(n, vals={"act": 3})
    assert a.texts.basis("got_away") == "rom"
    assert a.battle_turn({"run": True})["reason"] == "ran"


def test_the_level_up_box_in_the_roms_wording_gets_its_as(tmp_path, monkeypatch):
    n = simple_turn()
    n["t1"] = text("HOTWINGS reached\nlevel 6!", "box1", pwait=True)
    n["box1"] = text("HOTWINGS reached\nlevel 6!", "box2")
    n["box2"] = text("HOTWINGS reached\nlevel 6!", "act2")
    f, a = mk(n, printers=True)
    assert a.battle_turn({"move": 0})["reason"] == "timeout"                # without the file: no box is known
    _rom_texts(tmp_path, monkeypatch, {"STRINGID_PKMNGREWTOLV": "{B_BUFF1} reached\nlevel {B_BUFF2}!\\p"})
    f, a = mk(n, printers=True)
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"]) == ("done", "turn") and f.keys() == ["A"] * 5 and not f.unexpected, r
    assert {"type": "level_up", "mon": "HOTWINGS", "level": 6} in r["new_events"]


FLED_USING = {"STRINGID_PKMNFLEDUSING": "{B_ATK_NAME_WITH_PREFIX} fled\nusing {B_ATK_ABILITY}!\\p"}


def test_the_roms_fled_line_is_read_per_page(tmp_path, monkeypatch):
    """A page ending in "." before the player's fled line must not join the name (the review's Zubat case)."""
    _rom_texts(tmp_path, monkeypatch, FLED_USING)
    n = simple_turn({"run": text("Wild Zubat is fast asleep.", "r2"), "r2": text("Seashell fled\nusing Run Away!", "fade")})
    f, a = mk(n, vals={"act": 3})
    assert a.battle_turn({"run": True})["reason"] == "ran"
    n = simple_turn({"run": text("Wild Zubat fled\nusing Run Away!", "fade")})       # a foe-prefixed user: the foe's
    f, a = mk(n, vals={"act": 3})
    assert a.battle_turn({"run": True})["reason"] == "foe_fled"


def test_a_trainer_battle_is_never_won_on_a_faint_line(tmp_path, monkeypatch):
    """A trainer's side may hold more Pokémon: a foe faint line alone does not end it as won (the ROM rule)."""
    _rom_texts(tmp_path, monkeypatch, {"STRINGID_TARGETFAINTED": "{B_DEF_NAME_WITH_PREFIX}\nfainted!\\p"})
    lines = ["HOTWINGS used Ember!", "Foe Wurmple\nfainted!"]
    f, a = mk(simple_turn(), party=[])          # no party read: only the faint line could say "won"
    assert a._outcome(NS(lines=lines)) == "won"                 # a wild battle: the foe's faint ends it
    f, a = mk(simple_turn(), party=[], trainer=True)
    a._trainer = True
    assert a._outcome(NS(lines=lines)) == "unknown"


def test_the_roms_faint_line_wins_a_wild_battle_only_for_a_foe(tmp_path, monkeypatch):
    _rom_texts(tmp_path, monkeypatch, {"STRINGID_TARGETFAINTED": "{B_DEF_NAME_WITH_PREFIX}\nfainted!\\p"})
    n = simple_turn({"t2": text("Wild Wurmple\nfainted!", "fade")})
    n["fade"], n["over"] = FADE, OVER
    f, a = mk(n)
    assert a.battle_turn({"move": 0})["reason"] == "battle_won"
    # our own "Wild Crab" fainting is no foe faint (one of ours is still standing: no loss either)
    party = [dict(PARTY4[0], nickname="WILD CRAB", hp=0), PARTY4[2]]
    n["t2"] = text("Wild Crab\nfainted!", "fade")
    f, a = mk(n, party=party)
    assert a.battle_turn({"move": 0})["reason"] == "outcome_unknown"


def _stale_count(f, n):
    """gPlayerPartyCount still holds ``n`` after the game emptied slots."""
    mem = f._mem
    f._mem = lambda: {**mem(), COUNT: bytes([n])}


def test_slots_the_game_emptied_at_the_battles_end_are_not_unreadable():
    n = simple_turn({"t2": text("HOTWINGS fainted!", "fade"), "over": {**OVER, "party": [PARTY4[2]]}})
    f, a = mk(n, party=[PARTY4[0], PARTY4[2]], trainer=True)
    _stale_count(f, 2)
    r = a.battle_turn({"move": 0})
    assert [m.nickname for m in a._party()] == ["BENCHED"]
    assert (r["status"], r["reason"]) == ("done", "battle_won"), r      # a None slot would make it outcome_unknown
    f.party = [dict(PARTY4[2]), dict(PARTY4[0])]
    raw = f._mem
    f._mem = lambda: {**raw(), PARTY: bytes([raw()[PARTY][0]]) + bytes([raw()[PARTY][1] ^ 1]) + raw()[PARTY][2:]}
    assert None in a._party()                                          # a slot that fails its checksum still is


def test_the_faint_of_our_own_boxed_pokemon_is_never_the_foes(tmp_path, monkeypatch):
    _rom_texts(tmp_path, monkeypatch, {"STRINGID_TARGETFAINTED": "{B_DEF_NAME_WITH_PREFIX}\nfainted!\\p"})
    crab = dict(PARTY4[0], nickname="WILD CRAB")
    for name, want in (("Wild Crab", "outcome_unknown"), ("Wild Wurmple", "battle_won")):
        n = simple_turn({"t2": text(f"{name}\nfainted!", "fade"), "over": {**OVER, "party": [PARTY4[2]]}})
        f, a = mk(n, party=[crab, PARTY4[2]])
        _stale_count(f, 2)
        assert a.battle_turn({"move": 0})["reason"] == want, name


def test_a_battle_that_left_none_of_ours_in_the_party_is_never_won():
    newcomer = dict(PARTY4[2])
    for trainer, page in ((True, "HOTWINGS fainted!"), (False, "Wild Wurmple fainted!")):
        for party, want in (([newcomer], "outcome_unknown"), ([], "outcome_unknown"), ([PARTY4[0]], "battle_won")):
            n = simple_turn({"t2": text(page, "fade"), "over": {**OVER, "party": party}})
            f, a = mk(n, party=[PARTY4[0]], trainer=trainer)
            assert a.battle_turn({"move": 0})["reason"] == want, (trainer, party)


NEW_FAINT = {"STRINGID_TARGETFAINTED": "{B_SCR_ACTIVE_NAME_WITH_PREFIX} fainted!\\p"}      # expansion 1.15


def test_the_wild_foes_faint_wins_the_battle_after_one_of_ours_fell(tmp_path, monkeypatch):
    """nuzmode-test-1 e000172: a fallen member leaves the party at the battle's end (the game's Nuzlocke mode)."""
    _rom_texts(tmp_path, monkeypatch, NEW_FAINT)
    n = simple_turn({"t1": text("HOTWINGS used TACKLE!", "t2"), "t2": text("The wild Wurmple fainted!", "t3"),
                     "t3": text("HOTWINGS gained 21 Exp. Points!", "fade"),
                     "over": {**OVER, "party": [PARTY4[0], PARTY4[2]]}})
    f, a = mk(n, party=PARTY4)
    r = a.battle_turn({"move": 0})
    assert (r["reason"], [e["type"] for e in r["new_events"]]) == ("battle_won", ["ko", "battle_end", "hits"]), r


def test_the_wild_foes_move_is_not_a_second_turn_of_ours():
    n = simple_turn({"t1": text("HOTWINGS used TACKLE!", "t2"), "t2": text("The wild Wurmple used PECK!", "act2")})
    f, a = mk(n)
    r = a.battle_turn({"move": 0})
    assert r["reason"] == "turn" and "turns_note" not in r


def test_the_last_members_faint_is_logged_when_the_game_skips_to_the_loss_text():
    """nuzmode-test-1 e000478: no "fainted!" page was read before the loss text; RAM has it at 0 HP."""
    def ko(f):
        f.player = bmon(255, hp=0)
        return "t3"
    n = simple_turn({"t1": text("HOTWINGS used STRING SHOT!", "t2"), "t2": text("The wild Wurmple used VINE WHIP!", ko),
                     "t3": text("It's not very effective…", "t4"),
                     "t4": text("You have no more Pokémon that can fight!", "t5"),
                     "t5": text("You were overwhelmed by your defeat!", "fade"),
                     "over": {**OVER, "party": [dict(PARTY4[0], hp=0)]}})
    f, a = mk(n, player=bmon(255, hp=1), party=[dict(PARTY4[0], hp=1)])
    r = a.battle_turn({"move": 0})
    assert r["reason"] == "battle_lost" and [e["type"] for e in r["new_events"]] == ["faint", "battle_end", "hits"], r
    e = r["new_events"][0]
    h = e["hit"]
    assert (h["side"], h["move"], h["hp_before"], h["hp_after"], h["effectiveness"]) == ("foe", "VINE WHIP", 1, 0, "not_very")
    assert e["attacker"]["nickname"] == "Wurmple" and e["personality"] == 0x12345603 and e["basis"] == "hp"


def test_a_loss_text_with_our_member_still_standing_logs_no_faint():
    """A script can end a battle as lost: nothing fell."""
    n = simple_turn({"t1": text("HOTWINGS used STRING SHOT!", "t2"), "t2": text("The wild Wurmple used VINE WHIP!", "t3"),
                     "t3": text("RED is out of usable Pokémon!", "fade"),
                     "over": {**OVER, "party": [dict(PARTY4[0], hp=9)]}})
    f, a = mk(n, player=bmon(255, hp=9), party=[dict(PARTY4[0], hp=9)])
    r = a.battle_turn({"move": 0})
    assert r["reason"] == "battle_lost" and [e["type"] for e in r["new_events"]] == ["battle_end", "hits"], r


# -- the foe's "fainted!" page was never read (fast text): RAM's 0 HP after a hit is the KO ----------------
USED, CRIT = "HOTWINGS used Tackle!", "A critical hit!"
TWO = [PARTY4[0], PARTY4[2]]


class Paged(FakeBattle):
    """Each page is (text, the foe's HP in its RAM; None: the read fails); `cut`: the first press there breaks the call."""
    cut = None

    def press(self, seq):
        if self.cur == self.cut:
            from pipeline.emu.client import BridgeTimeout
            self.cut = None
            raise BridgeTimeout("paused")
        return super().press(seq)


def paged(pages, *, after=TWO, cut=None, **kw):
    """The actor at the action menu of a battle whose first move plays `pages` (a third value: our HP from that page
    on), then the overworld (party `after`)."""
    def to(i):
        def go(f):
            if i < len(pages) and pages[i][1] is not None:
                f.foe = bmon(263, hp=pages[i][1], name="Wurmple", personality=0xF0E)
            if i < len(pages) and len(pages[i]) > 2:
                f.player = bmon(255, moves=FOUR, pp=(10,) * 4, hp=pages[i][2])
            return f"p{i}" if i < len(pages) else "fade"
        return go
    n = simple_turn({"move": move_menu(to(0)), "over": {**OVER, "party": after}}
                    | {f"p{i}": text(t, to(i + 1), blind=hp is None) for i, (t, hp, *_) in enumerate(pages)})
    f = Paged(n, "act", party=TWO, player=bmon(255, moves=FOUR, pp=(10,) * 4), foe=bmon(263, name="Wurmple", personality=0xF0E), **kw)
    f.cut = cut
    t = forced_out_tables()
    row = t.move
    t.move_names |= {120: "Explosion"}
    t.move = lambda i: NS(**{**vars(row(i)), "effect_name": "EFFECT_EXPLOSION"}) if i == 120 else row(i)
    a = BattleActor(f, make_profile(("over", "battle")), t, reader=f.reader)
    snap = a._hit_snap
    a._hit_snap = a.hits._sides = lambda: None if f.node.get("blind") else snap()
    return a


def unread(pages, *, cut=None, **kw):
    """Play `paged` to its end, over two calls with `cut` -> (reason, event types, the kos)."""
    a = paged(pages, cut=cut, **kw)
    r = a.battle_turn({"move": 0})
    evs = r["new_events"]
    if cut:
        assert r["reason"] == "bridge_error", r
        r = a.battle_turn({"advance": True})
        evs = evs + r["new_events"]
    evs = [e for e in evs if e["type"] != "hits"]
    return r["reason"], [e["type"] for e in evs], [e for e in evs if e["type"] == "ko"]


EXP = [("HOTWINGS gained 21 Exp. Points!", 0), ("HOTWINGS grew to Lv. 6!", 0)]
RECOIL = ("HOTWINGS is hit with recoil!", 0)


@pytest.mark.parametrize("pages,kw,cause", [
    ([(USED, 20), (CRIT, 0)], {}, ("you", "Tackle", "move")),
    ([(USED, 20), *EXP], {}, ("you", "Tackle", "move")),
    ([(USED, 20), RECOIL, EXP[0]], {}, ("you", "Tackle", "move")),
    ([("The wild Wurmple was hurt by its poisoning!", 0)], {}, ("unknown", None, "poison")),
    ([(USED, 20), *EXP], {"cut": "p1"}, ("you", "Tackle", "move")),
    ([("The wild Wurmple used Explosion!", 20), ("It's not very effective…", 0)], {}, ("foe", "Explosion", "self")),
    ([("HOTWINGS used Whirlwind!", 20), (CRIT, 0)], {}, ("you", "Whirlwind", "move")),     # as a Dragon Tail that KOs
    ([(USED, 20), ("You defeated RED!", 0)], {"trainer": True}, ("you", "Tackle", "move")),
], ids=["plain", "exp", "recoil", "poison", "split", "own-move", "forcing-move", "trainer"])
def test_the_foes_unread_faint_is_a_logged_ko_and_a_win(pages, kw, cause):
    reason, types, kos = unread(pages, **kw)
    assert reason == "battle_won" and types[-2:] == ["ko", "battle_end"] and len(kos) == 1, types
    k, h = kos[0], kos[0]["hit"]
    assert (k["basis"], k["personality"], k["target"]["nickname"]) == ("hp", 0xF0E, "Wurmple")
    assert (h["side"], h["move"] and h["move"].title(), h["source"], h["hp_after"]) == (*cause, 0), h


@pytest.mark.parametrize("pages,cut", [
    ([(USED, 20), RECOIL, *EXP], "p2"),
    ([(USED, 20), RECOIL, ("HOTWINGS was hurt by its Life Orb!", 0), *EXP], None),
    ([(USED, 20), RECOIL, ("HOTWINGS fainted!", 0), ("BENCHED gained 21 Exp. Points!", 0)], None),
], ids=["recoil-split", "recoil-life-orb", "recoil-took-ours-too"])
def test_the_foes_unread_faint_is_a_ko_whatever_our_side_took_after_it(pages, cut):
    reason, types, kos = unread(pages, cut=cut)
    assert (reason, len(kos)) == ("battle_won", 1), types


@pytest.mark.parametrize("read", [(), ("Wild Wurmple fainted!",), ("HOTWINGS fainted!",)], ids=["none", "foes", "ours"])
@pytest.mark.parametrize("own,source", [([(USED, 20), (*RECOIL, 0)], "recoil"),
                                        ([("HOTWINGS used Explosion!", 20), (CRIT, 0, 0)], "self")], ids=["recoil", "explosion"])
@pytest.mark.parametrize("after,want", [(TWO[1:], "battle_won"), ([dict(m, hp=0) for m in TWO], "battle_lost")], ids=["won", "lost"])
def test_a_move_that_takes_both_logs_each_faint_once(read, own, source, after, want):
    """Our faint is a death: logged too when only the foe's page, or neither, was read."""
    a = paged([*own, *((t, 0) for t in read), ("BENCHED gained 21 Exp. Points!", 0)], after=[TWO[0] | {"hp": 0}, after[-1]])
    r = a.battle_turn({"move": 0})
    evs = {e["type"]: e for e in r["new_events"]}
    assert r["reason"] == want and sorted(e["type"] for e in r["new_events"]) == ["battle_end", "faint", "hits", "ko"]
    f, k, move = evs["faint"], evs["ko"], own[0][0].split()[-1][:-1]
    assert (f["personality"], f["hit"]["side"], f["hit"]["move"], f["hit"]["source"]) == (0x12345603, "you", move, source), f
    assert (k["personality"], k["hit"]["side"], k["hit"]["move"], k["hit"]["damage"]) == (0xF0E, "you", move, 20), k


def test_the_unread_kos_move_after_a_recoil_page_keeps_the_roms_spelling():
    assert unread([(USED, 20), RECOIL, EXP[0]])[2][0]["hit"]["move"] == "Tackle"


@pytest.mark.parametrize("hp", [0, None])
@pytest.mark.parametrize("trainer", [False, True])
def test_a_read_faint_page_is_the_only_ko(hp, trainer):
    faint = ("Foe Wurmple fainted!" if trainer else "Wild Wurmple fainted!", hp)
    reason, types, kos = unread([(USED, 20), (CRIT, 0), faint, *EXP], trainer=trainer)
    assert (reason, len(kos), types[-1]) == ("battle_won", 1, "battle_end") and "basis" not in kos[0], types


BAD_SLOT = dict(PARTY4[2], checksum_override=0xBEEF)


@pytest.mark.parametrize("pages,kw,want", [
    ([(USED, 20), (CRIT, 3)], {}, "outcome_unknown"),
    ([(USED, 20), ("The wild Wurmple fled from battle!", 3)], {}, "foe_fled"),
    ([("HOTWINGS used Whirlwind!", 20)], {}, "ran"),
    ([("The wild Wurmple used Whirlwind!", 20)], {}, "foe_fled"),
    ([("Gotcha! Wurmple was caught!", 5)], {}, "caught"),
    ([("A wild Wurmple appeared!", 0), ("HOTWINGS used Growl!", 20)], {}, "outcome_unknown"),
    ([("A wild Wurmple appeared!", 0), ("Go! HOTWINGS!", 0)], {}, "outcome_unknown"),
    ([(USED, 20), (CRIT, 0)], {"after": []}, "outcome_unknown"),
    ([(USED, 20), (CRIT, 0)], {"after": [PARTY4[0], BAD_SLOT]}, "outcome_unknown"),
], ids=["alive", "fled", "we-forced-it-out", "it-forced-us-out", "caught", "stale-then-alive", "stale-only",
        "boxed", "unreadable-slot"])
def test_no_ko_is_read_from_hp_when_the_foe_did_not_fall_or_the_party_cannot_say(pages, kw, want):
    reason, types, kos = unread(pages, **kw)
    assert reason == want and types[-1] == "battle_end" and not kos, (reason, types)


def test_a_wild_double_with_a_survivor_is_not_won_from_hp():
    """No wild double is played by the actor (it is refused): the end is judged as a battle it only watched."""
    f, a = mk(simple_turn(), double=True, foe=bmon(263, name="Wurmple", hp=0), ally=bmon(256, name="SIDEKICK"),
              foe2=bmon(265, name="Silcoon", hp=9), party=TWO)
    a._format = "double"
    for t in (a.hits, a.field_hits):
        t.feed(USED, a._hit_snap() if t is a.hits else a._field_snap())
    call = a._begin({})
    f.cur, a._battle_lines = "over", [USED]
    assert a._ended(call)["reason"] == "outcome_unknown" and not [e for e in call.events if e["type"] == "ko"]


@pytest.mark.parametrize("types, move, want, marked", [
    ((7, 7), {}, "super", True),
    ((12, 7), {}, "normal", False), ((12, 12), {}, "not_very", True), ((1, 1), {}, "normal", False),
    ((7, 7), {"effect_name": "EFFECT_HIDDEN_POWER"}, None, True),     # its type is not its row's
    ((7, 7), {"power": 1}, None, True)])                              # fixed damage: the page may never come
@pytest.mark.parametrize("name", ("hits", "field_hits"))
def test_an_unread_effectiveness_is_inferred_from_the_roms_type_chart(name, types, move, want, marked):
    class Chart(FakeTables):
        move_names = NAMES
        def species(self, i): return NS(**vars(super().species(i)), types=types)
        def move(self, i): return NS(**{**vars(super().move(i)), "effect_name": "EFFECT_HIT", "target": 0, "secondary": [], **move})
        def type_chart(self): return {"Fire": {"Bug": 2.0, "Water": 0.5}}
    f, _ = mk(simple_turn(), double=True, foe=bmon(263, name="Wurmple", hp=9), ally=bmon(256, name="SIDEKICK"),
              foe2=bmon(265, name="Silcoon"), party=TWO)
    a = BattleActor(f, make_profile(("over", "battle")), Chart(), reader=f.reader)
    a._format = "double"
    t, s, foe = (a.hits, a._hit_snap(), "foe") if name == "hits" else (a.field_hits, a._field_snap(), "foe_left")
    t.feed("HOTWINGS used Ember!", {**s, foe: {**s[foe], "hp": 15}})
    (h,) = t.take_hits()
    assert (h["damage"], h["effectiveness"], "effectiveness" in h["unknown"]) == (6, want, marked)


@pytest.mark.parametrize("action", [{"advance": True}, {"move": 0}])
def test_a_dialogue_on_the_field_is_shown_not_an_older_battles_text(action):
    old = "Wild ZUBAT fainted!"
    n = {"talk": {"cb2": "over", "text": old, "gmode": "dialogue", "gtext": "Hey! I'm looking for MANKEY!"}}
    f, a = mk(n, start="talk")
    r = a.battle_turn(action)
    assert (r["status"], r["reason"]) == ("failed", "not_my_turn") and f.presses == []
    assert "advance_dialog" in r["hint"] and old not in str(r) and "looking for MANKEY" in str(r)
    f, a = mk({"walk": {"cb2": "over", "text": old, "gmode": "overworld"}}, start="walk")     # no dialogue: no text either
    r = a.battle_turn(action)
    assert r["reason"] == "not_my_turn" and "advance_dialog" not in r["hint"] and old not in str(r) and f.presses == []


def test_a_landing_future_sight_is_no_doubted_crit_and_is_named_as_two_turns_old():
    f, a = mk(simple_turn())
    a._shown = {"turn": 1, "you": ("HOTWINGS", 20), "foe": ("Wurmple", 20), "mine": [], "switch_ins": [],
                "theirs": [{"move": "Tackle", "maxPct": 0.0}]}
    hit = {"turn": 1, "source": "move", "crit": False, "move": "Tackle", "damage": 9, "side": "foe", "target": "HOTWINGS",
           "attacker": "Wild Wurmple", "hp_before": 18, "hp_after": 9, "unknown": []}
    landed = {**hit, "text": "HOTWINGS took the Tackle attack!", "unknown": []}
    used = {**hit, "text": "Wild Wurmple used Tackle!", "unknown": []}
    a._doubt_crits([landed, used])
    assert (landed["crit"], used["crit"]) == (False, None)
    assert a._unread_line(landed) == "Wild Wurmple's Tackle from two turns ago landed: HOTWINGS lost 9 HP"
    assert a._unread_line({**landed, "attacker": None}).startswith("a Pokemon's Tackle")
    assert a._unread_line(used).startswith("Wild Wurmple used Tackle")
