from pipeline.battle.seats import (
    MOVE_TARGET,
    battle_format,
    can_back_out,
    hits,
    reachable,
    screen_for,
    seat,
    target_battler,
    target_name,
    you_battlers,
)

ALL = {0, 1, 2, 3}


def test_format_from_flags():
    assert battle_format(None) is None
    assert battle_format(0x8) == "single"
    assert battle_format(0x9) == "double"
    assert battle_format(0x9 | 1 << 6 | 1 << 22) == "partner"


def test_seats_per_format():
    assert seat(2, "double") == "you"
    assert seat(2, "partner") == "partner"
    assert seat(3, "double") == "foe"
    assert you_battlers("partner") == (0,)
    assert you_battlers("double") == (0, 2)


def test_picker_for_single_target_with_three_others():
    assert screen_for(0, 0, ALL) == "picker"
    assert reachable(0, 0, ALL) == {1, 2, 3}


def test_no_picker_when_one_other_alive():
    assert screen_for(0, 0, {0, 3}) is None
    assert hits(0, 0, {0, 3}) == [3]


def test_spread_moves():
    assert screen_for(8, 0, ALL) == "show_targets"
    assert hits(8, 0, ALL) == [1, 3]
    assert hits(32, 0, ALL) == [1, 2, 3]
    assert screen_for(256, 0, ALL) == "show_field"
    assert screen_for(MOVE_TARGET["all_battlers"], 0, ALL) == "show_field"  # 1.9.3 value includes the user bit


def test_self_and_ally_moves():
    assert screen_for(16, 0, ALL) is None
    assert hits(128, 0, ALL) == [2]
    assert 2 in reachable(2, 0, ALL)
    assert 0 in reachable(2, 0, ALL)


def test_back_out_rule():
    assert can_back_out("double", True)
    assert not can_back_out("double", False)
    assert not can_back_out("partner", True)


def test_target_names_round_trip():
    for user in (0, 2):
        for name in ("foe_left", "foe_right", "ally", "self"):
            assert target_name(target_battler(name, user), user) == name
    assert target_battler("ally", 2) == 0


def test_source_rules_beyond_the_plan():
    # 1.9.3: the show screens ignore the alive count, and user_or_selected keeps its picker
    assert screen_for(8, 0, {0, 3}) == "show_targets"
    assert screen_for(2, 0, {0, 3}) == "picker"
    # USER|ALLY (e.g. Acupressure) opens the picker only while the ally lives
    assert screen_for(16 | 128, 0, ALL) == "picker"
    assert reachable(16 | 128, 0, ALL) == {0, 2}
    assert screen_for(16 | 128, 0, {0, 1, 3}) is None
    assert hits(4, 0, {0, 1, 2}) == [1]
