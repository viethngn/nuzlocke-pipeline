"""Live-run note 102: battle_turn({"item": "Potion", "target": 5}) meant party slot 5 and healed slot 6 (the battle
tools counted from 0, use_item from 1). The owner's ruling (D-166 follow-up): every index the player sends or reads
counts from 0, like an array index. Every slot argument also takes the nickname, a number is named back, and an index
past the end (the old count-from-1 last slot) is refused with the list."""
from types import SimpleNamespace as NS

import pytest

from pipeline import mcp_server
from pipeline.battle.actor import BattleActor
from pipeline.exec.executor import Executor
from pipeline.state.slots import LOG_FROM_ONE, describe, resolve_slot, slot0, to_zero
from tests.helpers.fake_battle import FakeBattle, bmon, make_profile
from tests.test_actor import PARTY4
from tests.test_actor_items import HOT, ITEMS, KNOWN, nodes, tables
from tests.test_nuzlocke_engine import env, make_engine, st as est  # noqa: F401

TEAM = [NS(nickname=n) for n in ("Tidewind", "Gull", "Knot", "Shoal", "Buoybell", "Harpoon")]


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    mcp_server._ctx.clear()
    monkeypatch.delenv("NUZ_ROM_ID", raising=False)
    monkeypatch.setattr(mcp_server, "_play", lambda tool, args, fn: fn())
    yield
    mcp_server._ctx.clear()


def test_resolver():
    assert resolve_slot(" buoybell ", TEAM, 0, "target") == (4, None)
    assert resolve_slot("BUOYBELL", TEAM, 1, "slot") == (5, None)       # the field tools' own number inside
    assert resolve_slot(0, TEAM, 1, "slot") == (1, None)                # index 0 is the first Pokémon
    assert resolve_slot(5, TEAM, 0, "target") == (5, None)
    n, why = resolve_slot("Buoy", TEAM, 0, "target")
    assert n is None and "4 Buoybell" in why and "5 Harpoon" in why and "nothing was pressed" in why
    n, why = resolve_slot(6, TEAM, 1, "slot")                           # the old count-from-1 last slot
    assert n is None and "count from 0" in why and "0 Tidewind" in why and "5 Harpoon" in why
    assert resolve_slot(-1, TEAM, 1, "slot")[0] is None
    assert describe(5, TEAM, 0) == "Harpoon (party slot 5)"
    assert describe(5, TEAM, 1) == "Buoybell (party slot 4)"
    assert describe(9, TEAM, 0) is None


# clients that send every argument as text: digits that are nobody's nickname are the index
DIGITS = [NS(nickname=n) for n in ("Tidewind", "0", "Knot", "2")]
NOT_AN_INDEX = ["6", "99", "-1", "1.5", "", " ", "\u00b2", "\uff13"]


@pytest.mark.parametrize("value,mons,index", [("0", TEAM, 0), (" 5 ", TEAM, 5), ("0", DIGITS, 1), ("2", DIGITS, 3),
                                              ("1", DIGITS, 1), ("3", DIGITS, 3), (2, DIGITS, 2)])
@pytest.mark.parametrize("base", [0, 1])
def test_an_index_as_text_is_the_index_unless_it_is_a_nickname(value, mons, index, base):
    assert resolve_slot(value, mons, base, "slot") == (index + base, None)


@pytest.mark.parametrize("value", NOT_AN_INDEX)
def test_text_that_is_no_index_is_refused(value):
    n, why = resolve_slot(value, TEAM, 0, "slot")
    assert n is None and "5 Harpoon" in why and "nothing was pressed" in why
    assert value not in ("6", "99") or "out of range" in why


def _battle(monkeypatch):
    f = FakeBattle(nodes(), "act", party=[dict(m) for m in PARTY4], player=bmon(personality=HOT), items=list(ITEMS))
    prof = make_profile(KNOWN, bag=True, items=True, party_menu=True)
    a = BattleActor(f, prof, tables(), reader=f.reader)
    ex = Executor(f, prof, None, reader=f.reader, battle=a)
    mcp_server._ctx.update(client=f, profile=prof, executor=ex)
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: NS(party=a._party()))
    return f


def test_potion_by_name_heals_the_named_pokemon(monkeypatch):
    f = _battle(monkeypatch)
    r = mcp_server.battle_turn({"item": "Potion", "target": "benched"})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert f.party[2]["hp"] == 20 and r["item_event"]["target"] == 2
    assert r["resolved"] == ["Potion on BENCHED (party slot 2)"]


def test_a_number_is_named_back(monkeypatch):
    _battle(monkeypatch)
    r = mcp_server.battle_turn({"item": "Potion", "target": 2})
    assert r["resolved"] == ["Potion on BENCHED (party slot 2)"], r


def test_battle_slots_as_text(monkeypatch):
    f = _battle(monkeypatch)
    r = mcp_server.battle_turn({"item": "Potion", "target": str(len(PARTY4))})
    assert (r["status"], r["reason"]) == ("failed", "bad_slot") and f.presses == [], r
    seen = []
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, NS(battle_turn=lambda a: seen.append(a) or {})))
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: NS(party=DIGITS))
    mcp_server.battle_turn({"switch": "3"})
    mcp_server.battle_turn({"switch": "2"})                              # the nickname "2" is at index 3
    mcp_server.battle_turn({"orders": [{"pos": "left", "switch": "1"}, {"pos": "right", "item": "Potion", "target": "0"}]})
    assert [a.get("switch") for a in seen] == [3, 3, None]
    assert [seen[2]["orders"][0]["switch"], seen[2]["orders"][1]["target"]] == [1, 1]


def test_battle_index_past_the_party_is_refused_with_the_list(monkeypatch):
    f = _battle(monkeypatch)
    r = mcp_server.battle_turn({"item": "Potion", "target": len(PARTY4)})
    assert (r["status"], r["reason"]) == ("failed", "bad_slot") and f.presses == [], r
    assert "count from 0" in r["hint"] and "2 BENCHED" in r["hint"]


def test_unknown_name_refused_with_nothing_pressed(monkeypatch):
    f = _battle(monkeypatch)
    r = mcp_server.battle_turn({"item": "Potion", "target": "Buoybell"})
    assert (r["status"], r["reason"]) == ("failed", "unknown_name") and f.presses == [], r
    assert "HOTWINGS" in r["hint"] and "BENCHED" in r["hint"]


def test_doubles_orders_resolve_switch_and_item_target_not_move_target(monkeypatch):
    seen = []
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, NS(battle_turn=lambda a: seen.append(a) or {})))
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: NS(party=TEAM))
    r = mcp_server.battle_turn({"orders": [{"pos": "left", "move": 1, "target": "foe_right"},
                                           {"pos": "right", "switch": "harpoon"}]})
    assert seen[-1]["orders"] == [{"pos": "left", "move": 1, "target": "foe_right"}, {"pos": "right", "switch": 5}]
    assert r["resolved"] == ["right: switch to Harpoon (party slot 5)"]
    mcp_server.battle_turn({"orders": [{"pos": "left", "item": "Potion", "target": "Buoybell"}]})
    assert seen[-1]["orders"][0]["target"] == 4


PC = {"boxes": [{"index": 0, "name": "Box 1", "mons": [{"slot": 2, "mon": NS(nickname="Cowrie")}]},
                {"index": 1, "name": "Box 2", "mons": []}]}

# (tool, call by name, call by index (counted from 0), what the executor must get: its own 1-based numbers)
FIELD = [
    ("use_item", lambda: mcp_server.use_item("Potion", "Buoybell"), lambda: mcp_server.use_item("Potion", 4),
     lambda a: a[1] == 5),
    ("give_item", lambda: mcp_server.give_item("Buoybell", "Oran Berry"), lambda: mcp_server.give_item(4, "Oran Berry"),
     lambda a: a[0] == 5),
    ("take_item", lambda: mcp_server.take_item("Buoybell"), lambda: mcp_server.take_item(4), lambda a: a[0] == 5),
    ("party_order", lambda: mcp_server.party_order("Tidewind", "Buoybell"), lambda: mcp_server.party_order(0, 4),
     lambda a: a == (1, 5)),
    ("pc_deposit", lambda: mcp_server.pc_deposit("Buoybell", 1), lambda: mcp_server.pc_deposit(4, 1),
     lambda a: a == (5, 2)),
    ("bury", lambda: mcp_server.bury("Buoybell"), lambda: mcp_server.bury(4), lambda a: a[0] == 5),
    ("bench", lambda: mcp_server.bench("Buoybell", 0), lambda: mcp_server.bench(4, 0), lambda a: a[:2] == (5, 1)),
    ("choose_party", lambda: mcp_server.choose_party(["Buoybell", 0]), lambda: mcp_server.choose_party([4, 0]),
     lambda a: a[0] == [5, 1]),
    ("pc_withdraw", lambda: mcp_server.pc_withdraw(0, "Cowrie"), lambda: mcp_server.pc_withdraw(0, 2),
     lambda a: a == (1, 3)),
    ("unbench", lambda: mcp_server.unbench("Box 1", "cowrie"), lambda: mcp_server.unbench("Box 1", 2),
     lambda a: a == ("Box 1", 3)),
    ("pc_move", lambda: mcp_server.pc_move(0, "Cowrie", 1), lambda: mcp_server.pc_move(0, 2, 1),
     lambda a: a == (1, 3, 2)),
]


def _field(monkeypatch, tool, result=None):
    seen = []
    ex = NS(_read_pc=lambda: PC, **{tool: lambda *a, **k: seen.append(a) or dict(result or {"status": "done"})})
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, ex))
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: NS(party=TEAM))
    monkeypatch.setattr(mcp_server, "_level_cap_now", lambda: 20)
    return seen


@pytest.mark.parametrize("tool,by_name,by_index,ok", FIELD, ids=[t for t, *_ in FIELD])
def test_each_field_tool_takes_a_name_or_an_index_from_0(monkeypatch, tool, by_name, by_index, ok):
    seen = _field(monkeypatch, tool)
    r = by_name()
    assert seen and ok(seen[0]), seen
    rn = by_index()
    assert len(seen) == 2 and ok(seen[1]), seen
    assert r["resolved"] == rn["resolved"] and any(("slot 4)" in n or "slot 2)" in n) for n in r["resolved"]), r


def test_bury_passes_keep_item_through(monkeypatch):
    kw = []
    ex = NS(_read_pc=lambda: PC, bury=lambda *a, **k: kw.append(k) or {"status": "done"})
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, ex))
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: NS(party=TEAM))
    mcp_server.bury("Buoybell")
    mcp_server.bury("Buoybell", keep_item=True)
    assert [k.get("keep_item") for k in kw] == [False, True]


PARTY_CALLS = [
    ("use_item", lambda i: mcp_server.use_item("Potion", i)), ("give_item", lambda i: mcp_server.give_item(i, "Potion")),
    ("take_item", lambda i: mcp_server.take_item(i)), ("party_order", lambda i: mcp_server.party_order(0, i)),
    ("pc_deposit", lambda i: mcp_server.pc_deposit(i, 0)), ("bury", lambda i: mcp_server.bury(i)),
    ("bench", lambda i: mcp_server.bench(i)), ("choose_party", lambda i: mcp_server.choose_party([i])),
]


@pytest.mark.parametrize("tool,call", PARTY_CALLS, ids=[t for t, _ in PARTY_CALLS])
def test_the_old_last_slot_is_refused_with_the_party_by_index(monkeypatch, tool, call):
    seen = _field(monkeypatch, tool)
    r = call(len(TEAM))
    assert not seen and (r["status"], r["reason"]) == ("failed", "bad_slot"), r
    assert "count from 0" in r["hint"] and "0 Tidewind" in r["hint"] and "5 Harpoon" in r["hint"]


@pytest.mark.parametrize("tool,call", PARTY_CALLS, ids=[t for t, _ in PARTY_CALLS])
def test_party_tools_take_an_index_as_text(monkeypatch, tool, call):
    seen = _field(monkeypatch, tool)
    assert call("4")["resolved"] == call(4)["resolved"] and len(seen) == 2 and seen[0] == seen[1], seen
    for bad in ("6", "-1", "\u00b2"):
        assert call(bad)["status"] == "failed" and len(seen) == 2, bad


@pytest.mark.parametrize("tool,call", [("pc_withdraw", lambda i: mcp_server.pc_withdraw(0, i)),
                                       ("unbench", lambda i: mcp_server.unbench(0, i)),
                                       ("pc_move", lambda i: mcp_server.pc_move(0, i, 1))])
def test_box_slots_take_an_index_as_text(monkeypatch, tool, call):
    seen = _field(monkeypatch, tool)
    assert call("2")["resolved"] == ["Cowrie (box slot 2)"] and seen[0][1] == 3
    assert call("30")["reason"] == "bad_slot" and call("1.5")["status"] == "failed" and len(seen) == 1


def test_a_box_that_is_no_number_does_not_crash(monkeypatch):
    _field(monkeypatch, "pc_withdraw")
    mcp_server.pc_withdraw("\u00b2", 2)


@pytest.mark.parametrize("call", [lambda: mcp_server.pc_withdraw(0, 30), lambda: mcp_server.unbench(0, 30),
                                  lambda: mcp_server.pc_move(0, 30, 1)])
def test_a_box_slot_past_29_is_refused_with_the_box(monkeypatch, call):
    seen = _field(monkeypatch, "pc_withdraw")
    for t in ("unbench", "pc_move"):
        setattr(mcp_server._get_ctx()[2], t, lambda *a, **k: seen.append(a))
    r = call()
    assert not seen and r["reason"] == "bad_slot" and "2 Cowrie" in r["hint"], r


def test_rules_engine_and_executor_get_the_same_number(monkeypatch):
    """The conversion happens once: the args the recorder checks (RulesEngine.check) and logs are the executor's."""
    seen = _field(monkeypatch, "use_item")
    logged = []
    monkeypatch.setattr(mcp_server, "_play", lambda tool, args, fn: logged.append(args) or fn())
    mcp_server.use_item("Potion", 4)
    assert logged[0]["slot"] == seen[0][1] == 5
    seen = _field(monkeypatch, "pc_move")
    logged.clear()
    mcp_server.pc_move("1", 2, 0)
    assert (logged[0]["from_box"], logged[0]["from_slot"], logged[0]["to_box"]) == seen[0] == (2, 3, 1)


def test_results_show_indices_from_0_and_the_log_keeps_its_meaning(monkeypatch):
    """The executor's result (and the events the recorder writes from it) keeps the 1-based numbers; the copy the
    player reads counts from 0, so a shown number goes straight back into another tool."""
    ev = {"type": "pc_deposit", "box": 2, "slot": 1, "party_slot": 5, "box_name": "Box 2"}
    out = {"status": "done", "reason": "deposited", "box": 2, "box_slot": 1, "pc_event": ev,
           "goal": {"type": "pc_deposit", "slot": 5, "box": 2}}
    _field(monkeypatch, "pc_deposit", out)
    played = []
    monkeypatch.setattr(mcp_server, "_play", lambda tool, args, fn: played.append(fn()) or played[-1])
    r = mcp_server.pc_deposit("Buoybell", 1)
    assert (r["box"], r["box_slot"]) == (1, 0) and r["goal"] == {"type": "pc_deposit", "slot": 4, "box": 1}
    assert r["pc_event"] == {"type": "pc_deposit", "box": 1, "slot": 0, "party_slot": 4, "box_name": "Box 2"}
    assert played[0]["pc_event"] == ev and played[0]["box"] == 2             # what the recorder logged from

    PC["boxes"][1]["mons"].append({"slot": 0, "mon": NS(nickname="Buoybell")})
    try:
        seen = _field(monkeypatch, "pc_withdraw")
        w = mcp_server.pc_withdraw(r["box"], r["box_slot"])                  # the shown numbers, as they are
        assert seen[0] == (2, 1) and w["resolved"] == ["Buoybell (box slot 0)"]
    finally:
        PC["boxes"][1]["mons"].pop()


def test_party_order_from_to_are_shown_from_0(monkeypatch):
    _field(monkeypatch, "party_order", {"status": "done", "reordered": True, "from": 1, "to": 5,
                                        "goal": {"type": "party_order", "slot_a": 1, "slot_b": 5}})
    r = mcp_server.party_order(0, 4)
    assert (r["from"], r["to"], r["goal"]["slot_a"], r["goal"]["slot_b"]) == (0, 4, 0, 4)


def test_team_and_pc_numbers_round_trip_into_the_tools(monkeypatch):
    import dataclasses

    from pipeline.nuzlocke import lookups as L
    from pipeline.nuzlocke.rules import Rules
    from tests.test_lookups_bag_team_pc import EXT, Tables, mon, storage
    ex = L.Extracted(EXT)
    party = [dataclasses.replace(mon(ex, personality=i + 1), nickname=t.nickname) for i, t in enumerate(TEAM)]
    rows = L.team(ex, None, NS(party=party, badges=[], map_group=0, map_num=0), Rules(), tables=Tables())["party"]
    buoy = next(r for r in rows if r["nickname"] == "Buoybell")
    seen = _field(monkeypatch, "use_item")
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: NS(party=party))
    r = mcp_server.use_item("Potion", buoy["slot"])
    assert seen[0][1] == 5 and r["resolved"] == ["Potion on Buoybell (party slot 4)"]

    st = storage(ex)
    box = L.pc(ex, None, None, Rules(), storage=st, tables=Tables())["boxes"][0]
    seen = _field(monkeypatch, "pc_withdraw")
    monkeypatch.setattr(mcp_server._get_ctx()[2], "_read_pc", lambda: st)
    w = mcp_server.pc_withdraw(box["box"], box["mons"][0]["slot"])
    assert seen[0] == (1, 4) and w["resolved"] == ["Squirt (box slot 3)"]      # BOX1, the game's 4th slot


def test_docstrings_say_indices_count_from_0_and_recommend_the_nickname():
    for t in ("battle_turn", "use_item", "give_item", "take_item", "party_order", "pc_deposit", "pc_withdraw",
              "pc_move", "bury", "bench", "unbench", "grind", "choose_party", "learn_move", "choose", "team", "pc"):
        doc = getattr(mcp_server, t).__doc__
        assert "counted from 0" in doc or "counts from 0" in doc, t
        assert "from 1" not in doc and "1-6" not in doc and "1-30" not in doc and "1-based" not in doc, t
        if t not in ("learn_move", "choose", "team", "pc", "grind"):      # grind takes a move slot, no party slot
            assert "nickname" in doc, t
    assert "counts from 0" in mcp_server.battle_turn.__doc__[:900]


def test_field_unknown_name_refused_with_nothing_called(monkeypatch):
    seen = []
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, NS(use_item=lambda *a, **k: seen.append(a))))
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: NS(party=TEAM))
    r = mcp_server.use_item("Potion", "Nobody")
    assert (r["status"], r["reason"]) == ("failed", "unknown_name") and not seen and "Buoybell" in r["hint"]


# -- the log counts from 0 too (round 2 live fault 11) ----------------------------------------------------
def test_to_zero_lowers_the_keys_and_marks_the_copy():
    d = {"slot": 1, "box": 3, "slots": [1, 2], "item": "Potion", "box_name": "BOX 3", "party_slot": None}
    out = to_zero(d, ("slot", "box", "slots", "party_slot", "from_box"))
    assert out == {"slot": 0, "box": 2, "slots": [0, 1], "item": "Potion", "box_name": "BOX 3", "party_slot": None,
                   "slots_from": 0}
    assert d["slot"] == 1 and "slots_from" not in d                           # the original is not touched
    assert to_zero(out, ("slot",)) == out                                     # already counted from 0: as is
    assert to_zero({"box": "Graves", "flag": True}, ("box", "flag")) == {"box": "Graves", "flag": True, "slots_from": 0}


def test_slot0_reads_an_old_event_and_a_new_one_the_same():
    old = {"type": "pc_deposit", "box": 2, "slot": 1, "party_slot": 3, "slots": [1, 2]}
    new = to_zero(old, LOG_FROM_ONE["pc_deposit"] + ("slots",))
    for k in ("box", "slot", "party_slot", "slots"):
        assert slot0(old, k) == slot0(new, k)
    assert (slot0(old, "box"), slot0(old, "slots"), slot0(old, "missing")) == (1, [0, 1], None)


def test_every_field_and_pc_tool_the_mcp_shows_from_0_is_logged_from_0():
    import inspect
    src = inspect.getsource(mcp_server)
    shown = {t for t in LOG_FROM_ONE if f'_shown(_play("{t}"' in src}
    # learn_move is shown too (the field learn's slot; the battle learn's events carry no party slot); grind is shown
    # but counts from 0 (its `move` is a move slot from 0, its events carry no party slot)
    assert shown == set(LOG_FROM_ONE)
    assert "grind" not in LOG_FROM_ONE and "battle_turn" not in LOG_FROM_ONE


def test_a_typed_name_needs_no_accent_and_the_rules_see_the_roms_name(monkeypatch):
    seen, logged = [], []
    ex = NS(_item_table=lambda: {4: {"id": 4, "name": "Pok\u00e9 Ball"}, 17: {"id": 17, "name": "Potion"}},
            buy=lambda *a, **k: seen.append(a), catch=lambda *a: seen.append(a))
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, ex))
    monkeypatch.setattr(mcp_server, "_play", lambda tool, args, fn: logged.append(args) or fn())
    mcp_server.buy("poke ball", 2)
    mcp_server.catch("POKE BALL")
    mcp_server.buy("Nope")
    assert [a[0] for a in seen] == ["Pok\u00e9 Ball", "Pok\u00e9 Ball", "Nope"]
    assert logged[0]["item"] == logged[1]["ball"] == "Pok\u00e9 Ball"
    from pipeline.names import match_name
    assert match_name("nidoran", ["Nidoran\u2640", "Nidoran\u2642"]) is match_name("", ["", "?"]) is None
    assert match_name("A-B", ["A B", "A.B"]) is None                     # two different names: never a guess
    two = [NS(nickname="Z\u00e9"), NS(nickname="Ze")]
    assert resolve_slot("Ze", two, 0, "slot") == (1, None) and resolve_slot("ze", two[:1], 0, "slot") == (0, None)


def test_a_learn_packet_gets_the_runs_level_cap(monkeypatch):
    eng = NS(state_cap=lambda st: 15, rules=None, ledger=None)
    monkeypatch.setitem(mcp_server._ctx, "recorder", NS(engine=eng))
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, None))
    monkeypatch.setattr(mcp_server, "read_state", lambda c, p: NS())
    up = {"level_cap": None, "evolutions": [{"level": 14}, {"level": 16}, {"item": "Moon Stone"}]}
    mcp_server._with_level_cap({"packet": {"upcoming": up}})
    assert up == {"level_cap": 15, "evolutions": [{"level": 14, "within_level_cap": True},
                                                  {"level": 16, "within_level_cap": False}, {"item": "Moon Stone"}]}


_BALL = {4: {"name": "Pok\u00e9 Ball"}, 17: {"name": "Potion"}, 18: {"name": "Zinc"}, 19: {"name": "Z\u00ednc"}}


def _named(monkeypatch, check=lambda tool, args: None):
    """Every item tool as called: {tool: the item its rules check and the tool itself got}, nothing else run."""
    got = {}

    def play(tool, args, fn, **k):
        refusal = check(tool, args)
        got[tool] = refusal or (args.get("action") or args).get("ball", (args.get("action") or args).get("item"))
        return {"reason": refusal} if refusal else {}
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, NS(_item_table=lambda: _BALL)))
    monkeypatch.setattr(mcp_server, "_play", play)
    monkeypatch.setattr(mcp_server, "_party_mons", lambda: TEAM)
    return got


def _call_all(name):
    for f in (mcp_server.buy, mcp_server.sell, mcp_server.use_item, mcp_server.use_repel, mcp_server.catch):
        f(name)
    mcp_server.give_item(0, name)
    mcp_server.battle_turn({"item": name, "target": 0})


@pytest.mark.parametrize("typed, want", [
    ("poke ball", "Pok\u00e9 Ball"), ("  POKE   ball ", "Pok\u00e9 Ball"), ("Poke\u0301 Ball", "Pok\u00e9 Ball"),
    ("zinc", "Zinc"), ("Z\u00cdNC", "Z\u00ednc"), ("z\u00efnc", "z\u00efnc"),      # two differ by accent only: never guessed
    ("4", "4"), ("pokeball", "pokeball"), ("", "")])                         # a number is no name, nor is a near miss
def test_every_item_tool_gets_the_same_name(monkeypatch, typed, want):
    got = _named(monkeypatch)
    _call_all(typed)
    assert got == dict.fromkeys(("buy", "sell", "use_item", "use_repel", "catch", "give_item", "battle_turn"), want)


def test_doubles_orders_name_their_items_and_the_callers_action_is_untouched(monkeypatch):
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, NS(_item_table=lambda: _BALL)))
    monkeypatch.setattr(mcp_server, "_party_mons", lambda: TEAM)
    act = {"orders": [{"pos": "left", "item": "poke ball"}, {"pos": "right", "item": 4}]}
    assert [o["item"] for o in mcp_server._battle_names(act)[0]["orders"]] == ["Pok\u00e9 Ball", 4]
    assert act["orders"][0]["item"] == "poke ball"


@pytest.mark.parametrize("banned", ["Pok\u00e9 Ball", "Poke Ball"])
def test_a_ban_holds_however_the_item_is_typed(monkeypatch, env, banned):
    eng = make_engine(env, banned_items=[banned])
    got = _named(monkeypatch, lambda tool, args: eng.check(tool, args, est(party=[])) if tool in ("buy", "catch") else None)
    for typed in ("poke ball", " POK\u00c9 BALL"):
        mcp_server.buy(typed)
        mcp_server.catch(typed)
        assert all("banned" in str(got[t]) for t in ("buy", "catch")), got


def test_a_lifted_or_unread_cap_never_marks_an_evolution(monkeypatch):
    def packet(eng, read=lambda c, p: NS(badges=None)):
        monkeypatch.setitem(mcp_server._ctx, "recorder", NS(engine=eng))
        monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (None, None, None))
        monkeypatch.setattr(mcp_server, "read_state", read)
        up = {"level_cap": None, "evolutions": [{"level": 16}]}
        assert mcp_server._with_level_cap({"packet": {"upcoming": up}, "status": "x"})["status"] == "x"
        return up

    def boom(*a):
        raise OSError("bridge down")
    eng = NS(state_cap=lambda st: None, rules=NS(level_cap_enabled=True), segments=[{"cap": 9}], bosses=[],
             ledger=NS(badges=0, trainer_begun=[]))
    for up in (packet(eng), packet(eng, boom)):
        assert up == {"level_cap": None, "unknown": ["level_cap"], "evolutions": [{"level": 16}]}
    assert packet(None) == {"level_cap": None, "evolutions": [{"level": 16}]}
    for out in (None, "x", {"packet": None}, {"packet": {"options": []}}):
        assert mcp_server._with_level_cap(out) is out
