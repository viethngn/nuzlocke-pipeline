"""The preview's catch block asks the rules engine the question `catch` asks: a refused throw shows the refusal, no odds."""
from types import SimpleNamespace as NS

import pipeline.battle.actor as actor_mod
import pipeline.mcp_server as mcp_server
from pipeline.battle.actor import BattleActor
from tests.helpers.fake_battle import FakeBattle, bmon, make_profile
from tests.test_actor import PARTY4, simple_turn, tables
from tests.test_nuzlocke_engine import Sink, end, env, make_engine, wild  # noqa: F401 - env is a fixture

ODDS = {"catch": [{"ball": "Poké Ball", "count": 5, "chance": 0.4}], "catch_assumes": "first turn; ..."}


def preview(monkeypatch, eng):
    monkeypatch.setattr(actor_mod, "battle_preview", lambda st, tb, calc, **kw: dict(ODDS))
    monkeypatch.setattr(mcp_server, "_recorder", lambda: NS(engine=eng))   # the run's recorder, as _recorder gives it
    f = FakeBattle(simple_turn(), "act", party=[PARTY4[0]], player=bmon(255))
    a = BattleActor(f, make_profile(), tables(), calc=NS(), reader=f.reader)
    a.catch_refusal = mcp_server._catch_refusal
    return a.preview()


def test_used_area_encounter_shows_the_refusal_not_odds(monkeypatch, env):  # noqa: F811
    eng, s = make_engine(env), Sink()
    wild(eng, s)
    end(eng, s, "won")
    wild(eng, s, species=30)                        # Route 101's second wild battle: area_used
    out = preview(monkeypatch, eng)
    assert out["catch"] == {"refused": eng.check("catch", {}, None)}
    assert out["catch"]["refused"].startswith("rule_blocked: area_used: ")
    assert "catch_assumes" not in out


def test_allowed_encounter_keeps_the_odds(monkeypatch, env):  # noqa: F811
    eng, s = make_engine(env), Sink()
    wild(eng, s)                                    # the area's first: counts
    out = preview(monkeypatch, eng)
    assert out["catch"] == ODDS["catch"] and out["catch_assumes"] == ODDS["catch_assumes"]


def test_a_catch_that_can_pass_the_cap_adds_the_note_beside_the_odds(monkeypatch, env):  # noqa: F811
    eng, s = make_engine(env), Sink()
    wild(eng, s)
    note = {"members": [{"name": "Capped", "level": 15, "cap": 15, "exp_to_next": 10, "gain_up_to": 24}], "note": "n"}
    seen = []
    monkeypatch.setattr(actor_mod.BattleActor, "exp_cap_note", lambda self, b: seen.append(b) or note, raising=False)
    out = preview(monkeypatch, eng)
    assert out["catch"] == ODDS["catch"] and out["catch_level_cap"] == note == out["exp_over_cap"]
    assert len(seen) == 1 and [type(p) for p in seen[0]] == [int]   # the battler in front
    monkeypatch.setattr(actor_mod.BattleActor, "exp_cap_note", lambda self, b: None, raising=False)
    assert "catch_level_cap" not in preview(monkeypatch, eng)
