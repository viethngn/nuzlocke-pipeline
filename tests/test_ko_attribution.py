"""A KO names its move (tides-04 e001025): every page a battle call reads reaches the trackers and the log, whether the
call ends done, interrupted or failed; a KO whose move text was never read is named from PP, a lock or the last move."""
import struct
from types import SimpleNamespace

import pytest

import pipeline.battle.actor as actor_mod
from pipeline.battle.actor import BattleActor
from pipeline.battle.conditions import Entry
from pipeline.battle.hits import HitTracker
from tests.helpers.fake_battle import LAY, FakeBattle, FakeTables, act, bmon, make_profile, move_menu, text
from tests.test_actor import FOUR, NAMES, OVER, PARTY4, mk, simple_turn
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


# -- moves whose pages were lost (instant text) -------------------------------------------------------------------
YOU_PP, FOE_PP = (10, 10, 10, 10), (32, 40, 0, 0)       # HOTWINGS: Tackle, Growl, Scratch, Vine Whip; foe: Scratch, Growl
OTHER = "The sunlight is strong."
SITRUS, LIFE_ORB = 139, 480


class LostTables(FakeTables):
    move_names = {**NAMES, 164: "Substitute", 180: "Spite", 328: "Sand Tomb"}

    def move(self, i):
        m = super().move(i)
        m.power, m.target = (0, 16 if i == 164 else 0) if i in (45, 164, 180) else (40, 0)
        m.secondary = [{"effect": 14}] if i == 328 else []
        return m

    def item(self, i):
        names = {SITRUS: "Sitrus Berry", LIFE_ORB: "Life Orb"}
        return SimpleNamespace(name=names[i]) if i in names else super().item(i)


def _you(pp=YOU_PP, **kw):
    return bmon(255, moves=FOUR, pp=pp, **{"name": "HOTWINGS", **kw})


def _foe(hp=20, pp=FOE_PP, item=0, status=0, **kw):
    b = bytearray(bmon(263, name="Wurmple", hp=hp, moves=(10, 45, 0, 0), pp=pp, **kw))
    struct.pack_into("<H", b, LAY["item"], item)
    struct.pack_into("<I", b, LAY["status1"], status)
    return bytes(b)


def _lost_turn(*pages, start=None):
    """The result of one battle_turn. `pages`: (text, our battler, the foe) with the RAM as that page shows."""
    def enter(k):
        def go(f):
            f.player, f.foe = pages[k][1:]
            return f"p{k}"
        return go
    n = simple_turn({"move": move_menu(enter(0), nmoves=4), "act2": act(None, on={"A": None})})
    for k, (msg, *_) in enumerate(pages):
        n[f"p{k}"] = text(msg, enter(k + 1) if k + 1 < len(pages) else "act2")
    f = FakeBattle(n, "act", player=_you(), foe=start or _foe(), vals={"act": 0})
    a = BattleActor(f, make_profile(("over", "battle")), LostTables(), reader=f.reader)
    r = a.battle_turn({"move": 0})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    return r, [h for e in r["new_events"] if e["type"] == "hits" for h in e["hits"]]


T9, S31 = (9, 10, 10, 10), (31, 40, 0, 0)


@pytest.mark.parametrize("you, foe, want", [
    (_you(T9), _foe(), ("you", "Tackle", None, None)),
    (_you(), _foe(pp=S31), ("foe", "Scratch", None, None)),
    (_you(T9), _foe(12), ("you", "Tackle", False, 8)),
    (_you((8, 10, 10, 10)), _foe(), ("you", "Tackle", None, None)),        # Pressure: still one use, one record
    (_you((10, 9, 10, 10)), _foe(), ("you", "Growl", None, None)),
], ids=["ours", "foes", "ours-hurt-it", "pressure", "status"])
def test_a_move_with_no_page_is_named_by_its_pp_and_told(you, foe, want):
    r, hits = _lost_turn((OTHER, you, foe))
    assert [(h["side"], h["move"], h["missed"], h["damage"]) for h in hits] == [want]
    h = hits[0]
    assert h["move_source"] == "pp" and ("missed" in h["unknown"]) is (want[2] is None)
    assert "damage" in h["unknown"] or h["damage"] is None                       # a drop since the menu is inferred
    assert len(r["unread"]) == 1 and want[1] in r["unread"][0]


@pytest.mark.parametrize("you, foe", [
    (_you(), _foe()), (_you((9, 9, 10, 10)), _foe()), (_you(T9, personality=77), _foe()),
    (_you((20, 10, 10, 10)), _foe()), (_you(), _foe(pp=(31, 39, 0, 0))), (_you(), _foe(pp=S31, personality=78)),
], ids=["no-drop", "two-moves", "switched", "restored", "foe-two-moves", "foe-switched"])
def test_no_move_is_invented(you, foe):
    r, hits = _lost_turn((OTHER, you, foe))
    assert hits == [] and "unread" not in r


@pytest.mark.parametrize("pp", [9, 8, 19], ids=["one", "pressure", "leppa"])
def test_a_turn_with_every_page_read_gains_nothing(pp):
    you = (pp, 10, 10, 10)
    r, hits = _lost_turn(("HOTWINGS used Tackle!", _you(you), _foe()),
                         ("Wild Wurmple used Scratch!", _you(you), _foe(12, S31)), (OTHER, _you(you, hp=15), _foe(12, S31)))
    assert [(h["side"], h["move"], h["missed"], h["damage"]) for h in hits] == [("you", "Tackle", False, 8),
                                                                                 ("foe", "Scratch", False, 3)]
    assert "unread" not in r


def test_a_read_move_with_its_result_unread_is_told():
    r, hits = _lost_turn(("HOTWINGS used Tackle!", _you(T9), _foe()))
    assert [(h["move"], h["missed"], "missed" in h["unknown"]) for h in hits] == [("Tackle", None, True)]
    assert len(r["unread"]) == 1 and "Tackle" in r["unread"][0]


def test_spite_on_a_foe_that_did_not_act_is_no_move_of_its():
    _, hits = _lost_turn(("HOTWINGS used Spite!", _you(), _foe()), ("Wild Wurmple is fast asleep.", _you(), _foe(pp=(28, 40, 0, 0))))
    assert [h for h in hits if h["side"] == "foe"] == []


def test_a_berry_eaten_with_every_page_lost_is_not_a_net_damage():
    """20 -> 6, Sitrus +5 -> 11, no page of either: 9 is the net, never the hit's damage."""
    _, hits = _lost_turn((OTHER, _you(T9), _foe(11)), start=_foe(item=SITRUS))
    assert [(h["move"], h["damage"]) for h in hits] == [("Tackle", None)]


def test_the_foes_own_hp_cost_is_not_our_lost_moves_damage():
    _, hits = _lost_turn(("Wild Wurmple used Substitute!", _you(T9), _foe()), (OTHER, _you(T9), _foe(15)))
    assert [(h["move"], h["missed"], h["damage"]) for h in hits if h["side"] == "you"] == [("Tackle", None, None)]


@pytest.mark.parametrize("foe", [_foe(18, status=0x10), _foe(18, item=LIFE_ORB)], ids=["burn", "life-orb"])
def test_hp_the_foe_can_have_lost_another_way_is_not_our_lost_moves_damage(foe):
    _, hits = _lost_turn((OTHER, _you(T9), foe))
    assert [(h["move"], h["missed"], h["damage"]) for h in hits] == [("Tackle", None, None)]


def test_a_status_moves_result_is_only_told_when_a_page_followed_it():
    for pages, missed in (([], None), ([("Wild Wurmple's Attack fell!", _you(), _foe())], False)):
        r, hits = _lost_turn(("HOTWINGS used Growl!", _you(), _foe()), *pages)
        assert [(h["move"], h["missed"]) for h in hits] == [("Growl", missed)]
        assert not any("lost no HP" in u for u in r.get("unread", []))


def test_our_miss_page_is_not_the_foes_miss():
    """Our "used" page was lost, our miss page was not: the foe's Scratch before it took 5."""
    _, hits = _lost_turn(("Wild Wurmple used Scratch!", _you(), _foe(pp=S31)),
                         ("HOTWINGS's attack missed!", _you(T9, hp=13), _foe(pp=S31)))
    assert [(h["move"], h["missed"], h["damage"]) for h in hits if h["side"] == "foe"] == [("Scratch", False, 5)]


# -- a critical hit whose page was lost ---------------------------------------------------------------------------
@pytest.mark.parametrize("row, damage, page, want", [
    ({"maxPct": 50}, 10, OTHER, False), ({"maxPct": 50}, 11, OTHER, None), ({"maxPct": 50}, 11, "A critical hit!", True),
    ({"maxPct": 50}, 9, "A critical hit!", True), ({"maxPct": 50, "could_be_up_to": 80}, 11, OTHER, False),
    ({"damage": "unknown"}, 11, OTHER, False)])
@pytest.mark.parametrize("side", ["you", "foe"])
def test_a_hit_above_the_previews_plain_top_is_maybe_a_crit(monkeypatch, side, row, damage, page, want):
    you, foe = side == "you", side == "foe"
    move = {"you": "Tackle", "foe": "Scratch"}[side]
    monkeypatch.setattr(actor_mod, "battle_preview", lambda *a, **kw: {
        "mine": [{"move": "Tackle", **row}] * you, "theirs": [{"move": "Scratch", **row}] * foe})
    hurt = lambda: (_you(hp=20 - damage * foe), _foe(20 - damage * you))      # noqa: E731
    n = simple_turn({"move": move_menu("t1", nmoves=4), "t2": text(page, "act2")})

    def hit(f):
        f.player, f.foe = hurt()
        return "t2"
    n["t1"] = text(f"{'HOTWINGS' if you else 'Wild Wurmple'} used {move}!", hit)
    f = FakeBattle(n, "act", player=_you(hp=20), foe=_foe(), vals={"act": 0})
    a = BattleActor(f, make_profile(("over", "battle")), LostTables(), calc=SimpleNamespace(), reader=f.reader)
    a.preview()
    (h,) = [h for e in a.battle_turn({"move": 0})["new_events"] if e["type"] == "hits" for h in e["hits"]]
    assert (h["damage"], h["crit"], "crit" in h["unknown"]) == (damage, want, want is None)


def test_a_binding_moves_damage_each_turn_is_never_maybe_a_crit(monkeypatch):
    monkeypatch.setattr(actor_mod, "battle_preview", lambda *a, **kw: {"theirs": [{"move": "Sand Tomb", "maxPct": 5}]})
    n = simple_turn({"t1": text("HOTWINGS is hurt by Sand Tomb!", lambda f: setattr(f, "player", _you(hp=16)) or "act2")})
    f = FakeBattle(n, "act", player=_you(), foe=_foe(), vals={"act": 0})
    a = BattleActor(f, make_profile(("over", "battle")), LostTables(), calc=SimpleNamespace(), reader=f.reader)
    a.preview()
    (h,) = [h for e in a.battle_turn({"move": 0})["new_events"] if e["type"] == "hits" for h in e["hits"]]
    assert (h["move"], h["damage"], h["crit"]) == ("Sand Tomb", 2, False)
