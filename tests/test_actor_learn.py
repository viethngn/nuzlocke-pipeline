"""learn_move and catch on the scripted fake battle."""
import json
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

import pipeline.battle.actor as actor_mod
from pipeline import paths
import pipeline.battle.learn as learn_mod
from pipeline.battle.actor import BattleActor
from pipeline.emu.client import KeyPress
from tests.helpers.fake_battle import (  # noqa: F401
    CB2, FakeBattle, FakeTables, act, bmon, both_paths, make_profile, move_menu, text)
from tests.test_actor import FADE, NAMES, OVER, PARTY4, FOUR, full_moveset_nodes, mk, simple_turn, tables, win_nodes
from tests.test_preview import T as PT

pytestmark = pytest.mark.usefixtures("both_paths")
KNOWN = ("over", "battle", "forget")


def prompt_nodes():
    n = full_moveset_nodes()
    n["prompt"] = {"ctrl": "yesno", "text": "Delete a move to make\nroom for Ember?",
                   "on": {"A": "forget", "B": "stop"}}
    n["stop"] = {"ctrl": "yesno", "text": "Stop learning\nEmber?", "on": {"A": "didnt", "B": "prompt"}}
    n["didnt"] = text("HOTWINGS did not learn\nEmber.", "fade")
    n["forget"] = {"cb2": "forget", "cursor": {"name": "forget", "kind": "list", "max": 4},
                   "on": {"A": "poof", "B": "prompt"}}
    n["poof"] = text("1, 2, and… … … Poof!", "forgot")
    n["forgot"] = text("HOTWINGS forgot\nVine Whip.", "learned")
    n["learned"] = text("And… HOTWINGS learned\nEmber!", "fade")
    return n


def at_prompt(**kw):
    kw.setdefault("known", KNOWN)
    kw.setdefault("yes_no", True)
    kw.setdefault("forget_cursor", True)
    f, a = mk(prompt_nodes(), party=PARTY4, player=bmon(255, moves=FOUR, pp=(10, 10, 10, 10)), **kw)
    r = a.battle_turn({"move": 0})
    assert r["reason"] == "choice_prompt" and r["prompt_kind"] == "learn_move", r
    return f, a, len(f.presses)


def test_learn_move_forget_slot_navigates():
    f, a, n0 = at_prompt()
    r = a.learn_move(3, "keep the coverage")
    assert r["status"] == "done" and r["reason"] == "battle_won", r
    keys = [k for _, k in f.presses[n0:]]
    assert keys[:9] == ["A", "Down", "Down", "Up", "Up", "Down", "Down", "Down", "A"]   # Down x2, Up x2: calibrated
    assert f.presses[n0 + 8][0] == "forget" and f.vals["forget"] == 3
    assert set(keys[9:]) == {"A"} and "B" not in keys and f.unexpected == []
    ml = [e for e in r["new_events"] if e["type"] == "move_learned"]
    assert len(ml) == 1 and ml[0]["learned"] == "Ember" and ml[0]["forgot"] == "Vine Whip"
    assert ml[0]["reason"] == "keep the coverage"
    assert r["goal"] == {"type": "learn_move", "forget": 3, "reason": "keep the coverage"}


def test_learn_move_forget_moves_cursor_up_from_where_it_is():
    f, a, n0 = at_prompt()
    f.vals["forget"] = 3
    r = a.learn_move(1, "x")
    assert r["status"] == "done"
    # from row 3 the down-first pattern cannot fit (Down, Down stops at 4, Up, Up lands on 2); up-first then does
    assert [k for _, k in f.presses[n0:]][:11] == ["A", "Down", "Down", "Up", "Up", "Up", "Up", "Down", "Down", "Up", "A"]


def test_learn_move_skip_says_no_then_yes():
    f, a, n0 = at_prompt()
    r = a.learn_move(None, "Ember is worse than what I have")
    assert r["status"] == "done" and r["reason"] == "battle_won", r
    keys = [k for _, k in f.presses[n0:]]
    assert keys[:2] == ["B", "A"] and f.presses[n0][0] == "prompt" and f.presses[n0 + 1][0] == "stop"
    assert "forget" not in f.visited[-6:] and f.unexpected == []
    ev = [e for e in r["new_events"] if e["type"] == "move_skipped"]
    assert ev == [{"type": "move_skipped", "move": "Ember", "reason": "Ember is worse than what I have",
                  "personality": 0x11111111}]         # who skipped: the learner the prompt resolved (task 30 fault 10)


def _skipped(r):
    return [e for e in r["new_events"] if e["type"] == "move_skipped"]


def test_learn_move_skip_presses_yes_again_when_the_stop_box_dropped_it():
    # tides-04 e000649: "Stop learning X?" is printed a few frames before its yes/no box takes input; an A there is lost
    f, a, n0 = at_prompt()
    f.nodes["prompt"]["on"]["B"] = "stopgap"
    f.nodes["stopgap"] = {"ctrl": "yesno", "text": "Stop learning\nEmber?", "on": {"A": None}, "auto": (30, "stop")}
    r = a.learn_move(None, "keep my moves")
    assert r["status"] == "done" and r["reason"] == "battle_won", r
    assert [k for _, k in f.presses[n0:n0 + 3]] == ["B", "A", "A"] and f.presses[n0 + 2][0] == "stop"
    assert _skipped(r) == [{"type": "move_skipped", "move": "Ember", "reason": "keep my moves",
                           "personality": 0x11111111}]


def test_learn_move_skip_stops_at_an_unknown_text_without_the_event():
    f, a, n0 = at_prompt()
    f.nodes["stop"]["on"]["A"] = "odd"
    f.nodes["odd"] = text("Something odd\nhappened.", "fade")
    r = a.learn_move(None, "keep my moves")
    assert r["status"] == "interrupted" and r["reason"] == "unexpected_text", r
    assert _skipped(r) == [] and f.cur == "odd" and [k for _, k in f.presses[n0:]] == ["B", "A"]


def test_learn_move_skip_finishes_from_an_open_stop_question():
    f, a, n0 = at_prompt()
    f.cur = "stop"
    r = a.learn_move(None, "keep my moves")
    assert r["status"] == "done" and r["reason"] == "battle_won", r
    assert f.presses[n0] == ("stop", "A") and "B" not in [k for _, k in f.presses[n0:]]
    assert _skipped(r) == [{"type": "move_skipped", "move": "Ember", "reason": "keep my moves",
                           "personality": 0x11111111}]


def test_learn_move_not_discovered():
    for kw in ({"yes_no": False, "forget_cursor": True, "known": KNOWN},
               {"yes_no": True, "forget_cursor": True, "known": ("over", "battle")}):
        f, a, n0 = at_prompt(**kw)
        r = a.learn_move(1, "x")
        assert r["status"] == "failed" and r["reason"] == "not_discovered", kw
        assert len(f.presses) == n0 and "nuz discover" in r["hint"]


def test_learn_move_needs_the_open_prompt():
    f, a = mk(simple_turn(), known=KNOWN, yes_no=True, forget_cursor=True)
    r = a.learn_move(0, "x")
    assert r["status"] == "failed" and r["reason"] == "not_my_turn" and f.presses == []
    f, a, n0 = at_prompt()
    for bad in (4, -1, "1", True):
        r = a.learn_move(bad, "x")
        assert r["reason"] == "bad_action" and len(f.presses) == n0


def test_learn_move_forget_cursor_desync_presses_no_a():
    f, a, n0 = at_prompt()
    f.nodes["forget"]["cursor"] = {"name": "forget", "kind": "list", "max": 0}   # the byte never moves
    r = a.learn_move(2, "x")
    assert r["status"] == "failed" and r["reason"] == "menu_desync"
    assert [k for _, k in f.presses[n0:]] == ["A"] + ["Down", "Down", "Up", "Up", "Up", "Up", "Down", "Down"]
    assert f.cur == "forget" and "could not be found" in r["hint"]
    assert "Pressed: A (Yes), Down, Down, Up, Up, Up, Up, Down, Down; no A on a move" in r["hint"]
    assert "Scratch is highlighted" in r["hint"]


def test_learn_move_forget_screen_never_opens():
    f, a, n0 = at_prompt()
    f.nodes["prompt"]["on"]["A"] = None
    r = a.learn_move(2, "x")
    assert r["reason"] == "menu_desync" and [k for _, k in f.presses[n0:]] == ["A"]


def test_learn_move_hm_refused_leaves_the_screen_open():
    f, a, n0 = at_prompt()
    f.nodes["forget"]["on"]["A"] = None          # the summary screen ignores A on an HM
    r = a.learn_move(0, "x")
    assert r["status"] == "failed" and r["reason"] == "forget_refused" and f.cur == "forget"


@pytest.mark.parametrize("allowed", [True, False, None])     # None: the profile does not say
def test_learn_move_on_an_hm_slot_by_what_the_profile_says(monkeypatch, tmp_path, allowed):
    """Vine Whip (slot 3) is HM01's move: the battle packet marks it only where the game refuses; learn_move presses as
    for any move (the screen is what refuses), and a refusal names the HM unless the game is known to allow it."""
    (tmp_path / "extracted").mkdir()
    (tmp_path / "extracted" / "items.json").write_text(json.dumps({"1": {"name": "Hm01", "tm_move": FOUR[3]}}))
    monkeypatch.setattr(paths, "rom_dir", lambda rom_id: tmp_path)
    mech = {} if allowed is None else {"can_forget_hm": allowed}

    def prompt(refuses):
        f, a = mk(prompt_nodes(), party=PARTY4, player=bmon(255, moves=FOUR, pp=(10, 10, 10, 10)), known=KNOWN,
                  yes_no=True, forget_cursor=True)
        t = a.tables                        # the fake tables alone cannot build a packet
        t.profile = NS(rom_id="x", mechanics=mech, symbols={})
        t.species = lambda i: NS(name=f"Sp{i}", gender_ratio=255, types=(11, 11))
        t.move = lambda i: replace(PT.move(1), name=NAMES[i])
        t.type_chart, t.learnset = PT.type_chart, lambda sid: []
        a.profile.mechanics.update(mech)
        if refuses:
            f.nodes["forget"]["on"]["A"] = None
        r = a.battle_turn({"move": 0})
        assert r["reason"] == "choice_prompt" and r.get("packet"), r
        return a, r["packet"]

    a, packet = prompt(refuses=False)
    assert [o["option"] for o in packet["options"] if "not_possible" in o] == (
        ["forget slot 3"] if allowed is False else [])
    r = a.learn_move(3, "x")
    assert r["status"] == "done", r
    assert [e["forgot"] for e in r["new_events"] if e["type"] == "move_learned"] == ["Vine Whip"]
    a, _ = prompt(refuses=True)
    r = a.learn_move(3, "x")
    assert r["reason"] == "forget_refused" and ("HM move can't" in r["hint"]) is (allowed is not True), r["hint"]


def test_learn_move_continues_into_a_second_prompt():
    n = prompt_nodes()
    n["learned"] = text("And… HOTWINGS learned\nEmber!", "lv2")
    n["lv2"] = text("HOTWINGS is trying to\nlearn Surf.", "prompt2")
    n["prompt2"] = {"ctrl": "yesno", "text": "Delete a move to make\nroom for Surf?", "on": {}}
    f, a = mk(n, party=PARTY4, player=bmon(255, moves=FOUR, pp=(10, 10, 10, 10)), known=KNOWN, yes_no=True,
              forget_cursor=True)
    a.battle_turn({"move": 0})
    r = a.learn_move(0, "x")
    assert r["status"] == "interrupted" and r["prompt_kind"] == "learn_move" and r["move"] == "Surf"
    assert any(e["type"] == "move_learned" for e in r["new_events"])


def test_stale_prompt_text_after_answering_is_not_reported_again():
    f, a, n0 = at_prompt()
    # the forget screen closes back to the battle with the old question still in the text buffer for a while
    f.nodes["forget"]["on"]["A"] = "stale"
    f.nodes["stale"] = {"ctrl": "yesno", "text": "Delete a move to make\nroom for Ember?", "auto": (50, "poof")}
    r = a.learn_move(0, "x")
    assert r["status"] == "done", r


def _late(f, late, slow):
    """The keys ``slow(node, key)`` names act ``late`` frames after they go down, on whatever is open by then."""
    key, time, queue = f._key, f._time, []

    def tick(n):
        for _ in range(n):
            time(1)
            while queue and queue[0][0] <= f.frame:
                key(queue.pop(0)[1])
    f._time = tick
    f._key = lambda k: queue.append((f.frame + late, k)) if slow(f.cur, k) else key(k)


@pytest.mark.parametrize("late", [60, 100, 200])
@pytest.mark.parametrize("slot", [1, 2, 3])
def test_a_forget_cursor_that_moves_late_never_forgets_another_move(late, slot):
    f, a, n0 = at_prompt()
    seen = []
    _late(f, late, lambda node, k: node == "forget" and k in ("Up", "Down") and (seen.append(k) or len(seen) > 4))
    r = a.learn_move(slot, "x")                                      # late only after the calibration's four keys
    f.advance(500)
    if late < 120:                                                   # the whole wait: one press per row
        assert r["status"] == "done" and ("forget", "A") in f.presses and f.vals["forget"] == slot, r
        assert len(seen) == 4 + slot
    else:
        assert (r["status"], r["reason"]) == ("failed", "menu_desync") and f.cur == "forget", r
        assert ("forget", "A") not in f.presses


@pytest.mark.parametrize("late", [60, 100, 200])
@pytest.mark.parametrize("question", ["prompt", "stop"])
def test_a_yes_no_that_closes_late_never_answers_the_next_question(late, question):
    f, a, n0 = at_prompt()
    _late(f, late, lambda node, k: node == question)
    r = a.learn_move(None, "x")
    f.advance(500)
    assert "forget" not in f.visited, (r, f.visited)
    if late == 200 and question == "prompt":                         # the second No closes 'Stop learning?': said, not claimed
        assert (r["status"], r["reason"]) == ("failed", "menu_desync") and _skipped(r) == [], r
    else:
        assert r["status"] == "done" and len(_skipped(r)) == 1, r


# -- catch --------------------------------------------------------------------------------------
def selected(f):
    """The item menu's "<item> is selected." for the item at scroll + cursor of the ball pocket."""
    item = BAG[f.vals["bagscroll"] + f.vals["bagcur"]][0]
    return f"{FakeTables().item(item).name.upper()} is\nselected."


def catch_nodes(after_gotcha):
    both = [{"name": "pocket", "kind": "hlist", "max": 4}, {"name": "bagcur", "kind": "list", "max": 5}]
    return {"act": act(lambda f: "bag" if f.vals["act"] == 1 else None),
            "bag": {"cb2": "bag", "cursor": both,
                    "on": {"A": lambda f: "bagsub" if f.vals["pocket"] == 2 else None}},
            "bagsub": {"cb2": "bag", "vartext": selected, "on": {"A": "throw", "B": "bag"}},
            "throw": text("You used\nGREAT BALL!", "shake"),
            "shake": text("Shake…", "gotcha"),
            "gotcha": text("Gotcha!\nWurmple was caught!", after_gotcha),
            "dex": {"cb2": "dex", "on": {"A": "nick"}},
            "nick": {"ctrl": "yesno", "text": "Give a nickname to the\ncaptured Wurmple?", "on": {"A": "fade", "B": "fade"}},
            "fade": FADE, "over": OVER, "free": text("The ball broke free!", "act2"),
            "act2": act(None, on={"A": None})}


BAG = [(4, 5), (3, 2), (0, 0)]          # POKé BALL x5 (slot 0), GREAT BALL x2 (slot 1)


def mkc(after_gotcha="dex", known=("over", "battle", "bag", "dex"), bag=True, **kw):
    f = FakeBattle(catch_nodes(after_gotcha), "act", bag=BAG, vals={"act": 0, **kw.pop("vals", {})}, **kw)
    return f, BattleActor(f, make_profile(known, yes_no=True, bag=bag), tables(), reader=f.reader)


def test_catch_nickname_prompt_after_dex_page():
    f, a = mkc()
    r = a.catch("Great Ball")
    assert r["status"] == "interrupted" and r["reason"] == "choice_prompt" and r["prompt_kind"] == "nickname", r
    keys = f.keys()
    assert keys[:2] == ["Right", "A"]                                     # BAG
    assert keys[2:4] == ["Right", "Right"] and keys[4:5] == ["Down"]      # pocket 0->2, item 0->1
    assert keys[5:7] == ["A", "A"]                                        # select, USE
    assert f.vals["pocket"] == 2 and f.vals["bagcur"] == 1
    assert "dex" in f.visited and f.presses[-1][0] == "dex" and f.cur == "nick"   # A only on the dex page
    assert "B" not in keys and f.unexpected == []
    assert "the rules engine checks the throw" in r["hint"]


def test_yes_to_the_nickname_prompt_points_at_the_keyboard_not_an_unknown_screen():
    f, a = mkc(known=("over", "battle", "bag", "dex", "naming"))
    a.catch("Great Ball")
    f.nodes["nick"]["on"]["A"] = "kb"
    f.nodes["kb"] = {"cb2": "naming", "on": {}}
    r = a.answer_prompt("yes")
    assert r["status"] == "interrupted" and r["reason"] == "naming_keyboard", r
    assert "nickname(" in r["hint"] and f.cur == "kb" and f.presses[-1][0] == "nick"


@pytest.mark.parametrize("start", ["move", "bag"])
def test_catch_from_an_open_move_menu_or_bag_goes_back_then_throws(start):
    f, a = mkc(after_gotcha="fade")
    f.nodes["move"] = move_menu(None)
    f.nodes["bag"]["on"]["B"] = "act"
    f.cur = start
    r = a.catch("Poké Ball")
    assert (r["status"], r["reason"]) == ("done", "caught"), r
    assert f.keys()[:3] == ["B", "Right", "A"] and f.unexpected == []
    assert r["closed_first"].endswith("was open: B closed it first")


def test_catch_unknown_dex_page_stops_without_press():
    f, a = mkc(known=("over", "battle", "bag"))
    r = a.catch("Great Ball")
    assert r["reason"] == "unknown_screen" and r["observed_callback2"] == CB2["dex"] and f.cur == "dex"


def test_catch_done_when_no_nickname_page():
    f, a = mkc(after_gotcha="fade")
    r = a.catch("Poké Ball")
    assert r["status"] == "done" and r["reason"] == "caught", r
    assert f.vals["bagcur"] == 0 and f.keys()[0:2] == ["Right", "A"]
    assert [e["outcome"] for e in r["new_events"] if e["type"] == "battle_end"] == ["caught"]


def test_catch_broke_free_is_a_normal_turn():
    f, a = mkc(after_gotcha="free")
    f.nodes["gotcha"] = text("Oh no!\nThe POKéMON broke free!", "free")
    r = a.catch("Great Ball")
    assert r["status"] == "done" and r["reason"] == "turn", r


def test_catch_refused_without_ball():
    f, a = mkc()
    f.bag = [(3, 2)]
    r = a.catch("Poké Ball")
    assert r["status"] == "failed" and r["reason"] == "no_ball" and f.presses == []
    f.bag = [(4, 0)]
    assert a.catch("Poké Ball")["reason"] == "no_ball" and f.presses == []


def test_catch_refused_in_trainer_battle_and_without_discovery():
    f, a = mkc(trainer=True)
    r = a.catch("Poké Ball")
    assert r["reason"] == "illegal_action" and f.presses == []
    f, a = mkc(bag=False)
    r = a.catch("Poké Ball")
    assert r["status"] == "failed" and r["reason"] == "not_discovered" and f.presses == []


def test_catch_bag_cursor_desync_stops():
    f, a = mkc()
    f.nodes["bag"]["cursor"] = [{"name": "pocket", "kind": "hlist", "max": 0}]
    r = a.catch("Great Ball")
    assert r["reason"] == "menu_desync" and f.keys()[2:] == ["Right", "Right"]     # one retry (a dropped press), then stop


def test_catch_counts_the_ball_pocket_scroll():
    """The pocket is scrolled by 1: visible row 0 is the Great Ball, so no Down (row 1 would be the next item)."""
    f, a = mkc(vals={"act": 0, "bagscroll": 1})
    r = a.catch("Great Ball")
    assert r["reason"] == "choice_prompt", r
    assert f.keys()[:5] == ["Right", "A", "Right", "Right", "A"] and f.vals["bagcur"] == 0
    assert "throw" in f.visited and f.unexpected == []


def test_catch_item_menu_naming_another_ball_backs_out():
    f, a = mkc()
    f.nodes["bagsub"]["vartext"] = "POKé BALL is\nselected."
    r = a.catch("Great Ball")
    assert r["status"] == "failed" and r["reason"] == "menu_desync" and "names another item" in r["hint"], r
    assert ("bagsub", "A") not in f.presses and f.presses[-1] == ("bagsub", "B") and "throw" not in f.visited


@pytest.mark.parametrize("said", ["You already used your\nencounter for this area!", "The BOX is full.",
                                  "Cannot throw a ball!\nThere's no Pokémon in sight!"])
def test_catch_refused_by_the_game_goes_back_to_the_action_menu(said):
    f, a = mkc()
    f.nodes["bagsub"]["on"]["A"] = "refusal"
    f.nodes["refusal"] = {"cb2": "bag", "vartext": said, "on": {"A": "bag"}}
    f.nodes["bag"]["on"]["B"] = "act"
    r = a.catch("Great Ball")
    assert (r["status"], r["reason"]) == ("failed", "refused_by_game"), r
    assert " ".join(said.split()) in r["hint"] and "no ball was thrown" in r["hint"]
    assert f.presses[-2:] == [("refusal", "A"), ("bag", "B")] and f.cur == "act" and f.unexpected == []
    assert "throw" not in f.visited and not r["new_events"]


@pytest.mark.parametrize("printing", [0, 120])
def test_a_refused_ball_is_kept_and_the_next_catch_reads_its_own_answer(printing):
    """The text can still print when the A comes (that A is lost, B closes the text as A does); the same words twice."""
    f, a = mkc()
    f.nodes["bagsub"]["on"]["A"] = "refusal"
    f.nodes["refusal"] = {"cb2": "bag", "vartext": "The BOX is full.", "deaf": printing, "on": {"A": "bag", "B": "bag"}}
    f.nodes["bag"]["on"]["B"] = "act"
    for _ in range(2):
        r = a.catch("Great Ball")
        assert (r["status"], r["reason"]) == ("failed", "refused_by_game") and f.cur == "act", r
    assert [p for p in f.presses if p == ("bagsub", "A")] == [("bagsub", "A")] * 2      # one USE a call
    assert not a._turn_open and "throw" not in f.visited and f.unexpected == []
    f.nodes["bagsub"]["on"]["A"] = "throw"
    assert a.catch("Great Ball")["reason"] == "choice_prompt" and "throw" in f.visited


def test_a_thrown_ball_whose_bag_fades_with_the_no_effect_text_is_no_refusal():
    """CannotUseItemsInBattle writes "won't have any effect" to gStringVar4 for a ball it lets through too."""
    f, a = mkc(after_gotcha="fade")
    f.nodes["bagsub"]["on"]["A"] = "closing"
    f.nodes["closing"] = {"cb2": "bag", "vartext": "It won't have any effect.", "auto": (60, "throw"), "on": {}}
    r = a.catch("Great Ball")
    assert (r["status"], r["reason"]) == ("done", "caught") and f.unexpected == [], r


def test_catch_question_in_the_bag_is_not_answered():
    f, a = mkc()
    f.nodes["bagsub"]["on"]["A"] = "ask"
    f.nodes["ask"] = {"cb2": "bag", "vartext": "Throw it away?", "on": {}}
    r = a.catch("Great Ball")
    assert r["reason"] == "menu_desync" and f.cur == "ask" and f.unexpected == []


def _late_menu(f, frames, use_target="throw"):
    """The item menu opens only `frames` after the ball is selected; A before that is ignored (unexpected)."""
    f.nodes["bag"]["on"]["A"] = lambda f: "bagpre" if f.vals["pocket"] == 2 else None
    f.nodes["bagpre"] = {"cb2": "bag", "auto": (frames, "bagsub"), "on": {}}
    f.nodes["bagsub"]["on"]["A"] = use_target


def test_catch_waits_for_the_item_menu_before_use():
    f, a = mkc()
    _late_menu(f, 60)
    r = a.catch("Great Ball")
    assert r["reason"] == "choice_prompt", r
    assert f.unexpected == []                                            # no A while the menu was still closed
    assert ("bagsub", "A") in f.presses and ("bagpre", "A") not in f.presses   # USE only on the item menu
    assert f.visited.index("bagsub") < f.visited.index("throw")


def test_catch_item_menu_never_opens_presses_nothing_more():
    f, a = mkc()
    _late_menu(f, 10_000)
    r = a.catch("Great Ball")
    assert r["reason"] == "menu_desync" and "item menu did not open" in r["hint"], r
    assert f.keys().count("A") == 4   # BAG A + 3 selects


def test_catch_dropped_use_is_a_desync_without_more_presses():
    f, a = mkc()
    _late_menu(f, 0, use_target=None)
    r = a.catch("Great Ball")
    assert r["status"] == "failed" and r["reason"] == "menu_desync", r
    assert "USE did not register" in r["hint"]
    assert f.keys().count("A") == 1 + 1 + 3 and f.cur == "bagsub" and f.unexpected == []


def test_catch_normal_path_reaches_the_throw_text():
    f, a = mkc(after_gotcha="fade")
    r = a.catch("Great Ball")
    assert r["status"] == "done" and r["reason"] == "caught", r
    assert "throw" in f.visited and f.unexpected == []


def _drop_first(f, node, n):
    """The node ignores its first n A presses (a dropped input), then behaves as before."""
    orig = f.nodes[node]["on"]["A"]
    cnt = {"n": 0}

    def on_a(fk):
        cnt["n"] += 1
        if cnt["n"] <= n:
            return None
        return orig(fk) if callable(orig) else orig
    f.nodes[node]["on"]["A"] = on_a


def test_catch_select_dropped_once_retries_once():
    f, a = mkc()
    _drop_first(f, "bag", 1)
    r = a.catch("Great Ball")
    assert r["reason"] == "choice_prompt", r
    assert f.presses.count(("bag", "A")) == 2 and "throw" in f.visited
    assert "select A repeated" in r["hint"] and f.unexpected == []


def test_catch_use_dropped_once_retries_once():
    f, a = mkc()
    _drop_first(f, "bagsub", 1)
    r = a.catch("Great Ball")
    assert r["reason"] == "choice_prompt", r
    assert f.presses.count(("bagsub", "A")) == 2 and "USE A repeated" in r["hint"]


def test_catch_select_dropped_three_times_desyncs():
    f, a = mkc()
    _drop_first(f, "bag", 99)
    r = a.catch("Great Ball")
    assert r["reason"] == "menu_desync" and "item menu did not open" in r["hint"], r
    assert f.keys().count("A") == 1 + 3


def test_catch_changed_cursor_between_tries_does_not_retry():
    f, a = mkc()
    orig = f.nodes["bag"]["on"]["A"]

    def on_a(fk):
        fk.vals["bagcur"] = 0                       # the cursor moved under us; select not accepted
        return None
    f.nodes["bag"]["on"]["A"] = on_a
    r = a.catch("Great Ball")
    assert r["reason"] == "menu_desync" and "cursor changed" in r["hint"], r
    assert f.keys().count("A") == 2


def test_catch_late_menu_takes_the_retry_as_use_without_a_blind_a():
    """The item menu opened between the last poll and the select retry, so the retry A was USE and
    the bag closed: stop as a desync and press nothing on the battle text."""
    f, a = mkc()
    cnt = {"n": 0}

    def on_a(fk):
        cnt["n"] += 1
        if fk.vals["pocket"] != 2:
            return None
        return None if cnt["n"] == 1 else "throw"   # 1st select dropped; the retry lands on USE
    f.nodes["bag"]["on"]["A"] = on_a
    r = a.catch("Great Ball")
    assert r["reason"] == "menu_desync" and "left the bag" in r["hint"], r
    assert f.presses.count(("bag", "A")) == 2 and ("bagsub", "A") not in f.presses
    assert f.keys().count("A") == 1 + 2 and f.cur == "throw"   # BAG + 2 selects; nothing on the text


def test_nickname_answer_ends_the_battle_as_caught():
    f, a = mkc()
    assert a.catch("Great Ball")["prompt_kind"] == "nickname"
    r = a.answer_prompt("no")
    ev = [e for e in r["new_events"] if e["type"] == "battle_end"]
    assert r["reason"] == "caught" and [e["outcome"] for e in ev] == ["caught"], r


def test_a_new_battle_does_not_inherit_caught():
    f, a = mkc(after_gotcha="fade")
    assert a.catch("Great Ball")["reason"] == "caught"
    assert a._battle_lines == []
    a._observe(a._begin({}), "Wild Wurmple appeared!")
    assert a._outcome(a._begin({})) == "unknown"      # not caught; no KO text and a live foe: not "won" either


def test_learn_move_none_refused_while_the_forget_screen_is_open():
    f, a, n0 = at_prompt()
    f.nodes["forget"]["vartext"] = "Delete a move to make\nroom for Ember?"      # the stale question text
    f.cur = "forget"
    r = a.learn_move(None, "x")
    assert r["status"] == "failed" and r["reason"] == "not_my_turn", r
    assert len(f.presses) == n0


# -- tides-04 stretch 4 (notes item 98): the forget screen is the summary screen's heap struct, it fades in -------------
LEARNED = [dict(PARTY4[0], moves=m) for m in ((52, 45, 10, 22), (33, 52, 10, 22), (33, 45, 52, 22), (33, 45, 10, 52))]


def live_like(slot=None):
    """The battle's forget screen as tides-04 met it: keys are lost for 40 frames after its callback2 is set, the
    field-learned gMoveForgetCursor address reads 0 whatever the screen shows, and the game writes the learned move
    into the party before "X forgot Y."."""
    f, a, n0 = at_prompt()
    f.nodes["forget"]["deaf"] = 40
    f.stale_forget = True
    f.nodes["forgot"]["party"] = [LEARNED[slot]] + PARTY4[1:] if slot is not None else PARTY4
    return f, a, n0


def _learned(r):
    return [e for e in r["new_events"] if e["type"] == "move_learned"]


CAL = ["Down", "Down", "Up", "Up"]


@pytest.mark.parametrize("slot,keys,forgot", [(0, ["A", *CAL, "A"], "Tackle"),                       # e001112/e001123
                                              (1, ["A", *CAL, "Down", "A"], "Growl"),                # e001347
                                              (2, ["A", *CAL, "Down", "Down", "A"], "Scratch")])     # e001523
def test_tides04_forget_waits_for_the_fade_in_and_calibrates_the_cursor(slot, keys, forgot):
    f, a, n0 = live_like(slot)
    r = a.learn_move(slot, "a better move")
    assert r["status"] == "done" and r["reason"] == "battle_won", r
    assert [k for _, k in f.presses[n0:]][:len(keys)] == keys and f.unexpected == []
    assert f.presses[n0 + len(keys) - 1] == ("forget", "A") and f.vals["forget"] == slot
    # audit r4 #10: move_slot is the new move's index in the learner's moves (party RAM), with its personality
    assert _learned(r) == [{"type": "move_learned", "mon": "HOTWINGS", "learned": "Ember", "forgot": forgot,
                            "reason": "a better move", "move_slot": slot, "personality": 0x11111111}]


def test_tides04_e001350_a_second_call_finishes_from_the_open_forget_screen():
    # e001349 left the forget screen open (its Down was lost in the fade-in); the next learn_move(1) went to the field
    # path and stuck on the stale address. Now the actor owns that screen and goes on from where the cursor is.
    f, a, n0 = live_like(1)
    f.cur = "forget"
    assert a.owns_forget_screen()
    r = a.learn_move(1, "Baby-Doll Eyes does Growl's job")
    assert r["status"] == "done", r
    assert [k for _, k in f.presses[n0:]][:6] == [*CAL, "Down", "A"] and f.presses[n0 + 5] == ("forget", "A")
    assert _learned(r)[0]["forgot"] == "Growl"


def test_a_forget_that_took_another_row_is_reported_from_the_party():
    # row == slot is an assumption (seen live in the field): the party's moves after the learn are the proof
    f, a, n0 = live_like(1)
    f.nodes["forgot"]["party"] = [LEARNED[2]] + PARTY4[1:]       # the game forgot Scratch, not Growl
    r = a.learn_move(1, "x")
    assert _learned(r)[0]["forgot"] == "Scratch" and "Growl" in r["warning"] and "Scratch" in r["warning"]


def test_a_learn_finished_by_raw_presses_logs_the_forgotten_move(monkeypatch):
    # tides-04: after each failed learn_move the player pressed Down / A with press_buttons, then battle_turn
    # advance; move_learned said forgot null, "free slot". The party's moves before and after say what went.
    f, a, n0 = live_like(2)
    monkeypatch.setattr(learn_mod, "calibrate_cursor", lambda c, tap, start=None: (None, "no single byte"))
    r = a.learn_move(2, "Poison Sting over Focus Energy")
    assert r["reason"] == "menu_desync" and "Pressed: A (Yes); no A on a move" in r["hint"]
    for k in ("Down", "Down", "A"):                                    # press_buttons
        f.press([KeyPress(keys=(k,), hold=6, release=15)])
    r = a.battle_turn({"advance": True})
    assert _learned(r) == [{"type": "move_learned", "mon": "HOTWINGS", "learned": "Ember", "forgot": "Scratch",
                            "reason": "Poison Sting over Focus Energy", "move_slot": 2, "personality": 0x11111111}], r


def test_a_learn_answered_only_by_hand_still_logs_the_forgotten_move():
    f, a, n0 = live_like(1)
    f.advance(60)
    for k in ("A", "Down", "A"):
        f.press([KeyPress(keys=(k,), hold=6, release=50)])
    r = a.battle_turn({"advance": True})
    assert [(e["forgot"], e["reason"]) for e in _learned(r)] == [("Growl", "answered by hand (press_buttons)")], r


def test_a_free_slot_learn_is_still_logged_as_one():
    n = win_nodes("fade")
    n["learn1"] = text("HOTWINGS learned\nEmber!", "fade")
    f, a = mk(n, known=KNOWN, yes_no=True, forget_cursor=True)
    r = a.battle_turn({"move": 0})
    assert [(e["forgot"], e["reason"]) for e in _learned(r)] == [(None, "free slot")], r


def test_learn_move_inside_the_evolution_scene_names_the_evolving_mon(monkeypatch):
    # "is trying to learn" is overwritten before the stop and the decision call logs nothing: the scene's mon is used,
    # not "the only 4-move mon" (here there are two)
    seen = []
    monkeypatch.setattr(actor_mod, "move_learn_packet",
                        lambda mon, mid, tb, rules=None, **kw: seen.append(mon.nickname) or {"packet": "L"})
    n = win_nodes("evo")
    n["evo"] = {"cb2": "evo", "vartext": "What?\nHOTWINGS is evolving!", "on": {"A": "evo2"}}
    n["evo2"] = {"cb2": "evo", "vartext": "HOTWINGS evolved into Sp256!", "on": {"A": "evo3"}}
    n["evo3"] = {"cb2": "evo", "vartext": "Delete a move to make\nroom for Ember?", "on": {"A": "forget"}}
    n["forget"] = {"cb2": "forget", "cursor": {"name": "forget", "kind": "list", "max": 4}, "on": {"A": "evo4"}}
    n["evo4"] = {"cb2": "evo", "vartext": "HOTWINGS learned\nEmber!", "on": {"A": "fade"}}
    n["fade"], n["over"] = FADE, OVER
    party = [PARTY4[0], dict(PARTY4[1], moves=(33, 45, 10, 99), pp=(1, 1, 1, 1), hp=20)]
    f, a = mk(n, party=party, known=KNOWN, yes_no=True, forget_cursor=True)
    assert a.battle_turn({"move": 0})["reason"] == "evolution"
    r = a.battle_turn({"evolution": "allow"})
    assert r["prompt_kind"] == "learn_move" and r["packet"] == {"packet": "L"} and seen == ["HOTWINGS"], r
    r = a.learn_move(3, "x")
    ml = [e for e in r["new_events"] if e["type"] == "move_learned"]
    assert [(e["mon"], e["forgot"]) for e in ml] == [("HOTWINGS", "Vine Whip")], r


def _evo_learn_nodes():
    n = win_nodes("evo")
    n["evo"] = {"cb2": "evo", "vartext": "What?\nHOTWINGS is evolving!", "on": {"A": "evo2"}}
    n["evo2"] = {"cb2": "evo", "vartext": "HOTWINGS evolved into Sp256!", "on": {"A": "evo3"}}
    n["evo3"] = {"cb2": "evo", "vartext": "Delete a move to make\nroom for Ember?", "on": {"A": "forget"}}
    n["forget"] = {"cb2": "forget", "cursor": {"name": "forget", "kind": "list", "max": 4}, "on": {"A": "evo4"}}
    n["evo4"] = {"cb2": "evo", "vartext": "HOTWINGS learned\nEmber!", "on": {"A": "fade"}}
    n["fade"], n["over"] = FADE, OVER
    return n


@pytest.mark.parametrize("known", [KNOWN + ("evo",), KNOWN])
def test_learn_move_inside_an_allowed_evolution_finishes_the_scene(known):
    # the agent already allowed HOTWINGS' evolution: learn_move's own call must not ask again (B6)
    f, a = mk(_evo_learn_nodes(), party=PARTY4, known=known, yes_no=True, forget_cursor=True)
    assert a.battle_turn({"move": 0})["reason"] == "evolution"
    r = a.battle_turn({"evolution": "allow"})
    assert r["prompt_kind"] == "learn_move" and a._evo["personality"] is not None, r
    r = a.learn_move(3, "x")
    assert r["status"] == "done" and r["reason"] == "battle_won", r
    assert f.unexpected == [] and "B" not in f.keys()
    ml = [e for e in r["new_events"] if e["type"] == "move_learned"]   # kept though the battle end cleared _learn_ctx
    assert [(e["mon"], e["forgot"]) for e in ml] == [("HOTWINGS", "Vine Whip")], r


def test_learn_question_on_another_scene_callback_stays_the_actors():
    # audit r4 #7a (items 188, 192): the scene's callback2 at the question may differ from the one at "is evolving"
    f, a = mk(_evo_learn_nodes(), party=PARTY4, known=KNOWN, yes_no=True, forget_cursor=True)
    a.battle_turn({"move": 0})
    assert a.battle_turn({"evolution": "allow"})["prompt_kind"] == "learn_move"
    assert a._pending_learn["evo"] is True
    f.nodes["evo3"]["cb2"] = "mystery"
    assert a.in_evolution_scene() and a._evo["cb2_seen"] == [CB2["mystery"]]
    r = a.learn_move(3, "x")
    assert r["status"] == "done" and r["reason"] == "battle_won", r
    assert r["observed_callback2"] == CB2["mystery"] and f.unexpected == [] and "B" not in f.keys()
    assert [(e["mon"], e["forgot"]) for e in _learned(r)] == [("HOTWINGS", "Vine Whip")], r


@pytest.mark.parametrize("where", ["party", "over"])
def test_a_stale_learn_question_text_off_the_scene_is_not_the_scenes(where):
    # a learn finished by hand left _evo and _pending_learn; the battle buffer still holds "make room for Ember?".
    # On the party menu (a field TM question) or the overworld that is the field's, not the actor's
    f, a = mk(_evo_learn_nodes(), party=PARTY4, known=KNOWN + ("party",), yes_no=True, forget_cursor=True)
    a.battle_turn({"move": 0})
    a.battle_turn({"evolution": "allow"})
    f.nodes["evo3"]["cb2"] = where
    assert not a.in_evolution_scene()


def test_a_cancelled_evolution_does_not_press_through_from_the_forget_screen(monkeypatch):
    f, a = mk(_evo_learn_nodes(), party=PARTY4, known=KNOWN, yes_no=True, forget_cursor=True)
    a.battle_turn({"move": 0})
    a.battle_turn({"evolution": "allow"})
    a._evo["decision"] = "cancel"
    f.press([KeyPress(keys=("A",), hold=6, release=50)])                 # press_buttons A (Yes)
    assert f.cur == "forget" and a.owns_forget_screen()
    modes, drive = [], a._drive
    monkeypatch.setattr(a, "_drive", lambda call, *k, **kw: modes.append(call.evo_mode) or drive(call, *k, **kw))
    a.learn_move(3, "x")
    assert modes and set(modes) == {None}


def test_an_evolution_learn_question_of_another_move_is_not_the_scenes():
    f, a = mk(_evo_learn_nodes(), party=PARTY4, known=KNOWN, yes_no=True, forget_cursor=True)
    a.battle_turn({"move": 0})
    a.battle_turn({"evolution": "allow"})
    f.nodes["evo3"].update(cb2="mystery", vartext="Delete a move to make\nroom for Tackle?")
    assert not a.in_evolution_scene()


@pytest.mark.parametrize("known", [KNOWN + ("evo",), KNOWN])
def test_learn_move_from_a_forget_screen_opened_by_hand_finishes_the_scene(known):
    # audit r4 #7b (item 188): a hand A opened the forget screen; after the forget the scene's "Poof!" and "learned"
    # pages are the actor's to press, not an unexpected text
    n = _evo_learn_nodes()
    n["forget"]["on"] = {"A": "poof"}
    n["poof"] = {"cb2": "evo", "vartext": "1, 2, and… … … Poof!", "on": {"A": "forgot"}}
    n["forgot"] = {"cb2": "evo", "vartext": "HOTWINGS forgot\nVine Whip.", "on": {"A": "evo4"}}
    n["evo4"]["vartext"] = "And… HOTWINGS learned\nEmber!"
    f, a = mk(n, party=PARTY4, known=known, yes_no=True, forget_cursor=True)
    a.battle_turn({"move": 0})
    a.battle_turn({"evolution": "allow"})
    f.press([KeyPress(keys=("A",), hold=6, release=50)])                 # press_buttons A (Yes)
    assert f.cur == "forget" and a.owns_forget_screen()
    r = a.learn_move(3, "x")
    assert r["status"] == "done" and r["reason"] == "battle_won", r
    assert f.unexpected == [] and "B" not in f.keys() and f.cur == "over"
    assert [(e["mon"], e["forgot"]) for e in _learned(r)] == [("HOTWINGS", "Vine Whip")], r


def test_another_mons_scene_after_a_learn_inside_an_evolution_still_asks():
    n = _evo_learn_nodes()
    n["evo4"]["on"] = {"A": "evo_b"}
    n["evo_b"] = {"cb2": "evo", "vartext": "What?\nSIDEKICK is evolving!", "on": {"A": "fade"}}
    f, a = mk(n, party=PARTY4, known=KNOWN + ("evo",), yes_no=True, forget_cursor=True)
    a.battle_turn({"move": 0})
    a.battle_turn({"evolution": "allow"})
    r = a.learn_move(3, "x")
    assert r["status"] == "interrupted" and r["reason"] == "evolution" and r["mon"] == "SIDEKICK", r
    assert f.cur == "evo_b" and f.presses[-1][0] != "evo_b"       # nothing pressed on SIDEKICK's scene


def _field_evo_nodes():
    """A field evolution scene (stone / Rare Candy) at its learn texts: gStringVar4 keeps the congratulations text,
    the learn pages go to the battle buffer; afterwards the game returns to the party menu (no battle)."""
    v = "Congratulations! Your\nHOTWINGS evolved into Sp256!"

    def page(t, nxt, **kw):
        return {"cb2": "evo", "text": t, "vartext": v, "on": {"A": nxt}, **kw}
    return {"t1": page("HOTWINGS is trying to\nlearn Ember.", "t2"),
            "t2": page("But, HOTWINGS can't learn\nmore than four moves.", "q"),
            "q": page("Delete a move to make\nroom for Ember?", "forget", on={"A": "forget", "B": "stop"}),
            "stop": page("Stop learning\nEmber?", "didnt", on={"A": "didnt", "B": "q"}),
            "didnt": page("HOTWINGS did not learn\nEmber.", "party"),
            "forget": {"cb2": "forget", "cursor": {"name": "forget", "kind": "list", "max": 4}, "on": {"A": "poof"}},
            "poof": page("1, 2, and… … … Poof!", "forgot"),
            "forgot": page("HOTWINGS forgot\nVine Whip.", "learned"),
            "learned": page("And… HOTWINGS learned\nEmber!", "party"),
            "party": {"cb2": "party"}}


def _field_actor(monkeypatch, seen):
    monkeypatch.setattr(actor_mod, "move_learn_packet",
                        lambda mon, mid, tb, rules=None, **kw: seen.append(mon.nickname) or {"packet": "L"})
    party = [PARTY4[0], dict(PARTY4[1], moves=(33, 45, 10, 99), pp=(1, 1, 1, 1), hp=20)]   # two 4-move mons
    f, a = mk(_field_evo_nodes(), "t1", party=party, known=KNOWN + ("evo", "party"), yes_no=True, forget_cursor=True)
    a._evo = {"cb2": CB2["evo"], "nick": "SIDEKICK", "from": None, "to": None, "to_species": None,
              "personality": 0x22222222, "decision": "allow"}          # stale: a battle ended under press_buttons
    return f, a


def test_field_evolution_scene_is_adopted_answered_and_closed_without_a_battle_end(monkeypatch):
    seen = []
    f, a = _field_actor(monkeypatch, seen)
    r = a.adopt_field_evolution(0x11111111)
    assert r["prompt_kind"] == "learn_move" and r["packet"] == {"packet": "L"} and seen == ["HOTWINGS"], r
    assert f.cur == "q" and f.keys() == ["A", "A"] and a.in_evolution_scene()      # the two pages, not the question
    assert a._evo["personality"] == 0x11111111 and a._evo["field"]
    r = a.learn_move(3, "Ember over Vine Whip")
    assert r["status"] == "done" and r["reason"] == "field_scene_closed", r
    assert not any(e["type"] == "battle_end" for e in r["new_events"])
    ml = [e for e in r["new_events"] if e["type"] == "move_learned"]
    assert [(e["mon"], e["forgot"], e["learned"]) for e in ml] == [("HOTWINGS", "Vine Whip", "Ember")], r
    assert f.cur == "party" and f.unexpected == [] and "B" not in f.keys() and a._evo is None
    assert not a.in_evolution_scene()


def test_field_evolution_learn_move_none_keeps_the_moves(monkeypatch):
    f, a = _field_actor(monkeypatch, [])
    a.adopt_field_evolution(0x11111111)
    r = a.learn_move(None, "keep")
    assert r["status"] == "done" and r["reason"] == "field_scene_closed", r
    assert [e["type"] for e in r["new_events"]] == ["move_skipped"] and "forget" not in f.visited
    assert f.cur == "party" and f.unexpected == [] and a._evo is None


def test_field_evolution_not_adopted_without_the_mon_presses_nothing(monkeypatch):
    f, a = _field_actor(monkeypatch, [])
    r = a.adopt_field_evolution(0x99999999)
    assert r["status"] == "failed" and r["reason"] == "not_adopted" and f.keys() == [] and a._evo is None, r


class Ewram:
    """EWRAM with a cursor byte (Down/Up), a tile byte that animates in step with every press and also on its own, and
    bytes redrawn with the row (row % 2, min(row, 1), row % 2 + 3) that pass a one-step test (live: 81 of them)."""
    CUR, TILE = 0x218EA, 0x5530

    def __init__(self, twin=None, cur=0):
        self.m = bytearray(0x40000)
        self.m[self.CUR], self.twin = cur, twin
        if twin is not None:
            self.m[0x100] = cur + twin

    def tap(self, k):
        d = 1 if k == "Down" else -1
        if 0 <= self.m[self.CUR] + d <= 4:
            self.m[self.CUR] += d
            self.m[self.TILE] = (self.m[self.TILE] + d) % 256
            r = self.m[self.CUR]
            self.m[0x2AF5D:0x2AF60] = bytes([r % 2, min(r, 1), r % 2 + 3])
            if self.twin is not None:
                self.m[0x100] = r + self.twin             # a second steady byte that follows the cursor, offset by twin

    def advance(self, n):
        self.m[self.TILE] = (self.m[self.TILE] + 7) % 256

    def read_many(self, rs):
        return [bytes(self.m[a - 0x02000000:a - 0x02000000 + n]) for a, n in rs]


def test_calibrate_cursor_drops_bytes_that_change_by_themselves():
    e = Ewram()
    assert learn_mod.calibrate_cursor(e, e.tap) == ([0x02000000 + Ewram.CUR], "")
    assert e.m[Ewram.CUR] == 0


@pytest.mark.parametrize("row", [3, 4])
def test_calibrate_cursor_on_the_bottom_rows_goes_up_first(row):
    e = Ewram(cur=row)
    assert learn_mod.calibrate_cursor(e, e.tap)[0] == [0x02000000 + Ewram.CUR] and e.m[Ewram.CUR] <= 4


def test_a_one_step_test_would_take_the_redraw_bytes():
    e = Ewram()
    x0 = bytes(e.m)
    e.tap("Down")
    x1 = bytes(e.m)
    e.tap("Up")
    one = [i for i in range(len(x0)) if x1[i] - x0[i] == 1 and e.m[i] == x0[i] and i != Ewram.TILE]
    assert len(one) > 1 and learn_mod.calibrate_cursor(e, e.tap)[0] == [0x02000000 + Ewram.CUR]


def test_calibrate_cursor_refuses_two_unlike_candidates_without_a_start():
    e = Ewram(twin=1)
    addr, why = learn_mod.calibrate_cursor(e, e.tap)
    assert addr is None and "2 bytes" in why and e.m[Ewram.CUR] == 0


def test_calibrate_cursor_takes_a_copy_of_the_cursor():      # note 369: two bytes, both the cursor
    e = Ewram(twin=0)
    addrs, _ = learn_mod.calibrate_cursor(e, e.tap)
    assert len(addrs) == 2 and all(e.read_many([(a, 1)])[0][0] == e.m[Ewram.CUR] for a in addrs)


def test_calibrate_cursor_picks_the_byte_that_started_on_the_top_row():
    e = Ewram(twin=1)
    assert learn_mod.calibrate_cursor(e, e.tap, 0)[0] == [0x02000000 + Ewram.CUR]


def _learn_at(a, lines=(), text="Delete a move to make\nroom for Ember?"):
    return a._learn_prompt(NS(lines=list(lines)), NS(text=text, cb2=CB2["evo"]))


def test_learn_prompt_after_an_unnamed_evolution_guesses_no_4_move_mon(monkeypatch):
    # the only 4-move member (HOTWINGS) may not be the learner: no packet beats the wrong Pokémon's
    monkeypatch.setattr(actor_mod, "move_learn_packet", lambda *a_, **kw: {"packet": "L"})
    f, a = mk({"act": act("act")}, party=PARTY4, known=KNOWN)
    a._evo = {"cb2": CB2["evo"], "nick": None, "from": None, "to": None, "to_species": None, "personality": None}
    r = _learn_at(a)
    assert r["packet"] is None and r["packet_note"], r


def test_learn_prompt_finds_the_learner_in_earlier_calls_of_the_battle(monkeypatch):
    seen = []
    monkeypatch.setattr(actor_mod, "move_learn_packet",
                        lambda mon, mid, tb, **kw: seen.append(mon.nickname) or {"packet": "L"})
    f, a = mk({"act": act("act")}, party=PARTY4, known=KNOWN)
    a._battle_lines = ["SIDEKICK is trying to learn Ember."]
    assert _learn_at(a)["packet"] == {"packet": "L"} and seen == ["SIDEKICK"]


def test_learn_prompt_does_not_reuse_an_answered_question(monkeypatch):
    seen = []
    monkeypatch.setattr(actor_mod, "move_learn_packet",
                        lambda mon, mid, tb, **kw: seen.append(mon.nickname) or {"packet": "L"})
    f, a = mk({"act": act("act")}, party=PARTY4, known=KNOWN)
    for done in ("SIDEKICK learned Ember!", "SIDEKICK did not learn Ember."):
        a._battle_lines = ["SIDEKICK is trying to learn Ember.", done]
        _learn_at(a)
    assert "SIDEKICK" not in seen, seen


# -- tides-05 note 369: in battle a second EWRAM byte follows the forget cursor ------------------------------------------
COPY = 0x0201F000          # below the real cursor (SUMBLK in live_like): the copy is the first candidate


def with_copy(f, off=0):
    """The forget screen also holds a byte that reads the cursor row + off (0: an exact copy)."""
    mem = f._mem
    f._mem = lambda: {**mem(), COPY: bytes([f.vals["forget"] + off])}


@pytest.mark.parametrize("slot,keys,forgot", [(0, ["A", *CAL, "A"], "Tackle"),
                                              (2, ["A", *CAL, "Down", "Down", "A"], "Scratch")])
def test_note369_an_exact_copy_of_the_cursor_still_forgets_the_slot(slot, keys, forgot):
    f, a, n0 = live_like(slot)
    with_copy(f)
    r = a.learn_move(slot, "a better move")
    assert r["status"] == "done" and r["reason"] == "battle_won", r
    pressed = [k for _, k in f.presses[n0:]]
    assert pressed[:len(keys)] == keys and f.presses[n0 + len(keys) - 1] == ("forget", "A") and f.vals["forget"] == slot
    assert set(pressed[len(keys):]) <= {"A"} and "poof" in f.visited and f.unexpected == []   # "Poof!" advanced by learn_move
    assert _learned(r) == [{"type": "move_learned", "mon": "HOTWINGS", "learned": "Ember", "forgot": forgot,
                            "reason": "a better move", "move_slot": slot, "personality": 0x11111111}]


def test_note369_an_offset_copy_loses_to_the_byte_on_the_opening_row():
    f, a, n0 = live_like(2)
    with_copy(f, 1)                                     # a 1-based row: passes the test too, but started on 1
    r = a.learn_move(2, "x")
    assert r["status"] == "done", r
    assert [k for _, k in f.presses[n0:]][:8] == ["A", *CAL, "Down", "Down", "A"] and f.vals["forget"] == 2
    assert _learned(r)[0]["forgot"] == "Scratch"


def test_note369_an_open_forget_screen_with_an_unlike_second_byte_refuses():
    f, a, n0 = live_like(1)
    with_copy(f, 1)
    f.cur = "forget"                                    # opened by hand: no known opening row
    r = a.learn_move(1, "x")
    assert (r["status"], r["reason"]) == ("failed", "menu_desync"), r
    assert [k for _, k in f.presses[n0:]] == CAL and f.cur == "forget"
    assert "Pressed: Down, Down, Up, Up; no A on a move" in r["hint"] and "Growl is highlighted" in r["hint"]
    assert _learned(r) == []


# -- review of note 369: every candidate byte must read the chosen row before A ------------------------------------------
def copy_reads(f, fn):
    """A copy that reads alike in calibration's snapshots, then fn(k, row) at its k-th read() after it (from 1)."""
    with_copy(f)
    read, k = f.read, [0]

    def rd(addr, n):
        if addr != COPY:
            return read(addr, n)
        k[0] += 1
        return bytes([fn(k[0], f.vals["forget"])])
    f.read = rd


def _no_forget_a(f, n0, r, keys):
    assert (r["status"], r["reason"]) == ("failed", "menu_desync"), r
    assert [k for _, k in f.presses[n0:]] == keys and f.cur == "forget" and _learned(r) == []
    assert f"Pressed: {', '.join(['A (Yes)'] + keys[1:])}; no A on a move" in r["hint"]
    assert "Scratch is highlighted" in r["hint"] and "battle_turn({'advance': True})" in r["hint"]


@pytest.mark.parametrize("fn", [lambda k, row: row if k == 1 else row - 1,      # lags a row behind the Down
                                lambda k, row: row if k == 1 else row + 1],     # jumps a row past it
                         ids=["lag", "jump"])
def test_a_copy_that_parts_during_navigation_is_dropped_and_the_slot_forgotten(fn):
    """The real byte reads the wanted row after the Down: the copy that does not is dropped, the slot is forgotten."""
    f, a, n0 = live_like(2)
    copy_reads(f, fn)
    r = a.learn_move(2, "x")
    assert r["status"] == "done" and f.vals["forget"] == 2 and _learned(r)[0]["forgot"] == "Scratch", r
    assert [k for _, k in f.presses[n0:]][:8] == ["A", *CAL, "Down", "Down", "A"]


def test_live_a_copy_that_sticks_at_row_2_is_dropped_and_slot_3_forgotten():
    """Live: a calibrated copy tracked the forget cursor on rows 0-2 only; learn_move(forget=3) failed menu_desync
    "forget cursor is -1, expected 3 after Down". The copy is dropped at row 3 and Vine Whip (slot 3) is forgotten."""
    f, a, n0 = live_like(3)
    copy_reads(f, lambda k, row: min(row, 2))
    r = a.learn_move(3, "x")
    assert r["status"] == "done" and f.vals["forget"] == 3 and _learned(r)[0]["forgot"] == "Vine Whip", r
    assert [k for _, k in f.presses[n0:]][:9] == ["A", *CAL, "Down", "Down", "Down", "A"]


def test_no_candidate_on_the_wanted_row_still_stops_before_a():
    """After the Down neither byte reads row 1 (the copy jumps to 2, the real one lags at 0): all are kept, they
    disagree, so menu_desync with no A on a move."""
    from tests.helpers.fake_battle import SUMBLK
    f, a, n0 = live_like(2)
    copy_reads(f, lambda k, row: row if k == 1 else row + 1)
    read, k = f.read, [0]

    def rd(addr, n):
        if addr != SUMBLK:
            return read(addr, n)
        k[0] += 1
        return bytes([f.vals["forget"] - (k[0] > 1)])
    f.read = rd
    r = a.learn_move(2, "x")
    _no_forget_a(f, n0, r, ["A", *CAL, "Down"])
    assert "the forget cursor is -1, expected 1 after Down" in r["hint"]


def test_a_copy_that_parts_only_at_the_check_before_a_stops():
    f, a, n0 = live_like(2)
    copy_reads(f, lambda k, row: row if k < 4 else 4)         # reads 1-3: start and the two Downs; 4: the check
    r = a.learn_move(2, "x")
    _no_forget_a(f, n0, r, ["A", *CAL, "Down", "Down"])
    assert "the forget screen changed before A" in r["hint"] and f.vals["forget"] == 2


def test_a_copy_that_parts_right_after_calibration_presses_no_down_or_up():
    f, a, n0 = live_like(2)
    copy_reads(f, lambda k, row: row + 1)
    r = a.learn_move(2, "x")
    _no_forget_a(f, n0, r, ["A", *CAL])
    assert "candidate bytes disagree" in r["hint"]


def test_a_copy_reading_alike_through_every_read_forgets_the_slot():
    f, a, n0 = live_like(2)
    copy_reads(f, lambda k, row: row)
    r = a.learn_move(2, "x")
    assert r["status"] == "done" and f.vals["forget"] == 2 and _learned(r)[0]["forgot"] == "Scratch", r
    assert [k for _, k in f.presses[n0:]][:8] == ["A", *CAL, "Down", "Down", "A"]


# -- note 419: a party slot read mid-rewrite during an allowed evolution scene
BAD_HOTWINGS = dict(PARTY4[0], checksum_override=0xDEAD)   # the slot the evolution is rewriting: decodes to None


def _evo_mid_rewrite_nodes():
    n = _evo_learn_nodes()
    n["evo"] = {"cb2": "evo", "vartext": "What?\nHOTWINGS is evolving!", "on": {"A": "mid"}}
    n["mid"] = {"cb2": "evo", "vartext": "What?\nHOTWINGS is evolving!", "party": [BAD_HOTWINGS] + PARTY4[1:],
                "auto": (30, "evo2")}
    n["evo2"] = {"cb2": "evo", "vartext": "HOTWINGS evolved into Sp256!", "party": PARTY4, "on": {"A": "evo3"}}
    return n


def test_unread_party_slot_in_an_allowed_scene_waits_then_goes_on_to_learn_move():
    f, a = mk(_evo_mid_rewrite_nodes(), party=PARTY4, known=KNOWN, yes_no=True, forget_cursor=True)
    assert a.battle_turn({"move": 0})["reason"] == "evolution"
    r = a.battle_turn({"evolution": "allow"})
    assert r["status"] == "interrupted" and r["reason"] == "choice_prompt" and r["prompt_kind"] == "learn_move", r
    assert [k for node, k in f.presses if node == "mid"] == []          # waited out, nothing pressed on the bad read
    assert a._evo["decision"] == "allow" and a._evo["nick"] == "HOTWINGS"
    assert not [e for e in r["new_events"] if e["type"] == "evolution" and "decision" not in e]
    r = a.learn_move(3, "x")
    assert r["status"] == "done" and r["reason"] == "battle_won", r
    assert f.unexpected == [] and "B" not in f.keys()
    ml = [e for e in r["new_events"] if e["type"] == "move_learned"]
    assert [(e["mon"], e["forgot"]) for e in ml] == [("HOTWINGS", "Vine Whip")], r


def test_unread_slot_does_not_hide_a_named_other_evolution():
    n = win_nodes("evo")
    n["evo"] = {"cb2": "evo", "vartext": "What?\nHOTWINGS is evolving!", "on": {"A": "evo2"}}
    n["evo2"] = {"cb2": "evo", "vartext": "HOTWINGS evolved into Sp256!", "on": {"A": "evo_b"}}
    n["evo_b"] = {"cb2": "evo", "vartext": "What?\nSIDEKICK is evolving!", "on": {"A": "fade", "B": "fade"}}
    n["fade"], n["over"] = FADE, OVER
    party = [PARTY4[0], dict(PARTY4[1], hp=20), dict(PARTY4[2], checksum_override=0xDEAD)]
    f, a = mk(n, party=party)
    assert a._party()[2] is None
    assert a.battle_turn({"move": 0})["reason"] == "evolution"
    before = len(f.presses)
    r = a.battle_turn({"evolution": "allow"})
    assert r["status"] == "interrupted" and r["reason"] == "evolution" and r["mon"] == "SIDEKICK", r
    assert f.cur == "evo_b" and [k for _, k in f.presses[before:]] == ["A", "A"]


def test_learn_move_after_the_pending_learn_was_lost_still_logs_the_forgotten_move():
    # vanilla Emerald e000385: the actor's pending learn was gone when learn_move came (a battle reset between the
    # prompt and the answer), so the slot had no name and move_learned said forgot null with move_slot 1.
    f, a, n0 = live_like(1)
    a._pending_learn = None
    r = a.learn_move(1, "Baby-Doll Eyes does Growl's job")
    assert r["status"] == "done", r
    assert [(e["forgot"], e["move_slot"]) for e in _learned(r)] == [("Growl", 1)], r


# -- a hack's own wording (Heart & Soul's extracted battle_text.json), whose skip may ask no confirmation --------
def hns_prompt(monkeypatch, asks, nick="HOTWINGS"):
    from pipeline.battle.texts import load_texts
    monkeypatch.setattr(actor_mod, "load_texts", lambda rom_id: load_texts("pokemon-hns-79ee6df0"))
    n = prompt_nodes()
    n["prompt"]["text"] = "Should another move be forgotten and\nreplaced with Ember?"
    n["stop"]["text"] = f"Do you want to give up on having\n{nick} learn Ember?"
    n["didnt"] = text(f"{nick} did not learn\nEmber.", "fade")
    n["forgot"] = text(f"{nick} forgot\nVine Whip…", "learned")
    if not asks:
        n["prompt"]["on"]["B"] = "didnt"
    party = [dict(PARTY4[0], nickname=nick), *PARTY4[1:]]
    f, a = mk(n, party=party, player=bmon(255, moves=FOUR, pp=(10, 10, 10, 10)), known=KNOWN, yes_no=True, forget_cursor=True)
    r = a.battle_turn({"move": 0})
    assert (r["reason"], r["prompt_kind"], r["move"]) == ("choice_prompt", "learn_move", "Ember"), r
    return f, a, len(f.presses)


@pytest.mark.parametrize("asks", [True, False])
def test_reworded_learn_prompt_skips_with_or_without_a_stop_question(asks, monkeypatch):
    f, a, n0 = hns_prompt(monkeypatch, asks)
    r = a.learn_move(None, "keep")
    assert r["status"] == "done" and r["reason"] == "battle_won" and f.unexpected == [], r
    assert f.presses[n0:n0 + 2] == [("prompt", "B"), ("stop", "A") if asks else ("didnt", "A")]
    assert _skipped(r) == [{"type": "move_skipped", "move": "Ember", "reason": "keep", "personality": 0x11111111}]
    assert not any(e["type"] == "move_learned" for e in r["new_events"])


@pytest.mark.parametrize("asks", [True, False])
def test_reworded_learn_prompt_forgets_the_chosen_move(asks, monkeypatch):
    f, a, n0 = hns_prompt(monkeypatch, asks)
    r = a.learn_move(3, "x")
    ml = [(e["learned"], e["forgot"]) for e in r["new_events"] if e["type"] == "move_learned"]
    assert r["status"] == "done" and ml == [("Ember", "Vine Whip")] and _skipped(r) == [] and "stop" not in f.visited, r


def test_reworded_open_stop_question_takes_no_slot_and_a_skip_answers_it(monkeypatch):
    f, a, n0 = hns_prompt(monkeypatch, True)
    f.cur = "stop"                                          # Yes here gives the new move up: never pressed for a slot
    assert a.learn_move(1, "x")["reason"] == "not_my_turn" and len(f.presses) == n0
    r = a.learn_move(None, "keep")
    assert f.presses[n0] == ("stop", "A") and [e["move"] for e in _skipped(r)] == ["Ember"], r


def test_a_skip_without_a_stop_question_stops_at_the_next_learn_question(monkeypatch):
    f, a, n0 = hns_prompt(monkeypatch, False)
    f.nodes["didnt"] = text("HOTWINGS did not learn\nEmber.", "lv2")
    f.nodes["lv2"] = text("HOTWINGS wants to learn the\nmove Surf.", "prompt2")
    f.nodes["prompt2"] = {"ctrl": "yesno", "text": "Should another move be forgotten and\nreplaced with Surf?", "on": {}}
    r = a.learn_move(None, "keep")
    assert (r["status"], r["prompt_kind"], r["move"]) == ("interrupted", "learn_move", "Surf"), r
    assert [e["move"] for e in _skipped(r)] == ["Ember"] and "prompt2" not in [n for n, _ in f.presses]


def test_a_no_followed_by_an_unknown_text_logs_no_skip_and_presses_no_a(monkeypatch):
    f, a, n0 = hns_prompt(monkeypatch, False)
    f.nodes["prompt"]["on"]["B"] = "odd"
    f.nodes["odd"] = text("Something odd\nhappened.", "fade")
    r = a.learn_move(None, "keep")
    assert r["reason"] == "menu_desync" and _skipped(r) == [] and f.presses[n0:] == [("prompt", "B")], r


def test_reworded_stop_question_of_a_nickname_with_a_bang_is_answered(monkeypatch):
    f, a, n0 = hns_prompt(monkeypatch, True, nick="ZAP!")
    r = a.learn_move(None, "keep")
    assert [e["move"] for e in _skipped(r)] == ["Ember"], r
