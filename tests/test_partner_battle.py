"""Task 17: battles beside an NPC partner on the fakes: a whole turn with one order, and the owner's win ruling (a
partner battle the partner finishes after all of ours fainted is won; a loss text is raised, never logged as lost).

The fake's partner flag sets the double, multi and in-game-partner bits plus the trainer bit; the real game also
sets the two-opponents bit, which no code under test reads (only FieldState.two_opponents carries it).
"""
import pytest

import pipeline.battle.actor as actor_mod
import pipeline.battle.doubles as doubles_mod
from pipeline.battle.actor import BattleActor
from tests.helpers.fake_battle import FakeBattle, make_profile, text
from tests.test_doubles_entry import KNOWN, PARTY, Tables, mon
from tests.test_preview_doubles import field_state, preview
from tests.test_preview_doubles import mon as pmon
from tests.test_run_recorder import dst, events, make as make_rec, mon as rmon, st
from types import SimpleNamespace as NS

TACKLE_L = {"pos": "left", "move": 0, "target": "foe_right"}
BORROWED = dict(nickname="BORROW", species=3, moves=(1, 0, 0, 0), pp=(10, 0, 0, 0), hp=18, max_hp=20, level=5,
                personality=0xC0)


@pytest.fixture(autouse=True)
def supported(monkeypatch):
    for m in (actor_mod, doubles_mod):
        if hasattr(m, "PARTNER_BATTLES_SUPPORTED"):
            monkeypatch.setattr(m, "PARTNER_BATTLES_SUPPORTED", True)


def nodes(**extra):
    """Our left: FIGHT -> Tackle -> picker (Right to foe_right) -> the turn's pages; the partner orders itself."""
    n = {"act": {"ctrls": {0: "act"}, "text": "What will\nGALE do?", "cursor": {"name": "act", "kind": "grid"},
                 "on": {"A": lambda f: {0: "move"}.get(f.vals["act"]), "B": "act"}},
         "move": {"ctrls": {0: "move"}, "cursor": {"name": "move", "kind": "grid"}, "on": {"A": "tgt", "B": "act"}},
         "tgt": {"ctrls": {0: "tgt"}, "cursor": {"name": "tgt", "kind": "battler", "ring": [1, 3, 2]},
                 "set": {"tgt": 1}, "on": {"A": "t1", "B": "move"}},
         "t1": text("GALE used\nTackle!", "t2"),
         "t2": text("BORROW used\nTackle!", "nxt"),
         "nxt": {"ctrls": {0: "act"}, "text": "What will\nGALE do?", "on": {}},
         "over": {"cb2": "over"}}
    n.update(extra)
    return n


def mk(n, start="act", party=None):
    f = FakeBattle(n, start, trainer=True, partner=True,
                   party=[dict(p) for p in (party or PARTY + [BORROWED])],
                   player=mon("Gale", 0xA0, (1, 3, 4, 107)), foe=mon("FoeA", 0xB0),
                   ally=mon("Borrow", 0xC0), foe2=mon("FoeB", 0xB2))
    p = make_profile(KNOWN, doubles=True, show=True, party_menu=True, bag=True, items=True)
    return f, BattleActor(f, p, Tables(), reader=f.reader)


def test_partner_turn_one_order_no_back_out():
    f, a = mk(nodes())
    r = a.battle_turn({"orders": [TACKLE_L]})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert r["format"] == "partner" and r["entered"] == ["left"]
    assert f.keys() == ["A", "A", "Right", "A", "A", "A"] and not f.unexpected and f.cur == "nxt"
    # the partner's menu opens after our order (a desync): the game holds our order, and B there does nothing
    n = nodes()
    n["tgt"]["on"]["A"] = "pmenu"
    n["pmenu"] = {"ctrls": {2: "act"}, "text": "What will\nBORROW do?", "on": {}}
    f, a = mk(n)
    r = a.battle_turn({"orders": [TACKLE_L]})
    assert (r["status"], r["reason"]) == ("failed", "menu_desync"), r
    assert r["entered"] == ["left"] and r["held"] == ["left"] and "unknown" not in r
    assert "B" not in f.keys() and f.cur == "pmenu"
    # an order for the partner's position is refused before any press
    f, a = mk(nodes())
    r = a.battle_turn({"orders": [TACKLE_L, {"pos": "right", "move": 0, "target": "foe_left"}]})
    assert r["status"] == "failed" and f.presses == [], r


def _end(pages, party):
    n = nodes(t2=text("BORROW used\nTackle!", "p1"), p1=text(pages[0], "p2" if len(pages) > 1 else "over"))
    if len(pages) > 1:
        n["p2"] = text(pages[1], "over")
    return mk(n, party=party)


FAINTED = [{**p, "hp": 0} for p in PARTY]   # the party restored after the battle: all of ours fainted


def test_partner_win_with_all_ours_fainted_is_won():
    f, a = _end(["Player defeated\nTwins!"], FAINTED)
    r = a.battle_turn({"orders": [TACKLE_L]})
    assert r["reason"] == "battle_won", r
    assert any(e["type"] == "battle_end" and e["outcome"] == "won" for e in r["new_events"])
    # no win text either: never "lost" from HP in a partner battle (a trainer battle with a readable party is won)
    f, a = _end(["BORROW used\nTackle!"], FAINTED)
    assert a.battle_turn({"orders": [TACKLE_L]})["reason"] == "battle_won"


def test_partner_loss_text_is_unknown_and_asks():
    f, a = _end(["RED is out of\nusable POKéMON!", "RED whited out!"], FAINTED)
    r = a.battle_turn({"orders": [TACKLE_L]})
    assert r["reason"] == "outcome_unknown" and r["partner_loss_text"] is True, r
    assert "ask_user" in r["hint"]
    [end] = [e for e in r["new_events"] if e["type"] == "battle_end"]
    assert end["outcome"] == "unknown" and end["partner_loss_text"] is True


def test_late_close_partner_not_lost(tmp_path):
    def run(fmt, text_now, end_party):
        rec, d = make_rec(tmp_path / f"{fmt}-{len(text_now)}", [st()])
        cur = {"s": st(map_=(0, 16))}
        rec._reader = lambda c, p: cur["s"]
        rec._screen = lambda c, p: NS(is_trainer=True, text=text_now)

        def start():
            cur["s"] = dst(fmt=fmt, map_=(0, 16), party=[rmon(1), rmon(2), rmon(3), rmon(40)],
                           enemy=[rmon(9, 261)])
            return {"status": "interrupted", "reason": "battle", "hint": "battle started: x"}
        rec.around("walk_to", {}, start)

        def over():
            cur["s"] = st(map_=(0, 16), party=end_party)
            return {"status": "failed", "reason": "not_my_turn"}
        rec.around("battle_turn", {"action": {"advance": True}}, over)
        return next(e for e in events(d) if e["type"] == "battle_end")["data"]
    # the party restored after the battle: ours fainted, ours that stayed out alive (never "caught" either)
    restored = [rmon(1, hp=0), rmon(2, hp=0), rmon(3, hp=0), rmon(4), rmon(5)]
    assert run("partner", "", restored)["outcome"] == "unknown"
    assert run("partner", "", [rmon(1, hp=0), rmon(2, hp=0)])["outcome"] == "unknown"
    assert run("partner", "RED whited out!", [rmon(1, hp=0)])["outcome"] == "unknown"
    assert run("double", "", [rmon(1, hp=0), rmon(2, hp=0)])["outcome"] == "lost"    # not a partner battle: as before
    assert run("double", "RED whited out!", [rmon(1)])["outcome"] == "lost"


def test_ally_target_is_partner_mon():
    out = preview(field_state(fmt="partner", right=pmon("Borrow", (1,), hp=10)))
    tackle = next(r for r in out["mine"]["left"] if r["move"] == "Tackle")
    assert "ally" in tackle["vs"] and tackle["needs_target"] is True
    right = next(s for s in out["seats"] if s["pos"] == "right")
    assert right["seat"] == "partner" and right["name"] == "Borrow" == out["partner"]["name"]
    eq = next(r for r in out["mine"]["left"] if r["move"] == "Earthquake")
    assert any("hits the partner's Borrow" in w for w in out["warnings"]), out["warnings"]
    assert eq["vs"]["ally"]["maxPct"] > 0
