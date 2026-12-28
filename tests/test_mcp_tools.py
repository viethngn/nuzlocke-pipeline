import asyncio
import json

import pytest

from pipeline import mcp_server


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    from pipeline.launch import launch
    mcp_server._ctx.clear()
    monkeypatch.delenv("NUZ_ROM_ID", raising=False)
    monkeypatch.setattr(launch, "SESSION", tmp_path / "no-session" / "session.json")   # not the live run's session
    yield
    mcp_server._ctx.clear()


def _tool_names():
    tools = mcp_server.mcp.list_tools()
    if asyncio.iscoroutine(tools):
        tools = asyncio.run(tools)
    return {t.name for t in tools}


def test_tools_registered():
    assert {"get_state", "press_buttons", "walk_to", "interact", "advance_dialog", "choose", "step",
            "recap"} <= _tool_names()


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
    ex = NS(grind=lambda *a, **k: called.append(a) or {"status": "done"})
    monkeypatch.setattr(mcp_server, "_level_cap_now", lambda: None)
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, ex))
    monkeypatch.setattr(mcp_server, "_play", lambda tool, args, fn: fn())
    for enabled, want in ((True, "cap_unknown"), (False, None)):
        mcp_server._ctx.clear()
        mcp_server._ctx["recorder"] = NS(engine=NS(rules=NS(level_cap_enabled=enabled)))
        assert mcp_server.grind(move=0).get("reason") == want
    assert len(called) == 1
    mcp_server.grind(move="Tackle")
    assert called[-1][0] == "Tackle"


def test_travel_to_passes_try_doors_and_logs_it(monkeypatch):
    seen, played = _passthrough(monkeypatch, travel_to=1)
    mcp_server.travel_to("mart")
    assert seen["travel_to"][1]["try_doors"] is False
    seen.clear()
    mcp_server.travel_to("mart", confirm=True, try_doors=True)
    assert seen["travel_to"][1]["try_doors"] is True and seen["travel_to"][1]["confirm"] is True
    assert played[-1][0] == "travel_to" and played[-1][1]["try_doors"] is True


def test_nickname_result_counts_the_box_from_0_and_the_recorder_sees_the_game_numbers(monkeypatch):
    from types import SimpleNamespace as NS
    ev = {"type": "nickname", "name": "Knot", "where": "box", "box": 2, "box_slot": 1}
    ex = NS(nickname=lambda name: {"status": "done", "reason": "named", "nickname_event": dict(ev), "where": "box"})
    recorded = []
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, ex))
    monkeypatch.setattr(mcp_server, "_play", lambda tool, args, fn: recorded.append(fn()) or recorded[-1])
    out = mcp_server.nickname("Knot")
    assert out["nickname_event"]["box"] == 1 and out["nickname_event"]["box_slot"] == 0
    assert recorded[0]["nickname_event"]["box"] == 2           # what the recorder logged from: unchanged


def test_grind_view_leaves_out_hits_kos_and_won_battle_ends_after_the_recorder_read_them(monkeypatch):
    from types import SimpleNamespace as NS
    events = [{"type": "battle_start"}, {"type": "hits", "hits": [{"damage": 5}] * 3}, {"type": "ko"},
              {"type": "level_up", "slot": 1}, {"type": "hits", "hits": []}, {"type": "faint"}, {"type": "death"},
              {"type": "learn"}, {"type": "evolution"}, {"type": "rule_note", "note": "over_cap"},
              {"type": "battle_end", "outcome": "won"}, {"type": "ko"}, {"type": "battle_end", "outcome": "lost"},
              {"type": "battle_end", "outcome": "fled"}]
    ex = NS(grind=lambda *a, **k: {"status": "interrupted", "reason": "danger", "new_events": [dict(e) for e in events],
                                   "event_ids": [4, 5, 6], "preview": {"mine": []}})
    seen = []
    monkeypatch.setattr(mcp_server, "_level_cap_now", lambda: 20)
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, ex))
    monkeypatch.setattr(mcp_server, "_play", lambda tool, args, fn: seen.append(fn()) or seen[-1])
    out = mcp_server.grind(move=0)
    assert [e["type"] for e in seen[0]["new_events"]].count("hits") == 2          # the recorder got them all
    assert [e["type"] for e in seen[0]["new_events"]].count("ko") == 2
    assert [(e["type"], e.get("outcome")) for e in out["new_events"]] == [
        ("battle_start", None), ("level_up", None), ("faint", None), ("death", None), ("learn", None), ("evolution", None),
        ("rule_note", None), ("battle_end", "lost"), ("battle_end", "fled")]
    assert out["hits_left_out"] == 2 and out["kos"] == 2 and out["reason"] == "danger" and out["new_events"][1]["slot"] == 0
    assert out["preview"] == {"mine": []} and out["event_ids"] == [6] and seen[0]["event_ids"] == [4, 5, 6]


def test_grind_view_counts_only_what_it_left_out():
    out = mcp_server._without_hits({"new_events": [{"type": "ko"}, {"type": "level_up"}], "event_ids": [7]})
    assert out["kos"] == 1 and "hits_left_out" not in out and out["event_ids"] == [7]
    out = mcp_server._without_hits({"new_events": [{"type": "hits"}, {"type": "battle_end", "outcome": "won"}]})
    assert out["hits_left_out"] == 1 and "kos" not in out and out["new_events"] == []
    same = {"status": "done", "new_events": [{"type": "faint"}, {"type": "battle_end", "outcome": "lost"}]}
    assert mcp_server._without_hits(same) == same                   # nothing to leave out: no counts


def _passthrough(monkeypatch, **methods):
    """The executor's methods record their arguments; _play runs the tool's function as the recorder would."""
    from types import SimpleNamespace as NS
    seen = {}
    ex = NS(**{k: (lambda k: lambda *a, **kw: seen.setdefault(k, (a, kw)) and {"status": "done"})(k) for k in methods})
    played = []
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, ex))
    monkeypatch.setattr(mcp_server, "_play", lambda tool, args, fn: played.append((tool, args)) or fn())
    return seen, played


def test_new_arguments_reach_the_executor_unchanged(monkeypatch):
    seen, played = _passthrough(monkeypatch, walk_to=1, travel_to=1, heal_at_center=1, buy=1, sell=1, step=1)
    mcp_server.walk_to(1, 2, fight_trainers=True, detour_limit=None)
    mcp_server.travel_to("mart", detour_limit=2.0)
    mcp_server.heal_at_center(town="Dewford Town", detour_limit=3.0, confirm=True)
    mcp_server.buy("Potion", 2, town="Dewford Town", confirm=True)
    mcp_server.sell("Potion", confirm=True)
    mcp_server.step("up", 3, fight_trainers=True, confirm=True)
    assert seen["walk_to"] == ((1, 2), {"avoid_grass": True, "fight_trainers": True, "confirm": False, "detour_limit": None,
                                        "onto_trigger": True})      # the player's own call names the trigger tile
    assert seen["travel_to"][1]["detour_limit"] == 2.0
    assert seen["heal_at_center"][1] == {"fight_trainers": False, "confirm": True, "town": "Dewford Town", "detour_limit": 3.0}
    assert seen["buy"] == (("Potion", 2), {"town": "Dewford Town", "confirm": True})
    assert seen["sell"] == (("Potion", 1), {"confirm": True})
    assert seen["step"] == (("up", 3), {"fight_trainers": True, "confirm": True})
    assert [t for t, _ in played] == ["walk_to", "travel_to", "heal_at_center", "buy", "sell", "step"]
    assert dict(played)["step"] == {"direction": "up", "count": 3, "fight_trainers": True, "confirm": True, "reason": None}


def test_pc_tools_pass_confirm(monkeypatch):
    seen, played = _passthrough(monkeypatch, pc_deposit=1, pc_withdraw=1, pc_move=1, bury=1, bench=1, unbench=1)
    mcp_server.pc_deposit(0, 0, confirm=True)
    mcp_server.pc_withdraw(0, 0, confirm=True)
    mcp_server.pc_move(0, 0, 1, confirm=True)
    mcp_server.bury(0, confirm=True)
    mcp_server.bench(0, confirm=True)
    mcp_server.unbench(0, 0)
    assert {t: kw["confirm"] for t, (_, kw) in seen.items()} == {
        "pc_deposit": True, "pc_withdraw": True, "pc_move": True, "bury": True, "bench": True, "unbench": False}
    assert all("confirm" in args for _, args in played)


@pytest.mark.parametrize("mode,after,unread", [("battle", None, True), ("overworld", 2, False)])
def test_press_buttons_in_battle_makes_the_run_count_and_the_items_used_unknown(monkeypatch, mode, after, unread):
    from types import SimpleNamespace as NS

    from pipeline.state.reader import GameState
    actor = NS(_run_tries=2, _items_unread=False)
    ex = NS(keys_pressed=lambda keys: None, note_text=lambda st: None, _battle=actor)
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (NS(press=lambda steps: 7), None, ex))
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: GameState(frame=1, mode=mode, map_group=0, map_num=1, x=2, y=3))
    monkeypatch.setattr(mcp_server, "_play", lambda tool, args, fn: fn())
    assert mcp_server.press_buttons([{"keys": ["Right"]}])["frame"] == 7
    assert actor._run_tries == after and actor._items_unread is unread


def test_narrate_passes_note_arguments(monkeypatch):
    from types import SimpleNamespace as NS
    got = []
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, None))
    monkeypatch.setattr(mcp_server, "_recorder", lambda: NS(narrate=lambda *a: got.append(a) or {"status": "done"}))
    mcp_server.narrate("Winona leads Swablu", kind="note", topic="winona-plan", rom=True)
    assert got == [("Winona leads Swablu", None, "note", "winona-plan", True)]


def test_recap_reads_the_active_run(monkeypatch, tmp_path):
    from types import SimpleNamespace as NS

    from pipeline.nuzlocke.ledger import RunLedger
    from pipeline.run import context
    from pipeline.run.events import EventLog

    monkeypatch.setattr(context, "active_run", lambda: None)
    assert mcp_server.recap() == {"error": "no active run"}
    run = tmp_path / "run"
    run.mkdir()
    ext = tmp_path / "r" / "extracted"
    ext.mkdir(parents=True)
    (ext / "bosses.json").write_text(json.dumps({"segments": [], "bosses": []}))
    log = EventLog(run / "events.jsonl").open()
    log.append("narration", {"text": "lead with Gale", "kind": "note", "topic": "winona-plan"}, source="claude")
    ledger = RunLedger.from_events(EventLog(run / "events.jsonl").since(None))
    monkeypatch.setattr(context, "active_run", lambda: NS(rom_id="r", run_id="run", dir=run))
    monkeypatch.setattr("pipeline.paths.rom_dir", lambda rid: tmp_path / rid)
    monkeypatch.setattr(mcp_server, "_recorder", lambda: NS(engine=NS(ledger=ledger, rules=None)))
    out = _wire("recap", {})
    assert "lead with Gale" in json.dumps(out)


def test_boss_info_vs_party_without_the_emulator_keeps_the_view(monkeypatch):
    view = {"id": "x", "team": [{"species": "Torchic", "species_id": 1, "level": 5}]}
    monkeypatch.setattr(mcp_server, "_lookup", lambda fn, **kw: dict(view))
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (_ for _ in ()).throw(mcp_server.BridgeError("no bridge")))
    out = mcp_server.boss_info("x", vs_party=True)
    assert out["team"] == view["team"] and "error" in out["matchup"]
    assert "matchup" not in mcp_server.boss_info("x")


def _vs_party_env(monkeypatch, st, eng):
    from types import SimpleNamespace as NS

    from pipeline.battle import matchup
    seen = {}
    monkeypatch.setattr(mcp_server, "_lookup", lambda fn, **kw: {"id": "x", "team": [{"species_id": 7, "level": 30}]})
    monkeypatch.setattr(mcp_server, "_lookup_env", lambda: (NS(bosses=[{"id": "x", "trainer": 3}],
                                                               _load=lambda k: [{"id": 3, "double": True}]),) + (None,) * 5)
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, {"gen": 9}, NS(battle=NS(tables="T", calc="C"))))
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: st)
    monkeypatch.setattr(mcp_server, "_recorder", lambda: NS(engine=eng))
    monkeypatch.setattr(matchup, "boss_matchup", lambda b, party, t, c, r, badges=None: seen.update(party=party, tc=(t, c)) or [{"foe": "x"}])
    return seen


def test_boss_info_vs_party_takes_our_living_members_only(monkeypatch):
    """The engine's own tests: dead by the run ledger, and a partner's Pokemon in a partner battle, are left out."""
    from types import SimpleNamespace as NS

    from pipeline.nuzlocke.engine import RulesEngine
    from pipeline.nuzlocke.ledger import RunLedger
    led = RunLedger()
    alive, dead, partner = (NS(personality=p, species=1, hp=10, level=20) for p in (11, 22, 33))
    led.party_mons = {led.key(alive): {}, led.key(dead): {}}
    led.dead = {led.key(dead): "e000009"}
    st = NS(party=[alive, dead, {"bad": "checksum"}, partner], battle_format="partner")   # slot 3: the partner's
    exp = {}
    eng = NS(ledger=led, _partner_keys=set(),
             boss_exp=lambda s, foes, double: exp.update(foes=foes, double=double) or {"members": []})
    eng._ours = lambda s: RulesEngine._ours(eng, s)
    eng._is_dead = lambda m: RulesEngine._is_dead(eng, m)
    seen = _vs_party_env(monkeypatch, st, eng)
    out = mcp_server.boss_info("x", vs_party=True)
    assert seen["party"] == [alive] and seen["tc"] == ("T", "C") and exp["double"] is True
    assert [(f.species, f.level) for f in exp["foes"]] == [(7, 30)]
    assert out["matchup"] == [{"foe": "x"}] and out["exp"] == {"members": []}


def test_boss_info_vs_party_on_a_multi_sheet_fight_gives_each_sheet_its_matchup(monkeypatch):
    from types import SimpleNamespace as NS
    _vs_party_env(monkeypatch, NS(party=[NS(personality=11, species=1, hp=10, level=20)]), None)
    reads = []
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: reads.append(1) or NS(party=[]))
    sheet = {"id": "x", "team": [{"species_id": 7, "level": 30}]}
    monkeypatch.setattr(mcp_server, "_lookup", lambda fn, **kw: {"name": "X", "sheets": [dict(sheet), dict(sheet)]})
    out = mcp_server.boss_info("X", vs_party=True)
    assert "matchup" not in out and all(s["matchup"] == [{"foe": "x"}] for s in out["sheets"])
    assert reads == [1]                             # the emulator is read once for every sheet


def test_boss_info_vs_party_without_a_run_skips_a_bad_slot_and_says_why_no_exp(monkeypatch):
    from types import SimpleNamespace as NS
    alive = NS(personality=11, species=1, hp=10, level=20)
    seen = _vs_party_env(monkeypatch, NS(party=[alive, {"bad": "checksum"}]), None)
    out = mcp_server.boss_info("x", vs_party=True)
    assert seen["party"] == [alive] and out["matchup"] == [{"foe": "x"}]
    assert out["exp"] == {"error": "no active run: no level cap"}


def test_boss_info_vs_party_builds_the_foes_with_the_runs_trainer_evs(monkeypatch, tmp_path):
    """rules.yaml -> the engine's badge count -> the real boss_matchup: Makuhita Lv 100 with IVs 0 has Speed 55, 58 with
    12 EVs and 87 with 128, against our 70."""
    from types import SimpleNamespace as NS

    from pipeline.battle import matchup
    from pipeline.nuzlocke.engine import RulesEngine
    from pipeline.nuzlocke.rules import load_rules
    from tests.test_matchup import IV0, FakeCalc, Tables, foe, member
    real = matchup.boss_matchup
    st = NS(party=[member(51, "Tern", [12], spe=70)])
    eng = NS(ledger=NS(badges=2), _ours=lambda s: s.party, _is_dead=lambda m: False, boss_exp=lambda *a: {})
    eng._badges = lambda s: RulesEngine._badges(eng, s)
    _vs_party_env(monkeypatch, st, eng)
    monkeypatch.setattr(matchup, "boss_matchup", real)
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, {"gen": 9}, NS(battle=NS(tables=Tables(), calc=FakeCalc()))))
    sheet = {"id": "x", "team": [foe("Makuhita", ["Tackle"], level=100, ivs=IV0, nature="Hardy")]}
    monkeypatch.setattr(mcp_server, "_lookup", lambda fn, **kw: dict(sheet))

    def row(badges, rules):
        st.badges = badges
        (tmp_path / "rules.yaml").write_text(rules)
        eng.rules = load_rules(tmp_path)
        r = mcp_server.boss_info("x", vs_party=True)["matchup"][0]
        return r.get("evs"), r["vs"][0]["faster"]
    on = "battle:\n  trainer_evs_by_badges: [0, 12, 128]\n"
    where = "in HP, Speed, its higher attack and higher defense"
    assert row([1, 2], "") == (None, "you")
    assert row([1], on) == (f"12 {where} (badges owned: 1)", "you")
    assert row([1, 2], on) == (f"128 {where} (badges owned: 2)", "foe")
    assert row(None, on) == (f"128 {where} (badges unread: the highest value)", "foe")


def test_get_state_grid_and_object_rows(monkeypatch):
    from types import SimpleNamespace as NS

    from pipeline.state.reader import GameState, Obj
    st = GameState(frame=1, mode="overworld", map_group=0, map_num=1, x=2, y=3, objects=[Obj(1, 2, 3, 0, 5, False)])
    ex = NS(world_cache=NS(get=lambda *a: None), rom=None, room_objects=lambda s: [{"id": 1, "kind": "npc"}],
            room_grid=lambda s: {"rows": ["@"], "origin": [-5, -2], "legend": "@ you"})
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: st)
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, ex))
    monkeypatch.setattr(mcp_server, "exits", lambda w: [])
    monkeypatch.setattr(mcp_server, "nearest_tiles", lambda *a: [])
    out = _wire("get_state", {"detail": "grid"})
    assert out["grid"]["rows"] == ["@"] and "objects" not in out
    route = _wire("get_state", {"detail": "route"})["route"]
    assert route["grid"]["rows"] == ["@"]
    assert route["current"]["pos"] == [2, 3]
    assert _wire("get_state", {"detail": True})["objects"] == [{"id": 1, "kind": "npc"}]
    assert "error" in mcp_server.get_state("map")


def test_get_state_tall_grass_lists_land_encounter_tiles_by_the_rom_table(monkeypatch):
    from types import SimpleNamespace as NS

    from pipeline.state.reader import GameState
    st = GameState(frame=1, mode="overworld", map_group=0, map_num=1, x=2, y=3)
    world = NS(tile_attrs={"encounter": {0x20, 0x21}, "surfable": {0x21}})     # 0x20: sand, 0x21: water
    ex = NS(world_cache=NS(get=lambda *a: world), rom=None, room_objects=lambda s: [])
    preds = []
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: st)
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, ex))
    monkeypatch.setattr(mcp_server, "exits", lambda w: [])
    monkeypatch.setattr(mcp_server, "nearest_tiles", lambda w, xy, pred: preds.append(pred) or [[1, 1]])
    assert mcp_server.get_state(True)["tall_grass"] == [[1, 1]]
    assert preds[0](0x20) and not preds[0](0x21) and not preds[0](0x02)     # sand counts, water and plain floor not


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
    ex = NS(battle_block=lambda: {"phase": "action_menu"}, world_cache=NS(get=lambda *a: None), rom=None,
            room_objects=lambda s: [{"id": 1, "at": [2, 3], "live": True, "kind": "npc"}])
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: st)
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, ex))
    monkeypatch.setattr(mcp_server, "exits", lambda w: [{"to": [0, 2], "x": 4, "y": 5}])
    monkeypatch.setattr(mcp_server, "nearest_tiles", lambda w, xy, pred: [(3, 3)])
    out = _wire("get_state", {"detail": detail})
    assert out["mode"] == mode and "flags" not in out
    assert ("objects" in out) == (detail and mode == "overworld")
    assert ("objects_unavailable" in out) == (detail and mode != "overworld")

def test_a_tool_result_is_compact_json_text_with_no_structured_content():
    res = asyncio.run(mcp_server.mcp.call_tool("get_state", {"detail": "bad"}))
    assert not res.is_error and res.structured_content is None and len(res.content) == 1
    text = res.content[0].text
    assert json.loads(text) == mcp_server.get_state("bad") and text == json.dumps(json.loads(text), separators=(",", ":"))
    assert "\n" not in text and isinstance(mcp_server.get_state("bad"), dict)   # the module function returns a dict


def test_every_tool_registers_through_the_compact_wrapper():
    """Guard against an SDK change: every @mcp.tool() function is a tool, with no output schema (no structured
    output), and the registered function wraps the module's own."""
    import inspect
    tools = mcp_server.mcp.list_tools()
    if asyncio.iscoroutine(tools):
        tools = asyncio.run(tools)
    src = inspect.getsource(mcp_server)
    decorated = {line.split("def ")[1].split("(")[0] for line in
                 src.split("@mcp.tool()\n")[1:] for line in [line.splitlines()[0]]}
    assert len(decorated) == src.count("@mcp.tool()") >= 50
    assert {t.name for t in tools} == decorated
    assert all(t.output_schema is None for t in tools)
    assert all(callable(getattr(mcp_server, n)) for n in decorated)


def test_get_state_detail_leaves_out_defaults_and_keeps_the_numbers(monkeypatch):
    from types import SimpleNamespace as NS

    from pipeline.state.pokemon import Mon
    from pipeline.state.reader import GameState
    zero = dict.fromkeys(("hp", "atk", "def", "spe", "spa", "spd"), 0)
    m = Mon(personality=7, ot_id=1, nickname="KNOT", species=4, held_item=0, exp=0, moves=[1, 0, 0, 0],
            pp=[0, 0, 0, 0], evs=dict(zero), ivs=dict(zero), ability_slot=0, is_egg=False, level=5, hp=0, max_hp=20,
            stats=dict(zero), status=0, shiny=False, nature=0, friendship=70)
    st = GameState(frame=1, mode="unknown", map_group=0, map_num=1, x=2, y=3, party=[m], money=0, badges=[])
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: st)
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, NS(world_cache=NS(get=lambda *a: None),
                                                                        rom=None)))
    out = mcp_server.get_state(True)
    for k in ("enemy_party", "last_elevation", "facing", "text", "prompt_open", "cursor", "flags", "battle_format",
              "player_id", "player_gender", "box_sig", "screen", "call_waits"):
        assert k not in out, k
    assert out["money"] == 0 and out["badges"] == [] and out["map"] == [0, 1] and out["pos"] == [2, 3]
    mon = out["party"][0]
    for k in ("held_item", "is_egg", "shiny", "status", "pp_bonuses", "evs"):
        assert k not in mon, k
    # always kept, even at 0: HP, moves, PP, stats, IVs, level, exp, nature, ability
    for k in ("hp", "max_hp", "moves", "pp", "stats", "ivs", "level", "exp", "nature", "ability_slot", "friendship"):
        assert k in mon, k
    st.prompt_open, st.cursor, m.held_item, m.status = True, 0, 13, 8      # off their defaults: shown
    out = mcp_server.get_state(True)
    assert out["prompt_open"] is True and out["cursor"] == 0
    assert out["party"][0]["held_item"] == 13 and out["party"][0]["status"] == 8


PNG = b"\x89PNG\r\n\x1a\nfake"


def test_look_returns_the_screen_and_records_nothing(monkeypatch):
    from types import SimpleNamespace as NS
    seen = []

    def shot(path):
        seen.append(path)
        path.write_bytes(PNG)
        return path

    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (NS(screenshot=shot), None, None))
    monkeypatch.setattr(mcp_server, "_recorder", lambda: pytest.fail("look must not touch the run log"))
    out = mcp_server.look()
    assert isinstance(out, mcp_server.Image) and out.data == PNG
    assert not seen[0].exists()       # the temp file is gone


def test_screenshot_returns_the_image_with_the_event(monkeypatch, tmp_path):
    from types import SimpleNamespace as NS
    (tmp_path / "shots").mkdir()
    (tmp_path / "shots" / "e000001.png").write_bytes(PNG)
    rec = NS(run=NS(dir=tmp_path), screenshot=lambda note: {"status": "done", "event_id": "e000001", "shot": "shots/e000001.png"})
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, None))
    monkeypatch.setattr(mcp_server, "_recorder", lambda: rec)
    out, img = mcp_server.screenshot("door")
    assert out["event_id"] == "e000001" and img.data == PNG
    rec.screenshot = lambda note: {"status": "failed", "reason": "no_run"}
    assert mcp_server.screenshot("")["reason"] == "no_run"


@pytest.mark.parametrize("detail", [False, True])
def test_get_state_start_menu_is_a_menu_not_dialogue(monkeypatch, detail):
    from types import SimpleNamespace as NS
    from pipeline.state.reader import GameState
    def st(c, p):    # a fresh state per read, as read_state gives: mark_start_menu marks it in place
        return GameState(frame=1, mode="dialogue", map_group=0, map_num=1, x=2, y=3, party=[], text="2:36",
                         prompt_open=True, box_sig=5)
    ex = NS(menus=NS(screen=lambda: "start_menu"), world_cache=NS(get=lambda *a: None), rom=None,
            room_objects=lambda s: [])
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, ex))
    monkeypatch.setattr(mcp_server, "read_state", st)
    monkeypatch.setattr(mcp_server, "exits", lambda w: [])
    monkeypatch.setattr(mcp_server, "nearest_tiles", lambda *a: [])
    out = mcp_server.get_state(detail)
    assert out["mode"] == "menu" and out["menu"] == "start"
    assert (out["map"], out["pos"]) == ([0, 1], [2, 3]) and "map_group" not in out and "x" not in out   # fault 21
    for k in ("prompt_open", "text", "cursor", "screen", "box_sig", "call_waits"):   # the detail view drops them too
        assert k not in out, k
    ex.menus.screen = lambda: "dialogue"
    assert mcp_server.get_state(detail)["mode"] == "dialogue"
    for text, noted in (("", True), ("Hello!", False)):      # a held field with no message says so
        monkeypatch.setattr(mcp_server, "read_state", lambda c, p, text=text: GameState(
            frame=1, mode="dialogue", map_group=0, map_num=1, x=2, y=3, party=[], text=text))
        out = mcp_server.get_state(detail)
        assert out["mode"] == "dialogue" and ("no message" in out.get("note", "")) is noted, out


def _stub_build(monkeypatch, tmp_path):
    """_get_ctx's collaborators stubbed: the profile is read from tmp_path/<rom>/profile.json."""
    from types import SimpleNamespace as NS

    closed = []

    class Ex:
        def __init__(self, client, profile, rom):
            self.client, self.profile, self.battle = client, profile, NS(run_ledger=None)

        def close(self):
            closed.append(self)

    monkeypatch.setenv("NUZ_ROM_ID", "r")
    monkeypatch.setattr(mcp_server, "rom_dir", lambda rid: tmp_path / rid)
    monkeypatch.setattr(mcp_server, "load_profile", lambda rid: json.loads((tmp_path / rid / "profile.json").read_text()))
    monkeypatch.setattr(mcp_server, "EmuClient", lambda: NS(close=lambda: None))
    monkeypatch.setattr(mcp_server, "check_rom", lambda c, p: None)
    monkeypatch.setattr(mcp_server, "find_rom", lambda rid: "rom.gba")
    monkeypatch.setattr(mcp_server, "RomImage", lambda path: None)
    monkeypatch.setattr(mcp_server, "Executor", Ex)
    (tmp_path / "r").mkdir()
    return closed


def _rewrite_profile(tmp_path, data):
    import os

    f = tmp_path / "r" / "profile.json"
    f.write_text(json.dumps(data))
    st = f.stat()
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))   # a new mtime even on a coarse clock


def test_profile_rewrite_reloads_ctx_and_keeps_recorder(monkeypatch, tmp_path):
    from types import SimpleNamespace as NS

    closed = _stub_build(monkeypatch, tmp_path)
    _rewrite_profile(tmp_path, {"v": 1})
    c1, p1, ex1 = mcp_server._get_ctx()
    assert mcp_server._get_ctx()[2] is ex1 and not closed          # unchanged file: the same context
    rec = NS(profile=p1, _open_battle=None, engine="run state")
    mcp_server._ctx.update(recorder=rec, recorder_key=("r", "run"), lookup_tables="old tables")
    _rewrite_profile(tmp_path, {"v": 2})
    c2, p2, ex2 = mcp_server._get_ctx()
    assert p2 == {"v": 2} and ex2 is not ex1 and ex2.profile == {"v": 2}
    assert closed == [ex1] and c2 is c1                              # old executor closed once; the bridge socket kept
    assert mcp_server._ctx["recorder"] is rec and rec.engine == "run state" and rec.profile == p2
    assert ex2.run_ledger is mcp_server._run_ledger and "lookup_tables" not in mcp_server._ctx
    assert ex2.catch_refusal is mcp_server._catch_refusal and ex2.exp_cap_note is mcp_server._exp_cap_note
    assert ex2.run_rules is mcp_server._run_rules
    mcp_server._get_ctx()
    assert closed == [ex1]


def test_profile_rewrite_mid_battle_waits_for_battle_end(monkeypatch, tmp_path):
    from types import SimpleNamespace as NS

    closed = _stub_build(monkeypatch, tmp_path)
    _rewrite_profile(tmp_path, {"v": 1})
    _, _, ex1 = mcp_server._get_ctx()
    rec = NS(profile={"v": 1}, _open_battle="e000010")
    mcp_server._ctx["recorder"] = rec
    _rewrite_profile(tmp_path, {"v": 2})
    assert mcp_server._get_ctx()[2] is ex1 and not closed           # the battle actor keeps its battle state
    rec._open_battle = None
    assert mcp_server._get_ctx()[1] == {"v": 2} and closed == [ex1]


def test_battle_preview_first_after_restart_gets_the_rules_hooks(monkeypatch, tmp_path):
    """A fresh server whose first call is battle_preview: the battle actor reads the run's engine (catch refusal,
    ledger), building the recorder on demand, not ball odds from a half-wired executor."""
    from types import SimpleNamespace as NS

    from pipeline.exec.executor import Executor

    from pipeline.run import context

    _stub_build(monkeypatch, tmp_path)
    _rewrite_profile(tmp_path, {"v": 1})
    monkeypatch.setattr(context, "active_run", lambda: NS(dir=tmp_path / "run"))
    seen = {}

    class Actor:
        def __init__(self, *a, run_dir=None, **kw):
            seen["run_dir"] = run_dir       # its discovery queue writes the snapshot pairs there

        def battle_preview(self):
            seen.update(ledger=self.run_ledger(), refusal=self.catch_refusal(), log=self.log_battle)
            return {}

    monkeypatch.setattr("pipeline.battle.actor.BattleActor", Actor)
    monkeypatch.setattr("pipeline.rom.tables.RomTables", lambda rom, p: None)
    monkeypatch.setattr("pipeline.calc.service.CalcService", lambda **kw: None)
    monkeypatch.setattr("pipeline.battle.preview.type_chart_patch", lambda t, gen=9: None)

    class Ex(Executor):
        def battle_preview(self):
            return self.battle.battle_preview()

    monkeypatch.setattr(mcp_server, "Executor", lambda c, p, rom: Ex(c, p, rom))
    engine = NS(ledger="the run's ledger", check=lambda tool, args, st: "rule_blocked: dupe")
    monkeypatch.setattr(mcp_server, "_recorder", lambda: NS(engine=engine, saw_preview=lambda pv: seen.update(saw=pv)))
    assert mcp_server._ctx == {}
    assert mcp_server.battle_preview() == {}
    assert seen == {"ledger": "the run's ledger", "refusal": "rule_blocked: dupe", "log": mcp_server._log_battle,
                    "saw": {}, "run_dir": tmp_path / "run"}                  # the recorder keeps it as the prediction for a first-turn KO


def test_lookups_use_the_shared_rules_engine(monkeypatch, tmp_path):
    """area_info and the other lookups read the recorder's engine, never a fresh fold of the event log."""
    from types import SimpleNamespace as NS

    from pipeline.nuzlocke import engine as engine_mod
    from pipeline.run import context

    monkeypatch.setattr(context, "active_run", lambda: NS(rom_id="r", run_id="run", dir=tmp_path))
    monkeypatch.setattr("pipeline.paths.rom_dir", lambda rid: tmp_path / rid)
    monkeypatch.setattr(engine_mod, "RulesEngine", lambda *a: pytest.fail("folded the event log afresh"))
    shared = NS(ledger="L", rules="R")
    monkeypatch.setattr(mcp_server, "_recorder", lambda: NS(engine=shared))
    _, ledger, state, rules, *_ = mcp_server._lookup_env()
    assert (ledger, rules, state) == ("L", "R", None)


def test_learn_move_result_counts_the_skipped_slot_from_0_and_the_recorder_sees_the_game_numbers(monkeypatch):
    from types import SimpleNamespace as NS
    ev = {"type": "move_skipped", "move": "Cut", "slot": 2, "personality": 7}
    ex = NS(_battle=None, field_learn_move=lambda forget: {"status": "done", "reason": "skipped",
                                                          "new_events": [dict(ev)]})
    recorded = []
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, ex))
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: NS(mode="overworld"))
    monkeypatch.setattr(mcp_server, "_play", lambda tool, args, fn: recorded.append(fn()) or recorded[-1])
    out = mcp_server.learn_move(None, "keep the moves")
    assert out["new_events"][0]["slot"] == 1 and recorded[0]["new_events"][0]["slot"] == 2


def _press_env(monkeypatch, screen, **read):
    """press_buttons over fakes: each read a fresh GameState (mark_start_menu marks it in place); note_text records
    what it saw at the call."""
    from types import SimpleNamespace as NS

    from pipeline.state.reader import GameState
    seen = []
    ex = NS(keys_pressed=lambda keys: None, _battle=None, menus=NS(screen=screen),
            note_text=lambda st: seen.append((st.mode, st.screen)))
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (NS(press=lambda steps: 7), None, ex))
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: GameState(
        frame=1, map_group=0, map_num=1, x=2, y=3, party=[], **read))
    monkeypatch.setattr(mcp_server, "_play", lambda tool, args, fn: fn())
    return seen


def test_press_buttons_reports_an_open_start_menu(monkeypatch):
    seen = _press_env(monkeypatch, lambda: "start_menu", mode="dialogue", text="2:36", prompt_open=True)
    st = mcp_server.press_buttons([{"keys": ["Start"]}])["state"]
    assert st["mode"] == "menu" and st["menu"] == "start"
    for k in ("prompt_open", "text", "cursor"):
        assert k not in st, k
    assert seen == [("dialogue", None)]   # note_text sees the plain read


@pytest.mark.parametrize("screen,read", [
    (lambda: "dialogue", dict(mode="dialogue", text="Hi!", prompt_open=True)),
    (lambda: "start_menu", dict(mode="dialogue", text="Hi!", prompt_open=False)),
    (lambda: "start_menu", dict(mode="overworld")),
    (lambda: (_ for _ in ()).throw(RuntimeError("menus not discovered")),
     dict(mode="dialogue", text="Hi!", prompt_open=True)),
])
def test_press_buttons_keeps_the_plain_read_without_a_start_menu(monkeypatch, screen, read):
    from pipeline.state.reader import GameState
    _press_env(monkeypatch, screen, **read)
    plain = GameState(frame=1, map_group=0, map_num=1, x=2, y=3, party=[], **read).summary()
    assert mcp_server.press_buttons([{"keys": ["A"]}])["state"] == plain


@pytest.mark.parametrize("fmt, marked", [("partner", [3, 4, 5]), ("double", []), ("single", [])])
def test_get_state_marks_the_partners_rows_plain_and_in_detail(monkeypatch, fmt, marked):
    from types import SimpleNamespace as NS

    from pipeline.state.pokemon import decode_party_mon
    from pipeline.state.reader import GameState
    from tests.helpers.mon_builder import build_party_mon
    st = GameState(frame=1, mode="battle", map_group=0, map_num=1, x=2, y=3, battle_format=fmt,
                   party=[decode_party_mon(build_party_mon(personality=p), "vanilla") for p in range(1, 7)])
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: st)
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, NS(rom_id="t"), NS(battle_block=lambda: None)))
    monkeypatch.setattr(mcp_server, "mark_start_menu", lambda s, ex: s)
    monkeypatch.setattr(mcp_server, "_map_place", lambda p, s, out: out)
    for detail in (False, True):
        rows = mcp_server.get_state(detail)["party"]
        assert [i for i, r in enumerate(rows) if r.get("partner")] == marked and len(rows) == 6


def _partner_menu_env(monkeypatch, engine):
    """get_state beside a partner with the party menu open: rows in the menu's order, the partner's at 1, 4 and 5."""
    from types import SimpleNamespace as NS

    from pipeline.state.pokemon import decode_party_mon
    from pipeline.state.reader import GameState
    from tests.helpers.mon_builder import build_party_mon
    st = GameState(frame=1, mode="battle", map_group=0, map_num=1, x=2, y=3, battle_format="partner", party_order="menu",
                   party=[decode_party_mon(build_party_mon(personality=p), "vanilla") for p in (1, 7, 2, 3, 8, 9)])
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: st)
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, NS(rom_id="t"), NS(battle_block=lambda: None)))
    monkeypatch.setattr(mcp_server, "mark_start_menu", lambda s, ex: s)
    monkeypatch.setattr(mcp_server, "_map_place", lambda p, s, out: out)
    monkeypatch.setattr(mcp_server, "_recorder", lambda: NS(engine=engine))


@pytest.mark.parametrize("detail", [False, True])
def test_get_state_in_menu_order_marks_the_partners_rows_by_the_ledger(monkeypatch, detail):
    from types import SimpleNamespace as NS
    led = NS(key=lambda m: m.personality, party_mons={1: {}, 2: {}, 3: {}}, unusable=set(), run_over=False)
    _partner_menu_env(monkeypatch, NS(ledger=led, rules=None))
    assert [r.get("partner") for r in mcp_server.get_state(detail)["party"]] == [None, True, None, None, True, True]


class _BadLog:
    rules = None

    @property
    def ledger(self):
        raise ValueError("events.jsonl: bad line")


def test_an_unreadable_ledger_names_no_partner_and_does_not_fail_the_summary(monkeypatch):
    _partner_menu_env(monkeypatch, _BadLog())
    st = mcp_server.read_state(None, None)
    assert mcp_server._partner_ledger(st) is None
    rows = mcp_server._summary(st)["party"]
    assert len(rows) == 6 and not any("partner" in r for r in rows)


@pytest.mark.xfail(strict=True, reason="product bug: get_state's _run_over reads the same ledger with no guard")
@pytest.mark.parametrize("detail", [False, True])
def test_get_state_survives_an_unreadable_ledger(monkeypatch, detail):
    _partner_menu_env(monkeypatch, _BadLog())
    assert len(mcp_server.get_state(detail).get("party") or []) == 6


@pytest.mark.parametrize("bad", [{"hold": 6}, {"keys": ["B"], "frames": 6}, "B", ["keys"]], ids=["no-keys", "extra", "text", "list"])
def test_press_buttons_refuses_a_malformed_step_with_nothing_pressed_or_logged(monkeypatch, bad):
    from types import SimpleNamespace as NS
    _press_env(monkeypatch, lambda: "dialogue", mode="overworld")
    done = []
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (NS(press=lambda s: done.append("press")), None, None))
    monkeypatch.setattr(mcp_server, "_play", lambda tool, args, fn: done.append("event") or fn())
    r = mcp_server.press_buttons([{"keys": ["A"]}, bad])
    assert (r["status"], r["reason"]) == ("failed", "bad_action") and done == [], r
    assert "step 1" in r["hint"] and "nothing was pressed" in r["hint"]
