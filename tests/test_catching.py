import pytest

from pipeline.battle.catching import (CatchContext, ball_modifier, catch_chance, catch_rate_adjust,
                                      catch_options, status_bonus)


def ctx(**kw):
    base = dict(target_types=["Normal"], target_level=20, player_level=20, turn=1)
    base.update(kw)
    return CatchContext(**base)


def published(rate, max_hp, hp, status_mult, ball):
    """Bulbapedia Gen 5+: a = (3M-2H)*rate*ball/(3M) * status; b = 65536/(255/a)^0.1875; (b/65536)^4."""
    a = (3 * max_hp - 2 * hp) * rate * ball / (3 * max_hp) * status_mult
    if a >= 255:
        return 1.0
    b = 65536 / (255 / a) ** 0.1875
    return (b / 65536) ** 4


def test_catch_chance_matches_formula():
    assert catch_chance(45, 100, 1, "none", 1.0) == pytest.approx(published(45, 100, 1, 1, 1.0), abs=1e-3)
    assert catch_chance(45, 100, 100, "none", 1.0) == pytest.approx(published(45, 100, 100, 1, 1.0), abs=1e-3)
    assert catch_chance(190, 50, 25, "sleep", 2.0) == pytest.approx(published(190, 50, 25, 2, 2.0), abs=1e-3)
    assert catch_chance(45, 100, 50, "par", 1.0) == pytest.approx(published(45, 100, 50, 1.5, 1.0), abs=1e-3)


def test_status_bonus():
    assert status_bonus("none") == 1 and status_bonus(None) == 1
    assert status_bonus("slp") == 2 and status_bonus("frz") == 2
    assert status_bonus("psn") == status_bonus("tox") == status_bonus("brn") == status_bonus("par") == 1.5


def test_guaranteed_when_a_reaches_255():
    assert catch_chance(255, 100, 1, "none", 2.0) == 1.0
    assert catch_chance(3, 100, 1, "none", 255.0) == 1.0


def test_master_ball_always_catches():
    m = ball_modifier("Master Ball", ctx(), 9)
    assert catch_chance(3, 500, 500, "none", m) == 1.0


def test_net_ball_by_gen_and_type():
    assert ball_modifier("Net Ball", ctx(target_types=["Water"]), 9) == 3.5
    assert ball_modifier("Net Ball", ctx(target_types=["Normal", "Bug"]), 7) == 3.5
    assert ball_modifier("Net Ball", ctx(target_types=["Water"]), 4) == 3.0
    assert ball_modifier("Net Ball", ctx(target_types=["Fire"]), 9) == 1.0


def test_quick_ball_turn_one_only():
    assert ball_modifier("Quick Ball", ctx(turn=1), 9) == 5.0
    assert ball_modifier("Quick Ball", ctx(turn=2), 9) == 1.0
    assert ball_modifier("Quick Ball", ctx(turn=1), 6) == 5.0
    assert ball_modifier("Quick Ball", ctx(turn=1), 5) == 5.0
    assert ball_modifier("Quick Ball", ctx(turn=1), 4) == 4.0


def test_simple_balls():
    c = ctx()
    assert [ball_modifier(b, c, 9) for b in ("Poké Ball", "Great Ball", "Ultra Ball", "Premier Ball")] == \
        [1.0, 1.5, 2.0, 1.0]
    assert ball_modifier("Dusk Ball", ctx(is_night=True), 9) == 3.0
    assert ball_modifier("Dusk Ball", ctx(in_cave=True), 6) == 3.5
    assert ball_modifier("Dusk Ball", ctx(in_cave=True), 7) == 3.0
    assert ball_modifier("Dusk Ball", ctx(in_cave=True), 4) == 3.5
    assert ball_modifier("Dusk Ball", ctx(), 9) == 1.0
    assert ball_modifier("Dive Ball", ctx(surfing_or_fishing=True), 9) == 3.5
    assert ball_modifier("Dive Ball", ctx(), 9) == 1.0
    assert ball_modifier("Repeat Ball", ctx(family_caught=True), 9) == 3.5
    assert ball_modifier("Repeat Ball", ctx(family_caught=True), 5) == 3.0
    assert ball_modifier("Repeat Ball", ctx(), 9) == 1.0


def test_timer_nest_level():
    assert ball_modifier("Timer Ball", ctx(turn=1), 9) == pytest.approx(1 + 1229 / 4096)
    assert ball_modifier("Timer Ball", ctx(turn=30), 9) == 4.0
    assert ball_modifier("Timer Ball", ctx(turn=5), 4) == pytest.approx(1.5)
    assert ball_modifier("Nest Ball", ctx(target_level=10), 9) == pytest.approx(3.1)
    assert ball_modifier("Nest Ball", ctx(target_level=40), 9) == 1.0
    assert ball_modifier("Level Ball", ctx(player_level=20, target_level=20), 9) == 1.0
    assert ball_modifier("Level Ball", ctx(player_level=21, target_level=20), 9) == 2.0
    assert ball_modifier("Level Ball", ctx(player_level=41, target_level=20), 9) == 4.0
    assert ball_modifier("Level Ball", ctx(player_level=81, target_level=20), 9) == 8.0


def test_context_dependent_balls():
    assert ball_modifier("Lure Ball", ctx(surfing_or_fishing=True), 9) == 5.0
    assert ball_modifier("Lure Ball", ctx(surfing_or_fishing=True), 6) == 3.0
    assert ball_modifier("Lure Ball", ctx(surfing_or_fishing=True), 7) == 5.0
    assert ball_modifier("Fast Ball", ctx(target_base_speed=100), 9) == 4.0
    assert ball_modifier("Fast Ball", ctx(target_base_speed=99), 9) == 1.0
    assert ball_modifier("Love Ball", ctx(opposite_gender_same_species=True), 9) == 8.0
    assert ball_modifier("Moon Ball", ctx(moon_stone_line=True), 9) == 4.0
    assert ball_modifier("Dream Ball", ctx(target_asleep=True), 9) == 4.0
    assert ball_modifier("Beast Ball", ctx(ultra_beast=True), 9) == 5.0
    assert ball_modifier("Beast Ball", ctx(), 9) == 0.1
    assert ball_modifier("Heal Ball", ctx(), 9) == 1.0


def test_heavy_ball_adjusts_the_rate():
    assert ball_modifier("Heavy Ball", ctx(target_weight=500.0), 9) == 1.0
    assert catch_rate_adjust("Heavy Ball", 100, ctx(target_weight=50.0), 9) == 80
    assert catch_rate_adjust("Heavy Ball", 100, ctx(target_weight=150.0), 9) == 100
    assert catch_rate_adjust("Heavy Ball", 100, ctx(target_weight=250.0), 9) == 120
    assert catch_rate_adjust("Heavy Ball", 100, ctx(target_weight=500.0), 9) == 130
    assert catch_rate_adjust("Heavy Ball", 100, ctx(target_weight=250.0), 4) == 100   # gen 3/4 thresholds
    assert catch_rate_adjust("Heavy Ball", 100, ctx(target_weight=350.0), 4) == 120
    assert catch_rate_adjust("Heavy Ball", 10, ctx(target_weight=50.0), 9) == 1
    assert catch_rate_adjust("Heavy Ball", 100, ctx(), 9) == 100
    assert catch_rate_adjust("Great Ball", 100, ctx(target_weight=500.0), 9) == 100


def test_unknown_ball_is_one():
    assert ball_modifier("Cherish Ball", ctx(), 9) == 1.0
    assert ball_modifier("Mystery", ctx(), 9) == 1.0


def test_catch_options_rows():
    rows = catch_options([("Poké Ball", 5), ("Great Ball", 2), ("Master Ball", 1)], catch_rate=45, max_hp=100,
                         hp=50, status="none", ctx=ctx(), gen=9)
    assert [r["ball"] for r in rows] == ["Poké Ball", "Great Ball", "Master Ball"]
    assert rows[0]["count"] == 5 and rows[2]["chance"] == 1.0
    assert rows[0]["chance"] < rows[1]["chance"] < 1.0


def test_preview_catch_block_wild_only():
    from types import SimpleNamespace as NS

    from pipeline.battle.preview import catch_block
    foe = NS(species_id=1, level=5, hp=10, max_hp=20, status={"name": "slp"}, types=["Grass", "Poison"])
    tables = NS(species=lambda i: NS(catch_rate=45))
    st = NS(is_trainer=False, foe=foe, player=NS(level=12))
    rows = catch_block(st, tables, {"gen": 9}, [("Poké Ball", 3), ("Net Ball", 1)])
    assert [r["ball"] for r in rows] == ["Poké Ball", "Net Ball"] and rows[0]["count"] == 3
    assert all(0 < r["chance"] <= 1 for r in rows)
    trainer = NS(is_trainer=True, foe=foe, player=NS(level=1))
    unknown = NS(is_trainer=None, foe=foe, player=NS(level=1))
    assert catch_block(trainer, tables, {"gen": 9}, [("Poké Ball", 1)]) is None
    assert catch_block(unknown, tables, {"gen": 9}, [("Poké Ball", 1)]) is None
    assert catch_block(st, tables, {"gen": 9}, []) is None


def test_preview_catch_block_uses_the_battle_turn():
    from types import SimpleNamespace as NS

    from pipeline.battle.preview import catch_block
    foe = NS(species_id=1, level=5, hp=20, max_hp=20, status=None, types=["Grass"])
    tables = NS(species=lambda i: NS(catch_rate=45))

    def chance(turn):
        st = NS(is_trainer=False, foe=foe, player=NS(level=5), conditions=NS(turn=turn))
        return {r["ball"]: r["chance"] for r in catch_block(st, tables, {"gen": 9}, [("Quick Ball", 1), ("Timer Ball", 1)])}
    first, later = chance(1), chance(11)
    assert first["Quick Ball"] > later["Quick Ball"] and first["Timer Ball"] < later["Timer Ball"]
