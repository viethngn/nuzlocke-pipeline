from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from pipeline.battle.preview_doubles import doubles_preview
from pipeline.calc.service import CalcError
from pipeline.battle.seats import MOVE_TARGET as T
from pipeline.battle.state import BattleMon, FieldState
from pipeline.rom.tables import TYPE_NAMES, Move
from tests.test_preview import SPECIES, FakeCalc, FakeTables, fld

NORMAL, GROUND, ROCK = 1, 5, 6
PHYS, STAT = 0, 2
MOVES = {
    1: Move(1, "Tackle", NORMAL, PHYS, 40, 100, 35, effect_name="EFFECT_HIT", target=T["selected"],
            flags={"contact"}),
    2: Move(2, "Earthquake", GROUND, PHYS, 100, 100, 10, effect_name="EFFECT_HIT", target=T["foes_and_ally"]),
    3: Move(3, "Rock Slide", ROCK, PHYS, 75, 90, 10, effect_name="EFFECT_HIT", target=T["both"]),
    4: Move(4, "Swords Dance", NORMAL, STAT, 0, 0, 20, effect_name="EFFECT_ATTACK_UP_2", target=T["user"]),
    5: Move(5, "Pound", NORMAL, PHYS, 30, 100, 35, effect_name="EFFECT_HIT", target=T["selected"]),
    6: Move(6, "Scratch", NORMAL, PHYS, 22, 100, 35, effect_name="EFFECT_HIT", target=T["selected"]),
}


class Tables(FakeTables):
    def move(self, i): return MOVES[i]


TB = Tables()


def mon(name, moves=(1,), hp=40, spe=50, pv=0):
    mv = [{"id": i, "name": MOVES[i].name, "pp": 10, "type": TYPE_NAMES[MOVES[i].type],
           "category": {0: "Physical", 2: "Status"}[MOVES[i].category], "power": MOVES[i].power,
           "accuracy": MOVES[i].accuracy} for i in moves]
    return BattleMon(species_id=3, name="Fakemon", level=20, hp=hp, max_hp=40,
                     status={"name": None, "sleep_turns": 0, "toxic_counter": 0}, types=["Normal"], ability="",
                     stats={"atk": 40, "def": 40, "spe": spe, "spa": 40, "spd": 40},
                     boosts={k: 0 for k in ("atk", "def", "spe", "spa", "spd", "acc", "eva")}, moves=mv,
                     item=None, nature="Hardy", ivs={k: 31 for k in ("hp", "atk", "def", "spe", "spa", "spd")},
                     nickname=name, personality=pv)


def field_state(left=None, foe_left=None, right=None, foe_right=None, fmt="double"):
    return FieldState(format=fmt, is_trainer=True,
                      battlers=[left or mon("Gale", (1, 2, 3, 4)), foe_left or mon("FoeA"),
                                right or mon("Knot"), foe_right or mon("FoeB")],
                      party_slots=[0, None, 1, None], two_opponents=False, field=fld())


def preview(fs, **kw):
    kw.setdefault("screens", {"picker", "show_targets", "show_field"})
    return doubles_preview(fs, TB, FakeCalc(), **kw)


def _row(out, pos, move):
    return next(r for r in out["mine"][pos] if r["move"] == move)


def test_mine_per_seat_vs_both_foes():
    out = preview(field_state())
    assert set(out["mine"]) == {"left", "right"}
    tackle = _row(out, "left", "Tackle")
    assert set(tackle["vs"]) == {"foe_left", "foe_right", "ally"}
    assert tackle["needs_target"] is True and tackle["screen"] == "picker"
    assert tackle["vs"]["foe_left"]["maxPct"] == 80


def test_spread_row_hits_ally():
    eq = _row(preview(field_state()), "left", "Earthquake")
    assert eq["spread"] is True and eq["needs_target"] is False
    assert "ally" in eq["vs"] and set(eq["vs"]) == {"foe_left", "foe_right", "ally"}


CALC_SPREAD = {"Earthquake", "Rock Slide", "Pound"}   # the fake calc's own move data: Pound spread on purpose


class SpreadCalc(FakeCalc):
    """Like @smogon/calc: in Doubles a move whose target (the override, else the calc's own data) is spread
    is x0.75; Reflect is 2/3 in Doubles, 1/2 in Singles."""
    def calc(self, a, d, m, field=None):
        f = field or {}
        dbl = f.get("gameType") == "Doubles"
        r = super().calc(a, d, m, {**f, "defenderSide": {}})
        k = 1.0
        tgt = m["overrides"].get("target") or ("allAdjacentFoes" if m["name"] in CALC_SPREAD else "normal")
        if dbl and tgt in ("allAdjacent", "allAdjacentFoes"):
            k *= 0.75
        if (m["overrides"]["category"] == "Physical" and (f.get("defenderSide") or {}).get("reflect")
                and not m.get("isCrit")):
            k *= 2 / 3 if dbl else 0.5
        return {**r, "minPct": r["minPct"] * k, "maxPct": r["maxPct"] * k}


def test_spread_damage_only_when_two_are_hit():
    two = doubles_preview(field_state(), TB, SpreadCalc(), screens={"picker"})
    assert _row(two, "left", "Earthquake")["vs"]["foe_left"]["maxPct"] == 150
    one = doubles_preview(field_state(right=mon("Knot", hp=0), foe_right=mon("FoeB", hp=0)), TB, SpreadCalc(),
                          screens={"picker"})
    assert _row(one, "left", "Earthquake")["vs"]["foe_left"]["maxPct"] == 200


def test_screen_not_discovered_marked():
    out = preview(field_state(), screens={"picker"})
    assert _row(out, "left", "Rock Slide")["refused"].startswith("not_discovered")
    assert "refused" not in _row(out, "left", "Tackle")
    assert "refused" not in _row(out, "left", "Swords Dance")


def test_target_overrides_follow_the_game():
    MOVES.setdefault(108, Move(108, "Curse", 8, STAT, 0, 0, 10, effect_name="EFFECT_CURSE", target=T["selected"]))
    MOVES.setdefault(109, Move(109, "Expanding Force", 14, PHYS, 80, 100, 10,
                               effect_name="EFFECT_EXPANDING_FORCE", target=T["selected"]))
    fs = field_state(left=mon("Gale", (1, 108, 109)))
    out = preview(replace(fs, field=fld(terrain="psychic")))
    curse, ef = _row(out, "left", "Curse"), _row(out, "left", "Expanding Force")
    assert curse["screen"] is None and curse["needs_target"] is False and set(curse["vs"]) == {"self"}
    assert ef["screen"] == "show_targets" and ef["spread"] is True and set(ef["vs"]) == {"foe_left", "foe_right"}
    ef = _row(preview(replace(fs, field=fld(known=False))), "left", "Expanding Force")
    assert "unknown" in ef["refused"] and ef["needs_target"] is True     # the move data's own target, refused


def test_theirs_cover_both_of_ours():
    out = preview(field_state())
    assert set(out["theirs"]) == {"foe_left", "foe_right"}
    for rows in out["theirs"].values():
        assert set(rows[0]["vs"]) == {"left", "right"}


def test_double_ko_warning():
    out = preview(field_state(foe_left=mon("FoeA", (5,)), foe_right=mon("FoeB", (5,))))
    hits = [w for w in out["warnings"] if "together" in w]
    assert any("FoeA" in w and "FoeB" in w and "Gale" in w for w in hits)
    # one foe at 60% does not warn
    one = preview(field_state(foe_left=mon("FoeA", (5,)), foe_right=mon("FoeB", (5,), hp=0)))
    assert not [w for w in one["warnings"] if "together" in w]


def test_order_lists_four():
    out = preview(field_state(right=mon("Knot", spe=90), foe_right=mon("FoeB", spe=10)))
    assert [o["pos"] for o in out["order"]][0] == "right"
    assert [o["pos"] for o in out["order"]][-1] == "foe_right"
    assert len(out["order"]) == 4 and {"pos", "name", "speed"} <= set(out["order"][0])
    tr = preview(replace(field_state(right=mon("Knot", spe=90), foe_right=mon("FoeB", spe=10)),
                         field=fld(trick_room=3)))
    assert tr["order"][0]["pos"] == "foe_right"


def test_partner_block_marked_not_ours():
    out = preview(field_state(fmt="partner"))
    assert "right" not in out["mine"] and set(out["mine"]) == {"left"}
    assert out["partner"]["not_ours"] is True
    assert set(out["partner"]["moves"][0]["vs"]) == {"foe_left", "foe_right"}
    assert out["format"] == "partner"
    assert set(out["theirs"]["foe_left"][0]["vs"]) == {"left", "right"}


def _party(slot, name, hp=40):
    return NS(species=1, level=20, hp=hp, max_hp=40, status=0, ability_slot=0, moves=[1], pp=[35],
              stats={"atk": 40, "def": 40, "spe": 40, "spa": 40, "spd": 40}, held_item=0, personality=slot,
              nature=0, ivs={k: 31 for k in ("hp", "atk", "def", "spe", "spa", "spd")}, nickname=name,
              friendship=70, evs={})


def test_switch_ins_exclude_partner_slots():
    bench = [(2, _party(2, "Tide")), (3, _party(3, "Borrowed"))]
    out = preview(field_state(fmt="partner"), bench=bench, partner_slots={3, 4, 5})
    assert [s["slot"] for s in out["switch_ins"]] == [2]
    s = out["switch_ins"][0]
    assert set(s["theirs"]) == {"foe_left", "foe_right"} and s["name"] == "Tide"
    # Tackle 80% x2 vs a 10/40 HP switch-in: a warning naming the foe
    low = preview(field_state(), bench=[(2, _party(2, "Tide", hp=10))])["switch_ins"][0]
    assert "foe_left" in low["warning"]


def test_switch_ins_start_from_the_hp_after_entry_hazards():
    from tests.test_conditions_preview import ROCKS, tracker
    fs = field_state()
    fs.conditions = tracker([ROCKS]).export()
    full, low = preview(fs, bench=[(2, _party(2, "Tide")), (3, _party(3, "Ebb", hp=10))])["switch_ins"]
    assert full["entry"]["damage"] == 10 and full["hp"] == "30/40"           # Fire: Rock is 2x of 1/8
    assert low["hp"] == "0/40" and low["warning"].startswith("Ebb faints on entry: Stealth Rock: -10")


def test_empty_position_has_no_rows():
    out = preview(field_state(right=mon("Knot", hp=0), foe_right=mon("FoeB", hp=0)))
    assert set(out["mine"]) == {"left"}
    assert set(out["theirs"]) == {"foe_left"}
    assert set(_row(out, "left", "Earthquake")["vs"]) == {"foe_left"}
    assert set(out["theirs"]["foe_left"][0]["vs"]) == {"left"}
    assert {o["pos"] for o in out["order"]} == {"left", "foe_left"}
    assert any("RAM only" in n for n in out["notes"])


def _vs(out, foe, move, pos):
    return next(r for r in out["theirs"][foe] if r["move"] == move)["vs"][pos]


def test_foe_spread_vs_ours_full_number_with_spread_extra():
    fs = field_state(foe_left=mon("FoeA", (3,)))
    out = doubles_preview(fs, TB, SpreadCalc(), screens={"picker"})
    for pos in ("left", "right"):
        r = _vs(out, "foe_left", "Rock Slide", pos)
        assert r["maxPct"] == 150 and r["spreadPct"][1] == 112.5
    # our right fainted: Rock Slide hits the survivor at full damage, no spread number
    one = doubles_preview(replace(fs, battlers=[fs.battlers[0], fs.battlers[1], mon("Knot", hp=0), fs.battlers[3]]),
                          TB, SpreadCalc(), screens={"picker"})
    r = _vs(one, "foe_left", "Rock Slide", "left")
    assert r["maxPct"] == 150 and "spreadPct" not in r


def test_rom_single_target_not_reduced_even_if_calc_thinks_spread():
    out = doubles_preview(field_state(left=mon("Gale", (5,)), foe_left=mon("FoeA", (5,))), TB, SpreadCalc(),
                          screens={"picker"})
    assert _vs(out, "foe_left", "Pound", "left")["maxPct"] == 60
    assert _row(out, "left", "Pound")["vs"]["foe_left"]["maxPct"] == 60
    assert _row(out, "left", "Pound")["vs"]["ally"]["maxPct"] == 60


def test_our_spread_reduced_vs_foes_full_vs_ally():
    out = doubles_preview(field_state(), TB, SpreadCalc(), screens={"picker"})
    rs = _row(out, "left", "Rock Slide")["vs"]["foe_left"]
    assert rs["maxPct"] == 112.5 and rs["fullPct"][1] == 150
    ally = _row(out, "left", "Earthquake")["vs"]["ally"]
    assert ally["maxPct"] == 200 and ally["spreadPct"][1] == 150


def test_screens_against_us_at_doubles_value():
    fs = replace(field_state(foe_left=mon("FoeA", (3,))), field=fld(side={"you": {"reflect": True}, "foe": {}}))
    out = doubles_preview(fs, TB, SpreadCalc(), screens={"picker"}, bench=[(2, _party(2, "Tide"))])
    assert abs(_vs(out, "foe_left", "Rock Slide", "left")["maxPct"] - 100) < 1e-6        # 150 x 2/3, not x 1/2
    tackle = next(r for r in out["switch_ins"][0]["theirs"]["foe_right"] if r["move"] == "Tackle")
    assert abs(tackle["maxPct"] - 80 * 2 / 3) < 1e-6


def test_a_screen_that_may_be_over_is_over_for_us_and_up_for_the_foes_in_doubles():
    from pipeline.battle.field import FieldTracker
    t = FieldTracker()
    t.feed("Reflect made your team stronger against physical moves!")
    t.feed("Reflect made the opposing team stronger against physical moves!")

    def shown(turns):
        for _ in range(turns):
            t.end_turn()
        out = doubles_preview(replace(field_state(), field=t.export()), TB, SpreadCalc(), screens={"picker"})
        return (round(_row(out, "left", "Tackle")["vs"]["foe_left"]["maxPct"], 1),
                round(_vs(out, "foe_left", "Tackle", "left")["maxPct"], 1), out["field"].get("screens_may_be_over"))
    assert shown(4) == (53.3, 53.3, None)
    assert shown(1) == (53.3, 80, {"you": ["reflect"], "foe": ["reflect"]})
    assert shown(3) == (80, 80, None)


class ErrCalc(SpreadCalc):
    def calc(self, a, d, m, field=None):
        if m["name"] == "Pound":
            raise CalcError("no such move")
        return super().calc(a, d, m, field)


def test_together_warning_when_damage_unknown():
    out = preview(field_state(foe_left=mon("FoeA", (6,)), foe_right=mon("FoeB", ())))
    w = " ".join(out["warnings"])
    assert "together" in w and "not known to be safe" in w and "Gale" in w
    assert "foe_right: the foe's moves are unread" in w
    err = doubles_preview(field_state(foe_left=mon("FoeA", (6,)), foe_right=mon("FoeB", (5,))), TB, ErrCalc(),
                          screens={"picker"})
    assert any("together" in x and "not known to be safe" in x for x in err["warnings"])


def test_together_warning_crit_case():
    out = preview(field_state(foe_left=mon("FoeA", (6,)), foe_right=mon("FoeB", (6,))))   # 44% + 44%; crits 66%
    w = [x for x in out["warnings"] if "together" in x and "Gale" in x]
    assert w and all("critical" in x for x in w)


def test_partner_move_that_hits_us():
    out = preview(field_state(fmt="partner", right=mon("Ally", (2,))))
    eq = out["partner"]["moves"][0]
    assert eq["vs"]["left"]["maxPct"] == 200
    assert any("Earthquake" in w and "Gale" in w and "KO" in w for w in out["warnings"])


def test_order_marks_speed_ties():
    out = preview(field_state(right=mon("Knot", spe=90)))
    tie = {o["pos"]: o.get("tie", False) for o in out["order"]}
    assert tie == {"right": False, "left": True, "foe_left": True, "foe_right": True}
    assert any("tie" in n for n in out["notes"])


class BenchErrCalc(SpreadCalc):
    def calc(self, a, d, m, field=None):
        if a["level"] == 30 and d["level"] == 25:
            raise RuntimeError("boom")
        return super().calc(a, d, m, field)


def test_switch_in_error_kept_per_foe():
    p = _party(2, "Tide")
    p.level = 25
    fs = field_state(foe_right=replace(mon("FoeB"), level=30))
    s = doubles_preview(fs, TB, BenchErrCalc(), screens={"picker"}, bench=[(2, p)])["switch_ins"][0]
    assert s["slot"] == 2 and s["name"] == "Tide"
    assert isinstance(s["theirs"]["foe_left"], list) and "error" in s["theirs"]["foe_right"]
    assert "not known to be safe" in s["warning"]


def test_partner_slots_default_in_partner_format():
    bench = [(2, _party(2, "Tide")), (3, _party(3, "Borrowed"))]
    assert [s["slot"] for s in preview(field_state(fmt="partner"), bench=bench)["switch_ins"]] == [2]
    assert [s["slot"] for s in preview(field_state(), bench=bench)["switch_ins"]] == [2, 3]


def test_trick_room_flips_order():
    fs = field_state(right=mon("Knot", spe=90), foe_right=mon("FoeB", spe=10))
    tr = preview(replace(fs, field=fld(trick_room=True)))
    assert [o["pos"] for o in tr["order"]][0] == "foe_right" and [o["pos"] for o in tr["order"]][-1] == "right"


def test_tailwind_on_our_side_doubles_both_of_ours():
    fs = field_state(left=mon("Gale", spe=30), right=mon("Knot", spe=30), foe_left=mon("FoeA", spe=50),
                     foe_right=mon("FoeB", spe=50))
    out = preview(replace(fs, field=fld(side={"you": {"tailwind": True}, "foe": {}})))
    assert {o["pos"] for o in out["order"][:2]} == {"left", "right"}


def test_pair_sides_follow_each_battler():
    fs = replace(field_state(), field=fld(side={"you": {"reflect": True}, "foe": {"light_screen": True}}))
    assert fs.pair(0, 1).field["side"] == {"you": {"reflect": True}, "foe": {"light_screen": True}}
    assert fs.pair(0, 2).field["side"] == {"you": {"reflect": True}, "foe": {"reflect": True}}   # the ally
    assert fs.pair(1, 0).field["side"] == {"you": {"light_screen": True}, "foe": {"reflect": True}}


def test_field_unknown_said_in_doubles():
    out = preview(replace(field_state(), field=fld(source="none", known=False)))
    assert out["field_known"] is False and out["field"]["note"] == "field unknown"


def test_unknown_foe_ability_bounds_its_rows_against_each_seat():
    foe = replace(mon("FoeA", (1,)), ability="Water Power")
    out = preview(field_state(foe_left=foe))
    for pos in ("left", "right"):
        r = out["theirs"]["foe_left"][0]["vs"][pos]
        assert r["ability_unmodelled"] == "Water Power" and r["could_be_up_to"] == round(r["maxPct"] * 2, 1)
    assert all("ability_unmodelled" not in r["vs"][p] for r in out["theirs"]["foe_right"] for p in ("left", "right"))


def test_together_warning_uses_the_unmodelled_ability_bound():
    plain = preview(field_state(foe_left=mon("FoeA", (5,)), foe_right=mon("FoeB", (4,))))    # Pound 60%, crit 90%
    assert not [w for w in plain["warnings"] if "together" in w]
    foe = replace(mon("FoeA", (5,)), ability="Water Power")                                  # up to 90%, crit 135%
    out = preview(field_state(foe_left=foe, foe_right=mon("FoeB", (4,))))
    assert any("together" in w and "Gale" in w for w in out["warnings"])


def test_growing_moves_carry_their_keys_in_doubles():
    MOVES.setdefault(110, Move(110, "Rollout", ROCK, PHYS, 30, 90, 20, effect_name="EFFECT_ROLLOUT",
                               target=T["selected"]))
    out = preview(field_state(left=mon("Gale", (110,)), foe_left=mon("FoeA", (110,))))
    assert _row(out, "left", "Rollout")["vs"]["foe_left"]["grows_to"] > 0
    foe = out["theirs"]["foe_left"][0]["vs"]["left"]
    assert foe["power_assumed"].startswith("x16") and foe["grows_to"] > 0   # no per-battler text: unknown streak


def test_our_rows_carry_self_damage_against_a_contact_punishing_foe():
    out = preview(field_state(foe_left=replace(mon("FoeA"), ability="Rough Skin")))
    vs = _row(out, "left", "Tackle")["vs"]
    assert vs["foe_left"]["self_damage_pct"] == 12.5 and "Rough Skin" in vs["foe_left"]["self_damage_why"]
    assert "self_damage_pct" not in vs["foe_right"]
    assert all("self_damage_pct" not in v for r in out["theirs"].values() for m in r for v in m["vs"].values())


def test_ranged_and_unknown_foe_moves_in_doubles():
    MOVES.setdefault(111, Move(111, "Magnitude", GROUND, PHYS, 1, 100, 30, effect_name="EFFECT_MAGNITUDE",
                               target=T["foes_and_ally"]))
    MOVES.setdefault(112, Move(112, "Beat Up", NORMAL, PHYS, 1, 100, 10, effect_name="EFFECT_BEAT_UP",
                               target=T["selected"]))
    out = preview(field_state(foe_left=mon("FoeA", (111,)), foe_right=mon("FoeB", (112,))))
    r = out["theirs"]["foe_left"][0]["vs"]["left"]
    assert r["minPct"] < r["maxPct"] and r["why"] == "power rolls 10-150" and "damage" not in r
    unknown = [w for w in out["warnings"] if "Beat Up" in w and "unknown" in w and "together" not in w]
    assert unknown == ["foe_right: damage of the foe's Beat Up against your Gale is unknown: not known to be safe",
                       "foe_right: damage of the foe's Beat Up against your Knot is unknown: not known to be safe"]


def test_a_calling_foe_move_is_unknown_in_doubles():
    MOVES.setdefault(113, Move(113, "Metronome", NORMAL, STAT, 0, 0, 10, effect_name="EFFECT_METRONOME",
                               target=T["user"]))
    out = preview(field_state(foe_left=mon("FoeA", (113,))))
    r = out["theirs"]["foe_left"][0]["vs"]["left"]
    assert r["damage"] == "unknown" and "status" not in r and "works" not in r
    assert "foe_left: damage of the foe's Metronome against your Gale is unknown: not known to be safe" \
        in out["warnings"]


def test_foe_setup_row_carries_if_used_in_doubles():
    MOVES.setdefault(114, Move(114, "Dragon Dance", 15, STAT, 0, 0, 20, effect_name="EFFECT_DRAGON_DANCE",
                               target=T["user"]))
    out = preview(field_state(foe_left=mon("FoeA", (114, 1))))
    dd = out["theirs"]["foe_left"][0]
    assert dd["move"] == "Dragon Dance"
    assert all(v["if_used"]["boosts"] == {"atk": 1, "spe": 1} and v["if_used"]["best"]["move"] == "Tackle"
               for v in dd["vs"].values())


def test_suppressed_weather_takes_the_larger_foe_number_in_doubles():
    MOVES.setdefault(115, Move(115, "Fire Punch", 11, PHYS, 75, 100, 15, effect_name="EFFECT_HIT",
                               target=T["selected"]))
    fs = field_state(foe_left=mon("FoeA", (115,)))
    fs = replace(fs, field=fld(weather="rain", weather_suppressed=True))
    out = preview(fs)
    r = out["theirs"]["foe_left"][0]["vs"]["left"]
    assert r["maxPct"] == 150 and "suppressed" in r["weather_uncertain"]       # not the halved 75
    assert any("effects may be off" in w for w in out["warnings"])


def test_together_ko_counts_a_row_with_numbers_and_an_error():
    from pipeline.battle.preview_doubles import _together
    theirs = {"foe_left": [{"move": "Ember", "maxPct": 60, "critMaxPct": 90, "error": "with the weather: boom"}],
              "foe_right": [{"move": "Tackle", "maxPct": 50, "critMaxPct": 75}]}
    w = _together(theirs, {"foe_left": "FoeA", "foe_right": "FoeB"}, "Gale", 40, 40)
    assert "together can KO" in w and "Ember" in w
    theirs["foe_right"][0].update(maxPct=5, critMaxPct=7)     # no KO: the error row is still unknown
    assert "not known to be safe" in _together(theirs, {"foe_left": "FoeA", "foe_right": "FoeB"}, "Gale", 40, 40)



# -- a hidden battler in a double battle (audit 3-preview #9) ----------------------------------------------------
QUAKELET = 70
MOVES.setdefault(QUAKELET, Move(QUAKELET, "Quakelet", GROUND, PHYS, 20, 100, 10, effect_name="EFFECT_EARTHQUAKE",
                                target=T["foes_and_ally"], flags={"damages_underground"}))


def test_our_spread_move_into_our_hidden_ally_warns_at_the_doubled_number_unless_it_surfaced_first():
    """40% to our ally at 30/40 HP is no KO; x2 (the ally is still underground) is 32 HP: a KO."""
    for spe, warned in ((50, True), (40, True), (60, False)):      # a tie, we act first, the ally acts first
        ally = mon("Knot", hp=30, spe=spe)
        ally.volatile = {"semi_invulnerable": "underground"}
        out = preview(field_state(left=mon("Gale", (QUAKELET,), spe=50), right=ally))
        assert any("Quakelet hits your Knot too and can KO" in w for w in out["warnings"]) is warned, spe


def test_full_pct_carries_the_x2_when_the_order_is_uncertain():
    foe = mon("FoeA", spe=50)
    foe.volatile = {"semi_invulnerable": "underground"}
    r = _row(preview(field_state(left=mon("Gale", (QUAKELET,), spe=50), foe_left=foe)), "left", "Quakelet")
    v = r["vs"]["foe_left"]
    assert v["fullPct"] == [34.0, 40.0] and v["fullPct_x2_if_you_move_first"] == [68.0, 80.0]
    assert "x2_if_you_move_first" in v


# -- final fix wave: the unmodelled-ability bound in doubles ----------------------------------------------------

def test_a_foe_bound_that_can_ko_one_of_ours_is_warned_in_doubles():
    foe = replace(mon("FoeA", (5,)), ability="Water Power")          # Pound 60%, bound 120%
    out = preview(field_state(left=mon("Gale", hp=30), foe_left=foe))
    hits = [w for w in out["warnings"] if "Pound can KO your Gale" in w and "Water Power" in w]
    assert len(hits) == 1 and hits[0].startswith("foe_left: ")        # once, by switch_warning (no singles repeat)
    assert "Water Power" in _vs(out, "foe_left", "Pound", "left")["ko"]


def test_our_spread_move_with_an_unmodelled_ability_is_bounded_against_our_ally_only():
    """Quakelet 40%, crit 60% to the ally at 36/40 HP: no KO; the 2x bound (80% = 32 HP) neither; the 2x crit bound
    (120% = 48 HP) can KO it."""
    gale = replace(mon("Gale", (QUAKELET,)), ability="Water Power")
    out = preview(field_state(left=gale, right=mon("Knot", hp=36)))
    r = _row(out, "left", "Quakelet")
    assert r["vs"]["ally"]["could_be_up_to"] == 80.0 and r["vs"]["ally"]["crit_could_be_up_to"] == 120.0
    assert "could_be_up_to" not in r["vs"]["foe_left"]                 # our rows against the foe are never raised
    assert any("with a critical hit, your Gale's Quakelet hits your Knot too and can KO" in w for w in out["warnings"])
    plain = preview(field_state(left=mon("Gale", (QUAKELET,)), right=mon("Knot", hp=36)))
    assert not any("hits your Knot too" in w for w in plain["warnings"])


def test_together_names_a_foe_whose_damage_is_unknown():
    from pipeline.battle.preview_doubles import _together
    theirs = {"foe_left": [{"move": "Beat Up", "damage": "unknown"}],
              "foe_right": [{"move": "Tackle", "maxPct": 100, "critMaxPct": 150}]}
    w = _together(theirs, {"foe_left": "FoeA", "foe_right": "FoeB"}, "Gale", 40, 40)
    assert "FoeA (damage unknown) and FoeB (Tackle) together can KO" in w


def test_together_judges_a_switch_in_at_its_hp_after_entry_hazards():
    """Scratch 44% x2 = 35.2 HP: no KO on 40 HP, a KO on the 30 left after Stealth Rock."""
    from tests.test_conditions_preview import ROCKS, tracker
    fs = field_state(foe_left=mon("FoeA", (6,)), foe_right=mon("FoeB", (6,)))
    s = preview(fs, bench=[(2, _party(2, "Tide"))])["switch_ins"][0]
    assert s["warning"].startswith("with critical hits, ") and "at 40/40 HP" in s["warning"]     # only crits
    fs.conditions = tracker([ROCKS]).export()
    s = preview(fs, bench=[(2, _party(2, "Tide"))])["switch_ins"][0]
    assert s["warning"] == "the foe's FoeA (Scratch) and FoeB (Scratch) together can KO Tide at 30/40 HP"


def test_facts_per_position_with_item_notes_and_on_switch_ins():
    foe = replace(mon("FoeA"), ability="Simple", types=["Water", "Dark"])
    out = preview(field_state(foe_left=foe), bench=[(2, _party(2, "Tide"))])
    assert set(out["facts"]) == {"left", "right", "foe_left", "foe_right"}
    assert out["facts"]["foe_left"] == {"types": ["Water", "Dark"], "ability": "Simple", "item": None}
    assert out["item_notes"] == {"foe_left": ["Simple: stat changes doubled"]}
    foe.volatile = {"gastro_acid": True}       # its ability is still shown, the note on it is not
    off = preview(field_state(foe_left=foe))
    assert off["facts"]["foe_left"]["ability"] == "Simple" and "item_notes" not in off
    assert out["switch_ins"][0]["facts"]["types"] == ["Fire"]      # species 1, Torchic
    assert out["field"]["source"] == "text"


def test_our_spread_row_counter_bound_is_the_full_hit():
    """The other foe may faint first: the Counter holder then takes our full hit, so `countered` is from it."""
    MOVES[7] = Move(7, "Snarl Slide", ROCK, PHYS, 20, 100, 10, effect_name="EFFECT_HIT", target=T["both"])
    MOVES[8] = Move(8, "Counter", NORMAL, PHYS, 1, 100, 20, effect_name="EFFECT_COUNTER", target=T["depends"])
    try:
        out = doubles_preview(field_state(left=mon("Gale", (7,)), foe_left=mon("FoeA", (8,))), TB, SpreadCalc(),
                              screens={"picker"})
    finally:
        del MOVES[7], MOVES[8]
    v = _row(out, "left", "Snarl Slide")["vs"]["foe_left"]
    # full crit 60% of 40 = 24 HP, doubled 48 of our 40; the spread crit would give 18 -> 36 (90%)
    assert v["maxPct"] == 30.0 and v["countered"] == {"move": "Counter", "maxPct": 120.0}


# -- kills_on_rolls never sits next to a raised number (review fix) ----------------------------------------------

class _RollsCalc(FakeCalc):
    """FakeCalc's numbers plus one-hit `rolls` in HP (one of 16 reaches 16 HP) and a KO-chance text."""
    def calc(self, a, d, m, field=None):
        return {**super().calc(a, d, m, field), "rolls": [14] * 15 + [16], "koChance": {"text": "6.3% chance to OHKO"}}


def _ally_row(gale, knot):
    out = doubles_preview(field_state(left=gale, right=knot), TB, _RollsCalc(),
                          screens={"picker", "show_targets", "show_field"})
    return _row(out, "left", "Quakelet")["vs"]["ally"]


def test_our_hit_on_our_ally_drops_the_rolls_once_its_numbers_are_raised():
    """Quakelet 40% of 40 = 16 HP on Knot at 16 HP: 1 of 16 plain; none once the bound or the x2 raises the hit."""
    assert _ally_row(mon("Gale", (QUAKELET,)), mon("Knot", hp=16))["kills_on_rolls"] == "1 of 16"
    bounded = _ally_row(replace(mon("Gale", (QUAKELET,)), ability="Water Power"), mon("Knot", hp=16))
    assert bounded["could_be_up_to"] == 80.0 and "kills_on_rolls" not in bounded
    ally = mon("Knot", hp=16)
    ally.volatile = {"semi_invulnerable": "underground"}
    hidden = _ally_row(mon("Gale", (QUAKELET,)), ally)
    assert "hidden_x2" in hidden and "kills_on_rolls" not in hidden


def test_a_doubles_turn_result_is_compact_and_keeps_every_danger():
    # live (Route 118 double): the turn result was 84-93% of the preview; singles 73-80%
    import copy
    import json
    from pipeline.battle.preview import compact_turn
    fs = field_state(left=mon("Gale", (1, 2, 3, 4)), foe_left=mon("FoeA", (1, 2, 3, 5)),
                     right=mon("Knot", (1, 3, 5, 6)), foe_right=mon("FoeB", (1, 2, 3, 6)))
    full = preview(fs, bench=[(i, _party(i, f"B{i}")) for i in range(2, 6)])
    whole = copy.deepcopy(full)
    summary = compact_turn(copy.deepcopy(full))
    size, small = len(json.dumps(full)), len(json.dumps(summary))
    print("doubles preview full/turn summary:", size, small)
    assert small <= 0.75 * size            # measured 72.6% (83.7% before), asserted rounded up
    assert full == whole                   # the preview itself is untouched
    for key in ("mine", "theirs"):
        for pos, rows in full[key].items():
            for fr, cr in zip(rows, summary[key][pos]):
                assert {k: v for k, v in fr.items() if k != "vs"} == {k: v for k, v in cr.items() if k != "vs"}
                for t, x in fr["vs"].items():
                    gone = set(x) - set(summary[key][pos][rows.index(fr)]["vs"][t])
                    # only keys that refine a number; ours keep minPct, hit and expected_pct (the log's options)
                    assert gone <= ({"pp", "crit_chance", "minPct", "hit", "expected_pct"} if key == "theirs"
                                    else {"pp", "crit_chance"}), gone
                    assert "crit_chance" not in gone or x["crit_chance"] < 0.5
                    assert x.get("fallback") == cr["vs"][t].get("fallback") and x.get("maxPct") == cr["vs"][t].get("maxPct")


def test_a_high_crit_chance_and_effects_stay_in_a_doubles_turn_result():
    from pipeline.battle.preview import compact_turn
    row = {"move": "Slash", "pp": 5, "vs": {"left": {"move": "Slash", "pp": 5, "maxPct": 30, "minPct": 20, "hit": 1.0,
                                                    "crit_chance": 0.5, "effects": ["10% flinch"], "if_used": {"x": 1}}}}
    out = compact_turn({"theirs": {"foe_left": [row]}})["theirs"]["foe_left"][0]["vs"]["left"]
    assert out == {"move": "Slash", "maxPct": 30, "crit_chance": 0.5, "effects": ["10% flinch"], "if_used": {"x": 1}}


def test_our_seat_with_no_moves_read_says_unread():
    """Item 321: our right seat reads no moves: no rows, and a warning as the foe side's "unread" one."""
    out = preview(field_state(right=mon("Knot", ())))
    assert out["mine"]["right"] == []
    assert "your Knot's moves read none (unread): battle_turn refuses its order until they read (re-read on the next call)" in out["warnings"]
    assert not any("Gale's moves read none" in w for w in out["warnings"])


def test_a_sure_crit_is_the_row_s_own_numbers_in_doubles():
    fs = field_state()
    for b in fs.battlers:
        if b is not None:
            b.volatile = {**(b.volatile or {}), "laser_focus": True}
    out = doubles_preview(fs, TB, SpreadCalc(), screens={"picker", "show_targets"})
    rows = [r for side in ("mine", "theirs") for rs in out[side].values() for m in rs for r in m["vs"].values()
            if "critMaxPct" in r and "no_effect" not in r]
    assert rows and all(r["crit_chance"] == 1.0 and r["maxPct"] == r["critMaxPct"] for r in rows)


def test_a_self_ko_warning_names_the_move_once_for_both_foes(monkeypatch):
    monkeypatch.setitem(MOVES, 7, Move(7, "Double-Edge", NORMAL, PHYS, 120, 100, 15, effect_name="EFFECT_RECOIL",
                                       target=T["selected"]))

    class Recoil(SpreadCalc):
        def calc(self, a, d, m, field=None):
            return {**super().calc(a, d, m, field), "recoil": [1, 2], "recoilMost": 2}
    out = doubles_preview(field_state(left=mon("Gale", (7,), hp=1)), TB, Recoil(), screens={"picker", "show_targets"})
    warns = [w for w in out["warnings"] if "can faint it" in w]
    assert len(warns) == 1 and "own Double-Edge" in warns[0], out["warnings"]


@pytest.mark.parametrize("pp, volatile, threat", [
    (0, {}, False), (5, {}, True), (None, {}, True), (0, {"lock_confuse_turns": 2}, True)])
def test_a_doubles_foe_move_at_0_pp_is_a_threat_only_while_locked_in(pp, volatile, threat):
    foe = replace(mon("FoeA", (2, 6)), volatile=volatile)                    # Earthquake 200%, Scratch 44%
    foe.moves[0]["pp"] = pp
    out = preview(field_state(left=mon("Gale"), foe_left=foe))
    assert any("Earthquake" in w for w in out["warnings"]) is threat


def test_a_doubles_foe_with_no_pp_left_struggles():
    MOVES.setdefault(165, Move(165, "Struggle", NORMAL, PHYS, 50, 0, 1, effect_name="EFFECT_RECOIL_HP_25",
                               target=T["selected"]))

    class Struggles(Tables):
        def move_id(self, name): return 165 if name.lower() == "struggle" else None
    foe = mon("FoeA", (2, 6))
    for m in foe.moves:
        m["pp"] = 0
    out = doubles_preview(field_state(left=mon("Gale", hp=4), foe_left=foe), Struggles(), FakeCalc(), screens={"picker"})
    assert any("Struggle" in w for w in out["warnings"]) or any(r["move"] == "Struggle" for r in out["theirs"]["foe_left"])


def test_a_foes_pursuit_and_ghosts_curse_warn_per_battler_of_ours_and_never_for_an_ally():
    MOVES.setdefault(96, Move(96, "Pursuit", 18, PHYS, 40, 100, 20, effect_name="EFFECT_PURSUIT", target=T["selected"]))
    MOVES.setdefault(108, Move(108, "Curse", 8, STAT, 0, 0, 10, effect_name="EFFECT_CURSE", target=T["selected"]))

    def ghost(name):
        return replace(mon(name, (108,)), types=["Ghost"])
    told = lambda out: [w for w in out["warnings"] if "switches out" in w]      # noqa: E731
    out = preview(field_state(foe_left=mon("FoeA", (96,)), foe_right=ghost("FoeB")), bench=[(2, _party(2, "Tide"))])
    assert [(n, k) for n in ("Gale", "Knot") for k in ("Pursuit", "Curse")] == [
        (n, k) for n in ("Gale", "Knot") for k in ("Pursuit", "Curse") if sum(n in w and k in w for w in told(out)) == 1]
    assert len(told(out)) == 4
    for seat in ("left", "right"):
        assert out["theirs"]["foe_left"][0]["vs"][seat]["if_you_switch"]["maxPct"] == 160
        assert "if_used" not in out["theirs"]["foe_right"][0]["vs"][seat]
    assert "if_you_switch" not in str(out["switch_ins"])
    ours = preview(field_state(left=ghost("Gale"), right=mon("Knot", (96,))))
    assert told(ours) == [] and "if_you_switch" not in str(ours["mine"])


def test_the_partners_pokemon_gets_no_word_on_switching_out():
    """We cannot switch it; ours still gets the Pursuit warning, and its plain numbers stay."""
    MOVES.setdefault(96, Move(96, "Pursuit", 18, PHYS, 40, 100, 20, effect_name="EFFECT_PURSUIT", target=T["selected"]))
    for fmt, told in (("partner", ["Gale"]), ("double", ["Gale", "Knot"])):
        out = preview(field_state(foe_left=mon("FoeA", (96,)), fmt=fmt))
        vs = out["theirs"]["foe_left"][0]["vs"]
        assert [n for n in ("Gale", "Knot") if any(f"{n} switches out" in w for w in out["warnings"])] == told
        assert "if_you_switch" in vs["left"] and ("if_you_switch" in vs["right"]) == (fmt == "double")
        assert vs["right"]["maxPct"] == 80


def test_a_trap_is_told_per_position_and_a_fainted_foe_holds_nobody(monkeypatch):
    from pipeline.battle import preview_doubles
    monkeypatch.setattr(preview_doubles, "_switch_ins", lambda *a: [])

    def out(foe_hp=40, fmt="double", **left):
        me, tag, others = mon("Gale"), mon("FoeB", hp=foe_hp), [mon("FoeA"), mon("Knot")]
        for m, ab in ((me, "Blaze"), (tag, "Magnet Pull"), *((m, "Blaze") for m in others)):
            m.ability = ab
        others[1].types, me.volatile = ["Steel"], left
        q = preview(field_state(me, others[0], others[1], tag, fmt=fmt), bench=[(2, None)])
        return q.get("switch_blocked"), [w for w in q["warnings"] if "switch out" in w]
    blocked, warned = out()
    assert set(blocked) == {"right"} and "Magnet Pull" in blocked["right"] and len(warned) == 1 and "Knot" in warned[0]
    assert set(out(wrapped=True)[0]) == {"left", "right"}
    assert out(foe_hp=0) == (None, []) == out(fmt="partner")             # the partner's Pokemon is not ours to switch


def test_an_allys_sweet_veil_and_any_uproar_stop_rest():
    MOVES.setdefault(191, Move(191, "Rest", 14, STAT, 0, 0, 10, effect_name="EFFECT_REST", target=T["user"]))
    from pipeline.battle.mechanics import rules_for

    def works(seat=None, sweet=True, ability="", hp=40, **vol):
        fs = field_state(left=mon("Gale", (191,), hp=20))
        for m in fs.battlers:
            m.ability, m.volatile = "Blaze", {}
        if seat is not None:
            fs.battlers[seat].ability, fs.battlers[seat].volatile, fs.battlers[seat].hp = ability or "Blaze", vol, hp
        rules = {**rules_for({"gen": 9}), "sweet_veil_stops_rest": sweet}
        (r,) = _row(preview(fs, rules=rules), "left", "Rest")["vs"].values()
        return r["works"]
    assert works() is True and works(2, ability="Sweet Veil") is False
    assert works(2, sweet=False, ability="Sweet Veil") is True           # 1.9.3
    assert works(1, ability="Sweet Veil") is works(3, ability="Sweet Veil") is works(2, ability="Sweet Veil", hp=0) is True
    assert [works(s, uproar_turns=2) for s in (1, 2, 3)] == [False] * 3
    assert works(3, uproar_turns=2, hp=0) is True


def test_a_double_battle_says_a_one_hit_ko_once_per_foe():
    out = preview(field_state(left=mon("Gale", hp=10)))
    lines = [w for w in out["warnings"] if "Gale in one hit" in w]
    assert len(lines) == len(set(lines)) == 2, out["warnings"]
