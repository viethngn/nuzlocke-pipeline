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
    assert set(in_guide) <= set(reg)
    text = guide.instructions()
    assert all(t in text for t in in_guide if t not in guide.GROUPS["dev"])
    assert not any(t in text for t in guide.GROUPS["dev"])      # test-run cheats: in help("dev") only (D-505)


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


def _tool_docs() -> dict[str, str]:
    """Each tool's docstring, measured with ast as the budget was set."""
    import ast
    tree = ast.parse(open(mcp_server.__file__).read())
    return {n.name: ast.get_docstring(n) or "" for n in tree.body
            if isinstance(n, ast.FunctionDef) and any("tool" in ast.dump(d) for d in n.decorator_list)}


_POINTER = re.compile(r'Details: help\("(\w+)"\)$')


def _documented(name: str, doc: str) -> str:
    """A tool's docstring plus the `details` its topic holds for it."""
    m = _POINTER.search(doc)
    return doc + ("\n" + guide.TOPICS[m[1]].get("details", {}).get(name, "") if m else "")


def test_docstrings_fit_the_budget():
    docs = _tool_docs()
    assert set(docs) == set(_registered())
    assert sum(map(len, docs.values())) <= 26_000, sum(map(len, docs.values()))     # +1000: the dev_* tools (D-505)
    for name, doc in docs.items():
        assert len(doc) <= (3000 if name in ("battle_turn", "battle_preview") else 1500), (name, len(doc))


def test_no_hack_names_in_docstrings():
    words = ("seaglass", "mossdeep", "steven")
    for name, doc in _tool_docs().items():
        assert not any(w in doc.lower() for w in words), name
    for topic, t in guide.TOPICS.items():
        assert not any(w in str(t).lower() for w in words), topic


def test_every_docstring_points_to_a_topic():
    pointed = {}
    for name, doc in _tool_docs().items():
        if name == "help":      # the guide itself
            continue
        m = _POINTER.search(doc)
        assert m and m[1] in guide.TOPICS, name
        assert name in guide.TOPICS[m[1]]["tools"], (name, m[1])
        pointed[name] = m[1]
    for topic, t in guide.TOPICS.items():
        for name in t.get("details", {}):
            assert pointed.get(name) == topic and name in t["tools"], (topic, name)


def test_two_trainer_tile_is_crossed_with_fight_trainers():
    text = str(guide.TOPICS) + " ".join(guide.HABITS) + _tool_docs()["walk_to"]
    for old in ("do not cross yet", "never crossed", "still a wall"):
        assert old not in text, old


def test_new_refusals_documented():
    reg = {n: _documented(n, d) for n, d in _tool_docs().items()}
    want = {"double_battle_unsupported": ("battle_turn", "catch", "answer_prompt", "learn_move"),
            "not_healed": ("heal_at_center",), "healed_unverified": ("heal_at_center",),
            "no_such_move": ("use_item",), "last_pokemon": ("pc_deposit",),
            "menu_desync": ("catch", "give_item", "use_item", "sell"),
            "turn_limit": ("grind",), "move_blocked": ("grind",),
            "max_casts": ("find_encounter",), "no_encounter_tiles": ("find_encounter",),
            "named_unverified": ("nickname",), "skipped": ("learn_move",), "0 HP": ("pc", "pc_withdraw", "pc_move", "unbench"),
            "quantity": ("find_item",),
            "occupied": ("walk_to",), "step_trigger": ("walk_to", "step"), "pc_blocked": ("pc_deposit", "pc_withdraw", "pc_move"),
            "nurse_blocked": ("heal_at_center",), "clerk_blocked": ("buy",), "door_locked": ("travel_to",),
            "door_condition_unknown": ("travel_to",), "prompt_door": ("travel_to",), "tried_warps": ("travel_to",),
            "buildings_not_listed": ("travel_to",), "world_graph_stale": ("travel_to",), "item_ball:": ("travel_to",),
            "arrival": ("walk_to",), "tiles_basis": ("walk_to", "find_encounter"), "surf_bit_confirmed": ("walk_to",),
            "D-177": ("pc_withdraw", "unbench", "party_order", "choose_party", "battle_turn", "grind", "fish"),
            "at_cap": ("grind",), "worst_case_over": ("boss_info",), "by_ability": ("boss_info",),
            "over_cap": ("boss_info",), "ability_basis": ("boss_info",), "segment_conflict": ("area_info",),
            "matched_by": ("recap",), "sold_at_order": ("buy",),
            "gates_unread": ("walk_to", "step", "get_state"), "gates_search_limit": ("walk_to",),
            "gate_mismatch": ("walk_to", "step"), "gates_turned": ("walk_to", "step"), "`=`": ("get_state",),
            "match_call": ("get_state", "advance_dialog"), "call_waits": ("get_state",), '"title"': ("get_state",),
            "cap_unknown": ("use_item",), "candy exp table": ("use_item",), "boss: false": ("boss_info",),
            "(from run": ("area_info",), "via?": ("travel_to",), "first words": ("travel_to",),
            "(it reads N)": ("travel_to",), "not offered now": ("travel_to",), "may start": ("walk_to", "heal_at_center"),
            "needs a party member that knows it": ("travel_to",), "prompt_basis": ("get_state", "battle_turn", "answer_prompt"),
            "shares its": ("battle_turn",), "terrain_may_be": ("battle_preview",), "assumed to act": ("battle_preview",)}
    for reason, tools in want.items():
        for t in tools:
            assert reason in reg[t], (reason, t)
    assert any("double_battle_unsupported" in h and "`ask_user`" in h for h in guide.HABITS)
    assert "D-177" in guide.help_info("rules")["gifts_and_loans"][0]
    assert "while it is the lead, and grind while it is anywhere" in str(guide.help_info("rules")["gifts_and_loans"])
    assert "is a puzzle: call ask_user (D-208)" in reg["travel_to"] and "B to come up" in reg["travel_to"]
    assert "a run never starts on a warp" in reg["travel_to"] and "takes USE's place while riding" in reg["travel_to"]
    assert "needed_legs" in reg["travel_to"] and "with avoid_grass=True, avoided false and `needed_legs`" in reg["travel_to"]
    assert "CONTINUE (A on the top entry) resumes a saved game" in str(guide.help_info("new_game"))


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
    assert "Banned" not in t and "Repels" not in t and "No items in battle" not in t and "Exempt maps" not in t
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
    assert "No items in battle" in t and "does not end the run" in t and "box 13" in t
    assert "Static and gift Pokemon are free" in t
    assert "one chance" not in _text({"encounters": {"first_per_area": False}})
    assert "Exempt maps (0.57: Scuba Safari): a catch there uses no area" in _text(
        {"encounters": {"exempt_maps": {"0.57": "Scuba Safari"}}})


def test_briefing_for_a_run_without_items_in_battle():
    allowed, off = _text(), _text({"battle": {"items_allowed": False}})
    order = 'battle_turn({"item":'
    lines = ("No items in battle", "`catch` in a wild battle", "held items given beforehand",
             "bag items before and after a fight", "before each trainer or boss: full HP and PP", "Collect items to prepare with")
    for want in lines:
        assert want in off and want not in allowed, want
    assert order in allowed and order not in off


def test_briefing_says_whether_foe_trainers_use_items():
    theirs, none = "Foe trainers may use theirs", "Foe trainers use no bag items"
    off = _text({"battle": {"items_allowed": False}})
    assert theirs in off and none not in off and none not in _text()
    for ours in (True, False):
        t = _text({"battle": {"items_allowed": ours, "trainer_items": False}})
        assert none in t and theirs not in t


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


def test_rom_notes_live_with_the_rom_not_the_guide(monkeypatch, tmp_path):
    for key in ("observed_on_seaglass", "observed_on_one_rom"):
        assert key not in guide.TOPICS["new_game"]
    assert guide.help_info("new_game", {"new_game": ["x"]})["rom_notes"] == ["x"]
    assert "rom_notes" not in guide.help_info("new_game", {"walking": ["y"]})
    assert "rom_notes" not in guide.help_info("new_game")
    # the help tool reads the active ROM's hack_features.yaml guide_notes
    from pipeline.run import context
    (tmp_path / "hack_features.yaml").write_text("guide_notes:\n  new_game: [press A]\n")
    monkeypatch.setattr(context, "active_run", lambda: context.RunRef("rom", "r1", tmp_path))
    monkeypatch.setattr(mcp_server, "rom_dir", lambda rom_id: tmp_path)
    assert mcp_server.help("new_game")["rom_notes"] == ["press A"]
    assert "rom_notes" not in mcp_server.help("walking")


def test_seaglass_notes_moved_to_its_hack_features():
    import yaml
    from pipeline.paths import rom_dir
    d = yaml.safe_load((rom_dir("seaglass-3.0-b9f4d332") / "hack_features.yaml").read_text())
    assert any("NEW GAME" in line for line in d["guide_notes"]["new_game"])
    assert d["tms_reusable"]["value"] is False and "233" in d["tms_reusable"]["source"]


def test_habits_a_fresh_player_needs():
    text = " ".join(guide.HABITS)
    for phrase in ("`recap`, then `get_state` and `look`", "trust the screen, not a note",
                   'narrate(kind="note", topic=...)', "rom=True",
                   "`user_answer`", 'kind="rules"',
                   "boss_info(name, vs_party=True)", "every Pokémon of yours sent out gains exp", "items",
                   "`step` moves exactly one tile per count", "first tap in a new direction only turns",
                   "`find_encounter` without purpose", 'purpose="grind" and `grind` battle only on used areas',
                   "`grind` fights with your lead and the move you name", "hands the battle back on any danger",
                   "two_trainers", "fight_trainers=True",
                   "detour_steps", "detour_limit=None"):
        assert phrase in text, phrase
    for word in ("slots", "keep_capped", "allow_status", "candies"):
        assert word not in text, word


def test_instructions_fit_the_target(monkeypatch, tmp_path):
    assert len(guide.instructions()) <= 12_000, len(guide.instructions())
    # a real run's rules add a naming theme sentence: the target holds with one of about 110 characters
    from pipeline.run import context
    theme = "harbour things, buoys, bollards, cranes, nets, ropes, gulls, ferries, tugboats and the signal flags of old docks"
    assert len(theme) >= 110
    (tmp_path / "rules.yaml").write_text(f"nicknames:\n  theme: {theme}\n")
    monkeypatch.setattr(context, "active_run", lambda: context.RunRef("rom", "r1", tmp_path))
    text = guide.instructions()
    assert theme in text and len(text) <= 12_000, len(text)


def test_instructions_fit_the_target_without_items_in_battle(monkeypatch, tmp_path):
    from pipeline.run import context
    theme = "Greek mythology: gods, titans, heroes, monsters and places"
    (tmp_path / "rules.yaml").write_text(f'nicknames:\n  theme: "{theme}"\nbattle:\n  items_allowed: false\n')
    monkeypatch.setattr(context, "active_run", lambda: context.RunRef("rom", "r1", tmp_path))
    text = guide.instructions()
    assert theme in text and "No items in battle" in text and len(text) <= 12_000, len(text)


def test_guide_names_no_one_hack():
    text = (guide.instructions() + str(guide.TOPICS)).lower()
    for word in ("seaglass", "mossdeep", "steven", "littleroot", "petalburg", "model 1"):
        assert word not in text, word


def test_help_for_one_tool_gives_its_details():
    out = mcp_server.help("walk_to")
    assert out["tool"] == "walk_to" and out["topic"] == "walking"
    assert out["details"] == guide.TOPICS["walking"]["details"]["walk_to"]
    assert mcp_server.help("grind")["topic"] == "grind" and "question" in mcp_server.help("grind")   # a topic wins


def test_a_topic_that_is_also_a_tool_gives_the_tools_details():
    out = guide.help_info("ask_user")
    assert out["topic"] == "ask_user" and "record_error" in out["tool_details"] and out["tool_details_topic"] == "notes"
    assert "tool_details" not in guide.help_info("grind")       # its details are in its own topic


def test_rom_notes_for_items_say_tms_are_used_up():
    import yaml
    from pipeline.paths import rom_dir
    d = yaml.safe_load((rom_dir("seaglass-3.0-b9f4d332") / "hack_features.yaml").read_text())
    assert guide.help_info("items", d["guide_notes"])["rom_notes"] == ["TMs are used up when taught (tms_reusable: false)"]


def test_nickname_answer_out_of_battle_is_choose():
    t = _text()
    assert "answer yes (`answer_prompt`, or `choose` out of battle), then `nickname`" in t
    assert "like any gift" not in t


def test_land_encounter_tiles_the_gift_lead_and_the_ride_stop_of_the_walking_tools_are_said():
    """Final review (rest 4, 5; world 1): the texts said "tall grass or cave", left out the unusable-gift lead and never
    named the ride stop in the tools that walk for the player."""
    import inspect

    from pipeline.exec.grind import GrindMixin

    text = str(_tool_docs()) + str(guide.TOPICS) + guide.instructions() + inspect.getsource(GrindMixin)
    assert "tall grass or cave" not in text and "grass, cave floor or" not in text
    assert "the lead below half HP or an unusable gift" in guide.TOPICS["walking"]["details"]["find_encounter"]
    for tool in ("heal_at_center", "buy", "pc_deposit", "pc_withdraw", "pc_move"):
        details = next(t["details"][tool] for t in guide.TOPICS.values() if tool in t.get("details", {}))
        assert "A ride, step_trigger or warp_ahead stop comes back as travel_to gives it" in details, tool


def test_strategy_topic_has_every_section_and_no_hack_names():
    out = guide.help_info("strategy")
    assert out["topic"] == "strategy" and out["practices"]
    assert all(lines and all(lines) for lines in out["practices"].values())
    text = str(out).lower()
    assert not any(w in text for w in ("seaglass", "sootopolis", "victory road", "mossdeep", "steven"))
    assert "strategy" in guide.instructions().split("Call help(topic)")[1]


def _strategy_text():
    return " ".join(x for lines in guide.TOPICS["strategy"]["practices"].values() for x in lines)


def test_strategy_backticked_names_are_a_tool_a_parameter_or_a_returned_field():
    import pathlib
    reg = _registered()
    params = {p for t in reg.values() for p in t.input_schema.get("properties", {})}
    src = "".join(p.read_text() for p in pathlib.Path(guide.__file__).parent.rglob("*.py") if p.name != "guide.py")
    names = set(re.findall(r"`([^`]+)`", _strategy_text())) | set(guide.TOPICS["strategy"]["tools"])
    assert {"boss_info", "exp_over_cap", "field", "party_order", "team"} <= names
    for n in names:
        base = n.split("(")[0]
        assert base in reg or base in params or f'"{base}"' in src or f"'{base}'" in src, n


def test_strategy_is_served_by_mcp_help_and_listed_in_instructions():
    assert set(guide.TOPICS["strategy"]["tools"]) <= set(_registered())
    out = mcp_server.help("strategy")
    assert out["topic"] == "strategy" and out["practices"] == guide.TOPICS["strategy"]["practices"]
    assert "strategy" in mcp_server.mcp.instructions.split("Call help(topic)")[1]
    assert any('help("strategy")' in h for h in guide.HABITS)


def test_strategy_does_not_restate_a_cap_rule_the_briefing_contradicts():
    briefing = " ".join(guide.rules_briefing())
    assert "exp_over_cap" in briefing and "exp_over_cap" in _strategy_text()
    assert "Exp. Share" in _strategy_text()


def test_removed_running_habit_leaves_set_running_in_the_field_details():
    assert not any("set_running" in h for h in guide.HABITS)
    assert "set_running" in str(guide.TOPICS["field"])


def test_habits_ask_for_an_episode_goodbye():
    assert any("badge" in h and "`narrate`" in h and "next episode" in h for h in guide.HABITS)
