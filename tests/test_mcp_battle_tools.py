import asyncio
from types import SimpleNamespace as NS

import pytest

from pipeline import mcp_server
from pipeline.battle.actor import BattleActor
from pipeline.exec.executor import Executor
from pipeline.state.reader import GameState
from tests.helpers.fake_battle import FakeBattle, FakeTables, act, make_profile, text

OVER = {"cb2": "over"}
FADE = {"text": "", "auto": (40, "over")}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    mcp_server._ctx.clear()
    monkeypatch.delenv("NUZ_ROM_ID", raising=False)
    yield
    mcp_server._ctx.clear()


def _tool_names():
    tools = mcp_server.mcp.list_tools()
    if asyncio.iscoroutine(tools):
        tools = asyncio.run(tools)
    return {t.name for t in tools}


def install(nodes, start, **kw):
    f = FakeBattle(nodes, start, **kw)
    prof = make_profile(("over", "battle"), yes_no=True)
    actor = BattleActor(f, prof, FakeTables(), reader=f.reader)
    ex = Executor(f, prof, None, reader=f.reader, battle=actor)
    mcp_server._ctx.update(client=f, profile=prof, executor=ex)
    return f, actor


def prompt_nodes(msg):
    return {"p": {"ctrl": "yesno", "text": msg, "on": {"A": "fade", "B": "fade"}},
            "fade": FADE, "over": OVER}


def test_battle_tools_registered():
    assert {"battle_preview", "battle_turn", "catch", "learn_move", "answer_prompt"} <= _tool_names()


def test_battle_preview_error_outside_battle():
    install({"over": OVER}, "over")
    out = mcp_server.battle_preview()
    assert "error" in out and "not in a battle" in out["error"]


def test_battle_preview_error_without_bridge():
    assert "error" in mcp_server.battle_preview()


@pytest.mark.parametrize("answer,key", [("yes", "A"), ("no", "B")])
def test_answer_prompt_yes_no(answer, key):
    f, _ = install(prompt_nodes("Use next POKéMON?"), "p", trainer=True)   # a trainer battle that ends: won
    out = mcp_server.answer_prompt(answer, "keep going")
    assert f.keys()[0] == key, f.keys()
    assert out["status"] == "done" and out["reason"] == "battle_won", out
    ev = out["new_events"][0]
    assert ev["type"] == "prompt_answer" and ev["prompt_kind"] == "use_next" and ev["answer"] == answer


def test_answer_prompt_refuses_learn_move():
    f, _ = install(prompt_nodes("Delete a move to make room for\nEMBER?"), "p")
    out = mcp_server.answer_prompt("yes")
    assert out["status"] == "failed" and out["reason"] == "wrong_tool" and "learn_move" in out["hint"]
    assert f.keys() == [] and f.cur == "p"


def test_answer_prompt_refuses_when_no_prompt_or_bad_answer():
    f, _ = install({"a": act(None, on={"A": None}), "over": OVER}, "a")
    out = mcp_server.answer_prompt("yes")
    assert out["reason"] == "not_my_turn" and f.keys() == []
    f2, _ = install(prompt_nodes("Use next POKéMON?"), "p")
    assert mcp_server.answer_prompt("maybe")["reason"] == "bad_action" and f2.keys() == []


def test_answer_prompt_refuses_unknown_prompt():
    f, _ = install(prompt_nodes("Teleport the gym?"), "p")
    out = mcp_server.answer_prompt("yes")
    assert out["reason"] == "unknown_prompt" and f.keys() == []


def test_walk_to_battle_hint():
    ex = NS(walk_to=lambda x, y, avoid_grass=True, fight_trainers=False, confirm=False, detour_limit=1.5, onto_trigger=False: {"status": "interrupted", "reason": "battle"},
            interact=lambda d=None: {"status": "done", "reason": "reached", "hint": "x"})
    mcp_server._ctx.update(client=None, profile=None, executor=ex)
    out = mcp_server.walk_to(1, 2)
    assert "battle_turn({'advance': true})" in out["hint"]
    assert "battle_turn" not in mcp_server.interact().get("hint", "")


def _routing(monkeypatch, mode, field_calls):
    """learn_move's MCP routing with read_state pinned to `mode`; field_learn_move is recorded, not run."""
    from tests.test_actor import PARTY4, mk
    from tests.test_actor_learn import KNOWN, _evo_learn_nodes
    f, a = mk(_evo_learn_nodes(), party=PARTY4, known=KNOWN + ("evo",), yes_no=True, forget_cursor=True)
    ex = Executor(f, a.profile, None, reader=f.reader, battle=a)
    monkeypatch.setattr(ex, "field_learn_move", lambda forget: field_calls.append(forget) or {"reason": "field"})
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: GameState(
        frame=1, mode=mode, map_group=0, map_num=0, x=0, y=0))
    mcp_server._ctx.update(client=f, profile=a.profile, executor=ex)
    return f, a


def test_learn_move_inside_a_post_battle_evolution_reaches_the_actor(monkeypatch):
    # the scene runs on its own callback after the battle: read_state says "unknown", the actor owns the question
    field = []
    f, a = _routing(monkeypatch, "unknown", field)
    assert mcp_server.battle_turn({"move": 0})["reason"] == "evolution"
    r = mcp_server.battle_turn({"evolution": "allow"}, "evolve")
    assert r["prompt_kind"] == "learn_move" and a.in_evolution_scene(), r
    r = mcp_server.learn_move(3, "Ember over Vine Whip")
    assert field == [] and r["status"] == "done" and r["reason"] == "battle_won", r
    assert [(e["mon"], e["forgot"]) for e in r["new_events"] if e["type"] == "move_learned"] == [("HOTWINGS", "Vine Whip")]


def test_learn_move_outside_battle_without_a_scene_goes_to_the_field(monkeypatch):
    # a TM or Rare Candy question: mode "unknown" and no evolution scene open
    field = []
    f, a = _routing(monkeypatch, "unknown", field)
    f.cur = "over"
    assert not a.in_evolution_scene()
    assert mcp_server.learn_move(2, "x")["reason"] == "field" and field == [2] and f.keys() == []


def test_learn_move_in_battle_goes_to_the_actor(monkeypatch):
    field = []
    f, _ = _routing(monkeypatch, "battle", field)
    r = mcp_server.learn_move(None, "x")             # the action menu, no prompt: the actor refuses
    assert field == [] and r["reason"] == "not_my_turn" and f.keys() == []


def test_get_state_battle_block(monkeypatch):
    f, _ = install({"a": act(None, on={"A": None}), "over": OVER}, "a")
    st = NS(mode="battle", summary=lambda: {"mode": "battle"})
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: st)
    out = mcp_server.get_state()
    b = out["battle"]
    assert b["phase"] == "action_menu"
    assert set(b["you"]) == {"name", "hp", "status"} and set(b["foe"]) == {"name", "hp", "status"}
    assert b["you"]["hp"] == "18/20"
    assert "prompt_kind" not in b
    f.cur = "a"


def test_orders_form_documented():
    doc = mcp_server.battle_turn.__doc__
    for word in ("orders", "needs_target", "held", "position", "refused", "empty", "foe_left", "ally"):
        assert word in doc, word


def test_battle_turn_examples_come_first():
    # live-run note 88: the player guessed the orders shape; both forms stand right after the summary line
    head = mcp_server.battle_turn.__doc__[:500]
    assert '{"move": 0}' in head
    assert '{"orders": [{"pos": "left", "move": 1, "target": "foe_right"}, {"pos": "right", "switch": 4}]}' in head
    assert '{"pos": "left", "item": "Potion", "target": 2}' in head


# -- note 419: get_state names an evolution scene the battle actor owns
@pytest.mark.parametrize("detail", [False, True])
@pytest.mark.parametrize("evo, scene, pend, want", [
    (None, True, None, None),
    ({"cb2": 1}, False, None, None),
    ({"cb2": 1}, True, None, 'battle_turn({"evolution": "allow"|"cancel"})'),
    ({"cb2": 1}, True, {"evo": True, "mon": "HOTWINGS", "move": "Ember"}, "HOTWINGS learning Ember"),
])
def test_get_state_names_the_actors_evolution_scene(monkeypatch, detail, evo, scene, pend, want):
    from pipeline.state.reader import GameState
    b = NS(_evo=evo, _pending_learn=pend, in_evolution_scene=lambda: scene)
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: GameState(frame=1, mode="unknown", map_group=0, map_num=1, x=2, y=2))
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, NS(_battle=b)))
    out = mcp_server.get_state(detail)
    assert out["mode"] == "unknown"
    if want is None:
        assert "evolution_scene" not in out, out
    else:
        assert want in out["evolution_scene"], out
