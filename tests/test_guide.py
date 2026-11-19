import asyncio
import re

from pipeline import guide, mcp_server


def _registered():
    tools = mcp_server.mcp.list_tools()
    if asyncio.iscoroutine(tools):
        tools = asyncio.run(tools)
    return {t.name: t for t in tools}


def test_guide_covers_every_tool():
    reg = _registered()
    in_guide = [t for g in guide.GROUPS.values() for t in g]
    assert len(in_guide) == len(set(in_guide)), "a tool is in two groups"
    assert set(reg) <= set(in_guide), set(reg) - set(in_guide)
    assert set(in_guide) - set(reg) <= guide.PLANNED
    text = guide.instructions()
    assert all(t in text for t in in_guide)


def test_instructions_wired_into_server():
    assert mcp_server.mcp.instructions == guide.instructions()


def test_docstrings_name_group():
    for name, t in _registered().items():
        group = next(g for g, ts in guide.GROUPS.items() if name in ts)
        assert t.description.startswith(f"[{group}] "), name


def test_unknown_topic():
    out = guide.help_info("nope")
    assert "error" in out and "items" in out["topics"]
    assert mcp_server.help("nope") == out


def test_topics_and_habits_name_real_tools():
    known = guide.all_tools()
    for t in guide.TOPICS.values():
        assert set(t["tools"]) <= known
    for h in guide.HABITS:
        names = re.findall(r"`(\w+)`", h)
        assert names and set(names) <= known | {"reason"}, h
    assert guide.help_info()["groups"] == guide.GROUPS


def test_new_refusals_documented():
    reg = _registered()
    want = {"double_battle_unsupported": ("battle_turn", "catch", "answer_prompt", "learn_move"),
            "not_healed": ("heal_at_center",), "healed_unverified": ("heal_at_center",),
            "no_such_move": ("use_item",), "last_pokemon": ("pc_deposit",),
            "menu_desync": ("catch", "give_item", "use_item", "sell"),
            "battle_lost": ("grind",), "move_unknown": ("grind",), "turn_limit": ("grind",),
            "max_casts": ("find_encounter",), "no_encounter_tiles": ("find_encounter",),
            "named_unverified": ("nickname",), "skipped": ("learn_move",), "0 HP": ("pc", "pc_withdraw", "pc_move", "unbench"),
            "quantity": ("find_item",)}
    for reason, tools in want.items():
        for t in tools:
            assert reason in reg[t].description, (reason, t)
    assert any("double_battle_unsupported" in h and "`ask_user`" in h for h in guide.HABITS)


def test_new_game_topic_names_the_scenes_without_a_tool():
    t = guide.help_info("new_game")
    text = str(t).lower()
    for scene in ("title screen", "intro", "wall clock", "starter bag"):
        assert scene in text, scene
    assert {"look", "press_buttons"} <= set(t["tools"])
    assert "new_game" in guide.instructions()
    assert any('help("new_game")' in h and "`press_buttons`" in h for h in guide.HABITS)


def test_help_tool_registered():
    # `python -m pipeline.mcp_server` runs the main block at import: it must be the last statement
    import ast
    last = ast.parse(open(mcp_server.__file__).read()).body[-1]
    assert isinstance(last, ast.If) and "__main__" in ast.dump(last.test)
    assert "help" in _registered()
