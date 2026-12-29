"""A13: the look-ups, state.json and the engine show and enforce one level cap: the guarded badge count (D-133)."""
import json
from types import SimpleNamespace as NS

import pytest

from pipeline.nuzlocke import lookups
from pipeline.nuzlocke.ledger import RunLedger
from pipeline.nuzlocke.rules import badge_count
from pipeline.run.events import EventLog
from pipeline.run.recap import recap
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


def small_ex(env):
    ext, _ = env
    return NS(segments=json.loads((ext / "bosses.json").read_text())["segments"], bosses=[], species={}, items={},
              areas={})


def shown(env, eng, state):
    """(badges, cap) as next_boss, team and recap say them; the three must agree."""
    ex = small_ex(env)
    nb = lookups.next_boss(ex, eng.ledger, state, eng.rules)
    team = lookups.team(ex, eng.ledger, state, eng.rules)
    _, run = env
    EventLog(run / "events.jsonl").open()
    back = recap(run, ex, eng.ledger, state=state)
    assert team["level_cap"] == back["level_cap"] == nb["cap"] and back["badges"] == nb["badges"]
    assert ("badges_note" in back) == (nb["badges"] is None and bool(getattr(state, "badges", None)))
    if nb["cap"] is None:
        assert "level_cap" in team["unknown"] and "over_cap" not in team["party"][0].get("standing", {})
    return nb["badges"], nb["cap"]


def act(eng, before, after):
    sink = Sink()
    eng.after("walk_to", {}, {}, before, after, [], sink)
    return [d["badge"] for _, d, *_ in sink.of("badge")]


def at(badges):
    return st(party=[lv20()], badges=badges)


def test_a_new_game_has_0_badges_and_the_first_cap(env):
    eng = make_engine(env)
    assert shown(env, eng, at(0)) == (0, 15)
    assert act(eng, at(0), at(0)) == [] and shown(env, eng, at(0)) == (0, 15)


@pytest.mark.parametrize("n, cap", [(1, 19), (2, 24)])
def test_a_run_from_a_save_is_unknown_until_its_first_action(env, n, cap):
    eng = make_engine(env)
    assert shown(env, eng, at(n)) == (None, None)
    nb = lookups.next_boss(small_ex(env), eng.ledger, at(n), eng.rules)
    assert "not recorded yet" in nb["error"] and {"badges", "segment", "cap"} == set(nb["unknown"])
    assert act(eng, at(n), at(n)) == list(range(1, n + 1))
    assert shown(env, eng, at(n)) == (n, cap)


def test_a_resumed_run_shows_its_logged_count_at_once(env):
    eng = make_engine(env)
    act(eng, at(1), at(1))
    resumed = make_engine(env)
    resumed.ledger.apply({"id": "e1", "type": "badge", "data": {"badge": 1}})
    assert shown(env, resumed, at(1)) == (1, 19)
    assert shown(env, resumed, at(2)) == (1, 19)       # a rise not yet logged stays the logged count (D-133)


def test_a_badge_won_in_an_action_is_never_shown_as_unknown(env):
    eng = make_engine(env)
    assert shown(env, eng, at(0)) == (0, 15)
    assert act(eng, at(0), at(1)) == [1]               # logged by the same call that first reads it
    assert shown(env, eng, at(1)) == (1, 19)


def test_a_wild_read_with_no_badge_logged_is_neither_believed_nor_called_0(env):
    eng = make_engine(env)
    act(eng, at(0), at(0))
    assert act(eng, at(0), at(8)) == [] and eng.ledger.badges == 0
    assert shown(env, eng, at(8)) == (None, None)
    assert eng.state_cap(at(8)) == 15                  # the rules still enforce the first cap
    assert shown(env, eng, at(0)) == (0, 15)


def test_unread_badges_are_said_to_be_unreadable(env):
    eng, ex = make_engine(env), small_ex(env)
    blind = NS(**{**vars(at(0)), "badges": None})
    nb = lookups.next_boss(ex, eng.ledger, blind, eng.rules)
    assert (nb["badges"], nb["cap"]) == (None, None) and "cannot be read" in nb["error"]
    team = lookups.team(ex, eng.ledger, blind, eng.rules)
    assert team["level_cap"] is None and "level_cap" in team["unknown"]


def test_no_lookup_breaks_or_states_a_cap_while_the_count_is_unconfirmed():
    """Heart & Soul's own data: flags read, one badge in the game, none in the log."""
    from tests.test_boss_teams import CHAMP, HNS, rom_dir, state
    ex = lookups.Extracted(rom_dir(HNS) / "extracted")
    led, s = RunLedger(families=ex.families(None)), state([1], party=[lv20()])
    s.flag = lambda n: bool(s.flags[n // 8] >> (n % 8) & 1)
    for aid in ex.areas:
        assert "error" not in lookups.area_info(ex, led, s, CHAMP, area=aid), aid
    outs = [lookups.species_info(ex, led, s, CHAMP, name=next(iter(ex.species.values()))["name"]),
            *(lookups.boss_info(ex, led, s, CHAMP, name_or_id=n) for n in sorted({b["name"] for b in ex.bosses}))]
    for out in outs:
        assert out["level_cap"] is None and "level_cap" in out["unknown"]
    assert lookups.next_boss(ex, led, s, CHAMP)["cap"] is None
    block = snapshot_from(NS(**{**vars(s), "party": [], "money": 0}), NS(), None, {}, None, None, rules=CHAMP, ledger=led)
    assert block["badges"] == 0 and block["badge_numbers"] == [1]      # state.json (overlay) keeps the guarded count
