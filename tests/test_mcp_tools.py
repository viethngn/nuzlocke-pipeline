import asyncio
import json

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


# Every tool result leaves the server through FastMCP's call_tool, which serialises it to JSON;
# a value it cannot serialise (raw bytes) fails the whole call with "Error executing tool".
_DUMMY = {"integer": 0, "string": "x", "boolean": False, "array": [], "object": {}, "null": None}


def _wire(name, args):
    res = asyncio.run(mcp_server.mcp.call_tool(name, args))
    assert not res.is_error
    return json.loads(res.content[0].text)


def _dummy_args(schema):
    return {k: _DUMMY[(v.get("anyOf") or [v])[0]["type"]]
            for k, v in schema["properties"].items() if k in schema.get("required", [])}


def test_every_tool_result_serialises_without_a_bridge():
    tools = mcp_server.mcp.list_tools()
    if asyncio.iscoroutine(tools):
        tools = asyncio.run(tools)
    for t in tools:
        assert isinstance(_wire(t.name, _dummy_args(t.input_schema)), dict), t.name


@pytest.mark.parametrize("mode", ["unknown", "battle", "overworld"])
@pytest.mark.parametrize("detail", [False, True])
def test_get_state_result_serialises(monkeypatch, mode, detail):
    from types import SimpleNamespace as NS

    from pipeline.state.reader import GameState, Obj
    st = GameState(frame=1, mode=mode, map_group=0, map_num=1, x=2, y=3, flags=b"\x01\xff",
                   objects=[Obj(1, 2, 3, 0, 5, False)], badges=[1], money=500)
    ex = NS(battle_block=lambda: {"phase": "action_menu"}, world_cache=NS(get=lambda *a: None), rom=None)
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: st)
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, ex))
    monkeypatch.setattr(mcp_server, "exits", lambda w: [{"to": [0, 2], "x": 4, "y": 5}])
    monkeypatch.setattr(mcp_server, "nearest_tiles", lambda w, xy, pred: [(3, 3)])
    out = _wire("get_state", {"detail": detail})
    assert out["mode"] == mode and "flags" not in out
    assert ("objects" in out) == detail
