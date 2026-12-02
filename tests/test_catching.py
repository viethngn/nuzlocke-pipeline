import pytest

from pipeline.battle.catching import (CatchContext, ball_modifier, catch_chance, catch_rate_adjust,
                                      catch_options, status_bonus)


def ctx(**kw):
    base = dict(target_types=["Normal"], target_level=20, player_level=20, turn=1)
    base.update(kw)
    return CatchContext(**base)


def game(rate, max_hp, hp, status_mult, ball_x100):
    """expansion 1.9.3 Cmd_handleballthrow, counted over every Random() value (0..65535) for one shake."""
    from math import isqrt
    odds = (rate * ball_x100 // 100) * (max_hp * 3 - hp * 2) // (3 * max_hp)
    odds = odds * 2 if status_mult == 2 else odds * 15 // 10 if status_mult == 1.5 else odds
    if odds > 254:
        return 1.0
    shake = 1048560 // isqrt(isqrt(16711680 // odds))
    return (sum(1 for r in range(65536) if r < shake) / 65536) ** 4


def test_catch_chance_matches_the_game():
    # auditor's cases, worked out with the game's integer maths (scratch enumeration of all 65536 rolls)
    assert catch_chance(200, 20, 20, "none", 1.0) == pytest.approx(0.2797, abs=1e-3)    # Abra L5, full HP
    assert catch_chance(200, 20, 1, "none", 1.0) == pytest.approx(0.7846, abs=1e-3)     # Abra L5, 1 HP
    assert catch_chance(255, 15, 15, "none", 1.0) == pytest.approx(0.3369, abs=1e-3)    # rate 255 L3, full HP
    assert catch_chance(45, 60, 60, "none", 1.5) == pytest.approx(0.0927, abs=1e-3)     # rate 45 L25, Great Ball
    for args in [(45, 100, 1, 1, 100), (45, 100, 100, 1, 100), (45, 100, 50, 1.5, 100), (45, 100, 1, 2, 100),
                 (3, 500, 500, 1, 100), (255, 100, 1, 1, 100)]:
        rate, m, h, st, b = args
        status = {1: "none", 1.5: "par", 2: "slp"}[st]
        assert catch_chance(rate, m, h, status, b / 100) == pytest.approx(game(*args), abs=1e-9)
    assert catch_chance(45, 100, 1, "slp", 1.0) == pytest.approx(0.4096, abs=1e-3)
    assert catch_chance(45, 100, 50, "frostbite", 1.0) == catch_chance(45, 100, 50, "par", 1.0)


def test_no_level_term():
    rows5 = catch_options([("Poké Ball", 1)], catch_rate=120, max_hp=40, hp=40, status="none",
                          ctx=ctx(target_level=5), gen=9)
    rows50 = catch_options([("Poké Ball", 1)], catch_rate=120, max_hp=40, hp=40, status="none",
                           ctx=ctx(target_level=50), gen=9)
    assert rows5 == rows50


def test_status_bonus():
    assert status_bonus("none") == 1 and status_bonus(None) == 1
    assert status_bonus("slp") == 2 and status_bonus("frz") == 2
    assert status_bonus("psn") == status_bonus("tox") == status_bonus("brn") == status_bonus("par") == 1.5
    assert status_bonus("frb") == status_bonus("frostbite") == 1.5


def test_guaranteed_when_odds_pass_254():
    assert catch_chance(255, 100, 1, "none", 2.0) == 1.0
    assert catch_chance(255, 3, 1, "none", 1.0) < 1.0           # odds 170: not a sure catch
    assert catch_chance(190, 50, 25, "slp", 2.0) == 1.0         # odds 253 * 2


def test_master_ball_always_catches():
    m = ball_modifier("Master Ball", ctx(), 9)
    assert catch_chance(3, 500, 500, "none", m) == 1.0
    assert catch_chance(1, 500, 500, "none", m) == 1.0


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
    assert ball_modifier("Sport Ball", c, 9) == ball_modifier("Safari Ball", c, 9) == 1.0
    assert ball_modifier("Sport Ball", c, 7) == ball_modifier("Safari Ball", c, 7) == 1.5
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
    assert ball_modifier("Timer Ball", ctx(turn=1), 9) == 1.0          # the game's turn counter starts at 0
    assert ball_modifier("Timer Ball", ctx(turn=2), 9) == 1.3
    assert ball_modifier("Timer Ball", ctx(turn=30), 9) == 4.0
    assert ball_modifier("Timer Ball", ctx(turn=5), 4) == 1.4
    assert ball_modifier("Nest Ball", ctx(target_level=10), 9) == pytest.approx(3.1)
    assert ball_modifier("Nest Ball", ctx(target_level=30), 9) == 1.0
    assert ball_modifier("Nest Ball", ctx(target_level=30), 5) == pytest.approx(1.1)
    assert ball_modifier("Nest Ball", ctx(target_level=35), 4) == 1.0
    assert ball_modifier("Nest Ball", ctx(target_level=20), 4) == 2.0
    assert ball_modifier("Nest Ball", ctx(target_level=40), 9) == 1.0
    assert ball_modifier("Level Ball", ctx(player_level=20, target_level=20), 9) == 1.0
    assert ball_modifier("Level Ball", ctx(player_level=21, target_level=20), 9) == 2.0
    assert ball_modifier("Level Ball", ctx(player_level=41, target_level=20), 9) == 4.0
    assert ball_modifier("Level Ball", ctx(player_level=80, target_level=20), 9) == 8.0


def test_context_dependent_balls():
    assert ball_modifier("Lure Ball", ctx(fishing=True), 9) == 4.0
    assert ball_modifier("Lure Ball", ctx(fishing=True), 6) == 3.0
    assert ball_modifier("Lure Ball", ctx(fishing=True), 7) == 5.0
    assert ball_modifier("Lure Ball", ctx(surfing_or_fishing=True), 9) == 1.0     # surfing: no bonus
    assert ball_modifier("Dive Ball", ctx(fishing=True), 9) == 3.5
    assert ball_modifier("Fast Ball", ctx(target_base_speed=100), 9) == 4.0
    assert ball_modifier("Fast Ball", ctx(target_base_speed=99), 9) == 1.0
    assert ball_modifier("Love Ball", ctx(opposite_gender_same_species=True), 9) == 8.0
    assert ball_modifier("Moon Ball", ctx(moon_stone_line=True), 9) == 4.0
    assert ball_modifier("Dream Ball", ctx(target_asleep=True), 9) == 4.0
    assert ball_modifier("Beast Ball", ctx(ultra_beast=True), 9) == 5.0
    assert ball_modifier("Beast Ball", ctx(), 9) == 0.1
    assert ball_modifier("Ultra Ball", ctx(ultra_beast=True), 9) == 0.1
    assert ball_modifier("Heal Ball", ctx(), 9) == 1.0


def test_heavy_ball_adjusts_the_rate():
    assert ball_modifier("Heavy Ball", ctx(target_weight=500.0), 9) == 1.0
    assert catch_rate_adjust("Heavy Ball", 100, ctx(target_weight=50.0), 9) == 80
    assert catch_rate_adjust("Heavy Ball", 100, ctx(target_weight=150.0), 9) == 100
    assert catch_rate_adjust("Heavy Ball", 100, ctx(target_weight=250.0), 9) == 120
    assert catch_rate_adjust("Heavy Ball", 100, ctx(target_weight=500.0), 9) == 130
    assert catch_rate_adjust("Heavy Ball", 100, ctx(target_weight=250.0), 4) == 120   # gen 4-6 table
    assert catch_rate_adjust("Heavy Ball", 100, ctx(target_weight=350.0), 4) == 130
    assert catch_rate_adjust("Heavy Ball", 100, ctx(target_weight=500.0), 4) == 140
    assert catch_rate_adjust("Heavy Ball", 10, ctx(target_weight=50.0), 9) == 1
    assert catch_rate_adjust("Heavy Ball", 240, ctx(target_weight=500.0), 9) == 14   # u8 wrap, as the game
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


def _chance_for(monkeypatch, p, ball="Poké Ball"):
    monkeypatch.setattr("pipeline.battle.catching.catch_chance", lambda *a, **k: p)
    return catch_options([(ball, 1)], catch_rate=45, max_hp=100, hp=50, status="none", ctx=ctx(), gen=9)[0]["chance"]


@pytest.mark.parametrize("p, shown", [(0.99994, 0.999), (0.00004, 0.001), (0.123456, 0.123), (0.0, 0.0), (1.0, 1.0)])
def test_catch_options_chance_clamp(monkeypatch, p, shown):
    assert _chance_for(monkeypatch, p) == shown


def test_catch_options_master_ball_is_exactly_one():
    rows = catch_options([("Master Ball", 1)], catch_rate=3, max_hp=100, hp=100, status="none", ctx=ctx(), gen=9)
    assert rows[0]["chance"] == 1.0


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


def _catch_rows(method=None, caught=(), fam_caught=(), ledger=True):
    """Catch rows of a wild Water foe (species 7) at full HP; `method` is the open encounter's method."""
    from types import SimpleNamespace as NS

    from pipeline.battle.preview import catch_block
    foe = NS(species_id=7, level=10, hp=20, max_hp=20, status=None, types=["Water"])
    st = NS(is_trainer=False, foe=foe, player=NS(level=10, species_id=1), conditions=NS(turn=1))
    led = NS(open_encounter={"method": method, "species": 7} if method else None,
             party_mons={i: {"species": s} for i, s in enumerate(caught)},
             families={7: 6, 8: 6}, families_caught=set(fam_caught)) if ledger else None
    balls = [("Poké Ball", 1), ("Lure Ball", 1), ("Dive Ball", 1), ("Repeat Ball", 1), ("Dusk Ball", 1)]
    tables = NS(species=lambda i: NS(catch_rate=45))
    return {r["ball"]: r for r in catch_block(st, tables, {"gen": 9}, balls, ledger=led)}


def test_preview_fishing_battle_counts_lure_and_dive_bonus():
    rows = _catch_rows(method="rod")
    assert rows["Lure Ball"]["chance"] == round(catch_chance(45, 20, 20, None, 4.0), 3) > rows["Poké Ball"]["chance"]
    assert rows["Dive Ball"]["chance"] == round(catch_chance(45, 20, 20, None, 3.5), 3)
    assert "note" not in rows["Lure Ball"] and "note" not in rows["Dive Ball"]
    surf = _catch_rows(method="water")
    assert surf["Dive Ball"]["chance"] > surf["Poké Ball"]["chance"] == surf["Lure Ball"]["chance"]


def test_preview_land_battle_has_no_water_bonus():
    rows = _catch_rows(method="land")
    base = rows["Poké Ball"]["chance"]
    assert rows["Lure Ball"]["chance"] == rows["Dive Ball"]["chance"] == base
    assert "note" not in rows["Lure Ball"] and "note" not in rows["Dive Ball"]


def test_preview_unknown_encounter_method_is_noted():
    for rows in (_catch_rows(method=None), _catch_rows(ledger=False), _catch_rows(method="unknown")):
        assert rows["Lure Ball"]["chance"] == rows["Poké Ball"]["chance"]
        assert "not counted" in rows["Lure Ball"]["note"] and "not counted" in rows["Dive Ball"]["note"]


def test_preview_repeat_ball_counts_a_caught_species():
    rows = _catch_rows(method="land", caught=[7], fam_caught=[6])
    assert rows["Repeat Ball"]["chance"] == round(catch_chance(45, 20, 20, None, 3.5), 3)
    assert "note" not in rows["Repeat Ball"]
    fresh = _catch_rows(method="land")
    assert fresh["Repeat Ball"]["chance"] == fresh["Poké Ball"]["chance"] and "note" not in fresh["Repeat Ball"]
    # the family is caught as another member: the game checks this species' Pokédex flag, which is not read
    other = _catch_rows(method="land", caught=[8], fam_caught=[6])
    assert other["Repeat Ball"]["chance"] == other["Poké Ball"]["chance"]
    assert "not counted" in other["Repeat Ball"]["note"]


def test_preview_dusk_ball_without_a_clock_is_noted():
    rows = _catch_rows(method="land")
    assert rows["Dusk Ball"]["chance"] == rows["Poké Ball"]["chance"]
    assert "time of day" in rows["Dusk Ball"]["note"] and "note" not in rows["Poké Ball"]


def test_preview_dream_love_fast_balls_read_the_battle():
    from types import SimpleNamespace as NS

    from pipeline.battle.preview import catch_block
    foe = NS(species_id=1, level=10, hp=20, max_hp=20, status={"name": "slp"}, types=["Normal"], gender="F")
    st = NS(is_trainer=False, foe=foe, player=NS(level=10, species_id=1, gender="M"), conditions=NS(turn=1))
    tables = NS(species=lambda i: NS(catch_rate=3, base={"spe": 120}))
    rows = {r["ball"]: r["chance"] for r in catch_block(
        st, tables, {"gen": 9}, [("Poké Ball", 1), ("Dream Ball", 1), ("Love Ball", 1), ("Fast Ball", 1)])}
    assert rows["Dream Ball"] > rows["Poké Ball"] and rows["Love Ball"] > rows["Dream Ball"]
    assert rows["Fast Ball"] > rows["Poké Ball"]
