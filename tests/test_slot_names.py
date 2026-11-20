"""Live-run note 102: battle_turn({"item": "Potion", "target": 5}) meant party slot 5 and healed slot 6 (the battle
tools count from 0, use_item from 1). Every slot argument also takes the nickname, and a number is named back."""
from types import SimpleNamespace as NS

import pytest

from pipeline import mcp_server
from pipeline.battle.actor import BattleActor
from pipeline.exec.executor import Executor
from pipeline.state.slots import describe, resolve_slot
from tests.helpers.fake_battle import FakeBattle, bmon, make_profile
from tests.test_actor import PARTY4
from tests.test_actor_items import HOT, ITEMS, KNOWN, nodes, tables

TEAM = [NS(nickname=n) for n in ("Tidewind", "Gull", "Knot", "Shoal", "Buoybell", "Harpoon")]


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    mcp_server._ctx.clear()
    monkeypatch.delenv("NUZ_ROM_ID", raising=False)
    monkeypatch.setattr(mcp_server, "_play", lambda tool, args, fn: fn())
    yield
    mcp_server._ctx.clear()


def test_resolver():
    assert resolve_slot(" buoybell ", TEAM, 0, "target") == (4, None)
    assert resolve_slot("BUOYBELL", TEAM, 1, "slot") == (5, None)
    assert resolve_slot(5, TEAM, 0, "target") == (5, None)          # a number keeps its meaning
    n, why = resolve_slot("Buoy", TEAM, 0, "target")
    assert n is None and "Buoybell" in why and "Harpoon" in why and "nothing was pressed" in why
    assert describe(5, TEAM, 0, "target") == "Harpoon (party slot 6; `target` counts from 0)"
    assert describe(5, TEAM, 1, "slot") == "Buoybell (party slot 5; `slot` counts from 1)"
    assert describe(9, TEAM, 0, "target") is None


def _battle(monkeypatch):
    f = FakeBattle(nodes(), "act", party=[dict(m) for m in PARTY4], player=bmon(personality=HOT), items=list(ITEMS))
    prof = make_profile(KNOWN, bag=True, items=True, party_menu=True)
    a = BattleActor(f, prof, tables(), reader=f.reader)
    ex = Executor(f, prof, None, reader=f.reader, battle=a)
    mcp_server._ctx.update(client=f, profile=prof, executor=ex)
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: NS(party=a._party()))
    return f


def test_potion_by_name_heals_the_named_pokemon(monkeypatch):
    f = _battle(monkeypatch)
    r = mcp_server.battle_turn({"item": "Potion", "target": "benched"})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert f.party[2]["hp"] == 20 and r["item_event"]["target"] == 2
    assert r["resolved"] == ["Potion on BENCHED (party slot 3; `target` counts from 0)"]


def test_a_number_is_named_back(monkeypatch):
    _battle(monkeypatch)
    r = mcp_server.battle_turn({"item": "Potion", "target": 2})
    assert r["resolved"] == ["Potion on BENCHED (party slot 3; `target` counts from 0)"], r


def test_unknown_name_refused_with_nothing_pressed(monkeypatch):
    f = _battle(monkeypatch)
    r = mcp_server.battle_turn({"item": "Potion", "target": "Buoybell"})
    assert (r["status"], r["reason"]) == ("failed", "unknown_name") and f.presses == [], r
    assert "HOTWINGS" in r["hint"] and "BENCHED" in r["hint"]


def test_doubles_orders_resolve_switch_and_item_target_not_move_target(monkeypatch):
    seen = []
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, NS(battle_turn=lambda a: seen.append(a) or {})))
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: NS(party=TEAM))
    r = mcp_server.battle_turn({"orders": [{"pos": "left", "move": 1, "target": "foe_right"},
                                           {"pos": "right", "switch": "harpoon"}]})
    assert seen[-1]["orders"] == [{"pos": "left", "move": 1, "target": "foe_right"}, {"pos": "right", "switch": 5}]
    assert r["resolved"] == ["right: switch to Harpoon (party slot 6; `switch` counts from 0)"]
    mcp_server.battle_turn({"orders": [{"pos": "left", "item": "Potion", "target": "Buoybell"}]})
    assert seen[-1]["orders"][0]["target"] == 4


FIELD = [
    ("use_item", lambda: mcp_server.use_item("Potion", "Buoybell"), lambda a: a[1] == 5),
    ("give_item", lambda: mcp_server.give_item("Buoybell", "Oran Berry"), lambda a: a[0] == 5),
    ("take_item", lambda: mcp_server.take_item("Buoybell"), lambda a: a[0] == 5),
    ("party_order", lambda: mcp_server.party_order("Tidewind", "Buoybell"), lambda a: a == (1, 5)),
    ("pc_deposit", lambda: mcp_server.pc_deposit("Buoybell", 2), lambda a: a == (5, 2)),
    ("bury", lambda: mcp_server.bury("Buoybell"), lambda a: a[0] == 5),
    ("bench", lambda: mcp_server.bench("Buoybell"), lambda a: a[0] == 5),
    ("choose_party", lambda: mcp_server.choose_party(["Buoybell", 1]), lambda a: a[0] == [5, 1]),
    ("grind", lambda: mcp_server.grind(slots=["Buoybell"]), lambda a: a[2] == [5]),
    ("pc_withdraw", lambda: mcp_server.pc_withdraw(1, "Cowrie"), lambda a: a == (1, 3)),
    ("unbench", lambda: mcp_server.unbench("Box 1", "cowrie"), lambda a: a == ("Box 1", 3)),
    ("pc_move", lambda: mcp_server.pc_move(1, "Cowrie", 2), lambda a: a == (1, 3, 2)),
]


@pytest.mark.parametrize("tool,call,ok", FIELD, ids=[t for t, _, _ in FIELD])
def test_each_field_tool_accepts_a_name(monkeypatch, tool, call, ok):
    seen = []
    pc = {"boxes": [{"index": 0, "name": "Box 1", "mons": [{"slot": 2, "mon": NS(nickname="Cowrie")}]},
                    {"index": 1, "name": "Box 2", "mons": []}]}
    ex = NS(_read_pc=lambda: pc, **{tool: lambda *a, **k: seen.append(a) or {"status": "done"}})
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, ex))
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: NS(party=TEAM))
    monkeypatch.setattr(mcp_server, "_level_cap_now", lambda: 20)
    r = call()
    assert seen and ok(seen[0]), seen
    assert any("counts from 1" in n for n in r["resolved"]), r


def test_docstrings_say_where_slots_count_from_and_recommend_the_nickname():
    for t in ("battle_turn", "use_item", "give_item", "take_item", "party_order", "pc_deposit", "pc_withdraw",
              "pc_move", "bury", "bench", "unbench", "grind", "choose_party"):
        doc = getattr(mcp_server, t).__doc__
        assert "counts from 0" in doc or "counted from 1" in doc, t
        assert "nickname" in doc, t
    assert "counts from 0" in mcp_server.battle_turn.__doc__[:900]


def test_field_unknown_name_refused_with_nothing_called(monkeypatch):
    seen = []
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, NS(use_item=lambda *a, **k: seen.append(a))))
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: NS(party=TEAM))
    r = mcp_server.use_item("Potion", "Nobody")
    assert (r["status"], r["reason"]) == ("failed", "unknown_name") and not seen and "Buoybell" in r["hint"]
