import asyncio
import json
from types import SimpleNamespace

from pipeline import cli, mcp_server
from pipeline.rom import doctor

ROM = "seaglass-3.0-b9f4d332"


def _tools():
    t = mcp_server.mcp.list_tools()
    if asyncio.iscoroutine(t):
        t = asyncio.run(t)
    return {x.name for x in t}


def test_every_registered_tool_has_requirements():
    assert _tools() <= set(doctor.TOOL_NEEDS), _tools() - set(doctor.TOOL_NEEDS)


def test_every_requirement_missing_or_not_has_a_producer_or_command():
    for req, opt in doctor.TOOL_NEEDS.values():
        for k in req + opt:
            kind = k.split(":")[0]
            assert kind in ("extracted", "table") or k in doctor.PRODUCERS or k in doctor.NO_STEP, k


def test_report_json_and_exit_code(capsys):
    assert cli.main(["doctor", ROM, "--json"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert {t["tool"] for t in rep["tools"]} == set(doctor.TOOL_NEEDS)
    assert cli.main(["doctor", ROM]) == 0
    assert "tools ready" in capsys.readouterr().out
    assert cli.main(["doctor", "no-such-rom"]) == 0


def test_missing_symbol_names_step_and_moment(tmp_path, monkeypatch):
    from pipeline.rom.profile import load_profile
    p = load_profile(ROM)
    p.symbols.pop("gPokemonStoragePtr")
    p.layouts.pop("Storage")
    monkeypatch.setattr(doctor, "load_profile", lambda _id: p)
    rep = doctor.diagnose(ROM, ["pc"])
    t = rep["tools"][0]
    assert t["status"] == "missing" and "symbol:gPokemonStoragePtr" in t["missing"]
    assert rep["steps_to_run"][0]["command"] == f"nuz discover {ROM} --only storage"


def test_use_item_is_live_verified_for_medicine_with_a_note():
    by = {t["tool"]: t for t in doctor.diagnose(ROM)["tools"]}
    assert by["use_item"]["live_verified"] is True and "medicine" in by["use_item"]["live_note"]
    assert by["use_repel"]["live_verified"] is True and "repel_used" in by["use_repel"]["live_note"]
    assert by["fish"]["live_verified"] is True and "rod" in by["fish"]["live_note"]


def test_fly_and_battle_learn_move_are_live_verified():
    by = {t["tool"]: t for t in doctor.diagnose(ROM)["tools"]}
    assert by["fly"]["live_verified"] is True
    assert "unit-tested only" not in by["learn_move"]["live_note"]


def test_every_extract_fix_command_names_a_real_step(monkeypatch):
    from pipeline.rom.extract import STEPS, step_writing
    monkeypatch.setattr(doctor, "_has", lambda *a: False)
    rows = [r for t in doctor.diagnose(ROM)["tools"] for r in t["requires"] + t["optional"]]
    cmds = {r["fix"]["command"] for r in rows if r["need"].startswith("extracted:")}
    assert {r["need"] for r in rows} >= {"extracted:bosses", "extracted:areas", "extracted:script_events"}
    assert cmds and all(c.split("--only ")[1] in STEPS for c in cmds), cmds
    assert (step_writing("bosses"), step_writing("areas"), step_writing("script_events")) == ("story", "story", "scripts")


def test_catch_needs_what_bag_discovered_checks():
    from pipeline.battle.catch import BAG_SYMBOLS
    needs = set(doctor.TOOL_NEEDS["catch"][0])
    assert {f"symbol:{s}" for s in BAG_SYMBOLS} <= needs
    assert "symbol:gBagPosition.cursor" not in needs


def _diag_with(monkeypatch, tools, drop_symbols=(), drop_battle_sigs=()):
    from pipeline.rom.profile import load_profile
    p = load_profile(ROM)
    for s in drop_symbols:
        p.symbols.pop(s, None)
    for s in drop_battle_sigs:
        p.battle_signatures.pop(s, None)
    monkeypatch.setattr(doctor, "load_profile", lambda _id: p)
    has = doctor._has
    monkeypatch.setattr(doctor, "_has", lambda prof, key, rom_id: key.startswith("extracted:") or has(prof, key, rom_id))
    return {t["tool"]: t for t in doctor.diagnose(ROM, tools)["tools"]}


def test_fish_needs_gTextPrinters_find_encounter_only_optionally(monkeypatch):
    by = _diag_with(monkeypatch, ["fish", "find_encounter"])
    assert by["fish"]["status"] == "ready" and by["find_encounter"]["status"] == "ready"
    by = _diag_with(monkeypatch, ["fish", "find_encounter"], drop_symbols=["gTextPrinters"])
    assert by["fish"]["status"] == "missing" and by["fish"]["missing"] == ["symbol:gTextPrinters"]
    assert by["find_encounter"]["status"] == "ready"
    assert "symbol:gTextPrinters" in by["find_encounter"]["missing_optional"]
    out = doctor.render({"rom_id": ROM, "tools": [by["fish"]], "unverified": [], "steps_to_run": []})
    assert "MISSING fish" in out and "needs symbol:gTextPrinters" in out


def test_fish_with_listed_printers_needs_all_four_entries_and_never_gTextPrinters(monkeypatch):
    from pipeline.rom.profile import Symbol, load_profile
    p = load_profile(ROM)
    del p.symbols["gTextPrinters"]
    p.symbols["sFirstTextPrinter"] = Symbol(0x0203BFC0, 4, ["t"])
    monkeypatch.setattr(doctor, "load_profile", lambda _id: p)
    has = doctor._has
    monkeypatch.setattr(doctor, "_has", lambda prof, key, rom_id: key.startswith("extracted:") or has(prof, key, rom_id))
    fish = doctor.diagnose(ROM, ["fish"])["tools"][0]
    assert fish["status"] == "missing" and fish["missing"] == ["layout:TextPrinter", "symbol:gTasks", "layout:Fishing"]
    assert {r["fix"]["command"] for r in fish["requires"] if not r["present"]} == {f"nuz tables {ROM}"}
    p.symbols["gTasks"] = Symbol(0x03006140, 640, ["t"])
    p.layouts.update(TextPrinter={"current_char": 0, "next": 44}, Fishing={"task_func": 1})
    by = {t["tool"]: t for t in doctor.diagnose(ROM, ["fish", "find_encounter"])["tools"]}
    assert by["fish"]["status"] == "ready"
    assert "symbol:gTextPrinters" not in by["find_encounter"]["missing_optional"]


def test_learn_move_needs_the_yes_no_signature(monkeypatch):
    by = _diag_with(monkeypatch, ["learn_move"], drop_battle_sigs=["yes_no"])
    assert by["learn_move"]["status"] == "missing" and "battle_sig:yes_no" in by["learn_move"]["missing"]


def test_battle_turn_switch_needs_come_from_the_switch_driver():
    from pipeline.battle.switch import NEEDS_SYMBOLS
    assert {f"symbol:{s}" for s in NEEDS_SYMBOLS} <= set(doctor.TOOL_NEEDS["battle_turn"][1])


def test_heap_field_without_its_pointer_is_flagged(monkeypatch):
    """tides-04 item 95: sPartySubmenuActions is a heap field; a profile holding it without sPartyMenuInternal +
    layouts.PartyMenuInternal is flagged, and party_order then needs the pointer."""
    from pipeline.rom.profile import load_profile
    p = load_profile(ROM)
    flagged = {u["what"] for u in doctor.unverified(p)}
    assert "symbol:sPartySubmenuActions" not in flagged
    # no pointer: learn_move calibrates the forget cursor on the screen every time
    assert {"symbol:sStorage.menuItems", "symbol:sChooseBoxMenu.curBox", "symbol:gMoveForgetCursor"} <= flagged
    # the PC fields are flagged until the profile has sStorage, without taking the PC tools away
    pc = {"symbol:sStorage.menuItems", "symbol:sChooseBoxMenu.curBox"}
    rows = [u for u in doctor.unverified(p) if u["what"] in pc]
    assert all("symbol:sStorage, layout:PCStorage" in u["why"] and u["fix"][0] == "pc_storage" for u in rows)
    assert doctor.diagnose(ROM, ["pc_deposit"])["tools"][0]["status"] == "ready"
    hns = load_profile("pokemon-hns-79ee6df0")
    assert not pc & {u["what"] for u in doctor.unverified(hns)}
    p.symbols.pop("sPartyMenuInternal")
    monkeypatch.setattr(doctor, "load_profile", lambda _id: p)
    rep = doctor.diagnose(ROM, ["party_order"])
    row = next(u for u in rep["unverified"] if u["what"] == "symbol:sPartySubmenuActions")
    assert "heap field" in row["why"] and row["fix"][0] == "field_menus"
    assert "symbol:sPartyMenuInternal" in rep["tools"][0]["missing"]


def _diag_engine(monkeypatch, engine, tools):
    from pipeline.rom.profile import load_profile
    p = load_profile(ROM)
    p.mechanics.pop("engine", None)
    if engine:
        p.mechanics["engine"] = engine
    monkeypatch.setattr(doctor, "load_profile", lambda _id: p)
    return doctor.diagnose(ROM, tools)


def test_a_rom_on_another_engine_version_is_flagged_for_the_walk_battle_and_extracted_tools(monkeypatch):
    from pipeline.rom.engine import ENGINE, engine_mismatch
    tools = ["walk_to", "travel_to", "battle_turn", "area_info", "choose_party", "advance_dialog", "get_state",
             "screenshot", "narrate"]
    rep = _diag_engine(monkeypatch, "pokeemerald-expansion 1.10.0", tools)
    by = {t["tool"]: t for t in rep["tools"]}
    for t in ("walk_to", "travel_to", "battle_turn", "area_info", "choose_party", "advance_dialog", "get_state"):
        assert "mechanics:engine" in by[t]["missing"], t
        row = next(r for r in by[t]["requires"] if r["need"] == "mechanics:engine")
        assert "no engine data for pokeemerald-expansion 1.10.0" in row["why"]
    assert by["screenshot"]["status"] == "ready" and by["narrate"]["status"] == "ready"
    out = doctor.render(rep)
    assert "MISSING walk_to" in out and "needs mechanics:engine" in out and "1.10.0" in out
    assert engine_mismatch(SimpleNamespace(mechanics={"engine": ENGINE})) is None


def test_play_tools_on_1_15_2_and_the_gate_for_an_engine_with_data_only(monkeypatch):
    from pipeline.rom import engine
    from pipeline.rom.engine import engine_mismatch, play_mismatch
    rep = _diag_engine(monkeypatch, "pokeemerald-expansion 1.15.2", ["walk_to", "get_state", "screenshot"])
    by = {t["tool"]: t for t in rep["tools"]}
    for t in ("walk_to", "get_state"):          # 1.15.2's play constants are ported (D-535)
        row = next(r for r in by[t]["requires"] if r["need"] == "mechanics:engine")
        assert row["present"] is True, t
    assert "not yet ported" not in doctor.render(rep)
    hns = SimpleNamespace(mechanics={"engine": "pokeemerald-expansion 1.15.2"}, layout="expansion")
    assert engine_mismatch(hns) is None and play_mismatch(hns) is None
    for e, lay in (("pokeemerald-expansion 1.9.3", "expansion"), ("pokeemerald", "vanilla")):
        assert play_mismatch(SimpleNamespace(mechanics={"engine": e}, layout=lay)) is None
    # the gate itself: an engine with data files but not in PLAY_ENGINES keeps the play tools off
    monkeypatch.setattr(engine, "PLAY_ENGINES", {"pokeemerald-expansion 1.9.3", "pokeemerald"})
    rep = _diag_engine(monkeypatch, "pokeemerald-expansion 1.15.2", ["walk_to", "screenshot"])
    by = {t["tool"]: t for t in rep["tools"]}
    row = next(r for r in by["walk_to"]["requires"] if r["need"] == "mechanics:engine")
    assert row["present"] is False and row["why"] == "play constants not yet ported to pokeemerald-expansion 1.15.2"
    assert by["screenshot"]["status"] == "ready"


def test_a_profile_without_the_engine_says_engine_not_recorded(monkeypatch):
    rep = _diag_engine(monkeypatch, None, ["walk_to"])
    row = next(r for r in rep["tools"][0]["requires"] if r["need"] == "mechanics:engine")
    assert row["present"] is False and row["why"].startswith("engine not recorded")


def test_seaglass_records_its_engine():
    from pipeline.rom.engine import ENGINE, engine_mismatch
    from pipeline.rom.profile import load_profile
    assert load_profile(ROM).mechanics["engine"] == ENGINE and engine_mismatch(load_profile(ROM)) is None


def test_buy_sell_need_every_mart_layout_key(monkeypatch):
    from pipeline.rom.profile import load_profile
    p = load_profile(ROM)
    p.layouts["Mart"] = {"menu_table": 1, "menu": ["BUY"], "sell_bag_callback": 1}   # no sell_divisor
    monkeypatch.setattr(doctor, "load_profile", lambda _id: p)
    by = {t["tool"]: t for t in doctor.diagnose(ROM, ["buy", "sell"])["tools"]}
    for t in ("buy", "sell"):
        assert "layout:Mart.sell_divisor" in by[t]["missing"]
        row = next(r for r in by[t]["requires"] if r["need"] == "layout:Mart.sell_divisor")
        assert row["fix"]["command"].endswith("--only mart")
    p.layouts["Mart"]["sell_divisor"] = 4
    by = {t["tool"]: t for t in doctor.diagnose(ROM, ["buy", "sell"])["tools"]}
    assert all("layout:Mart.sell_divisor" not in by[t]["missing"] for t in ("buy", "sell"))


def test_the_clock_step_is_named_for_time_now_on_timed_encounters():
    """D-538 (spec choice 4 deviation): H&S's timed encounters need the game clock for time_now; the doctor names the
    `clock` step (a declared stub that reports pending). Seaglass has no timed encounters: no clock need."""
    from pipeline.rom.discover import Found
    from pipeline.rom.discover.runner import CLOCK_PENDING, run_discovery
    hns = doctor.diagnose("pokemon-hns-79ee6df0", ["area_info", "find_encounter", "battle_preview", "catch"])
    assert all("symbol:gLocalTime" in t["missing_optional"] for t in hns["tools"])
    assert any(s["command"].endswith("--only clock") for s in hns["steps_to_run"])
    sg = doctor.diagnose("seaglass-3.0-b9f4d332", ["area_info"])
    assert "symbol:gLocalTime" not in sg["tools"][0]["missing_optional"]
    out = run_discovery(None, lambda q: "", "expansion", Found(), only={"clock"})
    assert out.pending["clock"] == CLOCK_PENDING


def test_the_battle_yes_no_row_asks_for_a_battle_prompt():
    from pipeline.rom.doctor import PRODUCERS
    step, when = PRODUCERS["battle_sig:yes_no"]
    assert step == "learn_move" and when.startswith("in a battle") and "not the field" in when
