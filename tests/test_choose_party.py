"""choose_party: the pick-one-to-three party screen before a battle beside a partner (ChooseHalfPartyForBattle)."""
from types import SimpleNamespace as NS

import pipeline.mcp_server as mcp_server
from pipeline import guide
from pipeline.battle import seats
from pipeline.battle.actor import BattleActor
from pipeline.battle.choose_party import choose_party
from pipeline.battle.switch import NEEDS_SYMBOLS
from pipeline.rom import doctor
from tests.helpers.fake_battle import FakeBattle, make_profile
from tests.test_actor import tables
from tests.test_dev import session  # noqa: F401 - fixture

ENTER, NO_ENTRY, SUMMARY, CANCEL = 12, 13, 0, 14
PARTY = [dict(nickname=n, species=255 + i, moves=(33, 0, 0, 0), pp=(35, 0, 0, 0), hp=18, max_hp=20, level=5,
              personality=0x11111111 * (i + 1)) for i, n in enumerate(("SKIFF", "GULL", "KELP", "BUOY"))]


def nodes(n=4, choose=True, drop_enter_at=None):
    """The party list (ring 0..n-1, CONFIRM 6 on the choose screen, CANCEL 7) -> the slot's ENTER (or NO ENTRY)
    submenu; ENTER marks the slot picked and, on the third pick, moves the cursor to CONFIRM (1.9.3 CursorCb_Enter)."""
    picks = []

    def on_slot(f):
        c = f.vals["pcur"]
        return "over" if c == 6 else ("sub_no" if c in picks else "sub") if c < n else "bad"

    def on_entry(f):
        if len(picks) == drop_enter_at:
            return None                          # the A was dropped: the submenu stays open
        if f.nodes["sub"]["sub"][f.vals["scur"]] != ENTER:
            return "bad"
        picks.append(f.vals["pcur"])
        if len(picks) == 3:
            f.vals["pcur"] = 6
        return "pm"

    sub = {"cb2": "party", "text": "", "set": {"scur": 0}, "cursor": {"name": "scur", "kind": "list", "max": 2}}
    ring = [*range(n), 6, 7] if choose else [*range(n), 7]
    return picks, {
        "pm": {"cb2": "party", "cursor": {"name": "pcur", "kind": "ring", "ring": ring}, "on": {"A": on_slot}},
        "sub": {**sub, "sub": [ENTER, SUMMARY, CANCEL], "on": {"A": on_entry}},
        "sub_no": {**sub, "sub": [NO_ENTRY, SUMMARY, CANCEL], "on": {}},
        "bad": {"cb2": "party", "on": {}}, "over": {"cb2": "over"}}


def mk(nd, party=PARTY, start="pm"):
    f = FakeBattle(nd, start, party=party)
    return f, BattleActor(f, make_profile(("over", "battle", "party"), partner_menu=True), tables(), reader=f.reader)


def run(monkeypatch, slots, nd=None, party=PARTY):
    monkeypatch.setattr(seats, "PARTNER_BATTLES_SUPPORTED", True)
    picks, nd2 = nd or nodes()
    f, a = mk(nd2, party)
    return picks, f, choose_party(a, slots)


def test_picks_three_in_order_and_confirms(monkeypatch):
    picks, f, r = run(monkeypatch, [3, 1, 4])
    assert r["status"] == "done" and r["reason"] == "chosen", r
    assert picks == [2, 0, 3] and f.cur == "over" and not f.unexpected and "B" not in f.keys()
    assert [c["slot"] for c in r["chosen"]] == [3, 1, 4] and r["chosen"][0]["nickname"] == "KELP"
    assert r["party_event"] == {"type": "party_chosen", "slots": [3, 1, 4],
                                "personalities": [0x33333333, 0x11111111, 0x44444444]}


def test_picks_one_or_two_and_walks_to_confirm(monkeypatch):
    for slots in ([2], [4, 1]):
        picks, f, r = run(monkeypatch, slots)
        assert r["status"] == "done" and r["reason"] == "chosen", (slots, r)
        assert picks == [s - 1 for s in slots] and f.cur == "over" and not f.unexpected and "B" not in f.keys()
        assert [c["slot"] for c in r["chosen"]] == slots and r["party_event"]["slots"] == slots
        assert f.keys()[-1] == "A" and f.keys()[-2] in ("Up", "Down")   # walked from the last pick to CONFIRM


def test_not_choose_screen_detected_by_ring(monkeypatch):
    picks, f, r = run(monkeypatch, [1, 2, 3], nd=nodes(choose=False))
    assert r["status"] == "failed" and r["reason"] == "not_choose_screen", r
    assert "A" not in f.keys() and f.keys()[-2:] == ["Down", "Up"] and f.vals["pcur"] == 3 and not f.unexpected


def test_submenu_without_enter_stops(monkeypatch):
    picks, nd = nodes()
    picks.append(1)                                   # the game already holds slot 2 (an earlier call): NO ENTRY
    _, f, r = run(monkeypatch, [2, 1, 3], nd=(picks, nd))
    assert r["status"] == "failed" and r["reason"] == "no_enter", r
    assert f.cur == "sub_no" and f.keys()[-1] == "A" and r["chosen"] == [] and not f.unexpected
    assert "NO ENTRY" in r["hint"]


def test_dropped_enter_a_stops(monkeypatch):
    picks, f, r = run(monkeypatch, [1, 2, 3], nd=nodes(drop_enter_at=1))
    assert r["status"] == "failed" and r["reason"] == "menu_desync", r
    assert [c["slot"] for c in r["chosen"]] == [1] and f.cur == "sub" and f.keys()[-1] == "A"
    assert "B" not in f.keys()


def test_bad_slots_refused_before_any_press(monkeypatch):
    fainted = [dict(PARTY[0], hp=0), *PARTY[1:]]
    for slots, party, why in (([], PARTY, "bad_action"), ([1, 2, 3, 4], PARTY, "bad_action"),
                              ([1, 1, 2], PARTY, "bad_action"),
                              ([1, 2, 5], PARTY, "illegal_action"), ([1, 2, 3], fainted, "illegal_action")):
        _, f, r = run(monkeypatch, slots, party=party)
        assert r["status"] == "failed" and r["reason"] == why and f.presses == [], (slots, r)
    _, f, r = run(monkeypatch, [1, 2, 3], nd=([], {"over": {"cb2": "over"}, "pm": {"cb2": "over"}}))
    assert r["reason"] == "not_choose_screen" and f.presses == []


def test_dead_slot_refused_by_engine(tmp_path, monkeypatch):
    from pipeline.run.events import EventLog
    from tests.test_rules_wiring import make
    from tests.test_run_recorder import mon, st
    rec, d, eng = make(tmp_path, [st(party=[mon(1), mon(2), mon(3), mon(4)])] * 10)
    log = EventLog(d / "events.jsonl").open()
    for p in (1, 2, 3, 4):
        log.append("gift", {"personality": p, "species": 280}, source="rules")
    log.append("death", {"personality": 2}, source="rules")
    called = []
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, NS(choose_party=lambda *a: called.append(a))))
    monkeypatch.setattr(mcp_server, "_recorder", lambda: rec)
    out = mcp_server.choose_party([0, 1, 2])          # counted from 0: index 1 is the dead personality 2
    assert out["status"] == "failed" and out["reason"] == "rule_blocked" and "cannot fight" in out["hint"], out
    assert not called


def test_refused_on_real_run_until_live_checked(monkeypatch, session):  # noqa: F811
    assert seats.PARTNER_BATTLES_SUPPORTED is False
    session("main-story", "active", rom="t")
    f, a = mk(nodes()[1])
    r = choose_party(a, [1, 2, 3])
    assert r["status"] == "failed" and r["reason"] == "not_live_checked" and f.presses == [], r
    session("pipeline-tests", "active", rom="t")
    f, a = mk(nodes()[1])
    assert choose_party(a, [1, 2, 3])["status"] == "done"


def test_guide_lists_choose_party():
    assert "choose_party" in guide.GROUPS["act"]
    assert any("choose_party" in h for h in guide.HABITS)


def test_doctor_choose_party_unverified():
    assert "choose_party" in doctor.LIVE_UNVERIFIED
    assert {f"symbol:{s}" for s in NEEDS_SYMBOLS} <= set(doctor.TOOL_NEEDS["choose_party"][0])
