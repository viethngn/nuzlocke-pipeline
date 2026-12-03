"""Past the last badge the segment (cap, next boss) moves by the run's won league battles. Fixture: the segments and
segment bosses of seaglass's bosses.json (teams cut to one Pokémon)."""
import json
import shutil
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from pipeline.nuzlocke import lookups as L
from pipeline.nuzlocke.engine import RulesEngine
from pipeline.nuzlocke.ledger import RunLedger
from pipeline.nuzlocke.rules import Rules, level_cap, load_rules, segment_index

FIX = Path(__file__).parent / "fixtures" / "bosses_seaglass_league.json"


@pytest.fixture
def ex(tmp_path):
    shutil.copy(FIX, tmp_path / "bosses.json")
    return L.Extracted(tmp_path)


def led_with(*battles):
    """battles: (trainer text, outcome[, lead species]) of trainer battles fought with 8 badges."""
    led = RunLedger()
    led.apply({"type": "badge", "data": {"badge": 8}})
    for t, o, *lead in battles:
        opp = [{"species": lead[0], "level": 40}] if lead else []
        led.apply({"type": "battle_start", "data": {"kind": "trainer", "opponent": opp, **({"trainer": t} if t else {})}})
        led.apply({"type": "battle_end", "data": {"outcome": o}})
    return led


def test_segment_moves_through_the_league_by_won_battles(ex):
    segs, bosses = ex.segments, ex.bosses
    cap = lambda led: level_cap(segs, Rules(), 8, bosses, led.trainer_battles)  # noqa: E731
    assert level_cap(segs, Rules(), 7, bosses, None) == 46          # below the last badge: no evidence needed
    assert cap(led_with()) == 49
    assert cap(led_with(("ELITE FOUR SIDNEY", "won"))) == 51
    four = [("ELITE FOUR SIDNEY", "won"), ("ELITE FOUR PHOEBE", "won"), ("ELITE FOUR GLACIA", "won"),
            ("ELITE FOUR DRAKE", "won")]
    assert cap(led_with(*four)) == 58
    assert cap(led_with(*four, ("CHAMPION WALLACE", "won"))) == 58
    # a loss sends the run back to Sidney
    assert cap(led_with(("ELITE FOUR SIDNEY", "won"), ("ELITE FOUR PHOEBE", "lost"))) == 49
    # a trainer battle at 8 badges whose name was not read, or whose outcome is unknown: unknown, not Sidney
    assert cap(led_with((None, "won"))) is None
    assert cap(led_with(("ELITE FOUR SIDNEY", "unknown"))) is None
    assert cap(led_with(("ELITE FOUR SIDNEY", "won"), ("ELITE FOUR PHOEBE", "won"), (None, "won"))) is None
    # no run evidence at all past the last badge: unknown
    assert segment_index(segs, 8, bosses, None) is None
    # the badge count still rules below the last badge, and a wild battle never counts
    led = led_with()
    led.apply({"type": "battle_start", "data": {"kind": "wild"}})
    led.apply({"type": "battle_end", "data": {"outcome": "won"}})
    assert cap(led) == 49


def test_next_boss_in_the_league(ex):
    out = L.next_boss(ex, led_with(("ELITE FOUR SIDNEY", "won")), NS(badges=list(range(1, 9))), Rules())
    assert out["segment"] == "elite-four-2" and out["boss"]["name"] == "Phoebe" and out["cap"] == 51
    unsure = L.next_boss(ex, led_with((None, "won")), NS(badges=list(range(1, 9))), Rules())
    assert unsure["segment"] is None and unsure["cap"] is None and "boss" not in unsure and "segment" in unsure["unknown"]
    off = L.next_boss(ex, led_with(), NS(badges=[1]), Rules(level_cap_enabled=False))
    assert off["segment"] == "badge-2" and off["cap"] is None


def test_next_boss_with_unreadable_badges_says_unknown(ex):
    out = L.next_boss(ex, led_with(), NS(badges=None), Rules())
    assert out["badges"] is None and out["cap"] is None and "badges" in out["unknown"] and "boss" not in out
    assert L.next_boss(ex)["assumed_badges"] == 0          # no run and no emulator: the documented 0-badge guess


def test_engine_cap_follows_the_log(tmp_path):
    ext = tmp_path / "ext"
    ext.mkdir()
    shutil.copy(FIX, ext / "bosses.json")
    run = tmp_path / "run"
    run.mkdir()
    evs = [{"id": "e1", "type": "badge", "data": {"badge": 8}},
           {"id": "e2", "type": "battle_start", "data": {"kind": "trainer", "trainer": "ELITE FOUR SIDNEY"}},
           {"id": "e3", "type": "battle_end", "data": {"outcome": "won"}}]
    (run / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in evs))
    eng = RulesEngine(run, load_rules(run), ext)
    assert eng.cap(8) == 51


def test_only_battles_that_may_be_a_league_boss_block_the_segment(ex):
    """An unnamed or unfinished trainer battle blocks the segment only when it may have been an unbeaten league boss
    (its name, or its lead species with no name); any other trainer battle changes nothing."""
    segs, bosses = ex.segments, ex.bosses
    cap = lambda led: level_cap(segs, Rules(), 8, bosses, led.trainer_battles)  # noqa: E731
    assert cap(led_with((None, "won", 999))) == 49                          # a Victory Road trainer, name unread
    assert cap(led_with(("COOLTRAINER ALBERT", "unknown"))) == 49           # named, not a boss, outcome unknown
    assert cap(led_with((None, "unknown", 262))) is None                    # Sidney's lead: may have been Sidney
    assert cap(led_with(("ELITE FOUR SIDNEY", "won"), (None, "unknown", 262))) == 51   # Sidney is beaten already
    assert cap(led_with(("ELITE FOUR SIDNEY", "won"), (None, "won", 356))) is None     # may have been Phoebe
    assert cap(led_with((None, "won"))) is None                             # no name and no team: may be anyone


def test_a_league_boss_named_after_the_start_moves_the_segment(ex):
    """battle_info (the intro text read in a later turn) names the open battle: its win counts as that boss."""
    segs, bosses = ex.segments, ex.bosses
    led = led_with()
    led.apply({"id": "e1", "type": "battle_start", "data": {"kind": "trainer", "opponent": []}})
    led.apply({"type": "battle_info", "data": {"battle_start": "e1", "trainer": "ELITE FOUR SIDNEY",
                                               "trainer_basis": "text"}})
    led.apply({"type": "battle_end", "data": {"outcome": "won"}})
    assert led.last_battle["trainer"] == "ELITE FOUR SIDNEY" and led.battle_starts == 1
    assert level_cap(segs, Rules(), 8, bosses, led.trainer_battles) == 51
    # a name built from the trainer data ("<class> <name>") is matched the same way
    assert level_cap(segs, Rules(), 8, bosses, led_with(("Elite Four Sidney", "won")).trainer_battles) == 51


CHAMP = Rules(league_cap="champion")


def test_league_cap_champion_is_one_cap_from_the_last_badge(ex):
    """D-338: level_cap.league "champion": past the last badge, the Champion's cap whatever the league battles."""
    segs, bosses = ex.segments, ex.bosses
    cap = lambda led: level_cap(segs, CHAMP, 8, bosses, led.trainer_battles)  # noqa: E731
    assert level_cap(segs, CHAMP, 7, bosses, None) == 46                    # before the last badge: the gym cap
    assert level_cap(segs, CHAMP, 8, bosses, None) == 58                    # no run evidence needed
    for battles in [(), (("ELITE FOUR SIDNEY", "won"),), ((None, "won"),), (("ELITE FOUR SIDNEY", "unknown"),),
                    (("ELITE FOUR SIDNEY", "won"), ("ELITE FOUR PHOEBE", "lost"))]:
        assert cap(led_with(*battles)) == 58
    assert level_cap(segs, Rules(league_cap="champion", level_cap_enabled=False), 8, bosses, None) is None


def test_league_cap_champion_agrees_across_engine_lookups_and_next_boss(ex, tmp_path):
    led = led_with()
    out = L.next_boss(ex, led, NS(badges=list(range(1, 9))), CHAMP)
    assert out["boss"]["name"] == "Sidney" and out["cap"] == 58
    unsure = L.next_boss(ex, led_with((None, "won")), NS(badges=list(range(1, 9))), CHAMP)
    assert unsure["segment"] is None and unsure["cap"] == 58 and unsure["unknown"] == ["segment"]
    assert L.level_cap(ex, CHAMP, 8, led) == 58
    run = tmp_path / "run"
    run.mkdir()
    (run / "rules.yaml").write_text("level_cap:\n  league: champion\n")
    (run / "events.jsonl").write_text(json.dumps({"id": "e1", "type": "badge", "data": {"badge": 8}}) + "\n")
    assert RulesEngine(run, load_rules(run), ex.dir).cap(8) == 58


def test_league_cap_champion_clears_an_over_cap_mark(ex):
    mon = NS(personality=7, species=1, level=50, hp=20, max_hp=20, nickname="Gale", shiny=False, is_egg=False,
             status=0, nature=0, ability_slot=0, held_item=0, moves=[], pp=[], pp_bonuses=[], exp=0,
             stats=None, ivs=None, evs=None)
    state = NS(badges=list(range(1, 9)), party=[mon])
    assert L.team(ex, led_with(), state, Rules())["party"][0]["standing"]["over_cap"] is True     # Sidney's 49
    st = L.team(ex, led_with(), state, CHAMP)["party"][0]["standing"]
    assert st["over_cap"] is False and st["level_cap"] == 58


def test_league_cap_rejects_other_values():
    from pipeline.guide import rules_briefing
    assert any("Champion's highest for the whole league" in s
               for s in rules_briefing({"level_cap": {"league": "champion"}}))
    assert not any("whole league" in s for s in rules_briefing({}))
    assert Rules.from_dict({}).league_cap == "per_boss"
    with pytest.raises(ValueError, match="level_cap.league"):
        Rules.from_dict({"level_cap": {"league": "elite_four"}})
