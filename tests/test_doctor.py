import asyncio
import json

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
    # no pointer known yet (sMonSummaryScreen: learn_move's discovery has not run on Seaglass)
    assert {"symbol:sStorage.menuItems", "symbol:sChooseBoxMenu.curBox", "symbol:gMoveForgetCursor"} <= flagged
    p.symbols.pop("sPartyMenuInternal")
    monkeypatch.setattr(doctor, "load_profile", lambda _id: p)
    rep = doctor.diagnose(ROM, ["party_order"])
    row = next(u for u in rep["unverified"] if u["what"] == "symbol:sPartySubmenuActions")
    assert "heap field" in row["why"] and row["fix"][0] == "field_menus"
    assert "symbol:sPartyMenuInternal" in rep["tools"][0]["missing"]
