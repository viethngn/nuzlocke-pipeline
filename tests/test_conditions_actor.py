"""Conditions tracker inside the battle actor: text feed, turn count, discovery queue, reset."""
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
    a.log_turn = lambda: reads.append(1) or 4
    r = a.battle_turn({"move": 0})
    hits = next(e["hits"] for e in r["new_events"] if e["type"] == "hits")
    assert hits and {h["turn"] for h in hits} == {4} and a.conditions.turn == 5
    a._reset_battle()                       # the battle ends: a new one starts at 1, the log is not read again
    a._begin({"type": "battle_turn"})
    assert a.conditions.turn == 1 and reads == [1]


def test_restart_with_no_open_battle_starts_at_one():
    f = FakeBattle(seed_turn(), "act")
    a = BattleActor(f, make_profile(("over", "battle")), actor_tables(), reader=f.reader)
    a.log_turn = lambda: None
    a.battle_turn({"move": 0})
    assert a.conditions.turn == 2
