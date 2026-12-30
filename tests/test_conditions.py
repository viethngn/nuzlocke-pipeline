"""Battle conditions tracker (Task 8): status2 decode, text tracking, RAM tier, rules, preview, actor."""
import json
from types import SimpleNamespace as NS

import pytest

from pipeline.battle.condition_discovery import DiscoveryQueue, resolve_pairs
from pipeline.battle.condition_rules import (choice_lock, end_of_turn, ground_changes, hazard_entry, move_block,
                                             overlay, warnings)
from pipeline.battle.conditions import ConditionsTracker, conditions_from_state
from pipeline.battle.mechanics import hit_chance, rules_for
from pipeline.battle.preview import battle_preview
from pipeline.battle.state import BattleMon, decode_volatile
from tests.test_preview import FakeCalc, T, bmon, fld, state

R9 = rules_for({"gen": 9})
CHART = {"Rock": {"Fire": 2.0, "Flying": 2.0, "Bug": 2.0, "Ice": 2.0, "Fighting": 0.5, "Ground": 0.5,
                  "Steel": 0.5},
         "Steel": {"Rock": 2.0, "Ice": 2.0, "Fairy": 2.0}}


def tracker(you="Hotwings", foe="Rattata"):
    t = ConditionsTracker()
    t.set_names(you=you, foe=foe)
    return t


def feed(t, *lines):
    for ln in lines:
        t.feed(ln)
    return t.export()


# -- status2 ---------------------------------------------------------------------------------
def test_status2_full_decode():
    v = decode_volatile(0)
    assert not any(v.values())
    assert decode_volatile(5)["confusion_turns"] == 5
    assert decode_volatile(1 << 3)["flinched"]
    assert decode_volatile(3 << 4)["uproar_turns"] == 3
    assert decode_volatile(1 << 7)["torment"]
    assert decode_volatile(2 << 8)["bide_turns"] == 2
    assert decode_volatile(3 << 10)["lock_confuse_turns"] == 3
    assert decode_volatile(1 << 12)["multiple_turns"]
    assert decode_volatile(1 << 13)["wrapped"]
    assert decode_volatile(1 << 14)["powder"]
    assert decode_volatile(1 << 17)["infatuated"] and not decode_volatile(0)["infatuated"]
    for name, bit in (("defense_curl", 20), ("transformed", 21), ("recharge", 22), ("rage", 23),
                      ("substitute", 24), ("destiny_bond", 25), ("cant_escape", 26), ("nightmare", 27),
                      ("cursed", 28), ("foresight", 29), ("dragon_cheer", 30), ("focus_energy", 31)):
        d = decode_volatile(1 << bit)
        assert d[name] and sum(bool(x) for x in d.values()) == 1, name


# -- text ------------------------------------------------------------------------------------
def test_text_hazards_layers():
    t = tracker()
    c = feed(t, "Spikes were scattered all around\nyour team!")
    assert c.hazards("you") == {"spikes": 1}
    feed(t, "Spikes were scattered all around\nyour team!", "Spikes were scattered all around\nyour team!",
         "Spikes were scattered all around\nyour team!")
    assert t.export().hazards("you") == {"spikes": 3}                      # capped at 3
    c = feed(t, "Poison Spikes were scattered all\naround the opposing team's feet!",
             "Poison Spikes were scattered all\naround the opposing team's feet!",
             "Poison Spikes were scattered all\naround the opposing team's feet!",
             "Pointed stones float in the air\naround the opposing team!",
             "A sticky web spreads out on the\nground around the opposing team!",
             "Sharp-pointed steel floats\naround the opposing team!")
    assert c.hazards("foe") == {"toxic_spikes": 2, "stealth_rock": 1, "sticky_web": 1, "steelsurge": 1}
    assert c.side["foe"]["toxic_spikes"].count == 2
    feed(t, "The spikes disappeared from\nthe ground around your team!")
    assert t.export().hazards("you") == {}
    feed(t, "Foe RATTATA blew away\nStealth Rock!")                         # Rapid Spin by the foe's own side
    assert "stealth_rock" not in t.export().hazards("foe")
    feed(t, "Hotwings blew away\nSticky Web!")                              # Defog by you clears the foe's web
    assert "sticky_web" not in t.export().hazards("foe")
    assert t.export().compact()["foe"]["side"]["toxic_spikes"] == 2


def test_text_volatiles_start_end_counts():
    t = tracker()
    c = feed(t, "Foe RATTATA was seeded!", "Foe RATTATA fell for\nthe Taunt!",
             "Foe RATTATA used Tackle!", "Foe RATTATA got\nan ENCORE!", "Foe RATTATA's TACKLE was disabled!",
             "Foe RATTATA became\nconfused!", "Hotwings made\nFoe RATTATA drowsy!",
             "Hotwings's PERISH count\nfell to 2!", "Foe RATTATA was subjected\nto torment!",
             "Hotwings can no longer escape\nbecause of Octolock!")
    foe = c.compact()["foe"]["volatiles"]
    assert foe["leech_seed"] is True and foe["taunt"] == 3 and foe["torment"] is True
    assert foe["encore"] == {"turns": 3, "move": "tackle"} and foe["disable"] == {"turns": 4, "move": "tackle"}
    assert foe["confusion"] == "≈2-5" and foe["drowsy"] == 2
    you = c.compact()["you"]["volatiles"]
    assert you["perish"] == 2 and you["octolock"] is True
    t.end_turn()
    c = t.export()
    assert c.get("foe", "taunt").turns == 2 and c.get("foe", "drowsy").turns == 1
    assert c.get("you", "perish").count == 2                               # the text owns the perish count
    feed(t, "Hotwings's PERISH count\nfell to 1!")
    assert t.export().get("you", "perish").count == 1
    t.end_turn()
    assert not t.export().has("foe", "drowsy")                             # fell asleep
    feed(t, "Foe RATTATA shook off\nthe taunt!", "Foe RATTATA's ENCORE\nended!", "Foe RATTATA snapped\nout of confusion!",
         "Foe RATTATA is\ntormented no more!", "Foe RATTATA shed\nLEECH SEED!")
    foe = t.export().compact()["foe"]["volatiles"]
    assert set(foe) == {"disable"}, foe
    feed(t, "Foe RATTATA's DISABLE wore off!")                             # generic wore-off is name-less: ignored
    assert t.export().has("foe", "disable")
    feed(t, "Foe RATTATA is disabled\nno more!")
    assert not t.export().has("foe", "disable")


def test_text_misc_volatiles():
    t = tracker()
    c = feed(t, "Hotwings planted its roots!", "Hotwings surrounded itself\nwith a veil of water!",
             "Hotwings\nmade a SUBSTITUTE!", "Hotwings levitated on\nelectromagnetism!",
             "Foe RATTATA was hurled\ninto the air!", "Foe RATTATA was prevented\nfrom healing!",
             "Foe RATTATA can't use\nitems anymore!", "Foe RATTATA fell\nstraight down!",
             "Foe RATTATA's ability\nwas suppressed!", "Foe RATTATA is being salt cured!",
             "Hotwings is getting\npumped!", "Foe RATTATA was squeezed by\nHotwings's BIND!")
    assert {"ingrain", "aqua_ring", "substitute", "magnet_rise", "focus_energy"} <= set(c.vol["you"])
    assert {"telekinesis", "heal_block", "embargo", "smack_down", "gastro_acid", "salt_cure", "bound"} <= set(c.vol["foe"])
    assert c.get("foe", "telekinesis").turns == 3 and c.get("you", "magnet_rise").turns == 5
    feed(t, "Hotwings used Dragon Cheer!", "Hotwings is getting\npumped!")
    assert t.export().has("you", "dragon_cheer")
    c = feed(t, "Gravity intensified!", "A deluge of ions showers\nthe battlefield!",
             "Fire's power was\nweakened!")
    assert c.compact()["field"]["gravity"] == 5 and c.compact()["field"]["ion_deluge"] == 1
    t.end_turn()
    c = t.export().compact()
    assert c["field"]["gravity"] == 4 and "ion_deluge" not in c["field"] and c["turn"] == 2
    feed(t, "Gravity returned to normal!")
    assert "gravity" not in t.export().field


def test_screens_and_field_through_the_tracker():
    t = tracker()
    c = feed(t, "It started to rain!", "Your team's Reflect\nraised DEFENSE!",
             "The Lucky Chant shielded the opposing team\nfrom critical hits!", "The tailwind blew from\nbehind your team!")
    cc = c.compact()
    assert c.weather == "rain" and cc["you"]["side"]["reflect"] == "≈5-8" and cc["you"]["side"]["tailwind"] == 4
    assert cc["foe"]["side"]["lucky_chant"] == 5 and cc["field"]["weather_turns"] == "≈5-8"
    t.end_turn()
    cc = t.export().compact()
    assert cc["you"]["side"]["tailwind"] == 3 and cc["foe"]["side"]["lucky_chant"] == 4
    feed(t, "Your team's Reflect\nwore off!", "The opposing team's Lucky Chant\nwore off!")
    cc = t.export().compact()
    assert "reflect" not in cc["you"]["side"] and "lucky_chant" not in cc["foe"].get("side", {})


def test_get_em_send_out_line_is_your_switch():
    t = tracker()
    feed(t, "Hotwings\nmade a SUBSTITUTE!")
    assert "you switch" in t.feed("Your foe's weak!\nGet 'em, PEBBLE!")
    assert t.export().vol["you"] == {}


def test_switch_clears_volatiles():
    t = tracker()
    feed(t, "Foe RATTATA was seeded!", "Foe RATTATA fell for\nthe Taunt!", "Foe RATTATA used Tackle!",
         "Hotwings used Growl!", "Hotwings\nmade a SUBSTITUTE!",
         "Pointed stones float in the air\naround the opposing team!")
    t.end_turn()
    assert t.export().last_move["foe"] == "tackle"
    feed(t, "TRAINER sent out\nMEOWTH!")
    c = t.export()
    assert c.vol["foe"] == {} and c.last_move["foe"] is None and c.has("you", "substitute")
    assert c.hazards("foe") == {"stealth_rock": 1}                          # hazards stay on the side
    feed(t, "Hotwings, come back!")
    assert t.export().vol["you"] == {}
    # Baton Pass keeps the passable ones
    feed(t, "Go! SPOT!")
    t.set_names(you="Spot")
    feed(t, "Spot\nmade a SUBSTITUTE!", "Spot is getting\npumped!", "Spot fell for\nthe Taunt!", "Spot used Baton Pass!",
         "Spot, come back!")
    assert set(t.export().vol["you"]) == {"substitute", "focus_energy"}
    feed(t, "Foe MEOWTH\nfainted!")
    assert t.export().vol["foe"] == {}


def test_turn_counter():
    t = tracker()
    assert t.export().turn == 1
    for _ in range(3):
        t.end_turn()
    assert t.export().turn == 4 and t.export().compact()["turn"] == 4
    t.reset()
    assert t.export().turn == 1


def test_last_move_ignores_items_and_unknown_battlers():
    t = tracker()
    feed(t, "You used Potion!", "Foe RATTATA used Tackle!", "Hotwings used Ember!")
    c = t.export()
    assert c.last_move == {"you": "ember", "foe": "tackle"} and c.first_move["you"] == "ember"
    feed(t, "Hotwings used Scratch!")
    assert t.export().first_move["you"] == "ember" and t.export().last_move["you"] == "scratch"


def test_streak_counts_landed_uses_in_a_row():
    t = tracker()
    assert t.export().streak == {"you": ("", 0), "foe": ("", 0)}          # battle start: known, nothing yet
    feed(t, "Foe RATTATA used Rollout!", "Foe RATTATA used Rollout!")
    assert t.export().streak["foe"] == ("rollout", 2)
    feed(t, "Foe RATTATA used Rollout!", "Foe RATTATA's attack missed!")
    assert t.export().streak["foe"] == ("rollout", 0)                     # a miss ends the chain
    feed(t, "Foe RATTATA used Rollout!", "Foe RATTATA used Tackle!")
    assert t.export().streak["foe"] == ("tackle", 1)
    feed(t, "Foe RATTATA used Rollout!", "But it failed!")
    assert t.export().streak["foe"] == ("rollout", 0)
    feed(t, "Foe RATTATA used Rollout!", "YOUNGSTER JOEY sent out RATTATA!")
    assert t.export().streak["foe"] == ("", 0)
    feed(t, "Foe RATTATA used Rollout!", "Foe RATTATA fainted!")
    assert t.export().streak["foe"] == ("", 0)                            # a switch or faint resets it


def test_streak_is_unknown_without_the_full_text():
    assert conditions_from_state(state(bmon(1), bmon(2))).streak == {"you": None, "foe": None}
    t = tracker()
    t.restore_note = "log incomplete"
    assert t.export().streak == {"you": None, "foe": None}


def test_unknown_streak_stays_unknown_until_that_side_switches():
    t = tracker()
    t.streak = {"you": None, "foe": None}                                  # a restart with nothing to replay
    feed(t, "Foe RATTATA used Rollout!", "Foe RATTATA used Rollout!", "Foe RATTATA's attack missed!")
    assert t.export().streak["foe"] is None
    feed(t, "YOUNGSTER JOEY sent out RATTATA!", "Foe RATTATA used Rollout!")
    assert t.export().streak == {"you": None, "foe": ("rollout", 1)}


def test_a_miss_line_only_ends_the_chain_of_the_move_just_used():
    t = tracker()
    feed(t, "Foe RATTATA used Rollout!", "Foe RATTATA used Rollout!", "The wild RATTATA's ATTACK fell!")
    feed(t, "Hotwings avoided the attack!")                               # not right after a "used" line
    assert t.export().streak["foe"] == ("rollout", 2)
    feed(t, "Foe RATTATA used Rollout!")
    t.end_turn()
    feed(t, "But it failed!")                                             # a new turn: not about Rollout
    assert t.export().streak["foe"] == ("rollout", 3)
    feed(t, "Foe RATTATA used Rollout!\nFoe RATTATA's attack missed!")    # one page with both lines
    assert t.export().streak["foe"] == ("rollout", 0)


# -- RAM tier ----------------------------------------------------------------------------------
def test_ram_beats_text():
    t = tracker()
    feed(t, "Foe RATTATA\nmade a SUBSTITUTE!", "Foe RATTATA became\nconfused!", "Foe RATTATA was seeded!")
    t.apply_ram("foe", decode_volatile(0))                                  # RAM: no substitute, no confusion
    c = t.export()
    assert not c.has("foe", "substitute") and not c.has("foe", "confusion")
    assert c.has("foe", "leech_seed")                                       # not a status2 item: text stays
    t.apply_ram("foe", decode_volatile((1 << 24) | 3))
    c = t.export()
    assert c.get("foe", "substitute").source == "ram" and c.get("foe", "confusion").turns == 3
    t.end_turn()
    assert t.export().get("foe", "confusion").turns == 3                    # RAM counters are not counted down
    assert conditions_from_state(NS(player=NS(volatile=decode_volatile(1 << 31)), foe=NS(volatile={}))
                                 ).get("you", "focus_energy").source == "ram"


# -- rules -------------------------------------------------------------------------------------
def me(**kw):
    kw.setdefault("moves", (1, 7, 4, 2))
    return bmon(1, **kw)


def test_taunt_encore_disable_torment_legal_moves():
    t = tracker()
    feed(t, "Hotwings fell for\nthe Taunt!", "Hotwings used Tackle!")
    c = t.export()
    mon = me()
    by = {m["name"]: move_block("you", mon, m, c) for m in mon.moves}
    assert by["Tackle"] is None and by["Ember"] is None
    assert "Taunt" in by["Swords Dance"] and "Taunt" in by["Thunder Wave"]
    t2 = tracker()
    feed(t2, "Hotwings used Tackle!", "Hotwings got\nan ENCORE!")
    c = t2.export()
    assert move_block("you", mon, mon.moves[0], c) is None
    assert "Encore" in move_block("you", mon, mon.moves[3], c)
    t3 = tracker()
    feed(t3, "Hotwings's EMBER was disabled!")
    assert move_block("you", mon, mon.moves[3], t3.export()) == "Disabled"
    assert move_block("you", mon, mon.moves[0], t3.export()) is None
    t4 = tracker()
    feed(t4, "Hotwings is tormented!", "Hotwings used Tackle!")
    assert "Torment" in move_block("you", mon, mon.moves[0], t4.export())
    assert move_block("you", mon, mon.moves[3], t4.export()) is None
    # Imprison, Heal Block, Throat Chop, Gravity
    t5 = tracker()
    feed(t5, "Foe RATTATA sealed the\nopponent's move(s)!", "Hotwings can't use\nSWORDS DANCE due to Throat Chop!",
         "Gravity intensified!")
    foe = bmon(2, moves=(7,))
    c = t5.export()
    assert "Imprison" in move_block("you", mon, mon.moves[1], c, opp_mon=foe)
    assert move_block("you", mon, mon.moves[0], c, opp_mon=foe) is None
    fly = {"name": "Fly", "type": "Flying", "category": "Physical", "power": 90, "accuracy": 95}
    assert "Gravity" in move_block("you", mon, fly, c)


def test_choice_lock():
    t = tracker()
    mon = me(item="Choice Band")
    assert choice_lock(mon, t.export(), "you") is None                      # has not moved yet
    feed(t, "Hotwings used Ember!", "Hotwings used Ember!")
    c = t.export()
    assert choice_lock(mon, c, "you") == "ember"
    assert move_block("you", mon, mon.moves[0], c) == "Choice lock: only ember"
    assert move_block("you", mon, mon.moves[3], c) is None
    assert choice_lock(me(item="Charcoal"), c, "you") is None
    feed(t, "Hotwings, come back!")                                         # switching resets the lock
    assert choice_lock(mon, t.export(), "you") is None


def test_magnet_rise_smack_down_gravity_ground():
    t = tracker()
    feed(t, "Hotwings levitated on\nelectromagnetism!")
    c = t.export()
    mon = overlay(me(), c, "you")
    assert mon.volatile["magnet_rise"]
    assert ground_changes(mon, {})[0] is True
    assert ground_changes(overlay(me(types=["Flying"]), tracker().export(), "you"), {}) == (False, [])
    flying = overlay(bmon(1, types=["Flying"]), c, "you")
    # grounded by Smack Down / Gravity / Ingrain although Flying or Magnet Rise
    t2 = tracker()
    feed(t2, "Hotwings fell\nstraight down!", "Hotwings levitated on\nelectromagnetism!")
    smacked = overlay(flying, t2.export(), "you")
    imm, gone = ground_changes(smacked, {})
    assert not imm and gone == ["Smack Down"]
    assert ground_changes(overlay(bmon(1, types=["Flying"]), tracker().export(), "you"), {"gravity": True})[1] == ["Gravity"]
    # Telekinesis: always hits, Ground immunity; Gravity: accuracy 5/3
    t3 = tracker()
    feed(t3, "Hotwings was hurled\ninto the air!")
    tk = overlay(me(), t3.export(), "you")
    mv = {"name": "Thunder Wave", "type": "Electric", "category": "Status", "power": 0, "accuracy": 90}
    assert hit_chance(bmon(2), tk, mv, {}, R9) == 1.0
    assert ground_changes(tk, {})[0]
    dim = {"name": "Dim", "type": "Normal", "category": "Physical", "power": 40, "accuracy": 60}
    assert hit_chance(bmon(2), bmon(1), dim, {"gravity": True}, R9) == pytest.approx(1.0)
    mm = {"name": "Dim", "type": "Normal", "category": "Physical", "power": 40, "accuracy": 90}
    assert hit_chance(bmon(2), bmon(1), mm, {"gravity": True}, R9) == 1.0   # 90 * 5/3, capped
    # Foresight drops evasion; Minimize + Stomp always hits
    ev = bmon(1, boosts={"eva": 6})
    assert hit_chance(bmon(2), ev, mv, {}, R9) < 0.5
    t4 = tracker()
    feed(t4, "Hotwings was\nidentified!")
    assert hit_chance(bmon(2), overlay(ev, t4.export(), "you"), mv, {}, R9) == pytest.approx(0.9)


def test_end_of_turn_line():
    t = tracker()
    feed(t, "Hotwings was seeded!")
    c = t.export()
    mon = bmon(1, hp=40, types=["Fire"], status="tox")
    mon.max_hp, mon.status["toxic_counter"] = 160, 2
    mon.hp = 100
    foe = bmon(2, hp=50)
    foe.max_hp, foe.hp = 160, 100
    r = end_of_turn("you", overlay(mon, c, "you"), overlay(foe, c, "foe"), c, {"weather": "sand"}, R9)
    effects = {ln["effect"].split(" (")[0]: ln["hp"] for ln in r["lines"]}
    assert effects == {"Sandstorm": -10, "Leech Seed": -20, "Bad poison": -30}
    assert r["hp_after"] == 100 - 10 - 20 - 30
    # the other side gets the drain
    r2 = end_of_turn("foe", overlay(foe, c, "foe"), overlay(mon, c, "you"), c, {"weather": "sand"}, R9)
    assert {"Leech Seed drain from the foe": 20} == {ln["effect"]: ln["hp"] for ln in r2["lines"] if "Leech" in ln["effect"]}
    # Magic Guard ignores indirect damage; Leftovers heals; Poison Heal; Grassy Terrain
    mg = overlay(bmon(1, ability="Magic Guard", status="psn"), c, "you")
    mg.max_hp, mg.hp = 160, 100
    assert end_of_turn("you", mg, foe, c, {"weather": "sand"}, R9)["hp_after"] == 100
    lo = bmon(1, item="Leftovers")
    lo.max_hp, lo.hp = 160, 100
    assert end_of_turn("you", lo, foe, tracker().export(), {"terrain": "grassy"}, R9)["hp_after"] == 120


@pytest.mark.parametrize("hp,healed", [(23, 25), (18, 20), (39, 40), (40, None)])
def test_ingrain_heal_tides04_roxanne_lileep(hp, healed):
    """Live tides-04 Roxanne: Lileep (40 max HP) with Ingrain healed 2 (1/16) every turn it ended below full
    (e.g. 23 -> 16 by Confusion -> 18), and nothing at 40/40; ours is projected the same way."""
    for side, name, text in (("foe", "Lileep", "Foe Lileep planted its roots!"),
                             ("you", "Buoybell", "Buoybell planted its roots!")):
        cs = feed(tracker(you="Buoybell", foe="Lileep"), text)
        m = bmon(1, hp=hp)
        m.max_hp, m.hp = 40, hp
        r = end_of_turn(side, overlay(m, cs, side), bmon(2), cs, {}, R9)
        lines = [ln for ln in r["lines"] if ln["effect"].startswith("Ingrain")]
        assert r["hp_after"] == (healed or hp) and len(lines) == (0 if healed is None else 1), name


def test_end_of_turn_primal_weather():
    c, foe = tracker().export(), bmon(2, hp=50)
    sp = bmon(1, ability="Solar Power")
    sp.max_hp, sp.hp = 160, 100
    assert end_of_turn("you", sp, foe, c, {"weather": "harsh_sun"}, R9)["hp_after"] == 80
    rd = bmon(1, ability="Rain Dish")
    rd.max_hp, rd.hp = 160, 100
    assert end_of_turn("you", rd, foe, c, {"weather": "heavy_rain"}, R9)["hp_after"] == 110


def test_perish_and_yawn_warnings():
    t = tracker()
    feed(t, "Hotwings's PERISH count\nfell to 1!", "Hotwings made\nFoe RATTATA drowsy!")
    t.end_turn()
    labels = {"you": "your Hotwings", "foe": "the foe's Rattata"}
    w = warnings(t.export(), labels)
    assert any("Perish count 1" in x and "faints" in x and "your Hotwings" in x for x in w)
    assert any("drowsy" in x and "falls asleep" in x and "Rattata" in x for x in w)
    t2 = tracker()
    feed(t2, "Foe RATTATA fell for\nthe Taunt!", "Gravity intensified!")
    for _ in range(2):
        t2.end_turn()
    w = warnings(t2.export(), labels)
    assert any("Taunt ends" in x for x in w)
    t2.end_turn()
    assert not any("Taunt" in x for x in warnings(t2.export(), labels))


def test_switch_in_hazard_damage():
    mon = NS(types=["Fire", "Flying"], hp=160, max_hp=160, item=None, ability="Blaze", status={"name": None})
    r = hazard_entry(mon, {"stealth_rock": 1}, CHART)
    assert r["damage"] == 80 and r["pct"] == 50.0                           # x4 weakness = half
    mon2 = NS(types=["Normal"], hp=160, max_hp=160, item=None, ability="", status={"name": None})
    assert hazard_entry(mon2, {"stealth_rock": 1, "spikes": 2}, CHART)["damage"] == 20 + 26
    assert hazard_entry(mon, {"spikes": 3, "toxic_spikes": 2, "sticky_web": 1}, CHART)["damage"] == 0   # airborne
    assert hazard_entry(mon, {"spikes": 3}, CHART, gravity=True)["damage"] == 40
    tox = hazard_entry(mon2, {"toxic_spikes": 2, "sticky_web": 1}, CHART)
    assert tox["status"] == "tox" and tox["speed"] == -1
    assert hazard_entry(mon2, {"toxic_spikes": 1}, CHART)["status"] == "psn"
    poison = NS(types=["Poison"], hp=160, max_hp=160, item=None, ability="", status={"name": None})
    assert hazard_entry(poison, {"toxic_spikes": 2}, CHART)["absorbs"] is True
    steel = NS(types=["Steel"], hp=160, max_hp=160, item=None, ability="", status={"name": None})
    assert hazard_entry(steel, {"toxic_spikes": 2}, CHART)["status"] is None
    boots = NS(types=["Normal"], hp=160, max_hp=160, item="Heavy-Duty Boots", ability="", status={"name": None})
    assert hazard_entry(boots, {"stealth_rock": 1, "spikes": 3}, CHART)["damage"] == 0
    assert hazard_entry(mon2, {"steelsurge": 1}, CHART)["damage"] == 20


# -- preview -----------------------------------------------------------------------------------
def test_preview_conditions_block_and_blocked_moves():
    t = tracker(you="Torchic", foe="Combusken")
    feed(t, "Torchic fell for\nthe Taunt!", "Foe COMBUSKEN was seeded!", "Gravity intensified!",
         "Spikes were scattered all around\nyour team!", "Spikes were scattered all around\nyour team!",
         "Pointed stones float in the air\naround your team!")
    t.end_turn()
    s = state(bmon(1, moves=(1, 7, 2)), bmon(2, moves=(1,)))
    s.conditions = t.export()
    calc = FakeCalc()
    p = battle_preview(s, T, calc)
    assert p["conditions"] == {"you": {"volatiles": {"taunt": 2}, "side": {"spikes": 2, "stealth_rock": True}},
                               "foe": {"volatiles": {"leech_seed": True}}, "field": {"gravity": 4}, "turn": 2}
    sd = next(r for r in p["mine"] if r["move"] == "Swords Dance")
    assert "Taunt" in sd["blocked"] and "blocked" not in p["mine"][0]
    assert p["order"]["basis"]["you"] != "Swords Dance"
    assert calc.calls[0][3]["gravity"] is True
    assert p["end_of_turn"]["note"].startswith("HP after end-of-turn effects")
    assert any("Leech Seed" in ln["effect"] for ln in p["end_of_turn"]["foe"]["lines"])
    assert p["end_of_turn"]["foe"]["hp_after"] < int(p["hp"]["foe"].split("/")[0])
    # no tracker: only RAM, and no conditions block noise
    q = battle_preview(state(bmon(1), bmon(2)), T, FakeCalc())
    assert q["conditions"] == {"you": {}, "foe": {}, "turn": 1}


def test_preview_ground_and_minimize():
    t = tracker(you="Torchic", foe="Combusken")
    feed(t, "Foe COMBUSKEN levitated on\nelectromagnetism!")
    s = state(bmon(1, moves=(8,)), bmon(2, moves=(1,)))
    s.conditions = t.export()
    p = battle_preview(s, T, FakeCalc())
    eq = p["mine"][0]
    assert eq["minPct"] == 0 and eq["maxPct"] == 0 and "Magnet Rise" in eq["immune"]
    # Gravity: a Flying foe stays hit by Earthquake (the fake calc says 0 for Flying; the preview re-asks grounded)
    t2 = tracker(you="Torchic", foe="Combusken")
    feed(t2, "Foe COMBUSKEN fell\nstraight down!")
    s = state(bmon(1, moves=(8,)), bmon(2, moves=(1,), types=["Flying"]))
    s.conditions = t2.export()
    class GroundCalc(FakeCalc):
        def calc(self, a, d, m, field=None):
            r = super().calc(a, d, m, field)
            if m["overrides"]["type"] == "Ground" and "Flying" in d["overrides"]["types"]:
                r["minPct"] = r["maxPct"] = 0.0
            return r
    p = battle_preview(s, T, GroundCalc())
    assert p["mine"][0]["maxPct"] > 0 and "Smack Down" in p["mine"][0]["grounded"]
    q = battle_preview(state(bmon(1, moves=(8,)), bmon(2, moves=(1,), types=["Flying"])), T, GroundCalc())
    assert q["mine"][0]["maxPct"] == 0 and "grounded" not in q["mine"][0]


# -- discovery hook ----------------------------------------------------------------------------
def test_discovery_queue_written(tmp_path):
    q = DiscoveryQueue(run_dir=tmp_path)
    q.add({"name": "leech_seed", "side": "foe", "kind": "vol"}, "Foe RATTATA was seeded!", 0x02000500,
          b"\0" * 64, b"\1" * 64)
    lines = (tmp_path / "discovery_queue.jsonl").read_text().splitlines()
    rec = json.loads(lines[0])
    assert rec["item"] == "leech_seed" and rec["side"] == "foe" and rec["base"] == 0x02000500
    assert bytes.fromhex(rec["before"]) == b"\0" * 64 and bytes.fromhex(rec["after"]) == b"\1" * 64
    mem = DiscoveryQueue()                                                   # no run dir: kept in memory
    mem.add({"name": "taunt", "side": "you", "kind": "vol"}, "x", 0, b"", b"")
    assert len(mem.pairs) == 1 and DiscoveryQueue.load(tmp_path)[0]["item"] == "leech_seed"
    for _ in range(10):
        q.add({"name": "leech_seed", "side": "foe", "kind": "vol"}, "x", 0, b"\0" * 8, b"\0" * 8)
    assert len([p for p in q.pairs if p["item"] == "leech_seed"]) == 3        # capped per item


def _words(*pairs, size=64):
    b = bytearray(size)
    for off, v in pairs:
        b[off:off + 4] = v.to_bytes(4, "little")
    return bytes(b)


def test_discovery_resolver_clear_cases():
    base = 0x02000400
    mk = lambda side, bit, off, extra=(): {                                  # noqa: E731
        "item": "leech_seed", "side": side, "base": base, "text": "x",
        "before": _words(*extra).hex(), "after": _words((off, 1 << bit), *extra).hex()}
    # foe is battler 1: gStatuses3[1] at base+0x10 -> array at base+0xC
    calm = {**mk("foe", 2, 0x10), "item": "weather_rain", "after": _words().hex()}     # another pair leaves it unchanged
    r = resolve_pairs([mk("foe", 2, 0x10), calm])
    assert r["gStatuses3"]["addr"] == base + 0xC
    # two pairs, one per side, agree on the same array
    r = resolve_pairs([mk("foe", 2, 0x10), mk("you", 2, 0xC)])
    assert r["gStatuses3"]["addr"] == base + 0xC
    # another bit also flipped at a different place: ambiguous -> pending
    amb = mk("foe", 2, 0x10)
    amb["after"] = _words((0x10, 4), (0x20, 4)).hex()
    r = resolve_pairs([amb])
    assert "gStatuses3" not in r and "candidates" in r["pending"]["gStatuses3"]
    # the wrong bit flipped: nothing
    assert "gStatuses3" not in resolve_pairs([mk("foe", 3, 0x10)])


# -- unconfirmed status2 offset ------------------------------------------------------------------
def test_unconfirmed_ram_never_deletes_text():
    t = ConditionsTracker(ram_confirmed=False)
    t.set_names(you="Hotwings", foe="Rattata")
    feed(t, "Foe RATTATA\nmade a SUBSTITUTE!", "Foe RATTATA became\nconfused!")
    t.apply_ram("foe", decode_volatile(0))
    c = t.export()
    assert c.has("foe", "substitute") and c.has("foe", "confusion")
    assert any("status2 unconfirmed: RAM shows no confusion" in n for n in c.notes)
    assert "notes" in c.compact()
    t.apply_ram("foe", decode_volatile(1 << 31))                           # RAM may add
    e = t.export().get("foe", "focus_energy")
    assert e.source == "ram (unconfirmed)"
    t.apply_ram("foe", decode_volatile(0))                                 # ... and drop what it added itself
    assert not t.export().has("foe", "focus_energy")


def test_confirmed_ram_deletes():
    t = ConditionsTracker(ram_confirmed=True)
    t.set_names(you="Hotwings", foe="Rattata")
    feed(t, "Foe RATTATA\nmade a SUBSTITUTE!")
    t.apply_ram("foe", decode_volatile(0))
    assert not t.export().has("foe", "substitute") and t.export().notes == []


def test_confirm_status2_event():
    from pipeline.battle.conditions import status2_confirmed
    t = ConditionsTracker(ram_confirmed=False)
    t.set_names(you="Hotwings", foe="Rattata")
    feed(t, "Foe RATTATA\nmade a SUBSTITUTE!")
    t.start_events.clear()
    t.apply_ram("foe", decode_volatile(1 << 24))
    t.apply_ram("foe", decode_volatile(1 << 24))
    ev = [e for e in t.start_events if e["kind"] == "confirm_status2"]
    assert ev == [{"name": "substitute", "side": "foe", "kind": "confirm_status2"}]
    inferred = NS(symbols={"gBattleMons": NS(evidence=["inferred (zero at discovery): item, status1, status2"])})
    assert not status2_confirmed(inferred)
    assert status2_confirmed(NS(symbols={"gBattleMons": NS(evidence=["found by value"])}))


def test_go_and_do_it_switch_lines_only_match_at_the_start_of_the_page():
    """The game prints "Go! X!" / "Do it! X!" as a page of their own: a nickname ending in "go" or a trainer's
    in-battle line is not a switch."""
    t = tracker()
    feed(t, "Hotwings\nmade a SUBSTITUTE!")
    for line in ("Mango used Tackle!", "Foe RATTATA's attack hit Mango! Mango is hurt", "Let's go! I can do it! Hah!"):
        assert "you switch" not in t.feed(line), line
    assert t.export().has("you", "substitute")
    assert "you switch" in t.feed("Do it! MANGO!")


def test_a_semi_invulnerable_move_hides_its_user_until_its_move_lands_or_it_leaves():
    """Audit 3-preview #9: the charging line sets the state (all four moves share one effect, the line names it);
    the user's next move line (the landing turn) or a switch or faint ends it."""
    t = tracker()
    c = feed(t, "Foe RATTATA used Dig!", "Foe RATTATA dug a hole!")
    e = c.get("foe", "semi_invulnerable")
    assert (e.state, e.move) == ("underground", "dig")
    assert c.compact()["foe"]["volatiles"]["semi_invulnerable"] == {"move": "dig", "state": "underground"}
    t.end_turn()
    assert t.export().has("foe", "semi_invulnerable")                    # lasts into the turn it lands
    assert not feed(t, "Foe RATTATA used Dig!").has("foe", "semi_invulnerable")
    for line, state in (("Hotwings flew\nup high!", "air"), ("Hotwings sprang up!", "air"),
                        ("Hotwings hid\nunderwater!", "underwater"), ("Hotwings vanished\ninstantly!", "vanished")):
        assert feed(t, line).get("you", "semi_invulnerable").state == state
    assert not feed(t, "Hotwings, come back!").has("you", "semi_invulnerable")
    feed(t, "Foe RATTATA dug a hole!")
    assert not feed(t, "Foe RATTATA\nfainted!").has("foe", "semi_invulnerable")


def test_the_other_wording_of_hazards_and_dig_sets_the_same_state():
    c = feed(tracker(), "Spikes were scattered on the ground all around your team!",
             "Poison spikes were scattered on the ground all around the opposing team!",
             "A sticky web has been laid out on the ground around the opposing team!",
             "Sharp-pointed pieces of steel started floating around the opposing team!")
    assert c.hazards("you") == {"spikes": 1}
    assert c.hazards("foe") == {"toxic_spikes": 1, "sticky_web": 1, "steelsurge": 1}
    t = tracker()
    feed(t, "Sharp-pointed pieces of steel started floating around your team!")
    assert feed(t, "The pieces of steel surrounding your team disappeared!").hazards("you") == {}
    c = feed(tracker(), "Your Pokémon got trapped with vines!", "The opposing Pokémon were surrounded by fire!",
             "The opposing Pokémon became surrounded by rocks!", "Hotwings burrowed its way under the ground!")
    assert set(c.side["you"]) == {"gmax_vine_lash"} and set(c.side["foe"]) == {"gmax_wildfire", "gmax_volcalith"}
    assert c.get("you", "semi_invulnerable").state == "underground"


def test_future_sight_counts_down_to_the_turn_it_lands_and_ends_with_its_page():
    t = tracker()
    e = feed(t, "Foe RATTATA foresaw\nan attack!").side["you"]["future_sight"]
    assert (e.turns, e.move, e.by) == (3, "Future Sight", "rattata") and "future_sight" not in t.side["foe"]
    t.end_turn(), t.end_turn()
    assert t.export().side["you"]["future_sight"].turns == 1
    feed(t, "HOTWINGS took the attack!")                          # another move's page
    assert "future_sight" in t.side["you"]
    assert "future_sight" not in feed(t, "HOTWINGS took the\nFuture Sight attack!").side["you"]
    e = feed(t, "HOTWINGS chose\nDoom Desire as its destiny!").side["foe"]["future_sight"]
    assert (e.move, e.by) == ("Doom Desire", "hotwings")
