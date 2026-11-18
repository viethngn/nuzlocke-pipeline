import asyncio
from types import SimpleNamespace as NS

import pytest

from pipeline import mcp_server
from pipeline.battle.actor import BattleActor
from pipeline.exec.executor import Executor
from tests.helpers.fake_battle import FakeBattle, FakeTables, act, bmon, make_profile, text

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
    f, _ = install(prompt_nodes("Use next POKéMON?"), "p", foe=bmon(263, hp=0))   # the foe down: win evidence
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
    ex = NS(walk_to=lambda x, y, avoid_grass=True: {"status": "interrupted", "reason": "battle"},
            interact=lambda d=None: {"status": "done", "reason": "reached", "hint": "x"})
    mcp_server._ctx.update(client=None, profile=None, executor=ex)
    out = mcp_server.walk_to(1, 2)
    assert "battle_turn({'advance': true})" in out["hint"]
    assert "battle_turn" not in mcp_server.interact().get("hint", "")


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
