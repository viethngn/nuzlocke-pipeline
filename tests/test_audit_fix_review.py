"""Review findings on the audit fixes: C1, I1, I2, I3, 15 (lookups cap), cap unknown fails closed."""
from types import SimpleNamespace as NS

from pipeline.battle.actor import BattleActor
from pipeline.nuzlocke import lookups
from tests.helpers.fake_battle import make_profile, text
from tests.test_actor import DyingBridge, simple_turn, tables
from tests.test_field_learn_move import Ex
from tests.test_nuzlocke_engine import Sink, env, make_engine, mon, st  # noqa: F401
from tests.test_pc import engine, pc_storage
from tests.test_rom_audit_fixes import BASE, _run, env as rom_env  # noqa: F401
from tests.test_rules_wiring import make as make_wired
from tests.test_run_recorder import events, make, st as rst

BAD = {"bad_checksum": True}


# C1 ------------------------------------------------------------------------------------------
def test_unreadable_slot_never_whites_out_or_ends_the_run(env):  # noqa: F811
    eng, s = make_engine(env), Sink()
    before = st("battle", party=[mon(1, hp=20), mon(2, 10, hp=20)], enemy=[mon(9, 30)])
    after = st("battle", party=[mon(1, hp=0), BAD], enemy=[mon(9, 30)])
    r = eng.after("battle_turn", {}, {}, before, after, [], s)
    assert not s.of("whiteout") and not s.of("run_end") and not s.of("death")   # no faint text yet: wait
    assert s.of("rule_note")[0][1]["note"] == "party_unreadable" and "cap" in r
    # the faint text arrives: the per-mon death is still decided
    eng.after("battle_turn", {}, {}, after, after, [{"id": "e000900", "type": "faint", "data": {"personality": 1}}], s)
    assert [d[1]["personality"] for d in s.of("death")] == [1] and not s.of("whiteout") and not s.of("run_end")


def test_all_readable_at_zero_still_whites_out(env):  # noqa: F811
    eng, s = make_engine(env), Sink()
    eng.after("battle_turn", {}, {}, st("battle", party=[mon(1, hp=20), mon(2, 10, hp=20)]),
              st("battle", party=[mon(1, hp=0), mon(2, 10, hp=0)]), [], s)
    assert s.of("whiteout") and s.of("run_end")


# I1 ------------------------------------------------------------------------------------------
def test_bridge_error_writes_its_hits_once_in_a_turn(tmp_path):
    rec, d = make(tmp_path, [rst("battle")] * 4)
    hits = [{"turn": 1, "move": "Ember"}]
    rec.around("battle_turn", {"action": {"move": 0}}, lambda: {
        "status": "failed", "reason": "bridge_error", "state_summary": {}, "hint": "BridgeTimeout: paused",
        "new_events": [{"type": "hits", "hits": hits}]})
    turns = [e for e in events(d) if e["type"] == "turn"]
    assert len(turns) == 1 and turns[0]["data"]["hits"] == hits
    rec.around("battle_turn", {"action": {"move": 0}}, lambda: {"status": "failed", "reason": "menu_desync",
                                                                "state_summary": {}, "new_events": []})
    assert len([e for e in events(d) if e["type"] == "turn"]) == 1      # a failure without hits writes no turn


class Revivable(DyingBridge):
    dead = True

    def press(self, seq):
        if not self.dead:
            return super(DyingBridge, self).press(seq)
        return super().press(seq)


def test_retry_after_bridge_error_does_not_log_the_level_up_twice():
    n = simple_turn({"t1": text("HOTWINGS used Ember!", "t2"), "t2": text("Wild Wurmple fainted!", "t3"),
                     "t3": text("HOTWINGS grew to\nLv. 6!", "act2")})
    f = Revivable(n, "act")
    a = BattleActor(f, make_profile(("over", "battle")), tables(), reader=f.reader)
    r1 = a.battle_turn({"move": 0})
    assert r1["reason"] == "bridge_error" and [e["type"] for e in r1["new_events"]].count("level_up") == 1
    f.dead = False
    r2 = a.battle_turn({"advance": True})          # the same page is still on screen
    assert r2["status"] == "done", r2
    assert not [e for e in r2["new_events"] if e["type"] in ("level_up", "ko")], r2["new_events"]
    assert "grew to" in r2["hint"]                 # the agent still reads the page


# I2 ------------------------------------------------------------------------------------------
def test_unexpected_text_after_forget_still_logs_the_replaced_move(monkeypatch):
    import pipeline.exec.items as items_mod
    monkeypatch.setattr(items_mod, "calibrate_cursor", lambda c, tap, start=None: ([0], ""))   # no EWRAM in this driver
    ex = Ex([""])                                 # the buffer is empty while the next line prints
    drv = ex._menus_cache

    def tap(k, n):                                 # the forget A lands: the move is replaced at once
        drv.log.append(k)
        drv.presses += 1
        ex.party[1].moves = [9, 2, 3, 4]
    drv.tap = tap
    r = ex.field_learn_move(0)
    assert r["reason"] == "unexpected_text" and drv.log == ["A"]
    assert r["new_events"] == [{"type": "move_learned", "move": 9, "slot": 2, "personality": 22, "move_slot": 0, "forgot": 1}]


# I3 ------------------------------------------------------------------------------------------
def test_layout_sha1_or_fingerprint_change_clears_verified(rom_env, monkeypatch):  # noqa: F811
    import pipeline.rom.discover.runner as runner
    from pipeline.rom.profile import Profile, Symbol, save_profile

    fp = {"offset": 0x100000, "hex": "00" * 64}
    monkeypatch.setattr(runner, "run_discovery", lambda c, ask, layout, out, **kw: out)
    sym = {"gMain": Symbol(1, 1, ["e"])}
    save_profile(Profile(verified=True, symbols=sym, **{**BASE, "fingerprint": fp}))
    assert _run(rom_env, only={"battle"}).verified is True                          # nothing changed
    assert _run(rom_env, layout="vanilla", only={"battle"}).verified is False      # layout changed
    save_profile(Profile(verified=True, symbols=sym, **{**BASE, "fingerprint": fp, "sha1": "old"}))
    assert _run(rom_env, only={"battle"}).verified is False                         # new ROM build
    save_profile(Profile(verified=True, symbols=sym, **{**BASE, "fingerprint": {"offset": 0x100000, "hex": "ff"}}))
    assert _run(rom_env, only={"battle"}).verified is False


# 15 ------------------------------------------------------------------------------------------
def test_lookups_cap_unknown_when_the_state_has_no_badges():
    led = NS(badges=0)
    unread = NS(badges=None, party=[])
    assert lookups.badge_count(unread, led) is None                      # no segment-0 guess from the ledger
    assert lookups.badge_count(NS(badges=[1, 2]), NS(badges=2)) == 2
    assert lookups.badge_count(None, NS(badges=3)) == 3                   # no emulator: the ledger's count
    ex = NS(segments=[{"cap": 15}, {"cap": 19}], bosses=[])
    out = lookups.team(ex, led, unread, None)
    assert out["level_cap"] is None and "level_cap" in out["unknown"]


# cap unknown fails closed ----------------------------------------------------------------------
def test_rare_candy_refused_when_the_cap_is_unknown(env):  # noqa: F811
    unread = st(party=[mon(5, 1, 5)])
    unread.badges = None
    out = make_engine(env).check("use_item", {"item": "Rare Candy", "slot": 1}, unread)
    assert out and out.startswith("cap_unknown")
    eng, s = make_engine(env), Sink()
    args = {"item": "Rare Candy", "slot": 1, "allow_over_cap": True}
    assert eng.check("use_item", args, unread) is None                    # the explicit override, logged
    eng.after("use_item", args, {"status": "done"}, unread, unread, [], s)
    assert [c for c in s.of("rule_note") if c[1]["note"] == "over_cap"][0][1]["unknown"] == ["cap"]
    off = make_engine(env, level_cap={"enabled": False})
    assert off.check("use_item", {"item": "Rare Candy", "slot": 1}, unread) is None


def test_unbench_refused_when_the_cap_is_unknown(env):  # noqa: F811
    unread = st(party=[mon(100)])
    unread.badges = None
    out = engine(env, pc_storage(box1=[mon(201, level=5)])).check("unbench", {"box": 1, "box_slot": 1}, unread)
    assert out and out.startswith("cap_unknown")
    off = engine(env, pc_storage(box1=[mon(201, level=5)]), level_cap={"enabled": False})
    assert off.check("unbench", {"box": 1, "box_slot": 1}, unread) is None


def test_cap_unknown_refusal_presses_nothing(tmp_path):
    rec, d, eng = make_wired(tmp_path, [rst()] * 4)
    eng.check = lambda *a: "cap_unknown: the level cap could not be read"
    called = []
    out = rec.around("use_item", {"item": "Rare Candy", "slot": 1}, lambda: called.append(1))
    assert not called and out["status"] == "failed" and out["reason"] == "cap_unknown"
