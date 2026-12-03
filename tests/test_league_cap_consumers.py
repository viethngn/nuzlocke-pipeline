"""Independent checks of level_cap.league "champion" (D-338): every cap consumer reads the one cap, the Champion's, from
the last badge on; robustness when a segment follows the Champion; the rules text and the validation."""
import copy
import json
import shutil
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from pipeline.guide import rules_briefing
from pipeline.nuzlocke import lookups as L
from pipeline.nuzlocke.rules import Rules, level_cap
from pipeline.run.state import snapshot_from
from tests.test_grind import ITEMS
from tests.test_league_segments import FIX
from tests.test_nuzlocke_engine import (CANDY_TABLE, PARTY, _seaglass_catch, _species, env, make_engine, mon,  # noqa: F401
                                        st)
from tests.test_pc import engine as pc_engine
from tests.test_pc import pc_storage

REAL = Path(__file__).parent.parent / "roms" / "seaglass-3.0-b9f4d332" / "extracted" / "bosses.json"
CHAMP = Rules(league_cap="champion")


def _bosses(path=FIX):
    return json.loads(Path(path).read_text())


def champ_engine(env, league="champion", badges=8, storage=None, **extra):
    """An engine over Seaglass's segments with `badges` won and no league battle on record."""
    ext, _ = env
    shutil.copy(FIX, ext / "bosses.json")
    eng = pc_engine(env, storage or pc_storage(), level_cap={"league": league}, **extra)
    for n in range(1, badges + 1):
        eng.ledger.apply({"id": f"b{n}", "type": "badge", "data": {"badge": n}})
    return eng


def lvmon(pers=300, level=50, nick="Gale", exp=0):
    return NS(personality=pers, species=1, level=level, hp=20, max_hp=20, nickname=nick, shiny=False, is_egg=False,
              status=0, nature=0, ability_slot=0, held_item=0, moves=[], pp=[], pp_bonuses=[], exp=exp,
              stats=None, ivs=None, evs=None)


# 2: the real extracted data ----------------------------------------------------------------------------------------
@pytest.mark.skipif(not REAL.exists(), reason="seaglass extracted data is not in this checkout")
def test_real_seaglass_data_caps():
    d = _bosses(REAL)
    segs, bosses = d["segments"], d["bosses"]
    assert [s["cap"] for s in segs[-5:]] == [49, 51, 53, 55, 58] and segs[-1]["kind"] == "champion"
    assert level_cap(segs, CHAMP, 7, bosses, None) == 46
    assert level_cap(segs, CHAMP, 8, bosses, None) == 58
    assert level_cap(segs, Rules(), 8, bosses, ()) == 49                      # per_boss: Sidney's
    assert level_cap(segs, Rules(), 8, bosses, None) is None                  # per_boss, no evidence: unknown (as before)
    ex = L.Extracted(REAL.parent)
    nb = L.next_boss(ex, NS(trainer_battles=(), badges=8), NS(badges=list(range(1, 9))), CHAMP)
    assert nb["cap"] == 58 and nb["boss"]["name"] == "Sidney"


# 3: every consumer -------------------------------------------------------------------------------------------------
def test_engine_cap_and_lookups_agree(env):
    eng = champ_engine(env)
    state = st(party=[lvmon(level=50)], badges=8)
    assert eng.cap(eng._badges(state)) == 58
    ex = L.Extracted(env[0])
    cap = L.level_cap(ex, eng.rules, 8, eng.ledger)
    out = {}
    L._put_cap(out, cap, eng.rules, state, ex)
    assert cap == 58 and out == {"level_cap": 58}
    assert champ_engine(env, "per_boss").cap(8) == 49                         # unchanged: Sidney's


def test_snapshot_and_team_marks_follow_the_champion_cap(env):
    eng = champ_engine(env)
    ex = L.Extracted(env[0])
    state = NS(**{**vars(st(party=[lvmon(level=50), lvmon(301, 59, "Big")], badges=8)), "money": 0})
    snap = snapshot_from(NS(**{**vars(state), "party": []}), NS(), None, {"bosses": _bosses()}, None, None,
                         rules=eng.rules, ledger=eng.ledger)
    assert snap["level_cap"] == 58 and snap["badges"] == 8
    t = L.team(ex, eng.ledger, state, eng.rules)
    assert t["level_cap"] == 58
    assert [p["standing"]["over_cap"] for p in t["party"]] == [False, True]   # Lv 50 fine, Lv 59 over
    assert all(p["standing"]["level_cap"] == 58 for p in t["party"])
    per = L.team(ex, eng.ledger, state, Rules())                              # default on the same data: Sidney's 49
    assert per["level_cap"] == 49 and [p["standing"]["over_cap"] for p in per["party"]] == [True, True]


def test_bench_and_unbench_at_the_champion_cap(env):
    eng = champ_engine(env, storage=pc_storage(box1=[lvmon(500, 50, "Boxed")]))
    # unbench of a Lv 50 is allowed at cap 58 (Sidney's 49 would have kept it benched)
    assert eng.check("unbench", {"box": 1, "box_slot": 1}, st(party=[mon(100, level=5)], badges=8)) is None
    tall = champ_engine(env, storage=pc_storage(box1=[lvmon(501, 59, "Tall")]))
    msg = tall.check("unbench", {"box": 1, "box_slot": 1}, st(party=[mon(100, level=5)], badges=8))
    assert msg and "58" in msg
    party = [mon(100, level=5), lvmon(300, 50, "Gale"), lvmon(301, 59, "Big"), lvmon(302, 45, "Mid")]
    bt = st(party=party, badges=8)
    assert "cap is 58" in eng.check("bench", {"slot": 2}, bt)                 # a Lv 50 is under the cap: no bench
    assert eng.check("bench", {"slot": 3}, bt) is None                        # a Lv 59 is over it
    e7 = champ_engine(env, badges=7)                                          # before the last badge: unchanged
    assert e7.cap(7) == 46 and "cap is 46" in e7.check("bench", {"slot": 4}, st(party=party, badges=7))
    assert e7.check("bench", {"slot": 2}, st(party=party, badges=7)) is None


def test_rare_candy_stops_at_the_champion_cap(env):
    eng = champ_engine(env)
    assert eng.check("use_item", {"item": "Rare Candy", "slot": 1}, st(party=[lvmon(level=57)], badges=8)) is None
    out = eng.check("use_item", {"item": "Rare Candy", "slot": 1}, st(party=[lvmon(level=58)], badges=8))
    assert out and "level cap 58" in out
    per = champ_engine(env, "per_boss")                                       # unchanged: Sidney's 49
    assert per.check("use_item", {"item": "Rare Candy", "slot": 1}, st(party=[lvmon(level=48)], badges=8)) is None
    assert "level cap 49" in per.check("use_item", {"item": "Rare Candy", "slot": 1}, st(party=[lvmon(level=49)], badges=8))


def test_exp_candy_stops_at_the_champion_cap(env):
    ext, _ = env
    (ext / "items.json").write_text(json.dumps({str(k): v for k, v in ITEMS.items()}))
    (ext.parent / "profile.json").write_text(json.dumps({"mechanics": {"exp_candy": {"values": CANDY_TABLE}}}))
    sp = _species()
    sp["1"]["growth_rate"] = "medium_fast"
    (ext / "species.json").write_text(json.dumps(sp))
    eng = champ_engine(env)
    m = lvmon(level=57, exp=59 ** 3 - 1 - 150)          # 150 exp short of the last exp of Lv 58 (the cap level)
    assert eng.check("use_item", {"item": "Exp. Candy S", "slot": 1}, st(party=[m], badges=8)).startswith("rule_blocked")
    assert eng.check("use_item", {"item": "Exp. Candy XS", "slot": 1}, st(party=[m], badges=8)) is None   # XS is 100 exp


def test_grind_stop_level_is_the_champion_cap(env, monkeypatch):
    from pipeline import mcp_server
    eng = champ_engine(env)
    monkeypatch.setitem(mcp_server._ctx, "recorder", NS(engine=eng))
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, None))
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: st(party=PARTY, badges=8))
    assert mcp_server._level_cap_now() == 58
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: st(party=PARTY, badges=7))   # a lower read stays lower
    assert mcp_server._level_cap_now() == 46


def test_preview_exp_over_cap_is_named_against_the_champion_cap(env):
    _, b = _seaglass_catch(env, 0)
    shutil.copy(FIX, env[0] / "bosses.json")
    eng = make_engine(env, level_cap={"league": "champion"})
    for n in range(1, 9):
        eng.ledger.apply({"id": f"b{n}", "type": "badge", "data": {"badge": n}})
    eng.exp_share_reader = lambda: {"have": True, "on": False, "kind": "party"}
    eng.bag_reader = lambda: {}
    eng.ledger.battle_kind = "wild"
    top = lvmon(1, 58, "Capped", exp=59 ** 3 - 5)       # Lv 58 (medium fast), 5 exp short of Lv 59: a Lv 8 foe's KO passes the cap
    top.held_item, top.ot_id, top.friendship = 0, 7, 70
    b.party, b.badges = [top], list(range(1, 9))
    note = eng.exp_cap_note(b, battlers=[1])
    assert note and note["members"][0]["cap"] == 58 and eng.cap(8) == 58


# 4: robustness: a segment after the Champion ----------------------------------------------------------------------
def _with_post_game():
    d = copy.deepcopy(_bosses())
    d["segments"].append({"id": "post-game", "index": 13, "kind": "post_game", "cap": 100, "cap_source": "computed",
                          "boss": None})
    return d


@pytest.mark.xfail(strict=True, reason="level_cap takes segments[-1] as the Champion; a later segment lifts the cap")
def test_the_league_cap_is_the_segment_of_kind_champion_not_the_last():
    segs = _with_post_game()["segments"]
    assert level_cap(segs, CHAMP, 8, None, None) == 58


def test_segments_without_kind_use_the_last_as_the_champion():
    segs = [{"cap": 10}, {"cap": 20}, {"cap": 30}]       # no kind anywhere: every segment is a badge: unchanged
    assert level_cap(segs, CHAMP, 3, None, None) == 30 and level_cap(segs, CHAMP, 2, None, None) == 30


# 5: values, template, text -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("bad", ["", None, "Champion", "elite_four", True, 1, [], "per-boss"])
def test_invalid_league_values_raise(bad):
    with pytest.raises(ValueError, match="level_cap.league"):
        Rules.from_dict({"level_cap": {"league": bad}})


def test_template_default_is_per_boss():
    import yaml
    t = yaml.safe_load((Path(__file__).parent.parent / "pipeline" / "rom" / "templates" / "rules.yaml").read_text())
    assert t["level_cap"]["league"] == "per_boss"
    assert Rules.from_dict(t).league_cap == "per_boss"


def test_rules_text_is_truthful_for_both_values():
    per = " ".join(rules_briefing({"level_cap": {"source": "next_gym_leader_highest", "league": "per_boss"}}))
    assert "Elite Four's and the Champion's" in per and "whole league" not in per
    champ = " ".join(rules_briefing({"level_cap": {"source": "next_gym_leader_highest", "league": "champion"}}))
    assert "Champion's highest for the whole league, from the last badge" in champ
    assert "Elite Four's and the Champion's" not in champ
    other = " ".join(rules_briefing({"level_cap": {"source": "custom", "league": "champion"}}))
    assert "custom" in other and "Champion's highest" in other
    off = " ".join(rules_briefing({"level_cap": {"enabled": False, "league": "champion"}}))
    assert "whole league" not in off and "Champion's highest" not in off
