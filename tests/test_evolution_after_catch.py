"""D-236 (issues 385/386): an evolution after a catch's nickname is handed to the battle actor, and the recorder
logs it once (a safety-net evolution when no tool did) with one battle_end."""
import dataclasses
from types import SimpleNamespace as NS

import pytest

import pipeline.battle.actor as actor_mod
from pipeline.run.cast import fold_cast
from tests.helpers.fake_battle import CB2, FakeBattle, make_profile
from tests.test_actor import FADE, OVER, tables
from tests.test_actor_learn import mkc
from tests.test_cast import ev as cast_ev
from tests.test_naming import Keyboard, make_exec
from tests.test_rules_wiring import _drive, _enter_battle, wild_state
from tests.test_run_recorder import events, make, mon, st
from pipeline.battle.actor import BattleActor
from pipeline.rom.profile import Symbol
from pipeline.state.reader import PARTY_BYTES
from tests.helpers.mon_builder import build_party_mon
from tests.test_naming import EW


# -- nickname hands over to the actor -------------------------------------------------------------------------
class StubActor:
    def __init__(self, result, naming_open=True):
        self.naming_open, self.result, self.calls = naming_open, result, 0

    def after_naming(self):
        self.calls += 1
        return dict(self.result)


EVO = {"status": "interrupted", "reason": "evolution", "goal": {"type": "after_naming"}, "mon": "Hotwings",
       "packet": {"packet": "E"}, "hint": "allow or cancel", "new_events": []}


def naming_exec(mode, actor=None, read_back=True):
    kb = Keyboard()
    ex = make_exec(kb, party=["Hotwings"], read_back=read_back)
    orig = ex._read
    ex._read = lambda c, p: dataclasses.replace(orig(c, p), mode=mode)
    ex._battle = actor
    return kb, ex


def test_nickname_after_a_catch_with_an_evolution_scene_hands_over():
    actor = StubActor(EVO)
    kb, ex = naming_exec("evolution", actor)
    r = ex.nickname("Pebble")
    assert actor.calls == 1 and not actor.naming_open
    assert (r["status"], r["reason"], r["named"]) == ("interrupted", "evolution", "named"), r
    assert r["nickname_event"]["name"] == "Pebble" and r["name"] == "Pebble" and r["what"] == "pokemon"
    assert r["goal"] == {"type": "nickname", "name": "Pebble"}          # the naming's goal, not the actor's
    assert r["packet"] == {"packet": "E"} and r["mon"] == "Hotwings"


def test_named_unverified_also_hands_over():
    actor = StubActor(EVO)
    kb, ex = naming_exec("evolution", actor, read_back=False)
    ex._find_named = lambda name: None
    r = ex.nickname("Pebble")
    assert actor.calls == 1 and r["reason"] == "evolution" and r["named"] == "named_unverified", r
    assert "no party/PC Pokémon reads" in r["hint"] and "allow or cancel" in r["hint"]


def test_nickname_ending_on_the_field_does_not_drive_the_actor():
    for mode in ("overworld", "dialogue"):
        actor = StubActor(EVO)
        kb, ex = naming_exec(mode, actor)
        r = ex.nickname("Pebble")
        assert (r["status"], r["reason"]) == ("done", "named") and "named" not in r, r
        assert actor.calls == 0 and not actor.naming_open       # the flag is spent either way


def test_nickname_with_no_scene_ends_at_the_battle_end():
    end = {"status": "done", "reason": "caught", "goal": {"type": "after_naming"},
           "new_events": [{"type": "battle_end", "outcome": "caught"}]}
    actor = StubActor(end)
    kb, ex = naming_exec("battle", actor)
    r = ex.nickname("Pebble")
    assert (r["status"], r["reason"], r["named"]) == ("done", "caught", "named"), r
    assert [e["outcome"] for e in r["new_events"]] == ["caught"] and r["nickname_event"]["name"] == "Pebble"


def test_a_gift_or_egg_keyboard_never_hands_over():
    for actor in (None, StubActor(EVO, naming_open=False)):
        kb, ex = naming_exec("evolution", actor)
        r = ex.nickname("Pebble")
        assert (r["status"], r["reason"]) == ("done", "named") and "named" not in r, r
        assert actor is None or actor.calls == 0
        assert ex._battle is actor                                 # never built here


def _enemy_party(kb, ex, *personalities):
    """gEnemyParty in the fake EWRAM holding mons with these personalities (expansion layout)."""
    addr = EW + 0x30000
    ex.profile.symbols["gEnemyParty"] = Symbol(addr, PARTY_BYTES, ["t"])
    raw = b"".join(build_party_mon(layout="expansion", personality=p) for p in personalities)
    kb.ew[addr - EW:addr - EW + len(raw)] = raw


def test_a_stale_flag_never_takes_over_an_eggs_nickname():
    actor = StubActor(EVO)                               # a catch keyboard left by press_buttons: the flag stayed
    kb, ex = naming_exec("unknown", actor)                # the hatch scene
    _enemy_party(kb, ex, 99)                             # the last battle's foe, not the hatched Pokémon (pers 2)
    r = ex.nickname("Pebble")
    assert (r["status"], r["reason"]) == ("done", "named") and "named" not in r, r
    assert actor.calls == 0 and not actor.naming_open


def test_a_catchs_pokemon_in_the_enemy_party_hands_over():
    actor = StubActor(EVO)
    kb, ex = naming_exec("unknown", actor)
    _enemy_party(kb, ex, 2)                               # the named Pokémon (pers 2) is the battle's foe
    r = ex.nickname("Pebble")
    assert actor.calls == 1 and r["reason"] == "evolution" and r["named"] == "named", r


# -- the actor: naming_open and after_naming ------------------------------------------------------------------
def evo_after_naming():
    f, a = mkc(known=("over", "battle", "bag", "dex", "naming", "evo"))
    a.catch("Great Ball")
    f.nodes["nick"]["on"]["A"] = "kb"
    f.nodes["kb"] = {"cb2": "naming", "on": {}}
    f.nodes["evo"] = {"cb2": "evo", "vartext": "What?\nHOTWINGS is evolving!", "on": {"A": "evo2"}}
    f.nodes["evo2"] = {"cb2": "evo", "vartext": "Congratulations! Your HOTWINGS\nevolved into Sp256!",
                       "on": {"A": "fade"}}
    f.nodes["fade"], f.nodes["over"] = FADE, OVER
    return f, a


def test_the_naming_keyboard_sets_naming_open_and_the_next_call_clears_it():
    f, a = evo_after_naming()
    assert not a.naming_open
    r = a.answer_prompt("yes")
    assert r["reason"] == "naming_keyboard" and a.naming_open
    a._begin({"type": "x"})
    assert not a.naming_open


def test_after_naming_stops_at_the_evolution_with_its_packet(monkeypatch):
    monkeypatch.setattr(actor_mod, "evolution_packet", lambda mon, a_, b_, tb: {"packet": "E"})
    f, a = evo_after_naming()
    a.answer_prompt("yes")
    f._enter("evo")                                            # the keyboard closed; the battle's end evolves HOTWINGS
    r = a.after_naming()
    assert not a.naming_open
    assert (r["status"], r["reason"]) == ("interrupted", "evolution") and r["mon"] == "HOTWINGS", r
    assert r["observed_callback2"] == CB2["evo"] and f.cur == "evo"     # nothing pressed on the scene
    r2 = a.battle_turn({"evolution": "allow"})
    evo = [e for e in r2["new_events"] if e["type"] == "evolution"]
    assert r2["status"] == "done" and evo and evo[0]["decision"] == "allow", r2


def test_the_backup_identifies_a_scene_no_call_stopped_at():
    n = {"evo": {"cb2": "evo", "vartext": "What?\nHOTWINGS is evolving!", "on": {"A": "evo2"}},
         "evo2": {"cb2": "evo", "vartext": "Congratulations! Your HOTWINGS\nevolved into Sp256!", "on": {"A": "fade"}},
         "fade": FADE, "over": OVER}
    t = tables()
    t.evolutions = lambda sid: [{"method": 4, "param": 16, "target": 256}] if sid == 255 else []
    f = FakeBattle(n, "evo")
    a = BattleActor(f, make_profile(("over", "battle", "evo")), t, reader=f.reader)
    assert a._evo is None
    r = a.battle_turn({"evolution": "allow"})
    evo = [e for e in r["new_events"] if e["type"] == "evolution"]
    assert r["reason"] != "not_my_turn" and evo, r
    assert (evo[0]["decision"], evo[0]["from"], evo[0]["personality"]) == ("allow", "Sp255", 0x11111111), evo
    assert "evo2" in f.visited


def test_the_backup_needs_the_evolving_text():
    n = {"evo": {"cb2": "evo", "vartext": "HOTWINGS evolved into Sp256!", "on": {}}, "over": OVER}
    f = FakeBattle(n, "evo")
    a = BattleActor(f, make_profile(("over", "battle", "evo")), tables(), reader=f.reader)
    r = a.battle_turn({"evolution": "allow"})
    assert (r["status"], r["reason"]) == ("failed", "not_my_turn") and f.presses == [], r


# -- the recorder's safety net ---------------------------------------------------------------------------------
def _call(rec, tool="press_buttons", new_events=()):
    return rec.around(tool, {"seq": [{"keys": ["A"]}]} if tool == "press_buttons" else {"evolution": "allow"},
                      lambda: {"status": "done", "reason": "x", "frame": 1, "new_events": list(new_events)})


def _evos(d):
    return [e["data"] for e in events(d) if e["type"] == "evolution"]


def test_a_species_change_with_no_evolution_event_logs_one_unknown_decision(tmp_path):
    rec, d = make(tmp_path, [st(party=[mon(7, 258)]), st(party=[mon(7, 259)])])
    _call(rec)
    assert _evos(d) == [{"decision": None, "from": "S258", "to": "S259", "to_species": 259, "personality": 7,
                         "unknown": ["decision"]}]


def test_a_branching_evolution_target_is_logged(tmp_path):
    rec, d = make(tmp_path, [st(party=[mon(7, 280)]), st(party=[mon(7, 292)])])     # 280's second target
    _call(rec)
    assert [(e["personality"], e["to_species"]) for e in _evos(d)] == [(7, 292)]


def test_an_in_battle_form_change_and_its_revert_log_no_evolution(tmp_path):
    rec, d = make(tmp_path, [st(party=[mon(7, 258)]), st(party=[mon(7, 900)]), st(party=[mon(7, 900)]),
                             st(party=[mon(7, 258)])])          # 900: a form, not an evolution target of 258
    _call(rec, "battle_turn")
    _call(rec, "battle_turn")                                    # the battle's end writes the base species back
    assert _evos(d) == []


def test_no_safety_net_when_the_tool_logged_the_evolution(tmp_path):
    for i, ev in enumerate(({"personality": 7, "to_species": 259}, {"personality": None, "to_species": None})):
        sub = tmp_path / str(i)
        rec, d = make(sub, [st(party=[mon(7, 258)]), st(party=[mon(7, 259)]), st(party=[mon(7, 259)]),
                            st(party=[mon(7, 259)])])
        _call(rec, "battle_turn", [{"type": "evolution", "decision": "allow", "from": "S258", "to": None, **ev}])
        _call(rec)                                                 # a later call: the party still shows it, no repeat
        evos = _evos(d)
        assert len(evos) == 1 and evos[0]["decision"] == "allow", evos


def test_two_members_evolving_in_one_call_get_one_event_each(tmp_path):
    rec, d = make(tmp_path, [st(party=[mon(7, 258), mon(8, 270)]), st(party=[mon(7, 259), mon(8, 271)])])
    _call(rec)
    got = sorted((e["personality"], e["to_species"], e["decision"]) for e in _evos(d))
    assert got == [(7, 259, None), (8, 271, None)]


def test_fold_cast_takes_a_safety_net_evolution():
    mem = fold_cast({}, [cast_ev(1, "catch", {"species": 258, "personality": 7, "level": 5}),
                         cast_ev(2, "nickname", {"personality": 7, "name": "Tide", "species": 258})], None)
    fold_cast(mem, [cast_ev(3, "evolution", {"decision": None, "from": "S258", "to": "S259", "to_species": 259,
                                             "personality": 7, "unknown": ["decision"]})], None)
    m = next(iter(mem.values()))
    assert m["species"] == 259 and m["nickname"] == "Tide"
    assert m["moments"][-1]["line"] == "Evolved from S258 into S259"


def test_one_battle_end_when_an_evolution_follows_the_catchs_nickname(tmp_path):
    rec, d, eng, cur = _drive(tmp_path)
    rec._trainer = False
    _enter_battle(rec, cur)
    rec.around("catch", {"ball": "Poke Ball"}, lambda: {
        "status": "interrupted", "reason": "choice_prompt", "prompt_kind": "nickname",
        "hint": "Gotcha!\nPoochyena was caught!"})

    def yes():
        cur["s"] = st("unknown", map_=(0, 16))
        return {"status": "interrupted", "reason": "naming_keyboard"}
    rec.around("answer_prompt", {"answer": "yes"}, yes)
    knot = mon(77, species=261)
    knot.nickname = "Knot"

    def name():
        cur["s"] = st("evolution", map_=(0, 16), party=[mon(1), knot])
        return {"status": "interrupted", "reason": "evolution", "named": "named", "nickname_event": {
            "type": "nickname", "personality": 77, "name": "Knot", "species": 261, "where": "party", "party_slot": 1}}
    named = rec.around("nickname", {"name": "Knot"}, name)
    assert "battle_end" not in {e["type"] for e in events(d) if e["id"] in named["event_ids"]}

    def allow():
        cur["s"] = st(map_=(0, 16), party=[mon(1, species=281), knot])
        return {"status": "done", "reason": "caught", "new_events": [
            {"type": "evolution", "decision": "allow", "from": "S280", "to": "S281", "to_species": 281,
             "personality": 1}, {"type": "battle_end", "outcome": "caught"}]}
    rec.around("battle_turn", {"evolution": "allow"}, allow)
    rec.around("heal_at_center", {}, lambda: {"status": "done", "reason": "healed"})
    ends = [e["data"] for e in events(d) if e["type"] == "battle_end"]
    assert len(ends) == 1 and ends[0]["outcome"] == "caught", ends
    assert len(_evos(d)) == 1


# -- D-561 (notes 604, 608): a catch named with a full party ---------------------------------------------------
def test_a_full_party_catch_hands_over_though_the_battle_end_cleared_the_enemy_party():
    from tests.test_naming import _full_party_catch
    kb, ex = _full_party_catch(6)
    actor = StubActor(EVO)
    ex._battle = actor
    orig_read = ex._read
    ex._read = lambda c, p: dataclasses.replace(orig_read(c, p), mode="battle")
    _enemy_party(kb, ex, 99)                     # the caught Pokémon (pers 99), while the keyboard is open
    pc = ex._read_pc

    def pc_after_the_battle_end():               # the sent-to-PC message took long: the battle ended, gEnemyParty zeroed
        if not kb.open:                          # (taken_names reads the PC before typing too)
            addr = ex.profile.symbols["gEnemyParty"].addr - EW
            kb.ew[addr:addr + PARTY_BYTES] = bytes(PARTY_BYTES)
        return pc()
    ex._read_pc = pc_after_the_battle_end
    r = ex.nickname("Pebble")
    assert actor.calls == 1, r
    assert (r["status"], r["reason"], r["named"], r["where"], r["sent_to_pc"]) == (
        "interrupted", "evolution", "named", "box", True), r


def _set(cur, rec):
    return lambda s, tool="press_buttons", new_events=(): (cur.__setitem__("s", s), _call(rec, tool, new_events))


def test_an_evolution_that_plays_between_calls_is_logged_once_back_on_the_field(tmp_path):
    rec, d = make(tmp_path, [st(party=[mon(7, 258)])])
    cur = {"s": st(party=[mon(7, 258)])}
    rec._reader = lambda c, p: cur["s"]
    call = _set(cur, rec)
    call(st(party=[mon(7, 258)]))                        # nickname ends; the scene then plays between calls
    call(st("unknown", party=[mon(7, 259)]))             # walk_to / advance_dialog refused on the scene
    call(st("unknown", party=[mon(7, 259)]))
    assert _evos(d) == []                                # the scene is still on: not judged yet
    call(st(party=[mon(7, 259)]))                        # back on the field
    call(st(party=[mon(7, 259)]))
    assert [(e["personality"], e["to_species"], e["decision"]) for e in _evos(d)] == [(7, 259, None)]


def test_the_tools_own_evolution_after_a_scene_call_is_not_doubled(tmp_path):
    rec, d = make(tmp_path, [st(party=[mon(7, 258)])])
    cur = {"s": st(party=[mon(7, 258)])}
    rec._reader = lambda c, p: cur["s"]
    call = _set(cur, rec)
    call(st(party=[mon(7, 258)]))
    call(st("evolution", party=[mon(7, 259)]))           # a look at the scene: the species already changed
    call(st(party=[mon(7, 259)]), "battle_turn", [{"type": "evolution", "decision": "allow", "from": "S258",
                                                   "to": "S259", "to_species": 259, "personality": 7}])
    assert [(e["personality"], e["decision"]) for e in _evos(d)] == [(7, "allow")]


def test_a_pc_catch_named_in_an_earlier_call_keeps_its_name_when_a_later_call_closes_the_battle(tmp_path):
    """run-live-checks-9: full party, the catch goes to the PC, `nickname` hands over to the evolution, and the
    battle_end (and the catch event) only comes with `learn_move`. The name is in the ledger, not the party."""
    full = [mon(i) for i in range(1, 7)]
    rec, d, eng, cur = _drive(tmp_path)
    rec._trainer = False
    cur["s"] = st(map_=(0, 16), party=full)                     # the party is full before the battle, as live
    _enter_battle(rec, cur, wild_state(party=full))
    rec.around("catch", {"ball": "Poke Ball"}, lambda: {
        "status": "interrupted", "reason": "choice_prompt", "prompt_kind": "nickname",
        "hint": "Gotcha!\nPoochyena was caught!"})
    rec.around("answer_prompt", {"answer": "yes"}, lambda: {"status": "interrupted", "reason": "naming_keyboard"})

    def name():
        cur["s"] = st("evolution", map_=(0, 16), party=full)
        return {"status": "interrupted", "reason": "evolution", "named": "named", "sent_to_pc": True, "nickname_event": {
            "type": "nickname", "personality": 77, "name": "Tiresias", "species": 261, "where": "box", "box": 0,
            "box_slot": 8}}
    rec.around("nickname", {"name": "Tiresias"}, name)

    def allow():
        cur["s"] = st("battle", map_=(0, 16), party=full)       # the move-learn prompt, still in the battle
        return {"status": "interrupted", "reason": "choice_prompt", "new_events": [
            {"type": "evolution", "decision": "allow", "from": "S280", "to": "S281", "to_species": 281,
             "personality": 1}]}
    rec.around("battle_turn", {"evolution": "allow"}, allow)

    def skip():
        cur["s"] = st(map_=(0, 16), party=full)                 # 77 is in the PC: not in the party
        return {"status": "done", "reason": "caught", "new_events": [{"type": "battle_end", "outcome": "caught"}]}
    rec.around("learn_move", {"move": None}, skip)
    ev = events(d)
    assert [e["data"]["nickname"] for e in ev if e["type"] == "catch"] == ["Tiresias"]
    assert not [e for e in ev if e["type"] == "rule_note" and e["data"]["note"] == "nickname_missing"]
    assert 77 not in eng.ledger.unnamed
    mem = fold_cast({}, ev, None)
    assert [m["nickname"] for m in mem.values() if m.get("species") == 261] == ["Tiresias"], mem


# -- a catch with a full party that asks "Add X to your party?" (expansion): naming, actor, recorder and ledger together
PALS = [dict(nickname=f"PAL{i}", species=255, moves=(10, 45, 0, 0), pp=(32, 40, 0, 0), hp=18, max_hp=20, level=5,
             personality=i) for i in range(1, 7)]


def _asked_catch(tmp_path, pm_mode="battle", size=6, after_a="message"):
    """The real `nickname`, battle actor, recorder and rules engine over one scripted game, thrown up to the nickname
    prompt. With six Pokémon the game then asks where the catch (personality 77) goes; an A on its party screen boxes
    PAL3 for it at once, a B sends 77 to the PC. `pm_mode`: how the state reader names that party screen. `after_a`:
    what shows when the A's call returns: the battle's box "message" (77 already in the party), the "fade" back before
    the party changed, or the "field"."""
    from tests.helpers.fake_battle import bmon
    f, _ = mkc(party=PALS[:size], foe=bmon(261, name="Poochyena", personality=77))
    a = BattleActor(f, make_profile(("over", "battle", "bag", "dex", "naming", "party"), bag=True, script=True), tables(),
                    reader=f.reader)
    after_name = "asking" if size == 6 else "joined"
    caught = dict(PALS[0], nickname="Poochyena", species=261, personality=77)
    ask = {"text": "Add Poochyena to your\nparty?"}
    f.nodes["nick"].update(script=(0xF3, 1, 0), on={"A": "kb", "B": after_name})
    f.nodes.update({
        "kb": {"cb2": "naming", "on": {}},
        "asking": {**ask, "script": (0xF0, 1, 0), "auto": (30, "ask")},       # givecaughtmon draws its own yes/no box
        "ask": {**ask, "script": (0xF0, 2, 0), "on": {"A": "pm", "B": "pc"}},
        "pm": {"cb2": "party", **ask, "on": {"A": "swap" if after_a == "fade" else "joined", "B": "pc"}},
        "pc": {"text": "The catch was sent to\nBOX 1!", "on": {"A": "fade"}},
        "swap": {**ask, "auto": (30, "joined")},
        "joined": {"party": [caught if p["personality"] == 3 else p for p in PALS] if size == 6 else [*PALS[:size], caught],
                   **({"cb2": "over"} if after_a == "field" else {"text": "PAL3 was sent to\nBOX 1!", "on": {"A": "fade"}}
                      if size == 6 else {"auto": (40, "over")})}})

    def state(c=None, p=None):
        mode = {"over": "overworld", "party": pm_mode, "naming": "unknown"}.get(f.node.get("cb2", "battle"), "battle")
        party = [mon(p["personality"], species=p["species"]) for p in f.party]
        for m, p in zip(party, f.party):
            m.nickname = p["nickname"]
        return wild_state(party=party) if mode == "battle" else st(mode, map_=(0, 16), party=party)

    kb, ex = naming_exec("battle", a, read_back=False)
    _enemy_party(kb, ex, 77)
    orig = ex._read

    def read(c, p):
        if not kb.open and f.cur == "kb":         # it closed: the name is on the caught Pokémon, the battle goes on
            caught["nickname"] = kb.final
            ask["text"] = ask["text"].replace("Poochyena", kb.final)
            for n in ("asking", "ask", "pm", "swap"):
                f.nodes[n].update(ask)
            raw = build_party_mon(layout="expansion", personality=77, species=261, nickname=kb.final)
            kb.ew[0x30000:0x30000 + len(raw)] = raw
            f._enter(after_name)
        return dataclasses.replace(orig(c, p), party=state().party)
    ex._read = read

    rec, d, eng, cur = _drive(tmp_path)
    for p in PALS[:size]:                         # owned before the battle
        rec.emit("gift", {"species": p["species"], "personality": p["personality"], "counts": False}, source="rules")
    eng.reload()
    cur["s"] = st(map_=(0, 16), party=state().party)
    rec._screen = lambda c, p: NS(is_trainer=False, text=f.node.get("text", ""))

    def begin():
        rec._reader = state
        return {"status": "interrupted", "reason": "battle", "hint": "battle started:"}
    rec.around("walk_to", {}, begin)
    assert rec.around("catch", {"ball": "Great Ball"}, lambda: a.catch("Great Ball"))["prompt_kind"] == "nickname"
    call = rec.around
    return NS(f=f, dir=d, eng=eng, rec=rec, answer=lambda ans: call("answer_prompt", {"answer": ans}, lambda: a.answer_prompt(ans)),
              name=lambda n: call("nickname", {"name": n}, lambda: ex.nickname(n)),
              advance=lambda: call("battle_turn", {"action": {"advance": True}}, lambda: a.battle_turn({"advance": True})),
              press=lambda k: call("press_buttons", {"seq": [{"keys": [k]}]}, lambda: {
                  "status": "done", "frame": f.press([NS(keys=(k,), hold=2, release=8)])}))


def _logged(g):
    """(the catch as the log holds it, events by type), with what must come once or never, live and after a re-fold."""
    ev = events(g.dir)
    of = lambda t: [e["data"] for e in ev if e["type"] == t]  # noqa: E731
    assert g.f.unexpected == [] and len(of("catch")) == 1
    c = of("catch")[0]
    assert [len(of(t)) for t in ("battle_start", "encounter", "encounter_end", "battle_end")] == [1] * 4
    assert (of("battle_end")[0]["outcome"], of("encounter_end")[0]["outcome"]) == ("caught", "caught")
    assert not of("faint") + of("death") + of("record_error") and 77 not in [e["personality"] for e in of("gift")]
    for _ in range(2):
        led = g.eng.ledger
        assert (77 in led.boxed) is (not c["in_party"]) and not led.dead and led.open_encounter is None
        assert led.party_mons[77].get("nickname") == c["nickname"] and 261 in led.families_caught
        assert c["encounter"] in led.areas_used.values()
        g.eng.reload()
    return c, of


@pytest.mark.parametrize("pm_mode", ["battle", "unknown"])
@pytest.mark.parametrize("ans, key, after_a, in_party", [
    ("no", None, "message", False), ("yes", "B", "message", False), ("yes", "A", "fade", True), ("yes", "A", "field", True),
    ("yes", "A", "message", True)])
def test_a_named_catch_with_a_full_party_is_logged_once_where_it_went(tmp_path, ans, key, after_a, in_party, pm_mode):
    g = _asked_catch(tmp_path, pm_mode, after_a=after_a)
    assert g.answer("yes")["reason"] == "naming_keyboard"
    r = g.name("Pebble")
    assert (r["reason"], r["prompt_kind"], r["named"], r["where"]) == ("choice_prompt", "add_to_party", "named", None), r
    assert set(r["answers"]) == {"yes", "no"} and all("PC" in t for t in r["answers"].values())
    mine = [e for e in events(g.dir) if e["id"] in r["event_ids"]]
    assert [(e["data"]["personality"], e["data"]["name"]) for e in mine if e["type"] == "nickname"] == [(77, "Pebble")]
    assert not {"battle_end", "catch", "gift"} & {e["type"] for e in mine}          # not settled yet
    r = g.answer(ans)
    if key:
        n = len(g.f.presses)
        assert r["reason"] == "choose_sent_to_pc" and r["party"][2]["nickname"] == "PAL3", r
        for out in (g.advance(), g.answer("yes"), g.answer("no")):
            assert out["status"] != "done", out
        assert g.f.cur == "pm" and len(g.f.presses) == n        # no tool sends one away, or backs out, by itself
        assert "catch" not in {e["type"] for e in events(g.dir)}
        g.press(key)
        g.advance()
    c, of = _logged(g)
    assert (c["personality"], c["species"], c["nickname"], c["in_party"]) == (77, 261, "Pebble", in_party)
    assert len(of("nickname")) == 1 and not of("rule_note")
    mem = [m for m in fold_cast({}, events(g.dir), None).values() if m.get("species") == 261]
    assert [(m["nickname"], m["status"]) for m in mem] == [("Pebble", "party" if in_party else "benched")], mem


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("field_seen", [False, True])
def test_a_new_battle_right_after_a_swapped_in_catch_is_its_own(tmp_path, field_seen, restart):
    """The box message still shows after the A: the caught battle stays open, and the next foe (78) ends it, once,
    whether or not a call saw the field in between, also with the recorder rebuilt from the log."""
    g = _asked_catch(tmp_path)
    g.answer("yes")
    g.name("Pebble")
    g.answer("yes")
    g.press("A")
    of = lambda t: [e["data"] for e in events(g.dir) if e["type"] == t]  # noqa: E731
    assert g.f.cur == "joined" and len(of("battle_start")) == 1 and not of("battle_end")
    rec = g.rec
    if restart:
        g.eng.reload()
        rec = type(rec)(rec.client, None, rec.tables, rec.run, extracted=rec.extracted, reader=rec._reader,
                        screen_reader=rec._screen, engine=g.eng)
    party = rec._reader().party
    cur = {"s": rec._reader()}
    rec._reader = lambda c=None, p=None: cur["s"]
    steps = [st(map_=(0, 16), party=party)] if field_seen else []
    steps.append(st("battle", map_=(0, 16), party=party, enemy=[NS(species=263, level=3, personality=78, shiny=False)]))
    for s in steps:
        rec.around("press_buttons", {"seq": []}, lambda s=s: cur.update(s=s) or {"status": "done", "frame": 1})
    starts = of("battle_start")
    assert [[o["personality"] for o in b["opponent"]] for b in starts] == [[77], [78]]
    assert 77 in [m["personality"] for m in starts[1]["party"]]
    assert [e["outcome"] for e in of("battle_end")] == ["caught"] and not of("gift")[6:]
    assert [(c["nickname"], c["in_party"]) for c in of("catch")] == [("Pebble", True)]
    assert "illegal_catch" not in [n["note"] for n in of("rule_note")]


@pytest.mark.parametrize("ans, in_party", [("no", False), ("yes", True)])
def test_an_unnamed_catch_with_a_full_party_is_asked_and_logged_without_a_name(tmp_path, ans, in_party):
    g = _asked_catch(tmp_path, after_a="field")
    assert g.answer("no")["prompt_kind"] == "add_to_party"
    g.answer(ans)
    if ans == "yes":
        g.press("A")
    c, of = _logged(g)
    assert (c["personality"], c["nickname"], c["in_party"]) == (77, None, in_party) and not of("nickname")
    assert [n["note"] for n in of("rule_note")] == ["nickname_missing"]


def test_a_named_catch_with_room_in_the_party_ends_in_the_nickname_call(tmp_path):
    g = _asked_catch(tmp_path, size=2)
    g.answer("yes")
    r = g.name("Pebble")
    c, of = _logged(g)
    assert (r["where"], c["nickname"], c["in_party"], len(of("nickname"))) == ("party", "Pebble", True, 1), r
    assert "add_to_party" not in str(r) and not of("rule_note")
