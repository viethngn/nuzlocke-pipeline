from dataclasses import replace
from types import SimpleNamespace as NS

from pipeline.battle.preview_doubles import doubles_preview
from pipeline.battle.seats import MOVE_TARGET as T
from pipeline.battle.state import BattleMon, FieldState
from pipeline.rom.tables import TYPE_NAMES, Move
from tests.test_preview import SPECIES, FakeCalc, FakeTables, fld

NORMAL, GROUND, ROCK = 1, 5, 6
PHYS, STAT = 0, 2
MOVES = {
    1: Move(1, "Tackle", NORMAL, PHYS, 40, 100, 35, effect_name="EFFECT_HIT", target=T["selected"]),
    2: Move(2, "Earthquake", GROUND, PHYS, 100, 100, 10, effect_name="EFFECT_HIT", target=T["foes_and_ally"]),
    3: Move(3, "Rock Slide", ROCK, PHYS, 75, 90, 10, effect_name="EFFECT_HIT", target=T["both"]),
    4: Move(4, "Swords Dance", NORMAL, STAT, 0, 0, 20, effect_name="EFFECT_ATTACK_UP_2", target=T["user"]),
    5: Move(5, "Pound", NORMAL, PHYS, 30, 100, 35, effect_name="EFFECT_HIT", target=T["selected"]),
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


class SpreadCalc(FakeCalc):
    def calc(self, a, d, m, field=None):
        r = super().calc(a, d, m, field)
        if (field or {}).get("gameType") == "Doubles" and m["name"] == "Earthquake":
            r = {**r, "maxPct": r["maxPct"] * 0.75}
        return r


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


def test_empty_position_has_no_rows():
    out = preview(field_state(right=mon("Knot", hp=0), foe_right=mon("FoeB", hp=0)))
    assert set(out["mine"]) == {"left"}
    assert set(out["theirs"]) == {"foe_left"}
    assert set(_row(out, "left", "Earthquake")["vs"]) == {"foe_left"}
    assert set(out["theirs"]["foe_left"][0]["vs"]) == {"left"}
    assert {o["pos"] for o in out["order"]} == {"left", "foe_left"}
    assert any("RAM only" in n for n in out["notes"])
