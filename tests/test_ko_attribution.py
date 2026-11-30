"""A KO names its move (tides-04 e001025): every page a battle call reads reaches the trackers and the log, whether the
call ends done, interrupted or failed; a KO whose move text was never read is named from PP, a lock or the last move."""
from pipeline.battle.conditions import Entry
from pipeline.battle.hits import HitTracker
from tests.helpers.fake_battle import act, bmon, text
from tests.test_actor import FOUR, OVER, PARTY4, mk, simple_turn
from tests.test_run_recorder import events, make, st


def _snap(foe_hp):
    row = {"level": 5, "max_hp": 20, "status": None, "stages": None, "item": None, "ability": None}
    return {"you": {**row, "personality": 1, "species": "Lairon", "nickname": "Barnacle", "hp": 35},
            "foe": {**row, "personality": 2, "species": "Cleffa", "nickname": "Cleffa", "hp": foe_hp}}


def _ko(evs):
    return next(e for e in evs if e["type"] == "ko")


def test_tides04_e001024_pages_replayed():
    """The logged pages alone (the "used" page was read by the failed call before, never fed) name no move; with it,
    as the Encore fix now feeds it, the KO names Tackle and the crit."""
    t = HitTracker()
    logged = t.feed("A critical hit!", _snap(20)) + t.feed("Wild Cleffa fainted!", _snap(0))
    assert _ko(logged)["hit"]["move"] is None                       # the fault, as logged
    t = HitTracker()
    evs = [e for page, hp in (("Barnacle used Tackle!", 20), ("A critical hit!", 0), ("Wild Cleffa fainted!", 0))
           for e in t.feed(page, _snap(hp))]
    hit = _ko(evs)["hit"]
    assert (hit["move"], hit["attacker"], hit["side"], hit["crit"]) == ("Tackle", "Barnacle", "you", True)


def test_encore_turn_through_the_actor_names_tackle():
    """e001014-e001025 replayed: Encore-locked, A on FIGHT plays Tackle with no move menu; the KO names it."""
    n = simple_turn({"act": act(lambda f: {0: "enc"}.get(f.vals["act"])),
                     "enc": text("HOTWINGS used\nTackle!", "crit"), "crit": text("A critical hit!", "ko"),
                     "ko": text("Wild Wurmple fainted!", "fade")})
    f, a = mk(n, player=bmon(255, moves=FOUR, pp=(10, 10, 10, 10)), vals={"act": 0})
    r = a.battle_turn({"move": 1})
    hit = _ko(r["new_events"])["hit"]
    assert (hit["move"], hit["side"], hit["crit"]) == ("Tackle", "you", True), hit


def _switch_blocked():
    """A on POKéMON, and instead of the party menu the foe's move plays: the call fails, the page was read."""
    return simple_turn({"act": act(lambda f: {2: "foe_move"}.get(f.vals["act"])),
                        "foe_move": text("Wild Wurmple used Tackle!", "faint"),
                        "faint": text("HOTWINGS fainted!", "act2")})


def test_a_failed_calls_pages_reach_both_trackers_and_the_result():
    f, a = mk(_switch_blocked(), known=("over", "battle", "party"), party_menu=True, party=PARTY4,
              player=bmon(personality=PARTY4[0]["personality"]), vals={"act": 2})
    r = a.battle_turn({"switch": 2})
    assert (r["status"], r["reason"]) == ("failed", "menu_desync"), r
    assert r["lines"] == ["Wild Wurmple used Tackle!"], r
    assert a.conditions.last_move["foe"] == "tackle"                 # the conditions tracker got the page
    r2 = a.battle_turn({"advance": True})
    faint = next(e for e in r2["new_events"] if e["type"] == "faint")
    assert (faint["hit"]["move"], faint["hit"]["side"]) == ("Tackle", "foe"), faint   # and the hit tracker


def test_a_failed_calls_pages_reach_the_turn_event(tmp_path):
    rec, d = make(tmp_path, [st("battle")] * 6)
    rec.around("battle_turn", {"action": {"switch": 2}},
               lambda: {"status": "failed", "reason": "menu_desync", "hint": "the party menu did not open",
                        "lines": ["Wild Wurmple used Tackle!"]})
    turn = next(e for e in events(d) if e["type"] == "turn")["data"]
    assert turn["lines"] == ["Wild Wurmple used Tackle!"] and turn["status"] == "failed", turn


def test_open_battle_log_replays_a_failed_calls_pages_and_stays_complete():
    from pipeline.run.recorder import open_battle_log
    ev = [{"type": "battle_start", "data": {}}, {"type": "goal_start", "data": {"tool": "battle_turn"}},
          {"type": "turn", "data": {"tool": "battle_turn", "action": {"switch": 2}, "reason": "menu_desync",
                                    "status": "failed", "text": "the party menu did not open",
                                    "lines": ["Wild Wurmple used Tackle!"], "hits": []}},
          {"type": "goal_end", "data": {"tool": "battle_turn", "status": "failed", "reason": "menu_desync"}}]
    log = open_battle_log(ev)
    assert log["complete"] and log["steps"] == [{"lines": ["Wild Wurmple used Tackle!"], "ended": False}], log


def _unread_move_ko(pp_after=(9, 10, 10, 10)):
    """The move's A, then the game's next page is the crit: the "used" page was never read."""
    def press(f):
        f.player = bmon(255, moves=FOUR, pp=pp_after)       # the game took the move's PP
        return "crit"
    return simple_turn({"act": act(lambda f: {0: "move"}.get(f.vals["act"])),
                        "move": {"ctrl": "move", "text": "", "on": {"A": press, "B": "act"},
                                 "cursor": {"name": "move", "kind": "grid", "valid": [0, 1, 2, 3]}},
                        "crit": text("A critical hit!", "ko"), "ko": text("Wild Wurmple fainted!", "fade")})


def test_ko_with_no_move_text_is_named_by_the_pp_that_dropped():
    f, a = mk(_unread_move_ko(), player=bmon(255, moves=FOUR, pp=(10, 10, 10, 10)), vals={"act": 0})
    r = a.battle_turn({"move": 0})
    ko = _ko(r["new_events"])
    hit = ko["hit"]
    assert (hit["move"], hit["side"], hit["source"], hit["move_source"]) == ("Tackle", "you", "move", "pp"), hit
    assert "cause" not in hit["unknown"] and ko["attacker"]["personality"] is not None


def test_ko_with_no_move_text_and_no_pp_drop_uses_the_lock_then_says_unknown():
    f, a = mk(_unread_move_ko(pp_after=(10, 10, 10, 10)), player=bmon(255, moves=FOUR, pp=(10, 10, 10, 10)),
              vals={"act": 0})
    a.conditions.vol["you"]["encore"] = Entry(turns=2, move="growl")
    hit = _ko(a.battle_turn({"move": 0})["new_events"])["hit"]
    assert (hit["move"], hit["move_source"]) == ("Growl", "lock"), hit
    f, a = mk(_unread_move_ko(pp_after=(10, 10, 10, 10)), player=bmon(255, moves=FOUR, pp=(10, 10, 10, 10)),
              vals={"act": 0})
    hit = _ko(a.battle_turn({"move": 0})["new_events"])["hit"]
    assert hit["move"] is None and "move" in hit["unknown"], hit
