"""An argument name a nuz tool does not declare is refused before anything runs (live-run note 674:
buy(item=..., quantity=8) silently dropped `quantity` and bought one)."""
import asyncio
from types import SimpleNamespace as NS

import pytest

from pipeline import mcp_server
from pipeline.run import control


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    from pipeline.launch import launch
    mcp_server._ctx.clear()
    monkeypatch.delenv("NUZ_ROM_ID", raising=False)
    monkeypatch.setattr(launch, "SESSION", tmp_path / "no-session" / "session.json")
    yield
    mcp_server._ctx.clear()


@pytest.fixture
def body_ran(monkeypatch):
    """Records each entry into a registered tool body: the compact wrapper reads control.session_text first."""
    ran = []
    monkeypatch.setattr(control, "session_text", lambda *a, **k: ran.append(1))
    return ran


def _tools():
    tools = mcp_server.mcp.list_tools()
    return asyncio.run(tools) if asyncio.iscoroutine(tools) else tools


def _refusal(name, args):
    """The error text of a refused call: a ToolError raised, or an is_error result (either is a refusal)."""
    try:
        res = asyncio.run(mcp_server.mcp.call_tool(name, args))
    except Exception as e:  # noqa: BLE001 - FastMCP raises ToolError for bad arguments
        return str(e)
    assert res.is_error, f"{name}({args}) was not refused: {res.content[0].text[:200]}"
    return res.content[0].text


_DUMMY = {"integer": 0, "string": "x", "boolean": False, "array": [], "object": {}, "null": None}


def _required_args(schema):
    return {k: _DUMMY[(v.get("anyOf") or [v])[0]["type"]]
            for k, v in schema["properties"].items() if k in schema.get("required", [])}


def test_buy_with_an_unknown_argument_is_refused_naming_it_and_the_real_ones(body_ran):
    msg = _refusal("buy", {"item": "Hyper Potion", "quantity": 8})
    assert not body_ran
    assert "quantity" in msg and "qty" in msg


def test_two_unknown_arguments_are_both_named(body_ran):
    msg = _refusal("buy", {"item": "Hyper Potion", "quantity": 8, "where": "Lilycove"})
    assert not body_ran
    assert "quantity" in msg and "where" in msg and "qty" in msg


def test_known_arguments_still_reach_the_tool(monkeypatch):
    bought = []
    ex = NS(buy=lambda item, qty, **kw: bought.append((item, qty)) or {"status": "done"})
    monkeypatch.setattr(control, "session_text", lambda *a, **k: None)
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, ex))
    monkeypatch.setattr(mcp_server, "_play", lambda tool, args, fn, **kw: fn())
    res = asyncio.run(mcp_server.mcp.call_tool("buy", {"item": "Hyper Potion", "qty": 8}))
    assert not res.is_error and bought == [("Hyper Potion", 8)]


def test_every_tool_refuses_an_unknown_argument(body_ran):
    tools = _tools()
    assert len(tools) >= 50
    let_through = []
    for t in tools:
        args = {**_required_args(t.input_schema), "bogus_arg_674": 1}
        try:
            msg = _refusal(t.name, args)
        except AssertionError:
            let_through.append(t.name)
            continue
        assert "bogus_arg_674" in msg, (t.name, msg)
    assert not let_through, f"unknown argument ignored by: {let_through}"
    assert not body_ran
