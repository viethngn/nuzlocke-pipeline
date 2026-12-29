"""Conditions tracker inside the battle actor: text feed, turn count, discovery queue, reset."""
import json

from pipeline.battle.actor import BattleActor
from pipeline.battle.condition_discovery import DiscoveryQueue, resolve_pairs, step_conditions
from pipeline.rom.discover.core import Found
from tests.helpers.fake_battle import BM, FakeBattle, act, make_profile, move_menu, text
from tests.test_actor import FADE, OVER
from tests.test_actor import tables as actor_tables

WIN = 0x200


class WindowFake(FakeBattle):
    """FakeBattle that also serves the discovery window; word BM+0x1004 gets bit 2 once the seed text shows."""
    def read_many(self, ranges):
        plain = [r for r in ranges if r[0] != BM - WIN]
        got = iter(super().read_many(plain)) if plain else iter(())
        out = []
        for a, n in ranges:
            if a == BM - WIN:
                b = bytearray(n)
                if "seeded" in self.node.get("text", ""):
                    b[WIN + 0x1004:WIN + 0x1008] = (1 << 2).to_bytes(4, "little")
                out.append(bytes(b))
            else:
                out.append(next(got))
        return out


def seed_turn():
    return {"act": act(lambda f: {0: "move"}.get(f.vals["act"])), "move": move_menu(lambda f: "t1", nmoves=2),
            "t1": text("HOTWINGS used Ember!", "t2"), "t2": text("Foe Wurmple was seeded!", "t3"),
            "t3": text("Foe Wurmple fell for\nthe Taunt!", "act2"), "act2": act(None, on={"A": None}),
            "over": OVER, "fade": FADE}


def test_actor_feeds_conditions_and_counts_turns():
    f = FakeBattle(seed_turn(), "act")
    a = BattleActor(f, make_profile(("over", "battle")), actor_tables(), reader=f.reader)
    r = a.battle_turn({"move": 0})
    assert r["status"] == "done", r
    c = a.conditions.export()
    assert c.turn == 2 and c.has("foe", "leech_seed") and c.get("foe", "taunt").turns == 2
    assert c.last_move["you"] == "ember"
    assert r["state_summary"]["conditions"]["foe"]["volatiles"] == {"leech_seed": True, "taunt": 2}
    assert a.field is a.conditions.field
    # the fake serves no discovery window: the actor notes it and carries on
    assert a.discovery_error is not None and a.discovery.pairs == []


def test_actor_queues_discovery_pairs(tmp_path):
    f = WindowFake(seed_turn(), "act")
    a = BattleActor(f, make_profile(("over", "battle")), actor_tables(), reader=f.reader, run_dir=tmp_path)
    assert a.battle_turn({"move": 0})["status"] == "done"
    assert a.discovery_error is None
    assert "leech_seed" in {p["item"] for p in a.discovery.pairs}
    assert (tmp_path / "discovery_queue.jsonl").exists()
    pair = next(p for p in a.discovery.pairs if p["item"] == "leech_seed")       # a second pair, which leaves it unchanged
    with open(tmp_path / "discovery_queue.jsonl", "a") as q:
        q.write(json.dumps({**pair, "item": "weather_rain", "after": pair["before"]}) + "\n")
    res = resolve_pairs(DiscoveryQueue.load(tmp_path))
    assert res["gStatuses3"]["addr"] == BM + 0x1000
    out = Found()
    assert step_conditions(None, None, out, [tmp_path / "discovery_queue.jsonl"])
    assert out.symbols["gStatuses3"].addr == BM + 0x1000
    assert "conditions.gDisableStructs" in out.pending
    empty = Found()
    assert not step_conditions(None, None, empty, [])
    assert "conditions" in empty.pending


def test_actor_resets_conditions_when_battle_ends():
    f = FakeBattle(seed_turn(), "act")
    a = BattleActor(f, make_profile(("over", "battle")), actor_tables(), reader=f.reader)
    a.battle_turn({"move": 0})
    assert a.conditions.export().has("foe", "leech_seed")
    a._ended(a._begin({"type": "battle_turn"}))
    assert a.conditions.export().turn == 1 and not a.conditions.export().vol["foe"]


def test_restart_mid_battle_resumes_the_logged_turn():
    """A server restart mid-battle (notes 85): the next turn is the log's count, read once per actor."""
    reads = []
    f = FakeBattle(seed_turn(), "act")
    a = BattleActor(f, make_profile(("over", "battle")), actor_tables(), reader=f.reader)
    a.log_battle = lambda: reads.append(1) or {"turn": 4, "steps": [], "complete": True}
    r = a.battle_turn({"move": 0})
    hits = next(e["hits"] for e in r["new_events"] if e["type"] == "hits")
    assert hits and {h["turn"] for h in hits} == {4} and a.conditions.turn == 5
    a._reset_battle()                       # the battle ends: a new one starts at 1, the log is not read again
    a._begin({"type": "battle_turn"})
    assert a.conditions.turn == 1 and reads == [1]


def test_restart_with_no_open_battle_starts_at_one():
    f = FakeBattle(seed_turn(), "act")
    a = BattleActor(f, make_profile(("over", "battle")), actor_tables(), reader=f.reader)
    a.log_battle = lambda: None
    a.battle_turn({"move": 0})
    assert a.conditions.turn == 2


def test_restart_with_no_log_in_an_open_battle_leaves_chains_unknown():
    f = FakeBattle(seed_turn(), "act")
    a = BattleActor(f, make_profile(("over", "battle")), actor_tables(), reader=f.reader)
    a.log_battle = lambda: None
    a._begin({"type": "battle_turn"})
    assert a.conditions.export().streak == {"you": None, "foe": None}


def field_turn():
    """One turn that leaves rain, a foe screen, Stealth Rock on our side and our first move (a Choice lock's source)."""
    return {"act": act(lambda f: {0: "move"}.get(f.vals["act"])), "move": move_menu(lambda f: "t1", nmoves=2),
            "t1": text("HOTWINGS used Ember!", "t2"), "t2": text("Foe Wurmple used Rain Dance!", "t3"),
            "t3": text("It started to rain!", "t4"), "t4": text("Foe's Light Screen\nraised SP. DEF!", "t5"),
            "t5": text("Pointed stones float in the air\naround your team!", "t6"),
            "t6": text("Foe Wurmple fell for\nthe Taunt!", "act2"), "act2": act(None, on={"A": None}),
            "over": OVER, "fade": FADE}


def logged(r, *extra):
    """The run log of a battle whose one call returned `r`, as the recorder writes it."""
    hits = next((e["hits"] for e in r["new_events"] if e["type"] == "hits"), [])
    return [{"type": "battle_start", "data": {}}, {"type": "goal_start", "data": {"tool": "battle_turn"}},
            {"type": "turn", "data": {"tool": "battle_turn", "action": {"move": 0}, "text": r.get("hint"),
                                      "status": r["status"], "reason": r["reason"], "hits": hits}},
            {"type": "goal_end", "data": {"tool": "battle_turn", "status": r["status"], "reason": r["reason"]}},
            *extra]


def restarted(events):
    """A fresh actor (a restarted server) on the same battle, its trackers rebuilt from `events`."""
    from pipeline.run.recorder import open_battle_log
    f = FakeBattle(field_turn(), "act2")
    a = BattleActor(f, make_profile(("over", "battle")), actor_tables(), reader=f.reader)
    a.log_battle = lambda: open_battle_log(events)
    a._begin({"type": "battle_turn"})
    return a


def test_restart_mid_battle_replays_the_logged_conditions():
    """A restart mid-battle rebuilds weather, screens, hazards, volatiles, last/first moves (Choice lock) and the turn
    from the log: the same conditions as the tracker that never stopped."""
    f = FakeBattle(field_turn(), "act")
    live = BattleActor(f, make_profile(("over", "battle")), actor_tables(), reader=f.reader)
    r = live.battle_turn({"move": 0})
    assert r["status"] == "done", r
    want = live.conditions.export()
    assert want.weather == "rain" and want.hazards("you") == {"stealth_rock": 1} and "light_screen" in want.side["foe"]
    a = restarted(logged(r))
    got = a.conditions.export()
    assert got.compact() == want.compact() and got.first_move == want.first_move
    assert want.first_move["you"] == "ember" and a.field.export() == live.field.export() and not got.notes
    a._reset_battle()                       # the next battle starts clean
    assert a.conditions.export().compact() == {"you": {}, "foe": {}, "turn": 1} and a.field.export()["weather"] is None


def test_restart_after_an_unlogged_call_says_the_field_is_unknown():
    """A battle call that failed after pressing left no text in the log: what the log holds is rebuilt, and the rest
    is said to be unknown until the battle ends."""
    from pipeline.battle.conditions import RESTORE_NOTE
    f = FakeBattle(field_turn(), "act")
    r = BattleActor(f, make_profile(("over", "battle")), actor_tables(), reader=f.reader).battle_turn({"move": 0})
    lost = [{"type": "goal_start", "data": {"tool": "battle_turn"}},
            {"type": "goal_end", "data": {"tool": "battle_turn", "status": "failed", "reason": "timeout"}}]
    a = restarted(logged(r, *lost))
    assert a.conditions.export().weather == "rain"
    assert a.conditions.export().compact()["notes"] == [RESTORE_NOTE]
    a._reset_battle()
    assert not a.conditions.export().notes


def test_the_tracker_carries_the_roms_phrase_check():
    from pipeline.battle.conditions import ConditionsTracker
    t = ConditionsTracker(phrase_check={"loaf": False, "recharge": True,
                                        "field.weather_end.the rain stopped": False})
    t.feed("It started to rain!")
    c = t.export()
    assert c.unconfirmed == ["loaf"]
    assert t.field.export()["weather_may_be"] == [None]
    assert ConditionsTracker().export().unconfirmed == []      # no battle_text.json: every phrase confirmed


def test_a_live_actor_gives_its_trackers_the_roms_phrase_check(monkeypatch):
    import pipeline.battle.actor as actor_mod
    from pipeline.battle.texts import Texts
    check = {"loaf": False, "recharge": True}
    monkeypatch.setattr(actor_mod, "load_texts", lambda rom_id: Texts({"phrase_check": check}))
    f = FakeBattle(seed_turn(), "act")
    a = BattleActor(f, make_profile(("over", "battle")), actor_tables(), reader=f.reader)
    assert a.texts.phrase_check == check and a.conditions.phrase_check == check
    assert a.conditions.field is a.field and a.field.phrase_check == check


def test_each_read_says_whether_ram_gave_the_weather(monkeypatch):
    """`_tracked` sets the field's ram_read on every read: a read with no RAM weather reopens the text's doubt,
    whichever tracker exports first."""
    from types import SimpleNamespace as NS

    import pipeline.battle.actor as actor_mod
    from pipeline.battle.texts import Texts
    monkeypatch.setattr(actor_mod, "load_texts",
                        lambda rom_id: Texts({"phrase_check": {"field.weather_end.the rain stopped": False}}))
    f = FakeBattle(seed_turn(), "act")
    a = BattleActor(f, make_profile(("over", "battle")), actor_tables(), reader=f.reader)
    a.field.feed("It started to rain!")
    reads = iter(["rain", None])
    monkeypatch.setattr(actor_mod, "weather_from_ram", lambda c, p: next(reads))
    assert a._tracked(NS()).field["weather_may_be"] == []
    assert a._tracked(NS()).field["weather_may_be"] == [None]
