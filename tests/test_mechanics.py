from types import SimpleNamespace as NS

import pytest

from pipeline.battle.condition_rules import end_of_turn
from pipeline.battle.mechanics import (_CONFUSION, _FLINCH, GEN_RULES, _ab, run_odds, acc_stage_mult, act_chance,
                                       breaks_abilities, crit_chance, effective_speed, flinch_chance, hit_chance,
                                       move_priority, norm_move, priority_blocked, rules_for, secondary_summary,
                                       stage_mult, status_move_check, switch_trap, turn_order)
from pipeline.battle.conditions import ConditionsTracker
from pipeline.rom.tables import Move

R9 = rules_for({"gen": 9})
R6 = rules_for({"gen": 6})
CHART = {"Electric": {"Ground": 0.0, "Water": 2.0, "Electric": 0.5},
         "Normal": {"Ghost": 0.0}}
KNOWN = {"weather": None, "side": {"you": {}, "foe": {}}, "terrain": None,
         "trick_room": None, "known": True}


def mon(name="Mon", types=("Normal",), ability="", item=None, spe=100, hp=100, status=None,
        gender=None, boosts=None, **vol):
    return NS(name=name, types=list(types), ability=ability, item=item, hp=hp, max_hp=100,
              stats={"spe": spe, "atk": 100, "def": 100, "spa": 100, "spd": 100},
              status={"name": status, "sleep_turns": vol.pop("sleep_turns", 0), "toxic_counter": 0},
              boosts=boosts or {}, gender=gender, volatile=vol)


def mv(name="Tackle", type="Normal", category="Physical", accuracy=100, priority=0, effect="",
       flags=(), secondary=()):
    return {"name": name, "type": type, "category": category, "power": 40, "accuracy": accuracy,
            "priority": priority, "effect_name": effect, "flags": set(flags),
            "secondary": list(secondary)}


def test_para_speed_gen9_vs_gen6():
    m = mon(spe=100, status="par")
    assert effective_speed(m, "you", KNOWN, R9) == 50
    assert effective_speed(m, "you", KNOWN, R6) == 25
    assert stage_mult(2) == 2 and stage_mult(-2) == 0.5 and acc_stage_mult(-1) == 0.75


def test_quick_feet_ignores_para():
    assert effective_speed(mon(spe=100, status="par", ability="Quick Feet"), "you", KNOWN, R9) == 150
    assert effective_speed(mon(spe=100, status="brn", ability="Quick Feet"), "you", KNOWN, R9) == 150


def test_speed_items_abilities_tailwind():
    assert effective_speed(mon(item="Choice Scarf"), "you", KNOWN, R9) == 150
    assert effective_speed(mon(item="Iron Ball"), "you", KNOWN, R9) == 50
    f = dict(KNOWN, weather="Rain", side={"you": {"tailwind": True}, "foe": {}})
    assert effective_speed(mon(ability="Swift Swim"), "you", f, R9) == 400


def test_priority_beats_speed():
    t = turn_order(mon(spe=10), mv("Quick Attack", priority=1), mon(spe=200), mv(), KNOWN, R9)
    assert t["first"] == "you"


def test_prankster_vs_dark():
    # Prankster bumps a status move above a faster foe
    t = turn_order(mon(spe=10, ability="Prankster"), mv("Growl", category="Status"),
                   mon(spe=200), mv(), KNOWN, R9)
    assert t["first"] == "you"
    r = status_move_check(mon(ability="Prankster"), mon(types=("Dark",)),
                          mv("Thunder Wave", "Electric", "Status", effect="EFFECT_PARALYZE"),
                          KNOWN, R9)
    assert not r["works"] and "Prankster" in r["why"]


def test_trick_room_reverses_and_unknown_foe_move():
    f = dict(KNOWN, trick_room=True)
    t = turn_order(mon(spe=10), mv(), mon(spe=200), None, f, R9)
    assert t["first"] == "you" and "foe: unknown move" in t["uncertain"]
    assert turn_order(mon(spe=100), mv(), mon(spe=100), mv(), KNOWN, R9)["first"] == "tie"


def test_uncertain_speed_modifiers():
    t = turn_order(mon(item="Quick Claw"), mv(), mon(ability="Stall"), mv(), KNOWN, R9)
    assert any("Quick Claw" in u for u in t["uncertain"])
    assert t["first"] == "you" and "Stall moves last" in t["why"]      # applied, not only listed (note 105)


def test_hit_chance_stages():
    base = mv(accuracy=80)
    a, d = mon(boosts={"acc": 1}), mon(boosts={"eva": 1})
    assert hit_chance(a, d, base, KNOWN, R9) == pytest.approx(0.8)
    assert hit_chance(mon(boosts={"acc": -1}), mon(), base, KNOWN, R9) == pytest.approx(0.6)
    assert hit_chance(a, d, mv(accuracy=100), KNOWN, R9) == 1.0  # capped
    assert hit_chance(mon(), mon(boosts={"eva": 6}), base, KNOWN, R9) == pytest.approx(0.8 / 3)
    # Keen Eye ignores evasion
    assert hit_chance(mon(ability="Keen Eye"), mon(boosts={"eva": 6}), base, KNOWN, R9) == pytest.approx(0.8)
    # accepts the Move dataclass too
    m = Move(id=1, name="Tackle", type=1, category=0, power=40, accuracy=90, pp=35)
    assert hit_chance(mon(), mon(), m, KNOWN, R9) == pytest.approx(0.9)


def test_never_miss_moves():
    assert hit_chance(mon(), mon(), mv(accuracy=0), KNOWN, R9) == 1.0
    assert hit_chance(mon(ability="No Guard"), mon(), mv(accuracy=50), KNOWN, R9) == 1.0
    assert hit_chance(mon(), mon(ability="No Guard"), mv(accuracy=50), KNOWN, R9) == 1.0
    assert hit_chance(mon(types=("Poison",)), mon(), mv("Toxic", accuracy=90), KNOWN, R9) == 1.0
    assert hit_chance(mon(types=("Poison",)), mon(), mv("Toxic", accuracy=90), KNOWN, R6) == 1.0
    assert hit_chance(mon(), mon(), mv("Blizzard", accuracy=70), dict(KNOWN, weather="Hail"), R9) == 1.0
    assert hit_chance(mon(), mon(), mv("Thunder", accuracy=70), dict(KNOWN, weather="Rain"), R9) == 1.0
    assert hit_chance(mon(), mon(), mv("Thunder", accuracy=70), dict(KNOWN, weather="Sun"), R9) == 0.5


def test_compound_eyes_and_hustle():
    assert hit_chance(mon(ability="Compound Eyes"), mon(), mv(accuracy=70), KNOWN, R9) == pytest.approx(0.91)
    assert hit_chance(mon(ability="Hustle"), mon(), mv(accuracy=100), KNOWN, R9) == pytest.approx(0.8)
    assert hit_chance(mon(ability="Hustle"), mon(), mv(accuracy=100, category="Special"), KNOWN, R9) == 1.0
    assert hit_chance(mon(), mon(item="Bright Powder"), mv(accuracy=100), KNOWN, R9) == pytest.approx(0.9)
    assert hit_chance(mon(), mon(ability="Sand Veil"), mv(accuracy=100), dict(KNOWN, weather="Sandstorm"),
                      R9) == pytest.approx(0.8)
    assert hit_chance(mon(item="Zoom Lens"), mon(), mv(accuracy=50), KNOWN, R9, moves_second=True) \
        == pytest.approx(0.6)


def test_act_chance_sleep_para_confusion_infatuation():
    m = mon(status="par", confusion_turns=2, infatuated=True)
    r = act_chance(m, R9)
    assert r["p"] == pytest.approx(0.75 * (1 - 1 / 3) * 0.5)
    assert any(x.startswith("PAR: 25%") for x in r["reasons"])
    assert act_chance(m, R6)["p"] == pytest.approx(0.75 * 0.5 * 0.5)
    assert act_chance(mon(status="slp", sleep_turns=3), R9)["p"] == 0
    assert act_chance(mon(status="slp", sleep_turns=3, ability="Early Bird"), R9)["p"] == 0
    assert act_chance(mon(status="slp", sleep_turns=2, ability="Early Bird"), R9)["p"] == 1
    assert act_chance(mon(status="slp", sleep_turns=3), R9, mv("Sleep Talk"))["p"] == 1
    assert act_chance(mon(status="frz"), R9)["p"] == pytest.approx(0.2)
    assert act_chance(mon(status="frz"), R9, mv("Flame Wheel", flags={"thaws_user"}))["p"] == 1
    assert act_chance(mon(recharge=True), R9)["p"] == 0
    assert act_chance(mon(flinched=True), R9)["p"] == 0
    assert act_chance(mon(infatuated=True, ability="Oblivious"), R9)["p"] == 1


def _truant_cond(*turns):
    """A tracked battle: each turn's foe lines (a list), then the menu comes back."""
    t = ConditionsTracker()
    t.set_names(you="Torchic", foe="Slaking")
    for lines in turns:
        for ln in lines:
            t.feed(ln)
        t.end_turn()
    return t.export()


def test_truant_phase_with_an_unconfirmed_phrase_takes_the_worse_case():
    slaking = mon(ability="Truant")
    for check, why in (({"loaf": False}, "the loaf text is not confirmed on this ROM"),
                       ({"recharge": False}, "the recharge text is not confirmed on this ROM"),
                       ({"loaf": False, "recharge": False}, "the loaf and recharge texts are not confirmed on this ROM")):
        t = ConditionsTracker(phrase_check=check)
        t.set_names(you="Torchic", foe="Slaking")
        t.feed("Foe SLAKING used Slack Off!")
        t.feed("Torchic used Tackle!")
        t.end_turn()
        moved = t.export()
        # today p 0 ("loafs this turn"): the foe is assumed to act, we are assumed to loaf
        assert act_chance(slaking, R9, None, moved, "foe") == {
            "p": 1.0, "reasons": [f"Truant: phase unknown, assumed to act ({why})"]}
        assert act_chance(slaking, R9, None, moved, "you") == {
            "p": 0.0, "reasons": [f"Truant: phase unknown, assumed to loaf ({why})"]}
    # confirmed phrases (or no battle_text.json) keep today's rule
    t = ConditionsTracker(phrase_check={"loaf": True, "recharge": True})
    t.set_names(you="Torchic", foe="Slaking")
    t.feed("Foe SLAKING used Slack Off!")
    t.end_turn()
    assert act_chance(slaking, R9, None, t.export(), "foe")["reasons"] == ["Truant: loafs this turn"]


def test_truant_phase_from_the_last_turn():
    slaking = mon(ability="Truant")
    moved = _truant_cond(["Foe SLAKING used Slack Off!"])
    r = act_chance(slaking, R9, None, moved, "foe")
    assert r["p"] == 0 and r["reasons"] == ["Truant: loafs this turn"]
    # loafed last turn, by its line or by no move after one before: acts now, loafs next
    for cond in (_truant_cond(["Foe SLAKING used Slack Off!"], ["Foe SLAKING is loafing around!"]),
                 _truant_cond(["Foe SLAKING used Slack Off!"], [])):
        r = act_chance(slaking, R9, None, cond, "foe")
        assert r["p"] == 1 and r["reasons"] == ["Truant: acts this turn, loafs next"]
    # a Truant acts on its first turn in: the battle start, or the turn after its switch-in
    fresh = _truant_cond()
    assert act_chance(slaking, R9, None, fresh, "you")["reasons"] == ["Truant: acts this turn, loafs next"]
    switched = _truant_cond(["Torchic used Tackle!"], ["Go! TORCHIC!"])
    # our phase after a mid-battle switch-in is unverified (the engine may toggle it at the switch-in's end)
    assert act_chance(slaking, R9, None, switched, "you") == {
        "p": 0.0, "reasons": ["Truant: phase unknown"]}
    foe_switched = _truant_cond(["Foe SLAKING used Slack Off!"], ["Foe sent out SLAKING!"])
    assert act_chance(slaking, R9, None, foe_switched, "foe")["p"] == 1
    # no action tracked after its first turn: the foe is assumed to act, we are not
    quiet = _truant_cond([])
    assert act_chance(slaking, R9, None, quiet, "foe")["p"] == 1
    assert act_chance(slaking, R9, None, quiet, "you")["p"] == 0
    # a suppressed Truant (Gastro Acid) acts every turn
    supp = _truant_cond(["Foe SLAKING used Slack Off!", "Foe SLAKING's ability was suppressed!"])
    assert act_chance(slaking, R9, None, supp, "foe") == {"p": 1.0, "reasons": []}
    assert act_chance(mon(ability="Truant", gastro_acid=True), R9, None, moved, "foe")["p"] == 1
    # a skipped menu (we recharged) folds two game turns into one: the foe's loaf is not firm, ours still counts
    odd = _truant_cond(["Torchic used Hyper Beam!", "Foe SLAKING used Slack Off!", "Torchic must recharge!"])
    assert act_chance(slaking, R9, None, odd, "foe")["reasons"] == ["Truant: loafs every other turn (phase unknown)"]
    assert act_chance(slaking, R9, None, odd, "you")["p"] == 0
    assert act_chance(slaking, R9)["reasons"] == ["Truant: loafs every other turn (phase unknown)"]
    assert act_chance(slaking, R9)["p"] == 1


def test_truant_dragged_in_acts_on_its_first_turn():
    slaking = mon(ability="Truant")
    roared = _truant_cond(["Foe ZIGZAGOON used Tackle!", "Torchic used Roar!", "Foe SLAKING was dragged out!"])
    assert act_chance(slaking, R9, None, roared, "foe")["p"] == 1


def test_truant_unread_loaf_wording_keeps_the_foe_acting(monkeypatch):
    from pipeline.battle import condition_phrases as cph
    # a folded turn (we recharge): the foe moved, then loafed; the loaf line is worded differently in this hack
    fold = [["Foe SLAKING used Slack Off!"],
            ["Torchic used Hyper Beam!", "Foe SLAKING used Slack Off!", "Torchic must recharge!",
             "Foe SLAKING is loafing around!"]]
    assert act_chance(mon(ability="Truant"), R9, None, _truant_cond(*fold), "foe")["p"] == 1
    monkeypatch.setattr(cph, "LOAF", ("is lazing about", None))
    assert act_chance(mon(ability="Truant"), R9, None, _truant_cond(*fold), "foe")["p"] == 1


def test_preview_truant_foe_loafs_after_a_move():
    from pipeline.battle.preview import battle_preview
    from tests.test_preview import FakeCalc, T, bmon, state
    s = state(bmon(1), bmon(2, ability="Truant"))
    s.conditions = _truant_cond([f"Foe {T.species(2).name.upper()} used Tackle!"])
    assert battle_preview(s, T, FakeCalc())["act"]["foe"]["p"] == 0


TWAVE = mv("Thunder Wave", "Electric", "Status", 90, effect="EFFECT_PARALYZE")


def test_thunder_wave_vs_ground_and_electric():
    r = status_move_check(mon(), mon(types=("Ground",)), TWAVE, KNOWN, R9, chart=CHART)
    assert not r["works"] and "Ground" in r["why"]
    r = status_move_check(mon(), mon(types=("Electric",)), TWAVE, KNOWN, R9, chart=CHART)
    assert not r["works"] and "Electric" in r["why"]
    assert status_move_check(mon(), mon(types=("Electric",)), TWAVE, KNOWN, R6, chart=CHART)["works"] is False
    assert status_move_check(mon(), mon(types=("Water",)), TWAVE, KNOWN, R9, chart=CHART)["works"]


def test_powder_vs_grass_and_overcoat():
    sp = mv("Sleep Powder", "Grass", "Status", flags={"powder"}, effect="EFFECT_SLEEP")
    assert not status_move_check(mon(), mon(types=("Grass",)), sp, KNOWN, R9)["works"]
    assert status_move_check(mon(), mon(types=("Grass",)), sp, KNOWN, rules_for({"gen": 5}))["works"]
    assert not status_move_check(mon(), mon(ability="Overcoat"), sp, KNOWN, R9)["works"]
    assert not status_move_check(mon(), mon(item="Safety Goggles"), sp, KNOWN, R9)["works"]
    assert status_move_check(mon(), mon(), sp, KNOWN, R9)["works"]


def test_already_statused_fails():
    r = status_move_check(mon(), mon(status="brn"), TWAVE, KNOWN, R9)
    assert not r["works"] and "already burned" in r["why"]
    toxic = mv("Toxic", "Poison", "Status", effect="EFFECT_TOXIC")
    assert not status_move_check(mon(), mon(types=("Steel",)), toxic, KNOWN, R9)["works"]
    assert status_move_check(mon(ability="Corrosion"), mon(types=("Steel",)), toxic, KNOWN, R9)["works"]
    wow = mv("Will-O-Wisp", "Fire", "Status", effect="EFFECT_WILL_O_WISP")
    assert not status_move_check(mon(), mon(types=("Fire",)), wow, KNOWN, R9)["works"]
    assert not status_move_check(mon(), mon(ability="Water Veil"), wow, KNOWN, R9)["works"]
    sleep = mv("Spore", "Grass", "Status", effect="EFFECT_SLEEP")
    assert not status_move_check(mon(), mon(ability="Insomnia"), sleep, KNOWN, R9)["works"]
    assert not status_move_check(mon(), mon(), sleep, dict(KNOWN, terrain="Electric Terrain"), R9)["works"]
    assert not status_move_check(mon(), mon(), sleep,
                                 dict(KNOWN, side={"you": {}, "foe": {"safeguard": True}}), R9)["works"]
    conf = mv("Confuse Ray", "Ghost", "Status", effect="EFFECT_CONFUSE")
    assert not status_move_check(mon(), mon(confusion_turns=2), conf, KNOWN, R9)["works"]
    assert not status_move_check(mon(), mon(ability="Own Tempo"), conf, KNOWN, R9)["works"]


def test_attract_gender_rules():
    at = mv("Attract", "Normal", "Status", effect="EFFECT_ATTRACT")
    assert status_move_check(mon(gender="M"), mon(gender="F"), at, KNOWN, R9)["works"]
    assert not status_move_check(mon(gender="M"), mon(gender="M"), at, KNOWN, R9)["works"]
    assert not status_move_check(mon(gender=None), mon(gender="F"), at, KNOWN, R9)["works"]
    assert not status_move_check(mon(gender="M"), mon(gender="F", infatuated=True), at, KNOWN, R9)["works"]
    assert not status_move_check(mon(gender="M"), mon(gender="F", ability="Oblivious"), at, KNOWN, R9)["works"]


def test_stat_drop_at_minus_six_and_clear_body():
    gl = mv("Growl", "Normal", "Status", effect="EFFECT_ATTACK_DOWN")
    assert not status_move_check(mon(), mon(boosts={"atk": -6}), gl, KNOWN, R9)["works"]
    assert not status_move_check(mon(), mon(ability="Clear Body"), gl, KNOWN, R9)["works"]
    assert not status_move_check(mon(), mon(ability="Hyper Cutter"), gl, KNOWN, R9)["works"]
    assert status_move_check(mon(), mon(ability="Hyper Cutter"),
                             mv("Leer", effect="EFFECT_DEFENSE_DOWN", category="Status"), KNOWN, R9)["works"]
    assert "Contrary" in status_move_check(mon(), mon(ability="Contrary"), gl, KNOWN, R9)["why"]
    assert not status_move_check(mon(), mon(ability="Mirror Armor"), gl, KNOWN, R9)["works"]
    sw = mv("Swords Dance", "Normal", "Status", effect="EFFECT_ATTACK_UP_2")
    assert not status_move_check(mon(boosts={"atk": 6}), mon(), sw, KNOWN, R9)["works"]
    assert status_move_check(mon(boosts={"atk": 5}), mon(), sw, KNOWN, R9)["works"]


def test_substitute_blocks_non_sound():
    r = status_move_check(mon(), mon(substitute=True), TWAVE, KNOWN, R9)
    assert not r["works"] and "Substitute" in r["why"]
    sing = mv("Sing", "Normal", "Status", flags={"sound"}, effect="EFFECT_SLEEP")
    assert status_move_check(mon(), mon(substitute=True), sing, KNOWN, R9)["works"]
    assert not status_move_check(mon(), mon(ability="Soundproof"), sing, KNOWN, R9)["works"]
    assert not status_move_check(mon(), mon(ability="Magic Bounce"), TWAVE, KNOWN, R9)["works"]


LEECH = mv("Leech Seed", "Grass", "Status", accuracy=90, effect="EFFECT_LEECH_SEED")


def test_leech_seed_fails_on_grass_and_seeded():
    # live tides-04: Leech Seed vs Shroomish showed "works: true"; the game said "It doesn't affect" it
    r = status_move_check(mon(), mon(types=("Grass", "Fighting")), LEECH, KNOWN, R9)
    assert r["works"] is False and "Grass" in r["why"]
    r = status_move_check(mon(), mon(leech_seed=True), LEECH, KNOWN, R9)
    assert r["works"] is False and "already seeded" in r["why"]
    assert status_move_check(mon(), mon(substitute=True), LEECH, KNOWN, R9)["works"] is False
    assert status_move_check(mon(), mon(ability="Magic Bounce"), LEECH, KNOWN, R9)["works"] is False
    # Safeguard and Misty Terrain do not stop it, and the field does not matter
    f = dict(KNOWN, known=False, terrain="Misty Terrain", side={"you": {}, "foe": {"safeguard": True}})
    assert status_move_check(mon(), mon(), LEECH, f, R9) == {"works": True, "why": "works"}


def test_unmodelled_status_move_is_unknown_not_works():
    taunt = mv("Taunt", "Dark", "Status", effect="EFFECT_TAUNT")
    r = status_move_check(mon(), mon(), taunt, KNOWN, R9)
    assert r["works"] == "unknown" and "EFFECT_TAUNT" in r["why"]


def test_self_targeting_move_ignores_the_targets_blockers():
    # MOVE_TARGET_USER (16): the foe's Substitute, Magic Bounce or Good as Gold have no say over Recover
    rec = dict(mv("Recover", "Normal", "Status", effect="EFFECT_RESTORE_HP"), target=16)
    for foe in (mon(substitute=True), mon(ability="Magic Bounce"), mon(ability="Good as Gold"),
                mon(types=("Dark",))):
        assert status_move_check(mon(ability="Prankster", hp=40), foe, rec, KNOWN, R9)["works"] is True


@pytest.mark.parametrize("user,target,move,field,word", [
    (mon(), mon(types=("Grass",)), mv("Stun Spore", "Grass", "Status", flags={"powder"}, effect="EFFECT_PARALYZE"),
     KNOWN, "powder"),
    (mon(), mon(ability="Overcoat"), mv("Spore", "Grass", "Status", flags={"powder"}, effect="EFFECT_SLEEP"),
     KNOWN, "Overcoat"),
    (mon(), mon(types=("Poison",)), mv("Poison Gas", "Poison", "Status", effect="EFFECT_POISON"), KNOWN, "Poison"),
    (mon(), mon(types=("Electric",)), mv("Glare", "Normal", "Status", effect="EFFECT_PARALYZE"), KNOWN, "Electric"),
    (mon(), mon(ability="Vital Spirit"), mv("Hypnosis", "Psychic", "Status", effect="EFFECT_SLEEP"), KNOWN, "Vital"),
    (mon(), mon(ability="Sweet Veil"), mv("Yawn", "Normal", "Status", effect="EFFECT_YAWN"), KNOWN, "Sweet"),
    (mon(), mon(), mv("Toxic", "Poison", "Status", effect="EFFECT_TOXIC"), dict(KNOWN, terrain="Misty Terrain"),
     "Misty"),
    (mon(), mon(ability="Good as Gold"), mv("Toxic", "Poison", "Status", effect="EFFECT_TOXIC"), KNOWN, "Gold"),
    (mon(ability="Prankster"), mon(types=("Dark",)), LEECH, KNOWN, "Prankster"),
    (mon(), mon(status="slp"), mv("Toxic", "Poison", "Status", effect="EFFECT_TOXIC"), KNOWN, "already"),
])
def test_status_immunities(user, target, move, field, word):
    r = status_move_check(user, target, move, field, R9)
    assert r["works"] is False and word in r["why"]


def test_secondary_serene_grace_shield_dust():
    m = mv("Flamethrower", "Fire", "Special", secondary=[{"effect": 3, "chance": 10, "self": False}])
    assert secondary_summary(mon(), mon(), m, R9) == ["10% burn"]
    assert secondary_summary(mon(ability="Serene Grace"), mon(), m, R9) == ["20% burn"]
    assert secondary_summary(mon(ability="Sheer Force"), mon(), m, R9) == []
    assert secondary_summary(mon(), mon(ability="Shield Dust"), m, R9) == []
    assert secondary_summary(mon(), mon(item="Covert Cloak"), m, R9) == []
    assert secondary_summary(mon(), mon(types=("Fire",)), m, R9) == []
    assert secondary_summary(mon(), mon(status="par"), m, R9) == []
    fl = mv("Bite", secondary=[{"effect": 9, "chance": 30, "self": False}])
    assert secondary_summary(mon(), mon(), fl, R9, user_first=False) == []
    assert secondary_summary(mon(), mon(), fl, R9, user_first=True) == ["30% flinch"]
    odd = mv("X", secondary=[{"effect": 99, "chance": 20, "self": False}])     # not in battle.h 1.9.3: said unknown
    assert secondary_summary(mon(), mon(), odd, R9) == ["20% unknown effect 99"]
    # live rows read "100% effect 55" (Knock Off) and "100% effect 14" (Sand Tomb): battle.h names them
    ko = mv("Knock Off", secondary=[{"effect": 55, "chance": 0, "self": False}])
    assert secondary_summary(mon(), mon(), ko, R9) == ["100% knocks off the item"]
    trap = mv("Sand Tomb", secondary=[{"effect": 14, "chance": 0, "self": False}])
    assert secondary_summary(mon(), mon(), trap, R9) == ["100% trap (binding)"]


def test_secondary_stat_changes_by_name_and_contrary_simple():
    # expansion 1.9.3 MOVE_EFFECT ids: DEF_MINUS_1 23, SPD_MINUS_1 24, ATK_DEF_DOWN 38, SP_ATK_MINUS_2 49
    smash = mv("Rock Smash", "Fighting", secondary=[{"effect": 23, "chance": 50, "self": False}])
    assert secondary_summary(mon(), mon(), smash, R9) == ["50% Defense -1"]
    assert secondary_summary(mon(), mon(ability="Contrary"), smash, R9) == ["50% Defense -1 (Contrary: raises it)"]
    assert secondary_summary(mon(), mon(ability="Simple"), smash, R9) == ["50% Defense -1 (Simple: doubled)"]
    # Mold Breaker ignores the target's Contrary
    assert secondary_summary(mon(ability="Mold Breaker"), mon(ability="Contrary"), smash, R9) == ["50% Defense -1"]
    tomb = mv("Rock Tomb", "Rock", secondary=[{"effect": 24, "chance": 0, "self": False}])
    assert secondary_summary(mon(), mon(), tomb, R9) == ["100% Speed -1"]
    # a self effect is turned by the user's own ability
    sp = mv("Superpower", "Fighting", secondary=[{"effect": 38, "chance": 0, "self": True}])
    assert secondary_summary(mon(), mon(), sp, R9) == ["100% self Attack -1, Defense -1"]
    assert secondary_summary(mon(ability="Contrary"), mon(), sp, R9) == [
        "100% self Attack -1, Defense -1 (Contrary: raises it)"]
    oh = mv("Overheat", "Fire", secondary=[{"effect": 49, "chance": 0, "self": True}])
    assert secondary_summary(mon(ability="Simple"), mon(), oh, R9) == ["100% self Sp. Atk -2 (Simple: doubled)"]
    ups = mv("Ancient Power", "Rock", secondary=[{"effect": 35, "chance": 10, "self": True}])
    assert secondary_summary(mon(ability="Contrary"), mon(), ups, R9) == [
        "10% self all stats +1 (Contrary: lowers it)"]
    # the target's Shield Dust / Covert Cloak stop only effects on the target, never the user's own
    assert secondary_summary(mon(ability="Contrary"), mon(ability="Shield Dust"), sp, R9) == [
        "100% self Attack -1, Defense -1 (Contrary: raises it)"]
    assert secondary_summary(mon(), mon(item="Covert Cloak"), sp, R9) == ["100% self Attack -1, Defense -1"]
    # Sheer Force removes chance effects only: a sure self drop (chance 0) stays
    cc = mv("Close Combat", "Fighting", secondary=[{"effect": 56, "chance": 0, "self": True}])
    assert secondary_summary(mon(ability="Sheer Force"), mon(), cc, R9) == ["100% self Defense -1, Sp. Def -1"]
    assert secondary_summary(mon(ability="Sheer Force"), mon(), smash, R9) == []
    # V-create (MOVE_EFFECT_V_CREATE 62)
    vc = mv("V-create", "Fire", secondary=[{"effect": 62, "chance": 0, "self": True}])
    assert secondary_summary(mon(), mon(), vc, R9) == ["100% self Defense -1, Sp. Def -1, Speed -1"]


def test_unknown_field_says_probably():
    sleep = mv("Spore", "Grass", "Status", effect="EFFECT_SLEEP")
    r = status_move_check(mon(), mon(), sleep, dict(KNOWN, known=False), R9)
    assert r["works"] and r["why"].startswith("probably")
    assert status_move_check(mon(), mon(), sleep, KNOWN, R9)["why"].startswith("works")
    r = status_move_check(mon(), mon(), mv("Odd", category="Status", effect="EFFECT_FOO"), KNOWN, R9)
    assert r["works"] == "unknown" and r["why"].startswith("unknown")


def test_rules_for_profile_overrides():
    prof = NS(mechanics={"gen": 9, "overrides": {"para_speed": 0.25}, "evidence": []})
    r = rules_for(prof)
    assert r["para_speed"] == 0.25 and r["confusion_self_hit"] == pytest.approx(1 / 3)
    assert r["assumed"] is False
    assert rules_for(NS(mechanics={}))["assumed"] is True
    assert GEN_RULES[4]["sleep_turns"] == (2, 5) and GEN_RULES[5]["crit_mult"] == 2.0
    assert GEN_RULES[7]["crit_stage_chances"][0] == pytest.approx(1 / 24)
    assert GEN_RULES[6]["burn_halves_facade"] is False and GEN_RULES[5]["burn_halves_facade"] is True


def test_raised_multi_stat_contrary_simple_and_clamp():
    from pipeline.battle.mechanics import SETUP_STAGES, raised
    assert raised({"atk": 0, "spe": 0}, "EFFECT_DRAGON_DANCE", "") == {"atk": 1, "spe": 1}
    assert raised({"atk": 0, "spe": 0}, "EFFECT_DRAGON_DANCE", "Contrary") == {"atk": -1, "spe": -1}
    assert raised({}, "EFFECT_BULK_UP", "Simple") == {"atk": 2, "def": 2}
    assert raised({"atk": 5}, "EFFECT_ATTACK_UP_2", "") == {"atk": 6}
    assert raised({}, "EFFECT_SHELL_SMASH", "") == {"atk": 2, "spa": 2, "spe": 2, "def": -1, "spd": -1}
    assert raised({"atk": -3}, "EFFECT_BELLY_DRUM", "Contrary") == {"atk": 6}   # set, not raised: the foe's worst
    assert raised({}, "EFFECT_GROWTH", "") == {"atk": 2, "spa": 2}             # sun not checked: the larger raise
    assert "EFFECT_ACUPRESSURE" not in SETUP_STAGES


def test_setup_moves_are_modelled_in_the_status_check():
    dd = mv("Dragon Dance", "Dragon", "Status", effect="EFFECT_DRAGON_DANCE")
    r = status_move_check(mon(), mon(), dd, KNOWN, R9)
    assert r["works"] is True and "atk +0 -> +1" in r["why"]
    assert status_move_check(mon(boosts={"atk": 6, "spe": 6}), mon(), dd, KNOWN, R9)["works"] is False
    sd = mv("Swords Dance", "Normal", "Status", effect="EFFECT_ATTACK_UP_2")
    assert status_move_check(mon(boosts={"atk": 6}), mon(), sd, KNOWN, R9)["works"] is False
    bd = mv("Belly Drum", "Normal", "Status", effect="EFFECT_BELLY_DRUM")
    assert status_move_check(mon(hp=50), mon(), bd, KNOWN, R9)["works"] is False
    assert status_move_check(mon(hp=51), mon(), bd, KNOWN, R9)["works"] is True


def test_a_semi_invulnerable_target_is_missed_only_by_a_move_that_goes_first_and_cannot_reach_it():
    """Audit 3-preview #9: a foe underground kept its normal hit chance. It is missed when the attacker moves first
    (moving second, the hidden one has landed and surfaced), unless No Guard, a move not aimed at it, or a move whose
    ROM flag reaches that state."""
    hidden = mon(semi_invulnerable="underground")
    assert hit_chance(mon(), hidden, mv(accuracy=100), KNOWN, R9, moves_second=False) == 0.0
    assert hit_chance(mon(), hidden, mv(accuracy=0), KNOWN, R9, moves_second=False) == 0.0   # a sure-hit move too
    assert hit_chance(mon(), hidden, mv(), KNOWN, R9, moves_second=True) == 1.0
    assert hit_chance(mon(), hidden, mv(), KNOWN, R9) == 1.0                                # order unknown
    assert hit_chance(mon(ability="No Guard"), hidden, mv(), KNOWN, R9, moves_second=False) == 1.0
    assert hit_chance(mon(), hidden, {**mv(accuracy=0, category="Status"), "target": 16}, KNOWN, R9,
                      moves_second=False) == 1.0                                             # on itself
    assert hit_chance(mon(), hidden, mv(flags={"damages_underground"}), KNOWN, R9, moves_second=False) == 1.0
    assert hit_chance(mon(), mon(semi_invulnerable="air"), mv(flags={"damages_underground"}), KNOWN, R9,
                      moves_second=False) == 0.0
    for f in ("damages_airborne", "damages_airborne_double"):
        assert hit_chance(mon(), mon(semi_invulnerable="air"), mv(flags={f}), KNOWN, R9, moves_second=False) == 1.0


# -- running from a wild battle (task 15) --------------------------------------------------------
def test_run_odds_by_the_escape_formula():
    r9 = GEN_RULES[9]
    me, foe = mon(spe=40, ability="Blaze"), mon(spe=80, ability="Keen Eye")
    assert run_odds(me, foe, 0, r9) == {"tries": 0, "chance": 64 / 256, "next_chance": 94 / 256}
    assert run_odds(me, foe, 1, r9)["chance"] == (64 + 30) / 256
    assert run_odds(me, foe, 7, r9)["chance"] == (64 + 210 - 256) / 256       # a u8: it wraps
    assert run_odds(mon(spe=90, ability="Blaze"), foe, 0, r9)["chance"] == 1.0
    assert run_odds(mon(spe=40, boosts={"spe": 6}, ability="Blaze"), foe, 0, r9)["chance"] == 64 / 256   # raw stats


def test_run_odds_blocked_sure_or_unknown():
    r9 = GEN_RULES[9]
    slow, trap = mon(spe=40, ability="Blaze"), mon(spe=80, ability="Arena Trap")
    assert run_odds(slow, trap, 0, r9)["blocked"].startswith("the foe's Arena Trap")
    assert run_odds(mon(spe=40, types=("Flying",), ability="Blaze"), trap, 0, r9)["chance"] == 64 / 256
    assert run_odds(mon(spe=200, ability="Blaze"), mon(ability="Shadow Tag"), 0, r9)["chance"] == 0.0
    assert run_odds(mon(spe=40, ability="Blaze", cant_escape=True), mon(spe=80, ability="Keen Eye"), 0, r9)["blocked"]
    assert run_odds(mon(spe=40, ability="Run Away"), mon(spe=80, ability="Keen Eye"), 0, r9)["sure"] == "Run Away"
    assert run_odds(mon(spe=40, item="Smoke Ball"), mon(spe=80, ability="Keen Eye"), 0, r9)["sure"] == "Smoke Ball"
    assert run_odds(mon(spe=40, types=("Ghost",)), trap, 0, r9)["sure"] == "Ghost type"
    assert "blocked" in run_odds(mon(spe=40, types=("Ghost",)), trap, 0, GEN_RULES[5])
    assert run_odds(slow, mon(spe=80), 0, r9)["chance"] is None                     # the foe's ability unread
    assert run_odds(slow, mon(spe=80, ability="Keen Eye"), None, r9)["unknown"]     # earlier tries unknown


def test_run_odds_engine_order_traps_and_ties():
    r9 = GEN_RULES[9]
    slow, fast = dict(spe=40), mon(spe=80, ability="Keen Eye")
    # Smoke Ball, Ghost and Run Away come before any trap (IsRunningFromBattleImpossible)
    assert run_odds(mon(**slow, ability="Run Away"), mon(spe=80, ability="Arena Trap"), 0, r9)["sure"] == "Run Away"
    assert run_odds(mon(**slow, item="Smoke Ball", cant_escape=True), fast, 0, r9)["sure"] == "Smoke Ball"
    assert run_odds(mon(**slow, types=("Steel",), ability="Blaze"), mon(spe=80, ability="Magnet Pull"), 0,
                    r9)["blocked"] == "the foe's Magnet Pull (you are Steel)"
    assert run_odds(mon(**slow, ability="Blaze"), fast, 0, r9, {"fairy_lock": True})["blocked"] == \
        "you are trapped by Fairy Lock"
    for k, name in (("wrapped", "a binding move"), ("bound", "a binding move"), ("ingrain", "Ingrain"),
                    ("sky_dropped", "Sky Drop")):
        assert run_odds(mon(**slow, ability="Blaze", **{k: True}), fast, 0, r9)["blocked"] == \
            f"you are trapped by {name}"
    assert run_odds(mon(**slow, ability="Blaze", item="Shed Shell", ingrain=True), fast, 0, r9)["chance"] == 64 / 256
    unread = run_odds(mon(**slow, ability="Blaze", ingrain=None), fast, 0, r9, {"fairy_lock": None})
    assert unread["chance"] is None and "Ingrain or Fairy Lock" in unread["unknown"]
    assert run_odds(mon(spe=80, ability="Blaze"), fast, 0, r9)["chance"] == 1.0      # equal Speed: sure


def test_run_odds_first_battle_blocks_before_smoke_ball():
    r = run_odds(mon(spe=200, item="Smoke Ball"), mon(spe=80, ability="Keen Eye"), 0, GEN_RULES[9],
                 {"first_battle": True})
    assert r["blocked"] == "the game's first battle: no running" and r["chance"] == 0.0


def test_move_effect_names_come_from_the_engine_data_file():
    import pipeline.battle.mechanics as M
    from pipeline.rom.engine import load_engine_data
    ids = load_engine_data("move_effect_ids")["ids"]
    assert ids["MOVE_EFFECT_FREEZE"] == 4 and M.MOVE_EFFECT_NAMES[4] == "freeze"
    assert M._WORDS["MOVE_EFFECT_FREEZE"] == "freeze"
    assert set(M._WORDS) <= set(ids)          # every worded name is an id of the engine


def test_a_ghosts_curse_costs_it_hp_and_curses_the_target_in_every_generation():
    curse = mv("Curse", "Ghost", "Status", 0, effect="EFFECT_CURSE", flags=("ignores_protect",))
    ghost = mon(types=("Normal", "Ghost"))
    for rules in (rules_for({"gen": 3}), R9):
        def check(user=ghost, move=curse, **vol):
            return status_move_check(user, mon(**vol), move, KNOWN, rules)
        ok = check()
        assert ok["works"] is True and "50 HP" in ok["why"] and "1/4" in ok["why"] and "raises" not in ok["why"]
        assert "faint" not in ok["why"] and "faint" in check(mon(types=("Ghost",), hp=50))["why"]
        assert "faint" not in check(mon(types=("Ghost",), hp=51))["why"]
        assert check(cursed=True) == check(curse=True) == {"works": False, "why": "already cursed"}
        assert "Substitute" in check(substitute=True)["why"]
        assert check(move={**curse, "flags": {"ignores_substitute"}}, substitute=True)["works"] is True
        assert check(ability="Magic Bounce")["works"] is True and "Magic Guard" in check(ability="Magic Guard")["why"]
        plain = check(mon(), substitute=True, cursed=True)           # not a Ghost: on its user, whatever the target has
        assert plain["why"] == "raises: atk +0 -> +1, def +0 -> +1, spe +0 -> -1"


# -- Gastro Acid and what ignores an ability ---------------------------------------------------------

SUNSTEEL = "Sunsteel Strike"
DROP, SLEEP = "EFFECT_ATTACK_DOWN", "EFFECT_SLEEP"


def _sec(eff):      # MOVE_EFFECT_NAMES ids
    return [{"effect": eff, "chance": 30, "self": False}]


def _works(u, t, m, field=KNOWN):
    return status_move_check(u, t, m, field, R9)["works"]


# {case: (the target's ability, True while that ability stops the move)}: every place that asks whether it is ignored
_BROKEN = {
    "priority": ("Queenly Majesty", lambda u, t, n: bool(priority_blocked(u, mv(n, priority=1), t, KNOWN, R9))),
    "flinch, Inner Focus": ("Inner Focus", lambda u, t, n: not flinch_chance(u, mv(n, secondary=_sec(_FLINCH)), t)),
    "flinch, Shield Dust": ("Shield Dust", lambda u, t, n: not flinch_chance(u, mv(n, secondary=_sec(_FLINCH)), t)),
    "crit": ("Shell Armor", lambda u, t, n: not crit_chance(u, t, mv(n), R9)),
    "secondary, Shield Dust": ("Shield Dust", lambda u, t, n: not secondary_summary(u, t, mv(n, secondary=_sec(3)), R9)),
    "secondary, its status": ("Water Veil", lambda u, t, n: not secondary_summary(u, t, mv(n, secondary=_sec(3)), R9)),
    "secondary, flinch": ("Inner Focus", lambda u, t, n: not secondary_summary(u, t, mv(n, secondary=_sec(_FLINCH)), R9)),
    "secondary, confusion": ("Own Tempo", lambda u, t, n: not secondary_summary(u, t, mv(n, secondary=_sec(_CONFUSION)), R9)),
    "status": ("Insomnia", lambda u, t, n: not _works(u, t, mv(n, category="Status", effect=SLEEP))),
    "status, Leaf Guard": ("Leaf Guard", lambda u, t, n: not _works(u, t, mv(n, category="Status", effect=SLEEP),
                                                                    {**KNOWN, "weather": "Sun"})),
    "Magic Bounce": ("Magic Bounce", lambda u, t, n: not _works(u, t, mv(n, category="Status", effect=SLEEP))),
    "Good as Gold": ("Good as Gold", lambda u, t, n: not _works(u, t, mv(n, category="Status", effect=SLEEP))),
    "Overcoat": ("Overcoat", lambda u, t, n: not _works(u, t, mv(n, category="Status", effect=SLEEP, flags={"powder"}))),
    "Soundproof": ("Soundproof", lambda u, t, n: not _works(u, t, mv(n, category="Status", effect=SLEEP, flags={"sound"}))),
    "confuse": ("Own Tempo", lambda u, t, n: not _works(u, t, mv(n, category="Status", effect="EFFECT_CONFUSE"))),
    "attract": ("Oblivious", lambda u, t, n: not _works(u, t, mv(n, category="Status", effect="EFFECT_ATTRACT"))),
    **{f"drop, {a}": (a, lambda u, t, n: not _works(u, t, mv(n, category="Status", effect=DROP)))
       for a in ("Mirror Armor", "Clear Body", "Hyper Cutter")},
}


@pytest.mark.parametrize("case", _BROKEN)
def test_what_ignores_an_ability_and_what_gastro_acid_takes(case):
    ability, stops = _BROKEN[case]
    M, F = {"gender": "M"}, {"gender": "F"}
    guard = mon(ability=ability, **F)
    assert stops(mon(**M), guard, "Tackle") and stops(mon(ability="Pressure", **M), guard, "Tackle")   # unread: it holds
    for breaker in ("Mold Breaker", "Teravolt", "Turboblaze"):
        assert not stops(mon(ability=breaker, **M), guard, "Tackle")
        assert stops(mon(ability=breaker, gastro_acid=True, **M), guard, "Tackle")     # its ability is off
    assert not stops(mon(**M), guard, SUNSTEEL)
    assert not stops(mon(ability="Mold Breaker", gastro_acid=True, **M), guard, SUNSTEEL)     # the move's own rule stays
    assert not stops(mon(ability="Pressure", **M), mon(ability=ability, gastro_acid=True, **F), "Tackle")
    shielded = mon(ability=ability, item="Ability Shield", **F)
    assert stops(mon(ability="Mold Breaker", **M), shielded, "Tackle") and stops(mon(**M), shielded, SUNSTEEL)
    shielded.volatile = {"gastro_acid": True}                                          # no help against Gastro Acid
    assert not stops(mon(ability="Pressure", **M), shielded, "Tackle")


def test_breaks_abilities_tells_an_unread_ability_from_a_suppressed_one():
    hit = norm_move(mv())
    assert breaks_abilities(mon(), hit) is None and breaks_abilities(mon(gastro_acid=True), hit) is False
    assert breaks_abilities(mon(ability="Mold Breaker"), hit) is True
    assert breaks_abilities(mon(), norm_move(mv("Moongeist Beam"))) is True
    shield = mon(item="Ability Shield")
    assert not any(breaks_abilities(u, norm_move(m), shield) is not False
                   for u in (mon(), mon(ability="Teravolt")) for m in (mv(), mv(SUNSTEEL)))
    assert breaks_abilities(mon(ability="Teravolt", item="Ability Shield"), hit, mon()) is True      # its own is no help
    assert _ab(mon()) == "" and _ab(None) == "" and _ab(mon(gastro_acid=True)) == "suppressed"


def test_gastro_acid_turns_speed_accuracy_and_crit_abilities_off():
    off = {"gastro_acid": True}
    for ability, f in (("Swift Swim", {"weather": "Rain"}), ("Chlorophyll", {"weather": "Sun"}),
                       ("Surge Surfer", {"terrain": "Electric"})):
        assert effective_speed(mon(ability=ability), "you", {**KNOWN, **f}, R9) == 200
        assert effective_speed(mon(ability=ability, **off), "you", {**KNOWN, **f}, R9) == 100
    assert effective_speed(mon(ability="Quick Feet", status="par", **off), "you", KNOWN, R9) == 50
    assert effective_speed(mon(ability="Slow Start", **off), "you", KNOWN, R9) == 100
    growl = mv("Growl", category="Status")
    assert move_priority(mon(ability="Prankster"), growl, R9) == 1
    assert move_priority(mon(ability="Prankster", **off), growl, R9) == 0
    assert turn_order(mon(ability="Stall", **off), mv(), mon(spe=50), mv(), KNOWN, R9)["first"] == "you"

    half = mv(accuracy=50)
    assert hit_chance(mon(ability="No Guard", **off), mon(ability="No Guard", **off), half, KNOWN, R9) == 0.5
    assert hit_chance(mon(ability="Compound Eyes", **off), mon(), half, KNOWN, R9) == 0.5
    sand = {**KNOWN, "weather": "Sandstorm"}
    assert hit_chance(mon(), mon(ability="Sand Veil", **off), mv(), sand, R9) == 1.0
    assert hit_chance(mon(), mon(ability="Unaware", **off), mv(accuracy=100), KNOWN, R9) == 1.0

    assert crit_chance(mon(ability="Super Luck", **off), mon(), mv(), R9) == crit_chance(mon(), mon(), mv(), R9)
    assert crit_chance(mon(ability="Merciless", **off), mon(status="psn"), mv(), R9) < 1


def test_gastro_acid_grounds_levitate_and_frees_a_runner():
    psychic = {**KNOWN, "terrain": "Psychic"}
    quick = mv("Quick Attack", priority=1)
    assert priority_blocked(mon(), quick, mon(ability="Levitate"), psychic, R9) is None
    assert "Psychic Terrain" in priority_blocked(mon(), quick, mon(ability="Levitate", gastro_acid=True), psychic, R9)
    slow, fast = mon(spe=50), mon(spe=40, ability="Shadow Tag", gastro_acid=True)
    assert run_odds(slow, fast, 0, R9)["chance"] == 1.0                    # suppressed is known to hold nobody
    fast.volatile = {}
    assert run_odds(slow, fast, 0, R9)["chance"] == 0.0
    fast.ability = ""
    assert run_odds(slow, fast, 0, R9)["chance"] is None                   # unread is not known


def test_gastro_acid_makes_a_setup_move_plain():
    sd = mv("Swords Dance", category="Status", effect="EFFECT_ATTACK_UP_2")
    why = lambda **v: status_move_check(mon(ability="Contrary", **v), mon(), sd, KNOWN, R9)["why"]  # noqa: E731
    assert "+0 -> -2" in why() and "+0 -> +2" in why(gastro_acid=True)


def test_gastro_acid_at_the_end_of_the_turn():
    def left(ability, weather=None, **v):
        m = mon(ability=ability, hp=50, **v)
        return end_of_turn("you", m, mon(), None, {"weather": weather}, R9)["hp_after"]
    assert left("Magic Guard", "sand") == 50 and left("Magic Guard", "sand", gastro_acid=True) == 44
    assert left("Sand Veil", "sand") == 50 and left("Sand Veil", "sand", gastro_acid=True) == 44
    assert left("Rain Dish", "rain") == 56 and left("Rain Dish", "rain", gastro_acid=True) == 50
    assert left("Solar Power", "sun") == 38 and left("Solar Power", "sun", gastro_acid=True) == 50


# -- what keeps a Pokemon in (shared by RUN and a switch) ------------------------------------------------------------
@pytest.mark.parametrize("me, foe, field, why", [
    ({"wrapped": True}, {}, {}, "a binding move"), ({"cant_escape": True}, {}, {}, "Mean Look"),
    ({"ingrain": True}, {}, {}, "Ingrain"), ({"no_retreat": True, "cant_escape": True}, {}, {}, "a move like it"),
    ({}, {}, {"fairy_lock": True}, "Fairy Lock"), ({}, {"ability": "Shadow Tag"}, {}, "Shadow Tag"),
    ({"ability": "Shadow Tag"}, {"ability": "Shadow Tag"}, {}, None),
    ({"ability": "Shadow Tag", "gastro_acid": True}, {"ability": "Shadow Tag"}, {}, "Shadow Tag"),
    ({}, {"ability": "Shadow Tag", "gastro_acid": True}, {}, None),
    ({}, {"ability": "Arena Trap"}, {}, "Arena Trap"), ({"types": ("Flying",)}, {"ability": "Arena Trap"}, {}, None),
    ({"ability": "Levitate"}, {"ability": "Arena Trap"}, {}, None),
    ({"types": ("Flying",)}, {"ability": "Arena Trap"}, {"gravity": True}, "Arena Trap"),
    ({}, {"ability": "Magnet Pull"}, {}, None), ({"types": ("Steel",)}, {"ability": "Magnet Pull"}, {}, "Magnet Pull"),
    ({"types": ("Ghost",), "cant_escape": True}, {"ability": "Shadow Tag"}, {"fairy_lock": True}, None),
    ({"item": "Shed Shell", "wrapped": True}, {"ability": "Shadow Tag"}, {}, None),
    ({"item": "Smoke Ball", "wrapped": True}, {}, {}, "a binding move"),
    ({"ability": "Run Away"}, {"ability": "Shadow Tag"}, {}, "Shadow Tag"),
    ({"hp": 0, "wrapped": True}, {}, {}, None)])
def test_what_stops_a_switch(me, foe, field, why):
    """hns src/battle_main.c:4506 B_ACTION_SWITCH, src/battle_util.c:5066 IsAbilityPreventingEscape, :5095 CanBattlerEscape."""
    out = switch_trap(mon(**{"ability": "Blaze", **me}), [mon(**{"ability": "Blaze", **foe})], R9, field)
    assert out == {} if why is None else list(out) == ["switch_blocked"] and why in out["switch_blocked"]


def test_a_switch_is_unknown_while_a_trap_or_an_ability_is_unread():
    me, foe = mon(ability="Blaze", ingrain=None), mon(ability="Blaze")
    assert "Ingrain" in switch_trap(me, [foe], R9)["switch_unknown"]
    assert "ability is unread" in switch_trap(mon(ability="Blaze"), [foe, mon()], R9)["switch_unknown"]
    assert "switch_blocked" in switch_trap(me, [mon(), mon(ability="Shadow Tag")], R9)      # a known trap is enough


@pytest.mark.parametrize("me, foe, blocked", [
    ({}, {"ability": "Shadow Tag", "hp": 0}, False),                     # IsAbilityPreventingEscape: IsBattlerAlive
    # CanBattlerEscape's Shed Shell is GetBattlerHoldEffect: none under Klutz
    ({"item": "Shed Shell", "ability": "Klutz", "cant_escape": True}, {}, True)], ids=["fainted-trapper", "klutz"])
def test_a_fainted_trapper_and_a_shed_shell_under_klutz(me, foe, blocked):
    out = switch_trap(mon(**{"ability": "Blaze", **me}), [mon(**{"ability": "Blaze", **foe})], R9)
    assert ("switch_blocked" in out) == blocked


# -- Rest, the screens, Focus Energy, Haze, Psych Up -----------------------------------------------------------------
R1152 = {**R9, "sweet_veil_stops_rest": True}
SUN, ELECTRIC, MISTY = {"weather": "Sun"}, {"terrain": "electric"}, {"terrain": "misty"}


@pytest.mark.parametrize("user, field, rules, works, word", [
    ({"hp": 40}, {}, R9, True, "(40 -> 100 HP), then it sleeps 2 turns"), ({}, {}, R9, False, "full HP"),
    ({"ability": "Early Bird", "hp": 40}, {}, R9, True, "sleeps 1 turn"),
    ({"hp": 40, "status": "par"}, {}, R9, True, "cures its status"),
    ({"hp": 40, "item": "Chesto Berry"}, {}, R9, True, "no turn asleep"),
    ({"hp": 40, "item": "Lum Berry"}, {}, R9, True, "no turn asleep"),
    ({"hp": 40, "item": "Lum Berry", "ability": "Klutz"}, {}, R9, True, "sleeps 2 turns"),
    ({"hp": 100, "item": "Chesto Berry"}, {}, R9, False, "full HP"),     # hns battle_move_resolution.c:1200, 1.9.3 :11401
    ({"hp": 40, "status": "slp", "sleep_turns": 2}, {}, R9, False, "already asleep"),
    ({"hp": 40, "status": "slp", "sleep_turns": 1}, {}, R9, True, "sleeps"),          # wakes before it moves
    ({"hp": 40, "ability": "Comatose"}, {}, R9, False, "already asleep"),
    *(({"hp": 40, "ability": a}, {}, R9, False, a) for a in ("Insomnia", "Vital Spirit", "Purifying Salt")),
    ({"hp": 40, "ability": "Insomnia", "gastro_acid": True}, {}, R9, True, "sleeps"),
    ({"hp": 40, "ability": "Leaf Guard"}, SUN, R9, False, "Leaf Guard"),
    ({"hp": 40, "ability": "Leaf Guard"}, {}, R9, True, "sleeps"),
    ({"hp": 40, "ability": "Sweet Veil"}, {}, R1152, False, "Sweet Veil"),            # hns :14940; 1.9.3 has no such check
    ({"hp": 40, "ability": "Sweet Veil"}, {}, R9, True, "sleeps"),
    ({"hp": 40}, ELECTRIC, R9, False, "Electric Terrain"), ({"hp": 40}, MISTY, R9, False, "Misty Terrain"),
    ({"hp": 40, "types": ("Flying",)}, ELECTRIC, R9, True, "sleeps"),
    ({"hp": 40, "uproar_turns": 2}, {}, R9, False, "uproar")])
def test_rest(user, field, rules, works, word):
    r = status_move_check(mon(**user), mon(ability="Blaze", substitute=True),
                          mv("Rest", "Psychic", "Status", effect="EFFECT_REST"), {**KNOWN, **field}, rules)
    assert r["works"] is works and word in r["why"], r


def test_screens_focus_energy_haze_and_psych_up():
    def check(name, user=None, target=None, field=None, rules=R9, side="foe"):
        eff = "EFFECT_" + name.upper().replace(" ", "_")
        return status_move_check(user or mon(), target or mon(), mv(name, category="Status", effect=eff),
                                 {**KNOWN, **(field or {})}, rules, side)
    for name, key, cat in (("Light Screen", "light_screen", "special"), ("Reflect", "reflect", "physical")):
        up = {"side": {"you": {key: True}, "foe": {}}}
        assert check(name)["why"].startswith(cat) and "5 turns" in check(name)["why"]
        assert "8 turns" in check(name, mon(item="Light Clay"))["why"]
        assert check(name, field=up)["works"] is False                   # ours is up: the foe's own side is not
        assert check(name, field=up, side="you")["works"] is True
        assert check(name, field={"known": False})["why"].startswith("probably")
    assert check("Focus Energy")["works"] is True
    assert check("Focus Energy", mon(focus_energy=True))["works"] is check("Focus Energy", mon(dragon_cheer=True))["works"] is False
    haze = check("Haze", mon(boosts={"atk": 2}), mon(boosts={"def": -1}, substitute=True, ability="Magic Bounce"))
    assert haze["works"] is True and "atk +2" in haze["why"] and "def -1" in haze["why"]
    a, b = mon(boosts={"atk": -1}), mon(boosts={"spa": 3}, focus_energy=True, ability="Magic Bounce")
    psych = check("Psych Up", a, b)
    assert psych["works"] is True and "atk -1 -> spa +3" in psych["why"] and "Focus Energy" not in psych["why"]    # 1.9.3
    assert "Focus Energy is copied" in check("Psych Up", a, b, rules={**R9, "psych_up_copies_crit": True})["why"]


def test_shed_shell_for_run_and_for_a_switch():
    """CanBattlerEscape asks for the Shed Shell on 1.9.3 (src/battle_util.c:6530), not on 1.15.2 (hns :5095); RUN's ability
    check never does; B_ACTION_SWITCH takes the raw item against the abilities (:4332, hns :4514)."""
    r1152 = {**R9, "shed_shell_never_runs": True}
    foe, tag = mon(spe=1, ability="Blaze"), mon(spe=1, ability="Shadow Tag")
    shell = lambda **k: mon(**{"ability": "Blaze", "item": "Shed Shell", **k})  # noqa: E731
    assert run_odds(shell(wrapped=True), foe, 0, R9)["chance"] == 1.0
    assert "binding" in run_odds(shell(wrapped=True), foe, 0, r1152)["blocked"]
    assert "binding" in run_odds(shell(wrapped=True, ability="Klutz"), foe, 0, R9)["blocked"]
    for rules in (R9, r1152):
        assert "Shadow Tag" in run_odds(shell(), tag, 0, rules)["blocked"]
        assert switch_trap(shell(wrapped=True), [tag], rules) == {}
        for off, field in (({"ability": "Klutz"}, {}), ({"embargo": True}, {}), ({}, {"magic_room": True})):
            assert switch_trap(shell(**off), [tag], rules, field) == {}
            assert "binding" in switch_trap(shell(wrapped=True, **off), [tag], rules, field)["switch_blocked"]
    from pipeline.rom.profile import load_profile
    assert [bool(rules_for(load_profile(r)).get("shed_shell_never_runs")) for r in (
        "pokemon-hns-79ee6df0", "seaglass-3.0-b9f4d332")] == [True, False]


@pytest.mark.parametrize("me, field", [({"ability": "Klutz"}, {}), ({"embargo": True}, {}), ({}, {"magic_room": True})])
def test_an_iron_ball_that_does_not_work_leaves_a_flyer_free_of_arena_trap(me, field):
    flyer = mon(**{"types": ("Flying",), "ability": "Blaze", "item": "Iron Ball", **me})
    foe = mon(ability="Arena Trap", spe=1)
    assert switch_trap(flyer, [foe], R9, field) == {} and "blocked" not in run_odds(flyer, foe, 0, R9, field)


def test_neutralizing_gas_gives_a_klutz_holder_its_shed_shell_back():
    """GetBattlerHoldEffect asks GetBattlerAbility for Klutz: none under the gas, on both engines."""
    me = mon(ability="Klutz", item="Shed Shell", wrapped=True)
    assert switch_trap(me, [mon(ability="Neutralizing Gas")], R9) == {}


@pytest.mark.parametrize("holder", ["me", "trapper", "other"])
@pytest.mark.parametrize("trap", ["Shadow Tag", "Arena Trap", "Magnet Pull"])
def test_neutralizing_gas_frees_from_ability_traps_only(holder, trap):
    """GetBattlerAbility gives none under the gas, but not when its owner's gas is itself suppressed (Gastro Acid)."""
    me = mon(types=("Steel",), ability="Neutralizing Gas" if holder == "me" else "Blaze")
    foes = [mon(ability=trap)] + ([mon(ability="Neutralizing Gas")] if holder == "trapper" else [])
    field = {"neutralizing_gas": True} if holder == "other" else {}       # seat_trap: any living seat, our ally's too
    assert switch_trap(me, foes, R9, field) == {}
    me.volatile["wrapped"] = True
    assert "binding" in switch_trap(me, foes, R9, field)["switch_blocked"]
    if holder == "me":
        me.volatile = {"gastro_acid": True}
        assert trap in switch_trap(me, foes, R9)["switch_blocked"]


def _heal(effect, field=None, hp=40, target=None, **kw):
    move = dict(mv("Heal", "Normal", "Status", effect=effect), target=16)
    return status_move_check(mon(hp=hp, **kw), target or mon(), move, {**KNOWN, **(field or {})}, R9)


SUN_HEALS = ("EFFECT_MOONLIGHT", "EFFECT_SYNTHESIS", "EFFECT_MORNING_SUN")


@pytest.mark.parametrize("effect, field, healed", [
    *[(e, {"weather": w}, 50) for e in ("EFFECT_RESTORE_HP", "EFFECT_SOFTBOILED", "EFFECT_ROOST") for w in (None, "Sun", "Rain")],
    *[(e, {"weather": w}, n) for e in SUN_HEALS for w, n in ((None, 50), ("Sun", 66), ("Rain", 25), ("Sandstorm", 25), ("Hail", 25))],
    *[("EFFECT_SHORE_UP", {"weather": w}, n) for w, n in ((None, 50), ("Sandstorm", 66), ("Sun", 50), ("Rain", 50))],
    ("EFFECT_MOONLIGHT", {"weather": "Rain", "weather_suppressed": True}, 50),
    ("EFFECT_SHORE_UP", {"weather": "Sandstorm", "weather_suppressed": True}, 50)])
def test_a_healing_move_says_the_hp_it_gives_in_this_weather(effect, field, healed):
    r = _heal(effect, field, hp=20)
    assert r["works"] is True and f"heals {healed} HP" in r["why"] and f"20 -> {20 + healed} HP" in r["why"], r


@pytest.mark.parametrize("effect", ["EFFECT_RESTORE_HP", "EFFECT_SOFTBOILED", "EFFECT_ROOST", "EFFECT_SHORE_UP",
                                    "EFFECT_SWALLOW", *SUN_HEALS])
def test_a_healing_move_fails_at_full_hp(effect):
    r = _heal(effect, hp=100)
    assert r["works"] is False and "fails at full HP" in r["why"], r


def test_a_healing_move_stops_at_max_hp_and_says_when_the_weather_is_unread():
    assert "90 -> 100 HP" in _heal("EFFECT_RESTORE_HP", hp=90)["why"]
    assert "weather not read" in _heal("EFFECT_SYNTHESIS", {"known": False})["why"]
    assert "weather not read" not in _heal("EFFECT_RESTORE_HP", {"known": False})["why"]
    assert "heals 50 HP" in _heal("EFFECT_SYNTHESIS", {"weather": "Rain"}, item="Utility Umbrella")["why"]


def test_roost_names_the_types_left_and_the_ground():
    assert "it is Water, not Flying, and on the ground" in _heal("EFFECT_ROOST", types=("Water", "Flying"))["why"]
    assert "it is Normal, not Flying" in _heal("EFFECT_ROOST", types=("Flying",))["why"]
    floats = _heal("EFFECT_ROOST", types=("Ghost", "Flying"), ability="Levitate")["why"]
    assert "it is Ghost, not Flying" in floats and "on the ground" not in floats
    assert "Flying" not in _heal("EFFECT_ROOST", types=("Water",))["why"]
    assert "Flying" not in _heal("EFFECT_RESTORE_HP", types=("Flying",))["why"]


@pytest.mark.parametrize("effect", ["EFFECT_SWALLOW", "EFFECT_WISH", "EFFECT_HEAL_PULSE", "EFFECT_LIFE_DEW"])
def test_a_healing_move_with_an_unread_part_stays_unknown(effect):
    assert _heal(effect)["works"] == "unknown"
