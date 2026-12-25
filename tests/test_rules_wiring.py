import json
from types import SimpleNamespace as NS

import pytest

from pipeline.nuzlocke.engine import RulesEngine
from pipeline.nuzlocke.rules import load_rules
from pipeline.run.context import RunRef
from pipeline.run.recorder import Recorder
from tests.test_run_recorder import AREAS, BOSSES, MAPS, Client, Tables, events, mon, st


class Saves:
    def __init__(self):
        self.calls = []

    def checkpoint(self, event_type, event_id, kind=None):
        return None

    def milestone(self, eid, kind):
        self.calls.append((eid, kind))
        return f"saves/m-{kind}-{eid}"


def make(tmp_path, states, engine_cls=RulesEngine, saves=None):
    ext = tmp_path / "extracted"
    ext.mkdir(exist_ok=True)
    (ext / "areas.json").write_text(json.dumps({"areas": [{"id": "route-101", "name": "R101", "maps": ["0.16"]}]}))
    (ext / "bosses.json").write_text(json.dumps(BOSSES))
    (ext / "species.json").write_text(json.dumps({"280": {"name": "Ralts", "family": 280, "evolutions": []},
                                                  "261": {"name": "Poochyena", "family": 261, "evolutions": []}}))
    run = tmp_path / "run"
    run.mkdir(exist_ok=True)
    (run / "run.json").write_text(json.dumps({"status": "active", "ended": None}))
    seq = list(states)
    last = {"s": seq[0]}

    def reader(c, p):
        if seq:
            last["s"] = seq.pop(0)
        return last["s"]

    eng = engine_cls(run, load_rules(run), ext)
    rec = Recorder(Client(), None, Tables(), RunRef("rom", "run-001", run),
                   extracted={"bosses": BOSSES, "areas": AREAS, "maps": MAPS}, reader=reader, engine=eng, saves=saves)
    rec._screen = lambda c, p: NS(is_trainer=False)
    return rec, run, eng


def wild_state(**kw):
    return st("battle", map_=(0, 16), enemy=[NS(species=261, level=3, personality=77, shiny=False)], **kw)


def test_wild_encounter_event_and_no_rebuild(tmp_path):
    rec, d, eng = make(tmp_path, [st(map_=(0, 16))] + [wild_state()] * 3 + [st(map_=(0, 16))] * 4)
    out = rec.around("walk_to", {}, lambda: {"status": "interrupted", "reason": "battle", "hint": "battle started:"})
    ev = events(d)
    t = [e["type"] for e in ev]
    assert t.index("encounter") > t.index("battle_start")
    enc = next(e for e in ev if e["type"] == "encounter")
    assert enc["source"] == "rules" and enc["data"]["verdict"] == "counts"
    assert out["rules"]["verdict"] == "counts"
    assert rec._seen_id == rec.log.last_id()
    rebuilt = []
    orig = rec._rebuild
    rec._rebuild = lambda: (rebuilt.append(1), orig())
    rec.around("battle_turn", {"action": {"advance": True}},
               lambda: {"status": "done", "reason": "turn", "state_summary": {}})
    assert not rebuilt


def test_wild_start_with_unread_foe_slot_records_no_error(tmp_path):
    # live vanilla Emerald: the foe's party read mid-write as the battle opens is a bad-checksum dict, not a Mon
    half = st("battle", map_=(0, 16), enemy=[{"bad_checksum": True}])
    rec, d, eng = make(tmp_path, [st(map_=(0, 16))] + [half] * 3 + [st(map_=(0, 16))] * 4)
    out = rec.around("find_encounter", {"confirm": True},
                     lambda: {"status": "done", "reason": "battle", "hint": "battle started:"})
    assert "record_error" not in out, out
    assert not any(e["type"] == "encounter" for e in events(d))     # judged later, once the foe reads


def test_catch_refused_presses_nothing(tmp_path):
    rec, d, eng = make(tmp_path, [st(map_=(0, 16))] + [wild_state()] * 10)
    rec.around("walk_to", {}, lambda: {"status": "interrupted", "reason": "battle", "hint": "battle started:"})
    eng.ledger.battle_kind = "trainer"
    called = []
    out = rec.around("catch", {"ball": "x"}, lambda: called.append(1) or {"status": "done"})
    assert not called
    assert out["status"] == "failed" and out["reason"] == "rule_blocked" and "trainer" in out["hint"]
    ev = events(d)
    assert ev[-1]["type"] == "goal_end" and ev[-1]["data"]["reason"] == "rule_blocked"


def test_find_encounter_at_risk_interrupts_once_then_confirm_goes_ahead(tmp_path):
    rec, d, eng = make(tmp_path, [st(map_=(0, 16))] * 10)          # one living Pokémon on an unused area
    eng.pc_reader = lambda: {"boxes": [{"index": 0, "name": "BOX1", "mons": [{"slot": 0, "mon": mon(5)}]},   # left one home
                                       {"index": 1, "name": "GRAVE", "mons": []}]}
    called = []
    out = rec.around("find_encounter", {}, lambda: called.append(1) or {"status": "done"})
    assert not called and out["status"] == "interrupted" and out["reason"] == "encounter_at_risk"
    assert "R101's one encounter" in out["hint"] and "confirm=True" in out["hint"]
    assert events(d)[-1]["data"]["status"] == "interrupted"
    rec.around("find_encounter", {"confirm": True}, lambda: called.append(1) or {"status": "done"})
    assert called


def test_run_over_refuses_play(tmp_path):
    rec, d, eng = make(tmp_path, [st()] * 6)
    from pipeline.run.events import EventLog
    EventLog(d / "events.jsonl").append("run_end", {"status": "lost"}, source="rules")
    called = []
    out = rec.around("walk_to", {}, lambda: called.append(1) or {})
    assert out["reason"] == "run_over" and not called
    assert json.loads((d / "state.json").read_text())["nuzlocke"]["run_over"] is True


def test_engine_exception_adds_record_error(tmp_path):
    class Boom(RulesEngine):
        def after(self, *a, **k):
            raise RuntimeError("bad")

    rec, d, _ = make(tmp_path, [st()] * 4, engine_cls=Boom)
    out = rec.around("walk_to", {}, lambda: {"status": "done", "reason": "reached"})
    assert out["status"] == "done" and out["reason"] == "reached" and "RuntimeError" in out["record_error"]
    assert events(d)[-1]["type"] == "goal_end"


def test_state_json_nuzlocke_shape_and_over_cap(tmp_path):
    s = st(party=[mon(1, level=30)])
    s.badges = []                      # readable: zero badges (unreadable badges mean an unknown cap)
    rec, d, _ = make(tmp_path, [s] * 4)
    rec.around("walk_to", {}, lambda: {"status": "done"})
    n = json.loads((d / "state.json").read_text())["nuzlocke"]
    assert set(n) == {"areas_used", "families_caught", "dead", "open_encounter", "run_over", "over_cap"}
    assert n["over_cap"] == ["N1"]


def test_evolution_milestone_save_and_shot(tmp_path):
    saves = Saves()
    rec, d, _ = make(tmp_path, [st()] * 4, saves=saves)
    rec.around("battle_turn", {"action": {"advance": True}},
               lambda: {"status": "done", "new_events": [{"type": "evolution", "mon": "N1"}]})
    e = next(e for e in events(d) if e["type"] == "evolution")
    assert e["save"].startswith("saves/m-evolution-") and e["shot"]


def test_engine_emit_milestone_before_append(tmp_path):
    saves = Saves()
    rec, d, _ = make(tmp_path, [st()] * 4, saves=saves)
    rec.around("walk_to", {}, lambda: {"status": "done"})
    eid = rec.emit("badge", {"badge": 1}, source="rules", shot=True, milestone="badge")
    e = next(e for e in events(d) if e["id"] == eid)
    assert e["save"] and e["shot"] and e["source"] == "rules" and rec._seen_id == eid


def test_encounter_written_when_battle_read_before_enemy_loaded(tmp_path):
    transitional = st("unknown", map_=(0, 16))
    rec, d, eng = make(tmp_path, [st(map_=(0, 16)), transitional, wild_state(), wild_state()] + [wild_state()] * 4)
    out = rec.around("walk_to", {}, lambda: {"status": "interrupted", "reason": "battle", "hint": "battle started:"})
    enc = [e for e in events(d) if e["type"] == "encounter"]
    assert len(enc) == 1 and enc[0]["data"]["species"] == 261 and enc[0]["data"]["verdict"] == "counts"
    assert out["rules"]["verdict"] == "counts"


def test_rules_block_carries_open_encounter_verdict_from_earlier_call(tmp_path):
    rec, d, eng = make(tmp_path, [st(map_=(0, 16))] + [wild_state()] * 10)
    rec.around("walk_to", {}, lambda: {"status": "interrupted", "reason": "battle", "hint": "battle started:"})
    out = rec.around("battle_turn", {"action": {"advance": True}},
                     lambda: {"status": "done", "reason": "turn", "state_summary": {}})
    assert out["rules"]["verdict"] == "counts" and out["rules"]["species"] == 261


def test_faint_logged_before_death_and_linked(tmp_path):
    alive, dead = [mon(1, hp=20)], [mon(1, hp=0)]
    rec, d, eng = make(tmp_path, [st(map_=(0, 16), party=alive), wild_state(party=alive), wild_state(party=dead),
                                  wild_state(party=dead), wild_state(party=dead)])
    rec.around("walk_to", {}, lambda: {"status": "interrupted", "reason": "battle", "hint": "battle started:"})
    rec.around("battle_turn", {"action": {"move": 0}}, lambda: {
        "status": "done", "reason": "turn", "state_summary": {},
        "new_events": [{"type": "faint", "hit": {"move": "Tackle"}, "attacker": {}, "target": {}, "turn": 1,
                        "personality": 1}]})
    ev = events(d)
    faint = next(e for e in ev if e["type"] == "faint")
    death = next(e for e in ev if e["type"] == "death")
    assert faint["id"] < death["id"] and death["data"]["cause_event"] == faint["id"]


def _drive(tmp_path):
    """A recorder whose reader returns `cur["s"]`, so each call can set the state it ends in."""
    rec, d, eng = make(tmp_path, [st(map_=(0, 16))])
    cur = {"s": st(map_=(0, 16))}
    rec._reader = lambda c, p: cur["s"]
    return rec, d, eng, cur


def _enter_battle(rec, cur, state=None):
    def fn():
        cur["s"] = state or wild_state()
        return {"status": "interrupted", "reason": "battle", "hint": "battle started:"}
    return rec.around("walk_to", {}, fn)


def test_battle_end_and_encounter_end_written_by_a_call_that_finds_the_battle_over(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    _enter_battle(rec, cur)
    rec.around("battle_turn", {"action": {"move": 0}}, lambda: {
        "status": "interrupted", "reason": "choice_prompt", "new_events": [
            {"type": "ko", "hit": {"move": "Tackle"}, "attacker": {}, "target": {}, "turn": 1, "personality": 77}]})

    def not_my_turn():
        cur["s"] = st(map_=(0, 16))
        return {"status": "failed", "reason": "not_my_turn", "steps": 0}
    out = rec.around("battle_turn", {"action": {"advance": True}}, not_my_turn)
    ev = events(d)
    end = next(e for e in ev if e["type"] == "battle_end")
    enc_end = next(e for e in ev if e["type"] == "encounter_end")
    assert end["data"]["outcome"] == "won" and end["data"].get("late") is True and end["shot"]
    assert enc_end["data"]["outcome"] == "fainted" and enc_end["id"] > end["id"]
    assert [e["type"] for e in ev][-1] == "goal_end" and end["id"] in out["event_ids"]
    rec.around("battle_turn", {"action": {"advance": True}}, not_my_turn)
    assert [e["type"] for e in events(d)].count("battle_end") == 1


def test_a_foe_whose_faint_page_was_not_read_ends_its_encounter_as_fainted(tmp_path):
    from tests.test_actor import CRIT, USED, paged
    rec, d, eng, cur = _drive(tmp_path)
    _enter_battle(rec, cur)
    actor = paged([(USED, 20), (CRIT, 0)])

    def turn():
        r = actor.battle_turn({"move": 0})
        cur["s"] = st(map_=(0, 16))
        return r
    rec.around("battle_turn", {"action": {"move": 0}}, turn)
    ev = [e for e in events(d) if e["type"] in ("ko", "battle_end", "encounter_end")]
    assert [e["type"] for e in ev] == ["ko", "battle_end", "encounter_end"]
    assert (ev[0]["data"]["basis"], ev[1]["data"]["outcome"], ev[2]["data"]["outcome"]) == ("hp", "won", "fainted")


def test_battle_end_outcome_is_unknown_without_evidence(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    _enter_battle(rec, cur)

    def over():
        cur["s"] = st(map_=(0, 16))
        return {"status": "failed", "reason": "not_my_turn"}
    rec.around("battle_turn", {"action": {"advance": True}}, over)
    end = next(e for e in events(d) if e["type"] == "battle_end")
    assert end["data"]["outcome"] == "unknown" and "outcome" in end["data"]["unknown"]
    assert next(e for e in events(d) if e["type"] == "encounter_end")["data"]["outcome"] == "unknown"


def test_new_battle_inside_travel_closes_the_unfinished_one_first(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    _enter_battle(rec, cur)
    cur["s"] = st(map_=(0, 16))                      # the first battle ended between calls

    def travel():
        cur["s"] = wild_state_of(88)
        return {"status": "interrupted", "reason": "battle"}
    rec.around("travel_to", {"target": "x"}, travel)
    t = [(e["type"], e["id"]) for e in events(d) if e["type"] in ("battle_start", "battle_end", "encounter", "encounter_end")]
    assert [x[0] for x in t] == ["battle_start", "encounter", "battle_end", "battle_start", "encounter_end", "encounter"]
    assert "late" not in next(e for e in events(d) if e["type"] == "battle_start" and e["id"] > t[2][1])["data"]


def wild_state_of(pers):
    return st("battle", map_=(0, 16), enemy=[NS(species=261, level=3, personality=pers, shiny=False)])


def _finish(rec, cur, text=""):
    rec._screen = lambda c, p: NS(is_trainer=rec._trainer, text=text)

    def over():
        cur["s"] = st(map_=(0, 16))
        return {"status": "failed", "reason": "not_my_turn"}
    out = rec.around("battle_turn", {"action": {"advance": True}}, over)
    assert "record_error" not in out, out
    return next(e for e in events(rec.run.dir) if e["type"] == "battle_end")["data"]


def _ko(rec):
    rec.around("battle_turn", {"action": {"move": 0}}, lambda: {
        "status": "interrupted", "reason": "choice_prompt", "new_events": [
            {"type": "ko", "hit": {"move": "Tackle"}, "attacker": {}, "target": {}, "turn": 1, "personality": 77}]})


def test_the_battle_end_judge_reads_the_roms_wording(tmp_path):
    """The recorder's late battle_end judge reads its end lines through the ROM's text rules (texts.py)."""
    from pipeline.battle.texts import Texts
    rec, d, eng, cur = _drive(tmp_path)
    rec._trainer = False
    rec.texts = Texts({"strings": {"STRINGID_GOTAWAYSAFELY": "{B_PLAYER_NAME} slipped away!\\p"}})
    _enter_battle(rec, cur)
    assert _finish(rec, cur, "HERO slipped away!")["outcome"] == "ran"
    (tmp_path / "t").mkdir()
    rec, d, eng, cur = _drive(tmp_path / "t")
    rec._trainer = False
    _enter_battle(rec, cur)
    assert _finish(rec, cur, "HERO slipped away!")["outcome"] == "unknown"     # today's literals: not an end line


def test_late_outcome_ran_from_the_text_buffer_and_won_needs_the_whole_trainer_side(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    rec._trainer = False
    _enter_battle(rec, cur)
    assert _finish(rec, cur, "Got away safely!")["outcome"] == "ran"
    # a trainer with two Pokémon, one ko seen, then an unseen white-out: not "won"
    (tmp_path / "t").mkdir()
    rec, d, eng, cur = _drive(tmp_path / "t")
    rec._trainer = True
    rec._screen = lambda c, p: NS(is_trainer=True, text="")
    _enter_battle(rec, cur)
    rec._open_battle and rec._battle_data.update(opponent=[{"species": 1}, {"species": 2}])
    _ko(rec)
    assert _finish(rec, cur)["outcome"] == "unknown"


def test_late_outcome_on_a_trainer_battle_without_an_opponent_count_is_unknown_unless_the_text_shows_the_win(tmp_path):
    for sub, text, want in (("a", "", "unknown"), ("b", "Berlioz defeated\\nYoungster Joey!", "won")):
        (tmp_path / sub).mkdir()
        rec, d, eng, cur = _drive(tmp_path / sub)
        rec._trainer = True
        rec._screen = lambda c, p: NS(is_trainer=True, text="")
        _enter_battle(rec, cur)
        rec._battle_data.pop("opponent", None)
        _ko(rec)
        assert _finish(rec, cur, text.replace("\\n", "\n"))["outcome"] == want, sub


BAD = {"bad_checksum": True}


def _finish_in(rec, cur, end_state, text=""):
    rec._screen = lambda c, p: NS(is_trainer=False, text=text)

    def over():
        cur["s"] = end_state
        return {"status": "failed", "reason": "not_my_turn"}
    rec.around("battle_turn", {"action": {"advance": True}}, over)
    return next(e for e in events(rec.run.dir) if e["type"] == "battle_end")["data"]


def test_late_close_with_an_unreadable_slot_is_not_lost(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    rec._trainer = False
    _enter_battle(rec, cur, wild_state(party=[mon(1), mon(2)]))
    end = _finish_in(rec, cur, st(map_=(0, 16), party=[mon(1, hp=0), BAD]))
    assert end["outcome"] == "unknown" and "outcome" in end["unknown"]
    assert not {"whiteout", "run_end"} & {e["type"] for e in events(d)}


def test_late_close_lost_from_the_text_even_with_an_unreadable_slot(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    rec._trainer = False
    _enter_battle(rec, cur)
    assert _finish_in(rec, cur, st(map_=(0, 16), party=[mon(1, hp=0), BAD]), "Red whited out!")["outcome"] == "lost"


def test_late_close_not_caught_when_the_start_party_had_an_unreadable_slot(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    rec._trainer = False
    cur["s"] = st(map_=(0, 16), party=[mon(1), BAD])
    _enter_battle(rec, cur, wild_state(party=[mon(1), BAD]))
    assert next(e for e in events(d) if e["type"] == "battle_start")["data"]["party_unreadable"] is True
    end = _finish_in(rec, cur, st(map_=(0, 16), party=[mon(1), mon(3)]))
    assert end["outcome"] == "unknown"
    assert "catch" not in {e["type"] for e in events(d)}


def test_late_close_with_an_unreadable_slot_now_is_not_caught(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    rec._trainer = False
    _enter_battle(rec, cur)
    assert _finish_in(rec, cur, st(map_=(0, 16), party=[mon(1), mon(3), BAD]))["outcome"] == "unknown"


def test_late_close_caught_to_the_pc_from_the_ball_text(tmp_path):
    full = [mon(i) for i in range(1, 7)]
    for sub, text, want in (("a", "Gotcha!\nPoochyena was caught!", "caught"), ("b", "", "unknown")):
        (tmp_path / sub).mkdir()
        rec, d, eng, cur = _drive(tmp_path / sub)
        rec._trainer = False
        cur["s"] = st(map_=(0, 16), party=full)
        _enter_battle(rec, cur, wild_state(party=full))
        rec.around("catch", {"ball": "Poke Ball"}, lambda: {
            "status": "interrupted", "reason": "choice_prompt", "prompt_kind": "nickname", "hint": text})
        end = _finish_in(rec, cur, st(map_=(0, 16), party=full))     # the catch went to the PC: no new party member
        assert end["outcome"] == want, sub
        catches = [e for e in events(d) if e["type"] == "catch"]
        if want == "caught":
            assert len(catches) == 1 and catches[0]["data"]["personality"] == 77
            assert catches[0]["data"]["species"] == 261 and catches[0]["data"]["in_party"] is False
        else:
            assert not catches


def test_a_ball_the_game_refused_logs_no_throw_and_keeps_the_encounter_open(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    rec._trainer = False
    _enter_battle(rec, cur)
    n, enc = len(events(d)), eng.ledger.open_encounter
    rec.around("catch", {"ball": "Poke Ball"}, lambda: {
        "status": "failed", "reason": "refused_by_game", "hint": "the game's response: 'The BOX is full.'", "new_events": []})
    assert {e["type"] for e in events(d)[n:]} <= {"goal_start", "decision", "goal_end"}
    assert enc and eng.ledger.open_encounter == enc and eng.check("catch", {}, cur["s"]) is None


def test_late_close_found_by_a_call_that_starts_in_the_overworld_takes_a_gift_as_a_gift(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    rec._trainer = False
    rec._screen = lambda c, p: NS(is_trainer=False, text="")
    _enter_battle(rec, cur)
    cur["s"] = st(map_=(0, 16))                      # the battle ended between calls, unseen

    def gift():
        cur["s"] = st(map_=(0, 16), party=[mon(1), mon(5, species=280)])
        return {"status": "done"}
    rec.around("interact", {"direction": "up"}, gift)
    ev = events(d)
    end = next(e for e in ev if e["type"] == "battle_end")["data"]
    assert end["outcome"] != "caught" and end["late"] is True
    assert "catch" not in {e["type"] for e in ev}
    assert [e["data"]["personality"] for e in ev if e["type"] == "gift"] == [1, 5]     # mon(1): the unowned starter


def test_late_close_found_while_the_battle_is_still_on_screen_is_caught_from_the_party(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    rec._trainer = False
    _enter_battle(rec, cur)
    end = _finish_in(rec, cur, st(map_=(0, 16), party=[mon(1), mon(77, species=261)]))
    assert end["outcome"] == "caught"
    assert [e["data"]["personality"] for e in events(d) if e["type"] == "catch"] == [77]
    assert [e["data"]["personality"] for e in events(d) if e["type"] == "gift"] == [1]   # the starter, not the catch


def test_rules_run_on_events_derived_before_a_log_failure(tmp_path):
    # battle_end "lost" is written, then the next append fails: the engine still decides the white-out from it
    rec, d, eng, cur = _drive(tmp_path)
    _enter_battle(rec, cur)
    real = rec.log.append
    seen = []

    def flaky(type, data, **k):
        if seen == ["battle_end"]:
            seen.append(type)
            raise OSError("disk full")
        if type == "battle_end":
            seen.append(type)
        return real(type, data, **k)

    def call():
        rec.log.append = flaky
        cur["s"] = st(map_=(0, 16), party=[mon(1), mon(2)])     # the party changed: party_change follows battle_end
        return {"status": "done", "new_events": [{"type": "battle_end", "outcome": "lost"}]}

    out = rec.around("battle_turn", {"action": {"advance": True}}, call)
    t = [e["type"] for e in events(d)]
    assert seen == ["battle_end", "party_change"] and "whiteout" in t and "run_end" in t
    assert t.index("battle_end") < t.index("whiteout")
    assert "OSError" in out["record_error"]


def test_typeless_actor_event_is_skipped_with_a_note(tmp_path):
    rec, d, _ = make(tmp_path, [st()] + [st(party=[mon(1), mon(2)])] * 4)
    out = rec.around("use_item", {"item": "Potion"}, lambda: {"status": "done", "item_event": {"item": "Potion"}})
    t = [e["type"] for e in events(d)]
    note = next(e for e in events(d) if e["type"] == "record_error")
    assert note["data"]["event"] == {"item": "Potion"} and "party_change" in t and t[-1] == "goal_end"
    assert "record_error" not in out


def test_engine_failure_marks_the_ledger_stale(tmp_path):
    class Once(RulesEngine):
        boom = True

        def after(self, *a, **k):
            if Once.boom:
                Once.boom = False
                raise RuntimeError("bad")
            return super().after(*a, **k)

    rec, d, eng = make(tmp_path, [st()] * 8, engine_cls=Once)
    rec.around("walk_to", {}, lambda: {"status": "done"})
    reloads = []
    orig = eng.reload
    eng.reload = lambda: (reloads.append(1), orig())
    rec.around("walk_to", {}, lambda: {"status": "done"})
    assert reloads == [1]
    rec.around("walk_to", {}, lambda: {"status": "done"})
    assert reloads == [1]


def test_foreign_append_stays_stale_across_later_emits(tmp_path):
    from pipeline.run.events import EventLog
    rec, d, eng = make(tmp_path, [st()] * 8)
    rec.around("walk_to", {}, lambda: {"status": "done"})

    def call():
        EventLog(d / "events.jsonl").append("narration", {"text": "x"}, source="claude")
        return {"status": "done"}

    rec.around("press_buttons", {"seq": "A"}, call)     # manual_input, then goal_end: two emits after the gap
    rebuilt = []
    orig = rec._rebuild
    rec._rebuild = lambda: (rebuilt.append(1), orig())
    rec.around("walk_to", {}, lambda: {"status": "done"})
    assert rebuilt == [1]


def test_party_change_keeps_shedinja_apart_from_its_ninjask(tmp_path):
    rec, d, eng = make(tmp_path, [st(party=[mon(1, 291)])] + [st(party=[mon(1, 291), mon(1, 292)])] * 4)
    eng.shed = frozenset({292})
    rec.around("choose", {"option": 0}, lambda: {"status": "done", "reason": "x"})
    pc = next(e for e in events(d) if e["type"] == "party_change")["data"]
    assert [(m["personality"], m["species"]) for m in pc["added"]] == [(1, 292)]
    assert pc["removed"] == [] and pc["reordered"] is False
    assert [(m["personality"], m["species"]) for m in pc["party"]] == [(1, 291), (1, 292)]


def test_sticky_web_switch_in_text_is_not_a_catch(tmp_path):
    full = [mon(i) for i in range(1, 7)]
    for sub, text, want in (("a", "Foe Galvantula was caught in a Sticky Web!", "unknown"),
                            ("b", "Gotcha! Poochyena was caught!", "caught")):
        (tmp_path / sub).mkdir()
        rec, d, eng, cur = _drive(tmp_path / sub)
        rec._trainer = False
        cur["s"] = st(map_=(0, 16), party=full)
        _enter_battle(rec, cur, wild_state(party=full))
        rec.around("battle_turn", {"action": {"move": 0}}, lambda: {"status": "done", "reason": "turn", "hint": text})
        assert rec._ball_caught is (want == "caught"), sub
        assert _finish_in(rec, cur, st(map_=(0, 16), party=full))["outcome"] == want, sub


def test_catch_then_nickname_keyboard_writes_battle_end_catch_with_the_name(tmp_path):
    """tides-03 e000289..e000293: the battle stays open under the naming keyboard and closes in the `nickname` call.
    Its battle_end is not late, and the catch carries the name its nickname event (written just before) gave."""
    from pipeline.run.cast import build_cast
    rec, d, eng, cur = _drive(tmp_path)
    rec._trainer = False
    _enter_battle(rec, cur)
    rec.around("catch", {"ball": "Poke Ball"}, lambda: {
        "status": "interrupted", "reason": "choice_prompt", "prompt_kind": "nickname",
        "hint": "Gotcha!\nPoochyena was caught!"})

    def yes():
        cur["s"] = st("unknown", map_=(0, 16))                 # the naming keyboard
        return {"status": "interrupted", "reason": "naming_keyboard"}
    rec.around("answer_prompt", {"answer": "yes"}, yes)

    def name():
        knot = mon(77, species=261)
        knot.nickname = "Knot"
        cur["s"] = st(map_=(0, 16), party=[mon(1), knot])
        return {"status": "done", "reason": "named", "nickname_event": {
            "type": "nickname", "personality": 77, "name": "Knot", "species": 261, "where": "party", "party_slot": 2}}
    rec.around("nickname", {"name": "Knot"}, name)
    ev = events(d)
    t = [e["type"] for e in ev]
    end, catch = ev[t.index("battle_end")], ev[t.index("catch")]
    assert end["data"]["outcome"] == "caught" and "late" not in end["data"]
    assert t.index("battle_end") < t.index("catch") and catch["data"]["nickname"] == "Knot"
    cast = build_cast(ev, {})
    members = cast.get("members", cast)
    assert [m["nickname"] for m in members.values() if m["species"] == 261] == ["Knot"]
    eng.reload()                                               # a re-fold of the log keeps the name too
    assert eng.ledger.party_mons[eng.ledger.key(mon(77, species=261))]["nickname"] == "Knot"


def test_catch_closed_by_the_nickname_call_while_the_battle_screen_fades(tmp_path):
    """tides-04 e000969..e000985: the `nickname` call ended with the battle screen still up (not overworld), so the
    battle stayed open and a later heal closed it late with a nameless catch. The call that brings the caught
    Pokémon into the party closes the battle on time, and the catch carries the name."""
    for after_mode in ("battle", "unknown"):
        sub = tmp_path / after_mode
        sub.mkdir()
        rec, d, eng, cur = _drive(sub)
        rec._trainer = False
        _enter_battle(rec, cur)
        rec.around("catch", {"ball": "Poke Ball"}, lambda: {
            "status": "interrupted", "reason": "choice_prompt", "prompt_kind": "nickname",
            "hint": "Gotcha!\nPoochyena was caught!"})

        def yes():
            cur["s"] = st("unknown", map_=(0, 16))
            return {"status": "interrupted", "reason": "naming_keyboard"}
        rec.around("answer_prompt", {"answer": "yes"}, yes)

        def name():
            bell = mon(77, species=261)
            bell.nickname = "Buoybell"
            cur["s"] = st(after_mode, map_=(0, 16), party=[mon(1), bell])
            return {"status": "done", "reason": "named", "nickname_event": {
                "type": "nickname", "personality": 77, "name": "Buoybell", "species": 261, "where": "party",
                "party_slot": 1}}
        named = rec.around("nickname", {"name": "Buoybell"}, name)
        ev = {e["id"]: e for e in events(d)}
        mine = [ev[i] for i in named["event_ids"]]
        t = [e["type"] for e in mine]
        assert "battle_end" in t and "catch" in t, after_mode
        assert mine[t.index("battle_end")]["data"] == {"outcome": "caught", "reason": "caught"}
        assert mine[t.index("catch")]["data"]["nickname"] == "Buoybell"
        assert "battle_start" not in t                             # the fading battle screen is no new battle
        cur["s"] = st(map_=(0, 16), party=[mon(1), mon(77, species=261)])
        healed = rec.around("heal_at_center", {}, lambda: {"status": "done", "reason": "healed"})
        assert not {e["type"] for e in events(d) if e["id"] in healed["event_ids"]} & {"battle_end", "catch"}


def test_full_party_catch_sent_to_the_pc_is_logged_and_uses_the_area(tmp_path):
    """Live (task 24 check 5): the catch call failed (timeout at the Pokédex page), so its turn's `text` was the hint
    and "Gotcha!" was only in its `lines`; the PC catch was never logged and the area was later closed "spent
    (unknown)". The call that names it closes the battle as caught, in the PC, with the name."""
    full = [mon(i) for i in range(1, 7)]
    rec, d, eng, cur = _drive(tmp_path)
    rec._trainer = False
    cur["s"] = st(map_=(0, 16), party=full)
    _enter_battle(rec, cur, wild_state(party=full))
    rec.around("catch", {"ball": "Poke Ball"}, lambda: {
        "status": "failed", "reason": "timeout", "hint": "no new battle text for 3004 frames; stopped",
        "lines": ["You used Poké Ball!", "Gotcha! Poochyena was caught!", "Poochyena's data was added to the POKéDEX."]})
    assert rec._ball_caught

    def yes():
        cur["s"] = st("unknown", map_=(0, 16), party=full)
        return {"status": "interrupted", "reason": "naming_keyboard"}
    rec.around("answer_prompt", {"answer": "yes"}, yes)

    def name():
        cur["s"] = st(map_=(0, 16), party=full)            # the party does not grow: it went to the PC
        return {"status": "done", "reason": "named", "sent_to_pc": True, "nickname_event": {
            "type": "nickname", "personality": 77, "name": "Beacon", "species": 261, "where": "box", "box": 1,
            "box_slot": 1}}
    named = rec.around("nickname", {"name": "Beacon"}, name)
    ev = {e["id"]: e for e in events(d)}
    mine = [ev[i] for i in named["event_ids"]]
    t = [e["type"] for e in mine]
    assert mine[t.index("battle_end")]["data"]["outcome"] == "caught"
    assert [e["data"]["outcome"] for e in mine if e["type"] == "encounter_end"] == ["caught"]
    catch = mine[t.index("catch")]["data"]
    assert (catch["species"], catch["personality"], catch["nickname"], catch["in_party"]) == (261, 77, "Beacon", False)
    led = eng.ledger
    assert led.open_encounter is None and 261 in {eng.families.get(261, 261)} & led.families_caught
    assert [k for k, v in led.areas_used.items()] and catch["encounter"] in led.areas_used.values()
    eng.reload()                                               # a re-fold of the log holds the same
    assert eng.ledger.families_caught == led.families_caught and eng.ledger.areas_used == led.areas_used


def test_a_catch_named_in_the_pc_gets_its_nickname_event(tmp_path, monkeypatch):
    """A catch sent to the PC is named there: the missing-name note fires at the catch, and the next PC call reads
    the box and logs the name (a box nickname that is the species name is no name)."""
    from pipeline.state import storage
    full = [mon(i) for i in range(1, 7)]
    rec, d, eng, cur = _drive(tmp_path)
    rec._trainer = False
    cur["s"] = st(map_=(0, 16), party=full)
    _enter_battle(rec, cur, wild_state(party=full))
    rec.around("catch", {"ball": "Poke Ball"}, lambda: {
        "status": "done", "reason": "caught", "lines": ["Gotcha! Poochyena was caught!"]})

    def no():
        cur["s"] = st(map_=(0, 16), party=full)
        return {"status": "done", "reason": "answered"}
    rec.around("answer_prompt", {"answer": "no"}, no)
    catch = next(e for e in events(d) if e["type"] == "catch")["data"]
    notes = [e["data"] for e in events(d) if e["type"] == "rule_note" and e["data"]["note"] == "nickname_missing"]
    assert catch["nickname"] is None and (catch["personality"], catch["in_party"]) == (77, False)
    assert [(n["personality"], n["species"]) for n in notes] == [(77, 261)] and list(eng.ledger.unnamed) == [77]
    box = {"name": "POOCHYENA"}

    def pc():
        return {"current_box": 0, "boxes": [{"index": 0, "name": "BOX 1", "mons": [
            {"slot": 3, "mon": NS(personality=77, species=261, nickname=box["name"])},
            {"slot": 4, "mon": {"bad_checksum": True}}]}]}
    monkeypatch.setattr(storage, "read_storage", lambda c, p, s: pc())
    eng.pc_reader = pc                                         # the PC rules' own read lets the calls through
    assert rec.around("pc_withdraw", {}, lambda: {"status": "failed", "reason": "no_pc"})["reason"] == "no_pc"
    assert not [e for e in events(d) if e["type"] == "nickname"] and list(eng.ledger.unnamed) == [77]
    box["name"] = "Squall"
    out = rec.around("pc_deposit", {}, lambda: {"status": "done", "reason": "deposited"})
    nick = [e for e in events(d) if e["type"] == "nickname"]
    assert [e["data"] for e in nick] == [{"personality": 77, "species": 261, "name": "Squall", "where": "box", "box": 0,
                                          "box_slot": 3, "slots_from": 0, "source": "rules"}]
    assert nick[0]["id"] in out["event_ids"] and eng.ledger.unnamed == {}
    eng.reload()                                               # a re-fold of the log holds the same
    assert eng.ledger.unnamed == {} and eng.ledger.party_mons[77]["nickname"] == "Squall"


def test_an_unreadable_pc_names_nothing(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    rec.around("get_state", {}, lambda: {"status": "done"})
    eng.ledger.unnamed[77] = 261
    eng.pc_reader = lambda: {"current_box": 0, "boxes": [{"index": 0, "name": "BOX 1", "mons": []}]}
    assert rec.around("pc_deposit", {}, lambda: {"status": "done"})["status"] == "done"   # profile None: read_storage raises
    assert not [e for e in events(d) if e["type"] == "nickname"] and eng.ledger.unnamed == {77: 261}


def test_late_catch_reads_the_nickname_from_the_party(tmp_path):
    """A catch closed by a later call, its nickname event in an earlier one: the name comes from the party."""
    rec, d, eng, cur = _drive(tmp_path)
    rec._trainer = False
    _enter_battle(rec, cur)
    bell = mon(77, species=261)
    bell.nickname = "Buoybell"
    end = _finish_in(rec, cur, st(map_=(0, 16), party=[mon(1), bell]))
    assert end["outcome"] == "caught" and end["late"] is True
    assert [e["data"]["nickname"] for e in events(d) if e["type"] == "catch"] == ["Buoybell"]
    plain = mon(78, species=261)
    plain.nickname = "POOCHYENA"                                  # not nicknamed: the game stores the species name
    assert eng._party_nickname(st(party=[plain]), 78, 261) is None


def test_unread_state_before_heal_goes_ahead_and_the_result_says_what_was_not_checked(tmp_path):
    rec, d, eng = make(tmp_path, [None] + [st(map_=(0, 16))] * 6)
    called = []
    out = rec.around("heal_at_center", {}, lambda: called.append(1) or {"status": "done"})
    assert called and out["status"] == "done"
    assert any(w.startswith("checks_not_run") and "nurse" in w for w in out["rules"]["warnings"])
    assert any(e["type"] == "rule_note" and e["data"]["note"] == "checks_not_run" for e in events(d))


def test_a_gift_named_into_the_pc_on_a_used_area_is_one_unusable_gift_the_pc_will_not_hand_out(tmp_path):
    """D-177 / review focus 6: a full party's gift goes to the PC and is named there; its area is used, so it is
    logged once as unusable, `pc_withdraw` refuses it, and seen later in the party it is the same gift."""
    full = [mon(i) for i in range(1, 7)]
    rec, d, eng, cur = _drive(tmp_path)
    cur["s"] = st(map_=(0, 16), party=full)
    rec.around("walk_to", {}, lambda: {"status": "done", "reason": "arrived"})   # starter, then a gift that uses R101
    assert "route-101" in eng.ledger.areas_used

    def name():
        return {"status": "done", "reason": "named", "sent_to_pc": True, "nickname_event": {
            "type": "nickname", "personality": 88, "name": "Doldrums", "species": 261, "where": "box", "box": 1,
            "box_slot": 1}}
    rec.around("nickname", {"name": "Doldrums"}, name)
    gifts = [e["data"] for e in events(d) if e["type"] == "gift" and e["data"]["personality"] == 88]
    assert len(gifts) == 1 and gifts[0]["where"] == "box" and gifts[0]["usable"] is False
    assert gifts[0]["counts"] is False and gifts[0]["nickname"] == "Doldrums"
    boxed = mon(88, species=261)
    boxed.nickname = "Doldrums"
    eng.pc_reader = lambda: {"boxes": [{"index": 0, "name": "BOX1", "mons": [{"slot": 0, "mon": boxed}]},
                                       {"index": 1, "name": "BOX2", "mons": []}]}       # the last box is the graveyard
    called = []
    cur["s"] = st(map_=(0, 16), party=full[:5])
    out = rec.around("pc_withdraw", {"box": 1, "box_slot": 1}, lambda: called.append(1) or {"status": "done"})
    assert not called and out["reason"] == "rule_blocked" and "D-177" in out["hint"]
    cur["s"] = st(map_=(0, 16), party=full[:5] + [boxed])     # withdrawn by hand
    rec.around("walk_to", {}, lambda: {"status": "done", "reason": "arrived"})
    assert len([e for e in events(d) if e["type"] == "gift" and e["data"]["personality"] == 88]) == 1


def _unnamed_pc_catch(tmp_path, monkeypatch, box_name):
    """A full party's catch sent to the PC unnamed (the ledger holds it unnamed); the box shows ``box_name``."""
    from pipeline.state import storage
    full = [mon(i) for i in range(1, 7)]
    rec, d, eng, cur = _drive(tmp_path)
    rec._trainer = False
    cur["s"] = st(map_=(0, 16), party=full)
    _enter_battle(rec, cur, wild_state(party=full))
    rec.around("catch", {"ball": "Poke Ball"}, lambda: {
        "status": "done", "reason": "caught", "lines": ["Gotcha! Poochyena was caught!"]})

    def no():
        cur["s"] = st(map_=(0, 16), party=full)
        return {"status": "done", "reason": "answered"}
    rec.around("answer_prompt", {"answer": "no"}, no)
    assert list(eng.ledger.unnamed) == [77]
    pc = lambda: {"current_box": 0, "boxes": [{"index": 0, "name": "BOX 1", "mons": [   # noqa: E731
        {"slot": 3, "mon": NS(personality=77, species=261, nickname=box_name)}]}]}
    monkeypatch.setattr(storage, "read_storage", lambda c, p, s: pc())
    eng.pc_reader = pc
    return rec, d, eng, cur, full


def test_a_repaired_name_is_never_the_default_name_of_an_unknown_species(tmp_path, monkeypatch):
    rec, d, eng, cur, _ = _unnamed_pc_catch(tmp_path, monkeypatch, "POOCHYENA")
    eng.species.pop(261)                                       # no species record: the default name reads as a name
    rec.around("pc_deposit", {}, lambda: {"status": "done", "reason": "deposited"})
    assert not [e for e in events(d) if e["type"] == "nickname"] and list(eng.ledger.unnamed) == [77]


def test_a_repaired_name_already_in_the_run_is_kept_and_noted(tmp_path, monkeypatch):
    rec, d, eng, cur, _ = _unnamed_pc_catch(tmp_path, monkeypatch, "squall")
    eng.ledger.apply({"id": "e1", "type": "nickname", "data": {"personality": 9, "species": 261, "name": "Squall"}})
    out = rec.around("pc_deposit", {}, lambda: {"status": "done", "reason": "deposited"})
    mine = [e for e in events(d) if e["id"] in out["event_ids"]]
    nick = [e["data"] for e in mine if e["type"] == "nickname"]
    notes = [e["data"] for e in mine if e["type"] == "rule_note" and e["data"]["note"] == "nickname_duplicate"]
    assert [n["name"] for n in nick] == ["squall"]
    assert notes == [{"note": "nickname_duplicate", "personality": 77, "name": "squall"}]


def test_a_name_that_went_in_but_lost_its_call_is_read_from_the_party(tmp_path, monkeypatch):
    """A `nickname` call that ended menu_desync: the name is on the party Pokémon, read from the state at hand."""
    rec, d, eng, cur, full = _unnamed_pc_catch(tmp_path, monkeypatch, "POOCHYENA")
    gale = mon(77, species=261)
    gale.nickname = "Gale"
    egg = mon(78, species=261)
    egg.nickname, egg.is_egg = "Egg", True
    eng.ledger.unnamed[78] = 261

    def desync():
        cur["s"] = st(map_=(0, 16), party=[full[0], gale, egg])
        return {"status": "interrupted", "reason": "menu_desync"}
    out = rec.around("nickname", {"name": "Gale"}, desync)
    nick = [e["data"] for e in events(d) if e["type"] == "nickname" and e["id"] in out["event_ids"]]
    assert nick == [{"personality": 77, "species": 261, "name": "Gale", "where": "party", "party_slot": 1,
                     "slots_from": 0, "source": "rules"}]
    assert list(eng.ledger.unnamed) == [78]


def _grind_three(tmp_path, open_before=False, trainer=False):
    """One grind call that played three wild battles: A won, B won with a faint of ours, C a shiny handed back."""
    rec, d, eng, cur = _drive(tmp_path)
    cur["s"] = st(map_=(0, 16), party=[mon(1), mon(2)])
    if open_before:          # a battle still open in the log whose end no call saw
        _enter_battle(rec, cur, st("battle", map_=(0, 16), party=[mon(1), mon(2)],
                                   enemy=[NS(species=280, level=2, personality=55, shiny=False)]))
        cur["s"] = st(map_=(0, 16), party=[mon(1), mon(2)])
    ours = {"personality": 1, "species_id": 280, "level": 5}
    hit_a = {"move": "Tackle", "side": "you", "source": "move"}
    hit_b = {"move": "Bite", "side": "foe", "source": "move"}
    evs = [{"type": "hits", "hits": [hit_a]},
           {"type": "ko", "hit": hit_a, "attacker": ours, "turn": 1, "personality": 77,
            "target": {"personality": 77, "species_id": 261, "level": 3}},
           {"type": "battle_end", "outcome": "won", "reason": "battle_won"},
           {"type": "faint", "hit": hit_b, "turn": 1, "personality": 2,
            "attacker": {"personality": 78, "species_id": 263, "level": 4},
            "target": {"personality": 2, "species_id": 280, "level": 5}},
           {"type": "hits", "hits": [hit_b]},
           {"type": "battle_end", "outcome": "won", "reason": "battle_won"}]

    if trainer:              # C is a trainer who spotted the player instead
        rec._screen = lambda c, p: NS(is_trainer=True)

    def grind():
        cur["s"] = st("battle", map_=(0, 16), party=[mon(1), mon(2, hp=0)],
                      enemy=[NS(species=290, level=4, personality=99, shiny=not trainer)])
        return {"status": "interrupted", "reason": "trainer_battle" if trainer else "shiny", "new_events": evs,
                "hint": "YOUNGSTER X would like to battle!" if trainer else ""}
    rec.around("grind", {"move": 0}, grind)
    _LAST["eng"] = eng
    return events(d)


_LAST: dict = {}


def test_a_grind_of_three_battles_puts_each_battles_events_inside_it_with_its_own_foe(tmp_path):
    ev = _grind_three(tmp_path)
    seq = [e["type"] for e in ev if e["type"] in ("battle_start", "ko", "faint", "battle_end", "turn")]
    assert seq == ["battle_start", "turn", "ko", "battle_end", "battle_start", "faint", "turn", "battle_end",
                   "battle_start"], seq
    starts = [e["data"] for e in ev if e["type"] == "battle_start"]
    assert [s["opponent"][0]["species"] for s in starts] == [261, 263, 290]
    assert starts[0]["foe_from"] == starts[1]["foe_from"] == "events" and "foe_from" not in starts[2]
    assert starts[2]["began_in"] == "grind" and "began_in" not in starts[0]
    enc = [e["data"] for e in ev if e["type"] == "encounter"]
    assert [(x["species"], x["verdict"]) for x in enc][0] == (261, "counts")
    assert [x["species"] for x in enc] == [261, 263, 290] and enc[2]["verdict"] == "shiny"
    assert not enc[0]["shiny"] and not enc[1]["shiny"]
    f = next(e for e in ev if e["type"] == "faint")
    death = next(e for e in ev if e["type"] == "death")
    assert death["data"]["personality"] == 2 and death["data"]["cause_event"] == f["id"]


def test_a_battle_whose_end_no_call_saw_is_never_closed_with_a_later_battles_outcome(tmp_path):
    ev = _grind_three(tmp_path, open_before=True)
    ends = [e["data"] for e in ev if e["type"] == "battle_end"]
    assert len(ends) == 3 and ends[0]["outcome"] == "unknown" and ends[0].get("late") is True
    assert [e["type"] for e in ev if e["type"] in ("battle_start", "battle_end")] == \
        ["battle_start", "battle_end"] * 3 + ["battle_start"]


def test_the_battle_learns_skip_and_the_field_learns_skip_are_logged(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    _enter_battle(rec, cur)
    rec.around("battle_turn", {"action": {"advance": True}}, lambda: {
        "status": "done", "reason": "turn", "new_events": [{"type": "move_skipped", "move": "Ember", "reason": "keep"}]})
    cur["s"] = st(map_=(0, 16))
    rec.around("learn_move", {"forget": None}, lambda: {"status": "skipped", "new_events": [
        {"type": "move_skipped", "move": "Rock Tomb", "slot": 1, "personality": 11, "item": "TM39"}]})
    sk = [e["data"] for e in events(d) if e["type"] == "move_skipped"]
    assert sk[0] == {"move": "Ember", "reason": "keep", "personality": None, "unknown": ["personality"]}
    assert sk[1] == {"move": "Rock Tomb", "slot": 0, "personality": 11, "item": "TM39", "slots_from": 0}


def _refold_equals_live(eng):
    """The whole ledger re-folded from the log equals the live one (a restart rebuilds the same rules state)."""
    def norm(led):       # the tail holds events: live ones carry only id/type/data, the log's add ts and frame
        v = dict(vars(led))
        if v.get("tail"):
            v["tail"] = {**v["tail"], "end": v["tail"]["end"].get("id"), "faints": [f.get("id") for f in v["tail"]["faints"]]}
        v["_battle_faints"] = [f.get("id") for f in v["_battle_faints"]]
        return v
    live = norm(eng.ledger)
    eng.reload()
    refold = norm(eng.ledger)
    diff = {k: (live[k], refold.get(k)) for k in live if live[k] != refold.get(k)}
    assert not diff, diff


@pytest.mark.parametrize("trainer", [False, True])
def test_a_ledger_rebuilt_after_a_three_battle_grind_equals_the_live_one(tmp_path, trainer):
    _grind_three(tmp_path, trainer=trainer)
    _refold_equals_live(_LAST["eng"])


def _grind_then(rec, cur, evs, after_state, reason, hint=""):
    def grind():
        cur["s"] = after_state
        return {"status": "interrupted", "reason": reason, "hint": hint, "new_events": evs}
    rec.around("grind", {"move": 0}, grind)


def _ko_ev(p, sp):
    return {"type": "ko", "hit": {"move": "Tackle", "side": "you", "source": "move"}, "turn": 1, "personality": p,
            "attacker": {"personality": 1, "species_id": 280, "level": 5}, "target": {"personality": p, "species_id": sp, "level": 3}}


WON = {"type": "battle_end", "outcome": "won", "reason": "battle_won"}


def test_a_grind_that_ends_in_a_trainer_battle_keeps_it_a_trainer_battle_after_a_restart(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    rec._screen = lambda c, p: NS(is_trainer=True)
    _grind_then(rec, cur, [_ko_ev(77, 261), WON, _ko_ev(78, 263), WON],
                st("battle", map_=(0, 16), enemy=[NS(species=290, level=4, personality=99, shiny=False)]),
                "trainer_battle", "YOUNGSTER X would like to battle!")
    _refold_equals_live(eng)
    rec.around("battle_turn", {"action": {"move": 0}}, lambda: (cur.__setitem__("s", st(map_=(0, 16))), {
        "status": "done", "reason": "battle_won", "new_events": [_ko_ev(99, 290), WON]})[1])
    assert len(eng.ledger.trainer_battles) == 1
    _refold_equals_live(eng)
    assert len(eng.ledger.trainer_battles) == 1


def test_a_grind_stopped_at_a_prompt_on_the_battle_screen_starts_no_third_battle(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    lvl = {"type": "level_up", "mon": "N1", "level": 6}
    _grind_then(rec, cur, [_ko_ev(77, 261), WON, _ko_ev(78, 263), WON, lvl],
                st("battle", map_=(0, 16), enemy=[NS(species=263, level=3, personality=78, shiny=False)]),
                "choice_prompt")
    ev = events(d)
    assert [e["type"] for e in ev].count("battle_start") == 2 and [e["type"] for e in ev].count("encounter") == 2
    assert not eng.ledger.battle_open
    _refold_equals_live(eng)


def test_a_death_after_the_next_battles_start_names_its_own_battles_trainer(tmp_path):
    from pipeline.nuzlocke.engine import RulesEngine
    eng = RulesEngine.__new__(RulesEngine)
    eng._ledger = NS(last_battle={"kind": "trainer", "trainer": "NEXT ONE"})
    c = RulesEngine._cause(eng, {"battle_kind": "wild", "trainer": None, "hit": {}}, False)
    assert c["battle"] == "wild" and c["trainer"] is None


def test_a_battle_started_from_a_non_grind_calls_events_takes_its_kind_from_its_end_or_says_unknown(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    rec._open()
    rec._start_from_events("interact", [{"type": "battle_end", "outcome": "ran"}], None, st(), [])
    assert rec._battle_data["kind"] == "wild"
    rec._open_battle = None
    rec._start_from_events("interact", [_ko_ev(5, 261), WON], None, st(), [])
    assert rec._battle_data["kind"] is None and "kind" in rec._battle_data["unknown"]


@pytest.mark.parametrize("next_tool", ["learn_move", "answer_prompt", "advance_dialog", "battle_turn"])
@pytest.mark.parametrize("restart", [False, True])
def test_the_battle_a_grind_ended_is_not_started_again_by_the_call_after_its_prompt(tmp_path, next_tool, restart):
    rec, d, eng, cur = _drive(tmp_path)
    lvl = {"type": "level_up", "mon": "N1", "level": 6}
    b_screen = st("battle", map_=(0, 16), enemy=[NS(species=263, level=3, personality=78, shiny=False)])
    _grind_then(rec, cur, [_ko_ev(77, 261), WON, _ko_ev(78, 263), WON, lvl], b_screen, "choice_prompt")
    _refold_equals_live(eng)
    if restart:                       # a new server: the recorder re-derives from the log
        rec._visited = None
        rec._ended_foes = set()
    evo = {"type": "evolution", "decision": "allow", "personality": 1, "to_species": 281} if next_tool == "battle_turn" else None

    def answer():
        cur["s"] = st(map_=(0, 16))
        return {"status": "done", "reason": "learned", "new_events": [evo] if evo else []}
    rec.around(next_tool, {}, answer)
    _refold_equals_live(eng)
    rec.around("walk_to", {}, lambda: {"status": "done", "reason": "reached"})
    t = [e["type"] for e in events(d)]
    assert t.count("battle_start") == 2 and t.count("encounter") == 2 and not eng.ledger.battle_open
    _refold_equals_live(eng)


def test_an_old_logs_unread_catch_closes_its_window_by_the_two_call_rule():
    from pipeline.nuzlocke.ledger import RunLedger
    old = [{"id": "e1", "type": "encounter", "data": {"species": 10, "area_key": "route-101"}},
           {"id": "e2", "type": "catch", "data": {"encounter": "e1", "species": 10, "personality": None}},
           {"id": "e3", "type": "goal_end", "data": {}}]
    led = RunLedger.from_events(old)
    assert led.catch_unread is not None
    led.apply({"id": "e4", "type": "goal_end", "data": {}})
    assert led.catch_unread is None
    new = [{**old[0], "data": {**old[0]["data"], "battle_start": "e0"}}, *old[1:],
           {"id": "e4", "type": "goal_end", "data": {}}]
    assert RunLedger.from_events(new).catch_unread is not None      # closed only by its note


def test_the_rules_fold_a_catch_as_it_was_logged(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    data = {"encounter": None, "species": 10, "personality": None, "level": 3}
    eid = rec.emit("catch", data, source="rules", state=st(map_=(0, 16)))      # the engine's put: emit, then fold
    eng.ledger.apply({"id": eid, "type": "catch", "data": data})
    assert "shiny" in eng.ledger.catch_unread
    _refold_equals_live(eng)


def _p77():
    return NS(personality=77, species=261, nickname="POOCHYENA", level=3, hp=10, max_hp=10, status=0,
              moves=[33, 0, 0, 0], pp=[35, 0, 0, 0])


def _catch_first_in_an_unlogged_battle(rec, cur):
    cur["s"] = wild_state()          # the battle is on; no call logged its start

    def catch():
        cur["s"] = st(map_=(0, 16), party=[mon(1), _p77()])
        return {"status": "done", "reason": "caught",
                "new_events": [{"type": "battle_end", "outcome": "caught", "reason": "caught"}]}
    rec.around("catch", {"ball": "Poke Ball"}, catch)


def test_a_battle_whose_start_was_not_logged_is_judged_once(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    _catch_first_in_an_unlogged_battle(rec, cur)
    ev = events(d)
    assert "illegal_catch" not in [e["data"].get("note") for e in ev if e["type"] == "rule_note"]
    assert [e["type"] for e in ev].count("encounter") == 1
    _refold_equals_live(eng)


def test_a_restart_after_a_battle_judged_before_its_late_start_writes_no_second_catch(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    _catch_first_in_an_unlogged_battle(rec, cur)
    rec._visited = None          # a server restart: the recorder and the engine re-fold the log
    eng.reload()
    rec.around("walk_to", {}, lambda: {"status": "done", "reason": "reached"})
    assert [e["type"] for e in events(d)].count("catch") == 1


def test_the_foes_of_a_closed_battle_rebuilt_after_a_restart_equal_the_live_ones(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    _enter_battle(rec, cur)
    _ko(rec)

    def win():
        cur["s"] = st(map_=(0, 16))
        return {"status": "done", "reason": "battle_won",
                "new_events": [{"type": "battle_end", "outcome": "won", "reason": "battle_won"}]}
    rec.around("battle_turn", {"action": {"move": 0}}, win)
    rec.around("walk_to", {}, lambda: {"status": "done", "reason": "reached"})
    live = set(rec._ended_foes)
    rec._rebuild()
    assert rec._ended_foes == live == set()


@pytest.mark.parametrize("ends_in", ["overworld", "battle"])
def test_a_trainer_battle_fought_inside_one_press_buttons_call_keeps_its_kind(tmp_path, ends_in):
    rec, d, eng, cur = _drive(tmp_path)
    rec._screen = lambda c, p: NS(is_trainer=True, text="")

    def press():
        cur["s"] = st(map_=(0, 16)) if ends_in == "overworld" else wild_state_of(90)    # a later battle is on
        return {"status": "done", "new_events": [_ko_ev(77, 261), WON]}
    rec.around("press_buttons", {"seq": "A"}, press)
    first = next(e for e in events(d) if e["type"] == "battle_start")["data"]
    # out of battle, gBattleTypeFlags still holds this battle's kind; in a later battle it is that one's: unknown
    assert first["kind"] == ("trainer" if ends_in == "overworld" else None)
    if ends_in == "overworld":
        assert eng.ledger.trainer_battles and "unknown" not in first
    _refold_equals_live(eng)


@pytest.mark.parametrize("next_tool", ["learn_move", "advance_dialog"])
def test_a_new_battle_entered_in_the_call_that_leaves_a_grind_prompt_starts_in_that_call(tmp_path, next_tool):
    rec, d, eng, cur = _drive(tmp_path)
    lvl = {"type": "level_up", "mon": "N1", "level": 6}
    b_screen = st("battle", map_=(0, 16), enemy=[NS(species=263, level=3, personality=78, shiny=False)])
    _grind_then(rec, cur, [_ko_ev(77, 261), WON, _ko_ev(78, 263), WON, lvl], b_screen, "choice_prompt")

    def answer():
        cur["s"] = wild_state_of(90)          # the prompt closed and a new wild battle began
        return {"status": "done", "reason": "learned", "new_events": []}
    out = rec.around(next_tool, {}, answer)
    starts = [e for e in events(d) if e["type"] == "battle_start"]
    assert len(starts) == 3 and starts[-1]["id"] in out["event_ids"]
    assert starts[-1]["data"]["opponent"][0]["personality"] == 90 and not starts[-1]["data"].get("late")
    _refold_equals_live(eng)


def test_an_old_logs_open_encounter_with_another_foe_does_not_keep_the_next_battle_unjudged(tmp_path):
    """Fix-wave review: an open encounter from a log written before the battle_start link (no battle_start key) made
    the next battle's start skip its verdict, so that area was never spent."""
    from pipeline.run.events import EventLog

    rec, d, eng, cur = _drive(tmp_path)
    with EventLog(d / "events.jsonl") as log:       # an old log: an encounter with no battle_start, left open
        log.append("encounter", {"personality": 5, "species": 261, "verdict": "counts", "uses_area": False})
    eng.reload()
    assert eng.ledger.open_encounter is not None
    _enter_battle(rec, cur, wild_state_of(90))
    enc = [e["data"] for e in events(d) if e["type"] == "encounter"]
    assert [e["personality"] for e in enc] == [5, 90]


# a game with its own Nuzlocke mode boxes the fallen as the battle ends and, after a loss, puts another in the party
def _boxes(*mons):
    return lambda: {"boxes": [{"index": 0, "name": "BOX1", "mons": [{"slot": i, "mon": m} for i, m in enumerate(mons)]}]}


def _late_end(tmp_path, party, end_party, boxed, dead=()):
    rec, d, eng, cur = _drive(tmp_path)
    rec._trainer = False
    cur["s"] = st(map_=(0, 16), party=party)
    _enter_battle(rec, cur, wild_state(party=party))
    for p in dead:
        eng.ledger.apply({"id": "e0", "type": "death", "data": {"personality": p, "species": 280}})
    eng.pc_reader = _boxes(*boxed)
    return _finish_in(rec, cur, st(map_=(0, 16), party=end_party))["outcome"], [e["type"] for e in events(d)], d


def test_late_close_is_lost_when_the_game_boxed_the_whole_party(tmp_path):
    for sub, newcomer in (("empty", []), ("boxed", [mon(5)]), ("made-up", [mon(6, species=19, level=1)])):
        (tmp_path / sub).mkdir()
        outcome, t, d = _late_end(tmp_path / sub, [mon(1), mon(2)], newcomer, [mon(1, hp=0), mon(2, hp=0)])
        assert outcome == "lost" and "catch" not in t, sub
        assert t.count("whiteout") == t.count("run_end") == 1 and "gift" not in t[t.index("battle_end"):], sub
        assert [e["data"]["personality"] for e in events(d) if e["type"] == "death"] == [1, 2], sub


def test_late_close_is_lost_when_an_earlier_fallen_is_only_in_the_ledger(tmp_path):
    outcome, t, _ = _late_end(tmp_path, [mon(1), mon(2, hp=0)], [mon(5)], [mon(1, hp=0)], dead=(2,))
    assert outcome == "lost" and "catch" not in t


def test_late_close_beside_a_boxed_fallen_member_still_reads_a_real_catch_and_never_a_loss(tmp_path):
    for sub, end_party, want in (("caught", [mon(1), mon(77, species=261)], "caught"), ("alone", [mon(1)], "unknown")):
        (tmp_path / sub).mkdir()
        outcome, t, d = _late_end(tmp_path / sub, [mon(1), mon(2)], end_party, [mon(2, hp=0)])
        assert outcome == want and "whiteout" not in t, sub
        assert [e["data"]["personality"] for e in events(d) if e["type"] == "death"] == [2], sub
        assert [e["data"]["personality"] for e in events(d) if e["type"] == "catch"] == [77] * (want == "caught"), sub


def test_late_close_with_the_party_deposited_alive_is_not_lost(tmp_path):
    outcome, t, _ = _late_end(tmp_path, [mon(1), mon(2)], [mon(5)], [mon(1), mon(2, hp=0)])
    assert outcome != "lost" and "whiteout" not in t


def test_late_close_with_every_member_gone_and_the_pc_unread_is_unknown_and_no_catch(tmp_path):
    def unread():
        raise OSError("the PC is unread")
    for sub, end_party, want in (("gone", [mon(5)], "unknown"), ("caught", [mon(1), mon(2), mon(77, species=261)], "caught")):
        (tmp_path / sub).mkdir()
        rec, d, eng, cur = _drive(tmp_path / sub)
        rec._trainer = False
        cur["s"] = st(map_=(0, 16), party=[mon(1), mon(2)])
        _enter_battle(rec, cur, wild_state(party=[mon(1), mon(2)]))
        eng.pc_reader = unread
        assert _finish_in(rec, cur, st(map_=(0, 16), party=end_party))["outcome"] == want
        assert [e["type"] for e in events(d)].count("catch") == (want == "caught")


@pytest.mark.parametrize("tool", ["grind", "travel_to"])
def test_a_stop_read_in_an_inner_call_is_told_once_in_the_outer_result(tmp_path, tool):
    """grind and travel_to log each inner battle call through PART and drop its rules block: the news still comes out."""
    from pipeline.exec.grind import GrindMixin
    rec, d, eng, cur = _drive(tmp_path)
    told = lambda r: [w for w in r["rules"]["warnings"] if w.startswith("read just now")]      # noqa: E731
    at_cap = wild_state(party=[mon(1, level=15)])
    at_cap.badges = []
    _enter_battle(rec, cur, at_cap)
    page = {"status": "done", "reason": "turn", "hint": "N1 gained 0 Exp. Points!", "state_summary": {}}

    def outer(raises=False):
        for _ in range(2):
            GrindMixin._part("battle_turn", {"action": {"move": 0}}, dict(page))
        if raises:
            raise OSError("bridge")
        return {"status": "done", "reason": "max_battles", "new_events": []}
    r = rec.around(tool, {}, outer)
    assert "record_error" not in r and len(told(r)) == 1, r
    assert [e["data"]["stops"] for e in events(d) if e["type"] == "rule_note"] == [True]
    for again in (tool, "battle_turn", "walk_to"):
        assert not told(rec.around(again, {}, outer if again == tool else lambda: dict(page)))

    (tmp_path / "b").mkdir()                                        # a call that raised leaves nothing to a later one
    rec, d, eng, cur = _drive(tmp_path / "b")
    _enter_battle(rec, cur, at_cap)
    with pytest.raises(OSError):
        rec.around(tool, {}, lambda: outer(raises=True))
    assert not told(rec.around("walk_to", {}, lambda: {"status": "done", "reason": "reached"}))
