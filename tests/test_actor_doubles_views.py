"""Task 6: get_state's battle block and battle_preview in a double battle (read-only; nothing pressed)."""
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from pipeline.battle.actor import BattleActor
from pipeline.nuzlocke.ledger import RunLedger
from pipeline.nuzlocke.rules import Rules
from pipeline.rom.tables import Move
from tests.helpers.fake_battle import FakeBattle, act, bmon, make_profile, text
from tests.test_preview import SPECIES, FakeCalc, FakeTables
from tests.test_preview_doubles import MOVES

PARTY = [dict(nickname="GALE", species=3, moves=(1, 2, 0, 0), pp=(10, 10, 0, 0), hp=18, max_hp=20, level=5,
              personality=0xA0),
         dict(nickname="KNOT", species=3, moves=(1, 0, 0, 0), pp=(10, 0, 0, 0), hp=18, max_hp=20, level=5,
              personality=0xA2),
         dict(nickname="TIDE", species=3, moves=(1, 0, 0, 0), pp=(10, 0, 0, 0), hp=18, max_hp=20, level=5,
              personality=0xA4)]


class Tables(FakeTables):
    def species(self, i): return SPECIES[3]
    def move(self, i): return MOVES[i]
    def ability(self, i): return NS(name="")


def mon(name, pv, moves=(1, 0, 0, 0)):
    return bmon(3, moves=moves, pp=tuple(10 if m else 0 for m in moves), name=name, types=(1, 1, 10),
                personality=pv)


def mk(nodes, start, *, partner=False, calc=None, foe=None, player=None, ally=None, party=PARTY):
    f = FakeBattle(nodes, start, trainer=True, double=not partner, partner=partner, party=[dict(p) for p in party],
                   player=player or mon("Gale", 0xA0, (1, 2, 0, 0)), foe=foe or mon("FoeA", 0xB0),
                   ally=ally or mon("Knot", 0xA2), foe2=mon("FoeB", 0xB2))
    return f, BattleActor(f, make_profile(doubles=True), Tables(), calc=calc, reader=f.reader)


def test_battle_block_double():
    f, a = mk({"n": {"ctrls": {0: "busy", 2: "act"}, "text": "What will\nKNOT do?"}}, "n")
    block = a.battle_block()
    assert block["format"] == "double" and block["chooser"] == "right" and block["phase"] == "action_menu"
    assert [b["pos"] for b in block["battlers"]] == ["left", "foe_left", "right", "foe_right"]
    assert block["battlers"][2]["party_slot"] == 1 and f.presses == []


def test_preview_double_shape():
    f, a = mk({"n": {"ctrls": {0: "act"}, "text": "What will\nGALE do?"}}, "n", calc=FakeCalc())
    out = a.preview()
    assert "error" not in out, out
    assert {"left", "right"} <= set(out["mine"]) and out["order"] and out["format"] == "double"
    assert out["phase"] == "action_menu"
    assert [s["slot"] for s in out["switch_ins"]] == [2]            # TIDE: the only one not on the field
    assert f.presses == []


def test_preview_single_unchanged():
    f = FakeBattle({"a": act("t"), "t": text("x", "a")}, "a", trainer=True, player=mon("Gale", 0xA0),
                   foe=mon("FoeA", 0xB0))
    seen = {}

    class Calc:
        pass
    a = BattleActor(f, make_profile(), Tables(), calc=Calc(), reader=f.reader)
    a._preview_of = lambda st: seen.setdefault("st", {"mine": []})    # the singles path, as it was
    out = a.preview()
    assert "format" not in out and "st" in seen
    block = a.battle_block()
    assert "format" not in block and set(block) == {"phase", "you", "foe"}


def test_orders_still_refused_in_stage_one():
    f, a = mk({"n": {"ctrls": {0: "act"}, "text": "What will\nGALE do?"}}, "n")
    r = a.battle_turn({"orders": [{"move": 0, "target": "foe_left"}, {"move": 0, "target": "foe_left"}]})
    # Task 12 plays trainer doubles: these orders (no 'pos') are refused by parse_orders, still before any press
    assert r["status"] == "failed" and r["reason"] == "bad_action", r
    assert f.presses == []


def test_partner_slots_by_ledger():
    f, a = mk({"n": {"ctrls": {0: "act"}}}, "n", partner=True)
    led = RunLedger()
    led.party_mons[led.key({"personality": 0xA4, "species": 3})] = {}
    a.run_ledger = lambda: led
    fs = a._field()
    assert fs.format == "partner" and a._partner_slots(fs) == set()     # slot 2 is not a partner slot
    f.party.append(dict(PARTY[2], personality=0xC0))                   # slot 3: not in the ledger
    assert a._partner_slots(fs) == {3}
    a.run_ledger = None
    assert a._partner_slots(fs) == {3}
    assert [s for s, _ in a._field_bench(fs)] == [2]


class NatureCalc(FakeCalc):
    """FakeCalc with an Adamant attacker's +10% Attack showing in the damage."""
    def calc(self, a, d, m, field=None):
        r = super().calc(a, d, m, field)
        k = 1.1 if a["nature"] == "Adamant" else 1.0
        return {**r, "minPct": r["minPct"] * k, "maxPct": r["maxPct"] * k}


def test_preview_double_takes_mint_nature_and_friendship_from_the_party():
    """The single preview's party facts: a Mint's nature, friendship, EVs (personality 0xA0 is Timid by itself)."""
    moves = {**MOVES, 14: Move(14, "Return", 1, 0, 1, 100, 20, effect_name="EFFECT_RETURN")}

    class RTables(Tables):
        def move(self, i): return moves[i]
    party = [dict(PARTY[0], moves=(1, 14, 0, 0), hidden_nature_modifier=10 ^ 3,   # Mint: Timid -> Adamant
                  friendship=255, evs=(0, 8, 0, 0, 0, 0))] + PARTY[1:]
    calc = NatureCalc()
    f = FakeBattle({"n": {"ctrls": {0: "act"}, "text": "What will\nGALE do?"}}, "n", trainer=True, double=True,
                   party=party, player=mon("Gale", 0xA0, (1, 14, 0, 0)), foe=mon("FoeA", 0xB0),
                   ally=mon("Knot", 0xA2), foe2=mon("FoeB", 0xB2))
    a = BattleActor(f, make_profile(doubles=True), RTables(), calc=calc, reader=f.reader)
    out = a.preview()
    assert "error" not in out, out
    gale = [c for c in calc.calls if c[0]["evs"]["atk"] == 8]          # Gale attacking (its party EVs)
    assert gale and {c[0]["nature"] for c in gale} == {"Adamant"}
    tackle, ret = out["mine"]["left"]
    assert {r["maxPct"] for r in tackle["vs"].values()} == {40 * 2 * 1.1}
    assert {r["maxPct"] for r in ret["vs"].values()} == {102 * 2 * 1.1}   # Return at friendship 255
    assert next(o for o in out["order"] if o["pos"] == "left")["speed"] == 12   # RAM speed: a Mint is in it already
    assert f.presses == []


def test_preview_double_gets_the_text_tracked_field():
    """A3: the field tracker fed in a double battle reaches the calc (weather, our side's screens) and the output."""
    MOVES.setdefault(7, Move(7, "Water Gun", 12, 1, 40, 100, 25, effect_name="EFFECT_HIT", target=0))
    f, a = mk({"n": {"ctrls": {0: "act"}, "text": "What will\nGALE do?"}}, "n", calc=FakeCalc(),
              foe=mon("FoeA", 0xB0, (7, 1, 0, 0)))

    def theirs(out, move):
        return next(r for r in out["theirs"]["foe_left"] if r["move"] == move)["vs"]["left"]["maxPct"]
    dry = a.preview()
    assert dry["field_known"] is False and dry["field"]["note"] == "field unknown"
    a.field.feed("It started to rain!")
    a.field.feed("Ally's Reflect\nraised DEFENSE!")
    a.field.feed("The dimensions were\ntwisted!")
    wet = a.preview()
    assert "error" not in wet, wet
    assert wet["field"]["weather"] == "rain" and wet["field"]["screens"]["you"] == ["reflect"]
    assert wet["field_known"] is True and wet["field"]["trick_room"] is True
    assert theirs(wet, "Water Gun") == 1.5 * theirs(dry, "Water Gun")
    assert theirs(wet, "Tackle") == theirs(dry, "Tackle") / 2          # Reflect on our side
    fs = a._field()
    assert fs.field["trick_room"] is True and fs.conditions.field.get("trick_room") is not None
    assert f.presses == []


def test_preview_double_has_exp_over_cap_for_both_battlers_and_names_the_foes_on_the_field():
    f, a = mk({"n": {"ctrls": {0: "act"}, "text": "What will\nGALE do?"}}, "n", calc=FakeCalc())
    seen = []
    a.exp_cap_note = lambda battlers: seen.append(battlers) or {"members": [], "note": "n"}
    assert a.preview()["exp_over_cap"] == {"members": [], "note": "n"} and seen == [[0xA0, 0xB0, 0xA2, 0xB2]]


def test_preview_double_no_switch_in_for_a_member_dead_by_the_rules():
    f, a = mk({"n": {"ctrls": {0: "act"}, "text": "What will\nGALE do?"}}, "n", calc=FakeCalc())
    f.party[2].update(hp=30, max_hp=40)
    led = RunLedger()
    led.dead[led.key(PARTY[2])] = "e1"
    a.run_ledger = lambda: led
    assert [s["slot"] for s in a.preview()["switch_ins"]] == []

    def broken():
        raise OSError("log unreadable")
    a.run_ledger = broken
    assert [s["slot"] for s in a.preview()["switch_ins"]] == [2]          # unreadable ledger: today's list
    assert f.presses == []


def test_double_live_ninjask_keeps_its_row_and_switch_when_its_shedinja_is_dead():
    """Ninjask and Shedinja share a personality: the dead one is told apart by its slot, not its personality."""
    from pipeline.battle.orders import parse_orders
    f, a = mk({"n": {"ctrls": {0: "act"}, "text": "What will\nGALE do?"}}, "n", calc=FakeCalc())
    f.party.append(dict(PARTY[2], nickname="HUSK", species=4, hp=0))     # slot 3: Shedinja, TIDE's personality
    led = RunLedger(shed=frozenset({4}))
    led.dead[led.key(f.party[3])] = "e1"
    a.run_ledger = lambda: led
    assert [s["slot"] for s in a.preview()["switch_ins"]] == [2]
    fs = a._field()
    orders, err = parse_orders({"orders": [{"pos": "left", "switch": 2}, {"pos": "right", "move": 0,
                                                                          "target": "foe_left"}]}, fs.format)
    assert err is None and a._refused_orders(orders, fs)[0] == []
    orders, _ = parse_orders({"orders": [{"pos": "left", "switch": 3}, {"pos": "right", "move": 0,
                                                                       "target": "foe_left"}]}, fs.format)
    assert [r["reason"] for r in a._refused_orders(orders, fs)[0]] == ["rule_blocked"]
    assert f.presses == []


def test_double_turn_result_carries_compact_switch_ins():
    f, a = mk({"n": {"ctrls": {0: "act"}, "text": "What will\nGALE do?"}}, "n", calc=FakeCalc())
    full = a.preview()["switch_ins"]
    r = a.battle_turn({"advance": True})
    assert (r["status"], r["reason"]) == ("done", "turn") and f.presses == [], r
    s = r["state_summary"]
    assert s["switch_ins_full"] == "battle_preview" and [x["slot"] for x in s["switch_ins"]] == [2]
    w = s["switch_ins"][0]["worst_hit"]
    assert "theirs" not in s["switch_ins"][0] and "hit" not in w and "expected_pct" not in w
    rows = [x for rs in full[0]["theirs"].values() if isinstance(rs, list) for x in rs]
    assert w["maxPct"] == max(x["maxPct"] for x in rows if bool(x.get("ko")) == bool(w.get("ko")))
    assert any(x["move"] == w["move"] and x["maxPct"] == w["maxPct"] for x in full[0]["theirs"][w["foe"]])
    assert any("hit" in x for x in rows)
    assert a.turn_switch_ins[0] is s["switch_ins"] and a.turn_switch_ins[1][0]["theirs"] == full[0]["theirs"]


def test_preview_double_says_the_trainers_items_and_unknown_when_unmatched():     # task 30 fault 3
    f, a = mk({"n": {"ctrls": {0: "act"}, "text": "What will\nGALE do?"}}, "n", calc=FakeCalc())
    a._trainers = []                                  # no trainer in the ROM's data has this party
    assert a.preview()["trainer_items"]["unknown"]
    a.run_rules = lambda: Rules(trainer_items=False)  # the run's trainers use none
    out = a.preview()["trainer_items"]
    assert out["items"] == [] and "no bag items" in out["note"]


NO_MOVES = (0, 0, 0, 0)
ACT_GALE = {"n": {"ctrls": {0: "act"}, "text": "What will\nGALE do?"}}


def test_preview_double_takes_our_unread_moves_from_the_party():
    """Item 321: gBattleMons[2] reads no moves (right after the intro): the party mon of its personality has them."""
    party = [PARTY[0], dict(PARTY[1], moves=(1, 2, 0, 0), pp=(10, 7, 0, 0))] + PARTY[2:]
    f, a = mk(ACT_GALE, "n", calc=FakeCalc(), ally=mon("Knot", 0xA2, NO_MOVES), party=party)
    out = a.preview()
    assert "error" not in out, out
    right = out["mine"]["right"]
    assert [(r["move"], r["pp"]) for r in right] == [("Tackle", 10), ("Earthquake", 7)]
    assert all(v.get("maxPct") is not None for r in right for v in r["vs"].values())
    assert out["facts"]["right"]["moves_from_party"] is True and "moves_from_party" not in out["facts"]["left"]
    assert f.presses == []


def test_preview_double_says_our_moves_unread_with_no_party_match():
    f, a = mk(ACT_GALE, "n", calc=FakeCalc(), ally=mon("Knot", 0xC2, NO_MOVES))     # no party mon has 0xC2
    out = a.preview()
    assert out["mine"]["right"] == []
    assert any("Knot's moves read none (unread)" in w and "battle_turn refuses its order" in w
               for w in out["warnings"]), out["warnings"]


def test_both_seats_unread_take_party_moves_and_battle_turn_accepts_the_right_order():
    """Review Focus 1: both seats read empty, both filled; battle_turn's order check reads the same filled moves."""
    f, a = mk(ACT_GALE, "n", calc=FakeCalc(), player=mon("Gale", 0xA0, NO_MOVES), ally=mon("Knot", 0xA2, NO_MOVES))
    out = a.preview()
    assert [r["move"] for r in out["mine"]["left"]] == ["Tackle", "Earthquake"]
    assert [r["move"] for r in out["mine"]["right"]] == ["Tackle"]
    r = a.battle_turn({"orders": [{"pos": "left", "move": 0, "target": "foe_right"},
                                  {"pos": "right", "move": 0, "target": "foe_left"}]})
    assert r.get("reason") != "illegal_action", r


def _traps(ids=(), **symbols):
    """The volatiles by battler after _ram_traps in a double battle where the lead knows Ingrain (or not)."""
    from pipeline.rom.profile import Symbol
    f, a = mk({"n": {"ctrls": {0: "act"}, "text": "What will\nGALE do?"}}, "n")
    a.profile.symbols.pop("gStatuses3", None)
    if symbols:
        a.profile.symbols["gStatuses3"] = Symbol(0x100, 16, ["t"])
        read = a.client.read
        a.client.read = lambda ad, n: (symbols["words"][(ad - 0x100) // 4].to_bytes(4, "little") if 0x100 <= ad < 0x110
                                       else read(ad, n))
    tm = a.tables.move
    a.tables.move = lambda i: replace(tm(i), effect_name="EFFECT_INGRAIN") if i in ids else tm(i)
    return [(b.volatile.get("ingrain", "absent"), b.volatile.get("sky_dropped", "absent")) for b in a._field().battlers]


def test_doubles_read_the_traps_of_every_seat():
    """u32 gStatuses3[MAX_BATTLERS_COUNT] (exp193 include/battle.h:1084): ROOTED 1 << 10, SKY_DROPPED 1 << 31."""
    assert _traps(words=[0, 1 << 10, 1 << 31, 1 << 2]) == [(False, False), (True, False), (False, True), (False, False)]
    assert _traps() == [("absent", "absent")] * 4                        # nobody knows Ingrain: nothing to doubt
    assert _traps(ids=(2,)) == [(None, "absent")] + [("absent", "absent")] * 3   # only the lead knows move 2


def test_gstatuses3_does_not_overlap_gbattlecommunication():
    from pipeline.rom.profile import load_profile
    s = load_profile("seaglass-3.0-b9f4d332").symbols
    a, b = s["gStatuses3"], s["gBattleCommunication"]
    assert a.addr + a.size <= b.addr or b.addr + b.size <= a.addr


# -- the game option that replaces some species' first ability --------------------------------
ABIL = 0x02000700


@pytest.mark.parametrize("double, partner", [(False, False), (True, False), (True, True)])
@pytest.mark.parametrize("byte, lugia", [(0x02, "Marvel Scale"), (0xFD, "Pressure"), (None, "Pressure")])
def test_the_benchs_ability_follows_the_game_option(byte, lugia, double, partner):
    from pipeline.rom.profile import Symbol

    class Birds(Tables):
        def species(self, i): return replace(SPECIES[3], abilities=(46, 46, 0))
        def ability(self, i): return NS(name="Pressure" if i else "")
    bird = {**PARTY[2], "species": 249}
    party = [*PARTY[:2], {**bird, "personality": 0xA4}, {**bird, "ability_slot": 1, "personality": 0xA6},
             {**bird, "species": 3, "personality": 0xA8}]
    if partner:                # three of ours, the ally's Pokemon is not in our party
        party = [PARTY[0], *party[2:4]]
    f = FakeBattle({"n": {"ctrls": {0: "act"}, "text": "What will\nGALE do?"}}, "n", trainer=True, double=double and not partner,
                   partner=partner, party=party, player=mon("Gale", 0xA0), foe=mon("FoeA", 0xB0),
                   ally=mon("Knot", 0xA2) if double else None, foe2=mon("FoeB", 0xB2) if double else None)
    prof = make_profile(doubles=double)
    if byte is not None:
        prof.symbols["gSaveblock3.abilitySetting"] = Symbol(ABIL, 1, ["t"], mask=0x02)
        prof.mechanics["ability_setting"] = {"by_species": {"249": "Marvel Scale"}}
        mem = f._mem
        f._mem = lambda: {**mem(), ABIL: bytes([byte])}
    a = BattleActor(f, prof, Birds(), calc=FakeCalc(), reader=f.reader)
    on = byte == 0x02
    want = {(249, 0): "Marvel Scale" if on else None}
    assert all(m.ability_name == want.get((m.species, m.ability_slot)) for m in a._party() if m)
    assert sum(m is not None for m in a._party()) == len(party)
    out = a.preview()
    assert "error" not in out, out
    got = {s["slot"]: s["facts"]["ability"] for s in out["switch_ins"]}
    first = 1 if partner else 2
    assert got[first] == lugia and {v for k, v in got.items() if k != first} == {"Pressure"}, got
