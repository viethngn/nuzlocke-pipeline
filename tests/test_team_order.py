"""Note 418: while the in-battle party menu is open the game holds gPlayerParty in battle order (active first). Every
slot a tool takes or reports is team order; only the menu cursor follows the on-screen (battle) order."""
from types import SimpleNamespace as NS

import pytest

import pipeline.state.reader as reader
from pipeline import mcp_server
from pipeline.battle.actor import BattleActor
from pipeline.rom.profile import Symbol
from pipeline.state.reader import BATTLE_FLAG, read_state, team_order
from tests.helpers import fake_battle as fb
from tests.helpers.fake_battle import FakeBattle, act, bmon, move_menu, text
from tests.helpers.mon_builder import build_party_mon
from tests.test_actor import OVER, tables
from tests.test_battle_flag import BATTLE, OVER as FIELD, fake, flag_profile
from tests.test_run_recorder import events, make


@pytest.fixture(autouse=True)
def _fresh_team_cache():
    reader._team.clear()
    yield
    reader._team.clear()


NAMES = ["ODYSSEUS", "PENELOPE", "TELEMACHUS", "LOTOS", "CALYPSO", "CIRCE"]
PERS = [0xA0000000 + i for i in range(6)]
CALYPSO, CIRCE = PERS[4], PERS[5]


def team():
    """Team order; the lead (Odysseus) has fainted, Calypso is hurt."""
    return [dict(nickname=n, species=300 + i, moves=(33, 0, 0, 0), pp=(35, 0, 0, 0),
                 hp=0 if i == 0 else (10 if i == 4 else 20), max_hp=20, level=5, personality=PERS[i])
            for i, n in enumerate(NAMES)]


def battle_order(t):
    """What the open menu holds: the same dicts, Circe's row (4) before Calypso's (5)."""
    return [t[0], t[1], t[2], t[3], t[5], t[4]]


# -- team_order --------------------------------------------------------------------------------------------------------
def m(p, sp=1):
    return NS(personality=p, species=sp)


def test_team_order_puts_a_battle_order_read_back_and_keeps_the_cache_while_the_menu_is_open():
    t = [m(1), m(2), m(3)]
    assert team_order(t, False) is t
    out = team_order([t[2], t[0], t[1]], True)
    assert [x.personality for x in out] == [1, 2, 3]
    assert reader._team == [(1, 1), (2, 1), (3, 1)]          # a menu read never overwrites the cache


@pytest.mark.parametrize("cache, read", [
    ([], [m(2), m(1)]),                                       # no read outside the menu yet
    ([m(1), m(2)], [m(2), None]),                             # an unreadable slot
    ([m(1), m(2)], [m(2), m(3)]),                             # other Pokemon
    ([m(1), m(2)], [m(2), m(1), m(3)]),                       # one more
])
def test_team_order_is_unknown_when_the_menu_party_cannot_be_mapped(cache, read):
    if cache:
        team_order(cache, False)
    assert team_order(read, True) is None           # ambiguous: never a silent guess


def test_ninjask_and_shedinja_sharing_a_personality_are_told_apart_by_species():
    ninjask, other, shedinja = m(7, 291), m(8, 3), m(7, 292)
    team_order([ninjask, other, shedinja], False)
    assert team_order([shedinja, other, ninjask], True) == [ninjask, other, shedinja]
    assert team_order([ninjask, shedinja, other], True) == [ninjask, other, shedinja]


# -- D-282: what enters the cache, and what a battle read may replace -------------------------------------------------------
def pers(mons):
    return [x.personality for x in mons]


def test_an_unreadable_slot_never_enters_the_cache_and_a_later_menu_read_is_unknown_without_raising():
    a, b = m(1), m(2)
    assert team_order([a, None], False) == [a, None]          # returned as read, not cached
    assert reader._team == []
    assert team_order([b, a], True) is None                    # was a TypeError sorting None against ints


def test_read_state_reports_party_order_menu_after_an_unreadable_read_outside_the_menu():
    t, p = team(), flag_profile()
    reader.team_order([m(PERS[0]), None], False)               # an unreadable party outside the menu
    st = read_state(fake(count=6, party=party_bytes(battle_order(t))), p)
    assert (st.screen, st.party_order) == ("party_menu", "menu")


def test_in_battle_a_closed_menu_read_in_battle_order_keeps_the_cached_team_order():
    t = [m(1), m(2), m(3)]
    team_order(t, False, battle=True)                          # empty cache: filled
    assert reader._team == [(1, 1), (2, 1), (3, 1)]
    team_order([t[2], t[0], t[1]], False, battle=True)         # the menu-opening frames: closed but already battle order
    assert reader._team == [(1, 1), (2, 1), (3, 1)]
    assert pers(team_order([t[1], t[2], t[0]], True, battle=True)) == [1, 2, 3]    # the open menu still maps back


def test_read_state_in_battle_keeps_the_team_order_across_a_closed_read_in_battle_order():
    t, p = team(), flag_profile()
    read_state(fake(cb2=BATTLE, count=6, party=party_bytes(t)), p)
    read_state(fake(cb2=BATTLE, count=6, party=party_bytes(battle_order(t))), p)     # menu frames, menu not yet open
    st = read_state(fake(count=6, party=party_bytes(battle_order(t))), p)
    assert st.party_order == "team"
    assert [x.personality for x in st.party] == PERS


def test_in_battle_a_new_set_of_pokemon_replaces_the_cache():
    a, b, c = m(1), m(2), m(3)
    team_order([a, b], False, battle=True)
    team_order([a, b, c], False, battle=True)                  # a catch
    assert reader._team == [(1, 1), (2, 1), (3, 1)]
    assert pers(team_order([c, a, b], True, battle=True)) == [1, 2, 3]
    team_order([a, c], False, battle=True)                     # a faint buried / released: still another set
    assert reader._team == [(1, 1), (3, 1)]


def test_outside_a_battle_a_reorder_replaces_the_cache():
    a, b = m(1), m(2)
    team_order([a, b], False)
    team_order([b, a], False)                                  # party_order tool
    assert reader._team == [(2, 1), (1, 1)]
    team_order([a, b], False, battle=False)
    assert reader._team == [(1, 1), (2, 1)]


def test_read_state_outside_a_battle_follows_a_reorder():
    t, p = team(), flag_profile()
    read_state(fake(cb2=FIELD, flag=0, count=6, party=party_bytes(t)), p)
    reordered = [t[1], t[0]] + t[2:]
    read_state(fake(cb2=FIELD, flag=0, count=6, party=party_bytes(reordered)), p)
    assert reader._team == [(d["personality"], d["species"]) for d in reordered]


# -- read_state ----------------------------------------------------------------------------------------------------------
def party_bytes(order):
    return b"".join(build_party_mon(personality=d["personality"], species=d["species"], nickname=d["nickname"],
                                    hp=d["hp"]) for d in order)


def test_read_state_reorders_the_menus_battle_order_to_team_order_and_renumbers_slots():
    t = team()
    p = flag_profile()
    out = read_state(fake(cb2=BATTLE, count=6, party=party_bytes(t)), p)            # action menu: team order
    assert [(x.personality, x.slot) for x in out.party] == [(q, i) for i, q in enumerate(PERS)]
    st = read_state(fake(count=6, party=party_bytes(battle_order(t))), p)           # the party menu is open
    assert st.screen == "party_menu"
    assert [(x.personality, x.slot) for x in st.party] == [(q, i) for i, q in enumerate(PERS)]
    assert st.party[4].personality == CALYPSO


def test_no_party_change_from_a_menu_open_and_close(tmp_path):
    t, p = team(), flag_profile()
    states = [read_state(fake(cb2=BATTLE, count=6, party=party_bytes(t)), p),
              read_state(fake(count=6, party=party_bytes(battle_order(t))), p),
              read_state(fake(cb2=BATTLE, count=6, party=party_bytes(t)), p)]
    rec, d = make(tmp_path / "a", states[:2])
    rec.around("choose", {"option": 0}, lambda: {"status": "done", "reason": "x"})       # menu opens
    rec2, d2 = make(tmp_path / "b", states[1:])
    rec2.around("choose", {"option": 0}, lambda: {"status": "done", "reason": "x"})      # menu closes
    assert "party_change" not in [e["type"] for e in events(d) + events(d2)]
    # control: the raw battle-order read would have been one
    raw = read_state(fake(count=6, party=party_bytes(battle_order(t))), flag_profile(with_sym=False))
    rec3, d3 = make(tmp_path / "c", [states[0], raw])
    rec3.around("choose", {"option": 0}, lambda: {"status": "done", "reason": "x"})
    assert "party_change" in [e["type"] for e in events(d3)]


# -- the actor: switch and item target on the live scenario ------------------------------------------------------------
KNOWN = ("over", "battle", "bag", "party")
FLAG = fb.GMAIN + 0x439


def flagged(f: FakeBattle, **kw):
    """The fake battle with gMain.inBattle discovered and set (we are in a battle throughout)."""
    p = fb.make_profile(KNOWN, party_menu=True, **kw)
    p.symbols[BATTLE_FLAG] = Symbol(FLAG, 1, ["t"], mask=0x02)
    mem = f._mem

    def with_flag():
        out = mem()
        g = bytearray(out[fb.GMAIN])
        g[0x439] = 0x02
        out[fb.GMAIN] = bytes(g)
        return out
    f._mem = with_flag
    return BattleActor(f, p, tables(), reader=f.reader)


def switch_nodes(t):
    def pick(f):
        return "sub" if f.vals["pcur"] in range(6) else "bad"

    def go(f):
        return "go_ca" if f.vals["pcur"] == 5 else "go_wrong"          # row 5 holds Calypso on screen
    return {"act": act(lambda f: {0: "move"}.get(f.vals["act"]), text="What will\nODYSSEUS do?"),
            "move": move_menu(lambda f: "t1", nmoves=2),
            "t1": text("ODYSSEUS used Ember!", "t2"), "t2": text("ODYSSEUS fainted!", "pm"),
            "pm": {"cb2": "party", "text": "Choose a POKéMON.", "party": battle_order(t),
                   "cursor": {"name": "pcur", "kind": "ring", "ring": [0, 1, 2, 3, 4, 5, 7]}, "on": {"A": pick}},
            "sub": {"cb2": "party", "sub": [16, 0, 7], "text": "", "set": {"scur": 0},
                    "cursor": {"name": "scur", "kind": "list", "max": 2}, "on": {"A": go}},
            "go_ca": dict(text("Go! CALYPSO!", "act2", active=CALYPSO), party=t),
            "go_wrong": dict(text("Go! CIRCE!", "act2", active=CIRCE), party=t),
            "act2": act(None, on={"A": None}), "bad": {"cb2": "party", "text": "", "on": {}}, "over": OVER}


@pytest.mark.parametrize("prior_read", [True, False], ids=["read_before", "no_read_before"])
def test_switch_4_at_the_battle_order_menu_sends_calypso_and_choose_switch_lists_team_order(prior_read):
    t = team()
    f = FakeBattle(switch_nodes(t), "act", party=t, player=bmon(hp=20, personality=PERS[0], name="Odysseus"),
                   vals={"act": 0})
    a = flagged(f)
    if prior_read:
        a._party()                 # live, the recorder's read_state before the call reads the party outside the menu
    assert prior_read or reader._team == []      # no_read_before: only the call's own read can set the team order
    r1 = a.battle_turn({"move": 0})
    assert r1["reason"] == "choose_switch", r1
    assert [(x["slot"], x["nickname"]) for x in r1["party"]] == list(enumerate(NAMES))      # team order
    assert all("order" not in x for x in r1["party"])
    f.vals["pcur"] = 0
    n = len(f.keys())
    r2 = a.battle_turn({"switch": 4})
    assert (r2["status"], r2["reason"]) == ("done", "turn"), r2
    assert r2["switched_in"]["personality"] == CALYPSO and "go_ca" in f.visited and "go_wrong" not in f.visited
    assert f.keys()[n:n + 6] == ["Down"] * 5 + ["A"]          # the cursor went to Calypso's on-screen row (5)


def item_nodes(t):
    def heal(f):
        if f.vals["pcur"] != 5:                              # Calypso's row while the menu shows battle order
            return "bad"
        t[4]["hp"] = 20
        f.items[1] = (28, 2)
        return "used"
    return {"act": act(lambda f: "bag" if f.vals["act"] == 1 else None, text="What will\nLOTOS do?"),
            "bag": {"cb2": "bag", "cursor": [{"name": "pocket", "kind": "hlist", "max": 4},
                                             {"name": "icur", "kind": "list", "max": 1}],
                    "on": {"A": lambda f: "bagsub" if f.vals["pocket"] == 0 else None, "B": "act"}},
            "bagsub": {"cb2": "bag", "vartext": "POTION is\nselected.", "on": {"A": "pm", "B": "bag"}},
            "pm": {"cb2": "party", "text": "", "party": battle_order(t),
                   "cursor": {"name": "pcur", "kind": "ring", "ring": [0, 1, 2, 3, 4, 5, 7]}, "on": {"A": heal}},
            "used": dict(text("You used\nPOTION!", "hp"), party=t), "hp": text("CALYPSO's HP was\nrestored.", "foe"),
            "foe": text("Wild Wurmple used\nTackle!", "act2"), "act2": act(None, on={"A": None}),
            "bad": {"cb2": "party", "text": "", "on": {}}, "over": OVER}


def test_item_target_4_heals_calypso_the_same_pokemon_switch_4_sends():
    t = team()
    f = FakeBattle(item_nodes(t), "act", party=t, player=bmon(personality=PERS[3], name="Lotos"),
                   items=[(121, 1), (28, 3)])
    a = flagged(f, bag=True, items=True)
    r = a.battle_turn({"item": "Potion", "target": 4})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert r["item_event"]["personality"] == CALYPSO and t[4]["hp"] == 20 and "bad" not in f.visited


# -- the team order unknown: never a silent guess (empty cache with the menu open) -------------------------------------
def test_read_state_party_order_is_team_normally_and_menu_when_it_cannot_be_put_back():
    t, p = team(), flag_profile()
    menu = fake(count=6, party=party_bytes(battle_order(t)))
    st = read_state(menu, p)                                                         # no read outside the menu yet
    assert (st.screen, st.party_order) == ("party_menu", "menu")
    assert [x.nickname for x in st.party] == [d["nickname"] for d in battle_order(t)]   # the menu's order, as read
    assert read_state(fake(cb2=BATTLE, count=6, party=party_bytes(t)), p).party_order == "team"   # menu closed
    assert read_state(fake(count=6, party=party_bytes(battle_order(t))), p).party_order == "team"  # mapped back


@pytest.fixture
def menu_open(monkeypatch):
    """The in-battle party menu open on battle order with nothing cached: the actor at that menu, the MCP reading the
    same battle-order party through the real read_state."""
    t = team()
    f = FakeBattle(switch_nodes(t), "pm", party=battle_order(t), player=bmon(hp=0, personality=PERS[0], name="Odysseus"),
                   vals={"act": 0, "pcur": 0})
    a = flagged(f)
    client, prof = fake(count=6, party=party_bytes(battle_order(t))), flag_profile()
    monkeypatch.setattr(mcp_server, "_play", lambda tool, args, fn: fn())
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (client, prof, NS(battle_turn=a.battle_turn)))
    return f, a


def test_choose_switch_rows_say_order_menu_when_the_team_order_is_unknown(menu_open):
    f, a = menu_open
    rows = a._party_list()
    assert [(x["slot"], x["nickname"]) for x in rows] == [(i, d["nickname"]) for i, d in enumerate(battle_order(team()))]
    assert all(x["order"] == "menu" for x in rows)


@pytest.mark.parametrize("action", [{"switch": 4}, {"item": "Potion", "target": 4}, {"switch": "4"},
                                    {"item": "Potion", "target": "4"}],
                         ids=["switch", "item_target", "switch_text", "item_target_text"])
def test_a_slot_number_is_refused_when_the_team_order_is_unknown(menu_open, action):
    f, _ = menu_open
    r = mcp_server.battle_turn(action)
    assert (r["status"], r["reason"]) == ("failed", "slot_order_unknown"), r
    assert "nickname" in r["hint"] and f.presses == []


def test_by_nickname_the_switch_still_sends_the_named_pokemon_when_the_team_order_is_unknown(menu_open):
    f, _ = menu_open
    r = mcp_server.battle_turn({"switch": "calypso"})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert r["switched_in"]["personality"] == CALYPSO and "go_ca" in f.visited and "go_wrong" not in f.visited
    assert f.keys()[:6] == ["Down"] * 5 + ["A"]               # Calypso's on-screen row (5)


@pytest.mark.parametrize("order", [{"pos": "right", "switch": 4}, {"pos": "left", "item": "Potion", "target": 4},
                                   {"pos": "right", "switch": "4"}], ids=["switch", "item_target", "switch_text"])
def test_doubles_slot_numbers_are_refused_when_the_team_order_is_unknown(menu_open, monkeypatch, order):
    f, _ = menu_open
    seen = []
    c, p, _ = mcp_server._get_ctx()
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (c, p, NS(battle_turn=lambda act: seen.append(act) or {})))
    r = mcp_server.battle_turn({"orders": [{"pos": "left", "move": 1, "target": "foe_right"}, order]})
    assert (r["status"], r["reason"]) == ("failed", "slot_order_unknown") and seen == [], r
    mcp_server.battle_turn({"orders": [{"pos": "left", "move": 1, "target": "foe_right"}]})   # no slot: goes on
    assert seen == [{"orders": [{"pos": "left", "move": 1, "target": "foe_right"}]}]


def test_the_order_guard_as_text_lets_a_digit_nickname_go_and_stops_an_unread_party(menu_open, monkeypatch):
    seen = []
    c, p, _ = mcp_server._get_ctx()
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (c, p, NS(battle_turn=lambda act: seen.append(act) or {})))
    monkeypatch.setattr(mcp_server, "_party_mons", lambda: [NS(nickname="Ajax"), NS(nickname="0")])
    mcp_server.battle_turn({"switch": "0"})
    assert seen == [{"switch": 1}]
    monkeypatch.setattr(mcp_server, "_party_mons", lambda: None)
    assert mcp_server.battle_turn({"switch": "0"})["status"] == "failed" and len(seen) == 1


def test_a_slot_number_goes_through_when_the_team_order_is_known(menu_open, monkeypatch):
    seen = []
    c, p, _ = mcp_server._get_ctx()
    read_state(fake(cb2=BATTLE, count=6, party=party_bytes(team())), p)            # a read outside the menu
    monkeypatch.setattr(mcp_server, "_get_ctx", lambda: (c, p, NS(battle_turn=lambda act: seen.append(act) or {})))
    assert mcp_server._party_order() == "team"
    mcp_server.battle_turn({"switch": 4})
    mcp_server.battle_turn({"orders": [{"pos": "right", "switch": 4}]})
    assert seen == [{"switch": 4}, {"orders": [{"pos": "right", "switch": 4}]}]
