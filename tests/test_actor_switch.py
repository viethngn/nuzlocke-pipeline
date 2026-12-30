"""battle_turn({"switch": n}) in a battle: the party menu is driven by its cursor and the submenu entry's text."""
import struct
from types import SimpleNamespace as NS

import pytest

from pipeline.rom.profile import Symbol
from tests.helpers.fake_battle import LAY, act, bmon, move_menu, text
from tests.test_actor import OVER, PARTY4, mk, simple_turn

KNOWN = ("over", "battle", "party")
HOT = 0x11111111          # PARTY4[0]: the mon on the field when it is alive


def pm_nodes(sub=(16, 0, 7), ring=(0, 1, 2, 7), stuck=False):
    """The party list -> the slot's submenu -> "Go!" text -> the action menu."""
    sub = list(sub)

    def pick(f):
        return "sub" if f.vals["pcur"] in (0, 1, 2) else "bad"

    def entry(f):
        return {15: "go", 16: "go", 7: "pm"}.get(sub[f.vals["scur"]], "bad")

    cur = {"name": "pcur", "kind": "list", "min": 0, "max": 0} if stuck else \
        {"name": "pcur", "kind": "ring", "ring": list(ring)}
    return {"pm": {"cb2": "party", "text": "Choose a POKéMON.", "cursor": cur, "on": {"A": pick}},
            "sub": {"cb2": "party", "sub": sub, "text": "", "set": {"scur": 0},
                    "cursor": {"name": "scur", "kind": "list", "max": len(sub) - 1}, "on": {"A": entry}},
            "go": text("Go! BENCHED!", "act2", active=0x33333333), "act2": act(None, on={"A": None}),
            "bad": {"cb2": "party", "text": "", "on": {}}, "over": OVER}


def run(nodes, switch=2, start="pm", party=PARTY4, **kw):
    f, a = mk(nodes, start, known=KNOWN, party_menu=True, party=party, **kw)
    return f, a, a.battle_turn({"switch": switch})


def test_party_menu_picks_the_slot_by_cursor_and_sends_it_out():
    f, a, r = run(pm_nodes(), player=bmon(hp=0, personality=HOT))
    assert r["status"] == "done" and r["reason"] == "turn", r
    assert f.keys() == ["Down", "Down", "A", "A", "A"] and not f.unexpected
    assert f.vals["pcur"] == 2 and f.cur == "act2"


def test_submenu_entry_is_chosen_by_its_text():
    f, a, r = run(pm_nodes(sub=(0, 16, 7)), player=bmon(hp=0, personality=HOT))
    assert r["status"] == "done", r
    assert f.keys() == ["Down", "Down", "A", "Down", "A", "A"] and not f.unexpected   # SEND OUT is entry 1


def test_dead_or_missing_slot_refused_before_any_press():
    for slot in (1, 3, 5, 0, 9):                     # the open menu lists the active one (HOT) first
        f, a, r = run(pm_nodes(), switch=slot, player=bmon(personality=HOT))
        assert r["status"] == "failed" and r["reason"] == "illegal_action", (slot, r)
        assert f.presses == [], slot


def test_active_pokemon_refused_before_any_press():
    party = [PARTY4[1], dict(PARTY4[0], hp=18), PARTY4[2]]       # the living mon on the field is slot 1
    f, a, r = run(pm_nodes(), switch=1, party=party, player=bmon(personality=HOT))
    assert r["status"] == "failed" and r["reason"] == "illegal_action" and f.presses == []


def test_a_pokemon_sharing_the_actives_personality_is_refused_honestly():
    """Shedinja beside its Ninjask: same personality, other species; refused before any press, with the true reason."""
    party = [dict(PARTY4[0]), dict(PARTY4[1], hp=15, species=292, personality=HOT), PARTY4[2]]
    f, a = mk(simple_turn(), known=KNOWN, party=party, player=bmon(255, personality=HOT), party_menu=True)
    st = a._battle_state()
    r = a._check_switch(1, (st.player.personality, st.player.species_id))
    assert r[0] == "illegal_action" and "shares its personality" in r[1], r
    assert "already on the field" in a._check_switch(0, (st.player.personality, st.player.species_id))[1]
    assert "shares its personality" in a._check_switch(1, HOT)[1]       # species unread (the party menu path)


def test_cursor_that_does_not_move_stops_before_a():
    f, a, r = run(pm_nodes(stuck=True), player=bmon(hp=0, personality=HOT))
    assert r["status"] == "failed" and r["reason"] == "menu_desync", r
    assert "A" not in f.keys()


def test_submenu_without_a_switch_entry_presses_nothing_more():
    f, a, r = run(pm_nodes(sub=(0, 7)), player=bmon(hp=0, personality=HOT))
    assert r["status"] == "failed" and r["reason"] == "illegal_action", r
    assert f.keys() == ["Down", "Down", "A"] and not f.unexpected


def test_unknown_submenu_stops_and_presses_nothing():
    nodes = pm_nodes()
    nodes["sub"]["sub"] = [9, 9, 9]                                # ids that decode to no known entry
    f, a, r = run(nodes, player=bmon(hp=0, personality=HOT))
    assert r["status"] == "failed" and f.keys() == ["Down", "Down", "A"]


def test_voluntary_switch_from_the_action_menu():
    n = pm_nodes()
    n["act"] = act(lambda f: {2: "pm"}.get(f.vals["act"]), text="What will\nHOTWINGS do?")
    f, a, r = run(n, start="act", player=bmon(personality=HOT), vals={"act": 0})
    assert r["status"] == "done" and r["reason"] == "turn", r
    assert f.keys() == ["Down", "A", "Down", "Down", "A", "A", "A"] and not f.unexpected


def test_switch_without_party_menu_discovery_presses_nothing():
    f, a = mk(pm_nodes(), "pm", known=("over", "battle", "party"), party=PARTY4)   # profile lacks the party symbols
    r = a.battle_turn({"switch": 2})
    assert r["status"] == "failed" and r["reason"] == "not_discovered" and f.presses == []


def test_trapped_mon_gets_one_a_on_the_refusal_text_and_a_clear_failure():
    n = pm_nodes()
    n["sub"]["on"]["A"] = lambda f: "trap"
    n["trap"] = {"cb2": "party", "text": "", "vartext": "Pebble can't be switched out!", "on": {"A": "act2"}}
    f, a, r = run(n, player=bmon(hp=0, personality=HOT))
    assert r["status"] == "failed" and r["reason"] == "trapped", r
    assert f.keys() == ["Down", "Down", "A", "A", "A"] and "B" not in f.keys() and not f.unexpected
    assert f.cur == "act2"


def test_trapped_refusal_closes_the_party_menu_and_reports_the_battle_truthfully():
    """Notes 627/637: after "can't be switched out!" the game drops back to the party list; the tool closes it itself."""
    n = pm_nodes()
    n["sub"]["on"]["A"] = lambda f: "trap"
    n["trap"] = {"cb2": "party", "text": "", "vartext": "Pebble can't be switched out!", "on": {"A": "pm_back"}}
    n["pm_back"] = {"cb2": "party", "text": "Choose a POKéMON.", "on": {"B": "act"}}      # the list again, menu open
    n["act"] = act(None, text="What will\nHOTWINGS do?")
    f, a, r = run(n, player=bmon(hp=0, personality=HOT))
    assert r["status"] == "failed" and r["reason"] == "trapped", r
    assert f.cur == "act" and f.keys()[-1] == "B", (f.cur, f.keys())            # B pressed until the action menu is back
    assert r["state_summary"]["mode"] == "battle" and r["state_summary"]["phase"] == "action_menu", r
    assert "press_buttons B" not in r["hint"] and "still open" not in r["hint"], r["hint"]


def test_trapped_refusal_waits_out_the_party_menu_fade_and_presses_one_b():
    """The party menu fades out for a while after the B that closed it and still reads party_menu: a second B would land
    on the action menu (in doubles it cancels the partner's chosen action)."""
    n = pm_nodes()
    n["sub"]["on"]["A"] = lambda f: "trap"
    n["trap"] = {"cb2": "party", "text": "", "vartext": "Pebble can't be switched out!", "on": {"A": "pm_back"}}
    n["pm_back"] = {"cb2": "party", "text": "Choose a POKéMON.", "on": {"B": "fade"}}
    n["fade"] = {"cb2": "party", "text": "", "auto": (60, "act"), "on": {"B": "act"}}      # a 2nd B would reach the action menu
    n["act"] = act(None, text="What will\nHOTWINGS do?")
    f, a, r = run(n, player=bmon(hp=0, personality=HOT))
    assert r["status"] == "failed" and r["reason"] == "trapped", r
    assert f.keys().count("B") == 1 and f.cur == "act", (f.cur, f.keys())
    assert r["state_summary"]["mode"] == "battle" and r["state_summary"]["phase"] == "action_menu", r


def test_trapped_refusal_waits_for_the_action_menu_after_the_null_screen_fade():
    """Live (D-567 check, Shadow Tag and Wrap): after the B the screen reads mode None / phase None for a moment before
    the action menu; ending the wait there left battle_turn refused not_my_turn (screen: None/None)."""
    n = pm_nodes()
    n["sub"]["on"]["A"] = lambda f: "trap"
    n["trap"] = {"cb2": "party", "text": "", "vartext": "Pebble can't be switched out!", "on": {"A": "pm_back"}}
    n["pm_back"] = {"cb2": "party", "text": "Choose a POKéMON.", "on": {"B": "null"}}
    n["null"] = {"cb2": "mystery", "text": "", "auto": (40, "act"), "on": {"B": "act"}}      # neither party menu nor battle
    n["act"] = act(None, text="What will\nHOTWINGS do?")
    f, a, r = run(n, player=bmon(hp=0, personality=HOT))
    assert r["status"] == "failed" and r["reason"] == "trapped", r
    assert f.keys().count("B") == 1, f.keys()
    assert r["state_summary"]["mode"] == "battle" and r["state_summary"]["phase"] == "action_menu", r


def test_refusal_text_after_the_menu_closed_is_not_a_success():
    n = pm_nodes()
    n["sub"]["on"]["A"] = lambda f: "late"
    n["late"] = {"text": "Pebble can't be switched out!", "on": {"A": "act2"}}     # battle screen, battler unchanged
    f, a, r = run(n, player=bmon(hp=0, personality=HOT))
    assert r["status"] == "failed" and r["reason"] == "trapped", r
    assert f.keys() == ["Down", "Down", "A", "A", "A"] and f.cur == "act2"


def test_menu_closed_without_the_battler_changing_is_not_a_success_and_presses_nothing():
    n = pm_nodes()
    n["go"] = {"text": "Something else entirely", "on": {}}             # no refusal text, no new battler
    f, a, r = run(n, player=bmon(hp=0, personality=HOT))
    assert r["status"] == "failed" and r["reason"] == "switch_unconfirmed", r
    assert f.keys() == ["Down", "Down", "A", "A"] and not f.unexpected


def test_a_slow_send_out_is_waited_for_and_an_idle_menu_without_change_stops_early():
    n = pm_nodes()
    n["go"] = {"text": "Go! BENCHED!", "auto": (900, "act2b"), "on": {}}      # 900 frames of text before the battler
    n["act2b"] = act(None, on={"A": None}, active=0x33333333)
    f, a, r = run(n, player=bmon(hp=0, personality=HOT))
    assert r["status"] == "done", r
    n = pm_nodes()
    n["go"] = act(None, on={"A": None})                                         # the action menu, same battler
    f, a, r = run(n, player=bmon(hp=0, personality=HOT))
    assert r["reason"] == "switch_unconfirmed" and f.keys() == ["Down", "Down", "A", "A"]


def test_nothing_is_pressed_after_the_refusal_a():
    n = pm_nodes()
    n["sub"]["on"]["A"] = lambda f: "trap"
    n["trap"] = {"cb2": "party", "text": "", "vartext": "Pebble can't be switched out!", "on": {"A": "next"}}
    n["next"] = {"text": "Some page nobody knows", "on": {"A": "act2"}}
    f, a, r = run(n, player=bmon(hp=0, personality=HOT))
    assert r["reason"] == "trapped" and f.keys().count("A") == 3 and f.cur == "next"


def test_switch_reports_who_went_in_and_the_menu_party_on_choose_switch_and_refusals():
    f, a, r = run(pm_nodes(), player=bmon(hp=0, personality=HOT))
    assert r["switched_in"]["nickname"] == "BENCHED" and r["switched_in"]["personality"] == 0x33333333
    f, a, r = run(pm_nodes(), switch=1)                                    # fainted: refused, with the party listed
    assert r["reason"] == "illegal_action" and [p["nickname"] for p in r["party"]] == ["HOTWINGS", "SIDEKICK", "BENCHED"]
    assert r["party"][1] == {"slot": 1, "nickname": "SIDEKICK", "species": "Sp256", "hp": "0/20"}
    f, a = mk({"pm": {"cb2": "party", "text": "", "on": {}}, "over": OVER}, "pm", known=KNOWN, party_menu=True, party=PARTY4)
    r = a._on_other(a._begin({}), a._screen())
    assert r["reason"] == "choose_switch" and len(r["party"]) == 3


def test_the_slot_must_still_hold_the_chosen_pokemon_when_the_cursor_gets_there():
    """The party order changes under the agent (battle order): nothing is pressed on a slot that no longer holds it."""
    f, a = mk(pm_nodes(), "pm", known=KNOWN, party_menu=True, party=PARTY4, player=bmon(hp=0, personality=HOT))
    real, calls = a._party, []

    def shifting(**kw):
        calls.append(1)
        p = real(**kw)
        return p if len(calls) <= 4 else [p[0], p[2], p[1]]          # swapped after the plan was made
    a._party = shifting
    r = a.battle_turn({"switch": 2})
    assert r["status"] == "failed" and r["reason"] == "menu_desync", r
    assert "A" not in f.keys()


def test_turn_counts_once_when_it_ends_through_a_faint_and_a_forced_switch():
    n = pm_nodes()
    n["act"] = act(lambda f: {0: "move"}.get(f.vals["act"]))
    n["move"] = move_menu(lambda f: "t1", nmoves=2)
    n["t1"] = text("HOTWINGS used Ember!", "t2")
    n["t2"] = text("HOTWINGS fainted!", "pm")
    f, a = mk(n, "act", known=KNOWN, party_menu=True, party=PARTY4, player=bmon(personality=HOT), vals={"act": 0})
    r1 = a.battle_turn({"move": 0})
    assert r1["reason"] == "choose_switch", r1
    f.vals["pcur"] = 0
    r2 = a.battle_turn({"switch": 2})
    assert r2["status"] == "done" and r2["reason"] == "turn", r2
    assert a.conditions.turn == 2
    a.battle_turn({"advance": True})              # an advance on the same menu is not a turn
    assert a.conditions.turn == 2


def _voluntary(n):
    n["act"] = act(lambda f: {2: "pm"}.get(f.vals["act"]), text="What will\nHOTWINGS do?")
    return mk(n, "act", known=KNOWN, party_menu=True, party=PARTY4, player=bmon(personality=HOT), vals={"act": 0})


def test_a_failed_voluntary_switch_opens_no_turn():
    """Trapped, or a desync before the confirming A: no turn was spent, so an advance at the menu counts none."""
    n = pm_nodes()
    n["sub"]["on"]["A"] = lambda f: "trap"
    n["trap"] = {"cb2": "party", "text": "", "vartext": "Pebble can't be switched out!", "on": {"A": "act"}}
    f, a = _voluntary(n)
    assert a.battle_turn({"switch": 2})["reason"] == "trapped" and f.cur == "act"
    a.battle_turn({"advance": True})
    assert a.conditions.turn == 1
    f, a = _voluntary(pm_nodes(stuck=True))
    assert a.battle_turn({"switch": 2})["reason"] == "menu_desync"
    f.cur = "act"
    a.battle_turn({"advance": True})
    assert a.conditions.turn == 1


def test_a_voluntary_switch_ends_its_turn_once_and_an_unconfirmed_one_counts_as_spent():
    f, a = _voluntary(pm_nodes())
    assert a.battle_turn({"switch": 2})["reason"] == "turn" and a.conditions.turn == 2
    a.battle_turn({"advance": True})
    assert a.conditions.turn == 2
    n = pm_nodes()
    n["go"] = act(None, on={"A": None})                                    # the action menu, same battler
    f, a = _voluntary(n)
    assert a.battle_turn({"switch": 2})["reason"] == "switch_unconfirmed"
    a.battle_turn({"advance": True})                                       # A was pressed: fail toward a spent turn
    assert a.conditions.turn == 2


# -- Task 9: the pick split from the confirmation (singles presses pinned) ----------------------
def test_open_submenu_at_call_start_keeps_its_presses():
    f, a, r = run(pm_nodes(), start="sub", player=bmon(hp=0, personality=HOT), vals={"pcur": 2})
    assert (r["status"], r["reason"]) == ("done", "turn"), r
    assert f.keys() == ["A", "A"] and not f.unexpected


def test_pick_switch_stops_when_menu_closes():
    f, a = mk(pm_nodes(), "pm", known=KNOWN, party_menu=True, party=PARTY4, player=bmon(hp=0, personality=HOT))
    call = a._begin({"type": "battle_turn", "switch": 2})
    assert a._pick_switch(call, 0x33333333) is None
    assert f.keys() == ["Down", "Down", "A", "A"] and f.cur == "go"     # the confirm half has not run
    assert a._confirm_switched(call, 0x33333333) is None and f.keys() == ["Down", "Down", "A", "A"]


def test_confirm_switched_watches_battler_2():
    ally = 0x33333333
    f, a = mk({"act2": act(None, on={"A": None}), "over": OVER}, "act2", known=KNOWN, party_menu=True,
              party=PARTY4, player=bmon(personality=HOT), ally=bmon(personality=ally), double=True)
    assert a._active_personality(2) == ally and a._active_personality() == HOT
    assert a._confirm_switched(a._begin({}), ally, battler=2) is None and f.presses == []
    r = a._confirm_switched(a._begin({}), ally)                       # battler 0 is not the ally: unconfirmed
    assert r["reason"] == "switch_unconfirmed" and f.presses == []


def test_refusal_texts_cover_doubles():
    from pipeline.battle.switch import REFUSAL_TEXTS
    assert "already in battle" in REFUSAL_TEXTS and "already been selected" in REFUSAL_TEXTS


def test_the_bench_tells_a_shedinja_from_the_ninjask_on_the_field():
    """Shedinja is born with Ninjask's personality: the field Pokemon is matched by personality and species; a
    battle species no party member has (Transform, a form change) falls back to the personality."""
    from types import SimpleNamespace as NS

    from pipeline.battle.actor import BattleActor
    a = BattleActor.__new__(BattleActor)
    ninjask, shedinja, other = (NS(hp=10, is_egg=False, personality=p, species=s) for p, s in
                                ((7, 291), (7, 292), (8, 3)))
    a._party = lambda: [other, ninjask, shedinja]
    a._dead = lambda party: set()
    assert [i for i, _ in a._bench((7, 291))] == [0, 2]
    assert [i for i, _ in a._bench((7, 132))] == [0]


# -- trapped ----------------------------------------------------------------------------------------------------------
ABILITIES = {66: "Blaze", 23: "Shadow Tag", 71: "Arena Trap", 42: "Magnet Pull", 256: "Neutralizing Gas", 0: ""}
# the game's own words: Emerald and Seaglass (1.9.3), Heart & Soul (1.15.2 src/battle_message.c:75), all (strings.c)
REFUSALS = ("WOBBUFFET's SHADOW TAG\nprevents switching!",
            "The opposing Wobbuffet is preventing\nswitching out with its Shadow Tag Ability!",
            "HOTWINGS can't be switched\nout!")


def able(raw, ability):
    raw = bytearray(raw)
    struct.pack_into("<H", raw, LAY["ability"], ability)
    return bytes(raw)


def named(a, status3=None):
    """The fake's abilities by name, and with `status3` a gStatuses3 of those words (1.9.3)."""
    a.tables.ability = lambda i: NS(name=ABILITIES[i])
    if status3:
        a.profile.symbols["gStatuses3"] = Symbol(0x100, 16, ["t"])
        read, words = a.client.read, struct.pack("<4I", *status3)
        a.client.read = lambda ad, n: words[ad - 0x100:ad - 0x100 + n] if 0x100 <= ad < 0x110 else read(ad, n)
    return a


def facing(ability, start="act", said="", mine=66, status3=None, hp=18):
    n = pm_nodes()
    n["act"] = act(lambda f: {0: "move", 2: "pm"}.get(f.vals["act"]), text="What will\nHOTWINGS do?")
    n["move"] = move_menu(lambda f: "t1", nmoves=2)
    n["t1"] = {"text": "HOTWINGS used Ember!", "on": {"A": "act2"}}
    n["trap"] = {"cb2": "party", "text": "", "vartext": said, "on": {"A": "pm_back"}}
    n["pm_back"] = {"cb2": "party", "text": "Choose a POKéMON.", "on": {"B": "act"}}
    f, a = mk(n, start, known=KNOWN, party_menu=True, party=PARTY4, vals={"act": 0},
              player=able(bmon(hp=hp, personality=HOT), mine), foe=able(bmon(263, name="Wurmple"), ability))
    return f, named(a, status3)


@pytest.mark.parametrize("ability", [23, 71])
def test_a_certain_trap_is_refused_before_any_press_and_the_turn_goes_on(ability):
    f, a = facing(ability)
    r = a.battle_turn({"switch": 2})
    assert (r["status"], r["reason"]) == ("failed", "illegal_action") and f.presses == [], r
    assert ABILITIES[ability] in r["hint"] and "nothing was pressed" in r["hint"], r["hint"]
    assert a.battle_turn({"move": 0})["reason"] == "turn" and f.cur == "act2"


@pytest.mark.parametrize("foe, mine", [(66, 66), (42, 66), (23, 256), (0, 66)])
def test_a_switch_that_no_certain_trap_stops_is_made(foe, mine):
    """No trap, Magnet Pull on no Steel, our Neutralizing Gas, a foe's ability that is unread (switch_unknown)."""
    f, a = facing(foe, mine=mine)
    assert a.battle_turn({"switch": 2})["status"] == "done" and f.cur == "act2" and not f.unexpected


@pytest.mark.parametrize("said", REFUSALS)
def test_the_games_refusal_closes_the_party_menu_and_the_next_turn_works(said):
    f, a = facing(0, said=said)
    f.nodes["sub"]["on"]["A"] = lambda f: "trap"
    r = a.battle_turn({"switch": 2})
    assert (r["status"], r["reason"]) == ("failed", "trapped") and f.cur == "act" and not f.unexpected, r
    f.vals["act"] = 0
    assert a.battle_turn({"move": 0})["reason"] == "turn" and f.cur == "act2"


@pytest.mark.parametrize("hp", [0, 18])
def test_a_menu_the_game_opened_is_never_refused_for_a_trap(hp):
    """A faint (hp 0), or Baton Pass, U-turn, Eject Button and Emergency Exit (alive), into a Shadow Tag."""
    f, a = facing(23, start="pm", hp=hp)
    assert a.battle_turn({"switch": 2})["status"] == "done" and f.cur == "act2" and not f.unexpected


@pytest.mark.parametrize("ability, status3", [(23, [0, 1 << 16, 0, 0]), (71, [1 << 26, 0, 0, 0]), (71, [1 << 23, 0, 0, 0])])
def test_1_9_3_gastro_acid_magnet_rise_and_telekinesis_in_memory_free_the_switch(ability, status3):
    f, a = facing(ability, status3=status3)
    assert a.battle_turn({"switch": 2})["status"] == "done"


def test_octolock_ends_when_its_user_leaves():
    f, a = facing(66, status3=[0, 0, 0, 0])
    a._battle_state()
    for line in ("Hotwings can no longer escape because of Octolock!", "Foe Wurmple fainted!", "Foe sent out Mankey!"):
        a.conditions.feed(line)
    assert a.battle_turn({"switch": 2})["status"] == "done"
