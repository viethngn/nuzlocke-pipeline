from pipeline.battle.seats import (
    MOVE_TARGET,
    battle_format,
    can_back_out,
    hits,
    partner_slots,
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


def test_move_target_overrides_as_get_battler_move_target_type():
    from types import SimpleNamespace as NS

    from pipeline.battle.seats import move_target
    T = MOVE_TARGET

    def mv(name, effect="EFFECT_HIT", target=T["selected"]):
        return NS(name=name, effect_name=effect, target=target)

    def mon(types=("Normal",), name="Fakemon"):
        return NS(types=list(types), name=name, item=None, ability="", volatile={})
    curse = mv("Curse", "EFFECT_CURSE")
    assert move_target(curse, mon(), None) == T["user"]
    assert move_target(curse, mon(("Normal", "Ghost")), None) == T["selected"]
    ef = mv("Expanding Force", "EFFECT_EXPANDING_FORCE")
    psychic = {"known": True, "terrain": "psychic"}
    assert move_target(ef, mon(), None) is None                         # terrain not read: unknown
    assert move_target(ef, mon(), {"known": False, "terrain": None}) is None
    assert move_target(ef, mon(), psychic) == T["both"]
    assert move_target(ef, mon(("Flying",)), psychic) == T["selected"]  # not grounded
    assert move_target(ef, mon(), {"known": True, "terrain": None}) == T["selected"]
    ts = mv("Tera Starstorm", "EFFECT_TERA_STARSTORM")
    assert move_target(ts, mon(name="Terapagos"), None) is None         # the Stellar form is not told apart
    assert move_target(ts, mon(), None) == T["selected"]
    assert move_target(mv("Tackle"), mon(), None) == T["selected"]


def test_partner_slots_by_order_and_ledger():
    from types import SimpleNamespace as NS

    from pipeline.nuzlocke.ledger import RunLedger
    ours, theirs = [NS(personality=p, species=1) for p in (1, 2, 3)], [NS(personality=p, species=1) for p in (7, 8, 9)]
    led = RunLedger()
    led.party_mons = {led.key(m): {} for m in ours}
    team = ours + theirs
    menu = [team[i] for i in (0, 3, 1, 2, 4, 5)]            # the open party menu of a battle beside a partner
    assert partner_slots("partner", team) == partner_slots("partner", team, led) == {3, 4, 5}
    assert partner_slots("partner", menu, led, "menu") == {1, 4, 5}
    assert partner_slots("partner", menu, None, "menu") == set()          # nobody named rather than guessed
    assert partner_slots("partner", theirs + ours, led) == set()          # slot 3 holds one of ours; 0-2 are never theirs
    assert partner_slots("partner", ours + [{"bad_checksum": True}, None, theirs[2]], led) == {5}
    assert partner_slots("partner", ours, led) == set()
    two = [NS(personality=m.personality, species=1, slot=s) for m, s in zip([*ours[:2], *theirs], (0, 1, 3, 4, 5))]
    assert partner_slots("partner", two) == partner_slots("partner", two, led) == {2, 3, 4}     # by the slot, not the index
    for fmt in ("single", "double", None):
        assert partner_slots(fmt, team, led) == partner_slots(fmt, menu, led, "menu") == set()
