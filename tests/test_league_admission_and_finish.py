"""League admission and the run's terminal Champion result through rules and the event log."""
import json

import pytest

from pipeline.nuzlocke import lookups
from pipeline.run.events import EventLog
from tests.test_league_cap_consumers import champ_engine, lvmon
from tests.test_nuzlocke_engine import Sink, env, st  # noqa: F401

LEAGUE = (
    (261, "ELITE FOUR SIDNEY"), (262, "ELITE FOUR PHOEBE"), (263, "ELITE FOUR GLACIA"),
    (264, "ELITE FOUR DRAKE"), (335, "CHAMPION WALLACE"),
)


def first_fight(party, *, late=False, trainer=None, trainer_id=261):
    return {"id": "start", "type": "battle_start", "data": {
        "kind": "trainer", "trainer": trainer, "trainer_id": trainer_id, "late": late,
        "opponent": [{"species": 262, "level": 46}],
        "party": [{"species": m.species, "level": m.level} if hasattr(m, "species") else m for m in party],
    }}


def append_battle(log, trainer_id, name, outcome="won"):
    log.append("battle_start", {"kind": "trainer", "trainer_id": trainer_id, "trainer": name})
    return log.append("battle_end", {"outcome": outcome})


@pytest.mark.parametrize("tool,args", [
    ("interact", {}), ("advance_dialog", {}), ("press_buttons", {"seq": [{"keys": ["A"]}]}),
    ("battle_turn", {"action": {"move": 0}}),
    ("walk_to", {"x": 6, "y": 5}), ("find_encounter", {"purpose": "grind"}), ("grind", {"move": 0}),
])
def test_league_room_blocks_an_over_cap_non_lead_before_input(env, tool, args):
    eng = champ_engine(env)
    party = [lvmon(100, 58, "Lead"), lvmon(101, 59, "TooTall")]
    room = st("battle" if tool == "battle_turn" else "overworld", map_=(16, 0), party=party, badges=8)
    assert (reason := eng.check(tool, args, room)) and reason.startswith("rule_blocked:")
    assert "TooTall" in reason and "58" in reason
    # A different map remains playable at the same badge count.
    room.mode, room.map_num = "overworld", 7
    assert eng.check("interact", {}, room) is None


def test_league_room_can_be_left_to_correct_the_party(env):
    eng = champ_engine(env)
    room = st(map_=(16, 0), party=[lvmon(level=59)], badges=8)
    assert eng.check("travel_to", {"target": "pokemon_center"}, room) is None
    assert eng.check("press_buttons", {"seq": [{"keys": ["B"]}]}, room) is None
    assert eng.check("press_buttons", {"seq": [{"keys": ["B", "Up"]}]}, room).startswith("rule_blocked:")
    room.mode = "dialogue"
    assert eng.check("press_buttons", {"seq": [{"keys": ["B"]}]}, room).startswith("rule_blocked:")


@pytest.mark.parametrize("level", [58, 59])
def test_adopted_save_must_confirm_badges_before_league_entry(env, level):
    eng = champ_engine(env, badges=0)
    party = [lvmon(level=level)]
    room = st(map_=(16, 0), party=party, badges=8)
    assert eng.check("interact", {}, room).startswith("rule_check_failed:")
    assert eng.ledger.badges == 0

    # A mismatched second read cannot confirm the first read of all badges.
    cancel = {"seq": [{"keys": ["B"]}]}
    stale = st(map_=(16, 0), party=party, badges=0)
    sink = Sink()
    assert eng.check("press_buttons", cancel, room) is None
    eng.after("press_buttons", cancel, {}, room, stale, [], sink)
    assert not sink.of("badge") and eng.ledger.badges == 0

    eng.after("press_buttons", cancel, {}, room, room, [], sink)
    assert eng.ledger.badges == 8
    if level > 58:
        assert eng.check("interact", {}, room).startswith("rule_blocked:")
    else:
        assert eng.check("interact", {}, room) is None
        in_battle = st("battle", map_=(16, 0), party=party, badges=8)
        eng.after("interact", {}, {}, room, in_battle, [first_fight(party)], sink)
        assert eng.cap(8) is None


def test_a_lead_species_without_confirmed_identity_cannot_lift_the_cap(env):
    eng = champ_engine(env)
    party = [lvmon(level=58)]
    eng.ledger.apply(first_fight(party, trainer_id=None))
    assert eng.cap(8) == 58


def test_exact_first_boss_identity_with_a_legal_entry_allows_in_league_growth(env):
    eng = champ_engine(env)
    at_entry = [lvmon(level=58)]
    in_battle = st("battle", map_=(16, 0), party=[lvmon(level=59)], badges=8)
    result = eng.after("interact", {}, {}, st(party=at_entry, badges=8), in_battle, [first_fight(at_entry)], Sink())
    assert result["cap"] is None and result["over_cap"] == []
    assert eng.check("battle_turn", {"action": {"move": 0}}, in_battle) is None


def test_first_turn_rechecks_the_logged_entry_even_without_a_league_map_read(env):
    eng = champ_engine(env)
    party = [lvmon(100, 58, "Lead"), lvmon(101, 59, "TooTall")]
    eng.ledger.apply(first_fight(party, trainer="ELITE FOUR SIDNEY", trainer_id=None))
    battle = st("battle", party=[lvmon(level=58)], badges=8)
    assert eng.cap(8) == 58
    assert eng.check("battle_turn", {"action": {"move": 0}}, battle).startswith("rule_blocked:")


@pytest.mark.parametrize("late,party", [(True, [lvmon(level=58)]), (False, []), (False, [{"unread": True}])])
def test_unverified_start_party_never_lifts_the_league_cap(env, late, party):
    eng = champ_engine(env)
    eng.ledger.apply(first_fight(party, late=late, trainer="ELITE FOUR SIDNEY"))
    assert eng.cap(8) == 58


def test_confirmed_league_victory_marks_run_won_on_live_battle_end_and_refold(env):
    eng = champ_engine(env)
    log = EventLog(env[1] / "events.jsonl")
    log.append("badge", {"badge": 8})
    for tid, name in LEAGUE[:-1]:
        append_battle(log, tid, name)
    eng.reload()
    assert lookups.next_boss(lookups.Extracted(env[0]), eng.ledger)["boss"]["name"] == "Wallace"
    log.append("battle_start", {"kind": "trainer", "trainer_id": 335})
    last_end = log.append("battle_end", {"outcome": "won"})
    # Feed the last call's recorder events through the same engine used during live play.
    finished = st(party=[lvmon()], badges=8)
    emit = lambda kind, data, **kwargs: log.append(kind, data, source="rules")  # noqa: E731
    eng.after("battle_turn", {}, {}, finished, finished, log.tail(2), emit)
    assert json.loads((env[1] / "run.json").read_text())["status"] == "won"
    assert (end := log.tail(1)[0])["type"] == "run_end"
    assert end["data"]["status"] == "won" and end["data"]["battle_end"] == last_end
    eng.reload()
    eng.judge_tail(finished, emit)
    assert len([e for e in log.since(None) if e["type"] == "run_end"]) == 1
    result = lookups.next_boss(lookups.Extracted(env[0]), eng.ledger, st())
    assert result["status"] == "won" and result["completed"] is True and "boss" not in result
    assert "won" in eng.check("battle_turn", {}, finished)


def test_legacy_victory_reconciles_after_restart_without_duplicate_run_end(env):
    eng = champ_engine(env, league="per_boss")
    log = EventLog(env[1] / "events.jsonl")
    log.append("badge", {"badge": 8})
    for _, name in LEAGUE:
        append_battle(log, None, name)
    eng.reload()
    assert lookups.next_boss(lookups.Extracted(env[0]), eng.ledger)["completed"] is True
    emit = lambda kind, data, **kwargs: log.append(kind, data, source="rules")  # noqa: E731
    eng.judge_tail(None, emit)
    recorded = log.tail(1)[0]
    assert recorded["type"] == "run_end" and recorded["data"]["status"] == "won"
    # A crash after appending run_end but before updating run.json leaves only the metadata stale.
    (env[1] / "run.json").write_text(json.dumps({"status": "active", "ended": None}))
    eng.reload()
    eng.judge_tail(None, emit)
    assert log.tail(1) == [recorded]
    assert json.loads((env[1] / "run.json").read_text())["status"] == "won"


@pytest.mark.parametrize("disruption", ["unread champion", "loss", "out of order", "wrong trainer id"])
def test_partial_or_unconfirmed_league_does_not_finish_the_run(env, disruption):
    eng = champ_engine(env)
    log = EventLog(env[1] / "events.jsonl")
    log.append("badge", {"badge": 8})
    fights = list(LEAGUE)
    if disruption == "out of order":
        fights[0], fights[1] = fights[1], fights[0]
    for tid, name in fights[:-1]:
        append_battle(log, tid, name)
    if disruption == "loss":
        append_battle(log, 335, "CHAMPION WALLACE", "lost")
    else:
        tid, name = {"unread champion": (None, None), "wrong trainer id": (25, "CHAMPION WALLACE")}.get(
            disruption, fights[-1])
        append_battle(log, tid, name)
    eng.reload()
    assert not lookups.next_boss(lookups.Extracted(env[0]), eng.ledger).get("completed")


@pytest.mark.parametrize("status", ["lost", "abandoned"])
def test_terminal_run_metadata_prevents_legacy_victory_backfill(env, status):
    eng = champ_engine(env)
    log = EventLog(env[1] / "events.jsonl")
    log.append("badge", {"badge": 8})
    for tid, name in LEAGUE:
        append_battle(log, tid, name)
    metadata = {"status": status, "ended": "2026-12-04T12:00:00"}
    (env[1] / "run.json").write_text(json.dumps(metadata))
    eng.reload()
    sink = Sink()
    eng.judge_tail(None, sink)
    assert not sink.of("run_end")
    assert json.loads((env[1] / "run.json").read_text()) == metadata
    assert not lookups.next_boss(lookups.Extracted(env[0]), eng.ledger).get("completed")


def test_first_fight_on_a_shared_map_needs_identity_before_a_refusal(env):
    (env[0] / "trainers.json").write_text(json.dumps([{"id": 261, "maps": ["16.0"]}, {"id": 72, "maps": ["16.0"]}]))
    eng = champ_engine(env)
    party = [lvmon(level=59)]
    state = st(map_=(16, 0), party=party, badges=8)
    assert eng.check("interact", {}, state) is None
    eng.ledger.apply(first_fight(party))
    state.mode = "battle"
    assert eng.check("battle_turn", {"action": {"move": 0}}, state).startswith("rule_blocked:")
