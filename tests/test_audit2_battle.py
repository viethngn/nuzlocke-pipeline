"""Audit-2 battle findings: outcome with an unreadable party slot, player EVs into the preview, freeze ids,
answering 'Stop learning X?'."""
from types import SimpleNamespace as NS

import pipeline.battle.actor as actor_mod
from pipeline.battle.actor import BattleActor
from pipeline.battle.mechanics import secondary_summary
from tests.helpers.fake_battle import FakeBattle, bmon, make_profile, text
from tests.test_actor import FADE, OVER, PARTY4, mk, simple_turn, tables
from tests.test_actor_learn import at_prompt
from tests.test_mechanics import R9, mon, mv

BAD = dict(PARTY4[2], checksum_override=0xBEEF)       # a slot whose checksum fails: _party() gives None
DEAD_LEAD = dict(PARTY4[0], hp=0)


# -- A: _outcome never decides "lost" from HP while a slot is unreadable -------------------------------
def outcome(lines, party):
    f, a = mk(simple_turn(), party=party)
    a._battle_lines = lines
    return a, a._outcome(a._begin({}))


def test_unreadable_slot_with_win_text_is_won():
    a, out = outcome(["HOTWINGS used Double-Edge!", "Wild Wurmple fainted!", "HOTWINGS fainted!"],
                     [DEAD_LEAD, BAD])
    assert a._party()[1] is None and out == "won"


def test_unreadable_slot_without_win_or_loss_text_is_unknown():
    _, out = outcome(["Wild Wurmple appeared!", "HOTWINGS fainted!"], [DEAD_LEAD, BAD])
    assert out == "unknown"


def test_unreadable_slot_still_loses_on_the_loss_text():
    _, out = outcome(["HOTWINGS fainted!", "HOTWINGS is out of usable\nPOKéMON!"], [DEAD_LEAD, BAD])
    assert out == "lost"


def test_readable_all_fainted_party_is_still_lost():
    _, out = outcome(["HOTWINGS fainted!"], [DEAD_LEAD])
    assert out == "lost"


def test_unknown_outcome_event_names_the_unknown_field():
    f, a = mk(simple_turn(), party=[DEAD_LEAD, BAD])
    a._battle_lines = ["HOTWINGS fainted!"]
    call = a._begin({})
    a._ended(call)
    end = next(e for e in call.events if e["type"] == "battle_end")
    assert end["outcome"] == "unknown" and end["unknown"] == ["outcome"] and end["reason"] == "outcome_unknown"


# -- D: the player's EVs reach battle_preview ---------------------------------------------------------
def test_player_evs_reach_the_preview(monkeypatch):
    seen = []
    monkeypatch.setattr(actor_mod, "battle_preview", lambda st, tb, calc, **kw: seen.append(kw) or {})
    party = [dict(PARTY4[0], evs=(4, 200, 0, 8, 0, 0))]
    f = FakeBattle(simple_turn(), "act", party=party, player=bmon(255, personality=0x11111111))
    a = BattleActor(f, make_profile(), tables(), calc=NS(), reader=f.reader)
    a.battle_turn({"move": 0})
    a.preview()
    assert len(seen) == 2
    for kw in seen:
        assert kw["player_evs"] == {"hp": 4, "atk": 200, "def": 0, "spe": 8, "spa": 0, "spd": 0}


def test_player_battle_nature_follows_the_mint(monkeypatch):
    """BattlePokemon has no nature modifier: the player's nature comes from its party mon (expansion 1.9.3)."""
    seen = []
    monkeypatch.setattr(actor_mod, "battle_preview", lambda st, tb, calc, **kw: seen.append(st.player.nature) or {})
    pers = 0x11111111                                  # % 25 == 3 (Adamant); a Modest Mint: 3 ^ 15
    party = [dict(PARTY4[0], personality=pers, hidden_nature_modifier=3 ^ 15)]
    f = FakeBattle(simple_turn(), "act", party=party, player=bmon(255, personality=pers))
    a = BattleActor(f, make_profile(), tables(), calc=NS(), reader=f.reader)
    a.preview()
    assert seen == ["Modest"]


# -- E: MOVE_EFFECT_FREEZE is 4 in expansion 1.9.3 (Ice Beam's secondary in the Seaglass ROM) -----------
def test_freeze_secondary_id_4():
    ib = mv("Ice Beam", "Ice", "Special", secondary=[{"effect": 4, "chance": 10, "self": False}])
    assert secondary_summary(mon(), mon(), ib, R9) == ["10% freeze"]
    assert secondary_summary(mon(), mon(types=("Ice",)), ib, R9) == []
    assert secondary_summary(mon(), mon(status="par"), ib, R9) == []
    fb = mv("X", "Ice", "Special", secondary=[{"effect": 7, "chance": 10, "self": False}])
    assert secondary_summary(mon(), mon(), fb, R9) == ["10% frostbite"]
    assert secondary_summary(mon(), mon(types=("Ice",)), fb, R9) == []


# -- F: learn_move answers 'Stop learning X?'; hints name tools that work ------------------------------
def at_stop():
    f, a, n0 = at_prompt()
    f.cur = "stop"                       # e.g. after a menu_desync on _skip, or press_buttons B on the forget screen
    return f, a, len(f.presses)


def test_learn_move_none_answers_stop_learning():
    f, a, n0 = at_stop()
    r = a.learn_move(None, "keep my moves")
    assert r["status"] == "done", r
    assert f.presses[n0] == ("stop", "A") and "B" not in [k for _, k in f.presses[n0:]]
    assert [e for e in r["new_events"] if e["type"] == "move_skipped"] == [
        {"type": "move_skipped", "move": "Ember", "reason": "keep my moves", "personality": 0x11111111}]


def test_learn_move_slot_at_stop_learning_presses_nothing():
    f, a, n0 = at_stop()
    r = a.learn_move(1, "x")
    assert r["status"] == "failed" and r["reason"] == "not_my_turn" and len(f.presses) == n0
    assert "learn_move(None" in r["hint"]


def test_stop_learning_needs_the_yes_no_box():
    f, a, n0 = at_stop()
    f.nodes["stop"]["ctrl"] = "busy"
    r = a.learn_move(None, "x")
    assert r["status"] == "failed" and len(f.presses) == n0


def test_forget_refused_hint_names_a_way_out_that_works():
    f, a, n0 = at_prompt()
    f.nodes["forget"]["on"]["A"] = None
    r = a.learn_move(0, "x")
    assert r["reason"] == "forget_refused"
    assert "press_buttons B" in r["hint"] and "learn_move(None" in r["hint"]


def test_answer_prompt_at_stop_learning_points_to_learn_move_none():
    f, a, n0 = at_stop()
    r = a.answer_prompt("yes")
    assert r["reason"] == "wrong_tool" and "learn_move(None" in r["hint"] and len(f.presses) == n0


# -- B1: a wild battle ends as "won" only on win evidence (Teleport / Roar end it with no KO) ---------
def wild_outcome(lines, foe_hp=18, trainer=False):
    f, a = mk(simple_turn(), foe=bmon(63, name="Abra", hp=foe_hp), trainer=trainer)
    f.cur = "over"                                       # the battle is over: the stale battlers still read
    a._battle_lines = lines
    return a._outcome(a._begin({}))


def test_wild_foe_teleport_is_foe_fled_not_won():
    assert wild_outcome(["Wild Abra appeared!", "Wild Abra used\nTeleport!", "Wild Abra fled from\nbattle!"]) \
        == "foe_fled"


def test_player_teleport_or_smoke_ball_is_ran():
    assert wild_outcome(["Wild Abra appeared!", "HOTWINGS fled from\nbattle!"]) == "ran"
    assert wild_outcome(["Wild Abra appeared!", "HOTWINGS fled\nusing its Smoke Ball!"]) == "ran"


def test_wild_battle_ended_silently_with_a_live_foe_is_unknown():
    assert wild_outcome(["Wild Abra appeared!", "HOTWINGS used\nGrowl!"]) == "unknown"


def test_a_bad_move_table_read_does_not_lose_the_battle_end():
    f, a = mk(simple_turn(), foe=bmon(63, name="Abra", hp=18))
    f.cur = "over"
    a._battle_lines = ["Wild Abra appeared!", "HOTWINGS used\nEmber!"]
    a.tables.move = lambda i: 1 / 0
    assert a._outcome(a._begin({})) == "unknown"


def test_wild_battle_ends_with_the_battlers_cleared_so_a_0_hp_foe_is_no_evidence():
    # HandleEndTurn_FinishBattle zeroes gBattleMons[].species before the overworld returns
    assert wild_outcome(["Wild Abra appeared!", "HOTWINGS used\nEmber!"], foe_hp=0) == "unknown"


def test_ko_page_with_a_dot_in_the_name_is_won():
    assert wild_outcome(["Wild Mr. Mime appeared!", "Wild Mr. Mime\nfainted!"]) == "won"
    assert wild_outcome(["Wild Mime Jr. appeared!", "Wild Mime Jr.\nfainted!"]) == "won"


def test_our_own_or_a_foe_trainers_mon_fainting_is_not_a_wild_ko():
    assert wild_outcome(["Wild Abra appeared!", "HOTWINGS\nfainted!"]) == "unknown"
    assert wild_outcome(["Foe Abra\nfainted!"]) == "unknown"
    assert wild_outcome(["Wild Abra used\nTackle!", "HOTWINGS\nfainted!"]) == "unknown"   # no match across pages


def test_wild_ko_text_and_run_text_unchanged():
    assert wild_outcome(["Wild Abra appeared!", "Wild Abra fainted!"]) == "won"
    assert wild_outcome(["Wild Abra appeared!", "Got away safely!"]) == "ran"


def trainer_end(last, party=None):
    n = {"t1": text(last, "fade"), "fade": FADE, "over": OVER}
    f, a = mk(n, "t1", trainer=True, **({"party": party} if party else {}))
    return a.battle_turn({"advance": True})


def test_trainer_battle_seen_as_trainer_without_win_text_is_won():
    r = trainer_end("HOTWINGS used\nEmber!")
    assert r["reason"] == "battle_won", r


def test_trainer_battle_with_the_white_out_text_is_lost():
    r = trainer_end("HOTWINGS is out of usable\nPOKéMON!")
    assert r["reason"] == "battle_lost", r


def test_trainer_battle_with_an_unreadable_slot_and_no_text_is_unknown():
    r = trainer_end("HOTWINGS used\nEmber!", party=[PARTY4[0], BAD])
    assert r["reason"] == "outcome_unknown", r


def test_trainer_flag_never_read_during_the_battle_is_unknown():
    f, a = mk(simple_turn(), trainer=True)
    f.cur = "over"
    a._battle_lines = ["HOTWINGS used\nEmber!"]
    assert a._outcome(a._begin({})) == "unknown"


def test_all_fainted_party_with_an_egg_is_still_lost():
    a, out = outcome(["HOTWINGS fainted!"], [DEAD_LEAD, dict(PARTY4[2], is_egg=True)])
    assert a._party()[1].is_egg and out == "lost"


def test_sticky_web_switch_in_is_not_a_catch():
    web = "Foe Galvantula was\ncaught in a Sticky Web!"
    assert trainer_end(web)["reason"] == "battle_won"
    assert wild_outcome(["Wild Abra appeared!", "Gotcha!\nAbra was caught!"]) == "caught"


def test_the_actor_hands_the_trackers_an_item_lookup_that_never_raises():
    f, a = mk(simple_turn())
    assert a.hits._is_item("Potion") and a.field_hits._is_item("Potion") and not a.hits._is_item("Tackle")
    a.tables.item_id = lambda n: 1 / 0                     # a profile with no items table
    assert a.hits._is_item("Potion") is False
