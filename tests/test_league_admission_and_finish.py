"""League admission and the run's terminal Champion result through rules and the event log."""
import json

import pytest

from pipeline.nuzlocke import lookups
from pipeline.run.events import EventLog
from tests.test_league_cap_consumers import champ_engine, lvmon
from tests.test_nuzlocke_engine import Sink, env, make_engine, st  # noqa: F401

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


def entry_warning(eng, state, tool="walk_to"):
    out = eng.after(tool, {}, {}, state, state, [], Sink())
    return next((w for w in out["warnings"] if w.startswith("LEAGUE ENTRY")), None)


@pytest.mark.parametrize("tool,args", [
    ("interact", {}), ("press_buttons", {"seq": [{"keys": ["A"]}]}),
    ("walk_to", {"x": 6, "y": 5}), ("find_encounter", {"purpose": "grind"}), ("grind", {"move": 0}),
])
def test_league_room_warns_of_an_over_cap_non_lead_and_never_refuses(env, tool, args):
    eng = champ_engine(env)
    party = [lvmon(100, 58, "Lead"), lvmon(101, 59, "TooTall")]
    room = st(map_=(16, 0), party=party, badges=8)
    assert eng.check(tool, args, room) is None
    assert (why := entry_warning(eng, room, tool)) and "TooTall" in why and "58" in why and "Lead" not in why
    room.map_num = 7                                # another map: no warning
    assert entry_warning(eng, room) is None
    room.mode, room.map_num = "dialogue", 0         # only the overworld before the battle warns
    assert entry_warning(eng, room) is None


@pytest.mark.parametrize("level", [58, 59])
def test_adopted_save_warns_only_once_badges_are_confirmed(env, level):
    eng = champ_engine(env, badges=0)
    party = [lvmon(level=level)]
    room = st(map_=(16, 0), party=party, badges=8)
    assert eng.check("interact", {}, room) is None
    stale = st(map_=(16, 0), party=party, badges=0)
    sink = Sink()
    eng.after("walk_to", {}, {}, room, stale, [], sink)
    assert not sink.of("badge") and eng.ledger.badges == 0
    eng.after("walk_to", {}, {}, room, room, [], sink)
    assert eng.ledger.badges == 8
    assert (entry_warning(eng, room) is not None) == (level > 58)
    in_battle = st("battle", map_=(16, 0), party=party, badges=8)
    eng.after("interact", {}, {}, room, in_battle, [first_fight(party)], sink)
    assert eng.cap(8) is None and entry_warning(eng, room) is None


def test_a_league_lead_without_a_name_lifts_the_cap_unverified(env):
    eng = champ_engine(env)
    party = [lvmon(level=58)]
    eng.ledger.apply(first_fight(party, trainer_id=None))
    assert eng.cap(8) is None


@pytest.mark.parametrize("trainer_id,trainer,lifts", [
    (25, None, False), (25, "ELITE FOUR SIDNEY", True), (None, None, True),
])
def test_a_known_other_trainer_id_blocks_the_lead_fallback(env, trainer_id, trainer, lifts):
    eng = champ_engine(env)
    eng.ledger.apply(first_fight([lvmon(level=58)], trainer_id=trainer_id, trainer=trainer))
    assert (eng.cap(8) is None) == lifts


def test_exact_first_boss_identity_with_a_legal_entry_allows_in_league_growth(env):
    eng = champ_engine(env)
    at_entry = [lvmon(level=58)]
    in_battle = st("battle", map_=(16, 0), party=[lvmon(level=59)], badges=8)
    result = eng.after("interact", {}, {}, st(party=at_entry, badges=8), in_battle, [first_fight(at_entry)], Sink())
    assert result["cap"] is None and result["over_cap"] == []
    assert eng.check("battle_turn", {"action": {"move": 0}}, in_battle) is None


def test_an_open_league_battle_with_an_over_cap_entry_is_never_refused(env):
    eng = champ_engine(env)
    party = [lvmon(100, 58, "Lead"), lvmon(101, 59, "TooTall")]
    eng.ledger.apply(first_fight(party, trainer="ELITE FOUR SIDNEY", trainer_id=None))
    battle = st("battle", party=[lvmon(level=58)], badges=8)
    assert eng.cap(8) is None
    assert eng.check("battle_turn", {"action": {"move": 0}}, battle) is None


@pytest.mark.parametrize("late,party", [(True, [lvmon(level=58)]), (False, []), (False, [{"unread": True}])])
def test_unverified_start_party_still_lifts_the_league_cap(env, late, party):
    eng = champ_engine(env)
    eng.ledger.apply(first_fight(party, late=late, trainer="ELITE FOUR SIDNEY"))
    assert eng.cap(8) is None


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
    assert eng.check("battle_turn", {}, finished) is None      # a win locks nothing: post-game play goes on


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


@pytest.mark.parametrize("disruption", ["unread champion", "loss", "missing elite four", "other trainer"])
def test_partial_or_unconfirmed_league_does_not_finish_the_run(env, disruption):
    eng = champ_engine(env)
    log = EventLog(env[1] / "events.jsonl")
    log.append("badge", {"badge": 8})
    fights = list(LEAGUE)
    if disruption == "missing elite four":
        fights[1] = (72, "COOLTRAINER ALBERT")
    for tid, name in fights[:-1]:
        append_battle(log, tid, name)
    if disruption == "loss":
        append_battle(log, 335, "CHAMPION WALLACE", "lost")
    else:
        tid, name = {"unread champion": (None, None), "other trainer": (25, "COOLTRAINER ALBERT")}.get(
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


def test_first_fight_on_a_shared_map_is_never_refused(env):
    (env[0] / "trainers.json").write_text(json.dumps([{"id": 261, "maps": ["16.0"]}, {"id": 72, "maps": ["16.0"]}]))
    eng = champ_engine(env)
    party = [lvmon(level=59)]
    state = st(map_=(16, 0), party=party, badges=8)
    assert eng.check("interact", {}, state) is None
    eng.ledger.apply(first_fight(party))
    state.mode = "battle"
    assert eng.check("battle_turn", {"action": {"move": 0}}, state) is None


# -- gaps: entry in any room, notes, order, post-game, evidence, adversarial ------------------------------------------
def fight(log, tid=None, name=None, outcome="won", lead=None, trainers=None):
    data = {"kind": "trainer", "trainer_id": tid, "trainer": name}
    if lead is not None:
        data["opponent"] = [{"species": lead, "level": 50}]
    if trainers:
        data["trainers"] = trainers
    log.append("battle_start", data)
    return log.append("battle_end", {"outcome": outcome})


def logged(env):
    log = EventLog(env[1] / "events.jsonl")
    return log, (lambda kind, data, **kwargs: log.append(kind, data, source="rules"))


def run_ends(log):
    return [e for e in log.since(None) if e["type"] == "run_end"]


@pytest.mark.parametrize("room", [(16, 1), (16, 2), (16, 3)])
def test_any_first_visited_elite_four_room_warns_at_entry(env, room):
    eng = champ_engine(env)
    state = st(map_=room, party=[lvmon(100, 58, "Lead"), lvmon(101, 59, "TooTall")], badges=8)
    assert eng.check("interact", {}, state) is None and "TooTall" in entry_warning(eng, state)
    assert entry_warning(eng, st(map_=(16, 4), party=state.party, badges=8)) is None   # Champion room: not entry


@pytest.mark.parametrize("outcome", [None, "won", "lost"])
def test_no_entry_warning_once_any_league_battle_began(env, outcome):
    eng = champ_engine(env)
    eng.ledger.apply(first_fight([lvmon(level=70)], late=True, trainer_id=262))
    if outcome:
        eng.ledger.apply({"id": "end", "type": "battle_end", "data": {"outcome": outcome}})
    over = st(map_=(16, 2), party=[lvmon(level=70)], badges=8)
    assert eng.check("interact", {}, over) is None and entry_warning(eng, over) is None
    assert eng.check("walk_to", {"x": 1, "y": 1}, st(map_=(16, 3), party=[], badges=8)) is None   # unreadable party


@pytest.mark.parametrize("kw,note", [
    ({"party": [lvmon(level=58), lvmon(level=60)]}, {"over_cap": ["slot 2 (Lv. 60)"]}),
    ({"party": [lvmon(level=58)], "late": True}, {"over_cap": [], "unknown": ["party"]}),
    ({"party": [], "trainer_id": 261}, {"over_cap": [], "unknown": ["party"]}),
    ({"party": [lvmon(level=58)], "trainer_id": None}, {"over_cap": [], "unknown": ["trainer"]}),
    ({"party": [lvmon(level=58)]}, None),
])
def test_league_entry_is_noted_never_refused(env, kw, note):
    eng = champ_engine(env)
    party = kw.pop("party")
    room, battle = st(map_=(16, 0), party=party, badges=8), st("battle", map_=(16, 0), party=party, badges=8)
    sink = Sink()
    eng.after("interact", {}, {}, room, battle, [first_fight(party, **kw)], sink)
    notes = [c[1] for c in sink.of("rule_note") if c[1].get("note") == "league_entry"]
    if note is None:
        assert notes == []
    else:
        assert len(notes) == 1 and notes[0]["cap"] == 58
        assert {k: notes[0].get(k) for k in note} == note
    assert eng.cap(8) is None and eng.check("battle_turn", {"action": {"move": 0}}, battle) is None
    # the next League battle lifts nothing new: no second note
    sink2 = Sink()
    eng.after("interact", {}, {}, room, battle, [{**first_fight(party, trainer_id=262), "id": "s2"}], sink2)
    assert not [c for c in sink2.of("rule_note") if c[1].get("note") == "league_entry"]


def test_league_entry_names_the_league_battle_not_an_early_lead_match(env):
    eng = champ_engine(env, badges=7)
    early = {"id": "early", "type": "battle_start", "data": {"kind": "trainer", "opponent": [{"species": 262, "level": 30}]}}
    eng.ledger.apply(early)                                         # pre-last-badge, lead matches an Elite Four boss
    eng.ledger.apply({"id": "early_end", "type": "battle_end", "data": {"outcome": "won"}})
    eng.ledger.apply({"id": "b8", "type": "badge", "data": {"badge": 8}})
    party = [lvmon(level=60)]
    room, battle = st(map_=(16, 0), party=party, badges=8), st("battle", map_=(16, 0), party=party, badges=8)
    sink = Sink()
    eng.after("interact", {}, {}, room, battle, [first_fight(party)], sink)
    (note,) = [c[1] for c in sink.of("rule_note") if c[1].get("note") == "league_entry"]
    assert note["battle_start"] == "start" and note["over_cap"] == ["slot 1 (Lv. 60)"]


def test_elite_four_any_order_then_champion_wins_once_and_post_game_goes_on(env):
    eng = champ_engine(env)
    log, emit = logged(env)
    log.append("badge", {"badge": 8})
    for tid, name in (LEAGUE[3], LEAGUE[1], LEAGUE[0], LEAGUE[2]):
        fight(log, tid, name)
    eng.reload()
    assert eng.cap(8) is None and not run_ends(log)
    fight(log, 335, "CHAMPION WALLACE")
    party = [lvmon(level=70)]
    s = st(party=party, badges=8)
    eng.after("battle_turn", {}, {}, s, s, log.tail(2), emit)
    assert [e["data"]["status"] for e in run_ends(log)] == ["won"] and "unknown" not in run_ends(log)[0]["data"]
    assert json.loads((env[1] / "run.json").read_text())["status"] == "won"
    over_room = st(map_=(16, 0), party=party, badges=8)
    for tool in ("interact", "walk_to", "find_encounter", "grind", "heal_at_center", "battle_turn"):
        assert not (eng.check(tool, {}, over_room) or "").startswith(("run_over", "rule_blocked", "rule_check"))
    assert lookups.next_boss(lookups.Extracted(env[0]), eng.ledger, st())["completed"] is True
    # a loss after the win: only a note; the win and run.json stand
    fight(log, 25, "COOLTRAINER ALBERT", "lost")
    eng.after("battle_turn", {}, {}, s, s, log.tail(2), emit)
    assert [e["data"]["status"] for e in run_ends(log)] == ["won"]
    assert any(e["type"] == "rule_note" and e["data"].get("note") == "post_game_loss" for e in log.since(None))
    assert json.loads((env[1] / "run.json").read_text())["status"] == "won"
    assert not eng.ledger.run_over
    eng.reload()
    eng.judge_tail(s, emit)
    assert [e["data"]["status"] for e in run_ends(log)] == ["won"] and not eng.ledger.run_over


def test_rematch_ids_two_trainer_text_and_lead_fallback_finish_the_league(env):
    eng = champ_engine(env)
    log, emit = logged(env)
    log.append("badge", {"badge": 8})
    fight(log, 900, "ELITE FOUR SIDNEY")                                    # rematch row: id differs, text names it
    fight(log, None, "ELITE FOUR PHOEBE & ELITE FOUR GLACIA", trainers=[{"id": None}, {"id": None}])
    fight(log, None, "ELITE FOUR", lead=230)                                # Drake by lead and class text only
    end = fight(log, None, None, lead=321)                                  # Wallace by lead only
    eng.reload()
    eng.judge_tail(None, emit)
    (won,) = run_ends(log)
    assert won["data"]["status"] == "won" and won["data"]["battle_end"] == end
    assert won["data"]["unknown"] == ["trainer"]
    eng.reload()
    eng.judge_tail(None, emit)
    assert len(run_ends(log)) == 1


def test_old_d339_log_shape_keeps_the_cap_lifted(env):
    eng = champ_engine(env)
    log, _ = logged(env)
    log.append("badge", {"badge": 8})
    log.append("battle_start", {"kind": "trainer", "opponent": [{"species": 262, "level": 46}]})   # no id, no text
    log.append("battle_end", {"outcome": "won"})
    eng.reload()
    assert eng.cap(None) is None and eng.cap(8) is None
    assert eng.check("interact", {}, st(map_=(16, 1), party=[lvmon(level=70)], badges=8)) is None


@pytest.mark.parametrize("data", ["no league", "no champion"])
def test_roms_without_league_data_or_champion_never_win_or_lift(env, data):
    if data == "no league":
        eng = make_engine(env, level_cap={"league": "champion"})
    else:
        eng = champ_engine(env)
        eng.segments = [s for s in eng.segments if s.get("kind") != "champion"]
    log, emit = logged(env)
    for n in range(1, 9):
        log.append("badge", {"badge": n})
    for tid, name in LEAGUE:
        fight(log, tid, name)
    eng.reload()
    eng.judge_tail(None, emit)
    assert not run_ends(log)
    assert json.loads((env[1] / "run.json").read_text())["status"] == "active"


@pytest.mark.parametrize("case", ["outsider text with league lead", "league before last badge", "league loss resets"])
def test_no_false_lift_or_false_win(env, case):
    eng = champ_engine(env, badges=0)
    log, emit = logged(env)
    if case == "outsider text with league lead":
        log.append("badge", {"badge": 8})
        fight(log, None, "COOLTRAINER ALBERT", lead=262)
        for tid, name in LEAGUE[1:4]:
            fight(log, None, "COOLTRAINER " + name.split()[-1], lead=262)
        fight(log, None, "HIKER WALLACE", lead=321)
        eng.reload()
        assert eng.cap(8) == 58
    elif case == "league before last badge":
        log.append("badge", {"badge": 7})
        for tid, name in LEAGUE:
            fight(log, tid, name)
        eng.reload()
        assert eng.cap(7) is not None
        log.append("badge", {"badge": 8})
        eng.reload()
        assert eng.cap(8) == 58
    else:
        log.append("badge", {"badge": 8})
        for tid, name in LEAGUE[:4]:
            fight(log, tid, name)
        fight(log, 264, "ELITE FOUR DRAKE", "lost")
        fight(log, 335, "CHAMPION WALLACE")
        eng.reload()
    eng.judge_tail(None, emit)
    assert not [e for e in run_ends(log) if e["data"]["status"] == "won"]


def test_a_normal_pre_league_loss_still_ends_the_run(env):
    eng = champ_engine(env, badges=5)
    log, emit = logged(env)
    s = st(party=[lvmon(level=20)], badges=5)
    fight(log, 25, "COOLTRAINER ALBERT", "lost")
    eng.after("battle_turn", {}, {}, s, s, log.tail(2), emit)
    assert [e["data"]["status"] for e in run_ends(log)] == ["lost"] and eng.ledger.run_over
    assert json.loads((env[1] / "run.json").read_text())["status"] == "lost"
    assert eng.check("interact", {}, s).startswith("run_over")
