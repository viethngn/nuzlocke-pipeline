"""A KO names its move (tides-04 e001025): every page a battle call reads reaches the trackers and the log, whether the
call ends done, interrupted or failed; a KO whose move text was never read is named from PP, a lock or the last move."""
import struct
from types import SimpleNamespace

import pytest

import pipeline.battle.actor as actor_mod
from pipeline.battle.actor import BattleActor
from pipeline.battle.conditions import Entry
from pipeline.battle.hits import HitTracker, status_result
from tests.helpers.fake_battle import (LAY, FakeBattle, FakeTables, act, bmon, both_paths,  # noqa: F401
                                       make_profile, move_menu, text)
from tests.test_actor import FOUR, NAMES, OVER, PARTY4, mk, simple_turn
from tests.test_run_recorder import events, make, st

pytestmark = pytest.mark.usefixtures("both_paths")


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


# -- instant text on Heart & Soul (nuzmode-test-4): the logged pages and numbers ----------------------------------
HNS = {95: ("Hypnosis", 0, 0, "EFFECT_SLEEP"), 116: ("Focus Energy", 0, 16, "EFFECT_FOCUS_ENERGY"),
       193: ("Foresight", 0, 0, "EFFECT_FORESIGHT"), 205: ("Rollout", 30, 0, "EFFECT_ROLLOUT"),
       222: ("Magnitude", 1, 0, "EFFECT_MAGNITUDE"), 346: ("Water Sport", 0, 64, "EFFECT_WATER_SPORT"),
       33: ("Tackle", 40, 0, "EFFECT_HIT")}


class HnsTables(FakeTables):
    move_names = {i: r[0] for i, r in HNS.items()}

    def move(self, i):
        m = super().move(i)
        _, m.power, m.target, m.effect_name = HNS.get(i, ("?", 40, 0, "EFFECT_HIT"))
        return m


def _hns(name, move, pp, hp, max_hp, status=0, pers=1):
    b = bytearray(bmon(255, name=name, moves=(move, 0, 0, 0), pp=(pp, 0, 0, 0), hp=hp, max_hp=max_hp, personality=pers))
    struct.pack_into("<I", b, LAY["status1"], status)
    return bytes(b)


def _hns_turn(start, pages, end="act2", **nodes):
    """One battle_turn from `start` = (ours, foe) through `pages` = [(text, ours, foe)] to the node `end`."""
    def enter(k):
        def go(f):
            f.player, f.foe = pages[k][1:]
            return f"p{k}"
        return go
    n = simple_turn({"move": move_menu(enter(0), nmoves=1), "act2": act(None, on={"A": None}), **nodes})
    for k, (msg, *_) in enumerate(pages):
        n[f"p{k}"] = text(msg, enter(k + 1) if k + 1 < len(pages) else end)
    f = FakeBattle(n, "act", player=start[0], foe=start[1], vals={"act": 0})
    a = BattleActor(f, make_profile(("over", "battle")), HnsTables(), reader=f.reader)
    r = a.battle_turn({"move": 0})
    return a, f, r, [h for e in r["new_events"] if e["type"] == "hits" for h in e["hits"]]


def test_a_played_turn_with_no_used_page_and_the_move_menu_open_is_a_done_turn():
    """e000374: "Magnitude 6!", "But it failed!", then the open move menu ("TYPE/PSYCHIC"); HP 26 -> 11, both PP down."""
    rat, dig = (lambda pp, hp: _hns("Smintheus", 95, pp, hp, 33)), (lambda pp: _hns("DIGLETT", 222, pp, 27, 27, pers=2))
    menu = {**move_menu(None, nmoves=1, on={"B": "act2"}), "text": "TYPE/PSYCHIC"}
    opening = {"text": "TYPE/PSYCHIC", "auto": (40, "stray"), "on": {}}      # an A here would choose a move
    a, f, r, hits = _hns_turn((rat(19, 26), dig(30)), [("Magnitude 6!", rat(19, 11), dig(29)),
                                                       ("But it failed!", rat(18, 11), dig(29))],
                              end="opening", opening=opening, stray=menu)
    assert (r["status"], r["reason"], f.keys()[-1]) == ("done", "turn", "B") and not f.unexpected, r
    assert "TYPE" not in str(r["hint"]) and a.conditions.turn == 2
    assert {h["move"]: (h["side"], h["damage"], h["missed"], h.get("result")) for h in hits} == {
        "Hypnosis": ("you", 0, False, "failed"), "Magnitude": ("foe", 15, False, None)}


def test_a_miss_page_and_a_status_in_ram_are_the_moves_results():
    """e000337: our Rollout's miss page alone; e000377: Hypnosis put the foe to sleep, Magnitude took 11 -> 1;
    e000364: Hypnosis that changed nothing."""
    mon, foe = (lambda pp, hp: _hns("Atlas", 205, pp, hp, 35)), (lambda pp: _hns("SANDSHREW", 205, pp, 30, 30, pers=2))
    *_, r, hits = _hns_turn((mon(19, 18), foe(20)), [("Wild SANDSHREW used ROLLOUT!", mon(19, 18), foe(19)),
                                                     ("It's not very effective…", mon(19, 17), foe(19)),
                                                     ("Atlas's attack missed!", mon(18, 17), foe(19))])
    assert [(h["side"], h["move"], h["missed"], h["damage"], h["text"]) for h in hits] == [
        ("foe", "ROLLOUT", False, 1, "Wild SANDSHREW used ROLLOUT! It's not very effective…"),
        ("you", "Rollout", True, 0, "Atlas's attack missed!")] and "unread" not in r

    rat, dig = (lambda pp, hp: _hns("Smintheus", 95, pp, hp, 33)), (lambda pp, s=0: _hns("DIGLETT", 222, pp, 27, 27, s, 2))
    *_, r, hits = _hns_turn((rat(18, 11), dig(29)), [("Magnitude 5!", rat(18, 1), dig(28)),
                                                     ("Smintheus used HYPNOSIS!", rat(17, 1), dig(28, 4))])
    assert [(h["move"], h["missed"], h["damage"], h.get("result")) for h in hits] == [
        ("HYPNOSIS", False, None, "landed"), ("Magnitude", False, 10, None)]
    *_, r, hits = _hns_turn((rat(20, 25), dig(30)), [("Smintheus used HYPNOSIS!", rat(19, 25), dig(30))])
    assert (hits[0]["missed"], hits[0]["result"]) == (None, "failed") and "status did not change" in r["unread"][0]


@pytest.mark.parametrize("move, pages, want", [
    (95, [("Atlas used TACKLE!", 17, 20), ("But it failed!", 17, 19)], None),               # its own fail page, if ours
    (193, [("Atlas used TACKLE!", 16, 20), ("Atlas was identified!", 16, 19)], ("Foresight", "landed", "Atlas was identified!")),
    (346, [("Atlas used TACKLE!", 2, 15), ("Fire's power was weakened!", 2, 14)],
     ("Water Sport", "landed", "Fire's power was weakened!")),
    (95, [("But it failed!", 17, 19), ("Atlas used TACKLE!", 2, 19)], ("Hypnosis", "failed", "But it failed!"))],
    ids=["ours-or-its", "e000116", "e000156", "e000111"])
def test_the_foes_status_move_with_no_used_page_has_the_result_its_page_says(move, pages, want):
    mon = _hns("Atlas", 33, 34, 33, 33)
    *_, r, hits = _hns_turn((_hns("Atlas", 33, 35, 33, 33), _hns("POLIWAG", move, pages[0][2] + (pages[0][2] == pages[1][2]), 17, 17, pers=2)),
                            [(t, mon, _hns("POLIWAG", move, pp, hp, 17, pers=2)) for t, hp, pp in pages])
    foe = [h for h in hits if h["side"] == "foe"]
    assert len(foe) == 1 and any("POLIWAG used" in u for u in r["unread"])
    if want:
        assert (foe[0]["move"], foe[0]["result"], foe[0]["text"]) == want


def test_the_foes_move_before_its_ko_is_kept_when_the_battle_ends():
    """e000159: the foe's Water Sport failed, our Tackle took its last 2 HP; gBattleMons is gone at the end."""
    start = _hns("Atlas", 33, 34, 33, 33), _hns("POLIWAG", 346, 14, 2, 17, pers=2)
    mon, foe = _hns("Atlas", 33, 33, 33, 33), lambda hp: _hns("POLIWAG", 346, 13, hp, 17, pers=2)
    gone = bytes(len(mon))
    *_, r, hits = _hns_turn(start, [("But it failed!", start[0], foe(2)), ("Atlas used TACKLE!", mon, foe(0)),
                                    ("Wild POLIWAG fainted!", mon, foe(0)), ("Atlas gained 22 Exp. Points!", gone, gone)],
                            end="fade")
    assert r["status"] == "done" and r["reason"] != "turn"
    assert [(h["move"], h.get("result"), h["damage"]) for h in hits] == [("TACKLE", None, 2), ("Water Sport", "failed", 0)]
    assert any("Water Sport" in u for u in r["unread"])


# -- the same, where the page or the RAM can mislead ---------------------------------------------------------------
class MoreTables(HnsTables):
    rows = {**HNS, 43: ("Leer", 0, 0, "EFFECT_DEFENSE_DOWN"), 86: ("Thunder Wave", 0, 0, "EFFECT_PARALYZE"),
            156: ("Rest", 0, 16, "EFFECT_REST"),
            261: ("Will-O-Wisp", 0, 0, "EFFECT_WILL_O_WISP"), 370: ("Close Combat", 120, 0, "EFFECT_HIT")}
    move_names = {i: r[0] for i, r in rows.items()}

    def move(self, i):
        m = super().move(i)
        _, m.power, m.target, m.effect_name = self.rows.get(i, ("?", 40, 0, "EFFECT_HIT"))
        return m


def _mon(move, pp, hp=30, *, foe=False, name=None, pers=None, status=0, dfn=0, item=0):
    b = bytearray(_hns(name or ("POLIWAG" if foe else "Atlas"), move, pp, hp, 40, status, pers or 1 + foe))
    b[LAY["statStages"] + 2] = 6 + dfn
    struct.pack_into("<H", b, LAY["item"], item)
    return bytes(b)


def _play(nodes, player, foe):
    f = FakeBattle(simple_turn({"act2": act(None, on={"A": None}), **nodes}), "act", player=player, foe=foe, vals={"act": 0})
    a = BattleActor(f, make_profile(("over", "battle")), MoreTables(), reader=f.reader)
    a._turn_restored = True
    return a, f


def _pages(a, f, pages, end="act2"):
    """One battle_turn({"move": 0}) through `pages` = [(text, ours, foe)]: (result, hits)."""
    def enter(k):
        def go(f):
            f.player, f.foe = pages[k][1:]
            return f"p{k}"
        return go
    f.nodes.update({"act": act(lambda f: "move"), "move": move_menu(enter(0), nmoves=1)})
    for k, (msg, *_) in enumerate(pages):
        f.nodes[f"p{k}"] = text(msg, enter(k + 1) if k + 1 < len(pages) else end)
    f._enter("act")
    r = a.battle_turn({"move": 0})
    return r, [h for e in r["new_events"] if e["type"] == "hits" for h in e["hits"]]


BURN, PAR, PSN, SLP = 16, 64, 8, 3
SITRUS_ID = 139


@pytest.mark.parametrize("ours, foe, pages, want", [
    (86, (33, {"status": PAR}), [("Atlas used THUNDER WAVE!", {}, {"status": PAR}), (OTHER, {}, {"status": PAR})], "failed"),
    (86, (33, {"status": PAR}), [(OTHER, {}, {"status": PAR})], "failed"),
    (95, (33, {}), [("Atlas used HYPNOSIS!", {}, {"name": "SPEAROW", "pers": 7, "status": SLP})], None),
    (86, (33, {}), [(OTHER, {}, {"name": "SPEAROW", "pers": 7, "status": PAR})], None),
    (43, (33, {"dfn": -6}), [("Atlas used LEER!", {}, {"dfn": -6})], None),
    (95, (33, {"item": SITRUS_ID}), [("Atlas used HYPNOSIS!", {}, {}), (OTHER, {}, {})], None),
    (95, (33, {"item": SITRUS_ID}), [(OTHER, {}, {})], None),
    (43, (370, {}), [("Atlas used LEER!", {}, {}), ("Atlas's attack missed!", {}, {}),
                     ("Wild POLIWAG used CLOSE COMBAT!", {"hp": 9}, {"pp": 19, "dfn": -1})], None),
    (261, (33, {}), [("Wild POLIWAG used TACKLE!", {}, {"pp": 19}), ("Atlas's FLAME BODY burned Wild POLIWAG!",
                 {"hp": 20}, {"pp": 19, "status": BURN})], None),
    (86, (86, {}), [(OTHER, {"status": PAR}, {"pp": 19, "status": PAR})], None),
    (43, (370, {}), [("Wild POLIWAG used CLOSE COMBAT!", {"hp": 9}, {"pp": 19, "dfn": -1})], None)],
    ids=["had-it", "had-it-unread", "switched", "newcomer-toxic-spikes", "at-the-cap", "berry", "berry-unread", "missed-then-self-drop",
         "flame-body", "synchronize", "close-combat"])
def test_a_status_move_is_landed_only_by_its_own_work(ours, foe, pages, want):
    a, f = _play({}, _mon(ours, 10), _mon(foe[0], 20, foe=True, **foe[1]))
    r, hits = _pages(a, f, [(t, _mon(ours, 9, **y), _mon(foe[0], **{"pp": 20, "foe": True} | o)) for t, y, o in pages])
    (h,) = [h for h in hits if h["side"] == "you"]
    assert (r["reason"], h.get("result")) == ("turn", want), h


TKL, HYP, WOKE = "Wild POLIWAG used TACKLE!", "Atlas used HYPNOSIS!", "Wild POLIWAG woke up!"
REST = "Wild POLIWAG used REST!"


@pytest.mark.parametrize("ours, foe, pages, want", [
    (95, (33, 1), [(WOKE, 0, 20), (TKL, 0, 19), (HYP, 0, 19), ("Wild POLIWAG fell asleep!", 3, 19)], "landed"),
    (95, (33, 1), [(TKL, 3, 19), (HYP, 3, 19)], "landed"),
    (95, (33, 1), [(TKL, 3, 19)], "landed"),
    (86, (33, 0), [(TKL, PAR, 19), ("Atlas used THUNDER WAVE!", PAR, 19)], "landed"),
    (95, (33, 3), [("Wild POLIWAG is fast asleep.", 2, 20), (HYP, 2, 20)], "failed"),
    (95, (33, 3), [(HYP, 3, 20), ("Wild POLIWAG is fast asleep.", 2, 20)], "failed"),
    (95, (156, 1), [(HYP, 1, 20), (WOKE, 0, 20), (REST, 3, 19)], None),
    (95, (156, 1), [(HYP, 1, 20), (WOKE, 3, 19)], None),
    (95, (156, 0), [(REST, 3, 19), (HYP, 3, 19)], None)],
    ids=["slept-again", "slept-again-instant", "slept-again-unread", "paralysed-instant", "stayed-asleep-foe-first",
         "stayed-asleep-we-first", "its-rest", "its-rest-unread", "its-rest-before"])
def test_a_foe_put_to_sleep_again_in_one_turn_is_landed_and_its_own_rest_is_not(ours, foe, pages, want):
    """A sleep count only falls, so a higher one is a new sleep: ours, unless the foe's own Rest can explain it."""
    a, f = _play({}, _mon(ours, 10), _mon(foe[0], 20, foe=True, status=foe[1]))
    _, hits = _pages(a, f, [(t, _mon(ours, 9), _mon(foe[0], pp, foe=True, status=s)) for t, s, pp in pages])
    (h,) = [h for h in hits if h["side"] == "you"]
    assert h.get("result") == want, h


def test_a_read_fail_page_stays_our_moves_when_the_foe_then_rests():
    a, f = _play({}, _mon(95, 10), _mon(156, 20, foe=True, status=1))
    _, hits = _pages(a, f, [(t, _mon(95, 9), _mon(156, pp, foe=True, status=s)) for t, s, pp in (
        (HYP, 1, 20), ("But it failed!", 1, 20), (WOKE, 0, 20), (REST, 3, 19))])
    (h,) = [h for h in hits if h["side"] == "you"]
    assert h.get("result") == "failed", h


def test_a_stat_move_whose_fell_page_was_read_is_no_unread_move():
    """gods-of-war-01 e000227's pages, with the drop already in RAM on the first one (instant text)."""
    a, f = _play({}, _mon(33, 10), _mon(43, 20, foe=True))
    low = lambda pp: _mon(33, pp, dfn=-1)      # noqa: E731
    r, hits = _pages(a, f, [("Atlas used TACKLE!", low(9), _mon(43, 20, foe=True)),
                            ("Wild POLIWAG used LEER!", low(9), _mon(43, 19, 25, foe=True)),
                            ("Atlas's DEFENSE fell!", low(9), _mon(43, 19, 25, foe=True))])
    (h,) = [h for h in hits if h["side"] == "foe"]
    assert h["missed"] is False and not any("LEER" in u for u in r.get("unread", [])), (h, r.get("unread"))


def test_a_cure_leaves_a_status_moves_result_unknown():
    """Asleep before and after, but a berry went or the ability cures: which sleep it is cannot be told."""
    row = {"personality": 2, "hp": 9, "status": "slp", "sleep": 2, "item": None, "ability": "Damp"}
    judge = lambda was, now: status_result("EFFECT_SLEEP", {**row, **was}, {**row, **now})     # noqa: E731
    assert judge({}, {}) is False and judge({}, {"sleep": 3}) is True
    assert judge({"item": "Chesto Berry"}, {}) is None and judge({}, {"ability": "Shed Skin"}) is None
    assert judge({}, {"personality": 3, "sleep": 3}) is None and judge({}, {"hp": 0, "sleep": 3}) is None
    assert status_result("EFFECT_TOXIC", row, {**row, "sleep": 3}) is None


def test_a_fail_page_that_can_be_either_sides_is_not_our_moves():
    a, f = _play({}, _mon(193, 10), _mon(95, 20, foe=True))
    _, hits = _pages(a, f, [("Atlas used FORESIGHT!", _mon(193, 9), _mon(95, 20, foe=True)),
                            ("But it failed!", _mon(193, 9), _mon(95, 19, foe=True))])
    assert next(h for h in hits if h["side"] == "you").get("result") is None, hits


def test_a_locked_foes_rollout_with_an_unread_page_is_not_understated():
    ours, roll = (lambda pp, hp=30: _mon(33, pp, hp)), (lambda pp: _mon(205, pp, 40, foe=True, name="SANDSHREW"))
    a, f = _play({}, ours(20), roll(20))
    _pages(a, f, [("Atlas used TACKLE!", ours(19), roll(20)), ("The opposing SANDSHREW used ROLLOUT!", ours(19, 28), roll(19))])
    _pages(a, f, [("Atlas used TACKLE!", ours(18, 24), roll(19))])       # its second use, 4 HP: no page read
    assert (n := a.conditions.streak["foe"]) is None or n[1] >= 2


# -- was the turn played? ------------------------------------------------------------------------------------------
TYPE_MENU = {**move_menu(None, nmoves=1, on={"B": "act2"}), "text": "TYPE/NORMAL"}      # an A here is one press too many


@pytest.mark.parametrize("said", ["Atlas's TACKLE is disabled!", "There's no PP left for this move!", "Atlas can't use TACKLE after the taunt!",
                                  "Atlas can't use the same move twice in a row due to the torment!",
                                  "CHOICE BAND only allows the use of ROLLOUT!"])
@pytest.mark.parametrize("paged", [True, False], ids=["page", "at-the-menu"])
def test_a_refused_move_is_no_played_turn_and_nothing_more_is_sent(said, paged):
    nodes = {"move": move_menu(lambda f: "ref", nmoves=1), "menu": TYPE_MENU,
             "ref": text(said, "menu") if paged else {**TYPE_MENU, "text": said}}
    a, f = _play(nodes, _mon(33, 10), _mon(33, 20, foe=True, status=PSN))
    r = a.battle_turn({"move": 0})
    assert r["status"] == "failed" and a.conditions.turn == 1 and not f.unexpected, r
    assert f.presses == [("act", "A"), ("move", "A")] + [("ref", "A")] * paged and (paged or r["reason"] == "move_refused")


@pytest.mark.parametrize("drops", [1, 2])
def test_a_dropped_press_is_not_a_turn_even_when_the_last_turn_changed_pp_and_hp_after_its_end(drops):
    """The next call counts from its own action menu: poison and PP of the turn before are not this turn's."""
    left = [drops]

    def press(f):
        left[0] -= 1
        return None if left[0] >= 0 else "t1"
    a, f = _play({}, _mon(33, 10), _mon(33, 20, foe=True, status=PSN))
    _pages(a, f, [("Atlas used TACKLE!", _mon(33, 9), _mon(33, 20, 26, foe=True, status=PSN))])
    f.player, f.foe = _mon(33, 9, 24), _mon(33, 19, 21, foe=True, status=PSN)
    f.nodes.update({"act2": act(lambda f: "again"), "again": {**move_menu(press, nmoves=1), "text": "TYPE/NORMAL"},
                    "t2": text("Wild POLIWAG lost\n20% of HP!", "act3"), "act3": act(None, on={"A": None})})
    k = len(f.presses)
    r = a.battle_turn({"move": 0})
    assert f.presses[k:k + 3] == [("act2", "A"), ("again", "A"), ("again", "A")] and r["retried"] is True
    assert (r["status"], r["reason"]) == (("done", "turn") if drops == 1 else ("failed", "menu_desync")), r
    assert a.conditions.turn == (3 if drops == 1 else 2) and not f.unexpected


@pytest.mark.parametrize("ours, foe", [((10, 25), (20, 30)), ((10, 30), (20, 24)), ((10, 30), (19, 30))],
                         ids=["our-hp", "its-hp", "its-pp"])
@pytest.mark.parametrize("back", [True, False])
def test_a_turn_only_the_ram_tells_is_never_sent_again(ours, foe, back):
    def go(f):
        f.player, f.foe = _mon(33, *ours), _mon(33, *foe, foe=True)
        return "menu"
    menu = TYPE_MENU if back else {**TYPE_MENU, "on": {"A": None, "B": None}}
    a, f = _play({"move": move_menu(go, nmoves=1), "menu": menu}, _mon(33, 10), _mon(33, 20, foe=True))
    r = a.battle_turn({"move": 0})
    assert f.presses == [("act", "A"), ("move", "A"), ("menu", "B")], f.presses
    assert (r["status"], r["reason"]) == (("done", "turn") if back else ("failed", "menu_desync"))
    assert back or "the turn played" in r["hint"]


# -- the last turn's records ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("pages, end, want", [
    ([("Wild POLIWAG used TACKLE!", (10, 30), (19, 10)), ("Atlas used TACKLE!", (9, 25), (19, 10)), "KO"], "fade",
     [("foe", 5), ("you", 10)]),
    ([("Atlas used TACKLE!", (9, 30), (20, 10)), "KO"], "fade", [("you", 10)]),                       # the foe never acted
    ([("Atlas used TACKLE!", (9, 30), (20, 10)), "KO", ("JOEY sent out SPEAROW!", (9, 30), None)], "act2", [("you", 10)]),
    (["KO"], "fade", [("you", None)])], ids=["both", "foe-did-not-act", "next-foe", "only-the-faint"])
def test_a_ko_turn_has_one_record_for_each_side_that_acted(pages, end, want):
    lead = {"you": 30, "foe": 20}
    rows = []
    for p in pages:
        t, y, o = ("Wild POLIWAG fainted!", rows[-1][1] if rows else _mon(33, 9), None) if p == "KO" else p
        fpp = 19 if want[0][0] == "foe" else lead["foe"]
        o = _mon(33, fpp, 0, foe=True) if p == "KO" else _mon(33, 12, foe=True, name="SPEAROW", pers=7) if o is None \
            else _mon(33, *o, foe=True)
        rows.append((t, y if isinstance(y, bytes) else _mon(33, *y), o))
    if end == "fade":
        rows.append(("Atlas gained 22 Exp. Points!", bytes(len(rows[0][1])), bytes(len(rows[0][1]))))
    a, f = _play({}, _mon(33, 10), _mon(33, 20, 10, foe=True))
    r, hits = _pages(a, f, rows, end=end)
    assert [(h["side"], h["damage"]) for h in hits] == want
    assert [e["type"] for e in r["new_events"]].count("ko") == 1 and not any(e["type"] == "faint" for e in r["new_events"])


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


# -- Pursuit on our switch: the damage from our party, held to the doubled number ----------------------------------------
@pytest.mark.parametrize("damage, double, want", [(10, True, False), (11, True, None), (10, False, None)])
def test_a_pursuit_on_our_switch_is_a_maybe_crit_only_above_its_doubled_number(monkeypatch, damage, double, want):
    row = {"move": "Pursuit", "maxPct": 25, **({"if_you_switch": {"maxPct": 50}} if double else {})}
    monkeypatch.setattr(actor_mod, "battle_preview", lambda *a, **kw: {"mine": [], "theirs": [row]})
    monkeypatch.setattr(LostTables, "move_names", {**LostTables.move_names, 228: "Pursuit"})

    def leaves(f):
        f.player = bmon(257, name="BENCHED", personality=0x33333333, hp=15)
        f.party = [dict(PARTY4[0], hp=20 - damage), *PARTY4[1:]]
        return "t2"
    n = simple_turn({"move": move_menu("t1", nmoves=4), "t1": text("Wild Wurmple used Pursuit!", leaves),
                     "t2": text("Go! BENCHED!", "act2")})
    f = FakeBattle(n, "act", player=_you(hp=20, personality=0x11111111), foe=_foe(), party=PARTY4, vals={"act": 0})
    a = BattleActor(f, make_profile(("over", "battle")), LostTables(), calc=SimpleNamespace(), reader=f.reader)
    assert a.field_hits._party == a.hits._party == a._party_row       # doubles reads the same party
    a.preview()
    h = next(h for e in a.battle_turn({"move": 0})["new_events"] if e["type"] == "hits" for h in e["hits"] if h["move"] == "Pursuit")
    assert (h["target"], h["damage"], h["hp_after"], h["target_left"]) == ("HOTWINGS", damage, 20 - damage, True)
    assert (h["crit"], "crit" in h["unknown"]) == (want, want is None)


def test_the_party_row_of_a_shared_personality_is_never_the_other_ones():
    _, a = mk(simple_turn(), party=[dict(PARTY4[0], nickname="HUSK", hp=1, max_hp=1), dict(PARTY4[0], nickname="NINJASK", hp=15)])
    assert (a._party_row(0x11111111) or {}).get("hp") != 1      # NINJASK's 15, or null


def test_a_move_already_read_on_the_leaver_is_not_named_for_the_newcomers_faint(monkeypatch):
    monkeypatch.setattr(LostTables, "move_names", {**LostTables.move_names, 228: "Pursuit"})
    foe = lambda pp: bmon(263, name="Wurmple", hp=20, moves=(228, 45, 0, 0), pp=(pp, 10, 0, 0))      # noqa: E731
    new = lambda hp: bmon(257, name="BENCHED", personality=0x33333333, hp=hp)      # noqa: E731

    def leaves(f):
        f.player, f.foe, f.party = new(3), foe(9), [dict(PARTY4[0], hp=10), *PARTY4[1:]]
        return "t2"
    n = simple_turn({"move": move_menu("t1", nmoves=4), "t1": text("Wild Wurmple used Pursuit!", leaves),
                     "t2": text("Go! BENCHED!", "t3"),
                     "t3": text("Wild Wurmple is buffeted by the sandstorm!", lambda f: setattr(f, "player", new(0)) or "t4"),
                     "t4": text("BENCHED fainted!", "act2")})          # its own sandstorm page was skipped
    f = FakeBattle(n, "act", player=_you(hp=20, personality=0x11111111), foe=foe(10), party=PARTY4, vals={"act": 0})
    a = BattleActor(f, make_profile(("over", "battle")), LostTables(), calc=SimpleNamespace(), reader=f.reader)
    (ev,) = [e for e in a.battle_turn({"move": 0})["new_events"] if e["type"] == "faint"]
    assert ev["hit"]["target"] == "BENCHED" and ev["hit"]["move"] != "Pursuit"
