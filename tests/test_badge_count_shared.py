"""A13: the look-ups, state.json and the engine show and enforce one level cap: the guarded badge count (D-133)."""
import json
from types import SimpleNamespace as NS

from pipeline.nuzlocke import lookups
from pipeline.nuzlocke.rules import badge_count
from pipeline.run.state import snapshot_from
from tests.test_nuzlocke_engine import PARTY, Sink, env, make_engine, st  # noqa: F401


def lv20():
    return NS(personality=7, species=1, level=20, hp=20, max_hp=20, nickname="Gale", shiny=False, is_egg=False,
              status=0, nature=0, ability_slot=0, held_item=0, moves=[], pp=[], pp_bonuses=[], exp=0,
              stats=None, ivs=None, evs=None)


def test_a_false_high_read_shows_the_cap_the_engine_enforces(env):
    eng, s = make_engine(env), Sink()
    eng.after("walk_to", {}, {}, st(party=PARTY, badges=1), st(party=PARTY, badges=1), [], s)
    assert eng.ledger.badges == 1
    bad = st(party=[lv20()], badges=8)                  # a stale pointer: 0xFF bytes read as every badge
    enforced = eng.cap(eng._badges(bad))
    assert enforced == 19 and "level cap 19" in eng.check("use_item", {"item": "Rare Candy", "slot": 1}, bad)

    ext, _ = env
    bosses = json.loads((ext / "bosses.json").read_text())
    ex = NS(segments=bosses["segments"], bosses=[], species={}, items={}, areas={})
    assert lookups.next_boss(ex, eng.ledger, bad, eng.rules)["cap"] == enforced
    team = lookups.team(ex, eng.ledger, bad, eng.rules)
    assert team["level_cap"] == team["party"][0]["standing"]["level_cap"] == enforced
    assert team["party"][0]["standing"]["over_cap"] is True
    snap = snapshot_from(NS(**{**vars(bad), "party": []}), NS(), None, {"bosses": bosses}, None, None, rules=eng.rules, ledger=eng.ledger)
    assert snap["level_cap"] == enforced and snap["badges"] == 1


def test_badge_count_without_a_ledger_or_a_state():
    assert badge_count(NS(badges=[1, 2, 3])) == 3        # no run yet: the read as is
    assert badge_count(NS(badges=None), NS(badges=2)) is None   # unreadable: no guess from the ledger
    assert badge_count(None, NS(badges=2)) == 2          # no emulator: the ledger's count
    assert badge_count(None) is None
