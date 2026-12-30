import json
from types import SimpleNamespace as NS

import pytest

from pipeline.run.context import RunRef
from pipeline.run.events import EventLog
from pipeline.run.recorder import Recorder

BOSSES = {"segments": [{"cap": 15}, {"cap": 20}]}
AREAS = {"areas": [{"id": "route-101", "name": "Route 101", "maps": ["0.16"]}]}
MAPS = [{"group": 0, "num": 16, "mapsec_name": "Route 101"}, {"group": 0, "num": 9, "mapsec_name": "Home"}]


class Tables:
    def species(self, i):
        return NS(name=f"S{i}")

    def move(self, i):
        return NS(name=f"M{i}")

    def evolutions(self, i):                     # every species evolves into the next id, 280 also into 292
        return [{"method": 4, "param": 16, "target": i + 1}] + ([{"method": 4, "param": 20, "target": 292}] * (i == 280))


def mon(p, species=280, hp=20, level=5):
    return NS(personality=p, species=species, nickname=f"N{p}", level=level, hp=hp, max_hp=20, status=0,
              moves=[33, 0, 0, 0], pp=[35, 0, 0, 0])


def st(mode="overworld", map_=(0, 9), xy=(1, 1), party=None, enemy=None, frame=1):
    return NS(frame=frame, mode=mode, map_group=map_[0], map_num=map_[1], x=xy[0], y=xy[1],
              party=[mon(1)] if party is None else party, enemy_party=enemy, text="",
              summary=lambda: {"mode": mode})


class Client:
    def __init__(self):
        self.shots = []

    def screenshot(self, path):
        path.write_bytes(b"png")
        self.shots.append(path)
        return path


def make(tmp_path, states, run=True):
    seq = list(states)
    last = {"s": seq[0]}

    def reader(c, p):
        if seq:
            last["s"] = seq.pop(0)
        return last["s"]

    ref = RunRef("rom", "run-001", tmp_path / "run") if run else None
    rec = Recorder(Client(), None, Tables(), ref,
                   extracted={"bosses": BOSSES, "areas": AREAS, "maps": MAPS}, reader=reader)
    return rec, tmp_path / "run"


def events(d):
    return [json.loads(x) for x in (d / "events.jsonl").read_text().splitlines()]


def types(d):
    return [e["type"] for e in events(d)]


def test_no_run_refuses_play_tools(tmp_path):
    rec, d = make(tmp_path, [st()], run=False)
    called = []
    out = rec.around("walk_to", {}, lambda: called.append(1) or {})
    assert out["status"] == "failed" and out["reason"] == "no_run" and not called
    assert rec.narrate("x")["reason"] == "no_run"


def test_goal_end_on_error(tmp_path):
    rec, d = make(tmp_path, [st()])

    def boom():
        raise OSError("bridge down")

    with pytest.raises(OSError):
        rec.around("walk_to", {"x": 1}, boom)
    ev = events(d)
    assert [e["type"] for e in ev] == ["goal_start", "goal_end"]
    assert ev[1]["data"]["status"] == "error" and "bridge down" in ev[1]["data"]["reason"]


def test_result_unchanged_plus_event_ids_and_state(tmp_path):
    rec, d = make(tmp_path, [st(), st()])
    res = {"status": "done", "reason": "reached", "steps": 3}
    out = rec.around("walk_to", {"x": 2, "y": 2}, lambda: dict(res))
    assert {k: out[k] for k in res} == res
    assert out["event_ids"] == ["e000001", "e000002"]
    s = json.loads((d / "state.json").read_text())
    assert s["last_event_id"] == "e000002" and s["goal"]["tool"] == "walk_to" and s["map"] == [0, 9]


def test_map_change_first_visit_with_shot(tmp_path):
    rec, d = make(tmp_path, [st(), st(map_=(0, 16))])
    out = rec.around("walk_to", {}, lambda: {"status": "done", "reason": "reached"})
    me = [e for e in events(d) if e["type"] == "map_enter"][0]
    assert me["data"]["first_visit"] is True and me["map_name"] == "Route 101"
    assert me["shot"] == f"shots/{me['id']}.png" and (d / me["shot"]).exists()


def test_revisit_has_no_shot(tmp_path):
    rec, d = make(tmp_path, [st(), st(map_=(0, 16)), st(map_=(0, 16)), st(map_=(0, 9)), st(map_=(0, 9)),
                             st(map_=(0, 9)), st(map_=(0, 16))])
    for _ in range(3):
        rec.around("walk_to", {}, lambda: {"status": "done", "reason": "reached"})
    mes = [e for e in events(d) if e["type"] == "map_enter"]
    assert [m["data"]["first_visit"] for m in mes] == [True, False, False][:len(mes)]
    assert "shot" not in mes[-1]


def test_dialogue_lines(tmp_path):
    rec, d = make(tmp_path, [st(), st()])
    rec.around("interact", {}, lambda: {"status": "done", "reason": "dialogue_end", "text": "Hi!\nBye."})
    dl = [e for e in events(d) if e["type"] == "dialogue"][0]
    assert dl["data"]["lines"] == ["Hi!", "Bye."]


def test_step_stopped_by_dialogue_logs_it_and_a_hint_is_not_dialogue(tmp_path):
    rec, d = make(tmp_path, [st(), st(), st(), st()])
    rec.around("step", {}, lambda: {"status": "interrupted", "reason": "trainer_ahead", "hint": "a trainer sees x"})
    rec.around("step", {}, lambda: {"status": "interrupted", "reason": "dialogue", "hint": "Wait up!"})
    assert [e["data"]["lines"] for e in events(d) if e["type"] == "dialogue"] == [["Wait up!"]]


def test_a_tools_own_hint_is_never_logged_as_dialogue(tmp_path):       # task 30 fault 12
    from pipeline.exec.dialogue import UNKNOWN_SCREEN_HINT
    rec, d = make(tmp_path, [st()] * 12)
    rec.around("choose", {"option": 0}, lambda: {"status": "interrupted", "reason": "naming_keyboard",
                                                 "hint": "the naming keyboard is open: call nickname(name)"})
    rec.around("advance_dialog", {}, lambda: {"status": "interrupted", "reason": "script_lock",
                                              "hint": "Ahoy there!\n" + UNKNOWN_SCREEN_HINT})
    rec.around("travel_to", {}, lambda: {"status": "interrupted", "reason": "dialogue", "hint":
                                         'on screen: "Halt!\nNo one passes."; the walk stopped at (3, 4) on its way to (5, 6)'})
    rec.around("advance_dialog", {}, lambda: {"status": "interrupted", "reason": "naming_keyboard", "text": "Name it?",
                                              "hint": "the naming keyboard is open: call nickname(name)"})
    assert [e["data"]["lines"] for e in events(d) if e["type"] == "dialogue"] == [
        ["Ahoy there!"], ["Halt!", "No one passes."], ["Name it?"]]


def test_buy_sell_and_the_pc_tools_log_the_dialogue_their_walk_stopped_for(tmp_path):
    tools = ("buy", "sell", "pc_deposit", "pc_withdraw", "pc_move", "bury", "bench", "unbench")
    rec, d = make(tmp_path, [st()] * (4 * len(tools)))
    for tool in tools:
        rec.around(tool, {}, lambda: {"status": "failed", "reason": "blocked", "hint": "in the way"})
        rec.around(tool, {}, lambda tool=tool: {"status": "interrupted", "reason": "dialogue", "hint": f"{tool} talk"})
    assert [e["data"]["lines"] for e in events(d) if e["type"] == "dialogue"] == [[f"{t} talk"] for t in tools]


def test_battle_flow(tmp_path):
    rec, d = make(tmp_path, [st(), st("battle", enemy=[mon(9, 261, level=3)]),
                             st("battle"), st("battle"), st(), st()])
    rec.around("walk_to", {}, lambda: {"status": "interrupted", "reason": "battle",
                                       "hint": "battle started: call battle_turn"})
    prev = {"mine": [{"name": "Tackle", "minPct": 10, "maxPct": 20, "expected_pct": 15}]}
    rec.around("battle_turn", {"action": {"advance": True}}, lambda: {
        "status": "done", "reason": "turn", "state_summary": prev, "new_events": []})
    rec.around("battle_turn", {"action": {"move": 0}, "reason": "Tackle kills it"}, lambda: {
        "status": "done", "reason": "battle_won", "state_summary": {},
        "new_events": [{"type": "level_up", "mon": "N1", "level": 6}, {"type": "battle_end", "outcome": "won"}]})
    ev = events(d)
    t = [e["type"] for e in ev]
    for want in ("battle_start", "turn", "level_up", "battle_end", "decision"):
        assert want in t, t
    bs = next(e for e in ev if e["type"] == "battle_start")
    assert bs["shot"] and bs["data"]["opponent"][0]["species"] == 261
    be = next(e for e in ev if e["type"] == "battle_end")
    assert be["shot"]
    dec = next(e for e in ev if e["type"] == "decision")
    assert dec["source"] == "claude" and dec["data"]["reason"] == "Tackle kills it"
    assert dec["data"]["context"]["preview"] == prev
    assert dec["data"]["options"][0]["numbers"]["expected_pct"] == 15
    assert dec["data"]["chosen"] == {"action": {"move": 0}}


def test_party_change(tmp_path):
    rec, d = make(tmp_path, [st(), st(party=[mon(1), mon(2, 25)])])
    rec.around("catch", {"ball": "x"}, lambda: {"status": "done", "reason": "caught"})
    pc = next(e for e in events(d) if e["type"] == "party_change")
    assert pc["data"]["added"][0]["species"] == 25 and pc["data"]["removed"] == []


def test_party_reorder(tmp_path):
    rec, d = make(tmp_path, [st(party=[mon(1), mon(2)]), st(party=[mon(2), mon(1)])])
    rec.around("choose", {"option": 0}, lambda: {"status": "done", "reason": "x"})
    pc = next(e for e in events(d) if e["type"] == "party_change")
    assert pc["data"]["reordered"] is True


def test_press_buttons_manual_input(tmp_path):
    rec, d = make(tmp_path, [st(), st()])
    rec.around("press_buttons", {"seq": [{"keys": ["A"]}]}, lambda: {"frame": 5, "state": {}})
    mi = next(e for e in events(d) if e["type"] == "manual_input")
    assert mi["data"]["seq"] == [{"keys": ["A"]}] and mi["data"]["frame"] == 5


def test_operator_input_is_attributed_and_marks_open_battle_history_incomplete(tmp_path):
    from pipeline.run.recorder import open_battle_log

    rec, d = make(tmp_path, [st(), st()])
    args = {"seq": [{"keys": ["A"]}], "operator": True, "reason": "clear dialogue"}
    rec.around("press_buttons", args, lambda: {"frame": 5, "state": {}})
    manual = next(e for e in events(d) if e["type"] == "manual_input")
    assert manual["source"] == "user" and manual["data"]["reason"] == "clear dialogue"
    battle = [{"type": "battle_start", "data": {"kind": "trainer"}}, manual]
    assert open_battle_log(battle)["complete"] is False


def test_narrate(tmp_path):
    rec, d = make(tmp_path, [st()])
    out = rec.narrate("Here we go", "tense")
    e = events(d)[0]
    assert out["event_id"] == e["id"] and e["type"] == "narration" and e["source"] == "claude"
    assert e["data"] == {"text": "Here we go", "mood": "tense"}


def test_record_error_never_raises(tmp_path):
    rec, d = make(tmp_path, [st(), st()])
    rec.client.screenshot = None  # shots are best effort
    rec.tables = None
    rec.profile = None
    out = rec.around("walk_to", {}, lambda: {"status": "done"})
    assert out["status"] == "done"


def test_save_hook_value_on_event(tmp_path):
    rec, d = make(tmp_path, [st(), st()])
    rec.saves = NS(checkpoint=lambda t, eid, kind=None: f"goal-{eid}.ss0")
    rec.around("walk_to", {}, lambda: {"status": "done"})
    assert events(d)[0]["save"] == "goal-e000001.ss0"


def test_mcp_tools_wired(monkeypatch, tmp_path):
    from pipeline import mcp_server
    from pipeline.run import context

    mcp_server._ctx.clear()
    ex = NS(walk_to=lambda x, y, avoid_grass=True, fight_trainers=False, confirm=False, detour_limit=1.5, onto_trigger=False: {"status": "done", "reason": "reached"})
    mcp_server._ctx.update(client=Client(), profile=None, executor=ex)
    out = mcp_server.walk_to(1, 2, reason="because")
    assert out["status"] == "done" and out["event_ids"]
    assert mcp_server.narrate("hi")["status"] == "done"
    ev = events(tmp_path / "run")
    assert {"goal_start", "decision", "goal_end", "narration"} <= {e["type"] for e in ev}
    monkeypatch.setattr(context, "active_run", lambda: None)
    mcp_server._ctx.pop("recorder", None)
    assert mcp_server.walk_to(1, 2)["reason"] == "no_run"
    mcp_server._ctx.clear()


@pytest.mark.parametrize("trainer,kind", [(True, "trainer"), (False, "wild")])
def test_battle_start_kind_and_save_hook(tmp_path, trainer, kind):
    rec, d = make(tmp_path, [st(), st("battle", enemy=[mon(9, 261, level=3)])])
    rec._screen = lambda c, p: NS(is_trainer=trainer)
    calls = []
    rec.saves = NS(checkpoint=lambda t, eid, kind=None: calls.append((t, kind)) or None)
    hint = "battle started: x\nYOUNGSTER CALVIN would like to battle!"
    rec.around("walk_to", {}, lambda: {"status": "interrupted", "reason": "battle", "hint": hint})
    bs = next(e for e in events(d) if e["type"] == "battle_start")
    assert bs["data"]["kind"] == kind
    assert ("battle_start", kind) in calls
    assert bs["data"].get("trainer") == "YOUNGSTER CALVIN"


def test_wild_battle_during_walk_unknown_mode(tmp_path):
    rec, d = make(tmp_path, [st(), st("unknown"), st("battle"), st("battle"), st(), st()])
    rec._screen = lambda c, p: NS(is_trainer=False, mode="battle")
    rec.around("walk_to", {}, lambda: {"status": "interrupted", "reason": "script_lock"})
    rec.around("battle_turn", {"action": {"run": True}}, lambda: {
        "status": "done", "reason": "battle_won", "new_events": [{"type": "battle_end", "outcome": "ran"}]})
    t = types(d)
    assert t.index("battle_start") < t.index("battle_end") and t.count("battle_start") == 1
    bs = next(e for e in events(d) if e["type"] == "battle_start")
    assert bs["data"]["kind"] == "wild" and bs["shot"] and "late" not in bs["data"]


def test_battle_end_without_start_writes_late_start(tmp_path):
    rec, d = make(tmp_path, [st("battle"), st()])
    rec._screen = lambda c, p: NS(is_trainer=False, mode=None)
    rec.around("battle_turn", {}, lambda: {"status": "done", "reason": "battle_won",
                                           "new_events": [{"type": "battle_end", "outcome": "won"}]})
    t = types(d)
    assert t.index("battle_start") < t.index("battle_end")
    assert events(d)[t.index("battle_start")]["data"]["late"] is True


def test_failed_goal_without_change_drops_save(tmp_path):
    rec, d = make(tmp_path, [st(), st()])
    dropped = []
    rec.saves = NS(checkpoint=lambda t, eid, kind=None: f"saves/goal-{eid}.ss0",
                   drop_goal=lambda eid: dropped.append(eid) or True)
    rec.around("walk_to", {}, lambda: {"status": "failed", "reason": "unreachable", "steps": 0})
    ev = events(d)
    assert dropped == ["e000001"] and ev[0]["save"] and ev[-1]["data"]["save_dropped"] is True
    rec2, d2 = make(tmp_path / "b", [st(), st(xy=(2, 1))])
    rec2.saves = NS(checkpoint=lambda t, eid, kind=None: "x", drop_goal=lambda eid: dropped.append("no") or True)
    rec2.around("walk_to", {}, lambda: {"status": "failed", "reason": "blocked", "steps": 1})
    assert "no" not in dropped and "save_dropped" not in events(d2)[-1]["data"]


def test_failed_goal_end_keeps_hint_and_menu_facts(tmp_path):
    """tides-04 e000994: the goal_end of a menu_desync had no hint and no screen read, so the cause was not in the log."""
    rec, d = make(tmp_path, [st(), st()])
    facts = {"screen": "party_menu", "entries": ["SUMMARY", "CANCEL", "EDIT STATS"]}
    rec.around("party_order", {}, lambda: {"status": "interrupted", "reason": "menu_desync", "steps": 7,
                                           "hint": "open the slot's submenu: ...", "menu": facts})
    rec.around("walk_to", {}, lambda: {"status": "done", "reason": "reached", "steps": 1, "hint": "x"})
    ends = [e["data"] for e in events(d) if e["type"] == "goal_end"]
    assert ends[0]["hint"].startswith("open the slot's submenu") and ends[0]["menu"] == facts
    assert "hint" not in ends[1] and "menu" not in ends[1]


def test_savepolicy_drop_goal_only_goal(tmp_path):
    from pipeline.run.saves import SavePolicy
    sp = SavePolicy(NS(save_state=lambda p: open(p, "wb").write(b"s")), tmp_path)
    sp.at_goal_start("e000001")
    sp.before_trainer_battle("e000002")
    assert sp.drop_goal("e000001") and not sp.drop_goal("e000002")
    assert (tmp_path / "saves" / "battle-e000002.ss0").exists()


def test_first_visit_false_for_start_map_and_restart_state(tmp_path):
    rec, d = make(tmp_path, [st(), st(map_=(0, 16))])
    rec.around("walk_to", {}, lambda: {"status": "done"})
    rec.log.close()
    rec2, _ = make(tmp_path, [st(map_=(0, 16)), st(map_=(0, 9))])
    rec2.run = rec.run
    rec2.around("walk_to", {}, lambda: {"status": "done"})
    mes = [e for e in events(d) if e["type"] == "map_enter"]
    assert [m["data"]["first_visit"] for m in mes] == [True, False]


def test_state_survives_restart(tmp_path):
    rec, d = make(tmp_path, [st(), st("battle", enemy=[mon(9)]), st("battle"), st("battle")])
    rec._screen = lambda c, p: NS(is_trainer=False, mode="battle")
    rec.around("walk_to", {}, lambda: {"status": "interrupted", "reason": "battle"})
    prev = {"mine": [{"name": "Tackle"}]}
    rec.around("battle_turn", {}, lambda: {"status": "done", "reason": "turn", "state_summary": prev})
    rec.log.close()
    rec2, _ = make(tmp_path, [st("battle"), st("battle")])
    rec2.run = rec.run
    rec2._screen = rec._screen
    rec2.around("battle_turn", {"action": {"move": 0}, "reason": "go"}, lambda: {"status": "done", "reason": "turn"})
    assert types(d).count("battle_start") == 1
    dec = [e for e in events(d) if e["type"] == "decision"][-1]
    assert dec["data"]["context"]["preview"] == prev


def test_recorder_resyncs_after_another_writer_appended(tmp_path):
    rec, d = make(tmp_path, [st(), st(map_=(0, 16)), st("battle", map_=(0, 16)), st("battle", map_=(0, 16))])
    rec.around("walk_to", {}, lambda: {"status": "done"})
    other = EventLog(d / "events.jsonl")
    other.append("map_enter", {"from": [0, 16], "to": [0, 20], "first_visit": True}, source="tracker")
    other.append("battle_start", {"kind": "wild"}, source="tracker")
    rec.around("walk_to", {}, lambda: {"status": "done"})
    assert rec._open_battle is not None and (0, 20) in rec._visited
    ids = [e["id"] for e in events(d)]
    assert ids == sorted(set(ids))


def test_heal_event_carries_party_hp_before_and_after(tmp_path):
    rec, d = make(tmp_path, [st(party=[mon(1, hp=3)]), st(party=[mon(1, hp=20)])])
    hp = {"before": [{"species": 280, "nickname": "N1", "hp": 3, "max_hp": 20}],
          "after": [{"species": 280, "nickname": "N1", "hp": 20, "max_hp": 20}]}
    rec.around("heal_at_center", {}, lambda: {"status": "done", "reason": "healed", "healed": True, "party_hp": hp})
    heal = [e for e in events(d) if e["type"] == "heal"]
    assert len(heal) == 1 and heal[0]["source"] == "tracker"
    assert heal[0]["data"]["party_before"] == hp["before"] and heal[0]["data"]["party_after"] == hp["after"]


def test_unhealed_heal_call_writes_no_heal_event(tmp_path):
    rec, d = make(tmp_path, [st(), st()])
    rec.around("heal_at_center", {}, lambda: {"status": "interrupted", "reason": "battle"})
    assert "heal" not in types(d)


def test_party_order_and_item_events(tmp_path):
    rec, d = make(tmp_path, [st(), st(party=[mon(2), mon(1)]), st(party=[mon(2), mon(1)]), st(party=[mon(2), mon(1)]),
                             st(), st(), st(), st()])
    rec.around("party_order", {"slot_a": 1, "slot_b": 2}, lambda: {
        "status": "done", "reason": "reordered", "reordered": True, "from": 1, "to": 2, "personalities": [2, 1]})
    ev = [e for e in events(d) if e["type"] == "party_reorder"]
    assert len(ev) == 1 and ev[0]["data"] == {"from": 0, "to": 1, "personalities": [2, 1], "slots_from": 0}
    rec.around("give_item", {"slot": 1, "item": "Potion"}, lambda: {
        "status": "done", "item_event": {"type": "item_given", "item": "Potion", "slot": 1, "personality": 2}})
    rec.around("take_item", {"slot": 1}, lambda: {
        "status": "done", "item_event": {"type": "item_taken", "item": "Potion", "slot": 1, "personality": 2}})
    got = {e["type"]: e["data"] for e in events(d) if e["type"].startswith("item_")}
    assert got["item_given"]["item"] == "Potion" and got["item_taken"]["personality"] == 2
    rec.around("take_item", {"slot": 1}, lambda: {"status": "failed", "reason": "holding_nothing"})
    assert types(d).count("item_taken") == 1


def test_battle_turn_item_event_is_recorded_once(tmp_path):
    rec, d = make(tmp_path, [st("battle")] * 6)
    ev = {"type": "item_used", "item": "Potion", "in_battle": True, "target": 0, "personality": 1,
          "effect": {"hp": [3, 20], "status": [0, 0]}}
    rec.around("battle_turn", {"action": {"item": "Potion", "target": 0}}, lambda: {
        "status": "done", "reason": "turn", "state_summary": {}, "item_event": ev})
    rec.around("battle_turn", {"action": {"move": 0}}, lambda: {"status": "done", "reason": "turn", "state_summary": {}})
    used = [e for e in events(d) if e["type"] == "item_used"]
    assert len(used) == 1 and used[0]["data"]["effect"]["hp"] == [3, 20] and used[0]["data"]["in_battle"]


def test_a_handed_over_tm_logs_one_item_used_when_the_move_is_learned(tmp_path):
    rec, d = make(tmp_path, [st()] * 12)
    hand = {"status": "interrupted", "reason": "learn_move", "qty": {"before": 1, "after": 1}}   # no item_event
    used = {"type": "item_used", "item": "TM39", "slot": 1, "personality": 1, "effect": {"hp": [20, 20]}}
    taught = {"type": "tm_taught", "move": 9, "slot": 1, "personality": 1, "move_slot": 2, "forgot": 3, "item": "TM39"}
    rec.around("use_item", {"item": "TM39", "slot": 1}, lambda: hand)
    rec.around("learn_move", {"forget": 2}, lambda: {"status": "done", "reason": "replaced", "item_event": used,
                                                      "new_events": [taught], "qty": {"before": 1, "after": 0}})
    got = [e["data"] for e in events(d) if e["type"] == "item_used"]
    assert len(got) == 1 and got[0]["item"] == "TM39" and got[0]["effect"] == {"hp": [20, 20]}
    assert [e["data"]["move_slot"] for e in events(d) if e["type"] == "tm_taught"] == [2]
    rec.around("use_item", {"item": "TM39", "slot": 1}, lambda: hand)              # declined: nothing spent, nothing logged
    rec.around("learn_move", {"forget": None}, lambda: {"status": "done", "reason": "skipped", "new_events": [],
                                                         "qty": {"before": 1, "after": 1}})
    assert types(d).count("item_used") == 1


def test_ko_and_faint_events(tmp_path):
    rec, d = make(tmp_path, [st(), st("battle", enemy=[mon(9, 261, level=3)]), st("battle"), st("battle")])
    rec.around("walk_to", {}, lambda: {"status": "interrupted", "reason": "battle", "hint": "battle started: x"})
    rec._preview = {"mine": [{"name": "Ember", "minPct": 50, "maxPct": 100}]}
    hit = {"move": "Ember", "damage": 20, "side": "you"}
    rec.around("battle_turn", {"action": {"move": 0}, "reason": "finish it"}, lambda: {
        "status": "done", "reason": "turn", "state_summary": {},
        "new_events": [{"type": "ko", "hit": hit, "attacker": {}, "target": {}, "turn": 2, "personality": 9},
                       {"type": "hits", "hits": [hit]}]})
    ev = events(d)
    ko = next(e for e in ev if e["type"] == "ko")
    assert ko["shot"] and ko["data"]["prediction"]["name"] == "Ember" and ko["data"]["reason"] == "finish it"
    assert ko["data"]["personality"] == 9 and "battle_kind" in ko["data"]
    assert next(e for e in ev if e["type"] == "turn")["data"]["hits"] == [hit]



def test_shot_data_trainer_unknown_when_intro_unread(tmp_path):
    rec, _ = make(tmp_path, [st()])
    rec._battle_data = {"kind": "trainer", "trainer": None}
    assert "trainer" in rec._shot_data({}, {"type": "ko", "unknown": []})["unknown"]
    rec._battle_data = {"kind": "trainer", "trainer": "X"}
    assert "unknown" not in rec._shot_data({}, {"type": "ko"})


def test_turn_event_carries_a_retried_move_press(tmp_path):
    rec, d = make(tmp_path, [st("battle")] * 6)
    rec.around("battle_turn", {"action": {"move": 0}}, lambda: {"status": "done", "reason": "turn", "retried": True})
    rec.around("battle_turn", {"action": {"move": 0}}, lambda: {"status": "done", "reason": "turn"})
    turns = [e for e in events(d) if e["type"] == "turn"]
    assert turns[0]["data"]["retried"] is True and "retried" not in turns[1]["data"]


def test_event_segment_is_null_and_unknown_when_badges_are_unread(tmp_path):
    rec, d = make(tmp_path, [st()])
    rec._open()
    rec._emit("narration", {"text": "a"}, NS(**{**vars(st()), "badges": None}))
    rec._emit("narration", {"text": "b"}, NS(**{**vars(st()), "badges": [1, 2]}))
    a, b = events(d)
    assert a["segment"] is None and a["unknown"] == ["segment"]
    assert b["segment"] == 2 and "unknown" not in b


def _with_engine(tmp_path, states):
    from pipeline.nuzlocke.engine import RulesEngine
    from pipeline.nuzlocke.rules import load_rules
    rec, d = make(tmp_path, states)
    ext = tmp_path / "ext"
    ext.mkdir()
    (ext / "bosses.json").write_text(json.dumps(BOSSES))
    rec._open()
    rec.engine = RulesEngine(d, load_rules(d), ext)
    return rec, d


def badged(n, **kw):
    return NS(**{**vars(st(**kw)), "badges": list(range(1, n + 1))})


def test_event_segment_uses_the_guarded_badge_count_not_a_bad_read(tmp_path):
    """A stale read showing all 8 badges (0xFF bytes) must not stamp segment 8 while the ledger has 1 (D-133)."""
    rec, d = _with_engine(tmp_path, [badged(1)] + [badged(8)] * 4)   # one bad read after the call
    rec._emit("badge", {"badge": 1}, badged(1))          # the ledger now has 1 badge
    rec.engine.reload()
    rec.around("interact", {}, lambda: {"status": "done"})
    assert {e["segment"] for e in events(d)[1:]} == {1}
    assert all("unknown" not in e for e in events(d))


def test_event_segment_follows_a_real_badge_rise(tmp_path):
    """The call that earns badge 2: events before the badge event say 1, the badge event and all later ones say 2."""
    rec, d = _with_engine(tmp_path, [badged(1), badged(2), badged(2), badged(2)])
    rec._emit("badge", {"badge": 1}, badged(1))
    rec.engine.reload()
    rec.around("interact", {}, lambda: {"status": "done"})
    rec.around("walk_to", {}, lambda: {"status": "done"})
    evs = events(d)[1:]
    segs = [e["segment"] for e in evs]
    b = next(e for e in evs if e["type"] == "badge")
    assert b["data"]["badge"] == 2 and b["segment"] == 2
    assert segs == sorted(segs) and segs[0] == 1 and segs[-1] == 2


def test_event_segment_without_an_engine_is_the_raw_read(tmp_path):
    rec, d = make(tmp_path, [st()])
    rec._open()
    rec._emit("narration", {"text": "a"}, badged(8))
    assert events(d)[0]["segment"] == 8


def test_shot_is_named_by_the_id_the_event_really_gets(tmp_path):
    rec, d = make(tmp_path, [st()])
    rec._open()
    rec._emit("narration", {"text": "a"}, st())
    shots = []

    def shot(eid):                     # another writer (`nuz recover`) appended while this one was busy
        shots.append(eid)
        return f"shots/{eid}.png", None
    EventLog(d / "events.jsonl").append("recovery", {"reason": "x"}, source="user")
    rec._shot = shot
    eid = rec._emit("badge", {"badge": 1}, st(), shot=True)
    ev = events(d)[-1]
    assert shots == [eid] == [ev["id"]] == ["e000003"] and ev["shot"] == "shots/e000003.png"


# -- double battles (Task 13) ---------------------------------------------------------------------------------------
ORDERS = {"orders": [{"pos": "left", "move": 0, "target": "foe_left"}, {"pos": "right", "move": 1, "target": "foe_right"}]}


def dst(mode="battle", fmt="double", **kw):
    return NS(**{**vars(st(mode, **kw)), "battle_format": fmt})


def test_turn_carries_orders_and_actives(tmp_path):
    rec, d = make(tmp_path, [dst()] * 4)
    rec.around("battle_turn", {"action": ORDERS}, lambda: {"status": "done", "reason": "turn", "format": "double",
                                                          "active": 1, "actives": {"left": 1, "right": 2}})
    turn = next(e for e in events(d) if e["type"] == "turn")
    assert turn["data"]["action"] == ORDERS and turn["data"]["actives"] == {"left": 1, "right": 2}
    assert turn["data"]["active"] == 1


def test_no_party_change_in_partner_battle(tmp_path):
    rec, d = make(tmp_path, [dst(fmt="partner", party=[mon(1), mon(2)]),
                             dst(fmt="partner", party=[mon(1), mon(7), mon(8), mon(2)])])
    rec.around("battle_turn", {"action": {"advance": True}}, lambda: {"status": "done", "reason": "turn"})
    assert "party_change" not in types(d)


def test_battle_start_has_format(tmp_path):
    rec, d = make(tmp_path, [st(), dst(enemy=[mon(9, 261)])])
    rec.around("walk_to", {}, lambda: {"status": "interrupted", "reason": "battle", "hint": "battle started: x"})
    assert next(e for e in events(d) if e["type"] == "battle_start")["data"]["format"] == "double"
    rec2, d2 = make(tmp_path / "s", [st(), st("battle", enemy=[mon(9, 261)])])
    rec2.around("walk_to", {}, lambda: {"status": "interrupted", "reason": "battle", "hint": "battle started: x"})
    assert "format" not in next(e for e in events(d2) if e["type"] == "battle_start")["data"]   # singles unchanged


def test_double_shot_data_and_decision_read_the_seat_rows(tmp_path):
    rec, d = make(tmp_path, [dst()] * 4)
    rec._preview = {"format": "double", "mine": {
        "left": [{"move": "Ember", "vs": {"foe_left": {"minPct": 40, "maxPct": 50}, "foe_right": {"minPct": 90}}}],
        "right": [{"move": "Ember", "vs": {"foe_left": {"minPct": 1}}}]}}
    hit = {"move": "Ember", "side": "you", "attacker_pos": "left", "target_pos": "foe_right", "source": "move"}
    assert rec._shot_data({}, {"type": "ko", "hit": hit})["prediction"] == {"minPct": 90}
    rec.around("battle_turn", {"action": {"orders": ORDERS["orders"][:1]}, "reason": "burn it"},
               lambda: {"status": "done", "reason": "turn"})
    dec = next(e for e in events(d) if e["type"] == "decision")
    assert dec["data"]["options"] == [{"label": "left: Ember", "numbers": {"foe_left": {"minPct": 40, "maxPct": 50},
                                                                           "foe_right": {"minPct": 90}}}]


def test_partner_faint_logged_like_a_faint(tmp_path):
    rec, d = make(tmp_path, [dst(fmt="partner")] * 4)
    rec.around("battle_turn", {"action": {"advance": True}}, lambda: {
        "status": "done", "reason": "turn", "new_events": [{"type": "partner_faint", "personality": 5, "pos": "right",
                                                            "hit": {}, "target": {}, "turn": 1}]})
    pf = next(e for e in events(d) if e["type"] == "partner_faint")
    assert pf["shot"] and pf["data"]["pos"] == "right"


def test_engine_death_from_double_faint(tmp_path):
    rec, d = _with_engine(tmp_path, [dst(party=[mon(1), mon(2, hp=0)])] * 6)
    faint = {"type": "faint", "personality": 2, "pos": "right", "target": {"personality": 2, "species_id": 280},
             "hit": {"move": "Tackle", "source": "move", "attacker_pos": "foe_left", "target_pos": "right"},
             "attacker": {"personality": 9}, "turn": 1}
    rec.around("battle_turn", {"action": ORDERS}, lambda: {"status": "done", "reason": "turn", "new_events": [faint]})
    ev = events(d)
    f = next(e for e in ev if e["type"] == "faint")
    death = next(e for e in ev if e["type"] == "death")
    assert death["data"]["personality"] == 2 and death["data"]["cause_event"] == f["id"]
    assert not any(e["type"] == "death" and e["data"]["personality"] == 1 for e in ev)


def test_open_battle_log_rebuilds_the_count_from_the_log():
    """notes 85: a restart mid-battle resumes at the log's turn; advances commit nothing; a closed battle gives None."""
    from pipeline.run.recorder import open_battle_log

    def turn(tool, action, reason, hits=()):
        return {"type": "turn", "data": {"tool": tool, "action": action, "reason": reason,
                                         "hits": [{"turn": h} for h in hits]}}
    start, end = {"type": "battle_start", "data": {}}, {"type": "battle_end", "data": {}}
    played = [start, turn("battle_turn", {"advance": True}, "turn"),                 # intro: no turn spent
              turn("battle_turn", {"move": 0}, "turn", [1]),
              turn("battle_turn", {"move": 0}, "choose_switch", [2]), turn("battle_turn", {"switch": 2}, "turn"),
              turn("catch", {"ball": "Poke Ball"}, "turn", [3]),
              turn("battle_turn", {"advance": True}, "turn", [4])]                   # a failed call committed turn 4
    assert open_battle_log(played)["turn"] == 5
    assert open_battle_log([start, turn("battle_turn", {"orders": [{"pos": "left", "move": 0}]}, "turn", [1])])["turn"] == 2
    assert open_battle_log([]) is None and open_battle_log(played + [end]) is None
    assert open_battle_log(played + [end, start])["turn"] == 1


def test_open_battle_log_holds_the_fed_pages_and_says_when_some_are_missing():
    """The pages each logged call fed the trackers, turn ends between them; a page re-read by the next call (no action
    menu between) was fed once; a battle call that failed after pressing, raised or never ended makes it incomplete."""
    from pipeline.run.recorder import open_battle_log

    def call(tool, action, reason, text, status="done", hits=()):
        return [{"type": "goal_start", "data": {"tool": tool}},
                {"type": "turn", "data": {"tool": tool, "action": action, "reason": reason, "text": text,
                                          "status": status, "hits": [{"turn": h} for h in hits]}},
                {"type": "goal_end", "data": {"tool": tool, "status": status, "reason": reason}}]

    def unlogged(status, reason):
        return [{"type": "goal_start", "data": {"tool": "battle_turn"}},
                {"type": "goal_end", "data": {"tool": "battle_turn", "status": status, "reason": reason}}]
    start = {"type": "battle_start", "data": {}}
    ev = [start, *call("battle_turn", {"move": 0}, "choice_prompt", "A used Rain Dance!\nIt started to rain!"),
          *call("answer_prompt", {}, "turn", "It started to rain!\nB used Tackle!"),
          *call("battle_turn", {"move": 0}, "turn", "A used Rain Dance!")]
    log = open_battle_log(ev)
    assert log == {"turn": 3, "complete": True, "steps": [
        {"lines": ["A used Rain Dance!", "It started to rain!"], "ended": False},
        {"lines": ["B used Tackle!"], "ended": True}, {"lines": ["A used Rain Dance!"], "ended": True}]}
    assert open_battle_log(ev + unlogged("failed", "not_my_turn"))["complete"]          # refused: nothing pressed
    for gap in (unlogged("failed", "timeout"), unlogged("error", "BridgeError: closed"),
                unlogged("failed", "menu_desync")[:1] + [{"type": "goal_start", "data": {"tool": "team"}}],
                call("battle_turn", {"move": 0}, "bridge_error", "bridge timeout", "failed", [3])):
        assert not open_battle_log(ev + gap)["complete"], gap
    assert open_battle_log(ev + [{"type": "battle_end", "data": {}}]) is None


def test_a_ko_on_the_first_turn_gets_the_battle_preview_prediction(tmp_path):
    rec, d = make(tmp_path, [st(), st("battle", enemy=[mon(9, 261, level=3)]), st("battle"), st("battle")])
    rec.around("walk_to", {}, lambda: {"status": "interrupted", "reason": "battle", "hint": "battle started: x"})
    rec.saw_preview({"error": "not in a battle"})                  # an error is no preview
    assert rec._preview is None
    rec.saw_preview({"mine": [{"move": "Ember", "minPct": 50, "maxPct": 100}], "theirs": []})
    hit = {"move": "Ember", "damage": 20, "side": "you"}
    rec.around("battle_turn", {"action": {"move": 0}}, lambda: {
        "status": "done", "reason": "turn", "state_summary": {},
        "new_events": [{"type": "ko", "hit": hit, "attacker": {}, "target": {}, "turn": 1, "personality": 9}]})
    ko = next(e for e in events(d) if e["type"] == "ko")
    assert ko["data"]["prediction"] == {"move": "Ember", "minPct": 50, "maxPct": 100}


def test_shot_data_records_the_foe_row_that_killed_ours(tmp_path):
    rec, _ = make(tmp_path, [st()])
    rec._preview = {"mine": [{"move": "Bubble Beam", "maxPct": 1}],
                    "theirs": [{"move": "Gust", "maxPct": 9}, {"move": "Bubble Beam", "minPct": 12.8, "maxPct": 16}],
                    "switch_ins": [{"slot": 4, "name": "Lighthouse", "theirs": [{"move": "Bubble Beam", "maxPct": 50}]}]}
    party = [mon(p) for p in (21, 22, 23, 24, 25)]          # slot 0 on the field, slot 4 on the bench
    hit = {"move": "Bubble Beam", "side": "foe", "target": "Monsoon", "source": "move"}
    assert rec._shot_data({}, {"type": "faint", "hit": hit, "personality": 21}, party)["prediction"] == \
        {"move": "Bubble Beam", "minPct": 12.8, "maxPct": 16}
    # the switch-in that died: its own switch_ins row, not the active's
    hit = {**hit, "target": "Lighthouse"}
    assert rec._shot_data({}, {"type": "faint", "hit": hit, "personality": 25}, party)["prediction"] == \
        {"move": "Bubble Beam", "maxPct": 50}


def test_a_faints_prediction_is_its_own_battlers_row_when_names_repeat(tmp_path):    # task 30 fault 5
    """The 20-HP lead and two bench members share a name: the KO hit on the lead reads the active's `theirs` row,
    never a bench row of the same name; a target no row is for gets none."""
    rec, _ = make(tmp_path, [st()])
    rec._preview = {"mine": [], "theirs": [{"move": "Chop", "maxPct": 26}],
                    "switch_ins": [{"slot": 1, "name": "Cove", "theirs": [{"move": "Chop", "maxPct": 9.8}]},
                                   {"slot": 2, "name": "Cove", "theirs": [{"move": "Chop", "maxPct": 12}]}]}
    party = [mon(31), mon(32), mon(33)]
    hit = {"move": "Chop", "side": "foe", "target": "Cove", "source": "move"}
    assert rec._shot_data({}, {"type": "faint", "hit": hit, "personality": 31}, party)["prediction"] == \
        {"move": "Chop", "maxPct": 26}
    assert rec._shot_data({}, {"type": "faint", "hit": hit, "personality": 33}, party)["prediction"] == \
        {"move": "Chop", "maxPct": 12}
    assert rec._shot_data({}, {"type": "faint", "hit": hit, "personality": 99}, party)["prediction"] is None
    assert rec._shot_data({}, {"type": "faint", "hit": hit, "personality": 31})["prediction"] is None   # party unread
    # our hit by a Pokémon that preview had on the bench is not the field's row
    rec._preview["mine"] = [{"move": "Chop", "maxPct": 70}]
    ours = {"move": "Chop", "side": "you", "source": "move"}
    assert rec._shot_data({}, {"type": "ko", "hit": ours, "attacker": {"personality": 31}}, party)["prediction"]
    assert rec._shot_data({}, {"type": "ko", "hit": ours, "attacker": {"personality": 32}}, party)["prediction"] is None


def test_double_shot_data_reads_the_foe_seat_rows(tmp_path):
    rec, _ = make(tmp_path, [dst()])
    rec._preview = {"format": "double", "mine": {},
                    "theirs": {"foe_right": [{"move": "Ember", "vs": {"left": {"maxPct": 30}, "right": {"maxPct": 60}}}]},
                    "switch_ins": [{"slot": 3, "name": "Buoy", "theirs": {"foe_right": [{"move": "Ember", "maxPct": 70}]}}]}
    party = [mon(p) for p in (41, 42, 43, 44)]
    hit = {"move": "Ember", "side": "foe", "attacker_pos": "foe_right", "target_pos": "right", "target": "Kelp",
           "source": "move"}
    assert rec._shot_data({}, {"type": "faint", "hit": hit, "personality": 42}, party)["prediction"] == {"maxPct": 60}
    assert rec._shot_data({}, {"type": "faint", "hit": {**hit, "target": "Buoy"}, "personality": 44}, party)[
        "prediction"] == {"move": "Ember", "maxPct": 70}


def test_shot_data_no_prediction_when_the_row_cannot_be_identified(tmp_path):
    rec, _ = make(tmp_path, [st()])
    theirs = [{"move": "Bubble Beam", "maxPct": 16}]
    party = [mon(51), mon(52), mon(53), mon(54), mon(55)]
    hit = {"move": "Bubble Beam", "side": "foe", "target": "Lighthouse", "source": "move"}
    ev = {"type": "faint", "hit": hit, "personality": 55}
    # the target's switch_ins row failed to build: it is the target, so no row is recorded
    rec._preview = {"mine": [], "theirs": theirs, "switch_ins": [{"slot": 1, "name": "Buoy", "theirs": []},
                                                                 {"slot": 4, "error": "KeyError: 1"}]}
    assert rec._shot_data({}, ev, party)["prediction"] is None
    rec._preview = {"mine": [], "theirs": theirs}          # no bench list: the active cannot be told apart
    assert rec._shot_data({}, ev, party)["prediction"] is None
    rec._preview = {"mine": [], "theirs": theirs, "switch_ins": []}   # no bench: the target is the active
    assert rec._shot_data({}, ev, party)["prediction"] == theirs[0]
    # a hit whose side is unknown reads neither side's rows
    rec._preview = {"mine": [{"move": "Bubble Beam", "maxPct": 1}], "theirs": theirs, "switch_ins": []}
    assert rec._shot_data({}, {**ev, "hit": {**hit, "side": "unknown"}}, party)["prediction"] is None


def test_evolution_without_identity_is_filled_from_the_party_diff(tmp_path):
    rec, d = make(tmp_path, [st(party=[mon(7, 258)]), st(party=[mon(7, 259)])])
    rec.around("battle_turn", {"evolution": "allow"}, lambda: {"status": "done", "reason": "battle_won", "new_events": [
        {"type": "evolution", "decision": "allow", "from": None, "to": None, "to_species": None, "personality": None},
        {"type": "move_learned", "mon": None, "move": "M5", "forgot": None}]})
    ev = {e["type"]: e["data"] for e in events(d)}
    evo = ev["evolution"]
    assert (evo["personality"], evo["from"], evo["to_species"], evo["to"]) == (7, "S258", 259, "S259"), evo
    assert ev["move_learned"]["personality"] == 7, ev


def _bug_party(third_species):
    # Ninjask (291) and Shedinja (292) share personality 5; 7 is the third member
    return [mon(5, 291), mon(5, 292), mon(7, third_species)]


def _evo_call(rec, decision, extra=()):
    rec.around("battle_turn", {"evolution": decision}, lambda: {"status": "done", "reason": "battle_won", "new_events": [
        {"type": "evolution", "decision": decision, "from": None, "to": None, "to_species": None, "personality": None},
        *extra]})


def test_the_party_diff_keeps_ninjask_and_shedinja_apart(tmp_path):
    rec, d = _with_engine(tmp_path, [st(party=_bug_party(258)), st(party=_bug_party(259))])
    rec.engine.shed = frozenset({292})
    _evo_call(rec, "allow")
    evo = next(e["data"] for e in events(d) if e["type"] == "evolution")
    assert (evo["personality"], evo["from"], evo["to_species"]) == (7, "S258", 259), evo


def test_a_cancelled_unnamed_evolution_beside_the_pair_stays_unknown(tmp_path):
    rec, d = _with_engine(tmp_path, [st(party=_bug_party(258)), st(party=_bug_party(258))])
    rec.engine.shed = frozenset({292})
    _evo_call(rec, "cancel", [{"type": "move_learned", "mon": None, "move": "M5", "forgot": None}])
    ev = {e["type"]: e["data"] for e in events(d)}
    assert ev["evolution"]["personality"] is None and ev["evolution"]["to_species"] is None, ev
    assert ev["move_learned"]["personality"] is None, ev


def _named(name="MAY"):
    s = st("battle")
    s.player_name = name
    return s


def test_a_trainers_battle_item_is_logged_once_and_our_own_use_not_twice(tmp_path):
    rec, d = make(tmp_path, [_named()] * 6)
    brawly = {"type": "battle_item", "user": "LEADER BRAWLY", "item": "Super Potion", "turn": 2}
    rec.around("battle_turn", {"action": {"move": 0}}, lambda: {
        "status": "done", "reason": "turn", "state_summary": {}, "new_events": [brawly]})
    ours = {"type": "item_used", "item": "Potion", "in_battle": True, "target": 0, "personality": 1}
    rec.around("battle_turn", {"action": {"item": "Potion", "target": 0}}, lambda: {
        "status": "done", "reason": "turn", "state_summary": {}, "item_event": ours,
        "new_events": [{"type": "battle_item", "user": "You", "item": "Potion", "turn": 3}]})
    got = [e["data"] for e in events(d) if e["type"] == "battle_item"]
    assert len(got) == 1 and (got[0]["user"], got[0]["item"], got[0]["side"], got[0]["turn"]) == (
        "LEADER BRAWLY", "Super Potion", "foe", 2)
    assert types(d).count("item_used") == 1


def _item_line(user, item="Potion", turn=1):
    return {"type": "battle_item", "user": user, "item": item, "turn": turn}


def _used(item="Potion"):
    return {"type": "item_used", "item": item, "in_battle": True, "target": 0, "personality": 1}


def test_our_doubles_item_order_is_logged_once_and_never_as_a_foe(tmp_path):
    rec, d = make(tmp_path, [st("battle")] * 4)
    rec.around("battle_turn", {"action": {"orders": [{"pos": "left", "item": "Potion", "target": 0}]}}, lambda: {
        "status": "done", "reason": "turn", "state_summary": {}, "item_events": [_used()],
        "new_events": [_item_line("You")]})
    assert types(d).count("item_used") == 1 and types(d).count("battle_item") == 0


def test_foe_and_we_use_the_same_item_in_one_call(tmp_path):
    rec, d = make(tmp_path, [_named()] * 4)
    rec._screen = lambda c, p: NS(is_trainer=True, mode="battle")
    rec.around("battle_turn", {"action": {"item": "Potion", "target": 0}}, lambda: {
        "status": "done", "reason": "turn", "state_summary": {}, "item_event": _used(),
        "new_events": [_item_line("LEADER BRAWLY"), _item_line("You")]})
    got = [e["data"] for e in events(d) if e["type"] == "battle_item"]
    assert [(g["user"], g["side"], g["battle_kind"]) for g in got] == [("LEADER BRAWLY", "foe", "trainer")]
    assert types(d).count("item_used") == 1


def test_a_player_named_item_line_with_no_item_in_the_call_is_logged_as_ours(tmp_path):
    s = st("battle")
    s.player_name = "MAY"
    rec, d = make(tmp_path, [s] * 4)
    rec.around("battle_turn", {"action": {"move": 0}}, lambda: {
        "status": "done", "reason": "turn", "state_summary": {}, "new_events": [_item_line("MAY")]})
    got = [e["data"] for e in events(d) if e["type"] == "battle_item"]
    assert len(got) == 1 and got[0]["side"] == "you"


def test_a_wild_battle_item_line_has_no_invented_owner(tmp_path):
    rec, d = make(tmp_path, [st("battle")] * 4)
    rec._screen = lambda c, p: NS(is_trainer=False, mode="battle")
    rec.around("battle_turn", {"action": {"move": 0}}, lambda: {
        "status": "done", "reason": "turn", "state_summary": {}, "new_events": [_item_line("WALLY")]})
    got = [e["data"] for e in events(d) if e["type"] == "battle_item"]
    assert len(got) == 1 and got[0]["side"] == "unknown" and "trainer" not in got[0]


def test_an_item_line_is_never_the_foes_when_the_players_name_was_not_read(tmp_path):
    """The player's name unread: "MAY used Potion!" may be ours, so its side is unknown, not foe."""
    rec, d = make(tmp_path, [st("battle")] * 4)
    rec._screen = lambda c, p: NS(is_trainer=True, mode="battle")
    rec.around("battle_turn", {"action": {"move": 0}}, lambda: {
        "status": "done", "reason": "turn", "state_summary": {}, "new_events": [_item_line("MAY")]})
    got = [e["data"] for e in events(d) if e["type"] == "battle_item"]
    assert len(got) == 1 and got[0]["side"] == "unknown"


def _trainer_row(tid, cls, name, party):
    return {"id": tid, "class_name": cls, "name": name, "party": [{"species": s, "level": lv} for s, lv in party]}


BRAWLY = [(296, 16), (307, 16)]       # Makuhita Lv 16, Meditite Lv 16


def _trainer_battle(tmp_path, rows, hint="battle started: x"):
    from pipeline.nuzlocke.ledger import RunLedger
    foe = [mon(9, s, level=lv) for s, lv in BRAWLY]
    rec, d = make(tmp_path, [st(), *[st("battle", enemy=foe)] * 6])
    rec.extracted["trainers"] = rows
    rec._screen = lambda c, p: NS(is_trainer=True)
    rec.around("walk_to", {}, lambda: {"status": "interrupted", "reason": "battle", "hint": hint})
    return rec, d, lambda: RunLedger.from_events(events(d))


def test_a_trainer_battle_is_named_from_the_one_trainer_with_that_party(tmp_path):
    rec, d, led = _trainer_battle(tmp_path, [_trainer_row(265, "Leader", "Brawly", BRAWLY),
                                             _trainer_row(3, "Youngster", "Joey", [(296, 16)])])
    bs = next(e for e in events(d) if e["type"] == "battle_start")["data"]
    assert (bs["trainer"], bs["trainer_id"], bs["trainer_basis"]) == ("Leader Brawly", 265, "party")
    assert led().last_battle["trainer"] == "Leader Brawly"


def test_two_trainers_with_the_party_wait_for_the_intro_text_in_a_later_turn(tmp_path):
    rec, d, led = _trainer_battle(tmp_path, [_trainer_row(1, "Leader", "Brawly", BRAWLY),
                                             _trainer_row(2, "Ace", "Bob", BRAWLY)])
    bs = next(e for e in events(d) if e["type"] == "battle_start")
    assert "trainer" not in bs["data"]
    turn = {"status": "done", "reason": "turn", "hint": "TRAINER MAY would like to battle!"}
    rec.around("battle_turn", {"action": {"advance": True}}, lambda: turn)
    rec.around("battle_turn", {"action": {"advance": True}}, lambda: turn)
    info = [e for e in events(d) if e["type"] == "battle_info"]
    assert len(info) == 1 and info[0]["data"] == {"battle_start": bs["id"], "trainer": "TRAINER MAY",
                                                  "trainer_basis": "text"}
    assert led().last_battle["trainer"] == "TRAINER MAY" and rec._battle_data["trainer"] == "TRAINER MAY"
    rec._rebuild()
    assert rec._battle_data["trainer"] == "TRAINER MAY"
    rec.around("battle_turn", {"action": {"move": 0}}, lambda: {"status": "done", "reason": "battle_won",
                                                                "new_events": [{"type": "battle_end", "outcome": "won"}]})
    assert led().trainer_battles[-1][1:3] == ("TRAINER MAY", "won")


def test_the_intro_text_names_a_trainer_battle_no_party_settles(tmp_path):
    _, d, _ = _trainer_battle(tmp_path, [], hint="battle started: x\nYOUNGSTER CALVIN would like to battle!")
    bs = next(e for e in events(d) if e["type"] == "battle_start")["data"]
    assert (bs["trainer"], bs["trainer_basis"]) == ("YOUNGSTER CALVIN", "text") and "trainer_id" not in bs


def _two_trainer_battle(tmp_path, rows, foe):
    from pipeline.nuzlocke.ledger import RunLedger
    rec, d = make(tmp_path, [st(), *[st("battle", enemy=foe)] * 6])
    rec.extracted["trainers"] = rows
    rec._screen = lambda c, p: NS(is_trainer=True)
    rec.around("walk_to", {}, lambda: {"status": "interrupted", "reason": "battle", "hint": "battle started: x"})
    return next(e for e in events(d) if e["type"] == "battle_start")["data"], RunLedger.from_events(events(d))


def _slotted(slot, species, level):
    m = mon(slot + 9, species, level=level)
    m.slot = slot
    return m


def test_a_two_trainer_battle_names_both_from_each_half_of_the_party(tmp_path):
    """D-563 (note 618): the second trainer's party starts at enemy slot 3; each half matches one trainer."""
    foe = [_slotted(0, 311, 14), _slotted(1, 312, 14), _slotted(3, 312, 14), _slotted(4, 311, 14)]
    bs, led = _two_trainer_battle(tmp_path, [_trainer_row(302, "Pokéfan", "Isabel", [(311, 14), (312, 14)]),
                                             _trainer_row(699, "Pokéfan", "Kaleb", [(312, 14), (311, 14)])], foe)
    assert (bs["trainer"], bs["trainers"], bs["trainer_ids"], bs["trainer_basis"]) == (
        "Pokéfan Isabel and Pokéfan Kaleb", ["Pokéfan Isabel", "Pokéfan Kaleb"], [302, 699], "party"), bs
    assert "trainer_id" not in bs and "unknown" not in bs
    assert led.last_battle["trainer"] == "Pokéfan Isabel and Pokéfan Kaleb"


def test_a_two_trainer_battle_with_one_half_unmatched_names_neither(tmp_path):
    foe = [_slotted(0, 63, 15), _slotted(3, 25, 15)]
    bs, _ = _two_trainer_battle(tmp_path, [_trainer_row(232, "Psychic", "Edward", [(63, 15)])], foe)
    assert "trainer" not in bs and "trainers" not in bs


# -- slots and boxes in the log count from 0, like the tools (round 2 live fault 11) ----------------------------
def _of(d, t):
    return [e["data"] for e in events(d) if e["type"] == t]


def test_take_item_logs_the_players_slot_from_0_and_hands_the_result_back_unchanged(tmp_path):
    rec, d = make(tmp_path, [st()] * 4)
    ev = {"type": "item_taken", "item": "Potion", "slot": 1, "personality": 1}
    out = rec.around("take_item", {"slot": 1, "reason": "free the item"}, lambda: {"status": "done", "item_event": ev})
    (gs,), (ge,), (dec,) = _of(d, "goal_start"), _of(d, "goal_end"), _of(d, "decision")
    assert gs["args"] == {"slot": 0, "reason": "free the item", "slots_from": 0} and ge["args"] == gs["args"]
    assert dec["chosen"] == {"slot": 0, "slots_from": 0}
    assert _of(d, "item_taken") == [{"item": "Potion", "slot": 0, "personality": 1, "slots_from": 0}]
    assert out["item_event"]["slot"] == 1 and "slots_from" not in out["item_event"]   # the MCP's _shown lowers it once


def test_pc_deposit_logs_box_slot_and_party_slot_from_0_and_a_map_change_as_it_is(tmp_path):
    rec, d = make(tmp_path, [st(map_=(0, 16)), st(map_=(0, 9))])
    ev = {"type": "pc_deposit", "personality": 1, "species": 280, "box": 2, "box_name": "BOX 2", "slot": 1,
          "party_slot": 3, "why": "manual"}
    rec.around("pc_deposit", {"slot": 3, "box": 2, "confirm": False}, lambda: {"status": "done", "pc_event": ev})
    (pc,) = _of(d, "pc_deposit")
    assert (pc["box"], pc["slot"], pc["party_slot"], pc["slots_from"]) == (1, 0, 2, 0)
    assert _of(d, "goal_start")[0]["args"] == {"slot": 2, "box": 1, "confirm": False, "slots_from": 0}
    (me,) = _of(d, "map_enter")
    assert (me["from"], me["to"]) == ([0, 16], [0, 9]) and "slots_from" not in me


def test_party_order_and_the_nickname_tool_log_from_0(tmp_path):
    rec, d = make(tmp_path, [st(party=[mon(1), mon(2)]), st(party=[mon(2), mon(1)])] + [st(party=[mon(2), mon(1)])] * 4)
    rec.around("party_order", {"slot_a": 1, "slot_b": 2}, lambda: {
        "status": "done", "reason": "reordered", "reordered": True, "from": 1, "to": 2, "personalities": [2, 1]})
    assert _of(d, "party_reorder") == [{"from": 0, "to": 1, "personalities": [2, 1], "slots_from": 0}]
    nick = {"type": "nickname", "personality": 2, "name": "Gull", "species": 280, "where": "box", "box": 1, "box_slot": 5}
    rec.around("nickname", {"name": "Gull"}, lambda: {"status": "done", "nickname_event": nick})
    (n,) = _of(d, "nickname")
    assert (n["box"], n["box_slot"], n["slots_from"]) == (0, 4, 0)
    assert "slots_from" not in _of(d, "goal_start")[1]["args"]                # no index in its args: nothing marked


def test_field_move_events_count_from_0_and_battle_ones_are_unchanged(tmp_path):
    rec, d = make(tmp_path, [st()] * 4 + [st("battle")] * 6)
    rec.around("use_item", {"item": "Rare Candy", "slot": 2}, lambda: {"status": "done", "new_events": [
        {"type": "level_up", "level": 6, "slot": 2, "personality": 1, "species": 280}]})
    rec.around("learn_move", {"forget": None}, lambda: {"status": "done", "reason": "skipped", "new_events": [
        {"type": "move_skipped", "move": 9, "slot": 1, "personality": 1}]})
    assert (_of(d, "level_up")[0]["slot"], _of(d, "level_up")[0]["slots_from"]) == (1, 0)
    assert (_of(d, "move_skipped")[0]["slot"], _of(d, "move_skipped")[0]["slots_from"]) == (0, 0)
    assert _of(d, "goal_start")[1]["args"] == {"forget": None}               # forget is a move slot, from 0 already
    rec.around("learn_move", {"forget": 1}, lambda: {"status": "done", "reason": "turn", "state_summary": {}, "new_events": [
        {"type": "move_learned", "mon": "N1", "learned": "M9", "forgot": "M3", "move_slot": 1, "personality": 1}]})
    rec.around("battle_turn", {"action": {"switch": 1}}, lambda: {"status": "done", "reason": "turn", "state_summary": {}})
    assert "slots_from" not in _of(d, "move_learned")[0] and _of(d, "move_learned")[0]["move_slot"] == 1
    assert _of(d, "turn")[-1]["action"] == {"switch": 1} and _of(d, "goal_start")[-1]["args"] == {"action": {"switch": 1}}


def test_an_old_log_without_slots_from_folds_as_before():
    """Review focus 1: a 206-line fixture with the shape of tides-04's head (fields the readers need only; names and
    free text made up) reads through the ledger, the cast and check_log with the counts it gave before this change."""
    from pathlib import Path
    from collections import Counter
    import shutil, tempfile
    from pipeline.nuzlocke.ledger import RunLedger
    from pipeline.run.cast import build_cast
    from pipeline.run.check_log import check_log
    from pipeline.state.slots import slot0
    src = Path(__file__).parent / "fixtures" / "tides04_head.jsonl"
    evs = [json.loads(x) for x in src.read_text().splitlines()]
    assert len(evs) == 206 and not any("slots_from" in e["data"] for e in evs)
    led = RunLedger.from_events(evs)
    assert sorted(led.areas_used) == ["route-101", "route-102", "route-103"]
    assert (len(led.families_caught), len(led.party_mons), len(led.dead), len(led.trainer_battles)) == (3, 3, 1, 2)
    assert sorted(led.nicknames) == ["Fix14", "Fix22", "Fix58", "Fix72"]
    cast = build_cast(evs, None)["members"]
    assert sorted((m["nickname"], m["status"], m["level"], m["kos"]) for m in cast.values()) == [
        ("Fix22", "party", 7, 7), ("Fix58", "party", 2, 0), ("Fix72", "dead", 2, 0)]
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(src, Path(tmp) / "events.jsonl")
        gaps = Counter(g["kind"] for g in check_log(tmp))      # a gap kind added later by a new check is not compared
        assert (gaps["missing_shot_file"], gaps["map_without_first_shot"]) == (32, 12)
    # the old PC events count from 1: slot0 gives the tools' number
    for e in (e for e in evs if e["type"] in ("pc_deposit", "pc_withdraw")):
        assert slot0(e["data"], "box") == e["data"]["box"] - 1 and slot0(e["data"], "slot") == e["data"]["slot"] - 1


def test_a_refused_pc_call_logs_its_args_from_0(tmp_path):
    rec, d = _with_engine(tmp_path, [st()] * 3)
    rec.engine.check = lambda tool, args, state, emit: f"rule_blocked: box {args['box']} slot {args['box_slot']}"
    seen = []
    out = rec.around("pc_withdraw", {"box": 3, "box_slot": 2, "reason": "need it"}, lambda: seen.append(1))
    assert out["reason"] == "rule_blocked" and not seen and "record_error" not in out, out
    (gs,), (ge,), (dec,) = _of(d, "goal_start"), _of(d, "goal_end"), _of(d, "decision")
    assert gs["args"] == ge["args"] == {"box": 2, "box_slot": 1, "reason": "need it", "slots_from": 0}
    assert dec["chosen"] == {"box": 2, "box_slot": 1, "slots_from": 0}
    assert "box 3 slot 2" in ge["hint"]                       # the engine judged the tool's own numbers


def test_the_intro_name_is_read_within_its_line(tmp_path):
    rec, _ = make(tmp_path, [st()])
    for text, name in (("Kelpie♂ Lv16\nLEADER SHOAL would like to battle!", "LEADER SHOAL"),
                       ("Pebblet♂\nHIKER CRAG would like to battle!\nHIKER CRAG sent out Pebblet!", "HIKER CRAG"),
                       ("Kelpie♂\nTWINS ANN & EVE\nwould like to battle!", "TWINS ANN & EVE"),
                       ("SAILOR NED and SAILOR IVO want to battle!\nSAILOR NED sent out Kelpie!", "SAILOR NED and SAILOR IVO"),
                       ("Kelpie♂\nSAILOR NED and\nSAILOR IVO\nwant to battle!", "SAILOR NED and SAILOR IVO")):
        assert rec._intro_name({"text": text}) == name, text


def test_a_two_trainer_battle_is_named_with_both_trainers_from_its_intro(tmp_path):     # task 30 fault 3
    rec, d, led = _trainer_battle(tmp_path, [])
    turn = {"status": "done", "reason": "turn", "text": "SAILOR NED and SAILOR NED want to battle!\nSAILOR NED sent out Kelpie!"}
    rec.around("battle_turn", {"action": {"advance": True}}, lambda: turn)
    bs = next(e for e in events(d) if e["type"] == "battle_start")
    (info,) = [e["data"] for e in events(d) if e["type"] == "battle_info"]
    assert info == {"battle_start": bs["id"], "trainer": "SAILOR NED and SAILOR NED", "trainer_basis": "text",
                    "trainers": ["SAILOR NED", "SAILOR NED"]}
    assert led().last_battle["trainer"] == "SAILOR NED and SAILOR NED"


def test_a_binding_hit_gets_no_move_prediction(tmp_path):
    rec, _ = make(tmp_path, [st()])
    rec._preview = {"mine": [{"name": "Wrap", "minPct": 10, "maxPct": 15}]}
    bind = {"move": "Wrap", "side": "you", "source": "move", "text": "Wild Kelpie is hurt by Wrap!"}
    assert rec._shot_data({}, {"type": "ko", "hit": bind})["prediction"] is None
    used = {**bind, "text": "N1 used Wrap!"}
    assert rec._shot_data({}, {"type": "ko", "hit": used})["prediction"]["name"] == "Wrap"


def test_the_cast_gets_species_names(tmp_path, monkeypatch):
    import pipeline.run.recorder as R
    got = []
    monkeypatch.setattr(R, "write_cast", lambda *a, **k: got.append(a))
    rec, _ = make(tmp_path, [st()])
    rec._open()
    rec._emit("level_up", {"personality": 1, "level": 6}, st())
    rec._write_cast()
    assert got and got[-1][6](280) == "S280"


def test_the_cast_takes_the_moves_no_event_named_from_the_party(tmp_path):     # task 30 fault 13
    """A gift joined knowing M33; a move tutor (no tool logs it) teaches M44 over it: the cast reads M44 from the
    party; an unchanged party writes nothing more."""
    gift = mon(7)
    taught = NS(**{**vars(mon(7)), "moves": [44, 0, 0, 0]})
    rec, d = make(tmp_path, [st(party=[gift])] * 3 + [st(party=[taught])] * 6)
    rec._open()
    rec._emit("gift", {"personality": 7, "species": 280, "nickname": "N7", "level": 5, "moves": ["M33"]}, st())
    rec.around("interact", {}, lambda: {"status": "done", "reason": "closed"})
    rec.around("interact", {}, lambda: {"status": "done", "reason": "closed"})
    rec.around("interact", {}, lambda: {"status": "done", "reason": "closed"})
    read = [e["data"] for e in events(d) if e["type"] == "moves_read"]
    assert read == [{"personality": 7, "species": 280, "moves": ["M44"]}]
    cast = json.loads((d / "cast.json").read_text())["members"]
    assert cast[f"{7:08x}"]["moves"] == ["M44"] and cast[f"{7:08x}"]["sprites"] is not None


def test_the_intro_names_come_from_the_roms_intro_templates(tmp_path):
    from pipeline.battle.texts import Texts
    rec, _ = make(tmp_path, [st()])
    text = "Kelpie♂\nLEADER SHOAL\nchallenges you!"
    assert rec._intro_name({"text": text}) is None                       # today's literal: no name
    rec.texts = Texts({"other": {
        "trainer_intro": {"template": "{B_TRAINER1_CLASS} {B_TRAINER1_NAME}\nchallenges you!\\p"},
        "two_trainers_intro": {"template": "{B_TRAINER1_CLASS} {B_TRAINER1_NAME} and\n{B_TRAINER2_CLASS} "
                                           "{B_TRAINER2_NAME}\\lchallenge you!\\p"}}})
    assert rec._intro_name({"text": text}) == "LEADER SHOAL"
    assert rec._intro_names({"text": "Kelpie♂\nSAILOR NED and\nSAILOR IVO\nchallenge you!"}) == ["SAILOR NED", "SAILOR IVO"]
    assert rec._intro_name({"text": "LEADER SHOAL would like to battle!"}) is None   # not this ROM's line


def test_an_open_pokenav_refuses_every_act_tool_but_press_buttons(tmp_path):     # note 344
    nav = st(mode="unknown")
    nav.screen = "pokenav"
    for tool in ("buy", "choose", "advance_dialog", "walk_to", "battle_turn"):
        rec, d = make(tmp_path / tool, [nav])
        called = []
        out = rec.around(tool, {}, lambda: called.append(1) or {"status": "done"})
        assert (out["status"], out["reason"]) == ("failed", "pokenav_open") and not called, tool
        assert "press_buttons" in out["hint"] and "nothing was pressed" in out["hint"]
        end = [e for e in events(d) if e["type"] == "goal_end"]
        assert end and end[-1]["data"]["reason"] == "pokenav_open"
    rec, d = make(tmp_path / "press", [nav])
    called = []
    out = rec.around("press_buttons", {}, lambda: called.append(1) or {"status": "done"})
    assert called and out.get("reason") != "pokenav_open"


def test_an_open_start_menu_refuses_every_act_tool_but_press_buttons(tmp_path):     # note 344
    menu = st(mode="dialogue")
    menu.screen = "start_menu"
    for tool in ("buy", "choose", "advance_dialog", "answer_prompt", "walk_to", "interact"):
        rec, d = make(tmp_path / tool, [menu])
        called = []
        out = rec.around(tool, {}, lambda: called.append(1) or {"status": "done"})
        assert (out["status"], out["reason"]) == ("failed", "menu_open") and not called, tool
        assert 'press_buttons(["B"])' in out["hint"] and "nothing was pressed" in out["hint"]
        end = [e for e in events(d) if e["type"] == "goal_end"]
        assert end and end[-1]["data"]["reason"] == "menu_open"
    rec, d = make(tmp_path / "press", [menu])
    called = []
    out = rec.around("press_buttons", {}, lambda: called.append(1) or {"status": "done"})
    assert called and out.get("reason") != "menu_open"
    nav = st(mode="unknown")
    nav.screen = "pokenav"
    rec, d = make(tmp_path / "nav", [nav])
    assert rec.around("buy", {}, lambda: pytest.fail("never called"))["reason"] == "pokenav_open"


class _WurmTables(Tables):
    NAMES = {265: "Wurmple", 266: "Silcoon", 267: "Beautifly", 268: "Cascoon"}

    def species(self, i):
        return NS(name=self.NAMES.get(i, f"S{i}"))


def _evo_event(tmp_path, tool, ev, before=265, after=266, args=None):
    rec, d = make(tmp_path, [st(party=[mon(7, before)]), st(party=[mon(7, after)])])
    rec.tables = _WurmTables()
    rec.around(tool, args if args is not None else {"evolution": ev.get("decision", "allow")},
               lambda: {"status": "done", "reason": "battle_won", "new_events": [{"type": "evolution", **ev}]})
    return next(e["data"] for e in events(d) if e["type"] == "evolution")


def test_a_branched_battle_evolution_names_the_species_the_party_shows(tmp_path):
    # Wurmple has two targets: the actor's packet leaves to/to_species None
    evo = _evo_event(tmp_path, "battle_turn", {"decision": "allow", "from": "Wurmple", "to": None, "to_species": None,
                                               "personality": 7})
    assert (evo["to"], evo["to_species"], evo["personality"]) == ("Silcoon", 266, 7), evo


def test_a_single_target_battle_evolution_is_unchanged(tmp_path):
    evo = _evo_event(tmp_path, "battle_turn", {"decision": "allow", "from": "Silcoon", "to": "Beautifly",
                                               "to_species": 267, "personality": 7}, before=266, after=267)
    assert (evo["from"], evo["to"], evo["to_species"], evo["decision"]) == ("Silcoon", "Beautifly", 267, "allow"), evo


def test_a_cancel_keeps_its_decision_and_its_to(tmp_path):
    evo = _evo_event(tmp_path, "battle_turn", {"decision": "cancel", "from": "Silcoon", "to": "Beautifly",
                                               "to_species": 267, "personality": 7, "evolved": False},
                     before=266, after=266)
    assert (evo["decision"], evo["to"], evo["to_species"]) == ("cancel", "Beautifly", 267), evo


def test_a_cancel_that_evolved_anyway_keeps_asked_and_names_the_species(tmp_path):
    evo = _evo_event(tmp_path, "battle_turn", {"asked": "cancel", "evolved": True, "from": "Wurmple", "to": "Cascoon",
                                               "to_species": 268, "personality": 7}, after=268, args={"evolution": "cancel"})
    assert "decision" not in evo, evo
    assert (evo["asked"], evo["evolved"], evo["to"], evo["to_species"]) == ("cancel", True, "Cascoon", 268), evo


def test_a_field_evolution_is_unchanged(tmp_path):
    evo = _evo_event(tmp_path, "use_item", {"from": "Silcoon", "to": "Beautifly", "to_species": 267, "slot": 1,
                                            "personality": 7}, before=266, after=267, args={"item": "Rare Candy", "slot": 1})
    assert (evo["from"], evo["to"], evo["to_species"], evo["personality"]) == ("Silcoon", "Beautifly", 267, 7), evo
    assert "decision" not in evo, evo


def test_an_intro_that_names_the_trainers_last(tmp_path):
    rec, _ = make(tmp_path, [st()])
    for text, names in (("Kelpie♂\nYou are challenged by\nBug Catcher Al!\nBug Catcher Al sent out Kelpie!", ["Bug Catcher Al"]),
                        ("You are challenged by Lass Ann and\nSailor Sandy!", ["Lass Ann", "Sailor Sandy"]),
                        ("You are challenged by\nYoung Couple Thom & Kae!", ["Young Couple Thom & Kae"]),
                        ("You encountered a wild Kelpie!", [])):
        assert rec._intro_names({"text": text}) == names, text


def test_a_call_with_no_readable_text_logs_no_dialogue_of_the_tools_own(tmp_path):
    from pipeline.state.reader import GameState
    from tests.test_dialogue import ex
    reads = [("dialogue", "")] * 3 + [("overworld", "")]

    def read(c, p):
        mode, text = reads.pop(0) if len(reads) > 1 else reads[0]
        s = GameState(frame=0, mode=mode, map_group=0, map_num=9, x=1, y=1, text=text)
        s.call_unread = mode == "dialogue"
        return s
    rec, d = make(tmp_path, [st()] * 3)
    sim = NS(read=read, press=lambda seq: None, advance=lambda n: None)
    out = rec.around("advance_dialog", {}, lambda: ex(sim).advance_dialog())
    assert out["reason"] == "closed" and "phone call" in out["hint"], out
    assert not [e for e in events(d) if e["type"] == "dialogue"]
    rec.around("advance_dialog", {}, lambda: {**out, "hint": "MOM: Hello!\n" + out["hint"]})
    assert [e["data"]["lines"] for e in events(d) if e["type"] == "dialogue"] == [["MOM: Hello!"]]


def test_a_member_the_game_boxes_for_a_catch_is_logged_as_deposited(tmp_path):
    from pipeline.nuzlocke.engine import RulesEngine
    from pipeline.nuzlocke.rules import load_rules
    states = [st(party=[mon(1), mon(2)]), st(party=[mon(1), mon(3, 25)])]
    boxes = {"boxes": [{"index": 0, "name": "BOX1", "mons": [{"slot": 4, "mon": NS(personality=2, species=280)}]}]}
    for name, pc, want in (("boxed", lambda: boxes, 1), ("unread", lambda: {}, 0), ("absent", lambda: {"boxes": []}, 0)):
        rec, d = make(tmp_path / name, states)
        d.mkdir(parents=True, exist_ok=True)
        rec.engine = RulesEngine(d, load_rules(d), tmp_path)
        rec.engine.pc_reader = pc
        rec.around("advance_dialog", {}, lambda: {"status": "done", "reason": "x"})
        got = [e["data"] for e in events(d) if e["type"] == "pc_deposit"]
        assert len(got) == want and "death" not in types(d) and "record_error" not in types(d), (name, types(d))
        if want:
            assert (got[0]["personality"], got[0]["box"], got[0]["slot"], got[0]["party_slot"]) == (2, 0, 4, 1)
            assert 2 in rec.engine.ledger.boxed and not rec.engine.ledger.dead


def _boxes(*mons):
    return {"boxes": [{"index": 0, "name": "BOX1", "mons": [{"slot": i, "mon": m} for i, m in enumerate(mons)]}]}


def _leaves(tmp_path, tool="press_buttons", gone=None, out=None, after=None, pc=None):
    """Member 2 is gone from the party over one call; the pc_deposit events, and the engine."""
    from pipeline.nuzlocke.engine import RulesEngine
    from pipeline.nuzlocke.rules import load_rules
    gone = gone or mon(2)
    rec, d = make(tmp_path, [st(party=[mon(1), gone]), st(party=[mon(1)]) if after is None else after])
    d.mkdir(parents=True, exist_ok=True)
    rec.engine = RulesEngine(d, load_rules(d), tmp_path)
    rec.engine.pc_reader = pc or (lambda: _boxes(mon(2)))
    rec.engine.check = lambda *a, **k: None
    said = rec.around(tool, {}, lambda: out or {"status": "done", "reason": "x"})
    assert "record_error" not in said, said["record_error"]
    return [e["data"] for e in events(d) if e["type"] == "pc_deposit"], rec.engine, d


@pytest.mark.parametrize("why", ["bury", "bench", "manual"])
def test_a_pc_tools_deposit_is_logged_once(tmp_path, why):
    tool = why if why != "manual" else "pc_deposit"
    ev = {"type": "pc_deposit", "personality": 2, "species": 280, "box": 1, "slot": 1, "party_slot": 2, "why": why}
    got, *_ = _leaves(tmp_path, tool, out={"status": "done", "reason": "deposited", "pc_event": ev})
    assert [(e["why"], e["box"]) for e in got] == [(why, 0)]


@pytest.mark.parametrize("case", ["fell", "at 0 HP", "traded", "party unread", "box slot unread", "box HP 0"])
def test_a_member_gone_for_another_reason_logs_no_deposit(tmp_path, case):
    faint = {"type": "faint", "personality": 2, "hit": {}, "target": {"species_id": 280}}
    kw = {"fell": {"tool": "battle_turn", "out": {"status": "done", "reason": "turn", "new_events": [faint]}},
          "at 0 HP": {"gone": mon(2, hp=0)},
          "traded": {"pc": lambda: _boxes(mon(9)), "after": st(party=[mon(1), mon(8, 30)])},
          "party unread": {"after": st(party=[mon(1), {"bad_checksum": True}]), "pc": lambda: _boxes()},
          "box slot unread": {"pc": lambda: _boxes({"bad_checksum": True})},
          "box HP 0": {"pc": lambda: _boxes(mon(2, hp=0))}}[case]
    assert _leaves(tmp_path, **kw)[0] == []


def test_the_ledger_folds_a_deposit_by_the_game_as_it_lived_it(tmp_path):
    from pipeline.nuzlocke.engine import RulesEngine
    from pipeline.nuzlocke.rules import load_rules
    got, eng, d = _leaves(tmp_path)
    again = RulesEngine(d, load_rules(d), tmp_path).ledger
    assert len(got) == 1 and again.boxed == eng.ledger.boxed == {2}
    assert (again.dead, again.party_mons, again.temporary) == (eng.ledger.dead, eng.ledger.party_mons, eng.ledger.temporary)


def test_undiscovered_boxes_are_unread_boxes(tmp_path):
    from pipeline.state.storage import NOT_DISCOVERED
    assert _leaves(tmp_path, pc=lambda: {"current_box": NOT_DISCOVERED, "boxes": NOT_DISCOVERED})[0] == []


# -- held items lost in a battle -----------------------------------------------------------------------------
class ItemTables(Tables):
    def item(self, i):
        return NS(name=f"I{i}")


def holding(p, item, **kw):
    m = mon(p, **kw)
    m.held_item = item
    return m


def _item_battle(tmp_path, start, end, extra=None):
    """One wild battle: party `start` as it begins, `end` once it is won."""
    foe = [mon(9, 261, level=3)]
    rec, d = make(tmp_path, [st(party=start), st("battle", party=start, enemy=foe), st("battle", party=start, enemy=foe),
                             st(party=end), *([] if extra is None else extra)])
    rec.tables = ItemTables()
    rec.around("walk_to", {}, lambda: {"status": "interrupted", "reason": "battle", "hint": "battle started: x"})
    out = rec.around("battle_turn", {"action": {"move": 0}}, lambda: {
        "status": "done", "reason": "battle_won", "new_events": [{"type": "battle_end", "outcome": "won"}]})
    assert "record_error" not in out, out["record_error"]
    return rec, d, out, next(e["data"] for e in events(d) if e["type"] == "battle_end")


@pytest.mark.parametrize("start, end, lost", [
    ([(1, 5)], [(1, 0)], [(0, 1, "I5", None)]),                                   # eaten, knocked off, thrown
    ([(1, 5)], [(1, 6)], [(0, 1, "I5", "I6")]),                                   # swapped by the foe's Trick
    ([(1, 5), (2, 6)], [(2, 6), (1, 0)], [(1, 1, "I5", None)]),                   # reordered: matched by Pokemon
    ([(1, 5), (2, 6)], [(1, 6), (2, 5)], [(0, 1, "I5", "I6"), (1, 2, "I6", "I5")]),
    ([(1, 5)], [(1, 5), (3, 7)], []),                                             # a catch joins holding an item
    ([(1, 0)], [(1, 7)], []),                                                     # gained (Pickup): nothing lost
    ([(1, 5)], [(1, 5)], [])])
def test_a_battles_end_names_who_lost_a_held_item(tmp_path, start, end, lost):
    _, _, out, data = _item_battle(tmp_path, [holding(*x) for x in start], [holding(*x) for x in end])
    want = [{"slot": s, "name": f"N{p}", "began_with": a, "holds_now": b} for s, p, a, b in lost]
    assert data.get("held_items_lost", []) == want and out.get("held_items_lost", []) == want
    assert ("held_items_lost" in data) is ("held_items_lost" in out) is bool(want)


def test_held_items_lost_is_of_that_call_only(tmp_path):
    rec, _, out, _ = _item_battle(tmp_path, [holding(1, 5)], [holding(1, 0)])
    assert out["held_items_lost"]
    assert "held_items_lost" not in rec.around("walk_to", {}, lambda: {"status": "done", "reason": "arrived"})


def test_an_old_logs_battle_start_without_items_claims_nothing(tmp_path):
    """A restart in mid-battle on a log written before battle_start carried `held_item`."""
    foe = [mon(9, 261, level=3)]
    rec, d = make(tmp_path, [st("battle", enemy=foe), st(party=[holding(1, 0)])])
    d.mkdir(parents=True)
    log = EventLog(d / "events.jsonl")
    log.append("battle_start", {"kind": "wild", "opponent": [], "party": [{"personality": 1, "species": 280}]})
    rec.tables = ItemTables()
    out = rec.around("battle_turn", {"action": {"move": 0}}, lambda: {
        "status": "done", "reason": "battle_won", "new_events": [{"type": "battle_end", "outcome": "won"}]})
    assert "record_error" not in out and "held_items_lost" not in out
    assert [e["type"] for e in events(d)].count("battle_start") == 1


def test_two_battles_in_one_grind_each_say_their_own_lost_item(tmp_path):
    from pipeline.run.recorder import PART
    a, b, c = [holding(1, 5), holding(2, 6)], [holding(1, 0), holding(2, 6)], [holding(1, 0), holding(2, 0)]
    foes = [[mon(9, 261)], [mon(10, 261)]]
    seq = [st(party=a),                                                        # the call's start
           st("battle", party=a, enemy=foes[0]), st(party=b),                  # battle 1: found, won
           st("battle", party=b, enemy=foes[1]), st(party=c),                  # battle 2
           st(party=c)]
    rec, d = make(tmp_path, seq)
    rec.tables = ItemTables()

    def grind():
        part = PART.get()
        for _ in range(2):
            part("find_encounter", {}, {"status": "interrupted", "reason": "battle", "hint": "battle started: x"})
            part("battle_turn", {"action": {"move": 0}}, {"status": "done", "reason": "battle_won",
                                                          "new_events": [{"type": "battle_end", "outcome": "won"}]})
        return {"status": "done", "reason": "battles"}
    out = rec.around("grind", {}, grind)
    assert "record_error" not in out, out["record_error"]
    ends = [e["data"].get("held_items_lost") for e in events(d) if e["type"] == "battle_end"]
    assert [[x["name"] for x in rows] for rows in ends] == [["N1"], ["N2"]]
    assert [x["name"] for x in out["held_items_lost"]] == ["N1", "N2"]


# -- a shiny gift sent to the PC is logged from the box --------------------------------------------------------
@pytest.mark.parametrize("read", [True, False])
def test_a_boxed_gift_logs_what_its_box_says_and_unknown_only_when_the_pc_is_unread(tmp_path, read):
    class GenderTables(Tables):
        def species(self, i):
            return NS(name=f"S{i}", gender_ratio=0)          # always male: read from the personality either way

    party = [mon(i) for i in range(1, 7)]
    rec, d = _with_engine(tmp_path, [st(party=party), st(party=party)])
    rec.tables = GenderTables()
    boxed = mon(77, 351, level=12)
    boxed.shiny, boxed.is_egg = True, False
    rec.engine.pc_reader = (lambda: _boxes(boxed)) if read else None
    nick = {"type": "nickname", "personality": 77, "species": 351, "name": "Doldrums", "where": "box"}
    out = rec.around("nickname", {"name": "Doldrums"}, lambda: {
        "status": "done", "reason": "named", "nickname_event": nick})
    assert "record_error" not in out, out["record_error"]
    gift = next(e["data"] for e in events(d) if e["type"] == "gift" and e["data"]["personality"] == 77)
    assert gift["gender"] == "M"
    assert (gift["shiny"], gift["level"]) == ((True, 12) if read else (None, None))
    assert set(gift.get("unknown") or []) == (set() if read else {"level", "shiny"})


# -- a catch closed by its naming, read before the game gives items back ----------------------------------------
@pytest.mark.parametrize("mode, holds, said", [
    ("battle", 0, None), ("unknown", 0, None),                    # not back yet, or never: not known
    ("battle", 5, "absent"),                                      # nothing differs: nothing to say
    ("overworld", 0, [{"slot": 0, "name": "N1", "began_with": "I5", "holds_now": None}])])
def test_a_catch_closed_by_nickname_says_lost_items_only_once_they_can_be_read(tmp_path, mode, holds, said):
    start, foe = [holding(1, 5)], [mon(77, 261, level=3)]
    end = [holding(1, holds), mon(77, 261)]
    rec, d = make(tmp_path, [st(party=start), *[st("battle", party=start, enemy=foe)] * 4,
                             st(mode, party=end, enemy=foe)])
    rec.tables = ItemTables()
    rec.around("walk_to", {}, lambda: {"status": "interrupted", "reason": "battle", "hint": "battle started: x"})
    rec.around("catch", {"ball": "Poke Ball"}, lambda: {
        "status": "interrupted", "reason": "choice_prompt", "prompt_kind": "nickname", "hint": "Gotcha!\nS261 was caught!"})
    out = rec.around("nickname", {"name": "Knot"}, lambda: {"status": "done", "reason": "named", "nickname_event": {
        "type": "nickname", "personality": 77, "species": 261, "name": "Knot", "where": "party"}})
    assert "record_error" not in out, out["record_error"]
    data = next(e["data"] for e in events(d) if e["type"] == "battle_end")
    assert data["outcome"] == "caught"
    for got in (data, out):
        assert got.get("held_items_lost", "absent") == said


def test_a_future_sight_that_lands_has_no_prediction(tmp_path):
    rec, _ = make(tmp_path, [st()])
    rec._preview = {"mine": [{"move": "Future Sight", "maxPct": 0.0}], "theirs": []}
    hit = {"move": "Future Sight", "side": "you", "text": "Wild WURMPLE took the Future Sight attack!"}
    assert rec._shot_data({}, {"type": "ko", "hit": hit})["prediction"] is None
    hit["text"] = "HOTWINGS used Future Sight!"
    assert rec._shot_data({}, {"type": "ko", "hit": hit})["prediction"] == {"move": "Future Sight", "maxPct": 0.0}
