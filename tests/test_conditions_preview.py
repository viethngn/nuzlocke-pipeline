"""Preview with conditions where the real calc gives a 0-damage (immune) result."""
import pytest

from pipeline.battle.conditions import ConditionsTracker
from pipeline.battle.preview import battle_preview
from pipeline.battle.preview_conditions import ability_specs, calc_field, other_chain
from tests.test_preview import FakeCalc, T, bmon, state


class StrictCalc(FakeCalc):
    """Like CalcService: Ground vs a Flying type is a 0% row with the reason in noEffect."""
    def calc(self, a, d, m, field=None):
        if m["overrides"]["type"] == "Ground" and "Flying" in d["overrides"]["types"] and not (field or {}).get("gravity"):
            return {"minPct": 0, "maxPct": 0, "koChance": None, "noEffect": "type immunity: Ground does not affect Flying"}
        return super().calc(a, d, m, field)


def tracker(lines, you="Torchic", foe="Combusken"):
    t = ConditionsTracker()
    t.set_names(you=you, foe=foe)
    for ln in lines:
        t.feed(ln)
    return t


def test_ground_move_into_flying_after_smack_down_when_the_calc_gives_no_effect():
    s = state(bmon(1, moves=(8,)), bmon(2, moves=(1,), types=["Flying"]))
    plain = battle_preview(s, T, StrictCalc())
    r0 = plain["mine"][0]
    assert "error" not in r0 and r0["maxPct"] == 0 and "Flying" in r0["no_effect"] and "grounded" not in r0
    s.conditions = tracker(["Foe COMBUSKEN fell\nstraight down!"]).export()
    row = battle_preview(s, T, StrictCalc())["mine"][0]
    assert "error" not in row and "no_effect" not in row and row["maxPct"] > 0 and "Smack Down" in row["grounded"]


def test_magnet_rise_row_replaces_the_error_with_an_immunity():
    s = state(bmon(1, moves=(8,)), bmon(2, moves=(1,)))
    s.conditions = tracker(["Foe COMBUSKEN levitated on\nelectromagnetism!"]).export()
    row = battle_preview(s, T, StrictCalc())["mine"][0]
    assert row["maxPct"] == 0 and "Magnet Rise" in row["immune"] and "error" not in row


def test_minimize_doubles_stomp_damage_and_never_misses():
    from pipeline.rom.tables import Move
    from tests import test_preview as tp
    tp.MOVES[99] = Move(99, "Stomp", 1, 0, 65, 100, 20, effect_name="EFFECT_HIT")
    try:
        s = state(bmon(1, moves=(99,)), bmon(2, moves=(1,)))
        base = battle_preview(s, T, FakeCalc())["mine"][0]
        s.conditions = tracker(["Foe COMBUSKEN used Minimize!"]).export()
        row = battle_preview(s, T, FakeCalc())["mine"][0]
        assert row["maxPct"] == base["maxPct"] * 2 and row["hit"] == 1.0 and "Minimize" in row["minimize"]
    finally:
        tp.MOVES.pop(99)


ROCKS = "Pointed stones float in the air\naround your team!"


def test_switch_in_options_and_notes():
    s = state(bmon(1, moves=(1,)), bmon(2, moves=(1,)))
    s.conditions = tracker([ROCKS, "A deluge of ions showers\nthe battlefield!"]).export()
    p = battle_preview(s, T, FakeCalc(), bench=[(1, _party_mon("BENCHED", 40))])
    row = p["switch_ins"][0]
    assert row["slot"] == 1 and row["entry"]["damage"] == 10 and row["hp"] == "30/40"   # Fire: Rock is 2x of 1/8
    assert "Stealth Rock: -10 (2x of 1/8)" in row["entry"]["lines"] and "switch_in" not in p
    assert any("Ion Deluge" in n for n in p["notes"])
    plain = battle_preview(state(bmon(1), bmon(2)), T, FakeCalc(), bench=[(1, _party_mon("BENCHED", 40))])
    assert "entry" not in plain["switch_ins"][0] and plain["switch_ins"][0]["hp"] == "40/40"


def test_switch_in_judges_the_ko_at_the_hp_after_stealth_rock():
    from pipeline.rom.tables import Move
    from tests import test_preview as tp
    tp.MOVES[98] = Move(98, "Pebble", tp.NORMAL, tp.PHYS, 7, 100, 20, effect_name="EFFECT_HIT")   # FakeCalc: top roll 14% = 5.6 HP
    try:
        bench = [(1, _party_mon("SHELL", 10, species=3))]          # Normal: Stealth Rock is 1x of 1/8 = 5 HP
        s = state(bmon(1, moves=(1,)), bmon(2, moves=(98,)))
        s.conditions = tracker([ROCKS]).export()
        calc = FakeCalc()
        row = battle_preview(s, T, calc, bench=bench)["switch_ins"][0]
        assert row["entry"]["damage"] == 5 and row["hp"] == "5/40" and "can KO SHELL" in row["warning"]
        assert any(d["curHP"] == 5 for _, d, m, _ in calc.calls if m["overrides"]["basePower"] == 7)
        plain = battle_preview(state(bmon(1, moves=(1,)), bmon(2, moves=(98,))), T, FakeCalc(), bench=bench)
        assert "warning" not in plain["switch_ins"][0]                # crit 21% = 8.4 HP < 10
    finally:
        tp.MOVES.pop(98)


def test_switch_in_that_faints_on_entry_says_so():
    s = state(bmon(1, moves=(1,)), bmon(2, moves=(1,)))
    s.conditions = tracker([ROCKS]).export()
    row = battle_preview(s, T, FakeCalc(), bench=[(1, _party_mon("EMBER", 10))])["switch_ins"][0]
    assert row["entry"]["damage"] == 10 and row["hp"] == "0/40"
    assert row["warning"].startswith("EMBER faints on entry: Stealth Rock: -10")


def test_switch_in_takes_the_entry_poison_and_speed_drop_and_a_statused_mon_is_not_poisoned():
    spikes = "Poison Spikes were scattered all\naround your team's feet!"
    s = state(bmon(1, moves=(1,)), bmon(2, moves=(1,), spe=50))
    s.conditions = tracker([spikes, spikes]).export()
    calc = FakeCalc()
    row = battle_preview(s, T, calc, bench=[(1, _party_mon("TIDE", 40, species=3))])["switch_ins"][0]
    assert row["entry"]["status"] == "tox" and row["entry"]["damage"] == 0 and row["hp"] == "40/40"
    assert any(d.get("status") == "tox" for _, d, _, _ in calc.calls)
    asleep = _party_mon("SLEEPY", 40, species=3, status=2)
    row = battle_preview(s, T, FakeCalc(), bench=[(1, asleep)])["switch_ins"][0]
    assert row["entry"]["status"] is None and "no effect" in row["entry"]["lines"][0]
    s.conditions = tracker(["A sticky web spreads out on the\nground around your team!"]).export()
    calc = FakeCalc()
    row = battle_preview(s, T, calc, bench=[(1, _party_mon("TIDE", 40, species=3))])["switch_ins"][0]
    assert row["entry"]["speed"] == -1 and any(d["boosts"]["spe"] == -1 for _, d, _, _ in calc.calls)


def test_bench_excludes_eggs():
    from types import SimpleNamespace as NS

    from pipeline.battle.actor import BattleActor
    a = BattleActor.__new__(BattleActor)
    egg = NS(hp=10, is_egg=True, personality=1)
    mon = NS(hp=10, is_egg=False, personality=2)
    a._party = lambda: [mon, egg, mon]
    assert [i for i, _ in a._bench()] == [2]


def test_hazards_never_reach_the_damage_calc():
    """The calc's KO chance subtracts hazard damage (a switch-in); the battler on the field took it long ago."""
    s = state(bmon(1, moves=(1,)), bmon(2, moves=(1,)))
    s.conditions = tracker(["Pointed stones float in the air\naround your team!",
                            "Pointed stones float in the air\naround the opposing team!"]).export()
    assert s.conditions.hazards("you") and s.conditions.hazards("foe")
    calc = FakeCalc()
    battle_preview(s, T, calc)
    for *_, field in calc.calls:
        for side in ("attackerSide", "defenderSide"):
            assert not {"spikes", "stealth_rock", "steelsurge"} & set(field[side]), field


def _party_mon(nick, hp, max_hp=40, personality=7, species=1, status=0):
    from types import SimpleNamespace as NS
    return NS(species=species, nickname=nick, hp=hp, max_hp=max_hp, held_item=0, ability_slot=0, status=status,
              level=5,
              moves=[1], pp=[10], evs=None, ivs={k: 31 for k in ("hp", "atk", "def", "spe", "spa", "spd")},
              stats={"atk": 10, "def": 10, "spe": 99, "spa": 10, "spd": 10}, nature=0, personality=personality,
              friendship=70, is_egg=False)


def test_switch_ins_mark_a_bench_member_the_foe_one_shots():
    s = state(bmon(1, moves=(1,)), bmon(2, moves=(6, 1)))      # FakeCalc: Flamethrower 180%, Tackle 80% of max HP
    bench = [(1, _party_mon("GULL", 9, 14)), (2, _party_mon("TANK", 40, personality=8))]
    p = battle_preview(s, T, FakeCalc(), bench=bench)
    gull, tank = p["switch_ins"]
    assert gull["slot"] == 1 and gull["hp"] == "9/14" and "Flamethrower" in gull["warning"]
    assert [r["move"] for r in gull["theirs"]] == ["Flamethrower", "Tackle"] and "first" not in gull
    assert "Flamethrower" in tank["warning"] and set(tank["theirs"][0]) <= set(p["theirs"][0])


def test_switch_ins_take_zero_stages_and_warn_of_a_crit_ko():
    calc = FakeCalc()
    s = state(bmon(1, moves=(1,), boosts={"def": -6}), bmon(2, moves=(1,)))
    row = battle_preview(s, T, calc, bench=[(1, _party_mon("TANK", 40))])["switch_ins"][0]
    assert row["theirs"][0]["maxPct"] == 80 and "crit" in row["warning"]          # 80% plain, 120% on a crit
    assert any(d["boosts"]["def"] == 0 and d["curHP"] == 40 and a["species"] == "Combusken" for a, d, _, _ in calc.calls)


def test_switch_ins_leave_dead_members_out_and_a_lone_pokemon_gets_none():
    from types import SimpleNamespace as NS

    from pipeline.battle.actor import BattleActor
    a = BattleActor.__new__(BattleActor)
    active, dead, other = (NS(hp=10, is_egg=False, personality=p, species=3) for p in (1, 2, 3))
    dead.hp = 0
    a._party = lambda: [other, dead, active]
    assert [i for i, _ in a._bench((1, 3))] == [0]          # after a switch the active one can be any slot
    assert battle_preview(state(bmon(1), bmon(2)), T, FakeCalc(), bench=[])["switch_ins"] == []


def test_switch_ins_warn_when_a_foe_move_has_unknown_damage():
    from pipeline.battle.preview import CalcError

    class ErrCalc(FakeCalc):
        def calc(self, a, d, m, field=None):
            if m["overrides"]["type"] == "Fire":
                raise CalcError("calc failed")
            return super().calc(a, d, m, field)
    s = state(bmon(1, moves=(1,)), bmon(2, moves=(6, 4)))     # Flamethrower errors; Thunder Wave is status
    row = battle_preview(s, T, ErrCalc(), bench=[(1, _party_mon("TANK", 40))])["switch_ins"][0]
    assert row["warning"] == "damage of the foe's Flamethrower against TANK is unknown: not known to be safe"


def test_switch_warning_known_rows_are_safe_and_ko_and_unknown_both_show():
    from pipeline.battle.preview import switch_warning
    safe = [{"move": "Earthquake", "minPct": 0, "maxPct": 0, "critMaxPct": 0, "no_effect": "type immunity"},
            {"move": "Bite", "blocked": "Taunt"}, {"move": "Thunder Wave", "status": True}]
    assert switch_warning(safe, "TANK", 40, 40) is None
    w = switch_warning([{"move": "Surf", "maxPct": 120, "critMaxPct": 180},
                        {"move": "Return", "damage": "unknown"}], "TANK", 40, 40)
    assert "Surf can KO TANK in one hit" in w and "Return against TANK is unknown" in w
    assert "nothing is known" in switch_warning([], "TANK", 40, 40)


# -- screens whose end line was never read: the numbers per turn ------------------------------------------------
def _per_turn(line, turns=9):
    """The preview on each turn after `line` was read, the first one the turn after it was set."""
    t, out = tracker([line]), []
    for _ in range(turns):
        t.end_turn()
        s = state(bmon(1, moves=(1,)), bmon(2, moves=(1,)), t.field.export())
        s.conditions = t.export()
        out.append(battle_preview(s, T, FakeCalc()))
    return out


def test_our_reflect_halves_the_foes_hits_only_while_it_is_surely_up():
    ps = _per_turn("Reflect made your team stronger against physical moves!")
    full = battle_preview(state(bmon(1, moves=(1,)), bmon(2, moves=(1,))), T, FakeCalc())["theirs"][0]["maxPct"]
    assert [p["theirs"][0]["maxPct"] for p in ps] == [full / 2] * 4 + [full] * 5
    assert [p["field"]["screens"]["you"] for p in ps] == [["reflect"]] * 4 + [[]] * 5
    assert [p["field"].get("screens_may_be_over") for p in ps] == \
        [None] * 4 + [{"you": ["reflect"]}] * 3 + [None] * 2
    assert ["screens_note" in p["field"] for p in ps] == [False] * 4 + [True] * 3 + [False] * 2
    assert [p["conditions"]["you"].get("side", {}).get("reflect") for p in ps] == \
        ["≈4-7", "≈3-6", "≈2-5", "≈1-4", "≈0-3", "≈0-2", "≈0-1", None, None]


def test_the_foes_reflect_counts_against_our_hits_until_its_longest_length():
    ps = _per_turn("Reflect made the opposing team stronger against physical moves!")
    full = battle_preview(state(bmon(1, moves=(1,)), bmon(2, moves=(1,))), T, FakeCalc())["mine"][0]["maxPct"]
    assert [p["mine"][0]["maxPct"] for p in ps] == [full / 2] * 7 + [full] * 2
    assert [p["field"].get("screens_may_be_over") for p in ps] == \
        [None] * 4 + [{"foe": ["reflect"]}] * 3 + [None] * 2


def test_rain_that_may_be_over_is_shown_at_its_worse_for_us():
    from pipeline.battle.field import FieldTracker
    t = FieldTracker()
    t.feed("It started to rain!")
    seen = []
    for _ in range(5):
        t.end_turn()
        p = battle_preview(state(bmon(1, moves=(3,)), bmon(2, moves=(3,)), t.export()), T, FakeCalc())   # Water Gun
        seen.append((p["mine"][0]["minPct"], p["theirs"][0]["maxPct"], "the weather may also be none" in str(p)))
    dry = battle_preview(state(bmon(1, moves=(3,)), bmon(2, moves=(3,))), T, FakeCalc())
    mine, theirs = dry["mine"][0]["minPct"], dry["theirs"][0]["maxPct"]
    assert seen[3] == (mine * 1.5, theirs * 1.5, False) and seen[4] == (mine, theirs * 1.5, True)


@pytest.mark.parametrize("ability, attacks, defends", [
    ("Battery", {"battery": True}, {}), ("Friend Guard", {}, {"friend_guard": True}),
    ("Flower Gift", {"flower_gift": True}, {"flower_gift": True}), ("Fairy Aura", {}, {}), ("Beads of Ruin", {}, {})])
def test_a_partners_ability_counts_only_while_gastro_acid_is_not_on_it(ability, attacks, defends):
    ally = bmon(1, ability=ability)
    on = calc_field({}, "you", allies={"you": ally, "foe": ally})
    assert (on["attackerSide"], on["defenderSide"]) == (attacks, defends)
    assert bool({"isFairyAura", "isBeadsOfRuin"} & on.keys()) is not bool(attacks or defends)
    ally.volatile = {"gastro_acid": True}
    assert calc_field({}, "you", allies={"you": ally, "foe": ally}) == calc_field({}, "you")


def test_plus_and_flash_fire_under_gastro_acid():
    def on(mine, partner):
        specs = {"you": {}, "foe": {}}
        ability_specs(specs, {"you": mine, "foe": bmon(3, ability="")}, {"you": partner}, None, T)
        return specs["you"].get("abilityOn", False), specs["you"].get("_lowered")
    plus, off = bmon(1, ability="Plus"), bmon(1, ability="Minus", gastro_acid=True)
    assert on(plus, bmon(1, ability="Minus")) == (True, None)
    assert on(plus, off) == on(off, plus) == on(plus, None) == (False, None)
    assert on(bmon(1, ability="Flash Fire"), None)[1] == "flashfire"
    assert on(bmon(1, ability="Flash Fire", gastro_acid=True), None) == (False, None)


def test_an_unread_ability_may_multiply_the_hit_a_suppressed_one_does_not():
    plain, unread = bmon(1), bmon(1, ability="")
    for suppressed in (bmon(1, ability="Sniper", gastro_acid=True), bmon(1, ability="", gastro_acid=True)):
        assert other_chain(suppressed, plain, None) is False and other_chain(plain, suppressed, None) is False
    assert other_chain(unread, plain, None) and other_chain(plain, unread, None)
    assert other_chain(bmon(1, ability="Sniper"), plain, None)


def test_gastro_acid_read_from_the_text_reaches_the_calc_and_the_rows():
    s = state(bmon(1, moves=(1,)), bmon(2, moves=(1,), ability="Shell Armor"))
    calc = FakeCalc()
    assert battle_preview(s, T, calc)["mine"][0]["crit_chance"] == 0 and calc.calls[0][1]["ability"] == "Shell Armor"
    s.conditions = tracker(["Foe COMBUSKEN's ability\nwas suppressed!"]).export()
    calc = FakeCalc()
    assert battle_preview(s, T, calc)["mine"][0]["crit_chance"] > 0
    assert {c[1]["ability"] for c in calc.calls if c[1]["species"] == "Combusken"} == {"Ball Fetch"}


# -- Future Sight / Doom Desire ---------------------------------------------------------------
@pytest.fixture
def late_moves(monkeypatch):
    from pipeline.rom.tables import Move
    from tests import test_preview as tp
    monkeypatch.setitem(tp.MOVES, 80, Move(80, "Future Sight", 15, 1, 20, 100, 10, effect_name="EFFECT_FUTURE_SIGHT"))
    monkeypatch.setitem(tp.MOVES, 81, Move(81, "Doom Desire", 9, 1, 30, 100, 5, effect_name="EFFECT_FUTURE_SIGHT"))


FORESAW = "Foe COMBUSKEN foresaw\nan attack!"


def _late(lines=(), turns=0, foe_moves=(80, 81), hp=40, gen=9, **kw):
    from pipeline.battle.mechanics import rules_for
    s = state(bmon(1, moves=(80,), hp=hp), bmon(2, moves=foe_moves))
    t = tracker(lines, **kw)
    for _ in range(turns):
        t.end_turn()
    s.conditions = t.export()
    return battle_preview(s, T, FakeCalc(), rules=rules_for({"gen": gen}))


def _delayed_warns(p):
    return [w for w in p["warnings"] if "lands at the end of" in w]


def test_future_sight_does_nothing_this_turn_and_shows_its_delayed_numbers(late_moves):
    p = _late(hp=10)
    for row, top in ((p["mine"][0], 40), (p["theirs"][0], 40), (p["theirs"][1], 60)):
        assert (row["minPct"], row["maxPct"], row["critMaxPct"], row["expected_pct"], row["ko"]) == (0, 0, 0, 0, None)
        assert (row["delayed"]["maxPct"], row["delayed"]["critMaxPct"]) == (top, top * 1.5)
        assert "second turn after this one" in row["why"] and "kills_on_rolls" not in row
    assert "OHKO" in p["theirs"][1]["delayed"]["ko"]
    assert "delayed_hit" not in p and not any("can KO" in w for w in p["warnings"])


def test_gen_3_fixes_the_damage_at_use_and_never_crits(late_moves):
    row = _late(gen=3)["theirs"][0]
    assert row["delayed"]["maxPct"] == 40 and not any(k.startswith("crit") for k in row["delayed"])
    assert "fixed when it is used" in row["why"] and "as things stand now" in _late()["theirs"][0]["why"]


@pytest.mark.parametrize("line, move, top", [(FORESAW, "Future Sight", 40.0),
                                             ("Foe COMBUSKEN chose\nDoom Desire as its destiny!", "Doom Desire", 60.0)])
def test_a_pending_hit_is_shown_until_it_lands(late_moves, line, move, top):
    for turns, when in ((1, "the next turn"), (2, "this turn")):
        p = _late([line], turns)
        d = p["delayed_hit"]
        assert (d["move"], d["turns"], d["maxPct"], d["critMaxPct"]) == (move, 3 - turns, top, top * 1.5)
        (w,) = _delayed_warns(p)
        assert f"the foe's {move} lands at the end of {when}" in w and f"{top}% of your Torchic's max HP" in w
    assert not any("ends after this turn" in w for w in p["warnings"])
    assert "OHKO" in _delayed_warns(_late([line], 2, hp=10))[0]
    p = _late([line, f"TORCHIC took the\n{move} attack!"], 2)
    assert "delayed_hit" not in p and _delayed_warns(p) == [] and "fails" not in p["theirs"][0]


def test_a_pending_hit_of_a_user_that_left_or_of_gen_3_has_unknown_damage(late_moves):
    for p, why in ((_late([FORESAW.replace("COMBUSKEN", "RATTATA")], 2, foe="Rattata"), "not on the field"), (_late([FORESAW], 2, foe_moves=(1,)), "not read"),
                   (_late([FORESAW], 2, gen=3), "fixed when the move was used")):
        d = p["delayed_hit"]
        assert d["damage"] == "unknown" and "maxPct" not in d and why in d["why"], d
        assert "damage unknown" in _delayed_warns(p)[0] and "not known to be safe" in _delayed_warns(p)[0]


def test_a_second_future_sight_fails_while_one_is_on_its_way(late_moves):
    p = _late([FORESAW], 1)
    assert all("already on its way" in r["fails"] for r in p["theirs"]) and "fails" not in p["mine"][0]
    p = _late(["TORCHIC foresaw\nan attack!"], 1)
    assert "already on its way" in p["mine"][0]["fails"] and "fails" not in p["theirs"][0] and "delayed_hit" not in p


def test_a_bench_pokemon_is_warned_of_the_pending_hit(late_moves):
    from types import SimpleNamespace as NS

    from pipeline.battle.mechanics import rules_for
    from pipeline.battle.preview import switch_ins
    from tests.test_preview import STAT_KEYS
    m = NS(species=1, level=20, hp=40, max_hp=40, moves=[1], pp=[10], status=0, ability_slot=0, nickname="Gull", held_item=0,
           stats={k: 40 for k in STAT_KEYS}, personality=5, nature=0, ivs={k: 31 for k in ("hp", *STAT_KEYS)}, evs={}, friendship=70)
    s, t = state(bmon(1), bmon(2, moves=(80,))), tracker([FORESAW])
    t.end_turn(), t.end_turn()
    (row,) = switch_ins(s, T, FakeCalc(), [(1, m)], rules_for({"gen": 9}), t.export())
    assert "Future Sight lands at the end of this turn" in row["warning"] and "40.0% of your Gull" in row["warning"], row


def test_a_foe_setup_move_names_no_future_sight_as_its_best_hit(late_moves):
    p = _late(foe_moves=(7, 80))                         # Swords Dance, then only a hit that lands two turns later
    assert "best" not in p["theirs"][0]["if_used"] and not any("setup move" in w for w in p["warnings"]), p["theirs"][0]


def test_a_foe_in_the_air_has_its_landing_line_and_no_one_hit_ko_line():
    s = state(bmon(1, hp=10), bmon(2, moves=(12, 1)))
    assert any(" in one hit at " in w for w in battle_preview(s, T, FakeCalc())["warnings"])
    s.conditions = tracker(["Foe COMBUSKEN used Fly!", "Foe COMBUSKEN flew up high!"]).export()
    assert s.conditions.has("foe", "semi_invulnerable")
    assert not any(" in one hit at " in w for w in battle_preview(s, T, FakeCalc())["warnings"])
