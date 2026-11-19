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
    # the rules briefing is the rules as of server start (tests may switch the session since); the rest is fixed
    tail = lambda s: s[s.index("\nTools by group"):]  # noqa: E731
    assert tail(mcp_server.mcp.instructions) == tail(guide.instructions())
    assert "How this Nuzlocke run works" in mcp_server.mcp.instructions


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


def _text(data=None):
    return "\n".join(guide.rules_briefing(data, "test"))


def test_briefing_default_rules_lines():
    t = _text()
    for want in ("faints is dead", "`bury`", "last PC box", "ends the run", "received Poke Balls", "not_counted",
                 "walked into it", "flees or you run", "one chance per area", "be healed and carry Poke Balls",
                 "damage ranges", "encounter_at_risk", "confirm=True", "Dupes clause", "Static and gift Pokemon use",
                 "Shiny clause", "gets a nickname", "share a name", "No naming theme", "Level cap", "`bench`",
                 "Rare Candy", "Battle style Set", "No cheats", "rule_blocked", "judgement"):
        assert want in t, want
    assert "Banned" not in t and "Repels" not in t and "No items in battle" not in t
    assert len(guide.rules_briefing(None, "test")) <= 40


def test_briefing_follows_the_options():
    t = _text({"encounters": {"count_from": "start", "dupes_clause": False, "separate_fishing_surf": True,
                              "repel_manipulation": "forbidden", "static_and_gift_count": False},
               "nicknames": {"theme": "Sea birds"}, "level_cap": {"enabled": False},
               "banned_items": ["Revive", "Max Revive"], "battle": {"items_allowed": False},
               "whiteout": "continue_with_penalty", "pc": {"graveyard_box": 14}})
    assert "very first wild battle" in t and "received Poke Balls" not in t
    assert "Dupes clause" not in t and "separate chances" in t and "Repels are forbidden" in t
    assert "Naming theme: Sea birds" in t and "No naming theme" not in t
    assert "No level cap" in t and "`bench`" not in t
    assert "Banned items (never use, give or buy): Revive, Max Revive." in t
    assert "No items in battle" in t and "does not end the run" in t and "box 14" in t
    assert "Static and gift Pokemon are free" in t
    assert "one chance" not in _text({"encounters": {"first_per_area": False}})


def test_briefing_without_a_run_uses_the_defaults(monkeypatch):
    from pipeline.run import context
    monkeypatch.setattr(context, "active_run", lambda: None)
    b = guide.rules_briefing()
    assert "default rules; no active run" in b[0] and b[1:] == guide.rules_briefing(None, "x")[1:]


def test_briefing_reads_the_active_run(monkeypatch, tmp_path):
    from pipeline.run import context
    (tmp_path / "rules.yaml").write_text("nicknames:\n  theme: Storms\n")
    monkeypatch.setattr(context, "active_run", lambda: context.RunRef("rom", "r1", tmp_path))
    out = mcp_server.help("rules")
    assert "run rom/r1" in out["briefing"][0] and any("Naming theme: Storms" in x for x in out["briefing"])
    assert "Naming theme: Storms" in guide.instructions()


def test_instructions_do_not_name_the_run_as_current(monkeypatch, tmp_path):
    # the instructions are fixed at the handshake; the session may switch runs since (live-run note 55)
    from pipeline.run import context
    (tmp_path / "rules.yaml").write_text("")
    monkeypatch.setattr(context, "active_run", lambda: context.RunRef("rom", "tides-03", tmp_path))
    text = guide.instructions()
    assert "tides-03" not in text and "rom/" not in text
    assert "as of server start" in text and 'help("rules") is always current' in text


def test_instructions_point_to_help_rules():
    text = guide.instructions()
    assert text.index('help("rules")') < text.index("[look]")
    assert "How this Nuzlocke run works" in text


def test_doubles_topic_answers_how_to_play_a_double_battle():
    t = guide.help_info("doubles")
    text = str(t)
    for word in ("`mine`", "needs_target", "`theirs`", "`switch_ins`", "`order`", '"orders"', '"pos": "left"',
                 "foe_right", '"switch"', '"item"', "`held`", "`unknown`", "choose_switch", "wild",
                 "partner", "two_trainers", "double_battle_unsupported"):
        assert word in text, word
    assert {"battle_preview", "battle_turn", "ask_user"} <= set(t["tools"])
    assert "doubles" in guide.instructions().split("Call help(topic)")[1]
    assert "doubles" in mcp_server.help.__doc__


def test_doubles_habit_present():
    assert any("double battle" in h and "`battle_preview`" in h and "a refused order presses nothing" in h
               for h in guide.HABITS)
    line = next(h for h in guide.HABITS if "double_battle_unsupported" in h)
    assert "wild" in line and "partner" in line and "`ask_user`" in line
