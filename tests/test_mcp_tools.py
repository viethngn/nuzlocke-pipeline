import asyncio

import pytest

from pipeline import mcp_server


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


def test_tools_registered():
    assert {"get_state", "press_buttons", "walk_to", "interact", "advance_dialog", "choose"} <= _tool_names()


@pytest.mark.parametrize(
    "call",
    [
        lambda: mcp_server.walk_to(1, 2),
        lambda: mcp_server.interact(),
        lambda: mcp_server.advance_dialog(),
        lambda: mcp_server.choose(0),
        lambda: mcp_server.get_state(True),
    ],
)
def test_walk_to_error_without_bridge(call):
    out = call()
    assert "error" in out


def test_grind_refuses_when_caps_on_but_cap_unknown(monkeypatch):
    from types import SimpleNamespace as NS
    called = []
    ex = NS(grind=lambda *a: called.append(a) or {"status": "done"})
    monkeypatch.setattr(mcp_server, "_level_cap_now", lambda: None)
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, ex))
    monkeypatch.setattr(mcp_server, "_play", lambda tool, args, fn: fn())
    for enabled, want in ((True, "cap_unknown"), (False, None)):
        mcp_server._ctx.clear()
        mcp_server._ctx["recorder"] = NS(engine=NS(rules=NS(level_cap_enabled=enabled)))
        assert mcp_server.grind().get("reason") == want
    assert len(called) == 1
