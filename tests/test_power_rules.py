from pipeline.battle.power_rules import CHAIN, DOUBLES, shown_power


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


def test_our_moves_keep_base_power():
    mv = {"name": "Rollout", "effect_name": "EFFECT_ROLLOUT", "power": 30}
    power, keys = shown_power(mv, "you", ("Rollout", 2))
    assert power == 30 and set(keys) == {"grows"} and isinstance(keys["grows"], str)


def test_other_moves_have_no_rule():
    assert shown_power({"name": "Tackle", "effect_name": "EFFECT_HIT", "power": 40}, "foe", None) is None


def test_effect_names_exist_in_the_expansion_list():
    import json
    from pathlib import Path
    src = Path(__file__).parents[1] / "pipeline/rom/data/expansion_1_9_3_move_effects.json"
    known = json.loads(src.read_text())["effects"]
    assert set(CHAIN) | set(DOUBLES) <= set(known)


def test_echoed_voice_counts_both_sides_uses():
    mv = {"name": "Echoed Voice", "effect_name": "EFFECT_ECHOED_VOICE", "power": 40}
    assert shown_power(mv, "foe", ("Tackle", 1), other=("Echoed Voice", 1))[0] == 80   # we used it last turn
    assert shown_power(mv, "foe", ("Echoed Voice", 1), other=("Echoed Voice", 1))[0] == 120
    assert shown_power(mv, "foe", ("Echoed Voice", 1), other=None)[0] == 200          # other side unknown: top
    assert shown_power(mv, "foe", ("Echoed Voice", 1))[0] == 200


def test_fury_cutter_uses_the_longest_table_while_the_cap_is_unverified():
    mv = {"name": "Fury Cutter", "effect_name": "EFFECT_FURY_CUTTER", "power": 40}
    assert shown_power(mv, "foe", None)[0] == 640
    assert shown_power(mv, "foe", ("Fury Cutter", 3))[0] == 320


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
