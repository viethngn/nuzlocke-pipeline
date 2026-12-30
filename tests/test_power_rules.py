import pytest

from pipeline.battle import power_rules
from pipeline.battle.power_rules import chain_power, shown_power


def test_foe_chain_uses_the_next_step_when_the_streak_is_known():
    mv = {"name": "Rollout", "effect_name": "EFFECT_ROLLOUT", "power": 30}
    assert shown_power(mv, "foe", ("Rollout", 2))[0] == 120      # third hit in a row
    assert shown_power(mv, "foe", None)[0] == 480                # unknown: the top step
    assert shown_power(mv, "foe", ("Tackle", 1))[0] == 30
    assert shown_power(mv, "foe", ("Rollout", 0))[0] == 30       # after a miss the chain starts over
    assert shown_power(mv, "foe", ("Rollout", 9))[0] == 480      # never past the top step
    assert shown_power(mv, "foe", ("Rollout", 1))[1]["grows_to"] == 480


def test_foe_rollout_after_defense_curl_is_doubled():
    mv = {"name": "Ice Ball", "effect_name": "EFFECT_ROLLOUT", "power": 30}
    assert shown_power(mv, "foe", ("", 0), curled=True)[0] == 60
    assert shown_power(mv, "foe", None, curled=True)[0] == 960


def test_foe_doubling_move_is_shown_doubled_and_says_why():
    mv = {"name": "Assurance", "effect_name": "EFFECT_ASSURANCE", "power": 60}
    power, keys = shown_power(mv, "foe", None)
    assert power == 120 and keys["power_assumed"].startswith("x2")


def test_our_growing_move_is_at_its_next_uses_power():
    mv = {"name": "Rollout", "effect_name": "EFFECT_ROLLOUT", "power": 30}
    power, keys = shown_power(mv, "you", ("Rollout", 2))
    assert power == 120 and keys["power_assumed"] == "x4: its next use in a row" and isinstance(keys["grows"], str)


def test_other_moves_have_no_rule():
    assert shown_power({"name": "Tackle", "effect_name": "EFFECT_HIT", "power": 40}, "foe", None) is None


def test_effect_names_exist_in_the_expansion_list():
    import json
    from pathlib import Path
    src = Path(__file__).parents[1] / "pipeline/rom/data/expansion_1_9_3_move_effects.json"
    known = set(json.loads(src.read_text())["effects"])
    tables = [v for k, v in vars(power_rules).items() if k.isupper() and isinstance(v, (dict, set, frozenset))]
    assert len(tables) >= 8                                          # every effect-keyed table, new ones included
    for t in tables:
        assert set(t) <= known, set(t) - known


def test_foe_echoed_voice_is_always_at_its_top_step():
    mv = {"name": "Echoed Voice", "effect_name": "EFFECT_ECHOED_VOICE", "power": 40}
    for streak in (("", 0), ("Echoed Voice", 1), ("Tackle", 1), None):
        power, keys = shown_power(mv, "foe", streak)
        assert power == 200 and "any battler" in keys["power_assumed"]
    assert chain_power(mv, ("Echoed Voice", 1)) == (None, 200)     # ours: next step not known, top known


@pytest.mark.parametrize("base, powers", [(40, (80, 160, 160, 160)), (10, (20, 40, 80, 160))])
def test_fury_cutter_is_never_above_160(base, powers):
    mv = {"name": "Fury Cutter", "effect_name": "EFFECT_FURY_CUTTER", "power": base}
    for landed, power in enumerate(powers, 1):
        streak = ("Fury Cutter", landed)
        assert shown_power(mv, "foe", streak)[0] == power
        assert shown_power(mv, "foe", streak)[1]["grows_to"] == 160
        assert chain_power(mv, streak) == (power, 160)             # the same numbers for ours
    assert shown_power(mv, "foe", ("", 0))[0] == base
    assert shown_power(mv, "foe", None)[0] == 160                  # unknown: the cap
    assert chain_power(mv, None) == (None, 160)


def test_rage_fist_is_shown_at_its_top_power_for_a_foe():
    mv = {"name": "Rage Fist", "effect_name": "EFFECT_RAGE_FIST", "power": 50}
    power, keys = shown_power(mv, "foe", ("", 0))
    assert power == 350 and "hit the user has taken" in keys["power_assumed"]
    power, keys = shown_power(mv, "you", ("", 0))
    assert power == 50 and set(keys) == {"grows"}


def test_unknown_rollout_streak_warns_of_an_unseen_defense_curl():
    mv = {"name": "Rollout", "effect_name": "EFFECT_ROLLOUT", "power": 30}
    assert "Defense Curl" in shown_power(mv, "foe", None)[1]["power_assumed"]
    assert "Defense Curl" not in shown_power(mv, "foe", ("", 0))[1]["power_assumed"]
